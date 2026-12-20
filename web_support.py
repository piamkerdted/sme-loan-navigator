"""Helper functions for the local Streamlit app.

No business logic/calculations. App.py renders UI; this module handles
validation, safe file handling, status mapping, and display sanitization.
"""

from __future__ import annotations

import calendar
import json
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable

import yaml

from agents.base import missing_llm_config as _missing_llm_config
from plain_language import financing_verdict_text, proxy_rate_note

ROOT = Path(__file__).resolve().parent
CONFIG_DIR = ROOT / "config"
RUNS_DIR = ROOT / "runs"
TMP_UPLOAD_ROOT = ROOT / ".tmp_uploads"

ALLOWED_BILL_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB per file
MAX_TOTAL_UPLOAD_BYTES = 50 * 1024 * 1024

AGENT_STEPS = [
    ("intake", "Intake"),
    ("qa_redteam:qa", "QA"),
    ("savings", "Savings"),
    ("qa_redteam:challenge", "Red-team review"),
    ("financing", "Financing"),
    ("reporter", "Reporter"),
]

BANNED_WORDS = ("approved", "guaranteed")


def env_mock_llm() -> bool:
    return str(os.environ.get("APP_MOCK_LLM", "")).strip() == "1"


def missing_llm_config() -> list[str]:
    """Names of required LLM env vars missing when mock mode is off."""
    return _missing_llm_config(os.environ)


def list_markets(config_dir: Path | None = None) -> list[str]:
    config_dir = Path(config_dir) if config_dir else CONFIG_DIR
    markets = []
    for path in sorted(config_dir.glob("*.yaml")):
        if path.name == "gates.yaml":
            continue
        markets.append(path.stem)
    return markets


