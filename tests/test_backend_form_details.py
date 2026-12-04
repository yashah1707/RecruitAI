"""Gap review 2026-11-26, step 1 of the fuller application form: education, Ph.D., NET/SET and posts held, the email and
phone typed twice, and what HR sees of it.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import form_details, intake
from backend.models import Application
from tests.test_backend_foundation import _docx, client, engine, session  # noqa: F401
from tests.test_backend_intake import DOCX, FORM_DETAILS, PDF, _create_opening_via_page, _data, _files, _storage  # noqa: F401


def test_a_complete_statement_is_read_into_a_tidy_record():
    raw = {**FORM_DETAILS, "phd_status": "AWARDED", "phd_subject": " Physics ", "phd_institution": "Synthetic  University",
           "phd_year": "2019", "pg_marks_kind": "CGPA", "pg_marks": "8.2", "pg_scale": "10",
           "exp1_institution": "Synthetic College", "exp1_post": "Assistant Professor", "exp1_from": "2019-07", "exp1_current": "yes",
           "exp2_institution": "Another College", "exp2_post": "Lecturer", "exp2_from": "2016-06", "exp2_to": "2019-06"}
    record, errors = form_details.parse(raw)
    assert errors == {}
    assert record["education"]["phd"] == {"degree": "Ph.D.", "subject": "Physics", "institution": "Synthetic University", "year": 2019}
    assert record["education"]["pg"]["marks"] == 8.2 and record["education"]["pg"]["scale"] == 10
    assert record["net"] == {"cleared": True, "exam": "NET", "subject": "Physical Sciences", "year": 2016}
    assert [p["current"] for p in record["experience"]] == [True, False]
    months = form_details.experience_months(record, today=date(2020, 6, 15))
    assert months == 49  # June 2016 to June 2020, the overlap counted once


@pytest.mark.parametrize("change, field", [
    ({"ug_degree": ""}, "ug_degree"), ({"pg_institution": ""}, "pg_institution"), ({"ug_year": "15"}, "ug_year"),
    ({"pg_year": "2999"}, "pg_year"), ({"pg_marks": "120"}, "pg_marks"), ({"ug_marks_kind": ""}, "ug_marks_kind"),
    ({"pg_marks_kind": "CGPA", "pg_marks": "8.2", "pg_scale": ""}, "pg_scale"),
    ({"pg_marks_kind": "CGPA", "pg_marks": "11", "pg_scale": "10"}, "pg_marks"),
    ({"phd_status": ""}, "phd_status"), ({"phd_status": "AWARDED"}, "phd_subject"),
    ({"net_cleared": ""}, "net_cleared"), ({"net_exam": ""}, "net_exam"), ({"net_year": ""}, "net_year"),
    ({"exp1_institution": "X", "exp1_post": "Lecturer"}, "exp1_from"),
    ({"exp1_institution": "X", "exp1_post": "Lecturer", "exp1_from": "2020-01"}, "exp1_to"),
    ({"exp1_institution": "X", "exp1_post": "Lecturer", "exp1_from": "2020-01", "exp1_to": "2019-01"}, "exp1_to"),
    ({"exp2_post": "Lecturer"}, "exp2_institution"),
])
def test_every_missing_or_wrong_answer_is_named(change, field):
    _, errors = form_details.parse({**FORM_DETAILS, **change})
    assert field in errors


def test_nothing_about_a_phd_or_net_is_asked_of_one_who_has_none():
    record, errors = form_details.parse({**FORM_DETAILS, "phd_status": "NONE", "net_cleared": "no"})
    assert errors == {} and "phd" not in record["education"] and record["net"] == {"cleared": False}
    assert record["experience"] == []


def test_the_email_and_phone_are_asked_once():
    # The user's decision (2026-11-29): "Check my details" shows both before sending, so neither is typed twice.
    base = dict(full_name="Sample Exampleton", email="A@example.org ", phone="+91 98765 00000", state="Maharashtra",
                category="General", differently_abled="no", study_leave_taken="no", declaration=True, privacy=True,
                details_raw=dict(FORM_DETAILS))
    form = intake.ApplicantForm(**base)
    assert form.validate() == {} and form.email == "a@example.org"
    google = dict(base, details_raw=None)  # a Google Form asks none of the fuller statements
    assert intake.ApplicantForm(**google).validate() == {}


def test_the_form_keeps_what_was_typed_and_hr_sees_the_statements(client, engine):
    opening_id = _create_opening_via_page(client)
    form = client.get(f"/apply/{opening_id}").text
    for needle in ('name="ug_degree"', 'name="phd_status"', 'name="net_cleared"', 'value="PURSUING"', "Subject or branch",
                   'name="exp6_institution"', "Check my details and submit", "cannot be changed", 'data-review="email"'):
        assert needle in form, needle
    assert 'name="email_confirm"' not in form and 'name="phone_confirm"' not in form
    refused = client.post(f"/apply/{opening_id}", data=_data(pg_marks="150"), files=_files(("cv.docx", _docx(), DOCX))).text
    assert "Enter the percentage, from 0 to 100" in refused
    assert 'value="Synthetic University"' in refused  # what was typed comes back
    done = client.post(f"/apply/{opening_id}", data=_data(exp1_institution="Synthetic College", exp1_post="Lecturer",
                                                          exp1_from="2017-07", exp1_current="yes"),
                       files=_files(("cv.docx", _docx(), DOCX), doc_experience=("letter.pdf", PDF, "application/pdf")))
    assert done.status_code == 200 and "Application received" in done.text
    with Session(engine) as s:
        a = s.scalars(select(Application).order_by(Application.application_id.desc())).first()
        assert a.form_details["education"]["pg"]["institution"] == "Synthetic University"
        assert a.form_details["experience"][0]["post"] == "Lecturer"
        app_id = a.application_id
    record = client.get(f"/hr/applications/{app_id}").text
    assert "What the candidate stated on the form" in record and "Synthetic University" in record and "Still held" in record
