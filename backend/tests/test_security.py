"""The guards against misuse: whose address the limits count, how much a request may send,
how many passwords are hashed at once, and the headers every answer carries."""

from __future__ import annotations

import json
import threading

import pytest
from fastapi.testclient import TestClient

from app import accounts
from app.accounts import network_address
from app.server import MAX_BODY, create_app

from .conftest import ADMIN_PASSWORD, as_guest, mcq


@pytest.fixture
def hosted(tmp_path, seed_dir):
    """The server as it runs on the host: the visitor's address comes in the host's own header."""
    app = create_app(
        database=f"sqlite:///{(tmp_path / 'hosted.db').as_posix()}",
        admin_password=ADMIN_PASSWORD,
        seed_dir=seed_dir,
        client_ip_header="CF-Connecting-IP",
    )
    with TestClient(app) as client:
        yield client


def test_addresses_are_counted_by_network():
    assert network_address("203.0.113.9") == "203.0.113.9"
    assert network_address(" 203.0.113.9 ") == "203.0.113.9"
    assert network_address("::ffff:203.0.113.9") == "203.0.113.9"
    assert network_address("2001:db8:1:2:aaaa:bbbb:cccc:dddd") == network_address("2001:db8:1:2::1") == "2001:db8:1:2::/64"
    assert network_address("2001:db8:1:3::1") != network_address("2001:db8:1:2::1")
    for junk in ("", "not an address", "203.0.113.9, 10.0.0.1", "1.2.3.4:80", None, 7):
        assert network_address(junk) == ""


def test_the_visitor_address_is_the_hosts_header_and_nothing_else(hosted):
    seen = lambda headers: hosted.get("/api/address", headers=headers).json()["address"]  # noqa: E731
    assert seen({"CF-Connecting-IP": "203.0.113.9"}) == "203.0.113.9"
    # what the visitor writes in X-Forwarded-For is ignored, with or without the host's header
    assert seen({"CF-Connecting-IP": "203.0.113.9", "X-Forwarded-For": "1.1.1.1"}) == "203.0.113.9"
    assert seen({"X-Forwarded-For": "1.1.1.1"}) == "testclient"
    assert seen({"CF-Connecting-IP": "rubbish", "X-Forwarded-For": "1.1.1.1"}) == "testclient"


def test_without_a_host_header_configured_no_header_is_believed(client):
    seen = client.get("/api/address", headers={"CF-Connecting-IP": "203.0.113.9", "X-Forwarded-For": "1.1.1.1"})
    assert seen.json()["address"] == "testclient"


def test_a_made_up_forwarded_address_does_not_reset_the_admin_guess_limit(hosted):
    codes = [
        hosted.post(
            "/api/admin/login",
            json={"password": f"guess number {n}"},
            headers={"CF-Connecting-IP": "203.0.113.9", "X-Forwarded-For": f"10.0.0.{n}"},
        ).status_code
        for n in range(1, 9)
    ]
    assert codes == [401] * 5 + [429] * 3
    # someone at another address is not locked out with them
    other = hosted.post("/api/admin/login", json={"password": ADMIN_PASSWORD}, headers={"CF-Connecting-IP": "198.51.100.4"})
    assert other.status_code == 200


def test_one_password_cannot_be_tried_on_many_emails(client, monkeypatch):
    client.app.state.login_throttle.limit = 6
    codes = [
        client.post("/api/auth/login", json={"email": f"person{n}@example.com", "password": "Password123"}).status_code
        for n in range(9)
    ]
    assert codes == [401] * 6 + [429] * 3


def test_an_over_long_password_is_refused_without_being_hashed(client, monkeypatch):
    client.post("/api/auth/signup", json={"name": "Asha", "email": "asha@example.com", "password": "a good password"})
    hashed = []
    real = accounts._scrypt
    monkeypatch.setattr(accounts, "_scrypt", lambda *args: hashed.append(1) or real(*args))
    wrong = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "x" * 5000})
    assert wrong.status_code == 401 and hashed == []
    assert client.post("/api/auth/login", json={"email": "asha@example.com", "password": "a good password"}).status_code == 200
    assert hashed == [1]


