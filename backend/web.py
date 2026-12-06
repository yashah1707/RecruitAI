"""The web pages: HR's openings and uploads, and the public application form.

Server-rendered, no JavaScript needed. Templates escape everything they print.

Every HR page needs a signed-in account, and `current_user` checks each
request against what that account is granted (backend/access.py). The
application form under /apply is public.
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.routing import Match
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.result_cache import ResultCache
from backend import (
    access, assessor_service, emails, gate1, gate2, highlights, inbox, intake, interviews, jobs, messages, policy, reporting,
    settings, states, storage, views,
)
from backend import applicant, crosscheck, offers
from backend import schools as school_admin
from backend.access import Principal
from backend.logging_setup import describe_error, safe_path
from backend.db import get_session, get_session_factory
from backend.deps import get_cache, get_provider
from backend.engine.facts import counting_date
from backend.reader_service import missing_form_answers
from backend.models import (
    Application,
    CandidateAchievement,
    CandidateEvent,
    CandidateExperience,
    CandidateGuidance,
    CandidateMembership,
    CandidatePublication,
    CandidateResearchProfile,
    CandidateSkill,
    CandidateSubjectTaught,
    EmailDraft,
    HighlightNorm,
    HrDecision,
    InboxMessage,
    CandidatePersonalDetails,
    CandidateQualification,
    Department,
    Job,
    JobOpening,
    School,
    UniversityPolicyRule,
    User,
)
from llm.interface import LLMProvider

logger = logging.getLogger("recruitai.web")

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))


def _date(value) -> str:
    """The house date convention, DD-MM-YYYY (see app/excel_writer.py)."""
    if isinstance(value, str):  # a date kept as text in stored working, e.g. "2026-10-08"
        try:
            value = date.fromisoformat(value)
        except ValueError:
            return value
    if isinstance(value, datetime):
        # Stored in UTC; shown in the server's local time, which is what the
        # person reading the page means by "received at".
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone().strftime("%d-%m-%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d-%m-%Y")
    return ""


def _why_unreadable(note: str | None) -> str:
    """The audit note for a failed read, as a sentence for HR.

    "unreadable: scanned or image-only, review manually (pymupdf: ...)" keeps
    its reason and loses the prefix and the library detail.
    """
    text = (note or "").strip()
    if text.startswith("unreadable:"):
        text = text[len("unreadable:"):].split(" (")[0].strip()
        return text[:1].upper() + text[1:] if text else "The file could not be read"
    if text.startswith("reader_error:"):
        return "The language model is not configured correctly (" + text.split(":", 1)[1].strip() + ")"
    return text or "The file could not be read"


def _as_stated(text: str | None) -> str:
    """A date kept as the resume states it ("2019", "2019-07", "2019-07-15"), shown in the house order: 2019, 07-2019, 15-07-2019."""
    parts = (text or "").split("-")
    return "-".join(reversed(parts)) if all(part.isdigit() for part in parts) and len(parts[0]) == 4 else (text or "")


def _asset(name: str) -> str:
    """The address of a static file, changing whenever the file does, so a browser never goes on using an old stylesheet."""
    try:
        stamp = int((Path(__file__).resolve().parent / "static" / name).stat().st_mtime)
    except OSError:
        stamp = 0
    return f"/static/{name}?v={stamp}"


templates.env.globals["asset"] = _asset
templates.env.filters["as_stated"] = _as_stated
templates.env.filters["ddmmyyyy"] = _date
templates.env.filters["why_unreadable"] = _why_unreadable
templates.env.globals.update(DESIGNATIONS=intake.DESIGNATIONS, DISCIPLINE_GROUPS=intake.DISCIPLINE_GROUPS,
                             RESERVABLE=intake.RESERVABLE, reserved_in_words=intake.reserved_in_words)

STATE_LABELS = {
    states.RECEIVED: "Received, waiting to be read",
    states.PARSING: "Being read",
    states.EXTRACTED: "Read",
    states.PENDING_REVIEW: "Read, needs a person to check fields",
    states.FAILED: "Could not be read",
    states.NEEDS_JOB_MATCH: "No matching opening",
    states.WITHDRAWN: "Withdrawn",
    states.SHORTLISTED: "Assessed: meets the minimum qualifications for the post applied for",
    states.RE_CATEGORISED: "Assessed: meets the minimum qualifications for a lower post",
    states.NOT_ELIGIBLE: "Assessed: does not meet the minimum qualifications",
    states.MANUAL_REVIEW: "Assessed: needs a person to decide",
    states.ASSESSED: "Being assessed",
    states.HR_APPROVED: "Decided by HR",
    states.CONTACTED: "Decided by HR; candidate informed",
    states.INTERVIEW_SCHEDULED: "Interview scheduled",
    states.SELECTED: "Selected after interview",
    states.WAITLISTED: "Waitlisted after interview",
    states.NOT_SELECTED: "Not selected after interview",
}
templates.env.globals["STATE_LABELS"] = STATE_LABELS
from backend import form_details as _form_details  # noqa: E402

templates.env.globals["FD"] = _form_details
# A stored time as a date-and-time box shows it, in this server's local time.
templates.env.filters["as_input"] = lambda value: interviews.as_utc(value).astimezone().strftime("%Y-%m-%dT%H:%M") if value else ""


def _parse_date(text: str | None, field: str, errors: dict[str, str]) -> date | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        errors[field] = "Enter a valid date."
        return None


_RESERVED_FIELDS = {"SC": "reserved_sc", "ST": "reserved_st", "OBC-NCL": "reserved_obc", "EWS": "reserved_ews", "PwD": "reserved_pwd"}


class _OpeningDetailsForm:
    """The optional details on the new-opening and edit forms, all as typed."""

    def __init__(self, description: str = Form(""), specialisation: str = Form(""), pay_level: str = Form(""),
                 requirements: str = Form(""), posts: str = Form(""), reserved_sc: str = Form(""), reserved_st: str = Form(""),
                 reserved_obc: str = Form(""), reserved_ews: str = Form(""), reserved_pwd: str = Form("")) -> None:
        self.typed = {"description": description, "specialisation": specialisation, "pay_level": pay_level,
                      "requirements": requirements, "posts": posts, "reserved_sc": reserved_sc, "reserved_st": reserved_st,
                      "reserved_obc": reserved_obc, "reserved_ews": reserved_ews, "reserved_pwd": reserved_pwd}

    def read(self, errors: dict[str, str]) -> dict:
        values, problems = intake.opening_details(
            description=self.typed["description"], specialisation=self.typed["specialisation"],
            pay_level=self.typed["pay_level"], requirements=self.typed["requirements"], posts=self.typed["posts"],
            reserved={c: self.typed[f] for c, f in _RESERVED_FIELDS.items()})
        errors.update(problems)
        return values


def _details_as_typed(o: JobOpening) -> dict[str, str]:
    """An opening's details as the edit form shows them."""
    reserved = o.reserved_posts or {}
    return {"description": o.description or "", "specialisation": o.specialisation or "", "pay_level": o.pay_level or "",
            "requirements": o.requirements or "", "posts": str(o.posts) if o.posts else "",
            **{f: str(reserved[c]) if reserved.get(c) else "" for c, f in _RESERVED_FIELDS.items()}}


def _department_choice(text: str, errors: dict[str, str]) -> int | None:
    text = (text or "").strip()
    if not text:
        return None
    if not text.isdigit():
        errors["department_id"] = "Choose a department from the list, or the whole school."
        return None
    return int(text)


# --- a refused form is answered with a redirect ---------------------------------
#
# A page drawn as the direct answer to a submitted form cannot be refreshed or gone back to: the browser
# asks to send the form again ("Confirm Form Resubmission"). So a refused form sends the browser back to
# the form's own address, and what was typed and what was wrong wait here, on the server, to be read once
# by that page. Kept in memory for five minutes: nothing is lost if it is, the form is simply empty again.

_CARRY = "recruitai_form"
_CARRY_SECONDS = 300
_carried_over: dict[str, tuple[float, dict]] = {}


def _told(path: str, text: str, *, failed: bool = False, anchor: str = "") -> RedirectResponse:
    """Back to a page with a message; a refusal is marked so the page shows it as one (red), not as a success."""
    path, _, fragment = path.partition("#")
    anchor = anchor or (f"#{fragment}" if fragment else "")
    join = "&" if "?" in path else "?"
    return RedirectResponse(f"{path}{join}{'failed=1&' if failed else ''}msg={quote(text)}{anchor}", status_code=303)


def _back_to(url: str, kind: str, **data) -> RedirectResponse:
    now = time.monotonic()
    for old in [k for k, (at, _) in _carried_over.items() if now - at > _CARRY_SECONDS]:
        _carried_over.pop(old, None)
    token = secrets.token_urlsafe(16)
    _carried_over[token] = (now, {"kind": kind, **data})
    response = RedirectResponse(url, status_code=303)
    response.set_cookie(_CARRY, token, max_age=_CARRY_SECONDS, httponly=True, samesite="lax", path="/")
    return response


def _carried(request: Request, kind: str) -> dict:
    """What a refused form left for this page, if anything. Read once; another page's leftovers are not taken."""
    token = request.cookies.get(_CARRY)
    at, data = _carried_over.get(token, (0.0, {})) if token else (0.0, {})
    if data.get("kind") != kind or time.monotonic() - at > _CARRY_SECONDS:
        return {}
    _carried_over.pop(token, None)
    return data


def _same_origin(request: Request) -> None:
    """A form posted from another site is refused. (The cookie is also SameSite=Lax, which stops most of these.)"""
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD") and origin and urlparse(origin).netloc != request.headers.get("host"):
        raise access.Forbidden("This request came from another site.")


def current_user(request: Request, session: Session = Depends(get_session)) -> Principal:
    """The signed-in person, already checked against what this address needs (backend.access.authorise)."""
    _same_origin(request)
    account = access.user_for_token(session, request.cookies.get(access.COOKIE))
    if account is None:
        raise access.NotSignedIn() if access.any_account(session) else access.NotSetUp()
    principal = access.principal_of(account)
    request.state.user = principal
    request.state.forced = account.must_change_password  # nothing else is offered until the password is changed
    if principal.is_admin:
        request.state.inbox_waiting = len(inbox.waiting(session))  # shown beside "Inbox" in the menu on every page
    route = getattr(request.scope.get("route"), "path", request.url.path)
    if account.must_change_password and not route.startswith("/account/"):
        raise access.MustChangePassword()
    access.authorise(session, principal, request.method, route, request.path_params)
    return principal


def _signed_in(request: Request) -> Principal | None:
    return getattr(request.state, "user", None)


def _rights(request: Request, target: JobOpening | Application) -> dict[str, bool]:
    """What the signed-in account may do to an opening or an application, so a page offers only that.

    The pages hide what is not allowed; `access.authorise` is what refuses it.
    """
    user = _signed_in(request)
    scope = access.scope_of(target)
    return {"can_edit": user is not None and user.may(access.VIEW_EDIT, *scope),
            "can_approve": user is not None and user.may(access.APPROVE, *scope)}


def _move_targets(session: Session, user: Principal | None, exclude_id: int | None) -> list[JobOpening]:
    """Open openings an application may be moved to: only those this person may change."""
    return [o for o in session.scalars(select(JobOpening).order_by(JobOpening.opening_id.desc()))
            if o.status == "OPEN" and o.opening_id != exclude_id
            and (user is None or user.may(access.VIEW_EDIT, o.school_id, o.department_id))]


def _target_opening(session: Session, user: Principal, opening_id: int) -> JobOpening | None:
    """An opening named as the destination of a move; None if it does not exist or is not this person's to change."""
    target = session.get(JobOpening, opening_id)
    return target if target is not None and user.may(access.VIEW_EDIT, target.school_id, target.department_id) else None


def _schools_for(session: Session, user: Principal) -> list[School]:
    allowed = user.schools_for_openings()
    return [x for x in school_admin.open_schools(session) if allowed is None or x.school_id in allowed]


def _opening_or_404(session: Session, opening_id: int) -> JobOpening:
    opening = session.get(JobOpening, opening_id)
    if opening is None:
        raise HTTPException(status_code=404, detail="opening not found")
    return opening


def _applications(session: Session, opening_id: int) -> list[dict]:
    rows = session.scalars(
        select(Application).where(Application.opening_id == opening_id).order_by(Application.application_id)
    ).all()
    out = []
    for a in rows:
        personal = session.get(CandidatePersonalDetails, a.candidate_id)
        failed_note = a.transitions[-1].note if a.status == states.FAILED and a.transitions else None
        evaluation = assessor_service.latest_evaluation(session, a.application_id)
        out.append({
            "a": a,
            "name": a.applicant_name or (personal.full_name if personal else None),
            "failed_note": failed_note,
            "v": evaluation if a.status in gate2.AWAITING_HR or a.status in gate2.DECIDED else None,
            "decided": gate2.final_decision(session, a),
            "policy": policy.summary((evaluation.details or {}).get("policy")) if evaluation is not None else "",
            "differences": len(crosscheck.differences(a)),
        })
    return out


# --- HR ----------------------------------------------------------------------


