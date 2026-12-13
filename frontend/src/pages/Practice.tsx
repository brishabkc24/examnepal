/**
 * A practice set: one question to a screen. Choosing an option shows at once
 * whether it was right and why. Each answer is sent to the server as it is
 * given, so progress survives a closed app.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { CountUp, Flame, confetti, confettiFrom } from "../components/Motion";
import { Explanation, QuestionBlock, SaveButton } from "../components/QuestionBlock";
import { ResultHero } from "../components/ResultHero";
import { Rich, withoutFigures } from "../components/Rich";
import { FocusBar } from "../components/Shell";
import type { Pip } from "../components/Shell";
import { Empty, ErrorNote, Skeleton } from "../components/States";
import { api, get } from "../lib/api";
import { useCatalog, useLoad, useTitle } from "../lib/hooks";
import { optionOrder, randomSeed } from "../lib/shuffle";
import type { OpenQuestion } from "../lib/types";

const SET_SIZE = 10;
const NOTHING: Record<string, { title: string; text: string }> = {
  mistakes: {
    title: "No mistakes to practise.",
    text: "A question you get wrong is kept here until you get it right.",
  },
  saved: { title: "Nothing saved in this exam.", text: "Tap the bookmark on a question to keep it for later." },
  new: { title: "You have seen every question here.", text: "Practise the mixed set to go over them again." },
  mix: { title: "No questions here yet.", text: "This subject is listed, but its questions have not been added." },
};

export function Practice() {
  const { track = "" } = useParams();
  const [search] = useSearchParams();
  const subject = search.get("subject") ?? "";
  const topic = search.get("topic") ?? "";
  const post = search.get("post") ?? ""; // one of the exams inside the exam: a mixed set keeps to its subjects
  const mode = search.get("mode") ?? "mix";
  const [round, setRound] = useState(0);

  const loaded = useLoad(() => {
    const query = new URLSearchParams({ track, mode, count: String(SET_SIZE) });
    if (subject) query.set("subject", subject);
    if (topic) query.set("topic", topic);
    if (post && !subject) query.set("post", post);
    return get<{ questions: OpenQuestion[]; available: number }>(`/api/practice?${query}`);
  }, [track, subject, topic, post, mode, round]);

  const catalog = useCatalog();
  const exam = catalog.data?.tracks.find((item) => item.slug === track);
  const subjectName = exam?.subjects.find((item) => item.slug === subject)?.name;
  const title =
    mode === "mistakes" ? "My mistakes" : mode === "saved" ? "Saved questions" : topic || subjectName || exam?.posts.find((item) => item.slug === post)?.name || exam?.name || "Practice";
  const back = `/exam/${track}`;
  useTitle(title);

  const again = useCallback(() => setRound((n) => n + 1), []);

  if (loaded.loading || (!loaded.data && !loaded.error)) {
    return (
      <div className="sitting" data-exam={track}>
        <FocusBar back={back} title={title} part={0} />
        <main className="container container--read sitting__body">
          <Skeleton shape="question" />
        </main>
      </div>
    );
  }
  if (loaded.error || !loaded.data) {
    return (
      <div className="sitting" data-exam={track}>
        <FocusBar back={back} title={title} />
        <main className="container container--read sitting__body">
          <ErrorNote message={loaded.error ?? "Something went wrong."} onRetry={loaded.reload} />
        </main>
      </div>
    );
  }
  if (!loaded.data.questions.length) {
    const nothing = NOTHING[mode] ?? NOTHING.mix;
    return (
      <div className="sitting" data-exam={track}>
        <FocusBar back={back} title={title} />
        <main className="container container--read sitting__body">
          <Empty title={nothing.title} action={<Link className="btn" to={back}>Back to {exam?.name ?? "the exam"}</Link>}>
            {nothing.text}
          </Empty>
        </main>
      </div>
    );
  }
  return <PracticeSet key={round} exam={track} questions={loaded.data.questions} title={title} back={back} backName={exam?.name ?? "the exam"} onAgain={again} />;
}

type SetProps = { exam: string; questions: OpenQuestion[]; title: string; back: string; backName: string; onAgain: () => void };

const PRAISE = ["Keep at it", "A fair start", "Getting there", "Good work", "Excellent", "Perfect score"];

function PracticeSet({ exam, questions, title, back, backName, onAgain }: SetProps) {
  const [index, setIndex] = useState(0);
  const [picks, setPicks] = useState<Record<number, number>>({});
  const [done, setDone] = useState(false);
  const orders = useMemo(() => new Map(questions.map((q) => [q.id, optionOrder(randomSeed())])), [questions]);
  const unsent = useRef<{ question_id: number; chosen: number }[]>([]);

  const question = questions[index];
  const order = orders.get(question.id) ?? [0, 1, 2, 3];
  const chosen = picks[question.id];
  const answered = chosen !== undefined;
  const last = index === questions.length - 1;
  const right = questions.filter((q) => picks[q.id] === q.answer).length;

  // One mark a question for the bar at the top: how each answered one went, and where you are.
  const pips: Pip[] = questions.map((q, place) => {
    const pick = picks[q.id];
    if (pick !== undefined) return pick === q.answer ? "right" : "wrong";
    if (place === index && !done) return "now";
    return place < index || done ? "skipped" : "todo";
  });

  // Right answers in a row, counted back from the latest one; a wrong one or a skip ends the run.
  let streak = 0;
  for (let place = answered ? index : index - 1; place >= 0; place--) {
    if (picks[questions[place].id] !== questions[place].answer) break;
    streak++;
  }

  const send = useCallback(() => {
    const batch = unsent.current;
    if (!batch.length) return;
    unsent.current = [];
    api("POST", "/api/practice/answers", { answers: batch }).catch(() => {
      unsent.current = [...batch, ...unsent.current]; // offline: goes with the next answer
    });
  }, []);

  const choose = useCallback(
    (option: number) => {
      if (answered || done) return;
      setPicks((before) => ({ ...before, [question.id]: option }));
      // A right answer throws a little confetti from its own row, once the row has turned green.
      if (option === question.answer) window.setTimeout(() => confettiFrom(".option.is-right"), 60);
      unsent.current.push({ question_id: question.id, chosen: option });
      send();
    },
    [answered, done, question.answer, question.id, send],
  );

  const next = useCallback(() => {
    if (last) {
      send();
      setDone(true);
      if (right >= questions.length * 0.7) window.setTimeout(() => confetti({ rain: true, count: 90 }), 300);
    } else {
      setIndex((n) => n + 1);
    }
    window.scrollTo(0, 0);
  }, [last, questions.length, right, send]);

  // Keys for a laptop: A to D or 1 to 4 choose, Enter moves on.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (done || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.target instanceof HTMLElement && event.target.closest("button, a, input, summary")) return;
      const place = "1234".indexOf(event.key) >= 0 ? "1234".indexOf(event.key) : "abcd".indexOf(event.key.toLowerCase());
      if (place >= 0 && event.key.length === 1) choose(order[place]);
      else if (event.key === "Enter" && answered) next();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [answered, choose, done, next, order]);

  if (done) {
    const tried = questions.filter((q) => picks[q.id] !== undefined).length;
    return (
      <div className="sitting" data-exam={exam}>
        <FocusBar back={back} title={title} pips={pips} />
        <main className="container container--read sitting__body page-enter">
          <h2 className="visually-hidden">Your result</h2>
          <ResultHero
            share={right / questions.length}
            figure={<CountUp value={right} />}
            of={`of ${questions.length}`}
            praise={PRAISE[Math.min(PRAISE.length - 1, Math.floor((right / questions.length) * (PRAISE.length - 1) + 0.001))]}
            detail={
              <>
                {right} right out of {questions.length}
                {tried < questions.length ? `, ${questions.length - tried} skipped` : ""}
              </>
            }
            tally={[
              { label: "Right", value: right, tone: "right" },
              { label: "Wrong", value: tried - right, tone: "wrong" },
              { label: "Skipped", value: questions.length - tried, tone: "plain" },
            ]}
            win={right >= questions.length * 0.7}
          />
          <ol className="rows sitting__list">
            {questions.map((q, place) => {
              const pick = picks[q.id];
              return (
                <li key={q.id} style={{ "--i": place } as CSSProperties}>
                  <div className="row" lang={q.lang === "ne" ? "ne" : undefined}>
                    <span className="row__text clip">
                      {place + 1}. <Rich text={withoutFigures(q.text)} />
                    </span>
                    <span className="row__side" lang="en">
                      <span className={`row__verdict${pick === undefined ? "" : pick === q.answer ? " is-right" : " is-wrong"}`}>
                        {pick === undefined ? "Skipped" : pick === q.answer ? "Right" : "Wrong"}
                      </span>
                    </span>
                  </div>
                </li>
              );
            })}
          </ol>
          <div className="dialog__actions sitting__actions">
            <button type="button" className="btn" onClick={onAgain}>
              Ten more
            </button>
            <Link className="btn btn--quiet" to={back}>
              Back to {backName}
            </Link>
          </div>
        </main>
      </div>
    );
  }

  return (
    <div className="sitting" data-exam={exam}>
      <FocusBar back={back} title={title} part={index + (answered ? 1 : 0)} whole={questions.length} pips={pips}>
        {streak >= 2 && (
          // Keyed on the count, so the chip pops again each time the run grows.
          <span key={streak} className="streak">
            <Flame />
            <b>{streak}</b>
            <span className="streak__words"> in a row</span>
          </span>
        )}
        <span className="focusbar__count">
          {index + 1} of {questions.length}
        </span>
      </FocusBar>
      <main className="container container--read sitting__body">
        <QuestionBlock
          key={question.id}
          question={question}
          order={order}
          chosen={chosen}
          answer={answered ? question.answer : undefined}
          onChoose={choose}
          number={index + 1}
          label={question.topic}
          tools={<SaveButton questionId={question.id} saved={question.saved} />}
        >
          {answered && <Explanation text={question.explanation} lang={question.lang} />}
        </QuestionBlock>
      </main>
      <footer className="actionbar">
        <div className="container container--read actionbar__row">
          <button key={answered ? "go" : "skip"} type="button" className={answered ? "btn actionbar__go" : "btn btn--quiet"} onClick={next}>
            {answered ? (last ? "See the result" : "Next question") : last ? "Skip and finish" : "Skip"}
          </button>
        </div>
      </footer>
    </div>
  );
}
