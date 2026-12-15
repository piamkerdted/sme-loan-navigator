import json
from dataclasses import asdict
from pathlib import Path

import pytest

from agents import base
from agents.base import RunContext, RunLog, now
from agents.intake import IntakeAgent, IntakeInput
from agents.qa_redteam import QARedteamAgent, QARedteamInput


ROOT = Path(__file__).resolve().parents[1]
GATES = {"min_completeness": 0.9, "max_owner_question_rounds": 2}


def answer_key(case_name):
    path = ROOT / "cases" / "synthetic" / case_name / "answer_key.json"
    return json.loads(path.read_text(encoding="utf-8"))


def intake_fixture(key):
    records = []
    for bill in key["bills"]:
        records.append({
            "period": bill["period"],
            "kwh": bill["printed_consumption"],
            "cost": bill["printed_cost"],
            "tariff_band": None,
            "source_file": bill["filename"],
            "source_page": 1,
            "printed_unit": bill["printed_unit"],
        })
    return {
        "tool_calls": [],
        "output": {
            "bill_records": records,
            "months_expected": key["months_expected"],
            "notes": "mock extraction from answer key",
        },
    }


def run_qa_for_case(case_name, tmp_path, monkeypatch, owner_answers=None):
    key = answer_key(case_name)
    monkeypatch.setitem(base.MOCK_FIXTURES, "intake", intake_fixture(key))

    ctx = RunContext(
        case_dir=ROOT / "cases" / "synthetic" / case_name,
        market=key["market"],
        mock_llm=True,
        run_dir=tmp_path / "run",
        gates=GATES,
    )
    log = RunLog(
        run_id="qa_test",
        case=case_name,
        market=key["market"],
        created_at=now(),
        mock_llm=True,
        status="running",
        gates=GATES,
    )

    intake_out = IntakeAgent().run(
        IntakeInput(case_dir=str(ctx.case_dir), market=key["market"]), log, ctx
    )
    tool_results = [call for call in log.traces[-1].tool_calls if isinstance(call, dict)]

    qa_out = QARedteamAgent().run(
        QARedteamInput(
            mode="qa",
            intake_output=asdict(intake_out),
            tool_results=tool_results,
            owner_answers=owner_answers or {},
            gates=GATES,
        ),
        log,
        ctx,
    )
    return key, qa_out


@pytest.mark.parametrize("case_name", ["sg_demo_sme", "th_demo_sme"])
def test_qa_catches_all_four_injected_errors(case_name, tmp_path, monkeypatch):
    key, qa_out = run_qa_for_case(case_name, tmp_path, monkeypatch)

    by_type = {flag["type"]: flag for flag in qa_out.flags}
    expected = {"missing_month", "duplicate_period", "unit_error", "spike"}
    assert expected <= set(by_type), f"missing flags: {expected - set(by_type)}"

    for flag in by_type.values():
        assert flag["severity"] in {"blocker", "warning", "info"}
        assert flag["why_it_matters"].strip()
        assert flag["evidence"]

    missing = key["missing_months"][0]
    unit = next(b for b in key["bills"] if "unit_error" in b["flags"])
    spike = next(b for b in key["bills"] if "unexplained_spike" in b["flags"])
    duplicate = key["duplicates"][0]

    assert by_type["missing_month"]["evidence"]["period"] == missing
    assert by_type["unit_error"]["evidence"]["source_file"] == unit["filename"]
    assert by_type["spike"]["evidence"]["source_file"] == spike["filename"]
    assert duplicate["duplicate_file"] in by_type["duplicate_period"]["evidence"]["source_files"]

    assert qa_out.blocked is False

    question_file = Path(qa_out.owner_questions_path)
    assert question_file.is_file()
    questions = json.loads(question_file.read_text(encoding="utf-8"))["questions"]
    assert len(questions) <= 3
    ids = {q["id"] for q in questions}
    assert {"q_missing_bills", "q_unit_error", "q_spike"} <= ids
    for question in questions:
        assert question["text"].strip()
        assert question["evidence"]
        assert "severity" not in question["text"]
        assert "blocker" not in question["text"]


def test_qa_blocks_on_low_completeness(tmp_path):
    tool_results = [
        {
            "tool": "completeness",
            "result": {
                "months_present": 1,
                "months_expected": 12,
                "completeness": {"value": 0.0833, "unit": "ratio", "tag": "estimated"},
                "min_completeness": 0.9,
                "meets_min_completeness": False,
            },
        },
        {
            "tool": "monthly_summary",
            "result": {"qa_flags": [], "totals_reconciliation": {}},
        },
    ]
    ctx = RunContext(
        case_dir=tmp_path / "case",
        market="singapore",
        mock_llm=True,
        run_dir=tmp_path / "run",
        gates=GATES,
    )
    log = RunLog("qa", "case", "singapore", now(), True, "running")

    out = QARedteamAgent().run(
        QARedteamInput(mode="qa", tool_results=tool_results, gates=GATES),
        log,
        ctx,
    )

    assert out.blocked is True
    flags = {flag["type"]: flag for flag in out.flags}
    assert flags["completeness_below_gate"]["severity"] == "blocker"
    assert any(q["id"] == "q_missing_bills" for q in out.owner_questions)


def test_qa_flags_totals_that_do_not_reconcile(tmp_path):
    tool_results = [
        {
            "tool": "completeness",
            "result": {
                "months_present": 12,
                "months_expected": 12,
                "completeness": {"value": 1.0, "unit": "ratio", "tag": "estimated"},
                "min_completeness": 0.9,
                "meets_min_completeness": True,
            },
        },
        {
            "tool": "monthly_summary",
            "result": {
                "qa_flags": [],
                "totals_reconciliation": {
                    "kwh_sum": 10,
                    "cost_sum": 5,
                    "kwh_matches_sum": False,
                    "cost_matches_sum": True,
                },
            },
        },
    ]
    ctx = RunContext(
        case_dir=tmp_path / "case",
        market="singapore",
        mock_llm=True,
        run_dir=tmp_path / "run",
        gates=GATES,
    )
    log = RunLog("qa", "case", "singapore", now(), True, "running")

    out = QARedteamAgent().run(
        QARedteamInput(mode="qa", tool_results=tool_results, gates=GATES),
        log,
        ctx,
    )

    flags = {flag["type"]: flag for flag in out.flags}
    assert flags["totals_not_reconciled"]["severity"] == "blocker"
    assert out.blocked is True


def test_qa_does_not_repeat_answered_questions(tmp_path, monkeypatch):
    key, qa_out = run_qa_for_case(
        "sg_demo_sme",
        tmp_path / "answered",
        monkeypatch,
        owner_answers={"q_unit_error": "confirmed"},
    )

    ids = {q["id"] for q in qa_out.owner_questions}
    assert "q_unit_error" not in ids
