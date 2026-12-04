"""The candidate's own side (gap review, 2026-11-26): a private link instead of an account.

Each application has a link only its candidate is given: a signed code made
from the application's number and a random value kept with it. It cannot be
guessed, and changing the random value cancels every copy given out before.
The link opens a page that says where the application stands, saying only
what HR has already sent the candidate (never ahead of a letter); lets the
candidate withdraw; and lets them answer an interview invitation.

The key that signs the links is APPLICANT_LINK_KEY when set; otherwise a
random key kept in a file beside the stored resumes, made on first use.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import emails, gate1, gate2, settings, states
from backend.models import Application, EmailDraft

ACTOR = "candidate:self"
LINK = "LINK"  # the kind of the email that sends a lost link again
ATTENDING, DECLINED = "ATTENDING", "DECLINED"
RESEND_GAP = timedelta(minutes=10)  # the link is sent again at most once in this time


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


class ApplicantError(Exception):
    """The step cannot be taken. The message is for the candidate."""


# --- the link ---------------------------------------------------------------------------


def _key() -> bytes:
    given = os.environ.get("APPLICANT_LINK_KEY", "").strip()
    if given:
        return given.encode()
    path = Path(settings.STORAGE_DIR).parent / "applicant_link.key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32), encoding="ascii")
    return path.read_text(encoding="ascii").strip().encode()


def _sign(application_id: int, nonce: str) -> str:
    return hmac.new(_key(), f"applicant:{application_id}:{nonce}".encode(), hashlib.sha256).hexdigest()[:40]


def token(session: Session, application: Application) -> str:
    if not application.link_nonce:
        application.link_nonce = secrets.token_hex(16)
        session.flush()
    return f"{application.application_id}-{_sign(application.application_id, application.link_nonce)}"


def path(session: Session, application: Application) -> str:
    return "/my/" + token(session, application)


def full_link(session: Session, application: Application) -> str:
    """The whole link, for an email: the site's public address (PUBLIC_BASE_URL), else the one it runs at here."""
    return (settings.PUBLIC_BASE_URL or settings.LOCAL_BASE_URL) + path(session, application)


def find(session: Session, code: str) -> Application | None:
    """The application a link names, or None. A wrong or cancelled link finds nothing."""
    number, _, signature = (code or "").partition("-")
    if not number.isdigit() or len(signature) != 40:
        return None
    application = session.get(Application, int(number))
    if application is None or not application.link_nonce:
        return None
    return application if hmac.compare_digest(signature, _sign(application.application_id, application.link_nonce)) else None


# --- what the candidate has been told ------------------------------------------------------------


def _sent(session: Session, application: Application, kind: str) -> EmailDraft | None:
    """The latest letter of this kind that has gone to the candidate."""
    return session.scalars(select(EmailDraft).where(EmailDraft.application_id == application.application_id,
                                                    EmailDraft.kind == kind, EmailDraft.status == "SENT")
                           .order_by(EmailDraft.draft_id.desc()).limit(1)).first()


