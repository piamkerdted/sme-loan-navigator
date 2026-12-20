"""Test-only helpers for writing simple bill PDFs the deterministic parser reads."""

from __future__ import annotations

import calendar
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


def write_bill(path: Path | str, lines, *, synthetic: bool = False) -> Path:
    """Write a single-page PDF containing the exact text lines supplied."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    width, height = A4
    page = canvas.Canvas(str(path), pagesize=A4)
    y = height - 60
    if synthetic:
        page.drawString(50, y, "SYNTHETIC - NOT A REAL BILL")
        y -= 30
    for line in lines:
        page.drawString(50, y, str(line))
        y -= 20
    page.showPage()
    page.save()
    return path


def write_clean_bills(
    case_dir: Path | str,
    *,
    months=None,
    kwh: float = 1000.0,
    tariff: float = 0.30,
    currency: str = "SGD",
    synthetic: bool = True,
    year: int = 2026,
) -> Path:
    """Write one clean bill per month, with no QA flags."""
    case_dir = Path(case_dir)
    bills_dir = case_dir / "bills"
    bills_dir.mkdir(parents=True, exist_ok=True)
    months = list(months) if months is not None else list(range(1, 13))
    width, height = A4

    for month in months:
        period = f"{year}-{month:02d}"
        start = f"{year}-{month:02d}-01"
        end = f"{year}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"
        cost = round(kwh * tariff, 2)
        path = bills_dir / f"bill_{period}.pdf"
        page = canvas.Canvas(str(path), pagesize=A4)
        y = height - 60
        if synthetic:
            page.drawString(50, y, "SYNTHETIC - NOT A REAL BILL")
            y -= 30
        for line in (
            f"Billing period: {start} to {end} ({period})",
            f"Consumption: {kwh:g} kWh",
            f"Tariff: {tariff:g} {currency}/kWh",
            f"Energy charge: {currency} {cost:,.2f}",
        ):
            page.drawString(50, y, line)
            y -= 20
        page.showPage()
        page.save()
    return bills_dir
