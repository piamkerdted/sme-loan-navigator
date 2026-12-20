"""Founder review actions for pending runs.

No business logic lives in run.py or app.py; this module performs deterministic
review, approval, rejection, correction logging and the read-only evidence view
used by both the CLI and the website reviewer mode.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any

from lessons_store import append_correction

ROOT = Path(__file__).resolve().parent
RUNS_DIR = ROOT / "runs"
CORRECTIONS_CSV = ROOT / "corrections.csv"

_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?%?")


def reviewer_mode_enabled() -> bool:
    """Local prototype switch. This is not access control."""
    return os.environ.get("REVIEWER_MODE") == "1"


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _run_log_path(run_dir: Path) -> Path:
    return Path(run_dir) / "run_log.json"


def load_run_log(run_dir: str | Path) -> dict:
    path = _run_log_path(run_dir)
    if not path.is_file():
        raise FileNotFoundError(f"run_log.json not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def save_run_log(run_dir: str | Path, run_log: dict) -> None:
    path = _run_log_path(run_dir)
    path.write_text(json.dumps(run_log, indent=2) + "\n", encoding="utf-8")


def _write_status_atomic(run_dir: str | Path, payload: dict) -> Path:
    """Write status.json atomically (temp file in the same folder, then replace)."""
    path = Path(run_dir) / "status.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".status.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, indent=2) + "\n")
        os.replace(tmp_name, path)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return path


def _latest_trace(run_log: dict, agent: str) -> dict | None:
    for trace in reversed(run_log.get("traces") or []):
        if trace.get("agent") == agent:
            return trace
    return None


def _traces(run_log: dict, agent: str) -> list[dict]:
    return [t for t in run_log.get("traces") or [] if t.get("agent") == agent]


def _savings_verdict(run_log: dict) -> str:
    founder = _latest_trace(run_log, "founder_review") or {}
    verdict = ((founder.get("output") or {}).get("savings_verdict") or "").strip()
    if verdict:
        return verdict
    savings = _latest_trace(run_log, "savings") or {}
    return str((savings.get("output") or {}).get("verdict") or "").strip()


def list_pending_runs(runs_dir: str | Path | None = None) -> list[dict]:
    """Pending-review runs, newest first."""
    root = Path(runs_dir) if runs_dir else RUNS_DIR
    items: list[dict] = []
    if not root.is_dir():
        return items
    for entry in root.iterdir():
        if not entry.is_dir():
            continue
        try:
            run_log = load_run_log(entry)
        except (FileNotFoundError, json.JSONDecodeError):
            continue
        if run_log.get("status") != "pending_review":
            continue
        created = str(run_log.get("created_at") or "")
        items.append({
            "run_dir": str(entry),
            "run_id": str(run_log.get("run_id") or entry.name),
            "case": str(run_log.get("case") or ""),
            "market": str(run_log.get("market") or ""),
            "date": created[:10],
            "created_at": created,
            "verdict": _savings_verdict(run_log),
            "status": str(run_log.get("status") or ""),
        })
    items.sort(key=lambda item: (item["created_at"], item["run_id"]), reverse=True)
    return items


def review_summary(run_dir: str | Path) -> dict:
    run_log = load_run_log(run_dir)
    founder = _latest_trace(run_log, "founder_review") or {}
    out = founder.get("output") or {}
    stage_skips = out.get("stage_skips")
    if stage_skips is None:
        stage_skips = [
            {
                "stage": trace.get("agent"),
                "reason": (trace.get("output") or {}).get("reason") or "This stage did not run.",
            }
            for trace in run_log.get("traces") or []
            if trace.get("status") == "skipped"
        ]
    return {
        "run_id": run_log.get("run_id"),
        "status": run_log.get("status"),
        "savings_verdict": out.get("savings_verdict", ""),
        "savings_reasons": out.get("savings_reasons", []),
        "gate_results": out.get("gate_results", {}),
        "escalation_flags": out.get("escalation_flags", []),
        "open_qa_flags": out.get("open_qa_flags", []),
        "challenges": out.get("challenges", []),
        "challenge_response": out.get("challenge_response", []),
        "stage_skips": stage_skips,
        "financing_verdicts": out.get("financing_verdicts", []),
        "proxy_values": out.get("proxy_values", []),
        "drafts": out.get("drafts", {}),
    }


def _draft_paths(run_dir: Path, run_log: dict) -> tuple[Path, Path]:
    founder = _latest_trace(run_log, "founder_review") or {}
    drafts = ((founder.get("output") or {}).get("drafts") or {})
    owner = Path(drafts.get("owner_summary") or (run_dir / "draft" / "owner_summary.md"))
    app = Path(drafts.get("application_pack") or (run_dir / "draft" / "application_pack.md"))
    return owner, app


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def review_evidence(run_dir: str | Path) -> dict:
    """Read-only evidence for one run, for the reviewer view."""
    run_dir = Path(run_dir)
    run_log = load_run_log(run_dir)
    savings_traces = _traces(run_log, "savings")
    pre_trace = next(
        (t for t in savings_traces if (t.get("inputs") or {}).get("mode") == "model"),
        savings_traces[0] if savings_traces else {},
    )
    post_trace = savings_traces[-1] if savings_traces else {}
    pre_out = pre_trace.get("output") or {}
    post_out = post_trace.get("output") or {}

    qa_traces = _traces(run_log, "qa_redteam")
    challenges: list[dict] = []
    for trace in qa_traces:
        if (trace.get("inputs") or {}).get("mode") == "challenge":
            challenges.extend(
                c for c in (trace.get("output") or {}).get("challenges") or [] if isinstance(c, dict)
            )
    responses = {
        str(r.get("id")): r
        for r in (post_out.get("responses") or [])
        if isinstance(r, dict)
    }
    challenge_response = []
    for challenge in challenges:
        item = dict(challenge)
        response = responses.get(str(challenge.get("id"))) or {}
        item["response"] = response.get("response") or "No response was recorded."
        item["revision"] = bool(response.get("revision", False))
        challenge_response.append(item)

    flags_by_key: dict[tuple, dict] = {}
    for trace in qa_traces:
        for flag in (trace.get("output") or {}).get("flags") or []:
            if not isinstance(flag, dict):
                continue
            key = (flag.get("type"), (flag.get("evidence") or {}).get("period"))
            flags_by_key[key] = flag

    owner_answers: dict = {}
    answers_path = run_dir / "owner_answers.json"
    if answers_path.is_file():
        try:
            loaded = json.loads(answers_path.read_text(encoding="utf-8"))
            owner_answers = loaded if isinstance(loaded, dict) else {}
        except json.JSONDecodeError:
            owner_answers = {}
    if not owner_answers:
        orchestrator = _latest_trace(run_log, "orchestrator") or {}
        logged_answers = (orchestrator.get("inputs") or {}).get("owner_answers")
        if isinstance(logged_answers, dict):
            owner_answers = dict(logged_answers)

    financing_out = (_latest_trace(run_log, "financing") or {}).get("output") or {}
    financing_options = []
    for opt in financing_out.get("options") or []:
        if not isinstance(opt, dict):
            continue
        eligibility = opt.get("eligibility") or {}
        financing_options.append({
            "option_name": opt.get("option_name"),
            "provider": opt.get("provider"),
            "verdict": opt.get("verdict"),
            "rate_basis": opt.get("rate_basis"),
            "rate_note": opt.get("rate_note"),
            "met": eligibility.get("met") or [],
            "unmet": eligibility.get("unmet") or [],
            "unknown": eligibility.get("unknown") or [],
            "referral_fee_to_us_share": opt.get("referral_fee_to_us_share"),
        })

    lessons_loaded = [
        {
            "agent": trace.get("agent"),
            "lesson_ids": (trace.get("output") or {}).get("lesson_ids_loaded") or [],
        }
        for trace in run_log.get("traces") or []
        if trace.get("lessons_loaded")
    ]

    skipped_stages = [
        {
            "stage": trace.get("agent"),
            "reason": (trace.get("output") or {}).get("reason") or "This stage did not run.",
        }
        for trace in run_log.get("traces") or []
        if trace.get("status") == "skipped"
    ]

    owner_draft, app_draft = _draft_paths(run_dir, run_log)

    return {
        "run_id": run_log.get("run_id"),
        "case": run_log.get("case"),
        "market": run_log.get("market"),
        "status": run_log.get("status"),
        "created_at": run_log.get("created_at"),
        "savings_verdict": post_out.get("verdict") or pre_out.get("verdict") or "",
        "savings_ranges": post_out.get("ranges") or pre_out.get("ranges") or {},
        "savings_reasons": post_out.get("reasons") or pre_out.get("reasons") or [],
        "gate_results": post_out.get("gate_results") or {},
        "pre_revision_gate_results": pre_out.get("gate_results") or {},
        "post_revision_gate_results": post_out.get("gate_results") or {},
        "revision": post_out.get("revision") or {},
        "challenge_response": challenge_response,
        "qa_flags": list(flags_by_key.values()),
        "owner_answers": owner_answers,
        "financing_options": financing_options,
        "lessons_loaded": lessons_loaded,
        "skipped_stages": skipped_stages,
        "drafts": {
            "owner_summary": _read_text(owner_draft),
            "application_pack": _read_text(app_draft),
        },
    }


def print_review(run_dir: str | Path) -> dict:
    summary = review_summary(run_dir)
    print(f"Run: {summary['run_id']}")
    print(f"Status: {summary['status']}")
    print(f"\nOur recommendation: {summary['savings_verdict'] or '- none'}")
    for reason in summary["savings_reasons"] or []:
        print(f"- Reason: {reason}")
    print("\nItems needing a founder decision:")
    for item in summary["escalation_flags"] or ["- none"]:
        print(f"- {item}")
    print("\nData checks still open:")
    for item in summary["open_qa_flags"] or ["- none"]:
        print(f"- {item}")
    print("\nQuestions raised and answers:")
    for item in summary["challenge_response"] or ["- none"]:
        if isinstance(item, dict):
            print(f"- {item.get('message', 'challenge')} -> {item.get('response', 'no response recorded')}")
        else:
            print(f"- {item}")
    print("\nSteps that did not run:")
    for item in summary["stage_skips"] or ["- none"]:
        if isinstance(item, dict):
            print(f"- {item.get('stage', 'stage')}: {item.get('reason', 'not run')}")
        else:
            print(f"- {item}")
    print("\nLoan options:")
    for item in summary["financing_verdicts"] or ["- none"]:
        print(f"- {item}")
    print("\nPlaceholder values:")
    for item in summary["proxy_values"] or ["- none"]:
        print(f"- {item}")
    return summary


def approve_run(
    run_dir: str | Path,
    export_pdf: bool = False,
    *,
    reviewer: str = "",
    corrections_path: str | Path | None = None,
) -> dict:
    run_dir = Path(run_dir)
    run_log = load_run_log(run_dir)
    if run_log.get("status") != "pending_review":
        raise ValueError(f"Run is not pending review: {run_log.get('status')}")

    owner_draft, app_draft = _draft_paths(run_dir, run_log)
    if not owner_draft.is_file() or not app_draft.is_file():
        raise FileNotFoundError("Draft files are missing; cannot approve.")

    owner_final = run_dir / "owner_summary.md"
    app_final = run_dir / "application_pack.md"
    shutil.copyfile(owner_draft, owner_final)
    shutil.copyfile(app_draft, app_final)

    pdf_path = None
    if export_pdf:
        pdf_path = run_dir / "owner_summary.pdf"
        _export_pdf(owner_final, pdf_path)

    decided_at = _now_iso()
    run_log["status"] = "approved"
    _write_status_atomic(run_dir, {
        "status": "ready",
        "current_agent": "founder_review",
        "message": "Your results are ready.",
    })
    run_log.setdefault("review", {})
    run_log["review"].update({
        "decision": "approved",
        "decided_at": decided_at,
        "reviewer": reviewer or None,
        "final_owner_summary": str(owner_final),
        "final_application_pack": str(app_final),
        "owner_summary_pdf": str(pdf_path) if pdf_path else None,
    })
    run_log["traces"].append({
        "agent": "founder_review",
        "status": "approved",
        "started_at": decided_at,
        "finished_at": decided_at,
        "inputs": {"action": "approve", "reviewer": reviewer},
        "tool_calls": [],
        "llm_calls": [],
        "output": {"verdict": "approved", "final_owner_summary": str(owner_final), "final_application_pack": str(app_final)},
        "prompt_file": None,
        "lessons_loaded": False,
    })

    if reviewer:
        row = append_correction({
            "run": run_log.get("run_id", run_dir.name),
            "agent": "founder_review",
            "field": "decision",
            "before": "pending_review",
            "after": "approved",
            "reason": "approved",
            "date": date.today().isoformat(),
        }, Path(corrections_path) if corrections_path else CORRECTIONS_CSV)
        row["reviewer"] = reviewer
        row["decided_at"] = decided_at
        run_log.setdefault("corrections", []).append(row)

    save_run_log(run_dir, run_log)
    return run_log["review"]


def reject_run(
    run_dir: str | Path,
    reason: str,
    *,
    reviewer: str = "",
    corrections_path: str | Path | None = None,
) -> dict:
    run_dir = Path(run_dir)
    if not reason or not str(reason).strip():
        raise ValueError("Reject reason is required")
    run_log = load_run_log(run_dir)
    if run_log.get("status") not in ("pending_review", "blocked"):
        raise ValueError(f"Run cannot be rejected from status: {run_log.get('status')}")

    decided_at = _now_iso()
    run_log["status"] = "rejected"
    _write_status_atomic(run_dir, {
        "status": "rejected",
        "current_agent": "founder_review",
        "message": "A reviewer could not approve this result.",
        "reason": reason,
    })
    run_log.setdefault("review", {})
    run_log["review"].update({
        "decision": "rejected",
        "reason": reason,
        "decided_at": decided_at,
        "reviewer": reviewer or None,
    })
    run_log["traces"].append({
        "agent": "founder_review",
        "status": "rejected",
        "started_at": decided_at,
        "finished_at": decided_at,
        "inputs": {"action": "reject", "reason": reason, "reviewer": reviewer},
        "tool_calls": [],
        "llm_calls": [],
        "output": {"verdict": "rejected", "reason": reason},
        "prompt_file": None,
        "lessons_loaded": False,
    })

    if reviewer:
        row = append_correction({
            "run": run_log.get("run_id", run_dir.name),
            "agent": "founder_review",
            "field": "decision",
            "before": "pending_review",
            "after": "rejected",
            "reason": reason,
            "date": date.today().isoformat(),
        }, Path(corrections_path) if corrections_path else CORRECTIONS_CSV)
        row["reviewer"] = reviewer
        row["decided_at"] = decided_at
        run_log.setdefault("corrections", []).append(row)

    save_run_log(run_dir, run_log)
    return run_log["review"]


def _numeric_tokens(text: str) -> list[str]:
    return _NUMBER_RE.findall(text or "")


def _validate_edit_text(before: str, after: str) -> None:
    """Free-text wording only: no new numbers, no untraceable numbers, no banned words."""
    from reporting import find_untraceable_numbers, validate_forbidden_words

    before_tokens = _numeric_tokens(before)
    remaining = after or ""
    for token in before_tokens:
        remaining = remaining.replace(token, " ", 1)
    new_tokens = _numeric_tokens(remaining)
    if new_tokens:
        raise ValueError(
            "Edits may change wording only; numbers cannot be added or changed: "
            + ", ".join(new_tokens)
        )
    offenders = find_untraceable_numbers(remaining)
    if offenders:
        raise ValueError(
            "Edit contains numbers not produced by the run's tools: " + ", ".join(offenders)
        )
    banned = validate_forbidden_words(after or "")
    if banned:
        raise ValueError("Edit contains banned wording: " + "; ".join(banned))


def edit_run_field(
    run_dir: str | Path,
    *,
    agent: str,
    field: str,
    before: str,
    after: str,
    reason: str,
    reviewer: str = "",
    corrections_path: str | Path | None = None,
) -> dict:
    run_dir = Path(run_dir)
    run_log = load_run_log(run_dir)
    if not all(str(x).strip() for x in (agent, field, reason)):
        raise ValueError("agent, field, and reason are required")

    # Apply edit to draft/final text files when field points to a known doc.
    target = None
    if field in ("owner_summary", "owner_summary_draft"):
        target = _draft_paths(run_dir, run_log)[0]
    elif field in ("application_pack", "application_pack_draft"):
        target = _draft_paths(run_dir, run_log)[1]

    updated_text = None
    if target and target.is_file() and before != "":
        text = target.read_text(encoding="utf-8")
        if before not in text:
            raise ValueError(f"before text not found in {target}")
        _validate_edit_text(before, after)
        updated_text = text.replace(before, after, 1)

    decided_at = _now_iso()
    row = append_correction({
        "run": run_log.get("run_id", run_dir.name),
        "agent": agent,
        "field": field,
        "before": before,
        "after": after,
        "reason": reason,
        "date": date.today().isoformat(),
    }, Path(corrections_path) if corrections_path else CORRECTIONS_CSV)
    row["reviewer"] = reviewer
    row["decided_at"] = decided_at

    if target and updated_text is not None:
        target.write_text(updated_text, encoding="utf-8")

    run_log.setdefault("corrections", []).append(row)
    save_run_log(run_dir, run_log)
    return row


def _export_pdf(md_path: Path, pdf_path: Path) -> None:
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("reportlab is required for PDF export") from exc

    text = md_path.read_text(encoding="utf-8")
    c = canvas.Canvas(str(pdf_path), pagesize=A4)
    width, height = A4
    y = height - 40
    for line in text.splitlines():
        if y < 40:
            c.showPage()
            y = height - 40
        c.drawString(40, y, line[:120])
        y -= 14
    c.save()
