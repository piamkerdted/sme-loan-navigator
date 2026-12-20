import json
from pathlib import Path

from agents.base import RunContext, RunLog, now
from agents.intake import IntakeAgent, IntakeInput


ROOT = Path(__file__).resolve().parents[1]
TOLERANCE = 0.001  # 0.1%


def make_log(case="sg_demo_sme", market="singapore"):
    return RunLog(
        run_id="test_intake",
        case=case,
        market=market,
        created_at=now(),
        mock_llm=True,
        status="running",
        gates={"min_completeness": 0.9},
    )


def load_answer_key(case_name: str) -> dict:
    return json.loads((ROOT / "cases" / "synthetic" / case_name / "answer_key.json").read_text(encoding="utf-8"))


def _close(actual: float, expected: float) -> bool:
    return abs(actual - expected) <= abs(expected) * TOLERANCE


def _run_intake(case_name, market, tmp_path):
    case_dir = ROOT / "cases" / "synthetic" / case_name
    ctx = RunContext(
        case_dir=case_dir,
        market=market,
        mock_llm=True,
        run_dir=tmp_path / "run",
        gates={"min_completeness": 0.9},
    )
    log = make_log(case_name, market)
    out = IntakeAgent().run(IntakeInput(case_dir=str(case_dir), market=market), log, ctx)
    return out


def test_intake_sg_matches_answer_key_mock(tmp_path):
    answer_key = load_answer_key("sg_demo_sme")
    out = _run_intake("sg_demo_sme", "singapore", tmp_path)

    by_file = {r["source_file"]: r for r in out.bill_records}
    assert len(by_file) == 12
    for bill in answer_key["bills"]:
        rec = by_file.get(bill["filename"])
        assert rec is not None, f"missing record for {bill['filename']}"
        assert rec["period"] == bill["period"]
        assert rec["source_page"] == 1
        assert rec["kwh"]["unit"] == "kWh"
        assert rec["cost"]["unit"] == answer_key["currency"]
        expected_kwh = (
            bill["correct_kwh"]
            if bill["printed_unit"] == "kWh"
            else bill["printed_consumption"] * 1000
        )
        assert rec["kwh"]["value"] == expected_kwh
        assert rec["cost"]["value"] == bill["printed_cost"]
        assert rec["tariff_band"]["value"] == answer_key["tariff_per_kwh"]
        assert rec["counts_toward_totals"] == bill["counts_toward_totals"]

    assert len(out.monthly_summary["months_present"]) == 11
    assert out.completeness["months_present"] == 11
    assert out.completeness["months_expected"] == len(answer_key["months_expected"])
    assert round(out.completeness["completeness"]["value"], 4) == 0.9167

    flags = out.monthly_summary["qa_flags"]
    assert any(f["type"] == "duplicate_period" and f["period"] == "2026-03" for f in flags)
    assert any(f["type"] == "missing_month" and f["period"] == "2026-12" for f in flags)
    assert any(f["type"] == "unit_mismatch" and f["period"] == "2026-07" for f in flags)
    assert any(f["type"] == "consumption_spike" and f["period"] == "2026-09" for f in flags)

    july = by_file["sg_demo_sme_2026-07.pdf"]
    assert july["printed_unit_original"] == "MWh"
    assert _close(july["kwh"]["value"], 42400)

    totals = out.monthly_summary["totals"]
    assert _close(totals["kwh"]["value"], answer_key["totals"]["correct_kwh"])
    assert _close(totals["cost"]["value"], answer_key["totals"]["correct_cost"])
    assert out.synthetic is True


def test_intake_th_matches_answer_key_mock_and_labeled_synthetic(tmp_path):
    answer_key = load_answer_key("th_demo_sme")
    out = _run_intake("th_demo_sme", "thailand", tmp_path)

    by_file = {r["source_file"]: r for r in out.bill_records}
    assert len(by_file) == 12
    for bill in answer_key["bills"]:
        rec = by_file.get(bill["filename"])
        assert rec is not None, f"missing record for {bill['filename']}"
        expected_kwh = (
            bill["correct_kwh"]
            if bill["printed_unit"] == "kWh"
            else bill["printed_consumption"] * 1000
        )
        assert rec["kwh"]["value"] == expected_kwh
        assert rec["cost"]["value"] == bill["printed_cost"]
        assert rec["counts_toward_totals"] == bill["counts_toward_totals"]

    assert len(out.monthly_summary["months_present"]) == 11
    assert round(out.completeness["completeness"]["value"], 4) == answer_key["coverage"]["completeness"]
    assert "synthetic" in out.notes.lower()
    assert out.synthetic is True

    totals = out.monthly_summary["totals"]
    assert _close(totals["kwh"]["value"], answer_key["totals"]["correct_kwh"])
    assert _close(totals["cost"]["value"], answer_key["totals"]["correct_cost"])
