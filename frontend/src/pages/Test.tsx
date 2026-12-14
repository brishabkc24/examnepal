/**
 * Mock tests: the page that explains a test, the sitting itself, and the result.
 *
 * During a sitting the answer sheet is saved to the server a moment after every
 * change and again when the app is put away, so a closed tab or a dead battery
 * loses nothing. The clock is the server's: when it runs out the paper is
 * marked as it stands.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { Link, Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { CheckIcon, ClockIcon, CrossIcon, FlagIcon, SaveIcon, SheetIcon } from "../components/Icons";
import { CountText, CountUp, ExamGlyph, GoIcon, confetti, examOfTest } from "../components/Motion";
import { Explanation, QuestionBlock, SaveButton } from "../components/QuestionBlock";
import { ResultHero } from "../components/ResultHero";
import { Bar, Empty, ErrorNote, Load, Skeleton } from "../components/States";
import { WeakTopics } from "../components/WeakTopics";
import { ApiError, api, buyTests, get, messageOf, saveSheetOnLeave } from "../lib/api";
import { clock, dayMonth, marks, negativeRule, plural } from "../lib/format";
import { useCatalog, useLoad, useTitle } from "../lib/hooks";
import { optionOrder } from "../lib/shuffle";
import type { Attempt, AttemptRow, Billing, FinishedAttempt, Leaderboard, RunningAttempt, TestInfo } from "../lib/types";

const IN_ORDER = [0, 1, 2, 3];

// ---------------------------------------------------------------- before the test

export function TestIntro() {
  const { slug = "" } = useParams();
  const catalog = useCatalog();
  return (
    <Load from={catalog} shape="tiles" rows={3}>
      {({ tracks }) => {
        const track = tracks.find((item) => item.tests.some((test) => test.slug === slug));
        const test = track?.tests.find((item) => item.slug === slug);
        return test && track ? (
          <Intro test={test} trackSlug={track.slug} trackName={track.name} />
        ) : (
          <Empty title="There is no such test." action={<Link className="btn" to="/exams">See the exams</Link>} />
        );
      }}
    </Load>
  );
}

function Intro({ test, trackSlug, trackName }: { test: TestInfo; trackSlug: string; trackName: string }) {
  const navigate = useNavigate();
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string>();
  const board = useLoad(() => get<Leaderboard>(`/api/tests/${test.slug}/leaderboard`), [test.slug]);
  const attempts = useLoad(() => get<{ attempts: AttemptRow[] }>("/api/attempts"), []);
  const running = attempts.data?.attempts.find((row) => row.state === "running" && row.slug === test.slug);
  const billing = useLoad(() => get<Billing>("/api/billing"), []);
  const terms = billing.data;
  // A test already under way is carried on with whatever the wallet holds. Otherwise a guest
  // is asked to sign up, an account whose email is not confirmed yet is asked to confirm it,
  // and someone with no tests left is shown the price.
  const gate =
    running || !terms || terms.open ? null : !terms.account ? "account" : terms.confirmed === false ? "confirm" : !terms.can_start ? "pay" : null;
  const here = `/test/${test.slug}`;
  useTitle(test.name);

  const start = async () => {
    setStarting(true);
    setError(undefined);
    try {
      const attempt = await api<RunningAttempt>("POST", `/api/tests/${test.slug}/start`);
      navigate(`/attempt/${attempt.id}`);
    } catch (problem) {
      // 403: an account is needed, or its email confirmed. 402: the wallet is empty. The panel below says so, once reloaded.
      if (problem instanceof ApiError && (problem.status === 402 || problem.status === 403)) billing.reload();
      else setError(messageOf(problem));
      setStarting(false);
    }
  };

  const buy = async (provider: string) => {
    setStarting(true);
    setError(undefined);
    try {
      await buyTests(1, provider, here);
    } catch (problem) {
      setError(messageOf(problem));
      setStarting(false);
    }
  };

  return (
    <div className="page-enter" data-exam={trackSlug}>
      <header className="banner">
        <div className="head">
          <h1>{test.name}</h1>
          <p className="lead">{test.description}</p>
        </div>
        <ExamGlyph exam={trackSlug} big />
      </header>
      <dl className="stats">
        <div>
          <dt>Questions</dt>
          <dd>
            <CountUp value={test.questions} />
          </dd>
        </div>
        <div>
          <dt>Marks</dt>
          <dd>
            <CountText text={marks(test.marks)} />
          </dd>
        </div>
        <div>
          <dt>Minutes</dt>
          <dd>
            <CountUp value={test.minutes} />
          </dd>
        </div>
      </dl>
      <div className="paper__brief opens">
        <h2 className="visually-hidden">The rules</h2>
        <ul className="rules">
          <li>
            <span className="rules__icon rules__icon--minus" aria-hidden="true">
              <CrossIcon />
            </span>
            {negativeRule(test.negative)}
          </li>
          <li>
            <span className="rules__icon" aria-hidden="true">
              <CheckIcon />
            </span>
            A question left blank costs nothing.
          </li>
          <li>
            <span className="rules__icon" aria-hidden="true">
              <SaveIcon />
            </span>
            Your answers are saved as you go.
          </li>
          <li>
            <span className="rules__icon" aria-hidden="true">
              <ClockIcon />
            </span>
            When the time is up the paper is marked as it stands.
          </li>
        </ul>
        {gate === "account" && terms && (
          <div className="pass" role="note">
            <p className="pass__title">{terms.waiting ? "Your account is waiting for approval" : "Create a free account to sit this test"}</p>
            <p className="pass__text">
              {terms.waiting
                ? "You can sit this test as soon as the admin approves your account. Practice is open meanwhile."
                : `Your first ${plural(terms.free_tests, "mock test")} ${terms.free_tests === 1 ? "is" : "are"} free. Practice stays free, with or without an account.`}
            </p>
          </div>
        )}
        {gate === "confirm" && (
          <div className="pass" role="note">
            <p className="pass__title">Confirm your email to sit this test</p>
            <p className="pass__text">
              We sent a six-digit code to your email. Type it on the Account page, or ask for a new one there. Practice is
              open meanwhile.
            </p>
          </div>
        )}
        {gate === "pay" && terms && (
          <div className="pass" role="note">
            <p className="pass__title">
              {terms.free_tests > 0 ? `You have used your ${plural(terms.free_tests, "free test")}` : "This test is paid"}
            </p>
            <p className="pass__text">
              Each mock test now costs Rs {terms.price}. Practice is still free.
              {terms.providers.length === 0 && " Online payment opens soon."}
            </p>
          </div>
        )}
        {!gate && terms && !terms.open && !running && (
          <p className="pass pass--quiet" role="note">
            {terms.free_for_all
              ? "Mock tests are free for everyone for now: this test costs you nothing."
              : terms.institute
              ? `Your class, ${terms.institute}, gives you every mock test free: this test costs you nothing.`
              : terms.unlimited
              ? "You have free access to every mock test: this test costs you nothing."
              : terms.pass_until
              ? `You hold a free pass until ${dayMonth(terms.pass_until - 1)}: this test costs you nothing.`
              : terms.free_left > 0
              ? `Free test ${terms.free_tests - terms.free_left + 1} of ${terms.free_tests}. Starting uses it.`
              : `You have ${plural(terms.credits, "paid test")}. Starting uses one.`}
          </p>
        )}
        <div className="paper__actions">
          {gate === "account" ? (
            <>
              <Link className="btn paper__start" to={`/account?next=${encodeURIComponent(here)}`}>
                {terms?.waiting ? "See my request" : "Create a free account"}
                <GoIcon />
              </Link>
              <Link className="linkbtn" to={`/account?have=account&next=${encodeURIComponent(here)}`}>
                I have an account
              </Link>
            </>
          ) : gate === "confirm" ? (
            <Link className="btn paper__start" to={`/account?next=${encodeURIComponent(here)}`}>
              Confirm my email
              <GoIcon />
            </Link>
          ) : gate === "pay" && terms ? (
            terms.providers.length ? (
              terms.providers.map((provider) => (
                <button key={provider.name} type="button" className="btn paper__start" onClick={() => void buy(provider.name)} disabled={starting} aria-busy={starting}>
                  Pay Rs {terms.price} with {provider.label}
                  <GoIcon />
                </button>
              ))
            ) : (
              <button type="button" className="btn paper__start" disabled>
                Pay Rs {terms.price}, opening soon
              </button>
            )
          ) : (
            <button type="button" className="btn paper__start" onClick={() => void start()} disabled={starting || (!running && !terms)} aria-busy={starting}>
              {running ? `Carry on, ${clock(running.seconds_left)} left` : "Start the test"}
              <GoIcon />
            </button>
          )}
          <Link className="linkbtn" to={`/exam/${trackSlug}`}>
            Back to {trackName}
          </Link>
        </div>
        {error && <p className="help help--error" role="alert">{error}</p>}
      </div>

      <section className="opens">
        <h2>What is on the paper</h2>
        <ol className="paper__parts">
          {test.sections.map((section, place) => (
            <li key={section.label} style={{ "--i": Math.min(place, 8) } as CSSProperties}>
              <span className="paper__number" aria-hidden="true">
                {place + 1}
              </span>
              <span className="paper__name">{section.label}</span>
              <span className="paper__meta">
                <span>{plural(section.questions, "question")}</span>
                <span>
                  {marks(section.marks)} {section.marks === 1 ? "mark" : "marks"}
                </span>
              </span>
            </li>
          ))}
        </ol>
      </section>

      <section className="opens">
        <h2>Best scores</h2>
        <Load from={board} rows={3}>
          {(data) =>
            data.top.length ? (
              <>
                <ol className="board" aria-label="Best scores">
                  {data.top.map((row, place) => (
                    <li
                      key={row.rank}
                      className={row.you ? "board__row is-you" : "board__row"}
                      style={{ "--i": Math.min(place, 8) } as CSSProperties}
                    >
                      <span className={`board__rank${row.rank <= 3 ? ` board__rank--${row.rank}` : ""}`}>
                        <span className="visually-hidden">Rank </span>
                        {row.rank}
                      </span>
                      <span className="board__name">
                        {row.name}
                        {row.you && <span className="board__you"> (you)</span>}
                      </span>
                      <span className="board__score">{marks(row.score)}</span>
                    </li>
                  ))}
                </ol>
                {data.you && !data.top.some((row) => row.you) && (
                  <p className="ui muted board__note">
                    Your best is {marks(data.you.score)}, rank {data.you.rank} of {data.people}.
                  </p>
                )}
              </>
            ) : (
              <Empty title="Nobody has sat this test yet.">Finish it and your score opens the board.</Empty>
            )
          }
        </Load>
      </section>
    </div>
  );
}

// ---------------------------------------------------------------- the sitting

export function AttemptPage() {
  const { id = "" } = useParams();
  const loaded = useLoad(() => get<Attempt>(`/api/attempts/${id}`), [id]);
  const navigate = useNavigate();
  const done = useCallback(() => navigate(`/result/${id}`, { replace: true }), [id, navigate]);

  if (loaded.data?.state === "finished") return <Navigate to={`/result/${id}`} replace />;
  if (loaded.data?.state === "running") return <Sitting key={loaded.data.id} attempt={loaded.data} onDone={done} />;
  return (
    <main className="container container--read sitting__body">
      {loaded.error ? <ErrorNote message={loaded.error} onRetry={loaded.reload} /> : <Skeleton shape="question" />}
    </main>
  );
}

function Sitting({ attempt, onDone }: { attempt: RunningAttempt; onDone: () => void }) {
  const questions = attempt.questions;
  const [answers, setAnswers] = useState<Record<string, number>>(attempt.answers);
  const [marked, setMarked] = useState<number[]>(attempt.marked);
  const [index, setIndex] = useState(0);
  const [left, setLeft] = useState(attempt.seconds_left);
  const [handing, setHanding] = useState(false);
  const [error, setError] = useState<string>();
  useTitle(attempt.test.name);

  // The phone's clock may be wrong, so the end is counted from the seconds the server said were left.
  const endsAt = useRef(Date.now() + attempt.seconds_left * 1000);
  const sheet = useRef({ answers, marked });
  sheet.current = { answers, marked };
  const unsaved = useRef(false);
  const handed = useRef(false);
  const sheetDialog = useRef<HTMLDialogElement>(null);
  const handInDialog = useRef<HTMLDialogElement>(null);

  const orders = useMemo(
    () => new Map(questions.map((q) => [q.id, optionOrder(attempt.id * 7919 + q.id)])),
    [attempt.id, questions],
  );

  const handIn = useCallback(async () => {
    handed.current = true;
    setHanding(true);
    setError(undefined);
    handInDialog.current?.close();
    try {
      await api("POST", `/api/attempts/${attempt.id}/submit`, sheet.current);
      onDone();
    } catch (problem) {
      setError(`${messageOf(problem)} Your saved answers are safe.`);
      setHanding(false);
    }
  }, [attempt.id, onDone]);

  useEffect(() => {
    const tick = () => setLeft(Math.max(0, Math.ceil((endsAt.current - Date.now()) / 1000)));
    const timer = window.setInterval(tick, 500);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (left === 0 && !handed.current) void handIn();
  }, [left, handIn]);

  // Save a moment after each change.
  useEffect(() => {
    if (!unsaved.current) return;
    const timer = window.setTimeout(() => {
      unsaved.current = false;
      api("PUT", `/api/attempts/${attempt.id}/answers`, sheet.current).catch((problem) => {
        if (problem instanceof ApiError && problem.status === 409) onDone(); // the server has closed the paper
        else unsaved.current = true;
      });
    }, 900);
    return () => window.clearTimeout(timer);
  }, [answers, marked, attempt.id, onDone]);

  // Save at once when the app is put away.
  useEffect(() => {
    const onHide = () => {
      if (document.visibilityState === "hidden" && unsaved.current && !handed.current) {
        saveSheetOnLeave(attempt.id, sheet.current);
      }
    };
    document.addEventListener("visibilitychange", onHide);
    return () => document.removeEventListener("visibilitychange", onHide);
  }, [attempt.id]);

  const question = questions[index];
  const chosen = answers[String(question.id)];
  const isMarked = marked.includes(question.id);
  const answered = questions.filter((q) => answers[String(q.id)] !== undefined).length;

  const choose = (option: number) => {
    unsaved.current = true;
    setAnswers((before) => {
      const after = { ...before };
      if (after[String(question.id)] === option) delete after[String(question.id)];
      else after[String(question.id)] = option;
      return after;
    });
  };
  const clear = () => {
    unsaved.current = true;
    setAnswers((before) => {
      const after = { ...before };
      delete after[String(question.id)];
      return after;
    });
  };
  const toggleMark = () => {
    unsaved.current = true;
    setMarked((before) => (before.includes(question.id) ? before.filter((qid) => qid !== question.id) : [...before, question.id]));
  };
  const go = (to: number) => {
    setIndex(Math.min(questions.length - 1, Math.max(0, to)));
    sheetDialog.current?.close();
    window.scrollTo(0, 0);
  };

  const parts = useMemo(() => {
    const grouped = new Map<string, number[]>();
    questions.forEach((q, place) => grouped.set(q.section, [...(grouped.get(q.section) ?? []), place]));
    return [...grouped.entries()];
  }, [questions]);

  return (
    <div className="sitting" data-exam={examOfTest(attempt.test.slug)}>
      <header className="focusbar">
        <div className="container container--read focusbar__row">
          <Link className="iconbtn" to={`/test/${attempt.test.slug}`} aria-label="Leave the test. The clock keeps running.">
            <CrossIcon />
          </Link>
          <h1 className="focusbar__title">{attempt.test.name}</h1>
          <div className="focusbar__side">
            <span className={left <= 60 ? "timer timer--late" : "timer"} role="timer" aria-label={`${clock(left)} left`}>
              <ClockIcon />
              {clock(left)}
            </span>
            <button type="button" className="iconbtn" aria-label="Open the answer sheet" onClick={() => sheetDialog.current?.showModal()}>
              <SheetIcon />
            </button>
          </div>
        </div>
        <Bar part={answered} whole={questions.length} />
      </header>
      <p className="visually-hidden" role="status">
        {left <= 60 && left > 0 ? "One minute left." : ""}
      </p>

      <main className="container container--read sitting__body">
        {error && <ErrorNote message={error} onRetry={() => void handIn()} />}
        <QuestionBlock
          key={question.id}
          question={question}
          order={orders.get(question.id) ?? IN_ORDER}
          chosen={chosen}
          onChoose={handing ? undefined : choose}
          number={index + 1}
          label={`${question.section}, ${plural(question.marks, "mark")}`}
          tools={
            <button
              type="button"
              className="iconbtn"
              aria-pressed={isMarked}
              aria-label={isMarked ? "Remove the review mark" : "Mark to review later"}
              onClick={toggleMark}
            >
              <FlagIcon filled={isMarked} />
            </button>
          }
        >
          <div className="question__tools">
            <button type="button" className="linkbtn" onClick={clear} disabled={chosen === undefined || handing}>
              Clear my answer
            </button>
          </div>
        </QuestionBlock>
      </main>

      <footer className="actionbar">
        <div className="container container--read actionbar__row">
          <button type="button" className="btn btn--quiet" onClick={() => go(index - 1)} disabled={index === 0}>
            Previous
          </button>
          <small>
            {index + 1} of {questions.length}
          </small>
          {index < questions.length - 1 ? (
            <button type="button" className="btn" onClick={() => go(index + 1)}>
              Next
            </button>
          ) : (
            <button type="button" className="btn" onClick={() => handInDialog.current?.showModal()} disabled={handing} aria-busy={handing}>
              Hand in
            </button>
          )}
        </div>
      </footer>

      <dialog className="dialog dialog--sheet" ref={sheetDialog} aria-labelledby="sheet-title">
        <span className="dialog__grip" aria-hidden="true" />
        <div className="dialog__head">
          <h2 id="sheet-title">Answer sheet</h2>
          <button type="button" className="iconbtn" aria-label="Close the answer sheet" onClick={() => sheetDialog.current?.close()}>
            <CrossIcon />
          </button>
        </div>
        <p className="ui muted sheet__summary">
          {answered} of {questions.length} answered, {clock(left)} left
        </p>
        <Bar part={answered} whole={questions.length} />
        {parts.map(([label, places]) => (
          <section className="sheet__part" key={label}>
            <h3>{label}</h3>
            <ol className="sheet__grid">
              {places.map((place) => {
                const q = questions[place];
                const filled = answers[String(q.id)] !== undefined;
                const flagged = marked.includes(q.id);
                return (
                  <li key={q.id} style={{ "--i": Math.min(place, 24) } as CSSProperties}>
                    <button
                      type="button"
                      className={`sheet__cell${filled ? " is-answered" : ""}${flagged ? " is-marked" : ""}`}
                      aria-current={place === index ? "true" : undefined}
                      aria-label={`Question ${place + 1}, ${filled ? "answered" : "blank"}${flagged ? ", marked to review" : ""}`}
                      onClick={() => go(place)}
                    >
                      {place + 1}
                    </button>
                  </li>
                );
              })}
            </ol>
          </section>
        ))}
        <ul className="sheet__key" aria-label="What the squares mean">
          <li>
            <span className="sheet__cell is-answered" /> Answered
          </li>
          <li>
            <span className="sheet__cell" /> Blank
          </li>
          <li>
            <span className="sheet__cell is-marked" /> Marked to review
          </li>
        </ul>
        <div className="dialog__actions">
          <button
            type="button"
            className="btn"
            onClick={() => {
              sheetDialog.current?.close();
              handInDialog.current?.showModal();
            }}
          >
            Hand in the paper
          </button>
        </div>
      </dialog>

      <dialog className="dialog dialog--confirm" ref={handInDialog} aria-labelledby="handin-title">
        <span className="dialog__grip" aria-hidden="true" />
        <span className="dialog__badge" aria-hidden="true">
          <SheetIcon />
        </span>
        <h2 id="handin-title">Hand in the paper?</h2>
        <p>
          You have answered {answered} of {questions.length} with {clock(left)} left. Answers cannot be changed after
          this.
        </p>
        <div className="dialog__actions">
          <button type="button" className="btn" onClick={() => void handIn()}>
            Hand it in
          </button>
          <button type="button" className="btn btn--quiet" onClick={() => handInDialog.current?.close()}>
            Keep working
          </button>
        </div>
      </dialog>
    </div>
  );
}

// ---------------------------------------------------------------- the result

const SHOWS = [
  { key: "all", label: "All" },
  { key: "wrong", label: "Wrong" },
  { key: "blank", label: "Left blank" },
];

export function ResultPage() {
  const { id = "" } = useParams();
  const loaded = useLoad(() => get<Attempt>(`/api/attempts/${id}`), [id]);
  if (loaded.data?.state === "running") return <Navigate to={`/attempt/${id}`} replace />;
  return (
    <Load from={loaded} shape="result" rows={3}>
      {(attempt) => (attempt.state === "finished" ? <Result result={attempt} /> : null)}
    </Load>
  );
}

function Result({ result }: { result: FinishedAttempt }) {
  const [search] = useSearchParams();
  const show = search.get("show") ?? "all";
  useTitle(`${result.test.name} result`);
  const share = result.max > 0 ? Math.max(0, result.score / result.max) : 0;
  const praise = share >= 0.85 ? "Excellent" : share >= 0.7 ? "Very good" : share >= 0.5 ? "Good work" : share >= 0.3 ? "Getting there" : "Keep practising";

  // A paper passed well is worth a shower of confetti, once, when the result first opens.
  useEffect(() => {
    if (share < 0.5) return;
    const timer = window.setTimeout(() => confetti({ rain: true, count: 120 }), 500);
    return () => window.clearTimeout(timer);
  }, [share]);

  const numbered = result.review.map((question, place) => ({ question, number: place + 1 }));
  const listed = numbered.filter(({ question }) =>
    show === "wrong"
      ? question.chosen !== null && question.chosen !== question.answer
      : show === "blank"
        ? question.chosen === null
        : true,
  );

  return (
    <div className="page-enter" data-exam={examOfTest(result.test.slug)}>
      <header className="head">
        <h1>{result.test.name}</h1>
      </header>
      <ResultHero
        share={share}
        figure={<CountText text={marks(result.score)} />}
        of={`out of ${marks(result.max)}`}
        praise={praise}
        detail={`Rank ${result.rank} of ${plural(result.sittings, "sitting")} on ${dayMonth(result.submitted_at)}.`}
        tally={[
          { label: "Right", value: <CountUp value={result.correct} />, tone: "right" },
          { label: "Wrong", value: <CountUp value={result.wrong} />, tone: "wrong" },
          { label: "Left blank", value: <CountUp value={result.skipped} />, tone: "plain" },
          { label: "Time used", value: clock(result.seconds_used), tone: "plain" },
        ]}
        win={share >= 0.5}
      />
      <div className="stack opens">
        <p className="muted">{negativeRule(result.test.negative)}</p>
        <div className="head__actions">
          <Link className="btn" to={`/test/${result.test.slug}`}>
            Sit it again
          </Link>
          <Link className="linkbtn" to="/progress">
            See my progress
          </Link>
        </div>
      </div>

      {/* An app newer than its server gets no list: then the section is left out. */}
      <WeakTopics topics={result.weak_topics ?? []} />

      <section className="opens">
        <h2>By section</h2>
        <ul className="split">
          {result.sections.map((section, place) => {
            const part = section.max > 0 ? Math.max(0, Math.min(1, section.score / section.max)) : 0;
            return (
              <li key={section.label} className="split__row" style={{ "--i": Math.min(place, 8) } as CSSProperties}>
                <div className="split__top">
                  <span className="split__name">{section.label}</span>
                  <span className="split__score">
                    {marks(section.score)} <small>of {marks(section.max)}</small>
                  </span>
                </div>
                <span className="bar" aria-hidden="true">
                  <span className="bar__fill" style={{ transform: `scaleX(${part})` }} />
                </span>
                <ul className="split__counts">
                  <li className="is-right">{section.correct} right</li>
                  <li className="is-wrong">{section.wrong} wrong</li>
                  <li className="is-blank">{section.skipped} blank</li>
                </ul>
              </li>
            );
          })}
        </ul>
      </section>

      <section className="opens">
        <h2>Every question</h2>
        {(result.held_back ?? 0) > 0 && (
          <p className="pass pass--quiet" role="note">
            {plural(result.held_back ?? 0, "question")} of this paper {result.held_back === 1 ? "is" : "are"} also on a test you
            are sitting now, and {result.held_back === 1 ? "is" : "are"} shown here once that test is handed in.
          </p>
        )}
        <nav className="tabs" aria-label="Which questions to show">
          {SHOWS.map((item) => (
            <Link key={item.key} to={item.key === "all" ? "?" : `?show=${item.key}`} replace aria-current={show === item.key ? "page" : undefined}>
              {item.label}
            </Link>
          ))}
        </nav>
        {listed.length ? (
          <ol className="review">
            {listed.map(({ question, number }) => (
              <li key={question.id}>
                <QuestionBlock
                  question={question}
                  order={IN_ORDER}
                  chosen={question.chosen}
                  answer={question.answer}
                  number={number}
                  label={`${question.section}, ${plural(question.marks, "mark")}${question.chosen === null ? ", left blank" : ""}`}
                  tools={<SaveButton questionId={question.id} saved={question.saved} />}
                >
                  <Explanation text={question.explanation} lang={question.lang} />
                </QuestionBlock>
              </li>
            ))}
          </ol>
        ) : (
          <Empty title={show === "wrong" ? "No wrong answers." : "Nothing left blank."} />
        )}
      </section>
    </div>
  );
}
