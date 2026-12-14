# Exam

Exam practice for Nepal: IOE engineering entrance, CEE medical entrance, Loksewa
first paper and job interviews. One codebase gives a website, an installable web
app, and an Android app.

**Live: https://examnepal.onrender.com** (free hosting, so the first visit
after a quiet spell takes up to a minute to wake).

The app's name, "Exam", is set in `frontend/src/lib/brand.ts`,
`frontend/src/lib/hooks.tsx` (tab titles), `frontend/index.html`,
`frontend/public/manifest.webmanifest`, `frontend/capacitor.config.ts` and the
Android project's `strings.xml`. The Android app id is `app.exam.prep`.

## What works

- **No sign-up wall.** A new visitor is a guest from the first tap and can look around
  and practise at once. Signing up later loses nothing, and logging in on a new phone
  brings the guest's work along.
- **Practice.** Ten questions at a time by subject or topic. New questions come
  first, then the ones answered wrong. The answer and an explanation show at once.
- **Mock tests.** A timed paper drawn fresh for each sitting, with the exam's own
  negative marking, an answer sheet, and mark-for-review. Answers save as you go;
  when the time is up the server marks whatever was saved.
- **Two free tests, then a price.** A mock test needs an account. Each account sits two
  tests free; after that a test costs Rs 10. Practice stays free for everyone. See
  "Paid tests" below.
- **The admin approves each account, or lets them in automatically.** Signing up sends
  a request; the account opens when the admin approves it on the admin page. A switch
  on that page accepts new accounts automatically instead. See "Accounts and the
  admin" below.
- **Top scorers, and a prize.** Each exam's page shows the best scorers of its full
  mock test, of this week and of all time. The week's best scorer sits mock tests free for the next two
  weeks. See "Top scorers" below.
- **Results.** Score, rank among all sittings, a table by section, and every
  question with the right answer and why.
- **Progress.** Day streak, the last fourteen days, each subject, every test sat.
- **Saved and mistakes.** Bookmark any question; wrong answers wait in a list
  until they come out right.
- **Interview cards.** A question, then a model answer, sorted so the ones you
  did not know come first.
- **Nepali and maths.** Questions in Devanagari, and formulas written as LaTeX
  between dollar signs and drawn by KaTeX.
- **Admin page** at `/admin`, behind the admin's username and password: the numbers,
  the people asking for an account, the question bank, add one question in a form
  or paste many as JSON, and give tests to an account by hand.

## The question bank

94,308 different questions ship in `backend/seed/questions/`. The app counts 152,461, because each exam counts its own and some are shared: physics and chemistry belong to both CEE and IOE, and BSc Nursing sits the same paper as CEE and shares all of its questions:

| Exam | Questions |
| --- | --- |
| CEE Medical | 41,240 (zoology 7,508, botany 7,510, chemistry 9,681, physics 9,682, mental agility 4,429, pharmacy 540, laboratory technology 360, basic health knowledge 450, Ayurveda 270, radiography 270, physiotherapy 270, ophthalmic science 270) |
| BSc Nursing | 38,810, CEE's questions in the five subjects of its paper (see below) |
| IOE Entrance | 36,340 (mathematics 11,290, physics 9,687, chemistry 9,683, English 5,680) |
| Loksewa | 22,787 for five exams on one bank (see below): Nepal GK 4,054, constitution 2,425, world GK 3,248, IQ 2,532, English 1,890, management 1,890, education 1,798, office skills 1,350, economy 1,260, ICT 990, Nepali language 990, education laws 360; 18,017 in Nepali, 4,770 in English |
| Job Interviews | 13,284 (785 HR cards, 2,170 CS cards, 10,329 aptitude questions) |

The mental agility questions include 359 "count the shapes" problems with line
drawings (see Drawings in `backend/seed/FORMAT.md`).

Physics and chemistry are shared: files named `cee+ioe.*.json` load into both
exams, because the two entrance exams share the NEB syllabus. BSc Nursing is
shared whole: its entry in `catalog.json` says `"questions_from": "cee"`, so
every CEE file is loaded into it too, and it has its own page, mock tests and
top-scorers board. Every file passes
`backend/tools/check_bank.py` and `frontend/scripts/check-formulas.mjs`, and
every calculated answer was checked by program when it was written. The format
and the checks are described in `backend/seed/FORMAT.md`. Add questions by
adding a file there, or through the admin page.

