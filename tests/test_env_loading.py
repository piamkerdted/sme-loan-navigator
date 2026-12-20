"""Env loading and mock-mode gates.

All .env files in this module are synthetic fixtures created in tmp_path.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from bill_pdf_support import write_clean_bills
import pipeline
from agents import base, orchestrator
from web_support import env_mock_llm

FULL_GATES = {
    "worth_it": 5,
    "affordability": 0.80,
    "min_dscr_low_case": 1.10,
    "min_completeness": 0.9,
    "max_estimated_share": 0.10,
    "max_owner_question_rounds": 2,
    "max_savings_range_width": 0.50,
    "min_eligibility_evidence": 1.0,
    "min_options_shown": 2,
}


def make_case(tmp_path):
    case_dir = tmp_path / "synthetic_case"
    (case_dir / "bills").mkdir(parents=True)
    (case_dir / "owner_info.yaml").write_text("synthetic: true\n", encoding="utf-8")
    return case_dir


def fake_call_llm(agent, prompt, *, mock_llm, fixtures=None, attachments=None, run_log=None, max_retries=3):
    """Return fixtures without a network call, even when mock mode is off."""
    table = base.MOCK_FIXTURES if fixtures is None else fixtures
    return copy.deepcopy(table[agent])


def _prepare_run(tmp_path, monkeypatch, env_text):
    env_path = tmp_path / ".env"
    env_path.write_text(env_text, encoding="utf-8")
    runs_dir = tmp_path / "runs"
    monkeypatch.setattr(base, "ENV_PATH", env_path)
    monkeypatch.setattr(orchestrator, "RUNS_DIR", runs_dir)
    monkeypatch.setattr(orchestrator, "load_gates", lambda: dict(FULL_GATES))
    monkeypatch.setattr(base, "call_llm", fake_call_llm)
    monkeypatch.delenv("APP_MOCK_LLM", raising=False)
    base.load_env(env_path)
    case_dir = make_case(tmp_path)
    write_clean_bills(case_dir)
    return env_path, runs_dir, case_dir


def test_dotenv_app_mock_llm_one_sets_mock_mode_in_run_log(tmp_path, monkeypatch):
    _, _, case_dir = _prepare_run(
        tmp_path, monkeypatch, "APP_MOCK_LLM=1\nLLM_MODEL=test-model\nLLM_API_KEY=test-key\n"
    )

    run_dir = Path(pipeline.run_case(case_dir, "singapore", mock_llm=False))
    log = json.loads((run_dir / "run_log.json").read_text(encoding="utf-8"))

    assert log["mock_llm"] is True


@pytest.mark.parametrize("env_text", [
    "LLM_MODEL=test-model\nLLM_API_KEY=test-key\n",
    "APP_MOCK_LLM=0\nLLM_MODEL=test-model\nLLM_API_KEY=test-key\n",
])
def test_unset_or_zero_app_mock_llm_leaves_mock_mode_off(tmp_path, monkeypatch, env_text):
    _, _, case_dir = _prepare_run(tmp_path, monkeypatch, env_text)

    assert env_mock_llm() is False
    run_dir = Path(pipeline.run_case(case_dir, "singapore", mock_llm=False))
    log = json.loads((run_dir / "run_log.json").read_text(encoding="utf-8"))

    assert log["mock_llm"] is False


def test_command_line_value_wins_over_dotenv(tmp_path, monkeypatch):
    env_path = tmp_path / ".env"
    env_path.write_text("APP_MOCK_LLM=0\n", encoding="utf-8")
    monkeypatch.setenv("APP_MOCK_LLM", "1")
    monkeypatch.setattr(base, "ENV_PATH", env_path)

    base.load_env(env_path)

    assert env_mock_llm() is True


def test_missing_llm_config_blocks_without_creating_run_folder(tmp_path, monkeypatch):
    _, runs_dir, case_dir = _prepare_run(
        tmp_path, monkeypatch, "APP_MOCK_LLM=0\n"
    )
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    with pytest.raises(ValueError, match="Missing required LLM config"):
        pipeline.run_case(case_dir, "singapore", mock_llm=False)

    assert not runs_dir.exists() or not any(runs_dir.iterdir())
