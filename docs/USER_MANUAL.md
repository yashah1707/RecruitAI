# RecruitAI user manual

For the people who use RecruitAI day to day: HR staff, administrators and interview panel members.
How to install and run it is in the [README](../README.md).

RecruitAI checks each faculty application against the UGC and AICTE minimum qualifications and
tells you, with the clause and gazette page, whether the candidate meets them. **It never selects
anyone.** It gives a short-list for interview; the Selection Committee decides. Every finding is
approved or changed by a person, and no candidate receives anything you have not approved.

---

## 1. Signing in

- Open the address you were given (on the university computer: http://127.0.0.1:8000) and sign in
  with your email address and password.
- A new account is sent a welcome email with a link to choose your own password (it works once, for 3 days).
  If you were given a temporary password instead, you will be asked to choose your own the first time.
- A new password needs at least 10 characters, with a capital letter, a small letter, a number and a symbol. It must
  not be a common password, a run such as abcde, 12345 or aaaa, or be built from your name, your email, MIT, ADT or
  RecruitAI. The rules are listed under the box and ticked as you type. A password set before these rules still works.
- After five wrong passwords, signing in is closed for 15 minutes.
- You start on **Home**: what is waiting for you (applications to decide, letters to approve, interviews to arrange,
  results to record, offers to make...), each with a button to where it is done, and the openings in use. A letter that
  no longer applies (an invitation to an interview already held) is not counted as waiting: on **Letters** it says why,
  and it can only be discarded.
- The menu bar shows **Home, Openings, Letters, Reports**. The pages used now and then (Inbox, University
  criteria, Panel view, What the panel sees, Schools, Accounts) are under **More**, depending on your account.
- Every page but Home has **← Back to …** at the top, named for where it goes: an application goes back to its
  opening, an opening's pages to the opening, and the menu's pages to Home.
- You are signed out after 8 hours without use. Use **Sign out** in the menu under your name when
  you leave the computer.
- Forgot your password? Use **Forgot password?** on the sign-in page; a link valid for 30 minutes is
  emailed to you. If email is not set up, ask a university administrator for a temporary password.

**What you see depends on your account.** A school or department account sees only its own
openings. "View" can look; "View and edit" can also upload, read, correct and assess; "View, edit
and approve" can also record decisions and approve letters. A page shows only the buttons your
account may use.

---

## 2. The path of an application

**An application's page** starts with one line saying where it stands and one button for what to do next (for
example **Decide**, **Check the fields**, **Read and approve the letter**, **Go to the interview**), or that nothing
waits for you. Below are up to five tabs: **Summary** (the assessment and the decision), **Form answers** (what
the candidate stated, and where the form and the resume differ; the tab says how many need a look),
**Resume details**, **Letters** and **History**.

```
Received → Read → (Field check, if needed) → Assessed → HR decision → Letter approved → Contacted
```

| Status you see | What it means | What to do |
|---|---|---|
| Waiting to be read | In the reading queue | Run the queue (section 4) |
| Fields to check | The reader was unsure of some fields | Check them (section 5) |
| Ready to be assessed | Read and checked; assessed at once, so you rarely see it | Nothing, or Assess the opening (section 6) |
| Meets the post / Short-listed | Every requirement met | Approve or override (section 7) |
| Re-categorised | Meets a lower post, not the one applied for | Approve or override |
| Not eligible | A requirement is plainly not met | Approve or override |
| Needs a decision | The rules could not settle it from the resume | Decide yourself (section 7) |
| Decided | HR has recorded a decision | Approve the letter (section 8) |
| Unreadable | A scanned or damaged file | Ask the applicant for a readable PDF or DOCX |

---

## 3. Openings

Every application belongs to an opening: one post in one school (and department).

**Create one:** **Openings → New opening.** Choose the school, department, designation and **the
rules that apply**. The form suggests a rule set from the school; check it. For engineering,
technology, management, pharmacy and other technical schools choose the matching **AICTE**
discipline; for arts, sciences, commerce, humanities and law choose **UGC**. This choice decides
which regulation every applicant is judged under.

Also set the **closing date**, and an **eligibility date** if the advertisement names one.
Experience, degrees and publications are counted up to the eligibility date, or the closing date
if none is given.

