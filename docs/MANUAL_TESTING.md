# Manual testing: the whole app

Your app: **http://127.0.0.1:8000** (start it with `start_recruitai.bat`). This list covers every part of RecruitAI,
area by area. Each step says what to do and, after the arrow (→), what you should see. Tick the box when it is right.
When something is wrong, send me the **step code** (for example **K7**) and a screenshot.

You do not have to do it in one go, or in this order, but within an area the steps build on each other. Parts A–D need
no candidates; from E on you need openings and resumes, which section 1 helps you prepare.

**[G]** marks a step that uses one request of your free Gemini allowance (reading a resume, or "Reword"). Nothing else
uses it. Spread the reading over days if you test with many resumes.

---

## 0. Before you start

- **Email is in test mode.** Every letter to a candidate goes only to your address (the one in `EMAIL_REDIRECT_TO` in `.env`), with
  `[test copy; would go to …]` in the subject. The app then treats it as sent, so everything works as for real. No
  applicant ever receives anything.
- **Staff mail goes to your address too** (since 2026-12-04). The panel's schedule, a new account's welcome and a
  password-reset link go only to your address, with `[test copy; would go to …]` naming whom they were for. Steps
  marked **(staff mail)** are safe: look for them in your own inbox.
- **Your inbox is connected.** **More → Inbox → Check inbox** reads the HR mailbox's last 30 days. Emails already there
  (resumes from earlier tests) come in again as new applications: set those aside (step F14) or move them out of the
  inbox first.
- **Accounts you have:** Yash shah (university administrator), Yash shah 2 and Ganesh Pathak (school HR), Rudraksha
  Bahal (department HR), Shourya shah (interviewer). Check under **More → Accounts** which school and level each has.
  Use **a second browser or a private window** for a second account or for a candidate, so you stay signed in as
  yourself in the first.
- **A backup before big tests:** in a terminal in the project folder, `python -m backend.backup` → "Backup made: …".

---

## 1. Test data to prepare

You already have **OPN-00001** (Professor, Computing, CS, AICTE), **OPN-00002** (Professor, Computing, IT) and
**OPN-00003** (Assistant Professor, Computing). Create these as you reach them (section E shows how):

| Name here | Make it as | Used for |
|---|---|---|
| **UGC-AP** | Assistant Professor, a **UGC** school (e.g. MIT School of Humanities), closing date a week ahead, 2 posts | form applicants, the whole round under UGC rules |
| **RES** | Associate Professor, an AICTE school, 2 posts with **1 reserved for SC** | reserved posts, the post limit |
| **DATED** | any post, with an **eligibility date in the past** (e.g. 01-07-2026) | eligibility counted to a fixed date |
| **SPARE** | anything | closing, reopening, cancelling |

Candidates to cover (use your resumes; the exact person does not matter, the kind does):

| Kind | How | Expect |
|---|---|---|
| Strong | Ph.D. awarded, NET, good marks | meets the post |
| No Ph.D. | applied for Professor or Associate Professor | meets a lower post |
| No NET and no Ph.D. | applied for Assistant Professor (UGC) | not eligible |
| Low marks, reserved category | Master's 50–54%, category SC/ST/OBC-NCL or PwD on the form | meets it with the relaxation (cl. 3.4) |
| Unclear resume | class or marks not stated | needs a person to decide |
| Scanned or photographed resume | an image saved as PDF | refused on the form / "could not be read" |
| Same person, two openings | the same resume or email in two openings | joined as one person; "Also applied for" |

---

## A. Signing in and accounts (as the university administrator)

- [x] A1. Sign out (menu under your name → **Sign out**), sign in again → you land on **Home**.
- [x] A2. Wrong password → "The email address or the password is not right." (the same for an email that has no
      account, so it never tells whether someone has one). Careful: 5 wrong passwords in a row lock that account
      for fifteen minutes ("Too many wrong passwords"); test that only on a made-up account (A5).
- [x] A3. Your name → **Change password** → the rules are listed under the new-password box and ticked as you type.
      Try `password1234` → refused, naming the rule (capital, small, number, symbol). Try one with your name or "MIT"
      in it → refused. Then a good one → sign in with it. The sign-in page shows **no** rules.
