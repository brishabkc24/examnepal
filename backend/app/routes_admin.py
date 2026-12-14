"""The admin page's API: a look at the numbers, adding, fixing and hiding questions, and
the questions people have reported.

The page is on only when EXAMAPP_ADMIN_PASSWORD is set to twelve characters or
more. Signing in returns a pass that the page sends back in X-Admin-Token.
"""

from __future__ import annotations

import hmac
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import codes, referral
from .accounts import AccountError, admin_token, clean_email
from .approval import RequestError, approve, is_on, reject, request_json, switch, waiting_count
from .billing import add_tests, allowance, free_for_all, set_free_access, set_free_for_all
from .board import winners_json
from .catalog import QuestionError, add_questions, clean_question, question_uid, subjects_of
from .deps import client_ip, get_db, require_admin
from .models import (
    AccountRequest,
    Attempt,
    FreeAccess,
    Payment,
    Question,
    QuestionReport,
    Response,
    Subject,
    Test,
    Track,
    User,
    Wallet,
    WalletEntry,
)
from .reports import close_reports, reported_count
from .routes_study import pool_sizes, test_ready, topic_sizes

router = APIRouter(prefix="/api/admin")
guarded = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])

DAY = 86400
PAGE_SIZE = 25
MAX_IMPORT = 2000
MAX_LISTED = 200  # requests shown at once; the rest appear as these are decided
MAX_SAID = 20  # reports shown under one question, the newest; the count beside them is of all
MAX_ID = 2**31 - 1
MAX_PAGE = 1_000_000  # far past the last page of the largest list, and small enough for the database to count to


class LoginBody(BaseModel):
    username: str = Field(default="", max_length=100)
    password: str = Field(max_length=500)


class QuestionBody(BaseModel):
    track: str
    question: dict


class GrantBody(BaseModel):
    email: str
    tests: int = Field(ge=1, le=1000)
    note: str = Field(default="", max_length=200)


class ImportBody(BaseModel):
    track: str
    questions: list[dict] = Field(max_length=MAX_IMPORT)


def _track(db: Session, slug: str) -> Track:
    track = db.scalar(select(Track).where(Track.slug == slug))
    if track is None:
        raise HTTPException(status_code=404, detail="There is no such exam.")
    return track


def admin_question_json(question: Question, subject_slug: str) -> dict:
    return {
        "id": question.id,
        "subject": subject_slug,
        "topic": question.topic,
        "kind": question.kind,
        "lang": question.lang,
        "difficulty": question.difficulty,
        "text": question.text,
        "options": question.options,
        "answer": question.answer,
        "explanation": question.explanation,
        "active": question.active,
    }


@router.get("/status")
def status(request: Request) -> dict:
    state = request.app.state
    return {"enabled": bool(state.admin_password), "username": bool(state.admin_password and state.admin_user)}


@router.post("/login")
def login(body: LoginBody, request: Request) -> dict:
    password = request.app.state.admin_password
    username = request.app.state.admin_user
    if not password:
        raise HTTPException(status_code=404, detail="The admin page is switched off.")
    if not request.app.state.admin_throttle.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many tries. Wait a quarter of an hour.")
    # Both are always compared, so the time taken does not say which one was wrong.
    right_password = hmac.compare_digest(body.password.encode(), password.encode())
    right_name = not username or hmac.compare_digest(body.username.strip().lower().encode(), username.encode())
    if not (right_password and right_name):
        wrong = "Wrong admin username or password." if username else "That is not the admin password."
        raise HTTPException(status_code=401, detail=wrong)
    return {"token": admin_token(password)}


