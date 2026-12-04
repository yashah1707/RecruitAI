# Making RecruitAI easy to use: the clean-up plan

Status: **approved by Yash on 26-11-2026** ("Yes, start step 1"). All six steps done (26-11-2026).
Made on 26-11-2026, after Yash found the app overwhelming, confusing and messy while testing it by hand.

How this was checked: every page was opened as each kind of account (HR, university administrator, interviewer,
candidate), on a laptop screen (1440 wide) and a phone (390 wide), on a throwaway copy with made-up candidates.
Each page was photographed and measured for overlaps, text running off the edge, length and number of buttons.

---

## 1. What is wrong today

### Things that overlap or run off the page (real faults)

| Where | What happens |
|---|---|
| The menu, for the university administrator | 9 items do not fit: "Accounts" runs under your name and initials. |
| Dashboard | The tables are wider than the page: the last "After the interview" columns ("Offer accepted"…) are cut off. |
| Reports | The last column ("Result to the candidate's answer to the offer") runs off the page; the page scrolls sideways. |
| An application's page, on a phone | The photograph sits on top of the "Checked" column of the documents table. |
| Schools | The search box's hint is cut off ("Search by school, code, faculty ("). |

### Too much on one page

| Page | Today |
|---|---|
| An application | Up to **13 sections** and **14 buttons**; about 4 screens on a laptop, 7 on a phone. The full text of the letter is printed on it. Each document has its own drop-down, note box and Save button. |
| An opening's Interviews | About **4 screens** (5 on a phone): the panel, "arrange several", what the panel sees, the merit list, then every candidate with **every letter printed in full** (invitation, result, offer). |
| An opening | **22 buttons**: 4 at the top, an upload box, 5 more above the list, and "Move all" at the bottom. |
| The menu | 9 items for you; Dashboard and Reports overlap; "Panel view" means something different from "What the panel sees". |

### The same job done in different places

- **Letters can be read and approved in 4 places**: the application's page, the opening's "Emails to candidates", the
  Letters page, and the Interviews page. Each looks and works a little differently.
- **Counts are in 2 places**: Dashboard and Reports.
- **Printing an opening** is in 3 places: Digest, Full record, Download as Excel (plus the merit list).

### Too many words

Most pages explain themselves in full sentences under every heading (the application form has 15 hints, the panel
settings page 19, the schools page 22). It is all correct, but read together it is a wall of text.

---

## 2. What each person actually does (the everyday path)

**HR (school HR, HR administrator, you):**
1. Make an opening and share its link (or upload resumes).
2. Applications come in; the reader reads them and the rules assess them.
3. Decide each one (short-list or not), and send the letter.
4. Arrange interviews, send invitations.
5. After the interview: see marks and the merit list, record results, send result letters.
6. Make the offer to the selected; see the answer.

**University administrator (you), now and then:** schools, accounts, university criteria, what the panel sees.

**Interviewer:** see my candidates, open one, enter marks. (This side is already simple.)

**Candidate:** apply, keep the private link, answer the invitation, answer the offer. (Already simple.)

So the app should be built around **steps 1–6 of HR**. Everything else is "now and then" and should be out of the way.

---

## 3. The proposal

### A. A short menu, and a "Home" that says what needs you

- **Menu: Home · Openings · Letters · Reports**, and a **"More"** drop-down for the now-and-then pages
  (Inbox, University criteria, Schools, Accounts, What the panel sees, Panel view).
  Interviewers keep their one item.
- **Home** (replaces Dashboard as the first page) is a to-do list, nothing else:
  "3 applications to decide · 2 letters to approve · 1 opening with interviews to arrange · 1 offer waiting for an
  answer", each a link straight to the place to do it.
- **Reports** takes the Dashboard's counts too, so counts live in one place; its wide tables are split so nothing
  runs off the page.

### B. An opening = one header and four tabs

**Applications · Interviews · Letters · Settings**

- *Applications*: the list (as today) with its filters. Nothing else.
- *Interviews*: see C.
- *Letters*: this opening's letters (the same list as the Letters page, filtered).
- *Settings*: edit, the link for applicants, upload resumes, move all, close, cancel.
- Digest, Full record, Excel and the merit list go under one **"Print or download"** button.

