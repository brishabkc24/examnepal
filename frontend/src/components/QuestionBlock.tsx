/**
 * One question as it is printed on the paper: its number, the text, and four
 * options each with a lettered box. A chosen box is filled in ink, as on an
 * answer sheet. Once the right answer may be shown, its box turns green and a
 * wrong choice turns red, each with a word beside it so colour is never the
 * only sign. The right box then shows a tick and a wrong one a cross; the
 * letter stays in the box, hidden, so it is still read out. With the answer
 * showing, a small "Report" sits under the question for anyone who finds a
 * mistake in it; a running test shows no answer, so it has none.
 */

import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";

import { api, messageOf } from "../lib/api";
import { LETTERS, REPORT_REASONS } from "../lib/format";
import type { Question, ReportReason } from "../lib/types";
import { CheckIcon, CrossIcon, FlagIcon, SaveIcon } from "./Icons";
import { Rich } from "./Rich";

type Props = {
  question: Question;
  /** The order the options are shown in, as positions in question.options. */
  order: number[];
  chosen: number | null | undefined;
  /** The right option, once it may be shown. */
  answer?: number | null;
  onChoose?: (option: number) => void;
  number?: number;
  label?: ReactNode;
  tools?: ReactNode;
  children?: ReactNode;
};

export function QuestionBlock({ question, order, chosen, answer, onChoose, number, label, tools, children }: Props) {
  const shown = answer !== undefined && answer !== null;
  return (
    <article className="question" lang={question.lang === "ne" ? "ne" : undefined}>
      <div className="question__head">
        <div className="question__label">
          {number !== undefined && (
            <h2 className="question__number" aria-label={`Question ${number}`}>
              {number}
            </h2>
          )}
          {label && (
            <small className="muted" lang="en">
              {label}
            </small>
          )}
        </div>
        {tools}
      </div>
      <p className="question__text">
        <Rich text={question.text} />
      </p>
      <ol className={shown ? "options is-shown" : "options"}>
        {order.map((option, place) => {
          const isChosen = chosen === option;
          const isRight = shown && option === answer;
          const isWrong = shown && isChosen && !isRight;
          const name = `option${isChosen ? " is-chosen" : ""}${isRight ? " is-right" : ""}${isWrong ? " is-wrong" : ""}`;
          const inside = (
            <>
              <span className="option__box" lang="en">
                <span className="option__letter">{LETTERS[place]}</span>
                {isRight && (
                  <svg className="option__mark" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path pathLength={1} d="m5.5 12.5 4.2 4.2L18.5 7.5" />
                  </svg>
                )}
                {isWrong && (
                  <svg className="option__mark" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <path pathLength={1} d="m7.5 7.5 9 9" />
                    <path pathLength={1} d="m16.5 7.5-9 9" />
                  </svg>
                )}
              </span>
              <span className="option__text">
                <Rich text={question.options[option]} />
              </span>
              {isRight && (
                <span className="option__verdict" lang="en">
                  <CheckIcon />
                  {isChosen ? "Right" : "Right answer"}
                </span>
              )}
              {isWrong && (
                <span className="option__verdict" lang="en">
                  <CrossIcon />
                  Your answer
                </span>
              )}
            </>
          );
          return (
            <li key={option}>
              {onChoose && !shown ? (
                <button type="button" className={name} aria-pressed={isChosen} onClick={() => onChoose(option)}>
                  {inside}
                </button>
              ) : (
                <div className={name}>{inside}</div>
              )}
            </li>
          );
        })}
      </ol>
      {children}
      {shown && <ReportButton questionId={question.id} />}
    </article>
  );
}

/** Why the right answer is right, shown under a question once it has been answered. */
export function Explanation({ text, lang }: { text: string; lang: string }) {
  if (!text) return null;
  return (
    <div className="well">
      <h3 lang="en">Explanation</h3>
      <p lang={lang === "ne" ? "ne" : undefined}>
        <Rich text={text} />
      </p>
    </div>
  );
}

