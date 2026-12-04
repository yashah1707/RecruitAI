"""A message HR writes once and sends to a group of candidates (gap review, 2026-11-25).

HR chooses one or more openings and a group (everyone, short-listed,
interview arranged, selected ...). One email is drafted for each candidate in
the group, with their name, reference and post filled in. Like every other
letter it is a draft until a person approves it (Gate 3, backend.emails).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import emails, gate2, states
from backend.models import Application, EmailDraft
from backend.reporting import RANKS

PICKED = "PICKED"  # the candidates HR ticked one by one
GROUPS: dict[str, str] = {
    "ALL": "Everyone who applied (not withdrawn)",
    "SHORTLISTED": "Short-listed at screening",
    "NOT_SHORTLISTED": "Not short-listed at screening",
    "INTERVIEW": "Interview arranged, no result yet",
    states.SELECTED: "Selected",
    states.WAITLISTED: "Waitlisted",
    states.NOT_SELECTED: "Not selected after interview",
    PICKED: "Only the candidates I tick below",
}
# What may be written in the message and is filled in for each candidate.
TOKENS: dict[str, str] = {
    "{name}": "the candidate's name",
    "{reference}": "the application reference",
    "{post}": "the post",
    "{school}": "the school",
}


class MessageError(Exception):
    """The message cannot be drafted as it stands. The message is for the person."""


def in_group(session: Session, application: Application, group: str) -> bool:
    if application.status == states.WITHDRAWN:
        return False
    if group == "ALL":
        return True
    decided = gate2.final_decision(session, application)
    if group == "SHORTLISTED":
        return decided is not None and decided.final_outcome == "SHORTLISTED"
    if group == "NOT_SHORTLISTED":
        return decided is not None and decided.final_outcome != "SHORTLISTED"
    if group == "INTERVIEW":
        return application.status == states.INTERVIEW_SCHEDULED
    return application.status == group


def members(session: Session, opening_ids: list[int], group: str, picked: set[int] | None = None) -> list[Application]:
    """The candidates the message is for. For PICKED, those ticked, within `opening_ids` (the openings this account may edit)."""
    if group not in GROUPS:
        raise MessageError("Choose who the message is for.")
    if group == PICKED:
        if not picked:
            raise MessageError("Tick at least one candidate.")
        found = session.scalars(select(Application).where(Application.application_id.in_(picked),
                                                          Application.opening_id.in_(opening_ids or [-1]))
                                .order_by(Application.opening_id, Application.application_id))
        return [a for a in found if a.status != states.WITHDRAWN]
    if not opening_ids:
        raise MessageError("Choose at least one opening.")
    found = session.scalars(select(Application).where(Application.opening_id.in_(opening_ids))
                            .order_by(Application.opening_id, Application.application_id))
    return [a for a in found if in_group(session, a, group)]


def _filled(text: str, session: Session, application: Application) -> str:
    name, _ = emails._name_and_address(session, application)
    decided = gate2.final_decision(session, application)
    post = decided.final_designation if decided and decided.final_designation else application.applied_designation
    values = {"{name}": name or "Applicant", "{reference}": application.reference,
              "{post}": RANKS.get(post, post), "{school}": application.school.name}
    for token, value in values.items():
        text = text.replace(token, value)
    return text


def draft_for_group(session: Session, opening_ids: list[int], group: str, subject: str, body: str,
                    picked: set[int] | None = None) -> list[EmailDraft]:
    """One draft per candidate in the group. Nothing is sent here."""
    subject, body = " ".join((subject or "").split()), (body or "").replace("\r\n", "\n").strip() + "\n"
    if not subject or len(subject) > 200:
        raise MessageError("Give the message a subject of up to 200 characters.")
    if len(body.strip()) < 40 or len(body) > 8000:
        raise MessageError("The message must be between 40 and 8,000 characters.")
    if emails.PLACEHOLDER in body or emails.PLACEHOLDER in subject:
        raise MessageError("The message still has a part marked [HR: ...]. Write it before drafting.")
    applications = members(session, opening_ids, group, picked)
    if not applications:
        raise MessageError("None of the candidates ticked can be written to (withdrawn, or not in an opening you may change)."
                           if group == PICKED else "No candidate in the openings chosen is in that group. Nothing was drafted.")
    drafts = []
    for application in applications:
        _, address = emails._name_and_address(session, application)
        draft = EmailDraft(application_id=application.application_id, kind=emails.MESSAGE, to_address=address,
                           subject=_filled(subject, session, application)[:250], body=_filled(body, session, application),
                           status="DRAFT", drafted_by="person")
        session.add(draft)
        drafts.append(draft)
    session.flush()
    return drafts