@router.get("/", response_class=HTMLResponse)
def home_page(request: Request, msg: str = "", user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Home, every staff account's first page: what is waiting for this person, and the openings in use (backend.home)."""
    from backend import home

    mine = _my_openings(session, user)
    in_use = home.open_openings(mine)
    counts: dict[int, int] = {}
    for (opening_id,) in session.execute(select(Application.opening_id).where(Application.opening_id.in_([o.opening_id for o in in_use]))):
        counts[opening_id] = counts.get(opening_id, 0) + 1
    return templates.TemplateResponse(request, "home.html", {
        "todo": home.elsewhere(session, user) + home.waiting(session, user, mine), "openings": in_use, "counts": counts,
        "accepting": {o.opening_id: intake.is_accepting(o) for o in in_use}, "can_open": bool(_schools_for(session, user)),
        "today": date.today(), "msg": msg,
    })


@router.get("/hr/openings", response_class=HTMLResponse)
def hr_home(request: Request, msg: str = "", user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """The list of openings this account may see, with the reading queue and what needs attention."""
    openings = session.scalars(select(JobOpening).where(access.opening_filter(user)).order_by(JobOpening.opening_id.desc())).all()
    mine = {o.opening_id for o in openings}
    counts: dict[int, dict[str, int]] = {}
    for opening_id, status in session.execute(select(Application.opening_id, Application.status)):
        if opening_id not in mine:
            continue
        bucket = counts.setdefault(opening_id, {})
        bucket[status] = bucket.get(status, 0) + 1
        bucket["total"] = bucket.get("total", 0) + 1

    attention = [a for a in session.scalars(
        select(Application)
        .where((Application.status == states.FAILED) | (Application.possible_duplicate_candidate_id.is_not(None)))
        .order_by(Application.application_id.desc())
    ) if a.opening_id in mine or (a.opening_id is None and user.is_admin)]
    # A job that stopped retrying is not tied to one school's page; administrators deal with those.
    stuck = session.scalars(select(Job).where(Job.status == jobs.FAILED).order_by(Job.job_id.desc())).all() if user.is_admin else []
    return templates.TemplateResponse(request, "hr_home.html", {
        "openings": openings, "counts": counts, "attention": attention, "stuck": stuck, "msg": msg,
        "queue": jobs.queue_summary(session), "due": jobs.due_count(session),
        "inbox_waiting": len(inbox.waiting(session)) if user.is_admin else 0, "inbox_configured": inbox.inbox_is_configured(),
        "can_open": bool(_schools_for(session, user)), "can_read": user.may_anywhere(access.VIEW_EDIT),
        "accepting": {o.opening_id: intake.is_accepting(o) for o in openings},
        "reading": _run_lock.locked(), "last_run": last_run,
        "letters": {o: emails.waiting_in_words(c) for o, c in emails.waiting_for_approval(session).items() if o in mine},
        "approvable": {o.opening_id for o in openings if user.may(access.APPROVE, o.school_id, o.department_id)},
    })


@router.get("/hr/openings/new", response_class=HTMLResponse)
def opening_form(request: Request, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    schools = _schools_for(session, user)
    if not schools:
        raise access.Forbidden("Your account is not granted a whole school to edit, so it cannot create an opening.")
    refused = _carried(request, "opening_new")
    return templates.TemplateResponse(request, "opening_new.html", {
        "schools": schools, "errors": refused.get("errors", {}), "v": refused.get("v", {}),
        "suggested": {s.school_id: intake.suggested_discipline_group(s) for s in schools},
        "RESERVED_FIELDS": _RESERVED_FIELDS,
    })


@router.post("/hr/openings", response_class=HTMLResponse)
def opening_create(
    request: Request,
    school_id: str = Form(""),
    designation: str = Form(""),
    discipline_group: str = Form(""),
    department_id: str = Form(""),
    title: str = Form(""),
    closing_date: str = Form(""),
    advertisement_ref: str = Form(""),
    advertisement_date: str = Form(""),
    eligibility_date: str = Form(""),
    more: _OpeningDetailsForm = Depends(),
    user: Principal = Depends(current_user), session: Session = Depends(get_session),
):
    errors: dict[str, str] = {}
    closing = _parse_date(closing_date, "closing_date", errors)
    advertised = _parse_date(advertisement_date, "advertisement_date", errors)
    counted_on = _parse_date(eligibility_date, "eligibility_date", errors)
    department = _department_choice(department_id, errors)
    details = more.read(errors)
    opening = None
    schools = _schools_for(session, user)
    # Every mistake at once: the opening's own checks, then whether this account may open posts in the school.
    errors = {**intake.opening_errors(session, school_id=school_id, designation=designation, discipline_group=discipline_group,
                                      closing_date=closing, advertisement_date=advertised, department_id=department), **errors}
    if school_id not in {x.school_id for x in schools}:
        errors["school_id"] = "Choose a school from the list."  # one this account may open posts in
    if not errors:
        try:
            opening = intake.create_opening(
                session, school_id=school_id, designation=designation, discipline_group=discipline_group,
                department_id=department, title=title, closing_date=closing,
                advertisement_ref=advertisement_ref, advertisement_date=advertised, eligibility_date=counted_on,
                details=details,
            )
        except intake.IntakeError as exc:
            errors = exc.errors
    if errors:
        session.rollback()
        return _back_to("/hr/openings/new", "opening_new", errors=errors, v={
            "school_id": school_id, "designation": designation, "discipline_group": discipline_group,
            "department_id": department_id, "title": title, "closing_date": closing_date,
            "advertisement_ref": advertisement_ref, "advertisement_date": advertisement_date,
            "eligibility_date": eligibility_date, **more.typed})
    # A new opening lands on its Settings: its details, and the link to give applicants.
    return RedirectResponse(f"/hr/openings/{opening.opening_id}/settings?msg=" + quote("Opening created. Give applicants the link below."),
                            status_code=303)


@router.get("/hr/openings/{opening_id}", response_class=HTMLResponse)
def opening_detail(request: Request, opening_id: int, msg: str = "", user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    opening = _opening_or_404(session, opening_id)
    uploaded = _carried(request, f"upload:{opening_id}")
    return templates.TemplateResponse(request, "opening_detail.html", {
        "o": opening, "rows": _applications(session, opening_id), "msg": msg or uploaded.get("msg", ""),
        "outcomes": uploaded.get("outcomes"),
        "accepting": intake.is_accepting(opening), "due": jobs.due_count(session),
        "reopen_problem": intake.reopen_problem(opening) if opening.status == "CLOSED" else None,
        "reading": _run_lock.locked(), "counted_on": counting_date(opening, date.today()),
        "letters": emails.waiting_in_words(emails.waiting_for_approval(session).get(opening_id)),
        "out_of_date": len(gate2.out_of_date(session, opening)),
        "other_openings": _move_targets(session, user, opening_id),
        "not_asked": len(applicant.not_yet_asked(session, opening_id)),
        **_rights(request, opening),
    })


@router.get("/hr/openings/{opening_id}/settings", response_class=HTMLResponse)
def opening_settings(request: Request, opening_id: int, msg: str = "", user: Principal = Depends(current_user),
                     session: Session = Depends(get_session)):
    """What is done to the opening itself: its details, the link for applicants, uploading resumes, moving the
    applications, closing and cancelling (clean-up step 4: the opening's Settings tab)."""
    opening = _opening_or_404(session, opening_id)
    received = session.scalar(select(func.count()).select_from(Application).where(Application.opening_id == opening_id))
    return templates.TemplateResponse(request, "opening_settings.html", {
        "o": opening, "msg": msg, "accepting": intake.is_accepting(opening), "received": received,
        "reopen_problem": intake.reopen_problem(opening) if opening.status == "CLOSED" else None,
        "counted_on": counting_date(opening, date.today()), "other_openings": _move_targets(session, user, opening_id),
        **_rights(request, opening),
    })


_OUTCOME_WORDS = {"SHORTLISTED": "meet the post applied for", "RE_CATEGORISED": "meet a lower post",
                  "NOT_ELIGIBLE": "do not meet the minimum qualifications", "MANUAL_REVIEW": "need a person to decide"}


@router.post("/hr/openings/{opening_id}/assess")
def opening_assess(opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Assess every read application of this opening against the rules. No model is called."""
    _opening_or_404(session, opening_id)
    counts = assessor_service.assess_opening(session, opening_id)
    text = ("Assessed " + str(sum(counts.values())) + " application(s): "
            + "; ".join(f"{n} {_OUTCOME_WORDS[o]}" for o, n in counts.items()) + "."
            if counts else "No read application was waiting to be assessed.")
    return RedirectResponse(f"/hr/openings/{opening_id}?msg=" + quote(text), status_code=303)


@router.post("/hr/openings/{opening_id}/reassess")
def opening_reassess(opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Assess again the applications whose assessment was counted on a date other than the opening's own."""
    counts = gate2.reassess_out_of_date(session, _opening_or_404(session, opening_id), actor=user.actor)
    text = ("Assessed again " + str(sum(counts.values())) + " application(s): "
            + "; ".join(f"{n} {_OUTCOME_WORDS[o]}" for o, n in counts.items()) + "."
            if counts else "No assessment was out of date.")
    return RedirectResponse(f"/hr/openings/{opening_id}?msg=" + quote(text), status_code=303)


@router.post("/hr/openings/{opening_id}/close")
def opening_close(opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    opening = _opening_or_404(session, opening_id)
    if opening.status == "CANCELLED":
        return _told(f"/hr/openings/{opening_id}/settings", "Not closed. This opening is already cancelled.", failed=True)
    intake.close_opening(session, opening)
    return RedirectResponse(f"/hr/openings/{opening_id}/settings?msg=" + quote("Opening closed."), status_code=303)


@router.post("/hr/openings/{opening_id}/upload", response_class=HTMLResponse)
async def opening_upload(
    request: Request, opening_id: int, resumes: list[UploadFile] = File(default=[]),
    user: Principal = Depends(current_user), session: Session = Depends(get_session),
):
    opening = _opening_or_404(session, opening_id)
    files = [(f.filename or "", await f.read()) for f in resumes if f.filename]
    outcomes = intake.hr_upload(session, opening, files) if files else []
    session.commit()
    added = len([o for o in outcomes if o.application is not None])
    # Back to the opening's own address, so refreshing the page does not upload the files again.
    return _back_to(f"/hr/openings/{opening_id}", f"upload:{opening_id}",
                    msg=f"{added} of {len(outcomes)} file(s) added." if outcomes else "No files were chosen.",
                    outcomes=[{"filename": o.filename, "reference": o.application.reference if o.application else None,
                               "problem": o.problem} for o in outcomes])


# One reading run at a time, and what the last one did. Reading can take a
# minute per resume, so it happens after the response is sent: the page
# returns at once and shows progress when refreshed.
_run_lock = threading.Lock()
last_run: dict[str, str] = {}


def _read_in_background(factory, provider: LLMProvider, cache: ResultCache | None, limit: int) -> None:
    try:
        with factory() as session:
            jobs.release_stale_jobs(session)
            session.commit()
            ran = jobs.run_due_jobs(session, provider, cache, limit=limit)
            session.commit()
            last_run["summary"] = jobs.summarise(ran)
    except Exception as exc:  # the page must be able to say that it failed
        logger.error("reading_run_failed error=%s", describe_error(exc))
        last_run["summary"] = "The reading run stopped because of an error. See the server log."
    finally:
        last_run["finished"] = datetime.now(timezone.utc).astimezone().strftime("%d-%m-%Y %H:%M")
        _run_lock.release()


@router.post("/hr/queue/run")
def queue_run(
    background: BackgroundTasks,
    back: str = Form("/"),
    limit: int = Form(5),
    user: Principal = Depends(current_user), session: Session = Depends(get_session),
    factory=Depends(get_session_factory),
    provider: LLMProvider = Depends(get_provider),
    cache: ResultCache | None = Depends(get_cache),
):
    """Start reading up to `limit` waiting applications. Each one is a model request."""
    target = back if back.startswith("/") and not back.startswith("//") else "/"
    limit = max(1, min(limit, 50))
    waiting = jobs.due_count(session)
    if waiting == 0:
        text = "Nothing was waiting to be read."
    elif not _run_lock.acquire(blocking=False):
        text = "Reading is already in progress. Refresh this page to see how far it has got."
    else:
        background.add_task(_read_in_background, factory, provider, cache, limit)
        text = (f"Reading {min(waiting, limit)} application(s) now. This can take up to a minute each; "
                "this page refreshes while it runs.")
    return RedirectResponse(f"{target}{'&' if '?' in target else '?'}msg=" + quote(text), status_code=303)


@router.post("/hr/jobs/{job_id}/requeue")
def job_requeue(job_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    text = ("Put back in the reading queue. Press Process queue to read it." if jobs.requeue(session, job)
            else "That application is no longer waiting to be read.")
    return RedirectResponse("/hr/openings?msg=" + quote(text), status_code=303)


# --- Gate 1: extraction review ----------------------------------------------

_RESUME_TYPES = {".pdf": "application/pdf",
                 ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


def _stored_file(path: Path, filename: str) -> Response:
    """A stored resume, decrypted if it was stored encrypted, named `filename` (never after the candidate)."""
    try:
        data = storage.read_stored(path)
    except storage.KeyMissing:
        logger.error("stored_file_not_opened reason=encryption_key")
        raise HTTPException(status_code=503, detail="the file is stored encrypted and the encryption key is missing or wrong")
    return Response(content=data, media_type=_RESUME_TYPES[path.suffix.lower()],
                    headers={"Content-Disposition": f'inline; filename="{filename}"'})
_FIELD_LABELS = {name: spec.label for name, spec in gate1.FIELDS.items()} | {"candidate": "Same email address", "opening": "Opening", "resume": "Resume"}
templates.env.globals["ACTION_LABELS"] = {
    "CONFIRMED": "Confirmed as read", "CORRECTED": "Corrected", "ENTERED": "Entered", "LEFT_EMPTY": "Left empty",
    "SAME_PERSON": "Joined to the applicant already on record", "DIFFERENT_PERSON": "Different person: kept apart",
    "MOVED": "Moved to another opening", "READ_AGAIN": "Sent to be read again",
}


def _application_or_404(session: Session, application_id: int, lock: bool = False) -> Application:
    application = session.get(Application, application_id, with_for_update=lock)
    if application is None:
        raise HTTPException(status_code=404, detail="application not found")
    return application


def _teaching_from_posts(session: Session, a: Application):
    """Years in teaching posts, counted from their dates: shown beside what the resume states as a total."""
    if a.extracted is None:
        return None
    from backend.engine.experience import service_years
    from backend.engine.facts import build_facts

    facts = build_facts(session, a)
    facts.stated_teaching_years = None  # the dated posts alone, not the stated total
    if not any(p.kind == "TEACHING" and p.start for p in facts.posts):
        return None
    return {"years": service_years(facts, ("TEACHING",)), "to": facts.as_of_text if facts.cut_off else "today"}


def _no_teaching(session: Session, a: Application) -> str | None:
    """"No teaching posts found in the resume: counted as 0", or the like; None when there are posts to count."""
    if a.extracted is None or a.extracted.teaching_years is not None:
        return None
    from backend.engine.facts import NO_TEACHING_IN_WORDS, no_teaching_experience

    starts = list(session.scalars(select(CandidateExperience.start_stated).where(
        CandidateExperience.application_id == a.application_id, CandidateExperience.experience_type == "TEACHING")))
    why = no_teaching_experience(a, starts)
    return NO_TEACHING_IN_WORDS[why] if why else None


def _review_page(request: Request, session: Session, a: Application, *, msg: str = "", errors: dict | None = None,
                 answers: dict | None = None, left_empty: set | None = None, status_code: int = 200,
                 kept: dict | None = None):
    flags = gate1.flagged_fields(session, a) if a.status == states.PENDING_REVIEW else []
    if answers is not None:  # what the person typed survives a refused save
        for f in flags:
            f.value = answers.get(f.name, "")

    def rows(table, key):
        return session.scalars(select(table).where(table.application_id == a.application_id).order_by(key)).all()

    personal = session.get(CandidatePersonalDetails, a.candidate_id)
    rights = _rights(request, a)
    return templates.TemplateResponse(request, "review.html", {
        **rights, "differences": crosscheck.differences(a), "can_ask": applicant.can_be_asked(a),
        "a": a, "o": a.opening, "e": a.extracted, "msg": msg,
        "personal": personal,
        "flags": flags, "errors": errors or {}, "left_empty": left_empty or set(),
        "duplicate": gate1.duplicate_of(session, a), "edits": gate1.history(session, a),
        "also": session.scalars(select(Application).where(
            Application.candidate_id == a.candidate_id, Application.application_id != a.application_id,
            Application.status != states.WITHDRAWN).order_by(Application.application_id)).all(),
        "qualifications": rows(CandidateQualification, CandidateQualification.qualification_id),
        "experience": rows(CandidateExperience, CandidateExperience.experience_id),
        "failed_note": a.transitions[-1].note if a.status == states.FAILED and a.transitions else None,
        # Who withdrew it and when (asked in testing, 2026-12-04): the candidate on their page, or someone on staff.
        "withdrawal": next((t for t in reversed(a.transitions) if t.to_state == states.WITHDRAWN), None)
        if a.status == states.WITHDRAWN else None, "CANDIDATE": applicant.ACTOR,
        "can_withdraw": states.WITHDRAWN in states.ALLOWED[a.status] and rights["can_edit"], "field_labels": _FIELD_LABELS,
        "correctable": a.status in gate1.BEFORE_HR_DECISION and a.extracted is not None and rights["can_edit"],
        "POST_KINDS": gate1.POST_KINDS,
        "evaluation": assessor_service.latest_evaluation(session, a.application_id),
        "sent_by": inbox.sender_of(session, a.application_id, personal.full_name if personal else None),
        "correspondence": inbox.correspondence(session, a.application_id),
        "teaching_from_posts": _teaching_from_posts(session, a),
        "no_teaching": _no_teaching(session, a),
        "plain_finding": reporting.explain(a, assessor_service.latest_evaluation(session, a.application_id)),
        "acknowledgement": emails.active_draft(session, a.application_id, emails.ACKNOWLEDGEMENT),
        "email": emails.active_draft(session, a.application_id), "email_history": emails.history(session, a.application_id),
        "letters": [r for r in _email_rows(session, [a.opening_id]) if r["a"].application_id == a.application_id] if a.opening_id else [],
        "mail_configured": emails.mail_is_configured(), "PLACEHOLDER": emails.PLACEHOLDER,
        "redirect_to": settings.EMAIL_REDIRECT_TO,
        # Shown until HR decides: the application is assessed at once, so these may still be entered afterwards.
        "missing_answers": missing_form_answers(session, a) if a.status == states.EXTRACTED or a.status in gate2.AWAITING_HR else [],
        # After the decision, the category, disability status and state can still be recorded (asked in testing, M16).
        "answers_open": gate1.answers_open_after_decision(session, a) and rights["can_edit"],
        "CATEGORIES": intake.CATEGORIES, "STATES": intake.STATES,
        "other_openings": _move_targets(session, _signed_in(request), a.opening_id) if a.status in intake.MOVABLE and rights["can_edit"] else [],
        "people": access.names(session),
        "highlights": highlights.for_application(session, a) if a.extracted is not None else [],
        "awaiting_hr": a.status in gate2.AWAITING_HR, "decisions": gate2.decisions(session, a.application_id),
        "decided": gate2.final_decision(session, a), "returnable": gate1.FIELDS,
        "would_settle": gate2.fields_that_would_settle(assessor_service.latest_evaluation(session, a.application_id)),
        "publications": rows(CandidatePublication, CandidatePublication.publication_id),
        "events": rows(CandidateEvent, CandidateEvent.id), "achievements": rows(CandidateAchievement, CandidateAchievement.id),
        "guidance": rows(CandidateGuidance, CandidateGuidance.id), "subjects": rows(CandidateSubjectTaught, CandidateSubjectTaught.id),
        "skills": rows(CandidateSkill, CandidateSkill.id), "memberships": rows(CandidateMembership, CandidateMembership.id),
        "research": session.get(CandidateResearchProfile, a.candidate_id),
        "kept": kept or {},  # what a refused decision or reopening had typed
    }, status_code=status_code)


@router.get("/hr/applications/{application_id}", response_class=HTMLResponse)
def review_form(request: Request, application_id: int, msg: str = "", user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    refused = _carried(request, f"review:{application_id}")
    kept = _carried(request, f"decision:{application_id}").get("kept")
    return _review_page(request, session, _application_or_404(session, application_id), msg=msg or refused.get("msg", ""),
                        errors=refused.get("errors"), answers=refused.get("answers"), left_empty=refused.get("left_empty"),
                        kept=kept)


@router.post("/hr/applications/{application_id}/review", response_class=HTMLResponse)
async def review_save(request: Request, application_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    a = _application_or_404(session, application_id, lock=True)
    form = await request.form()
    answers = {k[len("f_"):]: str(v) for k, v in form.items() if k.startswith("f_")}
    left_empty = {str(v) for v in form.getlist("empty")}
    try:
        settled = gate1.save_review(session, a, answers, left_empty, actor=user.actor)
    except gate1.ReviewError as exc:
        session.rollback()
        return _back_to(f"/hr/applications/{application_id}", f"review:{application_id}", errors=exc.errors, answers=answers,
                        left_empty=left_empty, msg=exc.errors.get("", "") or "Not saved. Correct the fields marked below.")
    text = f"Saved {len(settled)} field(s). " + (
        "The second copy still needs one application withdrawn." if a.status == states.PENDING_REVIEW
        else "The application is ready for assessment." if a.status == states.EXTRACTED
        else "The application was assessed: its finding is below."  # at once, now that the check is over
    )
    return RedirectResponse(f"/hr/applications/{application_id}?msg=" + quote(text), status_code=303)


def _review_action(session: Session, application_id: int, action, done: str):
    """Run one Gate 1 action and go back to the review page with what happened."""
    a = _application_or_404(session, application_id, lock=True)
    try:
        action(a)
    except gate1.ReviewError as exc:
        session.rollback()
        return _told(f"/hr/applications/{application_id}", exc.errors.get("", "That could not be saved."), failed=True)
    return _told(f"/hr/applications/{application_id}", done)


@router.post("/hr/applications/{application_id}/duplicate")
def review_duplicate(application_id: int, same: str = Form(""), user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    if same not in ("yes", "no"):
        raise HTTPException(status_code=422, detail="answer yes or no")
    return _review_action(
        session, application_id, lambda a: gate1.resolve_duplicate(session, a, same_person=same == "yes", actor=user.actor),
        "Recorded as the same person; the records are joined." if same == "yes" else "Recorded as a different person.",
    )


@router.post("/hr/applications/{application_id}/answers")
async def review_answers(request: Request, application_id: int, user: Principal = Depends(current_user),
                         session: Session = Depends(get_session)):
    """Record the category, disability status or state after HR's decision (a resume HR uploaded has none)."""
    form = await request.form()
    raw = {name: str(form.get(name, "")) for name in gate1.LATER_ANSWERS}
    a = _application_or_404(session, application_id, lock=True)
    try:
        changed = gate1.record_answers(session, a, raw, user.actor)
    except gate1.ReviewError as exc:
        session.rollback()
        return _told(f"/hr/applications/{application_id}#answers",
                     exc.errors.get("") or "Not saved. " + " ".join(exc.errors.values()), failed=True)
    left_open = gate1.answers_left_open(session, a, changed)
    session.commit()
    recorded = "Recorded: " + ", ".join(_FIELD_LABELS.get(n, n).lower() for n in changed) + ". It is listed under History."
    if left_open:
        recorded += (" The assessment had left its outcome open for want of this: use \"Reopen this decision\" to have it "
                     "assessed again with it.")
    return _told(f"/hr/applications/{application_id}#answers", recorded)


@router.post("/hr/applications/{application_id}/withdraw")
def review_withdraw(application_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    return _review_action(session, application_id, lambda a: gate1.withdraw(session, a, user.actor), "Application withdrawn.")


@router.get("/hr/applications/{application_id}/resume")
def review_resume(application_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """The stored resume, so the person checking can read the original beside the form."""
    a = _application_or_404(session, application_id)
    path = Path(a.resume_path)
    if not path.is_file() or path.suffix.lower() not in _RESUME_TYPES:
        raise HTTPException(status_code=404, detail="the resume file is not available")
    # Named by its reference, not by the candidate or the original filename.
    return _stored_file(path, f"{a.reference}{path.suffix.lower()}")


@router.post("/hr/applications/{application_id}/reopen")
async def review_reopen(request: Request, application_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    form = await request.form()
    fields = [str(v) for v in form.getlist("fields")]
    return _review_action(session, application_id, lambda a: gate1.reopen_fields(session, a, fields, user.actor),
                          "Opened for entry. Fill in the fields below and save.")


@router.post("/hr/applications/{application_id}/read-again")
def review_read_again(application_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Queue the resume to be read afresh. No model is called here; it waits for a person to run the queue."""
    return _review_action(session, application_id, lambda a: gate1.read_again(session, a, user.actor),
                          "Put back in the reading queue. Press the Read button on the opening's page to read it (one request to the language model).")


@router.post("/hr/applications/{application_id}/posts")
async def review_posts(request: Request, application_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    form = {k: str(v) for k, v in (await request.form()).items()}
    a = _application_or_404(session, application_id, lock=True)
    assessed = a.status in gate2.AWAITING_HR
    try:
        n = gate1.save_posts(session, a, form, user.actor)
        text = f"Saved {n} post(s)." + (" The application was assessed again with them." if assessed else "")
    except gate1.ReviewError as exc:
        session.rollback()
        text = "Not saved. " + exc.errors.get("", "")
    return RedirectResponse(f"/hr/applications/{application_id}?msg=" + quote(text) + "#posts", status_code=303)


@router.post("/hr/applications/{application_id}/move")
def application_move(application_id: int, opening_id: int = Form(0), user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    a = _application_or_404(session, application_id, lock=True)
    target = _target_opening(session, user, opening_id)
    try:
        if target is None:
            raise intake.IntakeError({"opening": "Choose an opening to move it to."})
        intake.move_application(session, a, target, user.actor)
    except intake.IntakeError as exc:
        session.rollback()
        return _told(f"/hr/applications/{application_id}", exc.errors.get("opening", "That could not be done."), failed=True)
    return _told(f"/hr/applications/{application_id}", f"Moved to {target.reference}. It will be assessed under that opening's rules.")


@router.post("/hr/openings/{opening_id}/move-all")
def opening_move_all(opening_id: int, target_id: int = Form(0), user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    source, target = _opening_or_404(session, opening_id), _target_opening(session, user, target_id)
    if target is None or target.opening_id == source.opening_id:
        return _told(f"/hr/openings/{opening_id}/settings", "Choose another opening to move the applications to.", failed=True)
    moved, stayed = intake.move_all(session, source, target, user.actor)
    text = f"Moved {moved} application(s) to {target.reference}." + (" Not moved: " + "; ".join(stayed) if stayed else "")
    return _told(f"/hr/openings/{opening_id}/settings", text)


# --- Gate 2: the HR decision -------------------------------------------------


def _decision_action(session: Session, application_id: int, action, done: str, keep: dict | None = None):
    a = _application_or_404(session, application_id, lock=True)
    try:
        action(a)
    except gate2.DecisionError as exc:
        session.rollback()
        url = f"/hr/applications/{application_id}?failed=1&msg=" + quote(" ".join(exc.errors.values()))
        # What the person typed comes back with the reason, so it need not be typed again.
        return _back_to(url, f"decision:{application_id}", kept=keep) if keep else RedirectResponse(url, status_code=303)
    return RedirectResponse(f"/hr/applications/{application_id}?msg=" + quote(done), status_code=303)


@router.post("/hr/applications/{application_id}/approve")
def decision_approve(application_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    return _decision_action(session, application_id, lambda a: gate2.approve(session, a, user.actor), "Approved as assessed.")


@router.post("/hr/applications/{application_id}/override")
def decision_override(application_id: int, outcome: str = Form(""), designation: str = Form(""),
                      justification: str = Form(""), user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    return _decision_action(
        session, application_id, lambda a: gate2.override(session, a, outcome, designation or None, justification, user.actor),
        "Your decision is recorded with its justification.",
        keep={"outcome": outcome, "designation": designation, "justification": justification})


@router.post("/hr/applications/{application_id}/return")
async def decision_return(request: Request, application_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    form = await request.form()
    fields = [str(v) for v in form.getlist("fields")]
    if form.get("how") == "reassess":
        return _decision_action(session, application_id, lambda a: gate2.return_for_reassessment(session, a, user.actor),
                                "Returned, and assessed again as it stands.")
    return _decision_action(session, application_id, lambda a: gate2.return_for_correction(session, a, fields, user.actor),
                            "Returned for correction. Check the fields below and save: it is then assessed again.")


@router.post("/hr/applications/{application_id}/reopen-decision")
def decision_reopen(application_id: int, reason: str = Form(""), user: Principal = Depends(current_user),
                    session: Session = Depends(get_session)):
    return _decision_action(
        session, application_id, lambda a: gate2.reopen_decision(session, a, reason, user.actor),
        "The decision is reopened and its letter dropped. It was assessed again: decide it again below.",
        keep={"reason": reason})


@router.get("/hr/openings/{opening_id}/export.xlsx")
def opening_export(opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    from backend.export import opening_workbook

    opening = _opening_or_404(session, opening_id)
    data = opening_workbook(session, opening, STATE_LABELS)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{opening.reference}.xlsx"'})


# --- the inbox channel -------------------------------------------------------


@router.get("/hr/inbox", response_class=HTMLResponse)
def inbox_page(request: Request, msg: str = "", user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    recent = session.scalars(select(InboxMessage).order_by(InboxMessage.inbox_id.desc()).limit(50)).all()
    openings = [o for o in session.scalars(select(JobOpening).order_by(JobOpening.opening_id.desc())) if intake.is_accepting(o)]
    rows = inbox.waiting(session)
    # For each held application: the openings its own words point to, and then the rest.
    choices = {}
    for m in rows:
        suggested = inbox.suggest_openings(m, openings) if m.status == inbox.NEEDS_JOB_MATCH else []
        first = [o for o, _ in suggested]
        choices[m.inbox_id] = {"reason": suggested[0][1] if suggested else None, "suggested": suggested[0][0] if suggested else None,
                               "already": inbox.already_filed(session, m),
                               "openings": first + [o for o in openings if o not in first]}
    return templates.TemplateResponse(request, "inbox.html", {
        "rows": rows, "recent": recent, "openings": openings, "msg": msg, "choices": choices,
        "configured": inbox.inbox_is_configured(), "mailbox": settings.IMAP_USER, "last_checked": last_inbox_check.get("at"),
    })


# When the mailbox was last read through, for the inbox page. Kept in memory, like `last_run`: it is a convenience
# for whoever is looking at the page, not a record, and starts empty each time the application is started.
last_inbox_check: dict[str, datetime] = {}


@router.post("/hr/inbox/check")
def inbox_check(user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Look at new mail. Started by a person; reads the mailbox without changing it."""
    try:
        text = inbox.summarise(inbox.check_inbox(session))
        last_inbox_check["at"] = datetime.now(timezone.utc)  # only a check that got through counts
    except RuntimeError as exc:
        return _told("/hr/inbox", str(exc), failed=True)
    except Exception as exc:  # a wrong password, the server unreachable: say so, without the server's own words
        logger.warning("inbox_check_failed kind=%s", type(exc).__name__)
        session.rollback()
        return _told("/hr/inbox", f"The mailbox could not be read ({type(exc).__name__}). Check the IMAP settings and that "
                                  "IMAP is enabled for the account.", failed=True)
    return _told("/hr/inbox", text)


def _inbox_row(session: Session, inbox_id: int) -> InboxMessage:
    row = session.get(InboxMessage, inbox_id, with_for_update=True)
    if row is None:
        raise HTTPException(status_code=404, detail="message not found")
    return row


@router.post("/hr/inbox/{inbox_id}/assign")
def inbox_assign(inbox_id: int, opening_id: str = Form(""), user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    # Taken as text: "Choose an opening…" posts an empty value, which is an answer to explain, not an error page.
    row = _inbox_row(session, inbox_id)
    opening = session.get(JobOpening, int(opening_id)) if opening_id.isdigit() else None
    try:
        if opening is None:
            raise ValueError("Choose an opening.")
        inbox.assign_opening(session, row, opening)
    except ValueError as exc:
        return _told("/hr/inbox", str(exc), failed=True)
    return _told("/hr/inbox", row.note or "Done.")


@router.get("/hr/inbox/{inbox_id}/attachment")
def inbox_attachment(inbox_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """The resume attached to a held message, so the person choosing its opening can read it."""
    row = session.get(InboxMessage, inbox_id)
    path = Path(row.attachment_path) if row is not None and row.attachment_path else None
    if path is None or not path.is_file() or path.suffix.lower() not in _RESUME_TYPES:
        raise HTTPException(status_code=404, detail="no attachment is held for this message")
    return _stored_file(path, f"inbox-{inbox_id}{path.suffix.lower()}")


@router.post("/hr/inbox/{inbox_id}/set-aside")
def inbox_set_aside(inbox_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    row = _inbox_row(session, inbox_id)
    try:
        inbox.set_aside(session, row)
    except ValueError as exc:
        return _told("/hr/inbox", str(exc), failed=True)
    return _told("/hr/inbox", "Set aside.")


@router.get("/hr/openings/{opening_id}/edit", response_class=HTMLResponse)
def opening_edit_form(request: Request, opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    o = _opening_or_404(session, opening_id)
    refused = _carried(request, f"opening_edit:{opening_id}")
    return _opening_edit_page(request, session, o, refused.get("errors", {}), refused.get("v") or {
        "discipline_group": o.discipline_group, "department_id": str(o.department_id or ""),
        "title": o.title or "", "closing_date": o.closing_date.isoformat() if o.closing_date else "",
        "eligibility_date": o.eligibility_date.isoformat() if o.eligibility_date else "", **_details_as_typed(o),
    })


def _opening_edit_page(request: Request, session: Session, o: JobOpening, errors: dict, values: dict, status_code: int = 200):
    statuses = list(session.scalars(select(Application.status).where(Application.opening_id == o.opening_id)))
    user = request.state.user
    return templates.TemplateResponse(request, "opening_edit.html", {
        "o": o, "errors": errors, "v": values, "RESERVED_FIELDS": _RESERVED_FIELDS,
        # Open departments this account may edit, and the one it has even if since closed.
        "departments": [d for d in o.school.departments if (d.closed_at is None or d.department_id == o.department_id)
                        and user.may(access.VIEW_EDIT, o.school_id, d.department_id)],
        "whole_school": user.may(access.VIEW_EDIT, o.school_id, None),
        "assessed": len([s for s in statuses if s in gate2.AWAITING_HR]), "decided": len([s for s in statuses if s in gate2.DECIDED]),
    }, status_code=status_code)


@router.post("/hr/openings/{opening_id}/edit", response_class=HTMLResponse)
def opening_edit(
    request: Request, opening_id: int, discipline_group: str = Form(""), department_id: str = Form(""),
    title: str = Form(""), closing_date: str = Form(""), eligibility_date: str = Form(""),
    more: _OpeningDetailsForm = Depends(),
    user: Principal = Depends(current_user), session: Session = Depends(get_session),
):
    o = _opening_or_404(session, opening_id)
    errors: dict[str, str] = {}
    closing = _parse_date(closing_date, "closing_date", errors)
    counted_on = _parse_date(eligibility_date, "eligibility_date", errors)
    department = _department_choice(department_id, errors)
    if "department_id" not in errors and not user.may(access.VIEW_EDIT, o.school_id, department):
        # A department account may not move an opening out of what it is granted.
        errors["department_id"] = "Your account may not put this opening under that department, or under the whole school."
    details = more.read(errors)
    rules_before = o.discipline_group
    counts = None
    if not errors:
        try:
            counts = intake.update_opening(session, o, discipline_group=discipline_group, department_id=department,
                                           title=title, closing_date=closing, eligibility_date=counted_on, details=details,
                                           actor=user.actor)
        except intake.IntakeError as exc:
            session.rollback()
            o, errors = _opening_or_404(session, opening_id), exc.errors
    if errors:
        return _back_to(f"/hr/openings/{opening_id}/edit", f"opening_edit:{opening_id}", errors=errors, v={
            "discipline_group": discipline_group, "department_id": department_id, "title": title, "closing_date": closing_date,
            "eligibility_date": eligibility_date, **more.typed})
    text = "Opening updated."
    if counts["reassess"]:
        what = "rule set" if discipline_group != rules_before else "date eligibility is counted on"
        text += f" The {what} changed, so {counts['reassess']} application(s) not yet decided were assessed again."
    if counts["decided"]:
        text += f" {counts['decided']} already decided by HR keep their decision; look at them again yourself."
    # Back to the details, which show the date eligibility is now counted to; any assessed again already were.
    return RedirectResponse(f"/hr/openings/{opening_id}/settings?msg=" + quote(text), status_code=303)


@router.post("/hr/openings/{opening_id}/reopen")
def opening_reopen(opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    try:
        intake.reopen_opening(session, _opening_or_404(session, opening_id))
    except intake.IntakeError as exc:
        session.rollback()
        return _told(f"/hr/openings/{opening_id}/settings", "Not reopened. " + exc.errors["opening"], failed=True)
    return RedirectResponse(f"/hr/openings/{opening_id}/settings?msg=" + quote("Opening reopened."), status_code=303)


@router.post("/hr/openings/{opening_id}/cancel")
def opening_cancel(opening_id: int, cancel_reason: str = Form(""), user: Principal = Depends(current_user),
                   session: Session = Depends(get_session)):
    try:
        intake.cancel_opening(session, _opening_or_404(session, opening_id), cancel_reason)
    except intake.IntakeError as exc:
        session.rollback()
        return _told(f"/hr/openings/{opening_id}/settings", "Not cancelled. " + exc.errors["cancel_reason"], failed=True)
    return _told(f"/hr/openings/{opening_id}/settings", "Opening cancelled. It takes no more applications; those already received are kept.")


def _email_rows(session: Session, opening_ids: int | list[int]) -> list[dict]:
    """The letters of one opening or several: the live one of each kind per application, and every group message."""
    ids = [opening_ids] if isinstance(opening_ids, int) else list(opening_ids)
    rows = []
    for a in session.scalars(select(Application).where(Application.opening_id.in_(ids))
                             .order_by(Application.opening_id, Application.application_id)):
        personal = session.get(CandidatePersonalDetails, a.candidate_id)
        letters = [d for d in (emails.active_draft(session, a.application_id, k)
                               for k in (emails.ACKNOWLEDGEMENT, emails.DECISION, *_INTERVIEW_LETTERS, emails.REQUEST)) if d is not None]
        letters += session.scalars(select(EmailDraft).where(
            EmailDraft.application_id == a.application_id, EmailDraft.kind == emails.MESSAGE,
            EmailDraft.status != "DISCARDED").order_by(EmailDraft.draft_id)).all()
        for draft in letters:
            kind = draft.kind
            problem = emails.problem_with(draft)
            by_system = draft.approved_by == emails.SYSTEM
            if draft.status == "SENT":
                state = ("Sent automatically " if by_system else "Sent ") + _date(draft.sent_at) + (
                    " (test copy to your address)" if draft.redirected else "")
            elif draft.status == "APPROVED":
                state = "Not yet sent to the candidate" if by_system else "Approved, not yet sent to the candidate"
            else:
                state = "Draft" + ("; the address was read from the resume, so check it" if kind == emails.ACKNOWLEDGEMENT else "")
            rows.append({"a": a, "o": a.opening, "d": draft, "name": a.applicant_name or (personal.full_name if personal else None),
                         "kind": _LETTER_KINDS[kind], "code": kind,
                         "problem": problem, "state": state, "can_send": draft.status in ("DRAFT", "APPROVED") and not problem})
    return rows


@router.get("/hr/openings/{opening_id}/emails")
def opening_emails(request: Request, opening_id: int, msg: str = "", kind: str = "", user: Principal = Depends(current_user),
                   session: Session = Depends(get_session)):
    """The opening's letters are on the Letters page, filtered to this opening, waiting and sent (clean-up step 3)."""
    _opening_or_404(session, opening_id)
    return RedirectResponse(f"/hr/letters?opening={opening_id}&with_sent=1" + (f"&kind={quote(kind)}" if kind in _LETTER_KINDS else "")
                            + (f"&msg={quote(msg)}" if msg else ""), status_code=303)


@router.post("/hr/openings/{opening_id}/emails")
async def opening_emails_send(request: Request, opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Approve, and send, the letters ticked for one opening (the Letters page sends to /hr/letters now; this address is kept for old forms)."""
    _opening_or_404(session, opening_id)
    form = await request.form()
    ticked = {int(v) for v in form.getlist("draft_id") if str(v).isdigit()}
    # Only this opening's own live drafts: an id from anywhere else is ignored.
    drafts = [r["d"] for r in _email_rows(session, opening_id) if r["d"].draft_id in ticked]
    text = emails.summarise_sending(emails.approve_and_send(session, drafts, actor=user.actor))
    kind = str(form.get("kind") or "")
    return RedirectResponse(f"/hr/letters?opening={opening_id}&with_sent=1&" + (f"kind={quote(kind)}&" if kind in _LETTER_KINDS else "")
                            + "msg=" + quote(text), status_code=303)


# --- Gate 3: candidate emails ------------------------------------------------


_INTERVIEW_LETTERS = (emails.INVITATION, emails.RESULT, emails.OFFER)
_LETTER_KINDS = {emails.ACKNOWLEDGEMENT: "Acknowledgement", emails.DECISION: "Decision", emails.INVITATION: "Interview invitation",
                 emails.RESULT: "Interview result", emails.OFFER: "Offer of appointment", emails.MESSAGE: "Message",
                 emails.REQUEST: "Request for details"}


def _filtered(rows: list[dict], kind: str, waiting_only: bool = False) -> tuple[list[dict], dict[str, int]]:
    """The rows of one kind (all kinds for ""), and how many of each kind there are, for the filter links."""
    if waiting_only:
        rows = [r for r in rows if r["d"].status in ("DRAFT", "APPROVED")]
    counts = {k: len([r for r in rows if r["code"] == k]) for k in _LETTER_KINDS}
    return ([r for r in rows if r["code"] == kind] if kind in _LETTER_KINDS else rows), counts


def _email_action(session: Session, application_id: int, action, done: str, kind: str = emails.DECISION):
    a = _application_or_404(session, application_id, lock=True)
    if kind not in (emails.DECISION, *_INTERVIEW_LETTERS):
        raise HTTPException(status_code=422, detail="unknown kind of letter")
    draft = emails.active_draft(session, a.application_id, kind)
    # An interview letter is read and approved on the opening's interviews page.
    back, anchor = ((f"/hr/openings/{a.opening_id}/interviews", f"#app-{application_id}") if kind in _INTERVIEW_LETTERS
                    else (f"/hr/applications/{application_id}", "#email"))
    try:
        if draft is None:
            raise emails.DraftError("There is no email draft for this application.")
        text = action(draft) or done
    except emails.DraftError as exc:
        # What was done before the refusal (a save before an approval that failed) is kept.
        return _told(back, str(exc), failed=True, anchor=anchor)
    return _told(back, text, anchor=anchor)


@router.post("/hr/applications/{application_id}/email")
def email_update(
    application_id: int, do: str = Form("save"), to_address: str = Form(""), subject: str = Form(""), body: str = Form(""),
    kind: str = Form(emails.DECISION),
    user: Principal = Depends(current_user), session: Session = Depends(get_session), provider: LLMProvider = Depends(get_provider),
):
    """One form, four buttons: save, reword, approve (and send if a mail server is set), discard."""
    def act(draft):
        if do == "discard":
            emails.discard(session, draft)
            return "Draft discarded. Nothing was sent."
        # What is in the boxes is what is saved, reworded, or approved and sent: whichever button is pressed, the
        # boxes are taken first. A letter already approved whose words were changed goes back to being a draft in
        # `edit`, and is then approved again by this same press of Approve. (It used to keep its old words when
        # Approve was pressed, and send those.) Unchanged words leave an approved letter as it is.
        emails.edit(session, draft, to_address, subject, body)
        session.commit()
        if do == "reword":
            emails.reword(session, draft, provider)
            return "Reworded by the language model. Read it before approving."
        if do == "approve":
            if draft.status == "DRAFT":
                emails.approve(session, draft, user.actor)
                session.commit()
            emails.send(session, draft, actor=user.actor)
            return (f"Sent as a test copy to {settings.EMAIL_REDIRECT_TO}; the app treats it as sent. The candidate received nothing."
                    if draft.redirected else "Approved and sent.")
        return "Draft saved."

    return _email_action(session, application_id, act, "Draft saved.", kind)


@router.get("/hr/openings/{opening_id}/digest", response_class=HTMLResponse)
def opening_digest(request: Request, opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    opening = _opening_or_404(session, opening_id)
    return templates.TemplateResponse(request, "digest.html", {
        "o": opening, "d": reporting.digest(session, opening), "today": date.today(),
    })


# --- signing in ---------------------------------------------------------------


def _safe_next(target: str) -> str:
    return target if target.startswith("/") and not target.startswith("//") and "\\" not in target else "/"


def _page_routes(routes):
    """Every page's own route, also inside an included router (whose match carries no route pattern of its own)."""
    for route in routes:
        inner = getattr(getattr(route, "original_router", None), "routes", None)
        if inner is not None:
            yield from _page_routes(inner)
        else:
            yield route


def _landing(request: Request, session: Session, account, target: str) -> str:
    """Where to go after signing in: the page asked for, if this account may open it; otherwise its own start page.

    The sign-in page carries the page a signed-out browser asked for (`?next=`), which may be one this account is not
    allowed (an HR page, for an interviewer): going there would only show a refusal."""
    target = _safe_next(target)
    path = urlparse(target).path
    principal = access.principal_of(account)
    for route in _page_routes(request.app.router.routes):
        match, child = route.matches({"type": "http", "path": path, "method": "GET"})
        if match != Match.FULL:
            continue
        try:
            access.authorise(session, principal, "GET", getattr(route, "path", path), child.get("path_params", {}))
        except (access.Forbidden, access.OutOfScope):
            return "/"
        except access.GoTo:
            pass  # the page sends this account on to its own start page itself
        return target
    return target


def _with_cookie(response, request: Request, token: str):
    # No lifetime is given, so the browser drops it when it closes; the server ends it after eight idle hours.
    response.set_cookie(access.COOKIE, token, httponly=True, samesite="lax", secure=request.url.scheme == "https", path="/")
    return response


# What the sign-in page may say on arrival. A code in the address chooses one; the address cannot supply words of its own,
# since this is the page where a made-up message ("your password has expired, call ...") would do most harm.
_SIGN_IN_MESSAGES = {"out": "You are signed out.", "changed": "Your password is changed. Sign in with the new one."}


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str = "/", said: str = "", expired: str = "", session: Session = Depends(get_session)):
    if not access.any_account(session):
        return RedirectResponse("/setup", status_code=303)
    signed_in = access.user_for_token(session, request.cookies.get(access.COOKIE))
    if signed_in is not None:  # already signed in: there is nothing to do here
        return RedirectResponse(_landing(request, session, signed_in, next), status_code=303)
    refused = _carried(request, "login")
    return templates.TemplateResponse(request, "login.html", {
        "next": _safe_next(next), "msg": _SIGN_IN_MESSAGES.get(said, ""), "email": refused.get("email", ""), "error": refused.get("error", ""),
        "expired": bool(expired), "can_reset": emails.mail_is_configured()})


@router.post("/login", response_class=HTMLResponse)
def login(request: Request, email: str = Form(""), password: str = Form(""), next: str = Form("/"),
          session: Session = Depends(get_session)):
    _same_origin(request)
    try:
        token = access.sign_in(session, email, password)
    except access.AccessError as exc:
        session.commit()  # the count of wrong passwords is kept
        target = _safe_next(next)
        return _back_to("/login" + ("?next=" + quote(target, safe="") if target != "/" else ""), "login", error=str(exc), email=email[:254])
    session.commit()
    landing = _landing(request, session, access.user_for_token(session, token), next)
    return _with_cookie(RedirectResponse(landing, status_code=303), request, token)


@router.post("/logout")
def logout(request: Request, session: Session = Depends(get_session)):
    _same_origin(request)
    access.sign_out(session, request.cookies.get(access.COOKIE))
    session.commit()
    response = RedirectResponse("/login?said=out", status_code=303)
    response.delete_cookie(access.COOKIE, path="/")
    # Tells the browser to drop every page of this site it is holding, including those it keeps ready for Back.
    response.headers["Clear-Site-Data"] = '"cache"'
    return response


@router.get("/setup", response_class=HTMLResponse)
def setup_form(request: Request, session: Session = Depends(get_session)):
    if access.any_account(session):
        return RedirectResponse("/login", status_code=303)
    refused = _carried(request, "setup")
    return templates.TemplateResponse(request, "setup.html", {
        "name": refused.get("name", ""), "email": refused.get("email", ""), "error": refused.get("error", ""), "min": access.MIN_PASSWORD})


@router.post("/setup", response_class=HTMLResponse)
def setup(request: Request, name: str = Form(""), email: str = Form(""), password: str = Form(""), again: str = Form(""),
          session: Session = Depends(get_session)):
    """Create the first administrator. Works only while there is no account at all."""
    _same_origin(request)
    try:
        if password != again:
            raise access.AccessError("The two passwords are not the same.")
        access.create_first_administrator(session, name=name, email=email, password=password)
        token = access.sign_in(session, email, password)
    except access.AccessError as exc:
        session.rollback()
        if access.any_account(session):
            return RedirectResponse("/login", status_code=303)
        return _back_to("/setup", "setup", error=str(exc), name=name[:200], email=email[:254])
    session.commit()
    return _with_cookie(RedirectResponse("/hr/openings?msg=" + quote("Your administrator account is created. Add the other accounts under Accounts."),
                                         status_code=303), request, token)


@router.get("/account/password", response_class=HTMLResponse)
def password_form(request: Request, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    account = session.get(User, user.user_id) if user.user_id else None
    return templates.TemplateResponse(request, "password.html", {
        "error": _carried(request, "password").get("error", ""), "min": access.MIN_PASSWORD,
        "forced": bool(account and account.must_change_password)})


@router.post("/account/password", response_class=HTMLResponse)
def password_change(request: Request, current: str = Form(""), new: str = Form(""), again: str = Form(""),
                    user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    account = session.get(User, user.user_id) if user.user_id else None
    try:
        if account is None:
            raise access.AccessError("This account has no password to change.")
        if new != again:
            raise access.AccessError("The two new passwords are not the same.")
        access.change_own_password(session, account, current, new, keep_token=request.cookies.get(access.COOKIE))
    except access.AccessError as exc:
        return _back_to("/account/password", "password", error=str(exc))
    session.commit()
    home = "/" if user.user_type != "INTERVIEWER" else "/interview"
    return RedirectResponse(home + "?msg=" + quote("Your password is changed."), status_code=303)


def _accounts_page(request: Request, session: Session, msg: str = "", status_code: int = 200, new_account: dict | None = None,
                   made: dict | None = None):
    return templates.TemplateResponse(request, "users.html", {
        "users": session.scalars(select(User).order_by(User.name)).all(), "msg": msg,
        "schools": session.scalars(select(School).where(School.is_hiring_unit).order_by(School.name)).all(),  # closed ones too
        "USER_TYPES": access.USER_TYPES, "LEVELS": access.LEVELS, "min": access.MIN_PASSWORD,
        "new_account": new_account or {}, "made": made or {}, "mail_configured": emails.mail_is_configured(),
        "redirect_to": settings.EMAIL_REDIRECT_TO, "people": access.names(session),
    }, status_code=status_code)


@router.get("/admin/users", response_class=HTMLResponse)
def accounts(request: Request, msg: str = "", user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    return _accounts_page(request, session, msg, new_account=_carried(request, "account_new"),
                          made=_carried(request, "account_made"))


def _account_action(session: Session, action, done: str):
    try:
        said = action()
        session.commit()
        text = said if isinstance(said, str) else done  # an action may say what it did
    except access.AccessError as exc:
        session.rollback()
        text = "Not done. " + str(exc)
    return RedirectResponse("/admin/users?msg=" + quote(text), status_code=303)


def _account_or_404(session: Session, user_id: int) -> User:
    account = session.get(User, user_id)
    if account is None:
        raise HTTPException(status_code=404, detail="account not found")
    return account


def _send_welcome(request: Request, account: User, token: str, temporary: bool) -> bool:
    """The welcome email to a new account, with a link to choose its own password. Staff mail: it goes to the account's
    own address, or in test mode to the test address (`emails.send_to_staff`). Returns whether it went."""
    link = (settings.PUBLIC_BASE_URL or str(request.base_url).rstrip("/")) + "/reset/" + token
    how = ("The administrator who made it will also give you a temporary password. You can sign in with that, or choose "
           "your own now with this link:" if temporary else "To choose your password and sign in, open this link:")
    return emails.send_to_staff(account.email, "RecruitAI: your account", (
        f"Dear {account.name},\n\nA RecruitAI account has been made for you ({access.USER_TYPES.get(account.user_type, '')}). "
        f"{how}\n\n{link}\n\nThe link works once, for 3 days. After that, use \"Forgot your password?\" on the sign-in page."
        f"\n\nHuman Resources\n{settings.INSTITUTION_NAME}\n"))


@router.post("/admin/users")
def account_create(request: Request, name: str = Form(""), email: str = Form(""), user_type: str = Form(""),
                   password_mode: str = Form("temp"), password: str = Form(""),
                   school_id: list[str] = Form([]), department_id: list[str] = Form([]), level: list[str] = Form([]),
                   user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """An account in one step: who it is, what it may see, and how the person gets in."""
    rows = [{"school_id": s, "department_id": d, "level": lv}
            for s, d, lv in zip(school_id, department_id + [""] * len(school_id), level + [""] * len(school_id)) if s]
    by_link = password_mode == "link"
    try:
        if by_link and not emails.mail_is_configured():
            raise access.AccessError("Email is not set up on this system, so no link can be sent: give a temporary password instead.")
        account = access.create_account(
            session, name=name, email=email, user_type=user_type, password=None if by_link else password,
            grants=[(r["school_id"], int(r["department_id"]) if r["department_id"].isdigit() else None, r["level"]) for r in rows])
        token = access.welcome_link(session, account) if emails.mail_is_configured() else None
        session.commit()
    except access.AccessError as exc:
        session.rollback()
        # Back to the form, open, with what was typed (never the password) and the reason.
        return _back_to("/admin/users", "account_new", error=str(exc), v={
            "name": name, "email": email, "user_type": user_type, "password_mode": password_mode, "grants": rows})
    sent = _send_welcome(request, account, token, temporary=not by_link) if token else False
    if by_link:
        how = ([f"A welcome email went to {emails.staff_mail_goes_to(account.email)} with a link to choose their own password. "
                "It works once, for 3 days."] if sent else
               ["The welcome email could not be sent, so they have no way in yet. Open Change on their row and set a temporary "
                "password, or ask them to use \"Forgot your password?\" on the sign-in page."])
    else:
        how = ["Give them the temporary password yourself; they must choose their own when they first sign in."]
        if sent:
            how.append(f"A welcome email also went to {emails.staff_mail_goes_to(account.email)} with a link to choose their own "
                       "password instead (3 days).")
    grants = [f"{g.school.name}{', ' + g.department.name if g.department else ''} ({access.LEVELS[g.access_level]})" for g in account.grants]
    return _back_to("/admin/users", "account_made", name=account.name, email=account.email, user_type=account.user_type,
                    grants=grants, how=how, trouble=by_link and not sent)


def _kind_changed(dropped: int) -> str:
    return "Kind of account changed." + (f" {dropped} grant(s) it can no longer use were removed." if dropped else "")


@router.post("/admin/users/{user_id}/update")
def account_update(user_id: int, do: str = Form(""), user_type: str = Form(""), password: str = Form(""),
                   user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    account = _account_or_404(session, user_id)
    if do in ("close", "type") and account.user_id == user.user_id:
        return RedirectResponse("/admin/users?msg=" + quote("Not done. Ask another university administrator to change your own account."),
                                status_code=303)
    actions = {
        "close": (lambda: access.set_active(session, account, False), "Account closed. It can no longer sign in."),
        "open": (lambda: access.set_active(session, account, True), "Account opened again."),
        "type": (lambda: _kind_changed(access.set_user_type(session, account, user_type)), None),
        "password": (lambda: access.reset_password(session, account, password),
                     "Temporary password set. The person must choose their own at the next sign-in."),
    }
    if do not in actions:
        raise HTTPException(status_code=422, detail="unknown action")
    return _account_action(session, *actions[do])


@router.post("/admin/users/{user_id}/grants")
def account_grant(user_id: int, school_id: str = Form(""), department_id: str = Form(""), level: str = Form(""),
                  user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    account = _account_or_404(session, user_id)
    department = int(department_id) if department_id.isdigit() else None
    return _account_action(session, lambda: access.grant(session, account, school_id, department, level), "Access granted.")


@router.post("/admin/users/{user_id}/grants/{grant_id}/level")
def account_grant_level(user_id: int, grant_id: int, level: str = Form(""),
                        user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Change the level of access an account already has, without choosing the school again."""
    account = _account_or_404(session, user_id)
    return _account_action(session, lambda: access.set_grant_level(session, account, grant_id, level), "Level changed.")


@router.post("/admin/users/{user_id}/grants/{grant_id}/remove")
def account_revoke(user_id: int, grant_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    account = _account_or_404(session, user_id)
    return _account_action(session, lambda: access.revoke(session, account, grant_id), "Access removed.")


# --- interviews: the panel, appointments, attendance, the merit list, the result (backend.interviews) ----------


def _next_step(row: dict) -> tuple[str, str]:
    """What happens next for a short-listed candidate, in a few words, and its colour (the Interviews list)."""
    a, i, result, offer = row["a"], row["interview"], row["result"], row["offer"]
    letters = (row["invitation"], row["letter"], row["offer_letter"])
    if a.status == states.WITHDRAWN:
        return "Withdrawn", ""
    # A letter that can still go (not one past its time, such as an invitation to an interview already held)
    if any(d is not None and d.status in ("DRAFT", "APPROVED") and emails.problem_with(d) is None for d in letters):
        return "Letter to approve", "amber"
    # A letter that should go but cannot as it stands: say so, rather than carry on as if all were well.
    # (One that can no longer go at all, such as the invitation to an interview already past, is left aside.)
    stuck = [d for d in letters if d is not None and d.status in ("DRAFT", "APPROVED") and not emails._invitation_out_of_date(d)]
    if any(not d.to_address for d in stuck):
        return "No email address: add one", "red"
    if any(emails.problem_with(d) for d in stuck):
        return "Letter to finish", "amber"
    if result is None:
        if i is None:
            return "Arrange the interview", "purple"
        if i.status == interviews.ABSENT:
            return "Absent: arrange again or record", "red"
        if i.marks:
            return "Record the result", "purple"
        if interviews.as_utc(i.scheduled_at) > datetime.now(timezone.utc):
            return ("Cannot attend: move it", "amber") if i.candidate_reply == "DECLINED" else ("Interview to come", "")
        return "Waiting for marks", ""
    if a.status == states.SELECTED:
        if offer is None:
            return "Make the offer", "purple"
        if offer.reply is None:
            return "Waiting for the answer", ""
        return ("Offer accepted", "green") if offer.reply == offers.ACCEPTED else ("Offer declined", "red")
    return "Done", ""


# The Interviews tab groups its candidates by who must act next, read from the row's next step, and opens a row on
# the one form that step needs; the other forms wait under "More" (redesign planned with the user, 2026-12-04).
_WAITING_ON_OTHERS = frozenset({"Interview to come", "Waiting for marks", "Waiting for the answer"})
_FINISHED = frozenset({"Done", "Offer accepted", "Offer declined", "Withdrawn"})
_OPENS_ON = {"Arrange the interview": ("schedule",), "Cannot attend: move it": ("schedule",),
             "Absent: arrange again or record": ("schedule", "result"), "Record the result": ("result",),
             "Make the offer": ("offer",)}


def _who_acts(next_step: str) -> str:
    """"you" (HR has something to do), "others" (the candidate or the panel), or "done"."""
    if next_step in _FINISHED:
        return "done"
    return "others" if next_step in _WAITING_ON_OTHERS else "you"


def _row_forms(row: dict, can_edit: bool, can_approve: bool, refused_form: str | None = None) -> None:
    """Which forms a row may show: those its next step needs (open), and the rest (under "More")."""
    a, offer = row["a"], row["offer"]
    allowed = []
    if can_edit and row["can_schedule"]:
        allowed.append("schedule")
    if can_edit and row["can_absent"]:
        allowed.append("absent")
    if can_approve and row["results"]:
        allowed.append("result")
    if can_approve and a.status == states.SELECTED and not (offer is not None and offer.reply):
        allowed.append("offer")
    first = [f for f in allowed if f in _OPENS_ON.get(row["next"][0], ()) or f == refused_form]
    row["primary"], row["more"] = first, [f for f in allowed if f not in first]


def _interview_rows(session: Session, opening: JobOpening) -> list[dict]:
    """Every short-listed candidate of the opening, with where each stands after short-listing."""
    rows = []
    for a in session.scalars(select(Application).where(Application.opening_id == opening.opening_id,
                                                       Application.status.in_(gate2.DECIDED))
                             .order_by(Application.application_id)):
        if not interviews.is_short_listed(session, a):
            continue
        personal = session.get(CandidatePersonalDetails, a.candidate_id)
        interview = interviews.current_interview(session, a.application_id)
        result = interviews.current_result(session, a.application_id)
        started = interview is not None and interviews.as_utc(interview.scheduled_at) <= datetime.now(timezone.utc)
        rows.append({
            "a": a, "name": a.applicant_name or (personal.full_name if personal else None),
            "interview": interview, "result": result, "average": interviews.average(interview),
            "invitation": emails.active_draft(session, a.application_id, emails.INVITATION),
            "letter": emails.active_draft(session, a.application_id, emails.RESULT),
            "can_schedule": a.status in (states.HR_APPROVED, states.CONTACTED, states.INTERVIEW_SCHEDULED) and result is None
                            and not (interview is not None and interview.marks),
            "can_absent": interview is not None and interview.status == interviews.SCHEDULED and started
                          and not interview.marks and result is None,
            "results": [r for r in interviews.RESULTS if interviews.result_problem(session, a, r) is None],
            "offer": offers.current(session, a.application_id),
            "offer_letter": emails.active_draft(session, a.application_id, emails.OFFER),
        })
        row = rows[-1]
        row["next"] = _next_step(row)
        row["group"] = _who_acts(row["next"][0])
        # The letters worth showing: not a draft that can no longer go (an invitation to a past or missed interview).
        row["letters"] = [(title, d) for title, d in (("Invitation", row["invitation"]), ("Result letter", row["letter"]),
                                                      ("Offer letter", row["offer_letter"]))
                          if d is not None and (d.status == "SENT" or not emails._invitation_out_of_date(d))]
        row["not_selectable"] = (interviews.result_problem(session, a, states.SELECTED)
                                 if row["results"] and states.SELECTED not in row["results"] and a.status != states.SELECTED
                                 else None)
    return rows


@router.get("/hr/openings/{opening_id}/interviews", response_class=HTMLResponse)
def opening_interviews(request: Request, opening_id: int, msg: str = "", user: Principal = Depends(current_user),
                       session: Session = Depends(get_session)):
    opening = _opening_or_404(session, opening_id)
    members = interviews.panel(session, opening_id)
    on = {m.user_id for m in members}
    rights, refused = _rights(request, opening), _carried(request, f"interviews:{opening_id}")
    rows = _interview_rows(session, opening)
    for row in rows:
        mine = refused.get("form") if refused and refused.get("app") == row["a"].application_id else None
        _row_forms(row, rights["can_edit"], rights["can_approve"], mine)
    return templates.TemplateResponse(request, "interviews.html", {
        "o": opening, "msg": msg, "members": members, "rows": rows,
        "accepting": intake.is_accepting(opening),
        "merit": [{**r, "differences": len(crosscheck.differences(r["a"])),
                   # the name typed on the form, or else the one read from the resume (a resume HR uploaded has no form)
                   "name": r["a"].applicant_name or getattr(session.get(CandidatePersonalDetails, r["a"].candidate_id), "full_name", None)}
                  for r in interviews.merit_list(session, opening)],
        "candidates": [u for u in interviews.interviewers(session) if u.user_id not in on],
        "MODES": interviews.MODES, "RESULTS": interviews.RESULTS, "CRITERIA": interviews.scheme_for(session, opening),
        "MAX_TOTAL": interviews.max_total(interviews.scheme_for(session, opening)),
        "panel_parts": views.INTERVIEWER_PARTS, "panel_show": views.interviewer_visibility(session, opening),
        "manages": user.manages_accounts,
        "posts": interviews.posts_summary(session, opening), "DEFAULT_LENGTH": interviews.DEFAULT_LENGTH,
        "refused": refused,
        "mail_configured": emails.mail_is_configured(), "redirect_to": settings.EMAIL_REDIRECT_TO,
        "people": access.names(session), "PLACEHOLDER": emails.PLACEHOLDER,
        **rights,
    })


def _interviews_back(opening_id: int, text: str, failed: bool = False, application_id: int | None = None) -> RedirectResponse:
    return _told(f"/hr/openings/{opening_id}/interviews", text, failed=failed,
                 anchor=f"#app-{application_id}" if application_id else "#panel")


@router.get("/hr/openings/{opening_id}/merit", response_class=HTMLResponse)
def merit_page(request: Request, opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """The merit list as the Selection Committee signs it: to print or save as PDF."""
    from backend import merit

    data = merit.build(session, _opening_or_404(session, opening_id))
    return templates.TemplateResponse(request, "merit.html", {**data, "today": datetime.now(timezone.utc),
                                                              "RESULTS": interviews.RESULTS})


@router.get("/hr/openings/{opening_id}/merit.xlsx")
def merit_download(opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    from backend import merit

    opening = _opening_or_404(session, opening_id)
    return Response(content=merit.workbook(merit.build(session, opening)),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{opening.reference}-merit-list.xlsx"',
                             "Cache-Control": "no-store"})


@router.post("/hr/openings/{opening_id}/panel")
def panel_add(opening_id: int, user_id: str = Form(""), user: Principal = Depends(current_user),
              session: Session = Depends(get_session)):
    opening = _opening_or_404(session, opening_id)
    try:
        interviews.add_to_panel(session, opening, int(user_id) if user_id.isdigit() else -1, user.actor)
    except interviews.InterviewError as exc:
        session.rollback()
        return _interviews_back(opening_id, "Not added. " + str(exc), failed=True)
    session.commit()
    return _interviews_back(opening_id, "Added to the panel. They now see this opening's short-listed candidates.")


@router.post("/hr/openings/{opening_id}/panel/new")
def panel_new_interviewer(request: Request, opening_id: int, name: str = Form(""), email: str = Form(""),
                          user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """HR makes an interviewer account for someone new and puts them on this panel in one step (built 2026-12-06).
    Whoever may change this opening's panel may do it; the person chooses their own password from the welcome email."""
    opening = _opening_or_404(session, opening_id)
    try:
        if not emails.mail_is_configured():
            raise access.AccessError("Email is not set up on this system, so the welcome link cannot be sent. Ask the "
                                     "university administrator to make the account on the Accounts page.")
        known = session.scalar(select(User).where(User.email == email.strip().lower()))
        if known is not None and known.user_type == "INTERVIEWER" and interviews.on_panel(session, known.user_id, opening_id):
            raise access.AccessError(f"{known.name} has an interviewer account with this address and is on this panel already.")
        account = access.create_interviewer(session, name=name, email=email, actor=user.actor)
        interviews.add_to_panel(session, opening, account.user_id, user.actor)
        token = access.welcome_link(session, account)
        session.commit()
    except (access.AccessError, interviews.InterviewError) as exc:
        session.rollback()
        return _back_to(f"/hr/openings/{opening_id}/interviews#new-interviewer", f"interviews:{opening_id}",
                        form="new_interviewer", error=str(exc), v={"name": name, "email": email})
    if _send_welcome(request, account, token, temporary=False):
        how = (f"A welcome email went to {emails.staff_mail_goes_to(account.email)} with a link to choose their password "
               "(it works once, for 3 days).")
    else:
        how = ("The welcome email could not be sent, so they have no way in yet: ask them to use \"Forgot your password?\" "
               "on the sign-in page, or ask the university administrator to set a temporary password.")
    return _interviews_back(opening_id, f"Interviewer account made for {account.name} and added to the panel. {how}",
                            failed=False)


@router.post("/hr/openings/{opening_id}/panel/email")
def panel_email(opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Send each panel member their interviews to come (staff mail; no candidate is written to)."""
    opening = _opening_or_404(session, opening_id)
    try:
        counts = interviews.send_panel_schedules(session, opening)
    except interviews.InterviewError as exc:
        return _interviews_back(opening_id, "Not sent. " + str(exc), failed=True)
    parts = [f"{counts['sent']} panel member(s) sent their schedule"
             + (f", as test copies to {settings.EMAIL_REDIRECT_TO}; no panel member received it" if settings.EMAIL_REDIRECT_TO and counts["sent"] else "")]
    if counts["none"]:
        parts.append(f"{counts['none']} with no interview to come, so not written to")
    if counts["failed"]:
        parts.append(f"{counts['failed']} not accepted by the mail server; try again")
    return _interviews_back(opening_id, "; ".join(parts) + ".", failed=bool(counts["failed"]) and not counts["sent"])


@router.post("/hr/openings/{opening_id}/panel/{member_id}/remove")
def panel_remove(opening_id: int, member_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    opening = _opening_or_404(session, opening_id)
    try:
        interviews.remove_from_panel(session, opening, member_id)
    except interviews.InterviewError as exc:
        session.rollback()
        return _interviews_back(opening_id, "Not removed. " + str(exc), failed=True)
    session.commit()
    return _interviews_back(opening_id, "Removed from the panel.")


@router.post("/hr/applications/{application_id}/interview")
def interview_schedule(application_id: int, when: str = Form(""), mode: str = Form(""), place: str = Form(""),
                       minutes: str = Form(""), user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    a = _application_or_404(session, application_id, lock=True)
    typed = when.strip()
    try:
        moment = datetime.fromisoformat(typed) if typed else None
    except ValueError:
        moment = None
    previous = interviews.current_interview(session, application_id)
    again = previous is not None and previous.status != interviews.ABSENT  # after an absence it is a new one
    try:
        if typed and moment is None:
            raise interviews.InterviewError("Enter a valid date and time.")
        interviews.schedule(session, a, moment, mode, place, user.actor, minutes=minutes)
    except interviews.InterviewError as exc:
        session.rollback()
        return _back_to(f"/hr/openings/{a.opening_id}/interviews#app-{application_id}", f"interviews:{a.opening_id}",
                        app=application_id, form="schedule", error=str(exc),
                        v={"when": when, "mode": mode, "place": place, "minutes": minutes})
    session.commit()
    return _interviews_back(a.opening_id, ("Interview moved." if again else "Interview arranged.")
                            + " The invitation is drafted below: read it and approve it to send it.", application_id=application_id)


@router.post("/hr/applications/{application_id}/interview/absent")
def interview_absent(application_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    a = _application_or_404(session, application_id, lock=True)
    try:
        interviews.mark_absent(session, a, user.actor)
    except interviews.InterviewError as exc:
        session.rollback()
        return _interviews_back(a.opening_id, "Not marked. " + str(exc), failed=True, application_id=application_id)
    session.commit()
    return _interviews_back(a.opening_id, "Marked absent. Arrange the interview again, or record Not selected.",
                            application_id=application_id)


@router.post("/hr/applications/{application_id}/offer")
def offer_make(application_id: int, joining_date: str = Form(""), answer_by: str = Form(""), report_to: str = Form(""),
               pay_level: str = Form(""), notes: str = Form(""), user: Principal = Depends(current_user),
               session: Session = Depends(get_session)):
    """The offer of appointment to a selected candidate: its terms, and the letter drafted for approval."""
    a = _application_or_404(session, application_id, lock=True)
    errors: dict[str, str] = {}
    joining, by = _parse_date(joining_date, "joining_date", errors), _parse_date(answer_by, "answer_by", errors)
    try:
        if errors:
            raise offers.OfferError("Enter the dates as dates.")
        offers.make(session, a, joining=joining, answer_by=by, report_to=report_to, pay_level=pay_level, notes=notes,
                    actor=user.actor)
    except offers.OfferError as exc:
        session.rollback()
        return _back_to(f"/hr/openings/{a.opening_id}/interviews#app-{application_id}", f"interviews:{a.opening_id}",
                        app=application_id, form="offer", error=str(exc),
                        v={"joining_date": joining_date, "answer_by": answer_by, "report_to": report_to, "pay_level": pay_level,
                           "notes": notes})
    went = emails.last_sent(session, a.application_id, emails.OFFER)
    session.commit()
    if went is not None:
        return _interviews_back(a.opening_id, "Changed offer recorded. The candidate cannot answer until it is sent: read the "
                                "letter below and approve it. It says it replaces the offer sent on "
                                f"{interviews.as_utc(went.sent_at).astimezone():%d-%m-%Y}.", application_id=application_id)
    return _interviews_back(a.opening_id, "Offer recorded. The letter is drafted below: read it and approve it to send it.",
                            application_id=application_id)


@router.post("/hr/applications/{application_id}/result")
def interview_result(application_id: int, result: str = Form(""), reason: str = Form(""),
                     user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    a = _application_or_404(session, application_id, lock=True)
    try:
        interviews.record_result(session, a, result, reason, user.actor)
    except interviews.InterviewError as exc:
        session.rollback()
        return _back_to(f"/hr/openings/{a.opening_id}/interviews#app-{application_id}", f"interviews:{a.opening_id}",
                        app=application_id, form="result", error=str(exc), v={"result": result, "reason": reason})
    session.commit()
    return _interviews_back(a.opening_id, "Result recorded. The letter is drafted below: read it and approve it to send it. "
                            "The panel no longer sees this candidate.", application_id=application_id)


# --- letters across openings, and a message HR writes for a group (gap review, 2026-11-25) ---------------------


def _my_openings(session: Session, user: Principal, needed: str = access.VIEW) -> list[JobOpening]:
    return [o for o in session.scalars(select(JobOpening).where(access.opening_filter(user)).order_by(JobOpening.opening_id.desc()))
            if user.may(needed, o.school_id, o.department_id)]


@router.get("/hr/letters", response_class=HTMLResponse)
def letters_page(request: Request, msg: str = "", kind: str = "", opening: int | None = None, with_sent: str = "",
                 user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """The letters to candidates: those waiting for a person (and, with with_sent=1, those sent too), from all the openings this
    account may see or from one of them. The one list of letters (clean-up step 3)."""
    mine = _my_openings(session, user)
    only = next((o for o in mine if o.opening_id == opening), None) if opening is not None else None
    if opening is not None and only is None:
        raise HTTPException(status_code=404, detail="opening not found")
    rows, counts = _filtered(_email_rows(session, [only.opening_id] if only else [o.opening_id for o in mine]), kind,
                             waiting_only=not with_sent)
    for r in rows:
        r["can_send"] = r["can_send"] and user.may(access.APPROVE, r["o"].school_id, r["o"].department_id)
        r["can_discard"] = user.may(access.VIEW_EDIT, r["o"].school_id, r["o"].department_id)
    keep = "&".join(x for x in ((f"opening={only.opening_id}" if only else ""), ("with_sent=1" if with_sent else "")) if x)
    return templates.TemplateResponse(request, "letters.html", {
        "rows": rows, "msg": msg, "kind": kind if kind in _LETTER_KINDS else "", "counts": counts, "KINDS": _LETTER_KINDS,
        "here": "/hr/letters" + (f"?{keep}" if keep else ""), "only": only, "sent": bool(with_sent), "keep": keep,
        "o": only, "accepting": intake.is_accepting(only) if only else False,
        "can_write": bool(_my_openings(session, user, access.VIEW_EDIT)),
        "sendable": len([r for r in rows if r["can_send"]]),
        "mail_configured": emails.mail_is_configured(), "redirect_to": settings.EMAIL_REDIRECT_TO,
    })


@router.post("/hr/letters")
async def letters_act(request: Request, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Approve and send, or discard, the ticked letters, each only where this account may."""
    form = await request.form()
    ticked = {int(v) for v in form.getlist("draft_id") if str(v).isdigit()}
    kind, do = str(form.get("kind") or ""), str(form.get("do") or "approve")
    keep = str(form.get("keep") or "")
    keep = keep if all(part.split("=")[0] in ("opening", "with_sent") and part.split("=")[-1].isdigit() for part in keep.split("&") if part) else ""
    rows = [r for r in _email_rows(session, [o.opening_id for o in _my_openings(session, user)]) if r["d"].draft_id in ticked]
    if do == "discard":
        mine = [r["d"] for r in rows if user.may(access.VIEW_EDIT, r["o"].school_id, r["o"].department_id)
                and r["d"].status in ("DRAFT", "APPROVED")]
        for draft in mine:
            emails.discard(session, draft)
        text = f"{len(mine)} letter(s) discarded. Nothing was sent." if mine else "Nothing was ticked."
    else:
        mine = [r["d"] for r in rows if user.may(access.APPROVE, r["o"].school_id, r["o"].department_id)]
        text = emails.summarise_sending(emails.approve_and_send(session, mine, actor=user.actor))
    session.commit()
    return RedirectResponse("/hr/letters?" + (f"{keep}&" if keep else "") + (f"kind={quote(kind)}&" if kind in _LETTER_KINDS else "")
                            + "msg=" + quote(text), status_code=303)


def _letter_or_404(session: Session, user: Principal, draft_id: int) -> tuple[EmailDraft, Application]:
    """A letter of an application this account may see; anything else does not exist as far as it is concerned."""
    draft = session.get(EmailDraft, draft_id)
    a = session.get(Application, draft.application_id) if draft is not None else None
    if a is None or a.opening is None or not user.may(access.VIEW, a.opening.school_id, a.opening.department_id):
        raise HTTPException(status_code=404, detail="letter not found")
    return draft, a


def _letter_back(back: str) -> str:
    """Where a letter was opened from (an application, an opening's Interviews, the Letters page): a page of this site."""
    back = _safe_next(back or "")
    return back if back.startswith("/hr/") else ""


@router.get("/hr/letters/{draft_id}", response_class=HTMLResponse)
def letter_page(request: Request, draft_id: int, msg: str = "", back: str = "", user: Principal = Depends(current_user),
                session: Session = Depends(get_session)):
    """One letter on its own page, the one place a letter is read, changed, reworded, approved or discarded
    (clean-up step 3); `back` is the page it was opened from."""
    draft, a = _letter_or_404(session, user, draft_id)
    personal = session.get(CandidatePersonalDetails, a.candidate_id)
    scope = (a.opening.school_id, a.opening.department_id)
    return templates.TemplateResponse(request, "letter.html", {
        "d": draft, "a": a, "o": a.opening, "msg": msg, "kind": _LETTER_KINDS.get(draft.kind, draft.kind),
        "name": a.applicant_name or (personal.full_name if personal else None), "problem": emails.problem_with(draft),
        "can_edit": user.may(access.VIEW_EDIT, *scope), "can_approve": user.may(access.APPROVE, *scope),
        "mail_configured": emails.mail_is_configured(), "redirect_to": settings.EMAIL_REDIRECT_TO,
        "people": access.names(session), "back": _letter_back(back), "PLACEHOLDER": emails.PLACEHOLDER,
    })


@router.post("/hr/letters/{draft_id}")
def letter_act(draft_id: int, do: str = Form("save"), to_address: str = Form(""), subject: str = Form(""), body: str = Form(""),
               back: str = Form(""), user: Principal = Depends(current_user), session: Session = Depends(get_session),
               provider: LLMProvider = Depends(get_provider)):
    """Save, reword, approve (and send where a mail server is set), or discard one letter. Whatever is in the boxes is
    taken first, whichever button is pressed. Once a letter is sent or discarded, back to the page it was opened from."""
    draft, a = _letter_or_404(session, user, draft_id)
    scope = (a.opening.school_id, a.opening.department_id)
    came_from = _letter_back(back)
    here = f"/hr/letters/{draft_id}" + (f"?back={quote(came_from, safe='/')}" if came_from else "")
    back = here
    try:
        if not user.may(access.VIEW_EDIT, *scope) or (do == "approve" and not user.may(access.APPROVE, *scope)):
            raise emails.DraftError("Your account may not " + ("approve" if do == "approve" else "change") + " this letter.")
        if do == "discard":
            emails.discard(session, draft)
            session.commit()
            return _told(came_from or here, "Discarded. Nothing was sent.")
        emails.edit(session, draft, to_address, subject, body)
        session.commit()
        if do == "reword":
            emails.reword(session, draft, provider)
            session.commit()
            return _told(here, "Reworded by the language model. Read it before approving.")
        if do == "approve":
            if draft.status == "DRAFT":
                emails.approve(session, draft, user.actor)
                session.commit()
            emails.send(session, draft, actor=user.actor)
            session.commit()
            return _told(came_from or here, f"Sent as a test copy to {settings.EMAIL_REDIRECT_TO}; the app treats it as sent. The candidate "
                               "received nothing." if draft.redirected else "Approved and sent.")
        return _told(back, "Saved.")
    except emails.DraftError as exc:
        session.commit()  # what was saved before the refusal (an edit before an approval that failed) is kept
        return _told(back, str(exc), failed=True)


@router.get("/hr/openings/{opening_id}/record", response_class=HTMLResponse)
def opening_record(request: Request, opening_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Everything about one opening on one page, to print or keep."""
    from backend import reports

    data = reports.opening_record(session, _opening_or_404(session, opening_id))
    return templates.TemplateResponse(request, "opening_record.html", {**data, "people": access.names(session),
                                                                       "today": datetime.now(timezone.utc)})


@router.get("/hr/reports", response_class=HTMLResponse)
def reports_page(request: Request, msg: str = "", user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Every count in one place, over the openings this account may see (the whole university for an administrator):
    applications by school, opening and channel; reserved posts against selections; how long each stage takes."""
    from backend import reports

    openings = _my_openings(session, user)
    return templates.TemplateResponse(request, "reports.html", {
        "d": reporting.dashboard(session, None if user.is_admin else openings), "university": user.is_admin,
        "reservation": reports.reservation(session, openings), "timing": reports.timing(session, openings),
        "STAGES": reports.STAGES, "today": datetime.now(timezone.utc), "msg": msg,
    })


@router.get("/hr/messages/new", response_class=HTMLResponse)
def message_form(request: Request, opening_id: int | None = None, application_id: int | None = None,
                 user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    openings = _my_openings(session, user, access.VIEW_EDIT)
    if not openings:
        raise access.Forbidden("Your account may not write to candidates: it can change no opening.")
    refused = _carried(request, "message_new")
    v = refused.get("v") or {"opening_ids": [opening_id] if opening_id else [], "subject": "", "body": "",
                             "group": messages.PICKED if application_id else "", "picked": [application_id] if application_id else []}
    people = []  # everyone who may be ticked: not withdrawn, in an opening this account may change
    for a in session.scalars(select(Application).where(Application.opening_id.in_([o.opening_id for o in openings]),
                                                       Application.status != states.WITHDRAWN)
                             .order_by(Application.opening_id.desc(), Application.application_id)):
        personal = session.get(CandidatePersonalDetails, a.candidate_id)
        people.append({"a": a, "o": a.opening, "name": a.applicant_name or (personal.full_name if personal else None),
                       # which groups it is in, so the page can say who a group's message would reach before drafting
                       "groups": [g for g in messages.GROUPS if g != messages.PICKED and messages.in_group(session, a, g)]})
    return templates.TemplateResponse(request, "message_new.html", {
        "openings": openings, "v": v, "error": refused.get("error"), "GROUPS": messages.GROUPS, "TOKENS": messages.TOKENS,
        "people": people, "PICKED": messages.PICKED,
    })


@router.post("/hr/messages")
async def message_create(request: Request, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    form = await request.form()
    allowed = {o.opening_id for o in _my_openings(session, user, access.VIEW_EDIT)}
    chosen = [int(v) for v in form.getlist("opening_id") if str(v).isdigit() and int(v) in allowed]
    group, subject, body = str(form.get("group") or ""), str(form.get("subject") or ""), str(form.get("body") or "")
    how = str(form.get("how") or "")
    if how == "pick":
        group = messages.PICKED  # the "Candidates I pick" tab: what is ticked there, whatever group was chosen before
    elif how == "group" and group == messages.PICKED:
        group = ""
    picked = {int(v) for v in form.getlist("application_id") if str(v).isdigit()}
    try:
        # Ticked candidates may come from any opening this account may change, ticked above or not.
        drafts = messages.draft_for_group(session, sorted(allowed) if group == messages.PICKED else chosen, group, subject, body,
                                          picked)
    except messages.MessageError as exc:
        session.rollback()
        return _back_to("/hr/messages/new", "message_new", error=str(exc),
                        v={"opening_ids": chosen, "group": group, "subject": subject, "body": body, "picked": sorted(picked)})
    session.commit()
    return RedirectResponse("/hr/letters?kind=MESSAGE&msg=" + quote(
        f"{len(drafts)} message(s) drafted, one per candidate. Read them, tick, and approve to send."), status_code=303)


@router.post("/hr/openings/{opening_id}/interviews/schedule-many")
async def interview_schedule_many(request: Request, opening_id: int, user: Principal = Depends(current_user),
                                  session: Session = Depends(get_session)):
    opening = _opening_or_404(session, opening_id)
    form = await request.form()
    ids = {int(v) for v in form.getlist("application_id") if str(v).isdigit()}
    chosen = [a for a in session.scalars(select(Application).where(Application.opening_id == opening.opening_id)
                                         .order_by(Application.application_id)) if a.application_id in ids]
    start_text, minutes = str(form.get("start") or "").strip(), str(form.get("minutes") or "")
    mode, place = str(form.get("mode") or ""), str(form.get("place") or "")
    try:
        try:
            start = datetime.fromisoformat(start_text) if start_text else None
        except ValueError:
            raise interviews.InterviewError("Enter a valid date and time for the first interview.")
        made = interviews.schedule_many(session, chosen, start, minutes, mode, place, user.actor)
    except interviews.InterviewError as exc:
        session.rollback()
        return _back_to(f"/hr/openings/{opening_id}/interviews#many", f"interviews:{opening_id}", form="many", error=str(exc),
                        v={"start": start_text, "minutes": minutes, "mode": mode, "place": place, "ids": sorted(ids)})
    session.commit()
    return _told(f"/hr/openings/{opening_id}/interviews", f"{len(made)} interview(s) arranged, one after another. "
                 "An invitation is drafted for each: approve them on the Letters page.", anchor="#many")


# --- schools and departments (the university administrator's) -----------------------


@router.get("/admin/schools", response_class=HTMLResponse)
def schools_page(request: Request, msg: str = "", user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    rows = session.scalars(select(School).order_by(School.name)).all()
    open_counts: dict[str, int] = {}
    for school_id in session.scalars(select(JobOpening.school_id).where(JobOpening.status == "OPEN")):
        open_counts[school_id] = open_counts.get(school_id, 0) + 1
    return templates.TemplateResponse(request, "schools.html", {
        "msg": msg, "schools": [s for s in rows if s.closed_at is None] + [s for s in rows if s.closed_at is not None],
        "regulators": school_admin.regulators(session), "open_counts": open_counts,
        "new_school": _carried(request, "school_new"),
    })


def _school_or_404(session: Session, school_id: str) -> School:
    school = session.get(School, school_id)
    if school is None:
        raise HTTPException(status_code=404, detail="school not found")
    return school


def _department_or_404(session: Session, department_id: int) -> Department:
    department = session.get(Department, department_id)
    if department is None:
        raise HTTPException(status_code=404, detail="department not found")
    return department


def _school_action(session: Session, action, done, anchor: str = "") -> RedirectResponse:
    """Run a change; back to the Schools page saying what happened. `done` is the message, or makes it from the result."""
    try:
        result = action()
        session.commit()
    except school_admin.SchoolError as exc:
        session.rollback()
        return _told("/admin/schools", "Not done. " + str(exc), failed=True, anchor=anchor)
    return _told("/admin/schools", done(result) if callable(done) else done, anchor=anchor)


def _openings_closed(n: int) -> str:
    return f" {n} open opening(s) were closed with it." if n else ""


@router.post("/admin/schools")
def school_add(name: str = Form(""), faculty: str = Form(""), regulator_id: str = Form(""), overlay_regulator_id: str = Form(""),
               user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    try:
        school = school_admin.add_school(session, name=name, faculty=faculty, regulator_id=regulator_id,
                                         overlay_regulator_id=overlay_regulator_id)
        session.commit()
    except school_admin.SchoolError as exc:
        session.rollback()
        return _back_to("/admin/schools", "school_new", error=str(exc), v={
            "name": name, "faculty": faculty, "regulator_id": regulator_id, "overlay_regulator_id": overlay_regulator_id})
    return _told("/admin/schools", f"School added as {school.school_id}. Add its departments below if it has any.",
                 anchor=f"#school-{school.school_id}")


@router.post("/admin/schools/{school_id}/update")
def school_update(school_id: str, name: str = Form(""), faculty: str = Form(""), regulator_id: str = Form(""),
                  overlay_regulator_id: str = Form(""), user: Principal = Depends(current_user),
                  session: Session = Depends(get_session)):
    school = _school_or_404(session, school_id)
    return _school_action(session, lambda: school_admin.update_school(
        session, school, name=name, faculty=faculty, regulator_id=regulator_id, overlay_regulator_id=overlay_regulator_id),
        "School updated.", f"#school-{school_id}")


@router.post("/admin/schools/{school_id}/close")
def school_close(school_id: str, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    school = _school_or_404(session, school_id)
    return _school_action(session, lambda: school_admin.close_school(session, school),
                          lambda n: "School closed. It is offered for nothing new; its records stay." + _openings_closed(n),
                          f"#school-{school_id}")


@router.post("/admin/schools/{school_id}/reopen")
def school_reopen(school_id: str, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    school = _school_or_404(session, school_id)
    return _school_action(session, lambda: school_admin.reopen_school(session, school),
                          "School opened again. Its closed openings stay closed; reopen the ones you want from their pages.",
                          f"#school-{school_id}")


@router.post("/admin/schools/{school_id}/departments")
def department_add(school_id: str, name: str = Form(""), user: Principal = Depends(current_user),
                   session: Session = Depends(get_session)):
    school = _school_or_404(session, school_id)
    return _school_action(session, lambda: school_admin.add_department(session, school, name), "Department added.",
                          f"#school-{school_id}")


@router.post("/admin/departments/{department_id}/rename")
def department_rename(department_id: int, name: str = Form(""), user: Principal = Depends(current_user),
                      session: Session = Depends(get_session)):
    department = _department_or_404(session, department_id)
    return _school_action(session, lambda: school_admin.rename_department(session, department, name), "Department renamed.",
                          f"#school-{department.school_id}")


@router.post("/admin/departments/{department_id}/close")
def department_close(department_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    department = _department_or_404(session, department_id)
    return _school_action(session, lambda: school_admin.close_department(session, department),
                          lambda n: "Department closed. It is offered for no new opening; its records stay." + _openings_closed(n),
                          f"#school-{department.school_id}")


@router.post("/admin/departments/{department_id}/reopen")
def department_reopen(department_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    department = _department_or_404(session, department_id)
    return _school_action(session, lambda: school_admin.reopen_department(session, department), "Department opened again.",
                          f"#school-{department.school_id}")


# --- a forgotten password --------------------------------------------------------

_RESET_SENT = ("If there is an account with that address, a link to choose a new password has been sent to it. "
               "The link works once, for 30 minutes.")


@router.get("/forgot", response_class=HTMLResponse)
def forgot_form(request: Request, sent: str = ""):
    return templates.TemplateResponse(request, "forgot.html", {
        "available": emails.mail_is_configured(), "sent": (_RESET_SENT + (
            " Test mode: it goes to the test mailbox, not to the account's own address." if settings.EMAIL_REDIRECT_TO else "")
        ) if sent and emails.mail_is_configured() else ""})


@router.post("/forgot", response_class=HTMLResponse)
def forgot(request: Request, email: str = Form(""), session: Session = Depends(get_session)):
    """Email a reset link to the account's own address. The answer is the same whether or not there is such an account."""
    _same_origin(request)
    if not emails.mail_is_configured():
        return RedirectResponse("/forgot", status_code=303)
    made = access.start_password_reset(session, email)
    session.commit()
    if made is not None:
        account, token = made
        link = (settings.PUBLIC_BASE_URL or str(request.base_url).rstrip("/")) + "/reset/" + token
        emails.send_to_staff(account.email, "RecruitAI: choose a new password", (
            f"Dear {account.name},\n\nA new password was asked for on your RecruitAI account. To choose one, open this link "
            f"within 30 minutes:\n\n{link}\n\nIt works once. If you did not ask for this, ignore this message: your password "
            f"has not been changed.\n\nHuman Resources\n{settings.INSTITUTION_NAME}\n"))
    return RedirectResponse("/forgot?sent=1", status_code=303)


@router.get("/reset/{token}", response_class=HTMLResponse)
def reset_form(request: Request, token: str, session: Session = Depends(get_session)):
    live = access.reset_is_live(session, token)
    return templates.TemplateResponse(request, "reset.html", {
        "live": live, "token": token, "error": _carried(request, "reset").get("error", ""), "min": access.MIN_PASSWORD},
        status_code=200 if live else 410)


@router.post("/reset/{token}", response_class=HTMLResponse)
def reset(request: Request, token: str, new: str = Form(""), again: str = Form(""), session: Session = Depends(get_session)):
    _same_origin(request)
    try:
        if new != again:
            raise access.AccessError("The two passwords are not the same.")
        access.finish_password_reset(session, token, new)
    except access.AccessError as exc:
        session.rollback()
        return _back_to(f"/reset/{token}", "reset", error=str(exc))
    session.commit()
    return RedirectResponse("/login?said=changed", status_code=303)


# --- the interview panel's view (Section 17.5) -------------------------------------


def _shortlisted_or_404(session: Session, application_id: int) -> tuple[Application, HrDecision]:
    """An application HR has short-listed. Anything else does not exist as far as the panel's view goes."""
    a = session.get(Application, application_id)
    decided = gate2.final_decision(session, a) if a is not None else None
    if decided is None or decided.final_outcome != "SHORTLISTED":
        raise HTTPException(status_code=404, detail="application not found")
    return a, decided


@router.get("/interview", response_class=HTMLResponse)
def interview_list(request: Request, msg: str = "", user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    openings = {o.opening_id: o for o in session.scalars(select(JobOpening).where(access.opening_filter(user, interview=True)))}
    rows = []
    for a in session.scalars(select(Application).where(Application.opening_id.in_(openings), Application.status.in_(gate2.DECIDED))
                             .order_by(Application.opening_id.desc(), Application.application_id)):
        decided = gate2.final_decision(session, a)
        if decided is None or decided.final_outcome != "SHORTLISTED":
            continue
        if user.user_type == "INTERVIEWER" and not interviews.interviewer_may_see(session, user.user_id, a):
            continue  # a result is recorded: the panel's part is over
        personal = session.get(CandidatePersonalDetails, a.candidate_id)
        interview = interviews.current_interview(session, a.application_id)
        mine = next((m for m in interview.marks if m.user_id == user.user_id), None) if interview else None
        rows.append({"a": a, "o": openings[a.opening_id], "name": a.applicant_name or (personal.full_name if personal else None),
                     "post": decided.final_designation, "highlights": len(highlights.for_application(session, a)),
                     "interview": interview, "mine": mine})
    return templates.TemplateResponse(request, "interview_list.html", {
        "rows": rows, "msg": msg, "panel_member": user.user_type == "INTERVIEWER", "MODES": interviews.MODES})


@router.get("/interview/applications/{application_id}", response_class=HTMLResponse)
def interview_record(request: Request, application_id: int, msg: str = "", user: Principal = Depends(current_user),
                     session: Session = Depends(get_session)):
    a, decided = _shortlisted_or_404(session, application_id)
    show = views.interviewer_visibility(session, a.opening)
    session.commit()
    interview = interviews.current_interview(session, a.application_id)
    mine_marks = next((m for m in interview.marks if m.user_id == user.user_id), None) if interview else None
    refused = _carried(request, f"marks:{application_id}")

    def rows(table, key):
        return session.scalars(select(table).where(table.application_id == a.application_id).order_by(key)).all()

    personal = session.get(CandidatePersonalDetails, a.candidate_id)
    evaluation = assessor_service.latest_evaluation(session, a.application_id)
    details = (evaluation.details or {}) if evaluation else {}
    # Only what the view allows is handed to the page at all, so a slip in the template cannot show the rest.
    context = {
        "a": a, "o": a.opening, "post": decided.final_designation, "show": show, "msg": msg,
        "name": a.applicant_name or (personal.full_name if personal else None),
        "interview": interview, "MODES": interviews.MODES, "CRITERIA": interviews.scheme_for(session, a.opening),
        "MAX_TOTAL": interviews.max_total(interviews.scheme_for(session, a.opening)),
        "panel_member": user.user_type == "INTERVIEWER",
        "marks_problem": interviews.marks_problem(session, a, user.user_id) if user.user_type == "INTERVIEWER" else None,
        "mine": mine_marks,
        "marks_error": refused.get("error"),
        "marks_values": refused.get("v") or (
            {**{k: str(n) for k, n in mine_marks.scores.items()}, "comments": mine_marks.comments or ""} if mine_marks else {}),
    }
    if show["personal.contact"]:
        context["contact"] = {"email": a.applicant_email or (personal.contact_email if personal else None),
                              "phone": a.applicant_phone or (personal.contact_phone if personal else None),
                              "address": personal.current_address if personal else None}
    if show["personal.category"]:
        context["category"] = {"category": a.category, "differently_abled": a.differently_abled}
    if show["personal.state"]:
        context["state"] = personal.state if personal else None
    if show["assessment.working"]:
        context["ranks"], context["plain_finding"] = details.get("ranks") or [], reporting.explain(a, evaluation)
    if show["assessment.scores"]:
        context["scores"] = {k: details.get(k) for k in ("experience_years", "experience_kinds", "research_score", "shortlist_score")}
    if show["assessment.policy"]:
        context["policy"] = details.get("policy") or []
    if show["highlights.*"]:
        context["highlights"] = highlights.for_application(session, a)
    if show["qualifications.*"]:
        context["qualifications"] = rows(CandidateQualification, CandidateQualification.qualification_id)
        context["e"] = a.extracted
    if show["experience.*"]:
        context["experience"] = rows(CandidateExperience, CandidateExperience.experience_id)
    if show["research.*"]:
        context["research"] = session.get(CandidateResearchProfile, a.candidate_id)
    if show["publications.*"]:
        context["publications"] = rows(CandidatePublication, CandidatePublication.publication_id)
    if show["achievements.*"]:
        context["achievements"], context["guidance"] = rows(CandidateAchievement, CandidateAchievement.id), rows(CandidateGuidance, CandidateGuidance.id)
    if show["events.*"]:
        context["events"] = rows(CandidateEvent, CandidateEvent.id)
    if show["teaching.*"]:
        context["subjects"], context["skills"] = rows(CandidateSubjectTaught, CandidateSubjectTaught.id), rows(CandidateSkill, CandidateSkill.id)
        context["memberships"] = rows(CandidateMembership, CandidateMembership.id)
    return templates.TemplateResponse(request, "interview_record.html", context)


@router.post("/interview/applications/{application_id}/marks")
async def interview_marks(request: Request, application_id: int, user: Principal = Depends(current_user),
                          session: Session = Depends(get_session)):
    """A panel member's own marks for a candidate, one field per criterion of the opening's scheme.
    HR cannot enter marks on a member's behalf."""
    a = _application_or_404(session, application_id)
    form = await request.form()
    comments = str(form.get("comments") or "")
    scores = {key: str(form.get(key) or "") for key, _, _ in interviews.scheme_for(session, a.opening)}
    back = f"/interview/applications/{application_id}"
    try:
        interviews.enter_marks(session, a, user.user_id, scores, comments)
    except interviews.InterviewError as exc:
        session.rollback()
        return _back_to(back, f"marks:{application_id}", error=str(exc), v={**scores, "comments": comments})
    session.commit()
    return _told(back, "Your marks are saved. You can change them until HR records the result.", anchor="#marks")


@router.post("/hr/applications/{application_id}/ask-details")
def ask_details(request: Request, application_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """Ask a candidate who did not apply on the form for the statements, on their private link."""
    a = _application_or_404(session, application_id)
    try:
        applicant.ask_for_details(session, a, settings.PUBLIC_BASE_URL or str(request.base_url))
    except applicant.ApplicantError as exc:
        session.rollback()
        return _told(f"/hr/applications/{application_id}", "Not asked. " + str(exc), failed=True)
    session.commit()
    return _told(f"/hr/applications/{application_id}", "The request is drafted on the Letters page: approve it there to send "
                 "it. The candidate's page now asks for the details.")


@router.post("/hr/openings/{opening_id}/ask-details")
def ask_details_all(request: Request, opening_id: int, user: Principal = Depends(current_user),
                    session: Session = Depends(get_session)):
    """Ask every candidate of this opening who came without the form's answers, and was not asked yet, at once."""
    _opening_or_404(session, opening_id)
    drafts = applicant.ask_all_for_details(session, opening_id, settings.PUBLIC_BASE_URL or str(request.base_url))
    session.commit()
    if not drafts:
        return _told(f"/hr/openings/{opening_id}", "Nobody to ask: every candidate here has given the details or been asked.")
    return _told(f"/hr/openings/{opening_id}", f"{len(drafts)} request(s) for details drafted, one per candidate. Approve them "
                 "together on the Letters page to send them.")


@router.get("/interview/applications/{application_id}/resume")
def interview_resume(application_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    a, _ = _shortlisted_or_404(session, application_id)
    path = Path(a.resume_path)
    if not views.interviewer_visibility(session, a.opening)["application.resume"] or not path.is_file() or path.suffix.lower() not in _RESUME_TYPES:
        raise HTTPException(status_code=404, detail="the resume file is not available")
    return _stored_file(path, f"{a.reference}{path.suffix.lower()}")


@router.get("/admin/views", response_class=HTMLResponse)
def views_form(request: Request, msg: str = "", user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    show = views.interviewer_visibility(session)
    session.commit()
    return templates.TemplateResponse(request, "views.html", {"parts": views.INTERVIEWER_PARTS, "show": show, "msg": msg})


@router.post("/admin/openings/{opening_id}/panel-view")
async def opening_view_save(request: Request, opening_id: int, user: Principal = Depends(current_user),
                            session: Session = Depends(get_session)):
    """What this opening's panel sees: its own choice, or the university's (the university administrator's to set)."""
    opening = _opening_or_404(session, opening_id)
    form = await request.form()
    views.set_opening_visibility(opening, None if form.get("own") != "yes" else {str(v) for v in form.getlist("shown")})
    session.commit()
    return _told(f"/hr/openings/{opening_id}/interviews", "Saved. This panel's view changed at once." if opening.panel_view
                 else "This panel now sees what the university's setting allows.", anchor="#panel-view")


@router.post("/admin/views")
async def views_save(request: Request, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    form = await request.form()
    views.set_interviewer_visibility(session, {str(v) for v in form.getlist("shown")})
    session.commit()
    return RedirectResponse("/admin/views?msg=" + quote("Saved. The interview panel's view changed at once."), status_code=303)


# --- highlights, the university's own criteria, and the dashboard -------------------


@router.post("/hr/applications/{application_id}/highlights")
def highlight_add(application_id: int, description: str = Form(""), user: Principal = Depends(current_user),
                  session: Session = Depends(get_session)):
    a = _application_or_404(session, application_id)
    try:
        highlights.add(session, a, description, user.actor)
    except highlights.HighlightError as exc:
        return _told(f"/hr/applications/{application_id}", str(exc), failed=True, anchor="#highlights")
    return _told(f"/hr/applications/{application_id}", "Highlight added.", anchor="#highlights")


@router.post("/hr/applications/{application_id}/highlights/{highlight_id}/remove")
def highlight_remove(application_id: int, highlight_id: int, user: Principal = Depends(current_user),
                     session: Session = Depends(get_session)):
    highlights.remove(session, _application_or_404(session, application_id), highlight_id)
    return RedirectResponse(f"/hr/applications/{application_id}?msg=" + quote("Highlight removed.") + "#highlights", status_code=303)


@router.get("/hr/policy", response_class=HTMLResponse)
def policy_page(request: Request, msg: str = "", user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    return templates.TemplateResponse(request, "policy.html", {
        "msg": msg, "rules": session.scalars(select(UniversityPolicyRule).order_by(UniversityPolicyRule.policy_id)).all(),
        "norms": session.scalars(select(HighlightNorm).order_by(HighlightNorm.id)).all(),
        "schools": school_admin.open_schools(session),
        "CRITERIA": policy.CRITERIA, "scheme": interviews.university_scheme(session), "MAX_CRITERIA": interviews.MAX_CRITERIA,
        "scheme_refused": _carried(request, "marking"),
    })


@router.post("/hr/policy/marking")
async def marking_set(request: Request, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    """The university's interview marking scheme. Openings already marked keep the scheme they were marked on."""
    form = await request.form()
    rows = list(zip(form.getlist("label"), form.getlist("most")))
    try:
        interviews.set_university_scheme(session, [(str(a), str(b)) for a, b in rows])
    except interviews.InterviewError as exc:
        session.rollback()
        return _back_to("/hr/policy#marking", "marking", error=str(exc), rows=[[str(a), str(b)] for a, b in rows])
    session.commit()
    return _told("/hr/policy", "Marking scheme saved. Openings whose interviews are already marked keep the scheme they were marked on.",
                 anchor="#marking")


@router.post("/hr/policy/rules")
def policy_add(school_id: str = Form(""), designation: str = Form(""), criterion: str = Form(""), value: str = Form(""),
               user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    try:
        policy.add_rule(session, school_id=school_id or None, designation=designation, criterion=criterion, value=value, actor=user.actor)
        text = "Criterion added. It applies to assessments made from now on; assess an application again to hold it against the new criterion."
    except policy.PolicyError as exc:
        text = "Not added. " + str(exc)
    return RedirectResponse("/hr/policy?msg=" + quote(text), status_code=303)


@router.post("/hr/policy/rules/{policy_id}/remove")
def policy_remove(policy_id: int, user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    policy.remove_rule(session, policy_id)
    return RedirectResponse("/hr/policy?msg=" + quote("Criterion removed. Assessments already made keep the result they recorded."), status_code=303)


@router.post("/hr/policy/norms")
def norm_set(school_id: str = Form(""), h_index: str = Form(""), citations: str = Form(""), impact_factor: str = Form(""),
             user: Principal = Depends(current_user), session: Session = Depends(get_session)):
    try:
        row = highlights.set_norm(session, school_id or None, h_index, citations, impact_factor)
        text = "Norms saved. Highlights follow them at once." if row is not None else "Norms removed for that scope."
    except highlights.HighlightError as exc:
        text = "Not saved. " + str(exc)
    return RedirectResponse("/hr/policy?msg=" + quote(text), status_code=303)


@router.get("/hr/dashboard")
def dashboard_page(request: Request, user: Principal = Depends(current_user)):
    """The dashboard's counts are on Reports now, and what waits for someone is on Home (clean-up step 2): the old
    address still works."""
    return RedirectResponse("/hr/reports" + ("?" + request.url.query if request.url.query else ""), status_code=303)


# --- what a refused request is answered with -----------------------------------


# The JSON API answers in JSON; everything else is a page for a person.
_API_PREFIXES = ("/applications", "/schools", "/rules", "/health")
_PROBLEMS = {
    404: ("Page not found", "This page does not exist, or it is not one your account can see."),
    405: ("This address cannot be opened directly", "It is where a form on another page is sent. Go back and use the button there."),
    422: ("That could not be read", "Something in the address or the form was not what this page expects. Nothing was changed."),
    500: ("Something went wrong", "The fault is on our side, not in what you entered. Nothing more was changed. Try again; if it happens again, tell the administrator."),
}


def install(app) -> None:
    """Register how refusals and errors are answered, and the headers every answer carries."""
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse
    from starlette.exceptions import HTTPException as StarletteHTTPException

    def _recognise(request: Request) -> None:
        """Who is signed in, for an answer given before any page ran (an address that matches no page): so the page
        keeps the person's menu and "Back to the first page", instead of looking signed out (seen in testing,
        2026-12-05). Only recognised: nothing is opened that the account may not see."""
        if getattr(request.state, "user", None) is not None or not request.cookies.get(access.COOKIE):
            return
        make = request.app.dependency_overrides.get(get_session, get_session)
        sessions = make()
        try:
            account = access.user_for_token(next(sessions), request.cookies.get(access.COOKIE))
            if account is not None and not account.must_change_password:
                request.state.user = access.principal_of(account)
        except Exception as exc:  # the error page must still be shown
            logger.error("error_page_user_lookup_failed error=%s", describe_error(exc))
        finally:
            sessions.close()

    def _problem(request: Request, status: int, detail=None):
        if request.url.path.startswith(_API_PREFIXES):
            return JSONResponse({"detail": detail if detail is not None else _PROBLEMS.get(status, ("",))[0]}, status_code=status)
        if status < 500:
            _recognise(request)
        title, text = _PROBLEMS.get(status, _PROBLEMS[500 if status >= 500 else 422])
        return templates.TemplateResponse(request, "error.html", {"title": title, "text": text}, status_code=status)

    @app.middleware("http")
    async def _headers(request: Request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith("/static/"):
            # Pages hold personal data. The browser must not keep them: after signing out, Back asks the server
            # again and gets the sign-in page, where a kept copy would show the candidate's record to the next person.
            response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Frame-Options", "DENY")  # never shown inside another site's page
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")  # addresses here are not told to other sites
        return response

    @app.exception_handler(StarletteHTTPException)
    def _http_problem(request: Request, exc):
        return _problem(request, exc.status_code, exc.detail)

    @app.exception_handler(RequestValidationError)
    def _unreadable(request: Request, exc):
        return _problem(request, 422, exc.errors() if request.url.path.startswith(_API_PREFIXES) else None)

    @app.exception_handler(Exception)
    def _fault(request: Request, exc):
        logger.error("unhandled_error method=%s path=%s error=%s", request.method, safe_path(request.url.path), describe_error(exc))
        return _problem(request, 500)

    @app.exception_handler(access.NotSignedIn)
    def _to_sign_in(request: Request, exc):
        if request.method == "GET":
            target = request.url.path + ("?" + request.url.query if request.url.query else "")
            return RedirectResponse("/login?next=" + quote(target, safe=""), status_code=303)
        # A form sent after the session ended. Nothing was done with it. After signing in the person is taken
        # back to the page the form was on, which is the most that can be given back: what was typed is gone.
        came_from = urlparse(request.headers.get("referer", ""))
        back = came_from.path + ("?" + came_from.query if came_from.query else "") if came_from.netloc == request.headers.get("host") else "/"
        return RedirectResponse("/login?expired=1&next=" + quote(_safe_next(back), safe=""), status_code=303)

    @app.exception_handler(access.NotSetUp)
    def _to_setup(request: Request, exc):
        return RedirectResponse("/setup", status_code=303)

    @app.exception_handler(access.GoTo)
    def _elsewhere(request: Request, exc):
        return RedirectResponse(exc.location, status_code=303)

    @app.exception_handler(access.MustChangePassword)
    def _to_password(request: Request, exc):
        return RedirectResponse("/account/password", status_code=303)

    @app.exception_handler(access.Forbidden)
    def _refused(request: Request, exc):
        return templates.TemplateResponse(request, "refused.html", {"message": str(exc)}, status_code=403)

    @app.exception_handler(access.OutOfScope)
    def _not_found(request: Request, exc):
        # The same answer as for something that does not exist.
        return _problem(request, 404, "not found")


# --- applicants --------------------------------------------------------------


def _acknowledge_in_background(factory, draft_id: int) -> None:
    """Send one acknowledgement after the applicant has their answer; a slow mail server must not hold the form."""
    try:
        with factory() as session:
            emails.send_acknowledgement(session, session.get(EmailDraft, draft_id))
            session.commit()
    except Exception as exc:
        logger.error("acknowledgement_failed draft=%s error=%s", draft_id, describe_error(exc))


@router.get("/apply", response_class=HTMLResponse)
def apply_list(request: Request, session: Session = Depends(get_session)):
    openings = [o for o in session.scalars(select(JobOpening).order_by(JobOpening.opening_id.desc()))
                if intake.is_accepting(o)]
    return templates.TemplateResponse(request, "apply_list.html", {"openings": openings})


@router.get("/apply/{opening_id}", response_class=HTMLResponse)
def apply_form(request: Request, opening_id: int, session: Session = Depends(get_session)):
    opening = _opening_or_404(session, opening_id)
    refused = _carried(request, f"apply:{opening_id}")
    return templates.TemplateResponse(request, "apply_form.html", {
        "o": opening, "f": refused.get("form") or intake.ApplicantForm(), "accepting": intake.is_accepting(opening),
        "states": intake.STATES, "categories": intake.CATEGORIES, **_privacy(),
    })


# The application form's own fields; every other posted text field is one of the fuller statements (backend.form_details).
_APPLY_PLAIN_FIELDS = frozenset({"full_name", "email", "phone", "state", "category", "differently_abled", "study_leave_taken",
                                 "declaration", "privacy", "email_confirm", "phone_confirm"})  # the last two: old pages still open


def _privacy() -> dict:
    """What the privacy notice says about whom to write to and how long data is kept (settings; the university's to set)."""
    from backend import form_details

    return {"INSTITUTION": settings.INSTITUTION_NAME, "LEVELS": form_details.LEVELS, "PHD_STATUSES": form_details.PHD_STATUSES,
            "EXAMS": form_details.EXAMS, "MARKS_KINDS": form_details.MARKS_KINDS, "CGPA_SCALES": form_details.CGPA_SCALES,
            "POST_ROWS": form_details.POST_ROWS,
            # Not the sending address when none is set: that one is not read (seen in testing, 2026-12-05).
            "privacy_contact": settings.PRIVACY_CONTACT or f"Human Resources, {settings.INSTITUTION_NAME}",
            "data_retention": settings.DATA_RETENTION or "for as long as this recruitment and the university's rules "
                                                          "for keeping its records require"}


@router.post("/apply/{opening_id}", response_class=HTMLResponse)
async def apply_submit(
    request: Request,
    opening_id: int,
    full_name: str = Form(""),
    email: str = Form(""),
    phone: str = Form(""),
    state: str = Form(""),
    category: str = Form(""),
    differently_abled: str = Form(""),
    study_leave_taken: str = Form(""),
    declaration: str = Form(""),
    privacy: str = Form(""),
    resume: UploadFile | None = File(default=None),
    background: BackgroundTasks = None,
    session: Session = Depends(get_session),
    factory=Depends(get_session_factory),
):
    opening = _opening_or_404(session, opening_id)
    posted = await request.form()
    form = intake.ApplicantForm(
        full_name=full_name, email=email, phone=phone, state=state, category=category,
        differently_abled=differently_abled, study_leave_taken=study_leave_taken, declaration=bool(declaration),
        privacy=bool(privacy),
        details_raw={k: str(v) for k, v in posted.items() if k not in _APPLY_PLAIN_FIELDS and isinstance(v, str)},
    )
    filename = (resume.filename if resume else "") or ""
    data = await resume.read() if resume and filename else b""
    try:
        application = intake.submit_application(session, opening, form, filename, data)
        session.commit()  # so the acknowledgement, sent after this response, finds it
        ack = emails.active_draft(session, application.application_id, emails.ACKNOWLEDGEMENT)
        if ack is not None:
            background.add_task(_acknowledge_in_background, factory, ack.draft_id)
    except intake.AlreadyApplied as already:
        session.rollback()
        # A page of its own, so refreshing it sends nothing. The earlier application is kept on this server for the
        # "send my link again" button only; neither its reference nor the address appears on the page or in the address bar.
        return _back_to(f"/apply/{opening_id}/already", f"already:{opening_id}", application_id=already.application.application_id)
    except intake.IntakeError:
        session.rollback()
        return _back_to(f"/apply/{opening_id}", f"apply:{opening_id}", form=form)
    # To a page of its own, so that refreshing it does not send the application a second time. The page is found
    # by part of the resume file's fingerprint, which no one else can guess; it shows the reference and no more.
    return RedirectResponse(f"/apply/{opening_id}/received/{application.resume_sha256[:24]}", status_code=303)


@router.get("/apply/{opening_id}/already", response_class=HTMLResponse)
def apply_already(request: Request, opening_id: int, sent: str = "", session: Session = Depends(get_session)):
    """You have already applied for this opening: there is no need to apply again, and the link can be sent again."""
    opening = _opening_or_404(session, opening_id)
    carried = _carried(request, f"already:{opening_id}")
    token = None
    if carried.get("application_id") and emails.mail_is_configured():
        token = secrets.token_urlsafe(16)  # one press of the button, for that one application; kept on this server
        _carried_over[token] = (time.monotonic(), {"kind": f"resend:{opening_id}", "application_id": carried["application_id"]})
    return templates.TemplateResponse(request, "apply_already.html", {
        "o": opening, "token": token, "sent": bool(sent), "mail_configured": emails.mail_is_configured()})


@router.post("/apply/{opening_id}/already/link")
def apply_already_link(request: Request, opening_id: int, token: str = Form(""), session: Session = Depends(get_session)):
    """Send the private link again to the address on the earlier application (never to an address typed here)."""
    _same_origin(request)
    at, data = _carried_over.pop(token, (0.0, {})) if token else (0.0, {})
    if data.get("kind") == f"resend:{opening_id}" and time.monotonic() - at <= _CARRY_SECONDS:
        application = session.get(Application, data["application_id"])
        if application is not None:
            _, address = emails._name_and_address(session, application)
            applicant.send_link_again(session, application.reference, address or "",
                                      base=settings.PUBLIC_BASE_URL or str(request.base_url))
            session.commit()
    return RedirectResponse(f"/apply/{opening_id}/already?sent=1", status_code=303)


@router.get("/apply/{opening_id}/received/{key}", response_class=HTMLResponse)
def apply_received(request: Request, opening_id: int, key: str, session: Session = Depends(get_session)):
    opening = _opening_or_404(session, opening_id)
    application = session.scalars(select(Application).where(
        Application.opening_id == opening_id, Application.resume_sha256.startswith(key, autoescape=True))
        .order_by(Application.application_id.desc())).first() if len(key) == 24 else None
    if application is None:
        raise HTTPException(status_code=404, detail="application not found")
    ack = emails.active_draft(session, application.application_id, emails.ACKNOWLEDGEMENT)
    link = (settings.PUBLIC_BASE_URL or str(request.base_url).rstrip("/")) + applicant.path(session, application)
    session.commit()  # the link's random part, made on first use
    return templates.TemplateResponse(request, "apply_done.html", {
        "o": opening, "a": application, "acknowledged": ack is not None and emails.mail_is_configured(), "link": link})


# --- the candidate's own page, reached by their private link (backend.applicant) ---------------------------


def _mine_or_404(session: Session, code: str) -> Application:
    application = applicant.find(session, code)
    if application is None:
        raise HTTPException(status_code=404, detail="This link is not valid. Ask for it to be sent again.")
    return application


@router.get("/my", response_class=HTMLResponse)
def my_link_form(request: Request, msg: str = ""):
    return templates.TemplateResponse(request, "my_link.html", {"msg": msg, "mail_configured": emails.mail_is_configured()})


@router.post("/my")
def my_link_send(request: Request, reference: str = Form(""), email: str = Form(""), session: Session = Depends(get_session)):
    """Send the link again. The answer is the same whether or not the reference and address matched."""
    _same_origin(request)
    applicant.send_link_again(session, reference, email, base=settings.PUBLIC_BASE_URL or str(request.base_url))
    session.commit()
    return _told("/my", "If the reference and the email address match an application, its link has been sent to that "
                 "address. It may take a few minutes. Check your spam folder too.")


@router.get("/my/{code}", response_class=HTMLResponse)
def my_page(request: Request, code: str, msg: str = "", session: Session = Depends(get_session)):
    a = _mine_or_404(session, code)
    personal = session.get(CandidatePersonalDetails, a.candidate_id)
    return templates.TemplateResponse(request, "my.html", {
        "a": a, "o": a.opening, "v": applicant.view(session, a), "code": code, "msg": msg, "MODES": interviews.MODES,
        "name": a.applicant_name or (personal.full_name if personal else None), "privacy": _privacy(), **_privacy(),
        "details_wanted": applicant.details_wanted(a),
        "from_resume": applicant.details_from_resume(session, a) if applicant.details_wanted(a) else {},
        "refused": _carried(request, f"my:{a.application_id}"),
    }, headers={"Referrer-Policy": "same-origin", "Cache-Control": "no-store"})  # the link never leaves for another site


@router.post("/my/{code}/withdraw")
def my_withdraw(request: Request, code: str, session: Session = Depends(get_session)):
    _same_origin(request)
    a = _mine_or_404(session, code)
    try:
        applicant.withdraw(session, a)
    except applicant.ApplicantError as exc:
        session.rollback()
        return _told(f"/my/{code}", str(exc), failed=True)
    session.commit()
    return _told(f"/my/{code}", "Your application has been withdrawn. Thank you for letting us know.")


@router.post("/my/{code}/details")
async def my_details(request: Request, code: str, session: Session = Depends(get_session)):
    """The statements a candidate gives on their page, when HR asked for them."""
    _same_origin(request)
    a = _mine_or_404(session, code)
    posted = await request.form()
    raw = {k: str(v) for k, v in posted.items() if isinstance(v, str)}
    errors = applicant.give_details(session, a, raw)
    if errors:
        session.rollback()
        return _back_to(f"/my/{code}#details", f"my:{a.application_id}", form="details", errors=errors, raw=raw)
    session.commit()
    return _told(f"/my/{code}", "Thank you. Your details have been added to your application.")


@router.post("/my/{code}/offer")
def my_offer(request: Request, code: str, answer: str = Form(""), note: str = Form(""), session: Session = Depends(get_session)):
    _same_origin(request)
    a = _mine_or_404(session, code)
    try:
        if answer not in ("accept", "decline"):
            raise offers.OfferError("Choose whether you accept the offer.")
        offers.answer(session, a, answer == "accept", note)
    except offers.OfferError as exc:
        session.rollback()
        return _back_to(f"/my/{code}", f"my:{a.application_id}", error=str(exc), form="offer", answer=answer, note=note)
    session.commit()
    return _told(f"/my/{code}", "Thank you. We have recorded that you accept the offer, and will write to you about joining."
                 if answer == "accept" else "Thank you. We have recorded that you decline the offer.")


@router.post("/my/{code}/reply")
def my_reply(request: Request, code: str, answer: str = Form(""), note: str = Form(""), session: Session = Depends(get_session)):
    _same_origin(request)
    a = _mine_or_404(session, code)
    try:
        if answer not in ("attend", "cannot"):
            raise applicant.ApplicantError("Choose whether you will attend.")
        applicant.reply(session, a, answer == "attend", note)
    except applicant.ApplicantError as exc:
        session.rollback()
        return _back_to(f"/my/{code}", f"my:{a.application_id}", error=str(exc), answer=answer, note=note)
    session.commit()
    return _told(f"/my/{code}", "Thank you. Your answer has been passed to HR." if answer == "attend"
                 else "Thank you. HR will write to you about another time.")
