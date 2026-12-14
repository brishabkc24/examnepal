"""Mock tests: drawing a paper, keeping answers as they are given, marking, results and ranks.

The right answers never leave the server while a test is running. Answers are
saved as the person goes, so a closed app or a dead battery loses nothing: when
the time is up the server marks whatever was saved.

That holds for every route, not only this one. While a paper is running its questions
are left out of practice, cards, saved questions and the review of older results
(routes_study.running_paper), and two tests sat at the same time never share a
question, so handing one in says nothing about the other.
"""

from __future__ import annotations

import random
import time

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import codes, referral
from .billing import NeedsAccount, NeedsPayment, charge, check_may_start
from .board import board_json
from .deps import current_user, get_db
from .models import Attempt, Question, Response, Subject, Test, Track, User, WalletEntry
from .routes_study import GRACE_SECONDS, MAX_ID, question_json, running_paper, saved_ids, test_json

router = APIRouter(prefix="/api")

LEADERBOARD_SIZE = 20
WEAK_TOPICS = 3  # how many topics a result sends the person back to


class Shortfall(Exception):
    """A subject does not have enough questions for the paper."""


def draw_paper(
    db: Session, test: Test, rng: random.Random | None = None, avoid: set[int] | None = None
) -> list[dict]:
    """Picks the questions for one sitting: section by section, never the same question twice.
    `avoid` holds questions that must not be drawn: those on another test the person is sitting."""
    rng = rng or random.Random()
    subjects = {
        subject.slug: subject for subject in db.scalars(select(Subject).where(Subject.track_id == test.track_id))
    }
    pools: dict[str, list[tuple[int, int, str]]] = {}
    used: set[int] = set(avoid or ())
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


def finish(db: Session, attempt: Attempt, test: Test, now: float, invite_tests: int = 0) -> None:
    """Marks the attempt and writes each answer into the person's history. Handing in a
    test is also what pays the reward for an invite: `invite_tests` is how many tests that
    is, 0 while invites are off (see referral.py)."""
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
    referral.reward(db, attempt.user_id, invite_tests, now)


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


def weak_topics(db: Session, attempt: Attempt, questions: dict[int, Question]) -> list[dict]:
    """The topics of this paper the person did worst on, the weakest first.

    A topic counts when at least one of its questions was answered wrong or left blank.
    Topics the paper asked twice or more come first, since two questions say more than one;
    a short paper rarely asks a topic twice, so the list is then filled with topics whose
    single question was missed, from the subject that went worst. A question with no topic
    belongs to none.
    """
    tallies: dict[tuple[int, str], list[int]] = {}  # (subject id, topic) -> [right, on the paper]
    for item in attempt.items:
        question = questions[item["q"]]
        if not question.topic:
            continue
        tally = tallies.setdefault((question.subject_id, question.topic), [0, 0])
        chosen = attempt.answers.get(str(item["q"]))
        tally[0] += chosen is not None and chosen == question.answer
        tally[1] += 1
    weak = [(place, right, total) for place, (right, total) in tallies.items() if right < total]
    if not weak:
        return []
    subjects = {
        subject_id: (slug, name, exam)
        for subject_id, slug, name, exam in db.execute(
            select(Subject.id, Subject.slug, Subject.name, Track.slug)
            .join(Track, Track.id == Subject.track_id)
            .where(Subject.id.in_({subject_id for (subject_id, _), _, _ in weak}))
        )
    }

    by_subject: dict[int, list[int]] = {}  # subject id -> [right, on the paper], to rank topics asked once
    for (subject_id, _), (right, total) in tallies.items():
        whole = by_subject.setdefault(subject_id, [0, 0])
        whole[0] += right
        whole[1] += total

    def weakest_first(row: tuple) -> tuple:
        """Topics asked twice or more first, by the smallest share right and then the most questions
        missed; after them topics asked once, the worst subject first; then by name, so the order never changes."""
        (subject_id, topic), right, total = row
        if total >= 2:
            return 0, right / total, right - total, topic, subjects[subject_id][1]
        return 1, by_subject[subject_id][0] / by_subject[subject_id][1], 0, topic, subjects[subject_id][1]

    weak.sort(key=weakest_first)
    return [
        {
            "exam": subjects[subject_id][2],
            "subject": subjects[subject_id][0],
            "subject_name": subjects[subject_id][1],
            "topic": topic,
            "right": right,
            "total": total,
        }
        for (subject_id, topic), right, total in weak[:WEAK_TOPICS]
    ]


