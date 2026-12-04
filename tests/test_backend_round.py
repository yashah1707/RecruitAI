"""Gap review 2026-11-26, finishing a hiring round: the merit list for the Selection Committee, the appointment letter
and the candidate's answer, results in the dashboard and Excel, the reports page, the printable record of an opening,
what the panel sees per opening, and asking a candidate for their details and documents.

Fake provider, synthetic data, no network. Runs on SQLite by default and on
PostgreSQL when TEST_DATABASE_URL is set.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from backend import emails, gate2, interviews, states
from tests.test_backend_access import _account, _sign_in, web  # noqa: F401
from tests.test_backend_foundation import client, engine, session as _plain_session  # noqa: F401
from tests.test_backend_gate2 import _assessed, _other_person, session  # noqa: F401
from tests.test_backend_intake import _storage  # noqa: F401

LATER = (datetime.now(timezone.utc) + timedelta(days=3)).replace(tzinfo=None, second=0, microsecond=0)


def _interviewed(session, tmp_path, n=2, marks=(("25", "20", "15", "15"), ("28", "22", "20", "15"))):
    """n short-listed candidates of one opening, interviewed and marked by one panel member. Returns (opening, apps, member)."""
    apps = []
    for i in range(n):
        a = _assessed(session, tmp_path, _other_person())
        if apps:
            a.opening_id = apps[0].opening_id
        gate2.approve(session, a)
        apps.append(a)
    session.commit()
    opening = apps[0].opening
    member = _account(session, f"Panel Member {id(apps)}", "INTERVIEWER")
    interviews.add_to_panel(session, opening, member.user_id, "user:hr")
    for i, a in enumerate(apps):
        interviews.schedule(session, a, LATER + timedelta(hours=i), "IN_PERSON", "Room 1", "user:hr")
        interviews.current_interview(session, a.application_id).scheduled_at = datetime.now(timezone.utc) - timedelta(hours=5 - i)
        interviews.enter_marks(session, a, member.user_id, dict(zip(("subject", "teaching", "research", "communication"), marks[i % len(marks)])))
    session.commit()
    return opening, apps, member


# --- the merit list for the Selection Committee -------------------------------------------------


def test_the_merit_list_page_and_excel_carry_every_mark_and_room_to_sign(client, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        opening, apps, member = _interviewed(s, tmp_path)
        opening_id, refs, member_name = opening.opening_id, [a.reference for a in apps], member.name
    page = client.get(f"/hr/openings/{opening_id}/merit").text
    assert "Print or save as PDF" in page and "Signed by the Selection Committee" in page and member_name in page
    assert page.index(refs[1]) < page.index(refs[0])  # 85 above 75
    book = load_workbook(BytesIO(client.get(f"/hr/openings/{opening_id}/merit.xlsx").content))
    ws = book["merit_list"]
    header = [c.value for c in ws[4]]
    assert header[:4] == ["Rank", "Reference", "Name", "Category"] and f"{member_name}: total" in header and "Average" in header
    first = [c.value for c in ws[5]]
    assert first[0] == 1 and first[1] == refs[1] and 85 in first
    assert "For the Selection Committee" in client.get(f"/hr/openings/{opening_id}/interviews").text


# --- the offer of appointment ----------------------------------------------------------------------


def _sent(draft):
    draft.status, draft.sent_at = "SENT", datetime.now(timezone.utc)


def test_an_offer_is_made_only_to_the_selected_its_letter_goes_and_the_candidate_answers(session, tmp_path):
    from datetime import date

    from backend import applicant, offers

    opening, (a, b), _ = _interviewed(session, tmp_path)
    today = date.today()
    with pytest.raises(offers.OfferError, match="selected"):
        offers.make(session, a, joining=today + timedelta(days=20), answer_by=today + timedelta(days=7), report_to="Dean",
                    pay_level="Level 10", notes="", actor="user:hr")
    interviews.record_result(session, a, states.SELECTED, "", "user:hr")
    for kw, words in (({"answer_by": today - timedelta(days=1)}, "answer by"), ({"joining": today}, "on or after"),
                      ({"report_to": " "}, "where and to whom")):
        fields = {**dict(joining=today + timedelta(days=20), answer_by=today + timedelta(days=7), report_to="the Dean",
                         pay_level="Academic Level 10", notes="", actor="user:hr"), **kw}
        with pytest.raises(offers.OfferError, match=words):
            offers.make(session, a, **fields)
    offer = offers.make(session, a, joining=today + timedelta(days=20), answer_by=today + timedelta(days=7),
                        report_to="the Dean, at 10:00", pay_level="Academic Level 10", notes="Bring two photographs.",
                        actor="user:hr")
    letter = emails.active_draft(session, a.application_id, emails.OFFER)
    assert letter.status == "DRAFT" and "Academic Level 10" in letter.body and "Bring two photographs." in letter.body
    with pytest.raises(offers.OfferError, match="no offer"):
        offers.answer(session, a, True)  # the letter has not gone
    _sent(emails.active_draft(session, a.application_id, emails.RESULT))
    _sent(letter)
    shown = applicant.view(session, a)
    assert shown["headline"] == "Offer of appointment" and shown["can_answer_offer"] and shown["offer"] is offer
    with pytest.raises(offers.OfferError, match="has passed"):
        offers.answer(session, a, True, today=today + timedelta(days=8))
    offers.answer(session, a, False, "Taking another post")
    assert applicant.view(session, a)["headline"] == "Offer declined"
    with pytest.raises(offers.OfferError, match="already declined"):
        offers.answer(session, a, True)
    # the declined offer frees the post: with one post, another can now be selected
    opening.posts = 1
    interviews.record_result(session, b, states.SELECTED, "", "user:hr")
    assert b.status == states.SELECTED


def test_hr_makes_the_offer_and_the_candidate_accepts_through_the_pages(client, engine, tmp_path):
    from datetime import date

    from backend import applicant, offers
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        opening, (a, _), _ = _interviewed(s, tmp_path)
        interviews.record_result(s, a, states.SELECTED, "", "user:hr")
        _sent(emails.active_draft(s, a.application_id, emails.RESULT))
        s.commit()
        app_id, opening_id, code = a.application_id, opening.opening_id, applicant.token(s, a)
        s.commit()
    page = client.get(f"/hr/openings/{opening_id}/interviews").text
    assert "Make the offer of appointment" in page
    today = date.today()
    refused = client.post(f"/hr/applications/{app_id}/offer", data={"joining_date": str(today), "answer_by": str(today + timedelta(days=5)),
                                                                     "report_to": "the Dean", "pay_level": "Level 10"}).text
    assert "Not recorded. Give the date of joining, on or after the date to answer by." in refused
    done = client.post(f"/hr/applications/{app_id}/offer", data={"joining_date": str(today + timedelta(days=30)),
                                                                  "answer_by": str(today + timedelta(days=7)),
                                                                  "report_to": "the Dean", "pay_level": "Level 10"}).text
    assert "Offer recorded." in done and "Offer letter" in done
    with Session(engine) as s:
        _sent(emails.active_draft(s, app_id, emails.OFFER))
        s.commit()
    mine = client.get(f"/my/{code}").text
    assert "The offer of appointment" in mine and "I accept the offer" in mine
    assert "accept the offer" in client.post(f"/my/{code}/offer", data={"answer": "accept"}).text
    with Session(engine) as s:
        assert offers.current(s, app_id).reply == offers.ACCEPTED
    assert "Offer accepted" in client.get(f"/hr/openings/{opening_id}/interviews").text


# --- the dashboard, the Excel download, the reports page and the record of an opening ---------------------------


def test_the_dashboard_excel_reports_and_record_carry_the_interviews(client, engine, tmp_path):
    from datetime import date

    from backend import offers
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        opening, (a, b), _ = _interviewed(s, tmp_path)
        opening.posts, opening.reserved_posts = 2, {"SC": 1}
        a.category = "SC"
        interviews.record_result(s, a, states.SELECTED, "", "user:hr")
        interviews.record_result(s, b, states.WAITLISTED, "", "user:hr")
        offers.make(s, a, joining=date.today() + timedelta(days=30), answer_by=date.today() + timedelta(days=7),
                    report_to="the Dean", pay_level="Level 10", notes="", actor="user:hr")
        _sent(emails.active_draft(s, a.application_id, emails.OFFER))
        _sent(emails.active_draft(s, a.application_id, emails.RESULT))
        offers.answer(s, a, True)
        s.commit()
        opening_id, ref_a = opening.opening_id, a.reference

    dash = client.get("/hr/dashboard").text
    assert "After the interview" in dash and "Offers accepted" in dash
    book = load_workbook(BytesIO(client.get(f"/hr/openings/{opening_id}/export.xlsx").content))
    rows = [[c.value for c in r] for r in book["interviews"].iter_rows()]
    assert rows[0][:2] == ["reference", "name"] and "offer" in rows[0]
    by_ref = {r[0]: r for r in rows[1:]}
    assert by_ref[ref_a][rows[0].index("result")] == "Selected" and by_ref[ref_a][rows[0].index("offer")] == "accepted"

    reports = client.get("/hr/reports").text
    assert "Reserved posts" in reports and f"OPN-{opening_id:05d}" in reports and "1 of 2 post(s) filled" in reports
    assert "How long each stage takes" in reports and "Applied → screening decision" in reports
    record = client.get(f"/hr/openings/{opening_id}/record").text
    for needle in (ref_a, "Short-listed", "Selected", "Waitlisted", "Accepted", "Offer of appointment", "Print or save as PDF"):
        assert needle in record, needle
    assert "Full record" in client.get(f"/hr/openings/{opening_id}").text


def test_the_reservation_report_counts_holders_by_category(session, tmp_path):
    from backend import reports

    opening, (a, b), _ = _interviewed(session, tmp_path)
    opening.posts, opening.reserved_posts = 2, {"SC": 1}
    a.category, b.category = "General", "SC"
    interviews.record_result(session, a, states.SELECTED, "", "user:hr")
    (row,) = reports.reservation(session, [opening])
    assert row["selected"] == 1 and [(l["category"], l["reserved"], l["selected"]) for l in row["lines"]] == [("SC", 1, 0), ("Unreserved", 1, 1)]
    assert [l["category"] for l in row["short"]] == ["SC"]


# --- what the panel sees, per opening -------------------------------------------------------------------


def test_an_opening_may_set_what_its_panel_sees_over_the_universitys(session, tmp_path):
    from backend import views

    opening, (a, _), _ = _interviewed(session, tmp_path)
    university = views.interviewer_visibility(session)
    assert university["personal.contact"] is False and views.interviewer_visibility(session, opening) == university
    views.set_opening_visibility(opening, {"personal.contact", "qualifications.*"})
    own = views.interviewer_visibility(session, opening)
    assert own["personal.contact"] is True and own["qualifications.*"] is True and own["highlights.*"] is False
    assert views.interviewer_visibility(session)["personal.contact"] is False  # the university's is untouched
    views.set_opening_visibility(opening, None)
    assert views.interviewer_visibility(session, opening) == university


def test_only_the_university_administrator_sets_it_and_the_panel_sees_accordingly(web, engine, tmp_path):
    from backend.rules_seed import seed_rules

    with Session(engine) as s:
        seed_rules(s)
        opening, (a, _), member = _interviewed(s, tmp_path)
        opening_id, app_id = opening.opening_id, a.application_id
        admin = _account(s, "Una Admin", "UNIVERSITY_ADMIN")
        hr = _account(s, "Hari Hr", "HR_ADMIN")
        member.must_change_password = False
        s.commit()
        s.expire_on_commit = False
    _sign_in(web, hr)
    assert "Change it for this opening" not in web.get(f"/hr/openings/{opening_id}/interviews").text
    assert web.post(f"/admin/openings/{opening_id}/panel-view", data={"own": "yes", "shown": ["personal.contact"]}).status_code == 403
    _sign_in(web, admin)
    assert "Change it for this opening" in web.get(f"/hr/openings/{opening_id}/interviews").text
    page = web.post(f"/admin/openings/{opening_id}/panel-view", data={"own": "yes", "shown": ["personal.contact", "qualifications.*"]}).text
    assert "Saved." in page and "Set for this opening" in page
    _sign_in(web, member)
    record = web.get(f"/interview/applications/{app_id}").text
    assert "<dt>Email</dt>" in record  # contact details, allowed for this opening only


# --- asking a candidate for their details (no documents are taken: 2026-11-27) -----------------------------------------


def test_a_candidate_without_the_form_is_asked_and_gives_the_details(client, engine, tmp_path):
    from backend import applicant
    from backend.rules_seed import seed_rules
    from tests.test_backend_intake import FORM_DETAILS

    with Session(engine) as s:
        seed_rules(s)
        a = _assessed(s, tmp_path, _other_person())  # as if from an email: no statements
        a.resume_source, a.category = "EMAIL", "General"
        s.commit()
        app_id, code = a.application_id, applicant.token(s, a)
        s.commit()
    record = client.get(f"/hr/applications/{app_id}").text
    assert "Ask the candidate for their details" in record
    assert "Please give your details" not in client.get(f"/my/{code}").text  # not before HR asks
    done = client.post(f"/hr/applications/{app_id}/ask-details").text
    assert "The request is drafted on the Letters page" in done
    letters = client.get("/hr/letters?kind=REQUEST").text
    import re
    assert "Request for details" in letters
    assert f"/my/{code}" in client.get(re.search(r'href="(/hr/letters/\d+)\?', letters).group(1)).text  # the letter carries the link
    mine = client.get(f"/my/{code}").text
    assert "Please give your details" in mine and 'name="pg_institution"' in mine and 'type="file"' not in mine
    refused = client.post(f"/my/{code}/details", data={**FORM_DETAILS, "pg_year": "not a year"}).text
    assert "Nothing was saved" in refused and 'value="Synthetic University"' in refused
    done = client.post(f"/my/{code}/details", data=FORM_DETAILS).text
    assert "Your details have been added" in done and "Please give your details" not in done
    with Session(engine) as s:
        from backend.models import Application

        a = s.get(Application, app_id)
        assert a.form_details["education"]["pg"]["institution"] == "Synthetic University"
    assert "What the candidate stated on the form" in client.get(f"/hr/applications/{app_id}").text
