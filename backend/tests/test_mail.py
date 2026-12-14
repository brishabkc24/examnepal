"""Email: the code that confirms a new account's email, the code that sets a forgotten
password again, and the mailer they leave by. All of it is off until a mailer is set."""

from __future__ import annotations

import logging
import re
import ssl
import time

import pytest
from fastapi.testclient import TestClient

from app import mailer as mail
from app.billing import Pricing
from app.codes import CONFIRM_FIRST, NOT_SENT, RESET_OFF, WRONG_RESET
from app.models import EmailCode
from app.server import create_app

from .conftest import ADMIN_PASSWORD, as_guest

ASHA = {"name": "Asha", "email": "asha@example.com", "password": "a good password"}
MINUTE = 60


class FakeMailer:
    """A mailer under the test's control: it keeps what it is given, and fails when told to."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.broken = False

    def send(self, to: str, subject: str, text: str) -> None:
        if self.broken:
            raise OSError("the mail server is down")
        self.sent.append((to, subject, text))

    def code(self) -> str:
        """The code in the newest message."""
        return re.search(r"\b\d{6}\b", self.sent[-1][2]).group()


def not_the(code: str) -> str:
    return f"{(int(code) + 1) % 10**6:06d}"


def post_app(tmp_path, seed_dir, mailer, name: str = "post.db", **settings):
    """The server as it runs for real (an account, two free tests, then a price), with or without email."""
    settings.setdefault("approve_accounts", False)
    return create_app(
        database=f"sqlite:///{(tmp_path / name).as_posix()}",
        admin_password=ADMIN_PASSWORD,
        seed_dir=seed_dir,
        pricing=Pricing(),
        mailer=mailer,
        **settings,
    )


@pytest.fixture
def mailer() -> FakeMailer:
    return FakeMailer()


@pytest.fixture
def post(tmp_path, seed_dir, mailer):
    """A server with email set up."""
    with TestClient(post_app(tmp_path, seed_dir, mailer)) as client:
        yield client


@pytest.fixture
def clock(monkeypatch):
    """Moves the server's clock forward by the seconds asked for."""
    real = time.time
    ahead = [0.0]
    monkeypatch.setattr(time, "time", lambda: real() + ahead[0])

    def forward(seconds: float) -> None:
        ahead[0] += seconds

    return forward


def sign_up(client: TestClient, who: dict | None = None, **changes):
    return client.post("/api/auth/signup", json={**ASHA, **changes}, headers=who or {})


def signed(answer) -> dict:
    return {"Authorization": f"Bearer {answer.json()['token']}"}


def log_in(client: TestClient, **changes):
    return client.post("/api/auth/login", json={"email": ASHA["email"], "password": ASHA["password"], **changes})


def verify(client: TestClient, who: dict, code: str):
    return client.post("/api/auth/verify", json={"code": code}, headers=who)


def send_again(client: TestClient, who: dict):
    return client.post("/api/auth/verify/resend", headers=who)


def start_test(client: TestClient, who: dict):
    return client.post("/api/tests/demo-test/start", headers=who)


def confirmed_member(client: TestClient, mailer: FakeMailer) -> dict:
    """Asha, signed up with her email confirmed."""
    who = signed(sign_up(client))
    assert verify(client, who, mailer.code()).status_code == 200
    return who


# ---------------------------------------------------------------- email off


def test_with_email_off_everything_is_as_it_was(tmp_path, seed_dir):
    with TestClient(post_app(tmp_path, seed_dir, None)) as client:
        made = sign_up(client)
        assert made.status_code == 200 and "sent" not in made.json()
        assert made.json()["user"] == {**made.json()["user"], "email": "asha@example.com", "guest": False}
        assert (made.json()["mail"], made.json()["confirmed"]) == (False, True)
        asha = signed(made)
        me = client.get("/api/me", headers=asha).json()
        assert set(me["user"]) == {"id", "name", "email", "guest", "track"}
        assert (me["mail"], me["confirmed"]) == (False, True)
        terms = client.get("/api/billing", headers=asha).json()
        assert (terms["mail"], terms["confirmed"], terms["can_start"]) == (False, True, True)
        assert start_test(client, asha).status_code == 200  # nothing to confirm first
        assert (log_in(client).json()["mail"], log_in(client).json()["confirmed"]) == (False, True)

        # nothing can be sent, and the app is told so in words a person can act on
        forgot = client.post("/api/auth/forgot", json={"email": ASHA["email"]})
        assert forgot.status_code == 409 and forgot.json()["detail"] == RESET_OFF
        assert "not available yet" in RESET_OFF and "admin" in RESET_OFF
        reset = client.post("/api/auth/reset", json={"email": ASHA["email"], "code": "123456", "password": "another password"})
        assert reset.status_code == 409 and reset.json()["detail"] == RESET_OFF
        assert send_again(client, asha).status_code == 409
        assert verify(client, asha, "123456").json()["confirmed"] is True  # there is nothing to confirm
        with client.app.state.sessions() as db:
            assert db.query(EmailCode).count() == 0
        assert log_in(client).status_code == 200


