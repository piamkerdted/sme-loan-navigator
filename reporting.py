"""Deterministic report rendering.

The reporter agent writes templates with {{fig:key}} placeholders. This module
fills them from logged run data and rejects untraceable numbers.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from plain_language import (
    GATE_UNITS,
    assumption_label,
    financing_verdict_text,
    gate_label,
    pass_text,
    verdict_headline,
    verdict_note,
)

PLACEHOLDER_RE = re.compile(r"\{\{fig:([a-zA-Z0-9_.-]+)\}\}")

# Allowed numeric tokens in rendered text (not produced by placeholders).
ALLOWED_NUMBER_PATTERNS = [
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),  # ISO date
    re.compile(r"\b\d{4}-\d{2}\b"),        # YYYY-MM period
    re.compile(r"\b(?:19|20)\d{2}\b"),     # year
    re.compile(r"(?m)^\s*\d+\.\s"),        # markdown list numbering
    re.compile(r"(?m)^\s*\d+\)\s"),        # list numbering
]


class ReportBuildError(ValueError):
    pass


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fmt_value(value: Any) -> str:
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return str(value)
    return str(value)


def _get_path(data: Any, path: str):
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict):
            if part not in cur:
                return None
            cur = cur[part]
        elif isinstance(cur, list):
            try:
                idx = int(part)
            except ValueError:
                return None
            if idx < 0 or idx >= len(cur):
                return None
            cur = cur[idx]
        else:
            return None
    return cur


def build_figure_registry(run_log: dict) -> dict[str, Any]:
    """Build a flat registry of allowed placeholder values from run_log."""
    reg: dict[str, Any] = {}

    traces = run_log.get("traces") or []
    by_agent = {}
    for t in traces:
        by_agent.setdefault(t.get("agent"), []).append(t)

    # Intake
    for t in by_agent.get("intake", []):
        out = t.get("output") or {}
        ms = out.get("monthly_summary") or {}
        totals = ms.get("totals") or {}
        kwh = ((totals.get("kwh") or {}).get("value"))
        cost = ((totals.get("cost") or {}).get("value"))
        if kwh is not None:
            reg["annual_kwh"] = kwh
        if cost is not None:
            reg["annual_bill"] = cost
            reg["current_annual_bill"] = cost
        comp = out.get("completeness") or {}
        comp_val = ((comp.get("completeness") or {}).get("value"))
        if comp_val is not None:
            reg["completeness"] = comp_val
        present = comp.get("months_present")
        expected = comp.get("months_expected")
        if present is not None:
            reg["months_present"] = present
        if expected is not None:
            reg["months_expected"] = expected
        # bill records
        for i, rec in enumerate(out.get("bill_records") or []):
            period = rec.get("period") or f"record_{i}"
            for field in ("kwh", "cost"):
                v = rec.get(field)
                if isinstance(v, dict) and v.get("value") is not None:
                    reg[f"bill.{period}.{field}"] = v["value"]

    # Savings
    for t in by_agent.get("savings", []):
        out = t.get("output") or {}
        ranges = out.get("ranges") or {}
        scenarios = ranges.get("scenarios") or ranges
        for case in ("low", "base", "high"):
            s = scenarios.get(case) if isinstance(scenarios, dict) else None
            if not isinstance(s, dict):
                continue
            for k, v in s.items():
                if _is_number(v):
                    reg[f"savings.{case}.{k}"] = v
                elif isinstance(v, dict) and _is_number(v.get("value")):
                    reg[f"savings.{case}.{k}"] = v["value"]
        # common aliases
        for case in ("low", "base", "high"):
            if f"savings.{case}.annual_savings" in reg:
                reg[f"annual_savings_{case}"] = reg[f"savings.{case}.annual_savings"]
            if f"savings.{case}.payback_years" in reg:
                reg[f"payback_{case}"] = reg[f"savings.{case}.payback_years"]
            if f"savings.{case}.capex" in reg:
                reg[f"capex_{case}"] = reg[f"savings.{case}.capex"]
            if f"savings.{case}.dscr" in reg:
                reg[f"dscr_{case}"] = reg[f"savings.{case}.dscr"]
        # top-level verdict
        verdict = out.get("verdict")
        if verdict:
            reg["savings_verdict"] = verdict
        for index, assumption in enumerate(out.get("assumptions") or []):
            if not isinstance(assumption, dict):
                continue
            value = assumption.get("value")
            if _is_number(value):
                reg[f"savings.assumption.{index}.value"] = value
        for gate_name, gate in (out.get("gate_results") or {}).items():
            if not isinstance(gate, dict):
                continue
            for field in ("actual", "limit"):
                value = gate.get(field)
                if _is_number(value):
                    reg[f"savings.gate.{gate_name}.{field}"] = value

    # Financing
    for t in by_agent.get("financing", []):
        out = t.get("output") or {}
        if out.get("skipped"):
            reg["financing_skipped"] = "true"
            reg["financing_skip_reason"] = out.get("reason", "")
            continue
        options = out.get("options") or []
        for opt in options:
            name = opt.get("option_name") or "option"
            for k in ("rank", "referral_fee_to_us_share", "ranking_metric_base_total_cost_to_sme"):
                v = opt.get(k)
                if _is_number(v):
                    reg[f"financing.{name}.{k}"] = v
            for case_name, case in (opt.get("scenarios") or {}).items():
                if not isinstance(case, dict):
                    continue
                for k, v in case.items():
                    if _is_number(v):
                        reg[f"financing.{name}.{case_name}.{k}"] = v
            aff = (opt.get("affordability") or {}).get("value")
            if _is_number(aff):
                reg[f"financing.{name}.affordability"] = aff
        # best passing option
        passing = [o for o in options if o.get("rank_group") == "passes_gates" or o.get("gates_passed")]
        if passing:
            best = passing[0]
            reg["best_option_name"] = best.get("option_name", "")
            for k in ("ranking_metric_base_total_cost_to_sme",):
                if _is_number(best.get(k)):
                    reg[f"best_option.{k}"] = best[k]
            base = (best.get("scenarios") or {}).get("base") or {}
            for k, v in base.items():
                if _is_number(v):
                    reg[f"best_option.base.{k}"] = v
            low = (best.get("scenarios") or {}).get("low") or {}
            for k, v in low.items():
                if _is_number(v):
                    reg[f"best_option.low.{k}"] = v

    # Gates / metadata
    gates = run_log.get("gates") or {}
    for k, v in gates.items():
        if _is_number(v):
            reg[f"gate.{k}"] = v
    reg["run_id"] = run_log.get("run_id", "")
    reg["case"] = run_log.get("case", "")
    reg["market"] = run_log.get("market", "")
    return reg


def render_template(template: str, registry: dict[str, Any]) -> str:
    missing = []

    def repl(match: re.Match) -> str:
        key = match.group(1)
        if key not in registry:
            missing.append(key)
            return match.group(0)
        return _fmt_value(registry[key])

    rendered = PLACEHOLDER_RE.sub(repl, template)
    if missing:
        raise ReportBuildError(
            "Placeholder(s) have no matching logged figure: " + ", ".join(sorted(set(missing)))
        )
    return rendered


def find_untraceable_numbers(text: str) -> list[str]:
    """Return numeric tokens that are not allowed outside placeholders."""
    # Remove allowed patterns by masking.
    masked = text
    # mask placeholders (should not remain after render, but be safe)
    masked = PLACEHOLDER_RE.sub(" ", masked)
    for pat in ALLOWED_NUMBER_PATTERNS:
        masked = pat.sub(" ", masked)
    # find remaining numbers (including decimals/percent/currency)
    offenders = []
    for m in re.finditer(r"(?<![A-Za-z_])[-+]?\$?\d[\d,]*(?:\.\d+)?%?(?![A-Za-z_])", masked):
        token = m.group(0)
        # ignore bare single digits that are part of markdown like "1." already masked; also ignore 0? no.
        offenders.append(token)
    return offenders


def validate_required_disclosures(text: str, *, synthetic: bool, has_proxy_rate: bool, has_referral_fee: bool, has_unresolved_other_criteria: bool) -> list[str]:
    errors = []
    required = "Estimates only, not financial advice; no lender approval is implied"
    if required.lower() not in text.lower():
        errors.append("Missing mandatory disclaimer: estimates/not-advice/no-approval")
    if synthetic and "synthetic" not in text.lower():
        errors.append("Missing SYNTHETIC label for synthetic case")
    if has_proxy_rate and "placeholder rate" not in text.lower():
        errors.append("Proxy rate present but text does not call it a placeholder rate")
    if has_referral_fee and "referral fee" not in text.lower():
        errors.append("Referral fee present but not disclosed in plain language")
    if has_unresolved_other_criteria and "to confirm with the lender" not in text.lower():
        errors.append("Unresolved other_criteria must be listed as 'to confirm with the lender'")
    return errors


def validate_forbidden_words(text: str, *, allowed_quoted_names: list[str] | None = None) -> list[str]:
    allowed_quoted_names = allowed_quoted_names or []
    # Remove quoted product names that are allowed to contain forbidden words.
    cleaned = text
    for name in allowed_quoted_names:
        if not name:
            continue
        # remove quoted occurrences
        for q in ('"', "'", "“", "”"):
            cleaned = cleaned.replace(f'{q}{name}{q}', " ")
        cleaned = cleaned.replace(name, " ") if name in cleaned and any(w in name.lower() for w in ("approved", "guaranteed")) else cleaned

    # Also allow forbidden words only when inside quotes that look like product names.
    # Remove any quoted span containing the forbidden word.
    def strip_quoted_forbidden(m: re.Match) -> str:
        span = m.group(0)
        low = span.lower()
        if "approved" in low or "guaranteed" in low:
            return " "
        return span

    cleaned2 = re.sub(r"[\"'“”][^\"'“”]*[\"'“”]", strip_quoted_forbidden, cleaned)
    errors = []
    for word in ("approved", "guaranteed"):
        if re.search(rf"\b{word}\b", cleaned2, re.IGNORECASE):
            errors.append(f"Forbidden word appears in output: {word}")
    return errors


def build_report(run_log: dict, *, synthetic: bool) -> dict[str, str]:
    registry = build_figure_registry(run_log)
    traces = run_log.get("traces") or []
    by_agent = {}
    for t in traces:
        by_agent.setdefault(t.get("agent"), []).append(t)

    intake = (by_agent.get("intake") or [{}])[-1].get("output") or {}
    savings = (by_agent.get("savings") or [{}])[-1].get("output") or {}
    financing = (by_agent.get("financing") or [{}])[-1].get("output") or {}
    founder = (by_agent.get("founder_review") or [{}])[-1].get("output") or {}
    challenge_response = founder.get("challenge_response") or []
    stage_skips = founder.get("stage_skips") or []
    qa_flags_by_key = {}
    challenge_flags = []
    for t in by_agent.get("qa_redteam", []):
        inp = t.get("inputs") or {}
        out = t.get("output") or {}
        if inp.get("mode") == "challenge":
            challenge_flags.extend(out.get("challenges") or [])
        for flag in out.get("flags") or []:
            if not isinstance(flag, dict):
                continue
            key = (flag.get("type"), (flag.get("evidence") or {}).get("period"))
            qa_flags_by_key[key] = flag
    qa_flags = list(qa_flags_by_key.values())

    savings_verdict = str(savings.get("verdict") or "").strip().lower()
    financing_skipped = bool(financing.get("skipped")) or savings_verdict != "recommended"

    # detect proxy rates / referral fees / unresolved other_criteria
    has_proxy_rate = False
    has_referral_fee = False
    has_unresolved_other_criteria = False
    allowed_quoted_names = []
    for opt in (financing.get("options") or []):
        name = opt.get("option_name") or ""
        provider = opt.get("provider") or ""
        for n in (name, provider):
            if n:
                allowed_quoted_names.append(str(n))
        if str((opt.get("type") or "")).lower():
            pass
        # proxy: look into source text? easier detect from registry context / option raw
        if opt.get("referral_fee_to_us_share") and float(opt.get("referral_fee_to_us_share") or 0) > 0:
            has_referral_fee = True
        unknown = ((opt.get("eligibility") or {}).get("unknown") or [])
        if any(u.get("criterion") == "other_criteria" for u in unknown):
            has_unresolved_other_criteria = True
    # also inspect run_log traces for proxy markers
    raw = json.dumps(run_log).lower()
    if "rate_basis" in raw and "proxy" in raw:
        has_proxy_rate = True

    owner_template = _owner_summary_template(
        registry=registry,
        synthetic=synthetic,
        savings_verdict=savings_verdict,
        financing_skipped=financing_skipped,
        financing=financing,
        savings=savings,
        intake=intake,
        qa_flags=qa_flags,
        challenge_response=challenge_response,
        stage_skips=stage_skips,
        has_proxy_rate=has_proxy_rate,
        has_referral_fee=has_referral_fee,
        has_unresolved_other_criteria=has_unresolved_other_criteria,
    )
    app_template = _application_pack_template(
        registry=registry,
        synthetic=synthetic,
        savings_verdict=savings_verdict,
        financing_skipped=financing_skipped,
        financing=financing,
        savings=savings,
        intake=intake,
        qa_flags=qa_flags,
        challenge_flags=challenge_flags,
        challenge_response=challenge_response,
        stage_skips=stage_skips,
        has_proxy_rate=has_proxy_rate,
        has_referral_fee=has_referral_fee,
        has_unresolved_other_criteria=has_unresolved_other_criteria,
    )

    # Validate templates before rendering: reporter/templates must not type numbers.
    for name, template in (("owner_summary", owner_template), ("application_pack", app_template)):
        num_errors = find_untraceable_numbers(template)
        if num_errors:
            raise ReportBuildError(f"{name} contains numbers not produced by placeholders: {num_errors[:10]}")

    owner_summary = render_template(owner_template, registry)
    application_pack = render_template(app_template, registry)

    for name, text in (("owner_summary", owner_summary), ("application_pack", application_pack)):
        disclosure_errors = validate_required_disclosures(
            text,
            synthetic=synthetic,
            has_proxy_rate=has_proxy_rate,
            has_referral_fee=has_referral_fee,
            has_unresolved_other_criteria=has_unresolved_other_criteria,
        )
        if disclosure_errors:
            raise ReportBuildError(f"{name}: " + "; ".join(disclosure_errors))
        forbidden = validate_forbidden_words(text, allowed_quoted_names=allowed_quoted_names)
        if forbidden:
            raise ReportBuildError(f"{name}: " + "; ".join(forbidden))

    return {
        "owner_summary": owner_summary,
        "application_pack": application_pack,
        "registry": {k: v for k, v in registry.items() if isinstance(v, (str, int, float, bool))},
    }


def _owner_summary_template(*, registry, synthetic, savings_verdict, financing_skipped, financing, savings, intake, qa_flags, challenge_response, stage_skips, has_proxy_rate, has_referral_fee, has_unresolved_other_criteria):
    syn = "SYNTHETIC (test data, not a real company)\n\n" if synthetic else ""
    lines = [f"# Owner summary\n\n{syn}"]
    lines.append("Estimates only, not financial advice; no lender approval is implied.\n\n")
    lines.append("## What we found (first page)\n")
    if "current_annual_bill" in registry:
        lines.append("- Current annual electricity bill: {{fig:current_annual_bill}} (from your bills).\n")
    else:
        lines.append("- Current annual electricity bill: not available from the bills provided.\n")

    lines.append(f"- Result: {savings_verdict or 'needs more data'}.\n")
    lines.append(f"- In plain words: {verdict_headline(savings_verdict)}\n")
    lines.append(f"- {verdict_note(savings_verdict)}\n")

    if savings_verdict == "recommended" and "annual_savings_low" in registry and "annual_savings_high" in registry:
        lines.append("- Expected yearly saving (range): {{fig:annual_savings_low}} to {{fig:annual_savings_high}}.\n")
        if "payback_base" in registry:
            lines.append("- Time to pay back the cost (base case): {{fig:payback_base}} years.\n")
        # best loan option
        if not financing_skipped and financing.get("options"):
            best = None
            for opt in financing.get("options", []):
                if opt.get("rank_group") == "passes_gates" or opt.get("gates_passed"):
                    best = opt
                    break
            if best:
                name = best.get("option_name", "the top option")
                lines.append(f"- Best loan option: {name}. It has the lowest estimated total cost among options that pass the checks.\n")
            else:
                lines.append("- Best loan option: none passed the checks. See the reasons below.\n")
        elif financing_skipped:
            lines.append("- Loan options were not compared because the savings result is not recommended.\n")
    else:
        # not recommended / needs more data
        reasons = []
        for item in savings.get("reasons") or []:
            text = str(item).strip()
            if text and text not in reasons:
                reasons.append(text)
        if reasons:
            lines.append("- Why:\n")
            for reason in reasons:
                lines.append(f"  - {reason.rstrip('.')}.\n")
        if savings_verdict == "needs more data":
            lines.append("- What is missing: a full year of bills and the site details (roof size, business size, and local ownership).\n")
        lines.append("- What data or change would help: provide a full year of bills, confirm roof size and site details, and check the latest electricity rate and installer quote.\n")
        lines.append("- Financing section: not included because the savings result is not recommended.\n")

    lines.append("\n## Checks and answers\n")
    if challenge_response:
        for item in challenge_response[:10]:
            if not isinstance(item, dict):
                continue
            message = str(item.get("message") or "A check was raised.").strip()
            response = str(item.get("response") or "No response was recorded.").strip()
            lines.append(f"- Check: {message} Answer: {response}\n")
    else:
        lines.append("- No extra checks were raised.\n")
    for skip in stage_skips[:10]:
        if isinstance(skip, dict):
            lines.append(f"- Skipped {skip.get('stage', 'a stage')}: {str(skip.get('reason', 'not run')).rstrip('.')}.\n")

    lines.append("\n## What is still uncertain\n")
    uncertainties = []
    for flag in qa_flags[:5]:
        if isinstance(flag, dict):
            uncertainties.append(flag.get("message") or flag.get("type") or "A data check is still open.")
    if not uncertainties:
        uncertainties.append("Bills and site details may still need confirmation.")
    if has_proxy_rate:
        uncertainties.append("Some loan rates are placeholder rates and must be confirmed with the lender.")
    for u in uncertainties[:5]:
        lines.append(f"- {u}\n")
    if has_referral_fee:
        lines.append("- Referral fee disclosure: if a shown option includes a referral fee to us, we disclose it in plain language and it does not change the ranking.\n")
    if has_unresolved_other_criteria:
        lines.append("- Some lender criteria are still to confirm with the lender.\n")
    lines.append("\n_Estimates only, not financial advice; no lender approval is implied._\n")
    return "".join(lines)


def _application_pack_template(*, registry, synthetic, savings_verdict, financing_skipped, financing, savings, intake, qa_flags, challenge_flags, challenge_response, stage_skips, has_proxy_rate, has_referral_fee, has_unresolved_other_criteria):
    syn = "SYNTHETIC (test data, not a real company)\n\n" if synthetic else ""
    lines = [f"# Application pack\n\n{syn}"]
    lines.append("Estimates only, not financial advice; no lender approval is implied.\n\n")

    lines.append("## Baseline and source trail\n")
    if "current_annual_bill" in registry:
        lines.append("- Annual bill (from bills): {{fig:current_annual_bill}}.\n")
    if "annual_kwh" in registry:
        lines.append("- Annual electricity use: {{fig:annual_kwh}} kWh.\n")
    if "months_present" in registry and "months_expected" in registry:
        lines.append("- Months covered: {{fig:months_present}} of {{fig:months_expected}}.\n")
    lines.append("- Source trail: bill records and tool outputs in run_log.json.\n")

    lines.append("\n## QA flags and how they were resolved\n")
    if qa_flags:
        for flag in qa_flags:
            if not isinstance(flag, dict):
                continue
            msg = flag.get("message") or flag.get("type") or "flag"
            status = "resolved" if flag.get("resolved") else "open / needs confirmation"
            lines.append(f"- {msg} — {status}.\n")
    else:
        lines.append("- No QA flags were recorded.\n")

    lines.append("\n## Red-team challenges and responses\n")
    if challenge_response:
        for item in challenge_response[:10]:
            if not isinstance(item, dict):
                continue
            message = str(item.get("message") or "A check was raised.").strip()
            response = str(item.get("response") or "No response was recorded.").strip()
            lines.append(f"- Check: {message} Answer: {response}\n")
    else:
        lines.append("- No extra challenges were recorded.\n")
    for skip in stage_skips[:10]:
        if isinstance(skip, dict):
            lines.append(f"- Skipped {skip.get('stage', 'a stage')}: {str(skip.get('reason', 'not run')).rstrip('.')}.\n")

    lines.append("\n## The numbers behind this result\n")
    if "annual_savings_low" in registry and "annual_savings_high" in registry:
        lines.append("- Expected yearly saving range: {{fig:annual_savings_low}} to {{fig:annual_savings_high}}.\n")
    if "payback_low" in registry and "payback_high" in registry:
        lines.append("- Payback range: {{fig:payback_low}} to {{fig:payback_high}} years.\n")
    assumptions = savings.get("assumptions") or []
    if assumptions:
        for index, a in enumerate(assumptions[:10]):
            if not isinstance(a, dict):
                continue
            key = f"savings.assumption.{index}.value"
            value = f"{{{{fig:{key}}}}}" if key in registry else str(a.get("value", "not available"))
            source = str(a.get("source_file") or a.get("source") or "logged tool output")
            date = str(a.get("effective_date") or "")
            suffix = f" Source: {source}." + (f" Effective: {date}." if date else "")
            lines.append(f"- Setting used: {assumption_label(a.get('name', 'assumption'))} = {value}.{suffix}\n")
    else:
        lines.append("- Settings used: see the savings details in run_log.json.\n")

    gate_results = savings.get("gate_results") or {}
    if gate_results:
        lines.append("\n## How each check scored\n")
        for gate_name, gate in gate_results.items():
            if not isinstance(gate, dict):
                continue
            actual_key = f"savings.gate.{gate_name}.actual"
            limit_key = f"savings.gate.{gate_name}.limit"
            actual = f"{{{{fig:{actual_key}}}}}" if actual_key in registry else "not available"
            limit = f"{{{{fig:{limit_key}}}}}" if limit_key in registry else "not available"
            unit = GATE_UNITS.get(gate_name, "")
            unit_text = f" {unit}" if unit else ""
            lines.append(
                f"- {gate_label(gate_name)}: {actual}{unit_text}. "
                f"Allowed: {limit}. Result: {pass_text(gate.get('pass'))}.\n"
            )

    lines.append("\n## Money summary\n")
    if "capex_base" in registry:
        lines.append("- Upfront cost (base case): {{fig:capex_base}}.\n")
    if "dscr_low" in registry:
        lines.append("- Loan repayment cover in the cautious case: {{fig:dscr_low}} times.\n")
    lines.append(f"- Our recommendation: {savings_verdict or 'not available'}.\n")

    lines.append("\n## Financing comparison and verdicts\n")
    if financing_skipped or not financing.get("options"):
        reason = financing.get("notes") or "Financing was not run because the savings verdict was not recommended."
        lines.append(f"- Financing not included: {str(reason).rstrip('.')}.\n")
        if has_proxy_rate:
            lines.append("- Rate note: any proxy rate is a placeholder rate and must be confirmed with the lender.\n")
    else:
        for opt in financing.get("options", []):
            name = opt.get("option_name", "option")
            verdict = opt.get("verdict", "uncertain")
            lines.append(f"- {name}: {financing_verdict_text(verdict)}.\n")
            if opt.get("rate_basis"):
                lines.append(f"  - Rate basis: {'placeholder rate' if str(opt['rate_basis']).lower() == 'proxy' else opt['rate_basis']}.\n")
            if has_proxy_rate:
                lines.append("  - Rate note: any proxy rate is shown as a placeholder rate and must be confirmed with the lender.\n")
            if (opt.get("referral_fee_to_us_share") or 0) and float(opt.get("referral_fee_to_us_share") or 0) > 0:
                lines.append("  - Referral fee disclosure: we may receive a referral fee for this option; it is disclosed here in plain language and does not affect the ranking.\n")
            unknown = ((opt.get("eligibility") or {}).get("unknown") or [])
            if any(u.get("criterion") == "other_criteria" for u in unknown):
                lines.append("  - Lender-specific criteria are still to confirm with the lender.\n")
        if has_unresolved_other_criteria:
            lines.append("- Some lender criteria are still to confirm with the lender.\n")

    lines.append("\n## Criteria still to confirm with the lender\n")
    found = False
    for opt in (financing.get("options") or []):
        unknown = ((opt.get("eligibility") or {}).get("unknown") or [])
        if any(u.get("criterion") == "other_criteria" for u in unknown):
            found = True
            lines.append(
                f"- {opt.get('option_name','option')}: lender-specific criteria "
                "still to confirm with the lender.\n"
            )
    if not found:
        lines.append("- No lender-specific criteria recorded; confirm final terms with the lender.\n")

    lines.append("\n_Estimates only, not financial advice; no lender approval is implied._\n")
    return "".join(lines)
