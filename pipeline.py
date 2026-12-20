"""Thin entry point: delegates a case run to the agent orchestrator.

Per AGENTS.md, no business logic lives in app.py or run.py. pipeline.run_case
keeps the documented signature and returns the created run folder path.
"""

from __future__ import annotations

import os

from agents.orchestrator import run_case as _run_case


def run_case(case_dir, market, mock_llm=False, owner_answers=None, progress_callback=None, pause_for_input=False, question_round=0):
    """Run a case end to end and return the created run folder path.

    Args:
        case_dir: Path to the case directory (bills + owner_info.yaml).
        market: Market name, e.g. "singapore" or "thailand".
        mock_llm: When True, LLM calls return fixtures instead of the API.
        owner_answers: Optional dict of owner answers keyed by question ID.
        progress_callback: Optional callable(agent, state).
        question_round: Owner-question round number carried across website reruns.

    Returns:
        str path to the run folder under runs/.
    """
    import os
    if str(os.environ.get("APP_MOCK_LLM", "")).strip() == "1":
        mock_llm = True
    return _run_case(
        case_dir,
        market,
        mock_llm=mock_llm,
        owner_answers=owner_answers,
        progress_callback=progress_callback,
        pause_for_input=pause_for_input,
        question_round=question_round,
    )


def review_run(run_dir, approve=False, reject=False, reason="", edit=None, export_pdf=False, show=False):
    """Thin wrapper for founder review actions."""
    import review as review_mod

    result = {}
    if show or not (approve or reject or edit):
        result["summary"] = review_mod.review_summary(run_dir)
    if edit:
        result["correction"] = review_mod.edit_run_field(run_dir, **edit)
    if reject:
        result["review"] = review_mod.reject_run(run_dir, reason=reason)
    if approve:
        result["review"] = review_mod.approve_run(run_dir, export_pdf=export_pdf)
    return result