/** Keeps a question for later, or lets it go. The bookmark fills at once and is put back if the server says no. */
export function SaveButton({ questionId, saved, onChange }: { questionId: number; saved: boolean; onChange?: (saved: boolean) => void }) {
  const [on, setOn] = useState(saved);
  const toggle = () => {
    const next = !on;
    setOn(next);
    onChange?.(next);
    api(next ? "PUT" : "DELETE", `/api/bookmarks/${questionId}`).catch(() => {
      setOn(!next);
      onChange?.(!next);
    });
  };
  return (
    <button type="button" className="iconbtn" aria-pressed={on} aria-label={on ? "Remove from saved" : "Save this question"} onClick={toggle}>
      <SaveIcon filled={on} />
    </button>
  );
}

/**
 * Tells the admin a question has a mistake in it: a reason, a short note if
 * wanted, and Send. Once sent it only says thanks, so the same report cannot
 * go twice in a row. Shown only where the answer is showing.
 */
export function ReportButton({ questionId }: { questionId: number }) {
  const id = useId();
  const [stage, setStage] = useState<"closed" | "open" | "sent">("closed");
  const [reason, setReason] = useState<ReportReason>();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const opener = useRef<HTMLButtonElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const thanks = useRef<HTMLParagraphElement>(null);

  // The keyboard goes where the eye goes: into the choices when they open, to the thanks once sent.
  useEffect(() => {
    if (stage === "open") form.current?.querySelector("input")?.focus();
    else if (stage === "sent") thanks.current?.focus();
  }, [stage]);

  const close = () => {
    setStage("closed");
    setError(undefined);
    opener.current?.focus();
  };

  const send = async (event: FormEvent) => {
    event.preventDefault();
    if (!reason || busy) return;
    setBusy(true);
    setError(undefined);
    try {
      await api("POST", `/api/questions/${questionId}/report`, { reason, note });
      setStage("sent");
    } catch (problem) {
      setError(messageOf(problem));
    } finally {
      setBusy(false);
    }
  };

  if (stage === "sent") {
    return (
      <div className="report" lang="en">
        <p className="report__thanks" role="status" tabIndex={-1} ref={thanks}>
          Thanks. We will check this question.
        </p>
      </div>
    );
  }
  return (
    <div className="report" lang="en">
      <button
        type="button"
        className="report__open"
        ref={opener}
        aria-expanded={stage === "open"}
        aria-controls={stage === "open" ? `${id}-form` : undefined}
        aria-label="Report this question"
        onClick={() => (stage === "open" ? close() : setStage("open"))}
      >
        <FlagIcon />
        Report
      </button>
      {stage === "open" && (
        <form
          className="report__form"
          id={`${id}-form`}
          ref={form}
          onSubmit={(event) => void send(event)}
          onKeyDown={(event) => event.key === "Escape" && !busy && close()}
          noValidate
        >
          <fieldset className="field">
            <legend>What is wrong with this question?</legend>
            <div className="report__reasons">
              {REPORT_REASONS.map((item) => (
                <label key={item.key} htmlFor={`${id}-${item.key}`}>
                  <input
                    id={`${id}-${item.key}`}
                    type="radio"
                    name={`${id}-reason`}
                    checked={reason === item.key}
                    onChange={() => setReason(item.key)}
                  />
                  {item.label}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="field">
            <label htmlFor={`${id}-note`}>A short note, if you like</label>
            <input
              className="input"
              id={`${id}-note`}
              type="text"
              autoComplete="off"
              maxLength={300}
              aria-describedby={`${id}-help`}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
            <p className={error ? "help help--error" : "help"} id={`${id}-help`} role={error ? "alert" : undefined}>
              {error ?? ""}
            </p>
          </div>
          <div className="report__actions">
            <button type="submit" className="btn btn--small" disabled={!reason || busy} aria-busy={busy}>
              Send
            </button>
            <button type="button" className="btn btn--quiet btn--small" disabled={busy} onClick={close}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
