"""Invites: a student invites a friend with a code, and when the friend hands in a first
mock test both get free tests in their wallets."""

from __future__ import annotations

import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import referral, routes_tests
from app.billing import Pricing
from app.institutes import CODE_LETTERS
from app.models import Attempt, Referral, RequestInvite, User, WalletEntry
from app.referral import MAX_REWARDS
from app.server import create_app

from .conftest import ADMIN_PASSWORD, as_guest
from .test_mail import FakeMailer

PASSWORD = "a good password"


def town_app(tmp_path, seed_dir, name: str = "town.db", **settings):
    """The server as it runs for real: one free test an account, then Rs 10 each, and an
    invite worth two tests to each friend."""
    settings.setdefault("pricing", Pricing(free_tests=1, price=10))
    settings.setdefault("approve_accounts", False)
    settings.setdefault("referral_tests", 2)
    return create_app(
        database=f"sqlite:///{(tmp_path / name).as_posix()}", admin_password=ADMIN_PASSWORD, seed_dir=seed_dir, **settings
    )


@pytest.fixture
def town(tmp_path, seed_dir):
    with TestClient(town_app(tmp_path, seed_dir)) as client:
        yield client


def boss_of(client: TestClient) -> dict:
    return {"X-Admin-Token": client.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()["token"]}


def email_of(name: str) -> str:
    return f"{name.split()[0].lower()}@example.com"


def sign_up(client: TestClient, name: str, invite: object = None, who: dict | None = None):
    body = {"name": name, "email": email_of(name), "password": PASSWORD}
    if invite is not None:
        body["invite"] = invite
    return client.post("/api/auth/signup", json=body, headers=who or {})


def account(client: TestClient, name: str, invite: object = None, who: dict | None = None) -> dict:
    """A new account, as the headers that sign its requests."""
    made = sign_up(client, name, invite, who)
    assert made.status_code == 200, made.json()
    return {"Authorization": f"Bearer {made.json()['token']}"}


def invites(client: TestClient, who: dict) -> dict:
    told = client.get("/api/referral", headers=who)
    assert told.status_code == 200, told.json()
    return told.json()


def code_of(client: TestClient, who: dict) -> str:
    return invites(client, who)["code"]


def credits(client: TestClient, who: dict) -> int:
    return client.get("/api/billing", headers=who).json()["credits"]


def sit(client: TestClient, who: dict) -> int:
    """Starts a test and hands it in. Returns the status of the start."""
    paper = client.post("/api/tests/demo-test/start", headers=who)
    if paper.status_code == 200:
        assert client.post(f"/api/attempts/{paper.json()['id']}/submit", headers=who).status_code == 200
    return paper.status_code


def rewards(client: TestClient, name: str) -> list[tuple[int, str]]:
    """The rewards in this person's wallet history: the tests and the words beside them."""
    with client.app.state.sessions() as db:
        rows = db.execute(
            select(WalletEntry.tests, WalletEntry.note)
            .join(User, User.id == WalletEntry.user_id)
            .where(User.email == email_of(name), WalletEntry.kind == "referral")
            .order_by(WalletEntry.id)
        )
        return [(tests, note) for tests, note in rows]


def invited_count(client: TestClient) -> int:
    with client.app.state.sessions() as db:
        return db.query(Referral).count()


# ---------------------------------------------------------------- the code


def test_every_account_has_its_own_readable_invite_code(town):
    asha, bina, guest = account(town, "Asha"), account(town, "Bina"), as_guest(town)
    mine = invites(town, asha)
    assert mine == {
        "on": True,
        "tests": 2,
        "max_rewards": 20,
        "code": mine["code"],
        "joined": 0,
        "rewards": 0,
        "earned": 0,
        "invited_by": None,
    }
    first, hyphen, second = mine["code"].partition("-")
    assert len(first) == len(second) == 4 and hyphen and set(first + second) <= set(CODE_LETTERS)
    assert code_of(town, asha) == mine["code"]  # it is made once and stays
    assert code_of(town, bina) != mine["code"]
    # a guest is told the terms, for the sign-up form, and has no code to give
    told = invites(town, guest)
    assert (told["on"], told["tests"], told["code"]) == (True, 2, None)
    assert town.get("/api/referral").status_code == 401


