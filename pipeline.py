"""Thin entry point: delegates a case run to the agent orchestrator.

Per AGENTS.md, no business logic lives in app.py or run.py. pipeline.run_case
keeps the documented signature and returns the created run folder path.
"""

from __future__ import annotations

from agents.orchestrator import run_case as _run_case


def run_case(case_dir, market, mock_llm=False, owner_answers=None):
    """Run a case end to end and return the created run folder path.

    Args:
        case_dir: Path to the case directory (bills + owner_info.yaml).
        market: Market name, e.g. "singapore" or "thailand".
        mock_llm: When True, LLM calls return fixtures instead of the API.
        owner_answers: Optional dict of owner answers keyed by question ID.

    Returns:
        str path to the run folder under runs/.
    """
    return _run_case(
        case_dir, market, mock_llm=mock_llm, owner_answers=owner_answers
    )