The first 4,156 questions were each read by hand. Every later batch was answered a
second time, blind, by a solver who had not seen the answers; each difference and
each doubtful fact was then settled by hand, and every drawing was recounted by
`backend/tools/check_figures.py`. Interview cards have no options to answer blind, so each
batch of cards was read by a second reviewer instead.

The latest 20,113 (December 2026) went through the same blind second answer, but
the differences were settled by a third solver working each one out, not by
hand: of some 210 questions flagged, 3 answers were corrected, about 48 questions
reworded and 5 deleted. Among those 20,113, the Loksewa questions on Nepal's history, culture and
constitution are the likeliest to hold a mistake; report one through the admin
page and it can be fixed or hidden there.

A further 26,367 (also December 2026) were written and checked the same way,
with the options of each question shuffled before the blind answer so the
position of the right option gives nothing away: of 181 questions flagged, 5
answers were corrected, 64 questions reworded and 3 deleted.

### Five exams inside Loksewa

Loksewa is five exams that share one question bank, so no question is loaded or
counted twice. Its entry in `catalog.json` lists them under `posts`, each with the
subjects it asks and the mock tests that are its papers, and the Loksewa page
asks which one you are sitting and then keeps the subjects, the papers and the
top-scorers lists to it:

| Exam | Full paper |
| --- | --- |
| Kharidar | 50 questions, 45 minutes: general knowledge and basic office skills |
| Nayab Subba | 50 questions, 45 minutes: general knowledge 60 marks, mental ability 40 |
| Section Officer | 100 questions, 90 minutes: general awareness 50, aptitude 30, English 20 |
| Sansthan (public corporations, pre-qualifying) | 50 questions, 45 minutes: ten sections of ten marks |
| Teacher Service (primary level, general paper) | 50 questions, 60 minutes: general knowledge 30 marks, education 40, ICT 10, education laws 10, mental ability 10 |

A section of a mock test may name `topics` in `catalog.json`; it is then drawn
only from those topics of its subject, which is how one subject serves several
sections of a paper. The patterns follow the published syllabuses as the
preparation sites give them; the split of the Kharidar paper between its two
halves is not given there and is taken as even. The weekly prize is one for
all of Loksewa: the best score in any of the five full papers.

The 7,200 questions written for these papers in two runs (English, Nepali
language, office skills, economy, management, ICT, education and the education
laws) were checked the same way: of 52 flagged, 32 stood as written, 20 were
reworded and no answer needed correcting. Those on the education laws and the economy are
the likeliest to hold a mistake.

A further 9,720 across all the exams (December 2026) took the count to 125,053:
of 51 flagged by the blind second answer, 23 stood as written, 27 were reworded
and 1 answer was corrected. One checker wrote an answer list without solving
and another's list was malformed; both batches were answered again blind
before they were accepted.

The last run (December 2026) was stopped early. Of its 182 batches, the 157 that
were finished and checked are in: 13,550 entries, 680 of them interview cards
read by a second reviewer. Of 65 questions flagged by the blind second answer,
32 stood as written and 33 were reworded. The 25 batches that were unfinished
or had no second answer yet were left out of the bank.

The 21 batches left unfinished by that run were finished later the same day:
each got its blind second answer, five questions were reworded, and three whose
right answers ran in a fixed order were shuffled and answered again.

### Nine exams inside CEE

CEE, like Loksewa, lists the exams inside it under `posts` in `catalog.json`,
after the Medical Education Commission's syllabus for the bachelor level
entrance (2020, revised 2026). Every paper is 200 questions in three hours with
a quarter mark off for a wrong answer:

| Exam | Paper |
| --- | --- |
| MBBS and BDS (group one) | zoology 40, botany 40, chemistry 50, physics 50, mental agility 20 |
| B Pharmacy (group two) | zoology 40, botany 40, chemistry 40, physics 40, pharmacy 20, mental agility 20 |
| BSc MLT, BAMS, BSc MIT, BPT, B Optometry (group two) | the same, with the 20 on laboratory technology, Ayurveda, radiography and imaging, physiotherapy or ophthalmic science |
| BPH (group three) | the same, with 20 on basic health knowledge: determinants of health 5, communicable diseases 5, non-communicable diseases 3, water, sanitation and hygiene 2, biostatistics and epidemiology 5 |

