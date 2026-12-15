"""Thin CLI wrapper around pipeline.run_case. No business logic here."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


import pipeline


def _load_owner_answers(path):
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("answers file must contain a JSON object keyed by question ID")
    return data


def main():
    parser = argparse.ArgumentParser(description="Run the SME loan navigator.")
    parser.add_argument("--case", required=True, help="Path to the case directory")
    parser.add_argument(
        "--market", required=True, help="Market name, e.g. singapore or thailand"
    )
    parser.add_argument(
        "--mock-llm",
        action="store_true",
        help="Use fixtures for LLM calls instead of the API",
    )
    parser.add_argument(
        "--answers-file",
        default=None,
        help="JSON file of owner answers keyed by question ID",
    )
    args = parser.parse_args()

    owner_answers = _load_owner_answers(args.answers_file)
    run_path = pipeline.run_case(
        args.case, args.market, mock_llm=args.mock_llm, owner_answers=owner_answers
    )
    print(run_path)


if __name__ == "__main__":
    main()
