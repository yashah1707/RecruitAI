"""Fixes from part A of the user's testing (2026-11-27): an account uses only the access its kind can use, new passwords
follow the usual rules (shown only where a password is set), an account is made in one step with what it may see, a
level is changed in place, and a new account is sent a welcome email with a link to choose its own password.

Made-up data only; no mail leaves the tests.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import access, emails, settings
from backend.models import User
from tests.test_backend_access import COMPUTING, PASSWORD, SCIENCE, _account, _sign_in, session, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_intake import _department


# --- 1. the access an account's kind can use -------------------------------------------------------------------


def test_a_department_hr_account_sees_only_its_departments_even_with_a_whole_school_grant_left_over(session):
    cs = _department(session, COMPUTING, "Computer Science")
    it = _department(session, COMPUTING, "Information Technology")
    user = _account(session, "Dina Dept", "SCHOOL_HR", [(COMPUTING, None, "APPROVE")])
    access.grant(session, user, COMPUTING, cs, "VIEW_EDIT")
    # As it was in the user's test (A11): the whole-school grant stayed on record when the kind changed.
    user.user_type = "DEPARTMENT_HR"
    session.flush()
    me = access.principal_of(user)
    assert me.may("VIEW_EDIT", COMPUTING, cs) and not me.may("VIEW", COMPUTING, it) and not me.may("VIEW", COMPUTING, None)
    assert not me.may("APPROVE", COMPUTING, cs)


def test_changing_the_kind_removes_the_access_the_new_kind_cannot_use(session):
    cs = _department(session, COMPUTING, "Computer Science")
    user = _account(session, "Kiran Kind", "SCHOOL_HR", [(COMPUTING, None, "APPROVE"), (COMPUTING, cs, "VIEW_EDIT")])
    assert access.set_user_type(session, user, "DEPARTMENT_HR") == 1
    assert [(g.school_id, g.department_id) for g in user.grants] == [(COMPUTING, cs)]
    assert access.set_user_type(session, user, "INTERVIEWER") == 1 and user.grants == []
    assert access.set_user_type(session, user, "SCHOOL_HR") == 0


def test_an_administrator_or_an_interviewer_is_granted_no_school(session):
    for kind in ("UNIVERSITY_ADMIN", "HR_ADMIN", "INTERVIEWER"):
        user = _account(session, f"No Grant {kind.title().replace('_', '')}", kind)
        with pytest.raises(access.AccessError, match="not granted schools"):
            access.grant(session, user, COMPUTING, None, "VIEW")
    with pytest.raises(access.AccessError, match="department, not a whole school"):
        access.grant(session, _account(session, "Dev Dept", "DEPARTMENT_HR"), COMPUTING, None, "VIEW")


def test_the_kind_change_says_how_many_grants_went(client, engine):
    with Session(engine) as s:
        user = _account(s, "Kim Kind", "SCHOOL_HR", [(COMPUTING, None, "APPROVE")])
    r = client.post(f"/admin/users/{user.user_id}/update", data={"do": "type", "user_type": "DEPARTMENT_HR"})
    assert "Kind of account changed. 1 grant(s) it can no longer use were removed." in r.text


# --- 2. stronger passwords, checked only when one is set --------------------------------------------------------


@pytest.mark.parametrize("password, said", [
    ("Short#1a", "at least 10 characters"),
    ("alllowercase#1x", "capital letter"),
    ("NoNumbersHere#", "capital letter"),
    ("NoSymbol12345x", "capital letter"),
    ("Password@123", "common password"),
    ("Welcome#2026", "common password"),
    ("Qwerty!98765", "common password"),
    ("Xy#abcdeK9q", "run such as"),
    ("Zq#54321kMp", "run such as"),
    ("Bb#aaaa9Kzt", "four times in a row"),
    ("Priya-Rao-77!", "your name or your email"),
    ("Bright#priya9X", "your name or your email"),
    ("RecruitAI#2026x", "MIT, ADT or RecruitAI"),
    ("Mit#Pune2026x", "MIT, ADT or RecruitAI"),
    ("Kz9#ADT-hrPq", "MIT, ADT or RecruitAI"),
])
def test_a_new_password_is_refused_with_the_rule_it_breaks(password, said):
    assert said in access.password_problem(password, "priya.rao@example.org", "Priya Rao")


@pytest.mark.parametrize("password", ["Tea-Garden-42!", "Submit#Form9xq", "Blue_Monsoon-1987", PASSWORD])
def test_a_strong_password_is_taken(password):
    # "Submit" holds the letters m-i-t inside a word: only MIT standing on its own is refused.
    assert access.password_problem(password, "priya.rao@example.org", "Priya Rao") is None


def test_made_passwords_meet_every_rule_and_an_old_weak_password_still_signs_in(session):
    assert all(access.password_problem(access.make_password()) is None for _ in range(200))
    user = _account(session, "Old Habit", "SCHOOL_HR")
    user.password_hash = access.hash_password("oldpassword1")  # set before the rules: still works
    session.commit()
    assert access.sign_in(session, user.email, "oldpassword1")


def test_the_rules_are_shown_where_a_password_is_set_and_not_at_sign_in(web, engine):
    with Session(engine) as s:
        user = _account(s, "Rina Rules", "SCHOOL_HR", [(COMPUTING, None, "VIEW")])
    assert 'class="rules"' not in web.get("/login").text
    _sign_in(web, user)
    page = web.get("/account/password").text
    assert 'class="rules"' in page and "A capital letter" in page and 'data-rules="#rules-new"' in page
    refused = web.post("/account/password", data={"current": PASSWORD, "new": "weakpassword", "again": "weakpassword"})
    assert "Use at least one capital letter, one small letter, one number and one symbol." in refused.text


# --- 3. an account in one step ----------------------------------------------------------------------------------


def _mail(monkeypatch):
    sent = []

    class Server:
        def send(self, to_address, subject, body):
            sent.append((to_address, subject, body))

    monkeypatch.setattr(emails, "SmtpTransport", Server)
    for name, value in (("SMTP_HOST", "mail.example.org"), ("SMTP_FROM", "hr@example.org"), ("EMAIL_REDIRECT_TO", "catch-all@example.org")):
        monkeypatch.setattr(settings, name, value)
    return sent


def test_a_school_hr_account_is_made_with_its_schools_and_a_temporary_password_in_one_step(client, engine):
    with Session(engine) as s:
        cs = _department(s, COMPUTING, "Computer Science")
        s.commit()
    r = client.post("/admin/users", data={
        "name": "Sana School", "email": "sana.school@example.org", "user_type": "SCHOOL_HR", "password_mode": "temp",
        "password": "Tea-Garden-42!", "school_id": [COMPUTING, SCIENCE, ""], "department_id": [str(cs), "", ""],
        "level": ["APPROVE", "VIEW", "VIEW"]})
    page = r.text
    assert "Account created: Sana School" in page and "Give them the temporary password yourself" in page
    assert "Computer Science (View, edit and approve)" in page or "Computer Science (" in page
    with Session(engine) as s:
        made = s.scalar(select(User).where(User.email == "sana.school@example.org"))
        assert made.must_change_password and sorted((g.school_id, g.department_id, g.access_level) for g in made.grants) == sorted(
            [(COMPUTING, cs, "APPROVE"), (SCIENCE, None, "VIEW")])
    assert "Account created" not in client.get("/admin/users").text  # said once


@pytest.mark.parametrize("kind, rows, said", [
    ("SCHOOL_HR", {}, "Choose the school this account works for."),
    ("DEPARTMENT_HR", {}, "Choose the school this account works for and its department."),
    ("DEPARTMENT_HR", {"school_id": [COMPUTING], "department_id": [""], "level": ["VIEW"]}, "A department HR account is granted a department"),
])
def test_an_hr_account_is_not_made_without_what_it_may_see(client, engine, kind, rows, said):
    r = client.post("/admin/users", data={"name": "No Scope", "email": "no.scope@example.org", "user_type": kind,
                                          "password_mode": "temp", "password": "Tea-Garden-42!", **rows})
    assert "Not created. " + said in r.text and 'value="no.scope@example.org"' in r.text
    with Session(engine) as s:
        assert s.scalar(select(User).where(User.email == "no.scope@example.org")) is None


def test_an_interviewer_is_made_without_schools_even_if_rows_were_sent(client, engine):
    client.post("/admin/users", data={"name": "Ira Panel", "email": "ira.panel@example.org", "user_type": "INTERVIEWER",
                                      "password_mode": "temp", "password": "Tea-Garden-42!",
                                      "school_id": [COMPUTING], "department_id": [""], "level": ["VIEW"]})
    with Session(engine) as s:
        assert s.scalar(select(User).where(User.email == "ira.panel@example.org")).grants == []


def test_a_link_is_refused_when_mail_is_not_set_up(client, engine):
    r = client.post("/admin/users", data={"name": "Lina Link", "email": "lina.link@example.org", "user_type": "HR_ADMIN",
                                          "password_mode": "link"})
    assert "Not created. Email is not set up on this system" in r.text


def test_a_new_account_is_sent_a_welcome_link_to_its_own_address_that_lasts_three_days(client, engine, monkeypatch):
    sent = _mail(monkeypatch)
    monkeypatch.setattr(settings, "EMAIL_REDIRECT_TO", "")  # not test mode: to the account's own address
    page = client.post("/admin/users", data={"name": "Wes Welcome", "email": "wes.welcome@example.org", "user_type": "HR_ADMIN",
                                             "password_mode": "link"}).text
    assert "Account created: Wes Welcome" in page and "A welcome email went to wes.welcome@example.org" in page
    assert len(sent) == 1
    to_address, subject, body = sent[0]
    assert to_address == "wes.welcome@example.org" and subject == "RecruitAI: your account" and "3 days" in body
    token = re.search(r"/reset/(\S+)", body).group(1)
    with Session(engine) as s:
        later = datetime.now(timezone.utc) + timedelta(days=2)
        assert access.reset_is_live(s, token, now=later) and not access.reset_is_live(s, token, now=later + timedelta(days=2))
    done = client.post(f"/reset/{token}", data={"new": "Blue_Monsoon-1987", "again": "Blue_Monsoon-1987"})
    assert "Sign in with the new one" in done.text
    with Session(engine) as s:
        assert access.sign_in(s, "wes.welcome@example.org", "Blue_Monsoon-1987")


def test_a_temporary_password_account_is_also_sent_the_welcome_link(client, monkeypatch):
    sent = _mail(monkeypatch)
    page = client.post("/admin/users", data={"name": "Tara Temp", "email": "tara.temp@example.org", "user_type": "INTERVIEWER",
                                             "password_mode": "temp", "password": "Tea-Garden-42!"}).text
    # Test mode: the welcome goes to the test address, like every email (the user's rule, 2026-12-04).
    assert ("A welcome email also went to catch-all@example.org (test mode: the copy meant for tara.temp@example.org)"
            in page)
    assert len(sent) == 1 and "temporary password" in sent[0][2] and "Tea-Garden-42!" not in sent[0][2]
    assert sent[0][0] == "catch-all@example.org" and sent[0][1].startswith("[test copy; would go to tara.temp@example.org]")


# --- 4. a level changed in place --------------------------------------------------------------------------------


def test_a_level_is_changed_without_choosing_the_school_again(client, engine):
    with Session(engine) as s:
        user = _account(s, "Lev Level", "SCHOOL_HR", [(COMPUTING, None, "VIEW")])
        grant_id = user.grants[0].id
    page = client.get("/admin/users").text
    assert f'action="/admin/users/{user.user_id}/grants/{grant_id}/level"' in page
    r = client.post(f"/admin/users/{user.user_id}/grants/{grant_id}/level", data={"level": "VIEW_EDIT"})
    assert "Level changed." in r.text
    with Session(engine) as s:
        assert [g.access_level for g in s.get(User, user.user_id).grants] == ["VIEW_EDIT"]
    assert "Not done. Choose a level." in client.post(f"/admin/users/{user.user_id}/grants/{grant_id}/level", data={"level": "ALL"}).text
