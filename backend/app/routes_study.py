"""Studying: the catalog of exams, practice sets, interview cards, saved questions and progress."""

from __future__ import annotations

import random
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .deps import current_user, get_db
from .models import Attempt, Bookmark, Question, Response, Subject, Test, Track, User
from .reports import ReportError, clean_note, clean_reason, file_report

router = APIRouter(prefix="/api")

NEPAL_OFFSET_SECONDS = 5 * 3600 + 45 * 60  # a "day" of study is a day in Nepal
DAY = 86400
STREAK_LOOKBACK_DAYS = 400
CHART_DAYS = 14
MAX_ID = 2**31 - 1  # the largest number a question can have
GRACE_SECONDS = 20  # a mock test's answers handed in on time may land a little late

ON_THE_PAPER = "This question is on the test you are sitting. You can save it once the test is handed in."


# ---------------------------------------------------------------- helpers


def question_json(question: Question, *, with_answer: bool, saved: bool = False) -> dict:
    data = {
        "id": question.id,
        "kind": question.kind,
        "lang": question.lang,
        "topic": question.topic,
        "difficulty": question.difficulty,
        "text": question.text,
        "options": question.options,
        "saved": saved,
    }
    if with_answer:
        data["answer"] = question.answer
        data["explanation"] = question.explanation
    return data


def latest_results(db: Session, user_id: int) -> dict[int, bool]:
    """For every question this person has answered: was their most recent answer right?"""
    last = select(func.max(Response.id)).where(Response.user_id == user_id).group_by(Response.question_id)
    rows = db.execute(select(Response.question_id, Response.correct).where(Response.id.in_(last)))
    return {question_id: correct for question_id, correct in rows}


def saved_ids(db: Session, user_id: int) -> set[int]:
    return set(db.scalars(select(Bookmark.question_id).where(Bookmark.user_id == user_id)))


def running_paper(db: Session, user_id: int, now: float | None = None) -> set[int]:
    """The questions on the mock tests this person is sitting just now.

    Practice, cards, saved questions and old results all show answers, so each of them
    leaves these questions out until the paper is handed in or its time is up. Otherwise
    the answers to a running test could be read off another screen.
    """
    now = time.time() if now is None else now
    papers = db.scalars(
        select(Attempt.items).where(
            Attempt.user_id == user_id, Attempt.submitted_at.is_(None), Attempt.deadline_at >= now - GRACE_SECONDS
        )
    )
    return {item["q"] for items in papers for item in items}


def pool_sizes(db: Session) -> dict[int, int]:
    """How many live multiple-choice questions each subject has."""
    rows = db.execute(
        select(Question.subject_id, func.count())
        .where(Question.active, Question.kind == "mcq")
        .group_by(Question.subject_id)
    )
    return dict(rows.all())


def topic_sizes(db: Session) -> dict[int, dict[str, int]]:
    """How many live multiple-choice questions each topic of each subject has."""
    sizes: dict[int, dict[str, int]] = {}
    for subject_id, topic, count in db.execute(
        select(Question.subject_id, Question.topic, func.count())
        .where(Question.active, Question.kind == "mcq", Question.topic != "")
        .group_by(Question.subject_id, Question.topic)
    ):
        sizes.setdefault(subject_id, {})[topic] = count
    return sizes


def test_ready(
    test: Test, subjects: dict[str, Subject], pools: dict[int, int], topics: dict[int, dict[str, int]] | None = None
) -> bool:
    """Whether every subject has enough questions to draw this test's paper. A section that keeps
    to some topics needs them in those topics (`topics`: questions by topic for each subject)."""
    needed: dict[str, int] = {}
    narrow: dict[tuple[str, tuple[str, ...]], int] = {}
    for section in test.sections:
        slug = section["subject"]
        needed[slug] = needed.get(slug, 0) + section["count"]
        if section.get("topics"):
            key = (slug, tuple(sorted(section["topics"])))
            narrow[key] = narrow.get(key, 0) + section["count"]
    if not all(slug in subjects and pools.get(subjects[slug].id, 0) >= count for slug, count in needed.items()):
        return False
    by_topic = topics or {}
    return all(
        sum(by_topic.get(subjects[slug].id, {}).get(topic, 0) for topic in names) >= count
        for (slug, names), count in narrow.items()
    )


def test_json(test: Test) -> dict:
    groups: dict[str, dict] = {}
    for section in test.sections:
        group = groups.setdefault(section["label"], {"label": section["label"], "questions": 0, "marks": 0})
        group["questions"] += section["count"]
        group["marks"] += section["count"] * section["marks"]
    return {
        "slug": test.slug,
        "name": test.name,
        "description": test.description,
        "minutes": test.minutes,
        "negative": test.negative,
        "questions": sum(group["questions"] for group in groups.values()),
        "marks": sum(group["marks"] for group in groups.values()),
        "sections": list(groups.values()),
    }


