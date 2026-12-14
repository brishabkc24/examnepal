"""Who may start a mock test, and what it costs.

Practice is free for everyone. A mock test needs an account; each account gets a few
tests free, and after that every test costs a fixed price. A paid test is a "credit" in
the person's wallet: buying adds credits, starting a test uses one. Two things lift the
price: a free pass, which runs for a time (the week's best scorer wins one), and free
access, which the admin gives to an account and which lasts until the admin takes it away.

Taking money is left to a payment gateway, which plugs in here as a `Provider`. Until
one is registered nobody can buy, and the admin can hand out tests by hand.

Adding a gateway (eSewa, Khalti, ...) is three steps:

  1. Write a class with the two methods of `Provider` below.
  2. Register it in `providers_from_settings`, switched on by the host's settings
     (its merchant code and secret come from the environment, never from the code).
  3. Nothing else: the checkout and confirm routes, the wallet, the history and the
     pages of the app already work through this interface. `DemoProvider` is a
     working example that takes no money.
"""

from __future__ import annotations

import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .institutes import active_class
from .models import FreeAccess, FreePass, Payment, Setting, User, Wallet, WalletEntry

log = logging.getLogger("examapp")

CURRENCY = "NPR"
MAX_TESTS_PER_PURCHASE = 50


class NeedsAccount(Exception):
    """A guest tried to start a mock test."""


class NeedsPayment(Exception):
    """The free tests are used and the wallet is empty."""


class PaymentError(Exception):
    """A purchase that cannot go ahead. The message is shown to the person."""


class Provider(Protocol):
    """A payment gateway.

    name   the word kept with each payment and sent by the app when it starts one
    label  what the person sees on the button ("eSewa")
    """

    name: str
    label: str

    def start(self, payment: Payment, return_url: str) -> dict:
        """Begin a payment of `payment.amount` rupees for order `payment.reference`.

        Returns what the app needs to send the person to the gateway:
          {"url": "https://..."}                      go to this address, or
          {"url": "...", "fields": {...}}             post this form to this address.
        The gateway must bring the person back to `return_url`, which already carries
        ?reference=<payment.reference>; anything the gateway adds to it is handed to verify().
        """
        ...

    def verify(self, payment: Payment, data: dict[str, str]) -> str | None:
        """Was this payment really made, in full? Ask the gateway's own server: `data` is
        whatever came back with the person and can be forged, so it is only a hint.
        Returns the gateway's transaction id if paid, None if not."""
        ...


class DemoProvider:
    """A pretend gateway for trying the whole purchase on a laptop. It takes no money and
    says yes to everything, so it must never be switched on where real people pay."""

    name = "demo"
    label = "Demo payment (no money)"

    def start(self, payment: Payment, return_url: str) -> dict:
        return {"url": f"{return_url}&demo=paid"}

    def verify(self, payment: Payment, data: dict[str, str]) -> str | None:
        return f"demo-{payment.reference}" if data.get("demo") == "paid" else None


def providers_from_settings() -> dict[str, Provider]:
    """The gateways the host has switched on. EXAMAPP_PAYMENTS is a comma-separated list of names."""
    wanted = {name.strip().lower() for name in os.environ.get("EXAMAPP_PAYMENTS", "").split(",") if name.strip()}
    found: dict[str, Provider] = {}
    if "demo" in wanted:
        log.warning("EXAMAPP_PAYMENTS includes the demo gateway: tests can be had for nothing")
        found["demo"] = DemoProvider()
    # A real gateway is added here, for example:
    #   if "esewa" in wanted:
    #       found["esewa"] = EsewaProvider(os.environ["ESEWA_MERCHANT"], os.environ["ESEWA_SECRET"])
    for name in wanted - set(found):
        log.warning("EXAMAPP_PAYMENTS names %r, which this server does not know", name)
    return found


@dataclass
class Pricing:
    """free_tests: how many tests an account gets for nothing. price: rupees per test after
    that; 0 means mock tests are open to everyone, guests included, as practice is."""

    free_tests: int = 2
    price: int = 10
    providers: dict[str, Provider] = field(default_factory=dict)

    @property
    def open(self) -> bool:
        return self.price <= 0


