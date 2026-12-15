# AGENTS.md

# Energy-Saving Loan Navigator (SEA SMEs)
Turns SME electricity bills into a baseline, PV savings case, financing
comparison and lender-ready pack. The system recommends; it never approves.

## Hard rules
- Agents reason and write. All numbers come from
Python tools that agents call; an agent must never state a figure that no tool
returned. Each agent has its own prompt in prompts/<agent>.md, its own allowed
tools, typed input and output, and a per-agent trace in run_log.json.
- Never invent numbers. Every figure comes from a bill, a config entry
  (with source + effective date), or is tagged "assumed".
- Every figure carries a tag (measured | estimated | assumed) and a source link.
- Thresholds live in config/gates.yaml. If a value is blank, stop and ask.
- Thai data is synthetic; label every Thai output "synthetic".
- Never commit or print real SME data.
- Verdicts are likely | uncertain | not eligible. Never "approved" or "guaranteed".

## Layout
cases/<case>/bills + owner_info.yaml, config/*.yaml, runs/, tests/
Run: python run.py --case cases/<case> --market singapore
Test: pytest

## Architecture
- pipeline.py exposes run_case(case_dir, market, mock_llm=False) -> run folder path.
- app.py (Streamlit) and run.py are thin wrappers; no business logic in them.
- Every LLM call goes through one function with a mock mode that returns
  fixtures, so tests never spend API credits.
- Site users are SME owners. Site copy is plain language, no jargon, and states:
  estimates only, not financial advice, no lender approval is implied.