def nepal_day(moment: float) -> int:
    return int((moment + NEPAL_OFFSET_SECONDS) // DAY)


def day_label(day: int) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(day * DAY))


# ---------------------------------------------------------------- the catalog


@router.get("/tracks")
def tracks(request: Request, db: Session = Depends(get_db)) -> dict:
    all_subjects = db.scalars(select(Subject).order_by(Subject.position)).all()
    counts: dict[tuple[int, str], int] = {}
    for subject_id, kind, count in db.execute(
        select(Question.subject_id, Question.kind, func.count())
        .where(Question.active)
        .group_by(Question.subject_id, Question.kind)
    ):
        counts[(subject_id, kind)] = count
    topics: dict[int, list[dict]] = {}
    for subject_id, topic, count in db.execute(
        select(Question.subject_id, Question.topic, func.count())
        .where(Question.active, Question.kind == "mcq", Question.topic != "")
        .group_by(Question.subject_id, Question.topic)
        .order_by(Question.topic)
    ):
        topics.setdefault(subject_id, []).append({"name": topic, "count": count})
    pools = {subject_id: count for (subject_id, kind), count in counts.items() if kind == "mcq"}
    topic_sizes = {subject_id: {topic["name"]: topic["count"] for topic in rows} for subject_id, rows in topics.items()}
    posts = request.app.state.posts
    all_tests = db.scalars(select(Test).where(Test.active).order_by(Test.position)).all()

    result = []
    for track in db.scalars(select(Track).order_by(Track.position)):
        subjects = [subject for subject in all_subjects if subject.track_id == track.id]
        by_slug = {subject.slug: subject for subject in subjects}
        result.append(
            {
                "slug": track.slug,
                "name": track.name,
                "tagline": track.tagline,
                "subjects": [
                    {
                        "slug": subject.slug,
                        "name": subject.name,
                        "mcq": counts.get((subject.id, "mcq"), 0),
                        "qa": counts.get((subject.id, "qa"), 0),
                        "topics": topics.get(subject.id, []),
                    }
                    for subject in subjects
                ],
                "tests": [
                    test_json(test)
                    for test in all_tests
                    if test.track_id == track.id and test_ready(test, by_slug, pools, topic_sizes)
                ],
                "posts": posts.get(track.slug, []),
            }
        )
    return {"tracks": result}


def _subjects_for(db: Session, track_slug: str, subject_slug: str | None) -> list[Subject]:
    track = db.scalar(select(Track).where(Track.slug == track_slug))
    if track is None:
        raise HTTPException(status_code=404, detail="There is no such exam.")
    query = select(Subject).where(Subject.track_id == track.id)
    if subject_slug:
        query = query.where(Subject.slug == subject_slug)
    subjects = list(db.scalars(query))
    if not subjects:
        raise HTTPException(status_code=404, detail="There is no such subject.")
    return subjects


# ---------------------------------------------------------------- practice