def result_json(db: Session, attempt: Attempt, test: Test, user: User) -> dict:
    """A finished test: the score, where it ranks, the topics to work on, and every question with its answer.

    A question that is also on a test the person is sitting now is held back from the
    review until that test is handed in; "held_back" says how many were.
    """
    questions = _questions(db, attempt)
    key = {qid: question.answer for qid, question in questions.items()}
    result = mark(attempt.items, attempt.answers, key, test.negative)
    saved = saved_ids(db, user.id)
    sitting = running_paper(db, user.id)
    shown = [item for item in attempt.items if item["q"] not in sitting]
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
        "weak_topics": weak_topics(db, attempt, questions),
        "held_back": len(attempt.items) - len(shown),
        "review": [
            {
                **question_json(questions[item["q"]], with_answer=True, saved=item["q"] in saved),
                "marks": item["marks"],
                "section": item["section"],
                "chosen": attempt.answers.get(str(item["q"])),
            }
            for item in shown
        ],
    }


def _own_attempt(db: Session, attempt_id: int, user: User) -> tuple[Attempt, Test]:
    attempt = db.get(Attempt, attempt_id)
    if attempt is None or attempt.user_id != user.id:
        raise HTTPException(status_code=404, detail="There is no such test attempt.")
    test = db.get(Test, attempt.test_id)
    return attempt, test


def _invite_tests(request: Request) -> int:
    """The tests an invite pays each of the two friends when a test is handed in; 0 while invites are off."""
    return request.app.state.referral_tests


def _close_if_over(db: Session, attempt: Attempt, test: Test, now: float, invite_tests: int = 0) -> bool:
    """Marks an attempt whose time ran out while nobody was looking. Returns whether it is finished."""
    if attempt.submitted_at is not None:
        return True
    if now > attempt.deadline_at + GRACE_SECONDS:
        finish(db, attempt, test, now, invite_tests)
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
        # Only a plain question number can be on the paper; anything else is passed over unread.
        if chosen is None or len(key) > 10 or not (key.isascii() and key.isdigit()) or int(key) not in on_paper:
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
    403 means "sign up first" or, where email is set up, "confirm your email first"
    (see codes.py); 402 means "the free tests are used, buy one". Carrying on with an
    open sitting costs nothing.
    """
    pricing = request.app.state.pricing
    test = db.scalar(select(Test).where(Test.slug == slug, Test.active))
    if test is None:
        raise HTTPException(status_code=404, detail="There is no such test.")
    now = time.time()
    open_attempt = db.scalar(
        select(Attempt).where(Attempt.user_id == user.id, Attempt.test_id == test.id, Attempt.submitted_at.is_(None))
    )
    if open_attempt is not None and not _close_if_over(db, open_attempt, test, now, _invite_tests(request)):
        return running_json(db, open_attempt, test, now)  # one sitting at a time: carry on with it
    try:
        check_may_start(user, pricing)
    except NeedsAccount as error:
        raise HTTPException(status_code=403, detail="Create a free account to sit this test.") from error
    if not pricing.open and codes.unconfirmed(request.app, db, user):
        raise HTTPException(status_code=403, detail=codes.CONFIRM_FIRST)
    sitting = running_paper(db, user.id, now)  # another test under way: this paper shares no question with it
    try:
        items = draw_paper(db, test, avoid=sitting)
    except Shortfall as error:
        if sitting:
            detail = "Finish the test you are sitting first: this one draws on the same questions."
            raise HTTPException(status_code=409, detail=detail) from error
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
def attempts(
    user: User = Depends(current_user), db: Session = Depends(get_db), invite_tests: int = Depends(_invite_tests)
) -> dict:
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
        finished = _close_if_over(db, attempt, test, now, invite_tests)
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
def attempt_detail(
    attempt_id: int = Path(ge=1, le=MAX_ID),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    invite_tests: int = Depends(_invite_tests),
) -> dict:
    attempt, test = _own_attempt(db, attempt_id, user)
    now = time.time()
    if _close_if_over(db, attempt, test, now, invite_tests):
        return result_json(db, attempt, test, user)
    return running_json(db, attempt, test, now)


@router.put("/attempts/{attempt_id}/answers")
def save_sheet(
    sheet: SheetBody,
    attempt_id: int = Path(ge=1, le=MAX_ID),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    invite_tests: int = Depends(_invite_tests),
) -> dict:
    attempt, test = _own_attempt(db, attempt_id, user)
    now = time.time()
    if _close_if_over(db, attempt, test, now, invite_tests):
        raise HTTPException(status_code=409, detail="This test is already over.")
    _apply_sheet(attempt, sheet)
    db.commit()
    return {"saved": len(attempt.answers), "seconds_left": max(0, int(attempt.deadline_at - now))}


@router.post("/attempts/{attempt_id}/submit")
def submit(
    sheet: SheetBody | None = None,
    attempt_id: int = Path(ge=1, le=MAX_ID),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    invite_tests: int = Depends(_invite_tests),
) -> dict:
    attempt, test = _own_attempt(db, attempt_id, user)
    now = time.time()
    if not _close_if_over(db, attempt, test, now, invite_tests):
        if sheet is not None:
            _apply_sheet(attempt, sheet)
        finish(db, attempt, test, now, invite_tests)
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
