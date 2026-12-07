"""What the routes share: a database session, the signed-in person, the admin check."""

from __future__ import annotations

import time
from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .accounts import admin_token_valid, network_address, session_key
from .models import AuthSession, User

SEEN_EVERY_SECONDS = 60 * 60  # how often "last seen" is written, so reading does not cost a write each time


def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.sessions() as db:
        yield db


def client_ip(request: Request) -> str:
    """The visitor's address, which the limits on guessing count by.

    Behind a host's proxy the connection comes from the proxy, and the visitor's address
    arrives in a header. X-Forwarded-For cannot be used for this: a visitor may send one
    of their own and the proxy only adds to it. So the server is told (EXAMAPP_CLIENT_IP_HEADER)
    which header the host itself writes, and trusts that one alone.
    """
    header = request.app.state.client_ip_header
    if header:
        address = network_address(request.headers.get(header))
        if address:
            return address
    peer = request.client.host if request.client else ""
    return network_address(peer) or peer or "unknown"


def bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header[:7].lower() != "bearer ":
        return None
    return header[7:].strip() or None


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    token = bearer_token(request)
    if token is None:
        return None
    session = db.get(AuthSession, session_key(token))
    now = time.time()
    if session is None or session.expires_at <= now:
        return None
    user = db.get(User, session.user_id)
    if user is not None and now - user.seen_at > SEEN_EVERY_SECONDS:
        user.seen_at = now
        db.commit()
    return user


def current_user(user: User | None = Depends(optional_user)) -> User:
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in again.")
    return user


def require_admin(request: Request) -> None:
    password = request.app.state.admin_password
    if not password:
        raise HTTPException(status_code=404, detail="The admin page is switched off.")
    if not admin_token_valid(request.headers.get("x-admin-token"), password):
        raise HTTPException(status_code=401, detail="Sign in as the admin first.")
