"""Who may start a mock test and what it costs: an account, two free tests, then a price,
with the payment gateway as a part that plugs in."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.billing import DemoProvider, Pricing
from app.models import Payment
from app.server import create_app

from .conftest import ADMIN_PASSWORD, as_guest

HOME = {"Origin": "http://testserver"}


class FakeGateway:
    """A gateway under the test's control: it has been paid for the references in `paid`."""

    name = "fake"
    label = "Fake Pay"

    def __init__(self) -> None:
        self.paid: set[str] = set()
        self.started: list[tuple[str, int, str]] = []

    def start(self, payment: Payment, return_url: str) -> dict:
        self.started.append((payment.reference, payment.amount, return_url))
        return {"url": f"https://gateway.example/pay?order={payment.reference}&amount={payment.amount}"}

    def verify(self, payment: Payment, data: dict[str, str]) -> str | None:
        return f"txn-{payment.reference}" if payment.reference in self.paid else None


def shop_app(tmp_path, seed_dir, **pricing):
    return create_app(
        database=f"sqlite:///{(tmp_path / 'shop.db').as_posix()}",
        admin_password=ADMIN_PASSWORD,
        seed_dir=seed_dir,
        pricing=Pricing(**pricing),
    )


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def shop(tmp_path, seed_dir, gateway):
    """The server as it runs for real: an account, two free tests, then Rs 10 a test."""
    with TestClient(shop_app(tmp_path, seed_dir, providers={"fake": gateway})) as client:
        yield client


def member(client: TestClient, email: str = "asha@example.com") -> dict:
    made = client.post("/api/auth/signup", json={"name": "Asha", "email": email, "password": "a good password"})
    return {"Authorization": f"Bearer {made.json()['token']}"}


def sit(client: TestClient, who: dict) -> int:
    """Starts a test and hands it in. Returns the status of the start."""
    started = client.post("/api/tests/demo-test/start", headers=who)
    if started.status_code == 200:
        client.post(f"/api/attempts/{started.json()['id']}/submit", headers=who)
    return started.status_code


def test_a_guest_may_look_and_practise_but_needs_an_account_to_start_a_test(shop):
    guest = as_guest(shop)
    assert shop.get("/api/tracks").status_code == 200
    assert shop.get("/api/practice", params={"track": "demo"}, headers=guest).status_code == 200
    assert shop.get("/api/tests/demo-test/leaderboard", headers=guest).status_code == 200
    terms = shop.get("/api/billing", headers=guest).json()
    assert terms["account"] is False and terms["can_start"] is False and terms["free_tests"] == 2 and terms["price"] == 10

    refused = shop.post("/api/tests/demo-test/start", headers=guest)
    assert refused.status_code == 403 and "account" in refused.json()["detail"]

    # signing up on the same device turns the guest into an account with two free tests
    shop.post("/api/auth/signup", json={"name": "Asha", "email": "asha@example.com", "password": "a good password"}, headers=guest)
    terms = shop.get("/api/billing", headers=guest).json()
    assert terms == {**terms, "account": True, "free_left": 2, "credits": 0, "can_start": True}
    assert shop.post("/api/tests/demo-test/start", headers=guest).status_code == 200


def test_two_free_tests_then_each_one_must_be_paid_for(shop):
    asha = member(shop)
    assert sit(shop, asha) == 200
    assert shop.get("/api/billing", headers=asha).json()["free_left"] == 1
    assert sit(shop, asha) == 200
    terms = shop.get("/api/billing", headers=asha).json()
    assert terms["free_left"] == 0 and terms["can_start"] is False

    refused = shop.post("/api/tests/demo-test/start", headers=asha)
    assert refused.status_code == 402 and "Rs 10" in refused.json()["detail"]
    # practice, results and the leaderboard stay free
    assert shop.get("/api/practice", params={"track": "demo"}, headers=asha).status_code == 200
    assert len(shop.get("/api/attempts", headers=asha).json()["attempts"]) == 2
    # another account still has its own two
    assert sit(shop, member(shop, "bina@example.com")) == 200


