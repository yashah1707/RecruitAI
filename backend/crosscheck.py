"""What the form states against what is read from the resume (gap review, 2026-11-26, step 3).

Eligibility is assessed on what is read from the resume and checked by HR at
Gate 1 (decision of 2026-11-26, option B). What the candidate typed on the
form is compared with it here, and every difference is said in words for HR
to look at. Nothing is decided from a difference: either side may be the one
that is wrong.
"""

from __future__ import annotations

from backend.form_details import EXAMS, experience_months
from backend.models import Application

# The form's answers, put in the reading's terms.
_PHD = {"AWARDED": "COMPLETED", "SUBMITTED": "THESIS_SUBMITTED", "PURSUING": "PURSUING", "NONE": "NONE"}
_PHD_WORDS = {"COMPLETED": "awarded", "THESIS_SUBMITTED": "thesis submitted", "NONE": "no Ph.D.",
              "NOT_APPLICABLE": "no doctoral study", "REGISTERED": "registered for a Ph.D.", "PURSUING": "pursuing a Ph.D."}
_NET = {"NET": "NET", "JRF": "NET", "CSIR": "NET", "SET": "SET", "SLET": "SLET"}
_NET_WORDS = {"NET": "NET", "SET": "SET", "SLET": "SLET", "NONE": "none"}
MARKS_TOLERANCE, CGPA_TOLERANCE, MONTHS_TOLERANCE = 1.0, 0.1, 12


def differences(application: Application) -> list[str]:
    """Each place the form and the resume reading disagree, in a sentence; empty if they agree or either is missing."""
    stated, read = application.form_details, application.extracted
    if not stated or read is None:
        return []
    out: list[str] = []

    form_phd = _PHD.get(stated.get("phd_status") or "")
    read_phd = read.phd_status
    if form_phd and read_phd:
        same = form_phd == read_phd or (form_phd == "NONE" and read_phd in ("NOT_APPLICABLE", "REGISTERED", "PURSUING")) \
            or (form_phd == "PURSUING" and read_phd == "REGISTERED")  # registered and pursuing are one stage
        if not same:
            out.append(f"Ph.D.: the form says {_PHD_WORDS[form_phd]}; the resume reading says {_PHD_WORDS.get(read_phd, read_phd.lower())}.")
        phd = (stated.get("education") or {}).get("phd") or {}
        if same and form_phd == "COMPLETED" and phd.get("year") and read.phd_award_date and phd["year"] != read.phd_award_date.year:
            out.append(f"Ph.D. year: the form says {phd['year']}; the resume reading says {read.phd_award_date.year}.")

    net = stated.get("net")
    if net is not None and read.net_set_status:
        form_net = _NET.get(net.get("exam") or "", "NET") if net.get("cleared") else "NONE"
        if form_net != read.net_set_status:
            told = f"{EXAMS.get(net.get('exam'), 'cleared')}" if net.get("cleared") else "not cleared"
            out.append(f"NET/SET/SLET: the form says {told}; the resume reading says {_NET_WORDS.get(read.net_set_status, read.net_set_status)}.")

    pg = (stated.get("education") or {}).get("pg") or {}
    if pg.get("marks_kind") == "PERCENT" and pg.get("marks") is not None and read.marks_pct is not None:
        if abs(pg["marks"] - read.marks_pct) > MARKS_TOLERANCE:
            out.append(f"Master's marks: the form says {pg['marks']:g}%; the resume reading says {read.marks_pct:g}%.")
    elif pg.get("marks_kind") == "CGPA" and pg.get("marks") is not None and read.cgpa is not None:
        if abs(pg["marks"] - read.cgpa) > CGPA_TOLERANCE:
            out.append(f"Master's CGPA: the form says {pg['marks']:g}; the resume reading says {read.cgpa:g}.")
    if pg.get("year") and read.masters_award_date and pg["year"] != read.masters_award_date.year:
        out.append(f"Master's year: the form says {pg['year']}; the resume reading says {read.masters_award_date.year}.")

    # Like with like (asked in testing, 2026-12-04): every post on the form against every post read from the resume,
    # teaching and industry alike. Comparing with the teaching years alone flagged anyone with an industry post.
    read_posts = _posts_read(application) if stated.get("experience") else None
    if read_posts is not None:
        months, read_months = experience_months(stated), experience_months({"experience": read_posts})
        if abs(months - read_months) >= MONTHS_TOLERANCE:
            out.append(f"Experience: the posts listed on the form come to {months / 12:.1f} years; the posts read from "
                       f"the resume come to {read_months / 12:.1f} years.")
    return out


def _month(stated: str | None, end: bool) -> str | None:
    """"2021-08" as it is; a bare year at mid-year, so the guess errs neither way; None when there is no date."""
    if not stated or len(stated) < 4 or not stated[:4].isdigit():
        return None
    return stated[:7] if len(stated) >= 7 and stated[4] == "-" else f"{stated[:4]}-06" if not end else f"{stated[:4]}-07"


def _posts_read(application: Application) -> list[dict] | None:
    """The posts read from the resume in the form's terms, or None when one has no start date (no total to compare)."""
    from sqlalchemy import select
    from sqlalchemy.orm import object_session
    from sqlalchemy.orm.exc import UnmappedInstanceError

    from backend.models import CandidateExperience

    try:
        session = object_session(application)
    except UnmappedInstanceError:  # a stand-in, not a stored application
        return None
    if session is None:
        return None
    posts = []
    for x in session.scalars(select(CandidateExperience).where(
            CandidateExperience.application_id == application.application_id)):
        start = _month(x.start_stated, end=False)
        if start is None:
            return None
        end = None if x.is_current else _month(x.end_stated, end=True)
        if not x.is_current and end is None:
            return None
        posts.append({"from": start, "to": end})
    return posts
