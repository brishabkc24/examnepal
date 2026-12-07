"""New accounts wait for the admin: signing up files a request, the admin approves or turns
it down, and only an approved request becomes an account. Also the admin's username."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server import create_app

from .conftest import ADMIN_PASSWORD, as_guest

ASHA = {"name": "Asha", "email": "asha@example.com", "password": "a good password"}


def gated_app(tmp_path, seed_dir, **settings):
    return create_app(
        database=f"sqlite:///{(tmp_path / 'gated.db').as_posix()}",
        admin_password=ADMIN_PASSWORD,
        seed_dir=seed_dir,
        approve_accounts=True,
        **settings,
    )


@pytest.fixture
def gated(tmp_path, seed_dir):
    """The server as it runs for real: every new account waits for the admin."""
    with TestClient(gated_app(tmp_path, seed_dir)) as client:
        yield client


@pytest.fixture
def boss(gated) -> dict:
    return {"X-Admin-Token": gated.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()["token"]}


def ask(client: TestClient, who: dict | None = None, **changes):
    return client.post("/api/auth/signup", json={**ASHA, **changes}, headers=who or {})


def log_in(client: TestClient, **changes):
    return client.post("/api/auth/login", json={"email": ASHA["email"], "password": ASHA["password"], **changes})


def waiting(client: TestClient, boss: dict) -> list[dict]:
    return client.get("/api/admin/requests", headers=boss).json()["waiting"]


def test_signing_up_asks_for_an_account_and_makes_none(gated, boss):
    guest = as_guest(gated)
    asked = ask(gated, guest)
    assert asked.status_code == 202
    body = asked.json()
    assert body["pending"] is True and "token" not in body and body["request"]["status"] == "pending"
    # still a guest, and told so
    assert gated.get("/api/me", headers=guest).json()["user"]["guest"] is True
    assert gated.get("/api/billing", headers=guest).json()["waiting"] is True
    mine = gated.get("/api/me/request", headers=guest).json()
    assert mine["approval"] is True and mine["request"]["email"] == "asha@example.com"
    # cannot log in yet: the right password is told why, a wrong one learns nothing
    assert log_in(gated).status_code == 403 and "approval" in log_in(gated).json()["detail"]
    assert log_in(gated, password="a wrong password").status_code == 401
    # and the admin sees it
    listed = waiting(gated, boss)
    assert [(row["name"], row["email"]) for row in listed] == [("Asha", "asha@example.com")]
    overview = gated.get("/api/admin/overview", headers=boss).json()
    assert overview["approval"] == {"on": True, "waiting": 1} and overview["people"]["accounts"] == 0


def test_approving_makes_the_account_and_keeps_the_guests_progress(gated, boss):
    guest = as_guest(gated)
    question = gated.get("/api/practice", params={"track": "demo"}, headers=guest).json()["questions"][0]
    gated.post("/api/practice/answers", json={"answers": [{"question_id": question["id"], "chosen": 0}]}, headers=guest)
    request_id = ask(gated, guest).json()["request"]["id"]

    done = gated.post(f"/api/admin/requests/{request_id}/approve", headers=boss)
    assert done.status_code == 200 and done.json() == {"approved": True, "name": "Asha", "email": "asha@example.com"}
    assert waiting(gated, boss) == []

    # the device that asked is signed in without doing anything, with what it did as a guest
    me = gated.get("/api/me", headers=guest).json()["user"]
    assert (me["guest"], me["email"], me["name"]) == (False, "asha@example.com", "Asha")
    assert gated.get("/api/stats", headers=guest).json()["answered"] == 1
    assert gated.get("/api/me/request", headers=guest).json()["request"] is None
    # any other device logs in with the password chosen at sign-up
    signed = log_in(gated)
    assert signed.status_code == 200 and signed.json()["user"]["email"] == "asha@example.com"
    # approving twice changes nothing
    assert gated.post(f"/api/admin/requests/{request_id}/approve", headers=boss).status_code == 409
    assert gated.get("/api/admin/overview", headers=boss).json()["people"]["accounts"] == 1


def test_a_request_made_without_a_guest_becomes_a_new_person(gated, boss):
    request_id = ask(gated).json()["request"]["id"]
    assert gated.post(f"/api/admin/requests/{request_id}/approve", headers=boss).status_code == 200
    assert log_in(gated).status_code == 200


def test_turning_a_request_down(gated, boss):
    guest = as_guest(gated)
    request_id = ask(gated, guest).json()["request"]["id"]
    assert gated.post(f"/api/admin/requests/{request_id}/reject", headers=boss).status_code == 200
    listing = gated.get("/api/admin/requests", headers=boss).json()
    assert listing["waiting"] == [] and [row["email"] for row in listing["turned_down"]] == ["asha@example.com"]
    refused = log_in(gated)
    assert refused.status_code == 403 and "not approved" in refused.json()["detail"]
    assert gated.get("/api/me/request", headers=guest).json()["request"]["status"] == "rejected"

    # they may ask again, and the admin may change their mind
    again = ask(gated, guest, password="another password")
    assert again.status_code == 202 and again.json()["request"]["id"] == request_id
    gated.post(f"/api/admin/requests/{request_id}/reject", headers=boss)
    assert gated.post(f"/api/admin/requests/{request_id}/approve", headers=boss).status_code == 200
    assert log_in(gated).status_code == 401  # the password of the request that was approved is the one that counts
    assert log_in(gated, password="another password").status_code == 200


def test_one_request_an_email_and_one_a_device(gated, boss):
    guest = as_guest(gated)
    assert ask(gated, guest).status_code == 202
    twice = ask(gated)
    assert twice.status_code == 409 and "already waiting" in twice.json()["detail"]
    # the same device asking with another email (a typing mistake put right) replaces its request
    assert ask(gated, guest, email="asha.rai@example.com").status_code == 202
    assert [row["email"] for row in waiting(gated, boss)] == ["asha.rai@example.com"]
    # once the account exists the email is taken
    request_id = waiting(gated, boss)[0]["id"]
    gated.post(f"/api/admin/requests/{request_id}/approve", headers=boss)
    taken = ask(gated, email="asha.rai@example.com")
    assert taken.status_code == 409 and "Log in" in taken.json()["detail"]


def test_a_request_is_checked_like_a_sign_up(gated):
    assert ask(gated, password="short").status_code == 400
    assert ask(gated, email="not-an-email").status_code == 400
    assert ask(gated, name="  ").status_code == 400


def test_only_the_admin_sees_and_decides_requests(gated, boss):
    guest = as_guest(gated)
    request_id = ask(gated, guest).json()["request"]["id"]
    for who in ({}, guest, {"X-Admin-Token": "1.forged"}):
        assert gated.get("/api/admin/requests", headers=who).status_code == 401
        assert gated.post(f"/api/admin/requests/{request_id}/approve", headers=who).status_code == 401
        assert gated.post(f"/api/admin/requests/{request_id}/reject", headers=who).status_code == 401
    assert gated.post("/api/admin/requests/999/approve", headers=boss).status_code == 404
    assert gated.post(f"/api/admin/requests/{10**30}/approve", headers=boss).status_code == 400
    assert len(waiting(gated, boss)) == 1


def test_a_guest_who_asked_and_then_logs_in_elsewhere_does_not_hand_the_request_on(gated, boss):
    """The guest who asked is merged into another account and goes; the request must not
    then turn some later visitor into the account."""
    first = ask(gated).json()["request"]["id"]
    gated.post(f"/api/admin/requests/{first}/approve", headers=boss)  # asha now has an account

    phone = as_guest(gated)
    second = ask(gated, phone, email="bina@example.com", name="Bina").json()["request"]["id"]
    gated.post("/api/auth/login", json={"email": ASHA["email"], "password": ASHA["password"]}, headers=phone)
    stranger = as_guest(gated)  # may be given the number the guest had

    assert gated.post(f"/api/admin/requests/{second}/approve", headers=boss).status_code == 200
    assert gated.get("/api/me", headers=stranger).json()["user"]["guest"] is True
    bina = gated.post("/api/auth/login", json={"email": "bina@example.com", "password": ASHA["password"]})
    assert bina.status_code == 200 and bina.json()["user"]["name"] == "Bina"


def test_accounts_from_before_approval_are_not_touched(tmp_path, seed_dir):
    database = f"sqlite:///{(tmp_path / 'before.db').as_posix()}"
    with TestClient(create_app(database=database, admin_password=ADMIN_PASSWORD, seed_dir=seed_dir, approve_accounts=False)) as before:
        assert ask(before).status_code == 200
    with TestClient(create_app(database=database, admin_password=ADMIN_PASSWORD, seed_dir=seed_dir, approve_accounts=True)) as after:
        assert log_in(after).status_code == 200
        assert ask(after, email="bina@example.com").status_code == 202


def test_approval_is_a_setting_and_needs_an_admin_page(tmp_path, seed_dir, monkeypatch):
    def approval(name: str, **settings) -> bool:
        return create_app(database=f"sqlite:///{(tmp_path / name).as_posix()}", seed_dir=seed_dir, **settings).state.approval

    monkeypatch.delenv("EXAMAPP_APPROVE_ACCOUNTS")
    assert approval("a.db", admin_password=ADMIN_PASSWORD) is True  # on unless switched off
    assert approval("b.db", admin_password="") is False  # nobody could approve
    monkeypatch.setenv("EXAMAPP_APPROVE_ACCOUNTS", "Off")
    assert approval("c.db", admin_password=ADMIN_PASSWORD) is False


def test_sign_up_without_approval_clears_a_request_left_waiting(tmp_path, seed_dir):
    database = f"sqlite:///{(tmp_path / 'switch.db').as_posix()}"
    with TestClient(create_app(database=database, admin_password=ADMIN_PASSWORD, seed_dir=seed_dir, approve_accounts=True)) as on:
        assert ask(on).status_code == 202
    with TestClient(create_app(database=database, admin_password=ADMIN_PASSWORD, seed_dir=seed_dir, approve_accounts=False)) as off:
        assert ask(off).status_code == 200
        boss = {"X-Admin-Token": off.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()["token"]}
        assert off.get("/api/admin/requests", headers=boss).json()["waiting"] == []


def test_the_admin_signs_in_with_a_username_and_a_password(tmp_path, seed_dir):
    with TestClient(gated_app(tmp_path, seed_dir, admin_user=" Brishab ")) as client:
        assert client.get("/api/admin/status").json() == {"enabled": True, "username": True}

        def sign_in(**body):
            return client.post("/api/admin/login", json=body)

        assert sign_in(password=ADMIN_PASSWORD).status_code == 401  # the password alone is not enough
        assert sign_in(username="someone", password=ADMIN_PASSWORD).status_code == 401
        wrong = sign_in(username="brishab", password="not-the-password")
        assert wrong.status_code == 401 and wrong.json()["detail"] == "Wrong admin username or password."
        good = sign_in(username="Brishab", password=ADMIN_PASSWORD)
        assert good.status_code == 200
        assert client.get("/api/admin/overview", headers={"X-Admin-Token": good.json()["token"]}).status_code == 200


def test_the_admin_username_comes_from_the_environment(tmp_path, seed_dir, monkeypatch):
    monkeypatch.setenv("EXAMAPP_ADMIN_USER", "boss")
    app = create_app(database=f"sqlite:///{(tmp_path / 'env.db').as_posix()}", admin_password=ADMIN_PASSWORD, seed_dir=seed_dir)
    assert app.state.admin_user == "boss"
