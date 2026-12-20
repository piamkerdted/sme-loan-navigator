"""Revision rules: low/high bounds stay fixed and gates never improve."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import yaml

import pipeline
import tools
from agents import base, orchestrator
from agents.savings import (
    REVISION_ASSUMPTIONS,
    WIDTH_REASON,
    SavingsAgent,
    SavingsInput,
    _gate_improved,
)


def _answers():
    return {k: "ok" for k in ["q_unit_error", "q_missing_bills", "q_spike", "q_duplicate", "q_totals"]}


def _make_ctx(tmp_path, gates, *, roof_area_m2=20000):
    case_dir = tmp_path / "case"
    (case_dir / "bills").mkdir(parents=True)
    (case_dir / "owner_info.yaml").write_text(
        f"synthetic: true\nroof_area_m2: {roof_area_m2}\n", encoding="utf-8"
    )
    return base.RunContext(
        case_dir=case_dir,
        market="singapore",
        mock_llm=True,
        run_dir=tmp_path / "run",
        gates=gates,
    )


def _make_log():
    return base.RunLog(
        run_id="20261220_case_run1",
        case="case",
        market="singapore",
        created_at=base.now(),
        mock_llm=True,
        status="running",
    )


def _baseline():
    return {
        "totals": {"kwh": {"value": 200000.0}, "cost": {"value": 50000.0}},
        "missing_months": [],
        "months_expected": [f"2026-{m:02d}" for m in range(1, 13)],
    }


def _completeness():
    return {"completeness": {"value": 1.0}, "months_present": 12, "months_expected": 12}


def test_width_failure_stays_not_recommended_after_response(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    # Use a deliberately wide bound so this test still covers the width-failure path.
    wide = yaml.safe_load(Path("config/singapore.yaml").read_text(encoding="utf-8"))
    wide["pv"]["annual_generation_kwh_per_kwp"]["value"] = {"low": 1100, "base": 1250, "high": 1500}
    monkeypatch.setattr(tools, "_market_config", lambda market: wide)
    run = Path(pipeline.run_case(
        "cases/synthetic/sg_demo_sme", "singapore", mock_llm=True, owner_answers=_answers()
    ))
    log = json.loads((run / "run_log.json").read_text(encoding="utf-8"))

    savings_traces = [t for t in log["traces"] if t["agent"] == "savings"]
    assert len(savings_traces) == 2
    model, response = savings_traces

    assert response["output"]["verdict"] == "not recommended now"
    assert WIDTH_REASON in response["output"]["reasons"]
    assert response["output"]["gate_results"]["max_savings_range_width"]["pass"] is False
    assert model["output"]["ranges"]["low"]["annual_savings"] == response["output"]["ranges"]["low"]["annual_savings"]
    assert model["output"]["ranges"]["high"]["annual_savings"] == response["output"]["ranges"]["high"]["annual_savings"]
    assert response["output"]["revision"] == {}

    financing = next(t for t in log["traces"] if t["agent"] == "financing")
    assert financing["status"] == "skipped"
    assert WIDTH_REASON in financing["output"]["reason"]

    challenge_trace = next(
        t for t in log["traces"]
        if t["agent"] == "qa_redteam" and (t["inputs"] or {}).get("mode") == "challenge"
    )
    width_challenge = next(
        c for c in challenge_trace["output"]["challenges"]
        if c["type"] == "savings_range_width"
    )
    width_response = next(
        r for r in response["output"]["responses"]
        if r["id"] == width_challenge["id"]
    )
    assert "cannot be resolved by a revision" in width_response["response"].lower()
    assert width_response["revision"] is False


def test_revision_keeps_true_low_high_and_does_not_improve_a_gate(tmp_path, monkeypatch):
    original = yaml.safe_load(Path("config/singapore.yaml").read_text(encoding="utf-8"))
    cfg = copy.deepcopy(original)
    # High capex makes payback fail before revision, so a revision is attempted.
    cfg["pv"]["capex_per_kwp"]["value"] = {"low": 1800, "base": 2000, "high": 2400}
    cfg["pv"]["annual_generation_kwh_per_kwp"]["value"] = {"low": 1200, "base": 1250, "high": 1300}
    cfg["pv"]["self_consumption_share"]["value"] = {"low": 0.83, "base": 0.85, "high": 0.87}
    cfg["pv"]["export_credit_per_kwh"]["value"] = {"low": 0.153, "base": 0.163, "high": 0.173}
    monkeypatch.setattr(tools, "_market_config", lambda market: cfg)

    gates = orchestrator.load_gates()
    ctx = _make_ctx(tmp_path, gates)
    log = _make_log()
    agent = SavingsAgent()

    agent.run(
        SavingsInput(baseline=_baseline(), completeness=_completeness()),
        log,
        ctx,
    )
    model = log.traces[-1].output
    assert model["gate_results"]["max_savings_range_width"]["pass"] is True

    agent.run(
        SavingsInput(
            baseline=_baseline(),
            completeness=_completeness(),
            mode="respond",
            challenge=[{
                "id": "ch_optimistic_assumptions",
                "type": "optimistic_assumptions",
                "message": "The high case relies on optimistic assumptions.",
            }],
            previous_output=model,
        ),
        log,
        ctx,
    )
    response = log.traces[-1].output

    for case in ("low", "high"):
        assert response["ranges"][case]["annual_savings"] == model["ranges"][case]["annual_savings"]
        assert response["ranges"][case]["assumption_buckets"] == model["ranges"][case]["assumption_buckets"]

    assert response["revision"]["applied"] is True
    assert response["revision"]["scope"] == "base_only"
    assert response["revision"]["assumption_buckets"] == REVISION_ASSUMPTIONS
    assert all(not change["improved"] for change in response["revision"]["gate_changes"].values())
    assert response["ranges"]["base"]["payback_years"] >= model["ranges"]["base"]["payback_years"]


def test_gate_improvement_detector_rejects_and_allows_correctly():
    improved, changes = _gate_improved(
        {"worth_it": {"actual": 3.0, "pass": True}},
        {"worth_it": {"actual": 2.0, "pass": True}},
    )
    assert improved is True
    assert changes["worth_it"]["improved"] is True

    improved, changes = _gate_improved(
        {"worth_it": {"actual": 3.0, "pass": True}},
        {"worth_it": {"actual": 4.0, "pass": False}},
    )
    assert improved is False
    assert changes["worth_it"]["improved"] is False

    improved, _ = _gate_improved(
        {"max_savings_range_width": {"actual": 0.4, "pass": True}},
        {"max_savings_range_width": {"actual": 0.5, "pass": False}},
    )
    assert improved is False


def test_gate_results_lists_every_configured_gate():
    gates = orchestrator.load_gates()
    result = tools.pv_model(
        "singapore",
        annual_kwh=200000,
        annual_bill=50000,
        system_kwp=100,
        gates=gates,
    )
    assert set(gates).issubset(result["gate_results"])
    for name in gates:
        gate = result["gate_results"][name]
        assert "actual" in gate
        assert "limit" in gate
        assert "pass" in gate


def test_sg_demo_sme_2_reaches_recommended_and_financing(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    run = Path(pipeline.run_case("cases/synthetic/sg_demo_sme_2", "singapore", mock_llm=True))
    log = json.loads((run / "run_log.json").read_text(encoding="utf-8"))

    savings_traces = [t for t in log["traces"] if t["agent"] == "savings"]
    assert savings_traces
    for trace in savings_traces:
        out = trace["output"]
        assert out["verdict"] == "recommended"
        low = out["ranges"]["low"]["annual_savings"]
        base = out["ranges"]["base"]["annual_savings"]
        high = out["ranges"]["high"]["annual_savings"]
        assert low <= base <= high
        assert out["gate_results"]["max_savings_range_width"]["pass"] is True

    financing = next(t for t in log["traces"] if t["agent"] == "financing")
    assert financing["status"] == "ok"
    assert financing["output"]["options"]

    founder = next(t for t in log["traces"] if t["agent"] == "founder_review")
    assert founder["output"]["savings_verdict"] == "recommended"