- [x] A4. **More → Accounts** → every account with its kind and what it is granted (school, department, and a badge:
      View, Edit or Approve). Administrators show "Every school"; interviewers "The interview panels HR puts it on".
- [x] A5. **Add an account**: a made-up person, an address of yours, kind **School HR** → "What it may see" appears.
      Leave the school empty → **Create** → "Not created. Choose the school this account works for." with what you typed
      kept. Choose a school at **View**; **Add another school** → a second row. Choose **I will give them a temporary
      password** → **Make one for me** → a strong one appears with every rule ticked → **Copy** → **Create**.
      → a summary: who, kind, what it may see, and to give them the password. (With staff mail set up: a welcome email
      with a link also reaches that address.)
- [x] A6. Kind **Department HR** on the add form with "Whole school" → refused ("choose the department"). Kind
      **Interviewer** or an administrator → no school is asked.
- [x] A7. (staff mail) Add another account choosing **Email them a link to choose their own password** → the summary
      says the email went → open it → **Choose a new password** (rules listed) → sign in with it. The link works once.
- [x] A8. Second browser: sign in as the A5 account with the temporary password → it must choose its own password
      first, and nothing else is offered until it does.
- [x] A9. As that View account → it sees only that school's openings; an opening shows "Your account may view this
      opening but not change it"; no upload, edit, close, decide or approve anywhere.
- [x] A10. As yourself, **Change** on its line → under "What it may see" set the level to **View and edit** → **Save**
      ("Level changed.", no school chosen again) → it can now upload, correct fields and send back, but not decide or
      approve letters ("Your account may not decide it").
- [x] A11. Set it to **View, edit and approve** → it can now decide and approve letters.
- [x] A12. **Change the kind** to Department HR → "Kind of account changed. 1 grant(s) it can no longer use were removed."
      (its whole-school grants go). Add a **department** under "Add a department" → it sees only that department's
      openings, not the rest of the school.
- [x] A13. **Set a temporary password** for it (try **Make one for me**) → at its next sign-in it must choose a new one.
- [x] A14. **Close this account** → it can no longer sign in; **Open this account again** → it can.
- [x] A15. (staff mail) Sign out, **Forgotten your password?** with an account whose address is yours → **Email me a
      link** → the email arrives → **Choose a new password** works once; the same link a second time is refused.

## B. Finding your way

- [x] B1. The menu: **Home · Openings · Letters · Reports · More**. Nothing runs under your name at the top right.
- [x] B2. **More** → Inbox, University criteria, Panel view, What the panel sees, Schools, Accounts. A number on More is
      the count of emails waiting in the inbox.
- [x] B3. **Home** → "Waiting for you" (each line: a count, the openings it is in, a button) and "Your openings". Each
      button goes to the right place (e.g. "Decide them" opens the opening with "Needs decision" chosen).
- [x] B4. **Reports** → counts by school and by opening ("Up to HR's decision", "After the interview"), by channel,
      reserved posts, and days per stage. Nothing runs off the page.
- [x] B5. `127.0.0.1:8000/hr/dashboard` (an old address) → opens Reports.
- [x] B6. Sign out and press the browser's Back → nothing of the earlier page is shown; you are asked to sign in.

## C. Schools and departments

- [x] C1. **More → Schools** → 21 schools, one line each; click one → its departments.
- [x] C2. Search `comp` → only schools with a word starting "comp"; `IT` → the School of Computing; clear → all 21.
- [x] C3. Add a department to a school → one line each: its name, then **Rename** and **Close**. **Rename** opens the
      name in place (Save / Cancel); close it → nothing runs past the card, and refreshing never asks to "resubmit the form".
- [x] C4. Add a test school, close it → not offered on **New opening**; offered on **Accounts** marked "(closed)".
      Reopen it.
- [x] C5. As a School HR account, open `/admin/schools` → refused.

## D. University criteria, highlights, marking scheme, what the panel sees

- [x] D1. **More → University criteria → Change them**: Post Assistant Professor, School "Every school", Criterion
      "Master's marks of at least (per cent)", Figure 60 → **Add** → listed under "Criteria in force".
