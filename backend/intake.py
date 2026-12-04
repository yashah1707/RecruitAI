"""Stage 1 (Intake): openings, and applications arriving against them.

Every application belongs to an opening, and takes its school, department,
designation and discipline group from that opening. Those are never read off
the resume (design document, Section 8): they decide which regulation the
candidate is judged under.

Nothing here calls a model. An accepted application is stored in RECEIVED
state and a job is queued for the Reader.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import states
from backend.jobs import enqueue_read
from backend.lists import CATEGORIES, STATES  # noqa: F401  (also used through this module)
from backend.models import Application, Candidate, Department, JobOpening, RecruitmentDrive, School
from backend.storage import RejectedUpload, save_resume

DESIGNATIONS: dict[str, str] = {
    "ASSISTANT_PROFESSOR": "Assistant Professor",
    "ASSOCIATE_PROFESSOR": "Associate Professor",
    "PROFESSOR": "Professor",
    "SENIOR_PROFESSOR": "Senior Professor",
}

# "GENERAL" is UGC cl. 4.1. The rest are the AICTE (Degree) Regulation, 2019
# groups a rule exists for (backend/rules_data.py).
DISCIPLINE_GROUPS: dict[str, str] = {
    "GENERAL": "UGC: arts, sciences, commerce, humanities, law and related disciplines",
    "ENGINEERING_TECHNOLOGY": "AICTE: Engineering / Technology",
    "MANAGEMENT": "AICTE: Management",
    "MCA": "AICTE: MCA",
    "DESIGN": "AICTE: Design",
    "PHARMACY": "AICTE: Pharmacy",
    "HMCT": "AICTE: Hotel Management and Catering Technology",
    "ARCHITECTURE": "AICTE: Architecture",
    "TOWN_PLANNING": "AICTE: Town Planning",
    "FINE_ARTS": "AICTE: Fine Arts",
    "SCIENCE_HUMANITIES": "AICTE institution, science and humanities faculty (assessed under UGC)",
    # Disciplines with their own clause in the UGC Regulations. Their rules are not loaded,
    # so these posts are assessed by a person; choosing "UGC" for them would apply the wrong clause.
    "UGC_4_2_PERFORMING_VISUAL_ARTS": "UGC cl. 4.2: music, performing arts, visual arts (assessed by a person)",
    "UGC_4_3_DRAMA": "UGC cl. 4.3: drama (assessed by a person)",
    "UGC_4_4_YOGA": "UGC cl. 4.4: yoga (assessed by a person)",
    "UGC_4_5_OCCUPATIONAL_THERAPY": "UGC cl. 4.5: occupational therapy (assessed by a person)",
    "UGC_4_6_PHYSIOTHERAPY": "UGC cl. 4.6: physiotherapy (assessed by a person)",
}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_DIGITS_RE = re.compile(r"\d")


class IntakeError(Exception):
    """The submission cannot be accepted. `errors` maps a field to what is wrong with it."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def suggested_discipline_group(school: School) -> str:
    """A starting value for the opening form. HR confirms or changes it."""
    name = school.name.lower()
    if school.overlay_regulator_id != "AICTE":
        if "drama" in name:
            return "UGC_4_3_DRAMA"
        if "fine arts" in name or "sangeet" in name or "music" in name:
            return "UGC_4_2_PERFORMING_VISUAL_ARTS"
        return "GENERAL"
    if "design" in name:
        return "DESIGN"
    if "management" in name or "business" in name:
        return "MANAGEMENT"
    return "ENGINEERING_TECHNOLOGY"


# --- openings ----------------------------------------------------------------


def opening_errors(session: Session, *, school_id: str, designation: str, discipline_group: str,
                   closing_date: date | None = None, advertisement_date: date | None = None,
                   department_id: int | None = None) -> dict[str, str]:
    """Every problem with a new opening's choices at once, keyed by field, so the form can show them together."""
    errors: dict[str, str] = {}
    school = session.get(School, school_id) if school_id else None
    if school is None or not school.is_open:
        errors["school_id"] = "Choose a school from the list."
    elif department_id is not None:
        department = session.get(Department, department_id)
        if department is None or department.school_id != school_id or department.closed_at is not None:
            errors["department_id"] = "Choose a department of the school chosen, or the whole school."
    if designation not in DESIGNATIONS:
        errors["designation"] = "Choose a designation from the list."
    if discipline_group not in DISCIPLINE_GROUPS:
        errors["discipline_group"] = "Choose a discipline group from the list."
    if closing_date and advertisement_date and closing_date < advertisement_date:
        errors["closing_date"] = "The closing date is before the advertisement date."
    return errors


