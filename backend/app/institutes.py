"""Institutes: a coaching centre pays the site owner once, and its whole class sits mock tests free.

The admin makes an institute on the admin page: its name, the teacher's account, how many
seats (students) it bought and the last day of its access. Each institute has a join code.
A student types the code on their Account page and takes a seat. While they hold a seat in
an institute that has not ended, every mock test is free for them, exactly as with the
admin's free access (billing.py), and their wallet is left alone. A student is in one class
at a time: joining another moves them there, and they can leave.

The teacher sees how the class is doing: each student's finished mock tests and scores.
A student's email is not shown to the teacher. Only where two students of a class have the
same name is the beginning of each one's email shown beside it, as little as tells them apart.

The last day of access is a day in Nepal, and the access runs to the end of it.
"""

from __future__ import annotations

import secrets
import time
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .board import NEPAL
from .models import Attempt, Institute, InstituteMember, Test, Track, User

MAX_NAME = 80
MAX_SEATS = 1000  # the most students one institute may hold, and so the longest list a teacher is sent
MAX_YEARS = 10  # how far ahead the last day of access may be
MAX_TESTS_SHOWN = 100  # a student's finished tests the teacher is shown, the newest

# A code is read aloud in a classroom and typed on a phone, so it has none of the characters
# that pass for one another: no B or 8, no I, L or 1, no O or 0, no S or 5, no Z or 2.
CODE_LETTERS = "ACDEFGHJKMNPQRTUVWXY34679"
CODE_LENGTH = 8


class InstituteError(Exception):
    """Something the rules of a class do not allow. The message is shown to the person."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


def clean_name(value: object) -> str:
    name = " ".join(value.split()) if isinstance(value, str) else ""
    if not name:
        raise InstituteError("The institute's name is missing.", 400)
    if len(name) > MAX_NAME:
        raise InstituteError(f"Use a name of at most {MAX_NAME} characters.", 400)
    return name


def end_of(value: object, now: float) -> float:
    """The moment access ends, for a last day given as "2027-03-31": the end of that day in Nepal."""
    try:
        day = date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        day = None
    if day is None:
        raise InstituteError("Choose the last day of the access.", 400)
    today = datetime.fromtimestamp(now, NEPAL).date()
    if day < today:
        raise InstituteError("That day has already passed. Choose today or a later day.", 400)
    if day.year > today.year + MAX_YEARS:
        raise InstituteError(f"Choose a day within the next {MAX_YEARS} years.", 400)
    return (datetime(day.year, day.month, day.day, tzinfo=NEPAL) + timedelta(days=1)).timestamp()


def last_day(institute: Institute) -> str:
    """The last day of an institute's access as a date in Nepal, "2027-03-31"."""
    return datetime.fromtimestamp(institute.ends_at - 1, NEPAL).date().isoformat()


def clean_code(value: object) -> str:
    """A code as it is kept: capitals, without the spaces and hyphens people type into it."""
    return "".join(letter for letter in value.upper() if letter.isalnum()) if isinstance(value, str) else ""


def show_code(code: str) -> str:
    """A code as it is shown and read aloud: two groups of four."""
    return f"{code[:4]}-{code[4:]}"


def new_code(db: Session) -> str:
    """A code that no institute has."""
    while True:
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
        if db.scalar(select(Institute.id).where(Institute.code == code)) is None:
            return code


def seats_used(db: Session, institute_id: int) -> int:
    return db.scalar(select(func.count()).select_from(InstituteMember).where(InstituteMember.institute_id == institute_id)) or 0


def seats_used_in(db: Session, institute_ids: list[int]) -> dict[int, int]:
    """Seats taken in each of these institutes; one with none is left out."""
    if not institute_ids:
        return {}
    rows = db.execute(
        select(InstituteMember.institute_id, func.count())
        .where(InstituteMember.institute_id.in_(institute_ids))
        .group_by(InstituteMember.institute_id)
    )
    return {institute_id: used for institute_id, used in rows}


def class_of(db: Session, user: User) -> tuple[Institute, InstituteMember] | None:
    """The class this person holds a seat in, ended or not, and their seat."""
    found = db.execute(
        select(Institute, InstituteMember)
        .join(InstituteMember, InstituteMember.institute_id == Institute.id)
        .where(InstituteMember.user_id == user.id)
    ).first()
    return None if found is None else (found[0], found[1])


def active_class(db: Session, user: User, now: float | None = None) -> Institute | None:
    """The class this person sits mock tests free through: one they are in that has not ended."""
    now = time.time() if now is None else now
    return db.scalar(
        select(Institute)
        .join(InstituteMember, InstituteMember.institute_id == Institute.id)
        .where(InstituteMember.user_id == user.id, Institute.ends_at > now)
    )


def _hold(db: Session, institute: Institute) -> None:
    """Keeps the institute's row to this request until it is saved, so two students cannot
    take the last seat at the same moment, and reads the row again as it now stands."""
    db.execute(update(Institute).where(Institute.id == institute.id).values(seats=Institute.seats))
    db.refresh(institute)


def create(db: Session, name: str, teacher: User, seats: int, ends_at: float) -> Institute:
    institute = Institute(name=name, teacher_id=teacher.id, seats=seats, ends_at=ends_at, code=new_code(db))
    db.add(institute)
    db.flush()
    return institute


def change(db: Session, institute: Institute, seats: int | None = None, ends_at: float | None = None) -> None:
    """Changes how many seats an institute has, or when its access ends. Nobody is put out
    of a class by this: the seats cannot go below the number of students already in it."""
    if seats is not None:
        _hold(db, institute)
        used = seats_used(db, institute.id)
        if seats < used:
            raise InstituteError(
                f"{used} students are in this class. Keep at least {used} seats, or have the teacher remove some first."
            )
        institute.seats = seats
    if ends_at is not None:
        institute.ends_at = ends_at
    db.flush()