The department is chosen from a list. If it is missing, ask the university administrator to add it
on the **Schools** page. Optional, and shown to applicants: subject or specialisation, pay level,
description, further requirements, the number of posts and any posts reserved by category (SC, ST,
OBC-NCL, EWS, PwD; PwD is counted within the others).

**An opening** has a head (its name, whether it accepts applications, **Its application form** and
**Print or download**) and four tabs:

- **Applications**: the list, in the order they arrived (never a ranking), with what waits to be read,
  assessed or approved. **Add resumes** takes you to the upload box.
- **Interviews**: the panel, appointments, marks, the merit list and results (see below).
- **Letters**: this opening's letters, waiting and sent.
- **Settings**: the details (**Edit the details**), the **link for applicants** with **Copy**, **Add resumes
  you already hold** (several at once), moving the applications to another opening, and **Close this
  opening** / **Reopen this opening** / **Cancel this opening**. Cancel (with a reason) is for a post withdrawn or an
  opening made by mistake; unlike closing it cannot be undone; applications received are kept, and telling those
  applicants is for you to do. A new opening opens on this tab.
- **Print or download**: the digest, the full record, the merit list and everything as an Excel file.

Changing an opening's rule set or eligibility date assesses every undecided application again at once.
Decisions already recorded are kept.

---

## 4. Getting applications in

| Channel | How it arrives |
|---|---|
| Application form | The applicant fills it in at the opening's link and uploads a resume |
| HR upload | **Upload** on the opening's page; you will be asked for category and study leave later, only if they matter |
| Email | Applicants email a resume and name the opening reference (e.g. OPN-00003) in the subject. **Inbox → Check inbox** collects them |
| Google Form | Responses reach the same mailbox; see `docs/GOOGLE_FORM_SETUP.md` |

**Inbox.** An emailed resume that names no opening waits under **Waiting for you**. Read the message,
open the resume, choose the opening and press **File under this opening**, or **Set aside**. A reply
to one of our letters is attached to that application, not filed as a new one. The mailbox is only
read, never changed.

**Reading.** New applications wait in the reading queue on the **Openings** page. Press **Process
queue** to read them. Each resume is one request to the language model, so the queue never runs
on its own. If the model is busy, the application is tried again later; if it keeps failing it
appears under **Needs attention** with **Try again**.

One applicant applies once to an opening. The form refuses a second application from the same email, and the
same file is never taken twice. Every applicant has their own email address, so a resume whose email is already on
record is the same person: it is joined to them on its own, and each of their applications says "Also applied for …".
If HR uploads or receives a second copy for the **same** opening, it is held as "Already applied to this opening":
press **Withdraw this copy** (or withdraw the earlier one instead).

---

## 5. Field check (Gate 1)

When the reader is unsure, the application shows **Fields to check**. Press **Check the fields**.

- Only the uncertain fields are shown, each with the reason and the line of the resume the reader
  used. **Open the resume** to read the original.
- Enter or confirm the value, or tick **not stated; leave empty** when the resume really does not
  say. Never guess: an empty field is sent to a person later, which is the safe outcome.
- Press **Save and finish the check**. Every change is recorded with the value before and after.

The total years of teaching is asked for only when the resume lists teaching posts without dates. If the resume
lists no teaching post, or the applicant's form lists no post held, the teaching experience counts as 0 without a
question, and "What the reader found" says so.

**Category, State, disability and study leave** always come from the applicant or from you, never
from the resume. For uploads and emailed resumes, the application page lists what is not on record
and offers **Enter them now**. You only need them when the page says they would change the outcome.
After your decision, and until the interview result, the page's side panel has **Record the category, disability
status or state** for what you learn later (study leave is entered before the decision, as it changes the
assessment). Each change is kept under **History**, with the value before and after and who made it. A category or
disability status is entered there only where none is recorded: one already recorded was used by the assessment (it can
lower the Master's marks needed), so to correct it, **Reopen this decision** first. If the assessment had left its
outcome open for want of the category, the page says to reopen the decision so it is assessed again.

Other corrections: **Open these fields** reopens any field; **Save posts** corrects the posts held
and their dates; **Read this resume again** re-reads it from the start.

---

## 6. Assessment

An application is **assessed on its own as soon as it is ready**: right after it is read, or once you have checked
its fields, withdrawn an earlier copy, or saved a correction; and again after it is returned, reopened,
moved, or its opening's rules or date change. No language model is used: the rules are applied by fixed code, the same
way every time. An assessment is not a decision: every application still waits for yours. **Assess N read
application(s)** on the opening's page appears only when one was not assessed on its own (for example after the closing
date passes and applications must be counted to it).

