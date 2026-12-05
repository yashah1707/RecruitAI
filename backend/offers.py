"""The offer of appointment, and the candidate's answer (gap review, 2026-11-26).

For a selected candidate HR gives the joining date, the date to answer by, the
place to report and the pay; the letter is drafted for a person to approve,
like every letter (Gate 3). Once it has gone, the candidate accepts or
declines on their private link (backend.applicant), and HR sees the answer.
A declined offer frees the post for another candidate.

The wording is a draft until the university gives its own format.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import emails, settings, states
from backend.models import Application, Offer

ACCEPTED, DECLINED = "ACCEPTED", "DECLINED"


class OfferError(Exception):
    """The offer cannot be made or answered as asked. The message is for the person."""


def current(session: Session, application_id: int) -> Offer | None:
    return session.scalars(select(Offer).where(Offer.application_id == application_id)
                           .order_by(Offer.id.desc()).limit(1)).first()


def declined(session: Session, application_id: int) -> bool:
    offer = current(session, application_id)
    return offer is not None and offer.reply == DECLINED


def in_words(session: Session, offer: Offer | None) -> str | None:
    """Where an offer stands, for the record and the Excel file (lower case). Until a changed offer's new letter goes
    the candidate cannot answer, so it is not "made, not answered" (testing, 2026-12-05)."""
    if offer is None:
        return None
    if offer.reply:
        return {ACCEPTED: "accepted", DECLINED: "declined"}[offer.reply]
    letter = emails.active_draft(session, offer.application_id, emails.OFFER)
    if letter is not None and letter.status == "SENT":
        return "made, not answered"
    if emails.last_sent(session, offer.application_id, emails.OFFER) is not None:
        return "changed; the new letter has not gone"
    return "recorded; its letter has not gone"


def make(session: Session, application: Application, *, joining: date | None, answer_by: date | None, report_to: str,
         pay_level: str, notes: str, actor: str, today: date | None = None) -> Offer:
    """Record the offer's terms and draft the letter. An earlier offer not yet answered is replaced."""
    today = today or date.today()
    if application.status != states.SELECTED:
        raise OfferError("An offer is made only to a candidate recorded as selected.")
    earlier = current(session, application.application_id)
    if earlier is not None and earlier.reply:
        raise OfferError(f"The candidate has already {earlier.reply.lower()} the offer.")
    if answer_by is None or answer_by < today:
        raise OfferError("Give the date to answer by, today or later.")
    if joining is None or joining < answer_by:
        raise OfferError("Give the date of joining, on or after the date to answer by.")
    report_to = " ".join((report_to or "").split())[:300]
    pay_level = " ".join((pay_level or "").split())[:120] or (application.opening.pay_level or "")
    if not report_to:
        raise OfferError("Say where and to whom the candidate reports on joining.")
    if not pay_level:
        raise OfferError("Give the pay (the level, or the scale).")
    offer = Offer(application_id=application.application_id, joining_date=joining, answer_by=answer_by, report_to=report_to,
                  pay_level=pay_level, notes=(notes or "").strip()[:2000] or None, created_by=actor)
    session.add(offer)
    session.flush()
    _draft(session, application, offer)
    return offer


def answer(session: Session, application: Application, accept: bool, note: str = "", today: date | None = None) -> Offer:
    """The candidate's answer, from their private link, once the letter has gone."""
    today = today or date.today()
    offer = current(session, application.application_id)
    letter = emails.active_draft(session, application.application_id, emails.OFFER)
    if offer is None or letter is None or letter.status != "SENT" or application.status != states.SELECTED:
        raise OfferError("There is no offer to answer.")
    if offer.reply:
        raise OfferError(f"You have already {offer.reply.lower()} this offer.")
    if today > offer.answer_by:
        raise OfferError("The date to answer by has passed. Please write to Human Resources, quoting your reference.")
    offer.reply, offer.reply_note = (ACCEPTED if accept else DECLINED), " ".join((note or "").split())[:300] or None
    offer.replied_at = datetime.now(timezone.utc)
    session.flush()
    return offer


def compose(session: Session, application: Application, offer: Offer, replaces: datetime | None = None) -> tuple[str, str]:
    from backend import applicant
    from backend.interviews import _greeting, _post

    post, o = _post(session, application), application.opening
    where = o.school.name + (f", {o.department.name}" if o.department else "")
    link = applicant.full_link(session, application)
    reply = (f"Please tell us whether you accept this offer by {offer.answer_by:%d-%m-%Y}, at your own private link:\n\n  {link}\n\n"
             if link else
             f"Please tell us whether you accept this offer by {offer.answer_by:%d-%m-%Y}, by replying to this message and "
             "quoting the reference above.\n\n")
    subject = f"Application {application.reference}: offer of appointment, {post}"
    body = (f"{_greeting(session, application)}\n\n"
            f"With reference to your application ({application.reference}) and your interview, we are pleased to offer you "
            f"appointment to the post of {post} in {where}, {settings.INSTITUTION_NAME}, on the following terms:\n\n"
            + (f"  (This offer replaces the one we sent you on {replaces.astimezone():%d-%m-%Y}. Please answer this one.)\n\n"
               if replaces else "") +
            f"  Pay: {offer.pay_level}\n"
            f"  Date of joining: {offer.joining_date:%d-%m-%Y}\n"
            f"  Reporting to: {offer.report_to}\n\n"
            "The appointment is subject to the verification of your original certificates and documents on joining, and to "
            "the rules of the university.\n\n"
            + (offer.notes + "\n\n" if offer.notes else "")
            + reply
            + "If we do not hear from you by then, the offer may be withdrawn.\n\n"
            f"Yours sincerely,\nHuman Resources\n{settings.INSTITUTION_NAME}\n")
    return subject, body


def _draft(session: Session, application: Application, offer: Offer) -> None:
    from backend.interviews import _draft as draft_letter

    went = emails.last_sent(session, application.application_id, emails.OFFER)
    replaces = None
    if went is not None and went.sent_at is not None:
        from backend.interviews import as_utc

        replaces = as_utc(went.sent_at)
    draft_letter(session, application, emails.OFFER, *compose(session, application, offer, replaces))
