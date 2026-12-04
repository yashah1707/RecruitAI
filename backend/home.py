"""Home: what is waiting for this person, each with a link to where it is done (clean-up step 2, 2026-11-26).

One list for the whole round, in its order: applications to check, assess and decide; letters to approve; interviews
to arrange; candidates who cannot come or missed their interview; results to record; offers to make; offers waiting
for the candidate's answer. Each thing is counted per opening, over the openings this account may see, and shown only
to an account that may do it (the same levels the pages themselves ask for). Nothing here changes anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import access, emails, gate2, interviews, offers, states
from backend.models import Application, JobOpening


@dataclass
class Item:
    key: str
    words: str  # "application to decide|applications to decide": one, and more than one (the count is shown beside it)
    action: str  # the button: where it is done
    level: str  # what the account needs on the opening to do it
    tone: str = ""  # "info" for things waiting on someone else
    per_opening: dict[int, int] = field(default_factory=dict)
    note: dict[int, str] = field(default_factory=dict)  # a word on one opening (e.g. the earliest answer-by date)

    @property
    def count(self) -> int:
        return sum(self.per_opening.values())


# Where each kind of thing is done, for one opening.
LINKS = {
    "to_check": "/hr/openings/{id}", "to_assess": "/hr/openings/{id}", "to_decide": "/hr/openings/{id}?show=needs",
    "unreadable": "/hr/openings/{id}", "letters": "/hr/letters", "arrange": "/hr/openings/{id}/interviews",
    "cannot_attend": "/hr/openings/{id}/interviews", "absent": "/hr/openings/{id}/interviews",
    "results": "/hr/openings/{id}/interviews", "offers_to_make": "/hr/openings/{id}/interviews",
    "offers_waiting": "/hr/openings/{id}/interviews",
}


def _items() -> list[Item]:
    return [
        Item("unreadable", "application could not be read|applications could not be read", "Open the opening", access.VIEW_EDIT),
        Item("to_check", "application to check after reading|applications to check after reading", "Check them", access.VIEW_EDIT),
        Item("to_assess", "application ready to assess|applications ready to assess", "Assess them", access.VIEW_EDIT),
        Item("to_decide", "application to decide|applications to decide", "Decide them", access.APPROVE),
        Item("letters", "letter to approve|letters to approve", "Read and approve", access.APPROVE),
        Item("arrange", "short-listed candidate with no interview arranged|short-listed candidates with no interview arranged", "Arrange interviews", access.VIEW_EDIT),
        Item("cannot_attend", "candidate said they cannot attend|candidates said they cannot attend", "See their reasons", access.VIEW_EDIT),
        Item("absent", "candidate missed the interview|candidates missed their interview", "Arrange again or record the result", access.APPROVE),
        Item("results", "interview result to record|interview results to record", "Record results", access.APPROVE),
        Item("offers_to_make", "selected candidate with no offer yet|selected candidates with no offer yet", "Make the offer", access.APPROVE),
        Item("offers_waiting", "offer waiting for the candidate's answer|offers waiting for the candidates' answers", "See the offers", access.VIEW, tone="info"),
    ]


_STAGE = {**{s: "to_check" for s in (states.PENDING_REVIEW,)}, states.EXTRACTED: "to_assess", states.FAILED: "unreadable",
          **{s: "to_decide" for s in gate2.AWAITING_HR}}


def waiting(session: Session, user: access.Principal, openings: list[JobOpening], now: datetime | None = None) -> list[dict]:
    """What waits for this person, as rows for the page: words, count, button and the openings it is in."""
    now = now or datetime.now(timezone.utc)
    items = {i.key: i for i in _items()}
    may = {o.opening_id: o for o in openings}

    def add(key: str, opening_id: int, note: str = "") -> None:
        item = items[key]
        o = may.get(opening_id)
        if o is None or not user.may(item.level, o.school_id, o.department_id):
            return
        item.per_opening[opening_id] = item.per_opening.get(opening_id, 0) + 1
        if note:
            item.note[opening_id] = min(item.note.get(opening_id, note), note)

    ids = list(may)
    if ids:
        for a in session.scalars(select(Application).where(Application.opening_id.in_(ids)).order_by(Application.application_id)):
            if a.status in _STAGE:
                add(_STAGE[a.status], a.opening_id)
                continue
            if a.status == states.WITHDRAWN or not interviews.is_short_listed(session, a):
                continue
            interview = interviews.current_interview(session, a.application_id)
            result = interviews.current_result(session, a.application_id)
            if result is None:
                if interview is None:
                    add("arrange", a.opening_id)
                elif interview.status == interviews.ABSENT:
                    add("absent", a.opening_id)
                elif interview.marks:
                    add("results", a.opening_id)
                elif interview.candidate_reply == "DECLINED" and interviews.as_utc(interview.scheduled_at) > now:
                    add("cannot_attend", a.opening_id)
            elif a.status == states.SELECTED:
                offer = offers.current(session, a.application_id)
                letter = emails.active_draft(session, a.application_id, emails.OFFER)
                if offer is None:
                    add("offers_to_make", a.opening_id)
                elif offer.reply is None and letter is not None and letter.status == "SENT":
                    add("offers_waiting", a.opening_id, f"answer by {offer.answer_by:%d-%m-%Y}" if offer.answer_by else "")
        for opening_id, counts in emails.waiting_for_approval(session).items():
            for _ in range(sum(counts.values())):
                add("letters", opening_id)

    rows = []
    for item in items.values():
        if not item.count:
            continue
        where = [{"o": may[i], "n": n, "href": LINKS[item.key].format(id=i), "note": item.note.get(i, "")}
                 for i, n in sorted(item.per_opening.items(), key=lambda x: -x[0])]
        main = LINKS[item.key].format(id=where[0]["o"].opening_id) if len(where) == 1 or item.key == "letters" else None
        rows.append({"key": item.key, "words": item.words.split("|")[0 if item.count == 1 else 1], "n": item.count, "action": item.action,
                     "tone": item.tone, "where": where, "href": main})
    return rows


def elsewhere(session: Session, user: access.Principal) -> list[dict]:
    """What waits outside any one opening: the reading queue, and (administrators) the inbox and stopped reading jobs."""
    from backend import inbox, jobs
    from backend.models import Job

    rows = []
    due = jobs.due_count(session)
    if due and user.may_anywhere(access.VIEW_EDIT):
        rows.append({"key": "to_read", "words": "application waiting to be read" if due == 1 else "applications waiting to be read", "n": due, "action": "Open the reading queue",
                     "tone": "", "where": [], "href": "/hr/openings#queue"})
    if user.is_admin:
        mail = len(inbox.waiting(session))
        if mail:
            rows.append({"key": "inbox", "words": "email in the inbox to sort" if mail == 1 else "emails in the inbox to sort", "n": mail, "action": "Open the inbox",
                         "tone": "", "where": [], "href": "/hr/inbox"})
        stuck = len(session.scalars(select(Job.job_id).where(Job.status == jobs.FAILED)).all())
        if stuck:
            rows.append({"key": "stuck", "words": "reading job stopped after repeated failures" if stuck == 1 else "reading jobs stopped after repeated failures", "n": stuck,
                         "action": "See them", "tone": "", "where": [], "href": "/hr/openings#stuck"})
    return rows


def open_openings(openings: list[JobOpening], today: date | None = None) -> list[JobOpening]:
    """The openings still in use: not cancelled or closed. Newest first."""
    return [o for o in openings if o.status == "OPEN"]
