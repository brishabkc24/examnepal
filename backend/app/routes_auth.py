"""Signing in. Everyone starts as a guest, so nobody meets a sign-up wall;
a guest who signs up later keeps everything they have done."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .accounts import (
    SESSION_SECONDS,
    AccountError,
    check_password,
    clean_email,
    clean_name,
    clean_password,
    hash_password,
    new_session_token,
    session_key,
)
from .approval import (
    TURNED_DOWN,
    WAITING,
    RequestError,
    check_may_ask,
    file_request,
    forget_requests,
    is_on,
    request_for_email,
    request_json,
    request_of_guest,
)
from .deps import bearer_token, client_ip, current_user, get_db, optional_user
from .models import AccountRequest, Attempt, AuthSession, Bookmark, Response, Track, User

router = APIRouter(prefix="/api")

# What a wrong email is checked against, so "no such account" takes as long as "wrong password".
_NOBODY = hash_password("nobody-has-this-password")


class SignupBody(BaseModel):
    name: str
    email: str
    password: str


class LoginBody(BaseModel):
    email: str
    password: str


class ProfileBody(BaseModel):
    name: str | None = None
    track: str | None = None


def user_json(user: User) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "guest": user.email is None,
        "track": user.track,
    }


def start_session(db: Session, user: User) -> str:
    token = new_session_token()
    db.add(AuthSession(key=session_key(token), user_id=user.id, expires_at=time.time() + SESSION_SECONDS))
    return token


def merge_guest(db: Session, guest: User, into: User) -> None:
    """Moves what a guest did on this device to the account they have just signed in to."""
    db.execute(update(Response).where(Response.user_id == guest.id).values(user_id=into.id))
    db.execute(update(Attempt).where(Attempt.user_id == guest.id).values(user_id=into.id))
    kept = set(db.scalars(select(Bookmark.question_id).where(Bookmark.user_id == into.id)))
    for bookmark in db.scalars(select(Bookmark).where(Bookmark.user_id == guest.id)).all():
        if bookmark.question_id not in kept:
            db.add(Bookmark(user_id=into.id, question_id=bookmark.question_id, created_at=bookmark.created_at))
        db.delete(bookmark)
    if into.track is None:
        into.track = guest.track
    db.execute(delete(AuthSession).where(AuthSession.user_id == guest.id))
    # A request this guest made stays, but no longer points at a person who is about to go.
    db.execute(update(AccountRequest).where(AccountRequest.guest_id == guest.id).values(guest_id=None))
    db.flush()
    db.delete(guest)


@router.post("/auth/guest")
def guest(request: Request, db: Session = Depends(get_db)) -> dict:
    if not request.app.state.guest_throttle.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many new visitors from this network. Try again in a while.")
    user = User(name="Guest")
    db.add(user)
    db.flush()
    token = start_session(db, user)
    db.commit()
    return {"token": token, "user": user_json(user)}


@router.post("/auth/signup")
def signup(
    body: SignupBody,
    request: Request,
    db: Session = Depends(get_db),
    me: User | None = Depends(optional_user),
):
    try:
        name = clean_name(body.name)
        email = clean_email(body.email)
        password = clean_password(body.password)
    except AccountError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not request.app.state.signup_throttle.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many new accounts from this network. Try again in a while.")
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(status_code=409, detail="There is already an account with this email. Log in instead.")

    asker = me if me is not None and me.email is None else None
    if is_on(request.app, db):
        # No account yet: the admin approves it first. The person stays a guest until then.
        try:
            check_may_ask(db, email)
            asked = file_request(db, name, email, hash_password(password), asker)
        except RequestError as error:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(error)) from error
        except IntegrityError as error:  # two requests for one email at the same moment
            db.rollback()
            raise HTTPException(status_code=409, detail="A request for this email is already waiting for approval.") from error
        db.commit()
        return JSONResponse(status_code=202, content={"pending": True, "request": request_json(asked)})

    forget_requests(db, email)
    if asker is not None:
        user = me  # a guest signing up keeps their progress
        token = bearer_token(request)
    else:
        user = User(name=name)
        db.add(user)
        token = None
    user.name = name
    user.email = email
    user.password_hash = hash_password(password)
    try:
        db.flush()
    except IntegrityError as error:  # two sign-ups for one email at the same moment
        db.rollback()
        raise HTTPException(status_code=409, detail="There is already an account with this email.") from error
    if token is None:
        token = start_session(db, user)
    db.commit()
    return {"token": token, "user": user_json(user)}


@router.post("/auth/login")
def login(
    body: LoginBody,
    request: Request,
    db: Session = Depends(get_db),
    me: User | None = Depends(optional_user),
) -> dict:
    try:
        email = clean_email(body.email)
    except AccountError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    brake = request.app.state.login_brake
    wait = brake.wait(email)
    if wait:
        minutes = max(1, round(wait / 60))
        raise HTTPException(status_code=429, detail=f"Too many wrong passwords. Try again in {minutes} min.")
    # The brake above is per email; this one is per address, so one password cannot be tried on many emails.
    if not request.app.state.login_throttle.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many logins from this network. Try again in a while.")
    user = db.scalar(select(User).where(User.email == email))
    asked = request_for_email(db, email) if user is None else None
    if asked is not None and asked.status == "approved":
        asked = None
    stored = user.password_hash if user else asked.password_hash if asked else _NOBODY
    if not check_password(body.password, stored) or (user is None and asked is None):
        brake.failed(email)
        raise HTTPException(status_code=401, detail="Wrong email or password.")
    brake.succeeded(email)
    if user is None:
        # The right password for an account the admin has not approved: say so, sign nobody in.
        raise HTTPException(status_code=403, detail=WAITING if asked.status == "pending" else TURNED_DOWN)
    if me is not None and me.email is None and me.id != user.id:
        merge_guest(db, me, user)
    token = start_session(db, user)
    db.commit()
    return {"token": token, "user": user_json(user)}


@router.post("/auth/logout")
def logout(request: Request, db: Session = Depends(get_db)) -> dict:
    token = bearer_token(request)
    if token:
        db.execute(delete(AuthSession).where(AuthSession.key == session_key(token)))
        db.commit()
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    return {"user": user_json(user)}


@router.get("/me/request")
def my_request(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Whether new accounts wait for approval, and the request made from this device, if any."""
    asked = request_of_guest(db, user) if user.email is None else None
    return {"approval": is_on(request.app, db), "request": request_json(asked) if asked else None}


@router.patch("/me")
def update_me(body: ProfileBody, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    if body.name is not None:
        try:
            user.name = clean_name(body.name)
        except AccountError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
    if body.track is not None:
        if db.scalar(select(Track.id).where(Track.slug == body.track)) is None:
            raise HTTPException(status_code=400, detail="There is no such exam.")
        user.track = body.track
    db.commit()
    return {"user": user_json(user)}
