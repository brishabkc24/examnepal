"""The catalog (exams, subjects, mock tests) and the question files that ship with the app.

`seed/catalog.json` is the source of truth for exams, subjects and mock tests:
it is read at every start and the tables are brought in line with it. A section of a mock
test may name `topics`: it is then drawn only from those topics of its subject. An exam may
list `posts`: the exams inside it that share its question bank (see `posts_of`).
`seed/questions/<exam>.json` holds starter questions, and later batches sit beside
it as `<exam>.<anything>.json`. A file named for two exams, `cee+ioe.physics-1.json`,
is loaded into both. An exam whose catalog entry says `"questions_from": "cee"` sits the
same paper as that exam: it has no files of its own and every file of the other exam is
loaded into it too, apart from questions on a subject that exam does not list (CEE's pharmacy
questions are not BSc Nursing's). A question already in the database is left alone, so the
files can be loaded any number of times.

The same checks guard questions typed or pasted into the admin page.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .figures import OPENING, FigureError, figures_in
from .models import Question, Subject, Test, Track

SEED_DIR = Path(__file__).resolve().parent.parent / "seed"

KINDS = ("mcq", "qa")
LANGS = ("en", "ne")
MAX_TEXT = 2000
MAX_OPTION = 500
MAX_EXPLANATION = 4000
MAX_TOPIC = 80


class QuestionError(ValueError):
    """A question the rules do not allow. The message is shown to whoever sent it."""


def question_uid(track: str, subject: str, text: str) -> str:
    plain = " ".join(text.split()).lower()
    return hashlib.sha1(f"{track}|{subject}|{plain}".encode()).hexdigest()[:24]


def _text(item: dict, key: str, limit: int, *, required: bool = True) -> str:
    value = item.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise QuestionError(f'"{key}" must be text.')
    value = value.strip()
    if required and not value:
        raise QuestionError(f'"{key}" is missing.')
    if len(value) > limit:
        raise QuestionError(f'"{key}" is longer than {limit} characters.')
    return value


def clean_question(item: object, subjects: Collection[str]) -> dict:
    """The question as the database wants it, or a QuestionError saying what is wrong."""
    if not isinstance(item, dict):
        raise QuestionError("A question must be an object.")
    subject = item.get("subject")
    if subject not in subjects:
        raise QuestionError(f'Unknown subject "{subject}". Use one of: {", ".join(sorted(subjects))}.')
    kind = item.get("kind", "mcq")
    if kind not in KINDS:
        raise QuestionError('"kind" must be "mcq" or "qa".')
    lang = item.get("lang", "en")
    if lang not in LANGS:
        raise QuestionError('"lang" must be "en" or "ne".')
    difficulty = item.get("difficulty", 2)
    if isinstance(difficulty, bool) or difficulty not in (1, 2, 3):
        raise QuestionError('"difficulty" must be 1, 2 or 3.')
    text = _text(item, "text", MAX_TEXT)
    if text.count("$") % 2:
        raise QuestionError("The question has an unclosed $ formula.")
    explanation = _text(item, "explanation", MAX_EXPLANATION, required=kind == "qa")
    if explanation.count("$") % 2:
        raise QuestionError("The explanation has an unclosed $ formula.")
    try:
        figures_in(text)
        figures_in(explanation)
    except FigureError as error:
        raise QuestionError(str(error)) from error

    options: list[str] = []
    answer: int | None = None
    if kind == "mcq":
        raw = item.get("options")
        if not isinstance(raw, list) or len(raw) != 4:
            raise QuestionError("A multiple-choice question needs exactly four options.")
        for option in raw:
            if not isinstance(option, str) or not option.strip():
                raise QuestionError("Every option must be filled in.")
            if len(option) > MAX_OPTION:
                raise QuestionError(f"An option is longer than {MAX_OPTION} characters.")
            if option.count("$") % 2:
                raise QuestionError("An option has an unclosed $ formula.")
            if OPENING.search(option):
                raise QuestionError("A figure belongs in the question, not in an option.")
            options.append(option.strip())
        if len(set(options)) != 4:
            raise QuestionError("Two options are the same.")
        answer = item.get("answer")
        if isinstance(answer, bool) or answer not in (0, 1, 2, 3):
            raise QuestionError('"answer" must be 0, 1, 2 or 3: the position of the right option.')

    return {
        "subject": subject,
        "topic": _text(item, "topic", MAX_TOPIC, required=False),
        "kind": kind,
        "lang": lang,
        "difficulty": difficulty,
        "text": text,
        "options": options,
        "answer": answer,
        "explanation": explanation,
    }


def subjects_of(db: Session, track: Track) -> dict[str, Subject]:
    rows = db.scalars(select(Subject).where(Subject.track_id == track.id)).all()
    return {subject.slug: subject for subject in rows}


def add_questions(db: Session, track: Track, items: list[dict]) -> tuple[int, int]:
    """Adds cleaned questions to an exam. Returns how many were new and how many were already there."""
    subjects = subjects_of(db, track)
    uids = [question_uid(track.slug, item["subject"], item["text"]) for item in items]
    known = set(db.scalars(select(Question.uid).where(Question.uid.in_(uids)))) if uids else set()
    added = 0
    for item, uid in zip(items, uids):
        if uid in known:
            continue
        known.add(uid)
        fields = {key: value for key, value in item.items() if key != "subject"}
        db.add(Question(uid=uid, subject_id=subjects[item["subject"]].id, **fields))
        added += 1
    return added, len(items) - added


def sync_catalog(db: Session, seed_dir: Path = SEED_DIR) -> None:
    """Brings exams, subjects and mock tests in line with catalog.json."""
    file = seed_dir / "catalog.json"
    if not file.is_file():
        return
    catalog = json.loads(file.read_text(encoding="utf-8"))
    tracks = {track.slug: track for track in db.scalars(select(Track))}
    tests = {test.slug: test for test in db.scalars(select(Test))}
    listed_tests: set[str] = set()

    for position, entry in enumerate(catalog["tracks"]):
        track = tracks.get(entry["slug"])
        if track is None:
            track = Track(slug=entry["slug"])
            db.add(track)
        track.name = entry["name"]
        track.tagline = entry.get("tagline", "")
        track.position = position
        db.flush()

        subjects = subjects_of(db, track)
        for subject_position, subject_entry in enumerate(entry["subjects"]):
            subject = subjects.get(subject_entry["slug"])
            if subject is None:
                subject = Subject(track_id=track.id, slug=subject_entry["slug"])
                db.add(subject)
                subjects[subject.slug] = subject
            subject.name = subject_entry["name"]
            subject.position = subject_position

        for test_position, test_entry in enumerate(entry.get("tests", [])):
            for section in test_entry["sections"]:
                if section["subject"] not in subjects:
                    raise ValueError(f'{test_entry["slug"]}: unknown subject "{section["subject"]}"')
                if section["count"] < 1 or section["marks"] <= 0:
                    raise ValueError(f'{test_entry["slug"]}: a section needs a count and marks above zero')
                topics = section.get("topics", [])
                if not isinstance(topics, list) or not all(isinstance(topic, str) and topic for topic in topics):
                    raise ValueError(f'{test_entry["slug"]}: "topics" must be a list of topic names')
            test = tests.get(test_entry["slug"])
            if test is None:
                test = Test(slug=test_entry["slug"], track_id=track.id)
                db.add(test)
            test.track_id = track.id
            test.name = test_entry["name"]
            test.description = test_entry.get("description", "")
            test.minutes = test_entry["minutes"]
            test.negative = test_entry.get("negative", 0.0)
            test.sections = test_entry["sections"]
            test.position = test_position
            test.active = True
            listed_tests.add(test.slug)

        for post in entry.get("posts", []):
            unknown = [slug for slug in post["subjects"] if slug not in subjects]
            unknown += [slug for slug in post["tests"] if slug not in {test["slug"] for test in entry.get("tests", [])}]
            if unknown:
                raise ValueError(f'{entry["slug"]}, {post["slug"]}: not in this exam: {", ".join(unknown)}')

    for slug, test in tests.items():
        if slug not in listed_tests:
            test.active = False  # taken out of the catalog: hidden, but old results still open
    db.flush()


def posts_of(seed_dir: Path = SEED_DIR) -> dict[str, list[dict]]:
    """For an exam that is really several exams on one question bank (Loksewa: Kharidar, Nayab
    Subba, ...), the exams inside it: each names the subjects it asks and the mock tests that
    are its papers (`posts` in catalog.json). The subjects, tests and questions stay the exam's own."""
    file = seed_dir / "catalog.json"
    if not file.is_file():
        return {}
    return {
        entry["slug"]: [
            {
                "slug": post["slug"],
                "name": post["name"],
                "tagline": post.get("tagline", ""),
                "subjects": list(post["subjects"]),
                "tests": list(post["tests"]),
            }
            for post in entry["posts"]
        ]
        for entry in json.loads(file.read_text(encoding="utf-8"))["tracks"]
        if entry.get("posts")
    }


