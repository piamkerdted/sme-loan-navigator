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


def test_shipped_market_configs_validate_without_entry_blanks():
    for name in ("singapore.yaml", "thailand.yaml"):
        errors = validate_config(CONFIG_DIR / name, today=TODAY)
        entry_errors = [e for e in errors if not e.startswith("review_days:")]
        assert entry_errors == [], f"{name}: {entry_errors}"


def test_shipped_gates_fail_while_blank():
    errors = validate_config(CONFIG_DIR / "gates.yaml", today=TODAY)
    assert errors
    assert any("worth_it: value is blank" in e for e in errors)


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
