"""After short-listing: the interview panel, appointments, attendance, marks, the merit list and the result.

Agreed with the user on 2026-11-25 (docs/IMPLEMENTATION_PLAN.md, "Gap review — interviews"):

- HR puts interviewer accounts on an opening's panel. An interviewer sees,
  and marks, only the short-listed candidates of those openings, and only
  until a result is recorded for the candidate.
- Each panel member marks each candidate on fixed criteria; the app
  averages their totals. The merit list runs from the highest average down;
  equal averages share a rank.
- HR records attendance. An absent candidate is not decided automatically:
  HR reschedules, or records "Not selected" for not attending.
- The result (Selected, Waitlisted, Not selected) is recorded by an account
  with approve rights over the opening, never by an interviewer. The marks
  inform it; they do not decide it, and they are never sent to a candidate.
- Every letter (the invitation, the result) is a draft a person approves,
  as at Gate 3 (backend.emails).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import emails, gate2, settings, states
from backend.models import (
    Application, EmailDraft, Interview, InterviewCriterion, InterviewMark, InterviewPanelMember, InterviewResult, JobOpening,
    User,
)
from backend.reporting import RANKS

# The university's marking scheme until HR administrators set their own: (key, criterion in words, most marks).
CRITERIA: tuple[tuple[str, str, int], ...] = (
    ("subject", "Subject knowledge", 30),
    ("teaching", "Teaching ability", 25),
    ("research", "Research", 25),
    ("communication", "Communication", 20),
)
MAX_TOTAL = sum(m for _, _, m in CRITERIA)
MAX_CRITERIA = 8
DEFAULT_LENGTH = 30  # minutes
MIN_SLOT, MAX_SLOT = 5, 240  # minutes an interview may last
MODES: dict[str, str] = {"IN_PERSON": "In person", "ONLINE": "Online"}
RESULTS: dict[str, str] = {states.SELECTED: "Selected", states.WAITLISTED: "Waitlisted", states.NOT_SELECTED: "Not selected"}
ABSENT_REASON = "did not attend the interview"
SCHEDULED, ABSENT, RESCHEDULED = "SCHEDULED", "ABSENT", "RESCHEDULED"
# Before a result: where a short-listed application may be when its interview is arranged.
_BEFORE_INTERVIEW = (states.HR_APPROVED, states.CONTACTED, states.INTERVIEW_SCHEDULED)


class InterviewError(Exception):
    """The step cannot be taken as asked. The message is for the person."""


def as_utc(value: datetime | None) -> datetime | None:
    """A stored time as an aware UTC time. (SQLite hands back what it stored without the zone.)"""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _now(now: datetime | None) -> datetime:
    return as_utc(now) if now is not None else datetime.now(timezone.utc)


# --- the marking scheme -----------------------------------------------------------------


def university_scheme(session: Session) -> list[list]:
    """The scheme a new opening is marked on: [[key, criterion, most marks], ...]."""
    rows = session.scalars(select(InterviewCriterion).order_by(InterviewCriterion.position, InterviewCriterion.id)).all()
    return [[r.key, r.label, r.max_marks] for r in rows] or [list(c) for c in CRITERIA]


def scheme_for(session: Session, opening: JobOpening) -> list[list]:
    """The scheme this opening is marked on: its own copy once marks exist, the university's until then."""
    if opening.marking_scheme:
        return opening.marking_scheme
    marked = session.scalar(select(InterviewMark.id).join(Interview).join(Application, Application.application_id == Interview.application_id)
                            .where(Application.opening_id == opening.opening_id).limit(1))
    # Marks entered before schemes were kept per opening were entered on the original four criteria.
    return [list(c) for c in CRITERIA] if marked is not None else university_scheme(session)


def max_total(scheme: list[list]) -> int:
    return sum(int(c[2]) for c in scheme)


