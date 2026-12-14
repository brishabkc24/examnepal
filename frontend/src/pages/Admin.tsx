/**
 * The admin page: the numbers, the people asking for an account, the question bank, the
 * questions people have reported, and two ways to add to the bank (one question in a form,
 * or many pasted in the format of the seed files). It exists only when the server has an
 * admin password set.
 */

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { PasswordInput } from "../components/PasswordInput";
import { Rich, withoutFigures } from "../components/Rich";
import { Empty, ErrorNote, Load } from "../components/States";
import { admin, adminLogIn, adminLogOut, adminSignedIn, adminStatus, messageOf } from "../lib/api";
import { LETTERS, REPORT_REASONS, dayMonth, percent, plural } from "../lib/format";
import { useLoad, useTitle } from "../lib/hooks";
import type { AccountRequest, AdminOverview, AdminQuestion, FreeAccessHolder, ReportedQuestion, Winner } from "../lib/types";
import { Institutes } from "./AdminInstitutes";

type TrackInfo = AdminOverview["tracks"][number];
const VIEWS = [
  { key: "overview", label: "Overview" },
  { key: "accounts", label: "Accounts" },
  { key: "institutes", label: "Institutes" },
  { key: "questions", label: "Questions" },
  { key: "reports", label: "Reports" },
  { key: "add", label: "Add one" },
  { key: "import", label: "Add many" },
];

export function Admin() {
  const status = useLoad(adminStatus, []);
  const [signedIn, setSignedIn] = useState(adminSignedIn());
  useTitle("Admin");
  return (
    <>
      <header className="head">
        <h1>Admin</h1>
      </header>
      <Load from={status} rows={3}>
        {({ enabled, username }) =>
          !enabled ? (
            <Empty title="The admin page is switched off.">
              Set EXAMAPP_ADMIN_PASSWORD on the server to twelve characters or more, then restart it.
            </Empty>
          ) : signedIn ? (
            <Desk onSignedOut={() => setSignedIn(false)} />
          ) : (
            <SignIn withName={username} onSignedIn={() => setSignedIn(true)} />
          )
        }
      </Load>
    </>
  );
}

function SignIn({ withName, onSignedIn }: { withName: boolean; onSignedIn: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await adminLogIn(username, password);
      onSignedIn();
    } catch (problem) {
      setError(messageOf(problem));
      setBusy(false);
    }
  };
  return (
    <form className="form admin-card" onSubmit={(event) => void submit(event)} noValidate>
      {withName && (
        <div className="field">
          <label htmlFor="admin-username">Admin username</label>
          <input
            className="input"
            id="admin-username"
            name="username"
            type="text"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            required
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
        </div>
      )}
      <div className="field">
        <label htmlFor="admin-password">Admin password</label>
        <PasswordInput
          id="admin-password"
          name="password"
          autoComplete="current-password"
          required
          aria-describedby="admin-help"
          aria-invalid={error ? "true" : undefined}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <p className={error ? "help help--error" : "help"} id="admin-help" role={error ? "alert" : undefined}>
          {error ?? ""}
        </p>
      </div>
      <div>
        <button type="submit" className="btn" disabled={busy} aria-busy={busy}>
          Sign in
        </button>
      </div>
    </form>
  );
}

function Desk({ onSignedOut }: { onSignedOut: () => void }) {
  const [search] = useSearchParams();
  const view = VIEWS.some((item) => item.key === search.get("view")) ? (search.get("view") as string) : "overview";
  const overview = useLoad(() => admin<AdminOverview>("GET", "/overview"), [view === "overview"]);

  useEffect(() => {
    if (overview.error && !adminSignedIn()) onSignedOut(); // the pass ran out
  }, [overview.error, onSignedOut]);

  // What is waiting for the admin, shown as a count on its tab.
  const waiting: Record<string, number | undefined> = {
    accounts: overview.data?.approval.waiting,
    reports: overview.data?.reports.waiting,
  };

  return (
    <>
      <nav className="tabs" aria-label="Admin sections">
        {VIEWS.map((item) => (
          <Link key={item.key} to={item.key === "overview" ? "?" : `?view=${item.key}`} aria-current={view === item.key ? "page" : undefined}>
            {item.label}
            {(waiting[item.key] ?? 0) > 0 && ` (${waiting[item.key]})`}
          </Link>
        ))}
      </nav>
      <Load from={overview} rows={5}>
        {(data) =>
          view === "accounts" ? (
            <Accounts on={data.approval.on} onDecided={overview.reload} />
          ) : view === "institutes" ? (
            <Institutes />
          ) : view === "questions" ? (
            <Questions tracks={data.tracks} />
          ) : view === "reports" ? (
            <Reports tracks={data.tracks} onDealt={overview.reload} />
          ) : view === "add" ? (
            <QuestionForm tracks={data.tracks} />
          ) : view === "import" ? (
            <Import tracks={data.tracks} />
          ) : (
            <Overview data={data} />
          )
        }
      </Load>
      <section className="opens">
        <div className="head__actions">
          <button
            type="button"
            className="btn btn--quiet"
            onClick={() => {
              adminLogOut();
              onSignedOut();
            }}
          >
            Sign out of admin
          </button>
        </div>
      </section>
    </>
  );
}