# Categories a post may be reserved for. PwD is horizontal: it cuts across the others, so it is counted on its own.
RESERVABLE: tuple[str, ...] = ("SC", "ST", "OBC-NCL", "EWS", "PwD")
_VERTICAL = ("SC", "ST", "OBC-NCL", "EWS")
MAX_POSTS = 999


def _count(text: str | None) -> int | None:
    """A whole number typed in a form, or None if left empty. Raises ValueError for anything else."""
    text = (text or "").strip()
    if not text:
        return None
    if not text.isdigit():
        raise ValueError
    return int(text)


def opening_details(*, description: str = "", specialisation: str = "", pay_level: str = "", requirements: str = "",
                    posts: str = "", reserved: dict[str, str] | None = None) -> tuple[dict, dict[str, str]]:
    """The optional details of an opening, read from the form: (values, errors). Every one may be left empty."""
    errors: dict[str, str] = {}
    values: dict = {
        "description": (description or "").strip()[:5000] or None,
        "specialisation": " ".join((specialisation or "").split())[:200] or None,
        "pay_level": " ".join((pay_level or "").split())[:120] or None,
        "requirements": (requirements or "").strip()[:5000] or None,
        "posts": None, "reserved_posts": None,
    }
    try:
        values["posts"] = _count(posts)
        if values["posts"] is not None and not 1 <= values["posts"] <= MAX_POSTS:
            raise ValueError
    except ValueError:
        errors["posts"] = f"Enter the number of posts as a whole number from 1 to {MAX_POSTS}, or leave it empty."
    found: dict[str, int] = {}
    for category in RESERVABLE:
        try:
            n = _count((reserved or {}).get(category))
        except ValueError:
            errors["reserved"] = "Enter each reserved number as a whole number, or leave it empty."
            continue
        if n:
            found[category] = n
    if found and "posts" not in errors and "reserved" not in errors:
        total = values["posts"]
        if total is None:
            errors["reserved"] = "Enter the number of posts before reserving any of them."
        elif sum(found.get(c, 0) for c in _VERTICAL) > total:
            errors["reserved"] = f"More posts are reserved for SC, ST, OBC-NCL and EWS together than the {total} there are."
        elif found.get("PwD", 0) > total:
            errors["reserved"] = f"More posts are reserved for PwD than the {total} there are."
    values["reserved_posts"] = found or None
    return values, errors


def reserved_in_words(opening: JobOpening) -> str:
    """'1 SC, 1 OBC-NCL reserved; 1 unreserved' from an opening's posts and reservation."""
    reserved = opening.reserved_posts or {}
    parts = [f"{reserved[c]} {c}" for c in RESERVABLE if reserved.get(c)]
    if not parts:
        return ""
    text = ", ".join(parts) + " reserved"
    if opening.posts:
        open_posts = opening.posts - sum(reserved.get(c, 0) for c in _VERTICAL)
        text += f"; {open_posts} unreserved" if open_posts > 0 else ""
        if reserved.get("PwD"):
            text += "; PwD posts are counted within the others"
    return text


DETAIL_FIELDS = ("description", "specialisation", "pay_level", "requirements", "posts", "reserved_posts")


def _set_details(opening: JobOpening, details: dict | None) -> None:
    for key in DETAIL_FIELDS:
        if details is not None and key in details:
            setattr(opening, key, details[key])