def test_a_code_is_taken_as_people_type_it_and_out_of_a_pasted_link(town):
    asha = account(town, "Asha")
    code = code_of(town, asha)
    typed = (
        f"  {code.replace('-', ' ').lower()} ",
        f"https://exam.example/?invite={code}",
        f"exam.example/?from=share&invite={code.replace('-', '')}&lang=ne#top",
    )
    for number, form in enumerate(typed):
        account(town, f"Friend{number}", invite=form)
    assert invites(town, asha)["joined"] == len(typed)


# ---------------------------------------------------------------- the reward


def test_both_friends_get_free_tests_when_the_invited_one_hands_in_a_first_test(town):
    asha = account(town, "Asha Rai")
    bina = account(town, "Bina Thapa", invite=code_of(town, asha))

    # signing up pays nothing: it only writes down who invited whom
    assert (credits(town, asha), credits(town, bina)) == (0, 0)
    assert invites(town, asha) == {**invites(town, asha), "joined": 1, "rewards": 0, "earned": 0}
    assert invites(town, bina)["invited_by"] == {"name": "Asha", "rewarded": False, "tests": 0}
    # nor does starting a test
    paper = town.post("/api/tests/demo-test/start", headers=bina).json()
    assert (credits(town, asha), credits(town, bina)) == (0, 0)

    # handing it in does
    assert town.post(f"/api/attempts/{paper['id']}/submit", headers=bina).status_code == 200
    assert (credits(town, asha), credits(town, bina)) == (2, 2)
    assert invites(town, asha) == {**invites(town, asha), "joined": 1, "rewards": 1, "earned": 2}
    assert invites(town, bina)["invited_by"] == {"name": "Asha", "rewarded": True, "tests": 2}
    # the history says who it was for, by first name, and gives no email away
    assert rewards(town, "Asha Rai") == [(2, "Bina joined with your invite")]
    assert rewards(town, "Bina Thapa") == [(2, "You joined with Asha's invite")]

    # the tests are real: Bina's free test is used, and she sits two more on the reward
    assert sit(town, bina) == 200 and sit(town, bina) == 200
    assert town.post("/api/tests/demo-test/start", headers=bina).status_code == 402
    # and the pair is paid once, however many tests follow
    assert (credits(town, asha), credits(town, bina)) == (2, 0)
    assert len(rewards(town, "Asha Rai")) == len(rewards(town, "Bina Thapa")) == 1

    overview = town.get("/api/admin/overview", headers=boss_of(town)).json()
    assert overview["referral"] == {"on": True, "tests": 4, "joined": 1, "rewarded": 1}
    assert overview["billing"]["granted"] == 0  # a reward is not a gift from the admin


def test_a_test_that_runs_out_of_time_pays_the_reward_too(town):
    asha = account(town, "Asha")
    bina = account(town, "Bina", invite=code_of(town, asha))
    assert town.post("/api/tests/demo-test/start", headers=bina).status_code == 200
    with town.app.state.sessions() as db:  # the time ran out while the app was closed
        db.execute(update(Attempt).values(started_at=time.time() - 7200, deadline_at=time.time() - 3600))
        db.commit()
    assert town.get("/api/attempts", headers=bina).json()["attempts"][0]["state"] == "finished"
    assert (credits(town, asha), credits(town, bina)) == (2, 2)


def test_a_wrong_code_never_blocks_sign_up(town):
    asha = account(town, "Asha")
    code = code_of(town, asha)
    wrong = ("AAAA-AAAA", "", "   ", code[:-1], f"{code}A", "not a code at all", "x" * 10_000, 12345678, ["A"], {"code": code}, True)
    for number, typed in enumerate(wrong):
        made = sign_up(town, f"Person{number}", invite=typed)
        assert made.status_code == 200, (typed, made.json())
        who = {"Authorization": f"Bearer {made.json()['token']}"}
        assert invites(town, who)["invited_by"] is None
    assert invites(town, asha)["joined"] == 0 and invited_count(town) == 0
    # and such an account is an account like any other
    assert sit(town, who) == 200 and credits(town, asha) == 0