- [x] D2. Later (H6), an Assistant Professor candidate below 60% → the application says the university criterion is not
      met, and the opening's list says "University criteria: 1 not met", but the statutory finding is unchanged.
- [x] D3. **Norms for highlights**: h-index above 5 → **Save**. A candidate above it later shows a highlight on their
      application ("Highlights").
- [x] D4. **Interview marking scheme**: change a criterion's label or marks → **Save the marking scheme**. (An opening
      keeps the scheme it had when its first marks were entered.)
- [x] D5. **More → What the panel sees** → tick or untick parts → **Save** → the interviewer sees only those (M14).
- [x] D6. Remove the criterion from D1 when done → it asks first; applications already assessed keep what they recorded.

## E. Openings

- [x] E1. **Openings → New opening**, School of Computing → the department list shows only CS and IT.
- [x] E2. Choose the rules (UGC or the AICTE discipline), title, specialisation, pay level, description, further
      requirements, closing date.
- [x] E3. Posts 2 with **3** reserved for SC → refused, and everything typed is kept. Make it 2 posts, 1 SC.
- [x] E4. Create → you land on its **Settings**: "Opening created", the details and the **Link for applicants**
      with **Copy**.
- [x] E5. The head on every tab: name, "Accepting applications", closing date and posts, **Its application form**,
      **Print or download**; tabs **Applications · Interviews · Letters · Settings**.
- [x] E6. **Its application form** → opens in a new tab (the opening stays in the first); the details show, with
      "2 posts (1 SC reserved; 1 unreserved)".
- [x] E7. **Settings → Edit the details** → change the pay level → saved, back on Settings.
- [x] E8. Create **DATED** with an eligibility date in the past → its Settings say "Eligibility counted as on" that
      date, "the eligibility date set for this opening".
- [x] E9. Give two openings the same **advertisement reference** → Reports can compare them by advertisement.
- [x] E10. On an opening with assessed, undecided applications, **Edit** and change the rules (e.g. UGC → AICTE) → the
      edit page warns first; after saving, "… application(s) not yet decided were assessed again"; decided ones keep
      their decision.
- [x] E11. **SPARE → Settings → Close this opening** → "Closed"; its form says "This opening is no longer accepting
      applications." **Reopen this opening**.
- [x] E12. **SPARE → Cancel this opening** without a reason → refused; with one → cancelled, no Reopen; its form says it
      "was withdrawn and is not accepting applications".
- [x] E13. **Openings** list → search, and the **All / Accepting / Closed** filters.

## F. Getting applications in

**On the form (second browser, not signed in):**

- [x] F1. `/apply` → the open openings; choose UGC-AP → the form asks for email and phone **once**, UG and PG (each
      with "Subject or branch" and examples), Ph.D. (Awarded / Thesis submitted / **Pursuing** / No Ph.D.), NET/SET,
      posts held, **the resume** (the only file), the privacy notice and the declaration.
- [x] F2. Ph.D. "awarded" and NET "yes" → their details appear (no upload boxes); NET back to "No" → its details go.
      Ph.D. "Pursuing" → no details asked.
- [x] F3. Leave required fields empty → **Check my details and submit** → the check sheet first names the email and
      the phone ("Check both carefully"), then lists everything; **Submit application** → refused with each problem
      named; what you typed is kept (the resume must be chosen again).
- [x] F4. A scanned or photographed resume → refused: "no text that can be read".
- [x] F5. Submit properly → "Application received": the reference and **Your private link**. Copy the link.
- [x] F6. Refresh that page → no second application. Back, and submit again → a page **"You have already applied"**
      (not a red form error, no form, no APP- reference shown); refreshing it sends nothing.