def wallet_of(db: Session, user: User) -> Wallet:
    wallet = db.get(Wallet, user.id)
    if wallet is None:
        wallet = Wallet(user_id=user.id, free_used=0, credits=0)
        db.add(wallet)
        db.flush()
    return wallet


def pass_until(db: Session, user: User, now: float | None = None) -> float | None:
    """When this person's free pass runs out, if they hold one now (see FreePass)."""
    now = time.time() if now is None else now
    return db.scalar(select(func.max(FreePass.until)).where(FreePass.user_id == user.id, FreePass.until > now))


FREE_SWITCH = "free_for_all"  # the key of the admin's choice in the settings table


def free_for_all(db: Session) -> bool:
    """Are mock tests free for every account just now? The admin's switch on the admin page
    decides; where it has never been touched, the host's EXAMAPP_FREE_FOR_ALL does (off if unset).
    A guest still needs an account: the price is lifted, not the sign-up."""
    chosen = db.get(Setting, FREE_SWITCH)
    if chosen is None:
        return os.environ.get("EXAMAPP_FREE_FOR_ALL", "").strip().lower() in ("on", "yes", "true", "1")
    return chosen.value == "on"


def set_free_for_all(db: Session, on: bool) -> None:
    chosen = db.get(Setting, FREE_SWITCH)
    if chosen is None:
        chosen = Setting(key=FREE_SWITCH)
        db.add(chosen)
    chosen.value = "on" if on else "off"
    db.flush()


def has_free_access(db: Session, user: User) -> bool:
    """Is every mock test free for this account? It is while the admin has made the tests
    free for everyone (see free_for_all), when the admin has given this account free access
    (see FreeAccess), and while it holds a seat in the class of an institute that has not
    ended (see institutes.py)."""
    if user.email is None:
        return False
    return free_for_all(db) or db.get(FreeAccess, user.id) is not None or active_class(db, user) is not None


def set_free_access(db: Session, user: User, on: bool, note: str = "") -> None:
    """Gives an account free access to every mock test, or takes it away again."""
    held = db.get(FreeAccess, user.id)
    if on and held is None:
        db.add(FreeAccess(user_id=user.id, note=note[:200]))
    elif on:
        held.note = note[:200] or held.note
    elif held is not None:
        db.delete(held)
    db.flush()


def allowance(db: Session, user: User, pricing: Pricing) -> dict:
    """What the app shows before a test: may this person start one, and on what terms."""
    account = user.email is not None
    unlimited = has_free_access(db, user)
    institute = active_class(db, user) if account else None
    free_until = pass_until(db, user) if account else None
    wallet = db.get(Wallet, user.id) if account else None
    free_left = max(0, pricing.free_tests - (wallet.free_used if wallet else 0)) if account else 0
    credits = wallet.credits if wallet else 0
    return {
        "open": pricing.open,
        "account": account,
        "free_tests": pricing.free_tests,
        "free_left": free_left,
        "credits": credits,
        "price": pricing.price,
        "currency": CURRENCY,
        "pass_until": free_until,
        "unlimited": unlimited,  # every test is free for this account: the admin's free access, or their class
        "institute": institute.name if institute else None,  # the class that makes them free, when it is a class
        "free_for_all": free_for_all(db),  # the admin has made mock tests free for every account for now
        "can_start": pricing.open or (account and (unlimited or free_until is not None or free_left > 0 or credits > 0)),
        "providers": [{"name": provider.name, "label": provider.label} for provider in pricing.providers.values()],
    }


def check_may_start(user: User, pricing: Pricing) -> None:
    if not pricing.open and user.email is None:
        raise NeedsAccount


