"""Tests for config_validator.

Shipped configs are intentionally blank, so they must fail validation.
All synthetic values below live only inside tmp fixture files; no business
numbers are placed in the real config/ directory.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml

from config_validator import validate_config

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"

TODAY = date(2026, 6, 1)


def write_yaml(path, data):
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def entry(value, source="synthetic-test", effective_date="2026-05-01"):
    return {"value": value, "source": source, "effective_date": effective_date}


def write_gates(tmp_path, review_days_value=60, effective_date="2026-05-01"):
    data = {
        "review_days": {
            "value": review_days_value,
            "source": "synthetic-test",
            "effective_date": effective_date,
        }
    }
    return write_yaml(tmp_path / "gates.yaml", data)


# --- shipped configs -------------------------------------------------------


def test_shipped_market_configs_fail_with_expected_validation_errors():
    allowed_markers = (
        ": value is blank",
        ": blank",
        ": source is missing",
        ": effective_date is missing",
        ": effective_date is not a valid date (YYYY-MM-DD)",
        ": effective_date is stale ",
        ": verified_on is missing",
        ": verified_on is not a valid date (YYYY-MM-DD)",
        ": verified_on is stale ",
        ": effective_date is in the future ",
        ": verified_on is in the future ",
        ": range order invalid ",
        ": share value must be between 0 and 1 inclusive ",
    )
    for name in ("singapore.yaml", "thailand.yaml"):
        errors = validate_config(CONFIG_DIR / name, today=TODAY)
        assert errors, name
        assert not any(e.startswith("review_days:") for e in errors), (name, errors)
        assert all(any(marker in e for marker in allowed_markers) for e in errors), (name, errors)


def test_shipped_gates_are_valid():
    # Gates use 2026-12-13 effective dates; validate at a date after that.
    errors = validate_config(CONFIG_DIR / "gates.yaml", today=date(2026, 12, 20))
    assert errors == []


# --- synthetic fixtures ----------------------------------------------------


def test_valid_config_passes(tmp_path):
    write_gates(tmp_path, review_days_value=60)
    config = write_yaml(
        tmp_path / "market.yaml",
        {"grid_factor_kwh": entry(0.5)},
    )
    assert validate_config(config, today=TODAY) == []


def test_zero_value_is_not_blank(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(tmp_path / "market.yaml", {"tariff": entry(0)})
    assert validate_config(config, today=TODAY) == []


def test_blank_value_fails(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(tmp_path / "market.yaml", {"tariff": entry(None)})
    errors = validate_config(config, today=TODAY)
    assert any("tariff: value is blank" in e for e in errors)


def test_missing_source_fails(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml", {"tariff": entry(0.5, source="")}
    )
    errors = validate_config(config, today=TODAY)
    assert any("tariff: source is missing" in e for e in errors)


def test_missing_effective_date_fails(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml", {"tariff": entry(0.5, effective_date=None)}
    )
    errors = validate_config(config, today=TODAY)
    assert any("tariff: effective_date is missing" in e for e in errors)


def test_invalid_date_fails(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml",
        {"tariff": entry(0.5, effective_date="not-a-date")},
    )
    errors = validate_config(config, today=TODAY)
    assert any("tariff: effective_date is not a valid date" in e for e in errors)


def test_stale_date_fails(tmp_path):
    write_gates(tmp_path, review_days_value=30, effective_date="2026-05-01")
    config = write_yaml(
        tmp_path / "market.yaml",
        {"tariff": entry(0.5, effective_date="2025-01-01")},
    )
    errors = validate_config(config, today=TODAY)
    assert any("tariff: effective_date is stale" in e for e in errors)


def test_blank_review_days_errors_and_skips_staleness(tmp_path):
    write_gates(tmp_path, review_days_value=None)
    config = write_yaml(
        tmp_path / "market.yaml",
        {"tariff": entry(0.5, effective_date="2025-01-01")},
    )
    errors = validate_config(config, today=TODAY)
    assert any("review_days: value is blank" in e for e in errors)
    assert not any("is stale (" in e for e in errors)


def test_missing_gates_is_reported(tmp_path):
    config = write_yaml(
        tmp_path / "market.yaml",
        {"tariff": entry(0.5)},
    )
    errors = validate_config(config, today=TODAY)
    assert any("gates.yaml not found" in e for e in errors)


def test_false_and_zero_are_not_blank(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml",
        {
            "export_allowed": entry(False),
            "export_credit_per_kwh": entry({"low": 0, "base": 0, "high": 0}),
        },
    )
    assert validate_config(config, today=TODAY) == []


def test_verified_on_used_for_staleness_when_present(tmp_path):
    write_gates(tmp_path, review_days_value=30)
    config = write_yaml(
        tmp_path / "market.yaml",
        {
            "tariff": {
                "value": 1,
                "source": "synthetic-test",
                "effective_date": "2026-05-01",
                "verified_on": "2025-01-01",
            }
        },
    )
    errors = validate_config(config, today=TODAY)
    assert any("tariff: verified_on is stale" in e for e in errors)
    assert not any("effective_date is stale" in e for e in errors)


def test_verified_on_precedence_allows_old_effective_date(tmp_path):
    write_gates(tmp_path, review_days_value=30)
    config = write_yaml(
        tmp_path / "market.yaml",
        {
            "tariff": {
                "value": 1,
                "source": "synthetic-test",
                "effective_date": "2020-01-01",
                "verified_on": "2026-05-20",
            }
        },
    )
    assert validate_config(config, today=TODAY) == []


def test_invalid_verified_on_reports_verified_on(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml",
        {
            "tariff": {
                "value": 1,
                "source": "synthetic-test",
                "effective_date": "2026-05-01",
                "verified_on": "not-a-date",
            }
        },
    )
    errors = validate_config(config, today=TODAY)
    assert any("tariff: verified_on is not a valid date" in e for e in errors)


def test_future_dates_are_rejected(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml",
        {
            "effective_only": {
                "value": 1,
                "source": "synthetic-test",
                "effective_date": "2027-01-01",
            },
            "verified": {
                "value": 1,
                "source": "synthetic-test",
                "effective_date": "2026-05-01",
                "verified_on": "2027-01-01",
            },
        },
    )
    errors = validate_config(config, today=TODAY)
    assert any("effective_only: effective_date is in the future" in e for e in errors)
    assert any("verified: verified_on is in the future" in e for e in errors)


def test_blank_subkey_is_named(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml",
        {
            "pv": {
                "capex_per_kwp": {
                    "value": {"low": 1, "base": None, "high": 3},
                    "source": "synthetic-test",
                    "effective_date": "2026-05-01",
                }
            }
        },
    )
    errors = validate_config(config, today=TODAY)
    assert any("pv.capex_per_kwp.value.base: blank" in e for e in errors)
    assert not any(e == "pv.capex_per_kwp: value is blank" for e in errors)


def test_range_order_invalid_is_reported(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml",
        {
            "pv": {
                "capex_per_kwp": entry({"low": 3, "base": 2, "high": 4}),
                "annual_generation_kwh_per_kwp": entry({"low": 1, "base": 3, "high": 2}),
            }
        },
    )
    errors = validate_config(config, today=TODAY)
    assert any("pv.capex_per_kwp: range order invalid" in e for e in errors)
    assert any("pv.annual_generation_kwh_per_kwp: range order invalid" in e for e in errors)


def test_range_order_valid_and_equal_bounds_pass(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml",
        {
            "pv": {
                "capex_per_kwp": entry({"low": 1, "base": 1, "high": 2}),
                "annual_generation_kwh_per_kwp": entry({"low": 1, "base": 2, "high": 2}),
            }
        },
    )
    errors = validate_config(config, today=TODAY)
    assert not any("range order invalid" in e for e in errors)


def test_range_check_skipped_when_bound_blank(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml",
        {"pv": {"capex_per_kwp": entry({"low": 3, "base": None, "high": 1})}},
    )
    errors = validate_config(config, today=TODAY)
    assert any("pv.capex_per_kwp.value.base: blank" in e for e in errors)
    assert not any("range order invalid" in e for e in errors)


def test_share_values_must_be_between_0_and_1(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml",
        {
            "pv": {
                "self_consumption_share": entry({"low": -0.01, "base": 0.5, "high": 1.01}),
                "loan_to_cost": entry(1.2),
            }
        },
    )
    errors = validate_config(config, today=TODAY)
    assert any("self_consumption_share.value.low: share value must be between 0 and 1 inclusive" in e for e in errors)
    assert any("self_consumption_share.value.high: share value must be between 0 and 1 inclusive" in e for e in errors)
    assert any("loan_to_cost.value: share value must be between 0 and 1 inclusive" in e for e in errors)


def test_share_boundary_values_pass(tmp_path):
    write_gates(tmp_path)
    config = write_yaml(
        tmp_path / "market.yaml",
        {
            "pv": {
                "self_consumption_share": entry({"low": 0, "base": 0.5, "high": 1}),
                "loan_to_cost": entry(0.8),
            }
        },
    )
    errors = validate_config(config, today=TODAY)
    assert not any("share value must be between 0 and 1 inclusive" in e for e in errors)
