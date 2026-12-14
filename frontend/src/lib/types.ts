/** The shapes the server sends. Kept in step with backend/app/routes_*.py. */

export type User = { id: number; name: string; email: string | null; guest: boolean; track: string | null };
/** The person, and what the server says about email: see backend/app/codes.py. `mail`: email is set up,
 * so accounts confirm their email and a forgotten password can be reset. `confirmed`: false while
 * this account still has its email to confirm. A server from before email leaves both out. */
export type Me = { user: User; mail?: boolean; confirmed?: boolean };

export type Topic = { name: string; count: number };
export type Subject = { slug: string; name: string; mcq: number; qa: number; topics: Topic[] };
export type TestInfo = {
  slug: string;
  name: string;
  description: string;
  minutes: number;
  negative: number;
  questions: number;
  marks: number;
  sections: { label: string; questions: number; marks: number }[];
};
/** One of the exams inside an exam that share its question bank (Loksewa: Kharidar, Nayab Subba, ...). */
export type Post = { slug: string; name: string; tagline: string; subjects: string[]; tests: string[] };
export type Track = { slug: string; name: string; tagline: string; subjects: Subject[]; tests: TestInfo[]; posts: Post[] };

export type Question = {
  id: number;
  kind: "mcq" | "qa";
  lang: "en" | "ne";
  topic: string;
  difficulty: number;
  text: string;
  options: string[];
  saved: boolean;
  answer?: number | null;
  explanation?: string;
};
/** A practice question: the answer comes with it. */
export type OpenQuestion = Question & { answer: number; explanation: string };
export type Card = Question & { explanation: string; known: boolean | null };
export type SavedQuestion = OpenQuestion & { subject: string; track: string };

export type PaperQuestion = Question & { marks: number; section: string };
export type ReviewQuestion = PaperQuestion & { answer: number; explanation: string; chosen: number | null };
export type SectionResult = { label: string; score: number; max: number; correct: number; wrong: number; skipped: number };
/** A topic of the paper that went badly: `right` of its `total` questions. `exam` and `subject` are slugs, for the practice link. */
export type WeakTopic = { exam: string; subject: string; subject_name: string; topic: string; right: number; total: number };

export type RunningAttempt = {
  id: number;
  state: "running";
  test: TestInfo;
  started_at: number;
  deadline_at: number;
  seconds_left: number;
  questions: PaperQuestion[];
  answers: Record<string, number>;
  marked: number[];
};
export type FinishedAttempt = {
  id: number;
  state: "finished";
  test: TestInfo;
  submitted_at: number;
  seconds_used: number;
  score: number;
  max: number;
  correct: number;
  wrong: number;
  skipped: number;
  sections: SectionResult[];
  rank: number;
  sittings: number;
  weak_topics: WeakTopic[]; // the three weakest of this paper, weakest first; none after a perfect one
  held_back?: number; // questions left out of `review` because they are on a test the person is sitting now
  review: ReviewQuestion[];
};
export type Attempt = RunningAttempt | FinishedAttempt;

export type AttemptRow = {
  id: number;
  test: string;
  slug: string;
  track: string;
  state: "running" | "finished";
  started_at: number;
  seconds_left: number;
  score: number | null;
  max: number | null;
  correct: number | null;
  wrong: number | null;
  skipped: number | null;
};

export type SubjectProgress = { track: string; subject: string; name: string; total: number; seen: number; right: number };
export type Stats = {
  answered: number;
  correct: number;
  streak: number;
  studied_today: boolean;
  today: number;
  tests: number;
  mistakes: number;
  mistakes_by_track: Record<string, number>;
  saved: number;
  subjects: SubjectProgress[];
  days: { date: string; answered: number; correct: number }[];
};

export type Leaderboard = {
  test: string;
  max: number;
  people: number;
  top: { rank: number; name: string; score: number; you: boolean }[];
  you: { score: number; rank: number } | null;
};

/** One person's best sitting in an exam's full mock tests: see backend/app/board.py. */
export type BoardRow = { rank: number; name: string; test: string; score: number; max: number; you: boolean };
/** An exam's top scorers. The week's best scorer wins `prize_days` of free mock tests. */
export type Board = {
  week_started_at: number;
  week_ends_at: number;
  prize_days: number;
  prize_min_percent: number; // the week's best paper must reach this share of the marks to win
  tests: string[]; // the full mock tests that count; an exam with none has no board
  prize_tests: number; // how many full mocks the weekly prize is played over (all of the exam's)
  all_time: BoardRow[];
  this_week: BoardRow[];
  last_week: (BoardRow & { prize: boolean }) | null; // prize: their paper was good enough to win
};
/** A leader as the admin sees them, with the email. */
export type Winner = { name: string; email: string; test: string; score: number; max: number; prize?: boolean };

/** An account the admin has given every mock test for nothing. */
export type FreeAccessHolder = { name: string; email: string; since: number; note: string };