def view(session: Session, application: Application, now: datetime | None = None) -> dict:
    """Where the application stands, as the candidate may be told it: a headline, a sentence, and what they may do."""
    from backend import interviews

    now = now or datetime.now(timezone.utc)
    status = application.status
    out = {"headline": "Received", "text": "Your application has been received and is being examined. You will be told "
           "the outcome by email.", "tone": "purple", "interview": None, "can_reply": False, "offer": None, "can_answer_offer": False,
           "can_withdraw": states.WITHDRAWN in states.ALLOWED.get(status, frozenset()) and status != states.NEEDS_JOB_MATCH}
    if status == states.WITHDRAWN:
        withdrawn = application.transitions[-1].occurred_at if application.transitions else None
        return {**out, "headline": "Withdrawn", "tone": "", "can_withdraw": False,
                "text": "This application was withdrawn" + (f" on {interviews.as_utc(withdrawn).astimezone():%d-%m-%Y}" if withdrawn else "")
                + ". It is no longer being considered."}
    if status == states.FAILED:
        return {**out, "headline": "Your resume could not be read", "tone": "amber",
                "text": "The resume file you sent could not be read. Please email a copy saved from a word processor "
                        "(not a scan or photograph), quoting your reference."}

    decision_sent = _sent(session, application, emails.DECISION)
    decided = gate2.final_decision(session, application)
    if decision_sent is not None and decided is not None and decided.final_outcome != "SHORTLISTED":
        return {**out, "headline": "Not short-listed", "tone": "", "can_withdraw": False,
                "text": f"We wrote to you on {interviews.as_utc(decision_sent.sent_at).astimezone():%d-%m-%Y} with the "
                        "outcome of the screening and the reasons."}

    result_sent = emails.active_draft(session, application.application_id, emails.RESULT)
    result_sent = result_sent if result_sent is not None and result_sent.status == "SENT" else None
    if status == states.SELECTED and _sent(session, application, emails.OFFER) is not None:
        from backend import offers

        offer = offers.current(session, application.application_id)
        letter = emails.active_draft(session, application.application_id, emails.OFFER)
        if letter is None or letter.status != "SENT":  # HR changed the offer after sending it: the new one is not yet out
            return {**out, "headline": "Offer of appointment", "tone": "green",
                    "text": "The offer of appointment is being revised. The revised offer will be sent to you by email."}
        if offer is not None:
            if offer.reply == offers.ACCEPTED:
                return {**out, "headline": "Offer accepted", "tone": "green", "offer": offer, "can_withdraw": False,
                        "text": f"You accepted the offer of appointment. Your date of joining is {offer.joining_date:%d-%m-%Y}."}
            if offer.reply == offers.DECLINED:
                return {**out, "headline": "Offer declined", "tone": "", "offer": offer, "can_withdraw": False,
                        "text": "You declined the offer of appointment."}
            return {**out, "headline": "Offer of appointment", "tone": "green", "offer": offer,
                    "can_answer_offer": now.date() <= offer.answer_by,
                    "text": f"You are offered appointment. Please answer by {offer.answer_by:%d-%m-%Y}."}
    if result_sent is not None and status in interviews.RESULTS:
        words = {states.SELECTED: ("Selected", "green", "You have been selected. The letter of appointment will follow."),
                 states.WAITLISTED: ("On the waiting list", "amber", "You are on the waiting list. If a post becomes "
                                     "available, we will write to you."),
                 states.NOT_SELECTED: ("Not selected", "", "We wrote to you with the result of the interview.")}[status]
        return {**out, "headline": words[0], "tone": words[1], "text": words[2],
                "can_withdraw": out["can_withdraw"] and status != states.NOT_SELECTED}
    if _sent(session, application, emails.RESULT) is not None:  # an earlier result went: only "waitlisted" can change
        return {**out, "headline": "On the waiting list", "tone": "amber",
                "text": "You are on the waiting list. If a post becomes available, we will write to you."}

    interview = interviews.current_interview(session, application.application_id)
    invitation = emails.active_draft(session, application.application_id, emails.INVITATION)
    if (interview is not None and invitation is not None and invitation.status == "SENT"
            and interviews.as_utc(invitation.created_at) >= interviews.as_utc(interview.created_at)):
        if interview.status == interviews.ABSENT:
            return {**out, "headline": "Interview missed", "tone": "amber",
                    "text": "You were invited to an interview and did not attend. HR will write to you."}
        upcoming = interviews.as_utc(interview.scheduled_at) > now
        # Past the time, nothing says the interview took place (nobody records attendance): say only what is known.
        return {**out, "headline": "Interview" if upcoming else "Interview time passed", "tone": "green",
                "text": "You are invited to an interview." if upcoming else "The interview time has passed. The result will be sent to you by email.",
                "interview": interview, "can_reply": upcoming and interviews.current_result(session, application.application_id) is None}
    if decision_sent is not None or invitation is not None and invitation.status == "SENT":
        return {**out, "headline": "Short-listed for interview", "tone": "green",
                "text": "You have been short-listed for interview. The date, time and place will be sent to you."}
    return out


# --- what the candidate may do ----------------------------------------------------------------------


def withdraw(session: Session, application: Application) -> None:
    if not view(session, application)["can_withdraw"]:
        raise ApplicantError("This application can no longer be withdrawn here. Please write to us, quoting your reference.")
    gate1.withdraw(session, application, ACTOR, note="withdrawn by the candidate")


