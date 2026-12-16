import json

from agents import base, orchestrator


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


def test_llm_calls_logged_in_run_log(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "RUNS_DIR", tmp_path / "runs")
    case_dir = tmp_path / "case"
    (case_dir / "bills").mkdir(parents=True)
    (case_dir / "owner_info.yaml").write_text("synthetic: true\n", encoding="utf-8")
    monkeypatch.setitem(base.MOCK_FIXTURES, "intake", complete_intake_fixture())

    run_path = orchestrator.run_case(case_dir, "singapore", mock_llm=True)
    log = json.loads((orchestrator.Path(run_path) / "run_log.json").read_text(encoding="utf-8"))
    assert "llm_calls" in log
    # Financing is skipped unless savings verdict is "recommended".
    # Savings response pass adds one LLM call. Reporter is deterministic.
    assert len(log["llm_calls"]) >= 6
    for call in log["llm_calls"]:
        assert "prompt_tokens" in call
        assert "completion_tokens" in call
        assert "total_tokens" in call
        assert "cost" in call
        assert "cost_source" in call
        assert "mock" in call
    financing = next(t for t in log["traces"] if t["agent"] == "financing")
    assert financing["status"] == "skipped"


def test_non_mock_llm_retries_and_logs_tokens_and_cost(tmp_path, monkeypatch):
    from agents import base

    env = tmp_path / ".env"
    env.write_text("LLM_MODEL=big-pickle\nLLM_API_KEY=test-key\n", encoding="utf-8")
    monkeypatch.setattr(base, "ENV_PATH", env)

    calls = {"n": 0}

    def fake_call(config, prompt, attachments, timeout=120):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("transient")
        return {
            "parsed": {"output": {"notes": "ok"}},
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "cost": 0.001,
            "cost_source": "provider_reported:cost",
            "raw_usage": {},
        }

    monkeypatch.setattr(base, "_call_big_pickle", fake_call)
    monkeypatch.setattr(base.time, "sleep", lambda _: None)

    log = base.RunLog(
        run_id="test", case="case", market="singapore",
        created_at=base.now(), mock_llm=False, status="running",
    )
    result = base.call_llm(
        "intake", "prompt", mock_llm=False, run_log=log,
        attachments=[{"path": str(tmp_path / "bill.pdf")}], max_retries=2,
    )

    assert result["output"]["notes"] == "ok"
    assert [c["status"] for c in log.llm_calls] == ["error", "ok"]
    assert log.llm_calls[-1]["prompt_tokens"] == 10
    assert log.llm_calls[-1]["completion_tokens"] == 5
    assert log.llm_calls[-1]["total_tokens"] == 15
    assert log.llm_calls[-1]["cost"] == 0.001
    assert log.llm_calls[-1]["cost_source"] == "provider_reported:cost"
    assert log.llm_calls[-1]["model"] == "big-pickle"