def set_university_scheme(session: Session, rows: list[tuple[str, str]]) -> list[list]:
    """Replace the university's scheme with (criterion, most marks) rows, as typed. Openings already marked keep theirs."""
    given = [(" ".join((label or "").split())[:60], (most or "").strip()) for label, most in rows]
    given = [(label, most) for label, most in given if label or most]
    if not given:
        raise InterviewError("Give at least one criterion.")
    if len(given) > MAX_CRITERIA:
        raise InterviewError(f"Give at most {MAX_CRITERIA} criteria.")
    seen, scheme = set(), []
    for label, most in given:
        if not label:
            raise InterviewError("Give every criterion a name.")
        if label.lower() in seen:
            raise InterviewError(f"The criterion {label} is given twice.")
        seen.add(label.lower())
        if not most.isdigit() or not 1 <= int(most) <= 100:
            raise InterviewError(f"Give {label} its most marks as a whole number from 1 to 100.")
        scheme.append((label, int(most)))
    if not 10 <= sum(m for _, m in scheme) <= 1000:
        raise InterviewError("The marks of all the criteria together must come to between 10 and 1,000.")
    old = session.scalars(select(InterviewCriterion)).all()
    used = {r.key for r in old}
    for row in old:
        session.delete(row)
    session.flush()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    for i, (label, most) in enumerate(scheme):
        key = f"c{stamp}{i}"
        while key in used:
            key += "x"
        session.add(InterviewCriterion(key=key, label=label, max_marks=most, position=i))
    session.flush()
    return university_scheme(session)


# --- the panel ------------------------------------------------------------------


def panel(session: Session, opening_id: int) -> list[InterviewPanelMember]:
    return list(session.scalars(select(InterviewPanelMember).where(InterviewPanelMember.opening_id == opening_id)
                                .order_by(InterviewPanelMember.id)))


def on_panel(session: Session, user_id: int | None, opening_id: int | None) -> bool:
    if user_id is None or opening_id is None:
        return False
    return session.scalar(select(InterviewPanelMember.id).where(
        InterviewPanelMember.opening_id == opening_id, InterviewPanelMember.user_id == user_id)) is not None


def panel_opening_ids(user_id: int | None):
    """A subquery: the openings whose panel this account is on (for backend.access.opening_filter)."""
    return select(InterviewPanelMember.opening_id).where(InterviewPanelMember.user_id == user_id)


def interviewers(session: Session) -> list[User]:
    """Accounts that may be put on a panel: open interviewer accounts."""
    return list(session.scalars(select(User).where(User.user_type == "INTERVIEWER", User.is_active.is_(True)).order_by(User.name)))


def add_to_panel(session: Session, opening: JobOpening, user_id: int, actor: str) -> InterviewPanelMember:
    user = session.get(User, user_id)
    if user is None or user.user_type != "INTERVIEWER" or not user.is_active:
        raise InterviewError("Choose an interviewer account from the list.")
    if on_panel(session, user_id, opening.opening_id):
        raise InterviewError(f"{user.name} is already on this panel.")
    member = InterviewPanelMember(opening_id=opening.opening_id, user_id=user_id, added_by=actor)
    session.add(member)
    session.flush()
    return member


def remove_from_panel(session: Session, opening: JobOpening, user_id: int) -> None:
    member = session.scalar(select(InterviewPanelMember).where(
        InterviewPanelMember.opening_id == opening.opening_id, InterviewPanelMember.user_id == user_id))
    if member is None:
        return
    marked = session.scalar(select(InterviewMark.id).join(Interview).join(Application, Application.application_id == Interview.application_id)
                            .where(Application.opening_id == opening.opening_id, InterviewMark.user_id == user_id).limit(1))
    if marked is not None:
        raise InterviewError(f"{member.user.name} has entered marks for this opening, so stays on its panel: "
                             "the marks are part of the record.")
    session.delete(member)
    session.flush()


# --- where a candidate stands ---------------------------------------------------------


def current_interview(session: Session, application_id: int) -> Interview | None:
    """The appointment in force (scheduled or missed); None if none was ever made."""
    return session.scalars(select(Interview).where(Interview.application_id == application_id, Interview.status != RESCHEDULED)
                           .order_by(Interview.interview_id.desc()).limit(1)).first()


def current_result(session: Session, application_id: int) -> InterviewResult | None:
    return session.scalars(select(InterviewResult).where(InterviewResult.application_id == application_id)
                           .order_by(InterviewResult.id.desc()).limit(1)).first()


def is_short_listed(session: Session, application: Application) -> bool:
    decided = gate2.final_decision(session, application)
    return decided is not None and decided.final_outcome == "SHORTLISTED"


