"""Institutes as the app sees them: the admin makes and runs them, a student joins and
leaves a class with its code, and the teacher looks at how the class is doing. The rules
themselves are in institutes.py.

A class can be opened only by its own teacher. To everyone else it does not exist.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .accounts import AccountError, clean_email
from .deps import current_user, get_db, require_admin
from .institutes import (
    MAX_SEATS,
    InstituteError,
    change,
    class_of,
    clean_name,
    close,
    create,
    end_of,
    finished_tests,
    join,
    last_day,
    leave,
    remove,
    replace_code,
    seats_used,
    seats_used_in,
    show_code,
    students,
)
from .models import Institute, InstituteMember, User
from .routes_admin import MAX_ID, MAX_LISTED

router = APIRouter(prefix="/api/institute")
guarded = APIRouter(prefix="/api/admin/institutes", dependencies=[Depends(require_admin)])


def institute_json(institute: Institute, used: int, now: float) -> dict:
    """An institute as its teacher and the admin see it, with its join code."""
    return {
        "id": institute.id,
        "name": institute.name,
        "seats": institute.seats,
        "used": used,
        "ends_at": institute.ends_at,
        "last_day": last_day(institute),
        "ended": institute.ends_at <= now,
        "code": show_code(institute.code),
    }


def _refuse(error: InstituteError) -> HTTPException:
    return HTTPException(status_code=error.status, detail=str(error))


# ---------------------------------------------------------------- the admin


class InstituteBody(BaseModel):
    name: str = Field(max_length=200)
    teacher: str = Field(max_length=300)  # the email of the teacher's account
    seats: int = Field(ge=1, le=MAX_SEATS)
    last_day: str = Field(max_length=20)  # "2027-03-31"


class ChangeBody(BaseModel):
    seats: int | None = Field(default=None, ge=1, le=MAX_SEATS)
    last_day: str | None = Field(default=None, max_length=20)


def _institute(db: Session, institute_id: int) -> Institute:
    institute = db.get(Institute, institute_id)
    if institute is None:
        raise HTTPException(status_code=404, detail="There is no such institute.")
    return institute


def _admin_json(db: Session, institute: Institute, now: float) -> dict:
    teacher = db.get(User, institute.teacher_id)
    return {
        **institute_json(institute, seats_used(db, institute.id), now),
        "teacher": {"name": teacher.name, "email": teacher.email},
        "created_at": institute.created_at,
    }


@guarded.get("")
def institutes(db: Session = Depends(get_db)) -> dict:
    """Every institute, the newest first, with its seats, its last day, its teacher and its code."""
    now = time.time()
    rows = db.execute(
        select(Institute, User.name, User.email)
        .join(User, User.id == Institute.teacher_id)
        .order_by(Institute.created_at.desc(), Institute.id.desc())
        .limit(MAX_LISTED)
    ).all()
    used = seats_used_in(db, [institute.id for institute, _, _ in rows])
    return {
        "institutes": [
            {
                **institute_json(institute, used.get(institute.id, 0), now),
                "teacher": {"name": name, "email": email},
                "created_at": institute.created_at,
            }
            for institute, name, email in rows
        ],
        "total": db.scalar(select(func.count()).select_from(Institute)) or 0,
    }


@guarded.post("")
def create_institute(body: InstituteBody, db: Session = Depends(get_db)) -> dict:
    """Makes an institute for a coaching centre that has paid. The teacher must already
    have an account: it is found by its email."""
    now = time.time()
    try:
        name = clean_name(body.name)
        email = clean_email(body.teacher)
        ends_at = end_of(body.last_day, now)
    except (AccountError, InstituteError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    teacher = db.scalar(select(User).where(User.email == email))
    if teacher is None:
        raise HTTPException(status_code=404, detail="There is no account with this email. The teacher signs up first.")
    try:
        institute = create(db, name, teacher, body.seats, ends_at)
        db.commit()
    except IntegrityError as error:  # two institutes drew the same code at the same moment
        db.rollback()
        raise HTTPException(status_code=409, detail="That did not go through. Try again.") from error
    return {"institute": _admin_json(db, institute, now)}


@guarded.patch("/{institute_id}")
def change_institute(body: ChangeBody, institute_id: int = Path(ge=1, le=MAX_ID), db: Session = Depends(get_db)) -> dict:
    """Changes the seats an institute has bought, its last day, or both."""
    institute = _institute(db, institute_id)
    now = time.time()
    try:
        ends_at = end_of(body.last_day, now) if body.last_day is not None else None
        change(db, institute, body.seats, ends_at)
    except InstituteError as error:
        db.rollback()
        raise _refuse(error) from error
    db.commit()
    return {"institute": _admin_json(db, institute, now)}


@guarded.post("/{institute_id}/close")
def close_institute(institute_id: int = Path(ge=1, le=MAX_ID), db: Session = Depends(get_db)) -> dict:
    """Ends an institute's access at once: from now its students pay for tests as everyone
    else does. Giving it a later last day opens it again."""
    institute = _institute(db, institute_id)
    now = time.time()
    close(db, institute, now)
    db.commit()
    return {"institute": _admin_json(db, institute, now)}


@guarded.post("/{institute_id}/code")
def admin_new_code(institute_id: int = Path(ge=1, le=MAX_ID), db: Session = Depends(get_db)) -> dict:
    """Replaces an institute's join code. The old one stops working at once."""
    institute = _institute(db, institute_id)
    _new_code(db, institute)
    return {"institute": _admin_json(db, institute, time.time())}


