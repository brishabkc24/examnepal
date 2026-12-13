from __future__ import annotations

import json

from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from app.routes_tests import mark
from app.billing import Pricing
from app.catalog import exams_of_file, exams_sharing
from app.server import create_app

from .conftest import as_guest, mcq


def answer_key(client, admin) -> dict[int, int]:
    """The right option of every question, read through the admin API."""
    key = {}
    page = 1
    while True:
        data = client.get("/api/admin/questions", params={"track": "demo", "kind": "mcq", "page": page}, headers=admin)
        body = data.json()
        key.update({q["id"]: q["answer"] for q in body["questions"]})
        if page >= body["pages"]:
            return key
        page += 1


# ---------------------------------------------------------------- accounts


def test_health_counts_the_questions(client):
    assert client.get("/api/health").json() == {"ok": True, "questions": 19}


def test_study_needs_a_sign_in(client):
    assert client.get("/api/practice", params={"track": "demo"}).status_code == 401
    assert client.get("/api/stats", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_a_guest_who_signs_up_keeps_their_progress(client, guest):
    me = client.get("/api/me", headers=guest).json()["user"]
    assert me["guest"] is True and me["email"] is None
    question = client.get("/api/practice", params={"track": "demo", "count": 1}, headers=guest).json()["questions"][0]
    client.post(
        "/api/practice/answers",
        json={"answers": [{"question_id": question["id"], "chosen": question["answer"]}]},
        headers=guest,
    )

    signed = client.post(
        "/api/auth/signup", json={"name": " Asha  Rai ", "email": "Asha@Example.com", "password": "correct-horse"}, headers=guest
    )
    assert signed.status_code == 200
    user = signed.json()["user"]
    assert user == {"id": me["id"], "name": "Asha Rai", "email": "asha@example.com", "guest": False, "track": None}
    assert client.get("/api/stats", headers=guest).json()["answered"] == 1  # the same token still works


def test_sign_up_rules(client):
    def signup(**changes):
        body = {"name": "Asha", "email": "asha@example.com", "password": "correct-horse", **changes}
        return client.post("/api/auth/signup", json=body)

    assert signup(password="short").status_code == 400
    assert signup(email="not-an-email").status_code == 400
    assert signup(name="   ").status_code == 400
    assert signup().status_code == 200
    again = signup()
    assert again.status_code == 409 and "already" in again.json()["detail"]


def test_login_logout_and_the_brake_on_guessing(client):
    client.post("/api/auth/signup", json={"name": "Asha", "email": "asha@example.com", "password": "correct-horse"})
    wrong = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "wrong-password"})
    assert wrong.status_code == 401
    nobody = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
    assert nobody.status_code == 401 and nobody.json() == wrong.json()

    good = client.post("/api/auth/login", json={"email": "ASHA@example.com", "password": "correct-horse"})
    assert good.status_code == 200
    headers = {"Authorization": f"Bearer {good.json()['token']}"}
    assert client.get("/api/me", headers=headers).json()["user"]["name"] == "Asha"
    client.post("/api/auth/logout", headers=headers)
    assert client.get("/api/me", headers=headers).status_code == 401

    for _ in range(5):
        client.post("/api/auth/login", json={"email": "asha@example.com", "password": "wrong-password"})
    locked = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "correct-horse"})
    assert locked.status_code == 429


def test_logging_in_on_a_new_phone_brings_the_guest_work_along(client):
    client.post("/api/auth/signup", json={"name": "Asha", "email": "asha@example.com", "password": "correct-horse"})
    guest = as_guest(client)
    question = client.get("/api/practice", params={"track": "demo", "count": 1}, headers=guest).json()["questions"][0]
    client.post("/api/practice/answers", json={"answers": [{"question_id": question["id"], "chosen": 0}]}, headers=guest)
    client.put(f"/api/bookmarks/{question['id']}", headers=guest)

    login = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "correct-horse"}, headers=guest)
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    stats = client.get("/api/stats", headers=headers).json()
    assert stats["answered"] == 1 and stats["saved"] == 1
    assert client.get("/api/me", headers=guest).status_code == 401  # the guest is gone


def test_profile_can_be_changed(client, guest):
    changed = client.patch("/api/me", json={"name": "Bikash", "track": "demo"}, headers=guest)
    assert changed.json()["user"]["name"] == "Bikash" and changed.json()["user"]["track"] == "demo"
    assert client.patch("/api/me", json={"track": "nope"}, headers=guest).status_code == 400
    assert client.get("/api/me", headers=guest).json()["user"]["track"] == "demo"


