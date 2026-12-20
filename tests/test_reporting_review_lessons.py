import csv
import json
from pathlib import Path

import pytest

from bill_pdf_support import write_clean_bills
from agents import base, orchestrator
from agents.savings import SavingsAgent, SavingsOutput
from lessons_store import append_correction, draft_lessons_from_corrections, load_approved_lessons, review_lessons, write_lessons
from reporting import ReportBuildError, build_report, find_untraceable_numbers, render_template, validate_forbidden_words


def make_case(tmp_path):
    case_dir = tmp_path / "case"
    (case_dir / "bills").mkdir(parents=True)
    (case_dir / "owner_info.yaml").write_text("synthetic: true\ncompany_name: Demo\n", encoding="utf-8")
    return case_dir


def base_run_log(verdict="recommended"):
    return {
        "run_id": "20260101_case_run1",
        "case": "case",
        "market": "singapore",
        "gates": {"min_options_shown": 2},
        "traces": [
            {
                "agent": "intake",
                "status": "ok",
                "inputs": {},
                "tool_calls": [],
                "output": {
                    "monthly_summary": {"totals": {"kwh": {"value": 1200.0}, "cost": {"value": 600.0}}},
                    "completeness": {"months_present": 12, "months_expected": 12, "completeness": {"value": 1.0}},
                    "bill_records": [],
                },
            },
            {
                "agent": "savings",
                "status": "ok",
                "inputs": {},
                "tool_calls": [],
                "output": {
                    "verdict": verdict,
                    "ranges": {
                        "low": {"annual_savings": 1000.0, "payback_years": 8.0, "capex": 9000.0, "dscr": 1.2},
                        "base": {"annual_savings": 1500.0, "payback_years": 6.0, "capex": 9000.0, "dscr": 1.5},
                        "high": {"annual_savings": 2000.0, "payback_years": 4.5, "capex": 9000.0, "dscr": 1.8},
                    },
                    "assumptions": [{"name": "roof", "value": "ok", "note": "assumed"}],
                    "gate_results": {
                        "worth_it": {"actual": 6.0, "limit": 5, "pass": False, "evaluated_in": "savings"},
                        "max_savings_range_width": {"actual": 0.4, "limit": 0.5, "pass": True, "evaluated_in": "savings"},
                    },
                    "notes": "mock",
                },
            },
            {
                "agent": "financing",
                "status": "ok" if verdict == "recommended" else "skipped",
                "inputs": {},
                "tool_calls": [{"tool":"compare_loans","args":{},"status":"ok","result":{"rate_basis":"proxy"}}],
                "output": ({
                    "options": [
                        {
                            "option_name": "green",
                            "provider": "Green Bank",
                            "verdict": "likely",
                            "rank_group": "passes_gates",
                            "gates_passed": True,
                            "ranking_metric_base_total_cost_to_sme": 500.0,
                            "referral_fee_to_us_share": 0.01,
                            "eligibility": {"met": [{"criterion": "sme_size"}], "unmet": [], "unknown": [{"criterion": "other_criteria", "expected": "Subject to bank credit approval"}]},
                            "scenarios": {
                                "low": {"total_cost_to_sme": 700.0, "annual_debt_service": 1200.0, "dscr": 1.2},
                                "base": {"total_cost_to_sme": 500.0, "annual_debt_service": 1200.0, "dscr": 1.5},
                                "high": {"total_cost_to_sme": 400.0, "annual_debt_service": 1200.0, "dscr": 1.8},
                            },
                            "affordability": {"value": 0.8},
                        }
                    ],
                    "notes": "ok",
                } if verdict == "recommended" else {
                    "skipped": True,
                    "reason": "Financing runs only when savings verdict is recommended.",
                    "savings_verdict": verdict,
                }),
            },
            {"agent": "qa_redteam", "status": "ok", "inputs": {"mode": "qa"}, "tool_calls": [], "output": {"flags": [{"type": "missing_data", "message": "Roof photo missing", "resolved": False}], "owner_questions": []}},
            {"agent": "qa_redteam", "status": "ok", "inputs": {"mode": "challenge"}, "tool_calls": [], "output": {"flags": [{"type": "challenge", "message": "Check inverter assumption", "severity": "warn"}], "challenges": [{"type": "challenge", "message": "Check inverter assumption"}]}},
        ],
    }


