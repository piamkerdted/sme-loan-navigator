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

from .base import AgentTrace, RunContext, RunLog, now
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


def _block_run(run_dir, run_log, ctx, inputs, flow, reason, *, founder_status="blocked", verdict="blocked - founder review needed"):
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
    _write_log(run_dir, run_log)
    return str(run_dir)


def run_case(case_dir, market, mock_llm=False, today=None, owner_answers=None):
    case_dir = Path(case_dir)
    if not case_dir.is_dir():
        raise FileNotFoundError(f"case directory not found: {case_dir}")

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

    run_inputs = {
        "case_dir": str(case_dir),
        "market": market,
        "mock_llm": mock_llm,
        "owner_answers": owner_answers,
    }

    missing = missing_gates(gates)
    if missing:
        run_log.status = "blocked"
        _orchestrator_trace(run_log, ctx, run_inputs, "blocked", [])
        run_log.traces[-1].output["missing_gates"] = missing
        _write_log(run_dir, run_log)
        return str(run_dir)

    flow = []
    try:
        intake_out = IntakeAgent().run(
            IntakeInput(case_dir=str(case_dir), market=market), run_log, ctx
        )
        flow.append("intake")

        intake_payload = asdict(intake_out)
        tool_results = [
            call for call in run_log.traces[-1].tool_calls if isinstance(call, dict)
        ]
        qa_context = {
            "intake_output": intake_payload,
            "tool_results": tool_results,
            "gates": gates,
        }

        qa_out = QARedteamAgent().run(
            QARedteamInput(mode="qa", **qa_context), run_log, ctx
        )
        flow.append("qa_redteam:qa")

        completeness_problem = _completeness_flag(qa_out)
        if completeness_problem or qa_out.blocked:
            reason = completeness_problem or _first_blocker(qa_out) or {"type": "qa_blocked"}
            return _block_run(run_dir, run_log, ctx, run_inputs, flow, reason)

        rounds = 0
        cap = int(gates["max_owner_question_rounds"])
        unanswered = _unanswered_questions(qa_out.owner_questions, owner_answers)

        while unanswered and rounds < cap:
            answers = _ask_owner(unanswered, owner_answers)
            owner_answers.update(answers)
            qa_out = QARedteamAgent().run(
                QARedteamInput(
                    mode="qa",
                    owner_answers=owner_answers,
                    **qa_context,
                ),
                run_log,
                ctx,
            )
            rounds += 1
            flow.append("qa_redteam:owner_round")

            completeness_problem = _completeness_flag(qa_out)
            if completeness_problem or qa_out.blocked:
                reason = completeness_problem or _first_blocker(qa_out) or {"type": "qa_blocked"}
                return _block_run(run_dir, run_log, ctx, run_inputs, flow, reason)

            unanswered = _unanswered_questions(qa_out.owner_questions, owner_answers)

        if unanswered:
            reason = {
                "reason": "owner_question_round_limit_reached",
                "unresolved_questions": unanswered,
            }
            return _block_run(
                run_dir,
                run_log,
                ctx,
                run_inputs,
                flow,
                reason,
                founder_status="escalated",
                verdict="escalated to founder",
            )

        savings_out = SavingsAgent().run(
            SavingsInput(baseline={}), run_log, ctx
        )
        flow.append("savings")

        challenge_out = QARedteamAgent().run(
            QARedteamInput(mode="challenge", gates=gates, savings_output=asdict(savings_out)), run_log, ctx
        )
        flow.append("qa_redteam:challenge")

        savings_response = SavingsAgent().run(
            SavingsInput(
                baseline=intake_payload.get("monthly_summary") or {},
                mode="respond",
                challenge=getattr(challenge_out, "challenges", []) or [],
                intake_output=intake_payload,
                previous_output=asdict(savings_out),
                tool_results=tool_results,
            ),
            run_log,
            ctx,
        )
        flow.append("savings:response")

        savings_payload = asdict(savings_response)
        savings_verdict = str(savings_payload.get("verdict") or "").strip().lower()
        if savings_verdict == "recommended":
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
        else:
            run_log.traces.append(
                AgentTrace(
                    agent="financing",
                    status="skipped",
                    started_at=now(),
                    finished_at=now(),
                    inputs={
                        "savings_verdict": savings_verdict or None,
                        "reason": "Financing runs only when savings verdict is recommended.",
                    },
                    tool_calls=[],
                    llm_calls=[],
                    output={
                        "skipped": True,
                        "reason": "Financing runs only when savings verdict is recommended.",
                        "savings_verdict": savings_verdict or None,
                    },
                    prompt_file="prompts/financing.md",
                    lessons_loaded=False,
                )
            )
            from .financing import FinancingOutput
            financing_out = FinancingOutput(notes="Skipped because savings verdict is not recommended.")
            flow.append("financing:skipped")

        _founder_trace(
            run_log,
            {
                "qa_flags": qa_out.flags,
                "challenge_flags": challenge_out.flags,
            },
            "pending",
            {
                "financing_claims": financing_out.verdicts,
                "verdict": "pending founder review",
                "flow": flow,
            },
        )
        flow.append("founder_review")

        ReporterAgent().run(
            ReporterInput(pack={}), run_log, ctx
        )
        flow.append("reporter")

        run_log.status = "completed"
        _orchestrator_trace(run_log, ctx, run_inputs, "completed", flow)
    except Exception as exc:
        run_log.status = "failed"
        _orchestrator_trace(run_log, ctx, run_inputs, "failed", flow)
        run_log.traces[-1].output["error"] = str(exc)
        _write_log(run_dir, run_log)
        raise

    _write_log(run_dir, run_log)
    return str(run_dir)