def interviewer_may_see(session: Session, user_id: int | None, application: Application) -> bool:
    """A panel member sees a short-listed candidate of its opening until a result is recorded."""
    return (on_panel(session, user_id, application.opening_id) and application.status in _BEFORE_INTERVIEW
            and is_short_listed(session, application) and current_result(session, application.application_id) is None)


def average(interview: Interview | None) -> float | None:
    if interview is None or not interview.marks:
        return None
    return round(sum(m.total for m in interview.marks) / len(interview.marks), 2)


# --- scheduling and attendance ----------------------------------------------------------


def _length(minutes) -> int:
    text = str(DEFAULT_LENGTH if minutes in (None, "") else minutes).strip()
    if not text.isdigit() or not MIN_SLOT <= int(text) <= MAX_SLOT:
        raise InterviewError(f"Give the interview a length of {MIN_SLOT} to {MAX_SLOT} minutes.")
    return int(text)


def clash(session: Session, application: Application, start: datetime, minutes: int) -> str | None:
    """Another interview in force that this one would overlap, for the same opening or a panel member in common; or None."""
    end = start + timedelta(minutes=minutes)
    mine = {m.user_id for m in panel(session, application.opening_id)}
    rows = session.execute(
        select(Interview, Application).join(Application, Application.application_id == Interview.application_id)
        .where(Interview.status == SCHEDULED, Interview.application_id != application.application_id,
               Application.status != states.WITHDRAWN))
    for other, other_app in rows:
        other_start = as_utc(other.scheduled_at)
        if not (other_start < end and start < other_start + timedelta(minutes=other.duration_minutes or DEFAULT_LENGTH)):
            continue
        if current_result(session, other_app.application_id) is not None:
            continue
        day, time = _when(other.scheduled_at)
        if other_app.opening_id == application.opening_id:
            return f"It would overlap the interview of {other_app.reference} on {day} at {time}, for the same opening."
        shared = mine & {m.user_id for m in panel(session, other_app.opening_id)}
        if shared:
            who = ", ".join(sorted(session.get(User, u).name for u in shared))
            return (f"It would overlap the interview of {other_app.reference} on {day} at {time} ({other_app.opening.reference}), "
                    f"where {who} also sits on the panel.")
    return None


def schedule(session: Session, application: Application, when: datetime | None, mode: str, place: str, actor: str,
             now: datetime | None = None, minutes=None) -> Interview:
    """Arrange the interview, or move it. The invitation is drafted for a person to approve; nothing is sent here.

    `when` is the time as the person typed it: without a zone it is this
    server's local time. It is stored in UTC.
    """
    if not is_short_listed(session, application) or application.status not in _BEFORE_INTERVIEW:
        raise InterviewError("Only a short-listed candidate whose result is not yet recorded can be given an interview.")
    if when is None:
        raise InterviewError("Enter the date and time of the interview.")
    when = as_utc(when.astimezone() if when.tzinfo is None else when)
    if when <= _now(now):
        raise InterviewError("The interview must be at a time still to come.")
    if mode not in MODES:
        raise InterviewError("Choose whether the interview is in person or online.")
    place = " ".join((place or "").split())[:300]
    if not place:
        raise InterviewError("Enter the room and building, or the meeting link." if mode == "IN_PERSON" else "Enter the meeting link.")
    length = _length(minutes)
    overlap = clash(session, application, when, length)
    if overlap:
        raise InterviewError(overlap + " Choose another time.")

    previous = current_interview(session, application.application_id)
    if previous is not None and previous.marks:
        raise InterviewError("Marks have been entered for this interview, so it cannot be moved. Record the result instead.")
    if previous is not None:
        previous.status = RESCHEDULED
    interview = Interview(application_id=application.application_id, scheduled_at=when, mode=mode, place=place,
                          duration_minutes=length, status=SCHEDULED, created_by=actor)
    session.add(interview)
    if application.status != states.INTERVIEW_SCHEDULED:
        states.transition(session, application, states.INTERVIEW_SCHEDULED, actor, note="interview arranged")
    session.flush()
    _draft(session, application, emails.INVITATION, *compose_invitation(session, application, interview, again=previous is not None))
    return interview