def _new_code(db: Session, institute: Institute) -> None:
    try:
        replace_code(db, institute)
        db.commit()
    except IntegrityError as error:  # another institute drew the same code at the same moment
        db.rollback()
        raise HTTPException(status_code=409, detail="That did not go through. Try again.") from error


# ---------------------------------------------------------------- a student


class JoinBody(BaseModel):
    code: str = Field(max_length=40)


def _seat_json(db: Session, user: User, now: float) -> dict | None:
    """The class this person is in, as they see it."""
    found = class_of(db, user)
    if found is None:
        return None
    institute, seat = found
    teacher = db.get(User, institute.teacher_id)
    return {
        "name": institute.name,
        "teacher": teacher.name,
        "ends_at": institute.ends_at,
        "ended": institute.ends_at <= now,
        "joined_at": seat.joined_at,
    }


@router.get("")
def my_classes(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """What the Account page shows: the class this person is in, and the classes they teach."""
    now = time.time()
    taught = db.scalars(
        select(Institute)
        .where(Institute.teacher_id == user.id)
        .order_by(Institute.created_at.desc(), Institute.id.desc())
        .limit(MAX_LISTED)
    ).all()
    used = seats_used_in(db, [institute.id for institute in taught])
    return {
        "member": _seat_json(db, user, now),
        "teaching": [
            {
                "id": institute.id,
                "name": institute.name,
                "seats": institute.seats,
                "used": used.get(institute.id, 0),
                "ends_at": institute.ends_at,
                "ended": institute.ends_at <= now,
            }
            for institute in taught
        ],
    }


@router.post("/join")
def join_class(body: JoinBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Takes a seat in the class with this code. 404 means no class has the code, 409 that
    the class has ended or is full. Someone in another class is moved to this one."""
    if not request.app.state.join_throttle.allow(str(user.id)):
        raise HTTPException(status_code=429, detail="Too many tries. Wait a while, then type the code again.")
    now = time.time()
    try:
        _, left = join(db, user, body.code, now)
        db.commit()
    except InstituteError as error:
        db.rollback()
        raise _refuse(error) from error
    except IntegrityError as error:  # the same person joining twice at the same moment
        db.rollback()
        raise HTTPException(status_code=409, detail="That did not go through. Try again.") from error
    return {"member": _seat_json(db, user, now), "left": left.name if left else None}


@router.post("/leave")
def leave_class(user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Gives up this person's seat. Their tests cost the usual price again."""
    left = leave(db, user)
    db.commit()
    return {"left": left.name if left else None}


# ---------------------------------------------------------------- the teacher


def _taught(db: Session, institute_id: int, user: User) -> Institute:
    institute = db.get(Institute, institute_id)
    if institute is None or institute.teacher_id != user.id:
        raise HTTPException(status_code=404, detail="There is no such class.")
    return institute


def _student(db: Session, institute: Institute, user_id: int) -> User:
    seat = db.get(InstituteMember, user_id)
    student = db.get(User, user_id) if seat is not None and seat.institute_id == institute.id else None
    if student is None:
        raise HTTPException(status_code=404, detail="There is no such student in this class.")
    return student


@router.get("/{institute_id}")
def class_view(
    institute_id: int = Path(ge=1, le=MAX_ID), user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """The teacher's page: the class, its join code, and each student with what their
    finished mock tests say."""
    institute = _taught(db, institute_id, user)
    listed = students(db, institute)
    return {"institute": institute_json(institute, seats_used(db, institute.id), time.time()), "students": listed}


@router.get("/{institute_id}/students/{user_id}")
def student_view(
    institute_id: int = Path(ge=1, le=MAX_ID),
    user_id: int = Path(ge=1, le=MAX_ID),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    """One student of the class: the mock tests they have finished, the newest first."""
    institute = _taught(db, institute_id, user)
    student = _student(db, institute, user_id)
    return {
        "institute": {"id": institute.id, "name": institute.name},
        "student": {"id": student.id, "name": student.name},
        "tests": finished_tests(db, student.id),
    }


@router.delete("/{institute_id}/students/{user_id}")
def remove_student(
    institute_id: int = Path(ge=1, le=MAX_ID),
    user_id: int = Path(ge=1, le=MAX_ID),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Takes a student out of the class. Their seat is free for someone else, and their
    tests cost the usual price again."""
    institute = _taught(db, institute_id, user)
    student = _student(db, institute, user_id)
    remove(db, institute, student.id)
    db.commit()
    return {"removed": student.name, "used": seats_used(db, institute.id)}


@router.post("/{institute_id}/code")
def new_code(
    institute_id: int = Path(ge=1, le=MAX_ID), user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    """Replaces the class's join code. The old one stops working at once; students already
    in the class stay in it."""
    institute = _taught(db, institute_id, user)
    _new_code(db, institute)
    return {"code": show_code(institute.code)}
