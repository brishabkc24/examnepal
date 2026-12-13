"""The top scorers of an exam: the best of all time, and the best of each week.

Only the exam's full mock tests count: papers of FULL_MOCK_QUESTIONS questions or more.
A mini mock or a quick test is practice, and an exam that has no full mock has no board.
People are ranked by the share of the marks they got in their best sitting, so where an
exam has two full papers of different sizes they sit on one board; between equal shares
the bigger paper wins, then the earlier sitting. Only accounts are listed, and only
sittings that scored above zero.

A week runs from Sunday to Saturday in Nepal time. The best scorer of a week in each exam
wins a free pass: for the two weeks after it, mock tests cost them nothing (billing.py).
The prize has a floor: the week's best paper must reach PRIZE_MIN_SHARE of the marks, so
one lucky mark in an empty week wins nothing. A week nobody reaches it has no winner.
Nothing runs on a timer: the pass is given the first time anyone opens the board after
the week has ended, and only once, which the (exam, week) pair in FreePass guarantees.
The admin page shows who is leading and who won, with their email.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import Attempt, FreePass, Test, User

NEPAL = timezone(timedelta(hours=5, minutes=45))
DAY = 86400
WEEK = 7 * DAY
BOARD_SIZE = 5
FULL_MOCK_QUESTIONS = 50  # a paper this long or longer is a full mock test, and counts
PRIZE_DAYS = 14  # how long the week's best scorer sits mock tests free
PRIZE_MIN_SHARE = 0.4  # the share of the marks the week's best paper must reach to win it


def week_start(now: float) -> float:
    """The Sunday midnight, Nepal time, that the week holding `now` began on."""
    local = datetime.fromtimestamp(now, NEPAL)
    since_sunday = (local.weekday() + 1) % 7  # Monday is 0 in Python
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return (midnight - timedelta(days=since_sunday)).timestamp()


def full_mocks(db: Session, track_id: int, only: Collection[str] | None = None) -> list[Test]:
    """The exam's papers that count for the board, in the order the exam lists them. `only`
    keeps it to the papers of one of the exams inside it (test slugs: see catalog.posts_of)."""
    tests = db.scalars(select(Test).where(Test.track_id == track_id, Test.active).order_by(Test.position, Test.id))
    return [
        test
        for test in tests
        if sum(section["count"] for section in test.sections) >= FULL_MOCK_QUESTIONS and (only is None or test.slug in only)
    ]


def top_scorers(
    db: Session,
    track_id: int,
    since: float | None = None,
    until: float | None = None,
    size: int = BOARD_SIZE,
    only: Collection[str] | None = None,
) -> list[dict]:
    """Each person's best sitting in the exam's full mock tests, best first. `since` and
    `until` keep it to the sittings handed in within that time."""
    counted = [test.id for test in full_mocks(db, track_id, only)]
    if not counted:
        return []
    share = Attempt.score / Attempt.max_score
    sittings = (
        select(
            Attempt.user_id,
            Attempt.test_id,
            Attempt.score,
            Attempt.max_score,
            Attempt.submitted_at,
            func.row_number()
            .over(partition_by=Attempt.user_id, order_by=(share.desc(), Attempt.max_score.desc(), Attempt.submitted_at))
            .label("place"),
        )
        .join(Test, Test.id == Attempt.test_id)
        .where(Attempt.test_id.in_(counted), Attempt.submitted_at.is_not(None), Attempt.max_score > 0, Attempt.score > 0)
    )
    if since is not None:
        sittings = sittings.where(Attempt.submitted_at >= since)
    if until is not None:
        sittings = sittings.where(Attempt.submitted_at < until)
    best = sittings.subquery()
    rows = db.execute(
        select(User.id, User.name, User.email, Test.name, best.c.score, best.c.max_score, best.c.submitted_at)
        .join(best, best.c.user_id == User.id)
        .join(Test, Test.id == best.c.test_id)
        .where(best.c.place == 1, User.email.is_not(None))
        .order_by((best.c.score / best.c.max_score).desc(), best.c.max_score.desc(), best.c.submitted_at, User.id)
        .limit(size)
    ).all()
    return [
        {
            "rank": place,
            "user_id": user_id,
            "name": name,
            "email": email,
            "test": test,
            "score": score,
            "max": max_score,
            "at": at,
        }
        for place, (user_id, name, email, test, score, max_score, at) in enumerate(rows, start=1)
    ]


def public_row(row: dict, viewer_id: int | None) -> dict:
    """A row as anyone may see it: the name, never the email."""
    return {
        "rank": row["rank"],
        "name": row["name"],
        "test": row["test"],
        "score": row["score"],
        "max": row["max"],
        "you": row["user_id"] == viewer_id,
    }


def give_prize(db: Session, track_id: int, now: float) -> dict | None:
    """Last week's best scorer, with "prize": whether their paper was good enough to win.
    A winner is given their free pass here if they do not hold it yet."""
    start = week_start(now)
    won = top_scorers(db, track_id, since=start - WEEK, until=start, size=1)
    if not won:
        return None
    won[0]["prize"] = won[0]["score"] >= PRIZE_MIN_SHARE * won[0]["max"]
    given = select(FreePass.id).where(FreePass.track_id == track_id, FreePass.week_start == start - WEEK)
    if won[0]["prize"] and db.scalar(given) is None:
        db.add(
            FreePass(
                user_id=won[0]["user_id"],
                track_id=track_id,
                week_start=start - WEEK,
                until=start + PRIZE_DAYS * DAY,
                note="best scorer of the week",
            )
        )
        try:
            db.commit()
        except IntegrityError:  # two people opened the board at the same moment: it is given
            db.rollback()
    return won[0]


def board_json(
    db: Session, track_id: int, now: float, viewer_id: int | None = None, only: Collection[str] | None = None
) -> dict:
    """What the exam's page shows: the best of all time, of this week, and last week's winner.
    `only` keeps the two lists to some of the exam's papers; the prize stays the whole exam's."""
    start = week_start(now)
    won = give_prize(db, track_id, now)
    last = [won] if won else []
    return {
        "week_started_at": start,
        "week_ends_at": start + WEEK,
        "prize_days": PRIZE_DAYS,
        "prize_min_percent": round(PRIZE_MIN_SHARE * 100),
        "tests": [test.name for test in full_mocks(db, track_id, only)],  # the papers that count; none, no board
        "prize_tests": len(full_mocks(db, track_id)),  # the prize is for the best of all the exam's full mocks
        "all_time": [public_row(row, viewer_id) for row in top_scorers(db, track_id, only=only)],
        "this_week": [public_row(row, viewer_id) for row in top_scorers(db, track_id, since=start, only=only)],
        "last_week": {**public_row(last[0], viewer_id), "prize": last[0]["prize"]} if last else None,
    }


def winner_json(row: dict | None) -> dict | None:
    """A leader as the admin sees them: with the email, to give the prize to."""
    if row is None:
        return None
    return {key: row[key] for key in ("name", "email", "test", "score", "max", "prize") if key in row}


def winners_json(db: Session, track_id: int, now: float) -> dict:
    """For the admin: who leads this week, and who won last week and holds the pass."""
    start = week_start(now)
    leading = top_scorers(db, track_id, since=start, size=1)
    return {
        "week_started_at": start,
        "tests": [test.name for test in full_mocks(db, track_id)],
        "this_week": winner_json(leading[0] if leading else None),
        "last_week": winner_json(give_prize(db, track_id, now)),
        "pass_until": start + PRIZE_DAYS * DAY,
        "prize_min_percent": round(PRIZE_MIN_SHARE * 100),
    }
