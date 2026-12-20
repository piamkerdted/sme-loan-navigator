"""Founder review actions for pending runs.

No business logic lives in run.py; this module performs deterministic review,
approval, rejection, and correction logging.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

from lessons_store import append_correction

ROOT = Path(__file__).resolve().parent
CORRECTIONS_CSV = ROOT / "corrections.csv"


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


def _latest_trace(run_log: dict, agent: str) -> dict | None:
    for trace in reversed(run_log.get("traces") or []):
        if trace.get("agent") == agent:
            return trace
    return None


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


def print_review(run_dir: str | Path) -> dict:
    summary = review_summary(run_dir)
    print(f"Run: {summary['run_id']}")
    print(f"Status: {summary['status']}")
    print(f"\nSavings verdict: {summary['savings_verdict'] or '- none'}")
    for reason in summary["savings_reasons"] or []:
        print(f"- Reason: {reason}")
    print("\nEscalation flags:")
    for item in summary["escalation_flags"] or ["- none"]:
        print(f"- {item}")
    print("\nQA flags still open:")
    for item in summary["open_qa_flags"] or ["- none"]:
        print(f"- {item}")
    print("\nChallenge / response:")
    for item in summary["challenge_response"] or ["- none"]:
        if isinstance(item, dict):
            print(f"- {item.get('message', 'challenge')} -> {item.get('response', 'no response recorded')}")
        else:
            print(f"- {item}")
    print("\nSkipped stages:")
    for item in summary["stage_skips"] or ["- none"]:
        if isinstance(item, dict):
            print(f"- {item.get('stage', 'stage')}: {item.get('reason', 'not run')}")
        else:
            print(f"- {item}")
    print("\nFinancing verdicts:")
    for item in summary["financing_verdicts"] or ["- none"]:
        print(f"- {item}")
    print("\nProxy values:")
    for item in summary["proxy_values"] or ["- none"]:
        print(f"- {item}")
    return summary


def _draft_paths(run_dir: Path, run_log: dict) -> tuple[Path, Path]:
    founder = _latest_trace(run_log, "founder_review") or {}
    drafts = ((founder.get("output") or {}).get("drafts") or {})
    owner = Path(drafts.get("owner_summary") or (run_dir / "draft" / "owner_summary.md"))
    app = Path(drafts.get("application_pack") or (run_dir / "draft" / "application_pack.md"))
    return owner, app


def approve_run(run_dir: str | Path, export_pdf: bool = False) -> dict:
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

    run_log["status"] = "approved"
    (run_dir / "status.json").write_text(json.dumps({"status": "ready", "current_agent": "founder_review", "message": "Your results are ready."}, indent=2) + "\n", encoding="utf-8")
    run_log.setdefault("review", {})
    run_log["review"].update({
        "decision": "approved",
        "decided_at": date.today().isoformat(),
        "final_owner_summary": str(owner_final),
        "final_application_pack": str(app_final),
        "owner_summary_pdf": str(pdf_path) if pdf_path else None,
    })
    run_log["traces"].append({
        "agent": "founder_review",
        "status": "approved",
        "started_at": date.today().isoformat(),
        "finished_at": date.today().isoformat(),
        "inputs": {"action": "approve"},
        "tool_calls": [],
        "llm_calls": [],
        "output": {"verdict": "approved", "final_owner_summary": str(owner_final), "final_application_pack": str(app_final)},
        "prompt_file": None,
        "lessons_loaded": False,
    })
    save_run_log(run_dir, run_log)
    return run_log["review"]


def reject_run(run_dir: str | Path, reason: str) -> dict:
    run_dir = Path(run_dir)
    if not reason or not str(reason).strip():
        raise ValueError("Reject reason is required")
    run_log = load_run_log(run_dir)
    if run_log.get("status") not in ("pending_review", "blocked"):
        raise ValueError(f"Run cannot be rejected from status: {run_log.get('status')}")
    run_log["status"] = "rejected"
    (run_dir / "status.json").write_text(json.dumps({"status": "rejected", "current_agent": "founder_review", "message": "A reviewer could not approve this result.", "reason": reason}, indent=2) + "\n", encoding="utf-8")
    run_log.setdefault("review", {})
    run_log["review"].update({
        "decision": "rejected",
        "reason": reason,
        "decided_at": date.today().isoformat(),
    })
    run_log["traces"].append({
        "agent": "founder_review",
        "status": "rejected",
        "started_at": date.today().isoformat(),
        "finished_at": date.today().isoformat(),
        "inputs": {"action": "reject", "reason": reason},
        "tool_calls": [],
        "llm_calls": [],
        "output": {"verdict": "rejected", "reason": reason},
        "prompt_file": None,
        "lessons_loaded": False,
    })
    save_run_log(run_dir, run_log)
    return run_log["review"]


def edit_run_field(run_dir: str | Path, *, agent: str, field: str, before: str, after: str, reason: str) -> dict:
    run_dir = Path(run_dir)
    run_log = load_run_log(run_dir)
    if not all(str(x).strip() for x in (agent, field, reason)):
        raise ValueError("agent, field, and reason are required")
    row = append_correction({
        "run": run_log.get("run_id", run_dir.name),
        "agent": agent,
        "field": field,
        "before": before,
        "after": after,
        "reason": reason,
        "date": date.today().isoformat(),
    }, CORRECTIONS_CSV)

    # Apply edit to draft/final text files when field points to a known doc.
    target = None
    if field in ("owner_summary", "owner_summary_draft"):
        target = _draft_paths(run_dir, run_log)[0]
    elif field in ("application_pack", "application_pack_draft"):
        target = _draft_paths(run_dir, run_log)[1]
    if target and target.is_file() and before != "":
        text = target.read_text(encoding="utf-8")
        if before not in text:
            raise ValueError(f"before text not found in {target}")
        target.write_text(text.replace(before, after, 1), encoding="utf-8")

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
