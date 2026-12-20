"""Deterministic bill PDF parser tests.

answer_key.json is test-only ground truth; the parser itself never reads it.
"""

import json
from pathlib import Path

from bill_pdf_support import write_bill, write_clean_bills
from tools import parse_bill_pdfs


ROOT = Path(__file__).resolve().parents[1]
SG_CASE = ROOT / "cases" / "synthetic" / "sg_demo_sme"
SG_BILLS = SG_CASE / "bills"


def _bill_lines(
    period="2026-05",
    consumption="1000 kWh",
    tariff="0.30 SGD/kWh",
    charge="SGD 300.00",
):
    return [
        f"Billing period: {period}-01 to {period}-31 ({period})",
        f"Consumption: {consumption}",
        f"Tariff: {tariff}",
        f"Energy charge: {charge}",
    ]


def test_parser_never_reads_answer_key(monkeypatch):
    original_read_text = Path.read_text

    def guarded_read_text(self, *args, **kwargs):
        if self.name == "answer_key.json":
            raise AssertionError("the parser must not read answer_key.json")
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", guarded_read_text)
    parsed = parse_bill_pdfs([str(p) for p in sorted(SG_BILLS.glob("*.pdf"))])

    assert len(parsed["bill_records"]) == 12
    assert parsed["synthetic"] is True
    assert parsed["months_expected"][0] == "2026-01"
    assert parsed["months_expected"][-1] == "2026-12"


def test_missing_fields_return_no_value(tmp_path):
    partial = write_bill(
        tmp_path / "partial.pdf",
        ["Billing period: 2026-05-01 to 2026-05-31 (2026-05)"],
    )
    rec = parse_bill_pdfs([str(partial)])["bill_records"][0]
    assert rec["period"] == "2026-05"
    assert rec["kwh"] is None
    assert rec["cost"] is None
    assert rec["tariff_band"] is None
    assert rec["source_page"] == 1
    assert "consumption not parsed" in rec["notes"]
    assert "tariff not parsed" in rec["notes"]
    assert "energy charge not parsed" in rec["notes"]

    blank = write_bill(tmp_path / "blank.pdf", ["Some unrelated text"])
    blank_rec = parse_bill_pdfs([str(blank)])["bill_records"][0]
    assert blank_rec["period"] is None
    assert blank_rec["kwh"] is None
    assert blank_rec["source_page"] is None


def test_reconciliation_tolerances(tmp_path):
    ok = write_bill(tmp_path / "ok.pdf", _bill_lines())
    bad = write_bill(tmp_path / "bad.pdf", _bill_lines(charge="SGD 400.00"))
    conv_ok = write_bill(tmp_path / "conv_ok.pdf", _bill_lines(consumption="1 MWh"))
    conv_bad = write_bill(
        tmp_path / "conv_bad.pdf",
        _bill_lines(consumption="1 MWh", charge="SGD 310.00"),
    )

    parsed = parse_bill_pdfs([str(p) for p in (ok, bad, conv_ok, conv_bad)])
    by_file = {r["source_file"]: r for r in parsed["bill_records"]}

    assert by_file["ok.pdf"]["reconciliation"]["within_tolerance"] is True
    assert by_file["ok.pdf"]["reconciliation"]["tolerance_ratio"] == 0.01
    assert by_file["bad.pdf"]["reconciliation"]["within_tolerance"] is False
    assert by_file["conv_ok.pdf"]["reconciliation"]["tolerance_ratio"] == 0.001
    assert by_file["conv_bad.pdf"]["reconciliation"]["within_tolerance"] is False

    reconciliation_flags = [f for f in parsed["qa_flags"] if f["type"] == "charge_reconciliation"]
    assert {f["source_file"] for f in reconciliation_flags} == {"bad.pdf", "conv_bad.pdf"}

    assert by_file["conv_ok.pdf"]["kwh"]["value"] == 1000
    assert by_file["conv_ok.pdf"]["printed_unit_original"] == "MWh"
    assert by_file["conv_ok.pdf"]["reconciliation"]["within_tolerance"] is True


def test_synthetic_flag_comes_from_bill_text(tmp_path, monkeypatch):
    from agents import orchestrator
    import pipeline

    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    case_dir = tmp_path / "case"
    case_dir.mkdir(parents=True, exist_ok=True)
    (case_dir / "owner_info.yaml").write_text(
        "synthetic: false\nmarket: singapore\n", encoding="utf-8"
    )
    write_clean_bills(case_dir, synthetic=True)

    run_dir = Path(pipeline.run_case(case_dir, "singapore", mock_llm=True))
    run_log = json.loads((run_dir / "run_log.json").read_text(encoding="utf-8"))

    assert run_log["synthetic"] is True
    assert "SYNTHETIC" in (run_dir / "draft" / "owner_summary.md").read_text(encoding="utf-8")