def test_placeholder_filling_from_logged_figures():
    report = build_report(base_run_log("recommended"), synthetic=True)
    assert "600" in report["owner_summary"]
    assert "1,000" in report["owner_summary"] or "1000" in report["owner_summary"]
    assert "2,000" in report["owner_summary"] or "2000" in report["owner_summary"]
    assert "{{fig:" not in report["owner_summary"]
    assert "{{fig:" not in report["application_pack"]


def test_build_fails_on_missing_placeholder():
    with pytest.raises(ReportBuildError) as exc:
        render_template("Payback {{fig:missing_value}}", {"payback_base": 5})
    assert "no matching logged figure" in str(exc.value).lower()


def test_build_fails_on_number_reporter_typed_itself():
    bad = "The annual bill is 12345 SGD. {{fig:annual_bill}}"
    rendered = "The annual bill is 12345 SGD. 600"
    offenders = find_untraceable_numbers(rendered)
    assert "12345" in offenders or any("12345" in o for o in offenders)


def test_build_fails_on_typed_number_via_build_report(monkeypatch):
    import reporting

    real = reporting._owner_summary_template
    def bad_template(**kwargs):
        return real(**kwargs) + "\nExtra typed number 99999.\n"
    monkeypatch.setattr(reporting, "_owner_summary_template", bad_template)
    with pytest.raises(ReportBuildError) as exc:
        build_report(base_run_log("recommended"), synthetic=True)
    assert "numbers not produced by placeholders" in str(exc.value).lower()


def test_lender_criteria_notes_do_not_leak_numbers_from_config_text():
    log = base_run_log("recommended")
    option = log["traces"][2]["output"]["options"][0]
    option["eligibility"]["unknown"][0]["expected"] = (
        "Loan cap conflicts across sources (S$30m page vs 2026 factsheet)"
    )
    report = build_report(log, synthetic=True)
    for text in (report["owner_summary"], report["application_pack"]):
        assert "30" not in text
        assert "to confirm with the lender" in text.lower()


def test_mandatory_disclosures_present_and_synthetic_label():
    report = build_report(base_run_log("recommended"), synthetic=True)
    for text in (report["owner_summary"], report["application_pack"]):
        assert "Estimates only, not financial advice; no lender approval is implied" in text
        assert "SYNTHETIC" in text
        assert "placeholder rate" in text.lower()
        assert "referral fee" in text.lower()
        assert "to confirm with the lender" in text.lower()


def test_forbidden_words_absent_except_quoted_product_name():
    ok = 'Option "Guaranteed Green Saver" is likely. Estimates only.'
    assert validate_forbidden_words(ok, allowed_quoted_names=["Guaranteed Green Saver"]) == []
    bad = "This loan is guaranteed and approved."
    errors = validate_forbidden_words(bad)
    assert any("guaranteed" in e for e in errors) or any("approved" in e for e in errors)


def test_not_recommended_case_has_explanation_and_no_financing_section():
    report = build_report(base_run_log("not recommended now"), synthetic=True)
    text = report["owner_summary"].lower()
    assert "not recommended" in text
    assert "what data or change would help" in text
    assert "no financing section" in text or "financing section: not included" in text
    # should not list financing route as selected
    assert "best financing route:" not in text


