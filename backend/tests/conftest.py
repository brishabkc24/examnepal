"""A small made-up exam, so the tests do not depend on the questions that ship with the app."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import accounts  # noqa: E402
from app.billing import Pricing  # noqa: E402
from app.server import create_app  # noqa: E402

ADMIN_PASSWORD = "a-long-admin-password"

CATALOG = {
    "tracks": [
        {
            "slug": "demo",
            "name": "Demo Exam",
            "tagline": "For the tests",
            "subjects": [
                {"slug": "alpha", "name": "Alpha"},
                {"slug": "beta", "name": "Beta"},
                {"slug": "talk", "name": "Talk"},
            ],
            "tests": [
                {
                    "slug": "demo-test",
                    "name": "Demo Test",
                    "minutes": 10,
                    "negative": 0.25,
                    "sections": [
                        {"subject": "alpha", "label": "Alpha", "count": 3, "marks": 1},
                        {"subject": "alpha", "label": "Alpha", "count": 2, "marks": 2, "hard": True},
                        {"subject": "beta", "label": "Beta", "count": 2, "marks": 1},
                    ],
                },
                {
                    "slug": "too-big",
                    "name": "Too Big",
                    "minutes": 10,
                    "negative": 0,
                    "sections": [{"subject": "beta", "label": "Beta", "count": 50, "marks": 1}],
                },
            ],
        }
    ]
}


def mcq(subject: str, number: int) -> dict:
    return {
        "subject": subject,
        "topic": "Even" if number % 2 == 0 else "Odd",
        "kind": "mcq",
        "lang": "en",
        "difficulty": 1 + number % 3,
        "text": f"{subject} question {number}?",
        "options": [f"{subject} {number} option {letter}" for letter in "abcd"],
        "answer": number % 4,
        "explanation": f"Because {number}.",
    }


def card(number: int) -> dict:
    return {
        "subject": "talk",
        "topic": "Talking",
        "kind": "qa",
        "lang": "en",
        "difficulty": 1,
        "text": f"Talk question {number}?",
        "options": [],
        "answer": None,
        "explanation": f"A model answer for card {number}.",
    }


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch):
    monkeypatch.setattr(accounts, "SCRYPT_N", 2**4)


@pytest.fixture(autouse=True)
def open_sign_up(monkeypatch):
    """Sign-up makes an account at once here, as the older tests expect. The tests of
    approval (test_approval.py) switch it on for themselves."""
    monkeypatch.setenv("EXAMAPP_APPROVE_ACCOUNTS", "off")
    monkeypatch.delenv("EXAMAPP_ADMIN_USER", raising=False)
    monkeypatch.delenv("EXAMAPP_FREE_FOR_ALL", raising=False)
    monkeypatch.delenv("EXAMAPP_MAIL", raising=False)  # email is off unless a test passes a mailer (test_mail.py)


@pytest.fixture
def seed_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "seed"
    (folder / "questions").mkdir(parents=True)
    (folder / "catalog.json").write_text(json.dumps(CATALOG), encoding="utf-8")
    questions = [mcq("alpha", n) for n in range(10)] + [mcq("beta", n) for n in range(6)] + [card(n) for n in range(3)]
    (folder / "questions" / "demo.json").write_text(json.dumps(questions), encoding="utf-8")
    return folder


@pytest.fixture
def app(tmp_path: Path, seed_dir: Path):
    # Mock tests are open here (price 0), so the tests of the tests themselves need no accounts.
    return create_app(
        database=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        admin_password=ADMIN_PASSWORD,
        seed_dir=seed_dir,
        pricing=Pricing(price=0),
    )


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def as_guest(client: TestClient) -> dict:
    """A new guest, as the headers that sign their requests."""
    token = client.post("/api/auth/guest").json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def guest(client) -> dict:
    return as_guest(client)


@pytest.fixture
def admin(client) -> dict:
    token = client.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()["token"]
    return {"X-Admin-Token": token}