# ---------------------------------------------------------------- the catalog and practice


def test_tracks_list_subjects_topics_and_ready_tests(client):
    track = client.get("/api/tracks").json()["tracks"][0]
    assert track["slug"] == "demo"
    alpha, beta, talk = track["subjects"]
    assert (alpha["mcq"], beta["mcq"], talk["mcq"], talk["qa"]) == (10, 6, 0, 3)
    assert alpha["topics"] == [{"name": "Even", "count": 5}, {"name": "Odd", "count": 5}]
    assert [test["slug"] for test in track["tests"]] == ["demo-test"]  # "too-big" has too few questions
    test = track["tests"][0]
    assert (test["questions"], test["marks"], test["minutes"], test["negative"]) == (7, 9, 10, 0.25)
    assert test["sections"] == [
        {"label": "Alpha", "questions": 5, "marks": 7},
        {"label": "Beta", "questions": 2, "marks": 2},
    ]


def test_practice_gives_unseen_questions_first_and_keeps_mistakes(client, guest):
    first = client.get("/api/practice", params={"track": "demo", "subject": "beta", "count": 4}, headers=guest).json()
    assert first["available"] == 6 and len(first["questions"]) == 4
    assert all("answer" in q and "explanation" in q for q in first["questions"])

    answers = [
        {"question_id": q["id"], "chosen": q["answer"] if n < 2 else (q["answer"] + 1) % 4}
        for n, q in enumerate(first["questions"])
    ]
    assert client.post("/api/practice/answers", json={"answers": answers}, headers=guest).json() == {"recorded": 4}

    seen = {q["id"] for q in first["questions"]}
    new = client.get(
        "/api/practice", params={"track": "demo", "subject": "beta", "count": 4, "mode": "new"}, headers=guest
    ).json()["questions"]
    assert len(new) == 2 and not seen & {q["id"] for q in new}

    mixed = client.get("/api/practice", params={"track": "demo", "subject": "beta", "count": 4}, headers=guest).json()
    assert {q["id"] for q in new} <= {q["id"] for q in mixed["questions"]}  # the unseen two come first

    wrong_ids = {a["question_id"] for a in answers[2:]}
    mistakes = client.get(
        "/api/practice", params={"track": "demo", "mode": "mistakes", "count": 10}, headers=guest
    ).json()["questions"]
    assert {q["id"] for q in mistakes} == wrong_ids

    # Getting one right at the next try takes it off the mistakes list.
    fixed = mistakes[0]
    client.post(
        "/api/practice/answers", json={"answers": [{"question_id": fixed["id"], "chosen": fixed["answer"]}]}, headers=guest
    )
    stats = client.get("/api/stats", headers=guest).json()
    assert (stats["answered"], stats["correct"], stats["mistakes"]) == (5, 3, 1)
    assert stats["streak"] == 1 and stats["studied_today"] is True and stats["today"] == 5
    beta = next(s for s in stats["subjects"] if s["subject"] == "beta")
    assert (beta["total"], beta["seen"], beta["right"]) == (6, 4, 3)
    assert len(stats["days"]) == 14 and stats["days"][-1]["answered"] == 5


def test_practice_by_topic_and_unknown_exam(client, guest):
    odd = client.get(
        "/api/practice", params={"track": "demo", "subject": "alpha", "topic": "Odd", "count": 50}, headers=guest
    ).json()
    assert odd["available"] == 5 and {q["topic"] for q in odd["questions"]} == {"Odd"}
    assert client.get("/api/practice", params={"track": "nope"}, headers=guest).status_code == 404
    assert client.get("/api/practice", params={"track": "demo", "subject": "nope"}, headers=guest).status_code == 404
    assert client.get("/api/practice", params={"track": "demo", "count": 500}, headers=guest).status_code == 400