- [x] F7. Apply again to the **same opening** with the same email → the same "You have already applied" page. With
      mail set up: **Send my link again** → "on its way to the email address on your application"; the test copy
      arrives at your test address (never the applicant's). The button works once.
- [x] F8. Apply to **another** opening with the same email → accepted: one candidate, two applications.
- [x] F9. A closed or cancelled opening's form → it says it is not accepting applications.
- [x] F10. Your mailbox → the "Application received" acknowledgement, as a test copy.

**By HR upload:**

- [x] F11. An opening → **Add resumes** → several PDF/DOCX at once → **Upload** → "Resumes uploaded": each "Added" as
      APP-…, labels neat on the right.
- [x] F12. The same file again into the same opening → "Not added, already uploaded for this opening".

**By email (your connected inbox):**

- [x] F13. From a personal address, email the HR mailbox a resume, with **OPN-0000x** (an open opening) in the subject.
      **More → Inbox → Check inbox** → it becomes an application under that opening; an acknowledgement is drafted
      on Letters (an emailed resume's address must be approved).
- [x] F14. An email without an opening reference → it waits under "Waiting for you": **File under this opening** or
      **Set aside**.
- [x] F15. Reply to one of your test-copy letters (quoting its APP- reference) and check the inbox → it is filed as
      a message on that application (History tab), not as a new application.

## G. Reading

- [x] G1. [G] **Home** → "application(s) waiting to be read" → the opening's **Read the N waiting applications** (or
      Openings → **Process queue**) → the page refreshes while it reads, then "Read N application(s)".
- [x] G2. A clean reading → **assessed at once**: the list shows the finding and **Decide**, no "Assess" step.
- [x] G3. A reading the reader was unsure of → "Fields to check" → open it → **Check the fields** → correct or confirm,
      save → "The application was assessed: its finding is below."
- [x] G3a. No teaching experience is not a question: a resume with no teaching post (or a form listing no post held,
      such as Anwesha Kashyap's) is assessed without "Teaching experience stated (years)" being asked; "What the reader
      found" says "No teaching posts found in the resume: counted as 0" (or "The application form lists no post
      held: counted as 0").
- [x] G4. An unreadable file (uploaded) → "could not be read; see Needs attention" on the Openings page.
- [x] G5. If a reading job stops after repeated failures (Gemini down), Openings → Needs attention → **Try again**.
- [x] G6. [G] On an application, **Resume read badly? Read it again** → back in the queue; reading it again replaces
      what was read (hand corrections included; category and form answers are kept).
- [x] G7. **Open the resume** (top right of an application) → the original file opens.

## H. Assessment and the finding

- [x] H1. The strong candidate → "Meets the post", every requirement met, with clause and page.
- [x] H2. No Ph.D. for Professor/Associate → "Meets a lower post · Meets Assistant Professor" (or Associate).
- [x] H3. No NET and no Ph.D. for UGC Assistant Professor → "Not eligible", naming the clause.
- [x] H4. Reserved category with 50–54% → meets it, the relaxation named.
- [x] H5. Class or marks not stated → "Needs a decision", saying what is missing.
- [x] H6. The university criterion from D1 → shown beside the finding, not changing it.
- [x] H7. On the application, **Summary** → the assessment with each requirement (Met / Not met / Open), experience
      counted, research score, short-listing score, rules applied, and "Counted as on" with its reason.
- [x] H8. Open an application (not yet decided) → **Resume details** tab → under the posts table, **Correct the dates or
      type of a post, or add a post** (the candidate's posts held, not the opening) → save → "The application was assessed again with
      them."; a post of type "Other" is not counted.
- [x] H8a. Every page but Home has **← Back to …** at the top, named for where it goes (an application → its opening;
      an opening's Edit, Settings, Interviews → the opening; Openings, Schools, Accounts, Inbox, Reports → Home; the
      application form → all openings). In the posts editor the From and To boxes show a whole date (15-07-2019).
- [x] H9. An HR-uploaded application → "Form answers not yet entered" (category, state, …) → **Enter them now** →
      fill them → it is assessed again with them.
- [x] H10. A candidate moved to another opening (Settings → **Move all**, or the application's **Filed under the wrong
      post? Move to**) → assessed again at once under that opening's post and rules.
- [x] H11. **DATED** → its applications are counted to its eligibility date (H7 says which date and why).

## I. The same person in two openings

- [x] I1. Upload a resume already in one opening into **another** opening, read it → no question: it is joined to
      the person on record and assessed at once; each application says "Also applied for OPN-… (post)", linking to
      the other. History says "Joined to the applicant already on record".
- [x] I2. Upload a resume already in an opening into the **same** opening, read it → held: "Already applied to this
      opening (APP-…)" on the application, the opening's list and Openings → Needs attention.
- [x] I3. **Withdraw this copy** → withdrawn, the earlier one stays. (Or withdraw the earlier one instead → the held
      copy is joined and assessed.)

## J. Deciding

- [x] J1. An application → top line "Waiting for your decision" → **Decide** → **Approve as assessed** → decided; a
      letter is drafted; the top line now offers **Read and approve the letter**.
- [x] J2. Another → **Or override it** → a different outcome and a justification → **Record my decision** → "Overridden
      by HR" with the justification; the finding is still shown beside it; the letter has a part `[HR: …]` to write.
- [x] J3. A "Needs a decision" one → **Decide it yourself** → record it.
- [x] J4. **Or send it back** → "Correct the record first", tick a field → **Send back** → that field reopens;
      save it → assessed again.
- [x] J5. **Or send it back** → "Assess it again as it stands" → **Send back** → "Returned, and assessed again as it
      stands."
- [x] J6. A decided one whose letter is not sent → **Reopen this decision** with too short a reason → refused; with a
      reason → reopened, its letter dropped, assessed again, waiting for your decision.
- [x] J7. A decided one whose letter has been sent → no Reopen.
- [x] J8. **Withdraw this application** (Summary → Other actions) → it asks first → withdrawn; its unsent letters are
      dropped.
- [x] J9. An Edit-level account (A9) → "Your account may not decide it."

## K. Letters

- [x] K1. After J1, the application's **Letters** tab → one line per letter; **Read and approve** → the letter's own
      page: "Written by the system", the test-mode notice, a **Back** button.
- [x] K2. Change a word → **Save changes** → "Saved", you stay on the letter.
- [x] K3. A letter with `[HR: …]` (J2) → **Approve and send** refused until that part is written.
- [x] K4. [G] **Reword with the language model** → reworded (or "Google is busy …", letter unchanged).
- [x] K5. **Approve and send** → back where you opened it, "Sent as a test copy …"; the letter says "Sent … (test copy
      to your address)"; a copy reaches your mailbox with `[test copy; would go to …]`.
- [x] K6. **Discard** another letter → it asks first; nothing is sent.
- [x] K7. **Letters** (top menu) → letters not yet sent from all openings; the kind buttons filter; **Tick all** ticks
      only the kind shown; **Approve and send the ticked emails** → one summary of what went.
- [x] K8. An opening's **Letters** tab → that opening's letters, sent ones included; **All openings** and **Only those
      not yet sent** switch; refresh keeps the choice.
- [x] K9. **Write to candidates** → tab **A group of candidates** → **Openings** dropdown: tick one or more ("2 openings
      chosen"); **Candidates** dropdown: a group (everyone, short-listed, not short-listed, interview arranged,
      selected, waitlisted, not selected) → "N candidates will get a draft" with **See who** → press a `{name}` chip to put it in the message → one draft per candidate, filled in.
- [x] K10. Tab **Candidates I pick** → narrow by opening or search ("N ticked" counts) → tick two from different
      openings → one draft each (a group chosen in the other tab does not count).
- [x] K11. An application's **Write to this candidate** → the form with that person ticked.
- [x] K12. An application without form answers (upload or email) → **Ask the candidate for their details** → a
      "Request for details" letter; approve it.
- [x] K12a. An opening with HR uploads → "N candidates came without the form's answers" → **Ask them all for their
      details** → "N request(s) for details drafted"; the box goes; approve them together on **Letters**.
- [x] K13. A not-eligible decision letter → it gives the reasons with clause and page, and does not ask for documents.

## L. The candidate's own page (second browser, the private link)

- [x] L1. After applying → **Received**, with **Withdraw my application**; the acknowledgement's test copy carries the
      same private link.
- [x] L2. After the decision letter is sent → it says short-listed (or not), only what the letter said.
- [x] L3. After K12's letter → "Please give your details" (no file to upload) opens **filled in from the resume**, with
      "We have filled in what we read from your resume" → check, complete (Ph.D., NET/SET if empty) and send → "Your
      details have been added"; on HR's side they show under **Form answers**, with no experience difference when the
      posts match.
- [x] L4. `/my` → the reference and email → "If the reference and the email address match an application, its link has
      been sent …"; one test copy arrives. At once again → the same answer, no second email; after 10 minutes, another.
- [x] L5. A wrong email on `/my` → the same answer (it never says whether someone applied); nothing is sent.
- [x] L6. After an invitation is sent (M4) → the interview shows under "Will you attend?". **I cannot attend at this
      time** with no note → refused; with a note → recorded; then **I will attend**.
- [x] L7. After the offer letter is sent (M20) → **I accept the offer** / **I decline the offer** → **Send my answer**
      (asks to confirm) → final.
- [x] L8. On another application, **Withdraw my application** → asks first → withdrawn; HR's page says "Withdrawn by
      the candidate" with the time, and History lists it; no letter goes to it afterwards.

## M. Interviews

- [x] M1. An opening's **Interviews** tab → three parts: **Candidates** (grouped: Needs you, Waiting on someone else,
      Done folded), **Merit list**, **Panel and settings**; each row has its **next step** in words, and opens on
      the one form that step needs; other actions are small buttons ("Change the offer…") that open their form.
- [x] M2. **Panel and settings → The panel** → add the interviewer → their name shows. Remove and add again.
- [x] M3. A candidate's row → **Arrange the interview** about 30 minutes ahead (time enough to send the invitation and
      answer it in L6 before it begins) → invitation drafted; next step "Letter to
      approve".
