# Enercred: verification, updates and recovery

**Tagline:** Turning Energy Data into Credit Access

## Verification

Run the full suite:

```bash
python -m pytest -q
```

The suite covers:

- bill parsing, units, duplicates, missing months and reconciliation,
- completeness and monthly-summary gates,
- QA/red-team flags and owner questions,
- savings ranges, gate results, and the base-only revision rule,
- financing eligibility, DSCR, affordability and ranking,
- report rendering and number traceability,
- founder review approve/reject/edit,
- owner screens and reviewer mode.

The project also checks that a run reaches `pending_review` in mock mode and
that a second synthetic Singapore case reaches `recommended` with a financing
comparison.

## Run evidence

Each run folder under `runs/` contains:

- `run_log.json`: one trace per agent, with inputs, tool calls, output and
  timing,
- `status.json`: the owner-facing status,
- `owner_questions.json` when the owner must answer,
- `owner_answers.json` after answers are submitted,
- `draft/owner_summary.md` and `draft/application_pack.md`,
- final documents only after founder approval.

This is the evidence that a result came from a traceable tool path rather than
a typed number.

## Updates and lessons

The update loop is:

1. A reviewer corrects a field or decision.
2. The correction is appended to `corrections.csv`.
3. `python run.py lessons --run <run_folder>` drafts lessons from repeated
   corrections.
4. The founder approves or discards each lesson.
5. Only approved lessons are loaded into future agent prompts, capped at 10
   per agent.

Draft lessons are stored but never loaded automatically.

## Recovery

| Situation | What happens | How to recover |
|---|---|---|
| Missing or invalid config | The run is blocked before agents start | Fix the config entry, keep its source and effective date, rerun |
| Owner information missing | Status `needs_input` with plain questions | Owner answers; the app reruns with the answers |
| Owner-question round cap reached | Run is escalated to the founder | Founder reviews the unresolved questions |
| Untraceable number in agent output | The agent trace is marked failed with `figure_trace_errors` | Remove the typed number or source it from a tool result |
| Savings case too uncertain | Verdict stays `not recommended now`; financing is skipped with the reason | Get narrower sourced ranges or better bill coverage; rerun |
| Base-only revision would improve a gate | The revision is rejected and logged | Keep the original result; review the assumptions |
| Reviewer rejects a run | Status `rejected` with the reason | Fix the issue and rerun, or adjust the case |
| Reviewer edits wording | Edit is validated first; a new number or banned word is refused | Reword without changing numbers or claims |
| App or run error | The app shows a plain error and logs the event without file names | Check the log, fix the cause, rerun |

## Git history

Development history is kept in the repository with meaningful commits. The
submission copy must include the complete `.git/` directory (not a shallow
clone) so the history can be reviewed without the remote.

## Secrets

`.env`, credentials, real case data and raw bills are never committed. They
must also be excluded from any submission archive.