def test_saved_questions(client, guest):
    question = client.get("/api/practice", params={"track": "demo", "count": 1}, headers=guest).json()["questions"][0]
    assert question["saved"] is False
    assert client.put(f"/api/bookmarks/{question['id']}", headers=guest).json() == {"saved": True}
    client.put(f"/api/bookmarks/{question['id']}", headers=guest)  # twice is fine
    saved = client.get("/api/bookmarks", headers=guest).json()["questions"]
    assert [q["id"] for q in saved] == [question["id"]]
    assert saved[0]["track"] == "Demo Exam" and saved[0]["saved"] is True
    only_saved = client.get("/api/practice", params={"track": "demo", "mode": "saved"}, headers=guest).json()
    assert [q["id"] for q in only_saved["questions"]] == [question["id"]]
    assert client.put("/api/bookmarks/99999", headers=guest).status_code == 404
    client.delete(f"/api/bookmarks/{question['id']}", headers=guest)
    assert client.get("/api/bookmarks", headers=guest).json()["questions"] == []


def test_interview_cards_put_the_unknown_first(client, guest):
    cards = client.get("/api/cards", params={"track": "demo", "subject": "talk"}, headers=guest).json()["cards"]
    assert len(cards) == 3 and all(card["known"] is None and card["explanation"] for card in cards)
    client.post("/api/practice/answers", json={"answers": [{"question_id": cards[0]["id"], "knew": True}]}, headers=guest)
    again = client.get("/api/cards", params={"track": "demo", "subject": "talk"}, headers=guest).json()["cards"]
    assert again[-1]["id"] == cards[0]["id"] and again[-1]["known"] is True


# ---------------------------------------------------------------- mock tests


def test_marking_with_negative_marks():
    items = [
        {"q": 1, "marks": 1, "section": "A"},
        {"q": 2, "marks": 2, "section": "A"},
        {"q": 3, "marks": 2, "section": "B"},
        {"q": 4, "marks": 1, "section": "B"},
    ]
    result = mark(items, {"1": 0, "2": 3, "3": 1}, {1: 0, 2: 1, 3: 1, 4: 2}, negative=0.1)
    assert (result["score"], result["max"]) == (2.8, 6)
    assert (result["correct"], result["wrong"], result["skipped"]) == (2, 1, 1)
    assert result["sections"] == [
        {"label": "A", "score": 0.8, "max": 3, "correct": 1, "wrong": 1, "skipped": 0},
        {"label": "B", "score": 2, "max": 3, "correct": 1, "wrong": 0, "skipped": 1},
    ]


def test_a_whole_mock_test(client, guest, admin):
    key = answer_key(client, admin)
    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    assert paper["state"] == "running" and 590 <= paper["seconds_left"] <= 600
    questions = paper["questions"]
    assert len(questions) == 7 and len({q["id"] for q in questions}) == 7
    assert [q["section"] for q in questions] == ["Alpha"] * 5 + ["Beta"] * 2
    assert [q["marks"] for q in questions] == [1, 1, 1, 2, 2, 1, 1]
    assert all("answer" not in q and "explanation" not in q for q in questions)  # no answers while it runs

    # Starting again carries on with the same sitting.
    assert client.post("/api/tests/demo-test/start", headers=guest).json()["id"] == paper["id"]

    # Right, wrong, blank; right, wrong; right, blank.
    plan = ["right", "wrong", "blank", "right", "wrong", "right", "blank"]
    sheet = {}
    for question, what in zip(questions, plan):
        if what == "right":
            sheet[str(question["id"])] = key[question["id"]]
        elif what == "wrong":
            sheet[str(question["id"])] = (key[question["id"]] + 1) % 4
    saved = client.put(
        f"/api/attempts/{paper['id']}/answers",
        json={"answers": {**sheet, "424242": 1}, "marked": [questions[2]["id"], 424242]},
        headers=guest,
    )
    assert saved.json()["saved"] == 5
    resumed = client.get(f"/api/attempts/{paper['id']}", headers=guest).json()
    assert resumed["answers"] == sheet and resumed["marked"] == [questions[2]["id"]]

    result = client.post(f"/api/attempts/{paper['id']}/submit", headers=guest).json()
    # 1 - 0.25 + 0 + 2 - 0.5 + 1 + 0 = 3.25 out of 9
    assert result["state"] == "finished" and (result["score"], result["max"]) == (3.25, 9)
    assert (result["correct"], result["wrong"], result["skipped"]) == (3, 2, 2)
    assert result["sections"] == [
        {"label": "Alpha", "score": 2.25, "max": 7, "correct": 2, "wrong": 2, "skipped": 1},
        {"label": "Beta", "score": 1, "max": 2, "correct": 1, "wrong": 0, "skipped": 1},
    ]
    assert (result["rank"], result["sittings"]) == (1, 1)
    assert [r["chosen"] for r in result["review"]] == [sheet.get(str(q["id"])) for q in questions]
    assert all(r["answer"] == key[r["id"]] for r in result["review"])

    # Submitting twice changes nothing, and the sheet is closed.
    assert client.post(f"/api/attempts/{paper['id']}/submit", headers=guest).json()["score"] == 3.25
    assert client.put(f"/api/attempts/{paper['id']}/answers", json={"answers": {}}, headers=guest).status_code == 409

    stats = client.get("/api/stats", headers=guest).json()
    assert (stats["answered"], stats["correct"], stats["tests"], stats["mistakes"]) == (5, 3, 1, 2)
    history = client.get("/api/attempts", headers=guest).json()["attempts"]
    assert len(history) == 1 and history[0]["state"] == "finished" and history[0]["score"] == 3.25

    # A new sitting draws a new paper.
    assert client.post("/api/tests/demo-test/start", headers=guest).json()["id"] != paper["id"]


