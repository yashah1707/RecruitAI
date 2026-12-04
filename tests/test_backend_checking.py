"""Gap review 2026-11-26, step 3 of the fuller application form: what the form states is compared with what is read
from the resume, and the lists warn where something differs. (Documents are no longer taken: 2026-11-27.)

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from backend import crosscheck, form_details, gate2
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _other_person, session  # noqa: F401
from tests.test_backend_intake import FORM_DETAILS, _storage  # noqa: F401


def _stated(**changes) -> dict:
    record, errors = form_details.parse({**FORM_DETAILS, **changes})
    assert errors == {}
    return record


def test_the_form_agreeing_with_the_resume_raises_nothing(session, tmp_path):
    a = _assessed(session, tmp_path, _other_person())  # the reading: M.Sc. 68.4%, NET, no Ph.D.
    read = a.extracted
    a.form_details = _stated(pg_year=str(read.masters_award_date.year) if read.masters_award_date else "2013")
    assert crosscheck.differences(a) == []
    a.form_details = None
    assert crosscheck.differences(a) == []  # nothing stated: nothing to compare


def test_each_disagreement_is_said_in_words(session, tmp_path):
    a = _assessed(session, tmp_path, _other_person())
    read = a.extracted
    read.masters_award_date, read.teaching_years = date(2013, 5, 1), 2
    a.form_details = _stated(phd_status="AWARDED", phd_subject="Physics", phd_institution="U", phd_year="2019",
                             net_cleared="no", pg_marks="75", pg_year="2014",
                             exp1_institution="C", exp1_post="Assistant Professor", exp1_from="2015-01", exp1_to="2021-12")
    said = crosscheck.differences(a)
    assert "Ph.D.: the form says awarded; the resume reading says no doctoral study." in said
    assert "NET/SET/SLET: the form says not cleared; the resume reading says NET." in said
    assert "Master's marks: the form says 75%; the resume reading says 68.4%." in said
    assert "Master's year: the form says 2014; the resume reading says 2013." in said
    assert any(s.startswith("Experience: the posts listed on the form come to 7.0 years") for s in said)
    a.form_details = _stated(pg_marks="68.9")  # within a point: a rounding, not a difference
    assert not any(s.startswith("Master's marks") for s in crosscheck.differences(a))


def test_the_pages_show_the_differences(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _assessed(s, tmp_path, _other_person())
        a.form_details = _stated(pg_marks="80", pg_year="2015")  # the made-up resume: M.Sc. 2015
        gate2.approve(s, a)
        s.commit()
        app_id, opening_id = a.application_id, a.opening_id
    record = client.get(f"/hr/applications/{app_id}").text
    assert "The form and the resume differ (1)" in record and "the form says 80%" in record and "Form answers (1 to look at)" in record
    listing = client.get(f"/hr/openings/{opening_id}").text
    assert "1 difference from the form" in listing and "document problem" not in listing
