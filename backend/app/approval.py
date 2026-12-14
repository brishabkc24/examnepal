"""New accounts that wait for the admin.

While approval is on, signing up does not make an account: it files a request. The admin sees the requests on the admin page and
approves or turns down each one. Approving is what makes the account; until then the
person stays a guest and can practise, but cannot log in or sit a mock test.

Accounts that existed before approval was switched on are not touched.

Where the host has set up email, an approved account still has its email to confirm
before its first mock test: the admin decides who gets an account, the code sent to the
email shows it is really theirs (see codes.py).

Approval is on to begin with (EXAMAPP_APPROVE_ACCOUNTS=off starts it off). The admin can
switch it from the admin page at any time: "accept new accounts automatically" is
approval off. What the admin chose is kept in the database and wins over the setting
from then on. Requests already waiting when approval is switched off stay on the
admin's list, to be decided by hand.
"""

from __future__ import annotations

import time

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import referral
from .models import AccountRequest, Setting, User

MAX_WAITING = 2000  # requests that may wait at once, so the admin's list cannot be flooded

WAITING = "Your account is waiting for the admin's approval. Try again a little later."
TURNED_DOWN = "Your request for an account was not approved. You can ask again from Sign up."


SWITCH = "approve_accounts"  # the key of the admin's choice in the settings table


def is_on(app, db: Session) -> bool:
    """Do new accounts wait for the admin just now?"""
    if not app.state.can_approve:
        return False  # no admin page, so nobody could approve
    chosen = db.get(Setting, SWITCH)
    return app.state.approval if chosen is None else chosen.value == "on"


def switch(db: Session, on: bool) -> None:
    chosen = db.get(Setting, SWITCH)
    if chosen is None:
        chosen = Setting(key=SWITCH)
        db.add(chosen)
    chosen.value = "on" if on else "off"
    db.flush()


class RequestError(Exception):
    """A request that cannot be filed or decided. The message is shown to the person."""


def request_json(request: AccountRequest) -> dict:
    return {
        "id": request.id,
        "name": request.name,
        "email": request.email,
        "status": request.status,
        "asked_at": request.created_at,
        "decided_at": request.decided_at,
    }


def request_for_email(db: Session, email: str) -> AccountRequest | None:
    return db.scalar(select(AccountRequest).where(AccountRequest.email == email))


def request_of_guest(db: Session, guest: User) -> AccountRequest | None:
    """The request made from this device, if it is still waiting or was turned down."""
    return db.scalar(
        select(AccountRequest)
        .where(AccountRequest.guest_id == guest.id, AccountRequest.status.in_(("pending", "rejected")))
        .order_by(AccountRequest.created_at.desc())
        .limit(1)
    )


def waiting_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(AccountRequest).where(AccountRequest.status == "pending")) or 0


def check_may_ask(db: Session, email: str) -> None:
    """The cheap checks, made before the password is hashed."""
    existing = request_for_email(db, email)
    if existing is not None and existing.status == "pending":
        raise RequestError("A request for this email is already waiting for approval.")
    if waiting_count(db) >= MAX_WAITING:
        raise RequestError("Too many requests are waiting just now. Try again tomorrow.")


def file_request(db: Session, name: str, email: str, password_hash: str, guest: User | None) -> AccountRequest:
    """Files a request for an account. A request that was turned down may be made again."""
    check_may_ask(db, email)
    request = request_for_email(db, email)
    if guest is not None:
        # One request a device: asking again (after a mistyped email, say) replaces the earlier one.
        db.execute(
            delete(AccountRequest).where(
                AccountRequest.guest_id == guest.id, AccountRequest.status == "pending", AccountRequest.email != email
            )
        )
    if request is None:
        request = AccountRequest(email=email)
        db.add(request)
    request.name = name
    request.password_hash = password_hash
    request.guest_id = guest.id if guest is not None else None
    request.status = "pending"
    request.created_at = time.time()
    request.decided_at = None
    db.flush()
    return request


def approve(db: Session, request: AccountRequest) -> User:
    """Makes the account. The guest who asked becomes it, so their progress is kept and the
    device they asked from is signed in the next time it opens the app."""
    if request.status == "approved":
        raise RequestError("This request was already approved.")
    if not request.password_hash:
        raise RequestError("This request can no longer be approved. Ask them to sign up again.")
    if db.scalar(select(User.id).where(User.email == request.email)) is not None:
        raise RequestError("There is already an account with this email.")
    guest = db.get(User, request.guest_id) if request.guest_id is not None else None
    # Only the very guest who asked: not one who has since become someone else, and not a
    # later visitor who happens to have been given the same number.
    if guest is not None and (guest.email is not None or guest.created_at > request.created_at):
        guest = None
    user = guest
    if user is None:
        user = User(name=request.name)
        db.add(user)
    user.name = request.name
    user.email = request.email
    user.password_hash = request.password_hash
    request.status = "approved"
    request.decided_at = time.time()
    request.password_hash = ""
    db.flush()
    request.guest_id = user.id
    referral.carry(db, request, user)  # an invite that came with the request is the account's from now
    return user


def reject(db: Session, request: AccountRequest) -> None:
    if request.status == "approved":
        raise RequestError("This request was already approved.")
    request.status = "rejected"
    request.decided_at = time.time()
    db.flush()


def forget_requests(db: Session, email: str) -> None:
    """An account now exists for this email, made without a request: drop any left over."""
    db.execute(delete(AccountRequest).where(AccountRequest.email == email, AccountRequest.status != "approved"))
