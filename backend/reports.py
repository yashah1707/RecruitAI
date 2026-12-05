"""The Reports page (gap review, 2026-11-26): posts against selections by reserved category, and how long each stage
of hiring takes. Over the openings the account may see.
"""

from __future__ import annotations

from datetime import datetime
from statistics import mean

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import interviews, offers, states
from backend.models import Application, Interview, InterviewResult, JobOpening, Offer

_VERTICAL = ("SC", "ST", "OBC-NCL", "EWS")


def reservation(session: Session, openings: list[JobOpening]) -> list[dict]:
    """For each opening that states its posts: per reserved category, the posts and the candidates holding them."""
    rows = []
    for o in openings:
        summary = interviews.posts_summary(session, o)
        if summary is None:
            continue
        reserved = o.reserved_posts or {}
        held = summary["selected"]
        holders = interviews._selected(session, o)
        vertical_filled = {c: len([a for a in holders if a.category == c]) for c in _VERTICAL}
        lines = [{"category": c, "reserved": reserved[c], "selected": vertical_filled.get(c, 0) if c != "PwD" else
                  len([a for a in holders if a.differently_abled or a.category == "PwD"])}
                 for c in (*_VERTICAL, "PwD") if reserved.get(c)]
        unreserved_posts = o.posts - sum(reserved.get(c, 0) for c in _VERTICAL)
        lines.append({"category": "Unreserved", "reserved": unreserved_posts,
                      "selected": held - sum(min(vertical_filled[c], reserved.get(c, 0)) for c in _VERTICAL)})
        rows.append({"o": o, "posts": o.posts, "selected": held, "lines": lines,
                     "short": [line for line in lines if line["selected"] < line["reserved"] and line["category"] != "Unreserved"]})
    return rows


def _days(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return round((interviews.as_utc(end) - interviews.as_utc(start)).total_seconds() / 86400, 1)


STAGES = (("decision", "Applied → screening decision"), ("interview", "Screening decision → interview"),
          ("result", "Interview → result"), ("answer", "Result → answer to the offer"))


def timing(session: Session, openings: list[JobOpening]) -> dict:
    """Average days for each stage, per opening and over all of them. A stage not yet reached is left out."""
    per_opening, everyone = [], {key: [] for key, _ in STAGES}
    for o in openings:
        found = {key: [] for key, _ in STAGES}
        for a in session.scalars(select(Application).where(Application.opening_id == o.opening_id,
                                                           Application.status != states.WITHDRAWN)):
            moves = {t.to_state: t.occurred_at for t in a.transitions}
            decided = moves.get(states.HR_APPROVED)
            first_interview = session.scalars(select(Interview).where(Interview.application_id == a.application_id)
                                              .order_by(Interview.interview_id)).first()
            held = interviews.current_interview(session, a.application_id)
            result = session.scalars(select(InterviewResult).where(InterviewResult.application_id == a.application_id)
                                     .order_by(InterviewResult.id)).first()
            offer = session.scalars(select(Offer).where(Offer.application_id == a.application_id, Offer.reply.is_not(None))
                                    .order_by(Offer.id)).first()
            for key, span in (("decision", _days(a.created_at, decided)),
                              ("interview", _days(decided, first_interview.scheduled_at if first_interview else None)),
                              ("result", _days(held.scheduled_at if held else None, result.decided_at if result else None)),
                              ("answer", _days(result.decided_at if result else None, offer.replied_at if offer else None))):
                if span is not None and span >= 0:
                    found[key].append(span)
                    everyone[key].append(span)
        per_opening.append({"o": o, **{key: (round(mean(v), 1) if v else None) for key, v in found.items()},
                            "counted": {key: len(v) for key, v in found.items()}})
    return {"openings": [r for r in per_opening if any(r["counted"].values())],
            "overall": {key: (round(mean(v), 1) if v else None) for key, v in everyone.items()},
            "counted": {key: len(v) for key, v in everyone.items()}}


# --- the record of one opening, to print or keep ------------------------------------------------------------


def opening_record(session: Session, opening: JobOpening) -> dict:
    """Everything about one opening on one page: the post, every application and what became of it, the panel, the
    letters sent, and who decided what and when."""
    from backend import emails, gate2
    from backend.models import CandidatePersonalDetails, EmailDraft

    rows = []
    for a in session.scalars(select(Application).where(Application.opening_id == opening.opening_id)
                             .order_by(Application.application_id)):
        personal = session.get(CandidatePersonalDetails, a.candidate_id)
        decision = gate2.decision_on_record(session, a)
        interview = interviews.current_interview(session, a.application_id)
        result = interviews.current_result(session, a.application_id)
        offer = offers.current(session, a.application_id)
        sent = session.scalars(select(EmailDraft).where(EmailDraft.application_id == a.application_id, EmailDraft.status == "SENT")
                               .order_by(EmailDraft.sent_at)).all()
        rows.append({"a": a, "name": a.applicant_name or (personal.full_name if personal else None), "decision": decision,
                     "interview": interview, "average": interviews.average(interview) if interview and interview.status == interviews.SCHEDULED else None,
                     "result": result, "offer": offer, "letters": sent,
                     "offer_sent": offer is not None and emails.last_sent(session, a.application_id, emails.OFFER) is not None,
                     "withdrawn_by": next((t.actor for t in reversed(a.transitions) if t.to_state == states.WITHDRAWN), None)})
    merit = {r["a"].application_id: r["rank"] for r in interviews.merit_list(session, opening)}
    return {"o": opening, "rows": rows, "merit": merit, "panel": interviews.panel(session, opening.opening_id),
            "posts": interviews.posts_summary(session, opening), "KINDS": emails}
