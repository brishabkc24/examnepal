"""The topics a result sends the person back to: the three they did worst on in that paper."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.models import Attempt

from .conftest import mcq


def bank(client: TestClient, admin: dict) -> dict[tuple[str, str], list[dict]]:
    """The demo exam's questions by (subject, topic), read through the admin API."""
    found: dict[tuple[str, str], list[dict]] = {}
    page = 1
    while True:
        params = {"track": "demo", "kind": "mcq", "page": page}
        body = client.get("/api/admin/questions", params=params, headers=admin).json()
        for question in body["questions"]:
            found.setdefault((question["subject"], question["topic"]), []).append(question)
        if page >= body["pages"]:
            return found
        page += 1


def sit(client: TestClient, who: dict, paper: list[tuple[dict, str]]) -> dict:
    """Sits the demo test on a paper chosen here, in place of the one that was drawn: each
    question with "right", "wrong" or "blank". Returns the result."""
    started = client.post("/api/tests/demo-test/start", headers=who).json()
    with client.app.state.sessions() as db:
        attempt = db.get(Attempt, started["id"])
        attempt.items = [{"q": question["id"], "marks": 1, "section": question["subject"]} for question, _ in paper]
        db.commit()
    sheet = {}
    for question, what in paper:
        if what == "right":
            sheet[str(question["id"])] = question["answer"]
        elif what == "wrong":
            sheet[str(question["id"])] = (question["answer"] + 1) % 4
    result = client.post(f"/api/attempts/{started['id']}/submit", json={"answers": sheet}, headers=who).json()
    assert result["state"] == "finished" and len(result["review"]) == len(paper)
    return result


def topic(subject: str, name: str, right: int, total: int) -> dict:
    return {
        "exam": "demo",
        "subject": subject,
        "subject_name": subject.capitalize(),
        "topic": name,
        "right": right,
        "total": total,
    }


def test_the_three_weakest_topics_weakest_first(client, guest, admin):
    questions = bank(client, admin)
    alpha_even, alpha_odd = questions["alpha", "Even"], questions["alpha", "Odd"]
    beta_even, beta_odd = questions["beta", "Even"], questions["beta", "Odd"]
    result = sit(
        client,
        guest,
        [
            # Beta, Odd: two of three right. The fourth weakest, so it is not listed.
            (beta_odd[0], "right"),
            (beta_odd[1], "right"),
            (beta_odd[2], "wrong"),
            # Beta, Even: one of two right.
            (beta_even[0], "right"),
            (beta_even[1], "blank"),
            # Alpha, Odd: two of four right. Half right like Beta's Even, with more questions missed.
            (alpha_odd[0], "right"),
            (alpha_odd[1], "wrong"),
            (alpha_odd[2], "right"),
            (alpha_odd[3], "blank"),
            # Alpha, Even: none of three right.
            (alpha_even[0], "wrong"),
            (alpha_even[1], "blank"),
            (alpha_even[2], "wrong"),
        ],
    )
    assert (result["correct"], result["wrong"], result["skipped"]) == (5, 4, 3)
    assert result["weak_topics"] == [
        topic("alpha", "Even", 0, 3),
        topic("alpha", "Odd", 2, 4),
        topic("beta", "Even", 1, 2),
    ]

    # Opening the result again gives the same list.
    again = client.get(f"/api/attempts/{result['id']}", headers=guest).json()
    assert again["weak_topics"] == result["weak_topics"]


def test_topics_that_did_equally_badly_go_by_name(client, guest, admin):
    questions = bank(client, admin)
    paper = []
    for place in (("beta", "Even"), ("alpha", "Odd"), ("alpha", "Even")):
        paper += [(questions[place][0], "wrong"), (questions[place][1], "right")]
    result = sit(client, guest, paper)
    assert result["weak_topics"] == [
        topic("alpha", "Even", 1, 2),
        topic("beta", "Even", 1, 2),
        topic("alpha", "Odd", 1, 2),
    ]


def test_a_perfect_sitting_lists_no_topics(client, guest, admin):
    questions = bank(client, admin)
    paper = [(question, "right") for place in sorted(questions) for question in questions[place][:2]]
    result = sit(client, guest, paper)
    assert (result["correct"], result["wrong"], result["skipped"]) == (8, 0, 0)
    assert result["weak_topics"] == []


def test_a_topic_asked_once_only_fills_the_list_and_a_topic_all_right_is_left_out(client, guest, admin):
    # A question with no topic belongs to no topic, however it was answered.
    for number in (100, 102):
        added = client.post(
            "/api/admin/questions", json={"track": "demo", "question": {**mcq("beta", number), "topic": ""}}, headers=admin
        )
        assert added.status_code == 200
    questions = bank(client, admin)
    result = sit(
        client,
        guest,
        [
            (questions["alpha", "Even"][0], "wrong"),  # the only one on its topic: after the topics asked twice
            (questions["alpha", "Odd"][0], "right"),
            (questions["alpha", "Odd"][1], "blank"),
            (questions["beta", "Even"][0], "right"),  # every one right: left out
            (questions["beta", "Even"][1], "right"),
            (questions["beta", ""][0], "wrong"),
            (questions["beta", ""][1], "wrong"),
        ],
    )
    assert result["weak_topics"] == [topic("alpha", "Odd", 1, 2), topic("alpha", "Even", 0, 1)]


def test_a_running_test_says_nothing_about_weak_topics(client, guest):
    paper = client.post("/api/tests/demo-test/start", headers=guest).json()
    assert paper["state"] == "running" and "weak_topics" not in paper
    saved = {str(paper["questions"][0]["id"]): 0}
    client.put(f"/api/attempts/{paper['id']}/answers", json={"answers": saved}, headers=guest)
    resumed = client.get(f"/api/attempts/{paper['id']}", headers=guest).json()
    assert resumed["state"] == "running" and "weak_topics" not in resumed

    # Handed in blank, as it was drawn: every topic is weak, those asked most first, three at the most.
    result = client.post(f"/api/attempts/{paper['id']}/submit", json={"answers": {}}, headers=guest).json()
    on_paper: dict[tuple[str, str], int] = {}
    for question in paper["questions"]:
        place = (question["section"].lower(), question["topic"])  # the demo sections are named after their subjects
        on_paper[place] = on_paper.get(place, 0) + 1
    listed = result["weak_topics"]
    assert 1 <= len(listed) <= 3 and all(entry["exam"] == "demo" and entry["right"] == 0 for entry in listed)
    assert [entry["total"] for entry in listed] == sorted((entry["total"] for entry in listed), reverse=True)
    for entry in listed:
        assert entry["total"] == on_paper[entry["subject"], entry["topic"]]
    assert len(listed) == min(3, len(on_paper))
