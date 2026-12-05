"""What the candidate states on the university's own application form, beyond who they are (gap review, 2026-11-26).

Education (UG, PG, Ph.D.), Ph.D. status, NET/SET/SLET, and the posts held. It
is not what eligibility is assessed on: that stays what is read from the
resume and checked by HR at Gate 1 (decision of 2026-11-26, option B). What the
form states is kept for cross-checking, and it decides which documents the
candidate must upload.

`parse` reads the form's fields (as typed) into a tidy record and every problem
with them, keyed by field, so the form can show them together.
"""

from __future__ import annotations

import re
from datetime import date

LEVELS: dict[str, str] = {"ug": "Bachelor's degree (UG)", "pg": "Master's degree (PG)", "phd": "Ph.D."}
PHD_STATUSES: dict[str, str] = {"AWARDED": "Awarded", "SUBMITTED": "Thesis submitted, not yet awarded",
                                "PURSUING": "Pursuing: registered, thesis not yet submitted", "NONE": "No Ph.D."}
EXAMS: dict[str, str] = {"NET": "UGC-NET", "JRF": "UGC-NET with JRF", "CSIR": "CSIR-NET", "SET": "SET", "SLET": "SLET"}
MARKS_KINDS: dict[str, str] = {"PERCENT": "Percentage", "CGPA": "CGPA"}
CGPA_SCALES: tuple[int, ...] = (4, 5, 7, 10)
POST_ROWS = 6  # posts held a candidate can list
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
FIRST_YEAR = 1950


def _tidy(text, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def _year(text: str, errors: dict, key: str, words: str) -> int | None:
    text = (text or "").strip()
    if not text.isdigit() or not FIRST_YEAR <= int(text) <= date.today().year:
        errors[key] = f"Enter the year {words} as four digits, for example 2015."
        return None
    return int(text)


def _month(text: str) -> str | None:
    """A month as the form's month box gives it (YYYY-MM), or None if it is not one."""
    m = _MONTH_RE.match((text or "").strip())
    if not m or not 1 <= int(m.group(2)) <= 12 or not FIRST_YEAR <= int(m.group(1)) <= date.today().year:
        return None
    return m.group(0)


def _number(text: str) -> float | None:
    try:
        value = float((text or "").strip())
    except ValueError:
        return None
    return value if value == value else None  # not NaN


def _education(raw: dict, level: str, errors: dict, *, needs_marks: bool = True, year_words: str = "of passing") -> dict:
    """One level of education as typed, checked. `needs_marks` is False for a Ph.D. (it has no marks)."""
    k = lambda name: f"{level}_{name}"  # noqa: E731
    row = {"degree": _tidy(raw.get(k("degree")), 120), "subject": _tidy(raw.get(k("subject")), 120),
           "institution": _tidy(raw.get(k("institution")), 200)}
    words = LEVELS[level]
    if not row["degree"] and level != "phd":
        example = "B.Sc. or B.Tech." if level == "ug" else "M.Sc. or M.Tech."  # one example for both read wrongly (testing, 2026-12-05)
        errors[k("degree")] = f"Enter the name of your {words}, for example {example}"
    if not row["subject"]:
        errors[k("subject")] = f"Enter the subject of your {words}."
    if not row["institution"]:
        errors[k("institution")] = "Enter the university or college."
    row["year"] = _year(raw.get(k("year")), errors, k("year"), year_words)
    if needs_marks:
        kind = (raw.get(k("marks_kind")) or "").strip()
        value = _number(raw.get(k("marks")))
        if kind not in MARKS_KINDS:
            errors[k("marks_kind")] = "Say whether your result is a percentage or a CGPA."
        elif kind == "PERCENT":
            if value is None or not 0 < value <= 100:
                errors[k("marks")] = "Enter the percentage, from 0 to 100, for example 68.4."
            row.update(marks_kind=kind, marks=value)
        else:
            scale = (raw.get(k("scale")) or "").strip()
            if not scale.isdigit() or int(scale) not in CGPA_SCALES:
                errors[k("scale")] = "Choose the scale your CGPA is out of."
            elif value is None or not 0 < value <= int(scale):
                errors[k("marks")] = f"Enter the CGPA, out of {scale}, for example 8.2."
            row.update(marks_kind=kind, marks=value, scale=int(scale) if scale.isdigit() else None)
    return row


def parse(raw: dict) -> tuple[dict, dict[str, str]]:
    """The candidate's statements, from the form's fields as typed: (record, errors)."""
    errors: dict[str, str] = {}
    record: dict = {"education": {"ug": _education(raw, "ug", errors), "pg": _education(raw, "pg", errors)}}

    status = (raw.get("phd_status") or "").strip()
    if status not in PHD_STATUSES:
        errors["phd_status"] = "Say whether you hold a Ph.D."
    record["phd_status"] = status or None
    if status in ("AWARDED", "SUBMITTED"):
        phd = _education(raw, "phd", errors, needs_marks=False,
                         year_words="it was awarded" if status == "AWARDED" else "the thesis was submitted")
        phd["degree"] = phd["degree"] or "Ph.D."
        record["education"]["phd"] = phd

    cleared = (raw.get("net_cleared") or "").strip()
    if cleared not in ("yes", "no"):
        errors["net_cleared"] = "Say whether you have cleared NET, SET or SLET."
        record["net"] = None
    elif cleared == "no":
        record["net"] = {"cleared": False}
    else:
        exam = (raw.get("net_exam") or "").strip()
        if exam not in EXAMS:
            errors["net_exam"] = "Choose the examination you cleared."
        subject = _tidy(raw.get("net_subject"), 120)
        if not subject:
            errors["net_subject"] = "Enter the subject you cleared it in."
        record["net"] = {"cleared": True, "exam": exam or None, "subject": subject,
                         "year": _year(raw.get("net_year"), errors, "net_year", "you cleared it")}

    posts = []
    for n in range(1, POST_ROWS + 1):
        k = lambda name: f"exp{n}_{name}"  # noqa: E731
        institution, post = _tidy(raw.get(k("institution")), 200), _tidy(raw.get(k("post")), 120)
        start, end, current = raw.get(k("from")), raw.get(k("to")), (raw.get(k("current")) or "") == "yes"
        if not (institution or post or (start or "").strip() or (end or "").strip() or current):
            continue  # an empty row
        row = {"institution": institution, "post": post, "from": _month(start), "to": None if current else _month(end),
               "current": current}
        if not institution:
            errors[k("institution")] = "Enter the institution, or clear this row."
        if not post:
            errors[k("post")] = "Enter the post held, for example Assistant Professor."
        if row["from"] is None:
            errors[k("from")] = "Enter the month and year you started."
        if not current and row["to"] is None:
            errors[k("to")] = "Enter the month and year you left, or tick that you still hold the post."
        if row["from"] and row["to"] and row["to"] < row["from"]:
            errors[k("to")] = "The month you left is before the month you started."
        posts.append(row)
    record["experience"] = posts
    return record, errors


def experience_months(record: dict | None, today: date | None = None) -> int:
    """Months in the posts the form lists (overlaps counted once), to the day for a post still held."""
    today = today or date.today()
    covered: set[tuple[int, int]] = set()
    for row in (record or {}).get("experience") or []:
        if not row.get("from"):
            continue
        y, m = map(int, row["from"].split("-"))
        ey, em = map(int, row["to"].split("-")) if row.get("to") else (today.year, today.month)
        while (y, m) <= (ey, em):
            covered.add((y, m))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return len(covered)
