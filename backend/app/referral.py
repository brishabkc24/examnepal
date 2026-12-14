"""Invites: a student invites a friend, and both get free mock tests.

Every account has an invite code of its own, made like a class code (institutes.py) so it
can be read aloud and typed on a phone. The Account page shows it inside a link,
https://<site>/?invite=CODE. A friend who opens the link, or types the code when signing
up, is written down as invited by that account.

The reward is paid when the invited person hands in their first mock test, not when they
sign up: both wallets get EXAMAPP_REFERRAL_TESTS tests (2 unless set; 0 switches invites
off altogether). An account made only to collect a reward has to sit a test first, and
where email is set up it cannot start one before its email is confirmed (codes.py).

The rules:

  - Nobody invites themselves: a code typed by its own owner is passed over.
  - An account is invited by one person at most, and only at the moment it is made. Where
    the admin approves new accounts (approval.py) that moment is the approval, so the invite
    waits with the request until then.
  - The reward for a pair is paid once, however many tests follow and even if two requests
    hand in at the same moment.
  - An inviter earns at most MAX_REWARDS rewards. Friends invited after that still get theirs.
  - A wrong or unknown code never stops a sign-up. It is passed over without a word, so
    guessing at codes learns nothing; sign-ups are already limited for each address.

Mock tests that are open to everyone, free access and a class do not stop the reward: the
tests are added to the wallet all the same and wait there.
"""

from __future__ import annotations

import re
import secrets
import time

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from . import institutes
from .billing import add_tests
from .institutes import CODE_LENGTH, CODE_LETTERS, show_code
from .models import AccountRequest, InviteCode, Referral, RequestInvite, User, WalletEntry

MAX_REWARDS = 20  # the most rewards one inviter earns
MAX_TYPED = 300  # how much of what was typed in place of a code is read
KIND = "referral"  # how the reward is marked in the wallet's history

_IN_A_LINK = re.compile(r"invite=([^&#\s]*)", re.IGNORECASE)


def clean_code(value: object) -> str:
    """An invite code as it is kept, from what was typed. Someone may paste the whole link
    where the code was asked for: then the code is taken out of it."""
    if not isinstance(value, str):
        return ""
    text = value[:MAX_TYPED]
    in_a_link = _IN_A_LINK.search(text)
    return institutes.clean_code(in_a_link.group(1) if in_a_link else text)


def first_name(name: str) -> str:
    """What a friend is called in the wallet's history: the first word of their name."""
    return (name.split() or ["A friend"])[0]


def new_code(db: Session) -> str:
    """A code that no account has."""
    while True:
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
        if db.scalar(select(InviteCode.user_id).where(InviteCode.code == code)) is None:
            return code


def code_of(db: Session, user: User) -> str:
    """This account's invite code, made now if it has none yet."""
    held = db.get(InviteCode, user.id)
    if held is None:
        held = InviteCode(user_id=user.id, code=new_code(db))
        db.add(held)
        db.flush()
    return held.code


def inviter_of(db: Session, typed: object, asking: User | None = None) -> User | None:
    """The account whose invite code this is, or None: for no code, a wrong code, and a
    code typed by its own owner (`asking` is the person signed in on the device)."""
    code = clean_code(typed)
    if len(code) != CODE_LENGTH:
        return None
    inviter = db.scalar(select(User).join(InviteCode, InviteCode.user_id == User.id).where(InviteCode.code == code))
    if inviter is None or inviter.email is None:
        return None
    if asking is not None and asking.id == inviter.id:
        return None
    return inviter


def record(db: Session, inviter: User | None, user: User, now: float | None = None) -> bool:
    """Writes down that the account just made for `user` was invited by `inviter`. Returns
    whether it was: not without an inviter, not for oneself, and not for an account that
    someone has invited already."""
    if inviter is None or inviter.email is None or user.email is None or inviter.id == user.id:
        return False
    if db.get(Referral, user.id) is not None:
        return False
    db.add(Referral(invited_id=user.id, inviter_id=inviter.id, created_at=time.time() if now is None else now))
    db.flush()
    return True


