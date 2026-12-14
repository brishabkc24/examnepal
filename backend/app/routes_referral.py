"""Invites as the app sees them: an account's own code and what it has earned. The rules
themselves are in referral.py; the code a new person signs up with goes in with the
sign-up (routes_auth.py), and the reward is paid when a test is handed in (routes_tests.py)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .deps import current_user, get_db
from .models import InviteCode, User
from .referral import code_of, summary

router = APIRouter(prefix="/api/referral")


@router.get("")
def my_invites(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """What the Account page shows in "Invite a friend", and what the sign-up form needs to
    know: whether invites are on and how many tests a reward is. Only an account has a code;
    a guest is told the terms and nothing else."""
    tests = request.app.state.referral_tests
    code = None
    if tests > 0 and user.email is not None:
        try:
            code = code_of(db, user)
            db.commit()
        except IntegrityError as error:  # asked for twice at the same moment, or two accounts drew one code
            db.rollback()
            held = db.get(InviteCode, user.id)
            if held is None:
                raise HTTPException(status_code=409, detail="That did not go through. Try again.") from error
            code = held.code
    return summary(db, user, tests, code)
