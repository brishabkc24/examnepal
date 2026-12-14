"""Codes sent by email: confirming a new account's email, and setting a forgotten password again.

Both work only while the host has set up email (see mailer.py). While email is off
nothing here is asked of anyone: every account counts as confirmed, and a forgotten
password is a matter for the admin.

Confirming an email. A new account is sent a six-digit code. Until the person types it
in they can practise, save questions and see their progress, but cannot start a mock
test. Only an account with a "confirm" row in the table is unconfirmed, so accounts
made before email was set up, or while it was off, are never asked.

Where the admin approves new accounts (approval.py) signing up makes no account, so
there is nobody to send a code to, and nobody is at the app when the admin approves.
An approved account therefore starts unconfirmed with no code sent: the app asks the
person to confirm the next time they open it, and sends the code then. The admin decides
who gets an account; the code shows the email is really theirs.

A forgotten password. The person gives their email and a code is sent to it; the code
and a new password set the password and sign the account out everywhere. Asking is
answered the same whether or not there is such an account, and the code is made and
sent after the answer has gone, so neither the words nor the wait give an account away.

A code works for CODE_SECONDS and for CODE_TRIES wrong tries. Only its hash is kept,
made the slow way a password's is, so a copy of the table cannot be turned back into
codes while they still work. A new one can be asked for RESEND_WAIT_SECONDS after the
last, CODES_PER_HOUR times an hour.
"""

from __future__ import annotations

import logging
import secrets
import time

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .accounts import check_password, hash_password
from .mailer import deliver
from .models import EmailCode, User

log = logging.getLogger("examapp")

APP_NAME = "Exam"  # as the emails call the app; the website's own name is in frontend/src/lib/brand.ts

CODE_DIGITS = 6
CODE_SECONDS = 30 * 60
CODE_TRIES = 5
RESEND_WAIT_SECONDS = 60
CODES_PER_HOUR = 5

CONFIRM = "confirm"
RESET = "reset"

CONFIRM_FIRST = "Confirm your email to sit this test. Open Account and type the code we sent you."
RESET_OFF = "Password reset is not available yet. Contact the admin to get back into your account."
NOT_SENT = "The email could not be sent just now. Try again in a minute."
WRONG_RESET = "That code is not right, or it has run out. Ask for a new code and try again."

# What a code is checked against when there is none to check, so "no such code" takes as long as "wrong code".
_NO_CODE = hash_password("there-is-no-code")


class CodeError(Exception):
    """A code that cannot be sent, or was not accepted. The message is shown to the person."""


def is_on(app) -> bool:
    """Has the host set up email?"""
    return app.state.mailer is not None


def unconfirmed(app, db: Session, user: User) -> bool:
    """Is this account still to confirm its email? Never while email is off."""
    return is_on(app) and user.email is not None and db.get(EmailCode, (user.id, CONFIRM)) is not None


def ask_to_confirm(db: Session, user: User) -> None:
    """Marks a new account as not confirmed yet. No code is sent here."""
    if db.get(EmailCode, (user.id, CONFIRM)) is None:
        db.add(EmailCode(user_id=user.id, purpose=CONFIRM))
        db.flush()


def forget(db: Session, user: User, *purposes: str) -> None:
    """Drops the codes of these kinds. Dropping "confirm" is what confirms the email."""
    for purpose in purposes:
        row = db.get(EmailCode, (user.id, purpose))
        if row is not None:
            db.delete(row)
    db.flush()


def new_code(app, db: Session, user: User, purpose: str, now: float | None = None) -> str:
    """Makes a fresh code for this account, in place of any earlier one, and returns it to
    be emailed. Raises CodeError when one is asked for too soon or too often."""
    now = time.time() if now is None else now
    row = db.get(EmailCode, (user.id, purpose))
    if row is not None and now - row.sent_at < RESEND_WAIT_SECONDS:
        raise CodeError("A code was sent a moment ago. Wait a minute before asking for another.")
    if not app.state.code_throttle.allow(f"{purpose}:{user.id}", now):
        raise CodeError("Too many codes have been sent. Try again in an hour.")
    code = f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"
    if row is None:
        row = EmailCode(user_id=user.id, purpose=purpose)
        db.add(row)
    row.code_hash = hash_password(code)
    row.expires_at = now + CODE_SECONDS
    row.tries = 0
    row.sent_at = now
    db.flush()
    return code


def check_code(db: Session, user: User | None, purpose: str, typed: object, now: float | None = None) -> None:
    """Accepts the code this account was sent, and uses it up, or raises CodeError saying why not.

    A try is counted before the code is looked at, in one UPDATE that only succeeds while
    tries are left, so many guesses sent at the same moment cannot outrun the count.
    `user` may be None (a reset asked for an email with no account): that fails like any
    wrong code, and takes as long.
    """
    now = time.time() if now is None else now
    code = "".join(typed.split()) if isinstance(typed, str) else ""
    if len(code) != CODE_DIGITS or not (code.isascii() and code.isdigit()):
        raise CodeError(f"The code is {CODE_DIGITS} digits. Check the email and type it again.")
    row = db.get(EmailCode, (user.id, purpose)) if user is not None else None
    problem = None
    if row is None or not row.code_hash:
        problem = "No code has been sent yet. Ask for one first."
    elif row.expires_at <= now:
        problem = "That code has run out. Ask for a new one."
    else:
        counted = db.execute(
            update(EmailCode)
            .where(EmailCode.user_id == user.id, EmailCode.purpose == purpose, EmailCode.tries < CODE_TRIES)
            .values(tries=EmailCode.tries + 1)
        )
        if not counted.rowcount:
            problem = "Too many wrong codes. Ask for a new one."
    right = check_password(code, _NO_CODE if problem else row.code_hash)
    if problem:
        raise CodeError(problem)
    if not right:
        raise CodeError("That is not the code. Check the email and try again.")
    forget(db, user, purpose)


def send_code(app, email: str, purpose: str, code: str) -> bool:
    """Emails a code. Returns whether it went (see mailer.deliver): the code itself is never logged."""
    minutes = CODE_SECONDS // 60
    if purpose == RESET:
        subject = f"Your {APP_NAME} password reset code"
        text = (
            f"Your code is {code}\n\n"
            f"Type it in {APP_NAME} with your new password. It works for {minutes} minutes.\n\n"
            "If you did not ask to reset your password, ignore this message: your password stays as it is.\n"
        )
    else:
        subject = f"Confirm your email for {APP_NAME}"
        text = (
            f"Your code is {code}\n\n"
            f"Type it in {APP_NAME} to confirm this email address. It works for {minutes} minutes.\n\n"
            f"If you did not make an account on {APP_NAME}, ignore this message.\n"
        )
    return deliver(app.state.mailer, email, subject, text)


def send_reset_code(app, email: str) -> None:
    """Emails a reset code to the account with this email, if there is one. It runs after
    the request has been answered and looks the account up for itself."""
    try:
        with app.state.sessions() as db:
            user = db.scalar(select(User).where(User.email == email))
            if user is None:
                return
            code = new_code(app, db, user, RESET)
            db.commit()
        send_code(app, email, RESET, code)
    except CodeError:
        pass  # asked again too soon: the code already sent still works
    except Exception as error:  # nobody is waiting for an answer, so the log is the only place to say so
        log.error("a password reset code was not made (%s)", type(error).__name__)
