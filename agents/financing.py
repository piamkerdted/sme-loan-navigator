"""Financing agent: compares financing options against the savings case.

Applies DSCR and affordability gates and ranks every option in the catalogue
by total cost to the SME. Numbers come from compare_loans only.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .base import BaseAgent


@dataclass
class FinancingInput:
    savings: dict = field(default_factory=dict)
    catalogue: list = field(default_factory=list)


@dataclass
class FinancingOutput:
    options: list = field(default_factory=list)
    verdicts: dict = field(default_factory=dict)
    figures: list = field(default_factory=list)
    notes: str = ""


class FinancingAgent(BaseAgent):
    name = "financing"
    allowed_tools = ("compare_loans",)

    def run(self, inputs, run_log, ctx):
        started, fixture, tool_calls, lessons_loaded, llm_call = self._invoke(inputs, run_log, ctx)
        output = FinancingOutput(**fixture.get("output", {}))
        return self._finalize(run_log, started, inputs, tool_calls, output, lessons_loaded, llm_call=llm_call)