def test_pack_withheld_until_approval(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    case_dir = make_case(tmp_path)
    write_clean_bills(case_dir)
    monkeypatch.setattr(SavingsAgent, "run", lambda self, inputs, run_log, ctx: _savings_not_recommended(self, inputs, run_log, ctx))

    run_path = Path(orchestrator.run_case(case_dir, "singapore", mock_llm=True))
    log = json.loads((run_path / "run_log.json").read_text())
    assert log["status"] == "pending_review"
    assert (run_path / "draft" / "owner_summary.md").is_file()
    assert (run_path / "draft" / "application_pack.md").is_file()
    assert not (run_path / "owner_summary.md").exists()
    assert not (run_path / "application_pack.md").exists()

    from review import approve_run
    approve_run(run_path)
    assert (run_path / "owner_summary.md").is_file()
    assert (run_path / "application_pack.md").is_file()
    final_log = json.loads((run_path / "run_log.json").read_text())
    assert final_log["status"] == "approved"


def _savings_not_recommended(self, inputs, run_log, ctx):
    out = SavingsOutput(verdict="not recommended now", notes="mock")
    run_log.traces.append(base.AgentTrace(
        agent="savings", status="ok", started_at=base.now(), finished_at=base.now(),
        inputs={}, tool_calls=[], output=out.__dict__, prompt_file="prompts/savings.md", lessons_loaded=False,
    ))
    return out


def test_corrections_csv_append_and_fields(tmp_path, monkeypatch):
    import review as review_mod

    corrections = tmp_path / "corrections.csv"
    monkeypatch.setattr(review_mod, "CORRECTIONS_CSV", corrections)
    monkeypatch.setattr("lessons_store.CORRECTIONS_CSV", corrections)

    row = append_correction({
        "run": "run1",
        "agent": "reporter",
        "field": "owner_summary",
        "before": "old",
        "after": "new",
        "reason": "typo",
        "date": "2026-01-01",
    }, corrections)
    assert row["id"] == "corr_0001"
    with open(corrections, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["run"] == "run1"
    assert rows[0]["agent"] == "reporter"
    assert rows[0]["field"] == "owner_summary"
    assert rows[0]["before"] == "old"
    assert rows[0]["after"] == "new"
    assert rows[0]["reason"] == "typo"
    assert rows[0]["date"] == "2026-01-01"


def test_rejected_run_stays_blocked(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    case_dir = make_case(tmp_path)
    write_clean_bills(case_dir)
    monkeypatch.setattr(SavingsAgent, "run", lambda self, inputs, run_log, ctx: _savings_not_recommended(self, inputs, run_log, ctx))

    run_path = Path(orchestrator.run_case(case_dir, "singapore", mock_llm=True))
    from review import reject_run
    result = reject_run(run_path, reason="Needs founder check")
    assert result["decision"] == "rejected"

    log = json.loads((run_path / "run_log.json").read_text())
    assert log["status"] == "rejected"
    assert log["review"]["reason"] == "Needs founder check"
    assert not (run_path / "owner_summary.md").exists()
    assert not (run_path / "application_pack.md").exists()


def test_draft_lessons_do_not_load_but_approved_do(tmp_path, monkeypatch):
    import lessons_store

    lessons_dir = tmp_path / "lessons"
    corrections = tmp_path / "corrections.csv"
    monkeypatch.setattr(lessons_store, "LESSONS_DIR", lessons_dir)
    monkeypatch.setattr(lessons_store, "CORRECTIONS_CSV", corrections)
    monkeypatch.setattr(base, "LESSONS_DIR", lessons_dir)

    append_correction({"id": "corr_0001", "run": "r1", "agent": "reporter", "field": "owner_summary", "before": "a", "after": "b", "reason": "too vague", "date": "2026-01-01"}, corrections)
    draft_lessons_from_corrections(run_id="r1", corrections_path=corrections, lessons_dir=lessons_dir)

    prompt, loaded, ids = base.load_prompt("reporter")
    assert loaded is False
    assert ids == []
    assert "too vague" not in prompt

    # approve the drafted lesson
    lessons = lessons_store.read_lessons("reporter", lessons_dir)
    assert lessons and lessons[0]["status"] == "draft"
    review_lessons("reporter", approve_ids=[lessons[0]["id"]], lessons_dir=lessons_dir)

    prompt2, loaded2, ids2 = base.load_prompt("reporter")
    assert loaded2 is True
    assert lessons[0]["id"] in ids2
    assert "too vague" in prompt2


@pytest.mark.parametrize(
    "verdict,expected",
    [
        ("recommended", "We recommend going ahead with the solar project."),
        ("not recommended now", "We do not recommend going ahead with the solar project right now."),
        ("needs more data", "We cannot recommend anything yet because we need more information."),
    ],
)
def test_owner_summary_states_plain_recommendation(verdict, expected):
    report = build_report(base_run_log(verdict), synthetic=True)
    text = report["owner_summary"]
    assert expected in text
    assert "not a loan approval" in text.lower()


def test_owner_facing_text_uses_plain_gate_names():
    report = build_report(base_run_log("not recommended now"), synthetic=True)
    assert "Time to pay back the cost" in report["application_pack"]
    for text in (report["owner_summary"], report["application_pack"]):
        assert "worth_it" not in text
        assert "max_savings_range_width" not in text


def test_repeated_lender_criteria_are_not_repeated_in_pack():
    log = base_run_log("recommended")
    option = log["traces"][2]["output"]["options"][0]
    option["eligibility"]["unknown"] = [
        {"criterion": "other_criteria", "expected": "criterion one"},
        {"criterion": "other_criteria", "expected": "criterion two"},
        {"criterion": "other_criteria", "expected": "criterion three"},
        {"criterion": "other_criteria", "expected": "criterion four"},
    ]

    pack = build_report(log, synthetic=True)["application_pack"]

    assert pack.count("Lender-specific criteria are still to confirm with the lender.") == 1
    assert pack.count("- green: lender-specific criteria still to confirm with the lender.") == 1
