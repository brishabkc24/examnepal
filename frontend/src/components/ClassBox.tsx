/**
 * The class box on the Account page. A coaching centre that has paid gives its students a
 * code: typing it here seats them in the class, and every mock test is free while the class
 * lasts. Someone who teaches a class finds the way to its page here.
 */

import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";

import { api, get, messageOf } from "../lib/api";
import { fullDate, plural } from "../lib/format";
import { useLoad } from "../lib/hooks";
import type { MyClasses } from "../lib/types";
import { GoIcon } from "./Motion";

type Joined = { member: MyClasses["member"]; left: string | null };

/** `onChanged` is told when the person joins or leaves a class, so what a test costs them is read again. */
export function ClassBox({ onChanged }: { onChanged: () => void }) {
  const classes = useLoad(() => get<MyClasses>("/api/institute"), []);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false); // "Leave the class" was tapped: ask once more
  const [note, setNote] = useState<{ text: string; error: boolean }>();

  const done = (text: string) => {
    setNote({ text, error: false });
    classes.reload();
    onChanged();
  };

  const join = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setNote(undefined);
    try {
      const joined = await api<Joined>("POST", "/api/institute/join", { code });
      setCode("");
      const name = joined.member?.name ?? "the class";
      done(joined.left ? `You moved from ${joined.left} to ${name}.` : `You are in ${name}.`);
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(false);
    }
  };

  const leave = async () => {
    setBusy(true);
    setNote(undefined);
    try {
      const gone = await api<{ left: string | null }>("POST", "/api/institute/leave");
      done(gone.left ? `You left ${gone.left}.` : "You are not in a class.");
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(false);
      setAsking(false);
    }
  };

  if (!classes.data) return null;
  const { member, teaching } = classes.data;

  return (
    <>
      {teaching.length > 0 && (
        <section className="opens account__class">
          <h2>{teaching.length === 1 ? "The class you teach" : "The classes you teach"}</h2>
          <p>See who has joined and how they are doing in their mock tests.</p>
          <ul className="rows">
            {teaching.map((item) => (
              <li key={item.id}>
                <Link className="row" to={`/account/class/${item.id}`}>
                  <span className="row__title row__title--small">{item.name}</span>
                  <span className="row__text">
                    {item.used} of {plural(item.seats, "seat")} taken. {item.ended ? "Ended" : "Runs until"} {fullDate(item.ends_at - 1)}.
                  </span>
                  <span className="row__side">
                    <span className="examcard__go" aria-hidden="true">
                      <GoIcon />
                    </span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="opens account__class">
        <h2>{member ? "Your class" : "Join a class"}</h2>
        {member ? (
          <>
            <p className="pass pass--quiet" role="note">
              {member.ended
                ? `${member.name} ended on ${fullDate(member.ends_at - 1)}. Mock tests cost the usual price again.`
                : `You are in ${member.name}, with ${member.teacher}. Every mock test is free for you until ${fullDate(member.ends_at - 1)}.`}
            </p>
            <p className="ui muted">Your teacher sees your name and the scores of the mock tests you finish.</p>
            <p className={note?.error ? "help help--error" : "help"} role="status">
              {note?.text ?? ""}
            </p>
            {asking ? (
              <div className="head__actions">
                <span className="ui">Leave {member.name}?{!member.ended && " Mock tests will cost the usual price."}</span>
                <button type="button" className="btn btn--small" disabled={busy} aria-busy={busy} onClick={() => void leave()}>
                  Yes, leave
                </button>
                <button type="button" className="btn btn--quiet btn--small" disabled={busy} onClick={() => setAsking(false)}>
                  Stay
                </button>
              </div>
            ) : (
              <div className="head__actions">
                <button type="button" className="btn btn--quiet" onClick={() => setAsking(true)}>
                  Leave the class
                </button>
              </div>
            )}
          </>
        ) : (
          <>
            <p>If your coaching centre gave you a class code, type it here. Every mock test is free while you are in the class.</p>
            <form className="form" onSubmit={(event) => void join(event)} noValidate>
              <div className="field">
                <label htmlFor="class-code">Class code</label>
                <input
                  className="input classcode"
                  id="class-code"
                  name="code"
                  type="text"
                  autoComplete="off"
                  autoCapitalize="characters"
                  spellCheck={false}
                  maxLength={20}
                  required
                  aria-describedby="class-help"
                  aria-invalid={note?.error ? "true" : undefined}
                  value={code}
                  onChange={(event) => setCode(event.target.value)}
                />
                <p className={note?.error ? "help help--error" : "help"} id="class-help" role={note?.error ? "alert" : "status"}>
                  {note?.text ?? "Eight letters and numbers. Your teacher will see your name and your mock test scores."}
                </p>
              </div>
              <div>
                <button type="submit" className="btn" disabled={busy || !code.trim()} aria-busy={busy}>
                  Join the class
                </button>
              </div>
            </form>
          </>
        )}
      </section>
    </>
  );
}