def test_carrying_on_with_an_open_test_costs_nothing(shop):
    asha = member(shop)
    first = shop.post("/api/tests/demo-test/start", headers=asha).json()
    again = shop.post("/api/tests/demo-test/start", headers=asha).json()
    assert again["id"] == first["id"]
    assert shop.get("/api/billing", headers=asha).json()["free_left"] == 1


def test_a_test_that_cannot_be_drawn_costs_nothing(shop):
    asha = member(shop)
    assert shop.post("/api/tests/too-big/start", headers=asha).status_code == 409
    assert shop.get("/api/billing", headers=asha).json()["free_left"] == 2


def test_buying_tests_through_a_gateway(shop, gateway):
    asha = member(shop)
    sit(shop, asha), sit(shop, asha)

    started = shop.post("/api/billing/checkout", json={"tests": 3}, headers={**asha, **HOME})
    assert started.status_code == 200
    order = started.json()
    assert order["amount"] == 30 and order["tests"] == 3 and order["provider"] == "fake"
    assert order["pay"]["url"].startswith("https://gateway.example/pay")
    assert gateway.started == [(order["reference"], 30, f"http://testserver/paid?reference={order['reference']}")]

    # coming back without having paid changes nothing, whatever the address claims
    unpaid = shop.post("/api/billing/confirm", json={"reference": order["reference"], "data": {"status": "success"}}, headers=asha)
    assert unpaid.status_code == 409
    assert shop.get("/api/billing", headers=asha).json()["credits"] == 0

    gateway.paid.add(order["reference"])
    done = shop.post("/api/billing/confirm", json={"reference": order["reference"]}, headers=asha).json()
    assert done["paid"] is True and done["allowance"]["credits"] == 3 and done["allowance"]["can_start"] is True
    # the same payment confirmed again (a reload of the return page) is not counted twice
    again = shop.post("/api/billing/confirm", json={"reference": order["reference"]}, headers=asha).json()
    assert again["allowance"]["credits"] == 3

    assert sit(shop, asha) == 200
    assert shop.get("/api/billing", headers=asha).json()["credits"] == 2


def test_a_payment_belongs_to_the_person_who_started_it(shop, gateway):
    asha, bina = member(shop), member(shop, "bina@example.com")
    order = shop.post("/api/billing/checkout", json={"tests": 5}, headers={**asha, **HOME}).json()
    gateway.paid.add(order["reference"])
    stolen = shop.post("/api/billing/confirm", json={"reference": order["reference"]}, headers=bina)
    assert stolen.status_code == 409
    assert shop.get("/api/billing", headers=bina).json()["credits"] == 0


def test_checkout_rules(shop):
    guest, asha = as_guest(shop), member(shop)
    assert shop.post("/api/billing/checkout", json={"tests": 1}, headers={**guest, **HOME}).status_code == 403
    assert shop.post("/api/billing/checkout", json={"tests": 0}, headers={**asha, **HOME}).status_code == 400
    assert shop.post("/api/billing/checkout", json={"tests": 51}, headers={**asha, **HOME}).status_code == 400
    assert shop.post("/api/billing/checkout", json={"tests": 1, "provider": "nope"}, headers={**asha, **HOME}).status_code == 409
    # the gateway may only send people back to this app
    assert shop.post("/api/billing/checkout", json={"tests": 1}, headers=asha).status_code == 400
    assert shop.post("/api/billing/checkout", json={"tests": 1}, headers={**asha, "Origin": "https://evil.example"}).status_code == 400
    assert shop.post("/api/billing/checkout", json={"tests": 1}, headers={**asha, "Origin": "capacitor://localhost"}).status_code == 200