def create_opening(
    session: Session,
    *,
    school_id: str,
    designation: str,
    discipline_group: str,
    department_id: int | None = None,
    title: str | None = None,
    closing_date: date | None = None,
    advertisement_ref: str | None = None,
    advertisement_date: date | None = None,
    eligibility_date: date | None = None,
    details: dict | None = None,
) -> JobOpening:
    """A new opening. `details` is the first value `opening_details` gives (all optional)."""
    errors = opening_errors(session, school_id=school_id, designation=designation, discipline_group=discipline_group,
                            closing_date=closing_date, advertisement_date=advertisement_date, department_id=department_id)
    if errors:
        raise IntakeError(errors)
    department = session.get(Department, department_id) if department_id is not None else None

    drive = None
    advertisement_ref = (advertisement_ref or "").strip()
    if advertisement_ref:
        drive = session.scalar(
            select(RecruitmentDrive).where(
                RecruitmentDrive.school_id == school_id,
                RecruitmentDrive.advertisement_ref == advertisement_ref,
                RecruitmentDrive.designation == designation,
            )
        )
        if drive is None:
            drive = RecruitmentDrive(
                school_id=school_id, designation=designation, advertisement_ref=advertisement_ref[:80],
                advertisement_date=advertisement_date or date.today(), closing_date=closing_date, status="OPEN",
            )
            session.add(drive)

    opening = JobOpening(
        school_id=school_id, department=department, drive=drive, designation=designation,
        discipline_group=discipline_group, title=(" ".join((title or "").split())[:200] or None),
        closing_date=closing_date, eligibility_date=eligibility_date, status="OPEN",
    )
    _set_details(opening, details)
    session.add(opening)
    session.flush()
    return opening


def update_opening(
    session: Session,
    opening: JobOpening,
    *,
    discipline_group: str,
    department_id: int | None = None,
    title: str | None = None,
    closing_date: date | None = None,
    eligibility_date: date | None = None,
    details: dict | None = None,
    actor: str = "user:hr",
    today: date | None = None,
) -> dict[str, int]:
    """Change what may be changed about an opening. Returns how many applications it sent back to be assessed again.

    The school and the post are fixed: they are what was applied for. The
    rule set may be corrected, and so may the date eligibility is counted
    on; then every assessment made under the old one no longer stands.
    Those not yet decided go back to be assessed again, their old finding
    kept as history. One HR has already decided keeps its decision, which
    was a person's and is not undone by a setting.
    """
    from backend.engine.facts import counting_date
    from backend.gate2 import DECIDED
    from backend.models import HrDecision

    today = today or date.today()
    counted_on = counting_date(opening, today)[0]

    errors: dict[str, str] = {}
    if discipline_group not in DISCIPLINE_GROUPS:
        errors["discipline_group"] = "Choose a rule set from the list."
    drive_date = opening.drive.advertisement_date if opening.drive else None
    if closing_date and drive_date and closing_date < drive_date:
        errors["closing_date"] = "The closing date is before the advertisement date."
    department = session.get(Department, department_id) if department_id is not None else None
    # The department it already has may stay even if since closed; another must be one still open.
    if department_id is not None and (department is None or department.school_id != opening.school_id
                                      or (department.closed_at is not None and department_id != opening.department_id)):
        errors["department_id"] = "Choose a department of this school, or the whole school."
    if errors:
        raise IntakeError(errors)

    _set_details(opening, details)
    rules_changed = discipline_group != opening.discipline_group
    old_rules = opening.discipline_group
    opening.discipline_group = discipline_group
    opening.department = department
    opening.title = " ".join((title or "").split())[:200] or None
    opening.closing_date = closing_date
    opening.eligibility_date = eligibility_date
    date_changed = counting_date(opening, today)[0] != counted_on
    why = (f"rule set of {opening.reference} changed from {old_rules} to {discipline_group}" if rules_changed
           else f"date eligibility is counted on changed for {opening.reference}")

    counts = {"reassess": 0, "decided": 0}
    for application in session.scalars(select(Application).where(Application.opening_id == opening.opening_id)):
        application.department_id = department.department_id if department else None
        if not (rules_changed or date_changed):
            continue
        if application.status in _ASSESSED:
            session.add(HrDecision(application_id=application.application_id, action="RETURNED", actor=actor))
            states.transition(session, application, states.EXTRACTED, actor, note=f"{why}; to be assessed again")
            session.flush()
            from backend.assessor_service import assess_when_ready

            assess_when_ready(session, application)  # under the opening's new rules or date, at once
            counts["reassess"] += 1
        elif application.status in DECIDED:
            counts["decided"] += 1
    session.flush()
    return counts


def reopen_problem(opening: JobOpening) -> str | None:
    """Why a closed opening cannot take applications again, or None if it can."""
    if opening.status == "CANCELLED":
        return "A cancelled opening cannot be reopened. Create a new opening for the post."
    if opening.school.closed_at is not None:
        return f"{opening.school.name} is closed. The university administrator must open it again first."
    if opening.department is not None and opening.department.closed_at is not None:
        return f"The department {opening.department.name} is closed. The university administrator must open it again first."
    return None


