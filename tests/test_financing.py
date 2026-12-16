import json

import pytest

from agents import base, orchestrator
from agents.financing import FinancingAgent, FinancingInput, FinancingOutput
from agents.savings import SavingsAgent, SavingsOutput
from tools import compare_loans
from config_validator import validate_data


GATES = {
    "worth_it": 5,
    "affordability": 0.80,
    "min_dscr_low_case": 1.10,
    "min_completeness": 0.9,
    "max_estimated_share": 0.10,
    "max_owner_question_rounds": 2,
    "max_savings_range_width": 0.50,
    "min_eligibility_evidence": 1.0,
    "min_options_shown": 2,
    "review_days": 180,
}


def make_case(tmp_path):
    case_dir = tmp_path / "case"
    (case_dir / "bills").mkdir(parents=True)
    (case_dir / "owner_info.yaml").write_text(
        "synthetic: true\ncompany_name: Demo\nannual_revenue_sgd: 1000000\nemployees: 10\nlocal_shareholding_pct: 0.6\n",
        encoding="utf-8",
    )
    return case_dir


def complete_intake_fixture():
    records = []
    for month in range(1, 13):
        period = f"2026-{month:02d}"
        records.append({
            "period": period,
            "kwh": 1,
            "cost": 1,
            "tariff_band": None,
            "source_file": f"bill_{period}.pdf",
            "source_page": 1,
            "printed_unit": "kWh",
        })
    return {
        "tool_calls": [],
        "output": {
            "bill_records": records,
            "months_expected": [f"2026-{m:02d}" for m in range(1, 13)],
            "notes": "complete mock extraction",
        },
    }


def base_scenarios():
    return {
        "low": {"capex": 120000, "annual_savings": 20000},
        "base": {"capex": 100000, "annual_savings": 30000},
        "high": {"capex": 90000, "annual_savings": 35000},
    }


def catalogue():
    return {
        "green": {
            "value": {
                "provider": "Green Bank",
                "type": "green_labelled",
                "currency": "SGD",
                "max_amount": 500000,
                "max_financing_share": 0.8,
                "max_tenor_years": 5,
                "interest_rate": 0.06,
                "rate_basis": "proxy",
                "promo_rate": 0.02,
                "promo_months": 12,
                "upfront_fee_share": 0.01,
                "annual_fee_share": 0.0,
                "referral_fee_to_us_share": 0.0,
                "eligibility": {
                    "max_sme_revenue": 100000000,
                    "max_sme_employees": 200,
                    "sme_size_test": "either",
                    "local_shareholding_min": 0.30,
                    "allowed_project_types": ["rooftop_pv"],
                    "requires_guaranteed_savings": False,
                    "other_criteria": ["Subject to bank credit approval"],
                },
            },
            "source": "synthetic-test",
            "effective_date": "2026-05-01",
        },
        "ordinary": {
            "value": {
                "provider": "Ordinary Bank",
                "type": "government_backed_ordinary",
                "currency": "SGD",
                "max_amount": 500000,
                "max_financing_share": 0.8,
                "max_tenor_years": 5,
                "interest_rate": 0.08,
                "rate_basis": "proxy",
                "promo_rate": 0.08,
                "promo_months": 0,
                "upfront_fee_share": 0.0,
                "annual_fee_share": 0.0,
                "referral_fee_to_us_share": 0.02,
                "eligibility": {
                    "max_sme_revenue": 100000000,
                    "max_sme_employees": 200,
                    "sme_size_test": "either",
                    "local_shareholding_min": 0.30,
                    "allowed_project_types": ["rooftop_pv"],
                    "requires_guaranteed_savings": False,
                    "other_criteria": ["Subject to bank credit approval"],
                },
            },
            "source": "synthetic-test",
            "effective_date": "2026-05-01",
        },
    }


def owner_facts():
    return {
        "annual_revenue": 1000000,
        "employees": 10,
        "local_shareholding_pct": 0.6,
        "project_type": "rooftop_pv",
        "has_guaranteed_savings": False,
    }


