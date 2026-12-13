/**
 * One exam's own page, which is also the home screen once someone has said
 * which exam they are preparing for: a band in the exam's colours with how far
 * they have come, the day figures, the top scorers, then the subjects to
 * practise, the interview cards and the mock tests. An exam that is really several
 * exams on one question bank (Loksewa) first asks which one, and then keeps the
 * subjects, the papers and the board to that one.
 */

import { useState } from "react";
import type { CSSProperties, ReactNode } from "react";
import { Link } from "react-router-dom";

import { ClockIcon, SheetIcon } from "../components/Icons";
import { CountText, CountUp, ExamGlyph, Flame, GoIcon, Ring, Words } from "../components/Motion";
import { Empty, Skeleton } from "../components/States";
import { TopScorers } from "../components/TopScorers";
import { get } from "../lib/api";
import { clock, duration, percent } from "../lib/format";
import { useLoad, useMakeMine, useSession, useTitle } from "../lib/hooks";
import type { AttemptRow, Post, Stats, Track } from "../lib/types";

/** Numbers the way they are read in Nepal: 10,061 and 1,00,000. */
const num = (value: number) => value.toLocaleString("en-IN");
const count = (value: number, word: string, many = `${word}s`) => `${num(value)} ${value === 1 ? word : many}`;
const nth = (index: number) => ({ "--i": index }) as CSSProperties;

function Heading({ children, size }: { children: ReactNode; size?: number }) {
  return (
    <h2 className="exam-h2">
      <span>{children}</span>
      {size !== undefined && <span className="exam-h2__count">{num(size)}</span>}
    </h2>
  );
}

/** Which of the exams inside an exam someone is preparing for: kept on this device, one for each exam. */
function usePost(track: Track): [Post | null, (slug: string) => void] {
  const key = `exam.post.${track.slug}`;
  const [picked, setPicked] = useState<Record<string, string>>({});
  let slug = picked[track.slug];
  if (slug === undefined) {
    try {
      slug = globalThis.localStorage?.getItem(key) ?? "";
    } catch {
      slug = ""; // storage is off: the choice lasts as long as the page
    }
  }
  const choose = (next: string) => {
    setPicked((before) => ({ ...before, [track.slug]: next }));
    try {
      if (next) globalThis.localStorage?.setItem(key, next);
      else globalThis.localStorage?.removeItem(key);
    } catch {
      /* see above */
    }
  };
  return [track.posts.find((post) => post.slug === slug) ?? null, choose];
}