def test_nobody_invites_themselves(town):
    asha = account(town, "Asha")
    code = code_of(town, asha)
    # a second account made from her own signed-in device with her own code is not her friend
    second = account(town, "Ashatwo Rai", invite=code, who=asha)
    assert second != asha and town.get("/api/me", headers=second).json()["user"]["email"] == "ashatwo@example.com"
    assert invites(town, asha)["joined"] == 0 and invited_count(town) == 0
    assert sit(town, second) == 200 and credits(town, asha) == 0
    # asking again for the account she has is refused as ever, and invites nobody
    again = sign_up(town, "Asha", invite=code)
    assert again.status_code == 409 and invited_count(town) == 0
    with town.app.state.sessions() as db:
        her = db.scalar(select(User).where(User.email == "asha@example.com"))
        assert referral.inviter_of(db, code) is not None and referral.inviter_of(db, code, her) is None
        assert referral.record(db, her, her) is False


def test_an_account_is_invited_by_one_person_and_only_when_it_is_made(town):
    asha, chandra = account(town, "Asha"), account(town, "Chandra")
    # a guest who signs up with a code keeps their progress and is invited
    phone = as_guest(town)
    bina = account(town, "Bina", invite=code_of(town, asha), who=phone)
    assert bina == phone and invites(town, bina)["invited_by"]["name"] == "Asha"

    # Dev made an account without a code: nothing turns it into an invited one afterwards
    dev = account(town, "Dev")
    assert sign_up(town, "Dev", invite=code_of(town, asha)).status_code == 409
    town.patch("/api/me", json={"name": "Dev", "invite": code_of(town, asha)}, headers=dev)
    logged = town.post("/api/auth/login", json={"email": email_of("Dev"), "password": PASSWORD, "invite": code_of(town, asha)})
    assert logged.status_code == 200 and invites(town, dev)["invited_by"] is None
    # and Bina, invited by Asha, cannot be Chandra's as well
    with town.app.state.sessions() as db:
        people = {user.name: user for user in db.scalars(select(User).where(User.email.is_not(None)))}
        assert referral.record(db, people["Chandra"], people["Bina"]) is False
        assert referral.record(db, people["Chandra"], User(name="Guest")) is False  # a guest is not an account yet
    assert invites(town, asha)["joined"] == 1 and invites(town, chandra)["joined"] == 0

    assert sit(town, bina) == 200 and sit(town, dev) == 200
    assert (credits(town, asha), credits(town, bina), credits(town, chandra), credits(town, dev)) == (2, 2, 0, 0)


def test_the_reward_is_paid_once_when_two_requests_hand_in_together(town, monkeypatch):
    asha = account(town, "Asha")
    bina = account(town, "Bina", invite=code_of(town, asha))
    paper = town.post("/api/tests/demo-test/start", headers=bina).json()
    address = f"/api/attempts/{paper['id']}/submit"

    # Two taps on "hand in" at the same moment: each request has found the test still open
    # before either marks it, so both go on to mark it and to look at the invite.
    both_in = threading.Barrier(2, timeout=20)
    mark = routes_tests.finish

    def finish_together(*args, **kwargs):
        both_in.wait()
        return mark(*args, **kwargs)

    monkeypatch.setattr(routes_tests, "finish", finish_together)
    answers: list[int] = []

    def hand_in() -> None:
        answers.append(town.post(address, headers=bina).status_code)

    taps = [threading.Thread(target=hand_in) for _ in range(2)]
    for tap in taps:
        tap.start()
    for tap in taps:
        tap.join()
    assert answers == [200, 200]
    assert (credits(town, asha), credits(town, bina)) == (2, 2)
    assert len(rewards(town, "Asha")) == len(rewards(town, "Bina")) == 1


