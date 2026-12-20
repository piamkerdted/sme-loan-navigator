"""Intake agent: reads the case folder and catalogues what it received.

No calculations. It reads owner_info.yaml and the list of bill PDFs/images,
asks the LLM to extract per-bill fields, then uses deterministic tools for
monthly summary and completeness. The agent never computes numbers itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .base import BaseAgent, call_tool
from tools import monthly_summary


def _read_yaml(path: Path) -> dict:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _currency_for_market(market: str) -> str:
    config_path = Path(__file__).resolve().parent.parent / "config" / f"{market}.yaml"
    cfg = _read_yaml(config_path)
    tariff = cfg.get("tariff_per_kwh")
    # currency is not explicitly stored; infer from known markets for labeling only.
    if str(market).lower() == "singapore":
        return "SGD"
    if str(market).lower() == "thailand":
        return "THB"
    return "currency"


def _normalize_record(record: dict, *, market: str, default_source_file: str | None = None) -> dict:
    out = dict(record)
    source_file = out.get("source_file") or default_source_file
    source_page = out.get("source_page")
    currency = _currency_for_market(market)

    def wrap_number(key: str, unit: str):
        val = out.get(key)
        if isinstance(val, dict):
            val.setdefault("unit", unit)
            if source_file and not val.get("source_file"):
                val["source_file"] = source_file
            if source_page is not None and val.get("source_page") is None:
                val["source_page"] = source_page
            val.setdefault("tag", "measured")
            return val
        if val is None:
            return None
        return {
            "value": val,
            "unit": unit,
            "tag": "measured",
            "source_file": source_file,
            "source_page": source_page,
        }

    out["kwh"] = wrap_number("kwh", "kWh")
    # Preserve the printed unit for QA (kWh vs MWh mismatch detection).
    printed_unit = out.get("printed_unit") or (out.get("kwh") or {}).get("unit")
    if printed_unit:
        out["printed_unit"] = printed_unit
    out["cost"] = wrap_number("cost", currency)
    tariff = out.get("tariff_band")
    if isinstance(tariff, dict):
        if source_file and not tariff.get("source_file"):
            tariff["source_file"] = source_file
        if source_page is not None and tariff.get("source_page") is None:
            tariff["source_page"] = source_page
        tariff.setdefault("tag", "measured")
        out["tariff_band"] = tariff
    elif tariff is not None:
        out["tariff_band"] = {
            "value": tariff,
            "tag": "measured",
            "source_file": source_file,
            "source_page": source_page,
        }
    else:
        out["tariff_band"] = None

    out["source_file"] = source_file
    out["source_page"] = source_page
    out.setdefault("notes", "")
    return out


def _flatten_figures(records: list[dict]) -> list[dict]:
    figures = []
    for rec in records:
        for key in ("kwh", "cost"):
            val = rec.get(key)
            if isinstance(val, dict) and "value" in val:
                figures.append({
                    "name": f"{rec.get('period')}.{key}",
                    **val,
                })
        # include source_page as traceable evidence marker by being present in record/figures
    return figures


@dataclass
class IntakeInput:
    case_dir: str = ""
    market: str = ""


@dataclass
class IntakeOutput:
    bill_files: list = field(default_factory=list)
    owner_info: dict = field(default_factory=dict)
    bill_records: list = field(default_factory=list)
    monthly_summary: dict = field(default_factory=dict)
    completeness: dict = field(default_factory=dict)
    figures: list = field(default_factory=list)
    notes: str = ""
    synthetic: bool = False


class IntakeAgent(BaseAgent):
    name = "intake"
    allowed_tools = ("completeness", "monthly_summary", "parse_bill_pdfs")

    def build_attachments(self, inputs, ctx):
        case_dir = Path(inputs.case_dir)
        bills_dir = case_dir / "bills"
        attachments = []
        if bills_dir.is_dir():
            for path in sorted(list(bills_dir.glob("*.pdf")) + list(bills_dir.glob("*.png")) + list(bills_dir.glob("*.jpg")) + list(bills_dir.glob("*.jpeg"))):
                mime = "application/pdf" if path.suffix.lower() == ".pdf" else "image/jpeg"
                if path.suffix.lower() == ".png":
                    mime = "image/png"
                attachments.append({"path": str(path), "mime_type": mime, "kind": "pdf" if mime == "application/pdf" else "image"})
        return attachments

    def build_prompt(self, base_prompt: str, inputs, ctx):
        case_dir = Path(inputs.case_dir)
        bills = []
        bills_dir = case_dir / "bills"
        if bills_dir.is_dir():
            bills = sorted(p.name for p in list(bills_dir.glob("*.pdf")) + list(bills_dir.glob("*.png")) + list(bills_dir.glob("*.jpg")) + list(bills_dir.glob("*.jpeg")))
        owner_info = _read_yaml(case_dir / "owner_info.yaml")
        context = {
            "market": inputs.market,
            "case_dir": str(case_dir),
            "bill_files": bills,
            "owner_info": owner_info,
        }
        return (
            base_prompt
            + "\n\nCase context (JSON):\n"
            + yaml.safe_dump(context, sort_keys=False)
            + "\nReturn JSON with keys: bill_records (list), notes (string). "
            + "Each bill_records item must include period, kwh, cost, tariff_band, source_file, source_page."
        )

    def run(self, inputs, run_log, ctx):
        started, fixture, tool_calls, lessons_loaded, lesson_ids, llm_call = self._invoke(inputs, run_log, ctx)

        data = dict(fixture.get("output", {}))
        case_dir = Path(inputs.case_dir)

        bills_dir = case_dir / "bills"
        bills = (
            sorted(p.name for p in list(bills_dir.glob("*.pdf")) + list(bills_dir.glob("*.png")) + list(bills_dir.glob("*.jpg")) + list(bills_dir.glob("*.jpeg")))
            if bills_dir.is_dir()
            else []
        )
        owner_info = _read_yaml(case_dir / "owner_info.yaml")
        market = inputs.market or ctx.market

        parsed_flags: list[dict] = []
        if ctx.mock_llm:
            attachments = self.build_attachments(inputs, ctx)
            pdf_paths = [
                str(att.get("path", ""))
                for att in attachments
                if Path(str(att.get("path", ""))).suffix.lower() == ".pdf"
            ]
            parse_call = call_tool(
                "parse_bill_pdfs",
                self.allowed_tools,
                paths=pdf_paths,
                source_files=[Path(p).name for p in pdf_paths],
            )
            tool_calls.append(parse_call)
            parsed = parse_call.get("result") if parse_call.get("status") == "ok" else {}
            if isinstance(parsed, dict):
                for key in ("bill_records", "months_expected", "synthetic", "notes"):
                    if key in parsed:
                        data[key] = parsed[key]
                parsed_flags = [f for f in (parsed.get("qa_flags") or []) if isinstance(f, dict)]

        raw_records = data.get("bill_records") or []
        if not isinstance(raw_records, list):
            raw_records = []
        bill_records = []
        for rec in raw_records:
            if not isinstance(rec, dict):
                continue
            default_source = rec.get("source_file") or (bills[0] if bills else None)
            bill_records.append(_normalize_record(rec, market=market, default_source_file=default_source))

        # Deterministic tool calls (agent does not compute).
        summary_call = call_tool(
            "monthly_summary",
            self.allowed_tools,
            bill_records=bill_records,
            months_expected=data.get("months_expected") or [f"2026-{m:02d}" for m in range(1, 13)],
            min_completeness=ctx.gates.get("min_completeness") if isinstance(ctx.gates, dict) else None,
        )
        tool_calls.append(summary_call)
        summary = summary_call.get("result") if summary_call.get("status") == "ok" else {}
        if not isinstance(summary, dict):
            summary = {}
        if parsed_flags:
            summary["qa_flags"] = list(summary.get("qa_flags") or []) + parsed_flags

        completeness_call = call_tool(
            "completeness",
            self.allowed_tools,
            months_present=summary.get("months_present", []),
            months_expected=len(data.get("months_expected") or [f"2026-{m:02d}" for m in range(1, 13)]),
            min_completeness=ctx.gates.get("min_completeness") if isinstance(ctx.gates, dict) else None,
        )
        tool_calls.append(completeness_call)
        completeness_result = completeness_call.get("result") if completeness_call.get("status") == "ok" else {}
        if not isinstance(completeness_result, dict):
            completeness_result = {}

        notes = data.get("notes", "")
        synthetic_from_bills = bool(data.get("synthetic", False))
        if synthetic_from_bills and "synthetic" not in str(notes).lower():
            notes = (str(notes).strip() + "\n" if str(notes).strip() else "") + "SYNTHETIC bill data."
        if str(market).lower() == "thailand":
            note_text = str(notes).strip()
            label = "synthetic data - not a real company"
            if label.lower() not in note_text.lower():
                notes = (note_text + ("\n" if note_text else "") + "SYNTHETIC DATA - not a real company.").strip()

        output = IntakeOutput(
            bill_files=bills or data.get("bill_files", []),
            owner_info=owner_info or data.get("owner_info", {}),
            bill_records=bill_records,
            monthly_summary=summary,
            completeness=completeness_result,
            figures=_flatten_figures(bill_records),
            notes=notes,
            synthetic=synthetic_from_bills,
        )

        return self._finalize(run_log, started, inputs, tool_calls, output, lessons_loaded, llm_call=llm_call, lesson_ids=lesson_ids)
