"""Deterministic calculation tools.

Agents call these functions and never do arithmetic themselves. All numbers
used in a run must come from a tool like one of these (or from bill extraction).
"""

from __future__ import annotations

import base64
import re
import zlib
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


# --- deterministic bill PDF parsing --------------------------------------
# pypdf is the preferred extractor. The small fallback below handles the simple
# reportlab-generated synthetic bills when pypdf is not yet installed.

_NUMBER = r"([0-9][0-9,]*(?:\.[0-9]+)?)"
_PERIOD_RE = re.compile(
    r"Billing period:\s*(\d{4}-\d{2}-\d{2})\s+to\s+(\d{4}-\d{2}-\d{2})\s*\((\d{4}-\d{2})\)",
    re.IGNORECASE,
)
_CONSUMPTION_RE = re.compile(rf"Consumption:\s*{_NUMBER}\s*(kWh|MWh)\b", re.IGNORECASE)
_TARIFF_RE = re.compile(rf"Tariff:\s*{_NUMBER}\s*([A-Za-z]+)/kWh\b", re.IGNORECASE)
_CHARGE_RE = re.compile(rf"Energy charge:\s*([A-Za-z]+)\s*{_NUMBER}\b", re.IGNORECASE)
_PDF_STRING_RE = re.compile(rb"\((?:\\.|[^\\()])*\)")


def _parse_number(text: str) -> float:
    return float(str(text).replace(",", ""))


def _decode_pdf_literal(raw: bytes) -> str:
    body = raw[1:-1]
    out = bytearray()
    i = 0
    escapes = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
    while i < len(body):
        char = body[i]
        if char == 0x5C and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in b"01234567":
                j = i + 1
                octal = b""
                while j < len(body) and len(octal) < 3 and body[j] in b"01234567":
                    octal += bytes([body[j]])
                    j += 1
                out.append(int(octal, 8) & 0xFF)
                i = j
                continue
            if nxt in (10, 13):
                i += 2
                continue
            out.append(escapes.get(nxt, nxt))
            i += 2
            continue
        out.append(char)
        i += 1
    return out.decode("latin-1")


def _fallback_pdf_texts(path: Path) -> list[str]:
    """Read literal text strings from simple PDF content streams."""
    data = path.read_bytes()
    pages = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.DOTALL):
        raw = match.group(1).strip()
        content = raw
        try:
            content = zlib.decompress(raw)
        except Exception:
            try:
                decoded = base64.a85decode(raw, adobe=True)
                content = zlib.decompress(decoded)
            except Exception:
                content = raw
        strings = [_decode_pdf_literal(s) for s in _PDF_STRING_RE.findall(content)]
        if strings:
            pages.append("\n".join(strings))
    return pages


def _pdf_page_texts(path: Path) -> list[str]:
    try:
        from pypdf import PdfReader
    except ImportError:
        return _fallback_pdf_texts(path)

    try:
        reader = PdfReader(str(path))
        pages = [(page.extract_text() or "").replace("\r", "\n") for page in reader.pages]
    except Exception:
        return _fallback_pdf_texts(path)
    return pages or _fallback_pdf_texts(path)


def _expected_months(periods: list[str]) -> list[str]:
    years = sorted({str(p)[:4] for p in periods if re.fullmatch(r"\d{4}-\d{2}", str(p))})
    if not years:
        return []
    months = []
    for year in range(int(years[0]), int(years[-1]) + 1):
        months.extend(f"{year}-{month:02d}" for month in range(1, 13))
    return months