def test_a_request_that_read_the_invite_as_unpaid_cannot_pay_it_again(town):
    """The second of two requests has already read the invite, unpaid, when the first one
    pays. What decides is the write, not what was read."""
    asha = account(town, "Asha")
    bina = account(town, "Bina", invite=code_of(town, asha))
    bina_id = town.get("/api/me", headers=bina).json()["user"]["id"]
    sessions = town.app.state.sessions
    with sessions() as first, sessions() as second:
        read = second.get(Referral, bina_id)  # held, as a request holds what it has read
        assert read.rewarded_at is None
        assert referral.reward(first, bina_id, 2) is True
        first.commit()
        assert referral.reward(second, bina_id, 2) is False
        second.commit()
        assert referral.reward(first, bina_id, 2) is False
    assert (credits(town, asha), credits(town, bina)) == (2, 2)
    assert sit(town, bina) == 200  # the test she then hands in finds it paid
    assert (credits(town, asha), credits(town, bina)) == (2, 2)


def test_an_inviter_earns_at_most_twenty_rewards_and_later_friends_still_get_theirs(town):
    assert MAX_REWARDS == 20
    asha = account(town, "Asha")
    code = code_of(town, asha)
    friends = [account(town, f"Friend{number}", invite=code) for number in range(MAX_REWARDS + 1)]
    for friend in friends[:MAX_REWARDS]:
        assert sit(town, friend) == 200
    assert credits(town, asha) == 2 * MAX_REWARDS
    told = invites(town, asha)
    assert (told["joined"], told["rewards"], told["earned"]) == (MAX_REWARDS + 1, MAX_REWARDS, 2 * MAX_REWARDS)

    late = friends[-1]
    assert sit(town, late) == 200
    assert credits(town, late) == 2 and invites(town, late)["invited_by"] == {"name": "Asha", "rewarded": True, "tests": 2}
    assert credits(town, asha) == 2 * MAX_REWARDS and len(rewards(town, "Asha")) == MAX_REWARDS
    told = invites(town, asha)
    assert (told["joined"], told["rewards"], told["earned"]) == (MAX_REWARDS + 1, MAX_REWARDS, 2 * MAX_REWARDS)
    overview = town.get("/api/admin/overview", headers=boss_of(town)).json()["referral"]
    assert overview == {"on": True, "tests": 2 * (2 * MAX_REWARDS + 1), "joined": MAX_REWARDS + 1, "rewarded": MAX_REWARDS + 1}


# ---------------------------------------------------------------- where the admin approves new accounts


@pytest.fixture
def gated(tmp_path, seed_dir):
    with TestClient(town_app(tmp_path, seed_dir, approve_accounts=True)) as client:
        yield client


def approve(client: TestClient, boss: dict, asked) -> None:
    assert asked.status_code == 202, asked.json()
    done = client.post(f"/api/admin/requests/{asked.json()['request']['id']}/approve", headers=boss)
    assert done.status_code == 200, done.json()


def log_in(client: TestClient, name: str) -> dict:
    signed = client.post("/api/auth/login", json={"email": email_of(name), "password": PASSWORD})
    assert signed.status_code == 200, signed.json()
    return {"Authorization": f"Bearer {signed.json()['token']}"}


