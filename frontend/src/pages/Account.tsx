/**
 * The account. A guest sees why an account is worth having and the two forms;
 * someone signed in sees their details and a way out.
 */

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { ChangePassword, ConfirmEmail, ForgotPassword } from "../components/AccountSafety";
import { ClassBox } from "../components/ClassBox";
import { InviteBox } from "../components/InviteBox";
import { PasswordInput } from "../components/PasswordInput";
import { Skeleton } from "../components/States";
import { api, get, logIn, logOut, logOutEverywhere, messageOf, rememberedInvite, signUp } from "../lib/api";
import { APP_NAME } from "../lib/brand";
import { dayMonth, plural } from "../lib/format";
import { useCatalog, useInstallPrompt, useLoad, useSession, useTitle } from "../lib/hooks";
import type { AccountRequest, Billing, Invites, RequestState, User } from "../lib/types";

const CHECK_EVERY_MS = 20_000; // how often a waiting request is looked at again

/** The page someone was sent here from (a mock test), to go back to once they are signed in. */
function useNext(): string {
  const [search] = useSearchParams();
  const wanted = search.get("next") ?? "";
  return wanted.startsWith("/") && !wanted.startsWith("//") ? wanted : "";
}

export function Account() {
  const { user, confirmed } = useSession();
  const next = useNext();
  const navigate = useNavigate();
  const cameAsGuest = useRef(false);
  const [unsent, setUnsent] = useState(false); // the code for a new account's email could not be sent
  useTitle("Account");

  useEffect(() => {
    if (!user) return;
    if (user.guest || !confirmed) cameAsGuest.current = true; // or with an email still to confirm: that too is finished here
    else if (cameAsGuest.current && next) navigate(next, { replace: true }); // signed in, approved while waiting here, or confirmed
  }, [user, confirmed, next, navigate]);

  if (!user) return <Skeleton rows={4} />;
  return user.guest ? <GuestAccount onUnsent={() => setUnsent(true)} /> : <MemberAccount user={user} unsent={unsent} />;
}

function InstallRow() {
  const { canInstall, install } = useInstallPrompt();
  if (!canInstall) return null;
  return (
    <section className="opens">
      <h2>Put {APP_NAME} on your home screen</h2>
      <p>It opens like any other app, without the browser around it.</p>
      <div className="head__actions">
        <button type="button" className="btn btn--quiet" onClick={() => void install()}>
          Install the app
        </button>
      </div>
    </section>
  );
}

