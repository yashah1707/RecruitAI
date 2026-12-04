"""The user's decision (2026-11-27): an application is assessed as soon as it is ready, not when someone presses Assess.

Ready means read cleanly, or read and then settled by a person (fields checked, the same-person question answered, a
correction saved), or set aside by a change (returned, reopened, moved, or its opening's rules or date changed). An
assessment costs nothing and decides nothing: HR still decides every application. A fault in it never undoes what
made the application ready; the Assess button on the opening's page stays for that.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from sqlalchemy import select

from backend import assessor_service, gate1, gate2, intake, jobs, states
from backend.models import EvaluationResult
from backend.reader_service import read_application
from llm.providers.fake_provider import FakeProvider
from tests.test_backend_foundation import _application, _clean_result, _docx, client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _no_net, _opening, _other_person, session  # noqa: F401
from tests.test_backend_intake import _storage  # noqa: F401


def _new(session, tmp_path, **opening):
    o = _opening(session, **{"school_id": "SCH-013", "discipline_group": "GENERAL", **opening})
    a = _application(session, tmp_path, category="General", differently_abled=False, study_leave_taken=False)
    a.opening_id, a.school_id, a.applied_designation = o.opening_id, o.school_id, o.designation
    return a


def _evaluations(session, a) -> list[str]:
    return [e.outcome for e in session.scalars(select(EvaluationResult).where(
        EvaluationResult.application_id == a.application_id).order_by(EvaluationResult.evaluation_id))]


def test_a_clean_reading_is_assessed_at_once_and_the_run_says_it_was_read(session, tmp_path):
    a = _new(session, tmp_path)
    read_application(session, a, FakeProvider(script=[_clean_result()]))
    assert a.status == states.SHORTLISTED and _evaluations(session, a) == ["SHORTLISTED"]
    assert gate2.final_decision(session, a) is None  # an assessment, not a decision: HR still decides

    b = intake.hr_upload(session, _opening(session, school_id="SCH-013", discipline_group="GENERAL"), [("cv2.docx", _docx() + b"x")])[0].application
    session.commit()
    ran = jobs.run_due_jobs(session, FakeProvider(script=[_other_person()]))
    assert b.status not in (states.RECEIVED, states.EXTRACTED) and jobs.summarise(ran) == "Read 1 application(s)."


def test_a_checked_field_a_correction_a_return_a_reopening_and_a_move_are_each_assessed_again_at_once(session, tmp_path):
    a = _assessed(session, tmp_path, _no_net())  # read and assessed: not eligible, no NET
    assert a.status == states.NOT_ELIGIBLE

    gate2.return_for_correction(session, a, ["net_set_status"])  # sent back: waits for the person, not assessed yet
    assert a.status == states.PENDING_REVIEW
    gate1.save_review(session, a, {"net_set_status": "NET"}, set())  # the correction saved: assessed at once
    assert a.status == states.SHORTLISTED and _evaluations(session, a) == ["NOT_ELIGIBLE", "SHORTLISTED"]

    gate2.return_for_reassessment(session, a)
    assert a.status == states.SHORTLISTED and len(_evaluations(session, a)) == 3

    gate2.approve(session, a)
    gate2.reopen_decision(session, a, "The NET certificate turned out to be for another person.")
    assert a.status == states.SHORTLISTED and len(_evaluations(session, a)) == 4 and gate2.final_decision(session, a) is None

    target = _opening(session, school_id="SCH-008", discipline_group="ENGINEERING_TECHNOLOGY")
    intake.move_application(session, a, target)
    latest = assessor_service.latest_evaluation(session, a.application_id)
    assert a.opening_id == target.opening_id and latest.details["rule_version"].startswith("AICTE")


def test_a_change_to_the_openings_rules_assesses_the_undecided_again_and_leaves_hrs_decisions(session, tmp_path):
    undecided = _assessed(session, tmp_path, None, school_id="SCH-008")
    decided = _assessed(session, tmp_path, _other_person(), school_id="SCH-008")
    decided.opening_id = undecided.opening_id
    gate2.approve(session, decided)
    counts = intake.update_opening(session, undecided.opening, discipline_group="ENGINEERING_TECHNOLOGY")
    assert counts == {"reassess": 1, "decided": 1}
    assert assessor_service.latest_evaluation(session, undecided.application_id).details["rule_version"].startswith("AICTE")
    assert decided.status == states.HR_APPROVED


def test_the_same_person_in_another_opening_is_joined_and_assessed_at_once(session, tmp_path):
    first = _assessed(session, tmp_path)
    second = _new(session, tmp_path)  # another opening
    read_application(session, second, FakeProvider(script=[_clean_result()]))  # the same email as the first
    assert second.candidate_id == first.candidate_id and second.status == states.SHORTLISTED
    assert gate1.duplicate_of(session, second) is None


def test_a_fault_in_the_assessment_never_undoes_the_reading_and_the_button_still_works(session, tmp_path, monkeypatch):
    a = _new(session, tmp_path)

    def broken(*args, **kwargs):
        raise RuntimeError("made-up fault")

    monkeypatch.setattr(assessor_service, "assess_application", broken)
    read_application(session, a, FakeProvider(script=[_clean_result()]))
    session.commit()
    assert a.status == states.EXTRACTED and a.extracted is not None and _evaluations(session, a) == []  # the reading stands
    monkeypatch.undo()
    assert assessor_service.assess_opening(session, a.opening_id) == {"SHORTLISTED": 1}  # the Assess button's work


def test_held_leaves_it_for_the_button(session, tmp_path):
    a = _new(session, tmp_path)
    with assessor_service.held():
        read_application(session, a, FakeProvider(script=[_clean_result()]))
    assert a.status == states.EXTRACTED and _evaluations(session, a) == []


def test_missing_form_answers_are_offered_until_hr_decides(client, engine, tmp_path):
    from sqlalchemy.orm import Session

    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        o = _opening(s, school_id="SCH-013", discipline_group="GENERAL")
        a = intake.hr_upload(s, o, [("cv.docx", _docx())])[0].application
        jobs.run_due_jobs(s, FakeProvider(script=[_clean_result()]))
        s.commit()
        app_id, status = a.application_id, a.status
    assert status not in (states.RECEIVED, states.EXTRACTED)  # an HR upload is read and assessed at once too
    page = client.get(f"/hr/applications/{app_id}").text
    assert "Form answers not yet entered" in page and "was assessed without them" in page
    assert f'action="/hr/applications/{app_id}/return"' in page  # entering them sends it back, then it is assessed again
