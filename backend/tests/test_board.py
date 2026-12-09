"""The top scorers of an exam, the free pass the week's best scorer wins, and the admin's
switch between approving new accounts and accepting them automatically."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import board as board_rules
from app.billing import Pricing
from app.board import DAY, PRIZE_DAYS, WEEK, week_start
from app.models import Attempt, FreePass, User
from app.server import create_app

from .conftest import ADMIN_PASSWORD, as_guest
from .test_api import answer_key


@pytest.fixture(autouse=True)
def short_full_mock(monkeypatch):
    """The made-up exam's one paper has seven questions: here that is a full mock test."""
    monkeypatch.setattr(board_rules, "FULL_MOCK_QUESTIONS", 7)


@pytest.fixture
def paid(tmp_path, seed_dir):
    """Mock tests as they run for real: one free test an account, then Rs 10 each."""
    app = create_app(
        database=f"sqlite:///{(tmp_path / 'board.db').as_posix()}",
        admin_password=ADMIN_PASSWORD,
        seed_dir=seed_dir,
        pricing=Pricing(free_tests=1, price=10),
        approve_accounts=False,
    )
    with TestClient(app) as client:
        yield client


@pytest.fixture
def boss(paid) -> dict:
    return {"X-Admin-Token": paid.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()["token"]}


def join(client: TestClient, name: str) -> dict:
    signed = client.post(
        "/api/auth/signup", json={"name": name, "email": f"{name.lower()}@example.com", "password": "a good password"}
    )
    assert signed.status_code == 200
    return {"Authorization": f"Bearer {signed.json()['token']}"}


def sit(client: TestClient, who: dict, key: dict[int, int], right: int) -> float:
    paper = client.post("/api/tests/demo-test/start", headers=who)
    assert paper.status_code == 200, paper.json()
    sheet = {str(q["id"]): key[q["id"]] for q in paper.json()["questions"][:right]}
    return client.post(f"/api/attempts/{paper.json()['id']}/submit", json={"answers": sheet}, headers=who).json()["score"]


def move_back(client: TestClient, email: str, seconds: float) -> None:
    """Makes this person's sittings so far happen `seconds` earlier."""
    with client.app.state.sessions() as db:
        person = db.scalar(select(User.id).where(User.email == email))
        db.execute(
            update(Attempt).where(Attempt.user_id == person).values(submitted_at=Attempt.submitted_at - seconds)
        )
        db.commit()


def names(rows: list[dict]) -> list[str]:
    return [row["name"] for row in rows]


def test_a_week_starts_on_sunday_in_nepal():
    # Monday 7 December 2026, 10:00 in Nepal, is 04:15 UTC; that week began Sunday 6 December, 00:00 in Nepal.
    monday = 1796616900.0
    sunday = week_start(monday)
    assert time.gmtime(sunday)[:5] == (2026, 12, 5, 18, 15)
    assert week_start(sunday) == sunday and week_start(sunday - 1) == sunday - WEEK
    assert week_start(sunday + WEEK - 1) == sunday


def test_the_board_lists_the_best_of_all_time_and_of_this_week(paid, boss):
    key = answer_key(paid, boss)
    asha, bina = join(paid, "Asha"), join(paid, "Bina")
    best = sit(paid, asha, key, 7)
    move_back(paid, "asha@example.com", 3 * WEEK)  # her full marks are weeks old
    second = sit(paid, bina, key, 4)
    paid.post("/api/admin/grant", json={"email": "asha@example.com", "tests": 1}, headers=boss)
    third = sit(paid, asha, key, 2)
    assert best > second > third > 0

    board = paid.get("/api/tracks/demo/board", headers=bina).json()
    assert [(row["rank"], row["name"], row["score"], row["max"], row["you"]) for row in board["all_time"]] == [
        (1, "Asha", best, 9, False),
        (2, "Bina", second, 9, True),
    ]
    assert [(row["name"], row["score"]) for row in board["this_week"]] == [("Bina", second), ("Asha", third)]
    assert board["all_time"][0]["test"] == "Demo Test" and "email" not in board["all_time"][0]
    assert board["last_week"] is None and board["prize_days"] == PRIZE_DAYS and board["tests"] == ["Demo Test", "Too Big"]
    assert board["week_ends_at"] - board["week_started_at"] == WEEK
    assert paid.get("/api/tracks/nothing/board", headers=bina).status_code == 404


