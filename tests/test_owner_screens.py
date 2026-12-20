"""Owner-facing status screens and the artifacts behind them."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import app
import pipeline
import web_support
from bill_pdf_support import write_clean_bills


class FakeState(dict):
    """Minimal stand-in for Streamlit's session state."""

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc

    def __setattr__(self, key, value):
        self[key] = value


class FakeForm:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeSt:
    def __init__(self, submitted=False):
        self.session_state = FakeState()
        self.submitted = submitted
        self.written = []
        self.inputs = []
        self.buttons = []

    def warning(self, text, *args, **kwargs):
        self.written.append(str(text))

    def error(self, text, *args, **kwargs):
        self.written.append(str(text))

    def info(self, text, *args, **kwargs):
        self.written.append(str(text))

    def write(self, text, *args, **kwargs):
        self.written.append(str(text))

    def form(self, *args, **kwargs):
        return FakeForm()

    def text_input(self, label, **kwargs):
        self.inputs.append(str(label))
        return f"answer for {label}"

    def form_submit_button(self, label, **kwargs):
        self.buttons.append(str(label))
        return self.submitted

    def rerun(self):
        pass


def _questions_payload(questions, **extra):
    payload = {"questions": questions}
    payload.update(extra)
    return payload


def test_needs_input_form_shows_only_plain_question_text(tmp_path, monkeypatch):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    question_text = "We have two bills for March. Is one of them a duplicate?"
    web_support.write_json(
        run_dir / "owner_questions.json",
        _questions_payload(
            [{
                "id": "q_duplicate",
                "text": question_text,
                "flag_type": "duplicate_period",
                "evidence": {
                    "tool": "monthly_summary",
                    "source_file": "march_copy.pdf",
                    "period": "2026-03",
                },
            }],
            duplicate_periods=["2026-03"],
        ),
    )
    st = FakeSt()
    monkeypatch.setattr(app, "st", st)

    app._render_needs_input(str(run_dir))

    rendered = "\n".join(st.written + st.inputs)
    assert question_text in rendered
    assert "We used one bill for March and ignored a repeated copy." in rendered
    assert st.inputs == [question_text]
    assert st.buttons == ["Send answers"]
    for leaked in (
        "duplicate_period", "monthly_summary", "march_copy.pdf",
        "evidence", "source_file", "2026-03",
    ):
        assert leaked not in rendered


def test_needs_input_submit_writes_answers_and_reruns_with_next_round(tmp_path, monkeypatch):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    web_support.write_json(
        run_dir / "owner_questions.json",
        _questions_payload([
            {"id": "q1", "text": "Question one?"},
            {"id": "q2", "text": "Question two?"},
        ]),
    )
    st = FakeSt(submitted=True)
    st.session_state.temp_case_dir = str(tmp_path / "case_uploaded")
    st.session_state.market = "singapore"
    st.session_state.owner_question_round = 0
    st.session_state.owner_answers = {}
    st.session_state.run_dir = str(run_dir)
    captured = {}

    def fake_run_case(case_dir, market, owner_answers=None, question_round=0):
        captured.update({
            "case_dir": str(case_dir),
            "market": market,
            "owner_answers": owner_answers,
            "question_round": question_round,
        })
        return str(run_dir)

    monkeypatch.setattr(app, "st", st)
    monkeypatch.setattr(app, "_run_case", fake_run_case)
    monkeypatch.setattr(app, "read_status", lambda _: {"status": "needs_input"})
    monkeypatch.setattr(app, "cleanup_temp_case", lambda _: None)

    app._render_needs_input(str(run_dir))

    answers = json.loads((run_dir / "owner_answers.json").read_text(encoding="utf-8"))
    assert answers["q1"] == "answer for Question one?"
    assert answers["q2"] == "answer for Question two?"
    assert st.session_state.owner_question_round == 1
    assert captured["question_round"] == 1
    assert captured["owner_answers"]["q1"] == "answer for Question one?"
    assert captured["case_dir"] == st.session_state.temp_case_dir


def test_blocked_screen_shows_plain_language_owner_items(monkeypatch):
    st = FakeSt()
    monkeypatch.setattr(app, "st", st)

    app._render_blocked({
        "status": "blocked",
        "message": "We need more information before we can finish this check.",
        "owner_message_items": [
            "We found bills for 10 of the 12 months we need.",
            "We still need these business details: roof area, local ownership.",
        ],
    })

    rendered = "\n".join(st.written)
    assert "We found bills for 10 of the 12 months we need." in rendered
    assert "We still need these business details: roof area, local ownership." in rendered


def test_low_completeness_writes_plain_blocked_items(tmp_path, monkeypatch):
    from agents import orchestrator

    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    case_dir = tmp_path / "case"
    case_dir.mkdir(parents=True)
    (case_dir / "owner_info.yaml").write_text("synthetic: false\n", encoding="utf-8")
    write_clean_bills(case_dir, months=list(range(1, 11)), synthetic=True)

    run_dir = Path(pipeline.run_case(case_dir, "singapore", mock_llm=True, pause_for_input=True))
    status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))

    assert status["status"] == "blocked"
    assert any("months we need" in str(item) for item in status["owner_message_items"])
    assert any("roof area" in str(item) for item in status["owner_message_items"])


def test_needs_input_run_carries_duplicate_note_and_synthetic_label(tmp_path, monkeypatch):
    from agents import orchestrator

    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    case_dir = Path("cases/synthetic/sg_demo_sme")

    run_dir = Path(pipeline.run_case(case_dir, "singapore", mock_llm=True, pause_for_input=True))
    status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
    questions = json.loads((run_dir / "owner_questions.json").read_text(encoding="utf-8"))
    log = json.loads((run_dir / "run_log.json").read_text(encoding="utf-8"))

    assert status["status"] == "needs_input"
    assert status["synthetic"] is True
    assert questions["synthetic"] is True
    assert log["synthetic"] is True
    assert web_support.owner_notes(run_dir) == [
        "We used one bill for March and ignored a repeated copy."
    ]

    intake = next(t for t in log["traces"] if t["agent"] == "intake")
    summary_call = next(
        c for c in intake["tool_calls"] if c.get("tool") == "monthly_summary"
    )
    records = summary_call["result"]["records"]
    march = [r for r in records if r.get("period") == "2026-03"]
    counted = [r for r in march if r.get("counts_toward_totals", True)]
    excluded = [r for r in march if not r.get("counts_toward_totals", True)]
    assert len(counted) == 1 and len(excluded) == 1
    assert counted[0]["source_file"] != excluded[0]["source_file"]

    def kwh(record):
        value = record["kwh"]
        if isinstance(value, dict):
            value = value["value"]
        return value * 1000 if str(record.get("printed_unit", "")).lower() == "mwh" else value

    totals = summary_call["result"]["totals"]["kwh"]["value"]
    seen = set()
    expected = 0.0
    for record in records:
        if not record.get("counts_toward_totals", True) or not record.get("period"):
            continue
        if record["period"] in seen:
            continue
        seen.add(record["period"])
        expected += kwh(record)
    assert totals == pytest.approx(expected)
    assert totals != pytest.approx(expected + kwh(excluded[0]))
