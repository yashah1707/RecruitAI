"""Phase 7: plain-language findings, the digest, and Gate 3 (candidate emails).

No email is sent and no model is called anywhere in this file: sending goes to
a transport that records what it was given, and rewording to the fake provider.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from backend import emails, gate2, reporting, settings, states
from backend.assessor_service import latest_evaluation
from backend.models import EmailDraft
from backend.rules_seed import seed_rules
from llm.providers.fake_provider import FakeProvider
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _assessed_on_server, _class_unstated, _no_net
from tests.test_backend_intake import _storage  # noqa: F401

TODAY = date(2026, 10, 7)


@pytest.fixture
def session(_plain_session):
    seed_rules(_plain_session)
    _plain_session.commit()
    return _plain_session


@pytest.fixture(autouse=True)
def _no_mail_server(monkeypatch):
    """Whatever the developer's .env says, these tests start with no mail server and no redirect."""
    for name, value in (("SMTP_HOST", ""), ("SMTP_FROM", ""), ("EMAIL_REDIRECT_TO", ""), ("INSTITUTION_NAME", "Sample University")):
        monkeypatch.setattr(settings, name, value)


class Outbox:
    """Stands in for the mail server."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.sent, self.fail = [], fail

    def send(self, to_address: str, subject: str, body: str) -> None:
        if self.fail:
            raise self.fail
        self.sent.append((to_address, subject, body))


def _decided(session, tmp_path, result=None, **opening):
    a = _assessed(session, tmp_path, result, **opening)
    gate2.approve(session, a)
    session.commit()
    return a, emails.active_draft(session, a.application_id)


# --- the finding in plain words ---------------------------------------------


def test_each_outcome_is_explained_in_a_sentence_with_its_clause_and_page(session, tmp_path):
    met = _assessed(session, tmp_path)
    text = reporting.explain(met, latest_evaluation(session, met.application_id))
    assert text.startswith("Meets every minimum requirement for Assistant Professor under the UGC Regulations, 2018, as amended")
    assert "Master's marks" in text and "NET / SET / SLET" in text


def test_a_failure_names_what_was_not_met_with_the_figures_and_the_citation(session, tmp_path):
    a = _assessed(session, tmp_path, _no_net())
    text = reporting.explain(a, latest_evaluation(session, a.application_id))
    assert "Does not meet the minimum requirements for Assistant Professor" in text and "or for any lower post" in text
    assert "NET / SET / SLET: no NET" in text and "cl. 3.3" in text and "2nd Amd. p. 2" in text


def test_a_lower_post_and_an_unsettled_case_are_explained_too(session, tmp_path):
    lower = _assessed(session, tmp_path, None, designation="PROFESSOR")
    text = reporting.explain(lower, latest_evaluation(session, lower.application_id))
    assert "Does not meet the minimum requirements for Professor" in text and "Ph.D.: a Ph.D. is required" in text
    assert text.endswith("Meets every minimum requirement for Assistant Professor.")
    assert reporting.explain(lower, None) == "Not yet assessed."


def test_an_aicte_case_names_its_own_regulation(session, tmp_path):
    a = _assessed(session, tmp_path, _class_unstated(), school_id="SCH-008", discipline_group="ENGINEERING_TECHNOLOGY")
    text = reporting.explain(a, latest_evaluation(session, a.application_id))
    assert text.startswith("The rules could not settle this application.") and "neither a class nor marks are stated" in text


# --- drafting ----------------------------------------------------------------


def test_a_decision_drafts_its_email_at_once_and_sends_nothing(session, tmp_path):
    a, draft = _decided(session, tmp_path)
    assert a.status == states.HR_APPROVED
    assert (draft.status, draft.drafted_by, draft.to_address) == ("DRAFT", "template", "sample.exampleton@example.org")
    assert draft.subject == f"Application {a.reference}: short-listed for interview, Assistant Professor"
    assert draft.body.startswith("Dear A. Synthetic Candidate,") and a.reference in draft.body
    assert "short-listed for interview for the post of Assistant Professor" in draft.body
    assert "Short-listing is for interview only. Selection is made by the Selection Committee" in draft.body
    assert draft.body.rstrip().endswith("Human Resources\nSample University")
    assert draft.sent_at is None and draft.approved_at is None


def test_an_approved_not_eligible_finding_tells_the_candidate_why_with_the_clause(session, tmp_path):
    a, draft = _decided(session, tmp_path, _no_net())
    assert draft.subject == f"Application {a.reference}: outcome of screening, Assistant Professor"
    assert "the minimum qualifications are not met on the following" in draft.body
    assert "- NET / SET / SLET: no NET" in draft.body and "cl. 3.3" in draft.body
    assert emails.PLACEHOLDER not in draft.body
    assert "supporting document" not in draft.body and "seven days" not in draft.body  # no documents are taken (2026-11-27)


def test_a_candidate_short_listed_for_a_lower_post_is_told_both_things(session, tmp_path):
    a, draft = _decided(session, tmp_path, None, designation="PROFESSOR")
    assert draft.subject.endswith("short-listed for interview, Assistant Professor")
    assert "prescribed for Professor" in draft.body and "- Ph.D.: a Ph.D. is required" in draft.body
    assert "short-listed for interview for that post" in draft.body


def test_where_hr_decided_otherwise_the_engines_reasons_are_not_put_in_hrs_mouth(session, tmp_path):
    a = _assessed(session, tmp_path)  # the engine found the candidate eligible
    gate2.override(session, a, "NOT_ELIGIBLE", None, "Degree certificate could not be verified with the university.")
    draft = emails.active_draft(session, a.application_id)
    assert emails.PLACEHOLDER in draft.body and "could not be verified" not in draft.body  # the justification is internal
    with pytest.raises(emails.DraftError, match=r"\[HR: \.\.\.\]"):
        emails.approve(session, draft)
    emails.edit(session, draft, draft.to_address, draft.subject,
                draft.body.replace(f"{emails.PLACEHOLDER} state the reason for this decision here]", "- Your Master's degree could not be verified."))
    emails.approve(session, draft)
    assert draft.status == "APPROVED" and draft.drafted_by == "person"


# --- a person approves each send ---------------------------------------------


def test_nothing_is_sent_without_approval_and_approval_alone_sends_nothing(session, tmp_path):
    a, draft = _decided(session, tmp_path)
    outbox = Outbox()
    with pytest.raises(emails.DraftError, match="only after a person has approved"):
        emails.send(session, draft, outbox)
    emails.approve(session, draft)
    assert (draft.status, draft.approved_by) == ("APPROVED", "user:hr") and outbox.sent == [] and a.status == states.HR_APPROVED


def test_an_approved_email_waits_when_no_mail_server_is_configured(session, tmp_path):
    a, draft = _decided(session, tmp_path)
    emails.approve(session, draft)
    with pytest.raises(emails.DraftError, match="no mail server is configured"):
        emails.send(session, draft)
    assert draft.status == "APPROVED" and a.status == states.HR_APPROVED


def test_sending_records_it_and_moves_the_application_to_contacted(session, tmp_path):
    a, draft = _decided(session, tmp_path)
    emails.approve(session, draft)
    outbox = Outbox()
    emails.send(session, draft, outbox)
    assert outbox.sent == [("sample.exampleton@example.org", draft.subject, draft.body)]
    assert draft.status == "SENT" and draft.sent_at is not None and draft.redirected is False
    assert a.status == states.CONTACTED
    last = a.transitions[-1]
    assert (last.from_state, last.to_state, last.note) == ("HR_APPROVED", "CONTACTED", "gate3: email approved and sent")
    assert "@" not in last.note  # the address is in email_drafts, not in the audit trail
    assert gate2.final_decision(session, a).action == "APPROVED"  # the decision still stands once the candidate is told
    for change in (lambda: emails.edit(session, draft, "x@example.org", "s", "b" * 50), lambda: emails.discard(session, draft),
                   lambda: emails.send(session, draft, outbox)):
        with pytest.raises(emails.DraftError):
            change()
    assert len(outbox.sent) == 1


def test_a_refused_send_keeps_the_email_approved_and_records_only_the_kind_of_failure(session, tmp_path):
    a, draft = _decided(session, tmp_path)
    emails.approve(session, draft)
    with pytest.raises(emails.DraftError, match="did not accept"):
        emails.send(session, draft, Outbox(fail=ConnectionRefusedError("550 sample.exampleton@example.org rejected")))
    assert (draft.status, draft.error) == ("APPROVED", "ConnectionRefusedError") and a.status == states.HR_APPROVED
    emails.send(session, draft, Outbox())
    assert draft.status == "SENT" and draft.error is None


def test_in_test_mode_every_email_goes_only_to_the_test_address_and_the_app_carries_on_as_if_sent(session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_REDIRECT_TO", "developer@example.org")
    a, draft = _decided(session, tmp_path)
    emails.approve(session, draft)
    outbox = Outbox()
    emails.send(session, draft, outbox)
    assert [(to, subject.startswith("[test copy; would go to sample.exampleton@example.org] ")) for to, subject, _ in outbox.sent] == [
        ("developer@example.org", True)]
    # The candidate receives nothing, but the app treats the letter as sent, so the round can be tried to the end.
    assert (draft.status, draft.redirected) == ("SENT", True) and draft.sent_at is not None and a.status == states.CONTACTED
    monkeypatch.setattr(settings, "EMAIL_REDIRECT_TO", "")
    with pytest.raises(emails.DraftError):
        emails.send(session, draft, outbox)  # nor is it sent to the candidate later, once test mode is off
    assert len(outbox.sent) == 1


def test_an_email_needs_an_address_and_a_changed_approval_has_to_be_given_again(session, tmp_path):
    a, draft = _decided(session, tmp_path)
    emails.edit(session, draft, "", draft.subject, draft.body)
    with pytest.raises(emails.DraftError, match="no email address"):
        emails.approve(session, draft)
    for bad in (("not-an-address", draft.subject, draft.body), ("a@example.org", "", draft.body), ("a@example.org", "s", "too short")):
        with pytest.raises(emails.DraftError):
            emails.edit(session, draft, *bad)
    emails.edit(session, draft, " New.Address@Example.org ", draft.subject, draft.body)
    emails.approve(session, draft)
    emails.edit(session, draft, draft.to_address, draft.subject, draft.body)  # saved unchanged: still approved
    assert draft.status == "APPROVED" and draft.to_address == "new.address@example.org"
    emails.edit(session, draft, draft.to_address, draft.subject, draft.body + "P.S. Bring two photographs.")
    assert (draft.status, draft.approved_by) == ("DRAFT", None)


def test_a_discarded_draft_is_kept_as_history_and_is_no_longer_the_live_one(session, tmp_path):
    a, draft = _decided(session, tmp_path)
    emails.discard(session, draft)
    assert emails.active_draft(session, a.application_id) is None
    assert [d.status for d in emails.history(session, a.application_id)] == ["DISCARDED"]


def test_the_smtp_transport_builds_a_plain_message_from_the_settings(monkeypatch):
    seen = {}

    class Server:
        def __init__(self, host, port, timeout):
            seen["server"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            seen["tls"] = True

        def login(self, user, password):
            seen["login"] = user

        def send_message(self, message):
            seen["message"] = (message["From"], message["To"], message["Subject"], message.get_content())

    for name, value in (("SMTP_HOST", "mail.example.org"), ("SMTP_PORT", 587), ("SMTP_FROM", "hr@example.org"),
                        ("SMTP_USER", "hr"), ("SMTP_PASSWORD", "made-up"), ("SMTP_STARTTLS", True)):
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(emails.smtplib, "SMTP", Server)
    assert emails.mail_is_configured()
    emails.SmtpTransport().send("someone@example.org", "A subject", "A body.\n")
    assert seen == {"server": ("mail.example.org", 587), "tls": True, "login": "hr",
                    "message": ("hr@example.org", "someone@example.org", "A subject", "A body.\n")}


# --- rewording by the language model -----------------------------------------


def test_the_model_is_given_the_text_without_the_name_and_its_wording_is_kept_when_no_fact_changed(session, tmp_path):
    a, draft = _decided(session, tmp_path, _no_net())
    reworded = draft.body.replace("A. Synthetic Candidate", emails.NAME_TOKEN).replace("We regret that", "We are sorry to say that")
    provider = FakeProvider(texts=[reworded])
    emails.reword(session, draft, provider)
    instructions, sent = provider.text_calls[0]
    assert "A. Synthetic Candidate" not in sent and emails.NAME_TOKEN in sent and "you must not change what the letter says" in instructions
    assert "We are sorry to say that" in draft.body and draft.body.startswith("Dear A. Synthetic Candidate,")
    assert (draft.drafted_by, draft.status) == ("model", "DRAFT")


@pytest.mark.parametrize("damage, why", [
    (lambda t, ref: t.replace("cl. 3.3", "the rules"), "dropped the citation cl. 3.3"),
    (lambda t, ref: t.replace(ref, "your application"), "dropped the application reference"),
    (lambda t, ref: t.replace("Yours sincerely", "Reply within 97 days. Yours sincerely"), "introduced figures"),
    (lambda t, ref: t.replace("Assistant Professor", "the post"), "dropped the post name Assistant Professor"),
    (lambda t, ref: t.replace(emails.NAME_TOKEN, "Applicant"), "dropped the greeting"),
    (lambda t, ref: "OK", "not a usable message"),
])
def test_a_rewording_that_changes_a_fact_is_refused_and_the_draft_is_untouched(session, tmp_path, damage, why):
    a, draft = _decided(session, tmp_path, _no_net())
    before = draft.body
    masked = before.replace("A. Synthetic Candidate", emails.NAME_TOKEN)
    with pytest.raises(emails.DraftError, match=why):
        emails.reword(session, draft, FakeProvider(texts=[damage(masked, a.reference)]))
    assert draft.body == before and draft.drafted_by == "template"


def test_rewording_fails_safely_when_the_model_is_down_or_the_draft_is_unfinished(session, tmp_path):
    a, draft = _decided(session, tmp_path)
    before = draft.body
    with pytest.raises(emails.DraftError, match="busy or failing"):
        emails.reword(session, draft, FakeProvider(texts=[RuntimeError("503")]))
    from llm.interface import ExtractionFailure

    with pytest.raises(emails.DraftError, match="free allowance"):
        emails.reword(session, draft, FakeProvider(texts=[ExtractionFailure("429", kind="quota")]))
    assert draft.body == before
    with pytest.raises(emails.DraftError, match="cannot write text"):
        emails.reword(session, draft, object())
    draft.body = before + f"\n{emails.PLACEHOLDER} more]"
    provider = FakeProvider()
    with pytest.raises(emails.DraftError, match="Complete the part"):
        emails.reword(session, draft, provider)
    assert provider.text_calls == []  # an unfinished letter is never sent to the model


# --- the digest --------------------------------------------------------------


def test_the_digest_groups_an_openings_applications_by_where_they_stand(session, tmp_path):
    a, draft = _decided(session, tmp_path)
    opening = a.opening
    d = reporting.digest(session, opening)
    assert [s["title"] for s in d["sections"]] == ["Decided by HR"]
    row = d["sections"][0]["rows"][0]
    assert row["finding"].startswith("Meets every minimum requirement") and row["decision"].startswith("Approved as assessed: short-listed")
    assert row["email"] == "DRAFT"
    assert d["totals"] == {"applications": 1, "shortlisted": 1, "not_eligible": 0, "emails_drafted": 1, "emails_approved": 0, "emails_sent": 0}
    emails.approve(session, draft)
    emails.send(session, draft, Outbox())
    d = reporting.digest(session, opening)
    assert d["totals"]["emails_sent"] == 1 and d["sections"][0]["rows"][0]["a"].status == states.CONTACTED


# --- the pages ---------------------------------------------------------------


def _letter_id(engine) -> int:
    from sqlalchemy.orm import Session as _Session

    with _Session(engine) as s:
        return s.scalars(select(EmailDraft).where(EmailDraft.kind == emails.DECISION)).one().draft_id


def test_the_letter_is_opened_from_the_application_then_edited_and_approved_on_its_page_and_waits_without_a_mail_server(client, engine, tmp_path):
    app_id, opening_id = _assessed_on_server(engine, tmp_path, _no_net())
    assert "Letters to the candidate" not in client.get(f"/hr/applications/{app_id}").text  # no decision, no letter
    page = client.post(f"/hr/applications/{app_id}/approve").text
    letter_id = _letter_id(engine)
    # The application shows the letter as one line and opens it on its own page (clean-up step 3).
    assert "Letters to the candidate" in page and f'href="/hr/letters/{letter_id}?back=/hr/applications/{app_id}' in page
    assert "Read and approve the letter" in page and '<textarea name="body"' not in page
    assert "Does not meet the minimum requirements for Assistant Professor" in page  # the finding in plain words
    letter = client.get(f"/hr/letters/{letter_id}?back=/hr/applications/{app_id}").text
    assert "Nothing is sent until you approve it." in letter and ">Approve</button>" in letter and "Back to where you were" in letter

    form = {"to_address": "sample.exampleton@example.org", "subject": "Outcome of screening", "do": "save",
            "back": f"/hr/applications/{app_id}",
            "body": "Dear Applicant,\n\nYour application has been examined. NET or SET was not found (cl. 3.3).\n\nHuman Resources"}
    assert "Saved." in client.post(f"/hr/letters/{letter_id}", data=form).text
    waiting = client.post(f"/hr/letters/{letter_id}", data={**form, "do": "approve"})
    # Refused for want of a mail server: the person stays on the letter, which is approved and waits.
    assert waiting.url.path == f"/hr/letters/{letter_id}" and "Approved, but not sent: no mail server is configured" in waiting.text
    assert "Approved, not yet sent" in waiting.text
    assert client.get(f"/applications/{app_id}").json()["status"] == "HR_APPROVED"
    bad = client.post(f"/hr/letters/{letter_id}", data={**form, "to_address": "nope"}).text
    assert "Enter a valid email address." in bad


def test_a_sent_letter_goes_back_to_the_page_it_was_opened_from(client, engine, tmp_path, monkeypatch):
    app_id, _ = _assessed_on_server(engine, tmp_path)
    client.post(f"/hr/applications/{app_id}/approve")
    letter_id = _letter_id(engine)

    class Box:
        def send(self, *a):
            pass

    monkeypatch.setattr(emails, "SmtpTransport", Box)
    monkeypatch.setattr(settings, "SMTP_HOST", "mail.example.org")
    monkeypatch.setattr(settings, "SMTP_FROM", "hr@example.org")
    with __import__("sqlalchemy.orm", fromlist=["Session"]).Session(engine) as s:
        d = s.get(EmailDraft, letter_id)
        form = {"to_address": d.to_address, "subject": d.subject, "body": d.body}
    sent = client.post(f"/hr/letters/{letter_id}", data={**form, "do": "approve", "back": f"/hr/applications/{app_id}#email"})
    assert sent.url.path == f"/hr/applications/{app_id}" and "Approved and sent." in sent.text
    elsewhere = client.post(f"/hr/letters/{letter_id}", data={**form, "do": "save", "back": "https://evil.example/"})
    assert elsewhere.url.path == f"/hr/letters/{letter_id}"  # only a page of this site is gone back to


def test_words_changed_on_an_approved_letter_are_the_words_that_approve_then_approves(client, engine, tmp_path):
    """Seen in use: a letter already approved was corrected in the box and Approve pressed; the old words went out."""
    from sqlalchemy.orm import Session as _Session

    app_id, _ = _assessed_on_server(engine, tmp_path)
    client.post(f"/hr/applications/{app_id}/approve")
    letter_id = _letter_id(engine)
    with _Session(engine) as s:
        draft = s.get(EmailDraft, letter_id)
        form = {"to_address": "sample.exampleton@example.org", "subject": draft.subject, "body": draft.body}
    client.post(f"/hr/letters/{letter_id}", data={**form, "do": "approve"})
    with _Session(engine) as s:
        first = s.get(EmailDraft, letter_id)
        assert first.status == "APPROVED" and first.drafted_by == "template"  # approved as the system wrote it
        approved_at = first.approved_at

    # Approve again with nothing changed: the letter stays as approved, and is not turned into someone's own writing.
    client.post(f"/hr/letters/{letter_id}", data={**form, "do": "approve"})
    with _Session(engine) as s:
        same = s.get(EmailDraft, letter_id)
        assert same.status == "APPROVED" and same.drafted_by == "template" and same.approved_at == approved_at

    changed = form["body"].replace("Thank you for applying", "Thank you very much for applying")
    assert changed != form["body"]
    page = client.post(f"/hr/letters/{letter_id}", data={**form, "body": changed, "do": "approve"}).text
    assert "Thank you very much for applying" in page
    with _Session(engine) as s:
        now = s.get(EmailDraft, letter_id)
        assert "Thank you very much for applying" in now.body and now.status == "APPROVED" and now.drafted_by == "person"
        assert now.approved_at > approved_at  # approved afresh, with the words it now has


def test_rewording_and_discarding_from_the_letter_page(client, engine, tmp_path):
    from sqlalchemy.orm import Session as _Session

    app_id, _ = _assessed_on_server(engine, tmp_path)
    client.post(f"/hr/applications/{app_id}/approve")
    letter_id = _letter_id(engine)
    with _Session(engine) as s:
        draft = s.get(EmailDraft, letter_id)
        form = {"to_address": draft.to_address, "subject": draft.subject, "body": draft.body}
    reworded = client.post(f"/hr/letters/{letter_id}", data={**form, "do": "reword"}).text
    assert "Reworded by the language model. Read it before approving." in reworded and "the language model, from the system" in reworded
    gone = client.post(f"/hr/letters/{letter_id}", data={**form, "do": "discard", "back": f"/hr/applications/{app_id}"})
    assert gone.url.path == f"/hr/applications/{app_id}" and "Discarded. Nothing was sent." in gone.text
    assert "Read and approve" not in gone.text  # nothing waits any more
    assert "can no longer be changed" in client.post(f"/hr/letters/{letter_id}", data={**form, "do": "save"}).text


def test_the_digest_page(client, engine, tmp_path):
    app_id, opening_id = _assessed_on_server(engine, tmp_path, _no_net())
    page = client.get(f"/hr/openings/{opening_id}/digest").text
    assert "Assessed, waiting for an HR decision (1)" in page and "NET / SET / SLET: no NET" in page and "Not ranked" in page
    client.post(f"/hr/applications/{app_id}/approve")
    page = client.get(f"/hr/openings/{opening_id}/digest").text
    assert "Decided by HR (1)" in page and "Approved as assessed: does not meet the minimum qualifications." in page and "Drafted" in page
    assert "0 short-listed for interview, 1 not meeting" in page
    assert f"/hr/openings/{opening_id}/digest" in client.get(f"/hr/openings/{opening_id}").text
    assert client.get("/hr/openings/999999/digest").status_code == 404


def test_the_letter_page_says_where_the_email_will_really_go(client, engine, tmp_path, monkeypatch):
    app_id, _ = _assessed_on_server(engine, tmp_path)
    client.post(f"/hr/applications/{app_id}/approve")
    page = f"/hr/letters/{_letter_id(engine)}"
    assert "Test mode." not in client.get(page).text  # no mail server: nothing can go anywhere
    monkeypatch.setattr(settings, "SMTP_HOST", "mail.example.org")
    monkeypatch.setattr(settings, "SMTP_FROM", "hr@example.org")
    live = client.get(page).text
    assert "Live." in live and "delivers this email to the address in the To box" in live and "Approve and send" in live
    monkeypatch.setattr(settings, "EMAIL_REDIRECT_TO", "catch-all@example.org")
    test_mode = client.get(page).text
    assert "Test mode." in test_mode and "catch-all@example.org" in test_mode and "not to the" in test_mode
