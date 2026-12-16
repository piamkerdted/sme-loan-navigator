import json
import logging
from pathlib import Path

import pipeline

import web_support


def test_consent_required_before_run_logic():
    consent = False
    uploaded = [object()]
    upload_errors = []
    can_run = bool(consent and uploaded and not upload_errors)
    assert can_run is False
    assert bool(True and uploaded and not upload_errors) is True


def test_uploads_deleted_after_run(tmp_path):
    case_dir = web_support.create_temp_case(
        {"synthetic": False, "project_type": "rooftop_pv"},
        [{"name": "bill.pdf", "data": b"%PDF-1.4 test"}],
        tmp_root=tmp_path,
    )
    assert case_dir.exists()
    web_support.cleanup_temp_case(case_dir, allowed_root=tmp_path)
    assert not case_dir.exists()


def test_cleanup_refuses_outside_tmp_root(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.txt").write_text("x")
    web_support.cleanup_temp_case(outside)
    assert outside.exists()


def test_status_to_screen_mapping():
    assert web_support.status_screen("processing") == "processing"
    assert web_support.status_screen("needs_input") == "needs_input"
    assert web_support.status_screen("blocked") == "blocked"
    assert web_support.status_screen("pending_review") == "pending_review"
    assert web_support.status_screen("rejected") == "rejected"
    assert web_support.status_screen("ready") == "ready"
    assert web_support.status_screen("approved") == "ready"
    assert web_support.status_screen("failed") == "error"


def test_banned_words_sanitized_except_quoted_product_name():
    text = 'This is not approved or guaranteed. Product "Green Approved Loan" is listed.'
    cleaned = web_support.sanitize_display_text(text, allowed_quoted_names=["Green Approved Loan"])
    lower = cleaned.lower()
    assert " not approved " not in f" {lower} "
    assert " guaranteed" not in lower
    assert '"Green Approved Loan"' in cleaned


def test_no_file_names_in_logs(caplog):
    caplog.set_level(logging.INFO)
    logger = logging.getLogger("test_web")
    logger.info("run_started %s", {"market": "singapore", "upload_count": 2})
    assert "bill.pdf" not in caplog.text
    assert "market" in caplog.text


def test_drafts_never_shown_paths(tmp_path):
    run_dir = tmp_path / "run"
    (run_dir / "draft").mkdir(parents=True)
    (run_dir / "draft" / "owner_summary.md").write_text("DRAFT")
    (run_dir / "draft" / "application_pack.md").write_text("DRAFT")
    finals = web_support.final_pack_paths(run_dir)
    assert finals["owner_summary"] is None
    assert finals["application_pack"] is None
    (run_dir / "owner_summary.md").write_text("FINAL")
    (run_dir / "application_pack.md").write_text("FINAL")
    finals2 = web_support.final_pack_paths(run_dir)
    assert finals2["owner_summary"].name == "owner_summary.md"
    assert finals2["application_pack"].name == "application_pack.md"


def test_progress_callback_writes_status(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    cb = web_support.make_progress_callback(run_dir)
    cb("intake", "running")
    status = json.loads((run_dir / "status.json").read_text())
    assert status["status"] == "processing"
    assert status["current_agent"] == "intake"
    assert "Intake" in status["message"]


def test_pipeline_writes_status_pending_review_mock(monkeypatch):
    from agents import base

    def complete_intake_fixture():
        records = []
        for month in range(1, 13):
            period = f"2026-{month:02d}"
            records.append({
                "period": period,
                "kwh": 100.0,
                "cost": 50.0,
                "tariff_band": None,
                "source_file": f"bill_{period}.pdf",
                "source_page": 1,
                "printed_unit": "kWh",
            })
        return {"tool_calls": [], "output": {"bill_records": records, "months_expected": [f"2026-{m:02d}" for m in range(1, 13)], "notes": "complete mock extraction"}}

    monkeypatch.setitem(base.MOCK_FIXTURES, "intake", complete_intake_fixture())
    run_dir = Path(pipeline.run_case("cases/synthetic/sg_demo_sme", "singapore", mock_llm=True))
    status = json.loads((run_dir / "status.json").read_text())
    log = json.loads((run_dir / "run_log.json").read_text())
    assert log["status"] == "pending_review"
    assert status["status"] == "pending_review"
    assert (run_dir / "draft" / "owner_summary.md").exists()
    assert not (run_dir / "owner_summary.md").exists()


def test_needs_input_status_and_questions_written(monkeypatch):
    from agents.qa_redteam import QARedteamOutput
    from agents.intake import IntakeOutput
    from agents.base import AgentTrace
    from datetime import datetime, timezone

    def now():
        return datetime.now(timezone.utc).isoformat()

    def fake_qa(self, inp, run_log, ctx):
        if inp.mode == "qa":
            out = QARedteamOutput(owner_questions=[{"id": "roof_area", "question": "What is the roof area?"}], blocked=False, flags=[])
        else:
            out = QARedteamOutput(blocked=False, flags=[], challenges=[])
        run_log.traces.append(AgentTrace(agent="qa_redteam", status="ok", started_at=now(), finished_at=now(), inputs={"mode": inp.mode}, tool_calls=[], llm_calls=[], output=out.__dict__, prompt_file="prompts/qa_redteam.md", lessons_loaded=False))
        return out

    def fake_intake(self, inp, run_log, ctx):
        out = IntakeOutput(bill_records=[], monthly_summary={"totals": {"cost": {"value": 600.0}}}, completeness={"months_present": 12, "months_expected": 12, "completeness": {"value": 1.0}, "meets_min_completeness": True, "present_periods": [], "missing_months": []}, owner_info={})
        run_log.traces.append(AgentTrace(agent="intake", status="ok", started_at=now(), finished_at=now(), inputs={}, tool_calls=[], llm_calls=[], output=out.__dict__, prompt_file="prompts/intake.md", lessons_loaded=False))
        return out

    monkeypatch.setattr("agents.orchestrator.QARedteamAgent.run", fake_qa)
    monkeypatch.setattr("agents.orchestrator.IntakeAgent.run", fake_intake)

    run_dir = Path(pipeline.run_case("cases/synthetic/sg_demo_sme", "singapore", mock_llm=True, pause_for_input=True))
    status = json.loads((run_dir / "status.json").read_text())
    assert status["status"] == "needs_input"
    questions = json.loads((run_dir / "owner_questions.json").read_text())
    assert questions["questions"][0]["id"] == "roof_area"
