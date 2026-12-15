"""Reporter agent: drafts the lender-ready pack in plain language.

Writes no new numbers of its own; it only restates figures that earlier tools
returned, and adds the estimates-only / not-advice / no-approval disclaimers.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .base import BaseAgent


@dataclass
class ReporterInput:
    pack: dict = field(default_factory=dict)


@dataclass
class ReporterOutput:
    pack_path: str = ""
    text: str = ""
    notes: str = ""


class ReporterAgent(BaseAgent):
    name = "reporter"
    allowed_tools = ()

    def run(self, inputs, run_log, ctx):
        started, fixture, tool_calls, lessons_loaded, llm_call = self._invoke(inputs, run_log, ctx)
        output = ReporterOutput(**fixture.get("output", {}))
        return self._finalize(run_log, started, inputs, tool_calls, output, lessons_loaded, llm_call=llm_call)
