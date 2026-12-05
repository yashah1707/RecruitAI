"""Every page and action added on 25 and 26 November, tried by the accounts that must not use it: one of another school,
a view-only account, an interviewer not on the panel, and someone not signed in. Nothing may be shown or changed.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend import emails, gate2, interviews, states
from backend.models import (
    Department, EmailDraft, Interview, InterviewMark, InterviewPanelMember, InterviewResult, JobOpening,
    Offer, School,
)
from tests.test_backend_access import _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _other_person, session  # noqa: F401
from tests.test_backend_intake import _storage  # noqa: F401

LATER = (datetime.now(timezone.utc) + timedelta(days=3)).replace(tzinfo=None, second=0, microsecond=0)


def _world(engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _assessed(s, tmp_path, _other_person())  # School of Humanities
        b = _assessed(s, tmp_path, _other_person())
        b.opening_id = a.opening_id
        for x in (a, b):
            gate2.approve(s, x)
        s.commit()
        member = _account(s, "Panel Member", "INTERVIEWER")
        interviews.add_to_panel(s, a.opening, member.user_id, "user:hr")
        interviews.schedule(s, a, LATER, "IN_PERSON", "Room 1", "user:hr")
        interviews.current_interview(s, a.application_id).scheduled_at = datetime.now(timezone.utc) - timedelta(hours=1)
        interviews.enter_marks(s, a, member.user_id, {"subject": "25", "teaching": "20", "research": "15", "communication": "15"})
        cs = s.get(School, "SCH-008")
        from backend import schools

        dept = schools.add_department(s, cs, "CS")
        s.commit()
        world = {"o": a.opening_id, "a": a.application_id, "b": b.application_id,
                 "draft": emails.active_draft(s, a.application_id).draft_id, "member": member.user_id, "dept": dept.department_id,
                 "outsider": _account(s, "Omar Outside", "SCHOOL_HR", [("SCH-008", None, "APPROVE")]),
                 "viewer": _account(s, "Vani Viewer", "SCHOOL_HR", [(a.school_id, None, "VIEW")]),
                 "stranger": _account(s, "Stan Stranger", "INTERVIEWER"),
                 "hr_admin": _account(s, "Hari Hr", "HR_ADMIN")}
        s.expire_on_commit = False
    return world


def _snapshot(engine) -> dict:
    with Session(engine) as s:
        count = lambda m: s.scalar(select(func.count()).select_from(m))  # noqa: E731
        return {
            "panel": count(InterviewPanelMember), "interviews": count(Interview), "marks": count(InterviewMark),
            "results": count(InterviewResult), "offers": count(Offer), "letters": count(EmailDraft),
            "letter_states": sorted(s.scalars(select(EmailDraft.status))),
            "schools": sorted(s.scalars(select(School.name))), "closed": sorted(str(x) for x in s.scalars(select(School.closed_at))),
            "departments": sorted(s.scalars(select(Department.name))),
            "openings": sorted((o.status, str(o.panel_view)) for o in s.scalars(select(JobOpening))),
        }


def _routes(w):
    o, a, draft, dept, member = w["o"], w["a"], w["draft"], w["dept"], w["member"]
    soon = (date.today() + timedelta(days=5)).isoformat()
    return [
        ("GET", f"/hr/openings/{o}/interviews", None), ("GET", f"/hr/openings/{o}/merit", None),
        ("GET", f"/hr/openings/{o}/merit.xlsx", None), ("GET", f"/hr/openings/{o}/record", None),
        ("GET", f"/hr/letters/{draft}", None), ("GET", f"/hr/openings/{o}/settings", None),
        ("POST", f"/hr/openings/{o}/cancel", {"cancel_reason": "x"}), ("POST", f"/hr/openings/{o}/panel", {"user_id": str(member)}),
        ("POST", f"/hr/openings/{o}/panel/email", {}), ("POST", f"/hr/openings/{o}/panel/{member}/remove", {}),
        ("POST", f"/hr/applications/{w['b']}/interview", {"when": LATER.strftime("%Y-%m-%dT%H:%M"), "mode": "IN_PERSON", "place": "R"}),
        ("POST", f"/hr/applications/{a}/interview/absent", {}),
        ("POST", f"/hr/applications/{a}/result", {"result": "SELECTED"}),
        ("POST", f"/hr/applications/{a}/offer", {"joining_date": soon, "answer_by": soon, "report_to": "x", "pay_level": "y"}),
        ("POST", "/hr/letters", {"draft_id": str(draft), "do": "approve"}),
        ("POST", "/hr/letters", {"draft_id": str(draft), "do": "discard"}),
        ("POST", f"/hr/letters/{draft}", {"do": "discard"}),
        ("POST", "/hr/messages", {"group": "PICKED", "application_id": str(a), "subject": "Hi",
                                  "body": "Dear {name}, a message long enough to be drafted for you."}),
        ("POST", f"/hr/openings/{o}/interviews/schedule-many", {"application_id": str(w["b"]), "start": LATER.strftime("%Y-%m-%dT%H:%M"),
                                                               "minutes": "30", "mode": "IN_PERSON", "place": "R"}),
        ("POST", f"/hr/applications/{a}/ask-details", {}),
        ("POST", "/admin/schools", {"name": "Evil School", "faculty": "F", "regulator_id": "UGC"}),
        ("POST", "/admin/schools/SCH-013/update", {"name": "Renamed", "faculty": "F", "regulator_id": "UGC"}),
        ("POST", "/admin/schools/SCH-013/close", {}), ("POST", "/admin/schools/SCH-008/departments", {"name": "Evil"}),
        ("POST", f"/admin/departments/{dept}/rename", {"name": "Evil"}), ("POST", f"/admin/departments/{dept}/close", {}),
        ("POST", f"/admin/openings/{o}/panel-view", {"own": "yes", "shown": "personal.contact"}),
        ("POST", "/hr/policy/marking", {"label": "Only", "most": "50"}),
        ("POST", f"/interview/applications/{a}/marks", {"subject": "1", "teaching": "1", "research": "1", "communication": "1"}),
    ]


def test_nothing_added_on_these_days_is_open_to_an_account_that_must_not_use_it(web, engine, tmp_path):
    w = _world(engine, tmp_path)
    before = _snapshot(engine)
    leaks = []
    for who in ("outsider", "viewer", "stranger", None):
        if who:
            _sign_in(web, w[who])
        else:
            web.cookies.clear()
        for method, path, data in _routes(w):
            if who == "viewer" and method == "GET" and path.startswith("/hr/") and "/interview" not in path.split("/hr/")[0]:
                continue  # a view-only account of this school may read its pages; it must not change anything
            r = web.request(method, path, data=data, follow_redirects=False)
            where = r.headers.get("location", "")
            # Refused outright; or, not signed in, sent to sign in; or answered with a refusal in words (a message
            # marked as failed, or a form returned with its error). What matters is checked below: nothing changed.
            fine = (r.status_code in (401, 403, 404) or (who is None and r.status_code == 303 and "/login" in where)
                    or (who is not None and r.status_code == 303 and "/login" not in where))
            if not fine:
                leaks.append((who, method, path, r.status_code))
    assert leaks == []
    assert _snapshot(engine) == before  # and nothing changed


def test_the_hr_administrator_is_kept_off_the_university_administrators_pages(web, engine, tmp_path):
    w = _world(engine, tmp_path)
    _sign_in(web, w["hr_admin"])
    for method, path, data in _routes(w):
        if path.startswith("/admin/"):
            assert web.request(method, path, data=data, follow_redirects=False).status_code == 403, path


# --- the offer letter follows the result; the link is not sent again and again; spreadsheets hold text -----------------


def _selected_with_offer(session, tmp_path):
    from backend import offers
    from tests.test_backend_round import _interviewed

    opening, (a, b), _ = _interviewed(session, tmp_path)
    interviews.record_result(session, a, states.SELECTED, "", "user:hr")
    soon = date.today()
    offer = offers.make(session, a, joining=soon + timedelta(days=20), answer_by=soon + timedelta(days=7), report_to="the Dean",
                        pay_level="Level 10", notes="", actor="user:hr")
    return opening, a, b, offer


def test_an_unsent_offer_letter_is_withdrawn_when_the_result_changes(session, tmp_path):
    _, a, _, _ = _selected_with_offer(session, tmp_path)
    letter = emails.active_draft(session, a.application_id, emails.OFFER)
    emails.approve(session, letter, "user:hr")
    interviews.record_result(session, a, states.WAITLISTED, "", "user:hr")
    assert letter.status == "DISCARDED"


def test_the_result_cannot_be_changed_once_the_offer_letter_has_gone(session, tmp_path):
    _, a, _, _ = _selected_with_offer(session, tmp_path)
    letter = emails.active_draft(session, a.application_id, emails.OFFER)
    letter.status, letter.sent_at = "SENT", datetime.now(timezone.utc)
    with pytest.raises(interviews.InterviewError, match="offer of appointment"):
        interviews.record_result(session, a, states.WAITLISTED, "", "user:hr")
    assert a.status == states.SELECTED


def test_an_offer_letter_is_refused_for_a_candidate_no_longer_selected_or_who_has_answered(session, tmp_path):
    _, a, _, offer = _selected_with_offer(session, tmp_path)
    letter = emails.active_draft(session, a.application_id, emails.OFFER)
    assert "result letter first" in emails.problem_with(letter)  # the selection is told before the offer
    result = emails.active_draft(session, a.application_id, emails.RESULT)
    result.status, result.sent_at = "SENT", datetime.now(timezone.utc)
    assert emails.problem_with(letter) is None
    offer.reply = "DECLINED"
    assert "no longer applies" in emails.problem_with(letter)
    with pytest.raises(emails.DraftError):
        emails.approve(session, letter, "user:hr")
    offer.reply = None
    a.status = states.WAITLISTED  # however it came about, the letter must not go
    with pytest.raises(emails.DraftError):
        emails.send(session, letter, transport=type("Box", (), {"send": lambda self, *x: None})())


def test_what_a_candidate_typed_reaches_the_new_spreadsheets_as_text_not_a_formula(session, tmp_path):
    from io import BytesIO

    from openpyxl import load_workbook

    from backend import export, merit

    opening, a, _, _ = _selected_with_offer(session, tmp_path)
    evil = '=HYPERLINK("http://evil.example","click")'
    a.applicant_name = evil
    session.flush()
    sheet = load_workbook(BytesIO(merit.workbook(merit.build(session, opening)))).active
    names = [(c.value, c.data_type) for row in sheet.iter_rows() for c in row if isinstance(c.value, str) and "HYPERLINK" in c.value]
    assert names == [(evil, "s")]  # as typed, kept as text
    book = load_workbook(BytesIO(export.opening_workbook(session, opening, {})))
    found = [(c.value, c.data_type) for ws in book.worksheets for row in ws.iter_rows() for c in row
             if isinstance(c.value, str) and "HYPERLINK" in c.value]
    assert found and all(v == (evil, "s") for v in found)
