"""Gaps found in the user's manual testing, parts L and M (2026-12-04): signing in lands where the account may go, the
refusal page fits an interviewer, the merit list names a candidate HR uploaded, a number box ignores the mouse wheel,
HR records a category after the decision, and the offer and result letters keep their order and their locks.

Made-up data only; fake provider, no network.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import applicant, emails, gate1, interviews, offers, states
from backend.models import CandidatePersonalDetails, ReviewEdit
from tests.test_backend_access import PASSWORD, _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, session  # noqa: F401
from tests.test_backend_intake import _storage  # noqa: F401
from tests.test_backend_loopholes import _selected_with_offer


def _sent(letter):
    letter.status, letter.sent_at = "SENT", datetime.now(timezone.utc)


# --- signing in, and the refusal page, for an interviewer (M10) -------------------------------------------------------


def test_an_interviewer_signing_in_from_an_hr_link_lands_on_their_own_page(web, engine):
    with Session(engine) as s:
        member = _account(s, "Ira Interviewer", "INTERVIEWER")
    r = web.post("/login", data={"email": member.email, "password": PASSWORD, "next": "/hr/openings"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"  # not the HR page it cannot open
    again = web.get("/login?next=/hr/openings", follow_redirects=False)
    assert again.status_code == 303 and again.headers["location"] == "/"
    own = web.get("/login?next=/interview", follow_redirects=False)
    assert own.headers["location"] == "/interview"


def test_the_refusal_page_sends_an_interviewer_back_to_their_candidates(web, engine):
    with Session(engine) as s:
        member = _account(s, "Ila Interviewer", "INTERVIEWER")
    _sign_in(web, member)
    page = web.get("/hr/openings").text
    assert "whose interview panel it sits on" in page and "of its school" not in page
    assert 'href="/interview">Back to my candidates' in page and "Back to the openings" not in page


def test_the_number_boxes_ignore_the_mouse_wheel():
    script = (Path(__file__).resolve().parents[1] / "backend" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert '"wheel"' in script and 'box.type === "number"' in script and "box.blur()" in script


# --- the merit list names a candidate HR uploaded (M18) ---------------------------------------------------------------


def test_the_merit_list_names_a_candidate_hr_uploaded(client, engine, tmp_path):
    from backend.rules_seed import seed_rules
    from tests.test_backend_round import _interviewed

    with Session(engine) as s:
        seed_rules(s)
        s.commit()
        opening, (a, b), _ = _interviewed(s, tmp_path)
        a.applicant_name = None  # as for a resume HR uploaded: the name is only in the candidate's record
        s.get(CandidatePersonalDetails, a.candidate_id).full_name = "Uma Uploaded"
        s.commit()
        opening_id = opening.opening_id
    page = client.get(f"/hr/openings/{opening_id}/interviews").text
    assert "Uma Uploaded" in page


# --- HR records the category after the decision (M16) ----------------------------------------------------------------


def test_hr_records_a_category_after_the_decision_and_it_is_kept_with_who_and_when(session, tmp_path):
    from backend import gate2

    a = _assessed(session, tmp_path)
    a.category, a.differently_abled = None, None
    with pytest.raises(gate1.ReviewError):  # before the decision, the form answers are entered at the check
        gate1.record_answers(session, a, {"category": "SC"}, "user:hr")
    gate2.approve(session, a)
    assert gate1.answers_open_after_decision(session, a)
    with pytest.raises(gate1.ReviewError) as bad:
        gate1.record_answers(session, a, {"category": "Martian"}, "user:hr")
    assert "category" in bad.value.errors
    with pytest.raises(gate1.ReviewError):
        gate1.record_answers(session, a, {"category": ""}, "user:hr")  # nothing chosen: nothing changes
    assert gate1.record_answers(session, a, {"category": "SC", "differently_abled": "no"}, "user:hr") == [
        "category", "differently_abled"]
    assert a.category == "SC" and a.differently_abled is False
    assert session.get(CandidatePersonalDetails, a.candidate_id).category == "SC"
    edits = session.scalars(select(ReviewEdit).where(ReviewEdit.application_id == a.application_id)
                            .order_by(ReviewEdit.edit_id)).all()
    assert [(e.field, e.action, e.old_value, e.new_value, e.actor) for e in edits[-2:]] == [
        ("category", "ENTERED", None, "SC", "user:hr"), ("differently_abled", "ENTERED", None, "no", "user:hr")]
    assert not gate1.answers_left_open(session, a, ["category"])  # the assessment did not turn on it
    # A recorded category was used by the assessment: correcting it goes through reopening the decision.
    with pytest.raises(gate1.ReviewError) as corrected:
        gate1.record_answers(session, a, {"category": "OBC-NCL"}, "user:hr")
    assert "Reopen this decision" in corrected.value.errors["category"] and a.category == "SC"
    # The state is for the record only: it can be entered and corrected.
    gate1.record_answers(session, a, {"state": "Goa"}, "user:hr")
    gate1.record_answers(session, a, {"state": "Kerala"}, "user:hr")
    assert a.applicant_state == "Kerala"
    assert session.scalars(select(ReviewEdit).order_by(ReviewEdit.edit_id.desc()).limit(1)).one().action == "CORRECTED"


def test_the_category_cannot_change_once_a_result_is_recorded(session, tmp_path):
    _, a, _, _ = _selected_with_offer(session, tmp_path)
    assert not gate1.answers_open_after_decision(session, a)
    with pytest.raises(gate1.ReviewError, match="before the interview result"):
        gate1.record_answers(session, a, {"category": "ST"}, "user:hr")


def test_the_application_page_offers_the_form_and_records_through_it(client, engine, tmp_path):
    from backend import gate2
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        s.commit()
        a = _assessed(s, tmp_path)
        a.category = None
        gate2.approve(s, a)
        s.commit()
        application_id = a.application_id
    page = client.get(f"/hr/applications/{application_id}").text
    assert f'action="/hr/applications/{application_id}/answers"' in page
    told = client.post(f"/hr/applications/{application_id}/answers", data={"category": "EWS"}, follow_redirects=True)
    assert "Recorded: category." in told.text
    with Session(engine) as s:
        from backend.models import Application
        assert s.get(Application, application_id).category == "EWS"


# --- the offer and result letters (M19-M20, M16) -----------------------------------------------------------------------


def test_the_offer_letter_waits_for_the_result_letter(session, tmp_path):
    _, a, _, _ = _selected_with_offer(session, tmp_path)
    offer_letter = emails.active_draft(session, a.application_id, emails.OFFER)
    result_letter = emails.active_draft(session, a.application_id, emails.RESULT)
    assert "result letter first" in emails.problem_with(offer_letter)

    class Box:
        def __init__(self):
            self.sent = []

        def send(self, to, subject, body):
            self.sent.append(subject)

    box = Box()
    counts = emails.approve_and_send(session, [offer_letter, result_letter], transport=box, actor="user:hr")
    assert counts["skipped"] == 0 and result_letter.status == "SENT" and offer_letter.status == "SENT"
    assert "offer of appointment" in box.sent[-1]  # the result went first, so the offer was not held back


def test_a_changed_offer_after_one_went_keeps_the_result_locked_and_says_it_replaces_it(session, tmp_path):
    _, a, _, _ = _selected_with_offer(session, tmp_path)  # the result letter not sent, as in testing: only the offer locks
    first = emails.active_draft(session, a.application_id, emails.OFFER)
    _sent(first)
    soon = date.today()
    offers.make(session, a, joining=soon + timedelta(days=30), answer_by=soon + timedelta(days=10), report_to="the Dean",
                pay_level="Level 10", notes="", actor="user:hr")
    changed = emails.active_draft(session, a.application_id, emails.OFFER)
    assert changed.draft_id != first.draft_id and changed.status == "DRAFT"
    assert "This offer replaces the one we sent you on" in changed.body
    assert "offer of appointment" in interviews.result_problem(session, a, states.WAITLISTED)
    view = applicant.view(session, a)
    assert view["headline"] == "Offer being revised" and "being revised" in view["text"] and not view.get("can_answer_offer")
    with pytest.raises(offers.OfferError):
        offers.answer(session, a, True)
    _sent(changed)
    assert applicant.view(session, a).get("can_answer_offer")


def test_an_offer_sent_before_its_result_letter_still_shows_to_the_candidate(session, tmp_path):
    _, a, _, _ = _selected_with_offer(session, tmp_path)
    _sent(emails.active_draft(session, a.application_id, emails.OFFER))  # as happened in testing, before this was refused
    view = applicant.view(session, a)
    assert view["headline"] == "Offer of appointment" and view.get("can_answer_offer")


def test_a_row_whose_letter_has_no_address_says_so(engine):
    from types import SimpleNamespace

    from backend import web
    from backend.models import EmailDraft

    letter = EmailDraft(kind=emails.RESULT, status="DRAFT", to_address=None, subject="Result", body="Dear candidate")
    row = {"a": SimpleNamespace(status=states.SELECTED), "interview": None, "result": None, "offer": None,
           "invitation": None, "letter": letter, "offer_letter": None}
    assert web._next_step(row) == ("No email address: add one", "red")


# --- the Interviews tab, redesigned with the user (2026-12-04, after M12-M15) ------------------------------------------


def test_rows_are_grouped_by_who_acts_and_open_on_the_form_their_next_step_needs():
    from types import SimpleNamespace

    from backend import web

    assert web._who_acts("Record the result") == "you" and web._who_acts("No email address: add one") == "you"
    assert web._who_acts("Waiting for marks") == "others" and web._who_acts("Waiting for the answer") == "others"
    assert web._who_acts("Offer accepted") == "done" and web._who_acts("Done") == "done"

    def row(next_step, **kw):
        return {"a": SimpleNamespace(status=kw.pop("status", states.INTERVIEW_SCHEDULED)), "offer": None,
                "next": (next_step, ""), "can_schedule": False, "can_absent": False, "results": [], **kw}

    absent = row("Absent: arrange again or record", can_schedule=True, results=[states.NOT_SELECTED])
    web._row_forms(absent, can_edit=True, can_approve=True)
    assert absent["primary"] == ["schedule", "result"] and absent["more"] == []
    to_mark = row("Waiting for marks", can_absent=True, can_schedule=False)
    web._row_forms(to_mark, can_edit=True, can_approve=True)
    assert to_mark["primary"] == [] and to_mark["more"] == ["absent"]
    selected = row("Waiting for the answer", status=states.SELECTED, results=[])
    web._row_forms(selected, can_edit=True, can_approve=True, refused_form="offer")  # a refused form stays open
    assert selected["primary"] == ["offer"]
    viewer = row("Record the result", results=[states.SELECTED])
    web._row_forms(viewer, can_edit=False, can_approve=False)
    assert viewer["primary"] == [] and viewer["more"] == []


def test_an_absent_candidate_shows_no_past_invitation_and_no_word_on_why_selected_is_missing(client, engine, tmp_path):
    from backend import gate2
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        s.commit()
        a = _assessed(s, tmp_path)
        gate2.approve(s, a)
        interviews.schedule(s, a, datetime.now() + timedelta(days=2), "IN_PERSON", "Room 1", "user:hr")
        interviews.current_interview(s, a.application_id).scheduled_at = datetime.now(timezone.utc) - timedelta(hours=2)
        interviews.mark_absent(s, a, "user:hr")
        missed = interviews.current_interview(s, a.application_id).scheduled_at
        s.commit()
        opening_id, app_id = a.opening_id, a.application_id
    page = client.get(f"/hr/openings/{opening_id}/interviews").text
    row = page.split(f'id="app-{app_id}"')[1].split("</details>")[0]
    assert "Absent: arrange again or record" in row
    # a new interview, not the missed one moved: no "Move", and no missed time to start from (rechecks, 2026-12-05)
    assert "<h3>Arrange the interview again</h3>" in row and "Move the interview" not in row
    assert missed.strftime("%Y-%m-%dT%H:%M") not in row
    assert "<h3>Record the result</h3>" in row and "Selected is not offered" not in row
    assert 'l-title">Invitation<' not in row  # the invitation to the missed interview can no longer go


def test_finished_candidates_are_folded_under_done(client, engine, tmp_path):
    from backend.rules_seed import seed_rules
    from tests.test_backend_round import _interviewed

    with Session(engine) as s:
        seed_rules(s)
        s.commit()
        opening, (a, b), _ = _interviewed(s, tmp_path)
        interviews.record_result(s, b, states.NOT_SELECTED, "", "user:hr")
        _sent(emails.active_draft(s, b.application_id, emails.RESULT))
        s.commit()
        opening_id, done_id = opening.opening_id, b.application_id
    page = client.get(f"/hr/openings/{opening_id}/interviews").text
    done = page.split('<details class="cand-group" id="group-done">')[1]
    assert "Done (1)" in done and f'id="app-{done_id}"' in done
    assert "Needs you (1)" in page


def test_signing_in_checks_the_page_by_its_own_route_pattern(web, engine):
    from tests.test_backend_intake import _opening

    with Session(engine) as s:
        opening_id = _opening(s).opening_id
        viewer = _account(s, "Vani Viewer", "SCHOOL_HR", grants=[("SCH-008", None, "VIEW")])
    edit = web.post("/login", data={"email": viewer.email, "password": PASSWORD, "next": f"/hr/openings/{opening_id}/edit"},
                    follow_redirects=False)
    assert edit.headers["location"] == "/"  # a view-only account may not open the edit page
    page = web.get(f"/login?next=/hr/openings/{opening_id}", follow_redirects=False)
    assert page.headers["location"] == f"/hr/openings/{opening_id}"