BSc Nursing sits the group one paper and keeps its own page; it takes CEE's
questions only in the subjects it lists, so the pharmacy, laboratory and health
questions are not loaded into it.

The 2,430 questions on these seven subjects were written and answered a second time blind by the same model, so
that second answer is a weaker check than on the earlier runs: it found nothing
to change. One planned batch, microbiology for laboratory technology, was not
written.

Exams, subjects and mock tests are listed in `backend/seed/catalog.json`, which
the server reads at every start. A mock test is hidden from students until each
of its subjects has enough questions; the admin overview shows what is short.
The full-length IOE (100 questions), CEE (200 questions) and Nayab Subba first
paper (50 questions) are all open.

The mock formats follow the exam bodies' published rules as of November 2026:
IOE's 2083 pattern (100 one-mark questions, 5% negative), MEC's CEE (200
questions, 0.25 negative) and PSC's first paper (two marks each, 20% negative).
IOE changed its pattern in 2083 and some sites still show the old 140-mark
paper, so check the current notice before a real launch.

## Run it on a laptop

The server (Python 3.13):

```
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m uvicorn app.main:app --port 8030
```

The website (Node 22 or newer), in a second terminal:

```
cd frontend
npm install
npm run dev
```

Open http://127.0.0.1:5183. For the admin page, copy `backend/.env.example` to
`backend/.env` and set a password of twelve characters or more.

Tests and checks:

```
cd backend && .venv\Scripts\python -m pytest
cd frontend && npm run build
```

## Put it on the internet

`Dockerfile` builds one image that serves the website and the API from one
address, and `render.yaml` describes it for Render's free plan. It needs two
settings: `DATABASE_URL` (a Postgres address, since the free plan keeps no disk)
and `EXAMAPP_ADMIN_PASSWORD`.

The live site runs this way: a Render web service built from `render.yaml`,
with its data in a Neon Postgres database. Use Neon's pooled address (the host
name contains `-pooler`) for `DATABASE_URL`. `neon.ts` declares what the Neon
project provides (Postgres only); with the Neon CLI, `neon deploy` applies it
and writes the addresses to a local `.env.local`, which git ignores.

## Accounts and the admin

The admin page is at `/admin`. Three settings on the server govern it:

| Setting | Default | Meaning |
| --- | --- | --- |
| `EXAMAPP_ADMIN_PASSWORD` | empty | twelve characters or more switches the admin page on |
| `EXAMAPP_ADMIN_USER` | empty | the admin's username; when set, signing in needs it together with the password |
| `EXAMAPP_APPROVE_ACCOUNTS` | on | where approval starts: `off` lets people sign up without it |

**The switch.** The Accounts tab has a switch, "Accept new accounts automatically".
On, anyone who signs up gets their account at once; off, each sign-up waits for the
admin. The admin's choice is kept in the database (table `settings`), outlives a
restart, and from then on wins over `EXAMAPP_APPROVE_ACCOUNTS`. Requests already
waiting when the switch is turned on stay on the list for the admin to decide.

With approval on, signing up does not make an account. It files a request
(table `account_requests`) and the person stays a guest: they can practise, but
cannot log in or sit a mock test. The **Accounts** tab of the admin page lists
the requests, longest wait first, each with Approve and Turn down. Approving
makes the account. The device the request came from is then signed in the next
time it looks (the waiting page looks every twenty seconds), with the progress
made as a guest; on any other device the person logs in with the email and
password they chose. Someone turned down is told so when they try to log in and
may ask again; the admin can also approve a turned-down request after all.

Accounts that existed before approval was switched on are not touched. Nobody is
emailed when they are approved: they find out by opening the app. Approval needs an admin page, so without `EXAMAPP_ADMIN_PASSWORD`
accounts open at once.

The rules are in `backend/app/approval.py`.

## Email: confirming an address, resetting a password

Email is off until the host sets it up, as payments are off until a gateway is set.
While it is off no account is asked to confirm anything, and "Forgot password?" says
that reset is not available yet and to contact the admin.

