"""Gaps found in the user's manual testing, parts N and O (2026-12-05): the opening's record and digest keep HR's
decision for a candidate who withdrew and name every letter plainly; the Excel files show text exactly as typed and
say an interview was held; a letter that can only be discarded is not counted as waiting; a mistyped address keeps
the signed-in menu; the refusal for "What the panel sees" names that page; the candidate is not sent to the no-reply
address; each degree has its own example. And the small things the rechecks and the phone check found (2026-12-05): a
changed offer whose new letter has not gone says so, the candidate's page names its state once, and the letters
waiting are listed with commas.

Made-up data only; fake provider, no network.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from io import BytesIO

from openpyxl import Workbook, load_workbook
from sqlalchemy.orm import Session

from backend import emails, export, form_details, gate1, interviews, offers, reporting, settings
from backend.models import EmailDraft
from backend.rules_seed import seed_rules
from tests.test_backend_access import _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import session  # noqa: F401
from tests.test_backend_loopholes import _selected_with_offer
from tests.test_backend_round import _interviewed


def _row_of(page: str, reference: str) -> str:
    """The table row of the record that belongs to one application."""
    return next(part for part in page.split("<tr>") if reference in part)


# --- the opening's record and digest (N1, N2) -------------------------------------------------------------------------


def test_the_record_keeps_the_decision_of_a_candidate_who_withdrew_and_names_every_letter(client, engine, tmp_path):
    with Session(engine) as s:
        seed_rules(s)
        opening, a, b, _ = _selected_with_offer(s, tmp_path)
        gate1.withdraw(s, b, "candidate:self", note="withdrawn by the candidate")
        s.add(EmailDraft(application_id=a.application_id, kind=emails.REQUEST, to_address="a@example.org", subject="Details",
                         body="Please give your details.", status="SENT", sent_at=datetime.now(timezone.utc)))
        s.commit()
        opening_id, ref_a, ref_b = opening.opening_id, a.reference, b.reference
    page = client.get(f"/hr/openings/{opening_id}/record").text
    withdrawn = _row_of(page, ref_b)
    assert "withdrawn by the candidate" in withdrawn and "by The candidate" not in withdrawn
    assert "Short-listed" in withdrawn and "Not decided" not in withdrawn  # HR's decision before the withdrawal
    assert "not ranked (withdrawn)" in withdrawn and "None" not in withdrawn
    selected = _row_of(page, ref_a)
    assert "Request for details" in selected and "REQUEST" not in selected
    assert "Recorded; its letter has not gone" in selected and "Made, not answered" not in selected  # its letter is a draft


def test_the_digest_calls_its_count_the_screening_decision_emails_and_keeps_a_withdrawn_decision(session, tmp_path):
    seed_rules(session)
    opening, a, b, _ = _selected_with_offer(session, tmp_path)
    gate1.withdraw(session, b, "user:hr")
    data = reporting.digest(session, opening)
    withdrawn = next(r for section in data["sections"] for r in section["rows"] if r["a"].application_id == b.application_id)
    assert withdrawn["decision"] and "short-listed" in withdrawn["decision"].lower()
    assert data["totals"]["shortlisted"] == 1  # the withdrawn one is shown, not counted
    from pathlib import Path

    template = (Path(__file__).resolve().parents[1] / "backend" / "templates" / "digest.html").read_text(encoding="utf-8")
    assert "Screening-decision emails" in template and "Emails to candidates" not in template


# --- the Excel files (N4, N5) -----------------------------------------------------------------------------------------


def test_text_is_kept_exactly_as_typed_and_never_runs_as_a_formula():
    wb = Workbook()
    export.append_row(wb.active, ["=Test Name", "+91 9000000001", "-5", "@home", 7])
    saved = BytesIO()
    wb.save(saved)
    row = [(c.value, c.data_type) for c in load_workbook(BytesIO(saved.getvalue())).active[1]]
    assert row == [("=Test Name", "s"), ("+91 9000000001", "s"), ("-5", "s"), ("@home", "s"), (7, "n")]


def test_the_export_says_held_for_a_marked_interview_and_shows_a_name_and_phone_as_typed(session, tmp_path):
    seed_rules(session)
    opening, (a, b), _ = _interviewed(session, tmp_path)
    a.applicant_name, a.applicant_phone = "=Test Name", "+91 9000000001"
    session.commit()
    book = load_workbook(BytesIO(export.opening_workbook(session, opening, {})))
    sheet = book["interviews"]
    head = [c.value for c in sheet[1]]
    attendance = {row[0].value: row[head.index("attendance")].value for row in sheet.iter_rows(min_row=2)}
    assert attendance == {a.reference: "held", b.reference: "held"}
    names = [c.value for ws in book.worksheets for row in ws.iter_rows() for c in row if isinstance(c.value, str) and "Test Name" in c.value]
    assert names and set(names) == {"=Test Name"}
    phones = [c.value for row in book["contact_details"].iter_rows() for c in row if isinstance(c.value, str) and "9000000001" in c.value]
    assert phones == ["+91 9000000001"]


# --- a letter that can only be discarded is not waiting (O2) ----------------------------------------------------------


def test_a_letter_that_no_longer_applies_is_not_counted_as_waiting_for_approval(session, tmp_path):
    seed_rules(session)
    opening, (a, b), _ = _interviewed(session, tmp_path)  # both interviews are past and marked
    invitations = [emails.active_draft(session, x.application_id, emails.INVITATION) for x in (a, b)]
    assert all(d is not None and d.status == "DRAFT" and emails.problem_with(d) for d in invitations)
    assert emails.waiting_for_approval(session).get(opening.opening_id, {}).get("interview", 0) == 0
    interviews.current_interview(session, b.application_id).scheduled_at = datetime.now(timezone.utc) + timedelta(days=2)
    session.flush()
    assert emails.waiting_for_approval(session)[opening.opening_id]["interview"] == 1  # this one can still go


# --- the pages: a mistyped address, the refusal for "What the panel sees" (O4) ----------------------------------------


def test_a_mistyped_address_keeps_the_menu_of_the_person_signed_in(web, engine):
    signed_out = web.get("/admin/accounts")
    assert signed_out.status_code == 404 and "Staff sign-in" in signed_out.text
    with Session(engine) as s:
        admin = _account(s, "Hari Admin", "HR_ADMIN")
    _sign_in(web, admin)
    page = web.get("/admin/accounts")
    assert page.status_code == 404 and "Page not found" in page.text
    assert "Back to the first page" in page.text and "Staff sign-in" not in page.text and "Hari Admin" in page.text


def test_the_refusal_for_what_the_panel_sees_names_that_page(web, engine):
    with Session(engine) as s:
        admin = _account(s, "Hema Admin", "HR_ADMIN")
    _sign_in(web, admin)
    views = web.get("/admin/views")
    assert views.status_code == 403 and "decides what the interview panel sees" in views.text
    accounts = web.get("/admin/users")
    assert accounts.status_code == 403 and "manages accounts and schools" in accounts.text


# --- the candidate's page, and the application form (O5, N5) ----------------------------------------------------------


def test_the_candidate_is_not_told_to_write_to_the_sending_address(monkeypatch):
    from backend import web as pages

    monkeypatch.setattr(settings, "PRIVACY_CONTACT", "")
    monkeypatch.setattr(settings, "SMTP_FROM", "noreply@example.org")
    assert pages._privacy()["privacy_contact"] == f"Human Resources, {settings.INSTITUTION_NAME}"
    monkeypatch.setattr(settings, "PRIVACY_CONTACT", "hr.office@example.org")
    assert pages._privacy()["privacy_contact"] == "hr.office@example.org"


def test_each_degree_has_its_own_example():
    _, problems = form_details.parse({})
    assert problems["ug_degree"].endswith("for example B.Sc. or B.Tech.")
    assert problems["pg_degree"].endswith("for example M.Sc. or M.Tech.")



# --- found by the rechecks and the phone check (2026-12-05) -----------------------------------------------------------


def test_a_changed_offer_says_its_new_letter_has_not_gone_until_it_goes(session, tmp_path):
    seed_rules(session)
    _, a, _, _ = _selected_with_offer(session, tmp_path)
    offer = offers.current(session, a.application_id)
    assert offers.in_words(session, offer) == "recorded; its letter has not gone"
    first = emails.active_draft(session, a.application_id, emails.OFFER)
    first.status, first.sent_at = "SENT", datetime.now(timezone.utc)
    assert offers.in_words(session, offer) == "made, not answered"
    soon = date.today()
    changed = offers.make(session, a, joining=soon + timedelta(days=30), answer_by=soon + timedelta(days=10),
                          report_to="the Dean", pay_level="Level 10", notes="", actor="user:hr")
    assert offers.in_words(session, changed) == "changed; the new letter has not gone"  # the candidate cannot answer yet
    new = emails.active_draft(session, a.application_id, emails.OFFER)
    new.status, new.sent_at = "SENT", datetime.now(timezone.utc)
    assert offers.in_words(session, changed) == "made, not answered"
    offers.answer(session, a, False)
    assert offers.in_words(session, changed) == "declined" and offers.in_words(session, None) is None


def test_the_candidates_page_names_its_state_once():
    from pathlib import Path

    template = (Path(__file__).resolve().parents[1] / "backend" / "templates" / "my.html").read_text(encoding="utf-8")
    assert "<h2>Where your application stands</h2>{{ ui.badge(v.headline" in template
    assert "<h2>{{ v.headline }}</h2>" not in template


def test_the_letters_waiting_are_listed_with_commas_and_one_and():
    assert emails.waiting_in_words({}) == "" and emails.waiting_in_words({"messages": 1}) == "1 message"
    assert emails.waiting_in_words({"decisions": 1, "interview": 2}) == "1 decision letter and 2 interview letters"
    assert (emails.waiting_in_words({"acknowledgements": 1, "decisions": 1, "interview": 2, "messages": 1})
            == "1 acknowledgement, 1 decision letter, 2 interview letters and 1 message")
