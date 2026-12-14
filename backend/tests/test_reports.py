"""Reporting a question: a reason and a short note from anyone using the app, and the
admin's list of what was reported with the ways to deal with it."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import QuestionReport

from .conftest import as_guest


def some_questions(client: TestClient, who: dict, count: int = 3) -> list[dict]:
    asked = client.get("/api/practice", params={"track": "demo", "subject": "alpha", "count": count}, headers=who)
    return asked.json()["questions"]


def report(client: TestClient, who: dict, question_id: int, reason: str = "wrong_answer", note: str = ""):
    return client.post(f"/api/questions/{question_id}/report", json={"reason": reason, "note": note}, headers=who)


def reported(client: TestClient, admin: dict) -> list[dict]:
    return client.get("/api/admin/reports", headers=admin).json()["questions"]


def rows(client: TestClient) -> list[QuestionReport]:
    with client.app.state.sessions() as db:
        return list(db.scalars(select(QuestionReport).order_by(QuestionReport.id)))


def test_a_guest_reports_a_question_and_the_admin_sees_it(client, guest, admin):
    question = some_questions(client, guest)[0]
    assert client.post(f"/api/questions/{question['id']}/report", json={"reason": "typo"}).status_code == 401
    sent = report(client, guest, question["id"], "typo", "The second option is cut short")
    assert sent.status_code == 200 and sent.json() == {"reported": True}

    (listed,) = reported(client, admin)
    assert (listed["id"], listed["track"], listed["exam"]) == (question["id"], "demo", "Demo Exam")
    assert (listed["subject"], listed["subject_name"], listed["topic"]) == ("alpha", "Alpha", question["topic"])
    assert (listed["text"], listed["options"]) == (question["text"], question["options"])
    assert (listed["answer"], listed["explanation"]) == (question["answer"], question["explanation"])
    assert listed["count"] == 1
    assert [(said["reason"], said["note"]) for said in listed["reports"]] == [("typo", "The second option is cut short")]
    assert listed["reports"][0]["at"] > 0
    assert client.get("/api/admin/overview", headers=admin).json()["reports"] == {"waiting": 1}


def test_reporting_the_same_question_again_changes_the_report(client, guest, admin):
    question = some_questions(client, guest)[0]
    report(client, guest, question["id"], "unclear")
    assert report(client, guest, question["id"], "wrong_answer", "  C is right,\n not B  ").status_code == 200

    (listed,) = reported(client, admin)
    assert listed["count"] == 1
    assert [(said["reason"], said["note"]) for said in listed["reports"]] == [("wrong_answer", "C is right, not B")]
    (kept,) = rows(client)

    # the database itself refuses a second open report from the same person
    with client.app.state.sessions() as db:
        db.add(QuestionReport(question_id=kept.question_id, user_id=kept.user_id, reason="typo"))
        with pytest.raises(IntegrityError):
            db.commit()


def test_a_report_needs_a_reason_from_the_list_and_a_short_note(client, guest, admin):
    question = some_questions(client, guest)[0]
    bad = report(client, guest, question["id"], "boring")
    assert bad.status_code == 400 and "Choose what is wrong" in bad.json()["detail"]
    assert client.post(f"/api/questions/{question['id']}/report", json={}, headers=guest).status_code == 400
    long = report(client, guest, question["id"], "other", "x" * 301)
    assert long.status_code == 400 and "300 characters" in long.json()["detail"]
    assert reported(client, admin) == []

    assert report(client, guest, question["id"], "other", "x" * 300).status_code == 200
    for reason in ("wrong_answer", "unclear", "typo", "other"):
        assert report(client, guest, question["id"], reason).status_code == 200


def test_a_question_that_is_not_there_cannot_be_reported(client, guest, admin):
    assert report(client, guest, 999_999).status_code == 404
    assert report(client, guest, 0).status_code == 404
    assert report(client, guest, 2**40).status_code == 404

    question = some_questions(client, guest)[0]
    client.delete(f"/api/admin/questions/{question['id']}", headers=admin)
    hidden = report(client, guest, question["id"])
    assert hidden.status_code == 404 and "taken out" in hidden.json()["detail"]
    assert reported(client, admin) == []


def test_one_person_can_send_only_so_many_reports_an_hour(client, guest):
    assert (client.app.state.report_throttle.limit, client.app.state.report_throttle.window) == (30, 3600)
    client.app.state.report_throttle.limit = 3
    questions = some_questions(client, guest, 5)
    codes = [report(client, guest, question["id"]).status_code for question in questions]
    assert codes == [200] * 3 + [429] * 2
    refused = report(client, guest, questions[0]["id"], "typo")
    assert refused.status_code == 429 and "Try again in an hour" in refused.json()["detail"]
    assert len(rows(client)) == 3
    # a report that would be refused anyway does not use up a person's share
    other = as_guest(client)
    assert report(client, other, questions[3]["id"], "boring").status_code == 400
    assert [report(client, other, question["id"]).status_code for question in questions[:3]] == [200] * 3


def test_the_admins_list_needs_the_admin_and_groups_the_reports_by_question(client, admin):
    asha, bina, chandra = as_guest(client), as_guest(client), as_guest(client)
    first, second, third = some_questions(client, asha)
    report(client, asha, second["id"], "typo")
    report(client, asha, first["id"], "wrong_answer", "The answer should be A")
    report(client, bina, first["id"], "unclear")
    report(client, chandra, third["id"], "other")
    report(client, chandra, first["id"], "wrong_answer")

    assert client.get("/api/admin/reports").status_code == 401
    assert client.get("/api/admin/reports", headers={"X-Admin-Token": "1.bad"}).status_code == 401
    listing = client.get("/api/admin/reports", headers=admin).json()
    assert listing["total"] == 3
    # the most reported question first, then the one reported last
    assert [(item["id"], item["count"]) for item in listing["questions"]] == [(first["id"], 3), (third["id"], 1), (second["id"], 1)]
    assert sorted(said["reason"] for said in listing["questions"][0]["reports"]) == ["unclear", "wrong_answer", "wrong_answer"]
    assert "The answer should be A" in [said["note"] for said in listing["questions"][0]["reports"]]
    assert client.get("/api/admin/overview", headers=admin).json()["reports"] == {"waiting": 3}


def test_the_admin_closes_the_reports_on_a_question(client, admin):
    asha, bina = as_guest(client), as_guest(client)
    first, second = some_questions(client, asha, 2)
    report(client, asha, first["id"]), report(client, bina, first["id"], "typo"), report(client, bina, second["id"])

    assert client.post(f"/api/admin/reports/{first['id']}/close").status_code == 401
    assert client.post("/api/admin/reports/999999/close", headers=admin).status_code == 404
    closed = client.post(f"/api/admin/reports/{first['id']}/close", headers=admin)
    assert closed.status_code == 200 and closed.json() == {"closed": 2, "waiting": 1}
    assert [item["id"] for item in reported(client, admin)] == [second["id"]]
    assert [(row.status, row.closed_at is not None) for row in rows(client)] == [("closed", True), ("closed", True), ("open", False)]
    assert client.post(f"/api/admin/reports/{first['id']}/close", headers=admin).json() == {"closed": 0, "waiting": 1}

    # the question is still in use, and a new report on it opens it again
    assert first["id"] in [question["id"] for question in some_questions(client, asha, 10)]
    assert report(client, asha, first["id"], "other", "Still wrong").status_code == 200
    again = next(item for item in reported(client, admin) if item["id"] == first["id"])
    assert again["count"] == 1 and again["reports"][0]["note"] == "Still wrong"
    assert len(rows(client)) == 4


def test_hiding_a_question_closes_its_reports(client, admin):
    asha, bina = as_guest(client), as_guest(client)
    first, second = some_questions(client, asha, 2)
    report(client, asha, first["id"]), report(client, bina, first["id"]), report(client, bina, second["id"])

    assert client.delete(f"/api/admin/questions/{first['id']}", headers=admin).json() == {"active": False}
    assert [item["id"] for item in reported(client, admin)] == [second["id"]]
    assert client.get("/api/admin/overview", headers=admin).json()["reports"] == {"waiting": 1}
    assert [row.status for row in rows(client)] == ["closed", "closed", "open"]
    # bringing the question back does not bring the old reports back
    client.post(f"/api/admin/questions/{first['id']}/restore", headers=admin)
    assert [item["id"] for item in reported(client, admin)] == [second["id"]]


def test_a_guests_report_stays_when_they_log_in_to_their_account(client, admin):
    client.post("/api/auth/signup", json={"name": "Asha", "email": "asha@example.com", "password": "a good password"})
    phone = as_guest(client)
    question = some_questions(client, phone)[0]
    report(client, phone, question["id"], "typo", "A letter is missing")
    logged_in = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "a good password"}, headers=phone)
    assert logged_in.status_code == 200

    (listed,) = reported(client, admin)
    assert listed["count"] == 1 and listed["reports"][0]["note"] == "A letter is missing"
