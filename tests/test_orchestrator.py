"""Orchestrator creates the run folder/log and respects the gates."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import run as cli
from agents import base, orchestrator
from agents.qa_redteam import QARedteamAgent, QARedteamOutput
from agents.savings import SavingsAgent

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
    case_dir = tmp_path / "sg_demo"
    (case_dir / "bills").mkdir(parents=True)
    (case_dir / "owner_info.yaml").write_text("synthetic: true\n", encoding="utf-8")
    return case_dir


def complete_intake_fixture():
    records = []
    for month in range(1, 13):
        period = f"2026-{month:02d}"
        records.append({
            "period": period,
            "kwh": 1,
            "cost": 1,
            "tariff_band": None,
            "source_file": f"bill_{period}.pdf",
            "source_page": 1,
            "printed_unit": "kWh",
        })
    return {
        "tool_calls": [],
        "output": {
            "bill_records": records,
            "months_expected": [f"2026-{m:02d}" for m in range(1, 13)],
            "notes": "complete mock extraction",
        },
    }


def read_log(run_path):
    return json.loads((Path(run_path) / "run_log.json").read_text(encoding="utf-8"))


def test_run_case_creates_folder_and_log(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    case_dir = make_case(tmp_path)
    monkeypatch.setitem(base.MOCK_FIXTURES, "intake", complete_intake_fixture())

    run_path = orchestrator.run_case(case_dir, "singapore", mock_llm=True)

    assert Path(run_path).is_dir()
    assert Path(run_path).name.endswith(f"_{case_dir.name}_run1")

    log = read_log(run_path)
    assert log["status"] == "pending_review"
    assert log["mock_llm"] is True
    assert log["case"] == case_dir.name

    agents = [t["agent"] for t in log["traces"]]
    assert agents == [
        "intake",
        "qa_redteam",
        "savings",
        "qa_redteam",
        "savings",
        "financing",
        "reporter",
        "founder_review",
        "orchestrator",
    ]
    financing = next(t for t in log["traces"] if t["agent"] == "financing")
    assert financing["status"] == "skipped"
    assert financing["output"]["savings_verdict"] in (None, "", "not recommended", "needs more data", "not recommended now")
    assert (Path(run_path) / "draft" / "owner_summary.md").is_file()
    assert (Path(run_path) / "draft" / "application_pack.md").is_file()
    assert not (Path(run_path) / "owner_summary.md").exists()
    assert not (Path(run_path) / "application_pack.md").exists()


def test_second_run_increments(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    case_dir = make_case(tmp_path)

    first = orchestrator.run_case(case_dir, "singapore", mock_llm=True)
    second = orchestrator.run_case(case_dir, "singapore", mock_llm=True)

    assert Path(first).name.endswith("_run1")
    assert Path(second).name.endswith("_run2")


def test_owner_question_loop_respects_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(orchestrator, "load_gates", lambda: dict(FULL_GATES))
    case_dir = make_case(tmp_path)

    calls = {"qa": 0}

    def fake_run(self, inputs, run_log, ctx):
        if inputs.mode == "qa":
            calls["qa"] += 1
            return QARedteamOutput(owner_questions=["please clarify"])
        return QARedteamOutput(owner_questions=[])

    monkeypatch.setattr(QARedteamAgent, "run", fake_run)

    run_path = orchestrator.run_case(case_dir, "singapore", mock_llm=True)
    cap = FULL_GATES["max_owner_question_rounds"]

    # one initial QA pass plus at most `cap` owner rounds
    assert calls["qa"] == cap + 1

    flow = read_log(run_path)["traces"][-1]["output"]["flow"]
    assert flow.count("qa_redteam:owner_round") == cap


def test_blank_gate_blocks_before_agents(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    gates = dict(FULL_GATES)
    gates["min_completeness"] = None
    monkeypatch.setattr(orchestrator, "load_gates", lambda: gates)
    case_dir = make_case(tmp_path)

    run_path = orchestrator.run_case(case_dir, "singapore", mock_llm=True)
    log = read_log(run_path)

    assert log["status"] == "blocked"
    assert [t["agent"] for t in log["traces"]] == ["orchestrator"]
    assert "min_completeness" in log["traces"][-1]["output"]["missing_gates"]


def test_low_completeness_blocks_before_savings(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(orchestrator, "load_gates", lambda: dict(FULL_GATES))
    case_dir = make_case(tmp_path)

    def fake_qa(self, inputs, run_log, ctx):
        if inputs.mode == "qa":
            return QARedteamOutput(
                flags=[{
                    "type": "completeness_below_gate",
                    "severity": "blocker",
                    "evidence": {"tool": "completeness"},
                }],
                blocked=True,
                owner_questions=[],
            )
        return QARedteamOutput()

    monkeypatch.setattr(QARedteamAgent, "run", fake_qa)
    monkeypatch.setattr(
        SavingsAgent,
        "run",
        lambda *args, **kwargs: pytest.fail("savings must not run after a block"),
    )

    run_path = orchestrator.run_case(case_dir, "singapore", mock_llm=True)
    log = read_log(run_path)

    assert log["status"] == "blocked"
    flow = log["traces"][-1]["output"]["flow"]
    assert "savings" not in flow
    assert any(t["agent"] == "founder_review" and t["status"] == "blocked" for t in log["traces"])


def test_owner_question_limit_escalates_to_founder(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(orchestrator, "load_gates", lambda: dict(FULL_GATES))
    case_dir = make_case(tmp_path)

    def fake_qa(self, inputs, run_log, ctx):
        if inputs.mode == "qa":
            return QARedteamOutput(
                owner_questions=[{
                    "id": "q_test",
                    "text": "Can you clarify?",
                    "flag_type": "missing_month",
                    "evidence": {},
                }]
            )
        return QARedteamOutput()

    monkeypatch.setattr(QARedteamAgent, "run", fake_qa)

    run_path = orchestrator.run_case(case_dir, "singapore", mock_llm=True)
    log = read_log(run_path)

    assert log["status"] == "blocked"
    flow = log["traces"][-1]["output"]["flow"]
    assert flow.count("qa_redteam:owner_round") == FULL_GATES["max_owner_question_rounds"]
    assert "savings" not in flow
    founder = next(t for t in log["traces"] if t["agent"] == "founder_review")
    assert founder["status"] == "escalated"
    assert founder["output"]["verdict"] == "escalated to founder"


def test_supplied_owner_answers_skip_question_loop(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(orchestrator, "load_gates", lambda: dict(FULL_GATES))
    case_dir = make_case(tmp_path)
    calls = {"qa": 0}

    def fake_qa(self, inputs, run_log, ctx):
        if inputs.mode == "qa":
            calls["qa"] += 1
        if inputs.mode == "qa" and not inputs.owner_answers:
            return QARedteamOutput(
                owner_questions=[{"id": "q_test", "text": "Can you clarify?", "evidence": {}}]
            )
        return QARedteamOutput()

    monkeypatch.setattr(QARedteamAgent, "run", fake_qa)

    run_path = orchestrator.run_case(
        case_dir,
        "singapore",
        mock_llm=True,
        owner_answers={"q_test": "yes"},
    )
    log = read_log(run_path)

    assert calls["qa"] == 1
    assert log["status"] == "pending_review"
    assert "qa_redteam:owner_round" not in log["traces"][-1]["output"]["flow"]


def test_run_cli_reads_answers_file(tmp_path, monkeypatch):
    answers_file = tmp_path / "answers.json"
    answers_file.write_text(json.dumps({"q_unit_error": "confirmed"}), encoding="utf-8")
    captured = {}

    def fake_run_case(case, market, mock_llm=False, owner_answers=None):
        captured.update({
            "case": case,
            "market": market,
            "mock_llm": mock_llm,
            "owner_answers": owner_answers,
        })
        return "run/path"

    monkeypatch.setattr(cli.pipeline, "run_case", fake_run_case)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run.py",
            "--case",
            "case/path",
            "--market",
            "singapore",
            "--answers-file",
            str(answers_file),
        ],
    )

    cli.main()
    assert captured["owner_answers"] == {"q_unit_error": "confirmed"}