def reopen_opening(session: Session, opening: JobOpening) -> None:
    """Take applications again for an opening that was closed by hand. A closing date still applies."""
    if opening.status == "OPEN":
        return
    problem = reopen_problem(opening)
    if problem:
        raise IntakeError({"opening": problem})
    opening.status, opening.closed_at = "OPEN", None
    session.flush()


def close_opening(session: Session, opening: JobOpening) -> None:
    if opening.status == "OPEN":
        opening.status = "CLOSED"
        opening.closed_at = datetime.now(timezone.utc)
        session.flush()


def cancel_opening(session: Session, opening: JobOpening, reason: str) -> None:
    """Withdraw an opening for good: the post was withdrawn, or the opening was made by mistake.

    Unlike closing, it cannot be undone. Applications already received are
    kept as they are; telling those applicants is HR's to do.
    """
    reason = " ".join((reason or "").split())[:300]
    if opening.status == "CANCELLED":
        return
    if not reason:
        raise IntakeError({"cancel_reason": "Say why the opening is cancelled."})
    opening.status, opening.cancel_reason = "CANCELLED", reason
    opening.closed_at = opening.closed_at or datetime.now(timezone.utc)
    session.flush()


def is_accepting(opening: JobOpening, today: date | None = None) -> bool:
    if opening.status != "OPEN":
        return False
    return opening.closing_date is None or (today or date.today()) <= opening.closing_date


# --- applications ------------------------------------------------------------


@dataclass
class ApplicantForm:
    """What the applicant types. All of it is validated before anything is stored."""

    full_name: str = ""
    email: str = ""
    phone: str = ""
    state: str = ""
    category: str = ""
    differently_abled: str = ""  # "yes" / "no"
    study_leave_taken: str = ""  # "yes" / "no" / "na"
    declaration: bool = False
    # The privacy notice, on the university's own form. None where it was not shown (a Google Form).
    privacy: bool | None = None
    # Only on the university's own form (None elsewhere): the address and number typed a second time, and the
    # fuller statements (backend.form_details) as typed. `details` is what they are read into.
    details_raw: dict | None = None
    details: dict | None = None
    errors: dict[str, str] = field(default_factory=dict)

    def validate(self) -> dict[str, str]:
        e: dict[str, str] = {}
        self.full_name = " ".join(self.full_name.split())
        self.email = self.email.strip().lower()
        self.phone = " ".join(self.phone.split())
        if len(self.full_name) < 2:
            e["full_name"] = "Enter your full name."
        elif len(self.full_name) > 200:
            e["full_name"] = "The name is too long."
        if not _EMAIL_RE.match(self.email) or len(self.email) > 254:
            e["email"] = "Enter a valid email address."
        digits = len(_PHONE_DIGITS_RE.findall(self.phone))
        if not 10 <= digits <= 15 or len(self.phone) > 40:
            e["phone"] = "Enter a phone number with 10 to 15 digits."
        if self.state not in STATES:
            e["state"] = "Choose your state from the list."
        if self.category not in CATEGORIES:
            e["category"] = "Choose a category from the list."
        if self.differently_abled not in ("yes", "no"):
            e["differently_abled"] = "Answer yes or no."
        if self.study_leave_taken not in ("yes", "no", "na"):
            e["study_leave_taken"] = "Choose one of the three answers."
        if not self.declaration:
            e["declaration"] = "Please confirm the declaration."
        if self.privacy is False:
            e["privacy"] = "Please read how your information is used, and tick the box to agree."
        if self.details_raw is not None:
            from backend import form_details

            self.details, problems = form_details.parse(self.details_raw)
            e.update(problems)
        self.errors = e
        return e


def _must_have_text(filename: str, data: bytes) -> None:
    """Refuse, at the form, a file the Reader could never read: a scan, a photograph saved as PDF, a damaged file.

    Accepting it would leave the application unreadable and the applicant
    none the wiser. Checking costs nothing: it is the same text extraction the
    Reader does first, and no model is involved.
    """
    import io

    from app.resume_text import UnreadableResumeError, extract_text
    from pathlib import Path

    if Path(filename).suffix.lower() not in (".pdf", ".docx"):
        return  # the type check that follows says so in its own words
    try:
        extract_text(io.BytesIO(data), filename)
    except UnreadableResumeError:
        raise RejectedUpload("this file has no text that can be read (it looks like a scan, a photograph or a damaged file); "
                             "upload a PDF or DOCX in which the text can be selected") from None