/** A request for an account, where the admin approves new accounts: see backend/app/approval.py. */
export type AccountRequest = {
  id: number;
  name: string;
  email: string;
  status: "pending" | "approved" | "rejected";
  asked_at: number;
  decided_at: number | null;
};
export type RequestState = { approval: boolean; request: AccountRequest | null };

/** What a mock test costs this person: see backend/app/billing.py. */
export type Billing = {
  open: boolean; // mock tests are free for everyone, no account needed
  account: boolean;
  waiting: boolean; // a guest whose request for an account the admin has not decided yet
  free_tests: number;
  free_left: number;
  credits: number; // paid tests not used yet
  pass_until: number | null; // a free pass (the week's best scorer wins one): tests cost nothing until then
  unlimited: boolean; // every mock test is free for this account: the admin's free access, or their class
  institute: string | null; // the class that makes them free, when it is a class
  free_for_all: boolean; // the admin has made mock tests free for every account for now
  price: number;
  currency: string;
  can_start: boolean;
  providers: { name: string; label: string }[];
  mail?: boolean; // email is set up on the server
  confirmed?: boolean; // false: this account must confirm its email before it can start a mock test
};
export type Order = { reference: string; provider: string; amount: number; tests: number; pay: { url: string; fields?: Record<string, string> } };

/** Invites: see backend/app/referral.py. `on` is false while invites are switched off, and
 *  `tests` is what each of two friends gets when the invited one hands in a first mock test.
 *  A guest is told those two and has no `code`. `joined`: accounts made with this person's
 *  code. `rewards`: how many of them have paid (at most `max_rewards`), `earned` tests in all.
 *  `invited_by`: the friend who invited this account, by first name. */
export type Invites = {
  on: boolean;
  tests: number;
  max_rewards: number;
  code: string | null;
  joined: number;
  rewards: number;
  earned: number;
  invited_by: { name: string; rewarded: boolean; tests: number } | null;
};

/** An institute's class: see backend/app/institutes.py. `last_day` is a date, "2027-03-31". */
export type ClassInfo = { id: number; name: string; seats: number; used: number; ends_at: number; last_day: string; ended: boolean; code: string };
/** An institute as the admin sees it, with the teacher's account. */
export type AdminInstitute = ClassInfo & { teacher: { name: string; email: string }; created_at: number };
/** The class this person holds a seat in, and the classes they teach. */
export type MyClasses = {
  member: { name: string; teacher: string; ends_at: number; ended: boolean; joined_at: number } | null;
  teaching: { id: number; name: string; seats: number; used: number; ends_at: number; ended: boolean }[];
};
/** A student as the teacher sees them: `best` and `average` are percentages of the marks, over
 *  finished tests. `hint` is the start of their email, there only when another student has the same name. */
export type ClassStudent = {
  id: number;
  name: string;
  hint: string | null;
  tests: number;
  best: number | null;
  average: number | null;
  last_active: number;
  joined_at: number;
};
export type ClassView = { institute: ClassInfo; students: ClassStudent[] };
export type StudentTests = {
  institute: { id: number; name: string };
  student: { id: number; name: string };
  tests: { test: string; exam: string; score: number; max: number; percent: number; at: number }[];
};

export type AdminQuestion = {
  id: number;
  subject: string;
  topic: string;
  kind: "mcq" | "qa";
  lang: "en" | "ne";
  difficulty: number;
  text: string;
  options: string[];
  answer: number | null;
  explanation: string;
  active: boolean;
};

/** What a person may say is wrong with a question: see backend/app/reports.py. */
export type ReportReason = "wrong_answer" | "unclear" | "typo" | "other";
/** A question people have reported, as the admin sees it: `count` people, and what the latest of them said. */
export type ReportedQuestion = AdminQuestion & {
  track: string;
  exam: string;
  subject_name: string;
  count: number;
  reports: { reason: ReportReason; note: string; at: number }[];
};

export type AdminOverview = {
  people: { total: number; accounts: number; active_today: number; new_this_week: number };
  answers: number;
  tests_taken: number;
  approval: { on: boolean; waiting: number };
  free_for_all: boolean; // mock tests are free for every account just now
  reports: { waiting: number }; // questions with a report the admin has not dealt with
  referral: { on: boolean; tests: number; joined: number; rewarded: number }; // tests given as rewards for invites
  billing: { free_used: number; paid_used: number; unused: number; granted: number; payments: number; rupees: number; free_access: number };
  tracks: {
    slug: string;
    name: string;
    subjects: { slug: string; name: string; mcq: number; qa: number; hidden: number }[];
    tests: { slug: string; name: string; ready: boolean; short: { subject: string; have: number; need: number }[] }[];
    scorers: { week_started_at: number; tests: string[]; this_week: Winner | null; last_week: Winner | null; pass_until: number; prize_min_percent: number };
  }[];
};
