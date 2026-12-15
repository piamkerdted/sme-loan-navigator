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


def _validate_entry(entry, label, review_days, today, errors):
    if _is_blank(entry.get("value")):
        errors.append(f"{label}: value is blank")
    if _is_blank(entry.get("source")):
        errors.append(f"{label}: source is missing")

    effective = entry.get("effective_date")
    if _is_blank(effective):
        errors.append(f"{label}: effective_date is missing")
        return

    parsed = _as_date(effective)
    if parsed is None:
        errors.append(f"{label}: effective_date is not a valid date (YYYY-MM-DD)")
        return

    if review_days is not None:
        age = (today - parsed).days
        if age > review_days:
            errors.append(
                f"{label}: effective_date is stale "
                f"({age} days > review_days {review_days})"
            )


def _walk(node, prefix, review_days, today, errors):
    if not isinstance(node, dict):
        return
    if any(key in node for key in ENTRY_KEYS):
        _validate_entry(node, prefix or "<entry>", review_days, today, errors)
        return
    for key, child in node.items():
        child_prefix = f"{prefix}.{key}" if prefix else str(key)
        _walk(child, child_prefix, review_days, today, errors)


def validate_config(path, today=None, gates_path=None):
    """Validate a config file and return a list of error messages.

    An empty list means the config passed. ``today`` is injectable so tests
    stay deterministic; it defaults to ``date.today()``. When ``gates_path``
    is None, ``gates.yaml`` in the same directory as ``path`` is used.
    """
    if today is None:
        today = date.today()

    path = Path(path)
    errors = []
    data = _load(path) or {}

    if gates_path is None:
        candidate = path.parent / "gates.yaml"
        gates_path = candidate if candidate.is_file() else None

    review_days = _load_review_days(gates_path, errors)
    _walk(data, "", review_days, today, errors)
    return errors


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