def reply(session: Session, application: Application, attending: bool, note: str = "") -> None:
    shown = view(session, application)
    if not shown["can_reply"]:
        raise ApplicantError("There is no interview to answer for now.")
    note = " ".join((note or "").split())[:300]
    if not attending and not note:
        raise ApplicantError("Please say why you cannot attend, and when you could, so HR can arrange another time.")
    interview = shown["interview"]
    interview.candidate_reply = ATTENDING if attending else DECLINED
    interview.reply_note = note or None
    interview.replied_at = datetime.now(timezone.utc)
    session.flush()


def send_link_again(session: Session, reference: str, address: str, transport=None, base: str = "") -> bool:
    """Email the link again to the address on the application, if the reference and the address match one.

    Says nothing either way to the person asking, so the page cannot be used to
    find out who applied. Returns whether a letter went (for the tests and the log).
    `base` is the address the request came to, for when the site has no public address set (PUBLIC_BASE_URL).
    """
    reference, address = (reference or "").strip().upper(), (address or "").strip().lower()
    number = reference.removeprefix("APP-")
    if not number.isdigit():
        return False
    application = session.get(Application, int(number))
    if application is None:
        return False
    _, on_record = emails._name_and_address(session, application)
    if not on_record or on_record.strip().lower() != address or (transport is None and not emails.mail_is_configured()):
        return False
    recent = session.scalars(select(EmailDraft).where(EmailDraft.application_id == application.application_id,
                                                      EmailDraft.kind == LINK).order_by(EmailDraft.draft_id.desc()).limit(1)).first()
    if recent is not None and datetime.now(timezone.utc) - _aware(recent.created_at) < RESEND_GAP:
        return False  # the page cannot be used to fill someone's mailbox
    link = full_link(session, application) or base.rstrip("/") + path(session, application)
    name, _ = emails._name_and_address(session, application)
    body = (f"{'Dear ' + name if name else 'Dear Applicant'},\n\nYou asked for the link to your application {application.reference}. "
            f"It shows where your application stands, and lets you answer an interview invitation or withdraw:\n\n  {link}\n\n"
            "Keep it to yourself: anyone with the link can see your application. If you did not ask for it, you need do nothing.\n\n"
            f"Yours sincerely,\nHuman Resources\n{settings.INSTITUTION_NAME}\n")
    draft = EmailDraft(application_id=application.application_id, kind=LINK, to_address=on_record,
                       subject=f"Your application {application.reference}: your link", body=body, status="APPROVED",
                       drafted_by="template", approved_by=emails.SYSTEM, approved_at=datetime.now(timezone.utc))
    session.add(draft)
    session.flush()
    try:
        emails.send(session, draft, transport, emails.SYSTEM)
    except emails.DraftError:
        return False
    return True


# --- asking a candidate who did not apply on the form for its statements -------------------------------------------


def can_be_asked(application: Application) -> bool:
    """An application with no statements (by email, Google Form or HR upload), still being considered."""
    return application.form_details is None and application.status not in (states.WITHDRAWN, states.NOT_SELECTED,
                                                                              states.NEEDS_JOB_MATCH)


def not_yet_asked(session: Session, opening_id: int) -> list[Application]:
    """The opening's applications without the form's statements that have not been asked for them yet."""
    return [a for a in session.scalars(select(Application).where(Application.opening_id == opening_id)
                                       .order_by(Application.application_id))
            if can_be_asked(a) and a.details_requested_at is None]


def ask_all_for_details(session: Session, opening_id: int, base: str) -> list[EmailDraft]:
    """One "Request for details" draft for each of them (asked in testing, 2026-12-02). Nothing is sent here."""
    return [ask_for_details(session, a, base) for a in not_yet_asked(session, opening_id)]


def ask_for_details(session: Session, application: Application, base: str) -> EmailDraft:
    """Mark the application as asked, and draft the letter with the private link for a person to approve."""
    from backend.interviews import _draft, _greeting

    if not can_be_asked(application):
        raise ApplicantError("This application already has the statements, or is no longer being considered.")
    application.details_requested_at = datetime.now(timezone.utc)
    link = full_link(session, application) or base.rstrip("/") + path(session, application)
    body = (f"{_greeting(session, application)}\n\nThank you for your application ({application.reference}). To complete it, "
            "please give us your education, Ph.D., NET/SET and the posts you have held, at your own private link:"
            f"\n\n  {link}\n\nKeep the link to yourself: anyone "
            "with it can see your application.\n\n"
            f"Yours sincerely,\nHuman Resources\n{settings.INSTITUTION_NAME}\n")
    session.flush()
    return _draft(session, application, emails.REQUEST, f"Your application {application.reference}: your details", body)


