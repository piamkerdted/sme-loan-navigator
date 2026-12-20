"""Thin CLI wrapper. No business logic here."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pipeline
import review
from lessons_store import draft_lessons_from_corrections, load_corrections, review_lessons
from agents.base import load_env

load_env(override=False)


def _load_owner_answers(path):
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("answers file must contain a JSON object keyed by question ID")
    return data


def _cmd_run(args):
    owner_answers = _load_owner_answers(args.answers_file)
    run_path = pipeline.run_case(
        args.case, args.market, mock_llm=args.mock_llm, owner_answers=owner_answers
    )
    print(run_path)


def _cmd_review(args):
    if args.show or not (args.approve or args.reject or args.edit):
        review.print_review(args.run)
    if args.edit:
        row = review.edit_run_field(
            args.run,
            agent=args.agent,
            field=args.field,
            before=args.before or "",
            after=args.after or "",
            reason=args.reason or "",
        )
        print(f"correction:{row['id']}")
    if args.reject:
        result = review.reject_run(args.run, reason=args.reason or "")
        print(f"rejected:{result['reason']}")
    if args.approve:
        result = review.approve_run(args.run, export_pdf=args.pdf)
        print(f"approved:{result['final_owner_summary']}")


def _cmd_lessons(args):
    run_dir = Path(args.run)
    run_log = json.loads((run_dir / "run_log.json").read_text(encoding="utf-8"))
    rows = load_corrections()
    grouped = draft_lessons_from_corrections(run_id=run_log.get("run_id", run_dir.name), rows=rows)
    if grouped:
        print("Draft lessons grouped by agent:")
        for agent, lessons in grouped.items():
            print(f"- {agent}: {len(lessons)} draft lesson(s)")
            for lesson in lessons:
                print(f"  - {lesson['id']} corrections={','.join(lesson.get('corrections', []))}")
    else:
        print("No corrections found; no lessons drafted.")

    if args.approve or args.discard:
        if not args.agent:
            raise ValueError("--agent is required when approving or discarding lessons")
        kept = review_lessons(args.agent, approve_ids=args.approve, discard_ids=args.discard)
        print(f"Lessons updated for {args.agent}: {len(kept)} kept")


def main(argv=None):
    raw = list(argv) if argv is not None else None
    # Backward-compatible flat args: python run.py --case ... --market ...
    probe = raw if raw is not None else __import__("sys").argv[1:]
    if probe and probe[0] not in {"run", "review", "lessons", "-h", "--help"}:
        legacy = argparse.ArgumentParser(description="Run the SME loan navigator.")
        legacy.add_argument("--case", required=True)
        legacy.add_argument("--market", required=True)
        legacy.add_argument("--mock-llm", action="store_true")
        legacy.add_argument("--answers-file", default=None)
        legacy_args = legacy.parse_args(probe)
        run_path = pipeline.run_case(
            legacy_args.case, legacy_args.market, mock_llm=legacy_args.mock_llm,
            owner_answers=_load_owner_answers(legacy_args.answers_file),
        )
        print(run_path)
        return

    parser = argparse.ArgumentParser(description="Run the SME loan navigator.")
    sub = parser.add_subparsers(dest="command")

    run_p = sub.add_parser("run", help="Run a case")
    run_p.add_argument("--case", required=True)
    run_p.add_argument("--market", required=True)
    run_p.add_argument("--mock-llm", action="store_true")
    run_p.add_argument("--answers-file", default=None)
    run_p.set_defaults(func=_cmd_run)

    review_p = sub.add_parser("review", help="Review a pending run")
    review_p.add_argument("--run", required=True, help="Path to run folder")
    review_p.add_argument("--show", action="store_true")
    review_p.add_argument("--approve", action="store_true")
    review_p.add_argument("--reject", action="store_true")
    review_p.add_argument("--edit", action="store_true")
    review_p.add_argument("--agent", default="")
    review_p.add_argument("--field", default="")
    review_p.add_argument("--before", default="")
    review_p.add_argument("--after", default="")
    review_p.add_argument("--reason", default="")
    review_p.add_argument("--pdf", action="store_true")
    review_p.set_defaults(func=_cmd_review)

    lessons_p = sub.add_parser("lessons", help="Draft/review lessons from corrections")
    lessons_p.add_argument("--run", required=True)
    lessons_p.add_argument("--agent", default="")
    lessons_p.add_argument("--approve", nargs="*", default=[])
    lessons_p.add_argument("--discard", nargs="*", default=[])
    lessons_p.set_defaults(func=_cmd_lessons)

    args = parser.parse_args(probe)
    if not getattr(args, "command", None):
        parser.print_help()
        return
    args.func(args)


if __name__ == "__main__":
    main()
