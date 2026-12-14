/** Small pieces of wording used on more than one screen. */

import type { ReportReason } from "./types";

export function plural(count: number, word: string, many = `${word}s`): string {
  return `${count} ${count === 1 ? word : many}`;
}

/** 754 seconds as "12:34"; an hour or more as "1:02:34". */
export function clock(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

/** A length of time in words: "24 minutes", "2 hours", "1 hour 30 minutes". */
export function duration(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  const parts = [h ? plural(h, "hour") : "", m ? plural(m, "minute") : ""].filter(Boolean);
  return parts.join(" ") || "0 minutes";
}

/** Marks without a trailing ".0": 3, 3.25, -0.5. */
export function marks(value: number | null | undefined): string {
  if (value === null || value === undefined) return "0";
  return String(Math.round(value * 100) / 100).replace("-", "−");
}

export function percent(part: number, whole: number): string {
  return whole > 0 ? `${Math.round((part / whole) * 100)}%` : "0%";
}

/** What a wrong answer costs, in the words of the exam's own rules. */
export function negativeRule(negative: number): string {
  if (negative <= 0) return "Nothing is taken off for a wrong answer.";
  return `A wrong answer takes off ${Math.round(negative * 100)}% of that question’s marks.`;
}

const DAY_MONTH = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });
const WEEKDAY = new Intl.DateTimeFormat("en-GB", { weekday: "short" });

const FULL_DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });

export const dayMonth = (seconds: number) => DAY_MONTH.format(new Date(seconds * 1000));
/** A day with its year, for a date that may be far off: "31 Mar 2027". */
export const fullDate = (seconds: number) => FULL_DATE.format(new Date(seconds * 1000));
export const weekday = (isoDate: string) => WEEKDAY.format(new Date(`${isoDate}T00:00:00Z`));

export const LETTERS = ["A", "B", "C", "D"];

/** What can be wrong with a question, in the order the choices are offered. */
export const REPORT_REASONS: { key: ReportReason; label: string }[] = [
  { key: "wrong_answer", label: "Wrong answer" },
  { key: "unclear", label: "Unclear question" },
  { key: "typo", label: "Typo or formatting" },
  { key: "other", label: "Other" },
];