def _new_application(session: Session, opening: JobOpening, candidate: Candidate, filename: str, data: bytes,
                     source: str, **fields) -> Application:
    digest, path = save_resume(filename, data)
    suffix = path.suffix
    base = filename.replace("\\", "/").rsplit("/", 1)[-1] or f"resume{suffix}"
    if len(base) > 255:
        base = base[: 255 - len(suffix)] + suffix
    application = Application(
        candidate=candidate, opening=opening, school_id=opening.school_id, department_id=opening.department_id,
        applied_designation=opening.designation, status=states.RECEIVED, resume_source=source,
        resume_filename=base, resume_path=str(path), resume_sha256=digest, **fields,
    )
    session.add(application)
    states.record_initial(session, application, actor="system", note=f"source={source}; opening={opening.reference}")
    session.flush()
    enqueue_read(session, application)
    return application


class AlreadyApplied(IntakeError):
    """This address has an application for this opening already. Not a mistake to correct: the caller says so plainly,
    without naming the earlier application to whoever typed the address."""

    def __init__(self, application: Application):
        super().__init__({"email": "An application from this email address has already been received for this opening."})
        self.application = application


def submit_application(session: Session, opening: JobOpening, form: ApplicantForm, filename: str, data: bytes,
                       source: str = "WEB_FORM") -> Application:
    """An applicant's own submission: through the web form, or a Google Form whose answers were checked the same way."""
    errors = form.validate()
    if not filename:  # said together with every other mistake, not only once the rest is right
        errors["resume"] = "Attach your resume as a PDF or DOCX file."
    if not is_accepting(opening):
        errors["opening"] = "This opening is no longer accepting applications."

    candidate = None
    if "email" not in errors:
        candidate = session.scalar(select(Candidate).where(Candidate.email == form.email))
        if candidate is not None:
            already = session.scalar(
                select(Application).where(
                    Application.candidate_id == candidate.candidate_id,
                    Application.opening_id == opening.opening_id,
                    Application.status != states.WITHDRAWN,
                )
            )
            if already is not None:
                form.errors = errors
                raise AlreadyApplied(already)  # whatever else was typed, there is nothing to correct
    if not errors:
        try:
            if not filename:
                raise RejectedUpload("attach your resume as a PDF or DOCX file")
            _must_have_text(filename, data)
            application = _new_application(
                session, opening, candidate or Candidate(email=form.email), filename, data, source,
                applicant_name=form.full_name, applicant_email=form.email, applicant_phone=form.phone,
                applicant_state=form.state, category=form.category,
                differently_abled=form.differently_abled == "yes",
                study_leave_taken={"yes": True, "no": False, "na": None}[form.study_leave_taken],
            )
            if form.privacy:
                application.privacy_accepted_at = datetime.now(timezone.utc)
            if form.details is not None:
                application.form_details = form.details
            from backend import emails  # emails builds on the gates, which build on this module

            emails.acknowledge(session, application)  # written here; sent by whoever called
            return application
        except RejectedUpload as exc:
            errors["resume"] = str(exc)[:1].upper() + str(exc)[1:] + "."
    form.errors = errors
    raise IntakeError(errors)


def email_application(session: Session, opening: JobOpening, filename: str, data: bytes) -> Application:
    """An application that arrived by email: a resume, and nothing else that can be relied on.

    Who sent the message says nothing certain about whose resume it is: HR
    forwards resumes, so do colleagues and agencies. So, as with a resume HR
    uploads, the applicant's name and address are read from the resume itself,
    and the sender is kept on the inbox record for a person to compare. The
    same file is not taken twice for one opening; a sender may send many.
    """
    errors: dict[str, str] = {}
    if not is_accepting(opening):
        errors["opening"] = "This opening is no longer accepting applications."
    if not errors:
        try:
            digest, _ = save_resume(filename, data)
            same_file = session.scalar(select(Application).where(
                Application.opening_id == opening.opening_id, Application.resume_sha256 == digest,
                Application.status != states.WITHDRAWN))
            if same_file is not None:
                raise RejectedUpload(f"this resume is already under this opening ({same_file.reference})")
            return _new_application(session, opening, Candidate(), filename, data, "EMAIL")
        except RejectedUpload as exc:
            errors["resume"] = str(exc)[:1].upper() + str(exc)[1:] + "."
    raise IntakeError(errors)


