"""Each agent writes a trace to the run log."""

from __future__ import annotations

from pathlib import Path

import pytest

from agents import base, financing, intake, qa_redteam, reporter, savings


def make_ctx(tmp_path):
    case_dir = tmp_path / "case"
    (case_dir / "bills").mkdir(parents=True)
    (case_dir / "owner_info.yaml").write_text("synthetic: true\n", encoding="utf-8")
    return base.RunContext(
        case_dir=case_dir,
        market="singapore",
        mock_llm=True,
        run_dir=tmp_path / "run",
        gates={},
    )


def make_log():
    return base.RunLog(
        run_id="20261213_case_run1",
        case="case",
        market="singapore",
        created_at=base.now(),
        mock_llm=True,
        status="running",
    )


AGENT_CASES = [
    (intake.IntakeAgent(), intake.IntakeInput(case_dir="", market="singapore")),
    (qa_redteam.QARedteamAgent(), qa_redteam.QARedteamInput(mode="qa")),
    (savings.SavingsAgent(), savings.SavingsInput()),
    (financing.FinancingAgent(), financing.FinancingInput()),
]


@pytest.mark.parametrize("agent,inputs", AGENT_CASES, ids=[a.name for a, _ in AGENT_CASES])
def test_agent_writes_trace(tmp_path, agent, inputs):
    ctx = make_ctx(tmp_path)
    log = make_log()
    if isinstance(inputs, intake.IntakeInput):
        inputs.case_dir = str(ctx.case_dir)

    agent.run(inputs, log, ctx)

    trace = log.traces[-1]
    assert trace.agent == agent.name
    assert isinstance(trace.inputs, dict)
    assert isinstance(trace.tool_calls, list)
    assert isinstance(trace.output, dict)
    assert trace.prompt_file == f"prompts/{agent.name}.md"
    assert trace.started_at <= trace.finished_at


def test_savings_calls_real_deterministic_tools(tmp_path):
    ctx = make_ctx(tmp_path)
    log = make_log()
    savings.SavingsAgent().run(savings.SavingsInput(), log, ctx)

    trace = log.traces[-1]
    tools = [call["tool"] for call in trace.tool_calls]
    assert tools[:2] == ["sizing", "pv_model"]
    assert all(call["status"] == "ok" for call in trace.tool_calls[:2])


def test_disallowed_tool_is_rejected(tmp_path):
    entry = base.call_tool("pv_model", allowed=(), unused=True)
    assert entry["status"] == "disallowed"


def test_lessons_are_loaded_into_prompt(tmp_path, monkeypatch):
    lessons_dir = tmp_path / "lessons"
    lessons_dir.mkdir()
    (lessons_dir / "savings.md").write_text(
        "<!-- lesson:id=lesson_1; status=approved; agent=savings; corrections=corr_0001 -->\n"
        "LESSON-XYZ payback caution\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(base, "LESSONS_DIR", lessons_dir)

    prompt, loaded, lesson_ids = base.load_prompt("savings")
    assert loaded is True
    assert "LESSON-XYZ" in prompt
    assert lesson_ids == ["lesson_1"]

    log = make_log()
    ctx = make_ctx(tmp_path)
    savings.SavingsAgent().run(savings.SavingsInput(), log, ctx)
    assert log.traces[-1].lessons_loaded is True


def test_run_log_serializes_tagged_figure():
    fig = base.TaggedFigure(
        value=1.0, unit="kWh", tag=base.Tag.MEASURED, source_file="bill.pdf", source_page=1
    )
    serialized = base._jsonable(fig)
    assert serialized["tag"] == "measured"
    assert serialized["source_page"] == 1
