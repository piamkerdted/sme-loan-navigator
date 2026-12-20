"""Generate two synthetic SME cases for the loan navigator.

Reads tariff, grid factor and currency from config/<market>.yaml (never
hardcodes rates), then writes, per case:

    cases/synthetic/<case>/owner_info.yaml
    cases/synthetic/<case>/answer_key.json
    cases/synthetic/<case>/bills/<name>.pdf   (12 files)

Each case has 12 bill PDFs but only 11 unique months: one month is missing
and another month is duplicated to keep the file count at 12. A kWh/MWh unit
error and an unexplained consumption spike are also injected.

Every page is stamped SYNTHETIC. Re-running is deterministic.
"""

from __future__ import annotations

import argparse
import calendar
import json
import math
import random
from pathlib import Path

import yaml
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
OUT_DIR = ROOT / "cases" / "synthetic"

YEAR = 2026

CASE_SPECS = [
    {
        "key": "sg_demo_sme",
        "market": "singapore",
        "currency": "SGD",
        "seed": 20261213,
        "base_kwh": 42000,
        "missing_month": 12,
        "duplicate_month": 3,
        "unit_error_month": 7,
        "spike_month": 9,
        "spike_factor": 2.5,
    },
    {
        "key": "th_demo_sme",
        "market": "thailand",
        "currency": "THB",
        "seed": 20261214,
        "base_kwh": 18000,
        "missing_month": 11,
        "duplicate_month": 5,
        "unit_error_month": 8,
        "spike_month": 10,
        "spike_factor": 2.5,
    },
    {
        # Clean second Singapore case: all 12 months, no injected QA errors,
        # so the run can reach a savings verdict without owner questions.
        "key": "sg_demo_sme_2",
        "market": "singapore",
        "currency": "SGD",
        "seed": 20261220,
        "base_kwh": 42000,
        "clean": True,
        "roof_area_m2": 2000,
        "project_type": "rooftop_pv",
    },
]


