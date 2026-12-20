"""Shared building blocks for the agent architecture.

Holds the typed models (tagged figures, per-agent traces, the run log), the
single LLM entry point with a free mock mode, prompt/lesson loading, and the
tool-call plumbing. No agent logic lives here.
"""

from __future__ import annotations

import copy
import json
import math
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from tools import TOOL_REGISTRY

ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = ROOT / "prompts"
LESSONS_DIR = ROOT / "lessons"
ENV_PATH = ROOT / ".env"


class Tag(str, Enum):
    MEASURED = "measured"
    ESTIMATED = "estimated"
    ASSUMED = "assumed"


class StepStatus(str, Enum):
    OK = "ok"
    BLOCKED = "blocked"
    FAILED = "failed"


class FigureTraceError(ValueError):
    """Raised when an agent output contains a number no tool/bill produced."""


@dataclass
class TaggedFigure:
    """A single number with its unit, evidence tag and source link."""

    value: float
    unit: str
    tag: Tag
    source_file: str
    source_page: int | None = None


@dataclass
class AgentTrace:
    """One entry in run_log.json describing what an agent did."""

    agent: str
    status: str
    started_at: str
    finished_at: str
    inputs: dict = field(default_factory=dict)
    tool_calls: list = field(default_factory=list)
    output: dict = field(default_factory=dict)
    prompt_file: str | None = None
    lessons_loaded: bool = False
    llm_calls: list = field(default_factory=list)


@dataclass
class RunLog:
    run_id: str
    case: str
    market: str
    created_at: str
    mock_llm: bool
    status: str
    gates: dict = field(default_factory=dict)
    traces: list = field(default_factory=list)
    llm_calls: list = field(default_factory=list)
    synthetic: bool = False

    def to_dict(self):
        return _jsonable(self)


@dataclass
class RunContext:
    """Everything an agent needs about the current run."""

    case_dir: Path
    market: str
    mock_llm: bool
    run_dir: Path
    gates: dict


# --- mock LLM fixtures -----------------------------------------------------
# One canned response per agent. They intentionally contain no business numbers
# and declare which tools the agent would call. Tests use these for free.
MOCK_FIXTURES = {
    "intake": {
        "tool_calls": [],
        "output": {
            "bill_files": [],
            "owner_info": {},
            "bill_records": [],
            "monthly_summary": {},
            "completeness": {},
            "figures": [],
            "notes": "mock fixture",
        },
    },
    "qa_redteam": {
        "tool_calls": [],
        "output": {
            "flags": [],
            "owner_questions": [],
            "blocked": False,
            "owner_questions_path": "",
            "escalated_to_founder": False,
            "notes": "mock fixture",
        },
    },
    "savings": {
        # In mock mode the agent calls sizing and pv_model itself using the
        # deterministic rule below; the fixture supplies no numbers.
        "tool_calls": [],
        "output": {
            "ranges": {},
            "figures": [],
            "assumptions": [],
            "verdict": "",
            "notes": "mock fixture",
        },
    },
    "financing": {
        # compare_loans is called directly from the config catalogue in mock mode.
        "tool_calls": [],
        "output": {
            "options": [],
            "verdicts": {},
            "figures": [],
            "notes": "mock fixture",
        },
    },
    "reporter": {
        "tool_calls": [],
        "output": {
            "pack_path": "",
            "text": "mock fixture",
            "notes": "mock fixture",
        },
    },
    "orchestrator": {"tool_calls": [], "output": {}},
}


def now():
    return datetime.now().isoformat(timespec="seconds")


def _jsonable(obj):
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, Path):
        return str(obj)
    if is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _jsonable(getattr(obj, f.name)) for f in fields(obj)}
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return obj


def load_env(path: Path | None = None, *, override: bool = False) -> None:
    """Load .env into os.environ once via python-dotenv.

    ``override=False`` preserves values already set in the process/command line.
    """
    env_path = Path(path) if path is not None else ENV_PATH
    load_dotenv(dotenv_path=env_path, override=override)


def missing_llm_config(environ: dict[str, str] | os._Environ[str] | None = None) -> list[str]:
    env = os.environ if environ is None else environ
    required = ("LLM_MODEL", "LLM_API_KEY")
    return [name for name in required if not str(env.get(name, "")).strip()]


