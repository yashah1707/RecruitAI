"""HR may make an interviewer account from an opening's panel (asked 2026-11-27 in testing part B, "that we will do
after testing"; built 2026-12-06): interviewer accounts only, put on that panel at once, with a welcome link to choose
a password; kept with who made it, which the administrator sees on Accounts. Anyone who may not change the panel, and
any other kind of account, stays with the university administrator.

Made-up people only; no mail leaves (the mail server is a stand-in).
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import access, emails, interviews, settings
from backend.models import InterviewPanelMember, PasswordReset, User
from tests.test_backend_access import COMPUTING, SCIENCE, _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine  # noqa: F401
from tests.test_backend_intake import _opening


@pytest.fixture
def mail(monkeypatch):
    """A stand-in mail server in test mode: what would have gone, and to whom."""
    sent = []

    class Server:
        def send(self, to_address, subject, body):
            sent.append((to_address, subject, body))

    monkeypatch.setattr(emails, "SmtpTransport", Server)
    for name, value in (("SMTP_HOST", "mail.example.org"), ("SMTP_FROM", "hr@example.org"), ("EMAIL_REDIRECT_TO", "me@example.org")):
        monkeypatch.setattr(settings, name, value)
    return sent


def _setting_up(engine, level="VIEW_EDIT", user_type="SCHOOL_HR", school=COMPUTING):
    with Session(engine) as s:
        opening = _opening(s)  # a Computing opening
        hr = _account(s, "Sara School", user_type, [(school, None, level)] if user_type in ("SCHOOL_HR", "DEPARTMENT_HR") else ())
        return opening.opening_id, hr


def test_school_hr_makes_an_interviewer_account_and_puts_them_on_the_panel(web, engine, mail):
    opening_id, hr = _setting_up(engine)
    _sign_in(web, hr)
    page = web.get(f"/hr/openings/{opening_id}/interviews").text
    assert "Someone new? Make an interviewer account" in page and "test mode: the email goes to me@example.org" in page
    done = web.post(f"/hr/openings/{opening_id}/panel/new", data={"name": "Priya Expert", "email": "Priya.Expert@Example.org"})
    assert "Interviewer account made for Priya Expert and added to the panel" in done.text
    assert "me@example.org (test mode: the copy meant for priya.expert@example.org)" in done.text
    with Session(engine) as s:
        made = s.scalar(select(User).where(User.email == "priya.expert@example.org"))
        assert made.user_type == "INTERVIEWER" and made.created_by == f"user:{hr.user_id}" and made.must_change_password
        assert not made.grants  # an interviewer is granted no school
        assert interviews.on_panel(s, made.user_id, opening_id)
        member = s.scalar(select(InterviewPanelMember).where(InterviewPanelMember.user_id == made.user_id))
        assert member.added_by == f"user:{hr.user_id}"
        assert s.scalar(select(PasswordReset).where(PasswordReset.user_id == made.user_id)) is not None
    # the welcome email went only to the test address, never to the person
    assert [to for to, _, _ in mail] == ["me@example.org"]
    assert "priya.expert@example.org" in mail[0][1] and "/reset/" in mail[0][2] and "(Interviewer)" in mail[0][2]


def test_the_administrator_sees_who_made_it_and_can_still_close_it(web, engine, mail):
    opening_id, hr = _setting_up(engine)
    _sign_in(web, hr)
    web.post(f"/hr/openings/{opening_id}/panel/new", data={"name": "Priya Expert", "email": "priya.expert@example.org"})
    with Session(engine) as s:
        admin = _account(s, "Uma Admin", "UNIVERSITY_ADMIN")
        made_id = s.scalar(select(User.user_id).where(User.email == "priya.expert@example.org"))
    _sign_in(web, admin)
    accounts = web.get("/admin/users").text
    row = accounts.split("priya.expert@example.org")[1].split("</tr>")[0]
    assert "Made by Sara School from an opening&#39;s panel" in row or "Made by Sara School from an opening's panel" in row
    closed = web.post(f"/admin/users/{made_id}/update", data={"do": "close"})
    assert closed.status_code == 200
    with Session(engine) as s:
        assert not s.get(User, made_id).is_active


def test_a_known_address_is_refused_and_what_was_typed_is_kept(web, engine, mail):
    opening_id, hr = _setting_up(engine)
    with Session(engine) as s:
        _account(s, "Ira Interviewer", "INTERVIEWER")
        _account(s, "Hari Admin", "HR_ADMIN")
    _sign_in(web, hr)
    again = web.post(f"/hr/openings/{opening_id}/panel/new", data={"name": "Ira I", "email": "ira.interviewer@example.org"}).text
    assert "Not made. Ira Interviewer already has an interviewer account with this address: choose them from the list." in again
    assert 'value="Ira I"' in again and 'value="ira.interviewer@example.org"' in again
    other = web.post(f"/hr/openings/{opening_id}/panel/new", data={"name": "Hari", "email": "hari.admin@example.org"}).text
    assert "There is already an account with this email address. Ask the university administrator." in other
    web.post(f"/hr/openings/{opening_id}/panel/new", data={"name": "Priya Expert", "email": "priya.expert@example.org"})
    on_it = web.post(f"/hr/openings/{opening_id}/panel/new", data={"name": "Priya", "email": "priya.expert@example.org"}).text
    assert "Priya Expert has an interviewer account with this address and is on this panel already." in on_it
    bad = web.post(f"/hr/openings/{opening_id}/panel/new", data={"name": "Nobody", "email": "not-an-address"}).text
    assert "Enter a valid email address." in bad
    with Session(engine) as s:
        assert s.scalar(select(User).where(User.name == "Nobody")) is None
        assert s.get(User, s.scalar(select(User.user_id).where(User.email == "hari.admin@example.org"))).user_type == "HR_ADMIN"
    assert [to for to, _, _ in mail] == ["me@example.org"]  # Priya's welcome only


@pytest.mark.parametrize("user_type, level, school", [
    ("SCHOOL_HR", "VIEW", COMPUTING),        # may look, not change
    ("SCHOOL_HR", "VIEW_EDIT", SCIENCE),     # another school's opening: not found
    ("INTERVIEWER", None, None),             # an interviewer makes no accounts
])
def test_only_those_who_may_change_the_panel_may_make_one(web, engine, mail, user_type, level, school):
    opening_id, someone = _setting_up(engine, level=level, user_type=user_type, school=school)
    _sign_in(web, someone)
    refused = web.post(f"/hr/openings/{opening_id}/panel/new", data={"name": "Priya Expert", "email": "priya.expert@example.org"})
    assert refused.status_code in (403, 404)
    with Session(engine) as s:
        assert s.scalar(select(User).where(User.email == "priya.expert@example.org")) is None
    assert mail == []


def test_without_email_set_up_it_is_refused_and_says_whom_to_ask(web, engine, monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    opening_id, hr = _setting_up(engine)
    _sign_in(web, hr)
    page = web.post(f"/hr/openings/{opening_id}/panel/new", data={"name": "Priya Expert", "email": "priya.expert@example.org"}).text
    assert "Not made. Email is not set up on this system" in page and "Ask the university administrator" in page
    with Session(engine) as s:
        assert s.scalar(select(User).where(User.email == "priya.expert@example.org")) is None


def test_hr_still_cannot_make_any_other_kind_of_account(web, engine):
    _, hr = _setting_up(engine)
    _sign_in(web, hr)
    r = web.post("/admin/users", data={"name": "Dina Dept", "email": "dina@example.org", "user_type": "DEPARTMENT_HR",
                                       "password_mode": "link"})
    assert r.status_code == 403 and "Only a university administrator manages accounts and schools." in r.text
    with Session(engine) as s:
        assert s.scalar(select(User).where(User.email == "dina@example.org")) is None


def test_create_interviewer_makes_only_an_interviewer(engine):
    with Session(engine) as s:
        made = access.create_interviewer(s, name="Priya Expert", email="priya.expert@example.org", actor="user:7")
        assert made.user_type == "INTERVIEWER" and made.created_by == "user:7" and made.grants == []
