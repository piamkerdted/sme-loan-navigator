from tools import compute_scope2, completeness, monthly_summary


def test_compute_scope2_uses_config_and_records_source():
    r = compute_scope2(1000, "singapore")
    assert r["kg_co2e"]["value"] == 402.0
    assert r["grid_factor"]["source_file"] == "config/singapore.yaml"
    assert r["grid_factor"]["source"]
    assert r["grid_factor"]["year"] == "2024"


def test_completeness_gate():
    r = completeness(["2026-01", "2026-02"], months_expected=12, min_completeness=0.9)
    assert r["months_present"] == 2
    assert r["meets_min_completeness"] is False


def test_monthly_summary_flags_and_totals():
    records = [
        {"period": "2026-01", "kwh": 100, "cost": 10, "source_file": "a.pdf", "source_page": 1},
        {"period": "2026-01", "kwh": 100, "cost": 10, "source_file": "a_dup.pdf", "source_page": 1},
        {"period": "2026-02", "kwh": 2, "cost": 20, "source_file": "b.pdf", "source_page": 1, "printed_unit": "MWh"},
    ]
    r = monthly_summary(records, months_expected=["2026-01", "2026-02", "2026-03"])
    assert r["totals"]["kwh"]["value"] == 2100
    assert any(f["type"] == "duplicate_period" for f in r["qa_flags"])
    assert any(f["type"] == "unit_mismatch" for f in r["qa_flags"])
    assert any(f["type"] == "missing_month" for f in r["qa_flags"])
