/**
 * The "Invite a friend" box on the Account page. Each account has a link of its own. When
 * a friend makes an account through it and hands in a first mock test, both get free mock
 * tests in their wallets. The rules are the server's: see backend/app/referral.py.
 */

import { useState } from "react";

import { get, inviteLink } from "../lib/api";
import { APP_NAME } from "../lib/brand";
import { plural } from "../lib/format";
import { useLoad } from "../lib/hooks";
import type { Invites } from "../lib/types";

export function InviteBox() {
  const invites = useLoad(() => get<Invites>("/api/referral"), []);
  const [note, setNote] = useState<{ text: string; error: boolean }>();
  const told = invites.data;
  if (!told || !told.on || !told.code) return null; // invites are switched off

  const link = inviteLink(told.code);
  const gift = plural(told.tests, "free mock test");
  const canShare = typeof navigator.share === "function"; // phones mostly; a desktop browser copies

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
      setNote({ text: "Copied. Paste it in a message to your friend.", error: false });
    } catch {
      setNote({ text: "It could not be copied. Press and hold the link to copy it yourself.", error: true });
    }
  };

  const share = async () => {
    try {
      await navigator.share({
        title: APP_NAME,
        text: `Practise for your exam with me on ${APP_NAME}. Join with my link and we both get ${gift}.`,
        url: link,
      });
    } catch {
      /* the share sheet was closed without sending: nothing to say */
    }
  };

  return (
    <section className="opens account__class">
      <h2>Invite a friend</h2>
      <p>
        When a friend creates an account with your link and hands in their first mock test, you both get {gift}.
      </p>
      {told.invited_by && !told.invited_by.rewarded && (
        <p className="pass pass--quiet" role="note">
          You joined with {told.invited_by.name}’s invite. Hand in your first mock test and you both get {gift}.
        </p>
      )}
      <div className="form">
        <div className="field">
          <label htmlFor="invite-link">Your invite link</label>
          <input
            className="input"
            id="invite-link"
            name="invite-link"
            type="text"
            readOnly
            aria-describedby="invite-link-help"
            value={link}
            onFocus={(event) => event.target.select()}
          />
          <p className={note?.error ? "help help--error" : "help"} id="invite-link-help" role="status">
            {note?.text ?? (
              <>
                Or tell them your code, <strong className="classcode">{told.code}</strong>, to type when they sign up.
              </>
            )}
          </p>
        </div>
        <div className="head__actions">
          <button type="button" className="btn" onClick={() => void copy()}>
            Copy link
          </button>
          {canShare && (
            <button type="button" className="btn btn--quiet" onClick={() => void share()}>
              Share
            </button>
          )}
        </div>
      </div>
      <dl className="wallet">
        <div>
          <dt>Friends joined</dt>
          <dd>{told.joined}</dd>
        </div>
        <div>
          <dt>Rewards earned</dt>
          <dd>{told.rewards}</dd>
        </div>
      </dl>
      <p className="ui muted">
        {told.rewards >= told.max_rewards
          ? `You have earned all ${told.max_rewards} rewards, ${plural(told.earned, "free mock test")} in all. Friends you invite still get theirs.`
          : told.rewards > 0
            ? `Your invites have added ${plural(told.earned, "free mock test")} to your tests.`
            : "A reward comes when a friend who joined hands in their first mock test."}
      </p>
    </section>
  );
}
