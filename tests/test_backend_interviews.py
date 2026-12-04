"""Gap review 2026-11-25, interviews: the panel, appointments, attendance, marks, the merit list and the result.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import emails, gate2, interviews, states
from backend.models import EmailDraft, Interview, JobOpening
from tests.test_backend_access import _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _no_net, _other_person, session  # noqa: F401
from tests.test_backend_intake import _storage  # noqa: F401

NOW = datetime.now(timezone.utc)
LATER = (NOW + timedelta(days=3)).replace(tzinfo=None, microsecond=0)  # as typed in the box: local time, no zone
GOOD = {"subject": "25", "teaching": "20", "research": "15", "communication": "15"}  # 75


def _short_listed(session, tmp_path, **opening_fields):
    a = _assessed(session, tmp_path, _other_person(), **opening_fields)
    gate2.approve(session, a)
    session.commit()
    return a


def _panel_member(session, opening_id, name="Indu Interviewer"):
    user = _account(session, name, "INTERVIEWER")
    interviews.add_to_panel(session, session.get(JobOpening, opening_id), user.user_id, "user:hr")
    session.commit()
    return user


def _begun(session, application):
    """Move the appointment into the past, as if the interview had begun."""
    interviews.current_interview(session, application.application_id).scheduled_at = NOW - timedelta(hours=1)
    session.commit()


# --- the panel ----------------------------------------------------------------------


def test_only_open_interviewer_accounts_join_a_panel_once(session, tmp_path):
    a = _short_listed(session, tmp_path)
    opening = a.opening
    hr = _account(session, "Hari Hr", "SCHOOL_HR")
    with pytest.raises(interviews.InterviewError, match="interviewer account"):
        interviews.add_to_panel(session, opening, hr.user_id, "user:hr")
    member = _panel_member(session, opening.opening_id)
    with pytest.raises(interviews.InterviewError, match="already on this panel"):
        interviews.add_to_panel(session, opening, member.user_id, "user:hr")
    interviews.remove_from_panel(session, opening, member.user_id)
    assert interviews.panel(session, opening.opening_id) == []


# --- scheduling -------------------------------------------------------------------------


def test_only_a_short_listed_candidate_gets_an_interview_at_a_time_to_come(session, tmp_path):
    refused = _assessed(session, tmp_path, _no_net())
    gate2.approve(session, refused)  # decided, but not short-listed
    with pytest.raises(interviews.InterviewError, match="short-listed"):
        interviews.schedule(session, refused, LATER, "IN_PERSON", "Room 1", "user:hr")
    a = _short_listed(session, tmp_path)
    for when, mode, place, words in ((None, "IN_PERSON", "Room 1", "date and time"),
                                     (NOW - timedelta(days=1), "IN_PERSON", "Room 1", "still to come"),
                                     (LATER, "BY_POST", "Room 1", "in person or online"), (LATER, "ONLINE", "  ", "meeting link")):
        with pytest.raises(interviews.InterviewError, match=words):
            interviews.schedule(session, a, when, mode, place, "user:hr")
    interview = interviews.schedule(session, a, LATER, "IN_PERSON", "Room 12, Main Building", "user:hr")
    assert a.status == states.INTERVIEW_SCHEDULED and interview.status == "SCHEDULED"
    letter = emails.active_draft(session, a.application_id, emails.INVITATION)
    assert letter.status == "DRAFT" and "Room 12, Main Building" in letter.body and LATER.strftime("%d-%m-%Y") in letter.body
    assert "Time: " + LATER.strftime("%H:%M") in letter.body  # the time as typed, in local time


def test_moving_an_interview_keeps_the_old_one_and_redrafts_the_invitation(session, tmp_path):
    a = _short_listed(session, tmp_path)
    first = interviews.schedule(session, a, LATER, "IN_PERSON", "Room 1", "user:hr")
    old_letter = emails.active_draft(session, a.application_id, emails.INVITATION)
    second = interviews.schedule(session, a, LATER + timedelta(days=1), "ONLINE", "https://meet.example.org/abc", "user:hr")
    assert first.status == "RESCHEDULED" and interviews.current_interview(session, a.application_id) is second
    assert old_letter.status == "DISCARDED"
    letter = emails.active_draft(session, a.application_id, emails.INVITATION)
    assert "rescheduled" in letter.subject and "https://meet.example.org/abc" in letter.body


# --- marks -----------------------------------------------------------------------------


def test_only_a_panel_member_marks_once_the_interview_has_begun_and_within_the_limits(session, tmp_path):
    a = _short_listed(session, tmp_path)
    member = _panel_member(session, a.opening_id)
    outsider = _account(session, "Other Interviewer", "INTERVIEWER")
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 1", "user:hr")
    with pytest.raises(interviews.InterviewError, match="once the interview has begun"):
        interviews.enter_marks(session, a, member.user_id, GOOD)
    _begun(session, a)
    with pytest.raises(interviews.InterviewError, match="member of this opening's panel"):
        interviews.enter_marks(session, a, outsider.user_id, GOOD)
    for bad in ({**GOOD, "subject": "31"}, {**GOOD, "teaching": "-1"}, {**GOOD, "research": ""}, {**GOOD, "communication": "7.5"}):
        with pytest.raises(interviews.InterviewError, match="whole number"):
            interviews.enter_marks(session, a, member.user_id, bad)
    row = interviews.enter_marks(session, a, member.user_id, GOOD, "Clear answers.")
    assert row.total == 75 and row.comments == "Clear answers."
    interviews.enter_marks(session, a, member.user_id, {**GOOD, "subject": "30"})  # changed, not added
    interview = interviews.current_interview(session, a.application_id)
    assert len(interview.marks) == 1 and interviews.average(interview) == 80
    with pytest.raises(interviews.InterviewError, match="cannot be moved"):
        interviews.schedule(session, a, LATER, "IN_PERSON", "Room 2", "user:hr")
    with pytest.raises(interviews.InterviewError, match="has entered marks"):
        interviews.remove_from_panel(session, a.opening, member.user_id)


def test_the_merit_list_runs_from_the_highest_average_and_equal_averages_share_a_rank(session, tmp_path):
    first = _short_listed(session, tmp_path)
    opening_id = first.opening_id
    others = []
    for _ in range(4):
        b = _assessed(session, tmp_path, _other_person())
        b.opening_id = opening_id
        gate2.approve(session, b)
        others.append(b)
    session.commit()
    one, two = _panel_member(session, opening_id), _panel_member(session, opening_id, "Second Interviewer")
    given = {first: (60, 60), others[0]: (70, 70), others[1]: (90, 70), others[2]: (85, 75)}  # averages 60, 70, 80, 80
    for a in [*given, others[3]]:
        interviews.schedule(session, a, LATER, "IN_PERSON", "Room 1", "user:hr")
        _begun(session, a)
    for a, (x, y) in given.items():
        for member, total in ((one, x), (two, y)):
            interviews.enter_marks(session, a, member.user_id, {"subject": str(min(total, 30)), "teaching": str(min(max(total - 30, 0), 25)),
                                                                "research": str(min(max(total - 55, 0), 25)), "communication": str(max(total - 80, 0))})
    interviews.mark_absent(session, others[3], "user:hr")
    rows = interviews.merit_list(session, session.get(JobOpening, opening_id))
    assert [(r["a"], r["average"], r["rank"]) for r in rows] == [
        (others[1], 80, 1), (others[2], 80, 1), (others[0], 70, 3), (first, 60, 4)]
    assert others[3] not in [r["a"] for r in rows]  # absent: not on the list
    from backend import gate1

    gate1.withdraw(session, others[1])
    assert others[1] not in [r["a"] for r in interviews.merit_list(session, session.get(JobOpening, opening_id))]


# --- attendance and the result -----------------------------------------------------------


def test_an_absent_candidate_is_rescheduled_or_not_selected_by_hr_never_automatically(session, tmp_path):
    a = _short_listed(session, tmp_path)
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 1", "user:hr")
    with pytest.raises(interviews.InterviewError, match="not taken place yet"):
        interviews.mark_absent(session, a, "user:hr")
    _begun(session, a)
    interviews.mark_absent(session, a, "user:hr")
    assert a.status == states.INTERVIEW_SCHEDULED and interviews.current_result(session, a.application_id) is None
    with pytest.raises(interviews.InterviewError, match="after the panel has entered marks"):
        interviews.record_result(session, a, states.SELECTED, "", "user:hr")
    row = interviews.record_result(session, a, states.NOT_SELECTED, "", "user:hr")
    assert row.reason == interviews.ABSENT_REASON and a.status == states.NOT_SELECTED
    letter = emails.active_draft(session, a.application_id, emails.RESULT)
    assert "did not attend" in letter.body and letter.status == "DRAFT"


def test_an_absent_candidate_can_be_given_a_new_interview(session, tmp_path):
    a = _short_listed(session, tmp_path)
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 1", "user:hr")
    _begun(session, a)
    interviews.mark_absent(session, a, "user:hr")
    again = interviews.schedule(session, a, LATER + timedelta(days=7), "IN_PERSON", "Room 1", "user:hr")
    assert again.status == "SCHEDULED" and interviews.current_interview(session, a.application_id) is again


def test_a_result_ends_the_panels_access_can_change_until_its_letter_goes_and_never_carries_marks(session, tmp_path):
    a = _short_listed(session, tmp_path)
    member = _panel_member(session, a.opening_id)
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 1", "user:hr")
    _begun(session, a)
    interviews.enter_marks(session, a, member.user_id, GOOD, "Strong on research methods.")
    assert interviews.interviewer_may_see(session, member.user_id, a)

    interviews.record_result(session, a, states.WAITLISTED, "Second choice", "user:hr")
    assert not interviews.interviewer_may_see(session, member.user_id, a)
    with pytest.raises(interviews.InterviewError, match="panel"):
        interviews.enter_marks(session, a, member.user_id, GOOD)
    waitlist = emails.active_draft(session, a.application_id, emails.RESULT)
    waitlist.status = "SENT"  # the waitlist letter went
    interviews.record_result(session, a, states.SELECTED, "", "user:hr")  # a waitlisted candidate may still be selected
    selected = emails.active_draft(session, a.application_id, emails.RESULT)
    assert "selected" in selected.body and "letter of appointment" in selected.body
    for private in ("75", "Strong on research", "Second choice"):
        assert private not in selected.body and private not in waitlist.body
    interviews.record_result(session, a, states.NOT_SELECTED, "", "user:hr")  # the selection letter has not gone: may change
    selected_again = interviews.record_result(session, a, states.SELECTED, "", "user:hr")
    emails.active_draft(session, a.application_id, emails.RESULT).status = "SENT"
    with pytest.raises(interviews.InterviewError, match="already been sent"):
        interviews.record_result(session, a, states.NOT_SELECTED, "", "user:hr")
    assert selected_again.result == states.SELECTED
    assert len(session.scalars(select(EmailDraft).where(EmailDraft.kind == emails.RESULT,
                                                        EmailDraft.status == "DISCARDED")).all()) == 2


# --- the pages ---------------------------------------------------------------------------


def test_hr_arranges_the_panel_marks_and_result_through_the_pages(web, engine, tmp_path):
    with Session(engine) as s:
        from backend.rules_seed import seed_rules

        seed_rules(s)
        a = _short_listed(s, tmp_path)
        app_id, opening_id, school = a.application_id, a.opening_id, a.school_id
        admin = _account(s, "Asha Admin", "UNIVERSITY_ADMIN")
        member = _account(s, "Indu Interviewer", "INTERVIEWER")
        editor = _account(s, "Esha Editor", "SCHOOL_HR", [(school, None, "VIEW_EDIT")])

    _sign_in(web, admin)
    page = web.get(f"/hr/openings/{opening_id}/interviews").text
    assert "No one yet." in page and "Indu Interviewer" in page and "Arrange the interview" in page
    assert "Added to the panel." in web.post(f"/hr/openings/{opening_id}/panel", data={"user_id": str(member.user_id)}).text
    refused = web.post(f"/hr/applications/{app_id}/interview", data={"when": "2001-01-01T10:00", "mode": "IN_PERSON", "place": "Room 4"}).text
    assert "Not arranged. The interview must be at a time still to come." in refused and 'value="Room 4"' in refused
    done = web.post(f"/hr/applications/{app_id}/interview",
                    data={"when": LATER.strftime("%Y-%m-%dT%H:%M"), "mode": "IN_PERSON", "place": "Room 4"}).text
    assert "Interview arranged." in done and "Invitation" in done and "Room 4" in done
    assert "interview letter" in web.get(f"/hr/openings/{opening_id}").text  # waiting for approval, named on the opening

    with Session(engine) as s:
        s.scalars(select(Interview).where(Interview.application_id == app_id)).one().scheduled_at = NOW - timedelta(hours=1)
        s.commit()
    _sign_in(web, member)
    assert f"APP-{app_id:06d}" in web.get("/interview").text
    record = web.get(f"/interview/applications/{app_id}").text
    assert "Save your marks" in record and "Subject knowledge" in record
    bad = web.post(f"/interview/applications/{app_id}/marks", data={**GOOD, "subject": "99", "comments": "Good"}).text
    assert "Not saved. Give Subject knowledge a whole number of marks from 0 to 30." in bad and ">Good</textarea>" in bad
    assert "Your marks are saved." in web.post(f"/interview/applications/{app_id}/marks", data={**GOOD, "comments": "Good"}).text
    assert web.get(f"/hr/openings/{opening_id}/interviews").status_code == 403  # the panel sees no HR page

    _sign_in(web, editor)  # may edit, not approve: cannot record the result
    assert web.post(f"/hr/applications/{app_id}/result", data={"result": "SELECTED"}).status_code == 403
    _sign_in(web, admin)
    page = web.get(f"/hr/openings/{opening_id}/interviews").text
    assert "75 / 100" in page and "1 of 1 panel member(s)" in page and "Good" in page
    assert "Result recorded." in web.post(f"/hr/applications/{app_id}/result", data={"result": "SELECTED", "reason": ""}).text

    _sign_in(web, member)
    assert f"APP-{app_id:06d}" not in web.get("/interview").text
    assert web.get(f"/interview/applications/{app_id}").status_code == 404


def test_an_invitation_not_yet_sent_is_dropped_once_the_result_is_recorded(session, tmp_path):
    a = _short_listed(session, tmp_path)
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 1", "user:hr")
    invitation = emails.active_draft(session, a.application_id, emails.INVITATION)
    interviews.record_result(session, a, states.NOT_SELECTED, "Post filled", "user:hr")
    assert invitation.status == "DISCARDED"
    assert emails.active_draft(session, a.application_id, emails.RESULT).status == "DRAFT"


def test_an_invitation_for_an_interview_gone_by_or_missed_cannot_be_approved_or_sent(session, tmp_path):
    a = _short_listed(session, tmp_path)
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 1", "user:hr")
    invitation = emails.active_draft(session, a.application_id, emails.INVITATION)
    assert emails.problem_with(invitation) is None
    emails.approve(session, invitation)
    _begun(session, a)  # the time has come and the letter never went
    assert "cannot be sent" in emails.problem_with(invitation)
    with pytest.raises(emails.DraftError, match="cannot be sent"):
        emails.send(session, invitation, transport=object())
    counts = emails.approve_and_send(session, [invitation])
    assert counts["skipped"] == 1 and invitation.status == "APPROVED" and invitation.sent_at is None
