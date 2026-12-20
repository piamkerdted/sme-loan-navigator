"""Savings agent: turns the baseline into a rooftop PV savings case.

In mock mode the agent still calls the deterministic ``sizing`` and
``pv_model`` tools. It chooses base-case inputs from the market config and
uses the smaller of roof capacity and site use as the system size. Only the
short explanation is templated; every number comes from a tool result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .base import BaseAgent, call_tool


# Conservative base-only revision. Width failures are never revised because
# low/high come from the configured bounds and must stay unchanged.
REVISION_ASSUMPTIONS = {
    "capex": "high",
    "generation": "low",
    "self_consumption": "low",
    "export_credit": "low",
}

WIDTH_REASON = (
    "The savings estimate is too uncertain. Narrower, sourced ranges for yield, "
    "self-consumption and export credit are needed."
)

RESPONSE_TEMPLATES = {
    "optimistic_assumptions": (
        "We checked the optimistic assumptions. A revision is allowed only for the base case, "
        "so the low and high cases still use the configured bounds."
    ),
    "tariff_change_after_config_date": (
        "The configured tariff starts after some bills. We kept the configured value and flagged it for review."
    ),
    "estimated_month": (
        "We kept the estimated month tagged as estimated and checked it against the completeness gate."
    ),
    "savings_range_width": (
        "This cannot be resolved by a revision. The range comes from the configured low and high bounds, "
        "so we kept both cases unchanged and left the result as not recommended now."
    ),
}

@dataclass
class SavingsInput:
    baseline: dict = field(default_factory=dict)
    completeness: dict = field(default_factory=dict)
    mode: str = "model"
    challenge: list = field(default_factory=list)
    intake_output: dict = field(default_factory=dict)
    previous_output: dict = field(default_factory=dict)
    tool_results: list = field(default_factory=list)


@dataclass
class SavingsOutput:
    ranges: dict = field(default_factory=dict)
    figures: list = field(default_factory=list)
    assumptions: list = field(default_factory=list)
    verdict: str = ""
    notes: str = ""
    gate_results: dict = field(default_factory=dict)
    reasons: list = field(default_factory=list)
    challenges: list = field(default_factory=list)
    responses: list = field(default_factory=list)
    revision: dict = field(default_factory=dict)
    status: str = ""
    tariff_effective_date: str = ""
    source: str = ""


def _summary(inputs) -> dict:
    baseline = inputs.baseline if isinstance(getattr(inputs, "baseline", None), dict) else {}
    if baseline:
        return baseline
    intake = inputs.intake_output if isinstance(getattr(inputs, "intake_output", None), dict) else {}
    summary = intake.get("monthly_summary")
    return summary if isinstance(summary, dict) else {}


def _owner_info(inputs, ctx) -> dict:
    intake = inputs.intake_output if isinstance(getattr(inputs, "intake_output", None), dict) else {}
    info = intake.get("owner_info")
    if isinstance(info, dict) and info:
        return info
    path = Path(ctx.case_dir) / "owner_info.yaml"
    if path.is_file():
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return {}


def _figures(result: dict) -> list:
    figures = []
    source = result.get("source") or "config/market.yaml"
    for case_name, case in (result.get("ranges") or {}).items():
        if not isinstance(case, dict):
            continue
        for key, unit in (("capex", "currency"), ("annual_savings", "currency"), ("payback_years", "years")):
            value = case.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                figures.append({
                    "name": f"savings.{case_name}.{key}",
                    "value": float(value),
                    "unit": unit,
                    "tag": "estimated",
                    "source_file": source,
                    "source_page": None,
                })
    return figures


def _notes(result: dict, revision: dict) -> str:
    if result.get("status") == "needs_more_data":
        return "We need a few inputs before we can size the system and model savings."
    if revision:
        if revision.get("applied"):
            return "We moved only the base case to a more conservative point inside the configured bounds and re-ran the checks."
        return "We tested a base-only revision, but it was rejected because it would improve a gate result."
    return "We used the configured low, base and high bounds to show a savings range."


def _output(result: dict, *, revision=None, challenges=None, responses=None) -> SavingsOutput:
    result = result if isinstance(result, dict) else {}
    status = str(result.get("status") or "")
    if status == "needs_more_data":
        verdict = "needs more data"
    else:
        verdict = str(result.get("verdict") or "needs more data")
    return SavingsOutput(
        ranges=result.get("ranges") or {},
        figures=_figures(result),
        assumptions=result.get("assumptions") or [],
        verdict=verdict,
        notes=_notes(result, revision),
        gate_results=result.get("gate_results") or {},
        reasons=list(result.get("reasons") or []),
        challenges=list(challenges or []),
        responses=list(responses or []),
        revision=dict(revision or {}),
        status=status or "ok",
        tariff_effective_date=str(result.get("tariff_effective_date") or ""),
        source=str(result.get("source") or ""),
    )


GATE_IMPROVEMENT_DIRECTION = {
    "worth_it": "lower",
    "max_savings_range_width": "lower",
    "max_estimated_share": "lower",
    "min_completeness": "higher",
    "min_dscr_low_case": "higher",
    "min_eligibility_evidence": "higher",
    "min_options_shown": "higher",
    "affordability": "lower",
    "max_owner_question_rounds": "lower",
}


def _gate_improved(before: dict, after: dict) -> tuple[bool, dict]:
    """Return True if any gate moved in its passing direction."""
    changes = {}
    improved = False
    for name, old in (before or {}).items():
        new = (after or {}).get(name)
        if not isinstance(old, dict) or not isinstance(new, dict):
            continue
        old_pass, new_pass = old.get("pass"), new.get("pass")
        old_actual, new_actual = old.get("actual"), new.get("actual")
        changed = False
        if old_pass is False and new_pass is True:
            changed = True
        elif isinstance(old_actual, (int, float)) and isinstance(new_actual, (int, float)):
            direction = GATE_IMPROVEMENT_DIRECTION.get(name)
            if direction == "lower" and new_actual < old_actual:
                changed = True
            elif direction == "higher" and new_actual > old_actual:
                changed = True
        changes[name] = {
            "before": {"actual": old_actual, "pass": old_pass},
            "after": {"actual": new_actual, "pass": new_pass},
            "improved": changed,
        }
        improved = improved or changed
    return improved, changes


def _responses(challenges: list, revision: dict) -> list:
    out = []
    for index, challenge in enumerate(challenges or []):
        item = challenge if isinstance(challenge, dict) else {}
        challenge_type = str(item.get("type") or "")
        response = RESPONSE_TEMPLATES.get(
            challenge_type,
            "We reviewed this point and kept the tool result unchanged.",
        )
        revised_type = (
            challenge_type == "optimistic_assumptions"
            and bool(revision.get("applied"))
        )
        if challenge_type == "savings_range_width":
            response += " We cannot resolve this challenge by a revision."
        out.append({
            "id": str(item.get("id") or f"challenge_{index + 1}"),
            "type": challenge_type,
            "message": str(item.get("message") or ""),
            "response": response,
            "revision": bool(revised_type),
        })
    return out


class SavingsAgent(BaseAgent):
    name = "savings"
    allowed_tools = ("sizing", "pv_model")

    def run(self, inputs, run_log, ctx):
        started, fixture, tool_calls, lessons_loaded, lesson_ids, llm_call = self._invoke(inputs, run_log, ctx)
        data = dict(fixture.get("output", {}))

        if not ctx.mock_llm:
            # Live mode keeps the prompt-driven path; mock mode never needs an
            # LLM-generated number.
            if getattr(inputs, "mode", "model") == "respond":
                prev = inputs.previous_output if isinstance(inputs.previous_output, dict) else {}
                merged = dict(prev)
                merged.update({k: v for k, v in data.items() if v not in ({}, [], "", None)})
                data = merged
            output = _output(data)
            return self._finalize(
                run_log, started, inputs, tool_calls, output, lessons_loaded,
                llm_call=llm_call, lesson_ids=lesson_ids,
            )

        tool_calls = []
        summary = _summary(inputs)
        model_baseline = dict(summary) if isinstance(summary, dict) else {}
        completeness = inputs.completeness if isinstance(getattr(inputs, "completeness", None), dict) else {}
        if completeness:
            model_baseline["completeness"] = completeness
        totals = summary.get("totals") if isinstance(summary, dict) else {}
        totals = totals if isinstance(totals, dict) else {}
        kwh = (totals.get("kwh") or {}).get("value")
        bill = (totals.get("cost") or {}).get("value")
        roof_area = _owner_info(inputs, ctx).get("roof_area_m2")

        sizing_call = call_tool(
            "sizing",
            self.allowed_tools,
            market=ctx.market,
            roof_area_m2=roof_area,
            annual_kwh=kwh,
            baseline=model_baseline,
        )
        tool_calls.append(sizing_call)
        sizing = sizing_call.get("result") if sizing_call.get("status") == "ok" else {}

        system = sizing.get("system_kwp") if isinstance(sizing, dict) and sizing.get("status") == "ok" else None
        pv_call = call_tool(
            "pv_model",
            self.allowed_tools,
            market=ctx.market,
            annual_kwh=kwh,
            annual_bill=bill,
            system_kwp=system,
            assumptions=None,
            baseline=model_baseline,
            gates=ctx.gates,
        )
        tool_calls.append(pv_call)
        result = pv_call.get("result") if pv_call.get("status") == "ok" else {}
        if not isinstance(result, dict):
            result = {}
        if result.get("status") != "ok" and isinstance(sizing, dict) and sizing.get("status") != "ok":
            result = {
                "status": "needs_more_data",
                "reason": sizing.get("reason") or "Sizing inputs are missing.",
            }

        revision = {}
        responses = []
        challenges = []
        if getattr(inputs, "mode", "model") == "respond":
            challenges = [c for c in (inputs.challenge or []) if isinstance(c, dict)]
            challenge_types = {str(c.get("type") or "") for c in challenges}
            previous = inputs.previous_output if isinstance(inputs.previous_output, dict) else {}
            previous_gates = previous.get("gate_results") or {}
            previous_ranges = previous.get("ranges") or {}

            previous_failed = any(
                gate.get("pass") is False
                for gate in previous_gates.values()
                if isinstance(gate, dict)
            )
            should_revise = bool(
                result.get("status") == "ok"
                and "optimistic_assumptions" in challenge_types
                and previous_failed
                and previous_gates.get("max_savings_range_width", {}).get("pass") is not False
            )
            if should_revise:
                revised_call = call_tool(
                    "pv_model",
                    self.allowed_tools,
                    market=ctx.market,
                    annual_kwh=kwh,
                    annual_bill=bill,
                    system_kwp=system,
                    assumptions=REVISION_ASSUMPTIONS,
                    assumption_scope="base_only",
                    baseline=model_baseline,
                    gates=ctx.gates,
                )
                tool_calls.append(revised_call)
                revised = revised_call.get("result") if revised_call.get("status") == "ok" else {}
                if isinstance(revised, dict) and revised.get("status") == "ok":
                    low_before = (previous_ranges.get("low") or {}).get("annual_savings")
                    high_before = (previous_ranges.get("high") or {}).get("annual_savings")
                    low_after = (revised.get("ranges") or {}).get("low", {}).get("annual_savings")
                    high_after = (revised.get("ranges") or {}).get("high", {}).get("annual_savings")
                    unchanged_bounds = low_before == low_after and high_before == high_after
                    gate_improved, gate_changes = _gate_improved(previous_gates, revised.get("gate_results") or {})
                    revision = {
                        "applied": bool(unchanged_bounds and not gate_improved),
                        "rejected_reason": (
                            None if unchanged_bounds and not gate_improved
                            else "Revision would change configured low/high bounds or improve a gate."
                        ),
                        "scope": "base_only",
                        "assumption_buckets": dict(REVISION_ASSUMPTIONS),
                        "source": "pv_model",
                        "gate_changes": gate_changes,
                    }
                    if revision["applied"]:
                        result = revised
            if result.get("gate_results", {}).get("max_savings_range_width", {}).get("pass") is False:
                reason = WIDTH_REASON
                reasons = list(result.get("reasons") or [])
                if reason not in reasons:
                    reasons = [reason] + [r for r in reasons if r != "The low-to-high savings range is wider than the allowed limit."]
                    result = {**result, "reasons": reasons}
            responses = _responses(challenges, revision)
        output = _output(result, revision=revision, challenges=challenges, responses=responses)
        return self._finalize(
            run_log, started, inputs, tool_calls, output, lessons_loaded,
            llm_call=llm_call, lesson_ids=lesson_ids,
        )
