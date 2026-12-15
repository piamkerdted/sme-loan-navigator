"""Deterministic calculation tools.

Agents call these functions and never do arithmetic themselves. All numbers
used in a run must come from a tool like one of these (or from bill extraction).
"""

from __future__ import annotations

from pathlib import Path
from statistics import median

import yaml

ROOT = Path(__file__).resolve().parent
CONFIG_DIR = ROOT / "config"


def _load_yaml(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def _market_config(market: str) -> dict:
    path = CONFIG_DIR / f"{market}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"market config not found: {path}")
    return _load_yaml(path)


def _gates_config() -> dict:
    path = CONFIG_DIR / "gates.yaml"
    if not path.is_file():
        return {}
    return _load_yaml(path)


def _gate_value(gates: dict, name: str):
    entry = gates.get(name)
    if isinstance(entry, dict):
        return entry.get("value")
    return None


def _as_float(value, field_name: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{field_name} must be a number")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a number") from exc


def compute_scope2(kwh, market: str, grid_factor: float | None = None, source: str | None = None, effective_date: str | None = None):
    """Scope 2 (location-based) emissions = kWh x grid factor.

    Uses market config when grid factor metadata is not supplied explicitly.
    Returns a dict with tagged figure metadata and the factor's source/year.
    """
    kwh_value = _as_float(kwh, "kwh")
    market_name = str(market).strip().lower()
    config = _market_config(market_name)
    factor_entry = config.get("grid_factor_kwh", {}) if isinstance(config, dict) else {}

    factor_value = grid_factor if grid_factor is not None else factor_entry.get("value")
    factor_source = source if source is not None else factor_entry.get("source")
    factor_effective_date = effective_date if effective_date is not None else factor_entry.get("effective_date")

    if factor_value is None:
        raise ValueError(f"grid_factor_kwh.value is missing for market '{market_name}'")
    if not factor_source:
        raise ValueError(f"grid_factor_kwh.source is missing for market '{market_name}'")
    if not factor_effective_date:
        raise ValueError(f"grid_factor_kwh.effective_date is missing for market '{market_name}'")

    factor_value = _as_float(factor_value, "grid_factor_kwh.value")
    kg_co2e = kwh_value * factor_value
    factor_year = str(factor_effective_date)[:4]

    return {
        "kwh": kwh_value,
        "market": market_name,
        "kg_co2e": {
            "value": kg_co2e,
            "unit": "kgCO2e",
            "tag": "estimated",
            "source_file": f"config/{market_name}.yaml",
            "source_page": None,
        },
        "grid_factor": {
            "value": factor_value,
            "unit": "kgCO2e/kWh",
            "tag": "measured",
            "source": factor_source,
            "source_file": f"config/{market_name}.yaml",
            "effective_date": str(factor_effective_date),
            "year": factor_year,
        },
        "formula": "scope2_kg_co2e = kwh * grid_factor_kwh",
    }


def completeness(months_present, months_expected: int = 12, min_completeness: float | None = None):
    """Share of expected months that have bill data.

    months_present may be an int or a list of period identifiers.
    """
    if isinstance(months_present, (list, tuple, set)):
        present_list = sorted({str(m) for m in months_present})
        present_count = len(present_list)
    else:
        present_count = int(_as_float(months_present, "months_present"))
        present_list = None

    expected_count = int(_as_float(months_expected, "months_expected"))
    if expected_count <= 0:
        raise ValueError("months_expected must be > 0")
    if present_count < 0:
        raise ValueError("months_present must be >= 0")

    ratio = present_count / expected_count
    gate = min_completeness
    if gate is None:
        gate = _gate_value(_gates_config(), "min_completeness")
    gate_value = _as_float(gate, "min_completeness") if gate is not None else None

    result = {
        "months_present": present_count,
        "months_expected": expected_count,
        "completeness": {
            "value": ratio,
            "unit": "ratio",
            "tag": "estimated",
            "source_file": "tool:completeness",
            "source_page": None,
        },
        "meets_min_completeness": None if gate_value is None else ratio >= gate_value,
        "min_completeness": gate_value,
    }
    if present_list is not None:
        result["present_periods"] = present_list
    return result


def _record_number(record: dict, key: str):
    value = record.get(key)
    if isinstance(value, dict):
        value = value.get("value")
    if value is None:
        return None
    return _as_float(value, key)


def _record_text(record: dict, key: str):
    value = record.get(key)
    if isinstance(value, dict):
        value = value.get("value")
    return value


def monthly_summary(bill_records: list[dict], months_expected: list[str] | None = None, min_completeness: float | None = None):
    """Deterministic monthly aggregation and QA flags for extracted bill records.

    Expects records with at least period, kwh, cost, source_file. Does not compute
    emissions.
    """
    records = list(bill_records or [])
    normalized = []
    by_period: dict[str, list[dict]] = {}
    flags = []
    missing_fields = []

    for idx, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError(f"bill_records[{idx}] must be an object")
        source_file = record.get("source_file") or (record.get("kwh") or {}).get("source_file") or (record.get("cost") or {}).get("source_file")
        source_page = record.get("source_page")
        if source_page is None:
            source_page = (record.get("kwh") or {}).get("source_page")
        period = record.get("period")
        kwh = _record_number(record, "kwh")
        cost = _record_number(record, "cost")
        tariff_band = _record_text(record, "tariff_band")
        unit = None
        if isinstance(record.get("kwh"), dict):
            unit = record["kwh"].get("unit")
        printed_unit = record.get("printed_unit") or unit

        row = {
            "period": period,
            "kwh": kwh,
            "cost": cost,
            "tariff_band": tariff_band,
            "source_file": source_file,
            "source_page": source_page,
            "printed_unit": printed_unit,
            "counts_toward_totals": record.get("counts_toward_totals", True),
        }
        normalized.append(row)

        for field in ("period", "kwh", "cost", "source_file"):
            if row.get(field) is None:
                missing_fields.append({"index": idx, "field": field, "source_file": source_file})
        if source_page is None:
            missing_fields.append({"index": idx, "field": "source_page", "source_file": source_file})

        if isinstance(period, str) and period:
            by_period.setdefault(period, []).append(row)

        if isinstance(printed_unit, str) and printed_unit.lower() == "mwh":
            flags.append({
                "type": "unit_mismatch",
                "severity": "warning",
                "period": period,
                "source_file": source_file,
                "message": f"{source_file or 'bill'} reports MWh; verify conversion to kWh.",
            })

    # duplicate periods
    duplicates = []
    for period, rows in sorted(by_period.items()):
        if len(rows) > 1:
            dup_files = [r.get("source_file") for r in rows]
            duplicates.append({"period": period, "source_files": dup_files, "count": len(rows)})
            flags.append({
                "type": "duplicate_period",
                "severity": "warning",
                "period": period,
                "source_files": dup_files,
                "message": f"Period {period} appears {len(rows)} times.",
            })

    # missing months
    present_periods = sorted(period for period, rows in by_period.items() if any(r.get("counts_toward_totals", True) for r in rows))
    missing_months = []
    if months_expected:
        expected = [str(m) for m in months_expected]
        present_set = set(present_periods)
        missing_months = [m for m in expected if m not in present_set]
        for month in missing_months:
            flags.append({
                "type": "missing_month",
                "severity": "warning",
                "period": month,
                "message": f"Missing bill for {month}.",
            })

    # totals (counted rows only)
    counted = [r for r in normalized if r.get("counts_toward_totals", True) and r.get("period")]
    # if duplicates exist and all are counted, keep first per period for totals deterministically but flag was raised
    totals_rows = []
    seen_periods = set()
    for row in counted:
        period = row["period"]
        if period in seen_periods:
            continue
        seen_periods.add(period)
        totals_rows.append(row)

    # Convert MWh values to kWh deterministically when computing totals; printed
    # values remain unchanged in records and the mismatch is flagged above.
    kwh_values = []
    for r in totals_rows:
        val = r.get("kwh")
        if isinstance(val, (int, float)):
            unit = str(r.get("printed_unit") or "").lower()
            kwh_values.append(val * 1000 if unit == "mwh" else val)
    cost_values = [r["cost"] for r in totals_rows if isinstance(r.get("cost"), (int, float))]
    total_kwh = sum(kwh_values) if kwh_values else 0.0
    total_cost = sum(cost_values) if cost_values else 0.0

    # spikes based on counted unique-period rows
    if len(kwh_values) >= 4:
        med = median(kwh_values)
        if med > 0:
            for row in totals_rows:
                kwh = row.get("kwh")
                if isinstance(kwh, (int, float)) and kwh > med * 1.5:
                    flags.append({
                        "type": "consumption_spike",
                        "severity": "warning",
                        "period": row.get("period"),
                        "source_file": row.get("source_file"),
                        "kwh": kwh,
                        "median_kwh": med,
                        "message": f"{row.get('period')} kWh is above 1.5x median.",
                    })

    # reconcile totals (sum of row values)
    reconciled_kwh = sum(kwh_values) if kwh_values else 0.0
    reconciled_cost = sum(cost_values) if cost_values else 0.0
    totals_reconcile = {
        "kwh_sum": reconciled_kwh,
        "cost_sum": reconciled_cost,
        "kwh_matches_sum": abs(total_kwh - reconciled_kwh) < 1e-6,
        "cost_matches_sum": abs(total_cost - reconciled_cost) < 1e-6,
    }

    completeness_result = completeness(
        present_periods,
        months_expected=len(months_expected) if months_expected else 12,
        min_completeness=min_completeness,
    )

    return {
        "records": normalized,
        "months_present": present_periods,
        "missing_months": missing_months,
        "duplicates": duplicates,
        "totals": {
            "kwh": {"value": total_kwh, "unit": "kWh", "tag": "estimated", "source_file": "tool:monthly_summary", "source_page": None},
            "cost": {"value": total_cost, "unit": "currency", "tag": "estimated", "source_file": "tool:monthly_summary", "source_page": None},
        },
        "totals_reconciliation": totals_reconcile,
        "completeness": completeness_result,
        "qa_flags": flags,
        "missing_fields": missing_fields,
    }


def pv_model(*args, **kwargs):
    """Rooftop PV savings case: payback = capex / annual savings.

    Intended to return low/base/high ranges and every assumption, never a
    single point. Stub only.
    """
    raise NotImplementedError("pv_model is a stub")


def compare_loans(*args, **kwargs):
    """Compare all financing options in the catalogue by total cost to the SME.

    Intended to apply DSCR and affordability gates and return a verdict per
    option: likely | uncertain | not eligible. Stub only.
    """
    raise NotImplementedError("compare_loans is a stub")


TOOL_REGISTRY = {
    "compute_scope2": compute_scope2,
    "completeness": completeness,
    "monthly_summary": monthly_summary,
    "pv_model": pv_model,
    "compare_loans": compare_loans,
}
