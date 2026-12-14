/**
 * A teacher's page for one class: the seats, the last day and the join code, then every
 * student with what their finished mock tests say. Tapping a student lists those tests.
 * The server shows it to the teacher of the class and to nobody else.
 */

import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { Empty, Load } from "../components/States";
import { api, get, messageOf } from "../lib/api";
import { dayMonth, fullDate, marks, plural } from "../lib/format";
import { useLoad, useTitle } from "../lib/hooks";
import type { ClassStudent, ClassView, StudentTests } from "../lib/types";

const share = (value: number | null) => (value === null ? "" : `${marks(value)}%`);

export function ClassPage() {
  const id = Number(useParams().id);
  const [search] = useSearchParams();
  const student = Number(search.get("student")) || 0;
  if (!Number.isInteger(id) || id < 1) {
    return (
      <Empty title="There is no such class." action={<Link className="btn" to="/account">Go to your account</Link>}>
        The link may be old, or mistyped.
      </Empty>
    );
  }
  return student ? <Student classId={id} studentId={student} /> : <Roster classId={id} />;
}

function Roster({ classId }: { classId: number }) {
  const view = useLoad(() => get<ClassView>(`/api/institute/${classId}`), [classId]);
  const [busy, setBusy] = useState<string>();
  const [asking, setAsking] = useState<string>(); // "code", or the id of a student about to be removed
  const [note, setNote] = useState<{ text: string; error: boolean }>();
  useTitle(view.data?.institute.name ?? "Class");

  const act = async (what: string, call: () => Promise<string>) => {
    setBusy(what);
    setNote(undefined);
    try {
      setNote({ text: await call(), error: false });
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(undefined);
      setAsking(undefined);
      view.reload();
    }
  };

  const newCode = () =>
    act("code", async () => {
      const made = await api<{ code: string }>("POST", `/api/institute/${classId}/code`);
      return `The new code is ${made.code}. The old one no longer works.`;
    });

  const remove = (student: ClassStudent) =>
    act(String(student.id), async () => {
      const gone = await api<{ removed: string }>("DELETE", `/api/institute/${classId}/students/${student.id}`);
      return `${gone.removed} is no longer in the class. Their seat is free.`;
    });

  return (
    <>
      <p>
        <Link className="linkbtn" to="/account">
          Back to your account
        </Link>
      </p>
      <Load from={view} rows={5}>
        {({ institute, students }) => (
          <>
            <header className="head">
              <h1>{institute.name}</h1>
              <p className="lead">
                {institute.ended
                  ? `This class ended on ${fullDate(institute.ends_at - 1)}. Its students pay for mock tests as everyone else does.`
                  : `Every mock test is free for the students of this class until ${fullDate(institute.ends_at - 1)}.`}
              </p>
            </header>
            <dl className="stats">
              <div>
                <dt>Seats taken</dt>
                <dd>
                  {institute.used}
                  <small className="muted">of {institute.seats}</small>
                </dd>
              </div>
              <div>
                <dt>{institute.ended ? "Ended" : "Last day"}</dt>
                <dd>{dayMonth(institute.ends_at - 1)}</dd>
              </div>
              <div>
                <dt>Tests finished</dt>
                <dd>{students.reduce((sum, student) => sum + student.tests, 0)}</dd>
              </div>
            </dl>

            <section className="opens">
              <h2>Join code</h2>
              <p>Give this code to your students. They type it on their Account page, under “Join a class”.</p>
              <div className="admin-card classcard">
                <strong className="classcode classcode--big">{institute.code}</strong>
                {asking === "code" ? (
                  <div className="head__actions">
                    <span className="ui">Replace it? The old code stops working. Students already in the class stay in it.</span>
                    <button type="button" className="btn btn--small" disabled={!!busy} aria-busy={busy === "code"} onClick={() => void newCode()}>
                      Yes, replace
                    </button>
                    <button type="button" className="btn btn--quiet btn--small" disabled={!!busy} onClick={() => setAsking(undefined)}>
                      Keep it
                    </button>
                  </div>
                ) : (
                  <div className="head__actions">
                    <button type="button" className="btn btn--quiet btn--small" disabled={!!busy} onClick={() => setAsking("code")}>
                      Make a new code
                    </button>
                  </div>
                )}
              </div>
            </section>

            <section className="opens">
              <h2>Students</h2>
              <p>Scores are from finished mock tests, as a share of the marks. Tap a name to see that student’s tests.</p>
              <p className={note?.error ? "help help--error request__said" : "help request__said"} role="status">
                {note?.text ?? ""}
              </p>
              {students.length ? (
                <div className="table-wrap">
                  <table className="table">
                    <thead>
                      <tr>
                        <th scope="col">Name</th>
                        <th scope="col" className="num">Tests</th>
                        <th scope="col" className="num">Best</th>
                        <th scope="col" className="num">Average</th>
                        <th scope="col">Last active</th>
                        <th scope="col">
                          <span className="visually-hidden">Remove</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {students.map((student) => (
                        <tr key={student.id}>
                          <td className="table__main">
                            <Link to={`?student=${student.id}`}>{student.name}</Link>
                            {student.hint && <small className="winner__more">{student.hint}</small>}
                          </td>
                          <td className="num">{student.tests}</td>
                          <td className="num">{share(student.best)}</td>
                          <td className="num">{share(student.average)}</td>
                          <td className="classcard__when">{dayMonth(student.last_active)}</td>
                          <td>
                            {asking === String(student.id) ? (
                              <span className="inline">
                                <button type="button" className="btn btn--small" disabled={!!busy} aria-busy={busy === String(student.id)} onClick={() => void remove(student)}>
                                  Yes, remove
                                </button>
                                <button type="button" className="linkbtn" disabled={!!busy} onClick={() => setAsking(undefined)}>
                                  Keep
                                </button>
                              </span>
                            ) : (
                              <button type="button" className="linkbtn" disabled={!!busy} onClick={() => setAsking(String(student.id))}>
                                Remove
                              </button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <Empty title="Nobody has joined yet.">A student appears here as soon as they type the join code.</Empty>
              )}
            </section>
          </>
        )}
      </Load>
    </>
  );
}

function Student({ classId, studentId }: { classId: number; studentId: number }) {
  const view = useLoad(() => get<StudentTests>(`/api/institute/${classId}/students/${studentId}`), [classId, studentId]);
  useTitle(view.data?.student.name ?? "Student");
  return (
    <>
      <p>
        <Link className="linkbtn" to={`/account/class/${classId}`}>
          Back to the class
        </Link>
      </p>
      <Load from={view} rows={4}>
        {({ institute, student, tests }) => (
          <>
            <header className="head">
              <h1>{student.name}</h1>
              <p className="lead">
                {institute.name}
                {tests.length > 0 && `. ${plural(tests.length, "finished mock test")}, the newest first.`}
              </p>
            </header>
            {tests.length ? (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">Test</th>
                      <th scope="col" className="num">Score</th>
                      <th scope="col" className="num">Share</th>
                      <th scope="col">Day</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tests.map((row, place) => (
                      <tr key={place}>
                        <td className="table__main">
                          {row.test}
                          <small className="winner__more">{row.exam}</small>
                        </td>
                        <td className="num">
                          {marks(row.score)} of {marks(row.max)}
                        </td>
                        <td className="num">{share(row.percent)}</td>
                        <td className="classcard__when">{fullDate(row.at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty title="No mock test finished yet.">Each test this student hands in appears here with its score.</Empty>
            )}
          </>
        )}
      </Load>
    </>
  );
}
