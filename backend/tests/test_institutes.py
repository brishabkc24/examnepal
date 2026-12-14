"""Institutes: the admin makes one for a coaching centre, students join its class with a
code and sit mock tests free while it lasts, and the teacher sees how the class is doing."""

from __future__ import annotations

import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.billing import Pricing
from app.board import NEPAL
from app.institutes import CODE_LETTERS, tell_apart
from app.models import Institute
from app.server import create_app

from .conftest import ADMIN_PASSWORD, as_guest
from .test_api import answer_key


@pytest.fixture
def school(tmp_path, seed_dir):
    """Mock tests as they run for real: one free test an account, then Rs 10 each."""
    app = create_app(
        database=f"sqlite:///{(tmp_path / 'school.db').as_posix()}",
        admin_password=ADMIN_PASSWORD,
        seed_dir=seed_dir,
        pricing=Pricing(free_tests=1, price=10),
        approve_accounts=False,
    )
    with TestClient(app) as client:
        yield client


@pytest.fixture
def boss(school) -> dict:
    return {"X-Admin-Token": school.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()["token"]}


def account(client: TestClient, name: str, email: str | None = None) -> dict:
    email = email or f"{name.lower()}@example.com"
    signed = client.post("/api/auth/signup", json={"name": name, "email": email, "password": "a good password"})
    assert signed.status_code == 200
    return {"Authorization": f"Bearer {signed.json()['token']}"}


def day(ahead: int) -> str:
    """The date in Nepal `ahead` days from today, as the admin page sends it."""
    return (datetime.now(NEPAL) + timedelta(days=ahead)).date().isoformat()


def open_institute(client: TestClient, boss: dict, seats: int = 2, name: str = "Bright Academy", teacher: str = "sita@example.com") -> dict:
    made = client.post(
        "/api/admin/institutes", json={"name": name, "teacher": teacher, "seats": seats, "last_day": day(30)}, headers=boss
    )
    assert made.status_code == 200, made.json()
    return made.json()["institute"]


def join(client: TestClient, who: dict, code: str):
    return client.post("/api/institute/join", json={"code": code}, headers=who)


def sit(client: TestClient, who: dict, key: dict[int, int] | None = None, right: int = 0) -> int:
    """Starts a test and hands it in with the first `right` questions answered right. Returns the status of the start."""
    paper = client.post("/api/tests/demo-test/start", headers=who)
    if paper.status_code == 200:
        sheet = {str(q["id"]): key[q["id"]] for q in paper.json()["questions"][:right]} if key else {}
        client.post(f"/api/attempts/{paper.json()['id']}/submit", json={"answers": sheet}, headers=who)
    return paper.status_code


def test_making_an_institute_needs_the_admin_and_a_teacher_with_an_account(school, boss):
    sita = account(school, "Sita")
    body = {"name": "  Bright   Academy ", "teacher": " Sita@Example.com ", "seats": 30, "last_day": day(30)}
    assert school.post("/api/admin/institutes", json=body).status_code == 401
    assert school.post("/api/admin/institutes", json=body, headers=sita).status_code == 401  # an account is not the admin
    assert school.get("/api/admin/institutes").status_code == 401
    nobody = school.post("/api/admin/institutes", json={**body, "teacher": "nobody@example.com"}, headers=boss)
    assert nobody.status_code == 404 and "no account" in nobody.json()["detail"]
    for wrong in ({"seats": 0}, {"seats": 100000}, {"last_day": day(-1)}, {"last_day": "soon"}, {"name": "  "}, {"teacher": "sita"}):
        assert school.post("/api/admin/institutes", json={**body, **wrong}, headers=boss).status_code == 400, wrong

    made = school.post("/api/admin/institutes", json=body, headers=boss)
    assert made.status_code == 200
    institute = made.json()["institute"]
    assert institute == {**institute, "name": "Bright Academy", "seats": 30, "used": 0, "last_day": day(30), "ended": False}
    assert institute["teacher"] == {"name": "Sita", "email": "sita@example.com"}
    first, hyphen, second = institute["code"].partition("-")
    assert len(first) == len(second) == 4 and hyphen and set(first + second) <= set(CODE_LETTERS)
    assert not set("BILOSZ01258") & set(CODE_LETTERS)  # nothing that can be read as something else

    listed = school.get("/api/admin/institutes", headers=boss).json()
    assert listed["total"] == 1 and [row["id"] for row in listed["institutes"]] == [institute["id"]]