def test_a_test_nobody_else_may_open_and_bad_answers(client, guest):
    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    other = as_guest(client)
    assert client.get(f"/api/attempts/{paper['id']}", headers=other).status_code == 404
    assert client.post(f"/api/attempts/{paper['id']}/submit", headers=other).status_code == 404
    bad = client.put(
        f"/api/attempts/{paper['id']}/answers", json={"answers": {str(paper["questions"][0]["id"]): 7}}, headers=guest
    )
    assert bad.status_code == 400
    assert client.post("/api/tests/too-big/start", headers=guest).status_code == 409
    assert client.post("/api/tests/nope/start", headers=guest).status_code == 404


def test_time_running_out_marks_what_was_saved(client, guest, admin, monkeypatch):
    import app.routes_tests as routes_tests

    key = answer_key(client, admin)
    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    first = paper["questions"][0]
    client.put(
        f"/api/attempts/{paper['id']}/answers", json={"answers": {str(first["id"]): key[first["id"]]}}, headers=guest
    )

    real_time = routes_tests.time.time
    monkeypatch.setattr(routes_tests.time, "time", lambda: real_time() + 11 * 60)
    late = client.put(f"/api/attempts/{paper['id']}/answers", json={"answers": {}}, headers=guest)
    assert late.status_code == 409
    result = client.get(f"/api/attempts/{paper['id']}", headers=guest).json()
    assert result["state"] == "finished" and (result["score"], result["correct"], result["skipped"]) == (1, 1, 6)
    assert result["seconds_used"] == 600


def test_leaderboard_ranks_best_scores(client, admin):
    key = answer_key(client, admin)

    def sit(headers, right: int) -> float:
        paper = client.post("/api/tests/demo-test/start", headers=headers).json()
        sheet = {str(q["id"]): key[q["id"]] for q in paper["questions"][:right]}
        return client.post(f"/api/attempts/{paper['id']}/submit", json={"answers": sheet}, headers=headers).json()["score"]

    signed = client.post("/api/auth/signup", json={"name": "Asha", "email": "asha@example.com", "password": "correct-horse"})
    asha = {"Authorization": f"Bearer {signed.json()['token']}"}
    guest = as_guest(client)
    assert sit(asha, 2) == 2
    assert sit(asha, 7) == 9  # her best counts
    assert sit(guest, 3) == 3

    board = client.get("/api/tests/demo-test/leaderboard", headers=guest).json()
    assert board["people"] == 2 and board["max"] == 9
    assert board["top"] == [
        {"rank": 1, "name": "Asha", "score": 9, "you": False},
        {"rank": 2, "name": "Guest", "score": 3, "you": True},
    ]
    assert board["you"] == {"score": 3, "rank": 2}
    assert client.get("/api/tests/demo-test/leaderboard", headers=as_guest(client)).json()["you"] is None


# ---------------------------------------------------------------- the admin


def test_admin_is_off_without_a_password(tmp_path, seed_dir):
    app = create_app(database=f"sqlite:///{(tmp_path / 'off.db').as_posix()}", admin_password="short", seed_dir=seed_dir)
    with TestClient(app) as client:
        assert client.get("/api/admin/status").json() == {"enabled": False, "username": False}
        assert client.post("/api/admin/login", json={"password": "short"}).status_code == 404
        assert client.get("/api/admin/overview").status_code == 404


