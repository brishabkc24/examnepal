/** Saved questions, and the mistakes still waiting to be put right. */

import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ExamGlyph, GoIcon } from "../components/Motion";
import { Explanation, QuestionBlock, ReportButton, SaveButton } from "../components/QuestionBlock";
import { Rich } from "../components/Rich";
import { Empty, Load } from "../components/States";
import { get } from "../lib/api";
import { plural } from "../lib/format";
import { useCatalog, useLoad, useTitle } from "../lib/hooks";
import type { SavedQuestion, Stats } from "../lib/types";

const IN_ORDER = [0, 1, 2, 3];

export function Saved() {
  const [search] = useSearchParams();
  const tab = search.get("tab") === "mistakes" ? "mistakes" : "saved";
  useTitle(tab === "mistakes" ? "Mistakes" : "Saved");
  return (
    <>
      <header className="head">
        <h1>{tab === "mistakes" ? "Mistakes" : "Saved"}</h1>
      </header>
      <nav className="tabs" aria-label="Saved or mistakes">
        <Link to="?" replace aria-current={tab === "saved" ? "page" : undefined}>
          Saved questions
        </Link>
        <Link to="?tab=mistakes" replace aria-current={tab === "mistakes" ? "page" : undefined}>
          Mistakes
        </Link>
      </nav>
      {tab === "mistakes" ? <Mistakes /> : <SavedList />}
    </>
  );
}

function SavedList() {
  const loaded = useLoad(() => get<{ questions: SavedQuestion[] }>("/api/bookmarks"), []);
  const [gone, setGone] = useState<number[]>([]);
  const catalog = useCatalog();
  // The list names each question's exam; its slug gives the question that exam's colours.
  const slugOf = (name: string) => catalog.data?.tracks.find((track) => track.name === name)?.slug;
  return (
    <Load from={loaded} rows={4}>
      {({ questions }) => {
        const kept = questions.filter((question) => !gone.includes(question.id));
        if (!kept.length) {
          return (
            <Empty title="Nothing saved yet." action={<Link className="btn" to="/">Start practising</Link>}>
              Tap the bookmark on any question to keep it here for a second look.
            </Empty>
          );
        }
        return (
          <ol className="review">
            {kept.map((question) => (
              <li key={question.id} data-exam={slugOf(question.track)}>
                <SavedItem question={question} onRemove={() => setGone((before) => [...before, question.id])} />
              </li>
            ))}
          </ol>
        );
      }}
    </Load>
  );
}

function SavedItem({ question, onRemove }: { question: SavedQuestion; onRemove: () => void }) {
  const [open, setOpen] = useState(false);
  const save = <SaveButton questionId={question.id} saved onChange={(saved) => !saved && onRemove()} />;
  const label = `${question.subject}, ${question.track}`;

  if (question.kind === "qa") {
    return (
      <article className="question">
        <div className="question__head">
          <small className="muted">{label}</small>
          {save}
        </div>
        <p className="question__text">
          <Rich text={question.text} />
        </p>
        {open ? (
          <>
            <div className="well">
              <h3>A model answer</h3>
              <p>
                <Rich text={question.explanation} />
              </p>
            </div>
            <ReportButton questionId={question.id} />
          </>
        ) : (
          <div className="question__tools">
            <button type="button" className="linkbtn" onClick={() => setOpen(true)}>
              Show the answer
            </button>
          </div>
        )}
      </article>
    );
  }
  return (
    <QuestionBlock
      question={question}
      order={IN_ORDER}
      chosen={undefined}
      answer={open ? question.answer : undefined}
      label={label}
      tools={save}
    >
      {open ? (
        <Explanation text={question.explanation} lang={question.lang} />
      ) : (
        <div className="question__tools">
          <button type="button" className="linkbtn" onClick={() => setOpen(true)}>
            Show the answer
          </button>
        </div>
      )}
    </QuestionBlock>
  );
}

function Mistakes() {
  const stats = useLoad(() => get<Stats>("/api/stats"), []);
  const catalog = useCatalog();
  return (
    <Load from={stats} rows={3}>
      {(data) => {
        const rows = (catalog.data?.tracks ?? [])
          .map((track) => ({ track, count: data.mistakes_by_track[track.slug] ?? 0 }))
          .filter((row) => row.count > 0);
        if (!rows.length) {
          return (
            <Empty title="No mistakes waiting.">
              A question you get wrong is kept here until you get it right in practice.
            </Empty>
          );
        }
        return (
          <ul className="rows mistakes">
            {rows.map(({ track, count }) => (
              <li key={track.slug} data-exam={track.slug}>
                <Link className="row row--lead" to={`/practice/${track.slug}?mode=mistakes`}>
                  <span className="row__lead row__icon" aria-hidden="true">
                    <ExamGlyph exam={track.slug} />
                  </span>
                  <span className="row__title row__title--small">{track.name}</span>
                  <span className="row__text">Practise them until each one comes out right.</span>
                  <span className="row__side">
                    <span className="score-pill">{plural(count, "question")}</span>
                    <span className="examcard__go" aria-hidden="true">
                      <GoIcon />
                    </span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        );
      }}
    </Load>
  );
}
