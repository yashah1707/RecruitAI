# RecruitAI — Implementation Plan

The living plan for taking RecruitAI from the current Reader stage to the full
system described in *RecruitAI — The Academic Hiring Agent (Final, Part 1)*
and its data-model workbook. Section numbers below (§) refer to that document.

**This file is the single place the plan is tracked.** When scope, order or a
decision changes, this file is edited in the same commit and the change is
noted in the [Change log](#change-log).

- Last updated: 2026-11-26
- Current phase: **Phase 10 — Hardening and delivery** (the parts that need no hosting are built; deployment waits for the hosting decision)

## Status at a glance

| Phase | What it delivers | Status |
|---|---|---|
| 0 | Reader stage: resume to checked, structured fields; Excel export | Done |
| 1 | Foundation: FastAPI app, PostgreSQL schema, application states, audit trail | Done |
| 2 | Statutory rules as data: UGC thresholds and score tables with clause and page | Done, UGC and AICTE; transcription approved by the mentor (2026-11-14) |
| 3 | Intake: job openings, in-app application form, HR manual upload | Done |
| 4 | Reader aligned to the data model; extraction review (Gate 1) | Built; new fields' accuracy not yet measured |
| 5 | Assessor and Decision: the deterministic rule engine | Built; several readings await the mentor |
| 6 | HR dashboard: outcomes with reasons, approve or override (Gate 2) | Done |
| 7 | Reporting: digest, plain-language reasons, drafted emails (Gate 3) | Done; live rewording untried |
| 8 | More intake channels: email inbox, Google Forms | Built; inbox tried live once; form script untried |
| 9 | Logins, school-scoped access, views, highlights, policy layer, drives dashboard | Done; then every page redesigned for MIT ADT University (2026-10-11) |
| 10 | Hardening and delivery: encryption, deployment, manual, final report | In part: encrypted resumes and backups, backups, the log, README and user manual built; deployment on hold until the user names where it will be hosted |

## Principles carried from the design document

These hold for every phase. A change that breaks one needs an explicit decision
recorded below.

1. The model only reads and writes. It extracts fields and drafts prose. It
   never does arithmetic and never decides an outcome (§3.2).
2. Every decision is computed by deterministic Python against a versioned
   rules table, and carries a clause, a gazette page and a rule version (§5.2, §10.2).
3. School, department, designation, category and study leave come from the
   application form, never inferred from the resume (§8, §9.5).
4. The output is a shortlist for interview, not a ranking that selects (cl. 4.1 Note, §6.4).
5. A human approves at three gates: extraction review, outcome approval,
   communication approval. Nothing is sent automatically (§9.7).
6. Absent values stay null. Nothing the resume does not state is guessed.
7. No real candidate data in logs, tests, fixtures or commits.

## Technology (approved 2026-10-04)

| Layer | Choice |
|---|---|
| Language | Python throughout |
| Backend | FastAPI, Pydantic |
| Database | PostgreSQL, SQLAlchemy, Alembic migrations |
| Frontend | Server-rendered pages (Jinja + HTMX) |
| Background jobs | Scheduler with a job table in PostgreSQL (no Celery/Redis) |
| Workflow | Application state machine in the database (§9.3); LangGraph optional later |
| LLM | Gemini behind the existing `LLMProvider` interface; paid key before real candidate data |
| Dev tool | The Streamlit dashboard stays until the new screens replace it |

## Phase 0 — Reader stage (done)

- PDF/DOCX text extraction; scanned PDFs reported as unreadable, never sent to the model.
- Gemini structured extraction; every value grounded against the resume text.
- Retry with backoff and jitter, failure kinds, per-file result cache, retry-failed.
- Formatting layer: names, degrees, PhD status, dates (DD-MM-YYYY), durations, designations.
- Workbook: `candidates` plus nine detail sheets (ranking, education, publications,
  seminars_workshops, teaching_skills, experience, patents_awards_projects,
  guidance_memberships, contact_details).
- 482 automated tests on synthetic data.

Known gaps carried forward: one scanned resume unreadable (no OCR); teaching years
blank where the resume gives no total; some experience rows lack designation or dates.

## Phase 1 — Foundation (done)

Goal: a running web application with a database that everything later builds on.

- [x] `backend/` FastAPI app; the existing `llm/` and extraction code reused as a library.
- [x] SQLAlchemy models and an Alembic migration for §10.2: regulators, schools, departments,
      candidates, applications, extracted_data, evaluation_results, rule_versions,
      rubric_rules, state_transitions.
- [x] Models for §17: candidate_profile, personal_details, qualifications, experience,
      research_profile, publications, subjects_taught, skills, hobbies, highlights,
      institutions_master, recruitment_drives, job_openings.
- [x] Seed data: 21 schools with regulator, AICTE overlay and `is_hiring_unit`; 6 regulators.
- [x] Application state machine (§9.3); every transition written to `state_transitions`.
- [x] The Reader as a workflow step: its result is stored in the entity tables.
- [x] API: health, schools, create application, run Reader, read record, read audit trail.
- [x] Resume storage by content hash; logging without personal data; tests on a test database.
- [x] Real candidates' first names and institutions removed from the older tests.
- [x] PostgreSQL 16 installed on the development machine; migration applied and reference
      data seeded. `TEST_DATABASE_URL` runs the backend tests against a scratch
      PostgreSQL database.

Verified: 41 backend tests on SQLite and on PostgreSQL 16 (523 tests in total); a live run
of the API on PostgreSQL with the fake provider, covering EXTRACTED, PENDING_REVIEW, a
scanned file going to FAILED, a refused second read and refused bad input; and the
migration applied, checked for drift, downgraded and re-applied on PostgreSQL.

Running on PostgreSQL found one defect SQLite had hidden: a foreign key declared inside
`create_table` was skipped, leaving `candidate_profile.highest_qualification_id`
unconstrained. The migration now adds it explicitly. The review before commit also added:
text from the model is cut to its column length (PostgreSQL rejects over-long values that
SQLite accepts), the stored filename is reduced to its last path component, and the
Reader endpoint takes a row lock so two requests cannot read one application twice.

Known limits, by design at this phase: the API has no login (Phase 9) and must stay
bound to 127.0.0.1; every upload creates a new candidate (duplicate detection is Phase 3).

Differences from the design document, all recorded in `backend/models.py` and `backend/states.py`:

- A school has a primary regulator and an optional overlay, in place of the text "UGC + AICTE".
- Partly stated dates ("2014", "2021-05") are stored as stated, not padded to a full date.
- Four extra tables (events, achievements, guidance, memberships) hold lists the Reader
  extracts that the data model has no sheet for.
- Three extra state moves: NEEDS_JOB_MATCH (§16.1); PARSING back to RECEIVED when the
  model is unavailable, so a quota error is not recorded as an unreadable file; FAILED
  back to RECEIVED when a candidate re-uploads.
- The Reader runs when its endpoint is called. Running it in the background is Phase 3.
- Tables for users, access, policy rules and views are left to Phase 9.

## Phase 2 — Statutory rules as data (built; one item open)

Goal: every threshold and points table in the database, each with its citation.

- [x] Fetched the four UGC gazette PDFs listed in §1.2 and read the rules from them
      (principal Regulations pp. 57-61 and 105-109; 2nd, 3rd and 4th Amendments in full).
      Each instrument row records its source URL and the SHA-256 of the file read.
- [x] `rule_versions`: five instruments. The 1st Amendment, 2021 is recorded as deleted
      and not fetched. The 2025 draft is not loaded.
- [x] `rubric_rules` for Assistant Professor, Associate Professor, Professor, Senior Professor.
- [x] `relaxation_rules`: cl. 3.4 (reserved categories) and cl. 3.5 (pre-1991 Master's).
- [x] Appendix II Table 2 (Research Score): 52 rows, including the impact-factor list,
      authorship shares, the 30% cap and the three-categories condition.
- [x] Appendix II Tables 3A and 3B (short-listing score), with the 3rd Amendment's changes
      to S.No. 3 and Note D attributed to that amendment.
- [x] `docs/ugc_rules_transcription.md`: every loaded value with its page and a tick box,
      generated from the same data the system loads; a test fails if the two differ.
- [x] Read-only API: `/rules` and `/rules/score-tables/{table}`.
- [x] **A person checks the transcription sheet against the gazette** and signs it. The user reported on 2026-11-14 that the mentor approved it. The readings listed under Phase 5 that the Regulations leave open stand as built until he rules on them one by one.
- [x] **AICTE (Degree) Regulation, 2019** fetched from the AICTE website and loaded: Assistant
      Professor for ten discipline groups (cl. 5.1), Associate Professor and Professor
      (cl. 5.2), and the First Class and grade-point table (cl. 7.3). `rubric_rules` gained
      `discipline_group` and a structured `criteria` column for requirements the UGC
      columns cannot hold (which degree must be First Class, years after the Ph.D.,
      alternative routes).
- [x] `docs/UGC_Rules_Mentor_Review.docx`: the same values as a Word document for the mentor,
      with instructions, what is expected of the mentor, and a declaration to sign.
      Generated by `tools/make_mentor_review_docx.py`.

Verified: every Table 2 figure was compared, in order, with the numbers in the gazette's
own text; Tables 3A and 3B were read from the page images; the AICTE clauses were read
from the full gazette text and agree with the page images in the university's own extract.
82 rule tests pass on SQLite and PostgreSQL (606 tests in total). The page numbers in the
design document all matched the UGC gazette.

What the university's HR portal publishes (read 2026-10-06):

- "AICTE Norms" is pp. 32-37 of the AICTE (Degree) Regulation, 2019. Its text matches the gazette.
- "UGC Norms" is pp. 5-8 of Maharashtra G.R. Misc-2018/C.R.56/18/UNI-1. It differs from the
  UGC gazette in three places: it still requires a Ph.D. for Assistant Professor from
  01.07.2021; it omits the cl. 3.11 sentence that teaching service during a research degree,
  without leave, counts as experience; and it says "two examiners" where UGC says "two
  external examiners". The system follows the gazette.
- "UGC Additional" is pp. 59-66 of the UGC 2018 gazette, already loaded.

What reading the gazette turned up:

- **Engineering is not in the UGC clause 4 at all.** Clauses 4.1 to 4.8 cover arts, sciences,
  music, drama, yoga, occupational therapy, librarians and physical education. Under cl. 1.1
  the technical-education authority's norms prevail, so the computing, engineering and
  technology schools are governed by AICTE's regulations. The design document treats AICTE
  as an overlay on the UGC floor; for those schools it is the governing instrument. Nearly
  every resume received so far is for such a post. Under AICTE cl. 5.1(a) an Assistant
  Professor in engineering needs First Class in the Bachelor's or the Master's degree, and
  neither NET/SET nor 55%. AICTE sets no Research Score and no short-listing score.
- AICTE cl. 7.3 gives a grade-point table (6.25 = 55% ... 8.25 = 75%). The (CGPA - 0.75) x 10
  conversion already used for display gives the same figure at each listed point.
- The gazette does not say whether impact-factor points add to, or replace, the 8/10 per paper.
- After the 3rd Amendment it is unclear whether an M.Tech/M.E. scores as Post-Graduation,
  under S.No. 3, or both.
- Percentage bands cannot be applied to a CGPA without the awarding university's conversion.

All of these are listed in `OPEN_POINTS` in `backend/rules_data.py` and printed in the
transcription sheet with a line for the decision.

Beyond the document's schema: `relaxation_rules` and `score_rules` tables; `code`,
`source_url` and `source_sha256` on `rule_versions`; `min_doctoral_guided` and `notes`
on `rubric_rules`.

## Phase 3 — Intake (done)

Goal: applications arrive tied to a specific opening, with the form fields the rules need.

- [x] Openings: create, list, close, with an optional closing date. A recruitment drive
      (advertisement) is created or reused from the advertisement reference.
- [x] Each opening records the rule set HR chose for it (`discipline_group`): UGC, or an
      AICTE discipline. The form suggests one from the school's regulator; HR confirms it.
      This answers "which AICTE discipline does each school fall under" per opening.
- [x] Departments are created the first time HR names one for a school, and reused after.
- [x] Public application form: name, email, phone, state, category, differently-abled,
      study leave, resume, declaration. School, department and designation come from
      the opening. Errors are shown per field and the answers are kept.
- [x] HR upload of one or many resumes against an opening; a file that cannot be accepted
      is reported and the rest still go in.
- [x] Duplicates: the same email cannot apply twice to one opening; the same person
      applying to two openings is one candidate; the same file uploaded twice to one
      opening is refused; an uploaded resume whose email matches an existing candidate
      is flagged for a person and never merged automatically.
- [x] Reading queue (`jobs` table): an application is queued on arrival. It is read when HR
      presses "Process queue" or `python -m backend.worker` runs. When the model is
      unavailable the job is retried later (2, 4, 8 ... minutes; one hour for a spent
      quota) and stops after 8 attempts.
- [x] "Process queue" reads in the background: the button answers at once, the page shows
      "Reading in progress" and refreshes itself, and a second press cannot start a second
      run. A job interrupted by a server stop is put back in the queue after 20 minutes.
- [x] Unreadable files go to FAILED and appear under "Needs attention" on the HR home page.
- [x] Form answers outrank what the Reader extracts for name, email, phone and state.
- [x] Web pages: HR home, new opening, opening detail, applicant list, application form,
      confirmation. Dates in DD-MM-YYYY, times in local time.

Verified: 47 intake tests on SQLite and PostgreSQL (653 tests in total). The pages were run
against PostgreSQL with the fake provider and made-up files: an opening created, an
application submitted, a repeat submission refused, three files uploaded, the queue
processed. The HR home, new-opening and opening-detail pages and the applicant form (at a
narrow width) were checked by screenshot. Page responses measured 5 to 80 ms; an upload of
three files, one of 40 pages, took 78 ms. With a provider slowed to 3 seconds per resume,
"Process queue" answered in 5 ms and the other pages stayed under 80 ms while four resumes
were read behind it.

Different from the plan as first written:

- **Nothing reads resumes automatically.** The queue runs only when a person starts it.
  That keeps model requests, and the free-tier quota, under the user's control. A
  deployment with a paid key would run `python -m backend.worker --loop` as a service.
- **No HTMX yet.** The pages are plain server-rendered forms and needed no JavaScript.
  HTMX stays the choice for the first screen that needs partial updates (Gate 1, Phase 4).
- **The "HR alert" is the Needs attention panel**, not an email or a notification.
- Applications record what the applicant typed (`applicant_name`, `applicant_email`,
  `applicant_phone`, `applicant_state`) separately from what the Reader extracts.

Not done, and where it belongs:

- No login: the HR pages are open to anyone who can reach the server (Phase 9). Keep it
  bound to 127.0.0.1.
- No CSRF protection or rate limiting on the public form (Phase 9, with sessions).
- HR cannot yet enter category, state or study leave for an uploaded resume, resolve a
  possible duplicate, or re-queue a failed job from the screen (Phase 4, Gate 1).
- An applicant cannot look up the status of an application.

## Phase 4 — Reader aligned to the data model, and Gate 1 (built; the new fields' accuracy not yet measured)

Goal: the Reader fills the data model's fields, and a person can settle what it could not.

- [x] Extraction extended (`llm/interface.py`, `llm/prompts/extraction.md`, the Gemini schema): the State in the
      candidate's address; per paper, the author list, first-author flag and impact factor; research profile IDs
      (Scopus, ORCID, Google Scholar) and stated metrics (citations, h-index, i10-index); the programme level each
      subject was taught at; whether the resume says a post was held while studying; a funded project's amount;
      the level (international, national, State, university) of awards and events.
- [x] The model copies; Python counts and converts. The author count is the length of the copied author list.
      A funding amount is copied as written and turned into rupees in code (`parse_amount_inr`), and only when it
      is plainly one rupee amount. Each new value is kept only if the resume states it: an author list with a name
      not in the resume is dropped whole, an impact factor or metric must appear as a number in the text, a level
      needs its word in the resume, and "held while studying" is only ever yes or unknown, never no.
- [x] Institutions: `institutions_master` is seeded with the four rows of the workbook's Institutions_Master sheet
      and matched by exact name or alias, never by a near match. HR extends the list from a CSV
      (`python -m backend.institutions <file.csv>`).
- [x] Disciplines: each qualification's course is placed on the workbook's Discipline list (25 entries) when its
      wording names one; otherwise it is left unplaced, not filed under "Other".
- [x] Gate 1 screen (`/hr/applications/{id}`, `backend/gate1.py`): a PENDING_REVIEW application shows only the
      flagged fields, each with why it was flagged and the line the Reader quoted. A person enters or confirms a
      value, or ticks "not stated; leave empty". The check is saved whole or not at all; every field is recorded in
      `review_edits` (confirmed, corrected, entered or left empty, with the value before and after); the application
      then moves to EXTRACTED. The audit trail in `state_transitions` names the fields, never the values.
- [x] NET/SET "low confidence" no longer raised when the resume has no NET/SET wording at all: a text search
      confirms the absence, so the confidence is only capped. If the wording is present and the Reader still
      recorded none, the row is flagged with its own reason (`net_set_status:mentioned_in_resume`).
- [x] An HR upload has no form answers, so it now always stops at Gate 1 for category, State, differently-abled
      and study leave. They are entered by a person, never read off the resume. "Not known" is an allowed answer.
- [x] A possible duplicate is a reason for review. A person answers "same person" (the application and everything
      read from its resume move to the candidate already held) or "different person". One person cannot end up
      with two live applications for one opening; one of them is withdrawn instead.
- [x] A job that stopped retrying has a "Try again" button on the HR home page.
- [x] The stored resume opens from the review page, served under the application reference.
- [x] OCR for scanned resumes: **no, for now** (decided 2026-10-06). A scanned file goes to "Needs attention".
- [x] The new prompt run on a live model: the user read 12 resumes on 2026-10-06 and all 12 were read and stored.
- [ ] **Compare the new fields with the resumes.** In that run the author count was filled for 26 of 131
      publications, an event level for 19 of 109, a subject level for 10 of 68, and impact factor, funding amount
      and "held while studying" for none. A value is kept only when the resume states it, so low is not wrong
      by itself, but nobody has yet checked how many were missed. The author list is the first to look at: it
      is dropped whole if one name does not match the resume text.

Verified: 72 new tests; 725 in total on SQLite, and the 243 backend tests on PostgreSQL 16. Migration 0004 applied,
checked for drift, downgraded and re-applied on PostgreSQL. The review page was run on a temporary server with the
fake provider and made-up files: three uploads read, one checked and saved through to EXTRACTED, and the page
checked by screenshot. The user then read 12 resumes on the live model and completed a check on the real screen.
In that run all 12 came back with no NET/SET and 2 were flagged for it; 6 of the 12 needed only the form answers.
A first attempt the same afternoon failed on HTTP 503 from one model (overloaded), not on the new response format.

Different from the plan as first written:

- **Still no HTMX.** The check is one form saved in one step, which needs no partial updates.
- **Whether a talk was abroad is not extracted.** Table 2 scores an international talk abroad and one in India
  differently; the Reader records "international" only. Left for Phase 5 to ask or for a person to supply.
- **"Held while studying" is recorded only when the resume says so in words.** Working it out from the dates of
  the post and the degree is arithmetic, so it belongs to the Phase 5 engine.
- New columns beyond the workbook: `author_count` on publications; `level` on events; `level`, `amount_stated`
  and `amount_inr` on achievements; `discipline_listed` on qualifications; `aliases` on institutions; and the
  `review_edits` table.
- The fixed lists (categories, States, disciplines) moved to `backend/lists.py`.

Not done, and where it belongs:

- Every resume read before this phase has to be read again to get the new fields: the prompt changed, so the
  result cache no longer matches.
- HR cannot replace an unreadable file from the screen (the applicant re-applies, or HR uploads the new file).
- A field that was not flagged cannot be edited at Gate 1. That is the design (Section 9.6); Gate 2 (Phase 6)
  is where an outcome is overridden.
- The institutions list holds four rows until HR supplies the real one.

Done when: an application moves RECEIVED to EXTRACTED, or to PENDING_REVIEW and back
after a human fills the gaps. Both paths are covered by tests.

## Phase 5 — Assessor and Decision (the rule engine) (built; several readings await the mentor)

Goal: every read application gets an outcome worked out by Python from the rule tables, traceable to a clause and page.

- [x] `backend/engine/`: facts, experience, scores, rules, decision. No model is called anywhere in it.
- [x] Three answers, not two. Each requirement is met, not met, or cannot be told from what is known. A quantity
      a resume gives loosely (a post dated "2014 to 2019") is carried as a lower and an upper bound. A rank is
      met only if every requirement is met; if one cannot be told, the application goes to MANUAL_REVIEW with the
      open point named. Nothing unknown is rounded either way. This is how Section 9.6's "compute both ways" is done.
- [x] Regulator resolution from the school; BCI, COA and DG Shipping posts go to MANUAL_REVIEW with no threshold applied (cl. 1.1).
- [x] The rule set follows the opening's `discipline_group`: UGC cl. 4.1, or AICTE cl. 5.1 for the discipline and
      cl. 5.2 for Associate Professor and Professor. AICTE cl. 5.1(j) sends science and humanities faculty to the UGC rule.
- [x] NET/SET with every branch that can be read: NET; SET/SLET valid only in the institution's State; the Ph.D.
      exemption under the 2009 or 2016 Regulations. A Ph.D. whose Regulations are not known, and a SET whose State
      is not known, are open points. A Ph.D. holder with a SET from another State is still exempt (the design
      document's sketch returned early there).
- [x] Marks threshold with the cl. 3.4 and cl. 3.5 relaxations, read from `relaxation_rules`. They are alternatives,
      not added together. An unknown category matters only when the marks fall between the two floors.
- [x] Adjusted experience under the two-part cl. 3.11 rule, for UGC-governed posts. Leave taken: the overlap with
      the research degree is deducted. No leave: nothing is deducted. Not known: both, as bounds.
- [x] **AICTE posts get no cl. 3.11 deduction.** The AICTE gazette was searched (same file as recorded, hash
      checked) and has no such provision. Its cl. 2.25 (p. 31) sets conditions for counting past service that
      only documents can show; the experience row cites it and leaves those conditions to the document check.
      Put to the mentor as open point AICTE_NO_RESEARCH_DEGREE_EXCLUSION. (The first build applied and cited
      UGC cl. 3.11 on AICTE posts; the user's first live assessment showed it, and it was corrected before commit.)
- [x] AICTE First Class under cl. 7.3: from the stated class, or 60%, or a CGPA of 6.75 on a ten-point scale.
- [x] AICTE cl. 5.2: experience in teaching, research or industry; two years after the Ph.D.; for Professor, three
      years at Associate Professor level and the two publication routes.
- [x] Research Score (Table 2) and short-listing score (Table 3A), every figure read from `score_rules`, both as
      bounds, labelled as claimed. The home-made ranking is no longer used by the web application.
- [x] Decision: applied rank first, then down the ranks; the outcome records the failing clause, page and rule version.
- [x] `evaluation_results.details` (migration 0005) holds the whole working. The audit trail cites the clause only.
- [x] "Assess read applications" on the opening page, and the working shown on the application page.
- [x] The 13 cases of Section 12 as automated tests, each named for its provision.

Verified: 68 new tests; 793 in total on SQLite and the 311 backend tests on PostgreSQL 16. Migration 0005 applied,
checked, downgraded and re-applied on PostgreSQL. A dry run over the 12 live applications (nothing stored): all
applied for Professor under AICTE engineering; 11 came out as meeting Assistant Professor, 1 as needing a person
(no class or marks stated for either degree). One was then assessed for real by the user on the live screen.

Audit before commit (2026-10-06). After the user's first live assessment showed a UGC clause cited on an AICTE
post, every clause the engine relies on was read again in the two gazette files (both hashes match the recorded
ones) and compared with the code. cl. 3.3, 3.4, 3.5, 3.6, 4.1 I to IV, the Table 2 notes, Tables 3A notes, and
AICTE cl. 5.1, 5.2(c), 5.2(d) and 7.3 agree with what is loaded. Five things were wrong or missing and were fixed:

- UGC cl. 3.11 was applied to, and cited on, AICTE posts. AICTE has no such provision (see above).
- **Years as a research scholar were counted as experience.** cl. 3.11 says the time taken to acquire the degree
  "shall not be considered as teaching/research experience"; only teaching alongside it without leave is saved.
  Research posts that fall inside the research-degree period are now left out.
- **"The research score shall be from the minimum of three categories out of six" (p. 107) was loaded but not
  enforced.** It is now its own check. Category 3 is not read from resumes, so two sure categories is an open
  point, not a failure.
- **UGC cl. 4.1 would have been applied to drama, music, the arts, yoga and therapy posts**, which have their own
  clauses (4.2 to 4.6) with different requirements. Those are now separate choices on the opening form, suggested
  for the Drama, Fine Arts and Sangeet schools. Their rules are not loaded, so such a post goes to a person and
  the page names the clause that governs. An application with no opening is likewise not assessed under a guess.
- Table 3A counted any research post as post-doctoral experience. It now counts teaching for certain and
  research posts in the upper bound only.

Also found: AICTE lists Senior Professor as filled by promotion (Table 1, p. 26), so the engine says that instead
of "no rule loaded". And three Phase 3 queue tests carried a fixed clock of 12:00 UTC on 2026-10-06 and began to
fail when that moment passed; the clock is now a date far ahead.

Not changed, but noted: Gate 1 still asks for the Ph.D. Regulations year and the SET State on AICTE openings,
where neither affects the outcome. Harmless, but extra work for HR. Trimmed in Phase 6.

Readings the engine takes until the mentor rules on them (each is one place in the code):

- **Technical posts are assessed under AICTE, not UGC**, because that is what HR chose on the opening (open point
  ENGINEERING_NOT_IN_UGC_CL4). The outcome says so on the page.
- **A CGPA of 6.75 or more on a ten-point scale is First Class.** The cl. 7.3 table gives 6.75 = 60%; a higher grade
  point is taken as not lower. A grade point of 4 or less is treated as another scale and left to a person.
- **A CGPA is never set against the UGC 55%.** It is an open point every time (cl. 3.6), so a UGC candidate whose
  Master's result is a CGPA goes to MANUAL_REVIEW.
- **Table 2, impact factor:** *decided 2026-11-14:* the impact-factor points are added to the 8/10 per paper. (Until then
  both readings were taken and the score was a range.)
- **Table 3A, M.Tech/M.E.:** *decided 2026-11-14:* S.No. 2 (Post-Graduation) when it is the candidate's only Master's
  degree, S.No. 3 only when another Master's is held as well; one degree is never counted twice.

Limits to know about:

- The Research Score counts only what the Reader extracts. Category 3 (pedagogy, MOOCs, e-content), consultancy
  and policy documents are not read, so a candidate who relies on them can be under-scored. Every outcome is
  still approved by HR at Gate 2.
- The Research Score range is usually wide (authors per paper are rarely listed), so most UGC Associate Professor
  and Professor applications will go to a person until those details are filled in.
- "Equivalent to Assistant Professor" and "relevant branch" are not judged; the page says they are for the committee.
- AICTE disciplines other than engineering have requirements a resume cannot show (professional experience
  after the Master's, a 4-star hotel post). Those go to a person unless something plainly fails.
- Senior Professor is never cleared by the engine: the 10% cap and the three expert reviews are not on a resume.
- NET-exempt disciplines and the foreign top-500 Ph.D. route are not read; such a candidate is an open point, not a failure.

Done when: all Section 12 cases pass and every outcome can be traced to a clause and page. Both hold.

## Phase 6 — HR dashboard and Gate 2 (done)

Goal: a person sees every outcome with its reason, and decides.

- [x] Per-opening list: each application's status, the reason with its clause and page (or the first open point),
      and the HR decision. Listed in order of receipt and labelled as a short-listing aid; nothing is sorted by score.
- [x] Application page with the full record: qualifications, posts, publications, research profile, patents,
      awards, projects, guidance, events, subjects, skills and memberships, beside the assessment's working.
- [x] Gate 2 (`backend/gate2.py`, table `hr_decisions`, migration 0006). For every assessed application HR can:
      **approve** the finding as it stands; **override** it with their own decision, the post, and a justification
      of at least 15 characters; or **send it back**, either to correct named fields at Gate 1 first or to be
      assessed again as it stands. Where the engine could not settle the matter there is nothing to approve: HR
      decides, with a justification.
- [x] An override never erases what it overrode: the engine's finding stays in `evaluation_results`, HR's decision
      beside it in `hr_decisions`, and each re-assessment adds a new evaluation instead of rewriting the old one.
      The justification is kept with the decision and never written to the state audit trail.
- [x] Re-assessment (carried over from Phase 5). Sending back reopens the chosen fields with the reason "returned
      by HR"; once saved, the application is assessed again from the opening's page.
- [x] The Bachelor's marks and CGPA can now be entered at Gate 1, since AICTE First Class most often turns on them.
      A degree row is added only when a value is saved, and is marked as not from the resume.
- [x] On an AICTE opening the Reader no longer sends an application to Gate 1 for the Ph.D. Regulations year or a
      SET's State, since neither affects an AICTE outcome (noted in the Phase 5 audit).
- [x] Excel download per opening (`/hr/openings/{id}/export.xlsx`, `backend/export.py`), laid out like the Reader
      stage's workbook at the user's request: `candidates`, then `education`, `publications`, `seminars_workshops`,
      `teaching_skills`, `experience`, `patents_awards_projects`, `guidance_memberships` and `contact_details`, with
      the same grey headers, frozen key columns, filters, `check` column and shading. Differences: rows are keyed
      by application reference in order of receipt, with **no rank and no home-made score** (the user confirmed this
      on 2026-10-07); `candidates` leads with the finding, clause, page and HR decision; `assessment_checks` lists
      every requirement checked; the Phase 4 fields are included. A CGPA is still shown as a percentage marked
      "converted from CGPA", for reading only. Built in memory; text is guarded against being run as a formula.
- [x] The HR home page counts, per opening: to check, to assess, to decide, decided.
- [x] **An HR upload is no longer held at Gate 1 for the form answers** (category, State, differently-abled, study
      leave). They affect only the cl. 3.4 relaxation and cl. 3.11, and the engine already names a missing answer
      when it would change the outcome. Holding every upload for them stopped all twelve of the user's resumes for
      answers that changed nothing. The application page lists what is not on record and offers "Enter them now",
      which reopens those fields (new move EXTRACTED to PENDING_REVIEW). This reverses a Phase 4 decision.
- [x] **Move to another opening**, one application or a whole opening, for resumes filed under the wrong post. The
      post, school and rule set come from the new opening; nothing is read again. An assessment already made is
      set aside (kept as history) and done again under the new rules. Not allowed once HR has decided, onto a
      closed opening, or where the candidate or the same file is already there.

Verified: 24 new tests; 818 in total on SQLite and the 335 backend tests on PostgreSQL 16. The download from the
live data has the same number of rows as the old workbook for candidates, education, publications, experience and
patents/awards/projects (12, 36, 131, 44, 30). Migration 0006 applied,
checked, downgraded and re-applied on PostgreSQL. The outcome list, the decision forms and the download were run on
a temporary server with the fake provider and made-up files, and checked by screenshot.

Different from the plan as first written:

- **Two ways to send back, not one.** "Return for re-assessment" alone would re-run the same facts and give the
  same answer; what HR usually needs is to correct a field first. Both are offered.
- **The old Streamlit workbook is not reused.** It is built from raw model output and carries the home-made
  ranking. The new download is built from the database and has no rank column.
- The state machine gains the moves outcome to PENDING_REVIEW and outcome to EXTRACTED for the two kinds of return.

Not done, and where it belongs:

- No login, so every decision is recorded as "HR" (Phase 9).
- A decision, once recorded, cannot be reopened from the screen. If one is wrong it has to be corrected in the
  database until Phase 9 gives an administrator role that can.
- No filter or search on the list; an opening with hundreds of applications will want one.
- The plain-language explanation of each outcome and the candidate emails are Phase 7.

## Phase 7 — Reporting and Gate 3 (done; the model rewording still to be tried live)

Goal: each outcome can be read in a sentence, an opening can be read on a page, and no candidate hears anything
until a person has approved the words.

- [x] Plain-language finding for every assessment (`backend/reporting.py`): what was met or not met, the figures
      compared, the clause and the page. Written by code from the stored working, so it cannot say anything the
      engine did not find. Shown on the application page and in the digest.
- [x] Per-opening digest (`/hr/openings/{id}/digest`): applications grouped by where they stand (decided, waiting
      for a decision, for a person, to assess, to check, not read), each with its finding, HR's decision and the
      state of its email; totals at the top. Printable from the browser. Not ranked.
- [x] Candidate emails (`backend/emails.py`, table `email_drafts`, migration 0007). A draft is written the moment
      HR records a decision: short-listed for the post applied for, short-listed for a lower post (with what was
      not met for the higher one), or not meeting the minimum qualifications (with the reasons, clause and page,
      and seven days to write back with a document).
- [x] Where HR overrode the engine or decided a case it could not settle, the engine's reasons are not put in
      HR's mouth: the draft carries a part marked `[HR: ...]`, and cannot be approved until a person has written
      it. HR's internal justification is never copied into the email.
- [x] Gate 3: a person edits, then approves each email. Approval alone sends nothing. An approved email changed
      afterwards has to be approved again. A sent email can no longer be changed or sent twice.
- [x] Sending by SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_STARTTLS`). With
      no server configured, which is the state of this installation, an approved email waits. A successful send
      moves the application to CONTACTED and is recorded; the audit trail holds no address. A refused send keeps
      the email approved and records only the kind of failure.
- [x] `EMAIL_REDIRECT_TO`: test mode. When set, every email goes to that one address as a **test copy** and
      never to a candidate. Since 2026-11-26 the app then treats the letter as sent (the candidate is marked as
      informed, their page moves on, they can answer), so the whole round can be tried as in real use; a letter
      sent as a test copy is never sent to the candidate later. The email panel says which mode is in force before the button is
      pressed: "Test mode" with the address the copy will go to, or "Live".
- [x] Rewording by the language model, only when a person presses the button (one request). The model is sent the
      body with the candidate's name replaced by a token, under `llm/prompts/reword_email.md`. Its answer is kept
      only if it still has the application reference, every post named, every clause cited and the name token,
      and contains no figure that was not in the draft; otherwise the draft is left as it was and the person is
      told why. The model cannot change what was decided.

Verified: 29 new tests; 847 in total on SQLite and the 364 backend tests on PostgreSQL 16. Migration 0007 applied,
checked, downgraded and re-applied on PostgreSQL. No email was sent and no model was called in building or testing
this: sending is tested against a stand-in transport, rewording against the fake provider. The email panel and the
digest were run on a temporary server with made-up data and checked by screenshot.

Different from the plan as first written:

- **The explanation is written by code, not by the model.** The plan said the model writes the prose. Code can
  state the finding exactly and costs nothing; the model's part is the optional rewording of an email, behind a
  check that it changed no fact.
- The digest is a page, not a document sent out. Emailing it to HR on a schedule can follow if wanted.

Not done, or not yet tried:

- The Gemini rewording has never been called live; it needs the user's go-ahead.
- Sending has been tried only in test mode (see below), never to a candidate.
- No interview scheduling (out of scope in the design document); CONTACTED is the last state the system reaches.
- One email per decision. A reminder or a second letter would be written by hand outside the system.
- Emails are plain text, in English only.

## Phase 8 — More intake channels (built; not yet tried on the real mailbox)

Goal: an application can arrive by email or through a Google Form and end up exactly where a web-form one does.

- [x] Email inbox over IMAP (`backend/inbox.py`, table `inbox_messages`, migration 0008). Settings `IMAP_HOST`,
      `IMAP_PORT`, `IMAP_USER`, `IMAP_PASSWORD`, `IMAP_FOLDER`; the login defaults to the sending account, so one
      mailbox for both needs only the host. Moving to the college mailbox is a change to `.env`.
- [x] Read only when a person asks ("Check inbox" on the Inbox page, or `python -m backend.inbox`), over the last
      14 days. The mailbox is opened read-only and messages are peeked: nothing is deleted, moved or marked read.
      Each message is remembered by its Message-ID and never taken twice.
- [x] Each message is sorted APPLICATION, JOB_OPENING or OTHER by fixed rules, and the rule that decided is stored
      on the row (`classified_by`). A resume (PDF or DOCX) makes it an application; vacancy wording makes it an
      opening announcement; automatic replies, bounces and the account's own mail are set aside.
- [x] An application names its opening by reference ("OPN-00003") in the subject or body. It is then filed under
      that opening and queued for reading. **Whose resume it is comes from the resume, not from who sent the
      message**: resumes are forwarded by HR, colleagues and agencies. The applicant's name and address are read
      from the resume, as for an HR upload; the sender is kept on the inbox row and shown on the application page,
      with a note when the sender's name is not the name on the resume. One sender may send many resumes; the same
      file is not taken twice for one opening. (The first build took the sender as the applicant. The user's first
      live test, forwarding a resume from their own address, showed it.)
- [x] One that names no opening, or a closed one, is held as NEEDS_JOB_MATCH with its resume stored, until a person
      picks the opening on the Inbox page or sets it aside.
- [x] What a person needs to choose the opening for a held application is on the row: the start of what the sender
      wrote (`body_excerpt`, migration 0009), a link to open the attached resume, and a suggested opening when the
      message's own words name a post, department, school or opening title that matches one, with the reason shown.
      The suggestion only pre-selects; a message that names nothing gets none. A "Reply to ask which post" link
      opens the person's own mail program. (The first build showed only sender, subject and file name, and the
      user rightly asked how HR was meant to choose.)
- [x] A held resume that is already in the system (the very same file, under any opening) is pointed out on its
      row with a link to the existing application and its state, before a person files it again. It is not
      refused outright: one person may apply for two posts. Under the same opening it is still refused.
- [x] The read button says how many applications a press will read ("Read the 1 waiting application", "Read 12 of
      the 14"), not only its limit.
- [x] On the field-check form a value and the "leave empty" tick can no longer be given together: the form
      prevents it and the server refuses it.
- [x] Google Form channel, through the same mailbox. A short script on the form (docs/GOOGLE_FORM_SETUP.md) emails
      each response with the uploaded resume and the answers as "Field: value" lines. Such a message is trusted
      only from the form owner's address, and its answers pass the same checks as the web form; answers that fail
      go to a person with the reason. The application is marked as received by Google Form.
- [x] Inbox page: what is waiting for a person, with "File under this opening" and "Set aside", and the last 50
      messages seen with how each was sorted. The HR home page shows how many are waiting.

Verified: 53 new tests in this phase and its review; 900 in total on SQLite and the backend tests on PostgreSQL 16. Migrations 0008 and 0009 applied,
checked, downgraded and re-applied on PostgreSQL. No mailbox was contacted in
building or testing this: messages are built in the tests and handed over by a stand-in mailbox. The user then ran the
first live check: a resume emailed to the development mailbox was found, filed under its opening and read.

Different from the plan as first written:

- **No language model sorts mail.** The plan allowed the model for ambiguous cases. A message the rules cannot
  place is shown to a person instead. That sends no applicant's email to a model, costs no requests, and a wrong
  guess here would file or drop a real application.
- **An opening is never created from an email** (the design document's Section 16.1 has one created
  automatically). The opening fixes which regulation a candidate is judged under, so it stays HR's choice; a
  vacancy announcement is shown to HR to act on.
- **Google Forms goes through the mailbox, not through the Sheets and Drive APIs.** That needs no Google Cloud
  project, key or consent screen, and leaves one channel to look after. The linked spreadsheet is not read.
- **Held applications are rows in `inbox_messages`, not applications in the NEEDS_JOB_MATCH state.** An application
  row needs a school and a post, which only an opening gives. The state remains in the state machine, unused.

Not done, or not yet tried:

- The form script has not been run on a real Google Form.
- Tried on the real mailbox by the user: a filed application, a held one, a refused duplicate and a repeat check. The form-response path has not been seen live.
- Only the first PDF or DOCX of a message is taken. A resume sent as a link, a ZIP or an image is not read.
- An emailed application has no form answers (category, State, study leave); they are entered on its page.
- If the resume gives no email address, the candidate's letter has no address until a person types one; the
  sender's address is not used for it.
- No automatic checking on a schedule. `python -m backend.inbox` can be run by a scheduler when wanted.
- No acknowledgement is sent to someone who applies by email.

## Gap review, 2026-10-08

After the user's live tests of Phase 8 turned up one gap after another, the whole application was walked through
flow by flow, as HR and as an applicant would use it, and then page by page on a temporary server with made-up data
in every state. What was clear-cut was fixed; what needs a decision is listed for the user.

Fixed:

- **A reply to one of our letters could become a second application.** Our letters quote the application reference
  and invite a reply with documents; a reply with a PDF attached would have been filed as a new resume. A message
  quoting an existing "APP-" reference is now attached to that application as correspondence, shown on its page
  and on the Inbox page, and its attachment is kept as a document, not read as a resume.
- **An application could be withdrawn only before it was read or checked.** An applicant may pull out at any
  stage, so every live state can now reach WITHDRAWN, and a letter not yet sent is dropped when it does.
- **A scanned resume was accepted at the application form** and failed later, with the applicant none the wiser.
  The form now refuses a file with no readable text, in words the applicant can act on. (An HR upload or an
  emailed resume is still accepted and reported under "Needs attention", since the sender is not at the screen.)
- **Every inbox check downloaded every message of the window again**, attachments included. A message already seen
  is now recognised from one header and skipped, and the window is 30 days, not 14.
- **One overloaded Gemini model stopped a reading**, though the other was serving (seen on both days of live
  use). After the retries on one model end in "overloaded", the next model in the pool is tried. A timeout or
  malformed output still does not spend the rest of the pool. This reverses an earlier decision, on evidence.
- **Sending back needed HR to work out which field to tick.** The fields that would settle what the assessment
  left open are now ticked ready (the SET's State, the Bachelor's marks, the category, and so on).
- **Before assessment only the form answers could be reopened.** Any field can now be reopened from the
  application page, so a value read wrongly need not go through an assessment first.
- A message's received time is stored in UTC (on SQLite it was shown hours out); "Reply to ask which post" appears
  only on a row waiting for a post; an attachment is called a resume only when it is one; a draft with no address
  says so; the applicant link is shown whole; `run_app.bat` brings the database up to date and starts the app.

Built after the review, at the user's choice (items 1 and 2 of the list below):

- **Emails to candidates, per opening** (`/hr/openings/{id}/emails`). Every letter of the opening is listed and can
  be opened and read there. A person ticks the ones they approve and presses one button; nothing unticked is
  sent. A letter with a reason still to be written, or with no address, cannot be ticked and says why. One
  refused by the mail server does not stop the others. The page states the mode in force: no mail server, test
  mode with the redirect address, or live. It is still one approval per letter (Gate 3), with fewer clicks.
- **Editing an opening** (`/hr/openings/{id}/edit`): the rule set, department, title and closing date; and a closed
  opening can be reopened. The school and the post cannot be changed, being what was applied for. Changing the
  rule set sets aside every assessment not yet decided (kept as history) so it is assessed again under the new
  rules; an application HR has already decided keeps its decision, and the page says how many there are.

Built next, also at the user's choice (items 3, 5 and 7 of the list below):

- **The date eligibility is counted on.** Each opening has one date on which qualifications and experience are
  counted: the eligibility date HR sets for it, or else its closing date (`job_openings.eligibility_date`,
  migration 0010; `backend.engine.facts.counting_date`). Until that date has passed, and for an opening with
  neither date, the count runs to the day of assessment, since service not yet done cannot be counted. Once it has
  passed: service after it is not counted, whenever the post ended; a Ph.D. whose stated award date is after it is
  not held on it (and does not exempt from NET/SET); publications dated after its year are left out, and the
  assessment says so. A degree dated only to a year that includes the date is taken as held if the resume arrived
  by the date, and otherwise goes to a person, with the award date offered ready-ticked on "send back". A Master's
  degree dated after the date is never failed by the engine: it goes to a person, cited as "Eligibility date of
  the opening, set by HR" and not as a clause of the Regulations. Every assessment records the date it used and
  why. Changing the date in force sets aside assessments not yet decided, as a change of rule set does. An
  assessment made before the closing date becomes out of date when that date passes; the opening's page counts
  these and offers one button to assess them again. **The default (closing date) is the usual practice and is
  provisional: neither Regulation names a date, so the mentor or HR is to confirm it.**
- **Reading a resume again** (application page, before HR has decided). The application goes back to the reading
  queue as a job of kind READ_AGAIN, which does not use the stored result of the first reading; nothing is sent
  to the model until a person runs the queue. The new reading replaces the old one, including corrections made
  by hand; the form answers and the list of earlier corrections are kept; an assessment already made is set
  aside. The model runs at temperature 0, so the same resume often reads the same; its use is after a back-up
  model reading or a change of prompt.
- **Correcting the posts held** (application page, before HR has decided). The type and the dates of each post
  can be corrected and a missing post added, with dates to a year, a month or a day. A post entered by HR is
  marked as such. Each change is in `review_edits`. Saving sets an assessment already made aside, and the
  application is assessed again. A post of type "Other" is not counted.

- **Acknowledgement of receipt** (item 6 below; built 2026-10-09). A second kind of letter
  (`email_drafts.kind`, migration 0011): fixed wording written by code, giving the post, the date received and
  the reference, and saying in terms that it states nothing about eligibility. **By the user's decision it is the
  one letter that may go without a person approving it**, and only where the applicant typed their own address:
  the application form (sent after the page has answered) and the Google Form (sent when the inbox is checked).
  It is recorded as approved by `system:acknowledgement`. For an emailed resume the address is the one read off
  the resume, so the letter is written only after the reading, as a draft, and waits on the opening's emails
  page for a person's tick. A resume HR uploaded gets none. One per application, ever. It obeys
  `EMAIL_REDIRECT_TO` (one test copy, nothing to the applicant), a refusal by the mail server never disturbs the
  application (the letter waits on the emails page), sending it moves the application nowhere, and
  `ACKNOWLEDGE_APPLICATIONS=false` turns it off. Every other letter still needs a person's approval.
  `tests/conftest.py` now blanks the mail settings for every test, so no test can reach a real mail server.

For the user to decide (not built):

1. (Built; see above.)
2. (Built; see above.)
3. (Built; see above.) Reading a resume again.
4. (Built in Phase 9, part 1.) Reopening an HR decision not yet sent to the candidate.
5. (Built; see above.) The date eligibility is counted on. The default awaits the mentor's or HR's confirmation.
6. (Built; see above.) Acknowledgement of receipt. A page where an applicant looks up their status is not built.
7. (Built; see above.) Entering and correcting post dates.
8. **Form answers for uploaded and emailed resumes** are still entered by HR when wanted; asking the applicant
   through a private link was discussed and set aside for now.
9. (Done 2026-11-14.) The README describes the whole system.

## Phase 9 — Access control and the Section 17 extensions

Built in two parts, both on 2026-10-09. Neither is committed yet.

### Part 1: accounts and access (built 2026-10-09; not yet committed)

- [x] Users, password hashing, sessions; roles from §17.6 (`backend/access.py`; `users`, `user_school_access`,
      `user_sessions`; migration 0012).
- [x] School- and department-scoped access enforced server-side on every request.
- [x] Every action recorded against the person who took it.
- [x] Reopening an HR decision (gap-review item 4).

How it works:

- **Accounts.** Five kinds, as in §17.6: university administrator, HR administrator, school HR, department HR,
  interviewer. Administrators see every school. A school or department HR account sees only what it is granted:
  a school, or one department of it, at one of three levels: view; view and edit (correct the record, add
  resumes, read, assess); or also approve (Gate 2 decisions and Gate 3 emails). Only a university administrator
  manages accounts (`/admin/users`). The inbox and stopped reading jobs are for administrators, being tied to no
  one school. A school HR account with a whole school to edit may create openings in that school only.
- **One place decides.** Every HR page and the JSON API to applications pass through `current_user`, which calls
  `access.authorise` with the address asked for. Something outside an account's schools is answered as "not
  found", so its existence is not given away; something in scope but above the account's level is refused with a
  page that says so. The home page lists only the account's openings. An application cannot be moved into an
  opening the account may not change.
- **Passwords and sessions.** Passwords are stored only as scrypt hashes (standard library; no new dependency).
  A session is a random token in an HttpOnly, SameSite=Lax cookie; the database holds only its hash; it ends
  after eight idle hours, on sign-out, when the account is closed, and (for other browsers) when the password
  changes. Five wrong passwords close sign-in for fifteen minutes. A wrong address and a wrong password get the
  same answer. A form posted from another site is refused.
- **First account.** With no account at all, every HR page leads to `/setup`, where the first university
  administrator is created; the page then closes for good. Other accounts are created by that administrator
  with a temporary password, which the person must change at first sign-in. Nothing is emailed.
- **Who did it.** Actions are written to the audit trail as `user:<id>` and shown on pages by name. What was
  done before accounts existed stays as `user:hr` and reads "HR".
- **Reopening a decision.** A decision the candidate has not yet been informed of can be reopened by an account
  that may approve, with a reason of at least 15 characters. The decision stays on record as REOPENED, its
  letter is dropped, and the application is assessed and decided again. After the candidate has been informed
  it cannot be reopened.
- The public pages are the application form (`/apply`), sign-in, and the health check.

Three gaps left by the first build of part 1 were then closed, at the user's request:

- **A page offers only what the account may do.** Buttons and forms an account's level does not allow are not
  shown; a line says what the account may do instead. `access.authorise` is still what refuses the action.
- **Forgotten password.** `/forgot` emails a one-time link (30 minutes, single use; `password_resets`, token
  stored only as a hash) to the account's own address. The page answers alike for any address. In test mode
  (`EMAIL_REDIRECT_TO`) it goes to the test address instead, like every email (changed 2026-12-04, testing M9). With no mail server the page says so and points to an administrator. `PUBLIC_BASE_URL` sets the
  address used in the link once the application is deployed.
- **The interviewer's pages**: part 2 below.

Left for Phase 10: the app still listens only on 127.0.0.1, and HTTPS comes with deployment.

### Part 2: the Section 17 extensions (built 2026-10-09; not yet committed)

- [x] The interview panel's view, driven by `view_field_visibility` (§17.5).
- [x] Highlights (§17.4).
- [x] The university policy layer (§17.7).
- [x] The university dashboard (§17.8).

Migration 0013: `password_resets`, `view_definitions`, `view_field_visibility`, `university_policy_rules`,
`highlight_norms`.

- **The panel's view** (`/interview`, `backend/views.py`). An interviewer account sees only candidates HR has
  short-listed, in the schools it is granted, read-only, and none of the HR pages; its home page is this list.
  Which parts of the record it sees is data, changed by a university administrator at `/admin/views`. **Until
  the university decides (the open question of §17.5), contact details, category and disability status and
  State are withheld, together with the resume file (which carries the contact details) and the assessment's
  check-by-check working (which can name a category relaxation).** What is withheld is not handed to the page
  at all. HR's own view shows everything and is not restricted by the table.
- **Highlights** (`backend/highlights.py`). Worked out each time the record is shown, so never stale: a Ph.D.
  from an institution the reference list marks PREMIER; an h-index or citation count above the norm; a
  first-author paper with an impact factor above the norm. The norms are the university's figures
  (`highlight_norms`, per school or for all), entered at `/hr/policy`; none is built in, so with no norm nothing
  is pointed out. HR may add its own (stored in `candidate_highlights`). A highlight is a pointer from what the
  resume states; no rule or score reads it. Departure from §17.4: automatic highlights are computed, not stored.
- **The university's own criteria** (`backend/policy.py`, `/hr/policy`). Six kinds, each a figure the university
  enters for a post, for one school or all: Master's marks, experience, publications, h-index, citations, and
  "a Ph.D. is required". They are checked by fixed code after the statutory decision, against the post that
  decision places the candidate at, stored in the assessment's `details["policy"]`, and shown beside the
  statutory finding to HR and the panel. **The standing instruction of §17.7 is kept by construction: nothing
  here can change the statutory outcome or the application's state, and nothing is reported for a candidate
  the Regulations find not eligible.** A criterion applies to assessments made after it is added.
- **The dashboard** (`/hr/dashboard`, administrators). Counts by school, by opening with its advertisement, and
  by channel. No candidate is named and nothing is ranked.

Not built: a refresh of the research profile from Scopus or ORCID (§17.3); the HR view is not made configurable
(it shows everything, as §17.5 says it does by default); comparing drives over time needs openings to be given
their advertisement reference, which the dashboard shows but does not chart.

## Phase 10 — Hardening and delivery

- [x] Stored resumes encrypted at rest (built 2026-11-14). With `DATA_ENCRYPTION_KEY` set, every resume is written
      encrypted (Fernet: AES-128-CBC with an HMAC-SHA256 check) under the SHA-256 of its original content, so duplicate
      detection is unchanged. Everything that reads a stored file goes through `storage.read_stored`, which also opens
      files stored before the key was set; `python -m backend.storage --encrypt-existing` encrypts those in place, checking
      each one opens again before replacing it. `--new-key` writes a key into `.env` and refuses if one is there. A missing
      or wrong key never fails an application: the reading waits (RECEIVED, retried) and the resume page answers 503.
- [ ] Database contents at rest: **left to the host's disk or volume encryption**, decided at deployment. Encrypting
      columns in the application would break the lookups duplicate detection and the inbox rely on (by email, by
      Message-ID) and would need blind indexes throughout; the resume files, which hold the most personal data, are
      covered above. In transit: HTTPS, at deployment.
- [ ] Paid LLM key; confirm data-use terms.
- [x] Backups (built 2026-11-14): `python -m backend.backup` (or `backup_recruitai.bat`, for Task Scheduler) writes one
      zip with the database (`pg_dump` custom format, or a SQLite copy), the resume files and a manifest; encrypted as
      `.zip.enc` when the key is set; the last `BACKUP_KEEP` (14) kept. `--open FILE DIR` unpacks one for restoring; the
      steps are in the user manual. The database password is passed to pg_dump in its environment, never on the command
      line.
- [x] Error log (built 2026-11-14): `logs/recruitai.log`, rotated at 1 MB, five kept. Errors are logged as their type and
      the frames of our own code where they happened, never their message (a database error quotes the row it refused);
      a password-reset token in a path is blanked. Before this, unhandled errors were printed with their message.
- [ ] Performance check against the 10-second target; monitoring that alerts someone (needs the host).
- [ ] Deployment (Docker), HTTPS.
- [x] User manual (`docs/USER_MANUAL.md`) and README rewritten for the whole system (gap-review item 9); the final report
      was written outside the repository.
- [ ] Optional: wrap the workflow in LangGraph for the agent framing.

## Gap review, 2026-11-25 — schools, departments and openings (built; not yet committed)

Found in a brainstorming pass with the user. Built 2026-11-25 (`backend/schools.py`, migration 0014); interviews next.

- [x] **Schools page** (university administrator only, `/admin/schools`): add a school, correct its name, faculty and
      regulators, close it and open it again. A closed school is offered for no new opening, policy criterion or grant,
      and its openings still open are closed with it; its old openings, applications and grants stay and can be read
      (it is still offered for grants, marked closed, so someone can be given access to read them).
      Re-running the seed no longer overwrites a school that already exists.
- [x] **Departments under their school** on the same page: add, rename, close. The opening form picks a department from
      a list instead of a typed name, so HR no longer creates departments by typing (option A).
- [x] **Optional opening details**, shown to applicants: description, subject or specialisation, pay level, further
      requirements, number of posts, and posts reserved by category. None is required to create an opening.
- [x] **Cancel an opening**: a state of its own, with a reason, separate from closing. A cancelled opening cannot be
      reopened and takes no applications; those already received are kept.

## Gap review, 2026-11-25 — interviews (built; not yet committed)

Agreed with the user the same day. Left for later: the full appointment (offer) letter, and what the panel sees set per
school or opening (it stays one setting for the university). Then the candidate side and reports.

- [x] **Panel per opening**: HR (edit level) puts interviewer accounts on an opening's panel. An interviewer sees only the
      short-listed candidates of openings whose panel it is on; a school grant no longer decides it.
- [x] **Scheduling**: date and time, in person or online, and the place or link, per short-listed candidate; reschedule.
- [x] **Invitation email**: drafted when an interview is scheduled (again when rescheduled); HR approves it before it goes.
- [x] **Marks**: each panel member marks each candidate on fixed criteria (subject knowledge 30, teaching ability 25,
      research 25, communication 20; total 100), with comments, once the interview has begun. The app averages them.
- [x] **Attendance**: HR marks a candidate absent. An absent candidate is off the merit list until HR reschedules or
      records "Not selected" with the reason "did not attend the interview". Nothing is decided automatically.
- [x] **Merit list**: by average marks, high to low; equal averages share a rank, each on its own row (1, 2, 2, 4), the
      earlier application first.
- [x] **Final result**: Selected, Waitlisted or Not selected, recorded by an account with approve rights over the opening
      (administrators, school or department HR at approve level), never by an interviewer. A result email is drafted
      (Selected says the appointment letter follows); HR approves it. Marks are never sent to the candidate.
- [x] **Access ends**: once a result is recorded, the panel no longer sees that candidate and cannot change marks.

## Gap review, 2026-11-25 — sending to many candidates (built; not yet committed)

Asked for by the user after the interviews build: send to selected candidates in one click, for any reason.

- [x] **Own message to a group**: HR writes one message and chooses a group (everyone, short-listed, not short-listed,
      interview arranged, selected, waitlisted, not selected) in one or more openings. One email per candidate, with
      their name, reference and post filled in. Each is a draft; approving still sends it. Or HR ticks the candidates
      one by one, from any opening it may change; "Write to this candidate" on an application starts with that one ticked.
- [x] **Filter by kind**: the emails page lists one kind at a time when asked (acknowledgements, decisions, invitations,
      results, messages), so "Tick all" ticks only that kind.
- [x] **Letters across openings**: one page with every letter waiting, from all the openings an account may see, with
      the same filter, ticking and one-click approve and send (only where the account may approve).
- [x] **Schedule many at once**: tick candidates, give a start time, a slot length, the mode and place; each gets the
      next slot and an invitation draft.

## Gap review, 2026-11-25 — the shortcomings found by the end-to-end check (built; not yet committed)

The user kept all 21 schools (they match the university's website) and asked for every shortcoming to be fixed.

- [x] **Schools page**: a search box, and each school folded to one line until opened.
- [x] **Interview clashes**: an interview has a length (30 minutes unless HR says otherwise). Arranging one that
      overlaps another interview of the same opening, or one a member of its panel sits on, is refused, naming the clash.
- [x] **Posts and reserved posts**: where an opening states its posts, "Selected" is refused beyond them, and refused
      when it would leave too few posts for reserved ones not yet filled (SC, ST, OBC-NCL and EWS together; PwD on its own).
      Where posts are reserved, a candidate whose category is not recorded cannot be selected until it is. The
      Interviews page shows posts filled against posts stated.
- [x] **The panel's schedule by email**: a button sends each panel member the list of their interviews. It is staff
      mail, not a letter to a candidate, so it is not a draft; it needs a mail server.
- [x] **Marking criteria**: kept by HR administrators on the University criteria page. An opening takes a copy when
      its first marks are entered and keeps it, so candidates of one opening are always marked on the same scheme.
- [x] **One candidate's message**: any letter waiting can be opened on its own page and changed, approved or
      discarded, including one drafted from a group message.

## Gap review, 2026-11-26 — the candidate's side (built; not yet committed)

Chosen by the user from six candidate-side gaps: 1, 2, 5 and 6 now; correcting an application (3) and uploading
documents (4) later.

- [x] **A private link per application**: a signed address only the candidate has, shown on the "Application
      received" page and, once the site has a public address, in the acknowledgement and the interview invitation.
      A lost link is sent again to the address on the application (fixed wording, no finding in it, like the
      acknowledgement). No passwords.
- [x] **Status page**: where the application stands, in plain words, saying only what HR has already sent the
      candidate; never ahead of a letter.
- [x] **Withdraw**: the candidate withdraws from that page, after a confirmation; unsent letters are dropped.
- [x] **Reply to an invitation**: "I will attend" or "I cannot attend", with a note; shown to HR beside the
      candidate on the Interviews page.
- [x] **Privacy notice** on the application form, ticked before applying. A draft for the university to approve;
      how long data is kept and whom to contact are settings the university fills in.

## Gap review, 2026-11-26 — the fuller application form, documents and checking (built; not yet committed)

Agreed with the user: no changes after submitting; mistakes are prevented at the form instead.

- [x] **Step 1, the form**: email and phone typed twice; education (UG, PG, Ph.D.: degree, subject, university or
      college, year, percentage or CGPA with its scale), Ph.D. status (awarded, thesis submitted, none), NET/SET/SLET
      (exam, subject, year), posts held (institution, post, from, to). A "check your details" step before
      submitting, warning that nothing can be changed afterwards. Only on the university's own form: an emailed
      resume, a Google Form or an HR upload has none of it.
- [x] **Step 2, documents**: a photo always; the Bachelor's and Master's certificates always; the Ph.D. certificate (or proof of
      submission), the NET/SET certificate, the caste or category certificate, the disability certificate and
      experience letters whenever the form claims them; a publication list if the candidate wishes. PDF, JPG or PNG;
      2 MB a document, 500 KB the photo, 15 MB in all; stored encrypted. The interview panel sees the photo.
- [x] **Step 3, checking**: HR marks each document "checked: matches" or "problem" with a note; what the form
      states is compared with what is read from the resume and differences are flagged to HR; the merit list warns
      where a document is unchecked or flagged.

## Gap review, 2026-11-26 — finishing a hiring round: reports, the offer, follow-ups (built; not yet committed)

Chosen by the user: everything below; the email code (OTP) is left until the college mail works on the live site.

- [x] **Merit list download** for the Selection Committee: a page to print or save as PDF, and an Excel file: rank,
      reference and name, category, each member's marks by criterion, the average, the documents' check, the result,
      and lines for the committee's signatures.
- [x] **Appointment letter**: HR gives the joining date, the date to answer by and where to report; the letter is drafted
      for approval like the others. The candidate accepts or declines on their private link; HR sees the answer.
      A draft wording until the university gives its own.
- [x] **Interview results in the dashboard and the Excel download**: interviewed, absent, selected, waitlisted, not
      selected, offers accepted.
- [x] **Reports page**: posts against selections by reserved category, per opening; and the time each stage takes
      (application to decision, decision to interview, interview to result, result to the candidate's answer).
- [x] **Printable record of an opening**: the post and dates, every application and its decision with who made it, the
      panel, marks and results, the letters sent and the offers answered.
- [x] **What the panel sees, per opening**: an opening may set its own; otherwise the university's applies.
- [x] **Asking for details and documents**: for an application that came by email, Google Form or HR upload, HR asks
      the candidate, who fills in the same statements and uploads the same documents on their private link.

## Part A of manual testing — accounts and passwords (asked 2026-11-27; built 2026-11-27, not yet committed)

Noted during part A of the user's testing and built, at the user's word, before part B.

- [x] **Fault found in A11, fixed first.** An account uses only the access its kind can use (`access.usable_grants`, applied
      in `principal_of`, so everywhere access is decided): Department HR its department grants only; interviewers and
      administrators none. Changing the kind removes the grants the new kind cannot use and says how many. Granting a
      school to an interviewer or an administrator is refused. The two records it had left (Yash shah 3's whole-school
      grant, Shourya shah's grant) were removed from the trial database.
- [x] **Stronger passwords** (`access.password_problem`), wherever a password is set (own change, temporary password,
      reset or welcome link, first setup): 10–200 characters; a capital letter, a small letter, a number and a symbol;
      not a common password (also with its numbers and symbols taken off: "Password@123"); no character four times in a
      row and no run of five (abcde, 12345, qwert, backwards too); not built from the person's name or email (any part of
      three letters or more), nor from MIT or ADT standing alone, nor RecruitAI. Passwords set before keep working.
      The rules are listed under the password box and ticked as they are met **only where a password is set** — never on
      the sign-in page; each refusal names the rule.
- [x] **An account in one step.** Add an account asks what the kind needs: School HR and Department HR one or more rows of
      school, department and level ("Add another school"; Department HR must choose a department); administrators and
      interviewers nothing (interviewers see their panels). An HR account is not made without a school.
      How they get in: **"Email them a link to choose their own password"** (when mail is set up) or **"I will give them a
      temporary password"**, with **Make one for me** and **Copy**. After creating, a summary: who, kind, what it may see,
      and how they get in (or that the email could not be sent and what to do).
- [x] **A welcome email** on creation, whenever mail is set up, to the account's own address (staff mail; in test
      mode to the test address since 2026-12-04): a one-time link to choose their own password, valid for **3 days** (`access.welcome_link`; a reset
      link stays 30 minutes). The link uses PUBLIC_BASE_URL when set, else the address the page was opened on.
- [x] **A level changed in place.** The Change sheet lists each grant with its level, **Save** and **Remove**; "Add a
      school or department" stays below it.

## To build later, when the user says (noted during manual testing; not started, so as not to disturb it)

- [x] **School HR may create interviewer accounts** (asked 2026-11-27, part B; "that we will do after testing").
      Today only the university administrator creates any account; HR puts existing interviewer accounts on a panel.
      Allow a School HR account to create **interviewer accounts only** (an interviewer sees nothing until put on a
      panel, which HR controls anyway), so an outside expert can be added without asking the administrator. The new
      account is listed in Accounts for the administrator, who can still change or close it. School HR still may not
      create Department HR or any other kind: those can decide and approve, so the administrator stays the one gate.
      Built 2026-12-06, at the user's word ("lets start this"): on an opening's Interviews → Panel and settings,
      **Someone new? Make an interviewer account** (name, email) makes an interviewer account and puts it on that panel
      (`access.create_interviewer`, route `/hr/openings/{id}/panel/new`). Whoever may change the opening may do it (School
      HR, Department HR for its department, HR administrator), as for adding to a panel. No password: a welcome link
      (staff mail, so in test mode only to the test address); without email set up it is refused and says to ask the
      administrator. `users.created_by` (migration 0022) keeps who made it; Accounts shows "Made by … from an opening's
      panel". A known address is refused (an interviewer already on the panel is said so). `/admin/` stays the
      administrator's alone. Tests: tests/test_backend_interviewer_accounts.py.
- [x] **Schools page: the departments list looks broken** (found in testing C1, 2026-11-27). In an opened school, the
      Departments table runs past the right edge of the school's card (the "Change" heading and the Close buttons
      stick out). Each department is shown as a full-width text box with **Rename** under it and **Close** far off to
      the right, so it reads like a form rather than a list. Instead: one line per department with its name as text
      and **Rename** and **Close** side by side; Rename turns the name into a box in place (Save / Cancel). Keep it
      inside the card at every width, and check the phone width too.
- [x] **"Its application form" leaves HR with no way back** (found in testing E6, 2026-11-29). The button (on the
      opening's head, `_opening_head.html`, and in the Openings list's menu, `hr_home.html`) opens the public
      candidates' page in the same tab; that page has only "All openings", so HR can return only with the browser's
      Back. The button already shows an "opens elsewhere" icon. Open it in a **new tab** (`target="_blank"
      rel="noopener"`) so the HR page stays put; check the same for any other link from HR pages to the public pages.
      Both built 2026-11-29 at the user's word after part E ("you start with the gaps then we will move to f").
- [x] **Ask for the email and the phone once on the application form** (asked 2026-11-29, testing F1). Today the form
      asks "Email address again" and "Phone number again" and refuses a mismatch (`intake.py`, `email_confirm` /
      `phone_confirm`). The user wants each asked once, since "Check my details" shows everything before it is sent.
      Remove both boxes and their checks; update F1 and F3 in docs/MANUAL_TESTING.md and the tests that send them.
- [x] **A clearer answer when someone has already applied** (asked 2026-11-29, testing F6/F7). Today a second
      application to the same opening comes back as a form error: the red banner "Please correct the highlighted
      fields. Nothing has been submitted yet.", the whole form again, and a red line under the email naming the earlier
      reference (APP-0000xx). Nothing is wrong to correct, so the words mislead; and naming the reference to anyone who
      types that address tells them that person has applied. Instead: a plain page or notice, not an error, such as
      "You have already applied for this opening. Your application is being considered; there is no need to apply
      again. Your private link was emailed to you when you applied; lost it? Send it again" (to the address on the
      application, through the existing send-the-link-again page). Do not show the reference there, and do not show
      the form again. The same for Back-and-submit-again (F6).
- [x] **"Subject or branch"** on the form's UG and PG degrees, with examples (suggested in F1, agreed 2026-11-29).
- [x] **A "Pursuing" answer for the Ph.D.** ("Pursuing: registered, thesis not yet submitted"; suggested in F1, agreed
      2026-11-29). It asks no details, counts as no Ph.D. for eligibility (as before), and agrees with a resume read as
      registered or pursuing; HR sees "Ph.D.: pursuing" in what the candidate stated.
      These four built 2026-11-29 at the user's word after part F ("okay, start").
- [x] **Don't ask for a teaching total when there is no teaching experience** (asked 2026-11-29, before part G, on
      APP-000011). Today "Teaching experience stated (years)" is put to a person whenever no teaching post can be
      dated, even when there are no posts at all. Two cases:
      - *Application form:* the applicant listed no posts held, so they have said they have none. Then do not ask;
        count 0. (The form already requires dates on every post it lists: from, and to or "till present". Only the
        resume reading can lack dates.)
      - *Resume uploaded by HR (no form):* the user's decision: when the resume lists no teaching post, count 0
        directly, without asking. The application says so ("No teaching posts found in the resume: counted as 0"),
        and it can still be corrected (Read it again, or the posts editor).
      Built 2026-11-30 at the user's word ("first complete this"). APP-000011's resume had "Teaching Assistant"
      read without dates and her form lists no post, so the form's word is what settles it there.
- [x] **A clear way back on every page** (asked 2026-11-30, before part G: "many pages don't have a going back to
      previous page button"). Today pages inside an opening or an application have a small grey trail at the top
      ("Openings › OPN-00003 › APP-000011"), easy to miss and gone once the page is scrolled. Pages with none:
      Inbox, University criteria, Schools, Accounts, Password, Reports, Short-listed candidates (the interviewer's
      list), and the "Not allowed" and error pages; the candidates' pages have only "All openings" in the header.
      To agree with the user: a visible "← Back to …" link at the top of every page below the menu's own pages
      (named for where it goes, not the browser's Back), and "Go back" on the refusal and error pages.
      Built 2026-11-30 at the user's word after part H: a "← Back to …" button at the top of every page but Home and
      the candidates' list of openings (an opening's pages → that opening; an application → its opening; Openings and
      the More pages → Home; the candidates' pages → all openings); the trail stays beside it on a computer and is
      left out on a phone. "Go back" on the refusal and error pages appears when the page before was this site's.
- [x] **Wider From and To boxes in the posts editor** (asked 2026-11-30, testing H8, APP-000012). On the application's
      Resume details → "Correct the dates or type of a post, or add a post", the From and To boxes are too narrow:
      dates show cut off ("07-20", "26-10"), so HR cannot read what they are correcting. Make them wide enough for
      DD-MM-YYYY (with room to spare on a phone, the rows can stack).
      Built 2026-11-30: each box fits a whole DD-MM-YYYY and says so as its placeholder.
- [x] **A stray ", ." in "No form answers"** (seen 2026-11-30, testing H9, APP-000012, Form answers tab): "…has not
      stated their education, Ph.D., NET/SET or posts, ." ends in a leftover comma (`review.html`). Should end "…or
      posts."
- [x] **The same person in two openings is not a problem to stop for** (asked 2026-12-01, testing I1, APP-000016).
      The user: one person applying for different posts is fine; a duplicate is the same person twice in **one**
      opening, and that should not be allowed. Today any resume whose email matches another candidate is held in
      "Fields to check" with "Possible duplicate of an existing candidate" until HR joins or keeps apart, even when
      the two applications are for different openings. Proposed (to agree with the user):
      - *Different openings, same email:* no hold. Joined as one candidate on its own, assessed at once; each
        application says "Also applied for OPN-00002 (Professor)", linking to the other.
      - *Same opening, same email* (an HR upload or an emailed resume of someone who already applied there; the
        form already refuses this): held with a plain question, "Already applied to this opening", and a choice
        of which copy to keep (the other is withdrawn).
      Built 2026-12-01 as the user then put it, simpler: every applicant has their own email, so the same email is
      the same person, joined at once with no question (no "keep apart"), whether HR uploaded the resume or the
      applicant used the form. One applicant applies once to an opening: a second copy in the same opening is held
      as "Already applied to this opening (APP-…)" with **Withdraw this copy**; withdrawing the earlier copy instead
      joins the held one and assesses it. Each application names the person's others ("Also applied for …").
- [x] **Make "Write to candidates" clear** (asked 2026-12-02, testing K9: "very confusing"). Seen on /hr/messages/new:
      - Two ways of choosing are on one long page at once (openings + a group, *or* candidates ticked below), each
        with a note saying the other is ignored; ticks made while a group is chosen are silently ignored.
      - The tick list shows every application of every opening, whatever opening is ticked above; long, and the
        same person appears once per application.
      - Nothing says how many letters will be drafted, or to whom, before pressing Draft.
      - Narrow form on a wide screen: the table squeezes (OPN-/00003 on two lines), the right half is empty.
      - Subject and message are at the very bottom, far from the choice.
      Proposed (to agree with the user): first choose **how**, as two tabs, showing only that one's controls:
      *A group* (opening + group, with a live line "12 candidates will get a draft" and their names to open), or
      *Pick candidates* (the list narrowed by an opening choice and a search, a "3 ticked" count). Then the subject
      and message, the {name}/{reference}/{post}/{school} chips clickable to insert. A wider layout so the list
      reads in one line per candidate.
      Built 2026-12-02 at the user's word after part K, as proposed: "1. Who it is for" with two tabs, **A group of
      candidates** (openings, then which candidates, and the live count with "See who") and **Candidates I pick**
      (an opening choice, a search, "N ticked"; a ticked candidate stays in view); "2. The message" with chips that
      insert {name} and the rest where you are typing. Only the tab chosen counts when drafting.
- [x] **Ask every candidate without form answers at once** (asked 2026-12-02, testing K12). Today "Ask the candidate
      for their details" drafts one request per application, from each application's page; "Write to candidates"
      cannot do it, as each letter carries that candidate's own private link. Add on an opening's page: **Ask all
      candidates without form answers for their details** → one "Request for details" draft for each HR upload or
      emailed resume not yet asked (and not withdrawn), saying how many were drafted; they are approved together on
      Letters as now.
      Built 2026-12-02: a box on the opening's page, "N candidates came without the form's answers", with **Ask them
      all for their details**; it goes once everyone has been asked.
- [x] **"Write to candidates": dropdowns instead of long lists** (asked 2026-12-02, after the redesign; the user chose the
      tick-list dropdown). In the "A group of candidates" tab, the openings and the groups take most of the page as
      lists. Make them two dropdowns on one line:
      - **Opening**: a dropdown that opens a list of tick boxes (any mix of openings, as now); closed, it says
        "2 openings chosen" (or the one opening's reference, or "Choose openings").
      - **Candidates**: an ordinary dropdown of the seven groups (one choice).
      The "N candidates will get a draft" line and **See who** right below them. Works with the keyboard and on a
      phone; without scripts the tick boxes simply show.
      Built 2026-12-02 at the user's word ("start doing it"): a click elsewhere or Escape closes the openings list.
- [x] **The private link in the acknowledgement** (asked 2026-12-04, testing L1, APP-000017). The "received" page shows
      the link once, and says an acknowledgement is on its way; the user expects the link in that letter too, so a
      candidate who leaves the page without copying it still has it. The letter already carries it, but only when the
      site's public address is set (`PUBLIC_BASE_URL`, `applicant.full_link`); here it is not, so APP-000017's letter
      went without it. The interview invitation and the offer letter leave it out the same way, while the request
      for details and "send my link again" fall back to the address the app answers at. Make every candidate letter
      carry the link: without `PUBLIC_BASE_URL`, use the address the app runs at (http://127.0.0.1:8000 here).
      Built 2026-12-04 at the user's word after part L: `LOCAL_BASE_URL` (default http://127.0.0.1:8000) when
      `PUBLIC_BASE_URL` is empty, so the acknowledgement, invitation and offer always carry the link.
- [x] **"Please give your details" opens already filled in from the resume** (asked 2026-12-04, testing L3, Nishant
      Gajanan Deshmukh, OPN-00004). The candidate's page asks an HR-uploaded candidate for their education, Ph.D.,
      NET/SET and posts in empty boxes, though most of it is already in the resume that was read; the user found the
      retyping pointless. Instead: fill the boxes from what was read (degrees, subject, university, year, result;
      Ph.D.; NET/SET; posts with dates), say so at the top ("We have filled in what we read from your resume: check
      it, correct anything wrong and fill in what is missing"), and leave empty what the resume does not settle
      (here: Ph.D. status, as a PET pass is not a Ph.D.; NET/SET, not mentioned). What they send is still their own
      statement, compared with the resume as now.
      Built 2026-12-04 (`applicant.details_from_resume`): degrees, results (a CGPA above 5 taken as out of 10), Ph.D.
      when read as awarded, submitted or registered, NET/SET when read, and posts with month dates; a bare year is
      left for the candidate.
- [x] **A false "form and resume differ" on experience** (seen 2026-12-04, testing L3, APP-000006). After the details
      were given, Form answers says "the posts listed on the form come to 5.4 years; the resume states 0 years of
      teaching". Both his posts are industry (Lead Operations Officer, June 2023 to now; Trainee Engineer, Aug 2021 to
      May 2023), so the form and the resume agree. The check (`crosscheck.py`, end) sets the total of **all** posts on
      the form against the resume's **teaching** years alone, so anyone with industry posts is flagged. Compare like
      with like: the form's total against the total of all posts read from the resume (teaching and industry), and
      say nothing when they agree.
      Built 2026-12-04: "the posts read from the resume come to N years"; no comparison when a post read has no start.
- [x] **HR cannot see who withdrew an application, or when** (seen 2026-12-04, testing L8, APP-000017). Rituja
      withdrew on her own page; HR's page says only "Withdrawn. Nothing waits for you on this application.", and its
      History tab lists only "Decisions at this gate" (her short-listing), not the withdrawal. The note "withdrawn by
      the candidate" (or "withdrawn by HR", or a second copy) is stored with the change of status (`gate1.withdraw`,
      `states.transition`) but shown nowhere. Show it: the box at the top says "Withdrawn by the candidate on
      04-12-2026 14:xx" (or by whom on staff), and History lists the withdrawal with the other steps.
      Built 2026-12-04: "Withdrawn by the candidate" (or the staff name, or HR) with the time; History has "Withdrawn".
- [x] **In test mode, every email goes only to the test address, staff mail included** (seen 2026-12-04, testing M9).
      **Email the panel their schedule** sent the schedule (candidates' references, names, times) to the
      interviewer's own address, because staff mail (`emails.send_to_staff`: the panel schedule, the new-account
      mail, the password-reset mail) is not redirected by `EMAIL_REDIRECT_TO`. The user's rule: "ANY mails should not
      go anywhere but only arrives in my account". While `EMAIL_REDIRECT_TO` is set, send staff mail there too,
      saying whose mail it is ("For: <name>"), and say so on the pages that send it, as the letters do.
      Built 2026-12-04, at the user's word ("Fix it now"): `emails.send_to_staff` sends to `EMAIL_REDIRECT_TO` with
      `[test copy; would go to <address>]` in the subject; the panel's confirm dialog, its result, the new-account
      summary and hint (`emails.staff_mail_goes_to`) and the "Forgot your password?" answer say so.
- [x] **The testing guide's M3 says "a few minutes ahead"** (seen 2026-12-04, testing M3/L6). Anwesha's interview
      was arranged at 17:07 for 17:10; by the time the invitation was sent and her page opened, the time had passed,
      so "Will you attend?" was gone and L6 could not be tried. Say "about 30 minutes ahead" in M3 (and L6).
      Built 2026-12-04, at the user's word ("start building gaps, before moving to n"): M3 now says about 30 minutes ahead,
      time enough to send the invitation and answer it in L6.
- [x] **"Your interview has taken place" once the time passes** (seen 2026-12-04, testing L6, APP-000011). The
      candidate's page says "Interview held … Your interview has taken place" as soon as the time is past, though
      nobody has recorded that she came (`applicant.py`, the status box). Say what is known: "The interview time has
      passed. The result will be sent to you by email."
      Built 2026-12-04, at the user's word ("start building gaps, before moving to n"): the headline is "Interview time
      passed", and the text says only that.
- [x] **A row says "Interview to come" when its invitation cannot be sent** (seen 2026-12-04, testing M6,
      APP-000013 Kavita). Her invitation is drafted but she has no email address (the Letters page says "No address.
      Enter one on the application's page."); the Interviews row's next step skips a letter with a problem
      (`web._next_step`) and says "Interview to come", as if all were well. Say so instead, in red: "No email
      address: add one", linking to the application.
      Built 2026-12-04, at the user's word ("start building gaps, before moving to n"): the row says "No email address: add
      one" in red; a letter with another problem says "Letter to finish".
- [x] **The refusal page tells an interviewer "of its school"** (seen 2026-12-04, testing M10). Shourya, on
      `/hr/openings/3`, is told "It sees the short-listed candidates of its school" (`access.py`), but an interviewer
      sees the candidates of the openings whose panel they sit on. Say that.
      Built 2026-12-04, at the user's word ("start building gaps, before moving to n"): it says "the openings whose
      interview panel it sits on".
- [x] **"Back to the openings" on the refusal page leads an interviewer to another refusal** (seen 2026-12-04,
      testing M10). The button goes to `/hr/openings`, which an interviewer may not open (`refused.html`). For an
      interviewer: "Back to my candidates", to `/interview`.
      Built 2026-12-04, at the user's word ("start building gaps, before moving to n"): an interviewer is offered "Back to
      my candidates" (`/interview`).
- [x] **Signing in can land on a page the account may not open** (seen 2026-12-04, testing M10). Shourya signed in
      on the sign-in page and was taken straight to `/hr/openings/3`, refused ("Your account does not allow this").
      The sign-in page carries the page asked for before (`/login?next=…`, set when a signed-out browser opens an HR
      page), and `login` sends every account there (`web.py`, `_safe_next(next)`). After signing in, go there only if
      this account may open it; otherwise to its own start page (`/interview` for an interviewer).
      Built 2026-12-04, at the user's word ("start building gaps, before moving to n"): `web._landing` checks the page with
      `access.authorise` first; one the account may not open sends it to `/`, its own start page. The same when an
      account already signed in opens the sign-in page.
- [x] **The Interviews tab is overwhelming and confusing: redesign it** (the user, 2026-12-04, testing M12-M15: "very
      worst and overwhelming, confusing"). Everything is stacked on one long page: the panel, "Arrange several
      interviews at once" (its form open), "What this panel sees" (its long list of parts), the merit list, then the
      candidates; and a candidate's row opens into several forms at once (Move the interview, Record the result,
      the letters), each with its own explanation lines. Seen with it: Kavita, marked absent at 18:30, still offers
      **Read and approve** for the invitation to that same past interview; and her Record the result form says
      "Selected is not offered: … only after the panel has entered marks" though she was absent. Redesign: split
      the page by task (for example the candidates and their next step first; the panel and what it sees in one
      settings place; the merit list on its own), open on a row only the one form its next step needs, keep a
      letter that can no longer go (an invitation to a past or absent interview) out of the way, and cut the
      repeated help text. Plan the design with the user before building.
      Planned with the user 2026-12-04:
      1. Three sub-tabs inside Interviews: **Candidates** (opens first), **Merit list**, **Panel and settings** (the
         panel, emailing their schedule, and "What this panel sees").
      2. Candidates grouped by who acts, from the row's next step: **Needs you**, **Waiting on someone else** (the
         candidate or the panel), **Done** (folded). "Arrange several at once" is a button above the list, its form
         closed until pressed.
      3. An opened row shows only the form its next step needs (arrange, record the result, make the offer, approve a
         letter); the other actions (move the interview, mark absent, change the offer, open the application) sit on
         one small "More" line. A letter that can no longer go (an invitation to a past or missed interview) is not
         shown; for an absent candidate, Record the result offers Not selected without explaining why Selected is
         missing.
      4. One folded "How interviews work" note at the top; the hints under each form are cut, keeping only errors and
         warnings.
      Built 2026-12-04, at the user's word ("Build it now"): `interviews.html` has the three parts as tabs
      (`ui.tabs`; a link to something inside a part opens that part); `web._who_acts` groups the rows and
      `web._row_forms` picks the forms a row opens on (a refused form stays open); `row["letters"]` leaves out a
      draft that can no longer go; `app.js` opens the Done fold when a link points into it. Tests in
      `test_backend_testing_gaps_m.py` and `test_backend_opening_tabs.py`.
- [x] **A mark changes by itself when the page is scrolled** (seen 2026-12-04, testing M17, APP-000015). Shourya
      typed 30 in Communication (0 to 20) and it became 7 without being typed. The marks are number boxes
      (`interview_record.html`, `type="number"`); in Chrome and Brave, turning the mouse wheel over a box that has
      the cursor changes its value, so a panel member scrolling the page can silently change a mark before saving.
      Make the wheel scroll the page and never change a mark (for example: a text box with `inputmode="numeric"`,
      checked on saving as now; or drop the focus when the wheel turns over a number box). The browser's own "must
      be less than or equal to 20" refusal on saving worked.
      Built 2026-12-04, at the user's word ("start building gaps, before moving to n"): `app.js` drops the focus from a
      number box when the wheel turns over it, so the wheel scrolls the page and never changes a mark.
- [x] **The merit list on the Interviews tab leaves out the name of a candidate HR uploaded** (seen 2026-12-04,
      testing M17, APP-000015). Row 2 shows "APP-000015" with no name. The page prints only the name typed on the
      application form (`interviews.html`, `r.a.applicant_name`); Mahendra's resume was uploaded by HR, so his name
      is only the one read from the resume. Everywhere else, and on the printed merit list (`merit.py`), the name
      read from the resume is used when the form gave none. Do the same here.
      Built 2026-12-04, at the user's word ("start building gaps, before moving to n"): the row uses the name read from the
      resume when the form gave none.
- [x] **After the offer is sent, "Change the offer" unlocks "Change the result"** (seen 2026-12-04, testing M19-M20,
      APP-000011). The offer letter was sent at 19:29 (as a test copy) while the result letter was still a draft;
      at 19:31 **Change the offer** was used, which drafted a new offer letter. Since then **Change the result**
      is offered again (Waitlisted, Not selected), though the candidate already holds a sent offer: the lock
      (`interviews.result_problem`) looks only at the newest offer letter, which is now an unsent draft. Also: the
      offer letter can be sent before the result letter, and "Change the offer" after a sent offer says nothing of
      the offer already sent. Fix: once any offer letter or result letter has gone, keep the result locked; a
      changed offer after one was sent is a revised offer ("replaces the offer sent on …"), said so on the page and
      in the letter; and send the result letter before (or with) the offer letter.
      Seen with it (19:41): the candidate's page shows no offer at all ("Interview held"), because it too looks
      only at the newest offer letter (`applicant.py`), a draft; and HR's row says "Offer made; waiting for the
      candidate's answer" though the offer letter in force has not been sent. And (19:43) even with the changed offer
      sent, the page still shows "Interview held": it shows an offer only once the result letter has been sent, and
      that was still a draft. So an offer sent before its result letter stays hidden from the candidate, with
      nothing on HR's side saying so.
      Built 2026-12-04, at the user's word ("start building gaps, before moving to n"): the result stays locked once any
      offer letter has gone (`emails.last_sent`); an offer letter cannot be sent before the result letter ("Send the
      result letter first"; ticked together, the result goes first); a changed offer after one went says in the letter
      that it replaces the one sent on that date, and HR is told so; HR's row says "Offer sent; waiting for the
      candidate's answer" only when the offer in force has gone, else "Offer recorded; its letter has not gone yet";
      the candidate's page shows an offer once one has gone (also one sent before its result letter, as in testing),
      and while a changed offer is unsent it says "The offer of appointment is being revised", with no answer buttons.
- [x] **HR cannot record a candidate's category, though the app tells HR to** (seen 2026-12-04, setting up M16,
      APP-000006). For a resume HR uploaded there is no form, so category, state and study leave stay empty
      (`intake.hr_upload`), and the application page only shows "Category: Not given" (`review.html`): nothing lets
      HR record it, and the candidate's details form keeps it as it is (`my.html`, a hidden field). Yet selecting
      such a candidate for an opening with reserved posts is refused with "Record it on the application's page
      first" (`interviews.posts_problem`). Let HR record category (and state, study leave) on the application
      page, kept in History with who and when; and let the details form ask the candidate for it.
      Built 2026-12-04, at the user's word ("start building gaps, before moving to n"): after HR's decision and until the
      interview result, the application page's side panel has "Record the category, disability status or state"
      (`gate1.record_answers`), each change kept under History with the value before and after and who made it. Before
      the decision, "Form answers not yet entered → Enter them now" already did this (study leave included). Not
      built: the candidate's details form asking for the category (HR records it).
      Tightened 2026-12-04, checking before the commit: the category and disability status also lower the Master's
      marks floor (UGC cl. 3.4, 3.5) and the score bands, so after the decision they are only entered where none was
      recorded; correcting one goes through "Reopen this decision" (assessed again), and if the assessment had left its
      outcome open for want of it, HR is told to reopen. The state can be entered and corrected.

- [x] **An opened candidate row on the Interviews tab is still messy** (the user, 2026-12-04, after the redesign,
      APP-000023 Meena, offer sent: "this part is also more/most messy"). The redesign changed the page around the
      rows (parts, groups, one form per next step) but not the inside of an opened row, which still stacks: the
      interview line (repeating the summary), the offer status, each letter on a full-width line with **Read** at
      the far edge, the marks table, and under **More** the whole offer form with a long yellow warning, full-width
      boxes and an empty notes box. Fix: a compact row body in two columns (where it stands: one status line, the
      letters as one short list; what to do: the one action as a button that opens its form), the marks as one line
      that opens the table, the form narrower with the optional notes folded, the warning one line.
      Built 2026-12-04, at the user's word ("Fix it now"): the row body is two columns, where it stands (one status
      line; each letter one short line with **Read**; "Marks … · See the marks" opening the table) and what to do
      ("To do: …", "Nothing to do now: …", the place and length, **Open the application**); the form the next step
      needs below them; any other action is a small button ("Change the offer…") that opens its form under it. Forms
      are at most 46rem wide; the offer's notes box is folded unless it has text; the warning is one line.

- [x] **The opening's record and digest misreport withdrawn candidates and some letters** (testing N1–N4,
      2026-12-05, OPN-00004):
      - The record shows "Screening decision: Not decided" for APP-000018–020, though HR approved all three on
        04-12-2026. `gate2.final_decision` returns nothing once an application is withdrawn, and
        `reports.opening_record` uses it. Fix: show the last decision made, whatever the status now is.
      - The record shows "Average 75, rank None" for a withdrawn candidate with marks. The merit list leaves out
        withdrawn candidates, and `opening_record.html` prints the missing rank as "None". Fix: "not ranked
        (withdrawn)".
      - Under Letters sent the record shows "REQUEST, 04-12-2026": the "Request for details" kind is missing from
        `LETTER_WORDS` in `opening_record.html`.
      - The record shows "withdrawn by The candidate", with a capital letter mid-sentence.
      - The record shows "Offer: Made, not answered" for APP-000019, whose offer letter was discarded and never went.
        Fix: say whether the offer letter went.
      - The digest's "Emails to candidates: 1 sent, 0 approved, 3 drafted" counts only the screening-decision email.
        The opening's other letters (result, offer, invitation) are left out. Fix: call it "Screening-decision
        emails".
      Built 2026-12-05, at the user's word ("before moving to p, first fix gaps"): a withdrawn candidate keeps the decision in force when they withdrew
      (`gate2.decision_on_record`) on the record, the digest (shown, not counted) and the Excel file; their marks read
      "not ranked (withdrawn)"; every kind of letter has its name ("Request for details"); "withdrawn by the candidate"
      and "by the system"; an offer whose letter has not gone reads "Recorded; its letter has not gone" (record and
      Excel); the digest's count is headed "Screening-decision emails".
- [x] **The Excel export: interview attendance and phone numbers** (testing N4, 2026-12-05, OPN-00004.xlsx):
      - The interviews sheet gives attendance "arranged" for interviews already marked (APP-000021–023 have marks
        and results). The interview's status stays SCHEDULED after marking. Fix: "held" once marks are in.
      - The contact_details sheet shows a phone as "'+91 9403252133", with the apostrophe visible. Testing N5, the
        name `=Test Name` (APP-000024) shows as "'=Test Name" on every sheet: not run as a formula, but not as typed. `export._safe`
        prefixes text starting with + or - so it cannot run as a formula. In .xlsx the cell is already text, so only
        "=" needs the guard there (`export.py`, `merit.py`). Fix: write such values as plain text cells, with no
        apostrophe (openpyxl takes a string starting with "=" as a formula unless the cell is set to text).
      Built 2026-12-05, at the user's word ("before moving to p, first fix gaps"): `export.append_row` (used by the export and the merit list) writes text
      exactly as typed, and a cell starting with "=" is kept as text, so it never runs as a formula; an interview with
      marks reads "held".
- [x] **A letter that can no longer be sent is still counted as waiting for approval** (testing O2, 2026-12-05):
      APP-000022's interview invitation says on the Letters page "This letter no longer applies … It cannot be sent",
      yet Home counts it among "6 Letters to approve" and Openings among "OPN-00004: … 2 interview letters". Fix:
      leave such letters out of the counts (or count them apart as "to discard"), so the number is what HR can send.
      Built 2026-12-05, at the user's word ("before moving to p, first fix gaps"): `emails.waiting_for_approval` (Home, Openings, an opening's page) leaves out
      a letter that no longer applies; the Letters page still lists it with why, to be discarded.
- [x] **"Page not found" for a mistyped address looks signed out** (testing O4, 2026-12-05): signed in as an HR
      administrator, `/admin/accounts` (no such page; Accounts is `/admin/users`) showed "Page not found" with no menu
      and the buttons "See the faculty openings" and "Staff sign-in", as if the person were signed out. A refused
      page for a real address keeps the menu. Fix: for an address that matches no page, show the signed-in menu and
      "Back to Home" when someone is signed in.
      Built 2026-12-05, at the user's word ("before moving to p, first fix gaps"): the error page recognises who is signed in from the cookie (nothing more is
      opened), so it keeps the menu and "Back to the first page".
- [x] **The refusal for "What the panel sees" names the wrong pages** (testing O4, 2026-12-05): an HR administrator
      opening `/admin/views` is told "Only a university administrator manages accounts and schools", but the page sets
      which parts of the record the panel sees. One message serves every `/admin/` address (`access.authorise`). Fix:
      say "Only a university administrator decides what the interview panel sees" for `/admin/views` and
      `/admin/openings/{opening_id}/panel-view`.
      Built 2026-12-05, at the user's word ("before moving to p, first fix gaps"): as written.
- [x] **The candidate is told to send questions about their data to a no-reply address** (testing O5, 2026-12-05): the
      private page ends "Questions about your information: noreply…". `PRIVACY_CONTACT` is not set in `.env`, and the
      page falls back to `SMTP_FROM`, the sending address, which nobody reads. Fix: set `PRIVACY_CONTACT` to HR's real
      address before use; fall back to "Human Resources, <institution>" rather than the sender when it is not set.
      Built 2026-12-05, at the user's word ("before moving to p, first fix gaps"): the fallback is "Human Resources, <institution>", as the manual already said;
      `PRIVACY_CONTACT` is in `.env.example`. Still to do by the university: set it in `.env` to an address HR reads.
- [x] **Small things on the Openings page on a phone** (testing P1, 2026-12-05):
      - "Emails waiting for your approval" joins every part with "and": "1 decision letter and 2 interview letters
        and 1 message" (`emails.waiting_in_words`). Fix: commas, with "and" only before the last.
      - An opening's six counts (Total, To check, To assess, To decide, Decided, Unreadable) wrap unevenly on a
        phone, three, two and one to a line. Fix: two rows of three, or three rows of two, of equal width.
      - An opening's four parts (Applications, Interviews, Letters, Settings) wrap three and one on a phone, so
        Settings sits alone on a second line. Fix: one row that fits (smaller padding), or two rows of two.
      Checked by Claude in the browser pane at 375 px on the throwaway copy (2026-12-05): Home, Openings, an
      opening's four parts, Interviews with every row open, both applications with all five tabs, a letter, the
      Letters list, the application form and a private link are all exactly the screen's width, nothing off the
      side; ☰ opens the menu and More opens in place.
      Built 2026-12-05, at the user's word ("complete this then we'll move further"): `waiting_in_words` puts commas
      and one "and"; on a phone the six counts sit under their label in two even rows of three, and the four parts
      share one row (smaller type and padding; checked at 375 and 320 px).
- [x] **Small things found by the rechecks** (M22–M27, N6, N7, O6, O7, 2026-12-05; all passed):
      - An absent candidate's row opens on a form headed **Move the interview**, filled with the missed interview's
        date and time (in the past). Fix: head it "Arrange the interview again" and leave the date empty.
      - After **Change the offer**, until the new letter goes, the Full record and the Excel file still say "Made, not
        answered", though the candidate cannot answer. Fix: "Changed; the new letter has not gone".
      - A candidate's private page shows "Offer of appointment" twice, as the heading and again under it.
      Built 2026-12-05, at the same word: an absent candidate's form says **Arrange the interview again**, starts with no
      date and reports "Interview arranged"; `offers.in_words` gives the record and the Excel file "changed; the new
      letter has not gone"; every state of the private page was named twice (heading and badge), so the heading is now
      "Where your application stands" and the revising state is "Offer being revised" (amber).
- [x] **The application form's degree error gives the wrong example** (testing N5, 2026-12-05): an empty Bachelor's
      degree says "for example B.Sc. or M.Tech." (M.Tech is a Master's), and an empty Master's degree says the same
      (B.Sc. is a Bachelor's). `form_details._education` uses one example for both. Fix: B.Sc. or B.Tech. for the
      Bachelor's, M.Sc. or M.Tech. for the Master's, matching the hints above the boxes.
      Built 2026-12-05, at the user's word ("before moving to p, first fix gaps"): as written.

## Decisions

| Date | Decision |
|---|---|
| 2026-10-04 | Tech stack as in the table above; the document's stack was a reference, not a requirement. |
| 2026-10-04 | Replace the home-made ranking with the UGC Table 3A shortlisting score; add the Table 2 Research Score as a pass/fail threshold. |
| 2026-10-04 | UGC tables are transcribed from the gazette PDFs, not from memory. |
| 2026-10-04 | Primary intake is an in-app form; Google Forms and email are additional channels. |
| 2026-10-04 | Email is read over IMAP so the mailbox can change without code changes. |
| 2026-10-04 | No live Gemini calls without the user's go-ahead (free-tier quota). |
| 2026-10-06 | No OCR for now: a scanned resume is reported under Needs attention and a readable copy is asked for. |
| 2026-10-06 | The extraction prompt was changed once, with the user's agreement, for all Phase 4 fields together. |
| 2026-10-06 | An HR upload always stops at Gate 1 for the form answers; they are never taken from the resume. |
| 2026-10-07 | Reversed in part: an HR upload is not held for the form answers. They are still never taken from the resume; a person enters them, and the engine asks for one only when it would change the outcome. |
| 2026-10-06 | The engine answers met, not met or cannot be told. Anything it cannot tell goes to a person; it is never rounded. |
| 2026-10-06 | Until the mentor rules, the open readings are taken as listed under Phase 5, and scores are given as ranges. |
| 2026-11-14 | The project guide answered the 15 open rule questions (option A throughout; provisional, he may revise any). Impact-factor points add to the 8/10; an M.Tech/M.E. is Post-Graduation unless another Master's is held; a CGPA is never converted for UGC bands or the 55% floor; AICTE alone governs technical posts, with no UGC relaxation, short-listing table or cl. 3.11 deduction; AICTE First Class from 6.75; relevance is for the committee; the 2019 AICTE Regulation is enough for now; the UGC gazette prevails over the State G.R. and HR is told; eligibility is counted on the closing date unless the advertisement names another. Recorded per point in `rules_data.OPEN_POINT_DECISIONS` and in the transcription sheet. |
| 2026-10-06 | Disciplines with their own UGC clause (4.2 to 4.6) are chosen as such on the opening and assessed by a person until their rules are loaded. |
| 2026-10-08 | When a Gemini model stays overloaded through its retries, the next model in the pool is tried (reverses the earlier "do not spend the pool" choice for that one case). |
| 2026-10-08 | An application may be withdrawn at any stage; a message quoting an application's reference is correspondence, never a new application. |
| 2026-11-25 | Only the university administrator adds, changes and closes schools and departments. |
| 2026-11-25 | A closed school is hidden from new openings and criteria but its records stay readable (it can still be granted, so someone can read them); closing it closes its open openings. Closing a department does the same. |
| 2026-11-25 | Departments are managed under their school and chosen from a list on the opening (option A); typing a new name no longer creates one. |
| 2026-11-25 | Description, specialisation, pay level, requirements, number of posts and reserved posts are optional on an opening. |
| 2026-11-25 | Interview panel per opening; each interviewer marks on fixed criteria and the app averages; merit list high to low, ties share a rank. |
| 2026-11-25 | Interview results are recorded by accounts with approve rights; interviewers only mark. Result emails are drafted and approved like the others. |
| 2026-11-25 | An absent candidate is not decided automatically: HR reschedules or records "Not selected". Panel access to a candidate ends with the result. |
| 2026-11-25 | Group messages and bulk sending stay under Gate 3: every email, including one HR wrote for a group, is approved by a person before it goes. |
| 2026-11-25 | Interviews have a length and may not overlap for the same opening or panel member; selection respects stated and reserved posts; marking criteria are university settings copied to an opening at its first marks. |
| 2026-11-26 | Candidates use a private signed link instead of an account. The status page shows only what HR has sent. A lost link is re-sent without a person's approval (it states no finding). |
| 2026-11-26 | Eligibility is still assessed on what is read from the resume and checked at Gate 1 (option B); what the form states is for cross-checking, and differences are flagged. Nothing can be changed after submitting. |
| 2026-11-26 | Test mode works like the real app: a letter goes only to the test address, and the app then treats it as sent. The applicants in the trial data must never receive any mail (the user's rule). |
| 2026-11-26 | The clean-up plan for ease of use (docs/UX_CLEANUP_PLAN.md) is approved: a short menu with "More", Home as a to-do list, tabs on the opening and the application, letters approved in one place, fewer words; done in six steps, each shown before the next. |
| 2026-11-27 | A candidate sends only the resume: no photograph, certificates or other documents, on the form or on their own page (reverses the 2026-11-26 decision to take them). The originals are seen at the interview. |
| 2026-11-27 | An application is assessed as soon as it is ready, not when someone presses Assess (assessing costs nothing and decides nothing; HR still decides every one). The Assess button stays as a fallback. |
| Earlier | Rank and score across uploaded resumes kept in the Phase 0 workbook at the user's request; to be superseded in Phase 5. |
| Earlier | CGPA shown as a percentage using (CGPA − 0.75) × 10, marked as converted. |

## Open questions

| Question | Needed by |
|---|---|
| HR-confirmed school list and which schools have departments (§7.4) | Before go-live (seeded with the document's 21) |
| Regulator for School of Education (NCTE?) and Allied Healthcare (§7.4) | Phase 5 |
| Are category and contact details hidden from the interview panel? (§17.5) Built hidden by default; a university administrator can change it at `/admin/views`. | The university to decide |
| Which college mailbox, and who grants access (a development mailbox is in use for now) | Before go-live |
| Which mail server and sender address candidate emails go out from | Before any email is sent |
| Where the system will be hosted | Phase 10 |
| Does the university assess technical-school posts under AICTE cl. 5.1/5.2 and not UGC cl. 4.1? (mentor sheet, Section 11) | Answered 2026-11-14: AICTE only |
| Which later AICTE clarifications apply; they have not been read | Answered 2026-11-14: the 2019 Regulation for now |
| Does any relaxation or short-listing score apply to AICTE-governed posts? The Regulation has neither | Answered 2026-11-14: neither |
| How to read a CGPA between or above the five points AICTE cl. 7.3 lists | Answered 2026-11-14: 6.75 or more is First Class |
| Should resumes be read automatically on arrival once a paid key is in use? | Before go-live |
| Table 2: do impact-factor points add to or replace the 8/10 per paper? | Answered 2026-11-14: they add |
| Table 3A: does an M.Tech/M.E. score as Post-Graduation, under S.No. 3, or both? | Answered 2026-11-14: Post-Graduation, unless another Master's is held |
| How is a CGPA placed in the percentage bands of Table 3A? | Answered 2026-11-14: it is not; a person settles it |
| Load UGC cl. 4.2 to 4.6 (music, arts, drama, yoga, therapy)? Needed only if those schools recruit through the system | Phase 6 or later |
| Is eligibility counted as on the last date for applications where the advertisement names no other date? | Answered 2026-11-14: yes, the closing date |
| Who checks and signs the rules transcription sheet | Done: approved by the project guide (reported 2026-11-14) |
| Does the university apply the UGC cl. 3.11 exclusion to AICTE-governed posts? AICTE's Regulation has none | Answered 2026-11-14: no |
| HR's institutions list with tiers and other spellings (four workbook rows are loaded) | Phase 6 (highlights) |
| Was an international talk given abroad or in India? Not on most resumes; ask on the form, or at document check? | Phase 5 (Research Score) |
| How accurate are the new fields on real resumes? Read live once; not yet compared with the resumes | Before Phase 5 relies on them |

## Risks

| Risk | Mitigation |
|---|---|
| A UGC table is transcribed wrongly | Source-cited rows; figures cross-checked against the gazette text; tests typed independently of the data; mentor checks the transcription sheet |
| Technical posts assessed on UGC cl. 4.1 instead of AICTE norms | AICTE rules are loaded per discipline group; the engine selects the rule set from the school, and the reading is put to the mentor for confirmation |
| The 2025 draft Regulations are notified mid-project | Rules are versioned data; a new instrument is new rows |
| Free-tier quota blocks testing | Result cache; made-up resumes; the queue runs only when started; paid key before real use |
| The public form has no login, CSRF protection or rate limit | Phase 9; until then the server stays on 127.0.0.1 |
| Research Score needs evidence resumes lack | Labelled as claimed; verified at document check |
| Older commits on GitHub still contain tests naming real candidates (removed from current code in Phase 1) | Rewrite history only if the user asks |
| The new extracted fields have not been measured against the resumes | Each is kept only if the resume states it; a live run on real resumes before Phase 5 uses them |
| SQLite and PostgreSQL behave differently in places | Run the backend tests with `TEST_DATABASE_URL` set before each commit that touches the schema |

## Change log

| Date | Change |
|---|---|
| 2026-10-04 | Plan created after reviewing the Part 1 document and data model. |
| 2026-10-04 | Phase 1 built. PostgreSQL verification left open (not installed on the dev machine). Four detail tables and three state moves added beyond the document. Background running of the Reader moved from Phase 1 to Phase 3. |
| 2026-10-05 | PostgreSQL 16 installed natively (not Docker). Phase 1 verified on it and closed; a missing foreign key in the migration was found and fixed. |
| 2026-10-05 | Phase 2 built from the gazette PDFs. Added `relaxation_rules` and `score_rules` tables. Finding: UGC cl. 4 has no engineering section, so AICTE norms govern the technical schools and must be transcribed before Phase 5 can assess them. Five open questions added. |
| 2026-10-06 | AICTE (Degree) Regulation, 2019 loaded after the user supplied the HR portal's files. `rubric_rules` gained `discipline_group` and `criteria`. Mentor review document added. Differences between the State G.R. and the UGC gazette recorded. Phase 5 must now choose between two rule sets by school, and the home-made ranking's replacement (Table 3A) applies to UGC-governed posts only. |
| 2026-10-06 | Phase 3 built. The rule set is chosen by HR per opening. Reading is queued and started by a person, not automatic. HTMX deferred to Phase 4. Gate 1 (Phase 4) gains: entering form answers for HR uploads, resolving possible duplicates, re-queuing failed jobs. Reading moved off the request into the background after the first version made the page wait for every resume. |
| 2026-10-06 | Phase 4 built. Extraction prompt changed (every resume must be re-read). OCR decided: no. Gate 1 screen, `review_edits` audit table, duplicate resolution, withdraw and job retry added. NET/SET "none" is now checked against the resume text. HR uploads always stop at Gate 1 for the form answers. Institutions seeded from the workbook (four rows) and disciplines mapped to its list. Open: measuring the new fields against the resumes; HR's institutions list; whether a talk was abroad. |
| 2026-10-06 | Phase 5 built: `backend/engine/`, `assessor_service`, `evaluation_results.details`, the Assess button and the working on the application page. Requirements have three answers; unknowns go to MANUAL_REVIEW. Scores are ranges. Five readings are taken provisionally and listed for the mentor. Re-assessment after a correction moves to Phase 6. |
| 2026-10-06 | Phase 5 audited against the gazette files before commit. Fixed: cl. 3.11 on AICTE posts; research-scholar years counted as experience; the three-categories rule not enforced; cl. 4.1 applied to disciplines with their own clause; Table 3A post-doctoral experience. Five new opening choices for UGC cl. 4.2 to 4.6. A time-dependent Phase 3 test fixed. |
| 2026-10-06 | Phase 6 built: Gate 2 (approve, override with justification, send back for correction or re-assessment), `hr_decisions`, the outcome list, the full record on the application page, the Excel download. Gate 1 gains the Bachelor's marks; AICTE openings are no longer asked for NET/SET-only fields. The user chose to go on while the mentor's answers are pending. |
| 2026-10-07 | The new download was compared with the Reader-stage workbook and the 12 resumes. The scored fields agree. Fixed: an award date the model returned as a bare year ("2015") was dropped by the parser (4 of 12 Master's dates; restored from the stored model output); the Ph.D. course name now comes from the education row. Confirmed from the resume text that impact factor, funding amounts, research IDs and "held while studying" are blank because the resumes do not state them, and that authors are listed on only 2 of the 12 resumes (26 papers, all kept). All 12 were filed under a Professor opening, which is why 11 read "meets a lower post". |
| 2026-10-07 | HR uploads no longer stop at Gate 1 for form answers; fields can be reopened before assessment. Applications can be moved to another opening, singly or all at once. |
| 2026-10-07 | Phase 6 checked on the live data and closed. The user moved the 12 applications to an Assistant Professor opening: 11 meet the post, 1 needs a person (no class or marks stated). The experience shown beside an AICTE outcome now counts industry posts. Known and left: a post with no dates gives "at least 0" years; entering post dates at Gate 1 is not built. |
| 2026-10-07 | Phase 7 built: plain-language findings, the per-opening digest, candidate emails drafted on decision, Gate 3 approval, SMTP sending with a redirect safeguard, and optional model rewording behind a fact check. The explanation is written by code and not by the model. No mail server is configured, so nothing can be sent yet. |
| 2026-10-07 | The user set up a sending account and a catch-all address and sent two test copies through Gmail; both arrived. Two things came out of it: the panel did not say where an email would really go (now it does), and a test copy was recorded as sent for good, which would have stopped the real letter later (now a test copy leaves the email approved). |
| 2026-10-07 | Phase 8 built: the inbox channel over IMAP (read-only, on request), fixed-rule sorting with the rule recorded, held applications, and the Google Form channel through the same mailbox by a form script. No model sorts mail, and no opening is created from an email. One development mailbox is used for sending and reading for now; the college mailbox comes later. |
| 2026-10-08 | First live inbox test by the user. Two fixes from it: an emailed resume is no longer assumed to be about its sender (name and address come from the resume; the sender is shown for comparison), and a resume that lists dated teaching posts but states no total is no longer sent to Gate 1 for the total, since the engine counts the posts. The application page now shows teaching years counted from the dated posts. |
| 2026-10-08 | The user's live inbox tests led to five changes: the applicant comes from the resume and not the sender; no stop for a teaching total when posts are dated; the held row shows the message text, the resume, a suggested opening and a reply link; a resume already in the system is pointed out; the read button states its real count. |
| 2026-10-08 | Gap review of the whole application at the user's request, after live tests kept finding gaps. Twelve fixed (see "Gap review"); nine listed for the user's decision. |
| 2026-10-08 | Built at the user's choice: the date eligibility is counted on (per opening; the closing date unless HR names another; migration 0010), reading a resume again, and correcting or adding the posts held. The closing-date default is provisional until the mentor or HR confirms it. The Excel download does not yet show the counting date. |
| 2026-10-09 | Acknowledgement of receipt built. The user agreed that this one letter, which carries no finding, may be sent without a person's approval where the applicant typed their own address; for an emailed resume it is a draft a person approves. Migration 0011 (`email_drafts.kind`). A shared test fixture keeps every test away from a real mail server. |
| 2026-10-09 | From the user's live test of the acknowledgement: the home page and each opening's page now say how many letters (acknowledgements and decision letters) are drafts waiting for approval, with a link, since a waiting draft was easy to miss. Emailed resumes keep the tick; automatic sending for them was considered and left out because the address is read from the resume. Inbox: a duplicate the system refused is shown in the same red style as one waiting for a choice; promotional mailings (a noreply sender anywhere in the address, an unsubscribe header, or marked bulk) with no resume are no longer shown to HR. |
| 2026-10-09 | Phase 9 part 1 built: accounts, sign-in, sessions, the five kinds of account and three levels of grant from §17.6, access decided in one place for every HR page, each action recorded against the person, and reopening an HR decision not yet sent. Migration 0012. The first administrator is created by the user on a one-time setup page. Part 2 (interviewer view, highlights, policy layer, dashboard) is not started. |
| 2026-10-09 | Phase 9 completed in build: pages now offer only what an account may do; a forgotten-password email; and part 2: the interview panel's view driven by `view_field_visibility`, highlights with norms the university sets, the university's own criteria layered on the statutory finding without ever changing it, and the dashboard. Migration 0013. Contact details and category are withheld from the panel until the university decides otherwise. |
| 2026-10-09 | At the user's request the dashboard is the first page for administrators (the bare address takes them there, with what is waiting shown at its top); the openings list is at /hr/openings. An account tied to schools still starts on its openings, having no university-wide dashboard. |
| 2026-10-09 | Audit of the whole application at the user's request (findings listed to the user; nothing changed in that step), then the first batch of fixes, for a class of gap the user found by using the browser: a page kept by the browser was still readable with Back after signing out, and a refused form drew its answer in place, so Back or Refresh asked to send it again. Now: every page is sent `no-store` (with frame, sniffing and referrer headers); every refused form redirects to its own page, which shows what was wrong once (`_back_to` / `_carried` in `backend/web.py`); upload and the application form redirect too, so a refresh repeats nothing; a form is sent once however often its button is clicked; a shown message is dropped from the address; a form sent after the session ended leads back to its page after sign-in; errors are pages, not JSON, outside the API; `/docs` and the schema are off; a view-only account is not shown the edit form; the sign-in page shows only its own fixed messages; each account change is its own form. Known and left: a page already open in another tab stays on screen after signing out elsewhere until it is used; two people saving the same form at once, the later wins. |
| 2026-10-09 | Phone and tablet layout. No page scrolls sideways at any width: the menu wraps, form controls cannot widen a form, long unbroken text wraps, and a table too wide for the window scrolls inside itself. Checked in a browser on 20 pages at widths from 320 to 1920 pixels. Tick boxes and menu links are larger targets on a phone. Styles only; nothing else changed. |
| 2026-10-09 | One menu, plain words, one date order. Every signed-in page has the same menu for its kind of account, with the current page marked and a trail under it showing where the page sits; an account with a temporary password is offered nothing until it changes it. Messages say a state in words (`states.in_words`), never its code. Dates kept as the resume states them are shown in the house order (15-07-2019). The department list on the accounts page follows the school chosen. Buttons keep their own width in stacked forms. The stylesheet's address changes with the file, so a browser never keeps an old one. |
| 2026-10-10 | Redesign for MIT ADT University, phase 1 of 3 (presentation only: templates, styles, a little script; no route, form field, permission check or computed value changed). One design system replaces the two stylesheets: `static/css/tokens.css` (the university's purple and orange, status colours kept separate from the brand, one spacing and type scale, Metropolis self-hosted in `static/fonts/`) and `static/css/app.css`; the shared script moved out of the page into `static/js/app.js`; reusable parts in `templates/_ui.html` (page header, badge, callout, empty state, field, drop zone, tabs, confirmation, copy field) and icons in `_icons.html`. New base layout: sticky purple header with the university's logo, the menu with an orange bar under the current page, the inbox count as a badge, an account menu (name, role, change password, sign out), a folding menu on small screens, a slim footer with the UGC note and the version, messages as toasts, and one confirmation dialog that sends the same form. Sign-in page rebuilt as a split layout. The earlier blue trial design (`design.css`) is withdrawn. Logos downloaded from mituniversity.ac.in and the font from the @fontsource/metropolis package, with the user's permission. Tests that read the page chrome now read it where it lives. Remaining pages follow in phases 2 and 3. |
| 2026-10-11 | Redesign, phase 2 of 3 (presentation only, as before): the openings list, an opening, and an application. Openings list: page header with one main button, the reading queue and the waiting emails as two cards, the table with search, an Accepting/Closed filter, sorting, status badges, the six counts as one row of small cells, and a row menu. An opening: header with its actions, facts in a grid, the applicants' link in a field with a Copy button, a drop zone over the same file input, filter tabs with counts over the applications table, and a confirmation before Close and before Move all. An application: a head that stays in view with the one main action, two columns on a wide screen (the work on the left; what the reader found, highlights and the other actions on the right), tabs for Assessment, Profile, Publications and activities, and Audit log (a page that arrives at a named section opens the right tab), the three decisions as one-at-a-time options over the same three forms, the email shown as an email with the button order unchanged so that Enter still means Save, a post that is plainly not met folded by default, skills as chips, and a confirmation before Withdraw, Discard, Move and Read again. Tables turn into cards below 900 pixels. Clicked through in a browser as administrator, view-only School HR and interviewer on the temporary copy: 35 checks, all passing; no page scrolls sideways at 1440, 1280, 1024, 768 or 375. One test that read the waiting-emails card now reads it as it is drawn. Seen while testing and left alone: `test_an_application_cannot_be_moved_once_decided...` in `tests/test_backend_gate2.py` fails now and then when the whole suite runs and passes when run again or alone; it reads no page. |
| 2026-10-11 | Redesign, phase 3 of 3 (presentation only, as before): every remaining page. Dashboard: six figures at the top, what is waiting as a list with buttons, the two tables under grouped headings (Waiting, HR's decision, Out) so that neither scrolls sideways, channels as bars, and a Print button. Inbox: one card a message, with a warning callout for a resume already in the system, and Set aside asking first. University criteria: the tables first, the two forms side by side, Remove asking first. Panel view: grouped by opening, with search and sorting. Accounts: role badges, grants as chips, and the same forms opened in a sheet (Add an account; Change, one sheet an account), with a confirmation before removing a grant or closing an account. Password pages: a narrow card with a length hint that follows the typing; forgotten password, reset and first set-up use the sign-in layout (`_auth.html`). Applicants' pages: openings as cards, the form with a drop zone for the resume, and a clear page for the reference. New and edit opening, emails for an opening, the digest, the panel's settings, and the refusal and not-found pages are drawn from the same parts. Dates read DD-MM-YYYY with the time muted, through one macro. Clicked through as administrator, visitor and interviewer on the temporary copy: 34 checks, all passing; 17 signed-in pages and the public pages checked at 1440, 1280, 1024, 768 and 375 with no sideways scroll and no script error. One test that read the Reply link now reads it as the button it is. Not done, because it needs a figure the page is not given: a "last checked" time on the inbox. Left alone and reported: the decision letter that reads "...for the post of Your application...", and the intermittent failure of one move test. |
| 2026-10-11 | Three things flagged during the redesign, looked into at the user's request. (1) The decision letter reading "...for the post of Your application...": not a fault in the code. The template in `emails.compose` writes the post and the school correctly, and of the eight letters stored, the six the template wrote are right; the one with the broken sentence was saved by a person (`drafted_by` = person), on APP-000005, and has gone only to the test mailbox. Nothing changed; the letter can be corrected on its application's page. (2) The test that failed now and then, `test_an_application_cannot_be_moved_once_decided...`: a fault in the test, not in the application. It built a second made-up DOCX and took it to be the same file as the first; a DOCX carries its time of writing, so the two were the same file only when built within the same second. Reproduced by running three suites at once; the test now gives the second application the first one's bytes. (3) The inbox page says when the mailbox was last checked (`web.last_inbox_check`, kept in memory like the reading queue's last run; a check that fails does not count), with a test. 495 backend tests on SQLite and on PostgreSQL. |
| 2026-10-11 | A fault found in use, on the email form of an application: a letter that had already been approved (and was waiting, or had gone out only as a test copy) could be corrected in the box, but pressing Approve kept the old words and sent those; the correction was dropped without a word. Only Save changes took what was typed. Now every button takes the boxes first: changed words turn an approved letter back into a draft (`emails.edit`), and the same press of Approve approves it afresh and sends it; unchanged words leave an approved letter as it was. With a test that fails on the old code. The one letter this touched, on APP-000005, went only to the test mailbox. Also corrected: the status table still showed Phase 9 as not started. 496 backend tests on SQLite and on PostgreSQL. |
| 2026-11-14 | The mentor approved the rules transcription (reported by the user). Phase 10, the parts that need no hosting: stored resumes encrypted at rest with `DATA_ENCRYPTION_KEY` (and files stored before it encrypted in place on command), backups of the database and resumes in one file, encrypted with the same key, with pruning and a restore path; an application log that records errors by type and place only, never their message; `backup_recruitai.bat`; the README rewritten for the whole system; `docs/USER_MANUAL.md`. Database contents at rest are left to the host's disk encryption, decided at deployment (see Phase 10). Tests set no real key and write no log into `logs/`. |
| 2026-11-14 | Two faults found while testing the above. (1) `tests/test_extraction_accuracy.py` made live Gemini requests in any plain `pytest` run whenever `.env` held a key; a full run on this date did so. It now runs only with `RUN_LIVE_GEMINI=1`. (2) The migrations' logging set-up (`fileConfig`) switched off every logger already created when migrations ran inside the application's process, as the tests do; it now leaves them alone. Live accuracy check on the synthetic resumes, with the user's go-ahead: of 7, 5 were read and all 9 field checks on them were right; one stopped on HTTP 503 (model overloaded) and one on the day's quota, so those two are still to be run. Review before commit added: the application refuses to start, with the reason, when `DATA_ENCRYPTION_KEY` is set but not a valid key (otherwise every upload would have failed later); an emailed resume that cannot be opened is held for a person instead of stopping the inbox check; the backup command reports a key problem in words; error descriptions list only the project's own code. |
| 2026-11-14 | The project guide's answers to the 15 open rule questions (sheet sent as `report/RecruitAI - Open Rule Questions for Mentor.docx`), recorded as option A throughout and provisional. Two change the engine: Table 2 now adds the impact-factor points to the 8/10 per paper (a paper with no impact factor scores 13 to 15, the range now coming only from the faculty column the opening does not record), and Table 3A scores an M.Tech/M.E./LL.M. as Post-Graduation when it is the only Master's and under S.No. 3 only beside another Master's. The other thirteen confirm what was built. `rules_data.OPEN_POINT_DECISIONS` holds them; the transcription sheet prints them; four engine tests were rewritten for the decided readings and one added for the M.Tech cases. |
| 2026-11-25 | Fixes from the user-testing pass (made-up data on a temporary copy, mail off, fake reader; no app faults found, six minor findings). (1) A refused new account comes back with the form open and what was typed, never the password. (2) A refused override or reopening keeps the outcome, designation and reason typed. Refusals now show as red alerts, successes as green. (3) An account that may only view is told letters wait for approval ("Read them"), not asked to approve them. (4) When the highest qualification shows a degree that is not listed degree by degree, the first-class check judges it on the Master's marks or CGPA the record gives, so the page no longer says both "held" and "not on the record". (5) A refused application asks for the resume to be chosen again. (6) A new opening shows every mistake at once. `tests/test_backend_usability.py` (9 tests). Full suite 1007 passed on SQLite; backend 523 passed on PostgreSQL. |
| 2026-11-25 | Review of the fixes above found refusals still shown as successes (green) in eight places that did not start "Not ": a refused review action, move, move-all, inbox check, inbox assignment or set-aside, email-draft action and highlight. Each now marks the message as a refusal (`_told(..., failed=True)`). The home page says "your approval" only when an email waiting is one this account may approve. Test added. Full suite 1008 passed on SQLite; backend 524 passed on PostgreSQL. |
| 2026-11-25 | Gap review with the user (schools, departments, openings) and its build. Schools page for the university administrator (`/admin/schools`): add, correct, close and reopen schools; add, rename, close and reopen departments. Closing either closes its openings still taking applications; a closed school or department is offered for no new opening or criterion, and an opening under one cannot be reopened until it is opened again. The opening form chooses a department from a list (HR can no longer create one by typing). Optional details on an opening: description, specialisation, pay level, further requirements, number of posts and posts reserved by category (PwD counted within the others), shown on the application form. A new CANCELLED state with a reason, final, separate from closing. The seed no longer overwrites existing schools. Migration 0014. 544 backend tests pass on SQLite and PostgreSQL. The dev database already holds two departments of the School of Computing typed as "CS" and "CS/IT": the kind of duplicate this removes. |
| 2026-11-25 | Dev database corrected at the user's word (backup taken first): the School of Computing has two departments, CS and IT; "CS/IT" was a typing mistake and is renamed IT. OPN-00002 (Professor), meant for both, is now a whole-school opening with its five applications, since the school has only those two departments; the CS department account does not see it. Review of the build fixed: a department account could move an opening out of its own department on the edit form (now refused, and the list offers only its departments); closing a cancelled opening said "Opening closed."; the Schools page said closed schools are hidden from grants, which they are not; the counts read "taking applications" for openings past their closing date; the JSON API took a closed department. 546 backend tests pass. |
| 2026-11-25 | Interviews built (`backend/interviews.py`, migration 0015, page `/hr/openings/{id}/interviews`). Panel per opening; an interviewer now sees candidates by panel, not by school grant (the Accounts page no longer offers grants to interviewer accounts). Appointments with reschedule history; invitation and result letters drafted for approval and also listed on the opening's emails page. Marks on four fixed criteria (30/25/25/20), entered by each member once the interview has begun, changeable until the result. Merit list by average, ties share a rank. Absent is HR's to record; "Not selected" then defaults its reason to not attending. Results SELECTED, WAITLISTED, NOT_SELECTED are application states; INTERVIEW_SCHEDULED is no longer final, and an interview may be arranged before the screening letter has gone. A result can change until its letter is sent; a waitlisted candidate can still be selected. Review fixes before commit: a withdrawn candidate stayed on the merit list; the emails page linked interview letters to the screening letter. 555 backend tests pass on SQLite and PostgreSQL. |
| 2026-11-25 | Sending to many candidates built: `backend/messages.py` (one message drafted per candidate of a group, in one or more openings, with {name}, {reference}, {post} and {school} filled in; email kind MESSAGE; withdrawn applications left out); a Letters page (`/hr/letters`, in the menu) listing every unsent letter across the openings an account may see, filtered by kind, with tick-all, one-click approve and send where the account may approve, and discard; the same kind filter on each opening's emails page; and arranging several interviews at once in consecutive slots, all or none. Every email still waits for a person's approval. A group message cannot be edited one candidate at a time: discard and write it again. Review fix before commit: a refused "arrange several" form hid its own error when no candidate was left to tick. 561 backend tests pass on SQLite and PostgreSQL. |
| 2026-11-25 | At the user's request, a message can go to candidates ticked one by one (group "Only the candidates I tick below"), across the openings the account may change, with a search; each application's page has "Write to this candidate". Withdrawn applications cannot be ticked. 563 backend tests pass on SQLite and PostgreSQL. |
| 2026-11-25 | End-to-end check of the day's work on a throwaway copy (made-up data, fake reader, mail off, port 8765), walked in a headless browser with Back, Refresh, double clicks and sign-out: schools and departments, openings with details, closing and cancelling, the panel, arranging one and several interviews, letters by kind and across openings, group and picked messages, marks, absence, the merit list, results and the panel's access ending; no sideways scroll at phone width. Two faults found and fixed: an unsent interview invitation stayed approvable after the result was recorded (now dropped with the result), and an invitation could be approved or sent after its interview had passed, been moved or been missed (now refused, with the reason shown). Shortcomings left open: the Schools page is long, with no search; interview times are not checked for clashes; the number of posts and reserved posts are not checked against the candidates selected; panel members get no email of their own; marks criteria are fixed in the code. 565 backend tests. |
| 2026-11-26 | The six shortcomings fixed (migration 0016: interview length, `interview_criteria`, `job_openings.marking_scheme`): Schools page folded with a search by the start of words; interviews have a length and may not overlap for the same opening or a panel member in common; "Selected" keeps to the posts and leaves room for reserved ones not yet filled, and the page says why it is not offered; "Email the panel their schedule" (staff mail, needs a mail server); the marking scheme kept by HR administrators on the University criteria page and copied to an opening at its first marks; any waiting letter opened on its own page (`/hr/letters/{id}`) to change, approve or discard. The user confirmed the 21 schools, which match the university's website (Academics menu). Walked in the browser on a throwaway copy after the power cut of 2026-11-25; no damaged file found. 573 backend tests. |
| 2026-11-26 | The candidate's side built (`backend/applicant.py`, migration 0017): a private signed link per application (`/my/{code}`), signed with APPLICANT_LINK_KEY or a key file beside the resumes; shown on the "Application received" page and, once PUBLIC_BASE_URL is set, in the acknowledgement and the invitation; `/my` sends a lost link again to the address on the application (the same answer whether or not it matched). The status page says only what a sent letter has said. The candidate withdraws, or answers the invitation (a note is required to decline); HR sees the answer on the Interviews page. A privacy notice on the form, ticked before applying and recorded (PRIVACY_CONTACT and DATA_RETENTION to be set by the university; it names Google's Gemini service as the resume reader). Not on the Google Form, which has no notice. Found in the browser walk and fixed: the page sent "Referrer-Policy: no-referrer", so browsers posted its forms with "Origin: null" and the same-origin check refused the answer and the withdrawal; now "same-origin". 582 backend tests. |
| 2026-11-26 | At the user's word the privacy notice is cut to its first paragraph (what is collected and why); the points on the Gemini reader, who sees the data, how long it is kept and whom to write to are no longer shown. The user's retention rule, recorded here: applications are kept in the university's records for a long time, to show who applied, when, and for which post. PostgreSQL: 582 backend tests pass. |
| 2026-11-26 | Step 1 of the fuller form built (`backend/form_details.py`, migration 0018, `applications.form_details`): email and phone typed twice; UG and PG (degree, subject, university or college, year, percentage or CGPA with its scale), Ph.D. status and details, NET/SET/SLET, up to six posts held; parts shown only for the answers that need them; a "check your details" sheet before sending, which says nothing can be changed afterwards; HR sees the statements on the application's page. Only on the university's own form. Found in the browser and fixed: the check sheet used the toast style and a grid meant for another list, so it ran off the screen. 603 backend tests. |
| 2026-11-26 | Step 2 built (`backend/documents.py`, migration 0019, `application_documents`): upload boxes on the form that show only for the answers that call for them (a file chosen for a part that no longer applies is dropped); the photograph, Bachelor's and Master's certificates always; Ph.D., NET/SET, caste or category, disability certificates and experience letters when claimed; a publication list if wished. Type read from the file's first bytes; 500 KB the photo, 2 MB a document, 15 MB in all; stored encrypted beside the resumes, so backups take them. HR sees and opens them on the application's page; the panel sees the photograph, and the other documents only if the university allows it on "What the interview panel sees" (hidden by default: the caste and disability certificates are among them). The resume is now said to be missing together with every other mistake, not only once the rest is right. Found and fixed: the "upload your …" message lower-cased the first letter ("nET", "ph.D."). 607 backend tests. |
| 2026-11-26 | Step 3 built (`backend/crosscheck.py`; no new table): HR records each document as "checked: matches" or "problem" (a note required), with who and when; the form's Ph.D. status and year, NET/SET/SLET, Master's marks and year, and the length of the posts listed are compared with the Gate 1 reading, and each difference is said in words on the application's page (marks within one point, or a CGPA within 0.1, are not counted as different); the opening's list and the merit list show differences, documents with a problem and documents not yet checked. Found in the browser and fixed: the documents and differences sat in the narrow side column, which also hid them when that column is not shown; they are now in the main column. 611 backend tests. |
| 2026-11-26 | User-testing pass over everything built on 2026-11-25 and 2026-11-26, on a throwaway copy (made-up data, fake reader) with mail going to a local catch-all on 127.0.0.1:2525 and nowhere else: one candidate taken from the full form with documents through reading, assessment, decision, invitation, their answer, marks, document checks, result and a group message, with every letter sent by the app's own mail path (acknowledgement, the link sent again, decision, invitation, panel schedule, result, message); then every page as each kind of account, on desktop and phone (server errors, JavaScript errors, sideways scroll): none found. One fault found by reading the code and fixed: the "send my link again" email carried only the second half of the address when the site has no public address set. 611 backend tests pass on SQLite and PostgreSQL. |
| 2026-11-26 | Finishing a hiring round built (migrations 0020-0021; `backend/merit.py`, `offers.py`, `reports.py`): the merit list as a page to print or save as PDF (landscape) and an Excel file, with every member's marks by criterion and lines to sign; the offer of appointment (pay, joining date, answer-by date, where to report) drafted for approval, answered on the candidate's private link, a declined offer freeing the post; the dashboard's "after the interview" columns and an "interviews" sheet in the opening's Excel file; a Reports page (reserved posts against selections; average days per stage); the printable record of an opening; what the panel sees set per opening by the university administrator; HR asking a candidate who applied without the form for the statements and documents, which they give on their private link (a letter of its own kind, REQUEST). The show-and-hide logic of the application form moved into app.js so the candidate's page uses it too. Walked in the browser with mail to the local catch-all; found and fixed: the merit table ran off the page. 619 backend tests. |
| 2026-11-26 | Review for loopholes before hosting on this machine (the user chose "local host"). Every page and action added on 2026-11-25 and 2026-11-26 tried by an account of another school, a view-only account, an interviewer not on the panel, and someone not signed in: none could see or change anything (new test file `test_backend_loopholes.py`). Three loopholes found and fixed: an offer letter not yet sent is withdrawn when the result changes from "selected", the result cannot be changed once the offer letter has gone, and an offer letter cannot be approved or sent for a candidate no longer selected or who has answered; "send my link again" sends at most once in ten minutes for an application, so the page cannot fill someone's mailbox; the merit list's Excel file and the "interviews" sheet write what a candidate typed as text, never as a formula (as the other sheets already did). |
| 2026-11-26 | At the user's word, test mode now behaves like the real app (reverses the 2026-10-07 rule that a test copy left the letter approved): `emails.send` sends only to EMAIL_REDIRECT_TO, then marks the letter sent, moves a decided application to CONTACTED and lets the candidate's page act on it (answer an invitation or an offer). Such a letter is never sent to the candidate later. The subject of a test copy names the address it would have gone to. Pages say "Sent (test copy)". The letters in the dev database that had gone out only as test copies were marked sent in the same way. Rewording: Gemini's error code is now logged, and the message says whether Google was busy, the free allowance was used up, or the request was refused. |
| 2026-11-26 | Clean-up step 1 (docs/UX_CLEANUP_PLAN.md): overlaps and parts running off the page fixed. Menu: Dashboard, Openings, Letters, Reports in the bar, the rest under "More" (it ran under the account name for the university administrator). Dashboard tables split before and after the interview; Reports with shorter headings and tables that scroll in their box; the photo on its own line above the documents table; the interview marks table as cards on a phone; tabs wrap on a phone; a short hint in the schools search. Checked on every page at 1280, 1440 and 390 wide. |
| 2026-11-26 | Clean-up step 2: **Home** (`backend/home.py`, `home.html`) is every staff account's first page and the first menu item: what waits for this person, each counted per opening over the openings they may see, shown only to an account that may do it, with a link to where it is done; then the openings in use. The Dashboard leaves the menu: its counts (`_counts.html`, now limited to an account's own openings unless it is an administrator) head the Reports page, and `/hr/dashboard` leads to Reports. `?show=needs` opens an opening's list on "Needs decision". New tests: `test_backend_home.py`. |
| 2026-11-26 | Clean-up step 3, letters in one place: `/hr/letters/{id}` is the one page that changes, rewords, approves or discards a letter (reword moved there; `back` returns to the page it was opened from, a page of this site only). The application lists its letters as lines; Interviews shows a line per letter. `/hr/letters` takes `opening=` and `with_sent=1` ("sent" is a one-time message word the page strips from the address); `/hr/openings/{id}/emails` leads there, and its template is removed. The old POST addresses for one application's letter and an opening's ticked letters still work (no page uses them). Found and fixed in the browser: a helper placed under the letter page's route made the page answer 422. 630 backend tests. |
| 2026-11-26 | Clean-up step 4: `_opening_head.html` (head and four tabs) on the opening's Applications, Interviews, Letters (`/hr/letters?opening=`) and new Settings (`/hr/openings/{id}/settings`, `opening_settings.html`) pages; close, reopen, cancel and move-all return to Settings; a new opening lands on Settings; editing returns there unless applications wait to be assessed again. Interviews: folded panels and one row per candidate with `_next_step` (a letter counts as waiting only if it can still be sent). New tests: `test_backend_opening_tabs.py`. 634 backend tests. |
| 2026-11-26 | Clean-up step 5: the application's page (`review.html`) has one "where it stands" line with one button, and five tabs (Summary, Documents and form, Resume details, Letters, History); documents are recorded with a Matches button or a problem with a note, and all unchecked ones at once (`/documents/check-all`). New tests: `test_backend_application_page.py`. 638 backend tests. |
| 2026-11-26 | Clean-up step 6, fewer words: 38 of the 44 long hints shortened to one line, the rest of their words, where still needed, under a closed "More" (`details.hint-more`). The clean-up plan (docs/UX_CLEANUP_PLAN.md) is done: all six steps. 638 backend tests. |
| 2026-11-27 | At the user's word, the trial hiring data in the dev database was cleared to start manual testing from scratch, after an encrypted backup (`backups/recruitai-backup-20261127-103130.zip.enc`, checked: database and 18 resume files): 2 openings, 18 applications with everything read from them, their assessments, decisions, letters, inbox records, jobs, corrections and history, and the 18 stored resume files. Numbering restarts at OPN-00001 and APP-000001. Kept: schools, departments, accounts and their access, rule sets, university criteria and marking scheme, what the panel sees, the institutions list. |
| 2026-11-27 | At the user's word, documents are no longer taken: `backend/documents.py` and `_apply_documents.html` removed; the application form and the candidate's "give your details" page take no files besides the resume; the request letter asks for details only ("Ask the candidate for their details"); the application page's documents part, the document routes (view, check, mark all, the panel's), the panel's photograph and document settings, the merit list's and the Excel file's documents columns and the opening list's "document problem" badge are gone; the tab is "Form answers". The `application_documents` table stays, unused (no migration). Tests: `test_backend_documents.py` replaced by `test_backend_resume_only.py`. 634 backend tests. |
| 2026-11-27 | At the user's word, the "not eligible" letter no longer asks the candidate to write back with a supporting document within seven days (no documents are taken). The test-only sample resume is now made once and reused: two made a second apart differ (a .docx stores the time it was saved), which made two tests fail now and then. 634 backend tests. |
| 2026-11-27 | Automatic assessment: `assessor_service.assess_when_ready` (in a savepoint; never raises, so a fault leaves the application ready for the Assess button and never undoes what made it ready; `held()` for tests that assess on a fixed day) is called after a reading, a review or a same-person answer, corrected posts, a returned or reopened decision, a move, and a change to an opening's rules or date. Found and fixed on the way: the reading summary counted only applications left waiting, so those assessed at once went uncounted. "Form answers not yet entered" is shown until HR decides; "Enter them now" sends an assessed application back. Editing an opening returns to its Settings. New tests: `test_backend_auto_assess.py`. 641 backend tests. |
| 2026-11-27 | docs/MANUAL_TESTING.md rewritten as a test of the whole app, area by area (A accounts … P phone, 142 steps with codes like K7), with a test-data plan (which openings and which kinds of candidates to prepare), the steps that use Gemini marked [G], and staff mail and the connected inbox flagged. |
| 2026-11-27 | Part A fixes, at the user's word before part B: access counts only the grants an account's kind can use (the A11 fault) and changing the kind removes the rest; stronger password rules, listed and ticked only where a password is set; Add an account in one step (what it may see, a link or a temporary password with Make one for me, a summary); a welcome email with a 3-day link; a grant's level changed in place (`POST /admin/users/{id}/grants/{gid}/level`). Trial records cleaned: Yash shah 3's whole-school grant and Shourya shah's grant removed. Tests: `test_backend_accounts.py`; the test passwords now meet the rules. |
| 2026-11-29 | Gaps from testing parts C and E, at the user's word: the Schools page lists each department on one line (name, then Rename and Close; Rename opens the name in place with Save and Cancel; no table running past the card, also at phone width); "Its application form" and "View public openings page" open in a new tab from HR pages. School HR creating interviewer accounts stays for after testing. Tests: `test_backend_testing_gaps.py`. 677 backend tests. |
| 2026-11-29 | Gaps from testing part F, at the user's word: the application form asks for the email and the phone once (the "again" boxes and their checks removed; the check sheet names both first); a second application to the same opening goes to a page of its own, "You have already applied", with no form and no earlier reference, and a one-time **Send my link again** button that sends only to the address on the application (`intake.AlreadyApplied`, `/apply/{id}/already`, `/apply/{id}/already/link`); "Subject or branch" with examples; a "Pursuing" Ph.D. answer. Tests in `test_backend_testing_gaps.py`, `test_backend_form_details.py`, `test_backend_intake.py`. |
| 2026-11-30 | Gap from testing, at the user's word: no teaching total is asked for when there is no teaching experience. A resume with no teaching post, or a form listing no post held (with only undated teaching posts read from the resume), counts as 0 without a question (`engine.facts.no_teaching_experience`, used by the reader, the posts editor and the application page, which says "No teaching posts found in the resume: counted as 0" or "The application form lists no post held: counted as 0"). An HR upload with undated teaching posts is still asked. APP-000011 in the dev database settled under the new rule. Tests in `test_backend_testing_gaps.py`. |
| 2026-11-30 | Gaps from testing parts G and H, at the user's word: a "← Back to …" button on every page but Home (`back_href` / `back_label` blocks in `base.html`, named for where it goes; the trail beside it on a computer), "Go back" on the refusal and error pages when the page before was this site's (`data-go-back`); the posts editor's From and To boxes fit DD-MM-YYYY; the stray ", ." in "No form answers" removed. Tests in `test_backend_testing_gaps.py`. |
| 2026-12-01 | Gap from testing part I, at the user's word: the same email is the same person. A resume whose email is on record is joined to that person at once and assessed (`gate1.join_same_person`, called by the reader); only a second application to the same opening is held, as "Already applied to this opening", until one copy is withdrawn (withdrawing the earlier one joins the held one). The application page lists the person's other applications ("Also applied for"). History calls the join "Joined to the applicant already on record". Old duplicate tests rewritten; new ones in `test_backend_gate1.py` and `test_backend_testing_gaps.py`. |
| 2026-12-02 | Gaps from testing part K, at the user's word: "Write to candidates" redesigned (two tabs, a group or candidates picked, only the chosen one counting (`how` = group / pick); each row carries its openings and groups so the page counts who a group's message reaches before drafting; insert chips; a wider page). An opening's page offers **Ask them all for their details** for every candidate without the form's answers not yet asked (`applicant.ask_all_for_details`, `POST /hr/openings/{id}/ask-details`). Tests in `test_backend_bulk_letters.py`. |
| 2026-12-02 | "Write to candidates", at the user's word: the openings as a tick-list dropdown ("2 openings chosen"), the group as a plain dropdown, on one line above the count. Tests in `test_backend_bulk_letters.py`. |
| 2026-12-04 | Gaps from testing part L, at the user's word: every candidate letter carries the private link (`LOCAL_BASE_URL` while `PUBLIC_BASE_URL` is empty); the details form opens filled in from the resume (`applicant.details_from_resume`); the experience check compares all posts with all posts (`crosscheck._posts_read`); HR's page says who withdrew an application and when, and History lists it. Tests in `test_backend_testing_gaps.py` and `test_backend_applicant.py`. |
| 2026-12-04 | Testing M9, at the user's word: in test mode staff mail (the panel schedule, the welcome, the password reset) goes only to `EMAIL_REDIRECT_TO`, its subject naming whom it was for, and the pages that send it say so. The old rule ("staff mail is not redirected") is withdrawn. Tests in `test_backend_testing_gaps.py`, `test_backend_accounts.py`, `test_backend_panel_policy_highlights.py`. |
| 2026-12-04 | Gaps from testing parts L and M, at the user's word ("start building gaps, before moving to n"): signing in lands only on a page the account may open; the refusal page fits an interviewer; the merit list names a candidate HR uploaded; the mouse wheel no longer changes a mark; a row with a letter that cannot go says why; past the interview time the candidate is told only that; HR records category, disability status and state after the decision (kept in History); the result stays locked once any offer letter has gone, the offer waits for the result letter, and a changed offer says it replaces the one sent. Tests in `test_backend_testing_gaps_m.py`. Still open: the Interviews tab redesign (to plan with the user) and School HR creating interviewer accounts (after testing). |
| 2026-12-04 | The Interviews tab redesign planned with the user: three sub-tabs (Candidates, Merit list, Panel and settings), candidates grouped by who acts, a row opening on its next step only, one help note. Built the same day at the user's word ("Build it now"). |
| 2026-12-04 | At the user's word ("Fix it now"): an opened row on the Interviews tab is compact: where it stands and what to do side by side, letters and marks one line each, other actions as small buttons that open their form. |
| 2026-12-04 | Checked before committing, at the user's word ("check everything ... then commit it"): static check of every module and template, every page opened by each kind of account, both test suites. Fixed: signing in now checks a page by its own route pattern (inside the included router); a category or disability status already recorded is corrected only by reopening the decision; a dead, broken duplicate of `looks_like_cgpa` removed from `llm/confidence.py`; unused imports removed; a personal address taken out of the testing guide. |
| 2026-12-05 | Testing N1–N4 (record, digest, merit list, Excel export of OPN-00004): noted, not built — the record drops HR's decision and prints "rank None" for withdrawn candidates, shows "REQUEST" and "by The candidate", calls a discarded offer "Made"; the digest's email count covers only the screening-decision email; the export says "arranged" for marked interviews and shows an apostrophe before a phone number. |
| 2026-12-05 | Gaps from testing parts N and O, at the user's word ("before moving to p, first fix gaps"): the record, digest and Excel file keep HR's decision for a candidate who withdrew, name every letter, and say whether an offer's letter went; the Excel files show text as typed (no apostrophe) and "held" for a marked interview; a letter that no longer applies is not counted as waiting; a mistyped address keeps the signed-in menu; the refusal for "What the panel sees" names that page; the candidate is not pointed to the no-reply address; each degree has its own example. Tests in `test_backend_testing_gaps_n.py`. |
| 2026-12-05 | Rechecks M22–M27, N6, N7, O6, O7 done by Claude on the throwaway copy: all passed. Three small things noted, not built: an absent candidate's form says "Move the interview" with the missed time filled in; a changed offer whose new letter has not gone still reads "Made, not answered"; the private page names the offer twice. |
| 2026-12-05 | The small things from the rechecks and the phone check, at the user's word ("complete this then we'll move further"): an absent candidate's form says Arrange the interview again, with no date; a changed offer whose new letter has not gone says so in the record and Excel; the private page names its state once; letters waiting are listed with commas; on a phone an opening's counts sit in two even rows and its four parts in one row. Tests added; checked in the browser on the copy. |
| 2026-12-06 | HR may make an interviewer account from an opening's panel (asked in testing part B, held until after testing; built at the user's word "lets start this"): interviewer kind only, put on that panel, welcome link to choose a password, who made it kept (`users.created_by`, migration 0022) and shown on Accounts. Every other kind of account stays with the university administrator. |