def load_market(market):
    with open(CONFIG_DIR / f"{market}.yaml", "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    tariff = data["tariff_per_kwh"]["value"]
    grid_factor = data["grid_factor_kwh"]["value"]
    financing = data.get("financing") or {}
    currency = None
    for option in financing.values():
        value = option.get("value") if isinstance(option, dict) else None
        if isinstance(value, dict) and value.get("currency"):
            currency = value["currency"]
            break
    return tariff, grid_factor, currency


def monthly_kwh(rng, base, month):
    seasonal = 1 + 0.06 * math.sin((month - 1) / 12 * 2 * math.pi)
    noise = rng.uniform(-0.05, 0.05)
    return int(round(base * seasonal * (1 + noise)))


def period_bounds(month):
    start = f"{YEAR}-{month:02d}-01"
    last = calendar.monthrange(YEAR, month)[1]
    end = f"{YEAR}-{month:02d}-{last:02d}"
    return start, end


def fmt_money(amount, currency):
    return f"{currency} {amount:,.2f}"


def draw_bill(path, spec, currency, tariff, month, consumption, unit, cost):
    start, end = period_bounds(month)
    period = f"{YEAR}-{month:02d}"
    page = canvas.Canvas(str(path), pagesize=A4)
    width, height = A4

    # Synthetic banner
    page.setFillColorRGB(0.75, 0.0, 0.0)
    page.setFont("Helvetica-Bold", 16)
    page.drawString(50, height - 60, "SYNTHETIC - NOT A REAL BILL")
    page.setFillColorRGB(0, 0, 0)
    page.setFont("Helvetica-Bold", 14)
    page.drawString(50, height - 95, "Electricity Bill (Synthetic)")
    page.setFont("Helvetica", 11)
    page.drawString(50, height - 120, f"Market: {spec['market'].title()}")
    page.drawString(50, height - 138, "Company: Synthetic Demo " + ("Pte Ltd" if spec["currency"] == "SGD" else "Co., Ltd."))
    page.drawString(50, height - 156, f"Account: SYN-{spec['key'].upper()}-0001")

    y = height - 200
    page.setFont("Helvetica-Bold", 12)
    page.drawString(50, y, "Billing details")
    page.setFont("Helvetica", 11)
    y -= 22
    page.drawString(50, y, f"Billing period: {start} to {end} ({period})")
    y -= 18
    page.drawString(50, y, f"Consumption: {consumption} {unit}")
    y -= 18
    page.drawString(50, y, f"Tariff: {tariff} {currency}/kWh")
    y -= 18
    page.drawString(50, y, f"Energy charge: {fmt_money(cost, currency)}")
    y -= 18
    page.drawString(50, y, "Other charges: none")

    page.setFont("Helvetica-Oblique", 9)
    page.drawString(50, 60, f"SYNTHETIC DATA. File: {path.name}. Page 1 of 1. Not a real bill.")
    page.showPage()
    page.save()


def build_case(spec):
    tariff, grid_factor, config_currency = load_market(spec["market"])
    currency = spec.get("currency") or config_currency or "XXX"
    rng = random.Random(spec["seed"])

    clean = bool(spec.get("clean"))
    expected_months = list(range(1, 13))
    present_months = (
        expected_months
        if clean
        else [m for m in expected_months if m != spec["missing_month"]]
    )

    bills = []
    total_kwh = 0.0
    total_cost = 0.0

    for month in present_months:
        correct_kwh = monthly_kwh(rng, spec["base_kwh"], month)
        flags = ["measured"]
        if not clean and month == spec["spike_month"]:
            correct_kwh = int(round(correct_kwh * spec["spike_factor"]))
            flags.append("unexplained_spike")
        correct_cost = round(correct_kwh * tariff, 2)

        if not clean and month == spec["unit_error_month"]:
            printed_consumption = round(correct_kwh / 1000, 1)
            printed_unit = "MWh"
            flags.append("unit_error")
        else:
            printed_consumption = correct_kwh
            printed_unit = "kWh"

        start, end = period_bounds(month)
        filename = f"{spec['key']}_{YEAR}-{month:02d}.pdf"
        bills.append(
            {
                "filename": filename,
                "period": f"{YEAR}-{month:02d}",
                "period_start": start,
                "period_end": end,
                "printed_consumption": printed_consumption,
                "printed_unit": printed_unit,
                "correct_kwh": correct_kwh,
                "printed_cost": correct_cost,
                "correct_cost": correct_cost,
                "flags": flags,
                "counts_toward_totals": True,
            }
        )
        total_kwh += correct_kwh
        total_cost += correct_cost

    duplicates = []
    if not clean:
        # Duplicate: a second file for an existing month, same content, not counted.
        dup_month = spec["duplicate_month"]
        canonical = next(b for b in bills if b["period"] == f"{YEAR}-{dup_month:02d}")
        duplicate_entry = dict(canonical)
        duplicate_entry["filename"] = f"{spec['key']}_{YEAR}-{dup_month:02d}_duplicate.pdf"
        duplicate_entry["flags"] = ["duplicate"]
        duplicate_entry["counts_toward_totals"] = False
        duplicate_entry["duplicate_of"] = canonical["filename"]
        bills.append(duplicate_entry)
        duplicates.append({
            "duplicate_file": duplicate_entry["filename"],
            "canonical_file": duplicate_entry["duplicate_of"],
            "period": duplicate_entry["period"],
        })

    answer_key = {
        "synthetic": True,
        "market": spec["market"],
        "currency": currency,
        "tariff_per_kwh": tariff,
        "grid_factor_kwh": grid_factor,
        "months_expected": [f"{YEAR}-{m:02d}" for m in expected_months],
        "months_present": [f"{YEAR}-{m:02d}" for m in present_months],
        "missing_months": [] if clean else [f"{YEAR}-{spec['missing_month']:02d}"],
        "coverage": {
            "months_present": len(present_months),
            "months_expected": len(expected_months),
            "completeness": round(len(present_months) / len(expected_months), 4),
        },
        "duplicates": duplicates,
        "totals": {
            "correct_kwh": total_kwh,
            "correct_cost": round(total_cost, 2),
        },
        "scope2_kg_co2e": round(total_kwh * grid_factor, 3),
        "bills": bills,
    }

    owner_info = build_owner_info(spec)
    return answer_key, owner_info


def build_owner_info(spec):
    common = {
        "synthetic": True,
        "market": spec["market"],
        "objective": "Rooftop solar PV to cut grid electricity costs",
        "note": "SYNTHETIC DATA - not a real company.",
    }
    if spec["market"] == "singapore":
        common.update(
            {
                "currency": "SGD",
                "company_name": "Synthetic Demo Pte Ltd",
                "uen": "2026SYN001A",
                "sector": "Precision engineering",
                "site_address": "1 Synthetic Road, Singapore 000000",
                "contact": {
                    "name": "Synthetic Owner",
                    "email": "owner@example-synthetic.test",
                    "phone": "+65 0000 0000",
                },
                "employees": 45,
                "annual_revenue_sgd": 4200000,
                "local_shareholding_pct": 0.60,
                "years_in_business": 8,
            }
        )
    else:
        common.update(
            {
                "currency": "THB",
                "company_name": "Synthetic Demo Co., Ltd.",
                "tax_id": "0000000000000",
                "sector": "Food processing",
                "site_address": "1 Synthetic Road, Bangkok 10000",
                "contact": {
                    "name": "Synthetic Owner",
                    "email": "owner@example-synthetic.test",
                    "phone": "+66 000 000 000",
                },
                "employees": 60,
                "annual_sales_thb": 120000000,
                "years_in_business": 6,
            }
        )
    if spec.get("roof_area_m2") is not None:
        common["roof_area_m2"] = spec["roof_area_m2"]
    if spec.get("project_type"):
        common["project_type"] = spec["project_type"]
    return common


def write_case(spec, answer_key, owner_info):
    case_dir = OUT_DIR / spec["key"]
    bills_dir = case_dir / "bills"
    bills_dir.mkdir(parents=True, exist_ok=True)

    with open(case_dir / "owner_info.yaml", "w", encoding="utf-8") as handle:
        yaml.safe_dump(owner_info, handle, sort_keys=False)
    with open(case_dir / "answer_key.json", "w", encoding="utf-8") as handle:
        json.dump(answer_key, handle, indent=2)
        handle.write("\n")

    for bill in answer_key["bills"]:
        draw_bill(
            bills_dir / bill["filename"],
            spec,
            answer_key["currency"],
            answer_key["tariff_per_kwh"],
            int(bill["period"].split("-")[1]),
            bill["printed_consumption"],
            bill["printed_unit"],
            bill["printed_cost"],
        )


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic SME cases.")
    parser.add_argument("--only", default=None, help="Generate only this case key.")
    args = parser.parse_args()
    specs = [s for s in CASE_SPECS if args.only is None or s["key"] == args.only]
    if args.only and not specs:
        raise SystemExit(f"unknown case key: {args.only}")
    for spec in specs:
        answer_key, owner_info = build_case(spec)
        write_case(spec, answer_key, owner_info)
        print(f"wrote {OUT_DIR / spec['key']} ({len(answer_key['bills'])} PDFs)")


if __name__ == "__main__":
    main()
