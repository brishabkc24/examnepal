/**
 * Interview cards: a question, then a model answer to hold your own against.
 * Saying "I knew this" or "Need to work on it" moves the card to the back or
 * keeps it at the front the next time. Each card is dealt in from the side,
 * and the model answer unfolds under the question when asked for.
 */

import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { CountUp } from "../components/Motion";
import { ReportButton, SaveButton } from "../components/QuestionBlock";
import { ResultHero } from "../components/ResultHero";
import { Rich } from "../components/Rich";
import { FocusBar } from "../components/Shell";
import { Empty, ErrorNote, Skeleton } from "../components/States";
import { api, get } from "../lib/api";
import { useCatalog, useLoad, useTitle } from "../lib/hooks";
import type { Card } from "../lib/types";

export function Cards() {
  const { track = "", subject = "" } = useParams();
  const [round, setRound] = useState(0);
  const loaded = useLoad(
    () => get<{ cards: Card[] }>(`/api/cards?track=${encodeURIComponent(track)}&subject=${encodeURIComponent(subject)}`),
    [track, subject, round],
  );
  const catalog = useCatalog();
  const exam = catalog.data?.tracks.find((item) => item.slug === track);
  const title = exam?.subjects.find((item) => item.slug === subject)?.name ?? "Interview cards";
  const back = `/exam/${track}`;
  useTitle(title);

  let body;
  if (loaded.loading || (!loaded.data && !loaded.error)) body = <Skeleton shape="question" />;
  else if (loaded.error || !loaded.data) body = <ErrorNote message={loaded.error ?? "Something went wrong."} onRetry={loaded.reload} />;
  else if (!loaded.data.cards.length) {
    body = (
      <Empty title="No cards here yet." action={<Link className="btn" to={back}>Back to {exam?.name ?? "the exam"}</Link>}>
        This subject is listed, but its cards have not been added.
      </Empty>
    );
  } else {
    return <Deck key={round} cards={loaded.data.cards} title={title} back={back} onAgain={() => setRound((n) => n + 1)} />;
  }
  return (
    <div className="sitting" data-exam={track}>
      <FocusBar back={back} title={title} />
      <main className="container container--read sitting__body">{body}</main>
    </div>
  );
}

function Deck({ cards, title, back, onAgain }: { cards: Card[]; title: string; back: string; onAgain: () => void }) {
  const [index, setIndex] = useState(0);
  const [open, setOpen] = useState(false);
  const [known, setKnown] = useState(0);
  const card = cards[index];

  const rate = (knew: boolean) => {
    void api("POST", "/api/practice/answers", { answers: [{ question_id: card.id, knew }] }).catch(() => undefined);
    if (knew) setKnown((n) => n + 1);
    setOpen(false);
    setIndex((n) => n + 1);
    window.scrollTo(0, 0);
  };

  const exam = back.split("/").pop();

  if (!card) {
    return (
      <div className="sitting" data-exam={exam}>
        <FocusBar back={back} title={title} part={1} whole={1} />
        <main className="container container--read sitting__body page-enter">
          <h2 className="visually-hidden">Your result</h2>
          <ResultHero
            share={cards.length ? known / cards.length : 0}
            figure={<CountUp value={known} />}
            of={`of ${cards.length}`}
            praise={known === cards.length ? "Every card known" : "Deck done"}
            detail="The ones you marked for more work come first next time."
            tally={[
              { label: "I knew", value: known, tone: "right" },
              { label: "To work on", value: cards.length - known, tone: "wrong" },
            ]}
            win={known > cards.length / 2}
          />
          <div className="dialog__actions sitting__actions">
            <button type="button" className="btn" onClick={onAgain}>
              Go through them again
            </button>
            <Link className="btn btn--quiet" to={back}>
              Back to the exam
            </Link>
          </div>
        </main>
      </div>
    );
  }

  const more = cards.length - index - 1;
  return (
    <div className="sitting" data-exam={exam}>
      <FocusBar back={back} title={title} part={index} whole={cards.length}>
        <span className="focusbar__count">
          {index + 1} of {cards.length}
        </span>
      </FocusBar>
      <main className="container container--read sitting__body">
        {/* Keyed on the card, so each new one is dealt in. The edges behind it are the cards still to come. */}
        <article key={card.id} className={more > 0 ? "card__face card__face--more" : "card__face"}>
          <div className="question__head">
            <small className="card__topic">{card.topic}</small>
            <SaveButton key={card.id} questionId={card.id} saved={card.saved} />
          </div>
          <h2 className="card__question">
            <Rich text={card.text} />
          </h2>
          {open ? (
            <>
              <div className="well card__answer">
                <h3>A model answer</h3>
                <p>
                  <Rich text={card.explanation} />
                </p>
              </div>
              <ReportButton questionId={card.id} />
            </>
          ) : (
            <p className="card__hint">Answer it in your own words first, then show the model answer.</p>
          )}
        </article>
      </main>
      <footer className="actionbar">
        <div className="container container--read actionbar__row">
          {open ? (
            <>
              <button type="button" className="btn btn--quiet" onClick={() => rate(false)}>
                Need to work on it
              </button>
              <button type="button" className="btn" onClick={() => rate(true)}>
                I knew this
              </button>
            </>
          ) : (
            <button type="button" className="btn" onClick={() => setOpen(true)}>
              Show the answer
            </button>
          )}
        </div>
      </footer>
    </div>
  );
}