def charge(db: Session, user: User, pricing: Pricing) -> str | None:
    """Takes one test from the wallet: a free one while they last, then a paid one.
    Returns "free" or "paid" (None when tests are open), or raises if there is none to take.
    Someone with free access from the admin, or holding a free pass, is charged nothing and
    keeps their wallet: that returns "pass".

    Each step is one UPDATE that only succeeds while there is something left, so two
    taps at the same moment cannot both use the last test.
    """
    if pricing.open:
        return None
    check_may_start(user, pricing)
    if has_free_access(db, user) or pass_until(db, user) is not None:
        return "pass"
    wallet_of(db, user)
    used_free = db.execute(
        update(Wallet)
        .where(Wallet.user_id == user.id, Wallet.free_used < pricing.free_tests)
        .values(free_used=Wallet.free_used + 1)
    )
    if used_free.rowcount:
        return "free"
    used_paid = db.execute(
        update(Wallet).where(Wallet.user_id == user.id, Wallet.credits > 0).values(credits=Wallet.credits - 1)
    )
    if used_paid.rowcount:
        return "paid"
    raise NeedsPayment


def add_tests(db: Session, user_id: int, tests: int, kind: str, note: str = "", payment_id: int | None = None) -> None:
    """Puts tests into a wallet and writes the line of history that says why."""
    if db.get(Wallet, user_id) is None:
        db.add(Wallet(user_id=user_id, free_used=0, credits=0))
        db.flush()
    db.execute(update(Wallet).where(Wallet.user_id == user_id).values(credits=Wallet.credits + tests))
    db.add(WalletEntry(user_id=user_id, kind=kind, tests=tests, payment_id=payment_id, note=note[:200]))


def begin_purchase(db: Session, user: User, pricing: Pricing, tests: int, provider_name: str | None, return_to: str) -> dict:
    """Opens a payment and asks the gateway where to send the person."""
    if pricing.open:
        raise PaymentError("Mock tests are free. There is nothing to buy.")
    if user.email is None:
        raise NeedsAccount
    if not pricing.providers:
        raise PaymentError("Online payment is not open yet.")
    if not 1 <= tests <= MAX_TESTS_PER_PURCHASE:
        raise PaymentError(f"Buy between 1 and {MAX_TESTS_PER_PURCHASE} tests at a time.")
    provider = pricing.providers.get(provider_name or "") if provider_name else next(iter(pricing.providers.values()))
    if provider is None:
        raise PaymentError("That way of paying is not available.")
    payment = Payment(
        user_id=user.id,
        provider=provider.name,
        reference=secrets.token_urlsafe(12),
        tests=tests,
        amount=tests * pricing.price,
    )
    db.add(payment)
    db.flush()
    joiner = "&" if "?" in return_to else "?"
    step = provider.start(payment, f"{return_to}{joiner}reference={payment.reference}")
    return {"reference": payment.reference, "provider": provider.name, "amount": payment.amount, "tests": tests, "pay": step}


def confirm_purchase(db: Session, user: User, pricing: Pricing, reference: str, data: dict[str, str]) -> Payment:
    """Checks a payment with its gateway and, the first time it is found paid, adds the tests.
    Safe to call again: a payment already counted is not counted twice."""
    payment = db.query(Payment).filter(Payment.reference == reference, Payment.user_id == user.id).one_or_none()
    if payment is None:
        raise PaymentError("There is no such payment.")
    if payment.status == "paid":
        return payment
    provider = pricing.providers.get(payment.provider)
    if provider is None:
        raise PaymentError("That way of paying is not available.")
    provider_ref = provider.verify(payment, data)
    if provider_ref is None:
        raise PaymentError("The payment has not gone through. If money left your account, it will be checked again.")
    # Only one request may turn a pending payment into a paid one, so the tests are added once.
    won = db.execute(
        update(Payment)
        .where(Payment.id == payment.id, Payment.status != "paid")
        .values(status="paid", provider_ref=provider_ref[:200], paid_at=time.time())
    )
    if won.rowcount:
        add_tests(db, user.id, payment.tests, "bought", f"{payment.provider} {payment.reference}", payment.id)
    db.flush()
    db.refresh(payment)
    return payment
