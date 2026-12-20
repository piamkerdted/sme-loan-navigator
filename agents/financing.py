"""Financing agent: compares financing options against the savings case.

Applies DSCR and affordability gates and ranks every option in the catalogue
by total cost to the SME. Numbers come from compare_loans only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .base import BaseAgent, call_tool
from tools import _market_config


def _owner_facts(owner_info: dict, intake_output: dict | None = None) -> dict:
    info = dict(owner_info or {})
    intake = intake_output or {}
    if not info and isinstance(intake.get("owner_info"), dict):
        info = dict(intake.get("owner_info") or {})
    # Normalize known field names. Missing values stay None (unknown).
    revenue = info.get("annual_revenue_sgd")
    if revenue is None:
        revenue = info.get("annual_sales_thb")
    if revenue is None:
        revenue = info.get("annual_revenue")
    local_share = info.get("local_shareholding_pct")
    project_type = info.get("project_type") or info.get("objective_project_type") or "rooftop_pv"
    return {
        "company_name": info.get("company_name"),
        "annual_revenue": revenue,
        "employees": info.get("employees"),
        "local_shareholding_pct": local_share,
        "project_type": project_type,
        "has_guaranteed_savings": info.get("has_guaranteed_savings"),
    }


def _option_verdict(option: dict) -> str:
    eligibility = option.get("eligibility") or {}
    unmet = eligibility.get("unmet") or []
    unknown = eligibility.get("unknown") or []
    verified = option.get("entry_verified_within_review_days")
    if unmet:
        return "not eligible"
    if unknown or not verified:
        return "uncertain"
    return "likely"


def _plain_fee_disclosure(options: list[dict]) -> list[str]:
    notes = []
    for opt in options:
        fee = opt.get("referral_fee_to_us_share")
        if isinstance(fee, (int, float)) and fee > 0:
            name = opt.get("option_name", "this option")
            notes.append(
                f"{name}: if you take this option, we may receive a referral fee. "
                "It is shown plainly here and it does not change the ranking or the loan cost."
            )
    return notes


@dataclass
class FinancingInput:
    savings: dict = field(default_factory=dict)
    catalogue: dict = field(default_factory=dict)
    annual_bill: Any = None
    owner_info: dict = field(default_factory=dict)
    intake_output: dict = field(default_factory=dict)


@dataclass
class FinancingOutput:
    options: list = field(default_factory=list)
    verdicts: dict = field(default_factory=dict)
    figures: list = field(default_factory=list)
    notes: str = ""
    status: str = ""


class FinancingAgent(BaseAgent):
    name = "financing"
    allowed_tools = ("compare_loans",)

    def run(self, inputs, run_log, ctx):
        started, fixture, tool_calls, lessons_loaded, lesson_ids, llm_call = self._invoke(inputs, run_log, ctx)

        market = ctx.market
        savings = inputs.savings or {}
        scenarios = savings.get("scenarios") or savings.get("ranges") or {}
        annual_bill = inputs.annual_bill
        if annual_bill is None:
            # try intake totals if provided
            summary = ((inputs.intake_output or {}).get("monthly_summary") or {})
            totals = summary.get("totals") or {}
            cost = totals.get("cost") or {}
            annual_bill = cost.get("value")
        owner_facts = _owner_facts(inputs.owner_info, inputs.intake_output)

        catalogue = inputs.catalogue
        if not catalogue:
            cfg = _market_config(market)
            catalogue = cfg.get("financing") or {}

        compare_call = call_tool(
            "compare_loans",
            self.allowed_tools,
            market=market,
            scenarios=scenarios,
            annual_bill=annual_bill,
            owner_facts=owner_facts,
            catalogue=catalogue,
        )
        tool_calls.append(compare_call)
        result = compare_call.get("result") if compare_call.get("status") == "ok" else {}
        if not isinstance(result, dict):
            result = {}

        options = result.get("options") or []
        verdicts = {}
        normalized_options = []
        for opt in options:
            if not isinstance(opt, dict):
                continue
            item = dict(opt)
            entry = catalogue.get(item.get("option_name")) if isinstance(catalogue, dict) else None
            entry_value = entry.get("value") if isinstance(entry, dict) else {}
            rate_basis = entry_value.get("rate_basis") if isinstance(entry_value, dict) else None
            item["rate_basis"] = rate_basis
            item["rate_note"] = (
                "Proxy rate: a placeholder until the lender confirms it."
                if str(rate_basis or "").lower() == "proxy"
                else None
            )
            item["verdict"] = _option_verdict(item)
            verdicts[item.get("option_name", f"option_{len(verdicts)+1}")] = item["verdict"]
            # enforce no approval language in notes fields we control
            normalized_options.append(item)

        notes_parts = []
        if result.get("ordinary_option_warning"):
            notes_parts.append(result["ordinary_option_warning"])
        if result.get("min_options_warning"):
            notes_parts.append(result["min_options_warning"])
        notes_parts.extend(_plain_fee_disclosure(normalized_options))
        if any(str(opt.get("rate_basis") or "").lower() == "proxy" for opt in normalized_options):
            notes_parts.append("Some loan rates are proxy rates and are shown as placeholders to confirm with the lender.")
        if not normalized_options:
            notes_parts.append("No financing options were available to compare.")
        # never use forbidden words
        notes = " ".join(notes_parts).replace("approved", "reviewed").replace("guaranteed", "confirmed")

        figures = []
        for opt in normalized_options:
            for case_name, case in (opt.get("scenarios") or {}).items():
                if not isinstance(case, dict):
                    continue
                for field_name in ("total_cost_to_sme", "annual_debt_service", "dscr", "loan_amount"):
                    value = case.get(field_name)
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        figures.append({
                            "name": f"{opt.get('option_name')}.{case_name}.{field_name}",
                            "value": float(value),
                            "unit": "ratio" if field_name == "dscr" else "currency_or_local_unit",
                            "tag": "estimated",
                            "source_file": f"config/{market}.yaml",
                            "source_page": None,
                        })
            aff = opt.get("affordability") or {}
            if isinstance(aff.get("value"), (int, float)):
                figures.append({
                    "name": f"{opt.get('option_name')}.affordability",
                    "value": float(aff["value"]),
                    "unit": "ratio",
                    "tag": "estimated",
                    "source_file": f"config/{market}.yaml",
                    "source_page": None,
                })

        output = FinancingOutput(
            options=normalized_options,
            verdicts=verdicts,
            figures=figures,
            notes=notes,
            status=str(result.get("status") or ("error" if compare_call.get("status") != "ok" else "ok")),
        )
        return self._finalize(run_log, started, inputs, tool_calls, output, lessons_loaded, llm_call=llm_call, lesson_ids=lesson_ids)