export function ExamView({ track, home = false }: { track: Track; home?: boolean }) {
  const { user } = useSession();
  const { makeMine, error, busy } = useMakeMine();
  const stats = useLoad(() => get<Stats>("/api/stats"), []);
  const attempts = useLoad(() => get<{ attempts: AttemptRow[] }>("/api/attempts"), []);
  useTitle(home ? "" : track.name);

  const [post, choosePost] = usePost(track);
  const mine = user?.track === track.slug;
  const asked = (slug: string) => !post || post.subjects.includes(slug);
  const tests = track.tests.filter((test) => !post || post.tests.includes(test.slug));
  const rows = (stats.data?.subjects ?? []).filter((row) => row.track === track.slug && asked(row.subject));
  const progress = new Map(rows.map((row) => [row.subject, row]));
  const running = attempts.data?.attempts.find((row) => row.state === "running" && row.track === track.slug);
  const practice = track.subjects.filter((subject) => subject.mcq > 0 && asked(subject.slug));
  const cards = track.subjects.filter((subject) => subject.qa > 0 && asked(subject.slug));
  const total = practice.reduce((sum, subject) => sum + subject.mcq, 0);
  const seenAll = practice.reduce((sum, subject) => sum + Math.min(progress.get(subject.slug)?.seen ?? 0, subject.mcq), 0);
  const rightAll = rows.reduce((sum, row) => sum + row.right, 0);
  const share = total ? seenAll / total : 0;
  const go = (
    <span className="examcard__go">
      <GoIcon />
    </span>
  );

  return (
    <div className="page-enter" data-exam={track.slug}>
      <header className="banner">
        <span className="exam-band__deco" aria-hidden="true">
          <span className="exam-band__orbit exam-band__orbit--1" />
          <span className="exam-band__orbit exam-band__orbit--2" />
          <span className="exam-band__bubble" />
        </span>
        <div className="head">
          <h1>
            <Words text={track.name} />
          </h1>
          <p className="lead">{post ? `${post.name}. ${post.tagline}` : track.tagline}</p>
          <div className="head__actions">
            {home ? (
              <Link className="linkbtn" to="/exams">
                Change exam
              </Link>
            ) : mine ? (
              <span className="tag">Your exam</span>
            ) : (
              <button type="button" className="btn btn--quiet" aria-busy={busy === track.slug} disabled={!!busy} onClick={() => void makeMine(track.slug)}>
                Make this my exam
              </button>
            )}
          </div>
          {error && <p className="help help--error" role="alert">{error}</p>}
        </div>
        <ExamGlyph exam={track.slug} big />
        {total > 0 && !stats.error && (
          <div className={stats.data ? "exam-progress exam-progress--in" : "exam-progress"} aria-hidden={!stats.data}>
            <p className="exam-progress__text">
              {stats.data ? (
                <>
                  <strong>{num(seenAll)}</strong> of {count(total, "question")} seen
                  {seenAll > 0 && <span className="exam-progress__right"> · {percent(rightAll, seenAll)} right</span>}
                </>
              ) : (
                <>&nbsp;</>
              )}
            </p>
            <span className="exam-progress__bar">
              {stats.data && <span className="exam-progress__fill" style={{ "--share": Math.max(share, seenAll ? 0.012 : 0) } as CSSProperties} />}
            </span>
          </div>
        )}
      </header>

      {home &&
        (stats.data ? (
          <dl className="stats">
            <div>
              <dt>{stats.data.streak > 0 && !stats.data.studied_today ? "Day streak, study today to keep it" : "Day streak"}</dt>
              <dd>
                <Flame lit={stats.data.studied_today} />
                <CountUp value={stats.data.streak} />
              </dd>
            </div>
            <div>
              <dt>Answered today</dt>
              <dd>
                <CountUp value={stats.data.today} />
              </dd>
            </div>
            <div>
              <dt>Right so far</dt>
              <dd>
                <CountText text={percent(stats.data.correct, stats.data.answered)} />
              </dd>
            </div>
          </dl>
        ) : (
          !stats.error && (
            <div className="exam-tiles-wait">
              <Skeleton shape="tiles" rows={0} />
            </div>
          )
        ))}

      {running && (
        <section className="opens">
          <Heading>A test is running</Heading>
          <ul className="rows">
            <li>
              <Link className="row row--lead" to={`/attempt/${running.id}`}>
                <span className="row__lead row__icon row__icon--live">
                  <ClockIcon />
                </span>
                <span className="row__title row__title--small">{running.test}</span>
                <span className="row__text">The clock has not stopped. Carry on where you were.</span>
                <span className="row__side exam-left">{clock(running.seconds_left)} left</span>
              </Link>
            </li>
          </ul>
        </section>
      )}

      {track.posts.length > 0 && (
        <section className="opens">
          <Heading size={track.posts.length}>Which exam are you sitting?</Heading>
          <p>
            These {track.posts.length} exams share one question bank. Pick yours, and this page keeps to its subjects and its papers.
          </p>
          <ul className="posts">
            {track.posts.map((item, index) => {
              const papers = track.tests.filter((test) => item.tests.includes(test.slug));
              const full = papers.reduce<(typeof papers)[number] | null>((best, test) => (!best || test.questions > best.questions ? test : best), null);
              return (
                <li key={item.slug} className="rise" style={nth(index)}>
                  <button type="button" className="post" aria-pressed={post?.slug === item.slug} onClick={() => choosePost(post?.slug === item.slug ? "" : item.slug)}>
                    <span className="post__name">
                      {item.name}
                      <span className="post__tick" aria-hidden="true" />
                    </span>
                    <span className="post__text">{item.tagline}</span>
                    <span className="exam-chips">
                      {full ? (
                        <>
                          <span className="exam-chip">{count(full.questions, "question")}</span>
                          <span className="exam-chip">{duration(full.minutes)}</span>
                        </>
                      ) : (
                        <span className="exam-chip">Papers coming</span>
                      )}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
          {post && (
            <p className="posts__all">
              <button type="button" className="linkbtn" onClick={() => choosePost("")}>
                Show all of {track.name}
              </button>
            </p>
          )}
        </section>
      )}

      {tests.length > 0 && <TopScorers track={track.slug} exam={track.name} post={post ?? undefined} />}

      {practice.length > 0 && (
        <section className="opens">
          <Heading size={practice.length}>Practise by subject</Heading>
          <p>Ten questions at a time. New ones come first, then the ones you got wrong.</p>
          <ul className="rows">
            {practice.length > 1 && (
              <li>
                <Link className="row row--lead" to={`/practice/${track.slug}${post ? `?post=${post.slug}` : ""}`}>
                  <span className="row__lead row__icon">
                    <svg width="22" height="22" viewBox="0 0 22 22" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
                      <path d="M3 6h3.500c4 0 5 10 9 10H19M3 16h3.500c1.300 0 2.300-1 3.200-2.400M19 6h-3.500c-1.300 0-2.300 1-3.200 2.400M16.500 3.500 19 6l-2.500 2.500M16.500 13.500 19 16l-2.500 2.500" />
                    </svg>
                  </span>
                  <span className="row__title row__title--small">All subjects, mixed</span>
                  <span className="row__text">
                    {count(total, "question")} from {count(practice.length, "subject")}
                  </span>
                  <span className="row__side">{go}</span>
                </Link>
              </li>
            )}
            {practice.map((subject) => {
              const done = progress.get(subject.slug);
              const seen = Math.min(done?.seen ?? 0, subject.mcq);
              return (
                <li key={subject.slug} className="exam-subject">
                  <Link className="row row--lead" to={`/practice/${track.slug}?subject=${subject.slug}`}>
                    <span className="row__lead">
                      <Ring share={subject.mcq ? seen / subject.mcq : 0} size={52} stroke={6}>
                        <small>{percent(seen, subject.mcq)}</small>
                      </Ring>
                    </span>
                    <span className="row__title row__title--small">{subject.name}</span>
                    <span className="row__text exam-subject__meta">
                      <strong>{num(seen)}</strong> of {num(subject.mcq)} seen
                      {subject.topics.length > 1 && <> · {count(subject.topics.length, "topic")}</>}
                    </span>
                    <span className="row__side">{go}</span>
                  </Link>
                  {subject.topics.length > 1 && (
                    <details className="topics">
                      <summary>
                        <span>Pick a topic</span>
                        <svg className="topics__chevron" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
                          <path d="m4 6 4 4 4-4" />
                        </svg>
                      </summary>
                      <ul>
                        {subject.topics.map((topic, index) => (
                          <li key={topic.name} style={nth(Math.min(index, 14))}>
                            <Link
                              className="btn btn--quiet btn--small"
                              to={`/practice/${track.slug}?subject=${subject.slug}&topic=${encodeURIComponent(topic.name)}`}
                            >
                              {topic.name}
                              <span className="topics__n">{num(topic.count)}</span>
                            </Link>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {cards.length > 0 && (
        <section className="opens">
          <Heading size={cards.length}>Interview cards</Heading>
          <p>A question, then a model answer to compare with your own.</p>
          <ul className="rows">
            {cards.map((subject) => (
              <li key={subject.slug}>
                <Link className="row row--lead" to={`/cards/${track.slug}/${subject.slug}`}>
                  <span className="row__lead row__icon">
                    <SheetIcon />
                  </span>
                  <span className="row__title row__title--small">{subject.name}</span>
                  <span className="row__text">{count(subject.qa, "card")}</span>
                  <span className="row__side">{go}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {tests.length > 0 && (
        <section className="opens">
          <Heading size={tests.length}>Mock tests</Heading>
          <p>Against the clock, marked the way the real paper is.</p>
          <ul className="rows">
            {tests.map((test) => (
              <li key={test.slug}>
                <Link className="row row--lead" to={`/test/${test.slug}`}>
                  <span className="row__lead row__icon">
                    <ClockIcon />
                  </span>
                  <span className="row__title row__title--small">{test.name}</span>
                  <span className="row__text exam-test">
                    <span className="exam-chips">
                      <span className="exam-chip">{count(test.questions, "question")}</span>
                      <span className="exam-chip">{duration(test.minutes)}</span>
                    </span>
                    {test.description && <span className="exam-test__about">{test.description}</span>}
                  </span>
                  <span className="row__side">{go}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {!practice.length && !cards.length && (
        <Empty title="No questions here yet.">This exam is listed, but its questions have not been added.</Empty>
      )}
    </div>
  );
}