def test_the_admin_changes_the_seats_and_the_last_day_and_closes_an_institute(school, boss):
    account(school, "Sita")
    asha, bina = account(school, "Asha"), account(school, "Bina")
    institute = open_institute(school, boss, seats=2)
    address = f"/api/admin/institutes/{institute['id']}"
    assert join(school, asha, institute["code"]).status_code == 200
    assert join(school, bina, institute["code"]).status_code == 200

    assert school.patch(address, json={"seats": 5}).status_code == 401
    assert school.patch("/api/admin/institutes/999", json={"seats": 5}, headers=boss).status_code == 404
    assert school.patch(f"/api/admin/institutes/{2**31}", json={"seats": 5}, headers=boss).status_code == 400
    assert school.patch(address, json={"last_day": day(-3)}, headers=boss).status_code == 400
    changed = school.patch(address, json={"seats": 5, "last_day": day(60)}, headers=boss).json()["institute"]
    assert (changed["seats"], changed["used"], changed["last_day"], changed["code"]) == (5, 2, day(60), institute["code"])
    # the seats cannot go below the students already in the class
    fewer = school.patch(address, json={"seats": 1}, headers=boss)
    assert fewer.status_code == 409 and "2 students" in fewer.json()["detail"]
    assert school.patch(address, json={"seats": 2}, headers=boss).json()["institute"]["seats"] == 2

    assert school.post(f"{address}/close").status_code == 401
    closed = school.post(f"{address}/close", headers=boss).json()["institute"]
    assert closed["ended"] is True and closed["used"] == 2 and closed["last_day"] == day(0)
    assert school.get("/api/billing", headers=asha).json()["unlimited"] is False
    # a later last day opens it again
    opened = school.patch(address, json={"last_day": day(10)}, headers=boss).json()["institute"]
    assert opened["ended"] is False
    assert school.get("/api/billing", headers=asha).json()["unlimited"] is True


def test_joining_a_class_with_its_code(school, boss):
    account(school, "Sita")
    asha, bina, chandra, guest = account(school, "Asha"), account(school, "Bina"), account(school, "Chandra"), as_guest(school)
    bright = open_institute(school, boss, seats=2)
    code = bright["code"]
    assert school.get("/api/institute", headers=asha).json() == {"member": None, "teaching": []}

    wrong = join(school, asha, "AAAA-AAAA")
    assert wrong.status_code == 404 and "No class has this code" in wrong.json()["detail"]
    assert join(school, asha, "").status_code == 404
    assert school.post("/api/institute/join", json={"code": code}).status_code == 401
    refused = join(school, guest, code)
    assert refused.status_code == 403 and "account" in refused.json()["detail"]

    # the code is taken as people type it: small letters, spaces, no hyphen
    joined = join(school, asha, f"  {code.replace('-', ' ').lower()} ")
    assert joined.status_code == 200 and joined.json()["left"] is None
    seat = joined.json()["member"]
    assert (seat["name"], seat["teacher"], seat["ended"]) == ("Bright Academy", "Sita", False)
    assert school.get("/api/institute", headers=asha).json()["member"]["name"] == "Bright Academy"

    # twice is once: no second seat is taken
    assert join(school, asha, code).status_code == 200
    assert school.get("/api/admin/institutes", headers=boss).json()["institutes"][0]["used"] == 1

    assert join(school, bina, code).status_code == 200
    full = join(school, chandra, code)
    assert full.status_code == 409 and "full" in full.json()["detail"] and "2 seats" in full.json()["detail"]
    assert school.get("/api/institute", headers=chandra).json()["member"] is None

    # leaving frees the seat for someone else
    assert school.post("/api/institute/leave", headers=bina).json() == {"left": "Bright Academy"}
    assert school.post("/api/institute/leave", headers=bina).json() == {"left": None}
    assert school.get("/api/billing", headers=bina).json()["unlimited"] is False
    assert join(school, chandra, code).status_code == 200

    # a student is in one class at a time: another class's code moves them there
    other = open_institute(school, boss, seats=1, name="Summit Classes")
    moved = join(school, asha, other["code"])
    assert moved.status_code == 200 and moved.json()["left"] == "Bright Academy" and moved.json()["member"]["name"] == "Summit Classes"
    used = {row["name"]: row["used"] for row in school.get("/api/admin/institutes", headers=boss).json()["institutes"]}
    assert used == {"Bright Academy": 1, "Summit Classes": 1}
    # a move that cannot be made leaves them where they were
    assert join(school, chandra, other["code"]).status_code == 409
    assert school.get("/api/institute", headers=chandra).json()["member"]["name"] == "Bright Academy"

    # nobody can join a class that has ended
    school.post(f"/api/admin/institutes/{other['id']}/close", headers=boss)
    ended = join(school, bina, other["code"])
    assert ended.status_code == 409 and "ended" in ended.json()["detail"]
    assert school.get("/api/institute", headers=asha).json()["member"]["ended"] is True


