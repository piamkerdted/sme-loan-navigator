"""Config validator.

Fails when an entry has a blank value, a missing source, or an
effective_date older than review_days (read from config/gates.yaml).

An "entry" is any mapping that contains one or more of the keys
value / source / effective_date. Every entry must provide all three.

Blank means None or an empty/whitespace-only string. Numbers such as 0
and booleans such as False are valid values, not blanks.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import yaml

ENTRY_KEYS = ("value", "source", "effective_date")
RANGE_KEYS = {
    "capex_per_kwp",
    "annual_generation_kwh_per_kwp",
    "self_consumption_share",
    "export_credit_per_kwh",
}
SHARE_KEYS = {"self_consumption_share", "loan_to_cost"}


def _is_blank(value):
    return value is None or (isinstance(value, str) and value.strip() == "")


def _load(path):
    with open(path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def _load_review_days(gates_path, errors):
    """Return review_days as an int, or None if it cannot be read.

    Appends an error when review_days is missing or blank; in that case the
    staleness comparison is skipped for the whole config.
    """
    if gates_path is None:
        errors.append("gates: gates.yaml not found; cannot read review_days")
        return None
    gates_path = Path(gates_path)
    if not gates_path.is_file():
        errors.append(f"gates: {gates_path} not found; cannot read review_days")
        return None

    data = _load(gates_path) or {}
    entry = data.get("review_days") if isinstance(data, dict) else None
    if not isinstance(entry, dict):
        errors.append("review_days: entry is missing in gates.yaml")
        return None
    if _is_blank(entry.get("value")):
        errors.append("review_days: value is blank; staleness check skipped")
        return None
    try:
        return int(entry["value"])
    except (TypeError, ValueError):
        errors.append("review_days: value is not an integer; staleness check skipped")
        return None


def _as_date(value):
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _collect_blank_leaves(node, prefix):
    blanks = []
    if isinstance(node, dict):
        for key, child in node.items():
            child_prefix = f"{prefix}.{key}" if prefix else str(key)
            blanks.extend(_collect_blank_leaves(child, child_prefix))
    elif _is_blank(node):
        blanks.append(prefix)
    return blanks


def _collect_numeric_leaves(node, prefix):
    nums = []
    if isinstance(node, dict):
        for key, child in node.items():
            child_prefix = f"{prefix}.{key}" if prefix else str(key)
            nums.extend(_collect_numeric_leaves(child, child_prefix))
    elif isinstance(node, bool) or node is None:
        return nums
    elif isinstance(node, (int, float)):
        nums.append((prefix, float(node)))
    return nums


def _validate_range(entry, label, errors):
    key = label.split(".")[-1] if label else ""
    if key not in RANGE_KEYS:
        return
    value = entry.get("value")
    if not isinstance(value, dict) or not {"low", "base", "high"} <= set(value.keys()):
        return
    raw = {k: value.get(k) for k in ("low", "base", "high")}
    if any(_is_blank(v) or isinstance(v, bool) or not isinstance(v, (int, float)) for v in raw.values()):
        return
    low, base, high = (float(raw["low"]), float(raw["base"]), float(raw["high"]))
    if not (low <= base <= high):
        errors.append(
            f"{label}: range order invalid (expected low <= base <= high, got low={low:g}, base={base:g}, high={high:g})"
        )


def _validate_shares(entry, label, errors):
    key = label.split(".")[-1] if label else ""
    if key not in SHARE_KEYS:
        return
    value = entry.get("value")
    for path, num in _collect_numeric_leaves(value, f"{label}.value"):
        if num < 0 or num > 1:
            errors.append(f"{path}: share value must be between 0 and 1 inclusive (got {num:g})")


def _validate_date_field(entry, label, field, review_days, today, errors, *, used_for_staleness):
    raw = entry.get(field)
    if _is_blank(raw):
        errors.append(f"{label}: {field} is missing")
        return None
    parsed = _as_date(raw)
    if parsed is None:
        errors.append(f"{label}: {field} is not a valid date (YYYY-MM-DD)")
        return None
    if parsed > today:
        errors.append(f"{label}: {field} is in the future ({parsed.isoformat()} > {today.isoformat()})")
    if used_for_staleness and review_days is not None:
        age = (today - parsed).days
        if age > review_days:
            errors.append(
                f"{label}: {field} is stale ({age} days > review_days {review_days})"
            )
    return parsed


def _validate_entry(entry, label, review_days, today, errors):
    value = entry.get("value")
    if isinstance(value, dict):
        for path in _collect_blank_leaves(value, f"{label}.value"):
            errors.append(f"{path}: blank")
    elif _is_blank(value):
        errors.append(f"{label}: value is blank")

    if _is_blank(entry.get("source")):
        errors.append(f"{label}: source is missing")

    verified_on_present = "verified_on" in entry and not _is_blank(entry.get("verified_on"))
    _validate_date_field(
        entry, label, "effective_date", review_days, today, errors,
        used_for_staleness=not verified_on_present,
    )
    if "verified_on" in entry:
        _validate_date_field(
            entry, label, "verified_on", review_days, today, errors,
            used_for_staleness=True,
        )

    _validate_range(entry, label, errors)
    _validate_shares(entry, label, errors)


def _walk(node, prefix, review_days, today, errors):
    if not isinstance(node, dict):
        return
    if any(key in node for key in ENTRY_KEYS):
        _validate_entry(node, prefix or "<entry>", review_days, today, errors)
        return
    for key, child in node.items():
        child_prefix = f"{prefix}.{key}" if prefix else str(key)
        _walk(child, child_prefix, review_days, today, errors)


def validate_data(data, today=None, gates_path=None):
    """Validate an already-loaded config mapping and return error messages."""
    if today is None:
        today = date.today()
    errors = []
    review_days = _load_review_days(gates_path, errors)
    _walk(data or {}, "", review_days, today, errors)
    return errors


def validate_config(path, today=None, gates_path=None):
    """Validate a config file and return a list of error messages.

    An empty list means the config passed. ``today`` is injectable so tests
    stay deterministic; it defaults to ``date.today()``. When ``gates_path``
    is None, ``gates.yaml`` in the same directory as ``path`` is used.
    """
    path = Path(path)
    data = _load(path) or {}

    if gates_path is None:
        candidate = path.parent / "gates.yaml"
        gates_path = candidate if candidate.is_file() else None

    return validate_data(data, today=today, gates_path=gates_path)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate an SME navigator config.")
    parser.add_argument("config", help="Path to the config YAML file")
    parser.add_argument(
        "--gates",
        default=None,
        help="Path to gates.yaml (defaults to gates.yaml next to the config)",
    )
    args = parser.parse_args(argv)

    errors = validate_config(args.config, gates_path=args.gates)
    if errors:
        for message in errors:
            print(message, file=sys.stderr)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