type Requests = { waiting: AccountRequest[]; turned_down: AccountRequest[]; waiting_total: number };

/** The people asking for an account, and the switch that lets new accounts in without asking. */
function Accounts({ on, onDecided }: { on: boolean; onDecided: () => void }) {
  const [round, setRound] = useState(0);
  const list = useLoad(() => admin<Requests>("GET", "/requests"), [round]);
  const [deciding, setDeciding] = useState<number>();
  const [switching, setSwitching] = useState(false);
  const [note, setNote] = useState<{ text: string; error: boolean }>();

  const decide = async (asked: AccountRequest, verdict: "approve" | "reject") => {
    setDeciding(asked.id);
    setNote(undefined);
    try {
      await admin("POST", `/requests/${asked.id}/${verdict}`);
      setNote({
        text: verdict === "approve" ? `${asked.name} (${asked.email}) now has an account and can log in.` : `Turned down ${asked.name} (${asked.email}).`,
        error: false,
      });
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setDeciding(undefined);
      setRound((n) => n + 1);
      onDecided(); // the count on the tab
    }
  };

  /** Auto-accept on is approval off, and the other way round. */
  const setAuto = async (auto: boolean) => {
    setSwitching(true);
    setNote(undefined);
    try {
      await admin("POST", "/approval", { on: !auto });
      setNote({
        text: auto ? "New accounts are now accepted automatically." : "New accounts now wait for your approval.",
        error: false,
      });
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setSwitching(false);
      onDecided(); // reads the switch again from the server
    }
  };

  const table = (rows: AccountRequest[], turnedDown: boolean) => (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Email</th>
            <th>{turnedDown ? "Turned down" : "Asked"}</th>
            <th>Decide</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((asked) => (
            <tr key={asked.id}>
              <td className="table__main">{asked.name}</td>
              <td className="request__email">{asked.email}</td>
              <td>{dayMonth(turnedDown && asked.decided_at ? asked.decided_at : asked.asked_at)}</td>
              <td>
                <span className="inline">
                  <button type="button" className="btn btn--small" disabled={deciding !== undefined} aria-busy={deciding === asked.id} onClick={() => void decide(asked, "approve")}>
                    {turnedDown ? "Approve after all" : "Approve"}
                  </button>
                  {!turnedDown && (
                    <button type="button" className="linkbtn" disabled={deciding !== undefined} onClick={() => void decide(asked, "reject")}>
                      Turn down
                    </button>
                  )}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );

  return (
    <>
      <div className="admin-card switchrow">
        <div>
          <h2 id="auto-accept">Accept new accounts automatically</h2>
          <p>
            {on
              ? "Off: each sign-up waits below until you approve it."
              : "On: anyone who signs up gets their account at once, without waiting for you."}
          </p>
        </div>
        <button
          type="button"
          className="switch"
          role="switch"
          aria-checked={!on}
          aria-labelledby="auto-accept"
          disabled={switching}
          onClick={() => void setAuto(on)}
        >
          <span className="switch__knob" />
        </button>
      </div>
      <p className={note?.error ? "help help--error request__said" : "help request__said"} role="status">
        {note?.text ?? ""}
      </p>
      <Load from={list} rows={4}>
        {(data) => (
          <>
            <section className="opens">
              <h2>Waiting for you</h2>
              {data.waiting.length ? (
                <>
                  {table(data.waiting, false)}
                  {data.waiting_total > data.waiting.length && (
                    <p className="ui muted">Showing the {data.waiting.length} who have waited longest, of {data.waiting_total}.</p>
                  )}
                </>
              ) : (
                <Empty title="Nobody is waiting.">{on ? "A new sign-up appears here for you to approve." : "New accounts are accepted automatically."}</Empty>
              )}
            </section>
            {data.turned_down.length > 0 && (
              <section className="opens">
                <h2>Turned down</h2>
                {table(data.turned_down, true)}
              </section>
            )}
          </>
        )}
      </Load>
    </>
  );
}

/** A leader in a table cell: who, how to reach them, and the paper that put them there. */
function leader(who: Winner | null) {
  if (!who) return <span className="muted">Nobody yet</span>;
  return (
    <>
      {who.name}
      <small className="winner__more request__email">{who.email}</small>
      <small className="winner__more">
        {percent(who.score, who.max)} in {who.test}
      </small>
    </>
  );
}

function Overview({ data }: { data: AdminOverview }) {
  const scored = data.tracks.filter((track) => track.scorers.tests.length > 0);
  return (
    <>
      {data.approval.waiting > 0 && (
        <p className="pass request__note" role="status">
          <span className="pass__title">{plural(data.approval.waiting, "account")} waiting for your approval</span>
          <span className="pass__text">
            <Link to="?view=accounts">Open Accounts</Link> to approve or turn them down.
          </span>
        </p>
      )}
      {data.reports.waiting > 0 && (
        <p className="pass request__note" role="status">
          <span className="pass__title">{plural(data.reports.waiting, "reported question")} waiting for you</span>
          <span className="pass__text">
            <Link to="?view=reports">Open Reports</Link> to fix, hide or pass each one.
          </span>
        </p>
      )}
      <dl className="stats stats--four">
        <div>
          <dt>People</dt>
          <dd>{data.people.total}</dd>
        </div>
        <div>
          <dt>With an account</dt>
          <dd>{data.people.accounts}</dd>
        </div>
        <div>
          <dt>Here in the last day</dt>
          <dd>{data.people.active_today}</dd>
        </div>
        <div>
          <dt>Answers given</dt>
          <dd>{data.answers}</dd>
        </div>
      </dl>
      <section className="opens">
        <h2>Mock test wallet</h2>
        <dl className="stats stats--four">
          <div>
            <dt>Free tests used</dt>
            <dd>{data.billing.free_used}</dd>
          </div>
          <div>
            <dt>Paid tests used</dt>
            <dd>{data.billing.paid_used}</dd>
          </div>
          <div>
            <dt>Paid tests waiting</dt>
            <dd>{data.billing.unused}</dd>
          </div>
          <div>
            <dt>Rupees taken online</dt>
            <dd>{data.billing.rupees}</dd>
          </div>
          <div>
            <dt>Tests given for invites</dt>
            <dd>{data.referral.tests}</dd>
          </div>
        </dl>
        <FreeForAll start={data.free_for_all} />
        <GiveTests />
        <FreeAccess />
      </section>
      {scored.length > 0 && (
        <section className="opens">
          <h2>Best scorers</h2>
          <p>Only full mock tests count. The week’s best scorer in each exam is given free mock tests automatically when the week ends on Saturday night, if their paper reached the minimum score.</p>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Exam</th>
                  <th>Leading this week</th>
                  <th>Won last week</th>
                </tr>
              </thead>
              <tbody>
                {scored.map((track) => (
                  <tr key={track.slug}>
                    <td className="table__main">{track.name}</td>
                    <td>{leader(track.scorers.this_week)}</td>
                    <td>
                      {leader(track.scorers.last_week)}
                      {track.scorers.last_week && (
                        <small className="winner__more">
                          {track.scorers.last_week.prize
                            ? `Free pass until ${dayMonth(track.scorers.pass_until - 1)}`
                            : `Under ${track.scorers.prize_min_percent}%: no free pass`}
                        </small>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {data.tracks.map((track) => (
        <section className="opens" key={track.slug}>
          <h2>{track.name}</h2>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Subject</th>
                  <th className="num">Questions</th>
                  <th className="num">Cards</th>
                  <th className="num">Hidden</th>
                </tr>
              </thead>
              <tbody>
                {track.subjects.map((subject) => (
                  <tr key={subject.slug}>
                    <td className="table__main">{subject.name}</td>
                    <td className="num">{subject.mcq}</td>
                    <td className="num">{subject.qa}</td>
                    <td className="num">{subject.hidden}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="rows">
            {track.tests.map((test) => (
              <li key={test.slug}>
                <div className="row">
                  <span className="row__title row__title--small">{test.name}</span>
                  <span className="row__text">
                    {test.ready
                      ? "Open to students."
                      : `Hidden from students until there are enough questions: ${test.short
                          .map((gap) => `${gap.subject} has ${gap.have} of ${gap.need}`)
                          .join(", ")}.`}
                  </span>
                  <span className="row__side">{test.ready ? "Ready" : "Short"}</span>
                </div>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}

/** The admin's switch that makes every mock test free for every account, until it is turned off again. */
function FreeForAll({ start }: { start: boolean }) {
  const [on, setOn] = useState(start);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; error: boolean }>();

  const flip = async () => {
    setBusy(true);
    setNote(undefined);
    try {
      const done = await admin<{ on: boolean }>("POST", "/free-for-all", { on: !on });
      setOn(done.on);
      setNote({
        text: done.on ? "Mock tests are now free for every account." : "Mock tests cost the usual price again. Nobody lost a test they held.",
        error: false,
      });
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="admin-card switchrow freeforall">
        <div>
          <h2 id="free-for-all">Mock tests free for everyone</h2>
          <p>
            {on
              ? "On: every account sits every mock test for nothing. Wallets are not touched. A guest still has to create an account."
              : "Off: each account gets its free tests, then pays the price for each test."}
          </p>
        </div>
        <button type="button" className="switch" role="switch" aria-checked={on} aria-labelledby="free-for-all" disabled={busy} onClick={() => void flip()}>
          <span className="switch__knob" />
        </button>
      </div>
      <p className={note?.error ? "help help--error request__said" : "help request__said"} role="status">
        {note?.text ?? ""}
      </p>
    </>
  );
}

/** For someone who paid by hand, or is owed a test: adds paid tests to their account. */
function GiveTests() {
  const [email, setEmail] = useState("");
  const [tests, setTests] = useState("1");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; error: boolean }>();

  const give = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setNote(undefined);
    try {
      const done = await admin<{ name: string; email: string; given: number; allowance: { credits: number } }>("POST", "/grant", {
        email,
        tests: Number(tests),
      });
      setNote({ text: `Gave ${done.given} to ${done.name} (${done.email}). They now hold ${done.allowance.credits}.`, error: false });
      setEmail("");
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="form admin-card" onSubmit={(event) => void give(event)} noValidate>
      <h3>Give tests to an account</h3>
      <div className="field">
        <label htmlFor="grant-email">Their email</label>
        <input className="input" id="grant-email" type="email" inputMode="email" autoComplete="off" required value={email} onChange={(event) => setEmail(event.target.value)} />
      </div>
      <div className="field">
        <label htmlFor="grant-tests">How many tests</label>
        <input className="input" id="grant-tests" type="number" inputMode="numeric" min={1} max={1000} required value={tests} onChange={(event) => setTests(event.target.value)} />
        <p className={note?.error ? "help help--error" : "help"} role="status">
          {note?.text ?? ""}
        </p>
      </div>
      <div>
        <button type="submit" className="btn" disabled={busy || !email || !(Number(tests) >= 1)} aria-busy={busy}>
          Give tests
        </button>
      </div>
    </form>
  );
}

/** The admin's permission: an account that holds it sits every mock test of every exam for
 *  nothing, as many as they like, until it is taken away. */
function FreeAccess() {
  const [round, setRound] = useState(0);
  const list = useLoad(() => admin<{ people: FreeAccessHolder[] }>("GET", "/free-access"), [round]);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState<string>();
  const [note, setNote] = useState<{ text: string; error: boolean }>();

  const set = async (who: string, on: boolean) => {
    setBusy(on ? "give" : who);
    setNote(undefined);
    try {
      const done = await admin<{ name: string; email: string }>("POST", "/free-access", { email: who, on });
      setNote({
        text: on
          ? `${done.name} (${done.email}) can now sit every mock test for free, as many as they like.`
          : `Took free access away from ${done.name} (${done.email}). Their tests cost the usual price again.`,
        error: false,
      });
      if (on) setEmail("");
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(undefined);
      setRound((n) => n + 1);
    }
  };

  const people = list.data?.people ?? [];
  return (
    <div className="admin-card freeaccess">
      <form
        className="form"
        onSubmit={(event) => {
          event.preventDefault();
          void set(email, true);
        }}
        noValidate
      >
        <h3>Free access to every test</h3>
        <p>An account with free access sits every mock test of every exam for nothing, as many as they like, until you take it away.</p>
        <div className="field">
          <label htmlFor="free-email">Their email</label>
          <input className="input" id="free-email" type="email" inputMode="email" autoComplete="off" required value={email} onChange={(event) => setEmail(event.target.value)} />
          <p className={note?.error ? "help help--error" : "help"} role="status">
            {note?.text ?? ""}
          </p>
        </div>
        <div>
          <button type="submit" className="btn" disabled={!!busy || !email} aria-busy={busy === "give"}>
            Give free access
          </button>
        </div>
      </form>
      {people.length > 0 && (
        <div className="table-wrap freeaccess__list">
          <table className="table">
            <caption>{plural(people.length, "account")} with free access</caption>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Email</th>
                <th scope="col">Since</th>
                <th scope="col">
                  <span className="visually-hidden">Take away</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {people.map((who) => (
                <tr key={who.email}>
                  <td className="table__main">{who.name}</td>
                  <td className="freeaccess__email">{who.email}</td>
                  <td>{dayMonth(who.since)}</td>
                  <td>
                    <button type="button" className="btn btn--quiet btn--small" disabled={!!busy} aria-busy={busy === who.email} onClick={() => void set(who.email, false)}>
                      Take away
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

type Reported = { questions: ReportedQuestion[]; total: number };
const REASON_LABELS: Record<string, string> = Object.fromEntries(REPORT_REASONS.map((item) => [item.key, item.label]));

/** The questions people have reported, the most reported first. Each one is dealt with in
 *  one of three ways: fix it, hide it, or say nothing is wrong. Any of them takes it off the list. */
function Reports({ tracks, onDealt }: { tracks: TrackInfo[]; onDealt: () => void }) {
  const [round, setRound] = useState(0);
  const list = useLoad(() => admin<Reported>("GET", "/reports"), [round]);
  const [editing, setEditing] = useState<ReportedQuestion>();
  const [busy, setBusy] = useState<string>();
  const [note, setNote] = useState<{ text: string; error: boolean }>();

  const deal = async (question: ReportedQuestion, how: "fixed" | "hide" | "pass") => {
    setBusy(`${question.id} ${how}`);
    setNote(undefined);
    try {
      if (how === "hide") await admin("DELETE", `/questions/${question.id}`);
      else await admin("POST", `/reports/${question.id}/close`);
      setNote({
        text:
          how === "fixed"
            ? "Saved the question and closed the reports on it."
            : how === "hide"
              ? "Hidden. Students no longer get this question, and the reports on it are closed."
              : "Closed the reports. The question stays as it is.",
        error: false,
      });
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(undefined);
      setRound((n) => n + 1);
      onDealt(); // the count on the tab
    }
  };

  if (editing) {
    return (
      <QuestionForm
        tracks={tracks}
        fixedTrack={editing.track}
        question={editing}
        onDone={() => {
          setEditing(undefined);
          void deal(editing, "fixed"); // a saved fix is the answer to the reports
        }}
        onCancel={() => setEditing(undefined)}
      />
    );
  }

  return (
    <>
      <p className={note?.error ? "help help--error request__said" : "help request__said"} role="status">
        {note?.text ?? ""}
      </p>
      <Load from={list} rows={4}>
        {(data) =>
          data.questions.length ? (
            <>
              {data.total > data.questions.length && (
                <p className="ui muted">
                  Showing the {data.questions.length} most reported, of {data.total}.
                </p>
              )}
              <ol className="reported">
                {data.questions.map((question) => {
                  const lang = question.lang === "ne" ? "ne" : undefined;
                  return (
                    <li key={question.id} className="admin-card">
                      <div className="reported__head">
                        <small className="muted">
                          {[question.exam, question.subject_name, question.topic].filter(Boolean).join(", ")}
                          {!question.active && ", hidden"}
                        </small>
                        <span className="tag">{plural(question.count, "report")}</span>
                      </div>
                      <p className="reported__text" lang={lang}>
                        <Rich text={question.text} />
                      </p>
                      {question.kind === "mcq" && (
                        <ol className="reported__options" lang={lang}>
                          {question.options.map((option, place) => (
                            <li key={place} className={place === question.answer ? "is-right" : undefined}>
                              <b lang="en">{LETTERS[place]}</b>
                              <span>
                                <Rich text={option} />
                              </span>
                              {place === question.answer && <small lang="en">Marked right</small>}
                            </li>
                          ))}
                        </ol>
                      )}
                      {question.explanation && (
                        <div className="well">
                          <h3>{question.kind === "mcq" ? "Explanation" : "Model answer"}</h3>
                          <p lang={lang}>
                            <Rich text={question.explanation} />
                          </p>
                        </div>
                      )}
                      <div className="table-wrap">
                        <table className="table">
                          <caption className="visually-hidden">What people said about this question</caption>
                          <thead>
                            <tr>
                              <th scope="col">Reason</th>
                              <th scope="col">Note</th>
                              <th scope="col">When</th>
                            </tr>
                          </thead>
                          <tbody>
                            {question.reports.map((said, place) => (
                              <tr key={place}>
                                <td>{REASON_LABELS[said.reason] ?? said.reason}</td>
                                <td className="reported__note">{said.note || <span className="muted">No note</span>}</td>
                                <td>{dayMonth(said.at)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {question.count > question.reports.length && (
                        <p className="ui muted">
                          Showing the latest {question.reports.length} of {question.count} reports.
                        </p>
                      )}
                      <div className="head__actions">
                        <button type="button" className="btn btn--small" disabled={busy !== undefined} onClick={() => setEditing(question)}>
                          Edit question
                        </button>
                        <button
                          type="button"
                          className="btn btn--quiet btn--small"
                          disabled={busy !== undefined}
                          aria-busy={busy === `${question.id} hide`}
                          onClick={() => void deal(question, "hide")}
                        >
                          Hide question
                        </button>
                        <button
                          type="button"
                          className="btn btn--quiet btn--small"
                          disabled={busy !== undefined}
                          aria-busy={busy === `${question.id} pass`}
                          onClick={() => void deal(question, "pass")}
                        >
                          Nothing wrong
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ol>
            </>
          ) : (
            <Empty title="No reports waiting.">A question a student reports appears here for you to fix, hide or pass.</Empty>
          )
        }
      </Load>
    </>
  );
}

function TrackSelect({ tracks, value, onChange }: { tracks: TrackInfo[]; value: string; onChange: (slug: string) => void }) {
  return (
    <div className="field">
      <label htmlFor="admin-track">Exam</label>
      <select className="input" id="admin-track" name="track" value={value} onChange={(event) => onChange(event.target.value)}>
        {tracks.map((track) => (
          <option key={track.slug} value={track.slug}>
            {track.name}
          </option>
        ))}
      </select>
    </div>
  );
}

function Questions({ tracks }: { tracks: TrackInfo[] }) {
  const [search, setSearch] = useSearchParams();
  const track = tracks.find((item) => item.slug === search.get("track")) ?? tracks[0];
  const subject = search.get("subject") ?? "";
  const show = search.get("show") ?? "live";
  const q = search.get("q") ?? "";
  const page = Number(search.get("page") ?? "1") || 1;
  const [typed, setTyped] = useState(q);
  const [editing, setEditing] = useState<AdminQuestion>();
  const [round, setRound] = useState(0);
  const [error, setError] = useState<string>();

  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(search);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    if (!("page" in changes)) next.delete("page");
    setSearch(next, { replace: true });
  };

  const list = useLoad(() => {
    const query = new URLSearchParams({ track: track.slug, show, page: String(page) });
    if (subject) query.set("subject", subject);
    if (q) query.set("q", q);
    return admin<{ total: number; page: number; pages: number; questions: AdminQuestion[] }>("GET", `/questions?${query}`);
  }, [track.slug, subject, show, q, page, round]);

  const flip = async (question: AdminQuestion) => {
    setError(undefined);
    try {
      await admin(question.active ? "DELETE" : "POST", question.active ? `/questions/${question.id}` : `/questions/${question.id}/restore`);
      setRound((n) => n + 1);
    } catch (problem) {
      setError(messageOf(problem));
    }
  };

  if (editing) {
    return (
      <QuestionForm
        tracks={tracks}
        fixedTrack={track.slug}
        question={editing}
        onDone={() => {
          setEditing(undefined);
          setRound((n) => n + 1);
        }}
      />
    );
  }

  return (
    <>
      <form
        className="inline opens admin-card"
        onSubmit={(event) => {
          event.preventDefault();
          set({ q: typed.trim() });
        }}
      >
        <TrackSelect tracks={tracks} value={track.slug} onChange={(slug) => set({ track: slug, subject: "" })} />
        <div className="field">
          <label htmlFor="admin-subject">Subject</label>
          <select className="input" id="admin-subject" name="subject" value={subject} onChange={(event) => set({ subject: event.target.value })}>
            <option value="">All subjects</option>
            {track.subjects.map((item) => (
              <option key={item.slug} value={item.slug}>
                {item.name}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="admin-show">Show</label>
          <select className="input" id="admin-show" name="show" value={show} onChange={(event) => set({ show: event.target.value })}>
            <option value="live">Live</option>
            <option value="hidden">Hidden</option>
            <option value="all">Both</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="admin-q">Words in the question</label>
          <input className="input" id="admin-q" name="q" type="search" autoComplete="off" value={typed} onChange={(event) => setTyped(event.target.value)} />
        </div>
        <button type="submit" className="btn btn--quiet">
          Search
        </button>
      </form>
      {error && <ErrorNote message={error} />}
      <Load from={list} rows={6}>
        {(data) =>
          data.questions.length ? (
            <>
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Question</th>
                      <th>Subject</th>
                      <th>Answer</th>
                      <th>Change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.questions.map((question) => (
                      <tr key={question.id}>
                        <td className="table__main" lang={question.lang === "ne" ? "ne" : undefined}>
                          <span className="clip">{withoutFigures(question.text)}</span>
                        </td>
                        <td>
                          {track.subjects.find((item) => item.slug === question.subject)?.name ?? question.subject}
                          {!question.active && (
                            <>
                              <br />
                              <small className="muted">Hidden</small>
                            </>
                          )}
                        </td>
                        <td>{question.kind === "mcq" && question.answer !== null ? LETTERS[question.answer] : "Card"}</td>
                        <td>
                          <span className="inline">
                            <button type="button" className="linkbtn" onClick={() => setEditing(question)}>
                              Edit
                            </button>
                            <button type="button" className="linkbtn" onClick={() => void flip(question)}>
                              {question.active ? "Hide" : "Bring back"}
                            </button>
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="pager">
                <button type="button" className="btn btn--quiet btn--small" disabled={data.page <= 1} onClick={() => set({ page: String(data.page - 1) })}>
                  Previous
                </button>
                <small>
                  Page {data.page} of {data.pages}, {plural(data.total, "question")}
                </small>
                <button type="button" className="btn btn--quiet btn--small" disabled={data.page >= data.pages} onClick={() => set({ page: String(data.page + 1) })}>
                  Next
                </button>
              </div>
            </>
          ) : (
            <Empty title="No questions match.">Change the exam, the subject or the words you searched for.</Empty>
          )
        }
      </Load>
    </>
  );
}

/** `onDone` is told when an edit is saved, and when it is given up unless `onCancel` is there to hear that. */
type FormProps = { tracks: TrackInfo[]; fixedTrack?: string; question?: AdminQuestion; onDone?: () => void; onCancel?: () => void };

function QuestionForm({ tracks, fixedTrack, question, onDone, onCancel }: FormProps) {
  const [trackSlug, setTrackSlug] = useState(fixedTrack ?? tracks[0]?.slug ?? "");
  const track = tracks.find((item) => item.slug === trackSlug) ?? tracks[0];
  const [subject, setSubject] = useState(question?.subject ?? track?.subjects[0]?.slug ?? "");
  const [kind, setKind] = useState<"mcq" | "qa">(question?.kind ?? "mcq");
  const [lang, setLang] = useState<"en" | "ne">(question?.lang ?? "en");
  const [difficulty, setDifficulty] = useState(question?.difficulty ?? 2);
  const [topic, setTopic] = useState(question?.topic ?? "");
  const [text, setText] = useState(question?.text ?? "");
  const [options, setOptions] = useState<string[]>(question?.options.length === 4 ? question.options : ["", "", "", ""]);
  const [answer, setAnswer] = useState(question?.answer ?? 0);
  const [explanation, setExplanation] = useState(question?.explanation ?? "");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; error: boolean }>();

  useEffect(() => {
    if (track && !track.subjects.some((item) => item.slug === subject)) setSubject(track.subjects[0]?.slug ?? "");
  }, [track, subject]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setNote(undefined);
    const body = {
      track: trackSlug,
      question: {
        subject,
        topic,
        kind,
        lang,
        difficulty,
        text,
        options: kind === "mcq" ? options : [],
        answer: kind === "mcq" ? answer : null,
        explanation,
      },
    };
    try {
      if (question) {
        await admin("PUT", `/questions/${question.id}`, body);
        onDone?.();
        return;
      }
      await admin("POST", "/questions", body);
      setNote({ text: "Added. The form is ready for the next one.", error: false });
      setText("");
      setOptions(["", "", "", ""]);
      setExplanation("");
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="admin-form admin-card opens" onSubmit={(event) => void submit(event)} noValidate>
      <h2>{question ? "Edit the question" : "Add one question"}</h2>
      <div className="pair">
        {fixedTrack ? null : <TrackSelect tracks={tracks} value={trackSlug} onChange={setTrackSlug} />}
        <div className="field">
          <label htmlFor="q-subject">Subject</label>
          <select className="input" id="q-subject" name="subject" value={subject} onChange={(event) => setSubject(event.target.value)}>
            {(track?.subjects ?? []).map((item) => (
              <option key={item.slug} value={item.slug}>
                {item.name}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="pair">
        <div className="field">
          <label htmlFor="q-kind">Kind</label>
          <select className="input" id="q-kind" name="kind" value={kind} onChange={(event) => setKind(event.target.value as "mcq" | "qa")}>
            <option value="mcq">Multiple choice</option>
            <option value="qa">Interview card</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="q-lang">Language</label>
          <select className="input" id="q-lang" name="lang" value={lang} onChange={(event) => setLang(event.target.value as "en" | "ne")}>
            <option value="en">English</option>
            <option value="ne">Nepali</option>
          </select>
        </div>
      </div>
      <div className="pair">
        <div className="field">
          <label htmlFor="q-topic">Topic</label>
          <input className="input" id="q-topic" name="topic" type="text" autoComplete="off" maxLength={80} value={topic} onChange={(event) => setTopic(event.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="q-difficulty">Difficulty</label>
          <select className="input" id="q-difficulty" name="difficulty" value={difficulty} onChange={(event) => setDifficulty(Number(event.target.value))}>
            <option value={1}>Easy</option>
            <option value={2}>Standard</option>
            <option value={3}>Hard</option>
          </select>
        </div>
      </div>
      <div className="field">
        <label htmlFor="q-text">Question</label>
        <textarea className="input" id="q-text" name="text" required lang={lang} value={text} onChange={(event) => setText(event.target.value)} />
        <p className="help">Put a formula between two dollar signs, as LaTeX.</p>
      </div>
      {kind === "mcq" && (
        <fieldset className="field">
          <legend>Options, and which one is right</legend>
          {options.map((option, place) => (
            <div className="inline" key={place}>
              <label htmlFor={`q-right-${place}`}>
                <input id={`q-right-${place}`} type="radio" name="answer" checked={answer === place} onChange={() => setAnswer(place)} /> {LETTERS[place]} is right
              </label>
              <div className="field">
                <label className="visually-hidden" htmlFor={`q-option-${place}`}>
                  Option {LETTERS[place]}
                </label>
                <input
                  className="input"
                  id={`q-option-${place}`}
                  name={`option-${place}`}
                  type="text"
                  autoComplete="off"
                  lang={lang}
                  value={option}
                  onChange={(event) => setOptions(options.map((old, at) => (at === place ? event.target.value : old)))}
                />
              </div>
            </div>
          ))}
        </fieldset>
      )}
      <div className="field">
        <label htmlFor="q-explanation">{kind === "mcq" ? "Explanation" : "Model answer"}</label>
        <textarea className="input" id="q-explanation" name="explanation" lang={lang} value={explanation} onChange={(event) => setExplanation(event.target.value)} />
        <p className={note?.error ? "help help--error" : "help"} role="status">
          {note?.text ?? ""}
        </p>
      </div>
      <div className="head__actions">
        <button type="submit" className="btn" disabled={busy} aria-busy={busy}>
          {question ? "Save the changes" : "Add the question"}
        </button>
        {question && (
          <button type="button" className="btn btn--quiet" onClick={onCancel ?? onDone}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}

type ImportResult = { added: number; duplicates: number; problems: number; errors: { number: number; message: string }[] };

function Import({ tracks }: { tracks: TrackInfo[] }) {
  const [trackSlug, setTrackSlug] = useState(tracks[0]?.slug ?? "");
  const [pasted, setPasted] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [result, setResult] = useState<ImportResult>();
  const track = tracks.find((item) => item.slug === trackSlug);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(undefined);
    setResult(undefined);
    let questions: unknown;
    try {
      questions = JSON.parse(pasted);
    } catch {
      setError("That is not valid JSON. Paste a list that starts with [ and ends with ].");
      return;
    }
    if (!Array.isArray(questions)) {
      setError("Paste a list of questions: it starts with [ and ends with ].");
      return;
    }
    setBusy(true);
    try {
      const done = await admin<ImportResult>("POST", "/import", { track: trackSlug, questions });
      setResult(done);
      if (!done.problems) setPasted("");
    } catch (problem) {
      setError(messageOf(problem));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="admin-form admin-card opens" onSubmit={(event) => void submit(event)} noValidate>
      <h2>Add many questions</h2>
      <p>
        Paste a JSON list in the format of the files in backend/seed/questions. Subjects for this exam:{" "}
        {(track?.subjects ?? []).map((item) => item.slug).join(", ")}. If any question has a problem, none is added.
      </p>
      <TrackSelect tracks={tracks} value={trackSlug} onChange={setTrackSlug} />
      <div className="field">
        <label htmlFor="import-json">Questions as JSON</label>
        <textarea className="input" id="import-json" name="questions" rows={12} spellCheck={false} value={pasted} onChange={(event) => setPasted(event.target.value)} />
        <p className={error ? "help help--error" : "help"} role="status">
          {error ?? (result && !result.problems ? `Added ${result.added}. ${result.duplicates} were already in the bank.` : "")}
        </p>
      </div>
      <div className="head__actions">
        <button type="submit" className="btn" disabled={busy || !pasted.trim()} aria-busy={busy}>
          Check and add
        </button>
      </div>
      {result && result.problems > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th className="num">Question</th>
                <th>Problem</th>
              </tr>
            </thead>
            <tbody>
              {result.errors.map((item) => (
                <tr key={item.number}>
                  <td className="num">{item.number}</td>
                  <td>{item.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </form>
  );
}
