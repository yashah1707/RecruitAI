"""The user's decision (2026-11-27): a candidate sends only the resume. The form, the candidate's own page and the
letter asking for details take no photograph, certificate or other document, and no page or address serves one.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend import applicant, emails, states
from backend.models import Application, ApplicationDocument
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _other_person, session  # noqa: F401
from tests.test_backend_foundation import _docx
from tests.test_backend_intake import DOCX, FORM_DETAILS, _create_opening_via_page, _data, _storage  # noqa: F401


def test_the_form_asks_for_the_resume_and_no_document(client, engine, tmp_path):
    opening_id = _create_opening_via_page(client)
    form = client.get(f"/apply/{opening_id}").text
    assert 'name="resume"' in form
    for gone in ('name="doc_', "Photograph", "certificate as a PDF", "Upload your"):
        assert gone not in form, gone
    # Every claim that once called for a certificate: a Ph.D., NET, a reserved category, posts held.
    claims = {**FORM_DETAILS, "phd_status": "AWARDED", "phd_subject": "Physics", "phd_institution": "Synthetic University",
              "phd_year": "2019"}  # NET is cleared in FORM_DETAILS
    r = client.post(f"/apply/{opening_id}", data={**_data(category="SC"), **claims},
                    files={"resume": ("cv.docx", _docx(), DOCX)})  # the resume, and nothing else
    import re; assert "Application received" in r.text, re.findall(r'class="error"[^>]*>([^<]+)', r.text)
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(Application)) == 1
        assert s.scalar(select(func.count()).select_from(ApplicationDocument)) == 0


def test_the_candidate_is_asked_for_details_only(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _assessed(s, tmp_path, _other_person())
        s.commit()
        app_id = a.application_id
        code = applicant.token(s, a)
        s.commit()  # the link's code is kept
    client.post(f"/hr/applications/{app_id}/ask-details")
    with Session(engine) as s:
        letter = emails.active_draft(s, app_id, emails.REQUEST)
        assert "photograph" not in letter.body.lower() and "certificate" not in letter.body.lower()
        assert letter.subject.endswith("your details")
    mine = client.get(f"/my/{code}").text
    assert "Please give your details" in mine and 'type="file"' not in mine
    done = client.post(f"/my/{code}/details", data=FORM_DETAILS)
    assert "Your details have been added" in done.text
    with Session(engine) as s:
        assert s.get(Application, app_id).form_details is not None


def test_no_address_serves_or_checks_a_document(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _assessed(s, tmp_path, _other_person())
        s.commit()
        app_id = a.application_id
    for method, path in (("GET", f"/hr/applications/{app_id}/documents/1"), ("POST", f"/hr/applications/{app_id}/documents/1/check"),
                         ("POST", f"/hr/applications/{app_id}/documents/check-all"), ("GET", f"/interview/applications/{app_id}/documents/1")):
        assert client.request(method, path, follow_redirects=False).status_code in (404, 405), path
    assert states.WITHDRAWN  # the module still loads with documents gone
