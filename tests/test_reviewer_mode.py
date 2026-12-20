"""Reviewer mode on the site and the shared review actions behind it."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

import app
import review


def make_run(
    tmp_path: Path,
    run_id: str = "20261220_sg_demo_sme_run1",
    created_at: str = "2026-12-20T10:00:00",
    status: str = "pending_review",
) -> Path:
    run_dir = tmp_path / run_id
    (run_dir / "draft").mkdir(parents=True)
    owner_draft = run_dir / "draft" / "owner_summary.md"
    pack_draft = run_dir / "draft" / "application_pack.md"
    owner_draft.write_text("Your summary. This is a test sentence.\n", encoding="utf-8")
    pack_draft.write_text("Your pack.\n", encoding="utf-8")
    (run_dir / "status.json").write_text(json.dumps({"status": status}) + "\n", encoding="utf-8")

    ranges = {
        "low": {"annual_savings": 100.0, "capex": 900.0, "payback_years": 9.0},
        "base": {"annual_savings": 150.0, "capex": 900.0, "payback_years": 6.0},
        "high": {"annual_savings": 200.0, "capex": 900.0, "payback_years": 4.5},
    }
    run_log = {
        "run_id": run_id,
        "case": "sg_demo_sme",
        "market": "singapore",
        "created_at": created_at,
        "status": status,
        "traces": [
            {
                "agent": "savings",
                "status": "ok",
                "inputs": {"mode": "model"},
                "tool_calls": [],
                "output": {
                    "verdict": "not recommended now",
                    "ranges": ranges,
                    "gate_results": {
                        "max_savings_range_width": {"actual": 0.6, "limit": 0.5, "pass": False},
                    },
                    "reasons": ["The range is too wide."],
                },
            },
            {
                "agent": "savings",
                "status": "ok",
                "inputs": {"mode": "respond"},
                "tool_calls": [],
                "output": {
                    "verdict": "not recommended now",
                    "ranges": ranges,
                    "gate_results": {
                        "max_savings_range_width": {"actual": 0.6, "limit": 0.5, "pass": False},
                    },
                    "reasons": ["The range is too wide."],
                    "responses": [{"id": "ch_width", "response": "Cannot be resolved by a revision.", "revision": False}],
                },
            },
            {
                "agent": "qa_redteam",
                "status": "ok",
                "inputs": {"mode": "challenge"},
                "tool_calls": [],
                "output": {
                    "challenges": [{"id": "ch_width", "type": "savings_range_width", "message": "Range is wide."}],
                    "flags": [{"type": "missing_month", "resolved": True, "resolution_note": "Estimated and tagged."}],
                },
            },
            {
                "agent": "founder_review",
                "status": "pending_review",
                "inputs": {},
                "tool_calls": [],
                "output": {
                    "savings_verdict": "not recommended now",
                    "drafts": {
                        "owner_summary": str(owner_draft),
                        "application_pack": str(pack_draft),
                    },
                },
            },
        ],
    }
    (run_dir / "run_log.json").write_text(json.dumps(run_log, indent=2) + "\n", encoding="utf-8")
    (run_dir / "owner_answers.json").write_text(
        json.dumps({"q_spike": "Yes, the high month was real."}) + "\n", encoding="utf-8"
    )
    return run_dir


def read_log(run_dir: Path) -> dict:
    return json.loads((run_dir / "run_log.json").read_text(encoding="utf-8"))


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


class FakeState(dict):
    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc

    def __setattr__(self, key, value):
        self[key] = value


class FakeSt:
    def __init__(self):
        self.session_state = FakeState()

    def set_page_config(self, *args, **kwargs):
        pass


def run_main(monkeypatch, *, reviewer_mode: bool) -> list[str]:
    calls: list[str] = []
    monkeypatch.setenv("REVIEWER_MODE", "1" if reviewer_mode else "0")
    monkeypatch.setattr(app, "st", FakeSt())
    monkeypatch.setattr(app, "render_reviewer", lambda: calls.append("reviewer"))
    monkeypatch.setattr(app, "render_owner", lambda: calls.append("owner"))

    app.main()

    return calls


def test_owner_mode_shows_no_reviewer_ui(monkeypatch):
    assert run_main(monkeypatch, reviewer_mode=False) == ["owner"]


def test_reviewer_mode_renders_no_owner_content(monkeypatch):
    assert run_main(monkeypatch, reviewer_mode=True) == ["reviewer"]


def test_queue_lists_only_pending_runs_newest_first(tmp_path):
    older = make_run(tmp_path, run_id="20261219_case_run1", created_at="2026-12-19T09:00:00")
    newer = make_run(tmp_path, run_id="20261220_case_run2", created_at="2026-12-20T09:00:00")
    make_run(tmp_path, run_id="20261221_case_run1", created_at="2026-12-21T09:00:00", status="approved")

    items = review.list_pending_runs(tmp_path)

    assert [item["run_id"] for item in items] == [newer.name, older.name]
    assert items[0]["case"] == "sg_demo_sme"
    assert items[0]["market"] == "singapore"
    assert items[0]["date"] == "2026-12-20"
    assert items[0]["verdict"] == "not recommended now"


def test_evidence_collects_pre_and_post_gates_challenges_and_answers(tmp_path):
    run_dir = make_run(tmp_path)

    evidence = review.review_evidence(run_dir)

    assert evidence["savings_verdict"] == "not recommended now"
    assert set(evidence["savings_ranges"]) == {"low", "base", "high"}
    assert evidence["pre_revision_gate_results"]["max_savings_range_width"]["actual"] == 0.6
    assert evidence["post_revision_gate_results"]["max_savings_range_width"]["actual"] == 0.6
    assert evidence["challenge_response"][0]["response"] == "Cannot be resolved by a revision."
    assert evidence["qa_flags"][0]["resolution_note"] == "Estimated and tagged."
    assert evidence["owner_answers"]["q_spike"].startswith("Yes")
    assert "test sentence" in evidence["drafts"]["owner_summary"]


def test_approve_promotes_drafts_and_sets_ready(tmp_path):
    run_dir = make_run(tmp_path)
    corrections = tmp_path / "corrections.csv"

    review.approve_run(run_dir, reviewer="Sam", corrections_path=corrections)

    assert (run_dir / "owner_summary.md").read_text(encoding="utf-8") == (
        run_dir / "draft" / "owner_summary.md"
    ).read_text(encoding="utf-8")
    assert (run_dir / "application_pack.md").is_file()
    status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
    assert status["status"] == "ready"

    log = read_log(run_dir)
    assert log["status"] == "approved"
    assert log["review"]["reviewer"] == "Sam"
    assert log["review"]["decided_at"]

    rows = read_csv(corrections)
    assert rows[0]["run"] == run_dir.name
    assert rows[0]["field"] == "decision"
    assert rows[0]["after"] == "approved"


def test_double_approval_is_refused(tmp_path):
    run_dir = make_run(tmp_path)
    corrections = tmp_path / "corrections.csv"
    review.approve_run(run_dir, reviewer="Sam", corrections_path=corrections)

    with pytest.raises(ValueError):
        review.approve_run(run_dir, reviewer="Sam", corrections_path=corrections)


def test_edit_requires_reason_and_writes_correct_row(tmp_path):
    run_dir = make_run(tmp_path)
    corrections = tmp_path / "corrections.csv"

    with pytest.raises(ValueError):
        review.edit_run_field(
            run_dir,
            agent="reporter",
            field="owner_summary",
            before="test",
            after="sample",
            reason="",
            corrections_path=corrections,
        )

    row = review.edit_run_field(
        run_dir,
        agent="reporter",
        field="owner_summary",
        before="test",
        after="sample",
        reason="clearer wording",
        reviewer="Sam",
        corrections_path=corrections,
    )

    assert row["reason"] == "clearer wording"
    assert row["reviewer"] == "Sam"
    assert "sample sentence" in (run_dir / "draft" / "owner_summary.md").read_text(encoding="utf-8")
    rows = read_csv(corrections)
    assert len(rows) == 1
    assert rows[0]["run"] == run_dir.name
    assert rows[0]["agent"] == "reporter"
    assert rows[0]["field"] == "owner_summary"
    assert rows[0]["before"] == "test"
    assert rows[0]["after"] == "sample"
    assert rows[0]["reason"] == "clearer wording"
    assert rows[0]["date"]


def test_edit_adding_a_number_is_refused(tmp_path):
    run_dir = make_run(tmp_path)
    corrections = tmp_path / "corrections.csv"
    before_text = (run_dir / "draft" / "owner_summary.md").read_text(encoding="utf-8")

    with pytest.raises(ValueError):
        review.edit_run_field(
            run_dir,
            agent="reporter",
            field="owner_summary",
            before="test sentence",
            after="test sentence with 5 years",
            reason="more detail",
            reviewer="Sam",
            corrections_path=corrections,
        )

    assert (run_dir / "draft" / "owner_summary.md").read_text(encoding="utf-8") == before_text
    assert not corrections.exists()


def test_edit_adding_guaranteed_is_refused(tmp_path):
    run_dir = make_run(tmp_path)
    corrections = tmp_path / "corrections.csv"
    before_text = (run_dir / "draft" / "owner_summary.md").read_text(encoding="utf-8")

    with pytest.raises(ValueError):
        review.edit_run_field(
            run_dir,
            agent="reporter",
            field="owner_summary",
            before="test sentence",
            after="guaranteed sentence",
            reason="stronger wording",
            reviewer="Sam",
            corrections_path=corrections,
        )

    assert (run_dir / "draft" / "owner_summary.md").read_text(encoding="utf-8") == before_text
    assert not corrections.exists()


def test_reject_sets_rejected_with_reason(tmp_path):
    run_dir = make_run(tmp_path)
    corrections = tmp_path / "corrections.csv"

    result = review.reject_run(
        run_dir, "Needs a founder check", reviewer="Sam", corrections_path=corrections
    )

    assert result["decision"] == "rejected"
    assert result["reason"] == "Needs a founder check"
    status = json.loads((run_dir / "status.json").read_text(encoding="utf-8"))
    assert status["status"] == "rejected"
    assert status["reason"] == "Needs a founder check"
    log = read_log(run_dir)
    assert log["status"] == "rejected"
    assert log["review"]["reason"] == "Needs a founder check"
    assert read_csv(corrections)[0]["after"] == "rejected"