def test_a_member_sits_every_test_free_until_the_institute_ends_or_they_are_taken_out(school, boss):
    sita = account(school, "Sita")
    asha, bina = account(school, "Asha"), account(school, "Bina")
    institute = open_institute(school, boss, seats=5)
    assert sit(school, asha) == 200  # her one free test
    assert school.post("/api/tests/demo-test/start", headers=asha).status_code == 402

    assert join(school, asha, institute["code"]).status_code == 200
    terms = school.get("/api/billing", headers=asha).json()
    assert terms == {**terms, "unlimited": True, "institute": "Bright Academy", "can_start": True, "credits": 0, "free_left": 0}
    for _ in range(4):
        assert sit(school, asha) == 200
    assert school.get("/api/billing", headers=asha).json()["credits"] == 0  # nothing was taken or owed
    # it is hers alone: someone outside the class pays as before, and so does the teacher
    assert sit(school, bina) == 200
    terms = school.get("/api/billing", headers=bina).json()
    assert terms["unlimited"] is False and terms["institute"] is None and terms["can_start"] is False
    assert school.get("/api/billing", headers=sita).json()["unlimited"] is False
    assert school.get("/api/admin/overview", headers=boss).json()["billing"]["paid_used"] == 0

    # the last day passes
    with school.app.state.sessions() as db:
        db.execute(update(Institute).values(ends_at=time.time() - 1))
        db.commit()
    terms = school.get("/api/billing", headers=asha).json()
    assert terms["unlimited"] is False and terms["institute"] is None
    assert school.post("/api/tests/demo-test/start", headers=asha).status_code == 402

    # the admin gives it more time, then the teacher takes her out of the class
    school.patch(f"/api/admin/institutes/{institute['id']}", json={"last_day": day(7)}, headers=boss)
    assert sit(school, asha) == 200
    view = school.get(f"/api/institute/{institute['id']}", headers=sita).json()
    removed = school.delete(f"/api/institute/{institute['id']}/students/{view['students'][0]['id']}", headers=sita)
    assert removed.status_code == 200 and removed.json() == {"removed": "Asha", "used": 0}
    assert school.get("/api/billing", headers=asha).json()["unlimited"] is False
    assert school.post("/api/tests/demo-test/start", headers=asha).status_code == 402
    assert school.get("/api/institute", headers=asha).json()["member"] is None