def details_wanted(application: Application) -> bool:
    return application.details_requested_at is not None and can_be_asked(application)


_READ_PHD = {"COMPLETED": "AWARDED", "THESIS_SUBMITTED": "SUBMITTED", "REGISTERED": "PURSUING", "PURSUING": "PURSUING"}
_READ_NET = {"NET": "NET", "SET": "SET", "SLET": "SLET"}


def details_from_resume(session: Session, application: Application) -> dict[str, str]:
    """The details form's boxes, filled from what was read from this application's resume (asked in testing,
    2026-12-04), for the candidate to check, correct and complete. What the resume does not settle stays empty:
    no Ph.D. found is not "No Ph.D.", and NET/SET not mentioned is not "No"; the candidate answers those."""
    from backend.form_details import POST_ROWS
    from backend.models import CandidateExperience, CandidateQualification

    raw: dict[str, str] = {}
    rows = session.scalars(select(CandidateQualification).where(
        CandidateQualification.application_id == application.application_id)).all()

    def latest(level: str):
        found = [q for q in rows if (q.degree_level or "").upper() == level]
        return max(found, key=lambda q: q.year_of_completion or 0) if found else None

    def where(q) -> str:
        return ", ".join(p for p in (q.college_name, q.university_name) if p)

    for level, key in (("UG", "ug"), ("PG", "pg")):
        q = latest(level)
        if q is None:
            continue
        raw.update({f"{key}_degree": q.degree or "", f"{key}_subject": q.discipline or "", f"{key}_institution": where(q),
                    f"{key}_year": str(q.year_of_completion or "")})
        if q.cgpa is not None:
            raw.update({f"{key}_marks_kind": "CGPA", f"{key}_marks": f"{q.cgpa:g}"})
            if 5 < q.cgpa <= 10:  # out of 10, as nearly always; a 3.6 may be out of 4 or of 10, so they choose
                raw[f"{key}_scale"] = "10"
        elif q.marks_pct is not None:
            raw.update({f"{key}_marks_kind": "PERCENT", f"{key}_marks": f"{q.marks_pct:g}"})

    phd = latest("PHD")
    read = application.extracted
    status = _READ_PHD.get(phd.phd_status if phd is not None else (read.phd_status if read else "") or "")
    if status:
        raw["phd_status"] = status
        if phd is not None and status in ("AWARDED", "SUBMITTED"):
            raw.update({"phd_subject": phd.discipline or "", "phd_institution": where(phd),
                        "phd_year": str(phd.year_of_completion or "")})
    exam = _READ_NET.get((read.net_set_status if read else "") or "")
    if exam:
        raw.update({"net_cleared": "yes", "net_exam": exam})

    def month(stated: str | None) -> str:
        return stated[:7] if stated and len(stated) >= 7 and stated[4] == "-" else ""  # "2021-08"; a bare year is left

    posts = session.scalars(select(CandidateExperience).where(
        CandidateExperience.application_id == application.application_id)).all()
    posts = sorted(posts, key=lambda x: (x.is_current, x.start_stated or ""), reverse=True)[:POST_ROWS]
    for n, x in enumerate(posts, start=1):
        raw.update({f"exp{n}_institution": x.employer_name or "", f"exp{n}_post": x.designation_held or "",
                    f"exp{n}_from": month(x.start_stated), f"exp{n}_to": "" if x.is_current else month(x.end_stated)})
        if x.is_current:
            raw[f"exp{n}_current"] = "yes"
    return {k: v for k, v in raw.items() if v}


def give_details(session: Session, application: Application, raw: dict[str, str]) -> dict[str, str]:
    """The statements the candidate gives on their page. Returns the problems; empty when saved."""
    from backend import form_details

    if not details_wanted(application):
        return {"details": "Nothing is asked of you here now."}
    record, errors = form_details.parse(raw)
    if errors:
        return errors
    application.form_details = record
    session.flush()
    return {}