def schedule_many(session: Session, applications: list[Application], start: datetime | None, minutes: str, mode: str,
                  place: str, actor: str, now: datetime | None = None) -> list[Interview]:
    """Give each candidate the next slot from `start`, `minutes` apart, in the order given; one invitation each.

    All or nothing: if one cannot be arranged, the caller rolls back and none is.
    """
    if not applications:
        raise InterviewError("Tick at least one candidate.")
    text = (minutes or "").strip()
    if not text.isdigit() or not MIN_SLOT <= int(text) <= MAX_SLOT:
        raise InterviewError(f"Give each interview a length of {MIN_SLOT} to {MAX_SLOT} minutes.")
    if start is None:
        raise InterviewError("Enter the date and time of the first interview.")
    made = []
    for i, application in enumerate(applications):
        try:
            made.append(schedule(session, application, start + timedelta(minutes=i * int(text)), mode, place, actor, now,
                                 minutes=int(text)))
        except InterviewError as exc:
            raise InterviewError(f"{application.reference}: {exc}") from exc
    return made


def mark_absent(session: Session, application: Application, actor: str, now: datetime | None = None) -> None:
    interview = current_interview(session, application.application_id)
    if interview is None or interview.status != SCHEDULED or current_result(session, application.application_id) is not None:
        raise InterviewError("Only a candidate with an interview arranged, and no result yet, can be marked absent.")
    if as_utc(interview.scheduled_at) > _now(now):
        raise InterviewError("The interview has not taken place yet.")
    if interview.marks:
        raise InterviewError("Marks have been entered for this interview, so the candidate attended.")
    interview.status = ABSENT
    session.flush()


# --- marks --------------------------------------------------------------------------


def marks_problem(session: Session, application: Application, user_id: int | None, now: datetime | None = None) -> str | None:
    """Why this account cannot enter marks for this candidate now, or None."""
    if not interviewer_may_see(session, user_id, application):
        return "Only a member of this opening's panel can enter marks, until the result is recorded."
    interview = current_interview(session, application.application_id)
    if interview is None or interview.status != SCHEDULED:
        return "There is no interview in force for this candidate."
    if as_utc(interview.scheduled_at) > _now(now):
        return "Marks can be entered once the interview has begun."
    return None


def enter_marks(session: Session, application: Application, user_id: int, scores: dict[str, str], comments: str = "",
                now: datetime | None = None) -> InterviewMark:
    """Save one panel member's marks for the candidate (a second time replaces the first, until the result)."""
    problem = marks_problem(session, application, user_id, now)
    if problem:
        raise InterviewError(problem)
    opening = application.opening
    scheme = scheme_for(session, opening)
    given: dict[str, int] = {}
    for key, words, most in scheme:
        text = (scores.get(key) or "").strip()
        if not text.isdigit() or not 0 <= int(text) <= int(most):
            raise InterviewError(f"Give {words} a whole number of marks from 0 to {most}.")
        given[key] = int(text)
    if not opening.marking_scheme:
        opening.marking_scheme = [list(c) for c in scheme]  # from now on this opening is always marked this way
    interview = current_interview(session, application.application_id)
    row = next((m for m in interview.marks if m.user_id == user_id), None)
    if row is None:
        row = InterviewMark(interview=interview, user_id=user_id, scores={}, total=0)
        session.add(row)
    row.scores, row.total = given, sum(given.values())
    row.comments = (comments or "").strip()[:2000] or None
    row.updated_at = datetime.now(timezone.utc)
    session.flush()
    return row


# --- the merit list -------------------------------------------------------------------


def merit_list(session: Session, opening: JobOpening) -> list[dict]:
    """Candidates of the opening with marks, from the highest average down. Equal averages share a rank (1, 2, 2, 4);
    among them the earlier application comes first. An absent candidate has no marks and is not on it."""
    rows = []
    for application in session.scalars(select(Application).where(Application.opening_id == opening.opening_id,
                                                                 Application.status != states.WITHDRAWN)
                                       .order_by(Application.application_id)):
        interview = current_interview(session, application.application_id)
        mean = average(interview) if interview is not None and interview.status == SCHEDULED else None
        if mean is None:
            continue
        rows.append({"a": application, "interview": interview, "average": mean, "marked": len(interview.marks),
                     "result": current_result(session, application.application_id)})
    rows.sort(key=lambda r: (-r["average"], r["a"].application_id))
    for i, row in enumerate(rows):
        row["rank"] = rows[i - 1]["rank"] if i and row["average"] == rows[i - 1]["average"] else i + 1
    return rows