### C. Interviews: a table, not a wall of letters

- One row per candidate: name · interview time · their answer · marks · result · **one button for the next step**
  ("Arrange", "Record result", "Make offer"…).
- Letters show as one line ("Invitation · sent 26-11 · Open"), never in full. The full letter opens on its own page.
- The panel, "arrange several at once" and what the panel sees fold into small boxes at the top, closed by default.

### D. An application = "where it stands" first

- At the top: **where it stands** in one sentence, and **one main button** for the next step
  (e.g. "Decide", "Approve the letter", "Arrange the interview").
- Below, tabs: **Summary** (assessment and decision) · **Documents and form** · **Resume details** · **Letters** ·
  **History**.
- Documents: one table, a **"Mark all as checked"** button, and "Report a problem" per row only when needed
  (no drop-down and Save on every row).
- The letter is a line with "Open" (see E), not printed in full.

### E. Letters in one place

- Every letter is read, changed, approved or discarded on **its own letter page** (it exists already:
  `/hr/letters/{id}`), reached from the Letters page, the opening's Letters tab, the application, or Interviews.
- The other three ways of approving go; everywhere else shows a one-line summary and a link.

### F. Fewer words

- One short line under a heading at most; longer explanations move into the "How this works" boxes that are
  already used on some pages, closed by default.

---

## 4. Order of work (each step shown to you before the next)

| Step | What | Size |
|---|---|---|
| 1 | Fix the overlaps and the parts running off the page (menu, dashboard, reports, photo, search box) — **done 26-11** | small |
| 2 | Menu with "More", and the Home to-do page — **done 26-11** | medium |
| 3 | Letters in one place (E) — **done 26-11** | medium |
| 4 | The opening's tabs (B) and Interviews as a table (C) — **done 26-11** | large |
| 5 | The application's page (D) — **done 26-11** | large |
| 6 | The words (F), page by page — **done 26-11** | medium |

Nothing is removed from what the app can do: every feature stays, it only moves to where it is expected.
All automated tests are kept passing, on SQLite and PostgreSQL, after each step.

## 5. What Yash needs to decide

1. Approve the plan as a whole, or say what to change.
2. Home as a to-do list instead of the Dashboard: yes or no?
3. Tabs on the opening and the application: yes or no?
4. Start with step 1 (the overlaps) straight away?

## 6. Done so far

**Step 1 (26-11-2026).** The menu's "More" drop-down (from step 2) was brought forward, as it is the fix for the
menu running under the account name: the bar holds Dashboard, Openings, Letters, Reports; Inbox, University
criteria, Panel view, What the panel sees, Schools and Accounts are under "More" (with the inbox count on it).
The dashboard's tables are each split in two ("Up to HR's decision", "After the interview"), so every column fits.
Reports has shorter column headings and its tables scroll inside their box. The photograph on an application sits on
its own line above the documents table. The schools search box has a short hint. Found in the re-check and fixed:
the interview marks table ran off a phone screen (now shown as cards), and the application's tabs went past the
edge of a phone screen (they now wrap). Checked on every page at 1280, 1440 and 390 wide: nothing overlaps and
nothing runs off the page.

**Step 2 (26-11-2026).** **Home** is every staff account's first page (the bare address, and the first item of the
menu): "Waiting for you", one line per thing to do with its count, the openings it is in (each a link) and one button
to where it is done; then "Your openings", the openings in use. What it lists, in the round's order: applications
waiting to be read, that could not be read, to check, to assess, to decide; letters to approve; short-listed candidates
with no interview arranged; candidates who said they cannot attend; candidates who missed their interview; results to
record; selected candidates with no offer; offers waiting for the candidate's answer (with the answer-by date); and, for
administrators, emails in the inbox and reading jobs that stopped. Each is counted over the openings the account may
see and shown only to an account that may do it (deciding, approving and results need approval rights). "Decide them"
opens the opening with "Needs decision" already chosen. The **Dashboard** is gone from the menu: its counts are at the
top of **Reports** (across the university for an administrator, over its own openings for anyone else), and the old
address leads there. Checked at 1440 and 390 wide for HR, a department account and an interviewer (who is still kept
to the panel's pages).

**Step 3 (26-11-2026).** A letter is read, changed, reworded, approved or discarded on **its own page** only. That page
now has everything the application page's editor had (rewording, who wrote it, test-mode or live, no-address and
reason-to-write warnings) and a **Back** to the page it was opened from; once the letter is sent or discarded, it goes
back there (only ever to a page of this site). The application shows **Letters to the candidate**, one line per
letter with a button, and its "letter waiting" banner opens the letter. The Interviews page shows each letter as one
line ("Invitation · Sent … · Read"), not the full text: about half the length. The opening's **Emails to candidates**
page is gone: **Letters** on an opening's page opens the Letters page for that opening, sent letters included, and the
old address leads there; the Letters page can also show sent letters for all openings. The ticked-letters list shows
each letter's subject as a link instead of its whole text.

