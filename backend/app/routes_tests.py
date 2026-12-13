"""Mock tests: drawing a paper, keeping answers as they are given, marking, results and ranks.

The right answers never leave the server while a test is running. Answers are
saved as the person goes, so a closed app or a dead battery loses nothing: when
the time is up the server marks whatever was saved.
"""

from __future__ import annotations

import random
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .billing import NeedsAccount, NeedsPayment, charge, check_may_start
from .board import board_json
from .deps import current_user, get_db
from .models import Attempt, Question, Response, Subject, Test, Track, User, WalletEntry
from .routes_study import question_json, saved_ids, test_json

router = APIRouter(prefix="/api")

GRACE_SECONDS = 20  # a submit that left the phone on time may land a little late
LEADERBOARD_SIZE = 20


class Shortfall(Exception):
    """A subject does not have enough questions for the paper."""


def draw_paper(db: Session, test: Test, rng: random.Random | None = None) -> list[dict]:
    """Picks the questions for one sitting: section by section, never the same question twice."""
    rng = rng or random.Random()
    subjects = {
        subject.slug: subject for subject in db.scalars(select(Subject).where(Subject.track_id == test.track_id))
    }
    pools: dict[str, list[tuple[int, int, str]]] = {}
    used: set[int] = set()
    items: list[dict] = []
    for section in test.sections:
        slug = section["subject"]
        if slug not in subjects:
            raise Shortfall(slug)
        if slug not in pools:
            rows = db.execute(
                select(Question.id, Question.difficulty, Question.topic).where(
                    Question.subject_id == subjects[slug].id, Question.active, Question.kind == "mcq"
                )
            )
            pools[slug] = [(qid, difficulty, topic) for qid, difficulty, topic in rows]
        wanted = set(section.get("topics") or ())  # a section may keep to some topics of its subject
        free = [
            (qid, difficulty)
            for qid, difficulty, topic in pools[slug]
            if qid not in used and (not wanted or topic in wanted)
        ]
        if len(free) < section["count"]:
            raise Shortfall(slug)
        rng.shuffle(free)
        if section.get("hard"):
            free.sort(key=lambda pair: pair[1] < 2)  # stable: harder questions first for the higher-mark part
        picked = [qid for qid, _ in free[: section["count"]]]
        rng.shuffle(picked)
        used.update(picked)
        items += [{"q": qid, "marks": section["marks"], "section": section["label"]} for qid in picked]
    return items


def mark(items: list[dict], answers: dict, key: dict[int, int | None], negative: float) -> dict:
    """Marks a paper. A wrong answer costs `negative` times the question's marks; a blank costs nothing."""
    total = {"score": 0.0, "max": 0.0, "correct": 0, "wrong": 0, "skipped": 0}
    sections: dict[str, dict] = {}
    for item in items:
        part = sections.setdefault(
            item["section"], {"label": item["section"], "score": 0.0, "max": 0.0, "correct": 0, "wrong": 0, "skipped": 0}
        )
        marks = item["marks"]
        chosen = answers.get(str(item["q"]))
        if chosen is None:
            change, outcome = 0.0, "skipped"
        elif chosen == key.get(item["q"]):
            change, outcome = marks, "correct"
        else:
            change, outcome = -marks * negative, "wrong"
        for tally in (total, part):
            tally["max"] += marks
            tally["score"] += change
            tally[outcome] += 1
    for tally in (total, *sections.values()):
        tally["score"] = round(tally["score"], 2)
        tally["max"] = round(tally["max"], 2)
    return {**total, "sections": list(sections.values())}


def _questions(db: Session, attempt: Attempt) -> dict[int, Question]:
    ids = [item["q"] for item in attempt.items]
    return {q.id: q for q in db.scalars(select(Question).where(Question.id.in_(ids)))}


def finish(db: Session, attempt: Attempt, test: Test, now: float) -> None:
    """Marks the attempt and writes each answer into the person's history."""
    questions = _questions(db, attempt)
    key = {qid: question.answer for qid, question in questions.items()}
    result = mark(attempt.items, attempt.answers, key, test.negative)
    attempt.submitted_at = min(now, attempt.deadline_at)
    attempt.seconds_used = max(0, int(attempt.submitted_at - attempt.started_at))
    attempt.score = result["score"]
    attempt.max_score = result["max"]
    attempt.correct = result["correct"]
    attempt.wrong = result["wrong"]
    attempt.skipped = result["skipped"]
    for item in attempt.items:
        chosen = attempt.answers.get(str(item["q"]))
        if chosen is not None:
            db.add(
                Response(
                    user_id=attempt.user_id,
                    question_id=item["q"],
                    attempt_id=attempt.id,
                    chosen=chosen,
                    correct=chosen == key.get(item["q"]),
                    created_at=attempt.submitted_at,
                )
            )


