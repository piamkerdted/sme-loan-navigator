"""Orchestrator: runs agents in order and writes run_log.json.

Flow:
    intake -> qa_redteam(qa) -> (owner questions loop, capped by gates)
    -> savings -> qa_redteam(challenge) -> financing
    -> founder review -> reporter

Every agent call appends a trace to the run log. Gates from config/gates.yaml
are loaded and checked first; a blank required gate halts the run as "blocked".
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from .base import AgentTrace, RunContext, RunLog, missing_llm_config, now
from .financing import FinancingAgent, FinancingInput
from .intake import IntakeAgent, IntakeInput
from .qa_redteam import QARedteamAgent, QARedteamInput
from .reporter import ReporterAgent, ReporterInput
from .savings import SavingsAgent, SavingsInput

ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = ROOT / "runs"
GATES_PATH = ROOT / "config" / "gates.yaml"

REQUIRED_GATES = (
    "worth_it",
    "affordability",
    "min_dscr_low_case",
    "min_completeness",
    "max_estimated_share",
    "max_owner_question_rounds",
    "max_savings_range_width",
    "min_eligibility_evidence",
    "min_options_shown",
)


def _is_blank(value):
    return value is None or (isinstance(value, str) and value.strip() == "")


def load_gates(path=None):
    path = Path(path) if path else GATES_PATH
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    gates = {}
    for name, entry in data.items():
        if isinstance(entry, dict) and "value" in entry:
            gates[name] = entry["value"]
    return gates


def missing_gates(gates):
    return [name for name in REQUIRED_GATES if name not in gates or _is_blank(gates[name])]


def _next_run_dir(case_name, today=None):
    today = today or date.today()
    date_str = today.strftime("%Y%m%d")
    prefix = f"{date_str}_{case_name}_run"
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    highest = 0
    for entry in RUNS_DIR.iterdir():
        if entry.is_dir() and entry.name.startswith(prefix):
            suffix = entry.name[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    return RUNS_DIR / f"{prefix}{highest + 1}"


def _write_log(run_dir, run_log):
    (run_dir / "run_log.json").write_text(
        json.dumps(run_log.to_dict(), indent=2) + "\n", encoding="utf-8"
    )


def _write_status(run_dir: Path, *, status: str, current_agent: str = "", message: str = "", synthetic: bool = False, owner_message_items: list | None = None):
    payload = {
        "status": status,
        "current_agent": current_agent,
        "message": message,
        "synthetic": bool(synthetic),
        "owner_message_items": list(owner_message_items or []),
    }
    (run_dir / "status.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _progress(progress_callback, agent: str, state: str):
    if progress_callback is None:
        return
    try:
        progress_callback(agent, state)
    except Exception:
        # UI progress must not break the run.
        return


def _question_id(question: Any, index: int = 0) -> str:
    if isinstance(question, dict):
        value = question.get("id")
        if not _is_blank(value):
            return str(value)
    return f"q{index}"


def _ask_owner(questions, supplied_answers=None):
    """Collect answers from a pre-supplied file, keyed by stable question ID."""
    supplied = supplied_answers or {}
    collected = {}
    for index, question in enumerate(questions or []):
        qid = _question_id(question, index)
        answer = supplied.get(qid)
        if not _is_blank(answer):
            collected[qid] = answer
    return collected


def _unanswered_questions(questions, answers):
    unanswered = []
    for index, question in enumerate(questions or []):
        if _is_blank(answers.get(_question_id(question, index))):
            unanswered.append(question)
    return unanswered


def _completeness_flag(qa_out):
    for flag in getattr(qa_out, "flags", []) or []:
        if isinstance(flag, dict) and flag.get("type") == "completeness_below_gate":
            return flag
    return None


def _first_blocker(qa_out):
    for flag in getattr(qa_out, "flags", []) or []:
        if isinstance(flag, dict) and flag.get("severity") == "blocker":
            return flag
    return None


def _orchestrator_trace(run_log, ctx, inputs, status, flow):
    run_log.traces.append(
        AgentTrace(
            agent="orchestrator",
            status=status,
            started_at=now(),
            finished_at=now(),
            inputs=inputs,
            tool_calls=[],
            llm_calls=[],
            output={"run_dir": str(ctx.run_dir), "status": status, "flow": flow},
            prompt_file="prompts/orchestrator.md",
            lessons_loaded=False,
        )
    )


def _founder_trace(run_log, inputs, status, output):
    run_log.traces.append(
        AgentTrace(
            agent="founder_review",
            status=status,
            started_at=now(),
            finished_at=now(),
            inputs=inputs,
            tool_calls=[],
            llm_calls=[],
            output=output,
            prompt_file=None,
            lessons_loaded=False,
        )
    )
    return run_log.traces[-1]


def _owner_message_items(reason, intake_payload, owner_info):
    """Plain-language items for the blocked screen.

    Numbers come only from the completeness tool output already in the trace;
    no new arithmetic is done here.
    """
    items = []
    completeness = intake_payload.get("completeness")
    if not isinstance(completeness, dict):
        completeness = {}
    present = completeness.get("months_present")
    expected = completeness.get("months_expected")
    if isinstance(present, int) and isinstance(expected, int) and expected > 0:
        items.append(f"We found bills for {present} of the {expected} months we need.")

    detail_labels = {
        "roof_area_m2": "roof area",
        "employees": "number of employees",
        "local_shareholding_pct": "local ownership",
        "annual_revenue": "annual revenue",
        "annual_revenue_sgd": "annual revenue",
        "project_type": "project type",
    }
    info = owner_info if isinstance(owner_info, dict) else {}
    missing = [label for key, label in detail_labels.items() if _is_blank(info.get(key))]
    if missing:
        items.append("We still need these business details: " + ", ".join(missing) + ".")

    if isinstance(reason, dict) and reason.get("reason") == "owner_question_round_limit_reached":
        items.append(
            "We asked for these details a few times but still could not finish. "
            "Please check your bills and details, then try again."
        )
    if not items:
        items.append("Please check your bills and the details you entered, then try again.")
    return items


def _duplicate_periods(intake_payload):
    """Periods with more than one bill, taken only from tool output."""
    summary = intake_payload.get("monthly_summary") if isinstance(intake_payload, dict) else {}
    flags = summary.get("qa_flags", []) if isinstance(summary, dict) else []
    periods = []
    for flag in flags or []:
        if isinstance(flag, dict) and flag.get("type") == "duplicate_period":
            period = flag.get("period")
            if not _is_blank(period) and str(period) not in periods:
                periods.append(str(period))
    return periods


def _block_run(run_dir, run_log, ctx, inputs, flow, reason, *, founder_status="blocked", verdict="blocked - founder review needed", owner_message_items=None):
    run_log.status = "blocked"
    _founder_trace(
        run_log,
        {"reason": reason, "flow": flow},
        founder_status,
        {"reason": reason, "verdict": verdict, "flow": flow},
    )
    _orchestrator_trace(
        run_log,
        ctx,
        {**inputs, "block_reason": reason},
        "blocked",
        flow,
    )
    _write_status(
        run_dir,
        status="blocked",
        current_agent="orchestrator",
        message="We need more information before we can finish this check. Please see the missing details below.",
        synthetic=bool(run_log.synthetic),
        owner_message_items=owner_message_items,
    )
    _write_log(run_dir, run_log)
    return str(run_dir)


def run_case(case_dir, market, mock_llm=False, today=None, owner_answers=None, progress_callback=None, pause_for_input=False, question_round=0):
    case_dir = Path(case_dir)
    if not case_dir.is_dir():
        raise FileNotFoundError(f"case directory not found: {case_dir}")

    missing_llm = [] if mock_llm else missing_llm_config()
    if missing_llm:
        raise ValueError(
            "Missing required LLM config in .env: " + ", ".join(missing_llm)
        )

    run_dir = _next_run_dir(case_dir.name, today=today)
    run_dir.mkdir(parents=True)

    gates = load_gates()
    owner_answers = dict(owner_answers or {})
    run_log = RunLog(
        run_id=run_dir.name,
        case=case_dir.name,
        market=market,
        created_at=now(),
        mock_llm=mock_llm,
        status="running",
        gates=gates,
    )
    ctx = RunContext(
        case_dir=case_dir,
        market=market,
        mock_llm=mock_llm,
        run_dir=run_dir,
        gates=gates,
    )

    pause_for_input = bool(pause_for_input)
    start_round = max(0, int(question_round or 0))
    run_inputs = {
        "case_dir": str(case_dir),
        "market": market,
        "mock_llm": mock_llm,
        "owner_answers": owner_answers,
        "question_round": start_round,
    }

    missing = missing_gates(gates)
    if missing:
        run_log.status = "blocked"
        _orchestrator_trace(run_log, ctx, run_inputs, "blocked", [])
        run_log.traces[-1].output["missing_gates"] = missing
        _write_status(run_dir, status="blocked", current_agent="orchestrator", message="Setup is incomplete. A team member needs to finish setup before this can run.")
        _write_log(run_dir, run_log)
        return str(run_dir)

    flow = []
    try:
        _write_status(run_dir, status="processing", current_agent="intake", message="Starting your check.")
        _progress(progress_callback, "intake", "running")
        intake_out = IntakeAgent().run(
            IntakeInput(case_dir=str(case_dir), market=market), run_log, ctx
        )
        flow.append("intake")
        _progress(progress_callback, "intake", "done")

        intake_payload = asdict(intake_out)
        owner_info_path = case_dir / "owner_info.yaml"
        owner_info = {}
        if owner_info_path.is_file():
            owner_info = yaml.safe_load(owner_info_path.read_text(encoding="utf-8")) or {}
        run_log.synthetic = bool(owner_info.get("synthetic")) or bool(intake_payload.get("synthetic"))

        def _block(reason, **kwargs):
            return _block_run(
                run_dir, run_log, ctx, run_inputs, flow, reason,
                owner_message_items=_owner_message_items(reason, intake_payload, owner_info),
                **kwargs,
            )

        tool_results = [
            call for call in run_log.traces[-1].tool_calls if isinstance(call, dict)
        ]
        qa_context = {
            "intake_output": intake_payload,
            "tool_results": tool_results,
            "gates": gates,
        }

        _progress(progress_callback, "qa_redteam:qa", "running")
        qa_out = QARedteamAgent().run(
            QARedteamInput(mode="qa", **qa_context), run_log, ctx
        )
        flow.append("qa_redteam:qa")
        _progress(progress_callback, "qa_redteam:qa", "done")

        completeness_problem = _completeness_flag(qa_out)
        if completeness_problem or qa_out.blocked:
            reason = completeness_problem or _first_blocker(qa_out) or {"type": "qa_blocked"}
            return _block(reason)

        rounds = start_round
        cap = int(gates["max_owner_question_rounds"])
        unanswered = _unanswered_questions(qa_out.owner_questions, owner_answers)

        while unanswered:
            if rounds >= cap:
                break
            qids = [_question_id(q, i) for i, q in enumerate(unanswered)]
            provided = {qid: owner_answers.get(qid) for qid in qids if not _is_blank(owner_answers.get(qid))}
            if not provided:
                if pause_for_input:
                    question_payload = {
                        "synthetic": bool(run_log.synthetic),
                        "questions": unanswered,
                        "duplicate_periods": _duplicate_periods(intake_payload),
                        "round": rounds,
                        "max_rounds": cap,
                    }
                    (run_dir / "owner_questions.json").write_text(
                        json.dumps(question_payload, indent=2) + "\n", encoding="utf-8"
                    )
                    run_log.status = "needs_input"
                    _orchestrator_trace(run_log, ctx, {**run_inputs, "needs_input": True}, "needs_input", flow)
                    _write_status(
                        run_dir,
                        status="needs_input",
                        current_agent="qa_redteam:qa",
                        message="We need a few more details from you before we can continue.",
                        synthetic=bool(run_log.synthetic),
                    )
                    _write_log(run_dir, run_log)
                    return str(run_dir)
                answers = _ask_owner(unanswered, owner_answers)
                owner_answers.update(answers)
                if not any(not _is_blank(answers.get(_question_id(q, i))) for i, q in enumerate(unanswered)):
                    # No new answers available in non-interactive mode; count round and re-check.
                    rounds += 1
                    _progress(progress_callback, "qa_redteam:qa", "running")
                    qa_out = QARedteamAgent().run(
                        QARedteamInput(
                            mode="qa",
                            owner_answers=owner_answers,
                            **qa_context,
                        ),
                        run_log,
                        ctx,
                    )
                    flow.append("qa_redteam:owner_round")
                    _progress(progress_callback, "qa_redteam:qa", "done")
                    completeness_problem = _completeness_flag(qa_out)
                    if completeness_problem or qa_out.blocked:
                        reason = completeness_problem or _first_blocker(qa_out) or {"type": "qa_blocked"}
                        return _block(reason)
                    unanswered = _unanswered_questions(qa_out.owner_questions, owner_answers)
                    continue

            rounds += 1
            _progress(progress_callback, "qa_redteam:qa", "running")
            qa_out = QARedteamAgent().run(
                QARedteamInput(
                    mode="qa",
                    owner_answers=owner_answers,
                    **qa_context,
                ),
                run_log,
                ctx,
            )
            flow.append("qa_redteam:owner_round")
            _progress(progress_callback, "qa_redteam:qa", "done")

            completeness_problem = _completeness_flag(qa_out)
            if completeness_problem or qa_out.blocked:
                reason = completeness_problem or _first_blocker(qa_out) or {"type": "qa_blocked"}
                return _block(reason)

            unanswered = _unanswered_questions(qa_out.owner_questions, owner_answers)

        if unanswered:
            reason = {
                "reason": "owner_question_round_limit_reached",
                "unresolved_questions": unanswered,
            }
            return _block(
                reason,
                founder_status="escalated",
                verdict="escalated to founder",
            )

        _progress(progress_callback, "savings", "running")
        savings_out = SavingsAgent().run(
            SavingsInput(
                baseline=intake_payload.get("monthly_summary") or {},
                completeness=intake_payload.get("completeness") or {},
                intake_output=intake_payload,
            ),
            run_log,
            ctx,
        )
        flow.append("savings")
        _progress(progress_callback, "savings", "done")

        savings_tool_calls = [
            call for call in run_log.traces[-1].tool_calls if isinstance(call, dict)
        ]
        challenge_results = list(tool_results) + savings_tool_calls
        _progress(progress_callback, "qa_redteam:challenge", "running")
        challenge_out = QARedteamAgent().run(
            QARedteamInput(
                mode="challenge",
                gates=gates,
                savings_output=asdict(savings_out),
                qa_flags=list(getattr(qa_out, "flags", []) or []),
                intake_output=intake_payload,
                tool_results=challenge_results,
                owner_answers=owner_answers,
            ),
            run_log,
            ctx,
        )
        flow.append("qa_redteam:challenge")
        _progress(progress_callback, "qa_redteam:challenge", "done")

        _progress(progress_callback, "savings", "running")
        savings_response = SavingsAgent().run(
            SavingsInput(
                baseline=intake_payload.get("monthly_summary") or {},
                completeness=intake_payload.get("completeness") or {},
                mode="respond",
                challenge=list(getattr(challenge_out, "challenges", []) or []),
                intake_output=intake_payload,
                previous_output=asdict(savings_out),
                tool_results=tool_results,
            ),
            run_log,
            ctx,
        )
        flow.append("savings:response")
        _progress(progress_callback, "savings", "done")

        savings_payload = asdict(savings_response)
        savings_verdict = str(savings_payload.get("verdict") or "").strip().lower()
        financing_out = None
        if savings_verdict == "recommended":
            _progress(progress_callback, "financing", "running")
            financing_out = FinancingAgent().run(
                FinancingInput(
                    savings=savings_payload,
                    annual_bill=((intake_payload.get("monthly_summary") or {}).get("totals") or {}).get("cost", {}).get("value"),
                    owner_info=intake_payload.get("owner_info") or {},
                    intake_output=intake_payload,
                ),
                run_log,
                ctx,
            )
            flow.append("financing")
            _progress(progress_callback, "financing", "done")
        else:
            financing_reason = (
                "Financing runs only when savings verdict is recommended. "
                + " ".join(str(r) for r in savings_payload.get("reasons") or [] if str(r).strip()).strip()
            ).strip()
            run_log.traces.append(
                AgentTrace(
                    agent="financing",
                    status="skipped",
                    started_at=now(),
                    finished_at=now(),
                    inputs={
                        "savings_verdict": savings_verdict or None,
                        "reason": financing_reason,
                    },
                    tool_calls=[],
                    llm_calls=[],
                    output={
                        "skipped": True,
                        "reason": financing_reason,
                        "savings_verdict": savings_verdict or None,
                    },
                    prompt_file="prompts/financing.md",
                    lessons_loaded=False,
                )
            )
            from .financing import FinancingOutput
            financing_out = FinancingOutput(notes=f"Skipped: {financing_reason}")
            flow.append("financing:skipped")
            _progress(progress_callback, "financing", "done")

        # Reporter drafts (deterministic, traceable). Nothing is released yet.
        synthetic = bool(run_log.synthetic)
        run_log_dict = run_log.to_dict()
        _progress(progress_callback, "reporter", "running")
        reporter_out = ReporterAgent().run(
            ReporterInput(run_log=run_log_dict, synthetic=synthetic),
            run_log,
            ctx,
        )
        flow.append("reporter")
        _progress(progress_callback, "reporter", "done")

        # Founder review gate: collect escalation/QA/challenge/financing/proxy signals.
        escalation_flags = []
        latest_flags: dict[tuple, dict] = {}
        challenge_summary = []
        stage_skips = []
        for t in run_log.traces:
            if t.status == "skipped":
                stage_skips.append({
                    "stage": t.agent,
                    "reason": (t.output or {}).get("reason") or "This stage did not run.",
                })
            if t.agent != "qa_redteam":
                continue
            mode = (t.inputs or {}).get("mode")
            out = t.output or {}
            if mode == "challenge":
                for challenge in out.get("challenges") or []:
                    if isinstance(challenge, dict):
                        challenge_summary.append(challenge)
            for flag in out.get("flags") or []:
                if not isinstance(flag, dict):
                    continue
                key = (flag.get("type"), (flag.get("evidence") or {}).get("period"))
                latest_flags[key] = flag
                if flag.get("severity") in ("blocker", "escalation") or flag.get("type") == "escalation":
                    escalation_flags.append(flag)

        open_qa_flags = [flag for flag in latest_flags.values() if not flag.get("resolved", False)]
        responses_by_id = {
            str(item.get("id")): item
            for item in (savings_payload.get("responses") or [])
            if isinstance(item, dict)
        }
        challenge_response = []
        for challenge in challenge_summary:
            item = dict(challenge)
            cid = str(item.get("id") or "")
            response = responses_by_id.get(cid) or {}
            item["response"] = response.get("response") or "No response was recorded."
            item["revision"] = bool(response.get("revision", False))
            challenge_response.append(item)

        financing_payload = asdict(financing_out) if hasattr(financing_out, "__dataclass_fields__") else (financing_out or {})
        financing_verdicts = []
        proxy_values = []
        for opt in (financing_payload.get("options") or []):
            if not isinstance(opt, dict):
                continue
            financing_verdicts.append({
                "option_name": opt.get("option_name"),
                "verdict": opt.get("verdict"),
                "unmet_criteria": ((opt.get("eligibility") or {}).get("unmet") or []),
                "unknown_criteria": ((opt.get("eligibility") or {}).get("unknown") or []),
                "source": opt.get("source"),
                "effective_date": opt.get("effective_date"),
                "verified_on": opt.get("verified_on"),
                "rate_basis": opt.get("rate_basis"),
                "rate_note": opt.get("rate_note"),
            })
        # proxy values from config/catalogue text in traces
        raw = json.dumps(run_log_dict).lower()
        if '"rate_basis"' in raw and '"proxy"' in raw:
            proxy_values.append({"field": "financing.*.rate_basis", "value": "proxy", "note": "Proxy/placeholder rate; confirm with lender."})

        run_log.status = "pending_review"
        founder_output = {
            "verdict": "pending founder review",
            "flow": flow,
            "savings_verdict": savings_verdict,
            "savings_reasons": savings_payload.get("reasons") or [],
            "gate_results": savings_payload.get("gate_results") or {},
            "escalation_flags": escalation_flags,
            "open_qa_flags": open_qa_flags,
            "challenges": challenge_summary,
            "challenge_response": challenge_response,
            "stage_skips": stage_skips,
            "financing_verdicts": financing_verdicts,
            "proxy_values": proxy_values,
            "drafts": {
                "owner_summary": reporter_out.owner_summary_draft,
                "application_pack": reporter_out.application_pack_draft,
            },
            "release_blocked_until_approval": True,
        }
        founder_trace = _founder_trace(run_log, {"flow": flow}, "pending_review", founder_output)

        # Re-render drafts once the founder review details exist, so the
        # owner summary and pack include the real verdict, challenges and
        # responses, financing verdicts and skip reasons.
        from reporting import build_report
        final_report = build_report(run_log.to_dict(), synthetic=synthetic)
        Path(reporter_out.owner_summary_draft).write_text(final_report["owner_summary"], encoding="utf-8")
        Path(reporter_out.application_pack_draft).write_text(final_report["application_pack"], encoding="utf-8")
        for trace in run_log.traces:
            if trace.agent == "reporter":
                trace.output["owner_summary"] = final_report["owner_summary"]
                trace.output["application_pack"] = final_report["application_pack"]

        _orchestrator_trace(run_log, ctx, run_inputs, "pending_review", flow)
        _write_status(
            run_dir,
            status="pending_review",
            current_agent="founder_review",
            message="A reviewer is checking your results.",
            synthetic=bool(run_log.synthetic),
        )
        _write_log(run_dir, run_log)
        return str(run_dir)
    except Exception as exc:
        run_log.status = "failed"
        _orchestrator_trace(run_log, ctx, run_inputs, "failed", flow)
        run_log.traces[-1].output["error"] = str(exc)
        _write_status(
            run_dir,
            status="error",
            current_agent="orchestrator",
            message="Something went wrong while preparing your results. Please try again.",
            synthetic=bool(run_log.synthetic),
        )
        _write_log(run_dir, run_log)
        raise