def test_only_full_mock_tests_count(paid, boss, monkeypatch):
    key = answer_key(paid, boss)
    asha = join(paid, "Asha")
    sit(paid, asha, key, 7)
    move_back(paid, "asha@example.com", WEEK)
    monkeypatch.setattr(board_rules, "FULL_MOCK_QUESTIONS", 8)  # the seven-question paper is now a mini mock

    board = paid.get("/api/tracks/demo/board", headers=asha).json()
    assert board["tests"] == ["Too Big"] and board["all_time"] == [] and board["last_week"] is None
    assert paid.get("/api/billing", headers=asha).json()["pass_until"] is None  # and it wins no prize
    scorers = paid.get("/api/admin/overview", headers=boss).json()["tracks"][0]["scorers"]
    assert scorers["tests"] == ["Too Big"] and scorers["last_week"] is None

    monkeypatch.setattr(board_rules, "FULL_MOCK_QUESTIONS", 51)  # no full mock at all: no board
    assert paid.get("/api/tracks/demo/board", headers=asha).json()["tests"] == []


def test_guests_and_empty_papers_are_not_on_the_board(tmp_path, seed_dir, client, admin):
    # here mock tests are open to guests (price 0)
    key = answer_key(client, admin)
    guest = as_guest(client)
    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    sheet = {str(q["id"]): key[q["id"]] for q in paper["questions"]}
    client.post(f"/api/attempts/{paper['id']}/submit", json={"answers": sheet}, headers=guest)
    signed = client.post("/api/auth/signup", json={"name": "Chandra", "email": "c@example.com", "password": "a good password"})
    chandra = {"Authorization": f"Bearer {signed.json()['token']}"}
    blank = client.post("/api/tests/demo-test/start", headers=chandra).json()
    client.post(f"/api/attempts/{blank['id']}/submit", json={"answers": {}}, headers=chandra)

    board = client.get("/api/tracks/demo/board", headers=guest).json()
    assert board["all_time"] == [] and board["this_week"] == []


def test_last_weeks_best_scorer_sits_tests_free_for_two_weeks(paid, boss):
    key = answer_key(paid, boss)
    asha, bina = join(paid, "Asha"), join(paid, "Bina")
    sit(paid, asha, key, 6)
    sit(paid, bina, key, 3)
    for email in ("asha@example.com", "bina@example.com"):
        move_back(paid, email, WEEK)  # that was last week

    # both have used their one free test, and nobody has opened the board since the week ended
    assert paid.get("/api/billing", headers=asha).json()["can_start"] is False
    board = paid.get("/api/tracks/demo/board", headers=asha).json()
    assert board["last_week"]["name"] == "Asha" and board["last_week"]["you"] is True
    assert board["last_week"]["prize"] is True
    assert board["this_week"] == [] and names(board["all_time"]) == ["Asha", "Bina"]

    terms = paid.get("/api/billing", headers=asha).json()
    until = week_start(time.time()) + PRIZE_DAYS * DAY
    assert terms["pass_until"] == until and terms["can_start"] is True and terms["credits"] == 0
    assert sit(paid, asha, key, 1) > 0 and sit(paid, asha, key, 1) > 0  # as many as she likes
    assert paid.get("/api/billing", headers=asha).json()["credits"] == 0

    # the runner-up has no pass, and opening the board again gives nothing twice
    paid.get("/api/tracks/demo/board", headers=bina)
    assert paid.get("/api/billing", headers=bina).json()["pass_until"] is None
    assert paid.post("/api/tests/demo-test/start", headers=bina).status_code == 402
    with paid.app.state.sessions() as db:
        assert len(db.scalars(select(FreePass)).all()) == 1

    # the admin sees who leads and who won, with the email to reach them
    scorers = paid.get("/api/admin/overview", headers=boss).json()["tracks"][0]["scorers"]
    assert scorers["last_week"]["email"] == "asha@example.com" and scorers["pass_until"] == until
    assert scorers["this_week"]["name"] == "Asha"