def parse_bill_pdfs(paths: list[str] | None = None, source_files: list[str] | None = None) -> dict:
    """Deterministically parse synthetic bill PDFs into typed intake records.

    Never reads an answer key. Missing fields are returned as None.
    """
    records = []
    qa_flags = []
    synthetic = False
    path_list = [Path(p) for p in (paths or [])]
    names = list(source_files or [p.name for p in path_list])

    for index, path in enumerate(path_list):
        source_file = names[index] if index < len(names) else path.name
        page_texts = _pdf_page_texts(path) if path.is_file() else []
        synthetic = synthetic or any("synthetic" in text.lower() for text in page_texts)

        period_match = None
        consumption_match = None
        tariff_match = None
        charge_match = None
        source_page = None
        for page_no, text in enumerate(page_texts, start=1):
            found_period = _PERIOD_RE.search(text)
            if found_period:
                period_match = found_period
                consumption_match = _CONSUMPTION_RE.search(text)
                tariff_match = _TARIFF_RE.search(text)
                charge_match = _CHARGE_RE.search(text)
                source_page = page_no
                break

        notes = []
        period = period_match.group(3) if period_match else None
        if period_match:
            if period_match.group(1)[:7] != period or period_match.group(2)[:7] != period:
                notes.append("period dates do not match printed month")

        printed_consumption = None
        printed_unit = None
        original_unit = None
        kwh_value = None
        unit_converted = False
        if consumption_match:
            printed_consumption = _parse_number(consumption_match.group(1))
            original_unit = consumption_match.group(2).strip()
            unit_converted = original_unit.lower() == "mwh"
            kwh_value = printed_consumption * 1000 if unit_converted else printed_consumption
            printed_unit = "kWh"  # kwh_value is always stored in kWh.
            if unit_converted:
                notes.append("unit_error: MWh converted to kWh")
                qa_flags.append({
                    "type": "unit_mismatch",
                    "severity": "warning",
                    "period": period,
                    "source_file": source_file,
                    "source_page": source_page,
                    "printed_unit": original_unit,
                    "message": f"{source_file} reports {original_unit}; converted to kWh.",
                })
        else:
            notes.append("consumption not parsed")

        tariff_value = None
        tariff_currency = None
        if tariff_match:
            tariff_value = _parse_number(tariff_match.group(1))
            tariff_currency = tariff_match.group(2).strip()
        else:
            notes.append("tariff not parsed")

        cost_value = None
        charge_currency = None
        if charge_match:
            charge_currency = charge_match.group(1).strip()
            cost_value = _parse_number(charge_match.group(2))
        else:
            notes.append("energy charge not parsed")

        if period is None:
            notes.append("billing period not parsed")

        figure_meta = {
            "tag": "measured",
            "source_file": source_file,
            "source_page": source_page,
        }
        kwh_fig = {"value": kwh_value, "unit": "kWh", **figure_meta} if kwh_value is not None else None
        cost_fig = (
            {"value": cost_value, "unit": charge_currency, **figure_meta}
            if cost_value is not None and charge_currency else None
        )
        tariff_unit = f"{tariff_currency}/kWh" if tariff_currency else "currency/kWh"
        tariff_fig = {"value": tariff_value, "unit": tariff_unit, **figure_meta} if tariff_value is not None else None

        reconciliation = None
        if kwh_value is not None and tariff_value is not None and cost_value is not None and cost_value != 0:
            expected_charge = kwh_value * tariff_value
            difference_ratio = abs(expected_charge - cost_value) / abs(cost_value)
            tolerance_ratio = 0.001 if unit_converted else 0.01
            within_tolerance = difference_ratio <= tolerance_ratio
            reconciliation = {
                "value": difference_ratio,
                "unit": "ratio",
                "tag": "estimated",
                "source_file": source_file,
                "source_page": source_page,
                "expected_energy_charge": expected_charge,
                "printed_energy_charge": cost_value,
                "tolerance_ratio": tolerance_ratio,
                "within_tolerance": within_tolerance,
            }
            if not within_tolerance:
                notes.append("charge reconciliation outside tolerance")
                qa_flags.append({
                    "type": "charge_reconciliation",
                    "severity": "warning",
                    "period": period,
                    "source_file": source_file,
                    "source_page": source_page,
                    "difference_ratio": difference_ratio,
                    "tolerance_ratio": tolerance_ratio,
                    "message": "Consumption x tariff does not match the printed energy charge.",
                })
        else:
            notes.append("charge reconciliation unavailable")

        if tariff_currency and charge_currency and tariff_currency.lower() != charge_currency.lower():
            notes.append("tariff and energy charge currencies differ")

        records.append({
            "period": period,
            "kwh": kwh_fig,
            "cost": cost_fig,
            "tariff_band": tariff_fig,
            "source_file": source_file,
            "source_page": source_page,
            "printed_consumption": printed_consumption,
            "printed_unit": printed_unit,
            "printed_unit_original": original_unit,
            "unit_converted": unit_converted,
            "reconciliation": reconciliation,
            "counts_toward_totals": True,
            "notes": "; ".join(notes),
        })

    by_period = {}
    for rec in records:
        if rec.get("period"):
            by_period.setdefault(rec["period"], []).append(rec)
    for period, rows in by_period.items():
        if len(rows) < 2:
            continue
        for rec in rows[1:]:
            rec["counts_toward_totals"] = False
            note = rec.get("notes") or ""
            rec["notes"] = (note + "; " if note else "") + "duplicate excluded from totals"

    return {
        "bill_records": records,
        "months_expected": _expected_months([r["period"] for r in records if r.get("period")]),
        "synthetic": synthetic,
        "qa_flags": qa_flags,
        "notes": "deterministic PDF parse",
    }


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
    kwh_pairs = []
    for r in totals_rows:
        val = r.get("kwh")
        if isinstance(val, (int, float)):
            unit = str(r.get("printed_unit") or "").lower()
            kwh_pairs.append((r, val * 1000 if unit == "mwh" else val))
    kwh_values = [value for _, value in kwh_pairs]
    cost_values = [r["cost"] for r in totals_rows if isinstance(r.get("cost"), (int, float))]
    total_kwh = sum(kwh_values) if kwh_values else 0.0
    total_cost = sum(cost_values) if cost_values else 0.0

    # spikes based on counted unique-period rows; compare each month with the
    # median of the other months, not a median that includes the candidate.
    if len(kwh_values) >= 4:
        for row, kwh in kwh_pairs:
            others = [value for other_row, value in kwh_pairs if other_row is not row]
            med_others = median(others) if others else 0
            if med_others > 0 and kwh > med_others * 1.5:
                flags.append({
                    "type": "consumption_spike",
                    "severity": "warning",
                    "period": row.get("period"),
                    "source_file": row.get("source_file"),
                    "kwh": kwh,
                    "median_kwh": med_others,
                    "message": f"{row.get('period')} kWh is above 1.5x median of other months.",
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


def _safe_float(value, default=None):
    if isinstance(value, bool) or value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _fmt_money(value):
    try:
        return f"{float(value):,.2f}"
    except Exception:
        return str(value)


def _annuity_payment(principal: float, annual_rate: float, months: int) -> float:
    principal = float(principal)
    annual_rate = float(annual_rate)
    months = int(months)
    if months <= 0:
        raise ValueError("tenor months must be > 0")
    if principal <= 0:
        return 0.0
    r = annual_rate / 12.0
    if abs(r) < 1e-12:
        return principal / months
    return principal * (r * (1 + r) ** months) / ((1 + r) ** months - 1)


def _remaining_balance(principal: float, annual_rate: float, total_months: int, paid_months: int) -> float:
    principal = float(principal)
    annual_rate = float(annual_rate)
    total_months = int(total_months)
    paid_months = max(0, min(int(paid_months), total_months))
    if paid_months == 0:
        return principal
    if paid_months >= total_months:
        return 0.0
    r = annual_rate / 12.0
    pmt = _annuity_payment(principal, annual_rate, total_months)
    if abs(r) < 1e-12:
        return max(0.0, principal - pmt * paid_months)
    return max(0.0, principal * (1 + r) ** paid_months - pmt * (((1 + r) ** paid_months - 1) / r))


def _loan_schedule(option_value: dict, loan_amount: float, tenor_years: int):
    n = int(round(float(tenor_years) * 12))
    if n <= 0:
        raise ValueError("max_tenor_years must be > 0")
    promo_months = int(_safe_float(option_value.get("promo_months"), 0) or 0)
    promo_months = max(0, min(promo_months, n))
    promo_rate = _safe_float(option_value.get("promo_rate"))
    std_rate = _safe_float(option_value.get("interest_rate"))
    if promo_months > 0 and promo_rate is None:
        promo_rate = std_rate
    if std_rate is None:
        raise ValueError("interest_rate is required")
    if promo_rate is None:
        promo_rate = std_rate

    promo_payment = _annuity_payment(loan_amount, float(promo_rate), n) if promo_months > 0 else None
    balance_after_promo = (
        _remaining_balance(loan_amount, float(promo_rate), n, promo_months)
        if promo_months > 0 else float(loan_amount)
    )
    remaining_months = n - promo_months
    post_promo_payment = (
        _annuity_payment(balance_after_promo, float(std_rate), remaining_months)
        if remaining_months > 0 else 0.0
    )
    if promo_months == 0:
        promo_payment = post_promo_payment
        balance_after_promo = float(loan_amount)

    total_paid = (promo_payment * promo_months) + (post_promo_payment * remaining_months)
    total_interest = max(0.0, total_paid - float(loan_amount))
    annual_debt_service_promo = float(promo_payment) * 12.0
    annual_debt_service_post_promo = float(post_promo_payment) * 12.0
    annual_debt_service_max = max(annual_debt_service_promo, annual_debt_service_post_promo)
    return {
        "months": n,
        "promo_months": promo_months,
        "promo_rate": float(promo_rate),
        "interest_rate": float(std_rate),
        "monthly_payment_promo": float(promo_payment),
        "monthly_payment_post_promo": float(post_promo_payment),
        "annual_debt_service_promo": annual_debt_service_promo,
        "annual_debt_service_post_promo": annual_debt_service_post_promo,
        "annual_debt_service_max": annual_debt_service_max,
        "total_interest": total_interest,
        "balance_after_promo": float(balance_after_promo),
    }


def _entry_verified_within_review_days(entry: dict, review_days: float | None, today=None):
    from datetime import date as _date

    if today is None:
        today = _date.today()
    if isinstance(today, str):
        today = _date.fromisoformat(today)
    if review_days is None:
        return False, "review_days_missing"
    field = "verified_on" if entry.get("verified_on") not in (None, "") else "effective_date"
    raw = entry.get(field)
    try:
        parsed = _date.fromisoformat(str(raw))
    except Exception:
        return False, f"{field}_invalid"
    age = (today - parsed).days
    return age <= float(review_days), {"field": field, "age_days": age, "review_days": float(review_days)}


def _catalogue_is_ordinary(option_value: dict) -> bool:
    t = str((option_value or {}).get("type", "")).lower()
    return "green" not in t


def _criterion_result(name, passed, actual, expected, note=None):
    item = {"criterion": name, "actual": actual, "expected": expected}
    if note:
        item["note"] = note
    return passed, item


def _eligibility_check(owner_facts: dict, option_value: dict):
    owner_facts = owner_facts or {}
    elig = (option_value or {}).get("eligibility") or {}
    met = []
    unmet = []
    unknown = []

    def add(name, passed, actual, expected, note=None):
        ok, item = _criterion_result(name, passed, actual, expected, note)
        (met if ok else unmet).append(item)

    revenue = _safe_float(owner_facts.get("annual_revenue"))
    employees = _safe_float(owner_facts.get("employees"))
    local_share = _safe_float(owner_facts.get("local_shareholding_pct"))
    project_type = owner_facts.get("project_type")
    guaranteed = owner_facts.get("has_guaranteed_savings")

    max_revenue = _safe_float(elig.get("max_sme_revenue"), 0) or 0
    max_employees = _safe_float(elig.get("max_sme_employees"), 0) or 0
    size_test = str(elig.get("sme_size_test") or "either").lower()

    # revenue/employees rule
    if max_revenue > 0 or max_employees > 0:
        revenue_ok = (max_revenue <= 0) or (revenue is not None and revenue <= max_revenue)
        employees_ok = (max_employees <= 0) or (employees is not None and employees <= max_employees)
        revenue_known = (max_revenue <= 0) or (revenue is not None)
        employees_known = (max_employees <= 0) or (employees is not None)
        if size_test == "both":
            known = revenue_known and employees_known
            passed = revenue_ok and employees_ok
        else:
            # either: pass if any known side passes; unknown if no side passes and info missing
            if max_revenue > 0 and max_employees > 0:
                known = revenue_known and employees_known
                passed = ((revenue_known and revenue_ok) or (employees_known and employees_ok))
                if not passed and not known:
                    passed = None
            elif max_revenue > 0:
                known = revenue_known
                passed = revenue_ok
            else:
                known = employees_known
                passed = employees_ok
        item = {
            "criterion": "sme_size",
            "actual": {"annual_revenue": revenue, "employees": employees},
            "expected": {
                "max_sme_revenue": max_revenue,
                "max_sme_employees": max_employees,
                "sme_size_test": size_test,
            },
        }
        if passed is None or (passed is False and not known):
            unknown.append({**item, "note": "Missing owner facts needed to confirm SME size."})
        elif passed:
            met.append(item)
        else:
            unmet.append(item)

    min_local = _safe_float(elig.get("local_shareholding_min"), 0) or 0
    if min_local > 0:
        if local_share is None:
            unknown.append({
                "criterion": "local_shareholding_min",
                "actual": local_share,
                "expected": min_local,
                "note": "Missing local shareholding percentage.",
            })
        else:
            add("local_shareholding_min", local_share >= min_local, local_share, min_local)

    allowed = elig.get("allowed_project_types") or []
    if allowed:
        if not project_type:
            unknown.append({
                "criterion": "allowed_project_types",
                "actual": project_type,
                "expected": allowed,
                "note": "Missing project type.",
            })
        else:
            add("allowed_project_types", project_type in allowed, project_type, allowed)

    if bool(elig.get("requires_guaranteed_savings")):
        if guaranteed is None:
            unknown.append({
                "criterion": "requires_guaranteed_savings",
                "actual": guaranteed,
                "expected": True,
                "note": "Missing proof of guaranteed savings.",
            })
        else:
            add("requires_guaranteed_savings", bool(guaranteed) is True, bool(guaranteed), True)

    for criterion in (elig.get("other_criteria") or []):
        unknown.append({
            "criterion": "other_criteria",
            "actual": None,
            "expected": criterion,
            "note": "Must be confirmed manually; never assumed met.",
        })

    return {"met": met, "unmet": unmet, "unknown": unknown}


def compare_loans(market, scenarios, annual_bill, owner_facts, catalogue=None, *, today=None):
    """Compare all financing options in the catalogue by total cost to the SME."""
    market_name = str(market).strip().lower()
    cfg = _market_config(market_name)
    gates = _gates_config()
    review_days = _gate_value(gates, "review_days")
    min_dscr = _gate_value(gates, "min_dscr_low_case")
    max_afford = _gate_value(gates, "affordability")
    min_options = _gate_value(gates, "min_options_shown")
    min_options_int = int(_safe_float(min_options, 0) or 0)

    cat = catalogue if catalogue is not None else (cfg.get("financing") or {})
    if not isinstance(cat, dict) or not cat:
        raise ValueError("financing catalogue is missing or empty")

    # Validate catalogue entries strictly (stop on failure).
    from config_validator import validate_data
    for name, entry in cat.items():
        if not isinstance(entry, dict):
            raise ValueError(f"financing.{name} must be a mapping with value/source/effective_date")
        data = {"financing": {name: entry}}
        # use gates path in config dir for review_days source
        gates_path = CONFIG_DIR / "gates.yaml"
        errs = validate_data(data, today=today, gates_path=gates_path)
        if errs:
            raise ValueError("Catalogue entry failed validation: " + " | ".join(errs))

    scen = scenarios or {}
    if not isinstance(scen, dict) or not {"low", "base", "high"} <= set(scen.keys()):
        return {
            "status": "needs_more_data",
            "reason": "scenarios with low/base/high are required",
            "options": [],
            "gate_results": {},
            "has_ordinary_non_green_option": False,
            "min_options_shown": min_options_int,
            "affordability_definition": "affordability = annual_debt_service(base case) / annual_savings(base case)",
        }

    annual_bill_value = _safe_float(annual_bill)
    base_annual_savings = _safe_float(((scen.get("base") or {}).get("annual_savings")))
    if annual_bill_value is None or base_annual_savings is None:
        return {
            "status": "needs_more_data",
            "reason": "annual_bill and base annual_savings are required",
            "options": [],
            "gate_results": {},
            "has_ordinary_non_green_option": any(_catalogue_is_ordinary((e or {}).get("value") or {}) for e in cat.values() if isinstance(e, dict)),
            "min_options_shown": min_options_int,
            "affordability_definition": "affordability = annual_debt_service(base case) / annual_savings(base case)",
        }

    options = []
    has_ordinary = False
    for option_name, entry in cat.items():
        option_value = (entry or {}).get("value") or {}
        if _catalogue_is_ordinary(option_value):
            has_ordinary = True
        verified_ok, verification = _entry_verified_within_review_days(entry, _safe_float(review_days), today=today)
        eligibility = _eligibility_check(owner_facts or {}, option_value)

        tenor_years = _safe_float(option_value.get("max_tenor_years"))
        max_amount = _safe_float(option_value.get("max_amount"), 0) or 0
        max_share = _safe_float(option_value.get("max_financing_share"), 1.0)
        if tenor_years is None or max_share is None:
            raise ValueError(f"{option_name}: max_tenor_years and max_financing_share are required")

        scenario_results = {}
        missing_money = False
        for case_name in ("low", "base", "high"):
            case = scen.get(case_name) or {}
            capex = _safe_float(case.get("capex"))
            annual_savings = _safe_float(case.get("annual_savings"))
            if capex is None or annual_savings is None:
                missing_money = True
                continue
            loan_amount = capex * float(max_share)
            if max_amount > 0:
                loan_amount = min(loan_amount, max_amount)
            schedule = _loan_schedule(option_value, loan_amount, int(tenor_years))
            upfront_fee = loan_amount * (_safe_float(option_value.get("upfront_fee_share"), 0) or 0)
            annual_fee = loan_amount * (_safe_float(option_value.get("annual_fee_share"), 0) or 0)
            annual_fees_total = annual_fee * float(tenor_years)
            total_cost = schedule["total_interest"] + upfront_fee + annual_fees_total
            debt_service = schedule["annual_debt_service_max"]
            dscr = (annual_savings / debt_service) if debt_service > 0 else None
            scenario_results[case_name] = {
                "capex": capex,
                "annual_savings": annual_savings,
                "loan_amount": loan_amount,
                "monthly_payment_promo": schedule["monthly_payment_promo"],
                "monthly_payment_post_promo": schedule["monthly_payment_post_promo"],
                "annual_debt_service": debt_service,
                "annual_debt_service_promo": schedule["annual_debt_service_promo"],
                "annual_debt_service_post_promo": schedule["annual_debt_service_post_promo"],
                "promo_months": schedule["promo_months"],
                "total_interest": schedule["total_interest"],
                "upfront_fee": upfront_fee,
                "annual_fees_total": annual_fees_total,
                "total_cost_to_sme": total_cost,
                "dscr": dscr,
            }

        if missing_money or "base" not in scenario_results or "low" not in scenario_results:
            options.append({
                "option_name": option_name,
                "provider": option_value.get("provider"),
                "type": option_value.get("type"),
                "status": "needs_more_data",
                "reason": "scenario capex/annual_savings missing",
                "eligibility": eligibility,
                "entry_verified_within_review_days": verified_ok,
                "verification": verification,
                "source": entry.get("source"),
                "effective_date": entry.get("effective_date"),
                "verified_on": entry.get("verified_on"),
                "referral_fee_to_us_share": _safe_float(option_value.get("referral_fee_to_us_share"), 0) or 0,
            })
            continue

        base = scenario_results["base"]
        low = scenario_results["low"]
        affordability_ratio = (base["annual_debt_service"] / base_annual_savings) if base_annual_savings > 0 else None
        dscr_low = low["dscr"]
        gate_checks = {
            "min_dscr_low_case": {
                "pass": (dscr_low is not None and min_dscr is not None and dscr_low >= float(min_dscr)),
                "actual": dscr_low,
                "limit": _safe_float(min_dscr),
            },
            "affordability": {
                "pass": (affordability_ratio is not None and max_afford is not None and affordability_ratio <= float(max_afford)),
                "actual": affordability_ratio,
                "limit": _safe_float(max_afford),
                "definition": "affordability = annual_debt_service(base case) / annual_savings(base case)",
            },
        }
        gate_fail_reasons = []
        for gate_name, gate in gate_checks.items():
            if not gate["pass"]:
                gate_fail_reasons.append({
                    "gate": gate_name,
                    "actual": gate["actual"],
                    "limit": gate["limit"],
                    "message": f"{gate_name} gate not met (actual={gate['actual']}, limit={gate['limit']}).",
                })

        has_unmet = len(eligibility["unmet"]) > 0
        has_unknown = len(eligibility["unknown"]) > 0
        if has_unmet:
            verdict = "not eligible"
        elif has_unknown or not verified_ok:
            verdict = "uncertain"
        else:
            verdict = "likely"

        referral_fee = _safe_float(option_value.get("referral_fee_to_us_share"), 0) or 0
        options.append({
            "option_name": option_name,
            "provider": option_value.get("provider"),
            "type": option_value.get("type"),
            "verdict": verdict,
            "eligibility": eligibility,
            "entry_verified_within_review_days": verified_ok,
            "verification": verification,
            "gate_checks": gate_checks,
            "gate_fail_reasons": gate_fail_reasons,
            "gates_passed": len(gate_fail_reasons) == 0,
            "ranking_metric_base_total_cost_to_sme": base["total_cost_to_sme"],
            "scenarios": scenario_results,
            "affordability": {
                "value": affordability_ratio,
                "unit": "ratio",
                "tag": "estimated",
                "definition": "affordability = annual_debt_service(base case) / annual_savings(base case)",
                "denominator": "base_case_annual_savings",
            },
            "referral_fee_to_us_share": referral_fee,
            "referral_fee_disclosure": (
                "This option includes a referral fee paid to us. This fee does not change your ranking or the loan cost shown."
                if referral_fee > 0 else None
            ),
            "source": entry.get("source"),
            "effective_date": entry.get("effective_date"),
            "verified_on": entry.get("verified_on"),
        })

    passing = [o for o in options if o.get("gates_passed") and o.get("verdict") != "not eligible" and "ranking_metric_base_total_cost_to_sme" in o]
    failing = [o for o in options if o not in passing]

    passing.sort(key=lambda o: (
        float(o.get("ranking_metric_base_total_cost_to_sme", float("inf"))),
        str(o.get("option_name")),
    ))
    failing.sort(key=lambda o: (
        0 if o.get("verdict") == "uncertain" else 1,
        float(o.get("ranking_metric_base_total_cost_to_sme", float("inf"))) if o.get("ranking_metric_base_total_cost_to_sme") is not None else float("inf"),
        str(o.get("option_name")),
    ))

    ranked = passing + failing
    for idx, opt in enumerate(ranked, start=1):
        opt["rank"] = idx
        opt["rank_group"] = "passes_gates" if opt in passing else "fails_gates_or_ineligible"

    return {
        "status": "ok",
        "market": market_name,
        "affordability_definition": "affordability = annual_debt_service(base case) / annual_savings(base case)",
        "gate_limits": {
            "min_dscr_low_case": _safe_float(min_dscr),
            "affordability": _safe_float(max_afford),
            "min_options_shown": min_options_int,
        },
        "has_ordinary_non_green_option": has_ordinary,
        "ordinary_option_warning": None if has_ordinary else "No ordinary (non-green) financing option was found in this catalogue.",
        "min_options_shown": min_options_int,
        "passes_gate_count": len(passing),
        "min_options_warning": (
            None if len(passing) >= min_options_int
            else f"Only {len(passing)} option(s) pass the financing gates; minimum to show is {min_options_int}."
        ),
        "ranking_rule": "Passing options are ranked by base-case total cost to SME (interest + fees). Referral fees paid to us are disclosed but do not affect ranking.",
        "options": ranked,
    }


TOOL_REGISTRY = {
    "compute_scope2": compute_scope2,
    "completeness": completeness,
    "monthly_summary": monthly_summary,
    "parse_bill_pdfs": parse_bill_pdfs,
    "pv_model": pv_model,
    "compare_loans": compare_loans,
}
