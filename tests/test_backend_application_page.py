"""Clean-up step 5: an application's page says where it stands with one main button, in tabs (documents are no longer
taken, 2026-11-27).

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from backend import form_details, gate2
from tests.test_backend_access import _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _other_person, session  # noqa: F401
from tests.test_backend_intake import FORM_DETAILS, _storage  # noqa: F401


def _tabs(page: str) -> list[str]:
    return [re.sub(r"\s+", " ", t).strip() for t in re.findall(r'role="tab"[^>]*>([^<]+)</button>', page)]


def _next(page: str) -> str:
    block = page.split('<div class="next')[1].split("</div>")[0]
    return re.sub(r"<[^>]+>", " ", block)


def _world(engine, tmp_path, decide=True):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _assessed(s, tmp_path, _other_person())
        a.form_details, errors = form_details.parse(FORM_DETAILS)
        if decide:
            gate2.approve(s, a)
        s.commit()
        return a.application_id, a.opening_id, a.school_id


def test_the_page_says_where_it_stands_with_one_main_button(client, engine, tmp_path):
    app_id, opening_id, _ = _world(engine, tmp_path, decide=False)
    page = client.get(f"/hr/applications/{app_id}").text
    assert "Waiting for your decision" in _next(page) and 'href="#decision">Decide</a>' in page
    assert page.count('href="#decision"') == 1  # one main button, not one in the head as well
    page = client.post(f"/hr/applications/{app_id}/approve").text
    assert "A letter to the candidate waiting" in _next(page) and "Read and approve the letter" in page


def test_the_tabs_and_the_letters_in_their_own(client, engine, tmp_path):
    app_id, _, _ = _world(engine, tmp_path)
    page = client.get(f"/hr/applications/{app_id}").text
    tabs = _tabs(page)
    assert tabs[0] == "Summary" and tabs[1].startswith("Form answers") and "Letters (1)" in tabs and tabs[-1] == "History"
    letters = page.split('id="letters" role="tabpanel"')[1].split('id="log" role="tabpanel"')[0]
    assert "Letters to the candidate" in letters  # the letters are in their own part, reached by #email as before
    assert "What the candidate stated on the form" in page.split('id="papers"')[1]
    assert "Documents uploaded" not in page and "/documents/" not in page and "Photograph" not in page
