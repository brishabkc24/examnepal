"""Signing in. Everyone starts as a guest, so nobody meets a sign-up wall;
a guest who signs up later keeps everything they have done."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import codes, referral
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
    # A friend's invite code, or the link it came in (see referral.py). Anything wrong with it is
    # passed over, so it is not checked here: a bad code must never stop a sign-up.
    invite: Any = None


class LoginBody(BaseModel):
    email: str
    password: str


class ProfileBody(BaseModel):
    name: str | None = None
    track: str | None = None


class PasswordBody(BaseModel):
    current: str
    password: str


class CodeBody(BaseModel):
    code: str = Field(max_length=40)


class ForgotBody(BaseModel):
    email: str


class ResetBody(BaseModel):
    email: str
    code: str = Field(max_length=40)
    password: str


def user_json(user: User) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "guest": user.email is None,
        "track": user.track,
    }


def who_json(request: Request, db: Session, user: User) -> dict:
    """The person, with what the app needs to know about email: "mail" says the host has
    set it up, "confirmed" that this account has nothing left to confirm (see codes.py)."""
    return {
        "user": user_json(user),
        "mail": codes.is_on(request.app),
        "confirmed": not codes.unconfirmed(request.app, db, user),
    }


def start_session(db: Session, user: User) -> str:
    token = new_session_token()
    db.add(AuthSession(key=session_key(token), user_id=user.id, expires_at=time.time() + SESSION_SECONDS))
    return token


def end_sessions(db: Session, user: User, keep: str | None = None) -> int:
    """Signs this person out everywhere, and says on how many devices. `keep` is the token
    of the one session to leave signed in."""
    gone = delete(AuthSession).where(AuthSession.user_id == user.id)
    if keep:
        gone = gone.where(AuthSession.key != session_key(keep))
    return db.execute(gone).rowcount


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
    inviter = referral.inviter_of(db, body.invite, me) if request.app.state.referral_tests else None
    if is_on(request.app, db):
        # No account yet: the admin approves it first. The person stays a guest until then.
        try:
            check_may_ask(db, email)
            asked = file_request(db, name, email, hash_password(password), asker)
            referral.note_request(db, asked, inviter)  # the invite waits with the request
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
    referral.record(db, inviter, user)
    if token is None:
        token = start_session(db, user)
    mail = codes.is_on(request.app)
    code = None
    if mail:
        # The account is theirs at once, but its email is to be confirmed with a code.
        codes.ask_to_confirm(db, user)
        try:
            code = codes.new_code(request.app, db, user, codes.CONFIRM)
        except codes.CodeError:
            pass  # no code this time: the app offers "send again"
    made = {"token": token, **who_json(request, db, user)}
    db.commit()  # before the email, so no database connection is held while it is sent
    if mail:
        made["sent"] = code is not None and codes.send_code(request.app, email, codes.CONFIRM, code)
    return made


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
    return {"token": token, **who_json(request, db, user)}


@router.post("/auth/logout")
def logout(request: Request, db: Session = Depends(get_db)) -> dict:
    token = bearer_token(request)
    if token:
        db.execute(delete(AuthSession).where(AuthSession.key == session_key(token)))
        db.commit()
    return {"ok": True}


@router.post("/auth/logout-all")
def logout_everywhere(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Signs the person out on every device, this one included."""
    ended = end_sessions(db, user)
    db.commit()
    return {"ok": True, "signed_out": ended}


@router.post("/auth/password")
def change_password(
    body: PasswordBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Changes the password. It asks for the current one, so a phone left unlocked is not
    enough, and signs out every other device."""
    if user.email is None:
        raise HTTPException(status_code=403, detail="Create an account first.")
    try:
        password = clean_password(body.password)
    except AccountError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    brake = request.app.state.login_brake  # the same brake as logging in: this too is a guess at the password
    wait = brake.wait(user.email)
    if wait:
        minutes = max(1, round(wait / 60))
        raise HTTPException(status_code=429, detail=f"Too many wrong passwords. Try again in {minutes} min.")
    if not check_password(body.current, user.password_hash):
        brake.failed(user.email)
        raise HTTPException(status_code=403, detail="That is not your current password.")
    brake.succeeded(user.email)
    user.password_hash = hash_password(password)
    codes.forget(db, user, codes.RESET)  # a reset code asked for under the old password no longer works
    ended = end_sessions(db, user, keep=bearer_token(request))
    db.commit()
    return {"ok": True, "signed_out": ended}


# ---------------------------------------------------------------- codes by email (see codes.py)


@router.post("/auth/verify")
def confirm_email(
    body: CodeBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Confirms the account's email with the code that was sent to it."""
    if codes.unconfirmed(request.app, db, user):
        try:
            codes.check_code(db, user, codes.CONFIRM, body.code)
        except codes.CodeError as error:
            db.commit()  # the wrong try stays counted
            raise HTTPException(status_code=400, detail=str(error)) from error
        db.commit()
    return who_json(request, db, user)


@router.post("/auth/verify/resend")
def send_confirm_code(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Sends the code again, or for the first time to an account the admin approved."""
    if not codes.unconfirmed(request.app, db, user):
        raise HTTPException(status_code=409, detail="Your email is already confirmed.")
    try:
        code = codes.new_code(request.app, db, user, codes.CONFIRM)
    except codes.CodeError as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    db.commit()  # before the email, so no database connection is held while it is sent
    if not codes.send_code(request.app, user.email, codes.CONFIRM, code):
        raise HTTPException(status_code=503, detail=codes.NOT_SENT)
    return {"sent": True}


@router.post("/auth/forgot")
def forgot_password(body: ForgotBody, request: Request, background: BackgroundTasks) -> dict:
    """Asks for a code to set a new password. The answer is the same whether or not there is
    an account with this email; the code is made and sent after the answer has gone."""
    if not codes.is_on(request.app):
        raise HTTPException(status_code=409, detail=codes.RESET_OFF)
    try:
        email = clean_email(body.email)
    except AccountError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not request.app.state.mail_throttle.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many requests from this network. Try again in a while.")
    background.add_task(codes.send_reset_code, request.app, email)
    return {"ok": True}


@router.post("/auth/reset")
def reset_password(body: ResetBody, request: Request, db: Session = Depends(get_db)) -> dict:
    """Sets a new password with the code from the email, and signs the account out everywhere.
    Every way of failing gets the same answer, so a guess learns nothing about the account."""
    if not codes.is_on(request.app):
        raise HTTPException(status_code=409, detail=codes.RESET_OFF)
    try:
        email = clean_email(body.email)
        password = clean_password(body.password)
    except AccountError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not request.app.state.reset_throttle.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many tries from this network. Try again in a while.")
    user = db.scalar(select(User).where(User.email == email))
    try:
        codes.check_code(db, user, codes.RESET, body.code)
    except codes.CodeError as error:
        db.commit()  # the wrong try stays counted
        raise HTTPException(status_code=400, detail=codes.WRONG_RESET) from error
    user.password_hash = hash_password(password)
    codes.forget(db, user, codes.CONFIRM)  # the code came by email, so the email is theirs
    end_sessions(db, user)
    request.app.state.login_brake.succeeded(email)
    db.commit()
    return {"ok": True}


@router.get("/me")
def me(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return who_json(request, db, user)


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