The application page then shows, under **Assessment**:

- the outcome, in one plain sentence;
- every requirement, with **Met**, **Not met** or **Open** (cannot be told), the figures compared,
  the **clause** and the **gazette page**;
- for a candidate who missed the post applied for, each lower post that was checked.

**Open** never means "failed". It means the resume does not say enough, for example a SET with no
State, or a degree with no class or marks. The page names exactly what is missing. Scores (the
Research Score and the short-listing score) are shown as a range when the resume leaves details
out; they are marked as claimed until the originals are seen at the interview.

The **university's own criteria** (if any are set under **University criteria**) are shown beside
the statutory finding. They never change it.

---

## 7. HR decision (Gate 2)

Needs a "View, edit and approve" account. On the application page press **Decide**:

- **Approve as assessed**: accept the engine's finding.
- **Or override it** (or **Decide it yourself** when the finding is "Needs a decision"): choose the
  outcome and post, and write the reason (at least 15 characters). The reason is kept with the
  decision and is never sent to the candidate. The engine's finding stays on record beside yours.
- **Send back**: either to correct named fields first (the fields that would settle it are ticked
  for you), or to be assessed again as it stands.

A decision not yet sent to the candidate can be undone with **Reopen the decision** and a reason.
Once the candidate has been told, it cannot.

---

## 8. Letters to candidates (Gate 3)

Recording a decision drafts a letter: short-listed for the post, short-listed for a lower post, or
not meeting the minimum qualifications (with the reasons, clause and page).

- Every letter opens on **its own page**, the one place a letter is changed, reworded, approved or discarded. Reach it
  from the application (**Read and approve the letter**, or the list **Letters to the candidate**), from an opening's
  Interviews page, or from the Letters page. **Back** returns to where you opened it; once a letter is sent or
  discarded you are taken back there. Edit the subject and text if needed, then **Save changes**.
- Where you overrode the engine, the letter has a part marked `[HR: ...]` that you must write
  yourself before it can be approved.
- **Reword with the language model** offers smoother wording (one model request). It is kept only
  if every reference, post, clause and figure is unchanged.
- **Approve** (or **Approve and send** when mail is set up). Approving alone sends nothing until a
  mail server is configured. Changing an approved letter needs approval again.
- To approve several at once, use **Letters** (in the menu, or **Letters** on an opening's page for that opening
  only): tick the ones you approve and press **Approve and send the ticked emails**.

**Test mode.** While the system is being tried out, a yellow **Test mode** box shows the one address
every email goes to instead of the candidate. In test mode no candidate is ever written to, but the system
otherwise behaves as if the letter had been sent (it shows as **Sent (test copy)**, and the candidate's page
moves on), so everything can be tried as in real use. A letter sent as a test copy is never sent to the
candidate later. Mail to staff goes to the same address in test mode: the panel's schedule, a new account's
welcome and a password-reset link, each with the person it was meant for in the subject.

An acknowledgement of receipt goes automatically to applicants who used the application form or
the Google Form. It says nothing about eligibility.

---

## 9. Reports