- [x] M4. **Read and approve** the invitation → **Approve and send** → back on Interviews with that row open.
- [x] M5. Another candidate at an overlapping time → refused, naming the clash.
- [x] M6. **Arrange several interviews at once** → tick two, 30 minutes each → times 30 minutes apart; invitations
      drafted.
- [x] M7. **Move the interview** → a new invitation; the old appointment kept as history.
- [x] M8. After L6 → the row's answer shows "Will attend" or "Cannot attend" with the note; "Cannot attend: move it".
- [x] M9. (staff mail) **Panel and settings → Email the panel their schedule** → the dialog says it goes to your address → "sent
      … as test copies to …; no panel member received it" → it arrives in **your** inbox, `[test copy; would go to …]`.
- [x] M10. Second browser as the **interviewer** → only candidates of openings whose panel they sit on.
- [x] M11. Before the interview time → marks cannot be entered yet; after → enter marks and comments → saved; only
      their own marks are shown; they can change them until HR records the result.
- [x] M12. A candidate who did not come → **Mark absent** (after the time) → "Absent: arrange again or record".
- [x] M13. **Merit list** → rank by average, "Marked by N of M", "From the form" differences.
- [x] M14. **Panel and settings → What this panel sees → Change it for this opening** (as university administrator) → tick contact
      details → the interviewer sees them for this opening only. Set it back.