def test_email_is_off_unless_the_settings_switch_it_on(tmp_path, seed_dir, monkeypatch):
    def app_mailer(name: str):
        return create_app(database=f"sqlite:///{(tmp_path / name).as_posix()}", seed_dir=seed_dir).state.mailer

    assert app_mailer("a.db") is None
    monkeypatch.setenv("EXAMAPP_MAIL", "log")
    assert isinstance(app_mailer("b.db"), mail.LogMailer)
    monkeypatch.setenv("EXAMAPP_MAIL", "smtp")
    monkeypatch.setenv("EXAMAPP_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("EXAMAPP_MAIL_FROM", "Exam <codes@example.com>")
    assert isinstance(app_mailer("c.db"), mail.SmtpMailer)


# ---------------------------------------------------------------- confirming an email


def test_a_new_account_is_sent_a_code_and_cannot_sit_a_test_until_it_is_typed_in(post, mailer):
    guest = as_guest(post)
    made = sign_up(post, guest)
    assert made.status_code == 200
    assert (made.json()["mail"], made.json()["confirmed"], made.json()["sent"]) == (True, False, True)
    assert made.json()["user"]["guest"] is False  # the account is theirs at once
    [(to, subject, text)] = mailer.sent
    assert to == "asha@example.com" and "Confirm your email" in subject and "30 minutes" in text
    code = mailer.code()

    # they can practise, save and see progress, and are told what stands between them and a mock test
    assert post.get("/api/practice", params={"track": "demo"}, headers=guest).status_code == 200
    assert post.get("/api/stats", headers=guest).status_code == 200
    assert post.get("/api/me", headers=guest).json()["confirmed"] is False
    terms = post.get("/api/billing", headers=guest).json()
    assert (terms["account"], terms["mail"], terms["confirmed"]) == (True, True, False)
    refused = start_test(post, guest)
    assert refused.status_code == 403 and refused.json()["detail"] == CONFIRM_FIRST and "Confirm your email" in CONFIRM_FIRST
    assert log_in(post).json()["confirmed"] is False  # logging in elsewhere changes nothing

    wrong = verify(post, guest, not_the(code))
    assert wrong.status_code == 400 and "not the code" in wrong.json()["detail"]
    assert verify(post, guest, "12 34").status_code == 400 and verify(post, guest, "abcdef").status_code == 400
    done = verify(post, guest, f" {code[:3]} {code[3:]} ")  # typed with the gap a person leaves
    assert done.status_code == 200 and done.json()["confirmed"] is True and done.json()["user"]["email"] == "asha@example.com"
    assert post.get("/api/billing", headers=guest).json()["confirmed"] is True
    assert start_test(post, guest).status_code == 200
    # confirming twice, or asking for another code, is not an error worth a fuss
    assert verify(post, guest, code).json()["confirmed"] is True
    assert send_again(post, guest).status_code == 409 and len(mailer.sent) == 1


def test_a_guest_is_not_asked_to_confirm_anything(post, mailer):
    guest = as_guest(post)
    assert post.get("/api/me", headers=guest).json()["confirmed"] is True
    refused = start_test(post, guest)
    assert refused.status_code == 403 and "account" in refused.json()["detail"]  # an account first, as ever
    assert send_again(post, guest).status_code == 409 and mailer.sent == []
    assert verify(post, guest, "123456").status_code == 200
    assert send_again(post, {}).status_code == 401 and verify(post, {}, "123456").status_code == 401


def test_only_the_hash_of_a_code_is_kept(post, mailer):
    sign_up(post)
    code = mailer.code()
    with post.app.state.sessions() as db:
        [row] = db.query(EmailCode).all()
        assert row.purpose == "confirm" and row.code_hash.startswith("scrypt$") and code not in row.code_hash


def test_a_code_runs_out_after_half_an_hour(post, mailer, clock):
    asha = signed(sign_up(post))
    code = mailer.code()
    clock(29 * MINUTE)
    assert verify(post, asha, not_the(code)).status_code == 400  # still alive at 29 minutes: this was a wrong try
    clock(2 * MINUTE)
    late = verify(post, asha, code)
    assert late.status_code == 400 and "run out" in late.json()["detail"]
    assert post.get("/api/me", headers=asha).json()["confirmed"] is False

    assert send_again(post, asha).json() == {"sent": True}
    assert verify(post, asha, code).status_code == 400  # the old code stays dead
    assert verify(post, asha, mailer.code()).json()["confirmed"] is True


def test_a_code_allows_only_a_few_wrong_tries(post, mailer, clock):
    asha = signed(sign_up(post))
    code = mailer.code()
    tries = [verify(post, asha, not_the(code)).json()["detail"] for _ in range(5)]
    assert all("not the code" in said for said in tries)
    dead = verify(post, asha, code)  # the right code, one try too late
    assert dead.status_code == 400 and "Too many wrong codes" in dead.json()["detail"]
    assert start_test(post, asha).status_code == 403

    clock(MINUTE + 1)
    assert send_again(post, asha).status_code == 200
    assert verify(post, asha, mailer.code()).json()["confirmed"] is True


def test_sending_again_is_limited(post, mailer, clock):
    asha = signed(sign_up(post))
    soon = send_again(post, asha)
    assert soon.status_code == 429 and "Wait a minute" in soon.json()["detail"] and len(mailer.sent) == 1
    for _ in range(4):  # five codes an hour, the one sent at sign-up included
        clock(MINUTE + 1)
        assert send_again(post, asha).status_code == 200
    assert len(mailer.sent) == 5 and len({text for _, _, text in mailer.sent}) > 1
    clock(MINUTE + 1)
    capped = send_again(post, asha)
    assert capped.status_code == 429 and "hour" in capped.json()["detail"] and len(mailer.sent) == 5
    assert verify(post, asha, mailer.code()).status_code == 200  # the last code sent still works

    # the limit is each account's own
    bina = signed(sign_up(post, email="bina@example.com", name="Bina"))
    clock(MINUTE + 1)
    assert send_again(post, bina).status_code == 200


def test_an_email_that_cannot_be_sent_does_not_break_signing_up(post, mailer, clock, caplog):
    mailer.broken = True
    with caplog.at_level(logging.ERROR, logger="examapp"):
        made = sign_up(post)
    assert made.status_code == 200 and made.json()["sent"] is False and made.json()["confirmed"] is False
    assert "an email was not sent" in caplog.text
    asha = signed(made)
    assert post.get("/api/me", headers=asha).json()["user"]["email"] == "asha@example.com"  # the account is made

    clock(MINUTE + 1)
    failed = send_again(post, asha)
    assert failed.status_code == 503 and failed.json()["detail"] == NOT_SENT and "Try again" in NOT_SENT
    mailer.broken = False
    clock(MINUTE + 1)
    assert send_again(post, asha).status_code == 200
    assert verify(post, asha, mailer.code()).json()["confirmed"] is True


def test_accounts_from_before_email_was_set_up_count_as_confirmed(tmp_path, seed_dir, mailer):
    with TestClient(post_app(tmp_path, seed_dir, None)) as before:
        assert sign_up(before).status_code == 200
    with TestClient(post_app(tmp_path, seed_dir, mailer)) as after:
        asha = log_in(after)
        assert asha.json()["confirmed"] is True and mailer.sent == []
        assert start_test(after, signed(asha)).status_code == 200
        # an account made now does have its email to confirm
        bina = sign_up(after, email="bina@example.com", name="Bina")
        assert bina.json()["confirmed"] is False and start_test(after, signed(bina)).status_code == 403
    with TestClient(post_app(tmp_path, seed_dir, None)) as off_again:
        # with email switched off nobody could confirm, so nobody is asked to
        bina = off_again.post("/api/auth/login", json={"email": "bina@example.com", "password": ASHA["password"]})
        assert bina.json()["confirmed"] is True and start_test(off_again, signed(bina)).status_code == 200


def test_where_mock_tests_are_open_to_all_an_unconfirmed_account_is_not_shut_out(tmp_path, seed_dir, mailer):
    """With a price of 0 even a guest may sit a test, so an account must not be worse off."""
    app = create_app(
        database=f"sqlite:///{(tmp_path / 'open.db').as_posix()}", seed_dir=seed_dir, pricing=Pricing(price=0), mailer=mailer
    )
    with TestClient(app) as client:
        asha = sign_up(client)
        assert asha.json()["confirmed"] is False
        assert start_test(client, signed(asha)).status_code == 200


def test_an_account_the_admin_approves_confirms_its_email_when_the_person_comes_back(tmp_path, seed_dir, mailer):
    with TestClient(post_app(tmp_path, seed_dir, mailer, approve_accounts=True)) as gated:
        boss = {"X-Admin-Token": gated.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()["token"]}
        phone = as_guest(gated)
        asked = sign_up(gated, phone)
        assert asked.status_code == 202 and mailer.sent == []  # no account yet, so nobody to send a code to
        assert gated.get("/api/me", headers=phone).json()["confirmed"] is True  # a guest has nothing to confirm
        approved = gated.post(f"/api/admin/requests/{asked.json()['request']['id']}/approve", headers=boss)
        assert approved.status_code == 200 and mailer.sent == []  # nobody is at the app to read one now

        # the phone that asked is signed in, as before, and is asked to confirm
        me = gated.get("/api/me", headers=phone).json()
        assert (me["user"]["email"], me["mail"], me["confirmed"]) == ("asha@example.com", True, False)
        assert log_in(gated).json()["confirmed"] is False
        refused = start_test(gated, phone)
        assert refused.status_code == 403 and refused.json()["detail"] == CONFIRM_FIRST
        early = verify(gated, phone, "123456")
        assert early.status_code == 400 and "No code has been sent" in early.json()["detail"]

        assert send_again(gated, phone).json() == {"sent": True}  # at once: it is the first code
        assert [to for to, _, _ in mailer.sent] == ["asha@example.com"]
        assert verify(gated, phone, mailer.code()).json()["confirmed"] is True
        assert start_test(gated, phone).status_code == 200


# ---------------------------------------------------------------- a forgotten password


def forgot(client: TestClient, email: str = ASHA["email"]):
    return client.post("/api/auth/forgot", json={"email": email})


def reset(client: TestClient, code: str, password: str = "a brand new password", email: str = ASHA["email"]):
    return client.post("/api/auth/reset", json={"email": email, "code": code, "password": password})


def test_asking_to_reset_answers_the_same_whether_or_not_the_account_exists(post, mailer):
    confirmed_member(post, mailer)
    mailer.sent.clear()
    nobody = forgot(post, "nobody@example.com")
    assert nobody.status_code == 200 and mailer.sent == []
    known = forgot(post, " Asha@Example.com ")
    assert (known.status_code, known.json(), known.headers["content-length"]) == (
        nobody.status_code,
        nobody.json(),
        nobody.headers["content-length"],
    )
    [(to, subject, text)] = mailer.sent
    assert to == "asha@example.com" and "password reset" in subject and "30 minutes" in text
    assert forgot(post, "not-an-email").status_code == 400


def test_a_new_password_is_set_with_the_code_and_signs_out_every_session(post, mailer):
    phone = signed(sign_up(post))  # her email was never confirmed
    laptop = signed(log_in(post))
    mailer.sent.clear()
    forgot(post)
    code = mailer.code()

    wrong = reset(post, not_the(code))
    assert wrong.status_code == 400 and wrong.json()["detail"] == WRONG_RESET
    # no account, a code of the wrong shape, no code at all: the answer never differs
    for other in (reset(post, code, email="nobody@example.com"), reset(post, "12345"), reset(post, "")):
        assert (other.status_code, other.json()) == (wrong.status_code, wrong.json())
    assert reset(post, code, password="short").status_code == 400  # refused before the code is used
    assert post.get("/api/me", headers=phone).status_code == 200  # nothing has changed yet

    done = reset(post, code)
    assert done.status_code == 200 and done.json() == {"ok": True}
    assert post.get("/api/me", headers=phone).status_code == 401
    assert post.get("/api/me", headers=laptop).status_code == 401
    assert log_in(post).status_code == 401  # the old password is dead
    back = log_in(post, password="a brand new password")
    assert back.status_code == 200
    assert back.json()["confirmed"] is True  # the code came by email, so the email is hers
    assert start_test(post, signed(back)).status_code == 200
    # a code works once
    again = reset(post, code, password="yet another password")
    assert again.status_code == 400 and again.json()["detail"] == WRONG_RESET
    assert log_in(post, password="a brand new password").status_code == 200


def test_a_reset_code_allows_only_a_few_wrong_tries_and_runs_out(post, mailer, clock):
    confirmed_member(post, mailer)
    forgot(post)
    code = mailer.code()
    assert [reset(post, not_the(code)).status_code for _ in range(5)] == [400] * 5
    dead = reset(post, code)
    assert dead.status_code == 400 and dead.json()["detail"] == WRONG_RESET
    assert log_in(post).status_code == 200  # the password is as it was

    clock(MINUTE + 1)
    forgot(post)
    code = mailer.code()
    clock(31 * MINUTE)
    late = reset(post, code)
    assert late.status_code == 400 and late.json()["detail"] == WRONG_RESET
    assert log_in(post).status_code == 200


def test_asking_to_reset_is_limited_for_an_account_and_for_an_address(post, mailer, clock):
    confirmed_member(post, mailer)
    mailer.sent.clear()
    assert forgot(post).status_code == 200 and forgot(post).status_code == 200
    assert len(mailer.sent) == 1  # asked twice in a minute: one email, and the same answer
    first = mailer.code()
    clock(MINUTE + 1)
    forgot(post)
    assert len(mailer.sent) == 2
    assert reset(post, first).status_code == 400  # the newer code replaced the first
    assert reset(post, mailer.code()).status_code == 200

    post.app.state.mail_throttle.limit = 5
    codes = [forgot(post, f"person{n}@example.com").status_code for n in range(4)]
    assert codes == [200, 200, 429, 429]  # three were asked for above
    post.app.state.reset_throttle.limit = 4
    tries = [reset(post, "123456", email=f"person{n}@example.com").status_code for n in range(4)]
    assert tries == [400, 400, 429, 429]  # two were tried above


def test_a_reset_lets_in_someone_locked_out_by_wrong_passwords(post, mailer):
    confirmed_member(post, mailer)
    for _ in range(5):
        log_in(post, password="a wrong password")
    assert log_in(post).status_code == 429
    forgot(post)
    assert reset(post, mailer.code()).status_code == 200
    assert log_in(post, password="a brand new password").status_code == 200


def test_changing_the_password_cancels_a_reset_code_asked_for_earlier(post, mailer):
    asha = confirmed_member(post, mailer)
    forgot(post)
    code = mailer.code()
    body = {"current": ASHA["password"], "password": "a better password"}
    assert post.post("/api/auth/password", json=body, headers=asha).status_code == 200
    assert reset(post, code).status_code == 400
    assert log_in(post, password="a better password").status_code == 200


def test_a_reset_email_that_cannot_be_sent_changes_nothing_the_person_sees(post, mailer, caplog):
    confirmed_member(post, mailer)
    working = forgot(post, "nobody@example.com")
    mailer.broken = True
    with caplog.at_level(logging.ERROR, logger="examapp"):
        failed = forgot(post)
    assert (failed.status_code, failed.json()) == (working.status_code, working.json())
    assert "an email was not sent" in caplog.text


def test_no_code_is_written_to_the_log(post, mailer, clock, caplog):
    with caplog.at_level(logging.DEBUG):
        asha = signed(sign_up(post))
        verify(post, asha, not_the(mailer.code()))
        verify(post, asha, mailer.code())
        forgot(post)
        reset(post, not_the(mailer.code()))
        reset(post, mailer.code())
        clock(MINUTE + 1)
        mailer.broken = True
        forgot(post)
    assert len(mailer.sent) == 2
    for _, _, text in mailer.sent:
        assert re.search(r"\b\d{6}\b", text).group() not in caplog.text
    assert ASHA["password"] not in caplog.text and "a brand new password" not in caplog.text


# ---------------------------------------------------------------- the mailer


def test_the_mailer_comes_from_the_settings(monkeypatch, caplog):
    for name in ("EXAMAPP_MAIL", "EXAMAPP_SMTP_HOST", "EXAMAPP_SMTP_PORT", "EXAMAPP_SMTP_USER", "EXAMAPP_SMTP_PASSWORD", "EXAMAPP_MAIL_FROM"):
        monkeypatch.delenv(name, raising=False)
    assert mail.mailer_from_settings() is None  # off until it is set
    monkeypatch.setenv("EXAMAPP_MAIL", "off")
    assert mail.mailer_from_settings() is None

    monkeypatch.setenv("EXAMAPP_MAIL", "smtp")
    with caplog.at_level(logging.WARNING, logger="examapp"):
        assert mail.mailer_from_settings() is None  # half set up stays off, and says why
    assert "EXAMAPP_SMTP_HOST" in caplog.text
    monkeypatch.setenv("EXAMAPP_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("EXAMAPP_MAIL_FROM", "Exam <codes@example.com>")
    plain = mail.mailer_from_settings()
    assert isinstance(plain, mail.SmtpMailer) and (plain.host, plain.port, plain.user) == ("smtp.example.com", 587, "")
    monkeypatch.setenv("EXAMAPP_SMTP_PORT", "2525")
    monkeypatch.setenv("EXAMAPP_SMTP_USER", "codes")
    monkeypatch.setenv("EXAMAPP_SMTP_PASSWORD", "the-smtp-password")
    full = mail.mailer_from_settings()
    assert (full.port, full.user, full.password, full.sender) == (2525, "codes", "the-smtp-password", "Exam <codes@example.com>")
    monkeypatch.setenv("EXAMAPP_SMTP_PORT", "many")
    assert mail.mailer_from_settings() is None

    caplog.clear()
    monkeypatch.setenv("EXAMAPP_MAIL", "pigeon")
    with caplog.at_level(logging.WARNING, logger="examapp"):
        assert mail.mailer_from_settings() is None
    assert "pigeon" in caplog.text


def test_the_log_mailer_sends_nothing_and_warns_loudly(monkeypatch, caplog):
    monkeypatch.setenv("EXAMAPP_MAIL", "log")
    with caplog.at_level(logging.WARNING, logger="examapp"):
        pretend = mail.mailer_from_settings()
        assert isinstance(pretend, mail.LogMailer)
        assert "EXAMAPP_MAIL=log" in caplog.text and "not sent" in caplog.text  # said at the start
        pretend.send("asha@example.com", "A subject", "The text of the message")
    assert "asha@example.com" in caplog.text and "The text of the message" in caplog.text


def test_the_smtp_mailer_switches_to_tls_before_it_signs_in(monkeypatch):
    steps: list[tuple] = []

    class FakeServer:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            steps.append(("connect", host, port, timeout))

        def __enter__(self):
            return self

        def __exit__(self, *_error) -> None:
            steps.append(("quit",))

        def starttls(self, context: ssl.SSLContext) -> None:
            steps.append(("starttls", context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname))

        def login(self, user: str, password: str) -> None:
            steps.append(("login", user, password))

        def send_message(self, message) -> None:
            steps.append(("send", message["From"], message["To"], message["Subject"], message.get_content().strip()))

    monkeypatch.setattr(mail.smtplib, "SMTP", FakeServer)
    sender = "Exam <codes@example.com>"
    mail.SmtpMailer("smtp.example.com", 587, sender, user="codes", password="the-smtp-password").send(
        "asha@example.com", "A subject", "The text"
    )
    assert steps == [
        ("connect", "smtp.example.com", 587, mail.SMTP_TIMEOUT_SECONDS),
        ("starttls", True),  # the server's certificate is checked
        ("login", "codes", "the-smtp-password"),
        ("send", sender, "asha@example.com", "A subject", "The text"),
        ("quit",),
    ]
    steps.clear()
    mail.SmtpMailer("smtp.example.com", 25, sender).send("asha@example.com", "A subject", "The text")
    assert [step[0] for step in steps] == ["connect", "starttls", "send", "quit"]  # no username, no sign-in


def test_sending_never_raises_and_never_waits_long(monkeypatch):
    class Slow:
        def send(self, to: str, subject: str, text: str) -> None:
            time.sleep(0.5)

    broken = FakeMailer()
    broken.broken = True
    assert mail.deliver(broken, "asha@example.com", "A subject", "The text") is False
    assert mail.deliver(FakeMailer(), "asha@example.com", "A subject", "The text") is True
    monkeypatch.setattr(mail, "SEND_WAIT_SECONDS", 0.05)
    began = time.perf_counter()
    assert mail.deliver(Slow(), "asha@example.com", "A subject", "The text") is False
    assert time.perf_counter() - began < 0.4