| Setting | Default | Meaning |
| --- | --- | --- |
| `EXAMAPP_MAIL` | empty | `smtp` switches email on; empty keeps it off |
| `EXAMAPP_SMTP_HOST` | empty | the mail server's name |
| `EXAMAPP_SMTP_PORT` | 587 | its port; the connection is switched to TLS (STARTTLS) before anything is sent |
| `EXAMAPP_SMTP_USER` | empty | the username to sign in to it with, if it asks for one |
| `EXAMAPP_SMTP_PASSWORD` | empty | its password |
| `EXAMAPP_MAIL_FROM` | empty | the address the messages come from, for example `Exam <codes@example.com>` |

With email on:

- **A new account confirms its email.** Signing up sends a six-digit code. Until it is
  typed in on the Account page the person can practise, but cannot start a mock test.
  Accounts made before email was set up, or while it was off, are never asked.
- **With approval on** there is no account at sign-up to send a code to, so an approved
  account starts unconfirmed and the app asks for the code when the person next opens
  it ("Send again" sends the first one). The admin decides who gets an account; the
  code shows the email is really theirs.
- **Forgot password?** on the log-in form sends a code to the account's email; the code
  and a new password set the password and sign the account out on every device. Asking
  gets the same answer whether or not there is such an account.

A code works for 30 minutes and five wrong tries; a new one can be asked for a minute
after the last, five times an hour. Only a code's hash is kept (table `email_codes`).
An email that cannot be sent never breaks a request: it is logged, and the person is
told to try again.

`EXAMAPP_MAIL=log` on a laptop writes each email to the server's log instead of
sending it, to try the pages without a mail server. Never set it on a real server:
anyone who can read the log can read the codes. The server warns loudly when it is on.

