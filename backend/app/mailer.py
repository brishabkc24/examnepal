"""Sending email: the code that confirms a new account's email, and the code that lets a
forgotten password be set again (see codes.py).

Email is off until the host sets it up, as payments are off until a gateway is set.
While it is off no account is asked to confirm its email and nobody can reset a password
by email; the app says so and points to the admin.

How a message leaves is a `Mailer`. Two come with the app:

  EXAMAPP_MAIL=smtp   sends through a mail server, with these settings:
      EXAMAPP_SMTP_HOST      the server's name (smtp.gmail.com, smtp-relay.brevo.com, ...)
      EXAMAPP_SMTP_PORT      its port; 587 unless set
      EXAMAPP_SMTP_USER      the username to sign in with, if the server asks for one
      EXAMAPP_SMTP_PASSWORD  its password
      EXAMAPP_MAIL_FROM      the address the messages come from ("Exam <codes@example.com>")
  EXAMAPP_MAIL=log    writes each message to the server's log and sends nothing. For
                      trying the pages on a laptop only: anyone who can read the log
                      can read the codes.

Another way of sending (a mail service's own API, say) is a class with the one method
of `Mailer`, switched on in `mailer_from_settings`.
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from typing import Protocol

log = logging.getLogger("examapp")

SMTP_TIMEOUT_SECONDS = 8  # for each step of talking to the mail server
SEND_WAIT_SECONDS = 10  # the longest a request waits for its email to leave


class Mailer(Protocol):
    """A way of sending email."""

    def send(self, to: str, subject: str, text: str) -> None:
        """Sends one plain-text message, or raises if it could not be handed over."""
        ...


class SmtpMailer:
    """Sends through a mail server. The connection is switched to TLS before anything
    is said on it, so the password and the message never cross the network in the clear."""

    def __init__(self, host: str, port: int, sender: str, user: str = "", password: str = "") -> None:
        self.host = host
        self.port = port
        self.sender = sender
        self.user = user
        self.password = password

    def send(self, to: str, subject: str, text: str) -> None:
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = to
        message["Subject"] = subject
        message.set_content(text)
        with smtplib.SMTP(self.host, self.port, timeout=SMTP_TIMEOUT_SECONDS) as server:
            server.starttls(context=ssl.create_default_context())
            if self.user:
                server.login(self.user, self.password)
            server.send_message(message)


class LogMailer:
    """A pretend mailer for trying sign-up and password reset on a laptop. It sends nothing
    and writes each message, code and all, to the log, so it must never be switched on
    where real people sign up."""

    def send(self, to: str, subject: str, text: str) -> None:
        log.warning("EXAMAPP_MAIL=log, not sent. To: %s. Subject: %s\n%s", to, subject, text)


def mailer_from_settings() -> Mailer | None:
    """The mailer the host has set up, or None while email is off."""
    wanted = os.environ.get("EXAMAPP_MAIL", "").strip().lower()
    if not wanted or wanted in ("off", "no", "false", "0"):
        return None
    if wanted == "log":
        log.warning("EXAMAPP_MAIL=log: emails are written to the log, not sent. Anyone who reads the log reads the codes")
        return LogMailer()
    if wanted == "smtp":
        host = os.environ.get("EXAMAPP_SMTP_HOST", "").strip()
        sender = os.environ.get("EXAMAPP_MAIL_FROM", "").strip()
        if not host or not sender:
            log.warning("EXAMAPP_MAIL=smtp needs EXAMAPP_SMTP_HOST and EXAMAPP_MAIL_FROM: email stays off")
            return None
        try:
            port = int(os.environ.get("EXAMAPP_SMTP_PORT", "").strip() or 587)
        except ValueError:
            log.warning("EXAMAPP_SMTP_PORT is not a number: email stays off")
            return None
        return SmtpMailer(
            host,
            port,
            sender,
            user=os.environ.get("EXAMAPP_SMTP_USER", "").strip(),
            password=os.environ.get("EXAMAPP_SMTP_PASSWORD", ""),
        )
    log.warning("EXAMAPP_MAIL names %r, which this server does not know: email stays off", wanted)
    return None


# A slow mail server must not hold a request, so messages leave from these few threads
# and a request waits for its own only so long.
_post = ThreadPoolExecutor(max_workers=3, thread_name_prefix="mail")


def deliver(mailer: Mailer, to: str, subject: str, text: str) -> bool:
    """Sends one message and says whether it went. It never raises and never waits longer
    than SEND_WAIT_SECONDS: a failure is logged, and the person is asked to try again."""
    try:
        _post.submit(mailer.send, to, subject, text).result(timeout=SEND_WAIT_SECONDS)
    except Exception as error:  # a slow server, a refused sign-in, a bad address: the request must still be answered
        log.error("an email was not sent (%s: %s)", type(error).__name__, error)
        return False
    return True