def test_an_invite_waits_with_the_request_until_the_admin_approves(gated):
    boss = boss_of(gated)
    approve(gated, boss, sign_up(gated, "Asha"))
    asha = log_in(gated, "Asha")
    code = code_of(gated, asha)

    # Bina asks from her phone, through Asha's link: there is no account yet, so nobody is invited yet
    phone = as_guest(gated)
    asked = sign_up(gated, "Bina", invite=code, who=phone)
    assert asked.status_code == 202
    assert invites(gated, asha)["joined"] == 0 and invited_count(gated) == 0
    assert invites(gated, phone) == {**invites(gated, phone), "on": True, "code": None, "invited_by": None}

    # approving makes the account, and the invite is the account's
    approve(gated, boss, asked)
    assert invites(gated, asha)["joined"] == 1
    assert invites(gated, phone)["invited_by"] == {"name": "Asha", "rewarded": False, "tests": 0}
    with gated.app.state.sessions() as db:
        assert db.query(RequestInvite).count() == 0  # it has done its work
    assert (credits(gated, asha), credits(gated, phone)) == (0, 0)
    assert sit(gated, phone) == 200
    assert (credits(gated, asha), credits(gated, phone)) == (2, 2)
    assert rewards(gated, "Asha") == [(2, "Bina joined with your invite")]

    # a request made without a device behind it carries its invite too
    approve(gated, boss, sign_up(gated, "Chandra", invite=code))
    assert sit(gated, log_in(gated, "Chandra")) == 200
    assert credits(gated, asha) == 4 and invites(gated, asha)["rewards"] == 2


def test_the_newest_request_decides_who_invited(gated):
    boss = boss_of(gated)
    for name in ("Asha", "Chandra"):
        approve(gated, boss, sign_up(gated, name))
    asha, chandra = log_in(gated, "Asha"), log_in(gated, "Chandra")

    # turned down, Bina asks again with Chandra's code: that is the one that counts
    phone = as_guest(gated)
    asked = sign_up(gated, "Bina", invite=code_of(gated, asha), who=phone)
    request_id = asked.json()["request"]["id"]
    assert gated.post(f"/api/admin/requests/{request_id}/reject", headers=boss).status_code == 200
    assert invited_count(gated) == 0  # a request turned down invites nobody
    approve(gated, boss, sign_up(gated, "Bina", invite=code_of(gated, chandra), who=phone))
    assert (invites(gated, asha)["joined"], invites(gated, chandra)["joined"]) == (0, 1)

    # asking again with a code nobody has, or with none, drops the invite that was kept
    tablet = as_guest(gated)
    asked = sign_up(gated, "Dev", invite=code_of(gated, asha), who=tablet)
    assert sign_up(gated, "Dev", invite="AAAA-AAAA", who=tablet).status_code == 409  # one request an email at a time, as ever
    gated.post(f"/api/admin/requests/{asked.json()['request']['id']}/reject", headers=boss)
    approve(gated, boss, sign_up(gated, "Dev", invite="AAAA-AAAA", who=tablet))
    assert invites(gated, asha)["joined"] == 0 and invites(gated, tablet)["invited_by"] is None

    # a device that asks again with another email leaves no invite behind with the request it replaced
    laptop = as_guest(gated)
    assert sign_up(gated, "Esha", invite=code_of(gated, asha), who=laptop).status_code == 202
    replaced = gated.post(
        "/api/auth/signup", json={"name": "Esha", "email": "esha.k@example.com", "password": PASSWORD}, headers=laptop
    )
    assert replaced.status_code == 202
    with gated.app.state.sessions() as db:
        assert db.query(RequestInvite).count() == 0
    approve(gated, boss, replaced)
    assert invites(gated, asha)["joined"] == 0


# ---------------------------------------------------------------- settings


def test_zero_switches_invites_off(tmp_path, seed_dir):
    with TestClient(town_app(tmp_path, seed_dir)) as on:
        asha = account(on, "Asha")
        code = code_of(on, asha)
        account(on, "Bina", invite=code)  # invited while invites were on, and not yet paid

    with TestClient(town_app(tmp_path, seed_dir, referral_tests=0)) as off:
        asha, bina = log_in(off, "Asha"), log_in(off, "Bina")
        told = invites(off, asha)
        assert told == {**told, "on": False, "tests": 0, "code": None, "joined": 0, "invited_by": None}
        assert invites(off, as_guest(off))["on"] is False
        # nothing is paid while it is off
        assert sit(off, bina) == 200
        assert (credits(off, asha), credits(off, bina)) == (0, 0)
        # and a code sent with a sign-up is passed over
        chandra = account(off, "Chandra", invite=code)
        assert invited_count(off) == 1 and sit(off, chandra) == 200 and credits(off, asha) == 0
        overview = off.get("/api/admin/overview", headers=boss_of(off)).json()["referral"]
        assert overview == {"on": False, "tests": 0, "joined": 1, "rewarded": 0}

    with TestClient(town_app(tmp_path, seed_dir, name="gated.db", referral_tests=0, approve_accounts=True)) as gated:
        boss = boss_of(gated)
        approve(gated, boss, sign_up(gated, "Asha"))
        approve(gated, boss, sign_up(gated, "Bina", invite="ACDE-FGHJ"))
        with gated.app.state.sessions() as db:
            assert db.query(RequestInvite).count() == 0 and db.query(Referral).count() == 0