Another way of sending (a mail service's own API) is a class with the one `send`
method of `Mailer`, switched on in `mailer_from_settings`: see `backend/app/mailer.py`.
The rules for the codes are in `backend/app/codes.py`.

A signed-in account can also change its password on the Account page (it asks for the
current one and signs out every other device) and log out of all devices at once.
Both work with email on or off.

## Top scorers

Each exam with a full mock test has a board on its page: **This week** and **All
time**, five names each. Only full mock tests count: papers of 50 questions or
more (`FULL_MOCK_QUESTIONS` in `board.py`). Mini mocks and quick tests are
practice, and an exam without a full mock has no board. A person appears once, by
their best paper, ranked by the share of the marks they got; between equal
shares the bigger paper wins, then the earlier one. Only accounts are listed (guests are not), and
only papers that scored above zero. Names are shown as typed at sign-up; emails
never are.

A week runs from Sunday to Saturday, Nepal time. **The week's best scorer in each
exam wins a free pass**: for the two weeks that follow, mock tests cost them
nothing and their wallet is left alone (`PRIZE_DAYS` in `board.py`). The winning
paper must reach 40% of the marks (`PRIZE_MIN_SHARE`); a week in which nobody
does has no winner. Nothing runs
on a timer. The pass is given the first time anyone opens the board after the
week has ended, once for each exam and week (table `free_passes`). The winner
sees it on the board, on the test's page and on their account page; the admin's
overview lists who is leading and who won, with their emails.

The rules are in `backend/app/board.py`.

## Paid tests

The rules are in `backend/app/billing.py` and three settings:

| Setting | Default | Meaning |
| --- | --- | --- |
| `EXAMAPP_FREE_TESTS` | 2 | mock tests each account sits free |
| `EXAMAPP_TEST_PRICE` | 10 | rupees for each test after that; `0` opens mock tests to everyone, guests included |
| `EXAMAPP_PAYMENTS` | empty | payment gateways switched on, comma separated |

Each account has a wallet: the free tests it has used and the paid tests it holds.
Starting a test uses one (nothing, while the person holds a free pass: see "Top
scorers"); carrying on with a test already open costs nothing, and
a test that cannot start costs nothing. Every change is written to a history
table (`wallet_entries`), and every purchase to `payments`.

**No gateway is connected yet.** Until one is, a student who has used the free
tests sees the price and "online payment opens soon", and the admin can add
tests to an account from the admin page (for someone who paid by hand). The admin can also
give an account **free access**: it then sits every mock test of every exam for
nothing, as many as it likes, until the admin takes the permission away again
(the "Free access to every test" card on the admin page; nothing leaves the
person's wallet while they hold it).

**Inviting a friend.** Every account has an invite link of its own
(`https://<site>/?invite=CODE`) in the "Invite a friend" box on its Account page.
A friend who opens the link, or types the code when signing up, is noted as
invited by that account; where the admin approves new accounts the invite waits
with the request until the approval. When the invited person hands in their
first mock test, both wallets get `EXAMAPP_REFERRAL_TESTS` tests (2 unless set;
`0` switches invites off and hides the box). Paying at the first finished test
and not at sign-up is the guard against accounts made only for the reward.
Nobody invites themselves, an account is invited once and only when it is made,
a pair is paid once, and one inviter earns at most 20 rewards (friends invited
after that still get theirs). A wrong code never stops a sign-up. The rules are
in `backend/app/referral.py` (tables `invite_codes`, `referrals` and
`request_invites`); the admin's overview counts the tests given this way.

**Free for everyone.** A switch on the admin page ("Mock tests free for everyone")
lifts the price for every account until it is turned off again; no wallet is
touched, and a guest still creates an account first. Where the admin has never
touched the switch, `EXAMAPP_FREE_FOR_ALL` decides; the Dockerfile sets it on.

**Institutes.** The admin adds a coaching centre on the admin page (its name, the
teacher's account, how many seats it bought and the last day of access). Its
students join with a code on their Account page and sit every mock test free
until that day; the teacher has a class page with each student's tests
finished, best and average score, and can remove a student or replace the code.

**Reports and weak topics.** Under any question whose answer is showing, a
student can report it (wrong answer, unclear, typo, other) with a short note;
the reports arrive on the admin page's Reports tab, where the question can be
edited, hidden or the report dismissed. After a mock test the result lists up
to three topics the student did worst on, each with a button that starts
practice on that topic.

**Adding a gateway** (eSewa, Khalti, ...) is one class in `billing.py` with two
methods, `start` (where to send the person to pay) and `verify` (ask the
gateway's own server whether the money arrived), registered in
`providers_from_settings`. The checkout and confirm routes, the wallet and the
app's pay button and return page (`/paid`) already work through that
interface. `DemoProvider` is a working example that takes no money:
`EXAMAPP_PAYMENTS=demo` on a laptop walks the whole purchase. Never set it on
the host.

Sign-up does not check that an email is real, so one person can ask for several
accounts and sit two free tests on each. The admin's approval is the check on
that for now: a second request from the same student can be turned down.
Email verification is not built yet.

## The Android app

The app is the built website packed with Capacitor; the project is in
`frontend/android`. It needs the server's address, because the app carries its
own pages:

1. Copy `frontend/.env.app.example` to `frontend/.env.app` and set `VITE_API_URL`.
2. `npm run build:app` builds the site for the app and copies it into the Android project.
3. `npm run apk` builds `android/app/build/outputs/apk/debug/app-debug.apk`.

Step 3 needs JDK 21 and the Android SDK (platform 36). After re-creating the
Android project, `python scripts/android-icons.py` redraws its icons.

## How it is put together

```
backend/app
  server.py        builds the app: database, starter content, routes, website
  models.py        the tables (SQLite on a laptop, Postgres on a host)
  accounts.py      password hashing, session tokens, limits on guessing
  approval.py      requests for an account, and the admin approving them
  mailer.py        how email is sent: SMTP, or the log on a laptop
  codes.py         the emailed codes that confirm an email and reset a password
  billing.py       who may start a mock test and what it costs
  referral.py      invites: a friend joins with a code, and both get free tests
  board.py         each exam's top scorers, and the free pass the week's best wins
  catalog.py       exams, subjects, tests and the checks every question must pass
  routes_auth.py   guests, sign-up, login
  routes_study.py  exams, practice sets, cards, saved questions, progress
  routes_tests.py  mock tests: drawing a paper, saving, marking, ranks
  routes_admin.py  the admin page's API
frontend/src
  lib/             the API client, session, formatting, option shuffling
  components/      the question block, the frame, loading and empty states
  pages/           one file per screen
  styles/          tokens.css (colours, type, spacing) and app.css
```

The right answers never leave the server while a test is running. Options are
shown in a shuffled order that stays the same when a test is reopened.

## Not built yet

- Changing the email of an account (someone who mistyped it signs up again with the right one).
- Offline practice (the installed app opens offline, but questions need a connection).
- Pictures in questions.
- A dark theme.
- Editing exams and mock tests from the admin page (they are edited in `catalog.json`).
- Database migrations: new tables are created at start, but a changed column needs a manual step.
