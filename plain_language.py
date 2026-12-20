"""Plain-language labels shared by the owner pages and reports.

Wording only: no thresholds, config values or calculations live here.
"""

from __future__ import annotations

GATE_LABELS = {
    "worth_it": "Time to pay back the cost",
    "max_savings_range_width": "How wide the savings range is",
    "max_estimated_share": "How much bill data is estimated",
    "min_completeness": "How many months of bills we have",
    "min_dscr_low_case": "Loan repayment cover in the cautious case",
    "affordability": "Loan repayment share of savings",
    "max_owner_question_rounds": "Owner question rounds",
    "min_eligibility_evidence": "Eligibility evidence",
    "min_options_shown": "Loan options shown",
    "review_days": "How fresh the settings are",
}

GATE_UNITS = {
    "worth_it": "years",
    "max_savings_range_width": "ratio",
    "max_estimated_share": "share",
    "min_completeness": "share",
    "min_dscr_low_case": "times cover",
    "affordability": "share",
}


def gate_label(name: str) -> str:
    return GATE_LABELS.get(str(name), str(name).replace("_", " ").capitalize())


def assumption_label(name: str) -> str:
    name = str(name or "assumption")
    if name == "system_kwp":
        return "System size"
    if name == "tariff_per_kwh":
        return "Electricity price per unit"
    if name == "annual_opex_per_kwp":
        return "Yearly upkeep per unit of capacity"
    for case in ("low", "base", "high"):
        prefix = f"{case}."
        if name.startswith(prefix):
            field = name[len(prefix):]
            case_word = f"{case} case"
            labels = {
                "capex_per_kwp": f"Installed cost per unit of capacity ({case_word})",
                "generation_kwh_per_kwp": f"Yearly generation per unit of capacity ({case_word})",
                "self_consumption_share": f"Share of solar power used on site ({case_word})",
                "export_credit_per_kwh": f"Credit for exported power per unit ({case_word})",
            }
            if field in labels:
                return labels[field]
    return name.replace("_", " ").capitalize()


def verdict_headline(verdict: str) -> str:
    verdict = str(verdict or "").strip().lower()
    if verdict == "recommended":
        return "We recommend going ahead with the solar project."
    if verdict == "not recommended now":
        return "We do not recommend going ahead with the solar project right now."
    return "We cannot recommend anything yet because we need more information."


def verdict_note(verdict: str) -> str:
    verdict = str(verdict or "").strip().lower()
    if verdict == "recommended":
        return (
            "The estimated savings passed our checks. This is about the solar project, "
            "not a loan approval: a lender still decides on any loan."
        )
    if verdict == "not recommended now":
        return (
            "The estimated savings did not pass all our checks yet. This is not a final no. "
            "It is about the solar project, not a loan approval."
        )
    return "Send the missing details and we can check again. This is not a loan approval."


def pass_text(passed) -> str:
    if passed is True:
        return "passes"
    if passed is False:
        return "does not pass"
    return "not checked in this step"


def financing_verdict_text(verdict: str) -> str:
    verdict = str(verdict or "").strip().lower()
    if verdict == "likely":
        return "Looks possible, subject to lender checks"
    if verdict == "uncertain":
        return "Unclear until the lender confirms"
    if verdict == "not eligible":
        return "Does not meet the lender's rules"
    return verdict.capitalize() if verdict else "Not available"


def proxy_rate_note(rate_basis) -> str | None:
    if str(rate_basis or "").strip().lower() == "proxy":
        return "The interest rate is a placeholder, not a bank quote."
    return None