def config_validation_errors(config_dir: Path | None = None) -> dict[str, list[str]]:
    from config_validator import validate_data

    config_dir = Path(config_dir) if config_dir else CONFIG_DIR
    gates_path = config_dir / "gates.yaml"
    errors: dict[str, list[str]] = {}
    for path in sorted(config_dir.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        file_errors = validate_data(data, gates_path=gates_path)
        if file_errors:
            errors[path.name] = file_errors
    return errors


def safe_filename(name: str) -> str:
    name = Path(name or "upload").name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return name or "upload"


def validate_upload(filename: str, size_bytes: int) -> str | None:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_BILL_EXTENSIONS:
        return "Only PDF, PNG, or JPG files are allowed."
    if size_bytes > MAX_UPLOAD_BYTES:
        return "This file is too large. Please upload a smaller file."
    return None


def create_temp_case(owner_info: dict, uploads: list[dict[str, Any]], tmp_root: Path | None = None) -> Path:
    tmp_root = Path(tmp_root) if tmp_root else TMP_UPLOAD_ROOT
    tmp_root.mkdir(parents=True, exist_ok=True)
    case_dir = tmp_root / f"case_{uuid.uuid4().hex}"
    bills_dir = case_dir / "bills"
    bills_dir.mkdir(parents=True, exist_ok=False)

    total = 0
    for upload in uploads:
        data = upload.get("data", b"")
        total += len(data)
        if total > MAX_TOTAL_UPLOAD_BYTES:
            shutil.rmtree(case_dir, ignore_errors=True)
            raise ValueError("Total upload size is too large. Please upload fewer or smaller files.")
        name = safe_filename(str(upload.get("name", "bill.pdf")))
        (bills_dir / name).write_bytes(data)

    owner = dict(owner_info or {})
    owner.setdefault("synthetic", False)
    (case_dir / "owner_info.yaml").write_text(
        yaml.safe_dump(owner, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return case_dir


def cleanup_temp_case(case_dir: str | Path | None, allowed_root: Path | None = None) -> None:
    if not case_dir:
        return
    path = Path(case_dir)
    roots = [TMP_UPLOAD_ROOT.resolve()]
    if allowed_root is not None:
        roots.append(Path(allowed_root).resolve())
    try:
        resolved = path.resolve()
    except Exception:
        return
    if not any((resolved == root or root in resolved.parents) for root in roots):
        return
    # Safety: only delete case_* folders.
    if not resolved.name.startswith("case_"):
        return
    shutil.rmtree(resolved, ignore_errors=True)


def read_json(path: str | Path) -> dict:
    p = Path(path)
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_json(path: str | Path, payload: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def read_status(run_dir: str | Path) -> dict:
    return read_json(Path(run_dir) / "status.json")


def read_run_log(run_dir: str | Path) -> dict:
    return read_json(Path(run_dir) / "run_log.json")


def final_pack_paths(run_dir: str | Path) -> dict[str, Path | None]:
    run_dir = Path(run_dir)
    owner = run_dir / "owner_summary.md"
    app = run_dir / "application_pack.md"
    pdf = run_dir / "owner_summary.pdf"
    return {
        "owner_summary": owner if owner.is_file() else None,
        "application_pack": app if app.is_file() else None,
        "owner_summary_pdf": pdf if pdf.is_file() else None,
    }


def draft_pack_paths(run_dir: str | Path) -> dict[str, Path | None]:
    run_dir = Path(run_dir)
    owner = run_dir / "draft" / "owner_summary.md"
    app = run_dir / "draft" / "application_pack.md"
    return {
        "owner_summary": owner if owner.is_file() else None,
        "application_pack": app if app.is_file() else None,
    }


def load_owner_questions(run_dir: str | Path) -> list[dict]:
    """Return only what the owner form may show: an id and the plain question.

    Evidence, file names, flag types and tool names are deliberately dropped
    here so they can never reach the owner screen.
    """
    data = read_json(Path(run_dir) / "owner_questions.json")
    questions = data.get("questions") or []
    out = []
    for i, q in enumerate(questions):
        if not isinstance(q, dict):
            continue
        text = q.get("text") or q.get("question") or q.get("message") or "Please provide more details."
        out.append({
            "id": str(q.get("id") or f"q{i}"),
            "question": str(text),
        })
    return out


def _month_label(period: str) -> str:
    text = str(period or "").strip()
    match = re.fullmatch(r"\d{4}-(\d{1,2})", text)
    if match:
        try:
            return calendar.month_name[int(match.group(1))]
        except (ValueError, IndexError):
            pass
    return text or "that month"


def owner_notes(run_dir: str | Path) -> list[str]:
    """Plain-language notes for the owner, built from logged tool output."""
    data = read_json(Path(run_dir) / "owner_questions.json")
    notes = []
    for period in data.get("duplicate_periods") or []:
        notes.append(f"We used one bill for {_month_label(period)} and ignored a repeated copy.")
    return notes


def save_owner_answers(run_dir: str | Path, answers: dict[str, Any]) -> Path:
    path = Path(run_dir) / "owner_answers.json"
    existing = read_json(path)
    existing.update({k: v for k, v in (answers or {}).items() if str(v).strip() != ""})
    write_json(path, existing)
    return path


def load_owner_answers(run_dir: str | Path) -> dict:
    return read_json(Path(run_dir) / "owner_answers.json")


def make_progress_callback(run_dir: str | Path) -> Callable[[str, str], None]:
    run_dir = Path(run_dir)

    def _cb(agent: str, state: str) -> None:
        status = read_status(run_dir)
        status.setdefault("status", "processing")
        status["current_agent"] = agent
        if state == "running":
            status["message"] = f"Working on: {_agent_label(agent)}."
        elif state == "done":
            status["message"] = f"Finished: {_agent_label(agent)}."
        elif state == "waiting":
            status["message"] = f"Waiting: {_agent_label(agent)}."
        write_json(run_dir / "status.json", status)

    return _cb


def _agent_label(agent: str) -> str:
    labels = {
        "intake": "Intake",
        "qa_redteam:qa": "Quality checks",
        "qa_redteam:challenge": "Red-team review",
        "savings": "Savings estimate",
        "financing": "Financing options",
        "reporter": "Report draft",
        "founder_review": "Founder review",
        "orchestrator": "Run setup",
    }
    return labels.get(agent, agent.replace("_", " "))


def status_screen(status: str) -> str:
    mapping = {
        "processing": "processing",
        "needs_input": "needs_input",
        "blocked": "blocked",
        "pending_review": "pending_review",
        "rejected": "rejected",
        "ready": "ready",
        "approved": "ready",
        "failed": "error",
        "error": "error",
    }
    return mapping.get((status or "").strip().lower(), "error")


def sanitize_display_text(text: str, allowed_quoted_names: list[str] | None = None) -> str:
    """Remove banned words except inside quoted lender product names."""
    if not text:
        return ""
    allowed_quoted_names = allowed_quoted_names or []
    placeholders: dict[str, str] = {}

    def protect(match: re.Match) -> str:
        span = match.group(0)
        inner = span[1:-1]
        low = inner.lower()
        if any(name.lower() == low for name in allowed_quoted_names) or any(w in low for w in BANNED_WORDS):
            key = f"__QUOTED_{len(placeholders)}__"
            placeholders[key] = span
            return key
        return span

    cleaned = re.sub(r"[\"'“”][^\"'“”]*[\"'“”]", protect, str(text))
    for word in BANNED_WORDS:
        cleaned = re.sub(rf"\b{word}\b", "[reviewed]" if word == "approved" else "[not promised]", cleaned, flags=re.IGNORECASE)
    for key, value in placeholders.items():
        cleaned = cleaned.replace(key, value)
    return cleaned


def contains_banned_word(text: str, allowed_quoted_names: list[str] | None = None) -> bool:
    cleaned = sanitize_display_text(text, allowed_quoted_names=allowed_quoted_names)
    lower = cleaned.lower()
    return any(re.search(rf"\b{w}\b", lower) for w in BANNED_WORDS)


def friendly_error_message(_: Exception | str | None = None) -> str:
    return (
        "Something went wrong while preparing your results. "
        "Please try again. If it keeps happening, contact support with the run reference."
    )


def load_financing_table(run_dir: str | Path) -> list[dict[str, Any]]:
    log = read_run_log(run_dir)
    traces = log.get("traces") or []
    for trace in reversed(traces):
        if trace.get("agent") != "financing":
            continue
        out = trace.get("output") or {}
        if out.get("skipped"):
            return []
        rows = []
        for opt in out.get("options") or []:
            if not isinstance(opt, dict):
                continue
            scenarios = opt.get("scenarios") or {}
            base = scenarios.get("base") or {}
            low = scenarios.get("low") or {}
            high = scenarios.get("high") or {}
            total_range = ""
            vals = [v for v in [low.get("total_cost_to_sme"), base.get("total_cost_to_sme"), high.get("total_cost_to_sme")] if isinstance(v, (int, float))]
            if vals:
                total_range = f"{min(vals):,.0f} to {max(vals):,.0f}"
            unknown = ((opt.get("eligibility") or {}).get("unknown") or [])
            still = "Yes, some lender criteria" if unknown else "None"
            rows.append({
                "Loan option": opt.get("option_name", ""),
                "Kind of loan": opt.get("type", ""),
                "Estimated total cost (low to high)": total_range,
                "Our view": financing_verdict_text(opt.get("verdict", "")),
                "Interest rate": proxy_rate_note(opt.get("rate_basis")) or "From the lender option",
                "Still to confirm with the lender": still,
            })
        return rows
    return []


def savings_verdict(run_dir: str | Path) -> str:
    log = read_run_log(run_dir)
    for trace in reversed(log.get("traces") or []):
        if trace.get("agent") == "savings":
            return str(((trace.get("output") or {}).get("verdict") or "")).strip().lower()
    return ""


def review_details(run_dir: str | Path) -> dict[str, Any]:
    """Plain-language review details for the progress and result screens."""
    log = read_run_log(run_dir)
    traces = log.get("traces") or []
    founder = next((t for t in reversed(traces) if t.get("agent") == "founder_review"), {})
    out = founder.get("output") or {}

    stage_skips = out.get("stage_skips")
    if stage_skips is None:
        stage_skips = [
            {
                "stage": t.get("agent"),
                "reason": (t.get("output") or {}).get("reason") or "This stage did not run.",
            }
            for t in traces if t.get("status") == "skipped"
        ]

    financing_rows = []
    financing = next((t for t in reversed(traces) if t.get("agent") == "financing"), {})
    fin_out = financing.get("output") or {}
    skipped_stages = {
        str(item.get("stage"))
        for item in stage_skips or []
        if isinstance(item, dict)
    }
    if fin_out.get("skipped") and "financing" not in skipped_stages:
        stage_skips = list(stage_skips) + [{
            "stage": "financing",
            "reason": fin_out.get("reason") or "Financing did not run.",
        }]
    for opt in fin_out.get("options") or []:
        if isinstance(opt, dict):
            financing_rows.append({
                "option": str(opt.get("option_name") or "option"),
                "verdict": str(opt.get("verdict") or "uncertain"),
                "rate_basis": str(opt.get("rate_basis") or ""),
            })

    return {
        "verdict": str(out.get("savings_verdict") or savings_verdict(run_dir) or ""),
        "reasons": list(out.get("savings_reasons") or []),
        "challenge_response": list(out.get("challenge_response") or []),
        "stage_skips": list(stage_skips or []),
        "financing_verdicts": financing_rows,
    }


def is_synthetic_case(case_dir: str | Path) -> bool:
    owner = Path(case_dir) / "owner_info.yaml"
    if not owner.is_file():
        return False
    try:
        data = yaml.safe_load(owner.read_text(encoding="utf-8")) or {}
    except Exception:
        return False
    return bool(data.get("synthetic"))