@guarded.get("/overview")
def overview(request: Request, db: Session = Depends(get_db)) -> dict:
    now = time.time()
    count = lambda query: db.scalar(query) or 0  # noqa: E731
    people = select(func.count()).select_from(User)
    counts: dict[tuple[int, str, bool], int] = {}
    for subject_id, kind, active, total in db.execute(
        select(Question.subject_id, Question.kind, Question.active, func.count()).group_by(
            Question.subject_id, Question.kind, Question.active
        )
    ):
        counts[(subject_id, kind, active)] = total
    pools = pool_sizes(db)
    by_topic = topic_sizes(db)
    all_subjects = db.scalars(select(Subject).order_by(Subject.position)).all()
    all_tests = db.scalars(select(Test).where(Test.active).order_by(Test.position)).all()

    tracks = []
    for track in db.scalars(select(Track).order_by(Track.position)):
        subjects = [subject for subject in all_subjects if subject.track_id == track.id]
        by_slug = {subject.slug: subject for subject in subjects}
        tests = []
        for test in all_tests:
            if test.track_id != track.id:
                continue
            needed: dict[str, int] = {}
            for section in test.sections:
                needed[section["subject"]] = needed.get(section["subject"], 0) + section["count"]
            short = [
                {"subject": by_slug[slug].name, "have": pools.get(by_slug[slug].id, 0), "need": need}
                for slug, need in needed.items()
                if pools.get(by_slug[slug].id, 0) < need
            ]
            ready = not short and test_ready(test, by_slug, pools, by_topic)  # also enough in the topics a section keeps to
            tests.append({"slug": test.slug, "name": test.name, "ready": ready, "short": short})
        tracks.append(
            {
                "slug": track.slug,
                "name": track.name,
                "subjects": [
                    {
                        "slug": subject.slug,
                        "name": subject.name,
                        "mcq": counts.get((subject.id, "mcq", True), 0),
                        "qa": counts.get((subject.id, "qa", True), 0),
                        "hidden": counts.get((subject.id, "mcq", False), 0) + counts.get((subject.id, "qa", False), 0),
                    }
                    for subject in subjects
                ],
                "tests": tests,
                "scorers": winners_json(db, track.id, now),
            }
        )
    return {
        "people": {
            "total": count(people),
            "accounts": count(people.where(User.email.is_not(None))),
            "active_today": count(people.where(User.seen_at > now - DAY)),
            "new_this_week": count(people.where(User.created_at > now - 7 * DAY)),
        },
        "billing": {
            "free_used": count(select(func.coalesce(func.sum(Wallet.free_used), 0))),
            "paid_used": count(select(func.count()).select_from(WalletEntry).where(WalletEntry.kind == "paid")),
            "unused": count(select(func.coalesce(func.sum(Wallet.credits), 0))),
            "granted": count(select(func.coalesce(func.sum(WalletEntry.tests), 0)).where(WalletEntry.kind == "grant")),
            "payments": count(select(func.count()).select_from(Payment).where(Payment.status == "paid")),
            "rupees": count(select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.status == "paid")),
            "free_access": count(select(func.count()).select_from(FreeAccess)),
        },
        # Tests given as rewards for invites (see referral.py); "on" is false while invites are switched off.
        "referral": {"on": request.app.state.referral_tests > 0, **referral.figures(db)},
        "approval": {"on": is_on(request.app, db), "waiting": waiting_count(db)},
        "free_for_all": free_for_all(db),
        "reports": {"waiting": reported_count(db)},
        "answers": count(select(func.count()).select_from(Response)),
        "tests_taken": count(select(func.count()).select_from(Attempt).where(Attempt.submitted_at.is_not(None))),
        "tracks": tracks,
    }


