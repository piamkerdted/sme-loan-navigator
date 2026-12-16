"""Lessons loading and correction-driven lesson drafting.

Only lessons marked status: approved are loaded into prompts, capped at 10 per
agent. Draft lessons are stored but never loaded automatically.
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
LESSONS_DIR = ROOT / "lessons"
CORRECTIONS_CSV = ROOT / "corrections.csv"

LESSON_BLOCK_RE = re.compile(
    r"<!-- lesson:id=(?P<id>[^;]+); status=(?P<status>[^;]+); agent=(?P<agent>[^;]+); corrections=(?P<corrections>[^>]*) -->\n"
    r"(?P<body>.*?)(?=\n<!-- lesson:id=|\Z)",
    re.S,
)


def _ensure_lessons_dir():
    LESSONS_DIR.mkdir(parents=True, exist_ok=True)


def _parse_lesson_blocks(text: str) -> list[dict]:
    lessons = []
    for m in LESSON_BLOCK_RE.finditer(text or ""):
        corrections = [c for c in m.group("corrections").split(",") if c]
        lessons.append({
            "id": m.group("id").strip(),
            "status": m.group("status").strip(),
            "agent": m.group("agent").strip(),
            "corrections": corrections,
            "body": m.group("body").strip(),
        })
    return lessons


def _render_lesson_block(lesson: dict) -> str:
    corrections = ",".join(lesson.get("corrections") or [])
    return (
        f"<!-- lesson:id={lesson['id']}; status={lesson['status']}; agent={lesson['agent']}; corrections={corrections} -->\n"
        f"{lesson['body'].strip()}\n"
    )


def read_lessons(agent: str, lessons_dir: Path | None = None) -> list[dict]:
    lessons_dir = Path(lessons_dir) if lessons_dir else LESSONS_DIR
    path = lessons_dir / f"{agent}.md"
    if not path.is_file():
        return []
    return _parse_lesson_blocks(path.read_text(encoding="utf-8"))


def load_approved_lessons(agent: str, lessons_dir: Path | None = None, cap: int = 10) -> tuple[str, list[str]]:
    lessons = [l for l in read_lessons(agent, lessons_dir) if l.get("status") == "approved"]
    lessons = lessons[:cap]
    if not lessons:
        return "", []
    text = "\n\n".join(_render_lesson_block(l) for l in lessons)
    return text, [l["id"] for l in lessons]


def write_lessons(agent: str, lessons: list[dict], lessons_dir: Path | None = None) -> Path:
    lessons_dir = Path(lessons_dir) if lessons_dir else LESSONS_DIR
    lessons_dir.mkdir(parents=True, exist_ok=True)
    path = lessons_dir / f"{agent}.md"
    content = "".join(_render_lesson_block(l) + "\n" for l in lessons)
    path.write_text(content, encoding="utf-8")
    return path


def load_corrections(path: Path | None = None) -> list[dict]:
    path = Path(path) if path else CORRECTIONS_CSV
    if not path.is_file():
        return []
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def append_correction(row: dict, path: Path | None = None) -> dict:
    path = Path(path) if path else CORRECTIONS_CSV
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["id", "run", "agent", "field", "before", "after", "reason", "date"]
    existing = load_corrections(path)
    row = {k: row.get(k, "") for k in fieldnames}
    if not row["id"]:
        row["id"] = f"corr_{len(existing) + 1:04d}"
    if not row["date"]:
        row["date"] = date.today().isoformat()
    write_header = not path.exists() or path.stat().st_size == 0
    with open(path, "a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        if write_header:
            writer.writeheader()
        writer.writerow(row)
    return row


def group_corrections(rows: list[dict]) -> list[dict]:
    grouped: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for row in rows:
        key = (row.get("agent", ""), row.get("field", ""), row.get("reason", ""))
        grouped[key].append(row)
    ranked = []
    for (agent, field, reason), items in grouped.items():
        ranked.append({
            "agent": agent,
            "field": field,
            "reason": reason,
            "count": len(items),
            "correction_ids": [i.get("id", "") for i in items],
        })
    ranked.sort(key=lambda x: (-x["count"], x["agent"], x["field"]))
    return ranked


def draft_lessons_from_corrections(*, run_id: str, rows: list[dict] | None = None, corrections_path: Path | None = None, lessons_dir: Path | None = None) -> dict[str, list[dict]]:
    rows = rows if rows is not None else load_corrections(corrections_path)
    ranked = group_corrections(rows)
    by_agent: dict[str, list[dict]] = defaultdict(list)
    for item in ranked:
        agent = item["agent"] or "general"
        lesson_id = f"draft_{agent}_{abs(hash((agent, item['field'], item['reason']))) % 100000:05d}"
        by_agent[agent].append({
            "id": lesson_id,
            "status": "draft",
            "agent": agent,
            "corrections": item["correction_ids"],
            "body": (
                f"## Lesson {lesson_id} (draft)\n"
                f"- Run source: {run_id}\n"
                f"- Field: {item['field']}\n"
                f"- Observed issue: {item['reason']}\n"
                f"- Frequency: {item['count']}\n"
                f"- Rule: Before finalizing, check `{item['field']}` for this issue. "
                f"Do not repeat the same mistake.\n"
                f"- Evidence: corrections {', '.join(item['correction_ids'])}."
            ),
        })

    lessons_dir = Path(lessons_dir) if lessons_dir else LESSONS_DIR
    for agent, new_lessons in by_agent.items():
        existing = read_lessons(agent, lessons_dir)
        existing_ids = {l["id"] for l in existing}
        merged = existing + [l for l in new_lessons if l["id"] not in existing_ids]
        write_lessons(agent, merged, lessons_dir)
    return by_agent


def review_lessons(agent: str, approve_ids: list[str] | None = None, discard_ids: list[str] | None = None, lessons_dir: Path | None = None) -> list[dict]:
    approve_ids = set(approve_ids or [])
    discard_ids = set(discard_ids or [])
    lessons = read_lessons(agent, lessons_dir)
    kept = []
    for lesson in lessons:
        if lesson["id"] in discard_ids:
            continue
        if lesson["id"] in approve_ids:
            lesson["status"] = "approved"
        kept.append(lesson)
    write_lessons(agent, kept, lessons_dir)
    return kept
