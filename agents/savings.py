"""Savings agent: turns the baseline into a rooftop PV savings case.

Produces low/base/high ranges and assumptions via pv_model. Numbers come from
tools only; the stub returns none.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .base import BaseAgent


@dataclass
class SavingsInput:
    baseline: dict = field(default_factory=dict)


@dataclass
class SavingsOutput:
    ranges: dict = field(default_factory=dict)
    figures: list = field(default_factory=list)
    assumptions: list = field(default_factory=list)
    notes: str = ""


class SavingsAgent(BaseAgent):
    name = "savings"
    allowed_tools = ("pv_model",)

    def run(self, inputs, run_log, ctx):
        started, fixture, tool_calls, lessons_loaded, llm_call = self._invoke(inputs, run_log, ctx)
        output = SavingsOutput(**fixture.get("output", {}))
        return self._finalize(run_log, started, inputs, tool_calls, output, lessons_loaded, llm_call=llm_call)