def test_a_crowd_of_logins_is_told_to_wait_rather_than_using_up_the_memory(client, monkeypatch):
    monkeypatch.setattr(accounts, "_hashing", threading.BoundedSemaphore(1))
    monkeypatch.setattr(accounts, "HASH_WAIT_SECONDS", 0.05)
    accounts._hashing.acquire()  # every slot is taken
    try:
        busy = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "a good password"})
        assert busy.status_code == 503 and busy.headers["retry-after"] == "5"
        assert client.post(
            "/api/auth/signup", json={"name": "Asha", "email": "asha@example.com", "password": "a good password"}
        ).status_code == 503
    finally:
        accounts._hashing.release()
    made = client.post("/api/auth/signup", json={"name": "Asha", "email": "asha@example.com", "password": "a good password"})
    assert made.status_code == 200


def test_requests_have_a_size_limit(client, guest):
    huge = json.dumps({"email": "a@example.com", "password": "A" * (MAX_BODY + 10)})
    refused = client.post("/api/auth/login", content=huge, headers={"Content-Type": "application/json"})
    assert refused.status_code == 413 and "too large" in refused.json()["detail"]

    def pieces():  # sent in pieces, with no size announced up front
        yield b'{"email": "a@example.com", "password": "'
        for _ in range(40):
            yield b"A" * 10_000
        yield b'"}'

    trickled = client.post("/api/auth/login", content=pieces(), headers={"Content-Type": "application/json"})
    assert trickled.status_code == 413

    attempt = client.post("/api/tests/demo-test/start", headers=guest).json()
    sheet = {"answers": {str(q["id"]): 1 for q in attempt["questions"]}}
    assert client.put(f"/api/attempts/{attempt['id']}/answers", json=sheet, headers=guest).status_code == 200
    flood = {"answers": {str(n): 1 for n in range(200_000)}}
    assert client.put(f"/api/attempts/{attempt['id']}/answers", json=flood, headers=guest).status_code == 413


def test_only_the_signed_in_admin_may_send_a_large_import(client, admin):
    questions = [{**mcq("alpha", 1000 + n), "explanation": "x" * 600} for n in range(500)]
    body = {"track": "demo", "questions": questions}
    assert len(json.dumps(body)) > MAX_BODY
    assert client.post("/api/admin/import", json=body).status_code == 413
    assert client.post("/api/admin/import", json=body, headers={"X-Admin-Token": "1.forged"}).status_code == 413
    done = client.post("/api/admin/import", json=body, headers=admin)
    assert done.status_code == 200 and done.json()["added"] == 500


def test_every_answer_carries_the_security_headers(client, tmp_path, seed_dir):
    for response in (client.get("/api/health"), client.get("/api/me"), client.post("/api/auth/login", content="x" * (MAX_BODY + 1))):
        headers = response.headers
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
        assert headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert "max-age=31536000" in headers["strict-transport-security"]
        assert "frame-ancestors 'none'" in headers["content-security-policy"]
        assert "script-src 'self'" in headers["content-security-policy"]
    assert client.get("/api/health").headers["cache-control"] == "no-store"

    site = tmp_path / "site"
    (site / "assets").mkdir(parents=True)
    (site / "index.html").write_text("<!doctype html><title>Exam</title>", encoding="utf-8")
    (site / "assets" / "app.js").write_text("1", encoding="utf-8")
    app = create_app(database=f"sqlite:///{(tmp_path / 'site.db').as_posix()}", seed_dir=seed_dir, static=site)
    with TestClient(app) as pages:
        page = pages.get("/practice")
        assert page.headers["cache-control"] == "no-cache"  # the page's own caching rule is kept
        assert "default-src 'self'" in page.headers["content-security-policy"]
        assert pages.get("/assets/app.js").headers["cache-control"].startswith("public")
        assert pages.get("/assets/app.js").headers["x-content-type-options"] == "nosniff"


def test_guests_from_one_address_are_limited_whatever_they_claim(hosted):
    hosted.app.state.guest_throttle.limit = 4
    codes = [
        hosted.post("/api/auth/guest", headers={"CF-Connecting-IP": "203.0.113.9", "X-Forwarded-For": f"10.1.1.{n}"}).status_code
        for n in range(1, 7)
    ]
    assert codes == [200] * 4 + [429] * 2
    assert as_guest(hosted)  # the test client's own address still has room
