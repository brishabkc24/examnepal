"""Building the server: database, starter content, the API routes and the website.

Settings come from the environment:

  DATABASE_URL            a Postgres address; without it a SQLite file in backend/data is used
  EXAMAPP_ADMIN_PASSWORD  twelve characters or more switches the admin page on
  EXAMAPP_ADMIN_USER      the admin's username; when set, the admin page asks for it with the password
  EXAMAPP_APPROVE_ACCOUNTS  "off" lets people sign up without the admin's approval; anything else, or
                          nothing, means each new account waits for the admin. This is only where it
                          starts: the admin page has a switch, and once used it wins (see approval.py)
  EXAMAPP_STATIC          the folder of the built website, when this server should serve it
  EXAMAPP_SEED_IN_BACKGROUND  "on" starts answering at once and loads the question files behind it,
                          file by file. For a host that gives a server only a few minutes to start:
                          the bank is too large to load in that time (the Dockerfile sets it)
  EXAMAPP_CORS_ORIGINS    extra web addresses allowed to call the API, comma separated
  EXAMAPP_FREE_TESTS      how many mock tests an account gets free (2)
  EXAMAPP_TEST_PRICE      rupees for each test after that (10); 0 opens mock tests to everyone, free
  EXAMAPP_PAYMENTS        payment gateways switched on, comma separated (see billing.py); empty = none yet
  EXAMAPP_REFERRAL_TESTS  free mock tests for each of two friends when one invites the other and the
                          invited one hands in a first mock test (2; see referral.py); 0 switches invites off
  EXAMAPP_CLIENT_IP_HEADER  the header in which the host's own proxy writes the visitor's address
                          (CF-Connecting-IP on Render); empty when the server is reached directly
  EXAMAPP_MAIL            how email is sent: "smtp", with the EXAMAPP_SMTP_* settings and EXAMAPP_MAIL_FROM
                          (see mailer.py; "log" is for a laptop only). Empty = email is off: no account is
                          asked to confirm its email, and a forgotten password is a matter for the admin
"""

from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from . import routes_admin, routes_auth, routes_billing, routes_institute, routes_referral, routes_study, routes_tests
from .accounts import MIN_ADMIN_PASSWORD, Busy, LoginBrake, Throttle, admin_token_valid
from .billing import Pricing, providers_from_settings
from .catalog import SEED_DIR, load_questions, posts_of, sync_catalog
from .codes import CODES_PER_HOUR
from .db import open_database
from .deps import client_ip
from .mailer import Mailer, mailer_from_settings
from .models import Question
from .shield import BodyLimit, SecurityHeaders
from .site import serve_site

log = logging.getLogger("examapp")

# The phone app is the same website packed into an app, served from these addresses
# on the phone, so its calls to the API come from another origin and must be allowed.
APP_ORIGINS = ["https://localhost", "http://localhost", "capacitor://localhost"]
DEV_ORIGINS = ["http://127.0.0.1:5183", "http://localhost:5183", "http://127.0.0.1:4183", "http://localhost:4183"]

# The largest honest request is a full answer sheet, a few kilobytes. Only the signed-in
# admin's bulk import (up to 2,000 questions) needs real room.
MAX_BODY = 256 * 1024
MAX_ADMIN_BODY = 8 * 1024 * 1024

OFF_WORDS = {"off", "no", "false", "0"}


def _whole(text: str | None, default: int) -> int:
    """A setting that should be a whole number of zero or more; anything else falls back to the default."""
    try:
        return max(0, int(text)) if text and text.strip() else default
    except ValueError:
        return default