def test_a_weak_best_paper_wins_no_prize(paid, boss):
    key = answer_key(paid, boss)
    asha = join(paid, "Asha")
    assert sit(paid, asha, key, 1) < 0.4 * 9  # one right answer: the best of the week, but under 40%
    move_back(paid, "asha@example.com", WEEK)

    board = paid.get("/api/tracks/demo/board", headers=asha).json()
    assert board["prize_min_percent"] == 40
    assert board["last_week"]["name"] == "Asha" and board["last_week"]["prize"] is False
    assert paid.get("/api/billing", headers=asha).json()["pass_until"] is None
    assert paid.post("/api/tests/demo-test/start", headers=asha).status_code == 402
    scorers = paid.get("/api/admin/overview", headers=boss).json()["tracks"][0]["scorers"]
    assert scorers["last_week"]["prize"] is False and scorers["prize_min_percent"] == 40


def test_a_pass_runs_out(paid, boss):
    key = answer_key(paid, boss)
    asha = join(paid, "Asha")
    sit(paid, asha, key, 5)
    move_back(paid, "asha@example.com", WEEK)
    paid.get("/api/tracks/demo/board", headers=asha)
    with paid.app.state.sessions() as db:
        db.execute(update(FreePass).values(until=time.time() - 1))
        db.commit()
    assert paid.get("/api/billing", headers=asha).json()["pass_until"] is None
    assert paid.post("/api/tests/demo-test/start", headers=asha).status_code == 402


def test_the_admin_switches_between_approving_and_accepting(tmp_path, seed_dir):
    app = create_app(
        database=f"sqlite:///{(tmp_path / 'switch.db').as_posix()}",
        admin_password=ADMIN_PASSWORD,
        seed_dir=seed_dir,
        approve_accounts=True,
    )
    person = {"name": "Asha", "email": "asha@example.com", "password": "a good password"}
    with TestClient(app) as client:
        boss = {"X-Admin-Token": client.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()["token"]}
        guest = as_guest(client)
        assert client.post("/api/admin/approval", json={"on": False}).status_code == 401
        assert client.get("/api/me/request", headers=guest).json()["approval"] is True
        assert client.post("/api/auth/signup", json=person, headers=guest).status_code == 202

        # accept automatically: the next sign-up is an account at once
        assert client.post("/api/admin/approval", json={"on": False}, headers=boss).json() == {"on": False, "waiting": 1}
        assert client.get("/api/admin/overview", headers=boss).json()["approval"] == {"on": False, "waiting": 1}
        assert client.get("/api/me/request", headers=as_guest(client)).json()["approval"] is False
        bina = client.post("/api/auth/signup", json={**person, "name": "Bina", "email": "bina@example.com"})
        assert bina.status_code == 200 and bina.json()["user"]["email"] == "bina@example.com"
        # the request from before is still the admin's to decide
        waiting = client.get("/api/admin/requests", headers=boss).json()["waiting"]
        assert [row["email"] for row in waiting] == ["asha@example.com"]
        assert client.post(f"/api/admin/requests/{waiting[0]['id']}/approve", headers=boss).status_code == 200

        # and back again
        assert client.post("/api/admin/approval", json={"on": True}, headers=boss).json() == {"on": True, "waiting": 0}
        assert client.post("/api/auth/signup", json={**person, "email": "chandra@example.com"}).status_code == 202

    # the admin's choice outlives a restart, whatever the setting says
    again = create_app(
        database=f"sqlite:///{(tmp_path / 'switch.db').as_posix()}",
        admin_password=ADMIN_PASSWORD,
        seed_dir=seed_dir,
        approve_accounts=False,
    )
    with TestClient(again) as client:
        assert client.get("/api/me/request", headers=as_guest(client)).json()["approval"] is True
