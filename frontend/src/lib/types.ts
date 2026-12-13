/** The shapes the server sends. Kept in step with backend/app/routes_*.py. */

export type User = { id: number; name: string; email: string | null; guest: boolean; track: string | null };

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
  unlimited: boolean; // the admin has given this account every mock test for nothing
  price: number;
  currency: string;
  can_start: boolean;
  providers: { name: string; label: string }[];
};
export type Order = { reference: string; provider: string; amount: number; tests: number; pay: { url: string; fields?: Record<string, string> } };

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
export type AdminOverview = {
  people: { total: number; accounts: number; active_today: number; new_this_week: number };
  answers: number;
  tests_taken: number;
  approval: { on: boolean; waiting: number };
  billing: { free_used: number; paid_used: number; unused: number; granted: number; payments: number; rupees: number; free_access: number };
  tracks: {
    slug: string;
    name: string;
    subjects: { slug: string; name: string; mcq: number; qa: number; hidden: number }[];
    tests: { slug: string; name: string; ready: boolean; short: { subject: string; have: number; need: number }[] }[];
    scorers: { week_started_at: number; tests: string[]; this_week: Winner | null; last_week: Winner | null; pass_until: number; prize_min_percent: number };
  }[];
};