def test_without_a_gateway_nobody_can_buy_and_the_admin_gives_tests_by_hand(tmp_path, seed_dir):
    with TestClient(shop_app(tmp_path, seed_dir)) as shop:
        asha = member(shop)
        sit(shop, asha), sit(shop, asha)
        terms = shop.get("/api/billing", headers=asha).json()
        assert terms["providers"] == [] and terms["can_start"] is False
        closed = shop.post("/api/billing/checkout", json={"tests": 1}, headers={**asha, **HOME})
        assert closed.status_code == 409 and "not open yet" in closed.json()["detail"]

        admin = {"X-Admin-Token": shop.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()["token"]}
        assert shop.post("/api/admin/grant", json={"email": "asha@example.com", "tests": 4}).status_code == 401
        assert shop.post("/api/admin/grant", json={"email": "nobody@example.com", "tests": 4}, headers=admin).status_code == 404
        given = shop.post("/api/admin/grant", json={"email": " Asha@Example.com ", "tests": 4, "note": "paid in cash"}, headers=admin)
        assert given.status_code == 200 and given.json()["allowance"]["credits"] == 4
        assert sit(shop, asha) == 200
        billing = shop.get("/api/admin/overview", headers=admin).json()["billing"]
        assert billing == {"free_used": 2, "paid_used": 1, "unused": 3, "granted": 4, "payments": 0, "rupees": 0, "free_access": 0}


def test_a_price_of_nothing_opens_tests_to_everyone(tmp_path, seed_dir):
    with TestClient(shop_app(tmp_path, seed_dir, price=0)) as free:
        guest = as_guest(free)
        terms = free.get("/api/billing", headers=guest).json()
        assert terms["open"] is True and terms["can_start"] is True
        for _ in range(4):
            assert sit(free, guest) == 200


def test_the_number_of_free_tests_is_a_setting(tmp_path, seed_dir):
    with TestClient(shop_app(tmp_path, seed_dir, free_tests=1, price=25)) as shop:
        asha = member(shop)
        assert sit(shop, asha) == 200
        refused = shop.post("/api/tests/demo-test/start", headers=asha)
        assert refused.status_code == 402 and "Rs 25" in refused.json()["detail"]


def test_settings_come_from_the_environment(tmp_path, seed_dir, monkeypatch):
    monkeypatch.setenv("EXAMAPP_FREE_TESTS", "3")
    monkeypatch.setenv("EXAMAPP_TEST_PRICE", "15")
    monkeypatch.setenv("EXAMAPP_PAYMENTS", "demo, unheard-of")
    app = create_app(database=f"sqlite:///{(tmp_path / 'env.db').as_posix()}", seed_dir=seed_dir)
    pricing = app.state.pricing
    assert (pricing.free_tests, pricing.price, list(pricing.providers)) == (3, 15, ["demo"])
    monkeypatch.setenv("EXAMAPP_FREE_TESTS", "many")
    monkeypatch.delenv("EXAMAPP_PAYMENTS")
    again = create_app(database=f"sqlite:///{(tmp_path / 'env2.db').as_posix()}", seed_dir=seed_dir).state.pricing
    assert (again.free_tests, again.providers) == (2, {})


def test_the_demo_gateway_walks_the_whole_purchase(tmp_path, seed_dir):
    with TestClient(shop_app(tmp_path, seed_dir, providers={"demo": DemoProvider()})) as shop:
        asha = member(shop)
        order = shop.post("/api/billing/checkout", json={"tests": 2}, headers={**asha, **HOME}).json()
        assert order["pay"]["url"] == f"http://testserver/paid?reference={order['reference']}&demo=paid"
        assert shop.post("/api/billing/confirm", json={"reference": order["reference"], "data": {}}, headers=asha).status_code == 409
        done = shop.post("/api/billing/confirm", json={"reference": order["reference"], "data": {"demo": "paid"}}, headers=asha)
        assert done.json()["allowance"]["credits"] == 2


def test_a_guest_who_logs_in_uses_the_accounts_wallet(shop):
    asha = member(shop)
    sit(shop, asha)
    phone = as_guest(shop)
    shop.get("/api/practice", params={"track": "demo"}, headers=phone)
    token = shop.post("/api/auth/login", json={"email": "asha@example.com", "password": "a good password"}, headers=phone).json()["token"]
    assert shop.get("/api/billing", headers={"Authorization": f"Bearer {token}"}).json()["free_left"] == 1


