# Enercred: verification, updates and recovery

**Turning energy data into credit access.**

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

Additional evidence from the project:

- **Answer-key tests** compare parser and QA output against known injected
  errors in the synthetic bills. The pipeline never reads the answer key.
- **A bug found and fixed.** In one run, the red-team response replaced the low
  and high cases with base values, the range-width gate passed trivially, and
  the verdict flipped to "recommended". The fix keeps low and high at their
  configured bounds, re-runs every gate after a revision, and rejects any
  revision that improves a result. A regression test covers it.
- **A leak caught by the harness.** The number-trace check flagged a
  config-derived "S$30m" written into a pack. Reports now use generic wording
  and a test guards it.
- **Stop rules observed.** Runs stopped on missing LLM configuration, missing
  config values and insufficient bills, each with a plain-language message.

## Singapore case 2 observed result

The clean control case (`cases/synthetic/sg_demo_sme_2`) was run end to end in
mock mode.

| Item | Observed |
|---|---|
| Months found / completeness | 12 of 12, completeness 1.0 |
| Total electricity | 508,599 kWh, S$145,408.48 |
| Data problems raised to the owner | None: no QA flags and no owner questions |
| Savings verdict | `recommended`; every savings gate passed. Tightest: range width 0.3671 against the 0.5 limit |
| Red-team challenges | 3 (optimistic assumptions, tariff date, range width), each answered |
| Financing | Ran: 2 options shown (`efs_green_fixed_assets`, `efs_sme_fixed_assets`), both `uncertain`, both with proxy rates |
| Founder decision | Approved in the verification run (reviewer action) |
| What the owner saw | The reviewer status message until approval, then the released summary, financing table and pack downloads |

The stress case (`cases/synthetic/sg_demo_sme`) plants a missing month, a
repeated file, a kWh/MWh mix-up and a spike. The clean case is the control: it
checks that the system does not invent problems.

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

Corrections and lessons are plain files under version control, so a bad lesson
or edit can be reverted with Git.

## Current constraints

- Only synthetic data has been used. No real SME bills and no lender validation.
- The tested user journey is Singapore. The Thailand config and case exist but
  are not part of the verified user test.
- The parser expects text-based PDFs in English.
- Interest rates are proxies; gate thresholds are founder judgment.
- Documented verification runs in mock mode.
- Scope 2 only. Rooftop PV is the only modelled project.
- `REVIEWER_MODE` is a local switch, not authentication.
- Enercred recommends and never approves. Outputs are estimates, not financial
  advice.

## Git history

Development history is kept in the repository with meaningful commits. The
submission copy must include the complete `.git/` directory (not a shallow
clone) so the history can be reviewed without the remote.

## Secrets

`.env`, credentials, real case data and raw bills are never committed. They
must also be excluded from any submission archive.