def _load_llm_config(environ: dict[str, str] | os._Environ[str] | None = None) -> dict[str, str]:
    env = os.environ if environ is None else environ
    missing = missing_llm_config(env)
    if missing:
        raise ValueError(
            "Missing required LLM config in .env: " + ", ".join(missing)
        )
    return {
        "model": str(env.get("LLM_MODEL", "")).strip(),
        "api_key": str(env.get("LLM_API_KEY", "")).strip(),
        "base_url": str(env.get("LLM_BASE_URL", "https://api.openai.com/v1")).strip().rstrip("/"),
    }


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _collect_numbers(obj: Any, path: str = "$", out: list[tuple[str, float]] | None = None) -> list[tuple[str, float]]:
    if out is None:
        out = []
    if _is_number(obj):
        out.append((path, float(obj)))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _collect_numbers(v, f"{path}.{k}", out)
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _collect_numbers(v, f"{path}[{i}]", out)
    return out


def _numbers_match(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6)


def _allowed_numbers_from_tool_calls(tool_calls: list[dict]) -> list[float]:
    allowed: list[float] = []
    for call in tool_calls or []:
        result = call.get("result")
        if result is not None:
            allowed.extend(v for _, v in _collect_numbers(result))
        # args are not evidence by themselves, except they may include bill-extracted ids; ignore numbers there.
    return allowed


def _allowed_numbers_from_bill_evidence(bill_evidence: list[dict] | None) -> list[float]:
    allowed: list[float] = []
    for record in bill_evidence or []:
        for _, value in _collect_numbers(record):
            allowed.append(value)
    return allowed


def validate_output_numbers(output: Any, *, tool_calls: list[dict], bill_evidence: list[dict] | None = None) -> list[str]:
    """Return offending paths for numbers not traceable to tools or bill evidence."""
    allowed = _allowed_numbers_from_tool_calls(tool_calls) + _allowed_numbers_from_bill_evidence(bill_evidence)
    offenders = []
    for path, value in _collect_numbers(output):
        # ignore common non-business counters? keep strict except page/index-like fields are still bill/tool sourced.
        if not any(_numbers_match(value, a) for a in allowed):
            offenders.append(f"{path}={value}")
    return offenders


def _extract_json_object(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("LLM returned empty response")
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("LLM response was not valid JSON object")


def _normalize_usage(raw: dict | None) -> dict:
    raw = raw or {}
    prompt = raw.get("prompt_tokens")
    completion = raw.get("completion_tokens")
    total = raw.get("total_tokens")
    if total is None and prompt is not None and completion is not None:
        try:
            total = int(prompt) + int(completion)
        except Exception:
            total = None
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
    }


def _extract_cost(raw: dict) -> tuple[float | None, str]:
    # Only use provider-reported cost. Never invent pricing.
    for key in ("cost", "total_cost", "usd_cost"):
        value = raw.get(key)
        if _is_number(value):
            return float(value), f"provider_reported:{key}"
    usage = raw.get("usage") if isinstance(raw.get("usage"), dict) else {}
    for key in ("cost", "total_cost"):
        value = usage.get(key)
        if _is_number(value):
            return float(value), f"provider_reported:usage.{key}"
    return None, "unavailable"


def _build_user_content(prompt: str, attachments: list[dict] | None) -> list[dict]:
    content: list[dict] = [{"type": "text", "text": prompt}]
    for att in attachments or []:
        path = Path(att["path"])
        data = path.read_bytes()
        mime = att.get("mime_type") or "application/octet-stream"
        if mime == "application/pdf" or path.suffix.lower() == ".pdf":
            # OpenAI-compatible file input shape; providers that don't support this will fail clearly.
            import base64

            b64 = base64.b64encode(data).decode("ascii")
            content.append({
                "type": "input_file",
                "filename": path.name,
                "file_data": f"data:{mime};base64,{b64}",
            })
        elif mime.startswith("image/") or path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            import base64

            b64 = base64.b64encode(data).decode("ascii")
            content.append({
                "type": "input_image",
                "image_url": f"data:{mime};base64,{b64}",
            })
        else:
            # Fallback: include name only; extraction should rely on supported attachments.
            content.append({"type": "text", "text": f"[Unsupported attachment type: {path.name}]"})
    return content


