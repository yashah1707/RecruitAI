"""Clean-up step 4: an opening's pages share one head with four tabs; its Settings hold what is done to the opening
itself; the Interviews list gives each candidate one row with the next step in words.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend import emails, interviews, offers, states
from tests.test_backend_access import _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _other_person, session  # noqa: F401
from tests.test_backend_intake import _storage  # noqa: F401
from tests.test_backend_round import _interviewed


def _tabs(page: str) -> list[tuple[str, bool]]:
    nav = page.split('aria-label="Parts of this opening"')[1].split("</nav>")[0]
    return [(href.replace("&amp;", "&"), bool(current)) for href, current in re.findall(r'<a href="([^"]+)"( aria-current="page")?>', nav)]


def test_every_page_of_an_opening_has_the_same_four_tabs_and_marks_its_own(client, engine, tmp_path):
    with Session(engine) as s:
        opening_id = _assessed(s, tmp_path).opening_id
        s.commit()
    pages = {f"/hr/openings/{opening_id}": 0, f"/hr/openings/{opening_id}/interviews": 1,
             f"/hr/letters?opening={opening_id}&with_sent=1": 2, f"/hr/openings/{opening_id}/settings": 3}
    for address, here in pages.items():
        page = client.get(address).text
        tabs = _tabs(page)
        assert [h for h, _ in tabs] == list(pages) and [c for _, c in tabs].index(True) == here, address
        assert "Print or download" in page and f"/hr/openings/{opening_id}/merit" in page and f"/hr/openings/{opening_id}/record" in page
    settings_page = client.get(f"/hr/openings/{opening_id}/settings").text
    for part in ("Details", "Link for applicants", "Add resumes you already hold", "Close or cancel"):
        assert part in settings_page
    assert "Close this opening" in settings_page
    closed = client.post(f"/hr/openings/{opening_id}/close")
    assert closed.url.path == f"/hr/openings/{opening_id}/settings" and "Opening closed." in closed.text  # back to Settings


def test_the_settings_of_another_schools_opening_are_not_found_and_a_viewer_changes_nothing(web, engine, tmp_path):
    with Session(engine) as s:
        a = _assessed(s, tmp_path)
        outsider = _account(s, "Omar Outside", "SCHOOL_HR", [("SCH-008", None, "APPROVE")])
        viewer = _account(s, "Vani Viewer", "SCHOOL_HR", [(a.school_id, None, "VIEW")])
        opening_id = a.opening_id
    _sign_in(web, outsider)
    assert web.get(f"/hr/openings/{opening_id}/settings").status_code == 404
    _sign_in(web, viewer)
    page = web.get(f"/hr/openings/{opening_id}/settings").text
    assert "may view this opening but not change it" in page and "Close or cancel" not in page and "/upload" not in page


def test_each_short_listed_candidate_shows_the_next_step_in_words(session, tmp_path):
    from backend.web import _interview_rows

    opening, (a, b), _ = _interviewed(session, tmp_path)  # interviewed and marked
    steps = {r["a"].application_id: r["next"] for r in _interview_rows(session, opening)}
    assert steps[a.application_id] == ("Record the result", "purple")
    interviews.record_result(session, a, states.SELECTED, "", "user:hr")
    assert dict((r["a"].application_id, r["next"]) for r in _interview_rows(session, opening))[a.application_id][0] == "Letter to approve"
    emails.active_draft(session, a.application_id, emails.RESULT).status = "SENT"
    assert {r["a"].application_id: r["next"] for r in _interview_rows(session, opening)}[a.application_id][0] == "Make the offer"
    soon = date.today()
    offers.make(session, a, joining=soon + timedelta(days=20), answer_by=soon + timedelta(days=7), report_to="the Dean",
                pay_level="Level 10", notes="", actor="user:hr")
    letter = emails.active_draft(session, a.application_id, emails.OFFER)
    letter.status, letter.sent_at = "SENT", datetime.now(timezone.utc)
    assert {r["a"].application_id: r["next"] for r in _interview_rows(session, opening)}[a.application_id][0] == "Waiting for the answer"
    c = _assessed(session, tmp_path, _other_person())
    c.opening_id = opening.opening_id
    from backend import gate2

    gate2.approve(session, c)
    emails.active_draft(session, c.application_id).status = "SENT"
    assert {r["a"].application_id: r["next"] for r in _interview_rows(session, opening)}[c.application_id] == ("Arrange the interview", "purple")


def test_the_interviews_page_lists_candidates_as_rows_that_open(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        opening, (a, b), _ = _interviewed(s, tmp_path)
        opening_id, app_id = opening.opening_id, a.application_id
    page = client.get(f"/hr/openings/{opening_id}/interviews").text
    assert page.count('<details class="cand"') == 2 and f'id="app-{app_id}"' in page and "Record the result" in page
    # Redesigned with the user (2026-12-04): three parts, candidates grouped by who acts, a row open on its next step.
    for part in ("candidates", "merit", "settings"):
        assert f'role="tab" id="tab-{part}"' in page and f'<section id="{part}" role="tabpanel"' in page
    assert '<section class="panel" id="panel">' in page and '<section class="panel" id="panel-view">' in page
    assert "Needs you (2)" in page and "<h3>Record the result</h3>" in page
