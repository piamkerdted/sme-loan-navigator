import json

import pytest

from agents.base import RunContext, RunLog, now, validate_output_numbers


def test_validate_output_numbers_passes_with_tool_result():
    tool_calls = [{"result": {"kg_co2e": {"value": 10.5}}}]
    assert validate_output_numbers({"x": 10.5}, tool_calls=tool_calls) == []


def test_validate_output_numbers_fails_on_untraceable_number():
    tool_calls = [{"result": {"value": 10.5}}]
    offenders = validate_output_numbers({"x": 10.5, "bad": {"n": 999}}, tool_calls=tool_calls)
    assert offenders == ["$.bad.n=999.0"]


def test_agent_fails_run_on_untraceable_number(tmp_path, monkeypatch):
    from agents import base, orchestrator
    from agents.qa_redteam import QARedteamAgent, QARedteamOutput

    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(orchestrator, "load_gates", lambda: {k: v for k, v in {
        "worth_it": 5, "affordability": 0.8, "min_dscr_low_case": 1.1,
        "min_completeness": 0.9, "max_estimated_share": 0.1,
        "max_owner_question_rounds": 2, "max_savings_range_width": 0.5,
        "min_eligibility_evidence": 1.0, "min_options_shown": 2,
    }.items()})
    case_dir = tmp_path / "case"
    (case_dir / "bills").mkdir(parents=True)
    (case_dir / "owner_info.yaml").write_text("synthetic: true\n", encoding="utf-8")

    def bad_run(self, inputs, run_log, ctx):
        started, fixture, calls, lessons, lesson_ids, llm_call = self._invoke(inputs, run_log, ctx)
        out = QARedteamOutput(flags=[], notes="bad", owner_questions=[])
        offenders = self.validate_output(
            {"bad_number": 999, "flags": [], "notes": "bad", "owner_questions": []},
            tool_calls=calls,
        )
        if offenders:
            trace = self._log(
                run_log, started, inputs, calls, {"bad_number": 999, "flags": [], "notes": "bad", "owner_questions": []},
                lessons, status="failed", llm_call=llm_call, lesson_ids=lesson_ids,
            )
            trace.output["figure_trace_errors"] = offenders
            raise base.FigureTraceError(f"Figure-trace check failed for agent '{self.name}': untraceable numbers in output: {offenders}")
        return out

    monkeypatch.setattr(QARedteamAgent, "run", bad_run)
    with pytest.raises(base.FigureTraceError):
        orchestrator.run_case(case_dir, "singapore", mock_llm=True)
    log_files = list((tmp_path / "runs").glob("*/run_log.json"))
    assert log_files
    log = json.loads(log_files[0].read_text(encoding="utf-8"))
    assert log["status"] == "failed"
    assert any(t["status"] == "failed" for t in log["traces"])
    assert any("figure-trace" in t["output"].get("error", "").lower() for t in log["traces"] if t["agent"] == "orchestrator")