def _call_big_pickle(config: dict[str, str], prompt: str, attachments: list[dict] | None, timeout: int = 120) -> dict:
    url = config["base_url"] + "/chat/completions"
    body = {
        "model": config["model"],
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": "Return only a valid JSON object. No markdown fences.",
            },
            {"role": "user", "content": _build_user_content(prompt, attachments)},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config['api_key']}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    choices = raw.get("choices") or []
    message = (choices[0].get("message") if choices else {}) or {}
    content = message.get("content", "")
    if isinstance(content, list):
        # normalize structured content blocks
        text_parts = []
        for part in content:
            if isinstance(part, dict) and part.get("type") in ("text", "output_text"):
                text_parts.append(part.get("text", ""))
        content = "\n".join(text_parts)
    parsed = _extract_json_object(content if isinstance(content, str) else str(content))
    usage = _normalize_usage(raw.get("usage") if isinstance(raw.get("usage"), dict) else None)
    cost, cost_source = _extract_cost(raw if isinstance(raw, dict) else {})
    return {"parsed": parsed, "usage": usage, "cost": cost, "cost_source": cost_source, "raw_usage": raw.get("usage")}


def call_llm(agent, prompt, *, mock_llm, fixtures=None, attachments=None, run_log: RunLog | None = None, max_retries: int = 3):
    """The one LLM entry point.

    When ``mock_llm`` is True, returns the canned fixture for the agent so no
    network call is made and tests cost nothing. Otherwise calls Big Pickle
    using .env-only config.
    """
    if mock_llm:
        table = MOCK_FIXTURES if fixtures is None else fixtures
        result = copy.deepcopy(table[agent])
        usage = _normalize_usage(None)
        record = {
            "agent": agent,
            "model": "mock",
            "started_at": now(),
            "finished_at": now(),
            "attempts": 0,
            "status": "mock",
            "mock": True,
            "attachments": [str((a or {}).get("path", "")) for a in (attachments or [])],
            **usage,
            "cost": None,
            "cost_source": "mock",
        }
        if run_log is not None:
            run_log.llm_calls.append(record)
        result["_llm_call"] = record
        return result

    config = _load_llm_config()
    last_error = None
    for attempt in range(1, max_retries + 1):
        started = now()
        try:
            response = _call_big_pickle(config, prompt, attachments)
            record = {
                "agent": agent,
                "model": config["model"],
                "started_at": started,
                "finished_at": now(),
                "attempts": attempt,
                "status": "ok",
                "mock": False,
                "attachments": [str((a or {}).get("path", "")) for a in (attachments or [])],
                **response["usage"],
                "cost": response["cost"],
                "cost_source": response["cost_source"],
            }
            if run_log is not None:
                run_log.llm_calls.append(record)
            parsed = response["parsed"]
            if not isinstance(parsed, dict):
                raise ValueError("LLM response JSON must be an object")
            parsed.setdefault("tool_calls", [])
            parsed.setdefault("output", {})
            parsed["_llm_call"] = record
            return parsed
        except Exception as exc:  # noqa: BLE001 - we log and retry/fail clearly
            last_error = exc
            usage = _normalize_usage(None)
            record = {
                "agent": agent,
                "model": config["model"],
                "started_at": started,
                "finished_at": now(),
                "attempts": attempt,
                "status": "error",
                "mock": False,
                "attachments": [str((a or {}).get("path", "")) for a in (attachments or [])],
                **usage,
                "cost": None,
                "cost_source": "unavailable",
                "error": str(exc),
            }
            # log each failed attempt for auditability
            if run_log is not None:
                run_log.llm_calls.append(record)
            if attempt >= max_retries:
                break
            time.sleep(min(2 ** (attempt - 1), 4))
    raise RuntimeError(f"call_llm failed for agent '{agent}' after {max_retries} attempts: {last_error}")


def load_prompt(agent):
    """Return (prompt_text, lessons_loaded, lesson_ids_loaded) for an agent.

    The base prompt is prompts/<agent>.md. Only approved lessons from
    lessons/<agent>.md are appended, capped at 10.
    """
    prompt_path = PROMPTS_DIR / f"{agent}.md"
    if not prompt_path.is_file():
        raise FileNotFoundError(f"prompt not found: {prompt_path}")
    parts = [prompt_path.read_text(encoding="utf-8").strip()]

    lesson_ids: list[str] = []
    lesson_text = ""
    try:
        from lessons_store import load_approved_lessons, read_lessons
        # Only load approved lessons. If file has no structured blocks, treat as no approved lessons.
        lesson_text, lesson_ids = load_approved_lessons(agent, LESSONS_DIR, cap=10)
        if not lesson_text:
            # If legacy plain-text lessons exist (no markers), do not auto-load them as approved.
            blocks = read_lessons(agent, LESSONS_DIR)
            if blocks:
                lesson_text, lesson_ids = load_approved_lessons(agent, LESSONS_DIR, cap=10)
    except Exception:
        lesson_text, lesson_ids = "", []
    lessons_loaded = bool(lesson_text)
    if lessons_loaded:
        parts.append(lesson_text)

    return "\n\n".join(p for p in parts if p), lessons_loaded, lesson_ids


