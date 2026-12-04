"""Home (clean-up step 2): what waits for a person, counted per opening over the openings they may see, and shown only
to an account that may do it.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from backend import access, applicant, emails, gate2, home, interviews, offers, states
from tests.test_backend_access import _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _other_person, session  # noqa: F401
from tests.test_backend_intake import _storage  # noqa: F401
from tests.test_backend_round import LATER, _interviewed


def _todo(session, user, openings):
    return {r["key"]: r for r in home.waiting(session, access.principal_of(user), openings)}


def test_home_lists_each_step_of_the_round_that_waits_and_where(session, tmp_path):
    opening, (a, b), _ = _interviewed(session, tmp_path)  # both interviewed and marked, no result yet
    c = _assessed(session, tmp_path, _other_person())
    c.opening_id = opening.opening_id
    gate2.approve(session, c)  # short-listed, no interview arranged; its decision letter waits for approval
    d = _assessed(session, tmp_path, _other_person())
    d.opening_id = opening.opening_id  # assessed, not decided
    session.commit()
    hr = _account(session, "Hema Approver", "SCHOOL_HR", [(opening.school_id, None, "APPROVE")])

    todo = _todo(session, hr, [opening])
    assert todo["results"]["n"] == 2 and todo["arrange"]["n"] == 1 and todo["to_decide"]["n"] == 1
    assert todo["letters"]["n"] >= 1 and todo["to_decide"]["href"] == f"/hr/openings/{opening.opening_id}?show=needs"
    assert (todo["results"]["n"], todo["results"]["words"]) == (2, "interview results to record")
    assert [w["o"].opening_id for w in todo["arrange"]["where"]] == [opening.opening_id]

    interviews.record_result(session, a, states.SELECTED, "", "user:hr")
    assert _todo(session, hr, [opening])["offers_to_make"]["n"] == 1
    soon = date.today()
    offers.make(session, a, joining=soon + timedelta(days=20), answer_by=soon + timedelta(days=7), report_to="the Dean",
                pay_level="Level 10", notes="", actor="user:hr")
    letter = emails.active_draft(session, a.application_id, emails.OFFER)
    letter.status, letter.sent_at = "SENT", datetime.now(timezone.utc)
    todo = _todo(session, hr, [opening])
    assert "offers_to_make" not in todo and todo["offers_waiting"]["n"] == 1 and todo["offers_waiting"]["tone"] == "info"
    assert todo["offers_waiting"]["where"][0]["note"].startswith("answer by ")

    interviews.schedule(session, c, LATER, "IN_PERSON", "Room 2", "user:hr")
    interviews.current_interview(session, c.application_id).candidate_reply = applicant.DECLINED
    assert _todo(session, hr, [opening])["cannot_attend"]["n"] == 1
    interviews.current_interview(session, c.application_id).scheduled_at = datetime.now(timezone.utc) - timedelta(hours=2)
    interviews.mark_absent(session, c, "user:hr")
    assert _todo(session, hr, [opening])["absent"]["n"] == 1


def test_an_account_sees_only_what_it_may_do_and_only_its_openings(session, tmp_path):
    opening, (a, b), _ = _interviewed(session, tmp_path)
    viewer = _account(session, "Vani Viewer", "SCHOOL_HR", [(opening.school_id, None, "VIEW")])
    editor = _account(session, "Eddie Editor", "SCHOOL_HR", [(opening.school_id, None, "VIEW_EDIT")])
    elsewhere = _account(session, "Omar Outside", "SCHOOL_HR", [("SCH-008", None, "APPROVE")])
    assert _todo(session, viewer, [opening]) == {}  # recording a result needs approval rights
    assert "results" not in _todo(session, editor, [opening])
    assert _todo(session, elsewhere, []) == {}  # not one of its openings: nothing of it is counted


def test_the_home_page_is_the_first_page_and_says_when_nothing_waits(web, engine, tmp_path):
    from sqlalchemy.orm import Session

    with Session(engine) as s:
        quiet = _account(s, "Quinn Quiet", "SCHOOL_HR", [("SCH-008", None, "APPROVE")])
    _sign_in(web, quiet)
    page = web.get("/")
    assert page.status_code == 200 and "Nothing is waiting for you." in page.text and "Your openings" in page.text
    assert 'aria-current="page">Home' in page.text