def test_eligibility_met_unmet_unknown():
    cat = catalogue()
    facts = owner_facts()
    # make one option unmet, one has unknown because missing fact and has other_criteria
    cat["green"]["value"]["eligibility"]["max_sme_revenue"] = 500000
    cat["green"]["value"]["eligibility"]["max_sme_employees"] = 0
    facts_missing = dict(facts)
    facts_missing["local_shareholding_pct"] = None

    result = compare_loans("singapore", base_scenarios(), 10000, facts_missing, catalogue=cat, today=__import__("datetime").date(2026, 6, 1))
    by_name = {o["option_name"]: o for o in result["options"]}
    assert any(c["criterion"] == "sme_size" for c in by_name["green"]["eligibility"]["unmet"])
    assert by_name["green"]["verdict"] == "not eligible"
    # other_criteria always unknown
    assert all(c["note"] == "Must be confirmed manually; never assumed met." for c in [x for x in by_name["ordinary"]["eligibility"]["unknown"] if x["criterion"] == "other_criteria"])
    assert any(c["criterion"] == "local_shareholding_min" for c in by_name["ordinary"]["eligibility"]["unknown"])
    assert by_name["ordinary"]["verdict"] == "uncertain"


def test_promo_then_standard_rate_changes_payment():
    cat = catalogue()
    result = compare_loans("singapore", base_scenarios(), 10000, owner_facts(), catalogue={"green": cat["green"]}, today=__import__("datetime").date(2026, 6, 1))
    opt = result["options"][0]["scenarios"]["base"]
    assert opt["promo_months"] == 12
    assert opt["monthly_payment_promo"] != opt["monthly_payment_post_promo"]
    assert opt["annual_debt_service_post_promo"] > opt["annual_debt_service_promo"]
    assert opt["total_interest"] > 0


def test_ranking_unchanged_when_referral_fee_changes():
    cat1 = catalogue()
    cat2 = json.loads(json.dumps(cat1))
    cat2["green"]["value"]["referral_fee_to_us_share"] = 0.5
    cat2["ordinary"]["value"]["referral_fee_to_us_share"] = 0.0

    r1 = compare_loans("singapore", base_scenarios(), 10000, owner_facts(), catalogue=cat1, today=__import__("datetime").date(2026, 6, 1))
    r2 = compare_loans("singapore", base_scenarios(), 10000, owner_facts(), catalogue=cat2, today=__import__("datetime").date(2026, 6, 1))
    assert [o["option_name"] for o in r1["options"]] == [o["option_name"] for o in r2["options"]]
    assert r1["ranking_rule"].lower().find("referral") != -1


def test_compare_loans_stops_on_invalid_catalogue_entry():
    cat = catalogue()
    cat["green"]["value"]["max_tenor_years"] = None  # blank
    cat["green"]["source"] = ""  # missing source
    with pytest.raises(ValueError) as exc:
        compare_loans("singapore", base_scenarios(), 10000, owner_facts(), catalogue=cat, today=__import__("datetime").date(2026, 6, 1))
    assert "validation" in str(exc.value).lower()


def test_financing_agent_never_says_approved_or_guaranteed(tmp_path):
    ctx = base.RunContext(case_dir=tmp_path, market="singapore", mock_llm=True, run_dir=tmp_path, gates=GATES)
    log = base.RunLog(run_id="t", case="c", market="singapore", created_at=base.now(), mock_llm=True, status="running")
    agent = FinancingAgent()
    out = agent.run(FinancingInput(savings={"scenarios": base_scenarios()}, annual_bill=10000, owner_info={"annual_revenue_sgd": 1000000, "employees": 10, "local_shareholding_pct": 0.6}), log, ctx)
    # check user-facing verdict/notes text (not structural keys from config)
    notes = (out.notes or "").lower()
    verdicts_text = json.dumps(out.verdicts).lower()
    assert "approved" not in notes
    assert "guaranteed" not in notes
    assert "approved" not in verdicts_text
    assert "guaranteed" not in verdicts_text
    assert set(out.verdicts.values()) <= {"likely", "uncertain", "not eligible"}


