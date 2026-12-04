"""Gap review 2026-11-25, sending to many candidates: a message to a group, letters by kind and across openings,
and arranging several interviews at once. Every email still waits for a person's approval.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import emails, gate2, interviews, messages, states
from backend.models import Application, EmailDraft
from tests.test_backend_access import _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _no_net, _other_person, session  # noqa: F401
from tests.test_backend_intake import _storage  # noqa: F401

LATER = (datetime.now(timezone.utc) + timedelta(days=3)).replace(tzinfo=None, second=0, microsecond=0)
BODY = "Dear {name},\n\nAbout your application {reference} for the post of {post} at {school}: please bring your originals."


def _short_listed(session, tmp_path, opening_id=None, **opening_fields):
    a = _assessed(session, tmp_path, _other_person(), **opening_fields)
    if opening_id is not None:
        a.opening_id = opening_id
    gate2.approve(session, a)
    session.commit()
    return a


# --- a message to a group --------------------------------------------------------------


def test_a_group_message_is_one_personal_draft_per_candidate_in_the_group(session, tmp_path):
    first = _short_listed(session, tmp_path)
    second = _short_listed(session, tmp_path, opening_id=first.opening_id)
    refused = _assessed(session, tmp_path, _no_net())
    refused.opening_id = first.opening_id
    gate2.approve(session, refused)  # decided, not short-listed
    other_opening = _short_listed(session, tmp_path)  # short-listed, but in another opening

    drafts = messages.draft_for_group(session, [first.opening_id], "SHORTLISTED", "Documents for {reference}", BODY)
    assert sorted(d.application_id for d in drafts) == sorted([first.application_id, second.application_id])
    letter = next(d for d in drafts if d.application_id == first.application_id)
    assert letter.kind == emails.MESSAGE and letter.status == "DRAFT"  # waits for a person, like every letter
    assert first.reference in letter.subject and first.reference in letter.body and "{" not in letter.body
    assert "Assistant Professor" in letter.body and first.school.name in letter.body
    assert [d.application_id for d in messages.draft_for_group(session, [first.opening_id], "NOT_SHORTLISTED", "Outcome", BODY)] \
        == [refused.application_id]
    both = messages.draft_for_group(session, [first.opening_id, other_opening.opening_id], "SHORTLISTED", "Hello", BODY)
    assert other_opening.application_id in [d.application_id for d in both]  # several openings at once


def test_a_group_message_is_refused_with_no_one_in_it_or_a_short_text(session, tmp_path):
    a = _short_listed(session, tmp_path)
    for group, subject, body, words in (("SELECTED", "Hi", BODY, "No candidate"), ("SHORTLISTED", "", BODY, "subject"),
                                        ("SHORTLISTED", "Hi", "Too short.", "between 40"), ("NOBODY", "Hi", BODY, "Choose who")):
        with pytest.raises(messages.MessageError, match=words):
            messages.draft_for_group(session, [a.opening_id], group, subject, body)
    with pytest.raises(messages.MessageError, match="at least one opening"):
        messages.draft_for_group(session, [], "ALL", "Hi", BODY)


def test_withdrawn_candidates_are_left_out(session, tmp_path):
    from backend import gate1

    a = _short_listed(session, tmp_path)
    b = _short_listed(session, tmp_path, opening_id=a.opening_id)
    gate1.withdraw(session, b)
    assert [d.application_id for d in messages.draft_for_group(session, [a.opening_id], "ALL", "Hello", BODY)] == [a.application_id]


# --- arranging several interviews at once ----------------------------------------------------


def test_several_interviews_are_arranged_one_slot_after_another_or_none_is(session, tmp_path):
    a = _short_listed(session, tmp_path)
    b = _short_listed(session, tmp_path, opening_id=a.opening_id)
    refused = _assessed(session, tmp_path, _no_net())
    refused.opening_id = a.opening_id
    gate2.approve(session, refused)
    session.commit()
    with pytest.raises(interviews.InterviewError, match=refused.reference):
        interviews.schedule_many(session, [a, refused], LATER, "30", "IN_PERSON", "Room 1", "user:hr")
    session.rollback()
    assert interviews.current_interview(session, a.application_id) is None  # all or nothing (the caller rolls back)
    for minutes in ("0", "300", "half"):
        with pytest.raises(interviews.InterviewError, match="length"):
            interviews.schedule_many(session, [a], LATER, minutes, "IN_PERSON", "Room 1", "user:hr")
    made = interviews.schedule_many(session, [a, b], LATER, "45", "IN_PERSON", "Room 1", "user:hr")
    assert interviews.as_utc(made[1].scheduled_at) - interviews.as_utc(made[0].scheduled_at) == timedelta(minutes=45)
    assert all(emails.active_draft(session, x.application_id, emails.INVITATION).status == "DRAFT" for x in (a, b))


# --- the pages --------------------------------------------------------------------------------


def test_the_pages_draft_a_group_message_filter_by_kind_and_send_the_ticked_in_one_go(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _short_listed(s, tmp_path)
        b = _short_listed(s, tmp_path, opening_id=a.opening_id)
        opening_id, ids = a.opening_id, [a.application_id, b.application_id]

    form = client.get(f"/hr/messages/new?opening_id={opening_id}").text
    assert f'value="{opening_id}" checked' in form and "Short-listed at screening" in form and "{name}" in form
    refused = client.post("/hr/messages", data={"opening_id": str(opening_id), "group": "SELECTED", "subject": "Hello", "body": BODY})
    assert "Not drafted. No candidate in the openings chosen is in that group." in refused.text and "please bring your originals" in refused.text
    page = client.post("/hr/messages", data={"opening_id": str(opening_id), "group": "SHORTLISTED", "subject": "Documents", "body": BODY}).text
    assert "2 message(s) drafted" in page and "Documents" in page and "Decision" not in page.split('id="letters"')[1]

    letters = client.get(f"/hr/openings/{opening_id}/emails?kind=MESSAGE").text
    assert letters.count('name="draft_id"') == 2 and "Message <span" in letters  # only messages listed
    assert client.get(f"/hr/openings/{opening_id}/emails").text.count('name="draft_id"') == 4  # with the 2 decision letters

    with Session(engine) as s:
        message_ids = [str(d.draft_id) for d in s.scalars(select(EmailDraft).where(EmailDraft.kind == emails.MESSAGE))]
    done = client.post("/hr/letters", data={"draft_id": message_ids, "kind": "MESSAGE", "do": "approve"}).text
    assert "2 approved and waiting, because no mail server is configured" in done
    with Session(engine) as s:
        assert {d.status for d in s.scalars(select(EmailDraft).where(EmailDraft.kind == emails.MESSAGE))} == {"APPROVED"}
        decisions = [str(d.draft_id) for d in s.scalars(select(EmailDraft).where(EmailDraft.kind == emails.DECISION))]
    gone = client.post("/hr/letters", data={"draft_id": decisions, "do": "discard"}).text
    assert "2 letter(s) discarded" in gone
    assert all(s == "DISCARDED" for s in Session(engine).scalars(select(EmailDraft.status).where(EmailDraft.kind == emails.DECISION)))

    with Session(engine) as s:
        assert [s.get(Application, i).status for i in ids] == [states.HR_APPROVED, states.HR_APPROVED]
    many = client.post(f"/hr/openings/{opening_id}/interviews/schedule-many",
                       data={"application_id": [str(i) for i in ids], "start": LATER.strftime("%Y-%m-%dT%H:%M"),
                             "minutes": "30", "mode": "ONLINE", "place": "https://meet.example.org/x"}).text
    assert "2 interview(s) arranged" in many
    bad = client.post(f"/hr/openings/{opening_id}/interviews/schedule-many",
                      data={"application_id": [str(ids[0])], "start": "", "minutes": "30", "mode": "ONLINE", "place": "x"}).text
    assert "None arranged." in bad


def test_an_account_sends_only_where_it_may_approve(web, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _short_listed(s, tmp_path)
        school, draft_id = a.school_id, emails.active_draft(s, a.application_id).draft_id
        editor = _account(s, "Esha Editor", "SCHOOL_HR", [(school, None, "VIEW_EDIT")])
        outsider = _account(s, "Omar Outside", "SCHOOL_HR", [("SCH-008", None, "APPROVE")])
    _sign_in(web, editor)
    page = web.get("/hr/letters").text
    assert a.reference in page and "Approve and send" not in page and "Approve the ticked" not in page
    web.post("/hr/letters", data={"draft_id": str(draft_id), "do": "approve"})
    _sign_in(web, outsider)
    assert a.reference not in web.get("/hr/letters").text  # another school's letters are not listed
    web.post("/hr/letters", data={"draft_id": str(draft_id), "do": "approve"})
    with Session(engine) as s:
        assert s.get(EmailDraft, draft_id).status == "DRAFT"  # neither could approve it


# --- candidates ticked one by one ----------------------------------------------------------------


def test_a_message_goes_to_exactly_the_candidates_ticked_across_openings(session, tmp_path):
    from backend import gate1

    a = _short_listed(session, tmp_path)
    b = _short_listed(session, tmp_path, opening_id=a.opening_id)
    elsewhere = _short_listed(session, tmp_path)
    gone = _short_listed(session, tmp_path, opening_id=a.opening_id)
    gate1.withdraw(session, gone)
    mine = [a.opening_id, elsewhere.opening_id]
    picked = {a.application_id, elsewhere.application_id, gone.application_id}
    drafts = messages.draft_for_group(session, mine, messages.PICKED, "Hello", BODY, picked)
    assert sorted(d.application_id for d in drafts) == sorted([a.application_id, elsewhere.application_id])  # not b, not withdrawn
    assert b.application_id not in [d.application_id for d in drafts]
    with pytest.raises(messages.MessageError, match="Tick at least one"):
        messages.draft_for_group(session, mine, messages.PICKED, "Hello", BODY, set())
    with pytest.raises(messages.MessageError, match="not in an opening you may change"):
        messages.draft_for_group(session, [a.opening_id], messages.PICKED, "Hello", BODY, {elsewhere.application_id})


def test_write_to_this_candidate_opens_the_form_with_them_ticked(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _short_listed(s, tmp_path)
        b = _short_listed(s, tmp_path, opening_id=a.opening_id)
        app_id, other_id = a.application_id, b.application_id
    record = client.get(f"/hr/applications/{app_id}").text
    assert f'href="/hr/messages/new?application_id={app_id}"' in record and "Write to this candidate" in record
    form = client.get(f"/hr/messages/new?application_id={app_id}").text
    assert f'value="{app_id}" aria-label="Write to APP-{app_id:06d}" checked' in form
    assert f'value="{other_id}" aria-label="Write to APP-{other_id:06d}" >' in form  # listed, not ticked
    assert 'name="how" value="pick" checked' in form  # the "Candidates I pick" tab
    done = client.post("/hr/messages", data={"group": "PICKED", "application_id": str(app_id), "subject": "Hello", "body": BODY}).text
    assert "1 message(s) drafted" in done
    refused = client.post("/hr/messages", data={"group": "PICKED", "subject": "Hello", "body": BODY}).text
    assert "Not drafted. Tick at least one candidate." in refused


# --- after testing part K (2026-12-02): a clearer page, and asking everyone without the form's answers -------------


def test_write_to_candidates_offers_two_ways_and_each_row_says_its_groups(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _short_listed(s, tmp_path)
        b = _short_listed(s, tmp_path, opening_id=a.opening_id)
        opening_id, ids = a.opening_id, [a.application_id, b.application_id]
    form = client.get(f"/hr/messages/new?opening_id={opening_id}").text
    assert 'name="how" value="group" checked' in form and 'name="how" value="pick" ' in form
    assert 'data-shown-when="how" data-shown-for="group"' in form and 'data-shown-when="how" data-shown-for="pick"' in form
    assert 'value="PICKED"' not in form  # picking is its own tab, not a group
    row = form.split(f'value="{ids[0]}" aria-label')[0].rsplit("<tr", 1)[1]
    assert f'data-opening="{opening_id}"' in row and "SHORTLISTED" in row.split('data-groups="')[1].split('"')[0]
    assert 'data-insert="{name}"' in form and "data-group-count" in form
    # Two dropdowns (2026-12-02): the openings as a tick-list dropdown, the group as a plain one.
    assert '<details class="multi" data-multi>' in form and '<select name="group">' in form
    assert 'value="SHORTLISTED" >' in form and 'type="radio" name="group"' not in form
    assert f'data-multi-words>OPN-' in form  # the one opening ticked is named on the closed dropdown
    # "A group": what is ticked in the other tab does not count.
    done = client.post("/hr/messages", data={"how": "group", "opening_id": str(opening_id), "group": "SHORTLISTED",
                                             "application_id": str(ids[0]), "subject": "Hello", "body": BODY}).text
    assert "2 message(s) drafted" in done
    # "Candidates I pick": the group chosen before does not count.
    done = client.post("/hr/messages", data={"how": "pick", "opening_id": str(opening_id), "group": "SHORTLISTED",
                                             "application_id": str(ids[0]), "subject": "Hello", "body": BODY}).text
    assert "1 message(s) drafted" in done
    refused = client.post("/hr/messages", data={"how": "group", "opening_id": str(opening_id), "subject": "Hello",
                                                "body": BODY}).text
    assert "Not drafted. Choose who the message is for." in refused


def test_everyone_without_the_forms_answers_is_asked_at_once(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        a = _short_listed(s, tmp_path)  # read from a resume, with no form answers
        b = _short_listed(s, tmp_path, opening_id=a.opening_id)
        opening_id = a.opening_id
    page = client.get(f"/hr/openings/{opening_id}").text
    assert "2 candidates came without the form" in page and "Ask them all for their details" in page
    done = client.post(f"/hr/openings/{opening_id}/ask-details").text
    assert "2 request(s) for details drafted, one per candidate" in done
    with Session(engine) as s:
        requests = s.scalars(select(EmailDraft).where(EmailDraft.kind == emails.REQUEST)).all()
        assert len(requests) == 2 and all(d.status == "DRAFT" for d in requests)
    again = client.post(f"/hr/openings/{opening_id}/ask-details").text
    assert "Nobody to ask" in again and "Ask them all for their details" not in again