- [x] M15. **Record the result → Selected** → a result letter drafted; **do not send it yet**; the interviewer no longer
      sees the candidate.
- [x] M16. **RES** (1 SC reserved of 2): select one General candidate → for the next General one, **Selected** is not
      offered ("Selected is not offered: …"), an SC one still can be.
- [x] M17. **Waitlisted** and **Not selected** for others → their letters drafted.
- [x] M18. **Make the offer of appointment**: joining date before the answer-by date → refused; proper dates, pay,
      reporting to → an offer letter drafted.
- [x] M19. Change the result to **Waitlisted** before sending → the unsent offer letter is discarded. Back to
      **Selected**, make the offer again.
- [x] M20. Send the result letter, then the offer letter (the offer alone is refused: "Send the result letter first")
      → "Offer sent; waiting for the candidate's answer"; Home lists the offer with its
      answer-by date; the row no longer offers "Change the result".
- [x] M21. After L7 → "Offer accepted" (or declined: the post is free again, another candidate can be selected).

Rechecks of the gaps built after part M (2026-12-04):

- [x] M22. Signed out, open an HR page's address, then sign in as the interviewer → their own candidates, not a
      refusal. Typing an HR address by hand → the refusal says "the openings whose interview panel it sits on" and
      offers **Back to my candidates**.