def note_request(db: Session, request: AccountRequest, inviter: User | None) -> None:
    """Keeps the invite with a request for an account until the admin decides. The newest
    request counts: asking again with another code, or with none, replaces what was kept."""
    kept = db.get(RequestInvite, request.id)
    if inviter is None:
        if kept is not None:
            db.delete(kept)
    elif kept is None:
        db.add(RequestInvite(request_id=request.id, inviter_id=inviter.id))
    else:
        kept.inviter_id = inviter.id
    db.flush()


def carry(db: Session, request: AccountRequest, user: User) -> None:
    """The admin has approved a request and its account is made: the invite that waited
    with the request becomes the account's."""
    kept = db.get(RequestInvite, request.id)
    if kept is None:
        return
    record(db, db.get(User, kept.inviter_id), user)
    db.delete(kept)
    db.flush()


def _hold(db: Session, inviter_id: int) -> None:
    """Keeps the inviter's code row to this request until it is saved, so two friends
    handing in at the same moment cannot both take the inviter's last reward."""
    db.execute(update(InviteCode).where(InviteCode.user_id == inviter_id).values(code=InviteCode.code))


def rewards_earned(db: Session, inviter_id: int) -> int:
    return (
        db.scalar(
            select(func.count()).select_from(Referral).where(Referral.inviter_id == inviter_id, Referral.inviter_tests > 0)
        )
        or 0
    )


def reward(db: Session, user_id: int, tests: int, now: float | None = None) -> bool:
    """Called when this person hands in a mock test. If they were invited and the reward
    has not been paid, pays it: `tests` tests to them, and as many to the friend who
    invited them unless that friend has earned every reward an account may. Returns
    whether a reward was paid."""
    if tests <= 0:
        return False
    owed = db.get(Referral, user_id)
    if owed is None or owed.rewarded_at is not None:
        return False
    now = time.time() if now is None else now
    # Only one request may turn an unpaid invite into a paid one, so the tests are added once.
    won = db.execute(
        update(Referral)
        .where(Referral.invited_id == user_id, Referral.rewarded_at.is_(None))
        .values(rewarded_at=now, invited_tests=tests)
    )
    if not won.rowcount:
        return False
    invited, inviter = db.get(User, user_id), db.get(User, owed.inviter_id)
    if invited is None or inviter is None:
        return False
    add_tests(db, invited.id, tests, KIND, f"You joined with {first_name(inviter.name)}'s invite")
    _hold(db, inviter.id)
    if rewards_earned(db, inviter.id) < MAX_REWARDS:
        db.execute(update(Referral).where(Referral.invited_id == invited.id).values(inviter_tests=tests))
        add_tests(db, inviter.id, tests, KIND, f"{first_name(invited.name)} joined with your invite")
    db.flush()
    return True


def summary(db: Session, user: User, tests: int, code: str | None) -> dict:
    """What the app shows about invites: whether they are on and what a reward is, and for
    an account its code, how many friends have joined with it and what it has earned.
    `invited_by` is the friend who invited this account, by first name."""
    told: dict = {
        "on": tests > 0,
        "tests": tests,
        "max_rewards": MAX_REWARDS,
        "code": show_code(code) if code else None,
        "joined": 0,
        "rewards": 0,
        "earned": 0,
        "invited_by": None,
    }
    if tests <= 0 or user.email is None:
        return told
    joined, rewards, earned = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(case((Referral.inviter_tests > 0, 1), else_=0)), 0),
            func.coalesce(func.sum(Referral.inviter_tests), 0),
        ).where(Referral.inviter_id == user.id)
    ).one()
    told.update(joined=joined, rewards=int(rewards), earned=int(earned))
    mine = db.get(Referral, user.id)
    inviter = db.get(User, mine.inviter_id) if mine is not None else None
    if inviter is not None:
        told["invited_by"] = {
            "name": first_name(inviter.name),
            "rewarded": mine.rewarded_at is not None,
            "tests": mine.invited_tests,
        }
    return told


def figures(db: Session) -> dict:
    """The admin's numbers: tests given as rewards, accounts made with an invite, and how
    many of those have had their reward."""
    count = lambda query: db.scalar(query) or 0  # noqa: E731
    return {
        "tests": count(select(func.coalesce(func.sum(WalletEntry.tests), 0)).where(WalletEntry.kind == KIND)),
        "joined": count(select(func.count()).select_from(Referral)),
        "rewarded": count(select(func.count()).select_from(Referral).where(Referral.rewarded_at.is_not(None))),
    }
