/**
 * An exam's top scorers: the best of this week and of all time, each person by their best
 * full mock test, and the prize the week's best scorer wins (free mock tests for two
 * weeks). Mini mocks do not count, and an exam without a full mock has no board.
 */

import { useState } from "react";
import type { CSSProperties } from "react";

import { get } from "../lib/api";
import { dayMonth, marks, percent, plural } from "../lib/format";
import { useLoad } from "../lib/hooks";
import type { Board, BoardRow } from "../lib/types";
import { TrophyIcon } from "./Icons";
import { Skeleton } from "./States";

const DAY = 86400;

/** "2 weeks" for 14 days, "10 days" for anything that is not whole weeks. */
const span = (days: number) => (days % 7 === 0 ? plural(days / 7, "week") : plural(days, "day"));

/** How long the week still runs, in the words someone would say. */
function left(endsAt: number): string {
  const days = Math.ceil((endsAt - Date.now() / 1000) / DAY);
  return days <= 1 ? "This week ends tonight." : `${plural(days, "day")} left this week.`;
}

function Rows({ rows, label }: { rows: BoardRow[]; label: string }) {
  return (
    <ol className="board scorers__board" aria-label={label}>
      {rows.map((row, place) => (
        <li key={row.rank} className={row.you ? "board__row is-you" : "board__row"} style={{ "--i": place } as CSSProperties}>
          <span className={`board__rank${row.rank <= 3 ? ` board__rank--${row.rank}` : ""}`}>
            <span className="visually-hidden">Rank </span>
            {row.rank}
          </span>
          <span className="board__name">
            {row.name}
            {row.you && <span className="board__you"> (you)</span>}
            <small className="scorers__test">
              {row.test}, {marks(row.score)} of {marks(row.max)}
            </small>
          </span>
          <span className="board__score">{percent(row.score, row.max)}</span>
        </li>
      ))}
    </ol>
  );
}

/** `post`: one of the exams inside the exam; the lists then keep to its papers. */
export function TopScorers({ track, exam, post }: { track: string; exam: string; post?: { slug: string; name: string } }) {
  const board = useLoad(() => get<Board>(`/api/tracks/${track}/board${post ? `?post=${post.slug}` : ""}`), [track, post?.slug]);
  const [view, setView] = useState<"week" | "all">("week");
  // The page is about studying: a board that will not load, or an exam with no full mock, is left out.
  if (board.error || board.data?.tests.length === 0) return null;
  const data = board.data;
  const papers = data ? (data.tests.length > 2 ? `full mock tests of ${post?.name ?? exam}` : data.tests.join(" or ")) : "";
  // The prize is one for the whole exam: with several exams inside it, any of their full mocks can win.
  const prizePapers = data && data.prize_tests > data.tests.length ? `any full mock test of ${exam}` : `the ${papers}`;
  const rows = data ? (view === "week" ? data.this_week : data.all_time) : [];
  const won = data?.last_week;

  return (
    <section className="opens scorers">
      <h2 className="exam-h2">
        <span>Top scorers</span>
      </h2>
      <p>The best full mock test scores in {post?.name ?? exam}. Each person counts once, by their best paper. Mini mocks do not count.</p>
      {data ? (
        <>
          <p className="pass scorers__prize" role="note">
            <span className="scorers__cup" aria-hidden="true">
              <TrophyIcon />
            </span>
            <span className="pass__title">The week’s best scorer wins {span(data.prize_days)} of free mock tests</span>
            <span className="pass__text">
              Score the highest in {prizePapers} from Sunday to Saturday, with at least {data.prize_min_percent}% of the marks, and every mock test is free for you for the next {span(data.prize_days)}. {left(data.week_ends_at)}
            </span>
          </p>
          <div className="seg" role="group" aria-label="Which scores to show">
            <button type="button" aria-pressed={view === "week"} onClick={() => setView("week")}>
              This week
            </button>
            <button type="button" aria-pressed={view === "all"} onClick={() => setView("all")}>
              All time
            </button>
          </div>
          {rows.length ? (
            <Rows key={view} rows={rows} label={view === "week" ? "Best scores this week" : "Best scores of all time"} />
          ) : (
            <p className="scorers__none">
              {view === "week" ? `Nobody has scored this week yet. Sit the ${papers} and the top place is yours.` : `Nobody has finished the ${papers} yet. Yours can be the first name here.`}
            </p>
          )}
          {won && (
            <p className="ui muted scorers__last">
              Last week’s best scorer: <strong>{won.name}</strong>, {percent(won.score, won.max)} in {won.test}.
              {won.prize
                ? won.you && ` That is you: your mock tests are free until ${dayMonth(data.week_started_at + data.prize_days * DAY - 1)}.`
                : ` The prize needs ${data.prize_min_percent}%, so nobody won it last week.`}
            </p>
          )}
        </>
      ) : (
        <Skeleton shape="rows" rows={3} />
      )}
    </section>
  );
}