def create_app(
    *,
    database: str | None = None,
    admin_password: str | None = None,
    static: Path | None = None,
    seed_dir: Path | None = SEED_DIR,
    client_ip_header: str | None = None,
    pricing: Pricing | None = None,
    admin_user: str | None = None,
    approve_accounts: bool | None = None,
    seed_in_background: bool | None = None,
    mailer: Mailer | None = None,
    referral_tests: int | None = None,
) -> FastAPI:
    database = database if database is not None else os.environ.get("DATABASE_URL")
    if admin_password is None:
        admin_password = os.environ.get("EXAMAPP_ADMIN_PASSWORD", "")
    if admin_password and len(admin_password) < MIN_ADMIN_PASSWORD:
        log.warning("EXAMAPP_ADMIN_PASSWORD is shorter than %d characters: the admin page stays off", MIN_ADMIN_PASSWORD)
        admin_password = ""
    if admin_user is None:
        admin_user = os.environ.get("EXAMAPP_ADMIN_USER", "")
    if approve_accounts is None:
        approve_accounts = os.environ.get("EXAMAPP_APPROVE_ACCOUNTS", "").strip().lower() not in OFF_WORDS
    if approve_accounts and not admin_password:
        log.warning("there is no admin page to approve accounts on: new accounts open without approval")
        approve_accounts = False
    if static is None and os.environ.get("EXAMAPP_STATIC"):
        static = Path(os.environ["EXAMAPP_STATIC"])
    if client_ip_header is None:
        client_ip_header = os.environ.get("EXAMAPP_CLIENT_IP_HEADER", "")
    if pricing is None:
        pricing = Pricing(
            free_tests=_whole(os.environ.get("EXAMAPP_FREE_TESTS"), 2),
            price=_whole(os.environ.get("EXAMAPP_TEST_PRICE"), 10),
            providers=providers_from_settings(),
        )
    if mailer is None:
        mailer = mailer_from_settings()
    if referral_tests is None:
        referral_tests = _whole(os.environ.get("EXAMAPP_REFERRAL_TESTS"), 2)

    if seed_in_background is None:
        seed_in_background = os.environ.get("EXAMAPP_SEED_IN_BACKGROUND", "").strip().lower() in ("on", "yes", "true", "1")

    engine, sessions = open_database(database)
    if seed_dir is not None:
        with sessions() as db:
            sync_catalog(db, seed_dir)
            db.commit()
            if not seed_in_background:
                added = load_questions(db, seed_dir)
                db.commit()
                if added:
                    log.info("added %d starter questions", added)

    def load_behind() -> None:
        """The question files, loaded after the server has begun answering. Each file is
        saved as it goes, so a restart part-way through loses nothing."""
        try:
            with sessions() as db:
                added = load_questions(db, seed_dir, save_each_file=True)
                db.commit()
            log.info("added %d starter questions in the background", added)
        except Exception:  # the server must keep answering whatever a file holds
            log.exception("loading the starter questions stopped")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if seed_in_background and seed_dir is not None:
            threading.Thread(target=load_behind, name="seed", daemon=True).start()
        yield
        engine.dispose()

    app = FastAPI(title="Exam app", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.sessions = sessions
    app.state.posts = posts_of(seed_dir) if seed_dir is not None else {}
    app.state.admin_password = admin_password
    app.state.admin_user = admin_user.strip().lower()
    app.state.approval = approve_accounts  # where it starts; approval.is_on() gives what holds now
    app.state.can_approve = bool(admin_password)
    app.state.client_ip_header = client_ip_header.strip().lower()
    app.state.pricing = pricing
    app.state.referral_tests = max(0, referral_tests)  # the reward for an invite; 0 = invites are off (see referral.py)
    app.state.mailer = mailer  # None while email is off (see codes.py)
    app.state.login_brake = LoginBrake()
    # Phone networks in Nepal put thousands of people behind one address, so these are loose:
    # they stop a script, not a classroom.
    app.state.guest_throttle = Throttle(limit=300, window=3600)
    app.state.signup_throttle = Throttle(limit=40, window=3600)
    app.state.login_throttle = Throttle(limit=120, window=15 * 60)  # every try from one address, right or wrong
    app.state.admin_throttle = Throttle(limit=5, window=15 * 60)
    app.state.report_throttle = Throttle(limit=30, window=3600)  # reports on questions, counted for each person
    app.state.mail_throttle = Throttle(limit=20, window=3600)  # password resets asked for from one address
    app.state.reset_throttle = Throttle(limit=30, window=15 * 60)  # reset codes tried from one address
    app.state.code_throttle = Throttle(limit=CODES_PER_HOUR, window=3600)  # codes emailed to one account
    app.state.join_throttle = Throttle(limit=20, window=3600)  # class codes typed, counted for each person

    extra = [origin.strip() for origin in os.environ.get("EXAMAPP_CORS_ORIGINS", "").split(",") if origin.strip()]
    app.state.origins = set(APP_ORIGINS + DEV_ORIGINS + extra)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=APP_ORIGINS + DEV_ORIGINS + extra,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Admin-Token"],
        max_age=86400,
    )
    # Added last, so they meet a request first: the size cap, then (outermost) the security headers.
    def signed_in_admin(scope: dict) -> bool:
        if not admin_password or not scope["path"].startswith("/api/admin/"):
            return False
        token = dict(scope["headers"]).get(b"x-admin-token", b"").decode("latin1")
        return admin_token_valid(token, admin_password)

    app.add_middleware(BodyLimit, limit=MAX_BODY, roomy=signed_in_admin, roomy_limit=MAX_ADMIN_BODY)
    app.add_middleware(SecurityHeaders)

    @app.exception_handler(Busy)
    async def busy(_request: Request, _error: Busy) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"detail": "The server is busy just now. Try again in a moment."},
            headers={"Retry-After": "5"},
        )

    @app.exception_handler(RequestValidationError)
    async def not_understood(_request: Request, error: RequestValidationError) -> JSONResponse:
        first = error.errors()[0] if error.errors() else {}
        where = ".".join(str(part) for part in first.get("loc", ()) if part not in ("body", "query", "path"))
        detail = f"{where}: {first.get('msg', 'not understood')}" if where else "That request was not understood."
        return JSONResponse(status_code=400, content={"detail": detail})

    @app.get("/api/health")
    def health() -> dict:
        with sessions() as db:
            total = db.scalar(select(func.count()).select_from(Question).where(Question.active)) or 0
        body: dict = {"ok": True, "questions": total}
        # On Render this says which commit is running, so a deploy can be checked from outside.
        commit = os.environ.get("RENDER_GIT_COMMIT", "")
        if commit:
            body["build"] = commit[:7]
        return body

    @app.get("/api/address")
    def address(request: Request) -> dict:
        """The address the limits count this visitor by. It lets a deploy be checked from outside:
        it must be the visitor's own address, whatever headers the visitor sends."""
        return {"address": client_ip(request)}

    app.include_router(routes_auth.router)
    app.include_router(routes_study.router)
    app.include_router(routes_tests.router)
    app.include_router(routes_billing.router)
    app.include_router(routes_admin.router)
    app.include_router(routes_admin.guarded)
    app.include_router(routes_institute.router)
    app.include_router(routes_institute.guarded)
    app.include_router(routes_referral.router)
    serve_site(app, static)  # last: it answers every address the API has not claimed
    return app