@router.get("/practice")
def practice(
    request: Request,
    track: str,
    subject: str | None = None,
    topic: str | None = None,
    post: str | None = None,
    count: int = Query(10, ge=1, le=50),
    mode: Literal["mix", "new", "mistakes", "saved"] = "mix",
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    """A practice set, answers included: practice shows the answer as soon as you choose.

    "mix" gives questions you have not seen first, then ones you got wrong, then the rest.
    `post` keeps a set from all subjects to the subjects of one of the exams inside the exam.
    Questions on a mock test the person is sitting are left out (see running_paper).
    """
    subjects = _subjects_for(db, track, subject)
    if post and not subject:
        inside = next((item for item in request.app.state.posts.get(track, []) if item["slug"] == post), None)
        if inside is None:
            raise HTTPException(status_code=404, detail="There is no such exam.")
        subjects = [item for item in subjects if item.slug in inside["subjects"]]
    query = select(Question.id).where(
        Question.subject_id.in_([s.id for s in subjects]), Question.active, Question.kind == "mcq"
    )
    if topic:
        query = query.where(Question.topic == topic)
    sitting = running_paper(db, user.id)
    pool = [qid for qid in db.scalars(query) if qid not in sitting]
    saved = saved_ids(db, user.id)
    latest = latest_results(db, user.id)

    unseen = [qid for qid in pool if qid not in latest]
    wrong = [qid for qid in pool if latest.get(qid) is False]
    right = [qid for qid in pool if latest.get(qid) is True]
    for group in (unseen, wrong, right):
        random.shuffle(group)
    if mode == "new":
        chosen = unseen[:count]
    elif mode == "mistakes":
        chosen = wrong[:count]
    elif mode == "saved":
        chosen = [qid for qid in unseen + wrong + right if qid in saved][:count]
    else:
        chosen = (unseen + wrong + right)[:count]
    random.shuffle(chosen)

    by_id = {q.id: q for q in db.scalars(select(Question).where(Question.id.in_(chosen)))} if chosen else {}
    return {
        "questions": [question_json(by_id[qid], with_answer=True, saved=qid in saved) for qid in chosen],
        "available": len(pool),
    }


class AnswerItem(BaseModel):
    question_id: int = Field(ge=1, le=MAX_ID)
    chosen: int | None = Field(default=None, ge=0, le=3)
    knew: bool | None = None  # for an interview card: did you know the answer?


class AnswersBody(BaseModel):
    answers: list[AnswerItem] = Field(max_length=100)


@router.post("/practice/answers")
def record_answers(body: AnswersBody, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Keeps what was answered in practice. The server marks it; the app's own verdict is not trusted.

    An answer to a question on a mock test the person is sitting is not kept: marking it
    here would show in their progress whether it was right, before the paper is handed in.
    """
    ids = {item.question_id for item in body.answers}
    questions = {q.id: q for q in db.scalars(select(Question).where(Question.id.in_(ids)))} if ids else {}
    sitting = running_paper(db, user.id) if questions else set()
    recorded = 0
    for item in body.answers:
        question = questions.get(item.question_id)
        if question is None or question.id in sitting:
            continue
        if question.kind == "mcq":
            if item.chosen is None:
                continue
            correct = item.chosen == question.answer
        else:
            if item.knew is None:
                continue
            correct = item.knew
        db.add(Response(user_id=user.id, question_id=question.id, chosen=item.chosen, correct=correct))
        recorded += 1
    db.commit()
    return {"recorded": recorded}


# ---------------------------------------------------------------- interview cards


@router.get("/cards")
def cards(
    track: str,
    subject: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Question-and-answer cards for a subject: the ones not yet known come first."""
    subjects = _subjects_for(db, track, subject)
    rows = list(
        db.scalars(
            select(Question)
            .where(Question.subject_id.in_([s.id for s in subjects]), Question.active, Question.kind == "qa")
            .order_by(Question.id)
        )
    )
    latest = latest_results(db, user.id)
    saved = saved_ids(db, user.id)
    sitting = running_paper(db, user.id)
    rows = [q for q in rows if q.id not in sitting]
    rows.sort(key=lambda q: latest.get(q.id) is True)  # stable: unknown and "need work" first, known last
    return {
        "cards": [
            {**question_json(q, with_answer=True, saved=q.id in saved), "known": latest.get(q.id)} for q in rows
        ]
    }


# ---------------------------------------------------------------- saved questions


@router.get("/bookmarks")
def bookmarks(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """The saved questions, newest first, answers included. One that is on a mock test the
    person is sitting is left out until the paper is handed in (see running_paper)."""
    sitting = running_paper(db, user.id)
    rows = db.execute(
        select(Question, Subject.name, Track.name)
        .join(Bookmark, Bookmark.question_id == Question.id)
        .join(Subject, Subject.id == Question.subject_id)
        .join(Track, Track.id == Subject.track_id)
        .where(Bookmark.user_id == user.id)
        .order_by(Bookmark.created_at.desc())
    )
    return {
        "questions": [
            {**question_json(question, with_answer=True, saved=True), "subject": subject, "track": track}
            for question, subject, track in rows
            if question.id not in sitting
        ]
    }


@router.put("/bookmarks/{question_id}")
def save_question(
    question_id: int = Path(ge=1, le=MAX_ID), user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    if db.get(Question, question_id) is None:
        raise HTTPException(status_code=404, detail="There is no such question.")
    if question_id in running_paper(db, user.id):
        raise HTTPException(status_code=409, detail=ON_THE_PAPER)
    if db.get(Bookmark, (user.id, question_id)) is None:
        db.add(Bookmark(user_id=user.id, question_id=question_id))
        db.commit()
    return {"saved": True}


@router.delete("/bookmarks/{question_id}")
def unsave_question(
    question_id: int = Path(ge=1, le=MAX_ID), user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    db.execute(delete(Bookmark).where(Bookmark.user_id == user.id, Bookmark.question_id == question_id))
    db.commit()
    return {"saved": False}


# ---------------------------------------------------------------- reporting a question


class ReportBody(BaseModel):
    reason: str = ""
    note: str = ""


@router.post("/questions/{question_id}/report")
def report_question(
    question_id: int,
    body: ReportBody,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Tells the admin that a question has a mistake in it. Reporting the same question
    again changes what this person said about it."""
    try:
        reason = clean_reason(body.reason)
        note = clean_note(body.note)
    except ReportError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    question = db.get(Question, question_id) if 0 < question_id <= MAX_ID else None
    if question is None:
        raise HTTPException(status_code=404, detail="There is no such question.")
    if not question.active:
        raise HTTPException(status_code=404, detail="This question has already been taken out.")
    if not request.app.state.report_throttle.allow(str(user.id)):
        raise HTTPException(status_code=429, detail="You have sent a lot of reports. Try again in an hour.")
    try:
        file_report(db, question.id, user.id, reason, note)
        db.commit()
    except IntegrityError:  # the same report sent twice at the same moment: the first one stands
        db.rollback()
    return {"reported": True}


# ---------------------------------------------------------------- progress


@router.get("/stats")
def stats(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    now = time.time()
    today = nepal_day(now)

    # Days studied, for the streak and the two-week chart.
    days: dict[int, list[int]] = {}
    since = now - STREAK_LOOKBACK_DAYS * DAY
    for created_at, correct in db.execute(
        select(Response.created_at, Response.correct).where(Response.user_id == user.id, Response.created_at >= since)
    ):
        tally = days.setdefault(nepal_day(created_at), [0, 0])
        tally[0] += 1
        tally[1] += int(correct)
    streak = 0
    day = today if today in days else today - 1  # today not studied yet: the streak still stands until midnight
    while day in days:
        streak += 1
        day -= 1

    answered, right = _totals(db, user.id)

    # Per subject: how much of it has been seen, and how much of that is right at the latest try.
    last = select(func.max(Response.id)).where(Response.user_id == user.id).group_by(Response.question_id)
    seen: dict[int, list[int]] = {}
    for subject_id, correct, count in db.execute(
        select(Question.subject_id, Response.correct, func.count())
        .join(Question, Question.id == Response.question_id)
        .where(Response.id.in_(last), Question.active)
        .group_by(Question.subject_id, Response.correct)
    ):
        tally = seen.setdefault(subject_id, [0, 0])
        tally[0] += count
        if correct:
            tally[1] += count
    totals = dict(
        db.execute(select(Question.subject_id, func.count()).where(Question.active).group_by(Question.subject_id)).all()
    )
    subjects = []
    for subject, track_slug in db.execute(
        select(Subject, Track.slug).join(Track, Track.id == Subject.track_id).order_by(Track.position, Subject.position)
    ):
        done = seen.get(subject.id, [0, 0])
        subjects.append(
            {
                "track": track_slug,
                "subject": subject.slug,
                "name": subject.name,
                "total": totals.get(subject.id, 0),
                "seen": done[0],
                "right": done[1],
            }
        )

    # Questions whose latest answer was wrong, counted per exam: what "practise my mistakes" will find.
    mistakes = dict(
        db.execute(
            select(Track.slug, func.count())
            .select_from(Response)
            .join(Question, Question.id == Response.question_id)
            .join(Subject, Subject.id == Question.subject_id)
            .join(Track, Track.id == Subject.track_id)
            .where(Response.id.in_(last), Response.correct.is_(False), Question.active, Question.kind == "mcq")
            .group_by(Track.slug)
        ).all()
    )
    tests_taken = db.scalar(
        select(func.count()).select_from(Attempt).where(Attempt.user_id == user.id, Attempt.submitted_at.is_not(None))
    )
    saved = db.scalar(select(func.count()).select_from(Bookmark).where(Bookmark.user_id == user.id))

    return {
        "answered": answered,
        "correct": right,
        "streak": streak,
        "studied_today": today in days,
        "today": days.get(today, [0, 0])[0],
        "tests": tests_taken or 0,
        "mistakes": sum(mistakes.values()),
        "mistakes_by_track": mistakes,
        "saved": saved or 0,
        "subjects": subjects,
        "days": [
            {"date": day_label(d), "answered": days.get(d, [0, 0])[0], "correct": days.get(d, [0, 0])[1]}
            for d in range(today - CHART_DAYS + 1, today + 1)
        ],
    }


def _totals(db: Session, user_id: int) -> tuple[int, int]:
    """How many answers this person has given in all, and how many were right."""
    answered = db.scalar(select(func.count()).select_from(Response).where(Response.user_id == user_id)) or 0
    right = (
        db.scalar(
            select(func.count()).select_from(Response).where(Response.user_id == user_id, Response.correct.is_(True))
        )
        or 0
    )
    return answered, right