- **Digest** (an opening's **Print or download**): every application grouped by where it stands, with its finding and
  decision. Its count of emails is of the screening-decision emails only. A candidate who withdrew still shows the
  decision HR made before; it is not counted among the decided. Print it or save it as PDF from the browser.
- **Full record of the opening**: every application with its decision, interview, result, offer and the letters that
  went, each with who and when. A withdrawn candidate keeps HR's decision and their marks, "not ranked (withdrawn)". An
  offer whose letter has not gone says "Recorded; its letter has not gone".
- **Everything, as an Excel file** (an opening's **Print or download**): the full record of every application, with findings,
  clauses and decisions. Listed in order of receipt, with no rank. Text shows exactly as typed (a name starting with
  "=", a phone starting with "+"), never as a formula. An interview with marks reads "held".
- **Reports**: counts by school, opening and channel (across the university for administrators, your own openings
  otherwise), reserved posts, and how long each stage takes. No candidate is named.

---

## 10. Interview panel

Panel members sign in and see **Short-listed candidates**: only the candidates HR has short-listed,
in the schools they are granted, read-only. Contact details, category, disability status and State
are hidden, as is the resume file, until the university decides otherwise. Highlights (a Ph.D. from
a premier institute, strong citations) are pointers only; they score nothing.

---

## 11. For administrators

**Accounts.** **Accounts → Add an account** makes an account in one step. Choose the kind (university administrator,
HR administrator, school HR, department HR, interviewer). For school HR or department HR choose what it may see: a
school, a department (department HR must choose one) and a level; **Add another school** for someone who works for
more than one. Administrators see every school and interviewers only their panels, so they are granted nothing.
Then choose how the person gets in: **email them a link to choose their own password** (when email is set up), or
**give them a temporary password** yourself (**Make one for me** fills a strong one; **Copy** copies it). When email is
set up, a welcome email with a link (3 days) is sent either way. A summary shows what was made.
**Change** on an account's line: change a level in place (**Save**) or **Remove** it, add a school or department, change
the kind (access the new kind cannot use is removed and the message says so), set a temporary password, or close the
account. Accounts can be closed and reopened; nothing is deleted. **What the interview panel sees** sets which parts of a
record the panel can view.

**Schools** (university administrator only). Add a school, correct its name, faculty and
regulators, and add, rename or close its departments. Closing a school or department closes its
openings still taking applications and hides it from new openings and criteria; its records stay
and can be read, and it can still be granted, so someone can be given access to them. It can be
opened again; its openings then stay closed until HR reopens them.

**University criteria.** Add figures the university asks for over the statutory minimum (Master's
marks, experience, publications, h-index, citations, Ph.D. required), for one school or all. They
are reported beside the statutory finding and never change it. Highlight norms are set on the same
page.

**Backups.** Double-click `backup_recruitai.bat`, or schedule it nightly in Windows Task Scheduler
(Action: start `backup_recruitai.bat` with the argument `scheduled`, so it does not wait for a key
press). Backups go to the `backups` folder; the last 14 are kept. With the encryption key set they
are encrypted. **Copy backups to another drive regularly**: a backup on the same disk does not
survive that disk failing.

**Restoring a backup** (with an IT person; this replaces the current data):

1. Stop the application.
2. `python -m backend.backup --open backups\<file> restore` unpacks it into a `restore` folder.
3. `pg_restore --clean --if-exists -d recruitai restore\database.dump` (add `-U` and `-h` as for
   your database).
4. Copy the files in `restore\resumes` into `storage\resumes`.
5. Start the application, check it, then delete the `restore` folder: it holds personal data.

**The encryption key.** `DATA_ENCRYPTION_KEY` in `.env` protects stored resumes and backups. Keep a
copy away from the computer (for example, sealed with the university's IT office). **If it is lost,
encrypted resumes and backups cannot be opened by anyone.** If it is missing or wrong, resumes
cannot be opened or read and the pages say so; nothing is lost, and putting the right key back fixes
it. Resumes stored before the key was set are encrypted with
`python -m backend.storage --encrypt-existing`.

**The log.** `logs\recruitai.log` records events and errors (ids, states and the kind of error,
never names, addresses or resume text). Look there first when something fails.

---

## 12. Good practice

- Read the clause and the figures before approving. The engine is a careful assistant, not the
  authority; you are.
- When a finding says **Open**, look at the original resume or ask the candidate. Do not guess.
- Keep test mode on until the university has confirmed the mail account and the letters.
- Sign out when you leave the computer. Pages are not kept by the browser after you sign out.

## Interviews

**Openings → an opening → Interviews.** The page has three parts:

- **Candidates**: everyone short-listed, in three groups by who acts next: **Needs you**, **Waiting on someone
  else** (the candidate's answer, the panel's marks) and **Done** (folded). Each row says its next step. Click a row:
  on the left, where it stands (one line, then each letter with **Read**, and the marks with **See the marks**); on
  the right, what to do and **Open the application**. Below, the one form the next step needs (arrange the interview,
  record the result, make the offer); anything else the row allows is a small button (**Move the interview…**,
  **Mark absent**, **Change the offer…**) that opens its form. A letter that can no longer go, such as an invitation
  to an interview already missed, is not shown.
- **Merit list**: the candidates with marks, and the printable list for the Selection Committee.
- **Panel and settings**: who is on the panel, **Email the panel their schedule**, and **What this panel sees**.

**How interviews work**, at the top, explains the rest in one place.

- **Panel** (under **Panel and settings**). Add interviewer accounts to the opening's panel. An interviewer sees only the short-listed candidates
  of the openings whose panel they are on, and none of the HR pages. For an expert who has no account yet, **Someone new?
  Make an interviewer account**: their name and email address make an interviewer account (that kind only) and put them
  on this panel. They are emailed a link to choose their own password (it works once, for 3 days; in test mode the
  email goes to the test address). Anyone who may change the opening may do this; the university administrator sees
  the account on **Accounts**, with who made it, and can change or close it.
- **Arrange the interview** for each short-listed candidate: date and time, how many minutes it lasts, in person
  or online, and the place or meeting link. An interview that would overlap another of the same opening, or one a
  member of its panel sits on, is refused, saying which. An invitation is drafted below the candidate; read it, change it if needed, and approve it. **Move
  the interview** arranges it again (the earlier one is kept) and drafts a new invitation.
- **Marks.** Once the interview has begun, each panel member opens the candidate on their own page and
  enters their own marks on the university's marking scheme (at first: subject knowledge 30, teaching ability 25,
  research 25, communication 20), with optional comments. HR administrators change the scheme under **University
  criteria → Interview marking scheme**; an opening keeps the scheme its first marks were entered on. They can change them until the result is recorded. HR sees each member's marks and the average.
- **Merit list.** Candidates with marks, by average, highest first. Equal averages share a rank.
- **Mark absent** when a candidate did not come. Then **Arrange the interview again** (a new interview: the form starts
  with no date), or record **Not selected** (the reason is recorded as not attending). Nothing is decided automatically.
- **Record the result** (an account that may approve): Selected, Waitlisted or Not selected, with an optional reason
  for the record. A letter is drafted for approval; it never shows marks or comments. Selected says the appointment
  letter follows. The panel no longer sees the candidate. A result can be changed until its letter is sent; a
  waitlisted candidate can still be selected later.

## Writing to many candidates at once

- **Letters** (in the menu) lists every email not yet sent, from all the openings you may see. The buttons above the
  list show one kind at a time (acknowledgements, decisions, interview invitations, results, messages). Tick the ones
  you want (or **Tick all**) and press **Approve and send the ticked emails**; or **Discard the ticked**. You can send
  only where your account may approve. **Letters** on an opening's page shows that opening's letters only, sent ones
  included; **Show sent letters too** does the same for all openings.
- **Write to candidates** (on the Letters page) first asks who it is for, in one of two ways:
  - **A group of candidates**: in the **Openings** dropdown tick one or more openings; in **Candidates** choose which
    (everyone, short-listed, not short-listed, interview arranged, selected, waitlisted, not selected). The page says how many will get a draft;
    **See who** lists them.
  - **Candidates I pick**: tick them in the list, narrowed by opening or a search; they may be from different
    openings. **Write to this candidate** on an application's page opens this with that person ticked.
  Only the way chosen counts. Then the subject and the message: press `{name}`, `{reference}`, `{post}` or `{school}`
  to put each candidate's own where you are typing.
- **Ask them all for their details** (on an opening's page, when some candidates came by HR upload or email): one
  request each, with their private link, drafted for you to approve on Letters.
  One email is drafted per candidate; read them, tick, and approve to send. Withdrawn applications are left out. To
  change a message, discard the drafts and write it again.
- **Arrange several interviews at once** (on an opening's Interviews page, above the candidates): tick the candidates, give the time of the
  first interview, the minutes each, the mode and place. Each gets the next slot and an invitation to approve. If one
  cannot be arranged, none is.

**Posts.** Where an opening states its number of posts, **Selected** is not offered beyond them, nor when it would
leave too few posts for reserved ones not yet filled; the page says why. Where posts are reserved, record the
candidate's category on the application's page first (**Record the category, disability status or state**). The merit list shows posts filled against posts stated.

**Email the panel their schedule** (Interviews page, beside the panel) sends each member the list of their interviews
still to come. It needs a mail server.

**One letter on its own page.** Click a letter's subject on the Letters page (or **Read and approve** / **Read** on an
application or the Interviews page) to read it in full and change, reword, approve or discard it, including one drafted
from a group message.

**Finding a school.** On the Schools page each school is one line; click it to see its departments. The search box
matches the start of words in the name, code, faculty or departments.

## The candidate's own page

After applying, a candidate is given a **private link**, on the "Application received" page and in every letter
written to them: the acknowledgement, the request for details, the interview invitation and the offer. (Until the site
has a public address, the link uses the address the app runs at on this computer.) The link shows where the
application stands, but only what HR has already sent them by letter: a decision or a result HR has recorded but not
yet sent is not shown. From it the candidate can:

- **Withdraw** the application. HR's page for it says "Withdrawn by the candidate" with the date and time (or the
  name of whoever on staff withdrew it), and its History lists the withdrawal; letters not yet sent to them are dropped.
- **Answer the interview invitation**: "I will attend", or "I cannot attend" with a reason and the days they could
  come. HR sees the answer beside the candidate on the opening's Interviews page.

A lost link can be asked for again at `/my` with the reference and the email address used to apply; it is emailed to
that address only.

**Privacy notice.** The application form says what is collected and why, and the candidate must agree before
applying. The candidate's page names whom to write to about their information: PRIVACY_CONTACT in the settings, or
Human Resources until it is set.

**The fuller application form.** Besides who they are, applicants on the university's form give their Bachelor's and
Master's degrees (subject, university or college, year, percentage or CGPA), whether they hold a Ph.D. (and its
details; or that it is pursued, or the thesis submitted), whether they have cleared NET, SET or SLET, and the posts
they have held. Before the form is sent they see every answer on a "Check your details" sheet, which names their email
address and phone number first and warns that nothing can be changed afterwards. Someone who applies a second time to
the same opening is told plainly "You have already applied" (no form, no reference shown) and can have their private
link sent again to the address on their application. HR sees what was stated under **What the candidate stated on the form** on the
application's page. Eligibility is still assessed on what is read from the resume; the statements are for comparing.

**Only the resume.** A candidate sends one file, the resume (PDF or DOCX with selectable text). No photograph,
certificate or other document is taken, on the form or on the candidate's page (decided 27-11-2026); the originals
are seen at the interview. If what the candidate typed on the form disagrees with what was read from the resume
(Ph.D., NET/SET, Master's marks or year, experience), the application's **Form answers** tab lists each difference
under **The form and the resume differ**. The assessment uses the resume reading: find out which side is right, and
correct the reading if it is the one that is wrong. The opening's list and the merit list show which candidates have
differences.

## Finishing a hiring round

- **Merit list for the Selection Committee.** On an opening's Interviews page, **For the Selection Committee: print,
  PDF or Excel** opens the merit list with each member's marks by criterion, the average and the
  result, and lines for the committee's signatures. **Print or save as PDF** prints it landscape; **Download as Excel**
  gives the same as a spreadsheet.
- **Offer of appointment.** For a selected candidate, **Make the offer of appointment**: the date of joining, the date to
  answer by, the pay and where to report. The letter is drafted below for you to approve. The candidate accepts or
  declines on their private link; the Interviews page shows the answer. A declined offer frees the post for another
  candidate. The wording is a draft until the university gives its own format.
  The offer letter goes only after the result letter (**Send the result letter first**; ticked together, the result
  goes first). Once an offer letter has gone, the result cannot be changed. **Change the offer** after one has gone
  drafts a revised letter saying it replaces the one sent; until it is sent the candidate sees "Offer being revised"
  and cannot answer, and the Full record and the Excel file say "Changed; the new letter has not gone".
- **Reports and Excel.** Reports shows, per school and opening, how many were interviewed, absent, selected,
  waitlisted, not selected, and how many accepted an offer. The opening's Excel file has an **interviews** sheet.
- **Reports** (in the menu): reserved posts against the candidates selected, per opening; and the average days each stage
  takes.
- **Full record** (an opening's **Print or download**): everything about the opening on one page to print or keep: each application,
  its decision and who made it, the interview, the result, the offer and the letters sent.
- **What this panel sees** (on the Interviews page): the university administrator can set it for one opening; otherwise
  the university's setting applies.
- **Asking for details.** An application that came by email, Google Form or HR upload has no statements. On its
  page, **Ask the candidate for their details** drafts a letter with their private link;
  approve it on the Letters page. The candidate's form opens already filled in from what was read from the resume
  (degrees, results, posts with their dates); they check it, correct anything wrong, fill in what the resume does not
  settle (the Ph.D. and NET/SET when the resume does not say), and send it, once. It appears on the application's page.
  The experience check compares every post on the form with every post read from the resume, teaching and industry
  alike.