def call_tool(name, allowed, **kwargs):
    """Dispatch a tool call if the agent is allowed to use it.

    Returns a trace entry. Stubs raise NotImplementedError and are recorded as
    status "stub" rather than failing the run.
    """
    entry = {"tool": name, "args": kwargs}
    if name not in allowed:
        entry["status"] = "disallowed"
        entry["error"] = f"tool '{name}' is not allowed for this agent"
        return entry
    func = TOOL_REGISTRY.get(name)
    if func is None:
        entry["status"] = "unknown"
        entry["error"] = f"tool '{name}' is not registered"
        return entry
    try:
        entry["result"] = func(**kwargs)
        entry["status"] = "ok"
    except NotImplementedError as exc:
        entry["status"] = "stub"
        entry["error"] = str(exc)
    except Exception as exc:
        entry["status"] = "error"
        entry["error"] = str(exc)
    return entry


def execute_tool_calls(specs, allowed):
    return [call_tool(spec["tool"], allowed, **spec.get("args", {})) for spec in specs]


class BaseAgent:
    """Prompt loading, mock LLM call, tool execution and trace logging."""

    name = ""
    allowed_tools = ()

    def build_attachments(self, inputs, ctx: RunContext) -> list[dict]:
        return []

    def build_prompt(self, base_prompt: str, inputs, ctx: RunContext) -> str:
        return base_prompt

    def bill_evidence(self, output: Any) -> list[dict] | None:
        """Optional bill-extracted evidence used for figure-trace validation."""
        if isinstance(output, dict):
            evidence = []
            records = output.get("bill_records")
            if isinstance(records, list):
                evidence.extend(r for r in records if isinstance(r, dict))
            owner_info = output.get("owner_info")
            if isinstance(owner_info, dict):
                evidence.append(owner_info)
            return evidence or None
        return None

    def _invoke(self, inputs, run_log, ctx):
        started = now()
        prompt_info = load_prompt(self.name)
        lesson_ids = []
        if isinstance(prompt_info, tuple) and len(prompt_info) == 3:
            prompt, lessons_loaded, lesson_ids = prompt_info
        else:
            prompt, lessons_loaded = prompt_info
        prompt = self.build_prompt(prompt, inputs, ctx)
        attachments = self.build_attachments(inputs, ctx)
        fixture = call_llm(self.name, prompt, mock_llm=ctx.mock_llm, attachments=attachments, run_log=run_log)
        llm_call = fixture.get("_llm_call")
        tool_calls = execute_tool_calls(fixture.get("tool_calls", []), self.allowed_tools)
        return started, fixture, tool_calls, lessons_loaded, lesson_ids, llm_call

    def _log(self, run_log, started, inputs, tool_calls, output, lessons_loaded, status="ok", llm_call=None, lesson_ids=None):
        trace = AgentTrace(
            agent=self.name,
            status=status,
            started_at=started,
            finished_at=now(),
            inputs=_jsonable(inputs),
            tool_calls=_jsonable(tool_calls),
            output=_jsonable(output),
            prompt_file=f"prompts/{self.name}.md",
            lessons_loaded=lessons_loaded,
            llm_calls=[llm_call] if llm_call else [],
        )
        if lesson_ids:
            trace.output["lesson_ids_loaded"] = list(lesson_ids)
        run_log.traces.append(trace)
        return trace

    def validate_output(self, output, tool_calls, llm_call=None):
        return validate_output_numbers(
            output, tool_calls=tool_calls, bill_evidence=self.bill_evidence(output)
        )

    def _finalize(self, run_log, started, inputs, tool_calls, output, lessons_loaded, llm_call=None, lesson_ids=None):
        offenders = self.validate_output(output, tool_calls, llm_call=llm_call)
        status = "failed" if offenders else "ok"
        trace = self._log(
            run_log, started, inputs, tool_calls, output, lessons_loaded,
            status=status, llm_call=llm_call, lesson_ids=lesson_ids,
        )
        if offenders:
            trace.output["figure_trace_errors"] = offenders
            details = "; ".join(offenders[:20])
            raise FigureTraceError(
                f"Figure-trace check failed for agent '{self.name}': "
                f"untraceable numbers in output: {details}"
            )
        return output