function GuestAccount({ onUnsent }: { onUnsent: () => void }) {
  const { setUser, refresh } = useSession();
  const [forgot, setForgot] = useState(false); // "Forgot password?" was tapped on the log-in form
  const [reset, setReset] = useState(false); // a new password has just been set: say so above the form
  const [search] = useSearchParams();
  const mode = search.get("have") === "account" ? "login" : "signup";
  const next = useNext();
  const keepNext = next ? `next=${encodeURIComponent(next)}` : "";
  const terms = useLoad(() => get<Billing>("/api/billing"), []).data;
  // Where the admin approves new accounts, signing up files a request and this device waits.
  const asking = useLoad(() => get<RequestState>("/api/me/request"), []);
  const approval = asking.data?.approval ?? false;
  const asked = asking.data?.request ?? null;
  const [again, setAgain] = useState(false);
  const waiting = asked?.status === "pending" && mode === "signup" && !again;
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  // A friend's invite code: the one this device came in with through their link, or typed here.
  const invites = useLoad(() => get<Invites>("/api/referral"), []).data;
  const [invite, setInvite] = useState(rememberedInvite);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      if (mode === "login") {
        const signed = await logIn(email, password);
        setUser(signed.user, signed.confirmed ?? true);
        return;
      }
      const made = await signUp(name, email, password, invites?.on ? invite : "");
      if ("user" in made) {
        if (made.sent === false) onUnsent();
        setUser(made.user, made.confirmed ?? true);
        return;
      }
      setPassword("");
      setAgain(false);
      setBusy(false);
      asking.reload(); // no account yet: show the request as waiting
    } catch (problem) {
      setError(messageOf(problem));
      setBusy(false);
    }
  };

  const reloadRequest = asking.reload;
  useEffect(() => {
    if (!waiting) return;
    // Looks again now and then, so the page changes by itself when the admin approves.
    const timer = window.setInterval(() => {
      refresh();
      reloadRequest();
    }, CHECK_EVERY_MS);
    return () => window.clearInterval(timer);
  }, [waiting, refresh, reloadRequest]);

  return (
    <>
      <header className="head">
        <h1>Account</h1>
        <p className="lead">
          {terms && !terms.open
            ? `An account lets you sit mock tests, and your first ${plural(terms.free_tests, "test")} ${terms.free_tests === 1 ? "is" : "are"} free. It also keeps your progress when you change phone.`
            : `You are using ${APP_NAME} as a guest on this device. An account keeps your progress when you change phone.`}
          {approval && " Each new account is approved by the admin before it opens."}
        </p>
      </header>
      {waiting && asked ? (
        <Waiting
          asked={asked}
          onCheck={() => {
            refresh();
            asking.reload();
          }}
          onChange={() => setAgain(true)}
          loginLink={`?have=account${keepNext && `&${keepNext}`}`}
        />
      ) : (
        <>
      <nav className="tabs" aria-label="Sign up or log in">
        <Link to={`?${keepNext}`} replace aria-current={mode === "signup" ? "page" : undefined}>
          Sign up
        </Link>
        <Link to={`?have=account${keepNext && `&${keepNext}`}`} replace aria-current={mode === "login" ? "page" : undefined}>
          Log in
        </Link>
      </nav>
      {mode === "signup" && asked?.status === "rejected" && (
        <p className="pass request__note" role="status">
          <span className="pass__title">Your request was not approved</span>
          <span className="pass__text">The request for {asked.email} was turned down. You can ask again below.</span>
        </p>
      )}
      {mode === "login" && reset && !forgot && (
        <p className="pass request__note" role="status">
          <span className="pass__title">Your password is changed</span>
          <span className="pass__text">Log in with your new password.</span>
        </p>
      )}
      {mode === "login" && forgot ? (
        <ForgotPassword
          startEmail={email}
          onBack={() => setForgot(false)}
          onDone={() => {
            setPassword("");
            setError(undefined);
            setReset(true);
            setForgot(false);
          }}
        />
      ) : (
      <section className="account" aria-label={mode === "signup" ? "Sign up" : "Log in"}>
        <form key={mode} className="form account__form" onSubmit={(event) => void submit(event)} noValidate>
          {mode === "signup" && (
            <div className="field">
              <label htmlFor="name">Your name</label>
              <input className="input" id="name" name="name" type="text" autoComplete="name" maxLength={60} required value={name} onChange={(event) => setName(event.target.value)} />
            </div>
          )}
          <div className="field">
            <label htmlFor="email">Email</label>
            <input className="input" id="email" name="email" type="email" inputMode="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="password">Password</label>
            <PasswordInput
              id="password"
              name="password"
              autoComplete={mode === "signup" ? "new-password" : "current-password"}
              minLength={8}
              required
              aria-describedby="account-help"
              aria-invalid={error ? "true" : undefined}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            <p className={error ? "help help--error" : "help"} id="account-help" role={error ? "alert" : undefined}>
              {error ?? (mode === "signup" ? "Eight characters or more." : "")}
            </p>
          </div>
          {mode === "signup" && invites?.on && (
            <div className="field">
              <label htmlFor="invite">Invite code (optional)</label>
              <input
                className="input classcode"
                id="invite"
                name="invite"
                type="text"
                autoComplete="off"
                autoCapitalize="characters"
                spellCheck={false}
                maxLength={200}
                aria-describedby="invite-help"
                value={invite}
                onChange={(event) => setInvite(event.target.value)}
              />
              <p className="help" id="invite-help">
                If a friend invited you, you both get {plural(invites.tests, "free mock test")} when you hand in your first mock test.
              </p>
            </div>
          )}
          <div>
            <button type="submit" className="btn btn--block" disabled={busy} aria-busy={busy}>
              {mode === "login" ? "Log in" : approval ? "Ask for my account" : "Create my account"}
            </button>
          </div>
          {mode === "login" && (
            <div>
              <button type="button" className="linkbtn" onClick={() => setForgot(true)}>
                Forgot password?
              </button>
            </div>
          )}
        </form>
      </section>
      )}
        </>
      )}
      <InstallRow />
    </>
  );
}

type WaitingProps = { asked: AccountRequest; onCheck: () => void; onChange: () => void; loginLink: string };

/** Shown in place of the forms while a request for an account waits for the admin. */
function Waiting({ asked, onCheck, onChange, loginLink }: WaitingProps) {
  return (
    <section className="account request" aria-label="Your request">
      <div className="pass" role="status">
        <span className="pass__title">Waiting for the admin's approval</span>
        <span className="pass__text">
          Your request for an account is in: {asked.name}, {asked.email}.
        </span>
      </div>
      <p className="ui muted">
        When it is approved, this device is signed in by itself. On any other device, log in with this email and the
        password you chose. You can go on practising while you wait.
      </p>
      <div className="head__actions">
        <button type="button" className="btn" onClick={onCheck}>
          Check again
        </button>
        <button type="button" className="btn btn--quiet" onClick={onChange}>
          Use another email
        </button>
      </div>
      <p className="ui muted">
        Already have an account? <Link to={loginLink} replace>Log in</Link>
      </p>
    </section>
  );
}