def running_json(db: Session, attempt: Attempt, test: Test, now: float) -> dict:
    """A test in progress: the paper without its answers, and what has been filled in so far."""
    questions = _questions(db, attempt)
    return {
        "id": attempt.id,
        "state": "running",
        "test": test_json(test),
        "started_at": attempt.started_at,
        "deadline_at": attempt.deadline_at,
        "seconds_left": max(0, int(attempt.deadline_at - now)),
        "questions": [
            {**question_json(questions[item["q"]], with_answer=False), "marks": item["marks"], "section": item["section"]}
            for item in attempt.items
        ],
        "answers": attempt.answers,
        "marked": attempt.marked,
    }


def result_json(db: Session, attempt: Attempt, test: Test, user: User) -> dict:
    """A finished test: the score, where it ranks, and every question with its answer."""
    questions = _questions(db, attempt)
    key = {qid: question.answer for qid, question in questions.items()}
    result = mark(attempt.items, attempt.answers, key, test.negative)
    saved = saved_ids(db, user.id)
    finished = select(func.count()).select_from(Attempt).where(
        Attempt.test_id == test.id, Attempt.submitted_at.is_not(None)
    )
    return {
        "id": attempt.id,
        "state": "finished",
        "test": test_json(test),
        "submitted_at": attempt.submitted_at,
        "seconds_used": attempt.seconds_used,
        "score": attempt.score,
        "max": attempt.max_score,
        "correct": attempt.correct,
        "wrong": attempt.wrong,
        "skipped": attempt.skipped,
        "sections": result["sections"],
        "rank": (db.scalar(finished.where(Attempt.score > attempt.score)) or 0) + 1,
        "sittings": db.scalar(finished) or 0,
        "review": [
            {
                **question_json(questions[item["q"]], with_answer=True, saved=item["q"] in saved),
                "marks": item["marks"],
                "section": item["section"],
                "chosen": attempt.answers.get(str(item["q"])),
            }
            for item in attempt.items
        ],
    }


def _own_attempt(db: Session, attempt_id: int, user: User) -> tuple[Attempt, Test]:
    attempt = db.get(Attempt, attempt_id)
    if attempt is None or attempt.user_id != user.id:
        raise HTTPException(status_code=404, detail="There is no such test attempt.")
    test = db.get(Test, attempt.test_id)
    return attempt, test


def _close_if_over(db: Session, attempt: Attempt, test: Test, now: float) -> bool:
    """Marks an attempt whose time ran out while nobody was looking. Returns whether it is finished."""
    if attempt.submitted_at is not None:
        return True
    if now > attempt.deadline_at + GRACE_SECONDS:
        finish(db, attempt, test, now)
        db.commit()
        return True
    return False


class SheetBody(BaseModel):
    """The answer sheet as the app holds it: {"<question id>": option or null} and the marked list."""

    answers: dict[str, int | None] = Field(default_factory=dict)
    marked: list[int] = Field(default_factory=list, max_length=500)


def _apply_sheet(attempt: Attempt, sheet: SheetBody) -> None:
    on_paper = {item["q"] for item in attempt.items}
    answers: dict[str, int] = {}
    for key, chosen in sheet.answers.items():
        if chosen is None or not key.isdigit() or int(key) not in on_paper:
            continue
        if chosen not in (0, 1, 2, 3):
            raise HTTPException(status_code=400, detail="An answer must be one of the four options.")
        answers[key] = chosen
    attempt.answers = answers
    attempt.marked = [qid for qid in dict.fromkeys(sheet.marked) if qid in on_paper]


