"""Checks the question files that ship with the app, without touching a database.

    python backend/tools/check_bank.py                    the whole bank
    python backend/tools/check_bank.py FILE [FILE ...]    these files in detail
    python backend/tools/check_bank.py --show EXAM SUBJECT   list what the bank already asks
    python backend/tools/check_bank.py --review FILE [FILE]  one line a question, right answer first

It applies the checks the server applies at start, counts the questions, and
looks for repeats: the same wording as another question of the same exam and
subject, or the same wording once the numbers are taken out (reported, not an
error: two sums of one kind may be wanted). Exit code 1 means a problem to fix.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app.catalog import QuestionError, clean_question, exams_of_file, exams_sharing  # noqa: E402
from app.figures import FIGURE as DRAWING  # noqa: E402
from app.figures import without_figures  # noqa: E402

SEED = BACKEND / "seed"
DIGITS = re.compile(r"[0-9०-९]+")  # ASCII and Devanagari digits
FIGURE = re.compile(r"^\$?\s*[-+−]?\s*(\frac\{)?[0-9०-९]")  # an answer that is a number


def exams_of(file: Path) -> list[str]:
    """ioe.json and ioe.physics-2.json belong to ioe; cee+ioe.physics-1.json to both; and an exam
    that draws on another's questions (BSc Nursing on CEE) gets that exam's files too."""
    return exams_of_file(file.name, exams_sharing(SEED))


def plain(text: str) -> str:
    return " ".join(text.split()).lower()


def shape(text: str) -> str:
    """The wording with its numbers taken out. A drawing is kept whole: two questions that
    ask the same thing about different drawings are different questions."""
    pieces = DRAWING.split(text)  # wording, then the two captured parts of each drawing, in turn
    return "".join(DIGITS.sub("#", piece) if at % 3 == 0 else f"|{piece}" for at, piece in enumerate(pieces))


def load_catalog() -> dict[str, set[str]]:
    catalog = json.loads((SEED / "catalog.json").read_text(encoding="utf-8"))
    return {track["slug"]: {subject["slug"] for subject in track["subjects"]} for track in catalog["tracks"]}


def read(file: Path) -> list[dict]:
    raw = file.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError("the file starts with a BOM; save it as UTF-8 without one")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, list):
        raise ValueError("the file must hold one JSON list")
    return data


def show(exam: str, subject: str) -> int:
    count = 0
    for file in sorted((SEED / "questions").glob("*.json")):
        if exam not in exams_of(file):
            continue
        for item in read(file):
            if item.get("subject") != subject:
                continue
            count += 1
            answer = item["options"][item["answer"]] if item.get("kind", "mcq") == "mcq" else "(card)"
            print(f'{count}. [{item.get("topic", "")}] {without_figures(item["text"])} => {answer}')
    print(f"{count} question(s) in {exam} / {subject}")
    return 0


def review(files: list[str]) -> int:
    """Each question on one line with its right answer first, for reading a batch through.
    With --brief first, a question whose answer is a figure is shown without its wrong options."""
    brief = files[:1] == ["--brief"]
    files = files[1:] if brief else files
    for name in files:
        for number, item in enumerate(read(Path(name)), start=1):
            item = {**item, "text": without_figures(item["text"])}
            if item.get("kind", "mcq") == "mcq":
                right = item["options"][item["answer"]]
                rest = " / ".join(option for place, option in enumerate(item["options"]) if place != item["answer"])
                if brief and FIGURE.match(right):
                    print(f'{number}. {item["text"]} => {right}')  # a worked answer: the wrong figures add nothing
                else:
                    print(f'{number}. {item["text"]} => {right} | {rest}')
            else:
                print(f'{number}. {item["text"]} => {item["explanation"]}')
    return 0


def main(arguments: list[str]) -> int:
    if arguments[:1] == ["--show"]:
        return show(arguments[1], arguments[2])
    if arguments[:1] == ["--review"]:
        return review(arguments[1:])

    subjects = load_catalog()
    detailed = {Path(argument).resolve() for argument in arguments}
    problems: list[str] = []
    counts: Counter = Counter()
    seen: dict[tuple[str, str, str], str] = {}
    shapes: defaultdict[tuple[str, str, str], list[str]] = defaultdict(list)

    for file in sorted((SEED / "questions").glob("*.json")):
        exams = exams_of(file)
        unknown = [exam for exam in exams if exam not in subjects]
        if unknown:
            problems.append(f"{file.name}: no exam called {unknown[0]!r} in catalog.json")
            continue
        try:
            items = read(file)
        except (ValueError, UnicodeDecodeError) as error:
            problems.append(f"{file.name}: {error}")
            continue
        named = [exam for exam in file.name.split(".", 1)[0].split("+") if exam in subjects]
        allowed = set.intersection(*(subjects[exam] for exam in named))
        in_detail = file.resolve() in detailed
        answers: Counter = Counter()
        detail: Counter = Counter()

        for number, raw in enumerate(items, start=1):
            where = f"{file.name}, question {number}"
            try:
                item = clean_question(raw, allowed)
            except QuestionError as error:
                problems.append(f"{where}: {error}")
                continue
            extra = set(raw) - {"subject", "topic", "kind", "lang", "difficulty", "text", "options", "answer", "explanation"}
            if extra:
                problems.append(f"{where}: unknown field(s) {sorted(extra)}")
            if item["kind"] == "mcq":
                answers[item["answer"]] += 1
                bare = [plain(option.replace("$", "")) for option in item["options"]]
                if len(set(bare)) != 4:
                    problems.append(f"{where}: two options read the same")
                if not item["explanation"]:
                    problems.append(f"{where}: the explanation is missing")
            if not item["topic"]:
                problems.append(f"{where}: the topic is missing")
            for exam in exams:
                if item["subject"] not in subjects[exam]:
                    continue  # an exam that draws on these files takes only the subjects it lists
                counts[(exam, item["subject"], item["kind"])] += 1
                key = (exam, item["subject"], plain(item["text"]))
                if key in seen:
                    problems.append(f"{where}: repeats {seen[key]}")
                else:
                    seen[key] = where
                shapes[(exam, item["subject"], shape(key[2]))].append(where)
            if in_detail:
                detail[f'subject {item["subject"]}'] += 1
                detail[f'topic {item["topic"]}'] += 1
                detail[f'difficulty {item["difficulty"]}'] += 1

        if in_detail:
            print(f"{file.name}: {len(items)} question(s)")
            for label, count in sorted(detail.items()):
                print(f"  {label}: {count}")
            total = sum(answers.values())
            if total:
                spread = ", ".join(f"{'ABCD'[index]} {answers[index]}" for index in range(4))
                print(f"  right answer sits at: {spread}")
                if total >= 20 and any(not 0.17 <= answers[index] / total <= 0.33 for index in range(4)):
                    problems.append(f"{file.name}: the right answers are not spread evenly over A to D ({spread})")

    alike = [places for places in shapes.values() if len(places) > 1]
    if detailed:
        names = {path.name for path in detailed}
        alike = [places for places in alike if any(place.split(",")[0] in names for place in places)]
        problems = [problem for problem in problems if problem.split(",")[0].split(":")[0] in names]
    else:
        exams = sorted({exam for exam, _, _ in counts})
        for exam in exams:
            rows = sorted((subject, kind, count) for (e, subject, kind), count in counts.items() if e == exam)
            print(f"{exam}: {sum(count for _, _, count in rows)}")
            for subject, kind, count in rows:
                print(f"  {subject} ({'questions' if kind == 'mcq' else 'cards'}): {count}")

    for places in alike[:40]:
        print("same wording apart from the numbers: " + " | ".join(places))
    if len(alike) > 40:
        print(f"... and {len(alike) - 40} more group(s) alike apart from the numbers")
    for problem in problems:
        print("PROBLEM " + problem)
    print(f"{len(problems)} problem(s), {len(alike)} group(s) alike apart from the numbers")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