function MemberAccount({ user, unsent }: { user: User; unsent: boolean }) {
  const { setUser, refresh, confirmed } = useSession();
  const [leaveNote, setLeaveNote] = useState<string>();
  const catalog = useCatalog();
  const [name, setName] = useState(user.name);
  const [track, setTrack] = useState(user.track ?? "");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ text: string; error: boolean }>();
  const billing = useLoad(() => get<Billing>("/api/billing"), []);
  const terms = billing.data;

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setNote(undefined);
    try {
      const changed = await api<{ user: User }>("PATCH", "/api/me", track ? { name, track } : { name });
      setUser(changed.user);
      setNote({ text: "Saved.", error: false });
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(false);
    }
  };

  const leave = async () => {
    setBusy(true);
    await logOut().catch(() => undefined);
    refresh(); // the app carries on as a new guest
    setBusy(false);
  };

  const leaveEverywhere = async () => {
    setBusy(true);
    setLeaveNote(undefined);
    try {
      await logOutEverywhere();
      refresh(); // this device too: the app carries on as a new guest
    } catch (problem) {
      setLeaveNote(messageOf(problem));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <header className="head account__who">
        <span className="account__avatar" aria-hidden="true">
          {(user.name.trim()[0] ?? "?").toUpperCase()}
        </span>
        <div>
          <h1>{user.name}</h1>
          <p className="lead">{user.email}</p>
        </div>
      </header>
      {!confirmed && user.email && <ConfirmEmail email={user.email} unsent={unsent} />}
      <section className="account" aria-label="Your details">
        <form className="form account__form" onSubmit={(event) => void save(event)} noValidate>
          <div className="field">
            <label htmlFor="name">Your name</label>
            <input className="input" id="name" name="name" type="text" autoComplete="name" maxLength={60} required value={name} onChange={(event) => setName(event.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="track">Your exam</label>
            <select className="input" id="track" name="track" value={track} onChange={(event) => setTrack(event.target.value)}>
              {!track && <option value="">Not chosen yet</option>}
              {(catalog.data?.tracks ?? []).map((item) => (
                <option key={item.slug} value={item.slug}>
                  {item.name}
                </option>
              ))}
            </select>
            <p className={note?.error ? "help help--error" : "help"} role="status">
              {note?.text ?? ""}
            </p>
          </div>
          <div>
            <button type="submit" className="btn" disabled={busy} aria-busy={busy}>
              Save changes
            </button>
          </div>
        </form>
      </section>
      {terms && !terms.open && (
        <section className="opens account__tests">
          <h2>Mock tests</h2>
          <dl className="wallet">
            <div>
              <dt>Free tests left</dt>
              <dd>
                {terms.free_left} of {terms.free_tests}
              </dd>
            </div>
            <div>
              <dt>Paid and reward tests to use</dt>
              <dd>{terms.credits}</dd>
            </div>
          </dl>
          {terms.unlimited && (
            <p className="pass pass--quiet" role="note">
              {terms.free_for_all
                ? "Mock tests are free for everyone for now. Sit as many as you like: nothing is taken from your tests."
                : terms.institute
                ? `Your class, ${terms.institute}, gives you every mock test of every exam free. Sit as many as you like: nothing is taken from your tests.`
                : "You have free access to every mock test of every exam. Sit as many as you like: nothing is taken from your tests."}
            </p>
          )}
          {terms.pass_until && !terms.unlimited && (
            <p className="pass pass--quiet" role="note">
              You hold a free pass until {dayMonth(terms.pass_until - 1)}: every mock test is free for you till then.
            </p>
          )}
          {!terms.free_for_all && (
            <p className="ui muted">
              After the free tests, each mock test costs Rs {terms.price}. Practice is always free.
              {terms.providers.length === 0 && " Online payment opens soon."}
            </p>
          )}
        </section>
      )}
      <InviteBox />
      <ClassBox onChanged={billing.reload} />
      <InstallRow />
      <ChangePassword />
      <section className="opens account__leave">
        <h2>Log out</h2>
        <p>
          Your progress stays with your account. This device goes back to being a guest. Logging out of all devices
          also signs out every other phone and computer you have used.
        </p>
        <div className="head__actions">
          <button type="button" className="btn btn--quiet" onClick={() => void leave()} disabled={busy}>
            Log out
          </button>
          <button type="button" className="btn btn--quiet" onClick={() => void leaveEverywhere()} disabled={busy}>
            Log out of all devices
          </button>
        </div>
        {leaveNote && (
          <p className="help help--error" role="alert">
            {leaveNote}
          </p>
        )}
      </section>
    </>
  );
}