def test_admin_sign_in_and_overview(client, admin, guest):
    assert client.get("/api/admin/status").json() == {"enabled": True, "username": False}
    assert client.get("/api/admin/overview").status_code == 401
    assert client.get("/api/admin/overview", headers={"X-Admin-Token": "1.bad"}).status_code == 401
    assert client.post("/api/admin/login", json={"password": "not-the-password"}).status_code == 401

    overview = client.get("/api/admin/overview", headers=admin).json()
    assert overview["people"]["total"] == 1 and overview["people"]["accounts"] == 0
    track = overview["tracks"][0]
    assert [(s["slug"], s["mcq"], s["qa"]) for s in track["subjects"]] == [("alpha", 10, 0), ("beta", 6, 0), ("talk", 0, 3)]
    assert track["tests"] == [
        {"slug": "demo-test", "name": "Demo Test", "ready": True, "short": []},
        {"slug": "too-big", "name": "Too Big", "ready": False, "short": [{"subject": "Beta", "have": 6, "need": 50}]},
    ]


def test_admin_adds_fixes_hides_and_finds_questions(client, admin):
    new = mcq("beta", 100)
    assert client.post("/api/admin/questions", json={"track": "demo", "question": new}, headers=admin).status_code == 200
    assert client.post("/api/admin/questions", json={"track": "demo", "question": new}, headers=admin).status_code == 409
    broken = {**new, "text": "Another?", "options": ["a", "b", "c"]}
    bad = client.post("/api/admin/questions", json={"track": "demo", "question": broken}, headers=admin)
    assert bad.status_code == 400 and "four options" in bad.json()["detail"]

    found = client.get("/api/admin/questions", params={"track": "demo", "q": "question 100"}, headers=admin).json()
    assert found["total"] == 1
    question = found["questions"][0]
    assert question["subject"] == "beta" and question["active"] is True

    edited = {**new, "text": "Which is 100% right_?", "answer": 3, "subject": "alpha"}
    changed = client.put(f"/api/admin/questions/{question['id']}", json={"track": "demo", "question": edited}, headers=admin)
    assert changed.json()["question"]["answer"] == 3 and changed.json()["question"]["subject"] == "alpha"
    assert client.get("/api/admin/questions", params={"track": "demo", "q": "100% right_"}, headers=admin).json()["total"] == 1
    assert client.get("/api/admin/questions", params={"track": "demo", "q": "100_ right"}, headers=admin).json()["total"] == 0

    assert client.get("/api/health").json()["questions"] == 20
    client.delete(f"/api/admin/questions/{question['id']}", headers=admin)
    assert client.get("/api/health").json()["questions"] == 19
    hidden = client.get("/api/admin/questions", params={"track": "demo", "show": "hidden"}, headers=admin).json()
    assert [q["id"] for q in hidden["questions"]] == [question["id"]]
    client.post(f"/api/admin/questions/{question['id']}/restore", headers=admin)
    assert client.get("/api/health").json()["questions"] == 20

    listing = client.get("/api/admin/questions", params={"track": "demo", "show": "all"}, headers=admin).json()
    assert (listing["total"], listing["pages"], len(listing["questions"])) == (20, 1, 20)


def test_admin_import_is_all_or_nothing(client, admin):
    good = [mcq("alpha", 200), mcq("beta", 201)]
    mixed = good + [{**mcq("alpha", 202), "answer": 9}, {**mcq("gamma", 203)}]
    refused = client.post("/api/admin/import", json={"track": "demo", "questions": mixed}, headers=admin).json()
    assert refused["added"] == 0 and refused["problems"] == 2
    assert [e["number"] for e in refused["errors"]] == [3, 4]
    assert client.get("/api/health").json()["questions"] == 19

    done = client.post("/api/admin/import", json={"track": "demo", "questions": good + [mcq("alpha", 0)]}, headers=admin)
    assert done.json() == {"added": 2, "duplicates": 1, "errors": [], "problems": 0}
    assert client.get("/api/health").json()["questions"] == 21


# ---------------------------------------------------------------- what ships with the app


