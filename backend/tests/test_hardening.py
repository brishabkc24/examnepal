"""Three holes closed: the answers to a running mock test cannot be read off another
screen, a number too large for the database is refused instead of breaking the server,
and a password can be changed and every device signed out."""

from __future__ import annotations

import copy
import json
import time

import pytest
from fastapi.testclient import TestClient

from app.billing import Pricing
from app import models
from app.server import create_app

from .conftest import ADMIN_PASSWORD, CATALOG, as_guest, card, mcq

EVERYTHING = {"track": "demo", "count": 50}
TOO_LARGE = (2**31, 2**63, 10**30)  # past a Postgres integer, past a SQLite one, past any


def paper_ids(paper: dict) -> set[int]:
    return {question["id"] for question in paper["questions"]}


def practice_ids(client: TestClient, who: dict, **params) -> set[int]:
    answer = client.get("/api/practice", params={**EVERYTHING, **params}, headers=who)
    assert answer.status_code == 200
    return {question["id"] for question in answer.json()["questions"]}


def saved_list(client: TestClient, who: dict) -> set[int]:
    return {question["id"] for question in client.get("/api/bookmarks", headers=who).json()["questions"]}


# ---------------------------------------------------------------- a running test keeps its answers


def test_practice_leaves_out_the_questions_of_a_running_test(client, guest):
    everything = practice_ids(client, guest)
    assert len(everything) == 16
    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    on_paper = paper_ids(paper)
    assert len(on_paper) == 7 and on_paper <= everything

    for mode in ("mix", "new", "mistakes", "saved"):
        assert not practice_ids(client, guest, mode=mode) & on_paper
    for subject in ("alpha", "beta"):
        assert not practice_ids(client, guest, subject=subject) & on_paper
    during = client.get("/api/practice", params=EVERYTHING, headers=guest).json()
    assert during["available"] == 9 and {q["id"] for q in during["questions"]} == everything - on_paper

    # once the paper is handed in they are ordinary questions again
    client.post(f"/api/attempts/{paper['id']}/submit", headers=guest)
    assert practice_ids(client, guest) == everything


def test_a_saved_question_on_the_paper_is_held_back_until_the_test_is_over(client, guest):
    everything = practice_ids(client, guest)
    for question_id in everything:  # saved before the test, as a person well might
        client.put(f"/api/bookmarks/{question_id}", headers=guest)
    assert saved_list(client, guest) == everything

    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    on_paper = paper_ids(paper)
    assert saved_list(client, guest) == everything - on_paper
    assert not practice_ids(client, guest, mode="saved") & on_paper

    client.post(f"/api/attempts/{paper['id']}/submit", headers=guest)
    assert saved_list(client, guest) == everything


def test_a_question_on_the_paper_cannot_be_saved_while_the_test_runs(client, guest):
    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    on_paper = sorted(paper_ids(paper))
    refused = client.put(f"/api/bookmarks/{on_paper[0]}", headers=guest)
    assert refused.status_code == 409 and "test you are sitting" in refused.json()["detail"]
    assert saved_list(client, guest) == set()
    assert client.get("/api/stats", headers=guest).json()["saved"] == 0
    # a question that is not on the paper is saved as always, and anyone else may save this one
    other = min(practice_ids(client, guest))
    assert client.put(f"/api/bookmarks/{other}", headers=guest).json() == {"saved": True}
    assert client.put(f"/api/bookmarks/{on_paper[0]}", headers=as_guest(client)).status_code == 200

    client.post(f"/api/attempts/{paper['id']}/submit", headers=guest)
    assert client.put(f"/api/bookmarks/{on_paper[0]}", headers=guest).json() == {"saved": True}
    assert on_paper[0] in saved_list(client, guest)


def test_practice_does_not_mark_an_answer_to_a_question_on_the_paper(client, guest):
    """Marking one here would show in the person's progress whether it was right."""
    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    on_paper = sorted(paper_ids(paper))
    other = min(practice_ids(client, guest))
    for option in range(4):  # one of the four is right, and nothing may say which
        guesses = [{"question_id": question_id, "chosen": option} for question_id in on_paper]
        assert client.post("/api/practice/answers", json={"answers": guesses}, headers=guest).json() == {"recorded": 0}
    stats = client.get("/api/stats", headers=guest).json()
    assert (stats["answered"], stats["correct"], stats["mistakes"]) == (0, 0, 0)
    assert all(subject["seen"] == 0 for subject in stats["subjects"])

    mixed = [{"question_id": on_paper[0], "chosen": 0}, {"question_id": other, "chosen": 0}]
    assert client.post("/api/practice/answers", json={"answers": mixed}, headers=guest).json() == {"recorded": 1}
    assert client.get("/api/stats", headers=guest).json()["answered"] == 1