@guarded.get("/questions")
def questions(
    track: str,
    subject: str | None = None,
    kind: Literal["mcq", "qa"] | None = None,
    show: Literal["live", "hidden", "all"] = "live",
    q: str | None = None,
    page: int = Query(1, ge=1, le=MAX_PAGE),
    db: Session = Depends(get_db),
) -> dict:
    subjects = subjects_of(db, _track(db, track))
    slugs = {item.id: slug for slug, item in subjects.items()}
    wanted = [subjects[subject].id] if subject in subjects else list(slugs)
    where = [Question.subject_id.in_(wanted)]
    if kind:
        where.append(Question.kind == kind)
    if show != "all":
        where.append(Question.active.is_(show == "live"))
    if q and q.strip():
        needle = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append(Question.text.ilike(f"%{needle}%", escape="\\"))
    total = db.scalar(select(func.count()).select_from(Question).where(*where)) or 0
    rows = db.scalars(
        select(Question).where(*where).order_by(Question.id.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)
    )
    return {
        "total": total,
        "page": page,
        "pages": max(1, -(-total // PAGE_SIZE)),
        "questions": [admin_question_json(row, slugs[row.subject_id]) for row in rows],
    }


@guarded.post("/questions")
def create_question(body: QuestionBody, db: Session = Depends(get_db)) -> dict:
    track = _track(db, body.track)
    try:
        item = clean_question(body.question, subjects_of(db, track).keys())
    except QuestionError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    added, _ = add_questions(db, track, [item])
    if not added:
        raise HTTPException(status_code=409, detail="This question is already in the bank.")
    db.commit()
    return {"added": 1}


@guarded.put("/questions/{question_id}")
def update_question(
    body: QuestionBody, question_id: int = Path(ge=1, le=MAX_ID), db: Session = Depends(get_db)
) -> dict:
    question = db.get(Question, question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="There is no such question.")
    track = _track(db, body.track)
    subjects = subjects_of(db, track)
    try:
        item = clean_question(body.question, subjects.keys())
    except QuestionError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    uid = question_uid(track.slug, item["subject"], item["text"])
    if db.scalar(select(Question.id).where(Question.uid == uid, Question.id != question.id)) is not None:
        raise HTTPException(status_code=409, detail="Another question already has this text.")
    question.uid = uid
    question.subject_id = subjects[item["subject"]].id
    for field in ("topic", "kind", "lang", "difficulty", "text", "options", "answer", "explanation"):
        setattr(question, field, item[field])
    db.commit()
    return {"question": admin_question_json(question, item["subject"])}


@guarded.delete("/questions/{question_id}")
def hide_question(question_id: int = Path(ge=1, le=MAX_ID), db: Session = Depends(get_db)) -> dict:
    """Takes a question out of practice and new tests. It stays in old results.
    Reports on it are closed: hiding it is the admin's answer to them."""
    question = db.get(Question, question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="There is no such question.")
    question.active = False
    close_reports(db, question.id)
    db.commit()
    return {"active": False}


@guarded.post("/questions/{question_id}/restore")
def restore_question(question_id: int = Path(ge=1, le=MAX_ID), db: Session = Depends(get_db)) -> dict:
    question = db.get(Question, question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="There is no such question.")
    question.active = True
    db.commit()
    return {"active": True}


@guarded.get("/reports")
def reports(db: Session = Depends(get_db)) -> dict:
    """The questions people have reported, most-reported first, each with what was said about it."""
    reporters = func.count()
    latest = func.max(QuestionReport.id)
    counts = dict(
        db.execute(
            select(QuestionReport.question_id, reporters)
            .where(QuestionReport.status == "open")
            .group_by(QuestionReport.question_id)
            .order_by(reporters.desc(), latest.desc())
            .limit(MAX_LISTED)
        ).all()
    )
    said: dict[int, list[dict]] = {}
    found: dict[int, dict] = {}
    if counts:
        for report in db.scalars(
            select(QuestionReport)
            .where(QuestionReport.status == "open", QuestionReport.question_id.in_(list(counts)))
            .order_by(QuestionReport.id.desc())
        ):
            notes = said.setdefault(report.question_id, [])
            if len(notes) < MAX_SAID:
                notes.append({"reason": report.reason, "note": report.note, "at": report.created_at})
        for question, subject, track in db.execute(
            select(Question, Subject, Track)
            .join(Subject, Subject.id == Question.subject_id)
            .join(Track, Track.id == Subject.track_id)
            .where(Question.id.in_(list(counts)))
        ):
            found[question.id] = {
                **admin_question_json(question, subject.slug),
                "track": track.slug,
                "exam": track.name,
                "subject_name": subject.name,
                "count": counts[question.id],
                "reports": said.get(question.id, []),
            }
    return {"questions": [found[question_id] for question_id in counts if question_id in found], "total": reported_count(db)}


@guarded.post("/reports/{question_id}/close")
def close_question_reports(question_id: int = Path(ge=1, le=MAX_ID), db: Session = Depends(get_db)) -> dict:
    """The admin has dealt with this question (fixed it, or found nothing wrong): its
    reports leave the list. A report made after this opens it again."""
    if db.get(Question, question_id) is None:
        raise HTTPException(status_code=404, detail="There is no such question.")
    closed = close_reports(db, question_id)
    db.commit()
    return {"closed": closed, "waiting": reported_count(db)}


def _request(db: Session, request_id: int) -> AccountRequest:
    asked = db.get(AccountRequest, request_id)
    if asked is None:
        raise HTTPException(status_code=404, detail="There is no such request.")
    return asked


@guarded.get("/requests")
def account_requests(db: Session = Depends(get_db)) -> dict:
    """The people asking for an account, longest wait first, and those turned down lately."""

    def listed(status: str, order) -> list[dict]:
        rows = db.scalars(select(AccountRequest).where(AccountRequest.status == status).order_by(order).limit(MAX_LISTED))
        return [request_json(row) for row in rows]

    return {
        "waiting": listed("pending", AccountRequest.created_at),
        "turned_down": listed("rejected", AccountRequest.decided_at.desc()),
        "waiting_total": waiting_count(db),
    }


@guarded.post("/requests/{request_id}/approve")
def approve_request(request: Request, request_id: int = Path(ge=1, le=MAX_ID), db: Session = Depends(get_db)) -> dict:
    """Makes the account the person asked for. From now on they can log in. Where email is
    set up the account still has its email to confirm, which the app asks for when the
    person next opens it (see codes.py)."""
    asked = _request(db, request_id)
    try:
        user = approve(db, asked)
        if codes.is_on(request.app):
            codes.ask_to_confirm(db, user)
        db.commit()
    except RequestError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    except IntegrityError as error:  # the same request approved twice at the same moment
        db.rollback()
        raise HTTPException(status_code=409, detail="There is already an account with this email.") from error
    return {"approved": True, "name": user.name, "email": user.email}


@guarded.post("/requests/{request_id}/reject")
def reject_request(request_id: int = Path(ge=1, le=MAX_ID), db: Session = Depends(get_db)) -> dict:
    asked = _request(db, request_id)
    try:
        reject(db, asked)
    except RequestError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    db.commit()
    return {"approved": False, "name": asked.name, "email": asked.email}


class ApprovalBody(BaseModel):
    on: bool


@guarded.post("/approval")
def set_approval(body: ApprovalBody, db: Session = Depends(get_db)) -> dict:
    """The admin's switch: on, each new account waits for approval; off, new accounts are
    accepted automatically. Requests already waiting are left for the admin to decide."""
    switch(db, body.on)
    db.commit()
    return {"on": body.on, "waiting": waiting_count(db)}


@guarded.post("/free-for-all")
def set_free_tests(body: ApprovalBody, db: Session = Depends(get_db)) -> dict:
    """The admin's switch: on, every account sits every mock test for nothing and no wallet is
    touched; off, the free tests and the price apply again. Nothing anyone holds is lost."""
    set_free_for_all(db, body.on)
    db.commit()
    return {"on": body.on}


@guarded.post("/grant")
def grant_tests(body: GrantBody, request: Request, db: Session = Depends(get_db)) -> dict:
    """Gives an account some tests, for someone who paid by hand or is owed a favour."""
    try:
        email = clean_email(body.email)
    except AccountError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        raise HTTPException(status_code=404, detail="There is no account with this email.")
    add_tests(db, user.id, body.tests, "grant", body.note or "given by the admin")
    db.commit()
    return {"name": user.name, "email": user.email, "given": body.tests, "allowance": allowance(db, user, request.app.state.pricing)}


class FreeAccessBody(BaseModel):
    email: str
    on: bool = True
    note: str = Field(default="", max_length=200)


def _free_access_list(db: Session) -> list[dict]:
    rows = db.execute(
        select(User.name, User.email, FreeAccess.created_at, FreeAccess.note)
        .join(FreeAccess, FreeAccess.user_id == User.id)
        .order_by(FreeAccess.created_at.desc())
        .limit(MAX_LISTED)
    )
    return [{"name": name, "email": email, "since": since, "note": note} for name, email, since, note in rows]


@guarded.get("/free-access")
def free_access_list(db: Session = Depends(get_db)) -> dict:
    """The accounts the admin has given every mock test for nothing, newest first."""
    return {"people": _free_access_list(db)}


@guarded.post("/free-access")
def free_access(body: FreeAccessBody, db: Session = Depends(get_db)) -> dict:
    """The admin's permission: with it an account sits every mock test of every exam for
    nothing, as many as they like, until the admin takes it away (`on: false`)."""
    try:
        email = clean_email(body.email)
    except AccountError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        raise HTTPException(status_code=404, detail="There is no account with this email.")
    set_free_access(db, user, body.on, body.note)
    db.commit()
    return {"name": user.name, "email": user.email, "on": body.on, "people": _free_access_list(db)}


@guarded.post("/import")
def import_questions(body: ImportBody, db: Session = Depends(get_db)) -> dict:
    """Adds many questions at once, in the format of the seed files. All or nothing:
    if any question is wrong, none is added and each problem is listed."""
    track = _track(db, body.track)
    subjects = subjects_of(db, track)
    items, errors = [], []
    for index, raw in enumerate(body.questions):
        try:
            items.append(clean_question(raw, subjects.keys()))
        except QuestionError as error:
            errors.append({"number": index + 1, "message": str(error)})
    if errors:
        return {"added": 0, "duplicates": 0, "errors": errors[:50], "problems": len(errors)}
    added, duplicates = add_questions(db, track, items)
    db.commit()
    return {"added": added, "duplicates": duplicates, "errors": [], "problems": 0}
