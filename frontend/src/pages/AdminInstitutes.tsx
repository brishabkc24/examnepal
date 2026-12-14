/**
 * The admin's institutes. A coaching centre pays once; the admin makes its institute here
 * (its name, the teacher's account, the seats it bought and its last day), and its students
 * join with the code. Every mock test is free for them until the last day has passed.
 */

import { useState } from "react";
import type { FormEvent } from "react";

import { Empty, Load } from "../components/States";
import { admin, messageOf } from "../lib/api";
import { fullDate } from "../lib/format";
import { useLoad } from "../lib/hooks";
import type { AdminInstitute } from "../lib/types";

type Listed = { institutes: AdminInstitute[]; total: number };
type Changed = { institute: AdminInstitute };
type Note = { text: string; error: boolean };

/** Today as a date field wants it: "2026-12-14". */
const today = () => new Date().toLocaleDateString("en-CA");

export function Institutes() {
  const [round, setRound] = useState(0);
  const list = useLoad(() => admin<Listed>("GET", "/institutes"), [round]);
  const [editing, setEditing] = useState<AdminInstitute>();
  const [asking, setAsking] = useState<string>(); // "<id> close" or "<id> code": the step that asks once more
  const [busy, setBusy] = useState<string>();
  const [note, setNote] = useState<Note>();

  const act = async (institute: AdminInstitute, what: "close" | "code") => {
    setBusy(`${institute.id} ${what}`);
    setNote(undefined);
    try {
      const done = await admin<Changed>("POST", `/institutes/${institute.id}/${what}`);
      setNote({
        text:
          what === "close"
            ? `Closed ${institute.name}. Its students now pay for mock tests as everyone else does.`
            : `${institute.name} has a new join code, ${done.institute.code}. The old one no longer works.`,
        error: false,
      });
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(undefined);
      setAsking(undefined);
      setRound((n) => n + 1);
    }
  };

  const saved = (text: string) => {
    setEditing(undefined);
    setNote({ text, error: false });
    setRound((n) => n + 1);
  };

  if (editing) return <InstituteForm institute={editing} onSaved={saved} onCancel={() => setEditing(undefined)} />;

  return (
    <>
      <InstituteForm onSaved={saved} onCancel={() => setEditing(undefined)} />
      <p className={note?.error ? "help help--error request__said" : "help request__said"} role="status">
        {note?.text ?? ""}
      </p>
      <Load from={list} rows={4}>
        {(data) =>
          data.institutes.length ? (
            <>
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">Institute</th>
                      <th scope="col" className="num">Seats</th>
                      <th scope="col">Last day</th>
                      <th scope="col">Join code</th>
                      <th scope="col">Change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.institutes.map((institute) => (
                      <tr key={institute.id}>
                        <td className="table__main">
                          {institute.name}
                          <small className="winner__more">Teacher: {institute.teacher.name}</small>
                          <small className="winner__more request__email">{institute.teacher.email}</small>
                        </td>
                        <td className="num">
                          {institute.used} of {institute.seats}
                        </td>
                        <td className="classcard__when">
                          {fullDate(institute.ends_at - 1)}
                          {institute.ended && <small className="winner__more">Ended</small>}
                        </td>
                        <td>
                          <span className="inline">
                            <span className="classcode">{institute.code}</span>
                            {asking === `${institute.id} code` ? (
                              <>
                                <button type="button" className="btn btn--small" disabled={!!busy} aria-busy={busy === `${institute.id} code`} onClick={() => void act(institute, "code")}>
                                  Yes, replace
                                </button>
                                <button type="button" className="linkbtn" disabled={!!busy} onClick={() => setAsking(undefined)}>
                                  Keep
                                </button>
                              </>
                            ) : (
                              <button type="button" className="linkbtn" disabled={!!busy} onClick={() => setAsking(`${institute.id} code`)}>
                                New code
                              </button>
                            )}
                          </span>
                        </td>
                        <td>
                          {asking === `${institute.id} close` ? (
                            <span className="inline">
                              <button type="button" className="btn btn--small" disabled={!!busy} aria-busy={busy === `${institute.id} close`} onClick={() => void act(institute, "close")}>
                                Yes, close
                              </button>
                              <button type="button" className="linkbtn" disabled={!!busy} onClick={() => setAsking(undefined)}>
                                Keep open
                              </button>
                            </span>
                          ) : (
                            <span className="inline">
                              <button type="button" className="linkbtn" disabled={!!busy} onClick={() => setEditing(institute)}>
                                Seats and last day
                              </button>
                              {!institute.ended && (
                                <button type="button" className="linkbtn" disabled={!!busy} onClick={() => setAsking(`${institute.id} close`)}>
                                  Close now
                                </button>
                              )}
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {data.total > data.institutes.length && (
                <p className="ui muted">
                  Showing the newest {data.institutes.length} of {data.total}.
                </p>
              )}
            </>
          ) : (
            <Empty title="No institutes yet.">When a coaching centre pays for its class, add it above and give its teacher the join code.</Empty>
          )
        }
      </Load>
    </>
  );
}

type FormProps = { institute?: AdminInstitute; onSaved: (text: string) => void; onCancel: () => void };

/** Adds an institute, or changes the seats and the last day of the one given. */
function InstituteForm({ institute, onSaved, onCancel }: FormProps) {
  const [name, setName] = useState("");
  const [teacher, setTeacher] = useState("");
  const [seats, setSeats] = useState(institute ? String(institute.seats) : "30");
  const [lastDay, setLastDay] = useState(institute && !institute.ended ? institute.last_day : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      if (institute) {
        const done = await admin<Changed>("PATCH", `/institutes/${institute.id}`, { seats: Number(seats), last_day: lastDay });
        onSaved(`${done.institute.name} now has ${done.institute.seats} seats and runs until ${fullDate(done.institute.ends_at - 1)}.`);
        return;
      }
      const done = await admin<Changed>("POST", "/institutes", { name, teacher, seats: Number(seats), last_day: lastDay });
      onSaved(
        `Added ${done.institute.name}. Its join code is ${done.institute.code}: ${done.institute.teacher.name} gives it to the students and finds the class on their Account page.`,
      );
      setName("");
      setTeacher("");
      setLastDay("");
    } catch (problem) {
      setError(messageOf(problem));
    } finally {
      setBusy(false);
    }
  };

  const ready = Number(seats) >= 1 && lastDay !== "" && (institute !== undefined || (name.trim() !== "" && teacher.trim() !== ""));
  return (
    <form className="admin-form admin-card" onSubmit={(event) => void submit(event)} noValidate>
      <h2>{institute ? `Change ${institute.name}` : "Add an institute"}</h2>
      <p>
        {institute
          ? "Give it more seats or a later last day when the centre pays again. A later last day opens a closed institute again."
          : "For a coaching centre that has paid for its class. Its students join with a code and sit every mock test free until the last day has passed."}
      </p>
      {!institute && (
        <div className="pair">
          <div className="field">
            <label htmlFor="institute-name">Institute’s name</label>
            <input className="input" id="institute-name" name="name" type="text" autoComplete="off" maxLength={80} required value={name} onChange={(event) => setName(event.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="institute-teacher">Teacher’s account email</label>
            <input className="input" id="institute-teacher" name="teacher" type="email" inputMode="email" autoComplete="off" required value={teacher} onChange={(event) => setTeacher(event.target.value)} />
          </div>
        </div>
      )}
      <div className="pair">
        <div className="field">
          <label htmlFor="institute-seats">Seats (students)</label>
          <input className="input" id="institute-seats" name="seats" type="number" inputMode="numeric" min={1} max={1000} required value={seats} onChange={(event) => setSeats(event.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="institute-last-day">Last day of access</label>
          <input className="input" id="institute-last-day" name="last_day" type="date" min={today()} required value={lastDay} onChange={(event) => setLastDay(event.target.value)} />
        </div>
      </div>
      <p className={error ? "help help--error" : "help"} role={error ? "alert" : "status"}>
        {error ?? (institute ? "" : "The teacher must already have an account on this site.")}
      </p>
      <div className="head__actions">
        <button type="submit" className="btn" disabled={busy || !ready} aria-busy={busy}>
          {institute ? "Save the changes" : "Add the institute"}
        </button>
        {institute && (
          <button type="button" className="btn btn--quiet" onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
