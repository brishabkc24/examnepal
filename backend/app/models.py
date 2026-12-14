"""The tables. SQLite on a laptop, Postgres on the host: the same models serve both."""

from __future__ import annotations

import time

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    """A person. A guest has no email and no password until they sign up, and keeps
    their progress when they do."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str | None] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    password_hash: Mapped[str | None] = mapped_column(String(300))
    track: Mapped[str | None] = mapped_column(String(40))  # the exam this person is preparing for
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    seen_at: Mapped[float] = mapped_column(Float, default=time.time)


class AuthSession(Base):
    __tablename__ = "sessions"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256 of the token
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[float] = mapped_column(Float)


class AccountRequest(Base):
    """Someone asking for an account, while new accounts need the admin's approval.
    Nothing here can sign in: the account itself is made when the admin approves.
    status: "pending", "approved" or "rejected"."""

    __tablename__ = "account_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    password_hash: Mapped[str] = mapped_column(String(300), default="")  # emptied once the request is decided for good
    # The guest who asked, so the progress made on that device goes with the account.
    guest_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    decided_at: Mapped[float | None] = mapped_column(Float)


class EmailCode(Base):
    """A six-digit code sent to an account's email (see codes.py). purpose: "confirm" proves
    a new account's email, "reset" lets a forgotten password be set again. Only the code's
    hash is kept. An account with a "confirm" row has not confirmed its email yet: the row
    stays, even after its code has run out, until the email is confirmed."""

    __tablename__ = "email_codes"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    purpose: Mapped[str] = mapped_column(String(8), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(300), default="")  # empty: no code has been sent yet
    expires_at: Mapped[float] = mapped_column(Float, default=0.0)
    tries: Mapped[int] = mapped_column(Integer, default=0)  # wrong codes typed against this one
    sent_at: Mapped[float] = mapped_column(Float, default=0.0)


class Track(Base):
    """An exam people prepare for: IOE, CEE, Loksewa, interviews."""

    __tablename__ = "tracks"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    tagline: Mapped[str] = mapped_column(String(200), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)


class Subject(Base):
    __tablename__ = "subjects"
    __table_args__ = (UniqueConstraint("track_id", "slug"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    track_id: Mapped[int] = mapped_column(ForeignKey("tracks.id", ondelete="CASCADE"), index=True)
    slug: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(80))
    position: Mapped[int] = mapped_column(Integer, default=0)


class Question(Base):
    """A multiple-choice question ("mcq") or a question-and-answer card ("qa").
    A card has no options; its explanation is the model answer."""

    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    uid: Mapped[str] = mapped_column(String(40), unique=True)  # made from the text, so loading a file twice adds nothing
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id", ondelete="CASCADE"), index=True)
    topic: Mapped[str] = mapped_column(String(80), default="")
    kind: Mapped[str] = mapped_column(String(8), default="mcq")
    lang: Mapped[str] = mapped_column(String(8), default="en")
    difficulty: Mapped[int] = mapped_column(Integer, default=2)
    text: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(JSON, default=list)
    answer: Mapped[int | None] = mapped_column(Integer)
    explanation: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # a removed question is hidden, never deleted
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Test(Base):
    """A mock test: a time limit, a negative-marking rule and how many questions
    to draw from each subject. Every attempt draws its own paper."""

    __tablename__ = "tests"

    id: Mapped[int] = mapped_column(primary_key=True)
    track_id: Mapped[int] = mapped_column(ForeignKey("tracks.id", ondelete="CASCADE"), index=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(300), default="")
    minutes: Mapped[int] = mapped_column(Integer)
    negative: Mapped[float] = mapped_column(Float, default=0.0)  # share of a question's marks lost for a wrong answer
    sections: Mapped[list] = mapped_column(JSON, default=list)  # [{subject, label, count, marks, hard?}]
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Attempt(Base):
    """One sitting of a mock test. The paper drawn for it is kept in `items`."""

    __tablename__ = "attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    test_id: Mapped[int] = mapped_column(ForeignKey("tests.id", ondelete="CASCADE"), index=True)
    started_at: Mapped[float] = mapped_column(Float)
    deadline_at: Mapped[float] = mapped_column(Float)
    submitted_at: Mapped[float | None] = mapped_column(Float)
    items: Mapped[list] = mapped_column(JSON, default=list)  # [{q, marks, section}] in paper order
    answers: Mapped[dict] = mapped_column(JSON, default=dict)  # {"<question id>": option index}
    marked: Mapped[list] = mapped_column(JSON, default=list)  # question ids marked for review
    score: Mapped[float | None] = mapped_column(Float)
    max_score: Mapped[float | None] = mapped_column(Float)
    correct: Mapped[int | None] = mapped_column(Integer)
    wrong: Mapped[int | None] = mapped_column(Integer)
    skipped: Mapped[int | None] = mapped_column(Integer)
    seconds_used: Mapped[int | None] = mapped_column(Integer)


class Response(Base):
    """One answer a person gave to one question, in practice or in a test.
    Progress, mistakes and streaks are all read from these rows."""

    __tablename__ = "responses"
    __table_args__ = (Index("ix_responses_user_question", "user_id", "question_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"))
    attempt_id: Mapped[int | None] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"))
    chosen: Mapped[int | None] = mapped_column(Integer)
    correct: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[float] = mapped_column(Float, default=time.time, index=True)


class Bookmark(Base):
    __tablename__ = "bookmarks"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Wallet(Base):
    """How many mock tests a person may still sit: the free ones they have used,
    and the paid ones they hold and have not used yet."""

    __tablename__ = "wallets"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    free_used: Mapped[int] = mapped_column(Integer, default=0)
    credits: Mapped[int] = mapped_column(Integer, default=0)


class Payment(Base):
    """One purchase of tests through a payment gateway. `reference` is the order number
    this app makes up and hands to the gateway; `provider_ref` is the gateway's own."""

    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    reference: Mapped[str] = mapped_column(String(80), unique=True)
    provider_ref: Mapped[str | None] = mapped_column(String(200))
    tests: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)  # whole rupees
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending, paid, failed
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    paid_at: Mapped[float | None] = mapped_column(Float)