def exams_sharing(seed_dir: Path = SEED_DIR) -> dict[str, list[str]]:
    """For each exam, the exams that draw on its question files (`questions_from` in catalog.json)."""
    file = seed_dir / "catalog.json"
    sharing: dict[str, list[str]] = {}
    if file.is_file():
        for entry in json.loads(file.read_text(encoding="utf-8"))["tracks"]:
            if entry.get("questions_from"):
                sharing.setdefault(entry["questions_from"], []).append(entry["slug"])
    return sharing


def exams_of_file(name: str, sharing: dict[str, list[str]]) -> list[str]:
    """ioe.json and ioe.physics-2.json belong to ioe; cee+ioe.physics-1.json to both exams;
    and each also belongs to the exams that draw on those."""
    named = name.split(".", 1)[0].split("+")
    return named + [other for slug in named for other in sharing.get(slug, []) if other not in named]


def load_questions(db: Session, seed_dir: Path = SEED_DIR, *, save_each_file: bool = False) -> int:
    """Adds the starter questions that are not in the database yet. Returns how many were added.
    With `save_each_file` every file is committed as it is loaded, so a load that is cut short
    (the host restarting the server) carries on from where it stopped."""
    folder = seed_dir / "questions"
    if not folder.is_dir():
        return 0
    total = 0
    sharing = exams_sharing(seed_dir)
    for file in sorted(folder.glob("*.json")):
        raws = json.loads(file.read_text(encoding="utf-8"))
        named = file.name.split(".", 1)[0].split("+")
        for slug in exams_of_file(file.name, sharing):
            track = db.scalar(select(Track).where(Track.slug == slug))
            if track is None:
                raise ValueError(f"{file.name}: there is no exam with the slug {slug!r} in catalog.json")
            subjects = subjects_of(db, track)
            # An exam that draws on these files takes only the subjects it lists itself.
            wanted = raws if slug in named else [raw for raw in raws if isinstance(raw, dict) and raw.get("subject") in subjects]
            items = []
            for index, raw in enumerate(wanted):
                try:
                    items.append(clean_question(raw, subjects.keys()))
                except QuestionError as error:
                    raise ValueError(f"{file.name}, question {index + 1}: {error}") from error
            added, _ = add_questions(db, track, items)
            total += added
        if save_each_file:
            db.commit()
    db.flush()
    return total