def test_the_admin_gives_an_account_every_test_for_nothing_and_takes_it_back(tmp_path, seed_dir):
    """Free access: as many tests as the person likes, of every exam, and the wallet is left alone."""
    with TestClient(shop_app(tmp_path, seed_dir)) as shop:
        asha, guest = member(shop), as_guest(shop)
        sit(shop, asha), sit(shop, asha)  # the two free tests
        assert shop.post("/api/tests/demo-test/start", headers=asha).status_code == 402

        admin = {"X-Admin-Token": shop.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()["token"]}
        body = {"email": " Asha@Example.com ", "on": True, "note": "class topper"}
        assert shop.post("/api/admin/free-access", json=body).status_code == 401
        assert shop.post("/api/admin/free-access", json={**body, "email": "nobody@example.com"}, headers=admin).status_code == 404
        given = shop.post("/api/admin/free-access", json=body, headers=admin)
        assert given.status_code == 200 and given.json()["on"] is True
        assert [(who["email"], who["note"]) for who in given.json()["people"]] == [("asha@example.com", "class topper")]
        assert shop.post("/api/admin/free-access", json=body, headers=admin).status_code == 200  # twice is once

        terms = shop.get("/api/billing", headers=asha).json()
        assert terms["unlimited"] is True and terms["can_start"] is True and terms["credits"] == 0
        for _ in range(5):
            assert sit(shop, asha) == 200
        assert shop.get("/api/billing", headers=asha).json()["credits"] == 0  # nothing was taken or owed
        assert shop.get("/api/billing", headers=guest).json()["unlimited"] is False
        overview = shop.get("/api/admin/overview", headers=admin).json()["billing"]
        assert overview["free_access"] == 1 and overview["paid_used"] == 0
        assert len(shop.get("/api/admin/free-access", headers=admin).json()["people"]) == 1

        taken = shop.post("/api/admin/free-access", json={"email": "asha@example.com", "on": False}, headers=admin)
        assert taken.status_code == 200 and taken.json()["people"] == []
        assert shop.get("/api/billing", headers=asha).json()["unlimited"] is False
        assert shop.post("/api/tests/demo-test/start", headers=asha).status_code == 402


def test_the_admin_makes_mock_tests_free_for_everyone_and_paid_again(tmp_path, seed_dir, monkeypatch):
    """Free for all: every account sits free, a guest still needs an account, wallets are left alone."""
    with TestClient(shop_app(tmp_path, seed_dir)) as shop:
        asha, guest = member(shop), as_guest(shop)
        sit(shop, asha), sit(shop, asha)  # the two free tests
        assert shop.post("/api/tests/demo-test/start", headers=asha).status_code == 402
        admin = {"X-Admin-Token": shop.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()["token"]}
        assert shop.post("/api/admin/free-for-all", json={"on": True}).status_code == 401
        assert shop.post("/api/admin/free-for-all", json={"on": True}, headers=admin).json() == {"on": True}
        assert shop.get("/api/admin/overview", headers=admin).json()["free_for_all"] is True

        terms = shop.get("/api/billing", headers=asha).json()
        assert terms["free_for_all"] is True and terms["unlimited"] is True and terms["can_start"] is True
        for _ in range(4):
            assert sit(shop, asha) == 200
        assert shop.get("/api/billing", headers=asha).json()["credits"] == 0
        assert shop.get("/api/billing", headers=guest).json()["can_start"] is False  # an account is still needed
        assert shop.post("/api/tests/demo-test/start", headers=guest).status_code == 403

        shop.post("/api/admin/free-for-all", json={"on": False}, headers=admin)
        assert shop.get("/api/billing", headers=asha).json()["free_for_all"] is False
        assert shop.post("/api/tests/demo-test/start", headers=asha).status_code == 402

    # Where the admin has never touched the switch, the host's setting decides.
    monkeypatch.setenv("EXAMAPP_FREE_FOR_ALL", "on")
    (tmp_path / "second").mkdir()
    with TestClient(shop_app(tmp_path / "second", seed_dir)) as shop:
        asha = member(shop)
        assert [sit(shop, asha) for _ in range(3)] == [200, 200, 200]

