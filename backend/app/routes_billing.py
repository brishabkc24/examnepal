"""The wallet as the app sees it: what a test costs this person, buying tests, and the
check that a payment went through. The rules themselves are in billing.py."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import codes
from .approval import request_of_guest
from .billing import (
    MAX_TESTS_PER_PURCHASE,
    NeedsAccount,
    PaymentError,
    allowance,
    begin_purchase,
    confirm_purchase,
)
from .deps import current_user, get_db
from .models import User

router = APIRouter(prefix="/api/billing")

ACCOUNT_FIRST = "Create a free account to sit mock tests."


class CheckoutBody(BaseModel):
    tests: int = Field(default=1, ge=1, le=MAX_TESTS_PER_PURCHASE)
    provider: str | None = Field(default=None, max_length=30)


class ConfirmBody(BaseModel):
    reference: str = Field(max_length=80)
    data: dict[str, str] = Field(default_factory=dict, max_length=40)


def _return_address(request: Request) -> str:
    """Where the gateway sends the person back: the app's own /paid page, on the address the
    app was opened from. Only addresses this server already serves or allows are accepted."""
    origin = request.headers.get("origin", "")
    own = origin.split("://", 1)[-1] == request.headers.get("host", "")
    if origin and (own or origin in request.app.state.origins):
        return f"{origin}/paid"
    raise HTTPException(status_code=400, detail="A purchase must be started from the app.")


@router.get("")
def my_allowance(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    terms = allowance(db, user, request.app.state.pricing)
    asked = request_of_guest(db, user) if user.email is None else None
    terms["waiting"] = asked is not None and asked.status == "pending"
    # Where email is set up, an account confirms its email before its first mock test (see codes.py).
    terms["mail"] = codes.is_on(request.app)
    terms["confirmed"] = not codes.unconfirmed(request.app, db, user)
    return terms


@router.post("/checkout")
def checkout(
    body: CheckoutBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    try:
        started = begin_purchase(db, user, request.app.state.pricing, body.tests, body.provider, _return_address(request))
    except NeedsAccount as error:
        raise HTTPException(status_code=403, detail=ACCOUNT_FIRST) from error
    except PaymentError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    db.commit()
    return started


@router.post("/confirm")
def confirm(
    body: ConfirmBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> dict:
    pricing = request.app.state.pricing
    try:
        payment = confirm_purchase(db, user, pricing, body.reference, body.data)
    except PaymentError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    db.commit()
    return {"paid": True, "tests": payment.tests, "amount": payment.amount, "allowance": allowance(db, user, pricing)}