- [x] M23. As the interviewer, click a mark box and turn the mouse wheel → the page scrolls; the mark stays.
- [x] M24. The merit list on the Interviews tab shows the name of a candidate HR uploaded (APP-000015).
- [x] M25. A short-listed candidate HR uploaded, before any result → the application page's side panel → **Record the
      category, disability status or state** → choose one → "Recorded: category."; **History** lists it with you
      and the time.
- [x] M26. A candidate whose offer has gone, not yet answered → **Change the offer** → the new letter says "This offer
      replaces the one we sent you on …"; **Change the result** is still not offered; their private page says "The
      offer of appointment is being revised" with no answer buttons, until the new letter is sent.
- [x] M27. (the redesign) A candidate marked absent → under **Needs you**; the row opens on **Arrange the interview**
      and **Record the result** (Not selected), with no word on why Selected is missing and no invitation to the
      missed interview. A candidate whose result letter has gone → under **Done**, folded; a merit-list link to them
      opens the Candidates part and their row.

Built after testing (2026-12-06):

- [ ] M28. As School HR, an opening → **Interviews** → **Panel and settings** → **Someone new? Make an interviewer
      account** → a made-up name and an address of yours → "Interviewer account made for … and added to the panel"; the
      welcome email arrives only at your test address. Its link → choose a password → signed in, the interviewer sees
      this opening's short-listed candidates and nothing else. The same address again → refused, what you typed kept.
      As the university administrator, **Accounts** lists them with "Made by … from an opening's panel".

## N. Printing and downloads

- [x] N1. **Print or download → Digest** → applications grouped by where they stand; not ranked.
- [x] N2. **Full record of the opening** → every application with its decision, who made it and when → print to PDF.
- [x] N3. **Merit list** → each member's marks by criterion, average, result, lines to sign → print (landscape) and
      **Excel**.
- [x] N4. **Everything, as an Excel file** → sheets for candidates and interviews, keyed by APP- reference.
- [x] N5. Apply once as `=Test Name` → in both Excel files the name shows exactly as typed, not as a formula.
- [x] N6. (recheck, built 2026-12-05) **Full record** of an opening with a withdrawn candidate who had been short-listed
      and marked → their row says "Short-listed" (not "Not decided"), "not ranked (withdrawn)" (not "rank None") and
      "withdrawn by the candidate" (small "t"); a "Request for details" letter is named so (not "REQUEST"); an offer whose
      letter was never sent says "Recorded; its letter has not gone". The **Digest** heads its count "Screening-decision
      emails".
- [x] N7. (recheck) **Everything, as an Excel file** → the `=Test Name` cell and a phone starting with "+" show with no
      apostrophe; the interviews sheet says "held" for a marked interview.

## O. Who may see what

- [x] O1. School HR of another school → your openings and applications "do not exist" for it.
- [x] O2. Department HR → only its department's openings, on Home, Openings, Letters and Reports.
- [x] O3. Interviewer → only the panel pages; an HR address says "Your account does not allow this".
- [x] O4. HR administrator → no Schools, Accounts or What the panel sees (refused).
- [x] O5. A candidate's private link changed by one character → "not found".
- [x] O6. (recheck, built 2026-12-05) Signed in, type an address that does not exist (e.g. `/admin/accounts`) →
      "Page not found" keeps your menu and "Back to the first page", no "Staff sign-in". An HR administrator opening
      `/admin/views` is told "Only a university administrator decides what the interview panel sees".
- [x] O7. (recheck) Home's "Letters to approve" no longer counts an invitation to an interview already held (Letters
      still lists it, saying it cannot be sent). A private link's page ends "Questions about your information: Human
      Resources, …" (until `PRIVACY_CONTACT` is set), not the no-reply address. The application form, with the degrees
      empty, gives "B.Sc. or B.Tech." for the Bachelor's and "M.Sc. or M.Tech." for the Master's.

## P. On your phone

- [x] P1. Home, an opening (four tabs), Interviews (open a row), an application (all tabs), a letter, the Letters list,
      the application form, a private link → nothing runs off the side; ☰ opens the menu and "More" opens in place.

---

If anything differs from what is written here, send me the step code and what you saw (a screenshot helps).
