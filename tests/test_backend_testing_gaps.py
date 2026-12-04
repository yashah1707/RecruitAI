"""Gaps found in the user's manual testing, parts B to E (2026-11-29): the Schools page lists departments one line
each, with Rename opening the name in place, and the candidates' form opens from HR pages in a new tab.

Made-up data only.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from tests.test_backend_foundation import client, engine, session  # noqa: F401
from tests.test_backend_intake import _department, _opening, _storage  # noqa: F401

_counter = iter(range(1, 10_000))


def test_a_department_is_one_line_with_rename_and_close_and_renaming_still_works(client, engine):
    with Session(engine) as s:
        dept = _department(s, "SCH-008", "Test Dept")
        s.commit()
    page = client.get("/admin/schools").text
    assert '<table class="table">' not in page.split('id="school-SCH-008"')[1].split("</details>")[0]
    line = re.search(r'<li>\s*<span class="name">Test Dept.*?</li>', page, re.S).group(0)
    assert f'data-rename="#rename-{dept}"' in line and f'id="rename-{dept}"' in line
    assert f'action="/admin/departments/{dept}/close"' in line and "Cancel" in line
    r = client.post(f"/admin/departments/{dept}/rename", data={"name": "Test Department"}, follow_redirects=True)
    assert r.status_code == 200 and '<span class="name">Test Department' in r.text


def test_the_application_form_opens_in_a_new_tab_from_hr_pages(client, session):
    opening = _opening(session)
    session.commit()
    head = client.get(f"/hr/openings/{opening.opening_id}").text
    assert re.search(rf'href="/apply/{opening.opening_id}" target="_blank" rel="noopener"', head)
    listing = client.get("/hr/openings").text
    assert re.search(rf'href="/apply/{opening.opening_id}" target="_blank" rel="noopener"', listing)


# --- part F (2026-11-29): applying ---------------------------------------------------------------------------


def _apply(client, opening_id, **kw):
    from tests.test_backend_intake import DOCX, _data, _files
    from tests.test_backend_foundation import _docx

    return client.post(f"/apply/{opening_id}", data=_data(**kw), files=_files(("cv.docx", _docx(), DOCX)))


def test_applying_twice_is_answered_plainly_without_the_form_or_the_reference(client, session):
    opening = _opening(session)
    session.commit()
    first = _apply(client, opening.opening_id)
    assert "Application received" in first.text
    reference = re.search(r"APP-\d{6}", first.text).group(0)
    again = _apply(client, opening.opening_id, phone="")  # another mistake too: still nothing to correct
    page = again.text
    assert again.url.path == f"/apply/{opening.opening_id}/already"
    assert "You have already applied" in page and "no need to apply again" in page
    assert reference not in page and "sample.exampleton@example.org" not in page
    assert 'name="full_name"' not in page and "Please correct the highlighted fields" not in page
    assert "Send my link again" not in page  # no mail set up in the tests: the button is not offered
    assert "You have already applied" in client.get(f"/apply/{opening.opening_id}/already").text  # refreshing is harmless


def test_the_link_is_sent_again_only_to_the_address_on_the_application(client, session, monkeypatch):
    from tests.test_backend_accounts import _mail

    sent = _mail(monkeypatch)
    opening = _opening(session)
    session.commit()
    _apply(client, opening.opening_id)
    page = _apply(client, opening.opening_id, email="SAMPLE.Exampleton@example.org").text
    token = re.search(r'name="token" value="([^"]+)"', page).group(1)
    before = len(sent)
    done = client.post(f"/apply/{opening.opening_id}/already/link", data={"token": token})
    assert "the link is on its way to the email address on your application" in done.text
    links = [m for m in sent[before:] if "your link" in m[1]]
    # Test mode keeps candidate mail away from candidates: it goes to the test address, never to the applicant.
    assert len(links) == 1 and links[0][0] == "catch-all@example.org"
    again = client.post(f"/apply/{opening.opening_id}/already/link", data={"token": token})  # the button works once
    assert len([m for m in sent if "your link" in m[1]]) == 1 and again.status_code == 200


def test_a_pursuing_phd_is_its_own_answer_and_agrees_with_a_reading_of_registered():
    from types import SimpleNamespace

    from backend import crosscheck, form_details
    from tests.test_backend_intake import FORM_DETAILS

    record, errors = form_details.parse({**FORM_DETAILS, "phd_status": "PURSUING"})
    assert errors == {} and record["phd_status"] == "PURSUING" and "phd" not in record["education"]
    a = SimpleNamespace(form_details=record, extracted=SimpleNamespace(
        phd_status="REGISTERED", phd_award_date=None, net_set_status=None, marks_pct=None, cgpa=None,
        masters_award_date=None, teaching_years=None))
    assert not any(s.startswith("Ph.D.") for s in crosscheck.differences(a))
    a.extracted.phd_status = "COMPLETED"
    assert "Ph.D.: the form says pursuing a Ph.D.; the resume reading says awarded." in crosscheck.differences(a)


# --- before part G (2026-11-30): no teaching experience is 0, not a question ---------------------------------------


def _read(session, tmp_path, experience, form=None):
    from backend.reader_service import read_application
    from llm.providers.fake_provider import FakeProvider
    from tests.test_backend_foundation import _application, _clean_result

    r = _clean_result()
    r.teaching_years_raw.value = r.teaching_years_raw.evidence = None  # no total stated
    r.teaching_years_raw.confidence = 0.0
    r.experience = experience
    r.email = f"person{next(_counter)}@example.org"  # each its own person, not a possible duplicate
    a = _application(session, tmp_path, category="General", differently_abled=False, form_details=form)
    read_application(session, a, FakeProvider(script=[r]))
    return a


def _years(session, a):
    from backend.engine.experience import service_years
    from backend.engine.facts import build_facts

    return service_years(build_facts(session, a), ("TEACHING",))


def test_a_resume_with_no_teaching_post_is_counted_as_0_without_asking(session, tmp_path):
    a = _read(session, tmp_path, [])  # an HR upload or a form: the resume lists no post at all
    assert a.extracted.review_reasons == [] and a.status != "PENDING_REVIEW"
    assert (_years(session, a).low, _years(session, a).high) == (0, 0)


def test_a_form_listing_no_post_answers_an_undated_teaching_post_read_from_the_resume(session, tmp_path):
    from llm.interface import ExperienceEntry

    # Seen in testing (APP-000011): "Teaching Assistant" read off the resume without dates; the form lists no post.
    ta = [ExperienceEntry(designation="Teaching Assistant", institution="Placeholder Institute", kind="TEACHING")]
    a = _read(session, tmp_path, ta, form={"experience": []})
    assert a.extracted.review_reasons == []
    assert (_years(session, a).low, _years(session, a).high) == (0, 0)
    # Without the form's word (an HR upload), an undated teaching post is still asked about.
    b = _read(session, tmp_path, ta)
    assert b.extracted.review_reasons == ["teaching_years_raw:missing_required"]
    # A form that lists posts has said nothing about this one: still asked.
    c = _read(session, tmp_path, ta, form={"experience": [{"institution": "X", "post": "Y", "from": "2020-01",
                                                            "to": None, "current": True}]})
    assert c.extracted.review_reasons == ["teaching_years_raw:missing_required"]


def test_the_application_page_says_why_teaching_counts_as_0(client, engine, tmp_path):
    from llm.interface import ExperienceEntry

    ta = [ExperienceEntry(designation="Teaching Assistant", institution="Placeholder Institute", kind="TEACHING")]
    with Session(engine) as s:
        none_at_all = _read(s, tmp_path, []).application_id
        form_none = _read(s, tmp_path, ta, form={"experience": []}).application_id
        s.commit()
    assert "No teaching posts found in the resume: counted as 0" in client.get(f"/hr/applications/{none_at_all}").text
    assert "The application form lists no post held: counted as 0" in client.get(f"/hr/applications/{form_none}").text


# --- parts G and H (2026-11-30): a way back; the posts editor's dates; "No form answers" -------------------------


def _back(page):
    m = re.search(r'<a class="back" href="([^"]+)">.*?Back to ([^<]+)</a>', page, re.S)
    return m and (m.group(1), m.group(2).strip())


def test_every_page_below_home_has_a_way_back_named_for_where_it_goes(client, session):
    opening = _opening(session)
    session.commit()
    o = opening.opening_id
    assert _back(client.get(f"/hr/openings/{o}").text) == ("/hr/openings", "the openings")
    for sub in ("edit", "settings", "interviews"):
        assert _back(client.get(f"/hr/openings/{o}/{sub}").text) == (f"/hr/openings/{o}", opening.reference), sub
    for path in ("/hr/openings", "/admin/schools", "/admin/users", "/hr/policy", "/hr/reports", "/hr/inbox"):
        assert _back(client.get(path).text) == ("/", "Home"), path
    assert _back(client.get("/").text) is None  # Home itself has none
    assert _back(client.get(f"/apply/{o}").text) == ("/apply", "all openings")
    assert _back(client.get("/apply").text) is None


def test_an_application_goes_back_to_its_opening_and_its_posts_show_whole_dates(client, engine, tmp_path):
    from llm.interface import ExperienceEntry

    ta = [ExperienceEntry(designation="Assistant Professor", institution="Placeholder College", kind="TEACHING",
                          start="2019-07-15")]
    with Session(engine) as s:
        a = _read(s, tmp_path, ta)
        app_id = a.application_id
        s.commit()
    page = client.get(f"/hr/applications/{app_id}").text
    assert _back(page)[0].startswith("/hr/openings")  # its opening, or the openings when it has none
    assert page.count('class="date-box"') == 4 and 'placeholder="DD-MM-YYYY"' in page
    assert "or posts, ." not in page


def test_the_refusal_page_offers_to_go_back(client):
    page = client.get("/no-such-page").text
    assert "data-go-back" in page and "Go back" in page


# --- part I (2026-12-01): the same email is the same person; one application per opening --------------------------


def test_one_person_in_two_openings_is_one_candidate_and_each_application_names_the_other(client, engine):
    from backend import intake, jobs
    from backend.models import Application
    from llm.providers.fake_provider import FakeProvider
    from sqlalchemy import select
    from tests.test_backend_foundation import _clean_result, _docx

    with Session(engine) as s:
        one, two = _opening(s), _opening(s)
        intake.hr_upload(s, one, [("a.docx", _docx())])
        intake.hr_upload(s, two, [("b.docx", _docx() + b" ")])  # another file, the same person
        s.commit()
        jobs.run_due_jobs(s, FakeProvider(script=[_clean_result(), _clean_result()]))
        s.commit()
        first, second = s.scalars(select(Application).order_by(Application.application_id)).all()
        ids, refs = (first.application_id, second.application_id), (one.reference, two.reference)
        assert first.candidate_id == second.candidate_id and second.possible_duplicate_candidate_id is None
        assert second.status not in ("PENDING_REVIEW", "WITHDRAWN")
    page = client.get(f"/hr/applications/{ids[1]}").text
    assert "Also applied for" in page and f'href="/hr/applications/{ids[0]}">{refs[0]}</a>' in page
    assert "Is this the same person?" not in page and "Possible duplicate" not in page
    assert f'href="/hr/applications/{ids[1]}">{refs[1]}</a>' in client.get(f"/hr/applications/{ids[0]}").text


def test_the_application_head_keeps_its_buttons_inside_it(client, engine, tmp_path):
    # Seen in testing (2026-12-01): an extra closing tag put "Open the resume" outside the page's head.
    with Session(engine) as s:
        app_id = _read(s, tmp_path, []).application_id
        s.commit()
    page = client.get(f"/hr/applications/{app_id}").text
    import html.parser

    class Depth(html.parser.HTMLParser):
        depth, found_at = 0, None

        def handle_starttag(self, tag, attrs):
            if tag == "div":
                self.depth += 1

        def handle_endtag(self, tag):
            if tag == "div":
                self.depth -= 1

        def handle_data(self, data):
            if "Open the resume" in data and self.found_at is None:
                self.found_at = self.depth

    p = Depth()
    p.feed('<div class="record sticky">' + page.split('<div class="record sticky">')[1])
    assert p.found_at == 2  # inside .record, inside .actions


# --- part L (2026-12-04): the candidate's own page --------------------------------------------------------------


def _two_industry_posts():
    from llm.interface import ExperienceEntry

    return [ExperienceEntry(designation="Lead Operations Officer", institution="Placeholder Services", kind="INDUSTRY",
                            start="2023-06", end="PRESENT"),
            ExperienceEntry(designation="Trainee Engineer", institution="Placeholder Ventures", kind="INDUSTRY",
                            start="2021-08", end="2023-05")]


def _same_posts_on_the_form(**more):
    from backend import form_details
    from tests.test_backend_intake import FORM_DETAILS

    posts = {"exp1_institution": "Placeholder Services", "exp1_post": "Lead Operations Officer", "exp1_from": "2023-06",
             "exp1_current": "yes", "exp2_institution": "Placeholder Ventures", "exp2_post": "Trainee Engineer",
             "exp2_from": "2021-08", "exp2_to": "2023-05"}
    raw = {k: v for k, v in FORM_DETAILS.items() if not k.startswith("exp")}
    record, errors = form_details.parse({**raw, **posts, **more})
    assert errors == {}
    return record


def test_industry_posts_on_the_form_and_the_resume_are_not_a_difference(session, tmp_path):
    # Seen in L3 (APP-000006): two industry posts on both sides were flagged against "0 years of teaching".
    from backend import crosscheck

    a = _read(session, tmp_path, _two_industry_posts())
    a.form_details = _same_posts_on_the_form()
    assert not any(s.startswith("Experience") for s in crosscheck.differences(a))
    a.form_details = _same_posts_on_the_form(exp3_institution="Placeholder College", exp3_post="Lecturer",
                                             exp3_from="2010-01", exp3_to="2015-12")  # six more years than the resume
    said = [s for s in crosscheck.differences(a) if s.startswith("Experience")]
    assert len(said) == 1 and "the posts read from the resume come to" in said[0] and "teaching" not in said[0]


def test_the_details_form_opens_filled_in_from_the_resume(client, engine, tmp_path):
    from backend import applicant
    from backend.reader_service import read_application
    from llm.providers.fake_provider import FakeProvider
    from tests.test_backend_foundation import _application, _clean_result

    r = _clean_result()
    r.experience = _two_industry_posts()
    r.email = f"person{next(_counter)}@example.org"
    with Session(engine) as s:
        a = _application(s, tmp_path, resume_source="HR_UPLOAD")
        read_application(s, a, FakeProvider(script=[r]))
        applicant.ask_for_details(s, a, "http://127.0.0.1:8000")
        code = applicant.token(s, a)
        s.commit()
    page = client.get(f"/my/{code}").text
    assert "We have filled in what we read from your resume" in page
    for name, value in (("pg_degree", "M.Sc."), ("pg_subject", "Physics"), ("pg_institution", "Synthetic University"),
                        ("pg_year", "2015"), ("pg_marks", "68.4"), ("ug_degree", "B.Sc."), ("ug_marks", "71"),
                        ("exp1_post", "Lead Operations Officer"), ("exp1_from", "2023-06"),
                        ("exp2_post", "Trainee Engineer"), ("exp2_from", "2021-08"), ("exp2_to", "2023-05")):
        assert re.search(rf'name="{name}" value="{re.escape(value)}"', page), name
    assert re.search(r'name="exp1_current" value="yes"\s+checked', page)
    assert re.search(r'<option value="PERCENT"\s+selected', page)
    assert not re.search(r'name="phd_status" value="NONE"\s+checked', page)  # no Ph.D. read is not "No Ph.D."


def test_hr_sees_who_withdrew_an_application_and_when(client, engine, tmp_path):
    from backend import applicant, gate1

    with Session(engine) as s:
        mine, theirs = _read(s, tmp_path, []), _read(s, tmp_path, [])
        applicant.withdraw(s, mine)
        gate1.withdraw(s, theirs, "user:hr")
        s.commit()
        ids = mine.application_id, theirs.application_id
    page = client.get(f"/hr/applications/{ids[0]}").text
    assert "Withdrawn by the candidate" in page and "On their own page" in page and 'id="log"' in page
    assert "Withdrawn by HR" in client.get(f"/hr/applications/{ids[1]}").text


# --- part M: in test mode staff mail goes to the test address too (the user's rule, 2026-12-04) -----------------


def test_in_test_mode_staff_mail_goes_only_to_the_test_address(monkeypatch):
    from backend import emails, settings

    sent = []

    class Server:
        def send(self, to_address, subject, body):
            sent.append((to_address, subject, body))

    monkeypatch.setattr(emails, "SmtpTransport", Server)
    for name, value in (("SMTP_HOST", "mail.example.org"), ("SMTP_FROM", "hr@example.org"), ("EMAIL_REDIRECT_TO", "me@example.org")):
        monkeypatch.setattr(settings, name, value)
    assert emails.send_to_staff("panel.member@example.org", "Your interview schedule", "Dear member")
    assert sent[-1][0] == "me@example.org"
    assert sent[-1][1] == "[test copy; would go to panel.member@example.org] Your interview schedule"
    assert emails.staff_mail_goes_to("panel.member@example.org") == (
        "me@example.org (test mode: the copy meant for panel.member@example.org)")
    monkeypatch.setattr(settings, "EMAIL_REDIRECT_TO", "")
    assert emails.send_to_staff("panel.member@example.org", "Your interview schedule", "Dear member")
    assert sent[-1][:2] == ("panel.member@example.org", "Your interview schedule")
    assert emails.staff_mail_goes_to("panel.member@example.org") == "panel.member@example.org"


def test_the_panel_page_says_where_the_schedules_go_in_test_mode(client, engine, monkeypatch):
    from backend import emails, settings

    sent = []

    class Server:
        def send(self, to_address, subject, body):
            sent.append((to_address, subject, body))

    monkeypatch.setattr(emails, "SmtpTransport", Server)
    for name, value in (("SMTP_HOST", "mail.example.org"), ("SMTP_FROM", "hr@example.org"), ("EMAIL_REDIRECT_TO", "me@example.org")):
        monkeypatch.setattr(settings, name, value)
    with Session(engine) as s:
        from backend import interviews
        from tests.test_backend_access import _account
        opening = _opening(s)
        interviews.add_to_panel(s, opening, _account(s, "Indu Interviewer", "INTERVIEWER").user_id, "user:hr")
        s.commit()
        opening_id = opening.opening_id
    page = client.get(f"/hr/openings/{opening_id}/interviews").text
    assert "Test mode: each schedule goes to me@example.org, not to the panel member." in page
    from backend import interviews as interviews_module
    monkeypatch.setattr(interviews_module, "send_panel_schedules", lambda session, opening: {"sent": 1, "failed": 0, "none": 0})
    told = client.post(f"/hr/openings/{opening_id}/panel/email").text
    assert "sent their schedule, as test copies to me@example.org; no panel member received it." in told