def test_an_old_result_holds_back_what_is_on_the_paper_now(client, guest, admin):
    first = client.post("/api/tests/demo-test/start", headers=guest).json()
    done = client.post(f"/api/attempts/{first['id']}/submit", headers=guest).json()
    assert len(done["review"]) == 7 and done["held_back"] == 0
    assert all("answer" in question and "explanation" in question for question in done["review"])

    # Only the questions of that first paper are left in the bank, so the next paper is the same seven.
    bank = client.get("/api/admin/questions", params={"track": "demo", "kind": "mcq"}, headers=admin).json()["questions"]
    for question in bank:
        if question["id"] not in paper_ids(first):
            client.delete(f"/api/admin/questions/{question['id']}", headers=admin)
    second = client.post("/api/tests/demo-test/start", headers=guest).json()
    assert second["state"] == "running" and paper_ids(second) == paper_ids(first)

    old = client.get(f"/api/attempts/{first['id']}", headers=guest).json()
    assert old["state"] == "finished" and old["review"] == [] and old["held_back"] == 7
    assert old["score"] == done["score"]  # the result itself is all there
    listed = client.get("/api/attempts", headers=guest).json()["attempts"]
    assert all("review" not in row and "answer" not in json.dumps(row) for row in listed)

    # someone else, with nothing running, sees their own results whole
    other = as_guest(client)
    theirs = client.post("/api/tests/demo-test/start", headers=other).json()
    assert len(client.post(f"/api/attempts/{theirs['id']}/submit", headers=other).json()["review"]) == 7

    handed_in = client.post(f"/api/attempts/{second['id']}/submit", headers=guest).json()
    assert len(handed_in["review"]) == 7 and handed_in["held_back"] == 0
    assert len(client.get(f"/api/attempts/{first['id']}", headers=guest).json()["review"]) == 7


def test_cards_leave_out_anything_on_a_running_paper(client, guest):
    """A paper is drawn from multiple-choice questions, so this cannot happen today. Should a
    card ever reach a paper, the cards screen must not be the way to read its answer."""
    cards = client.get("/api/cards", params={"track": "demo", "subject": "talk"}, headers=guest).json()["cards"]
    assert len(cards) == 3
    me = client.get("/api/me", headers=guest).json()["user"]["id"]
    with client.app.state.sessions() as db:
        test = db.query(models.Test).filter(models.Test.slug == "demo-test").one()
        now = time.time()
        db.add(
            models.Attempt(
                user_id=me,
                test_id=test.id,
                started_at=now,
                deadline_at=now + 600,
                items=[{"q": cards[0]["id"], "marks": 1, "section": "Talk"}],
            )
        )
        db.commit()
    left = client.get("/api/cards", params={"track": "demo", "subject": "talk"}, headers=guest).json()["cards"]
    assert [item["id"] for item in left] == [item["id"] for item in cards[1:]]


def test_the_questions_come_back_when_the_time_is_up(client, guest, monkeypatch):
    everything = practice_ids(client, guest)
    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    assert practice_ids(client, guest) == everything - paper_ids(paper)

    real_time = time.time
    monkeypatch.setattr(time, "time", lambda: real_time() + 11 * 60)  # the ten minutes are over, nobody handed in
    assert practice_ids(client, guest) == everything
    assert client.put(f"/api/bookmarks/{min(paper_ids(paper))}", headers=guest).status_code == 200
    # and by then the sheet is closed: the answers that came back can no longer be used
    late = client.put(f"/api/attempts/{paper['id']}/answers", json={"answers": {}}, headers=guest)
    assert late.status_code == 409