class WalletEntry(Base):
    """The wallet's history, one row per change, so every test and every rupee can be traced.
    kind: "free" and "paid" are a test started (tests = -1); "pass" is one started on a free
    pass (tests = 0); "bought", "grant" and "referral" (the reward for an invite) add tests."""

    __tablename__ = "wallet_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))
    tests: Mapped[int] = mapped_column(Integer)
    attempt_id: Mapped[int | None] = mapped_column(ForeignKey("attempts.id", ondelete="SET NULL"))
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"))
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Setting(Base):
    """Something the admin switches from the admin page while the server runs, kept here so
    it outlives a restart. So far: "approve_accounts" ("on" or "off")."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))


class FreeAccess(Base):
    """The admin's permission for one account to sit every mock test for nothing, as many
    as they like, for as long as it stands. The admin gives it and takes it away on the
    admin page (see routes_admin.py); nothing leaves the person's wallet while they hold it."""

    __tablename__ = "free_access"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class FreePass(Base):
    """A stretch of time in which mock tests cost this person nothing. The best scorer of
    each week in each exam is given one (see board.py); `track_id` and `week_start` say
    which week it was won in, and there is one winner an exam a week."""

    __tablename__ = "free_passes"
    __table_args__ = (UniqueConstraint("track_id", "week_start"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    track_id: Mapped[int | None] = mapped_column(ForeignKey("tracks.id", ondelete="SET NULL"))
    week_start: Mapped[float | None] = mapped_column(Float)
    until: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Institute(Base):
    """A coaching centre that has paid the site owner for its class (see institutes.py).
    `seats` is how many students it bought room for, and `ends_at` the moment its access
    ends: until then every mock test is free for its members. Students join with `code`,
    which the admin and the teacher can replace. Closing an institute sets `ends_at` to now."""

    __tablename__ = "institutes"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    seats: Mapped[int] = mapped_column(Integer)
    ends_at: Mapped[float] = mapped_column(Float)
    code: Mapped[str] = mapped_column(String(16), unique=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class InstituteMember(Base):
    """A student's seat in an institute's class. The account is the key, so a student is in
    at most one class at a time."""

    __tablename__ = "institute_members"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    institute_id: Mapped[int] = mapped_column(ForeignKey("institutes.id", ondelete="CASCADE"), index=True)
    joined_at: Mapped[float] = mapped_column(Float, default=time.time)


class InviteCode(Base):
    """An account's own invite code, which it gives to friends (see referral.py). It is made
    the first time the account asks for it and never changes."""

    __tablename__ = "invite_codes"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class Referral(Base):
    """One account that was made with another account's invite. The invited account is the
    key, so an account is invited by one person at most. `rewarded_at` is empty until the
    invited person hands in their first mock test; the tests each of the two was then given
    are written beside it (`inviter_tests` stays 0 when the inviter had already earned every
    reward an account may)."""

    __tablename__ = "referrals"

    invited_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    inviter_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    rewarded_at: Mapped[float | None] = mapped_column(Float)
    invited_tests: Mapped[int] = mapped_column(Integer, default=0)
    inviter_tests: Mapped[int] = mapped_column(Integer, default=0)


class RequestInvite(Base):
    """The invite that came with a request for an account, while new accounts wait for the
    admin (see approval.py). It is kept with the request and becomes a `Referral` when the
    admin approves and the account is made."""

    __tablename__ = "request_invites"

    request_id: Mapped[int] = mapped_column(ForeignKey("account_requests.id", ondelete="CASCADE"), primary_key=True)
    inviter_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)


class QuestionReport(Base):
    """Someone saying a question has a mistake in it, for the admin to look at (see reports.py).
    reason: "wrong_answer", "unclear", "typo" or "other". status: "open" until the admin has
    dealt with the question, then "closed". A guest's report outlives the guest: when they
    log in to their account the guest goes, and the report stays with nobody's name on it."""

    __tablename__ = "question_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    reason: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(8), default="open", index=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    closed_at: Mapped[float | None] = mapped_column(Float)


# One person has at most one open report on a question: reporting again changes it.
Index(
    "ux_question_reports_open",
    QuestionReport.question_id,
    QuestionReport.user_id,
    unique=True,
    sqlite_where=QuestionReport.status == "open",
    postgresql_where=QuestionReport.status == "open",
)