# --- the result --------------------------------------------------------------------


def result_problem(session: Session, application: Application, result: str) -> str | None:
    """Why this result cannot be recorded for the candidate now, or None."""
    if result not in RESULTS:
        return "Choose Selected, Waitlisted or Not selected."
    interview = current_interview(session, application.application_id)
    if interview is None:
        return "Arrange an interview first."
    now_in = application.status
    if now_in == result:
        return f"The candidate is already recorded as {RESULTS[result].lower()}."
    if now_in in (states.SELECTED, states.NOT_SELECTED):
        letter = emails.active_draft(session, application.application_id, emails.RESULT)
        if letter is not None and letter.status == "SENT":
            return "The candidate has already been sent this result, so it cannot be changed here."
        # Any offer letter that went counts, also one since replaced by a changed offer not yet sent (testing, M19-M20).
        if now_in == states.SELECTED and emails.last_sent(session, application.application_id, emails.OFFER) is not None:
            return "The candidate has already been sent an offer of appointment, so the result cannot be changed here."
    elif now_in not in (states.INTERVIEW_SCHEDULED, states.WAITLISTED):
        return "This application is not waiting for an interview result."
    if result != states.NOT_SELECTED and (interview.status != SCHEDULED or not interview.marks):
        return "A candidate can be selected or waitlisted only after the panel has entered marks."
    if result == states.SELECTED:
        return posts_problem(session, application)
    return None


_VERTICAL = ("SC", "ST", "OBC-NCL", "EWS")


def _selected(session: Session, opening: JobOpening, leaving_out: int | None = None) -> list[Application]:
    """The candidates holding a post: selected, and not having declined the offer (a declined offer frees the post)."""
    from backend import offers

    return [a for a in session.scalars(select(Application).where(Application.opening_id == opening.opening_id,
                                                                  Application.status == states.SELECTED))
            if a.application_id != leaving_out and not offers.declined(session, a.application_id)]


def posts_summary(session: Session, opening: JobOpening) -> dict | None:
    """Posts stated on the opening against candidates selected, overall and per reserved category; None if no posts stated."""
    if not opening.posts:
        return None
    chosen = _selected(session, opening)
    reserved = opening.reserved_posts or {}
    filled = {c: len([a for a in chosen if a.category == c]) for c in _VERTICAL}
    filled["PwD"] = len([a for a in chosen if a.differently_abled or a.category == "PwD"])
    return {"posts": opening.posts, "selected": len(chosen),
            "reserved": [(c, reserved[c], filled.get(c, 0)) for c in (*_VERTICAL, "PwD") if reserved.get(c)]}


def posts_problem(session: Session, application: Application) -> str | None:
    """Why selecting this candidate would go beyond the opening's posts, or leave too few for reserved ones; or None."""
    opening = application.opening
    if not opening.posts:
        return None
    chosen = _selected(session, opening, leaving_out=application.application_id)
    if len(chosen) + 1 > opening.posts:
        return (f"All {opening.posts} post(s) of {opening.reference} are filled. Change another candidate's result, or "
                "correct the number of posts on the opening, first.")
    reserved = opening.reserved_posts or {}
    if not reserved:
        return None
    if not application.category:
        return "Posts of this opening are reserved, and this candidate's category is not recorded. Record it on the application's page first."
    after = [*chosen, application]
    left = opening.posts - len(after)
    unfilled = {c: max(0, reserved.get(c, 0) - len([a for a in after if a.category == c])) for c in _VERTICAL}
    if left < sum(unfilled.values()):
        waiting = ", ".join(f"{n} {c}" for c, n in unfilled.items() if n)
        return (f"Selecting this candidate would leave {left} post(s), but posts reserved for {waiting} are not yet filled. "
                "Select a candidate of that category, or correct the reserved posts on the opening.")
    if reserved.get("PwD"):
        pwd_unfilled = max(0, reserved["PwD"] - len([a for a in after if a.differently_abled or a.category == "PwD"]))
        if left < pwd_unfilled:
            return (f"Selecting this candidate would leave {left} post(s), but {pwd_unfilled} post(s) reserved for PwD are "
                    "not yet filled.")
    return None


