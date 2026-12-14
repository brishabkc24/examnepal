"""Reports on questions.

The bank is far too large to proofread by hand, so the people who use it point out its
mistakes. Under a question whose answer is showing there is a small "Report": a reason from
a short list and, if they like, a note. The admin sees the reported questions on the admin
page, most-reported first, and fixes the question, hides it, or says nothing is wrong.
Each of those closes the reports on it.

One person has one open report a question: reporting again changes what they said.
"""

from __future__ import annotations

import time

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .models import QuestionReport

REASONS = ("wrong_answer", "unclear", "typo", "other")
MAX_NOTE = 300


class ReportError(Exception):
    """A report the rules do not allow. The message is shown to the person."""


def clean_reason(value: object) -> str:
    if value not in REASONS:
        raise ReportError("Choose what is wrong with the question.")
    return str(value)


def clean_note(value: object) -> str:
    note = " ".join(value.split()) if isinstance(value, str) else ""
    if len(note) > MAX_NOTE:
        raise ReportError(f"Keep the note to {MAX_NOTE} characters or fewer.")
    return note


def file_report(db: Session, question_id: int, user_id: int, reason: str, note: str) -> QuestionReport:
    """Files this person's report on a question, or changes the one they already have open."""
    report = db.scalar(
        select(QuestionReport).where(
            QuestionReport.question_id == question_id,
            QuestionReport.user_id == user_id,
            QuestionReport.status == "open",
        )
    )
    if report is None:
        report = QuestionReport(question_id=question_id, user_id=user_id)
        db.add(report)
    report.reason = reason
    report.note = note
    db.flush()
    return report


def close_reports(db: Session, question_id: int) -> int:
    """The admin has dealt with this question. Returns how many reports that closes."""
    closed = db.execute(
        update(QuestionReport)
        .where(QuestionReport.question_id == question_id, QuestionReport.status == "open")
        .values(status="closed", closed_at=time.time())
    )
    return closed.rowcount


def reported_count(db: Session) -> int:
    """How many questions have a report waiting for the admin."""
    return (
        db.scalar(select(func.count(QuestionReport.question_id.distinct())).where(QuestionReport.status == "open")) or 0
    )
