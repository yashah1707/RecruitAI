"""Gap review 2026-11-25, the shortcomings found by the end-to-end check: interview clashes, posts and reserved posts,
the panel's schedule by email, the marking scheme as a setting, one letter on its own page, the Schools page search.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from backend import emails, gate2, interviews, messages, states
from backend.models import EmailDraft, JobOpening
from tests.test_backend_access import _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _other_person, session  # noqa: F401
from tests.test_backend_intake import _storage  # noqa: F401

LATER = (datetime.now(timezone.utc) + timedelta(days=3)).replace(tzinfo=None, second=0, microsecond=0)
GOOD = {"subject": "25", "teaching": "20", "research": "15", "communication": "15"}


def _short_listed(session, tmp_path, opening_id=None, category=None, **fields):
    a = _assessed(session, tmp_path, _other_person(), **fields)
    if opening_id is not None:
        a.opening_id = opening_id
    if category is not None:
        a.category = category
    gate2.approve(session, a)
    session.commit()
    return a


def _marked(session, a, member):
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 1", "user:hr")
    interviews.current_interview(session, a.application_id).scheduled_at = datetime.now(timezone.utc) - timedelta(hours=1)
    interviews.enter_marks(session, a, member.user_id, GOOD)


# --- clashes -------------------------------------------------------------------------------


def test_interviews_of_one_opening_or_one_panel_member_may_not_overlap(session, tmp_path):
    a = _short_listed(session, tmp_path)
    b = _short_listed(session, tmp_path, opening_id=a.opening_id)
    other = _short_listed(session, tmp_path)  # another opening
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 1", "user:hr", minutes="45")
    with pytest.raises(interviews.InterviewError, match=f"overlap the interview of {a.reference}.*same opening"):
        interviews.schedule(session, b, LATER + timedelta(minutes=30), "IN_PERSON", "Room 1", "user:hr")
    interviews.schedule(session, b, LATER + timedelta(minutes=45), "IN_PERSON", "Room 1", "user:hr")  # starts as a ends
    interviews.schedule(session, other, LATER, "IN_PERSON", "Room 9", "user:hr")  # another opening, no one in common
    member = _account(session, "Indu Interviewer", "INTERVIEWER")
    interviews.add_to_panel(session, a.opening, member.user_id, "user:hr")
    interviews.add_to_panel(session, other.opening, member.user_id, "user:hr")
    with pytest.raises(interviews.InterviewError, match="Indu Interviewer also sits on the panel"):
        interviews.schedule(session, other, LATER + timedelta(minutes=10), "IN_PERSON", "Room 9", "user:hr")
    interviews.schedule(session, a, LATER + timedelta(hours=5), "IN_PERSON", "Room 1", "user:hr")  # moving one's own is fine
    with pytest.raises(interviews.InterviewError, match="length"):
        interviews.schedule(session, a, LATER + timedelta(hours=8), "IN_PERSON", "Room 1", "user:hr", minutes="2")


# --- posts and reserved posts ------------------------------------------------------------------


def test_selection_keeps_to_the_posts_and_leaves_room_for_reserved_ones(session, tmp_path):
    first = _short_listed(session, tmp_path, category="General")
    opening = first.opening
    opening.posts, opening.reserved_posts = 2, {"SC": 1}
    second = _short_listed(session, tmp_path, opening_id=opening.opening_id, category="General")
    sc = _short_listed(session, tmp_path, opening_id=opening.opening_id, category="SC")
    unknown = _short_listed(session, tmp_path, opening_id=opening.opening_id)
    unknown.category = None
    member = _account(session, "Indu Interviewer", "INTERVIEWER")
    interviews.add_to_panel(session, opening, member.user_id, "user:hr")
    for x, slot in ((first, 0), (second, 1), (sc, 2), (unknown, 3)):
        interviews.schedule(session, x, LATER + timedelta(hours=slot), "IN_PERSON", "Room 1", "user:hr")
        interviews.current_interview(session, x.application_id).scheduled_at = datetime.now(timezone.utc) - timedelta(hours=5 - slot)
        interviews.enter_marks(session, x, member.user_id, GOOD)
    interviews.record_result(session, first, states.SELECTED, "", "user:hr")
    with pytest.raises(interviews.InterviewError, match="reserved for 1 SC are not yet filled"):
        interviews.record_result(session, second, states.SELECTED, "", "user:hr")
    with pytest.raises(interviews.InterviewError, match="category is not recorded"):
        interviews.record_result(session, unknown, states.SELECTED, "", "user:hr")
    interviews.record_result(session, sc, states.SELECTED, "", "user:hr")
    assert interviews.posts_summary(session, opening) == {"posts": 2, "selected": 2, "reserved": [("SC", 1, 1)]}
    with pytest.raises(interviews.InterviewError, match="All 2 post"):
        interviews.record_result(session, second, states.SELECTED, "", "user:hr")
    interviews.record_result(session, second, states.WAITLISTED, "", "user:hr")  # waitlisting takes no post


# --- the panel's schedule by email -----------------------------------------------------------------


class _Outbox:
    def __init__(self):
        self.sent = []

    def send(self, to_address, subject, body):
        self.sent.append((to_address, subject, body))


def test_each_panel_member_is_sent_their_interviews_to_come(session, tmp_path):
    a = _short_listed(session, tmp_path)
    b = _short_listed(session, tmp_path, opening_id=a.opening_id)
    one, two = _account(session, "Indu Interviewer", "INTERVIEWER"), _account(session, "Iqbal Interviewer", "INTERVIEWER")
    for m in (one, two):
        interviews.add_to_panel(session, a.opening, m.user_id, "user:hr")
    with pytest.raises(interviews.InterviewError, match="No mail server"):
        interviews.send_panel_schedules(session, a.opening)
    outbox = _Outbox()
    assert interviews.send_panel_schedules(session, a.opening, outbox) == {"sent": 0, "failed": 0, "none": 2}
    interviews.schedule(session, a, LATER, "IN_PERSON", "Room 1", "user:hr")
    interviews.schedule(session, b, LATER + timedelta(hours=1), "ONLINE", "https://meet.example.org/q", "user:hr")
    assert interviews.send_panel_schedules(session, a.opening, outbox) == {"sent": 2, "failed": 0, "none": 0}
    to, subject, body = outbox.sent[0]
    assert to == one.email and subject == "Your interview schedule"
    assert body.index(a.reference) < body.index(b.reference) and "https://meet.example.org/q" in body and "30 min" in body


# --- the marking scheme ----------------------------------------------------------------------------


def test_the_marking_scheme_is_a_setting_and_an_opening_keeps_the_one_it_was_marked_on(session, tmp_path):
    assert [c[1] for c in interviews.university_scheme(session)] == ["Subject knowledge", "Teaching ability", "Research", "Communication"]
    for rows, words in (([("", "")], "at least one"), ([("A", "0")], "1 to 100"), ([("A", "50"), ("a", "50")], "twice"),
                        ([("A", "5")], "between 10")):
        with pytest.raises(interviews.InterviewError, match=words):
            interviews.set_university_scheme(session, rows)
    a = _short_listed(session, tmp_path)
    member = _account(session, "Indu Interviewer", "INTERVIEWER")
    interviews.add_to_panel(session, a.opening, member.user_id, "user:hr")
    _marked(session, a, member)
    kept = a.opening.marking_scheme
    assert [c[1] for c in kept] == ["Subject knowledge", "Teaching ability", "Research", "Communication"]
    new = interviews.set_university_scheme(session, [("Subject", "40"), ("Demonstration lecture", "40"), ("Interview", "20"), ("", "")])
    assert [c[1:] for c in new] == [["Subject", 40], ["Demonstration lecture", 40], ["Interview", 20]]
    assert interviews.scheme_for(session, a.opening) == kept  # the marked opening keeps its scheme
    b = _short_listed(session, tmp_path)  # a new opening: the new scheme
    assert [c[1] for c in interviews.scheme_for(session, b.opening)] == ["Subject", "Demonstration lecture", "Interview"]
    interviews.add_to_panel(session, b.opening, member.user_id, "user:hr")
    interviews.schedule(session, b, LATER, "IN_PERSON", "Room 1", "user:hr")
    interviews.current_interview(session, b.application_id).scheduled_at = datetime.now(timezone.utc) - timedelta(hours=1)
    keys = [c[0] for c in interviews.scheme_for(session, b.opening)]
    row = interviews.enter_marks(session, b, member.user_id, dict(zip(keys, ("35", "30", "15"))))
    assert row.total == 80 and interviews.max_total(b.opening.marking_scheme) == 100


# --- the pages -------------------------------------------------------------------------------------


def test_one_letter_is_opened_changed_and_discarded_on_its_own_page(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _short_listed(s, tmp_path)
        b = _short_listed(s, tmp_path, opening_id=a.opening_id)
        drafts = messages.draft_for_group(s, [a.opening_id], "SHORTLISTED", "Hello", "Dear {name},\n\nPlease bring your originals, thank you.")
        s.commit()
        mine = next(d for d in drafts if d.application_id == a.application_id).draft_id
        theirs = next(d for d in drafts if d.application_id == b.application_id).draft_id
    page = client.get(f"/hr/letters/{mine}").text
    assert "Message to" in page and "Please bring your originals" in page and 'action="/hr/letters/' in page
    assert f'href="/hr/letters/{mine}?back=' in client.get("/hr/letters?kind=MESSAGE").text
    saved = client.post(f"/hr/letters/{mine}", data={"do": "save", "to_address": "person@example.org", "subject": "Hello",
                                                     "body": "Dear Candidate,\n\nPlease bring your originals and two photographs."}).text
    assert "Saved." in saved and "two photographs" in saved
    with Session(engine) as s:
        assert "two photographs" in s.get(EmailDraft, mine).body and "two photographs" not in s.get(EmailDraft, theirs).body
    assert "Discarded." in client.post(f"/hr/letters/{mine}", data={"do": "discard"}).text
    assert client.get("/hr/letters/99999").status_code == 404


def test_another_schools_letter_is_not_found(web, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _short_listed(s, tmp_path)
        draft_id = emails.active_draft(s, a.application_id).draft_id
        outsider = _account(s, "Omar Outside", "SCHOOL_HR", [("SCH-008", None, "APPROVE")])
        viewer = _account(s, "Vani Viewer", "SCHOOL_HR", [(a.school_id, None, "VIEW")])
    _sign_in(web, outsider)
    assert web.get(f"/hr/letters/{draft_id}").status_code == 404
    _sign_in(web, viewer)
    page = web.get(f"/hr/letters/{draft_id}").text
    assert "Save changes" not in page and a.reference in page  # may read, not change


def test_the_interviews_page_shows_posts_lengths_and_the_panel_email_button_and_the_criteria_page_the_scheme(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _short_listed(s, tmp_path)
        s.get(JobOpening, a.opening_id).posts = 3
        member = _account(s, "Indu Interviewer", "INTERVIEWER")
        interviews.add_to_panel(s, a.opening, member.user_id, "user:hr")
        interviews.schedule(s, a, LATER, "IN_PERSON", "Room 1", "user:hr", minutes="40")
        s.commit()
        opening_id = a.opening_id
    page = client.get(f"/hr/openings/{opening_id}/interviews").text
    assert "0 of 3 post(s) filled" in page and "40 min" in page and "Email the panel their schedule" in page
    assert "Not sent. No mail server is configured" in client.post(f"/hr/openings/{opening_id}/panel/email").text
    criteria = client.get("/hr/policy").text
    assert "Interview marking scheme" in criteria and 'value="Teaching ability"' in criteria
    refused = client.post("/hr/policy/marking", data={"label": ["Only one"], "most": ["5"]}).text
    assert "Not saved. The marks of all the criteria together" in refused and 'value="Only one"' in refused
    assert "Marking scheme saved." in client.post("/hr/policy/marking", data={"label": ["Subject", "Lecture"], "most": ["60", "40"]}).text
    schools = client.get("/admin/schools").text
    assert 'id="school-search"' in schools and 'data-search="mit school of computing' in schools


def test_the_interviews_page_says_why_selected_is_not_offered(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _short_listed(s, tmp_path, category="General")
        s.get(JobOpening, a.opening_id).posts = 1
        b = _short_listed(s, tmp_path, opening_id=a.opening_id, category="General")
        member = _account(s, "Indu Interviewer", "INTERVIEWER")
        interviews.add_to_panel(s, a.opening, member.user_id, "user:hr")
        for x, slot in ((a, 0), (b, 1)):
            interviews.schedule(s, x, LATER + timedelta(hours=slot), "IN_PERSON", "Room 1", "user:hr")
            interviews.current_interview(s, x.application_id).scheduled_at = datetime.now(timezone.utc) - timedelta(hours=3 - slot)
            interviews.enter_marks(s, x, member.user_id, GOOD)
        interviews.record_result(s, a, states.SELECTED, "", "user:hr")
        s.commit()
        opening_id = a.opening_id
    page = client.get(f"/hr/openings/{opening_id}/interviews").text
    assert "Selected is not offered: All 1 post(s) of" in page