def test_the_teacher_sees_how_the_class_is_doing_and_nobody_else_does(school, boss):
    key = answer_key(school, boss)
    sita, hari = account(school, "Sita"), account(school, "Hari")
    asha, bina, outsider = account(school, "Asha"), account(school, "Bina"), account(school, "Chandra")
    institute = open_institute(school, boss, seats=3)
    for student in (asha, bina):
        assert join(school, student, institute["code"]).status_code == 200
    assert sit(school, asha, key, 7) == 200  # 9 of 9
    assert sit(school, asha, key, 3) == 200  # 3 of 9
    assert school.post("/api/tests/demo-test/start", headers=asha).status_code == 200  # left open: not counted
    assert sit(school, outsider, key, 7) == 200  # not in the class

    address = f"/api/institute/{institute['id']}"
    teaching = school.get("/api/institute", headers=sita).json()["teaching"]
    assert [(row["id"], row["name"], row["seats"], row["used"], row["ended"]) for row in teaching] == [
        (institute["id"], "Bright Academy", 3, 2, False)
    ]
    view = school.get(address, headers=sita).json()
    assert view["institute"] == {**view["institute"], "name": "Bright Academy", "seats": 3, "used": 2, "code": institute["code"]}
    first, second = view["students"]
    assert (first["name"], first["tests"], first["best"], first["average"]) == ("Asha", 2, 100.0, 66.7)
    assert (second["name"], second["tests"], second["best"], second["average"]) == ("Bina", 0, None, None)
    assert first["last_active"] > 0 and first["hint"] is None
    assert "email" not in first and "example.com" not in str(view)  # no student's email goes to the teacher

    one = school.get(f"{address}/students/{first['id']}", headers=sita).json()
    assert one["student"] == {"id": first["id"], "name": "Asha"}
    assert [(row["test"], row["exam"], row["score"], row["max"], row["percent"]) for row in one["tests"]] == [
        ("Demo Test", "Demo Exam", 3, 9, 33.3),
        ("Demo Test", "Demo Exam", 9, 9, 100.0),
    ]
    assert one["tests"][0]["at"] >= one["tests"][1]["at"]

    # only the teacher of this class opens it: not a student, not another teacher, not a guest
    school.post("/api/admin/institutes", json={"name": "Summit Classes", "teacher": "hari@example.com", "seats": 3, "last_day": day(30)}, headers=boss)
    for other in (asha, outsider, hari, as_guest(school)):
        assert school.get(address, headers=other).status_code == 404
        assert school.get(f"{address}/students/{first['id']}", headers=other).status_code == 404
        assert school.delete(f"{address}/students/{first['id']}", headers=other).status_code == 404
    assert school.get(address).status_code == 401
    assert school.get("/api/institute/999", headers=sita).status_code == 404
    assert school.get(f"/api/institute/{2**31}", headers=sita).status_code == 400
    # and the teacher sees only the students of the class
    outside = school.get("/api/me", headers=outsider).json()["user"]["id"]
    assert school.get(f"{address}/students/{outside}", headers=sita).status_code == 404
    assert school.delete(f"{address}/students/{outside}", headers=sita).status_code == 404
    assert school.get(address, headers=sita).json()["institute"]["used"] == 2


def test_two_students_with_one_name_are_told_apart_by_the_start_of_their_email(school, boss):
    sita = account(school, "Sita")
    institute = open_institute(school, boss, seats=3)
    for name, email in (("Asha", "asha@example.com"), ("Asha", "anita@example.com"), ("Bina", "bina@example.com")):
        assert join(school, account(school, name, email), institute["code"]).status_code == 200
    students = school.get(f"/api/institute/{institute['id']}", headers=sita).json()["students"]
    assert [(row["name"], row["hint"]) for row in students] == [
        ("Asha", "as...@example.com"),
        ("Asha", "an...@example.com"),
        ("Bina", None),
    ]
    assert tell_apart(["ram1@a.com", "ram2@a.com"]) == ["ram1@a.com", "ram2@a.com"]
    assert tell_apart(["ram@a.com", "ram@b.com"]) == ["r...@a.com", "r...@b.com"]


def test_a_new_code_makes_the_old_one_stop_working(school, boss):
    sita = account(school, "Sita")
    asha, bina, chandra = account(school, "Asha"), account(school, "Bina"), account(school, "Chandra")
    institute = open_institute(school, boss, seats=3)
    old = institute["code"]
    address = f"/api/institute/{institute['id']}"
    assert join(school, asha, old).status_code == 200

    assert school.post(f"{address}/code", headers=asha).status_code == 404  # only the teacher and the admin
    assert school.post(f"{address}/code").status_code == 401
    new = school.post(f"{address}/code", headers=sita).json()["code"]
    assert new != old and school.get(address, headers=sita).json()["institute"]["code"] == new
    assert join(school, bina, old).status_code == 404
    assert join(school, bina, new).status_code == 200
    # the students already in the class stay in it
    assert school.get("/api/billing", headers=asha).json()["institute"] == "Bright Academy"

    assert school.post(f"/api/admin/institutes/{institute['id']}/code").status_code == 401
    newest = school.post(f"/api/admin/institutes/{institute['id']}/code", headers=boss).json()["institute"]["code"]
    assert newest not in (old, new)
    assert join(school, chandra, new).status_code == 404
    assert join(school, chandra, newest).status_code == 200
    assert school.get(address, headers=sita).json()["institute"]["used"] == 3


def test_typing_codes_over_and_over_is_stopped(school):
    asha = account(school, "Asha")
    answers = [join(school, asha, "AAAA-AAAA").status_code for _ in range(21)]
    assert answers == [404] * 20 + [429]