**Step 4 (26-11-2026).** Every page of an opening has the same head (name, whether it accepts applications, **Its
application form**, **Print or download** with the digest, full record, merit list and Excel) and four tabs:
**Applications** (the list and what waits to be read, assessed or approved, with **Add resumes**), **Interviews**,
**Letters** (the Letters page for this opening) and a new **Settings** (details and **Edit**, the link for applicants,
upload, moving the applications, close, reopen and cancel; closing, reopening, cancelling and moving come back to it,
and a new opening lands on it). The assess prompt says which date eligibility is counted on. On **Interviews** the
panel, arranging several and what the panel sees are folded to one line each; every candidate is one row (interview,
answer, marks, result, and the **next step** in words, such as "Arrange the interview", "Letter to approve", "Record
the result", "Make the offer", "Waiting for the answer"), opening on its forms and letters; a link to a candidate
(a letter's Back) opens its row. Interviews went from about 3,900 to 1,180 pixels on a laptop (5,180 to 2,060 on a
phone); the opening's page from 1,550 to 900. Found and fixed while checking: an invitation that could no longer be
sent (its interview had passed) made a candidate show "Letter to approve".

**Step 5 (26-11-2026).** An application's page opens with one line on where it stands and one main button (the head no
longer has a second "Decide"): fields to check, the same-person question, your decision (or, for an account that may
not decide, who will), ready to be assessed, a letter waiting, waiting to be read, short-listed ("Go to the interview",
which opens the candidate's row on Interviews), or nothing waiting. Five tabs replace four: **Summary**, **Documents and
form** (differences, documents, what was stated, asking for them; "(N to look at)" when there are differences or
problems), **Resume details** (the profile and the publications and activities together), **Letters (N)** and
**History**. A document is recorded with **Matches**, or **Report a problem** with a note; **Mark all … not yet checked
as matching** does the rest at once (`POST /hr/applications/{id}/documents/check-all`). Application 8 of the test copy
went from about 4,120 to 1,600 pixels on a laptop (7,290 to 3,600 on a phone).

**Step 6 (26-11-2026).** The 44 hints of 22 words or more were read one by one: 38 are now one short line, and where the
rest still matters (what reading a resume again replaces, what rewording sends to the language model, what reopening a
decision does) it is kept under a **More** link, closed. The 13 still at 22 words or more are two short sentences, or
reach that length only with a warning shown in particular cases, or are read by candidates (file sizes, keeping the
private link) or printed (the merit list). Words on the busiest pages, before the clean-up and after: Interviews 609 to
176, an opening 342 to 150, an application 751 to 364.

## 7. Where it ended

| Page | Before | After |
|---|---|---|
| Menu (university administrator) | 9 items, ran under the name | Home · Openings · Letters · Reports · More |
| First page | Dashboard of counts | Home: what waits for you, with a button each |
| An opening | 22 buttons, 1,550 px | 4 tabs, 900 px |
| Interviews | letters in full, 3,900 px | a row per candidate with the next step, 1,180 px |
| An application | 13 sections, 4,120 px | where it stands + 1 button, 5 tabs, 1,600 px |
| Letters | approved in 4 places | approved on the letter's own page only |
| Long hints (22+ words) | 44 | 13 (the rest one line, or folded under More) |