@router.post("/tests/{slug}/start")
def start(slug: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Starts a sitting, or carries on with the one already open.

    A new sitting needs an account and uses one test from the wallet (see billing.py):
    403 means "sign up first", 402 means "the free tests are used, buy one". Carrying on
    with an open sitting costs nothing.
    """
    pricing = request.app.state.pricing
    test = db.scalar(select(Test).where(Test.slug == slug, Test.active))
    if test is None:
        raise HTTPException(status_code=404, detail="There is no such test.")
    now = time.time()
    open_attempt = db.scalar(
        select(Attempt).where(Attempt.user_id == user.id, Attempt.test_id == test.id, Attempt.submitted_at.is_(None))
    )
    if open_attempt is not None and not _close_if_over(db, open_attempt, test, now):
        return running_json(db, open_attempt, test, now)  # one sitting at a time: carry on with it
    try:
        check_may_start(user, pricing)
    except NeedsAccount as error:
        raise HTTPException(status_code=403, detail="Create a free account to sit this test.") from error
    try:
        items = draw_paper(db, test)
    except Shortfall as error:
        raise HTTPException(status_code=409, detail="This test does not have enough questions yet.") from error
    try:
        paid_with = charge(db, user, pricing)  # after the paper is drawn, so a test that cannot start costs nothing
    except NeedsPayment as error:
        db.rollback()
        raise HTTPException(
            status_code=402, detail=f"Your free tests are used. Each test now costs Rs {pricing.price}."
        ) from error
    attempt = Attempt(
        user_id=user.id, test_id=test.id, started_at=now, deadline_at=now + test.minutes * 60, items=items
    )
    db.add(attempt)
    if paid_with:
        db.flush()
        used = 0 if paid_with == "pass" else -1  # a free pass leaves the wallet as it was
        db.add(WalletEntry(user_id=user.id, kind=paid_with, tests=used, attempt_id=attempt.id, note=test.slug))
    db.commit()
    return running_json(db, attempt, test, now)


@router.get("/attempts")
def attempts(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    now = time.time()
    rows = db.execute(
        select(Attempt, Test, Track.slug)
        .join(Test, Test.id == Attempt.test_id)
        .join(Track, Track.id == Test.track_id)
        .where(Attempt.user_id == user.id)
        .order_by(Attempt.started_at.desc())
        .limit(100)
    ).all()
    result = []
    for attempt, test, track_slug in rows:
        finished = _close_if_over(db, attempt, test, now)
        result.append(
            {
                "id": attempt.id,
                "test": test.name,
                "slug": test.slug,
                "track": track_slug,
                "state": "finished" if finished else "running",
                "started_at": attempt.started_at,
                "seconds_left": 0 if finished else max(0, int(attempt.deadline_at - now)),
                "score": attempt.score,
                "max": attempt.max_score,
                "correct": attempt.correct,
                "wrong": attempt.wrong,
                "skipped": attempt.skipped,
            }
        )
    return {"attempts": result}


@router.get("/attempts/{attempt_id}")
def attempt_detail(attempt_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    attempt, test = _own_attempt(db, attempt_id, user)
    now = time.time()
    if _close_if_over(db, attempt, test, now):
        return result_json(db, attempt, test, user)
    return running_json(db, attempt, test, now)


@router.put("/attempts/{attempt_id}/answers")
def save_sheet(
    attempt_id: int, sheet: SheetBody, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    attempt, test = _own_attempt(db, attempt_id, user)
    now = time.time()
    if _close_if_over(db, attempt, test, now):
        raise HTTPException(status_code=409, detail="This test is already over.")
    _apply_sheet(attempt, sheet)
    db.commit()
    return {"saved": len(attempt.answers), "seconds_left": max(0, int(attempt.deadline_at - now))}


@router.post("/attempts/{attempt_id}/submit")
def submit(
    attempt_id: int, sheet: SheetBody | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    attempt, test = _own_attempt(db, attempt_id, user)
    now = time.time()
    if not _close_if_over(db, attempt, test, now):
        if sheet is not None:
            _apply_sheet(attempt, sheet)
        finish(db, attempt, test, now)
        db.commit()
    return result_json(db, attempt, test, user)


@router.get("/tests/{slug}/leaderboard")
def leaderboard(slug: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """The best score of each person who has taken this test, highest first."""
    test = db.scalar(select(Test).where(Test.slug == slug))
    if test is None:
        raise HTTPException(status_code=404, detail="There is no such test.")
    best = (
        select(Attempt.user_id, func.max(Attempt.score).label("best"))
        .where(Attempt.test_id == test.id, Attempt.submitted_at.is_not(None))
        .group_by(Attempt.user_id)
        .subquery()
    )
    rows = db.execute(
        select(User.id, User.name, User.email, best.c.best)
        .join(best, best.c.user_id == User.id)
        .order_by(best.c.best.desc(), User.id)
        .limit(LEADERBOARD_SIZE)
    ).all()
    mine = db.scalar(select(best.c.best).where(best.c.user_id == user.id))
    return {
        "test": test.name,
        "max": test_json(test)["marks"],
        "people": db.scalar(select(func.count()).select_from(best)) or 0,
        "top": [
            {"rank": place, "name": name if email else "Guest", "score": score, "you": user_id == user.id}
            for place, (user_id, name, email, score) in enumerate(rows, start=1)
        ],
        "you": None
        if mine is None
        else {
            "score": mine,
            "rank": (db.scalar(select(func.count()).select_from(best).where(best.c.best > mine)) or 0) + 1,
        },
    }


@router.get("/tracks/{slug}/board")
def track_board(
    slug: str, request: Request, post: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """The exam's top scorers: of all time, of this week, and last week's winner (see board.py).
    `post` keeps the lists to the papers of one of the exams inside it."""
    track = db.scalar(select(Track).where(Track.slug == slug))
    if track is None:
        raise HTTPException(status_code=404, detail="There is no such exam.")
    only = None
    if post:
        inside = next((item for item in request.app.state.posts.get(slug, []) if item["slug"] == post), None)
        if inside is None:
            raise HTTPException(status_code=404, detail="There is no such exam.")
        only = inside["tests"]
    return board_json(db, track.id, time.time(), user.id, only)