def test_the_shipped_catalog_and_questions_load(tmp_path):
    """Every question file in backend/seed passes the same checks as the admin page,
    and every mock test in the catalog can draw its paper."""
    app = create_app(database=f"sqlite:///{(tmp_path / 'shipped.db').as_posix()}", admin_password="a-long-admin-password")
    with TestClient(app) as client:
        token = client.post("/api/admin/login", json={"password": "a-long-admin-password"}).json()["token"]
        overview = client.get("/api/admin/overview", headers={"X-Admin-Token": token}).json()
        assert [track["slug"] for track in overview["tracks"]] == ["ioe", "cee", "nursing", "loksewa", "interview"]
        folder = Path(__file__).resolve().parent.parent / "seed" / "questions"
        sharing = exams_sharing()  # BSc Nursing draws on CEE's files
        files = {exam for file in folder.glob("*.json") for exam in exams_of_file(file.name, sharing)}
        assert "nursing" in files
        for track in overview["tracks"]:
            if track["slug"] not in files:
                continue  # that exam's questions are not written yet
            assert sum(s["mcq"] + s["qa"] for s in track["subjects"]) > 0
            not_ready = [test["slug"] for test in track["tests"] if not test["ready"] and not test["slug"].endswith("-full")]
            assert not not_ready, f"not enough questions for {not_ready}"