def record_result(session: Session, application: Application, result: str, reason: str, actor: str) -> InterviewResult:
    """Record HR's result and draft the letter for a person to approve. Panel access to the candidate ends here."""
    problem = result_problem(session, application, result)
    if problem:
        raise InterviewError(problem)
    interview = current_interview(session, application.application_id)
    reason = " ".join((reason or "").split())[:300]
    if not reason and result == states.NOT_SELECTED and interview.status == ABSENT:
        reason = ABSENT_REASON
    states.transition(session, application, result, actor, note="interview result recorded")
    row = InterviewResult(application_id=application.application_id, result=result, reason=reason or None, decided_by=actor)
    session.add(row)
    # An invitation not yet sent must not go out once the result is known; nor an offer, once the result is not "selected".
    for kind in (emails.INVITATION,) + ((emails.OFFER,) if result != states.SELECTED else ()):
        letter = emails.active_draft(session, application.application_id, kind)
        if letter is not None and letter.status in ("DRAFT", "APPROVED"):
            letter.status = "DISCARDED"
    session.flush()
    _draft(session, application, emails.RESULT, *compose_result(session, application, result, interview, reason))
    return row


# --- the panel's schedule, to each member (staff mail, not a letter to a candidate) -------------------------


def panel_schedules(session: Session, opening: JobOpening, now: datetime | None = None) -> dict[int, list[Interview]]:
    """Per panel member of this opening, the interviews still to come in every opening whose panel they sit on."""
    out: dict[int, list[Interview]] = {}
    for member in panel(session, opening.opening_id):
        mine = []
        for other in session.scalars(select(JobOpening).where(JobOpening.opening_id.in_(panel_opening_ids(member.user_id)))):
            for a in session.scalars(select(Application).where(Application.opening_id == other.opening_id,
                                                               Application.status == states.INTERVIEW_SCHEDULED)):
                i = current_interview(session, a.application_id)
                if i is not None and i.status == SCHEDULED and as_utc(i.scheduled_at) > _now(now):
                    mine.append(i)
        out[member.user_id] = sorted(mine, key=lambda i: as_utc(i.scheduled_at))
    return out


def send_panel_schedules(session: Session, opening: JobOpening, transport=None) -> dict[str, int]:
    """Email each member of this opening's panel their interviews to come. Returns how many went, failed or had none."""
    if transport is None and not emails.mail_is_configured():
        raise InterviewError("No mail server is configured, so nothing can be sent. Each member sees their candidates "
                             "under Short-listed candidates when they sign in.")
    counts = {"sent": 0, "failed": 0, "none": 0}
    for user_id, rows in panel_schedules(session, opening).items():
        member = session.get(User, user_id)
        if not rows:
            counts["none"] += 1
            continue
        lines = []
        for i in rows:
            a = session.get(Application, i.application_id)
            day, time = _when(i.scheduled_at)
            name, _ = emails._name_and_address(session, a)
            lines.append(f"  {day} {time}, {i.duration_minutes} min: {a.reference} {name or ''} ({a.opening.reference}, "
                         f"{_post(session, a)}). {MODES[i.mode]}: {i.place}")
        body = (f"Dear {member.name},\n\nYour interviews to come, as arranged in RecruitAI:\n\n" + "\n".join(lines)
                + "\n\nSign in to RecruitAI to read each candidate's record and, once an interview has begun, to enter "
                "your marks.\n\n" + _CLOSING.format(institution=settings.INSTITUTION_NAME))
        went = emails.send_to_staff(member.email, "Your interview schedule", body, transport)
        counts["sent" if went else "failed"] += 1
    return counts


# --- letters -----------------------------------------------------------------------


def _post(session: Session, application: Application) -> str:
    decided = gate2.final_decision(session, application)
    code = decided.final_designation if decided and decided.final_designation else application.applied_designation
    return RANKS.get(code, code)


