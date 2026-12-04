"""Gap review 2026-11-26, the candidate's side: the private link, the status page, withdrawing, answering an
interview invitation, sending a lost link again, and the privacy notice.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import applicant, emails, gate2, interviews, settings, states
from backend.models import EmailDraft
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _no_net, _other_person, session  # noqa: F401
from tests.test_backend_intake import DOCX, _create_opening_via_page, _data, _files, _form, _storage  # noqa: F401

LATER = (datetime.now(timezone.utc) + timedelta(days=3)).replace(tzinfo=None, second=0, microsecond=0)


class _Outbox:
    def __init__(self):
        self.sent = []

    def send(self, to_address, subject, body):
        self.sent.append((to_address, subject, body))


def _short_listed(session, tmp_path):
    a = _assessed(session, tmp_path, _other_person())
    gate2.approve(session, a)
    session.commit()
    return a


def _sent(draft):
    draft.status, draft.sent_at = "SENT", datetime.now(timezone.utc)


# --- the link -------------------------------------------------------------------------------


def test_a_link_finds_its_application_and_nothing_else(session, tmp_path):
    a = _short_listed(session, tmp_path)
    code = applicant.token(session, a)
    assert applicant.find(session, code) is a and applicant.token(session, a) == code  # the same each time
    number, _, signature = code.partition("-")
    for wrong in (f"{number}-{'0' * 40}", f"{int(number) + 1}-{signature}", "abc", "", f"{number}-{signature[:-1]}"):
        assert applicant.find(session, wrong) is None
    a.link_nonce = "something else"  # cancels every copy given out before
    assert applicant.find(session, code) is None


# --- what the candidate is told: never ahead of a letter -------------------------------------------


def test_the_status_page_says_only_what_hr_has_sent(session, tmp_path):
    a = _short_listed(session, tmp_path)  # decided, but the letter has not gone
    assert applicant.view(session, a)["headline"] == "Received"
    _sent(emails.active_draft(session, a.application_id))
    assert applicant.view(session, a)["headline"] == "Short-listed for interview"
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 4", "user:hr")
    assert applicant.view(session, a)["headline"] == "Short-listed for interview"  # the invitation has not gone
    _sent(emails.active_draft(session, a.application_id, emails.INVITATION))
    shown = applicant.view(session, a)
    assert shown["headline"] == "Interview" and shown["interview"].place == "Room 4" and shown["can_reply"]

    member_marks = {"subject": "25", "teaching": "20", "research": "15", "communication": "15"}
    from tests.test_backend_access import _account

    member = _account(session, "Indu Interviewer", "INTERVIEWER")
    interviews.add_to_panel(session, a.opening, member.user_id, "user:hr")
    interviews.current_interview(session, a.application_id).scheduled_at = datetime.now(timezone.utc) - timedelta(hours=1)
    interviews.enter_marks(session, a, member.user_id, member_marks)
    assert applicant.view(session, a)["headline"] == "Interview time passed"
    interviews.record_result(session, a, states.SELECTED, "", "user:hr")
    assert applicant.view(session, a)["headline"] == "Interview time passed"  # the result letter has not gone
    _sent(emails.active_draft(session, a.application_id, emails.RESULT))
    assert applicant.view(session, a)["headline"] == "Selected"


def test_a_candidate_not_short_listed_is_told_so_only_once_the_letter_has_gone_and_cannot_withdraw_then(session, tmp_path):
    a = _assessed(session, tmp_path, _no_net())
    gate2.approve(session, a)
    assert applicant.view(session, a)["headline"] == "Received" and applicant.view(session, a)["can_withdraw"]
    _sent(emails.active_draft(session, a.application_id))
    shown = applicant.view(session, a)
    assert shown["headline"] == "Not short-listed" and not shown["can_withdraw"]


# --- what the candidate may do ------------------------------------------------------------------------


def test_a_candidate_withdraws_and_their_unsent_letters_are_dropped(session, tmp_path):
    a = _short_listed(session, tmp_path)
    letter = emails.active_draft(session, a.application_id)
    applicant.withdraw(session, a)
    assert a.status == states.WITHDRAWN and letter.status == "DISCARDED"
    assert a.transitions[-1].actor == applicant.ACTOR and a.transitions[-1].note == "withdrawn by the candidate"
    assert applicant.view(session, a)["headline"] == "Withdrawn"
    with pytest.raises(applicant.ApplicantError):
        applicant.withdraw(session, a)


def test_a_candidate_answers_the_invitation_and_must_say_why_if_they_cannot_come(session, tmp_path):
    a = _short_listed(session, tmp_path)
    with pytest.raises(applicant.ApplicantError, match="no interview"):
        applicant.reply(session, a, True)
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 4", "user:hr")
    _sent(emails.active_draft(session, a.application_id, emails.INVITATION))
    with pytest.raises(applicant.ApplicantError, match="say why"):
        applicant.reply(session, a, False, "  ")
    applicant.reply(session, a, False, "Travelling that week; any day from the 5th.")
    i = interviews.current_interview(session, a.application_id)
    assert (i.candidate_reply, i.reply_note) == (applicant.DECLINED, "Travelling that week; any day from the 5th.")
    applicant.reply(session, a, True)  # changed their mind
    assert i.candidate_reply == applicant.ATTENDING and i.reply_note is None


def test_a_lost_link_goes_only_to_the_address_on_the_application(session, tmp_path, monkeypatch):
    a = _short_listed(session, tmp_path)
    address = emails._name_and_address(session, a)[1]
    outbox = _Outbox()
    assert not applicant.send_link_again(session, a.reference, "someone.else@example.org", outbox)
    assert not applicant.send_link_again(session, "APP-999999", address, outbox)
    assert not applicant.send_link_again(session, a.reference, address)  # no mail server
    assert applicant.send_link_again(session, a.reference, address, outbox, base="http://127.0.0.1:8000/")
    assert f"http://127.0.0.1:8000/my/{applicant.token(session, a)}" in outbox.sent[-1][2]  # a whole address, not half of one
    outbox.sent.clear()
    assert not applicant.send_link_again(session, a.reference, address, outbox)  # not again within ten minutes
    assert outbox.sent == []
    for letter in session.scalars(select(EmailDraft).where(EmailDraft.kind == applicant.LINK)):
        letter.created_at = letter.created_at - applicant.RESEND_GAP - timedelta(minutes=1)
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://jobs.example.edu")
    assert applicant.send_link_again(session, a.reference.lower(), address.upper(), outbox)
    to, subject, body = outbox.sent[-1]
    assert to == address and f"https://jobs.example.edu/my/{applicant.token(session, a)}" in body
    assert len(outbox.sent) == 1


def test_the_acknowledgement_and_the_invitation_carry_the_link(session, tmp_path, monkeypatch):
    a = _short_listed(session, tmp_path)
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "")
    monkeypatch.setattr(settings, "LOCAL_BASE_URL", "http://127.0.0.1:8000")
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 4", "user:hr")
    body = emails.active_draft(session, a.application_id, emails.INVITATION).body  # no public address: this computer's
    assert f"http://127.0.0.1:8000/my/{applicant.token(session, a)}" in body
    _, ack = emails.compose_acknowledgement(a, "Sample", applicant.full_link(session, a))
    assert f"http://127.0.0.1:8000/my/{applicant.token(session, a)}" in ack  # asked in testing, 2026-12-04
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://jobs.example.edu")
    interviews.schedule(session, a, LATER + timedelta(days=1), "IN_PERSON", "Room 4", "user:hr")
    body = emails.active_draft(session, a.application_id, emails.INVITATION).body
    assert f"https://jobs.example.edu/my/{applicant.token(session, a)}" in body and "whether you will attend" in body
    _, ack = emails.compose_acknowledgement(a, "Sample", applicant.full_link(session, a))
    assert "your own private link" in ack


# --- the pages ------------------------------------------------------------------------------------------


def test_the_form_asks_for_the_privacy_notice_and_the_received_page_gives_the_link(client, engine, tmp_path):
    opening_id = _create_opening_via_page(client)
    form = client.get(f"/apply/{opening_id}").text
    assert "How your information is used" in form and "to write to you about it." in form and 'name="privacy"' in form
    files = _files(("cv.docx", _docx_bytes(), DOCX))
    refused = client.post(f"/apply/{opening_id}", data=_data(privacy=None), files=files)
    assert "Please read how your information is used" in refused.text
    done = client.post(f"/apply/{opening_id}", data=_data(), files=_files(("cv.docx", _docx_bytes(), DOCX)))
    assert "Your private link" in done.text
    link = done.text.split('id="my-link"')[1].split('value="')[1].split('"')[0]
    code = link.rsplit("/my/", 1)[1]
    with Session(engine) as s:
        a = applicant.find(s, code)
        assert a is not None and a.privacy_accepted_at is not None
    page = client.get(f"/my/{code}")
    assert page.status_code == 200 and "Received" in page.text and "Withdraw my application" in page.text
    assert page.headers.get("referrer-policy") == "same-origin"  # never "no-referrer": browsers then send "Origin: null"
    origin = {"origin": "http://testserver"}  # as a browser sends it from this page
    assert client.post(f"/my/{code}/reply", data={"answer": "attend"}, headers=origin).status_code == 200
    assert "has been withdrawn" in client.post(f"/my/{code}/withdraw").text
    assert "Withdrawn" in client.get(f"/my/{code}").text and "Withdraw my application" not in client.get(f"/my/{code}").text
    assert client.get("/my/1-" + "0" * 40).status_code == 404
    sent = client.post("/my", data={"reference": "APP-000001", "email": "nobody@example.org"}).text
    assert "If the reference and the email address match" in sent


def test_hr_sees_the_candidates_answer_beside_the_interview(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _short_listed(s, tmp_path)
        interviews.schedule(s, a, LATER, "IN_PERSON", "Room 4", "user:hr")
        _sent(emails.active_draft(s, a.application_id, emails.INVITATION))
        s.commit()
        code, opening_id = applicant.token(s, a), a.opening_id
        s.commit()
    page = client.get(f"/my/{code}").text
    assert "Will you attend?" in page and "Room 4" in page
    refused = client.post(f"/my/{code}/reply", data={"answer": "cannot", "note": ""}).text
    assert "Not sent. Please say why you cannot attend" in refused
    client.post(f"/my/{code}/reply", data={"answer": "cannot", "note": "Unwell that day"})
    hr = client.get(f"/hr/openings/{opening_id}/interviews").text
    assert "Cannot attend" in hr and "The candidate cannot attend: Unwell that day" in hr


def _docx_bytes():
    from tests.test_backend_foundation import _docx

    return _docx()


def test_in_test_mode_the_candidate_page_moves_on_and_the_invitation_can_be_answered(session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_REDIRECT_TO", "me@example.org")
    a = _short_listed(session, tmp_path)
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 4", "user:hr")
    invitation = emails.active_draft(session, a.application_id, emails.INVITATION)
    emails.approve(session, invitation, "user:hr")
    box = _Outbox()
    emails.send(session, invitation, box)
    assert [to for to, _, _ in box.sent] == ["me@example.org"]  # only the test address
    applicant.reply(session, a, True)  # the candidate's page acts on it as on a letter really received
    assert interviews.current_interview(session, a.application_id).candidate_reply == applicant.ATTENDING