def test_later_batches_and_files_shared_by_two_exams(tmp_path):
    """<exam>.<anything>.json adds to an exam; <exam>+<exam>.<anything>.json adds to both."""
    import json

    seed = tmp_path / "seed"
    (seed / "questions").mkdir(parents=True)
    subjects = [{"slug": "alpha", "name": "Alpha"}]
    catalog = {"tracks": [{"slug": "one", "name": "One", "subjects": subjects}, {"slug": "two", "name": "Two", "subjects": subjects}]}
    (seed / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    (seed / "questions" / "one.json").write_text(json.dumps([mcq("alpha", 1)]), encoding="utf-8")
    (seed / "questions" / "one.batch-2.json").write_text(json.dumps([mcq("alpha", 2), mcq("alpha", 1)]), encoding="utf-8")
    (seed / "questions" / "one+two.shared.json").write_text(json.dumps([mcq("alpha", 3), mcq("alpha", 4)]), encoding="utf-8")

    app = create_app(database=f"sqlite:///{(tmp_path / 'shared.db').as_posix()}", admin_password="", seed_dir=seed)
    with TestClient(app) as client:
        one, two = client.get("/api/tracks").json()["tracks"]
        assert (one["subjects"][0]["mcq"], two["subjects"][0]["mcq"]) == (4, 2)


def test_an_exam_can_draw_on_another_exams_questions(tmp_path, seed_dir):
    """`questions_from` in the catalog: the second exam has no files and gets the first one's."""
    catalog = json.loads((seed_dir / "catalog.json").read_text(encoding="utf-8"))
    twin = {**catalog["tracks"][0], "slug": "twin", "name": "Twin Exam", "questions_from": "demo"}
    twin["tests"] = [{**test, "slug": "twin-" + test["slug"]} for test in twin["tests"][:1]]
    catalog["tracks"].append(twin)
    (seed_dir / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    app = create_app(database=f"sqlite:///{(tmp_path / 'twin.db').as_posix()}", seed_dir=seed_dir, pricing=Pricing(price=0))
    with TestClient(app) as client:
        guest = as_guest(client)
        tracks = {track["slug"]: track for track in client.get("/api/tracks", headers=guest).json()["tracks"]}
        count = lambda track: sum(subject["mcq"] + subject["qa"] for subject in track["subjects"])  # noqa: E731
        assert count(tracks["twin"]) == count(tracks["demo"]) == 19
        paper = client.post("/api/tests/twin-demo-test/start", headers=guest)
        assert paper.status_code == 200 and len(paper.json()["questions"]) == 7
        assert client.get("/api/health").json()["questions"] == 38


def test_an_exam_that_shares_takes_only_the_subjects_it_lists(tmp_path, seed_dir):
    """`questions_from`: a subject the sharing exam does not list is left out of it, not an error."""
    catalog = json.loads((seed_dir / "catalog.json").read_text(encoding="utf-8"))
    twin = {**catalog["tracks"][0], "slug": "twin", "name": "Twin Exam", "questions_from": "demo", "tests": []}
    twin["subjects"] = [subject for subject in twin["subjects"] if subject["slug"] != "beta"]
    catalog["tracks"].append(twin)
    (seed_dir / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    app = create_app(database=f"sqlite:///{(tmp_path / 'part.db').as_posix()}", seed_dir=seed_dir)
    with TestClient(app) as client:
        tracks = {track["slug"]: track for track in client.get("/api/tracks", headers=as_guest(client)).json()["tracks"]}
        count = lambda track: sum(subject["mcq"] + subject["qa"] for subject in track["subjects"])  # noqa: E731
        assert (count(tracks["demo"]), count(tracks["twin"])) == (19, 13)  # the six beta questions stay behind


def test_questions_can_load_after_the_server_has_started(tmp_path, seed_dir):
    """seed_in_background: the server answers at once and the question files arrive behind it."""
    import time

    app = create_app(database=f"sqlite:///{(tmp_path / 'behind.db').as_posix()}", seed_dir=seed_dir, seed_in_background=True)
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200  # up before the questions are
        for _ in range(100):
            if client.get("/api/health").json()["questions"] == 19:
                break
            time.sleep(0.1)
        assert client.get("/api/health").json()["questions"] == 19
        tracks = client.get("/api/tracks", headers=as_guest(client)).json()["tracks"]
        assert [track["slug"] for track in tracks] == ["demo"]


def test_a_section_can_keep_to_some_topics(tmp_path, seed_dir):
    """`topics` on a section: its questions come only from those topics of the subject, and a
    paper that asks for more than the topics hold is not offered."""
    catalog = json.loads((seed_dir / "catalog.json").read_text(encoding="utf-8"))
    even = {"subject": "alpha", "label": "Even", "count": 4, "marks": 1, "topics": ["Even"]}
    catalog["tracks"][0]["tests"] += [
        {"slug": "narrow", "name": "Narrow", "minutes": 5, "sections": [even, {"subject": "alpha", "label": "Any", "count": 3, "marks": 1}]},
        {"slug": "too-narrow", "name": "Too Narrow", "minutes": 5, "sections": [{**even, "count": 6}]},  # alpha has five Even
    ]
    (seed_dir / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    app = create_app(database=f"sqlite:///{(tmp_path / 'narrow.db').as_posix()}", seed_dir=seed_dir, pricing=Pricing(price=0))
    with TestClient(app) as client:
        guest = as_guest(client)
        offered = [test["slug"] for test in client.get("/api/tracks", headers=guest).json()["tracks"][0]["tests"]]
        assert "narrow" in offered and "too-narrow" not in offered
        for _ in range(5):
            paper = client.post("/api/tests/narrow/start", headers=guest).json()
            by_section = {section: [q["topic"] for q in paper["questions"] if q["section"] == section] for section in ("Even", "Any")}
            assert by_section["Even"] == ["Even"] * 4 and len(by_section["Any"]) == 3
            assert len({q["id"] for q in paper["questions"]}) == 7
            client.post(f"/api/attempts/{paper['id']}/submit", json={"answers": {}, "marked": []}, headers=guest)
        assert client.post("/api/tests/too-narrow/start", headers=guest).status_code == 409


def test_an_exam_can_hold_several_exams_on_one_bank(tmp_path, seed_dir):
    """`posts` in the catalog: the exams inside an exam, each with its subjects and its papers."""
    catalog = json.loads((seed_dir / "catalog.json").read_text(encoding="utf-8"))
    catalog["tracks"][0]["posts"] = [
        {"slug": "first", "name": "First Post", "tagline": "Alpha only", "subjects": ["alpha"], "tests": []},
        {"slug": "second", "name": "Second Post", "subjects": ["alpha", "beta"], "tests": ["demo-test"]},
    ]
    (seed_dir / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    app = create_app(database=f"sqlite:///{(tmp_path / 'posts.db').as_posix()}", seed_dir=seed_dir)
    with TestClient(app) as client:
        track = client.get("/api/tracks", headers=as_guest(client)).json()["tracks"][0]
        assert [post["slug"] for post in track["posts"]] == ["first", "second"]
        assert track["posts"][1] == {"slug": "second", "name": "Second Post", "tagline": "", "subjects": ["alpha", "beta"], "tests": ["demo-test"]}
        assert client.get("/api/health").json()["questions"] == 19  # one bank: nothing is loaded twice

    catalog["tracks"][0]["posts"][0]["tests"] = ["no-such-test"]
    (seed_dir / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    with pytest.raises(ValueError, match="no-such-test"):
        create_app(database=f"sqlite:///{(tmp_path / 'bad.db').as_posix()}", seed_dir=seed_dir)
