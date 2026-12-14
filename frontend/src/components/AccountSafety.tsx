/**
 * Keeping an account its owner's, on the Account page: confirming the email with the code
 * that was sent to it, changing the password, and setting a forgotten password again.
 * The codes are the server's: see backend/app/codes.py.
 */

import { useState } from "react";
import type { FormEvent, ReactNode } from "react";

import { ApiError, api, messageOf } from "../lib/api";
import { plural } from "../lib/format";
import { useSession } from "../lib/hooks";
import type { Me } from "../lib/types";
import { PasswordInput } from "./PasswordInput";

type Note = { text: string; error: boolean };

function Help({ id, note, children }: { id: string; note: Note | undefined; children?: ReactNode }) {
  return (
    <p className={note?.error ? "help help--error" : "help"} id={id} role={note?.error ? "alert" : "status"}>
      {note?.text ?? children}
    </p>
  );
}

type CodeProps = { id: string; value: string; onChange: (value: string) => void; describedBy: string; invalid: boolean };

/** The box a six-digit code is typed into. A phone offers the code straight from the message. */
function CodeInput({ id, value, onChange, describedBy, invalid }: CodeProps) {
  return (
    <input
      className="input"
      id={id}
      name="code"
      type="text"
      inputMode="numeric"
      autoComplete="one-time-code"
      maxLength={8}
      required
      aria-describedby={describedBy}
      aria-invalid={invalid ? "true" : undefined}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

/**
 * Shown to a signed-in account that has not confirmed its email yet. `unsent`: the code
 * could not be emailed when the account was made, so the first thing to do is send it again.
 */
export function ConfirmEmail({ email, unsent }: { email: string; unsent: boolean }) {
  const { setUser, refresh } = useSession();
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState<"confirm" | "send">();
  const [note, setNote] = useState<Note | undefined>(
    unsent ? { text: "The email could not be sent just now. Tap Send again in a minute.", error: true } : undefined,
  );

  const confirm = async (event: FormEvent) => {
    event.preventDefault();
    setBusy("confirm");
    setNote(undefined);
    try {
      const answer = await api<Me>("POST", "/api/auth/verify", { code });
      setUser(answer.user, answer.confirmed ?? true); // confirmed: this box goes
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
      setBusy(undefined);
    }
  };

  const sendAgain = async () => {
    setBusy("send");
    setNote(undefined);
    try {
      await api("POST", "/api/auth/verify/resend");
      setNote({ text: `A new code is on its way to ${email}.`, error: false });
    } catch (problem) {
      if (problem instanceof ApiError && problem.status === 409) refresh(); // confirmed on another device meanwhile
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(undefined);
    }
  };

  return (
    <section className="account request" aria-label="Confirm your email">
      <div className="pass" role="status">
        <span className="pass__title">Confirm your email</span>
        <span className="pass__text">
          Type the six-digit code we sent to {email}. Practice is open meanwhile; mock tests open once your email is
          confirmed.
        </span>
      </div>
      <form className="form account__form" onSubmit={(event) => void confirm(event)} noValidate>
        <div className="field">
          <label htmlFor="confirm-code">Code from the email</label>
          <CodeInput id="confirm-code" value={code} onChange={setCode} describedBy="confirm-help" invalid={note?.error ?? false} />
          <Help id="confirm-help" note={note}>
            No email, or the code has run out? Send it again.
          </Help>
        </div>
        <div className="head__actions">
          <button type="submit" className="btn" disabled={busy !== undefined || !code.trim()} aria-busy={busy === "confirm"}>
            Confirm
          </button>
          <button type="button" className="btn btn--quiet" onClick={() => void sendAgain()} disabled={busy !== undefined} aria-busy={busy === "send"}>
            Send again
          </button>
        </div>
      </form>
    </section>
  );
}

/** Changing the password of the account that is signed in. Every other device is signed out. */
export function ChangePassword() {
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>();

  const change = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setNote(undefined);
    try {
      const done = await api<{ signed_out: number }>("POST", "/api/auth/password", { current, password });
      setCurrent("");
      setPassword("");
      const others = done.signed_out > 0 ? ` ${plural(done.signed_out, "other device")} ${done.signed_out === 1 ? "was" : "were"} signed out.` : "";
      setNote({ text: `Your password is changed.${others}`, error: false });
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="opens">
      <h2>Password</h2>
      <p>Changing your password signs out every other device.</p>
      <form className="form" onSubmit={(event) => void change(event)} noValidate>
        <div className="field">
          <label htmlFor="current-password">Current password</label>
          <PasswordInput
            id="current-password"
            name="current-password"
            autoComplete="current-password"
            required
            value={current}
            onChange={(event) => setCurrent(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="new-password">New password</label>
          <PasswordInput
            id="new-password"
            name="new-password"
            autoComplete="new-password"
            minLength={8}
            required
            aria-describedby="new-password-help"
            aria-invalid={note?.error ? "true" : undefined}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <Help id="new-password-help" note={note}>
            Eight characters or more.
          </Help>
        </div>
        <div>
          <button type="submit" className="btn btn--quiet" disabled={busy || !current || !password} aria-busy={busy}>
            Change password
          </button>
        </div>
      </form>
    </section>
  );
}

type ForgotProps = { startEmail: string; onBack: () => void; onDone: () => void };

/**
 * In place of the log-in form for someone who has forgotten their password: first the
 * email, then the code that was sent to it with a new password. `onDone` is told when
 * the password is set, and the person logs in with it.
 */
export function ForgotPassword({ startEmail, onBack, onDone }: ForgotProps) {
  const { mail } = useSession();
  const [email, setEmail] = useState(startEmail);
  const [asked, setAsked] = useState(false);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note>();

  if (!mail) {
    return (
      <section className="account request" aria-label="Forgot password">
        <div className="pass" role="status">
          <span className="pass__title">Password reset is not available yet</span>
          <span className="pass__text">Contact the admin to get back into your account.</span>
        </div>
        <div className="head__actions">
          <button type="button" className="btn btn--quiet" onClick={onBack}>
            Back to log in
          </button>
        </div>
      </section>
    );
  }

  const ask = async (event?: FormEvent) => {
    event?.preventDefault();
    setBusy(true);
    setNote(undefined);
    try {
      await api("POST", "/api/auth/forgot", { email });
      if (asked) setNote({ text: "If a minute has passed since the last one, a new code is on its way.", error: false });
      setAsked(true);
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
    } finally {
      setBusy(false);
    }
  };

  const setNew = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setNote(undefined);
    try {
      await api("POST", "/api/auth/reset", { email, code, password });
      onDone();
    } catch (problem) {
      setNote({ text: messageOf(problem), error: true });
      setBusy(false);
    }
  };

  if (!asked) {
    return (
      <section className="account request" aria-label="Forgot password">
        <form className="form account__form" onSubmit={(event) => void ask(event)} noValidate>
          <div className="field">
            <label htmlFor="forgot-email">Email of your account</label>
            <input
              className="input"
              id="forgot-email"
              name="email"
              type="email"
              inputMode="email"
              autoComplete="email"
              required
              aria-describedby="forgot-help"
              aria-invalid={note?.error ? "true" : undefined}
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
            <Help id="forgot-help" note={note}>
              We send a six-digit code to this email. With it you set a new password.
            </Help>
          </div>
          <div>
            <button type="submit" className="btn btn--block" disabled={busy || !email.trim()} aria-busy={busy}>
              Send me a code
            </button>
          </div>
        </form>
        <div className="head__actions">
          <button type="button" className="linkbtn" onClick={onBack}>
            Back to log in
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="account request" aria-label="Set a new password">
      <div className="pass" role="status">
        <span className="pass__title">Check your email</span>
        <span className="pass__text">
          If there is an account for {email}, a six-digit code is on its way to it. The code works for 30 minutes.
        </span>
      </div>
      <form className="form account__form" onSubmit={(event) => void setNew(event)} noValidate>
        <div className="field">
          <label htmlFor="reset-code">Code from the email</label>
          <CodeInput id="reset-code" value={code} onChange={setCode} describedBy="reset-help" invalid={note?.error ?? false} />
        </div>
        <div className="field">
          <label htmlFor="reset-password">New password</label>
          <PasswordInput
            id="reset-password"
            name="new-password"
            autoComplete="new-password"
            minLength={8}
            required
            aria-describedby="reset-help"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <Help id="reset-help" note={note}>
            Eight characters or more. Setting it signs your account out on every device.
          </Help>
        </div>
        <div>
          <button type="submit" className="btn btn--block" disabled={busy || !code.trim() || !password} aria-busy={busy}>
            Set my new password
          </button>
        </div>
      </form>
      <div className="head__actions">
        <button type="button" className="linkbtn" onClick={() => void ask()} disabled={busy}>
          Send the code again
        </button>
        <button type="button" className="linkbtn" onClick={onBack}>
          Back to log in
        </button>
      </div>
    </section>
  );
}
