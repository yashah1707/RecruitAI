"""Gap review 2026-11-25: the Schools page, departments under their school, optional opening details, cancelling.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import intake, schools
from backend.models import Department, JobOpening, School
from backend.seed import seed_reference_data
from tests.test_backend_access import PASSWORD, _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session  # noqa: F401
from tests.test_backend_intake import _department, _opening, _storage  # noqa: F401

COMPUTING = "SCH-008"


# --- schools ---------------------------------------------------------------------


def test_a_school_is_added_with_the_next_code_and_checked(session):
    school = schools.add_school(session, name="  MIT School of  Nursing ", faculty="Health Sciences", regulator_id="UGC")
    assert school.school_id == "SCH-022" and school.name == "MIT School of Nursing" and school.is_open
    for kw, words in (({"name": ""}, "name"), ({"faculty": ""}, "faculty"), ({"regulator_id": "NOPE"}, "regulator"),
                      ({"name": "mit school of nursing"}, "already a school"),
                      ({"overlay_regulator_id": "UGC"}, "second regulator")):
        fields = {"name": "Another School", "faculty": "F", "regulator_id": "UGC", **kw}
        with pytest.raises(schools.SchoolError, match=words):
            schools.add_school(session, **fields)


def test_closing_a_school_closes_its_open_openings_hides_it_and_keeps_its_records(session):
    open_one = _opening(session)
    already_closed = _opening(session)
    intake.close_opening(session, already_closed)
    elsewhere = _opening(session, school_id="SCH-013", discipline_group="GENERAL")
    school = session.get(School, COMPUTING)

    assert schools.close_school(session, school) == 1
    assert (open_one.status, already_closed.status, elsewhere.status) == ("CLOSED", "CLOSED", "OPEN")
    assert school not in schools.open_schools(session)
    assert session.get(JobOpening, open_one.opening_id).school_id == COMPUTING  # the record stays
    with pytest.raises(intake.IntakeError) as exc:
        _opening(session)
    assert "school_id" in exc.value.errors
    with pytest.raises(intake.IntakeError, match="is closed"):
        intake.reopen_opening(session, open_one)
    with pytest.raises(schools.SchoolError, match="closed"):
        schools.add_department(session, school, "New One")

    schools.reopen_school(session, school)
    assert school.is_open and open_one.status == "CLOSED"  # its openings stay closed until HR reopens them
    intake.reopen_opening(session, open_one)
    assert open_one.status == "OPEN"


def test_running_the_seed_again_does_not_undo_the_administrators_changes(session):
    school = session.get(School, COMPUTING)
    schools.update_school(session, school, name="MIT School of Computing and Data", faculty="Computing", regulator_id="UGC")
    schools.close_school(session, school)
    session.commit()
    seed_reference_data(session)
    session.commit()
    assert (school.name, school.faculty, school.overlay_regulator_id) == ("MIT School of Computing and Data", "Computing", None)
    assert school.closed_at is not None


# --- departments -------------------------------------------------------------------


def test_departments_are_added_renamed_and_closed_under_their_school(session):
    school = session.get(School, COMPUTING)
    data = schools.add_department(session, school, " Data   Science ")
    assert data.name == "Data Science" and school.has_departments is True
    with pytest.raises(schools.SchoolError, match="already has"):
        schools.add_department(session, school, "data science")
    schools.add_department(session, session.get(School, "SCH-013"), "Data Science")  # another school may use the name

    cyber = schools.add_department(session, school, "Cyber Securty")
    schools.rename_department(session, cyber, "Cyber Security")
    with pytest.raises(schools.SchoolError, match="already has"):
        schools.rename_department(session, cyber, "Data Science")

    opening = _opening(session, department_id=cyber.department_id)
    assert schools.close_department(session, cyber) == 1 and opening.status == "CLOSED"
    assert cyber not in school.open_departments and data in school.open_departments
    with pytest.raises(intake.IntakeError, match="department Cyber Security is closed"):
        intake.reopen_opening(session, opening)
    # An opening may keep the department it has after it closes, but not move to another closed one.
    intake.update_opening(session, opening, discipline_group=opening.discipline_group, department_id=cyber.department_id)
    other = _opening(session)
    with pytest.raises(intake.IntakeError):
        intake.update_opening(session, other, discipline_group=other.discipline_group, department_id=cyber.department_id)
    schools.reopen_department(session, cyber)
    assert cyber in school.open_departments


# --- optional details --------------------------------------------------------------


def test_every_opening_detail_is_optional():
    values, errors = intake.opening_details()
    assert errors == {} and all(v is None for v in values.values())


@pytest.mark.parametrize("posts, reserved, problem", [
    ("0", {}, "posts"), ("two", {}, "posts"), ("1000", {}, "posts"), ("-1", {}, "posts"),
    ("", {"SC": "1"}, "reserved"), ("2", {"SC": "1", "ST": "1", "EWS": "1"}, "reserved"),
    ("2", {"PwD": "3"}, "reserved"), ("2", {"SC": "x"}, "reserved"),
])
def test_bad_numbers_of_posts_are_refused(posts, reserved, problem):
    _, errors = intake.opening_details(posts=posts, reserved=reserved)
    assert problem in errors


def test_details_are_kept_and_described(session):
    values, errors = intake.opening_details(description="Teach and research.\nLead a lab.", specialisation="Machine Learning",
                                            pay_level="Academic Level 10", requirements="M.Tech in CSE", posts="3",
                                            reserved={"SC": "1", "OBC-NCL": "1", "PwD": "1", "ST": "0"})
    assert errors == {}
    o = _opening(session, details=values)
    assert (o.posts, o.reserved_posts, o.pay_level) == (3, {"SC": 1, "OBC-NCL": 1, "PwD": 1}, "Academic Level 10")
    assert intake.reserved_in_words(o) == "1 SC, 1 OBC-NCL, 1 PwD reserved; 1 unreserved; PwD posts are counted within the others"


# --- cancelling ---------------------------------------------------------------------


def test_a_cancelled_opening_needs_a_reason_takes_nothing_and_cannot_be_reopened(session):
    o = _opening(session)
    with pytest.raises(intake.IntakeError) as exc:
        intake.cancel_opening(session, o, "   ")
    assert "cancel_reason" in exc.value.errors and o.status == "OPEN"
    intake.cancel_opening(session, o, "Post withdrawn by the board")
    assert o.status == "CANCELLED" and o.cancel_reason == "Post withdrawn by the board" and not intake.is_accepting(o)
    intake.close_opening(session, o)
    assert o.status == "CANCELLED"  # closing does not turn it back into "closed"
    with pytest.raises(intake.IntakeError, match="cancelled"):
        intake.reopen_opening(session, o)


# --- the pages ------------------------------------------------------------------------


def test_only_a_university_administrator_reaches_the_schools_page(web, engine):
    with Session(engine) as s:
        admin = _account(s, "Asha Admin", "UNIVERSITY_ADMIN")
        hr_admin = _account(s, "Hari Hr", "HR_ADMIN")
    _sign_in(web, hr_admin)
    assert web.get("/admin/schools").status_code == 403
    assert web.post("/admin/schools", data={"name": "X", "faculty": "Y", "regulator_id": "UGC"}).status_code == 403
    _sign_in(web, admin)
    page = web.get("/admin/schools").text
    assert "MIT School of Computing" in page and "Add a school" in page


def test_the_schools_page_adds_closes_and_refuses_in_words(client, engine):
    r = client.post("/admin/schools", data={"name": "MIT School of Nursing", "faculty": "Health", "regulator_id": "UGC"},
                    follow_redirects=False)
    assert r.status_code == 303 and "SCH-022" in r.headers["location"]
    refused = client.post("/admin/schools", data={"name": "MIT School of Nursing", "faculty": "Health", "regulator_id": "UGC"})
    assert "Not added. There is already a school called MIT School of Nursing." in refused.text
    assert 'value="MIT School of Nursing"' in refused.text  # what was typed comes back

    client.post("/admin/schools/SCH-022/departments", data={"name": "Community Health"})
    with Session(engine) as s:
        dept = s.scalar(select(Department).where(Department.school_id == "SCH-022"))
        assert dept.name == "Community Health"
    closed = client.post("/admin/schools/SCH-022/close").text
    assert "School closed." in closed and "Closed " in closed
    assert "MIT School of Nursing" not in client.get("/hr/openings/new").text  # not offered for a new opening
    with Session(engine) as s:
        _account(s, "Sara School", "SCHOOL_HR")  # the grant form is offered for an account tied to schools
    assert "MIT School of Nursing (closed)" in client.get("/admin/users").text  # still grantable, to read old records
    bad = client.post("/admin/departments/{}/rename".format(dept.department_id), data={"name": ""}).text
    assert "Not done. Enter the department&#39;s new name." in bad or "Not done. Enter the department's new name." in bad


def test_hr_picks_a_department_from_the_list_and_the_applicant_reads_the_details(client, engine):
    with Session(engine) as s:
        dept = _department(s, COMPUTING, "Data Science")
        s.commit()
    form = client.get("/hr/openings/new").text
    assert f'value="{dept}" data-school="{COMPUTING}"' in form and 'name="department_name"' not in form

    data = {"school_id": COMPUTING, "designation": "ASSISTANT_PROFESSOR", "discipline_group": "ENGINEERING_TECHNOLOGY",
            "department_id": str(dept), "title": "Data Science", "closing_date": "2030-12-31", "posts": "2",
            "reserved_sc": "1", "specialisation": "Machine Learning", "pay_level": "Academic Level 10",
            "description": "Teach & research.", "requirements": "M.Tech in CSE"}
    refused = client.post("/hr/openings", data={**data, "reserved_st": "2"})
    assert "More posts are reserved" in refused.text and 'value="Machine Learning"' in refused.text
    r = client.post("/hr/openings", data=data, follow_redirects=False)
    assert r.status_code == 303
    opening_id = int(r.headers["location"].split("/hr/openings/")[1].split("?")[0].split("/")[0])

    apply = client.get(f"/apply/{opening_id}").text
    for needle in ("Machine Learning", "Academic Level 10", "Teach &amp; research.", "M.Tech in CSE", "1 SC reserved; 1 unreserved",
                   "Data Science"):
        assert needle in apply, needle
    assert "2 posts" in client.get("/apply").text

    edit = client.get(f"/hr/openings/{opening_id}/edit").text
    assert f'<option value="{dept}" selected>' in edit and 'value="Academic Level 10"' in edit


def test_cancelling_from_the_page_needs_a_reason_and_tells_applicants(client, engine):
    with Session(engine) as s:
        opening_id = _opening(s).opening_id
    assert "Cancel this opening" in client.get(f"/hr/openings/{opening_id}/settings").text
    assert "Not cancelled. Say why the opening is cancelled." in client.post(f"/hr/openings/{opening_id}/cancel", data={}).text
    page = client.post(f"/hr/openings/{opening_id}/cancel", data={"cancel_reason": "Made by mistake"}).text
    assert "Opening cancelled." in page and "This opening was cancelled" in page and "Made by mistake" in page
    assert "Reopen this opening" not in page
    assert "Not reopened. A cancelled opening cannot be reopened." in client.post(f"/hr/openings/{opening_id}/reopen").text
    assert "This opening was withdrawn" in client.get(f"/apply/{opening_id}").text
    assert "Cancelled" in client.get("/hr/openings").text


def test_a_department_account_cannot_move_an_opening_out_of_its_department(web, engine):
    with Session(engine) as s:
        cs, it = _department(s, COMPUTING, "CS"), _department(s, COMPUTING, "IT")
        opening_id = _opening(s, department_id=cs).opening_id
        hr = _account(s, "Dev Department", "DEPARTMENT_HR", [(COMPUTING, cs, "VIEW_EDIT")])
    _sign_in(web, hr)
    form = web.get(f"/hr/openings/{opening_id}/edit").text
    assert f'<option value="{cs}" selected>' in form and f'value="{it}"' not in form and "Whole school" not in form
    base = {"discipline_group": "ENGINEERING_TECHNOLOGY", "title": "", "closing_date": "", "eligibility_date": ""}
    for target in (str(it), ""):
        refused = web.post(f"/hr/openings/{opening_id}/edit", data={**base, "department_id": target}).text
        assert "may not put this opening under that department" in refused
    with Session(engine) as s:
        assert s.get(JobOpening, opening_id).department_id == cs
    assert web.post(f"/hr/openings/{opening_id}/edit", data={**base, "department_id": str(cs)},
                    follow_redirects=False).status_code == 303


def test_closing_a_cancelled_opening_says_so(client, engine):
    with Session(engine) as s:
        o = _opening(s)
        intake.cancel_opening(s, o, "Made by mistake")
        s.commit()
        opening_id = o.opening_id
    assert "Not closed. This opening is already cancelled." in client.post(f"/hr/openings/{opening_id}/close").text