# An application may be moved until HR has decided it.
MOVABLE: frozenset[str] = frozenset({
    states.RECEIVED, states.PENDING_REVIEW, states.EXTRACTED, states.FAILED,
    states.SHORTLISTED, states.RE_CATEGORISED, states.NOT_ELIGIBLE, states.MANUAL_REVIEW,
})
_ASSESSED: frozenset[str] = frozenset({states.SHORTLISTED, states.RE_CATEGORISED, states.NOT_ELIGIBLE, states.MANUAL_REVIEW})


def move_application(session: Session, application: Application, target: JobOpening, actor: str = "user:hr") -> None:
    """Put an application under another opening (it was filed against the wrong post).

    The post, school, department and rule set all come from the opening, so
    they change with it and nothing is read again. An assessment made under
    the old opening no longer applies: the application goes back to be
    assessed under the new one, and the old finding is kept as history.
    """
    from backend.models import HrDecision, ReviewEdit

    if application.status not in MOVABLE:
        raise IntakeError({"opening": f"An application that is {states.in_words(application.status)} cannot be moved."})
    if target.opening_id == application.opening_id:
        raise IntakeError({"opening": "The application is already under that opening."})
    if target.status != "OPEN":
        raise IntakeError({"opening": f"{target.reference} is closed."})
    clash = session.scalar(
        select(Application).where(
            Application.opening_id == target.opening_id, Application.status != states.WITHDRAWN,
            (Application.candidate_id == application.candidate_id) | (Application.resume_sha256 == application.resume_sha256),
        )
    )
    if clash is not None:
        raise IntakeError({"opening": f"{target.reference} already has this candidate or this resume ({clash.reference})."})

    old = application.opening
    session.add(ReviewEdit(application_id=application.application_id, field="opening", action="MOVED",
                           old_value=old.reference if old else None, new_value=target.reference, actor=actor))
    application.opening = target
    application.school_id, application.department_id = target.school_id, target.department_id
    application.applied_designation = target.designation
    if application.status in _ASSESSED:
        session.add(HrDecision(application_id=application.application_id, action="RETURNED", actor=actor))
        states.transition(session, application, states.EXTRACTED, actor, note=f"moved to {target.reference}; to be assessed again")
    session.flush()
    from backend.assessor_service import assess_when_ready

    assess_when_ready(session, application)  # under the new opening's rules, at once


def move_all(session: Session, source: JobOpening, target: JobOpening, actor: str = "user:hr") -> tuple[int, list[str]]:
    """Move every application of `source` that can be moved. Returns (how many moved, why the rest stayed)."""
    moved, stayed = 0, []
    rows = session.scalars(
        select(Application).where(Application.opening_id == source.opening_id).order_by(Application.application_id)
    ).all()
    for application in rows:
        try:
            move_application(session, application, target, actor)
            moved += 1
        except IntakeError as exc:
            stayed.append(f"{application.reference}: {exc.errors['opening']}")
    return moved, stayed


@dataclass
class UploadOutcome:
    filename: str
    application: Application | None = None
    problem: str | None = None


def hr_upload(session: Session, opening: JobOpening, files: list[tuple[str, bytes]]) -> list[UploadOutcome]:
    """Resumes HR already holds, added to an opening one or many at a time.

    There is no form, so category, state and study leave stay empty until a
    person supplies them. A file that cannot be accepted is reported and the
    rest of the batch still goes in. The same file twice for one opening is
    reported as a duplicate, not stored twice.
    """
    outcomes: list[UploadOutcome] = []
    for filename, data in files:
        try:
            digest, _ = save_resume(filename, data)
        except RejectedUpload as exc:
            outcomes.append(UploadOutcome(filename, problem=str(exc)))
            continue
        existing = session.scalar(
            select(Application).where(
                Application.opening_id == opening.opening_id,
                Application.resume_sha256 == digest,
                Application.status != states.WITHDRAWN,
            )
        )
        if existing is not None:
            outcomes.append(UploadOutcome(filename, problem=f"already uploaded for this opening ({existing.reference})"))
            continue
        application = _new_application(session, opening, Candidate(), filename, data, "MANUAL_UPLOAD")
        outcomes.append(UploadOutcome(filename, application=application))
    return outcomes