def test_orchestrator_skips_financing_when_not_recommended(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(orchestrator, "load_gates", lambda: dict(GATES))
    case_dir = make_case(tmp_path)

    monkeypatch.setitem(base.MOCK_FIXTURES, "intake", complete_intake_fixture())

    def fake_savings(self, inputs, run_log, ctx):
        out = SavingsOutput(verdict="not recommended now", notes="mock")
        run_log.traces.append(base.AgentTrace(
            agent="savings", status="ok", started_at=base.now(), finished_at=base.now(),
            inputs={}, tool_calls=[], output=out.__dict__, prompt_file="prompts/savings.md", lessons_loaded=False,
        ))
        return out

    monkeypatch.setattr(SavingsAgent, "run", fake_savings)
    monkeypatch.setattr(FinancingAgent, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("financing should be skipped")))

    run_path = orchestrator.run_case(case_dir, "singapore", mock_llm=True)
    log = json.loads((orchestrator.Path(run_path) / "run_log.json").read_text())
    financing = next(t for t in log["traces"] if t["agent"] == "financing")
    assert financing["status"] == "skipped"
    assert financing["output"]["reason"] == "Financing runs only when savings verdict is recommended."
    assert financing["output"]["savings_verdict"] == "not recommended now" 


def test_orchestrator_runs_financing_when_recommended(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(orchestrator, "load_gates", lambda: dict(GATES))
    case_dir = make_case(tmp_path)

    monkeypatch.setitem(base.MOCK_FIXTURES, "intake", complete_intake_fixture())

    def fake_savings(self, inputs, run_log, ctx):
        out = SavingsOutput(verdict="recommended", ranges=base_scenarios(), notes="mock")
        run_log.traces.append(base.AgentTrace(
            agent="savings", status="ok", started_at=base.now(), finished_at=base.now(),
            inputs={}, tool_calls=[], output=out.__dict__, prompt_file="prompts/savings.md", lessons_loaded=False,
        ))
        return out

    def fake_financing(self, inputs, run_log, ctx):
        out = FinancingOutput(options=[{"option_name": "x", "verdict": "likely"}], verdicts={"x": "likely"}, notes="ok", status="ok")
        run_log.traces.append(base.AgentTrace(
            agent="financing", status="ok", started_at=base.now(), finished_at=base.now(),
            inputs={}, tool_calls=[], output=out.__dict__, prompt_file="prompts/financing.md", lessons_loaded=False,
        ))
        return out

    monkeypatch.setattr(SavingsAgent, "run", fake_savings)
    monkeypatch.setattr(FinancingAgent, "run", fake_financing)

    run_path = orchestrator.run_case(case_dir, "singapore", mock_llm=True)
    log = json.loads((orchestrator.Path(run_path) / "run_log.json").read_text())
    financing = next(t for t in log["traces"] if t["agent"] == "financing")
    assert financing["status"] == "ok"
    assert "financing" in log["traces"][-1]["output"]["flow"]


def test_min_options_shown_warning_when_fewer_pass():
    cat = catalogue()
    # make both fail DSCR gate by tiny savings
    scenarios = {
        "low": {"capex": 120000, "annual_savings": 1000},
        "base": {"capex": 100000, "annual_savings": 1000},
        "high": {"capex": 90000, "annual_savings": 1000},
    }
    result = compare_loans("singapore", scenarios, 10000, owner_facts(), catalogue=cat, today=__import__("datetime").date(2026, 6, 1))
    assert result["min_options_shown"] == 2
    assert result["passes_gate_count"] == 0
    assert "Only 0 option(s) pass" in result["min_options_warning"]
    assert len(result["options"]) >= 2
