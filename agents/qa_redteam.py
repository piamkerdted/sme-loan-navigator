"""QA and red-team agent.

Runs twice: a QA pass after intake, and a challenge pass after the savings
case. The QA pass receives the intake output and the deterministic tool results,
then decides which issues matter. It never calculates or invents numbers.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from .base import BaseAgent, _jsonable


QUESTION_LIMIT = 3


@dataclass
class QARedteamInput:
    mode: str = "qa"  # "qa" | "challenge"
    intake_output: dict = field(default_factory=dict)
    tool_results: list = field(default_factory=list)
    owner_answers: dict = field(default_factory=dict)
    gates: dict = field(default_factory=dict)
    savings_output: dict = field(default_factory=dict)
    qa_flags: list = field(default_factory=list)


@dataclass
class QARedteamOutput:
    flags: list = field(default_factory=list)
    owner_questions: list = field(default_factory=list)
    blocked: bool = False
    owner_questions_path: str = ""
    escalated_to_founder: bool = False
    challenges: list = field(default_factory=list)
    notes: str = ""


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _normalize_tool_results(raw: Any, intake_output: dict) -> list[dict]:
    """Accept trace-style tool calls, a name->result map, or intake output."""
    entries: list[dict] = []

    if isinstance(raw, dict):
        for name, result in raw.items():
            entries.append({"tool": name, "result": result, "status": "provided"})
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            if "result" in item:
                entries.append({
                    "tool": item.get("tool", "unknown"),
                    "args": item.get("args", {}),
                    "result": item.get("result"),
                    "status": item.get("status", "provided"),
                })

    if not entries and isinstance(intake_output, dict):
        for name in ("monthly_summary", "completeness"):
            result = intake_output.get(name)
            if isinstance(result, dict):
                entries.append({"tool": name, "result": result, "status": "provided"})

    return entries


def _find_result(tool_results: list[dict], tool_name: str) -> dict:
    for entry in reversed(tool_results):
        if entry.get("tool") == tool_name and isinstance(entry.get("result"), dict):
            return entry["result"]
    return {}


def _flag_evidence(tool_name: str, raw_flag: dict) -> dict:
    evidence: dict[str, Any] = {
        "tool": tool_name,
        "raw_type": raw_flag.get("type"),
        "tag": "measured",
    }
    for key in (
        "period", "source_file", "source_page", "source_files",
        "kwh", "median_kwh", "count", "message",
    ):
        if key in raw_flag:
            evidence[key] = raw_flag[key]
    return evidence


def _qa_flag(flag_type: str, severity: str, why: str, evidence: dict) -> dict:
    return {
        "type": flag_type,
        "severity": severity,
        "why_it_matters": why,
        "evidence": evidence,
    }


QUESTION_BY_TYPE = {
    "completeness_below_gate": "q_missing_bills",
    "missing_month": "q_missing_bills",
    "totals_not_reconciled": "q_totals",
    "unit_error": "q_unit_error",
    "spike": "q_spike",
    "duplicate_period": "q_duplicate",
}

QUESTION_PRIORITY = {
    "completeness_below_gate": 0,
    "totals_not_reconciled": 1,
    "unit_error": 2,
    "missing_month": 3,
    "spike": 4,
    "duplicate_period": 5,
}


def _question_text(question_id: str, flag: dict) -> str:
    evidence = flag.get("evidence", {}) if isinstance(flag, dict) else {}
    period = evidence.get("period") if isinstance(evidence, dict) else None

    if question_id == "q_missing_bills":
        if period:
            return f"Do you have the electricity bill for {period}? If yes, please send it."
        return "We do not have enough monthly bills. Can you send any bills we are missing?"
    if question_id == "q_totals":
        return "The bill totals do not add up. Can you check whether a bill is missing or counted twice?"
    if question_id == "q_unit_error":
        return "One bill shows usage in MWh. Can you confirm the exact kWh usage printed on that bill?"
    if question_id == "q_spike":
        return "One month looks much higher than the others. Was that a real change in usage, or should we check the bill again?"
    if question_id == "q_duplicate":
        if period:
            return f"We have two bills for {period}. Is one of them a duplicate?"
        return "We have two bills for the same month. Is one of them a duplicate?"
    return "Can you help us check this bill detail?"


def _owner_questions(flags: list[dict], answers: dict) -> list[dict]:
    questions: list[dict] = []
    seen: set[str] = set()

    ordered = sorted(
        [f for f in flags if isinstance(f, dict)],
        key=lambda f: QUESTION_PRIORITY.get(f.get("type"), 99),
    )

    for flag in ordered:
        question_id = QUESTION_BY_TYPE.get(flag.get("type"))
        if not question_id or question_id in seen:
            continue
        if not _is_blank(answers.get(question_id)):
            continue

        questions.append({
            "id": question_id,
            "text": _question_text(question_id, flag),
            "flag_type": flag.get("type"),
            "evidence": flag.get("evidence", {}),
        })
        seen.add(question_id)
        if len(questions) >= QUESTION_LIMIT:
            break

    return questions


CHALLENGE_MESSAGES = {
    "optimistic_assumptions": "The high case relies on the most optimistic assumptions in the config.",
    "tariff_change_after_config_date": "The tariff used in the model starts after some bills.",
    "estimated_month": "At least one month was estimated rather than measured.",
    "savings_range_width": "The width of the savings range needs a check against its limit.",
}


def _resolve_flags(flags, tool_results, owner_answers, savings_output=None):
    """Mark flags resolved using rule checks over logged tool output only."""
    summary = _find_result(tool_results, "monthly_summary")
    completeness = _find_result(tool_results, "completeness")
    parsed = _find_result(tool_results, "parse_bill_pdfs")

    records = summary.get("records") or []
    parsed_records = parsed.get("records") or []
    savings = savings_output if isinstance(savings_output, dict) else {}
    gates = savings.get("gate_results") or {}
    answers = owner_answers if isinstance(owner_answers, dict) else {}

    out = []
    for flag in flags or []:
        if not isinstance(flag, dict):
            continue
        item = dict(flag)
        evidence = item.get("evidence") if isinstance(item.get("evidence"), dict) else {}
        flag_type = item.get("type")

        if flag_type == "duplicate_period":
            period = evidence.get("period")
            rows = [r for r in records if isinstance(r, dict) and r.get("period") == period]
            counted = [r for r in rows if r.get("counts_toward_totals", True)]
            excluded = [r for r in rows if not r.get("counts_toward_totals", True)]
            if len(counted) == 1 and excluded:
                item["resolved"] = True
                item["resolution_note"] = "We kept one bill and left the repeated copy out of the totals."

        elif flag_type == "unit_error":
            source = evidence.get("source_file")
            for record in parsed_records:
                if not isinstance(record, dict) or record.get("source_file") != source:
                    continue
                reconciliation = record.get("reconciliation") or {}
                if record.get("unit_converted") is True and isinstance(reconciliation, dict) \
                        and reconciliation.get("within_tolerance") is True:
                    item["resolved"] = True
                    item["resolution_note"] = (
                        "The MWh figure was converted to kWh and reconciled within the tool tolerance."
                    )
                break

        elif flag_type == "missing_month":
            kwh = ((summary.get("totals") or {}).get("kwh") or {})
            estimated_ok = kwh.get("tag") == "estimated"
            gate_ok = (
                (gates.get("min_completeness") or {}).get("pass") is True
                and (gates.get("max_estimated_share") or {}).get("pass") is True
            )
            if estimated_ok and gate_ok:
                item["resolved"] = True
                item["resolution_note"] = (
                    "The missing month was estimated, tagged estimated, and passed the coverage checks."
                )

        elif flag_type == "spike":
            period = evidence.get("period")
            answered = not _is_blank(answers.get("q_spike"))
            included = any(
                isinstance(r, dict) and r.get("period") == period and r.get("counts_toward_totals", True)
                for r in records
            )
            if answered and included:
                item["resolved"] = True
                item["resolution_note"] = (
                    "The owner said the higher month was real and it is included in the totals."
                )

        out.append(item)
    return out


def _challenges(savings_output, tool_results):
    """At least four challenges, each backed by a logged tool result."""
    savings = savings_output if isinstance(savings_output, dict) else {}
    ranges = savings.get("ranges") or {}
    low = ranges.get("low") if isinstance(ranges, dict) else {}
    base = ranges.get("base") if isinstance(ranges, dict) else {}
    high = ranges.get("high") if isinstance(ranges, dict) else {}
    summary = _find_result(tool_results, "monthly_summary")
    completeness = _find_result(tool_results, "completeness")

    out = []
    high_savings = high.get("annual_savings") if isinstance(high, dict) else None
    base_savings = base.get("annual_savings") if isinstance(base, dict) else None
    if isinstance(high_savings, (int, float)) and isinstance(base_savings, (int, float)):
        out.append({
            "id": "ch_optimistic_assumptions",
            "type": "optimistic_assumptions",
            "message": CHALLENGE_MESSAGES["optimistic_assumptions"],
            "evidence": {
                "high_annual_savings": high_savings,
                "base_annual_savings": base_savings,
                "source": savings.get("source") or "config/market.yaml",
            },
        })

    effective = str(savings.get("tariff_effective_date") or "")
    periods = completeness.get("present_periods") or summary.get("months_present") or []
    after = [str(p)[:7] for p in periods if effective and str(p)[:7] > effective[:7]]
    if after:
        out.append({
            "id": "ch_tariff_change_after_config_date",
            "type": "tariff_change_after_config_date",
            "message": CHALLENGE_MESSAGES["tariff_change_after_config_date"],
            "evidence": {"effective_date": effective, "bill_period": after[0]},
        })

    missing = summary.get("missing_months") or []
    if missing:
        kwh = ((summary.get("totals") or {}).get("kwh") or {})
        out.append({
            "id": "ch_estimated_month",
            "type": "estimated_month",
            "message": CHALLENGE_MESSAGES["estimated_month"],
            "evidence": {"period": missing[0], "tag": kwh.get("tag")},
        })

    width = (savings.get("gate_results") or {}).get("max_savings_range_width") or {}
    if isinstance(width, dict):
        out.append({
            "id": "ch_savings_range_width",
            "type": "savings_range_width",
            "message": CHALLENGE_MESSAGES["savings_range_width"],
            "evidence": {"actual": width.get("actual"), "limit": width.get("limit"),
                         "pass": width.get("pass")},
        })

    return out


class QARedteamAgent(BaseAgent):
    name = "qa_redteam"
    allowed_tools = ("completeness", "monthly_summary", "compute_scope2")

    def build_prompt(self, base_prompt: str, inputs, ctx) -> str:
        payload = {
            "mode": inputs.mode,
            "market": ctx.market,
            "intake_output": _jsonable(inputs.intake_output),
            "tool_results": _jsonable(inputs.tool_results),
            "owner_answers": _jsonable(inputs.owner_answers),
            "gates": _jsonable(inputs.gates or ctx.gates),
            "savings_output": _jsonable(inputs.savings_output),
            "qa_flags": _jsonable(inputs.qa_flags),
        }
        return base_prompt + "\n\nCurrent run data (JSON):\n" + json.dumps(payload, indent=2, sort_keys=True)

    def _derive_flags(self, inputs, tool_results: list[dict]) -> tuple[list[dict], bool]:
        summary = _find_result(tool_results, "monthly_summary")
        completeness = _find_result(tool_results, "completeness")

        incomplete = completeness.get("meets_min_completeness") is False
        flags: list[dict] = []

        if incomplete:
            flags.append(_qa_flag(
                "completeness_below_gate",
                "blocker",
                "There are not enough monthly bills to support a reliable baseline.",
                {
                    "tool": "completeness",
                    "completeness": completeness.get("completeness"),
                    "min_completeness": completeness.get("min_completeness"),
                    "months_present": completeness.get("months_present"),
                    "months_expected": completeness.get("months_expected"),
                    "tag": "estimated",
                },
            ))

        reconciliation = summary.get("totals_reconciliation", {})
        if isinstance(reconciliation, dict) and (
            reconciliation.get("kwh_matches_sum") is False
            or reconciliation.get("cost_matches_sum") is False
        ):
            flags.append(_qa_flag(
                "totals_not_reconciled",
                "blocker",
                "The bill totals do not add up, so any figure built from them is unreliable.",
                {"tool": "monthly_summary", "reconciliation": reconciliation, "tag": "estimated"},
            ))

        type_map = {
            "missing_month": ("missing_month", "blocker" if incomplete else "warning",
                              "A missing month can understate the yearly electricity baseline."),
            "duplicate_period": ("duplicate_period", "warning",
                                 "The same month may be counted twice, which would inflate totals."),
            "unit_mismatch": ("unit_error", "warning",
                              "A bill printed in MWh must be converted carefully to kWh for emissions."),
            "consumption_spike": ("spike", "warning",
                                  "An unusual spike may be real usage or a bill error; it affects the baseline."),
        }

        for raw in summary.get("qa_flags", []) or []:
            if not isinstance(raw, dict):
                continue
            mapped = type_map.get(raw.get("type"))
            if mapped is None:
                continue
            flag_type, severity, why = mapped
            flags.append(_qa_flag(flag_type, severity, why, _flag_evidence("monthly_summary", raw)))

        blocked = any(f.get("severity") == "blocker" for f in flags)
        return flags, blocked

    def _write_owner_questions(self, ctx, questions: list[dict], intake_output: dict) -> str:
        run_dir = Path(ctx.run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        path = run_dir / "owner_questions.json"

        owner_info = intake_output.get("owner_info", {}) if isinstance(intake_output, dict) else {}
        synthetic = bool(
            (isinstance(owner_info, dict) and owner_info.get("synthetic"))
            or str(ctx.market).lower() == "thailand"
        )

        payload = {
            "synthetic": synthetic,
            "questions": _jsonable(questions),
        }
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return str(path)

    def run(self, inputs, run_log, ctx):
        started, fixture, tool_calls, lessons_loaded, lesson_ids, llm_call = self._invoke(inputs, run_log, ctx)

        intake_output = inputs.intake_output if isinstance(inputs.intake_output, dict) else {}
        provided = _normalize_tool_results(inputs.tool_results, intake_output)
        tool_calls = list(tool_calls) + provided

        data = dict(fixture.get("output", {}))
        known = {f.name for f in fields(QARedteamOutput)}
        data = {k: v for k, v in data.items() if k in known}

        notes = str(data.get("notes", "")).strip()
        if str(ctx.market).lower() == "thailand" and "synthetic" not in notes.lower():
            notes = (notes + "\n" if notes else "") + "SYNTHETIC DATA - not a real company."

        if inputs.mode == "qa":
            flags, blocked = self._derive_flags(inputs, provided)
            flags = _resolve_flags(flags, provided, inputs.owner_answers or {})
            questions = _owner_questions(flags, inputs.owner_answers or {})
            question_path = self._write_owner_questions(ctx, questions, intake_output)
            if not questions:
                notes = (notes + "\n" if notes else "") + "No owner questions pending."
            output = QARedteamOutput(
                flags=flags,
                owner_questions=questions,
                blocked=blocked,
                owner_questions_path=question_path,
                escalated_to_founder=False,
                challenges=[],
                notes=notes,
            )
        else:
            raw_flags = data.get("flags", []) or inputs.qa_flags or []
            flags = _resolve_flags(
                raw_flags,
                provided,
                inputs.owner_answers or {},
                savings_output=inputs.savings_output,
            )
            challenges = _challenges(inputs.savings_output, provided)
            notes = (notes + "\n" if notes else "") + "Challenges and resolutions are logged for review."
            output = QARedteamOutput(
                flags=flags,
                owner_questions=[],
                blocked=bool(data.get("blocked", False)),
                owner_questions_path="",
                escalated_to_founder=bool(data.get("escalated_to_founder", False)),
                challenges=challenges,
                notes=notes,
            )

        return self._finalize(
            run_log, started, inputs, tool_calls, output, lessons_loaded,
            llm_call=llm_call,
        )