@pytest.fixture
def three_tests(tmp_path):
    """The demo exam with two more tests, small enough to sit beside the first: alpha has ten
    questions and beta six, so "demo-test" (5 + 2) and "quick" (3 + 2) fit together, and
    "wide" (5 more of alpha) does not fit beside both."""
    catalog = copy.deepcopy(CATALOG)
    catalog["tracks"][0]["tests"] += [
        {
            "slug": "quick",
            "name": "Quick",
            "minutes": 5,
            "negative": 0,
            "sections": [
                {"subject": "alpha", "label": "Alpha", "count": 3, "marks": 1},
                {"subject": "beta", "label": "Beta", "count": 2, "marks": 1},
            ],
        },
        {
            "slug": "wide",
            "name": "Wide",
            "minutes": 5,
            "negative": 0,
            "sections": [{"subject": "alpha", "label": "Alpha", "count": 5, "marks": 1}],
        },
    ]
    folder = tmp_path / "three"
    (folder / "questions").mkdir(parents=True)
    (folder / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    questions = [mcq("alpha", n) for n in range(10)] + [mcq("beta", n) for n in range(6)] + [card(n) for n in range(3)]
    (folder / "questions" / "demo.json").write_text(json.dumps(questions), encoding="utf-8")
    app = create_app(
        database=f"sqlite:///{(tmp_path / 'three.db').as_posix()}",
        admin_password=ADMIN_PASSWORD,
        seed_dir=folder,
        pricing=Pricing(price=0),
    )
    with TestClient(app) as client:
        yield client


def test_two_tests_sat_at_once_share_no_question(three_tests):
    """Otherwise handing one in, and reading its marks and review, would answer the other."""
    for _ in range(4):  # by luck alone two papers would rarely miss each other four times running
        who = as_guest(three_tests)
        one = three_tests.post("/api/tests/demo-test/start", headers=who).json()
        two = three_tests.post("/api/tests/quick/start", headers=who).json()
        assert len(paper_ids(one)) == 7 and len(paper_ids(two)) == 5
        assert not paper_ids(one) & paper_ids(two)
        assert not practice_ids(three_tests, who) & (paper_ids(one) | paper_ids(two))

        # the first handed in: its whole review is shown, and none of it is on the paper still running
        result = three_tests.post(f"/api/attempts/{one['id']}/submit", headers=who).json()
        assert {question["id"] for question in result["review"]} == paper_ids(one) and result["held_back"] == 0
        assert not {question["id"] for question in result["review"]} & paper_ids(two)


def test_a_test_that_cannot_be_drawn_apart_from_a_running_one_waits(three_tests):
    who = as_guest(three_tests)
    one = three_tests.post("/api/tests/demo-test/start", headers=who).json()
    two = three_tests.post("/api/tests/quick/start", headers=who).json()
    refused = three_tests.post("/api/tests/wide/start", headers=who)  # 5 + 3 of alpha's ten are in use
    assert refused.status_code == 409 and "Finish the test you are sitting" in refused.json()["detail"]
    # carrying on with a test already open is not a new paper, and is never refused
    assert three_tests.post("/api/tests/demo-test/start", headers=who).json()["id"] == one["id"]

    three_tests.post(f"/api/attempts/{one['id']}/submit", headers=who)
    three_tests.post(f"/api/attempts/{two['id']}/submit", headers=who)
    assert three_tests.post("/api/tests/wide/start", headers=who).status_code == 200
    # somebody with nothing running was never held up
    assert three_tests.post("/api/tests/wide/start", headers=as_guest(three_tests)).status_code == 200


# ---------------------------------------------------------------- numbers too large for the database


def test_a_huge_id_in_the_address_is_refused_not_a_server_error(client, guest, admin):
    """The test client raises on a server error, so each of these answering at all is the point."""
    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    question = {"track": "demo", "question": mcq("alpha", 500)}
    for huge in TOO_LARGE + (0, -1):
        calls = [
            client.get(f"/api/attempts/{huge}", headers=guest),
            client.put(f"/api/attempts/{huge}/answers", json={"answers": {}}, headers=guest),
            client.post(f"/api/attempts/{huge}/submit", headers=guest),
            client.put(f"/api/bookmarks/{huge}", headers=guest),
            client.delete(f"/api/bookmarks/{huge}", headers=guest),
            client.put(f"/api/admin/questions/{huge}", json=question, headers=admin),
            client.delete(f"/api/admin/questions/{huge}", headers=admin),
            client.post(f"/api/admin/questions/{huge}/restore", headers=admin),
            client.post(f"/api/admin/reports/{huge}/close", headers=admin),
            client.post(f"/api/admin/requests/{huge}/approve", headers=admin),
            client.post(f"/api/admin/requests/{huge}/reject", headers=admin),
        ]
        assert [call.status_code for call in calls] == [400] * len(calls), huge
        reported = client.post(f"/api/questions/{huge}/report", json={"reason": "typo"}, headers=guest)
        assert reported.status_code == 404
    assert client.get("/api/admin/questions", params={"track": "demo", "page": 10**30}, headers=admin).status_code == 400

    # the largest number the database can hold is only a question that is not there
    last = 2**31 - 1
    assert client.get(f"/api/attempts/{last}", headers=guest).status_code == 404
    assert client.put(f"/api/bookmarks/{last}", headers=guest).status_code == 404
    assert client.delete(f"/api/bookmarks/{last}", headers=guest).status_code == 200
    assert client.delete(f"/api/admin/questions/{last}", headers=admin).status_code == 404
    # and the running test was not disturbed by any of it
    assert client.get(f"/api/attempts/{paper['id']}", headers=guest).json()["state"] == "running"


def test_a_huge_id_inside_a_request_is_refused_or_passed_over(client, guest):
    for huge in TOO_LARGE + (0, -1):
        answers = {"answers": [{"question_id": huge, "chosen": 0}]}
        assert client.post("/api/practice/answers", json=answers, headers=guest).status_code == 400, huge
    unknown = {"answers": [{"question_id": 2**31 - 1, "chosen": 0}]}
    assert client.post("/api/practice/answers", json=unknown, headers=guest).json() == {"recorded": 0}

    # An answer sheet names its questions in its keys. Whatever a key holds, only a question on the paper counts.
    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    real = str(paper["questions"][0]["id"])
    odd_keys = [str(huge) for huge in TOO_LARGE] + ["9" * 5000, "²", "٣", " 1", "-1", "1.0", "", "one"]
    sheet = {"answers": {real: 1, **{key: 1 for key in odd_keys}}, "marked": [int(real), *TOO_LARGE, -1]}
    saved = client.put(f"/api/attempts/{paper['id']}/answers", json=sheet, headers=guest)
    assert saved.status_code == 200 and saved.json()["saved"] == 1
    kept = client.get(f"/api/attempts/{paper['id']}", headers=guest).json()
    assert kept["answers"] == {real: 1} and kept["marked"] == [int(real)]
    handed_in = client.post(f"/api/attempts/{paper['id']}/submit", json=sheet, headers=guest)
    assert handed_in.status_code == 200 and handed_in.json()["correct"] + handed_in.json()["wrong"] == 1


# ---------------------------------------------------------------- changing the password, signing out everywhere

ASHA = {"email": "asha@example.com", "password": "a good password"}


def signed_up(client: TestClient) -> dict:
    made = client.post("/api/auth/signup", json={"name": "Asha", **ASHA})
    return {"Authorization": f"Bearer {made.json()['token']}"}


def logged_in(client: TestClient, password: str = ASHA["password"]) -> dict:
    signed = client.post("/api/auth/login", json={"email": ASHA["email"], "password": password})
    assert signed.status_code == 200
    return {"Authorization": f"Bearer {signed.json()['token']}"}


def is_signed_in(client: TestClient, who: dict) -> bool:
    return client.get("/api/me", headers=who).status_code == 200


def test_changing_the_password_needs_the_current_one_and_signs_out_the_other_devices(client):
    phone = signed_up(client)
    laptop, tablet = logged_in(client), logged_in(client)

    def change(current: str, password: str, who: dict = phone):
        return client.post("/api/auth/password", json={"current": current, "password": password}, headers=who)

    wrong = change("not my password", "a better password")
    assert wrong.status_code == 403 and "current password" in wrong.json()["detail"]
    assert change(ASHA["password"], "short").status_code == 400
    assert all(is_signed_in(client, who) for who in (phone, laptop, tablet))  # nothing has changed yet

    done = change(ASHA["password"], "a better password")
    assert done.status_code == 200 and done.json() == {"ok": True, "signed_out": 2}
    assert is_signed_in(client, phone)  # the device that changed it stays in
    assert not is_signed_in(client, laptop) and not is_signed_in(client, tablet)
    assert client.post("/api/auth/login", json=ASHA).status_code == 401  # the old password is dead
    assert is_signed_in(client, logged_in(client, "a better password"))


def test_changing_the_password_is_for_accounts_and_for_the_signed_in(client, guest):
    body = {"current": "anything at all", "password": "a better password"}
    assert client.post("/api/auth/password", json=body).status_code == 401
    assert client.post("/api/auth/password", json=body, headers={"Authorization": "Bearer nonsense"}).status_code == 401
    refused = client.post("/api/auth/password", json=body, headers=guest)
    assert refused.status_code == 403 and "account" in refused.json()["detail"]


def test_guessing_the_current_password_is_braked_like_a_login(client):
    phone = signed_up(client)
    guess = {"current": "not my password", "password": "a better password"}
    codes = [client.post("/api/auth/password", json=guess, headers=phone).status_code for _ in range(6)]
    assert codes == [403] * 5 + [429]
    right = {"current": ASHA["password"], "password": "a better password"}
    assert client.post("/api/auth/password", json=right, headers=phone).status_code == 429  # even the right one waits
    assert client.post("/api/auth/login", json=ASHA).status_code == 429
    assert is_signed_in(client, phone)


def test_signing_out_of_all_devices(client):
    phone = signed_up(client)
    laptop = logged_in(client)
    stranger = as_guest(client)
    assert client.post("/api/auth/logout-all").status_code == 401  # it needs a sign-in

    done = client.post("/api/auth/logout-all", headers=laptop)
    assert done.status_code == 200 and done.json() == {"ok": True, "signed_out": 2}
    assert not is_signed_in(client, phone) and not is_signed_in(client, laptop)
    assert is_signed_in(client, stranger)  # nobody else is touched
    assert is_signed_in(client, logged_in(client))  # the account and its password are as they were