def close(db: Session, institute: Institute, now: float | None = None) -> None:
    """Ends an institute's access at once. Its students keep their seats and pay for tests
    as everyone else does; a later last day opens it again."""
    now = time.time() if now is None else now
    institute.ends_at = min(institute.ends_at, now)
    db.flush()


def replace_code(db: Session, institute: Institute) -> None:
    """Gives the institute a new join code. The old one stops working; students already in stay in."""
    institute.code = new_code(db)
    db.flush()


def join(db: Session, user: User, typed: object, now: float | None = None) -> tuple[Institute, Institute | None]:
    """Seats this person in the class with this code. Returns the class, and the class they
    left for it if they were in another. Joining the class they are already in changes nothing."""
    now = time.time() if now is None else now
    if user.email is None:
        raise InstituteError("Create a free account to join a class.", 403)
    code = clean_code(typed)
    institute = db.scalar(select(Institute).where(Institute.code == code)) if code else None
    if institute is None:
        raise InstituteError("No class has this code. Check it with your teacher.", 404)
    if institute.ends_at <= now:
        raise InstituteError(f"{institute.name} has ended, so nobody can join it now.")
    seat = db.get(InstituteMember, user.id)
    if seat is not None and seat.institute_id == institute.id:
        return institute, None
    _hold(db, institute)
    if seats_used(db, institute.id) >= institute.seats:
        raise InstituteError(f"{institute.name} is full: all {institute.seats} seats are taken. Ask your teacher for a seat.")
    if seat is None:
        db.add(InstituteMember(user_id=user.id, institute_id=institute.id, joined_at=now))
        left = None
    else:
        left = db.get(Institute, seat.institute_id)
        seat.institute_id = institute.id
        seat.joined_at = now
    db.flush()
    return institute, left


def leave(db: Session, user: User) -> Institute | None:
    """Gives up this person's seat. Returns the class they were in, if any."""
    found = class_of(db, user)
    if found is None:
        return None
    institute, seat = found
    db.delete(seat)
    db.flush()
    return institute


def remove(db: Session, institute: Institute, user_id: int) -> bool:
    """Takes a student out of this class. Returns whether they were in it."""
    gone = db.execute(
        delete(InstituteMember).where(InstituteMember.user_id == user_id, InstituteMember.institute_id == institute.id)
    )
    return bool(gone.rowcount)


def _percent(share: float | None) -> float | None:
    return None if share is None else round(share * 100, 1)


def _beginning(email: str, length: int) -> str:
    name, _, domain = email.partition("@")
    return email if length >= len(name) else f"{name[:length]}...@{domain}"


def tell_apart(emails: list[str]) -> list[str]:
    """The shortest beginnings of these emails that still differ from one another, each with
    its domain: "as...@gmail.com" and "an...@gmail.com"."""
    longest = max(len(email.partition("@")[0]) for email in emails)
    for length in range(1, longest):
        hints = [_beginning(email, length) for email in emails]
        if len(set(hints)) == len(hints):
            return hints
    return emails


def students(db: Session, institute: Institute) -> list[dict]:
    """The students of a class by name, each with what their finished mock tests say: how
    many, the best and the average share of the marks as percentages, and when they were
    last here. `hint` is the beginning of the email, given only to students who share a name."""
    share = Attempt.score / Attempt.max_score
    in_class = select(InstituteMember.user_id).where(InstituteMember.institute_id == institute.id)
    finished = (
        select(
            Attempt.user_id,
            func.count().label("tests"),
            func.max(share).label("best"),
            func.avg(share).label("average"),
        )
        .where(Attempt.user_id.in_(in_class), Attempt.submitted_at.is_not(None), Attempt.max_score > 0)
        .group_by(Attempt.user_id)
        .subquery()
    )
    rows = db.execute(
        select(User, InstituteMember.joined_at, finished.c.tests, finished.c.best, finished.c.average)
        .join(InstituteMember, InstituteMember.user_id == User.id)
        .outerjoin(finished, finished.c.user_id == User.id)
        .where(InstituteMember.institute_id == institute.id)
        .order_by(func.lower(User.name), User.id)
        .limit(MAX_SEATS)
    ).all()
    namesakes: dict[str, list[User]] = {}
    for user, *_ in rows:
        namesakes.setdefault(user.name.casefold(), []).append(user)
    hints: dict[int, str] = {}
    for same in namesakes.values():
        if len(same) > 1:
            hints.update(zip((user.id for user in same), tell_apart([user.email or "" for user in same])))
    return [
        {
            "id": user.id,
            "name": user.name,
            "hint": hints.get(user.id),
            "tests": tests or 0,
            "best": _percent(best),
            "average": _percent(average),
            "last_active": user.seen_at,
            "joined_at": joined_at,
        }
        for user, joined_at, tests, best, average in rows
    ]


def finished_tests(db: Session, user_id: int) -> list[dict]:
    """A student's finished mock tests, the newest first: which paper, the score and the day."""
    rows = db.execute(
        select(Test.name, Track.name, Attempt.score, Attempt.max_score, Attempt.submitted_at)
        .join(Test, Test.id == Attempt.test_id)
        .join(Track, Track.id == Test.track_id)
        .where(Attempt.user_id == user_id, Attempt.submitted_at.is_not(None), Attempt.max_score > 0)
        .order_by(Attempt.submitted_at.desc(), Attempt.id.desc())
        .limit(MAX_TESTS_SHOWN)
    )
    return [
        {"test": test, "exam": exam, "score": score, "max": max_score, "percent": _percent(score / max_score), "at": at}
        for test, exam, score, max_score, at in rows
    ]