def _when(value: datetime) -> tuple[str, str]:
    local = as_utc(value).astimezone()
    return local.strftime("%d-%m-%Y"), local.strftime("%H:%M")


def _greeting(session: Session, application: Application) -> str:
    name, _ = emails._name_and_address(session, application)
    return f"Dear {name}," if name else "Dear Applicant,"


_CLOSING = "Yours sincerely,\nHuman Resources\n{institution}\n"


def compose_invitation(session: Session, application: Application, interview: Interview, again: bool = False) -> tuple[str, str]:
    post, school, ref = _post(session, application), application.school.name, application.reference
    day, time = _when(interview.scheduled_at)
    where = (f"  Place: {interview.place}" if interview.mode == "IN_PERSON" else f"  Online, at: {interview.place}")
    subject = f"Application {ref}: interview {'rescheduled' if again else 'on ' + day}, {post}"
    opening = (f"The interview for your application ({ref}) for the post of {post} at {school} has been rescheduled. "
               "The new appointment is:" if again else
               f"Your application ({ref}) for the post of {post} at {school} has been short-listed, and you are invited "
               "to an interview:")
    online = ("Please join a few minutes early from a quiet place, with your camera on, and keep a photo identity document "
              "at hand.\n\n" if interview.mode == "ONLINE" else "")
    body = (f"{_greeting(session, application)}\n\n{opening}\n\n  Date: {day}\n  Time: {time}\n{where}\n\n{online}"
            "Please bring (or keep ready) the originals of your degree certificates, marksheets, experience certificates "
            "and publications, with a photo identity document, for verification.\n\n"
            + _reply_line(session, application)
            + _CLOSING.format(institution=settings.INSTITUTION_NAME))
    return subject, body


def _reply_line(session: Session, application: Application) -> str:
    from backend import applicant  # here, not at the top: applicant imports interviews' neighbours

    link = applicant.full_link(session, application)
    if link:
        return (f"Please tell us whether you will attend, at your own private link:\n\n  {link}\n\n"
                "If you cannot attend at this time, say so there, with the days you could come.\n\n")
    return "If you cannot attend at this time, please reply to this message as soon as possible, quoting the reference above.\n\n"


def compose_result(session: Session, application: Application, result: str, interview: Interview, reason: str) -> tuple[str, str]:
    """The letter for the result. It states the result only: never the marks, never the panel's comments."""
    post, school, ref = _post(session, application), application.school.name, application.reference
    subject = f"Application {ref}: result of the interview, {post}"
    if result == states.SELECTED:
        text = (f"We are pleased to inform you that, following your interview for the post of {post} at {school}, you have "
                f"been selected (application {ref}).\n\nThe letter of appointment, with its terms, will be sent to you "
                "separately. Please wait for it before taking any further step.")
    elif result == states.WAITLISTED:
        text = (f"Following your interview for the post of {post} at {school} (application {ref}), you have been placed on "
                "the waiting list. If a post becomes available, we will write to you.")
    elif interview.status == ABSENT and reason == ABSENT_REASON:
        day, _ = _when(interview.scheduled_at)
        text = (f"You were invited to an interview on {day} for the post of {post} at {school} (application {ref}), and "
                "did not attend. We regret that your application cannot be considered further.")
    else:
        text = (f"Thank you for attending the interview for the post of {post} at {school} (application {ref}). We regret "
                "that you have not been selected.")
    body = (f"{_greeting(session, application)}\n\n{text}\n\nWe thank you for your interest in {settings.INSTITUTION_NAME}.\n\n"
            + _CLOSING.format(institution=settings.INSTITUTION_NAME))
    return subject, body


def _draft(session: Session, application: Application, kind: str, subject: str, body: str) -> EmailDraft:
    """The new letter of this kind; one not yet sent is replaced by it."""
    existing = emails.active_draft(session, application.application_id, kind)
    if existing is not None and existing.status != "SENT":
        existing.status = "DISCARDED"
    _, address = emails._name_and_address(session, application)
    draft = EmailDraft(application_id=application.application_id, kind=kind, to_address=address, subject=subject[:250],
                       body=body, status="DRAFT", drafted_by="template")
    session.add(draft)
    session.flush()
    return draft
