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
    mode: str = "model"
    challenge: list = field(default_factory=list)
    intake_output: dict = field(default_factory=dict)
    previous_output: dict = field(default_factory=dict)
    tool_results: list = field(default_factory=list)


@dataclass
class SavingsOutput:
    ranges: dict = field(default_factory=dict)
    figures: list = field(default_factory=list)
    assumptions: list = field(default_factory=list)
    verdict: str = ""
    notes: str = ""


class SavingsAgent(BaseAgent):
    name = "savings"
    allowed_tools = ("pv_model",)

    def run(self, inputs, run_log, ctx):
        started, fixture, tool_calls, lessons_loaded, lesson_ids, llm_call = self._invoke(inputs, run_log, ctx)
        data = dict(fixture.get("output", {}))
        # Minimal response mode: preserve prior verdict/ranges when no model is run.
        if getattr(inputs, "mode", "model") == "respond":
            prev = inputs.previous_output if isinstance(inputs.previous_output, dict) else {}
            merged = dict(prev)
            merged.update({k: v for k, v in data.items() if v not in ({}, [], "", None)})
            data = merged
            data.setdefault("verdict", prev.get("verdict", ""))
            data.setdefault("ranges", prev.get("ranges", {}))
            data.setdefault("notes", prev.get("notes", ""))
        output = SavingsOutput(
            ranges=data.get("ranges", {}) or {},
            figures=data.get("figures", []) or [],
            assumptions=data.get("assumptions", []) or [],
            verdict=str(data.get("verdict", "") or ""),
            notes=str(data.get("notes", "") or ""),
        )
        return self._finalize(run_log, started, inputs, tool_calls, output, lessons_loaded, llm_call=llm_call, lesson_ids=lesson_ids)