def test_the_size_of_the_reward_is_a_setting(tmp_path, seed_dir, monkeypatch):
    def setting(name: str) -> int:
        return create_app(database=f"sqlite:///{(tmp_path / name).as_posix()}", seed_dir=seed_dir).state.referral_tests

    monkeypatch.delenv("EXAMAPP_REFERRAL_TESTS", raising=False)
    assert setting("a.db") == 2
    monkeypatch.setenv("EXAMAPP_REFERRAL_TESTS", "0")
    assert setting("b.db") == 0
    monkeypatch.setenv("EXAMAPP_REFERRAL_TESTS", "many")
    assert setting("c.db") == 2
    monkeypatch.setenv("EXAMAPP_REFERRAL_TESTS", "5")
    assert setting("d.db") == 5

    with TestClient(town_app(tmp_path, seed_dir, referral_tests=None)) as five:  # None: read the setting
        asha = account(five, "Asha")
        assert invites(five, asha)["tests"] == 5
        bina = account(five, "Bina", invite=code_of(five, asha))
        assert sit(five, bina) == 200
        assert (credits(five, asha), credits(five, bina)) == (5, 5)


# ---------------------------------------------------------------- beside the other ways to a free test


def test_where_mock_tests_are_open_to_everyone_the_reward_is_still_paid(tmp_path, seed_dir):
    with TestClient(town_app(tmp_path, seed_dir, pricing=Pricing(price=0))) as free:
        asha = account(free, "Asha")
        guest = as_guest(free)
        assert sit(free, guest) == 200  # a guest may sit a test here, and a guest is nobody's invited friend
        bina = account(free, "Bina", invite=code_of(free, asha), who=guest)
        assert (credits(free, asha), credits(free, bina)) == (0, 0)  # the test sat as a guest was before the account
        assert sit(free, bina) == 200
        assert (credits(free, asha), credits(free, bina)) == (2, 2)


def test_free_access_and_a_reward_live_side_by_side(town):
    boss = boss_of(town)
    asha = account(town, "Asha")
    bina = account(town, "Bina", invite=code_of(town, asha))
    given = town.post("/api/admin/free-access", json={"email": email_of("Bina"), "on": True}, headers=boss)
    assert given.status_code == 200
    assert sit(town, bina) == 200
    assert (credits(town, asha), credits(town, bina)) == (2, 2)
    terms = town.get("/api/billing", headers=bina).json()
    assert terms["unlimited"] is True and terms["free_left"] == 1  # the wallet waits untouched behind the free access


def test_with_email_on_an_unconfirmed_account_cannot_earn_the_reward(tmp_path, seed_dir):
    mailer = FakeMailer()
    with TestClient(town_app(tmp_path, seed_dir, mailer=mailer)) as post:
        asha = account(post, "Asha")
        assert post.post("/api/auth/verify", json={"code": mailer.code()}, headers=asha).status_code == 200
        bina = account(post, "Bina", invite=code_of(post, asha))
        assert sit(post, bina) == 403  # no test, so nothing to hand in
        assert (credits(post, asha), credits(post, bina)) == (0, 0) and invites(post, asha)["rewards"] == 0
        assert post.post("/api/auth/verify", json={"code": mailer.code()}, headers=bina).status_code == 200
        assert sit(post, bina) == 200
        assert (credits(post, asha), credits(post, bina)) == (2, 2)
