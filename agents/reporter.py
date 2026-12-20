"""Reporter agent: drafts the lender-ready pack in plain language.

The agent writes no numbers itself. It renders templates with {{fig:...}}
placeholders from logged run data and fails if any number is untraceable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .base import BaseAgent
from reporting import build_report


@dataclass
class ReporterInput:
    run_log: dict = field(default_factory=dict)
    synthetic: bool = False


@dataclass
class ReporterOutput:
    draft_dir: str = ""
    owner_summary_draft: str = ""
    application_pack_draft: str = ""
    owner_summary: str = ""
    application_pack: str = ""
    notes: str = ""


class ReporterAgent(BaseAgent):
    name = "reporter"
    allowed_tools = ()

    def run(self, inputs, run_log, ctx):
        started, fixture, tool_calls, lessons_loaded, lesson_ids, llm_call = self._invoke(inputs, run_log, ctx)

        run_log_dict = inputs.run_log if isinstance(inputs.run_log, dict) else {}
        synthetic = bool(inputs.synthetic) or bool(run_log_dict.get("synthetic"))
        # Synthetic if case owner_info says so or run case name/market context indicates.
        owner_info_path = ctx.case_dir / "owner_info.yaml"
        if not synthetic and owner_info_path.is_file():
            try:
                import yaml
                owner = yaml.safe_load(owner_info_path.read_text(encoding="utf-8")) or {}
                synthetic = bool(owner.get("synthetic"))
            except Exception:
                pass

        report = build_report(run_log_dict, synthetic=synthetic)
        draft_dir = ctx.run_dir / "draft"
        draft_dir.mkdir(parents=True, exist_ok=True)
        owner_path = draft_dir / "owner_summary.md"
        app_path = draft_dir / "application_pack.md"
        owner_path.write_text(report["owner_summary"], encoding="utf-8")
        app_path.write_text(report["application_pack"], encoding="utf-8")

        # Provide rendered figure values as evidence for BaseAgent trace validation.
        tool_calls = list(tool_calls) + [{
            "tool": "build_report",
            "args": {"synthetic": synthetic},
            "status": "ok",
            "result": {"figures": report.get("registry", {})},
        }]

        output = ReporterOutput(
            draft_dir=str(draft_dir),
            owner_summary_draft=str(owner_path),
            application_pack_draft=str(app_path),
            owner_summary=report["owner_summary"],
            application_pack=report["application_pack"],
            notes="Drafts created. Final files are released only after founder approval.",
        )
        return self._finalize(run_log, started, inputs, tool_calls, output, lessons_loaded, llm_call=llm_call, lesson_ids=lesson_ids)
