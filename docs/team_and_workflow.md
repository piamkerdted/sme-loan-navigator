# Enercred: team and workflow

**Turning energy data into credit access.**

This note describes the agent team, the workflow, and what the harness decides
versus what an agent decides.

## Workflow diagram

```mermaid
flowchart LR
  U[SME owner uploads bills and details] --> V{Config valid?}
  V -- no --> X[Stop: setup incomplete]
  V -- yes --> I[Intake agent reads bills]
  I --> Q[QA agent flags problems]
  Q -- questions --> O[Owner answers, max 2 rounds]
  O --> Q
  Q -- data ok --> S[Savings agent: sizing, PV model, gates]
  S --> R[Red-team challenge and response]
  R --> D{Verdict}
  D -- recommended --> F[Financing agent]
  D -- not recommended or needs data --> P
  F --> P[Reporter drafts summary and pack]
  P --> G[Founder review: approve, edit, reject]
  G -- approve --> OUT[Owner sees summary and pack]
  G -- reject --> RJ[Owner sees the reason]
```

## Agent team

This is the same team table as the README.

| Agent | Does | Calls these tools | Cannot |
|---|---|---|---|
| **Intake** | Reads each bill into structured records with source file and page | bill parser, `monthly_summary` | Do arithmetic |
| **QA / red-team** | Flags missing months, duplicates, unit errors and spikes; writes plain-language owner questions; later challenges the savings case | `completeness`, `monthly_summary` | Resolve its own challenges |
| **Savings** | Chooses assumptions inside config bounds, runs sizing and the PV model, applies gates, answers challenges | sizing tool, `pv_model` | Narrow or collapse low/high cases, or improve a gate by revising |
| **Financing** | Compares every catalogue option, ranks by total cost to the SME, checks eligibility, labels proxy rates | `compare_loans` | Say "approved" or "guaranteed" |
| **Reporter** | Drafts the owner summary and application pack from logged figures | placeholder filler | Type a number it was not given |
| **Orchestrator** | Runs the flow, enforces gates and the round limit, writes `run_log.json` and `status.json` | all of the above | Skip the founder review |

## Detailed role annotations

| Role | Inputs | Outputs | Tools | Skills | Knowledge sources | Permissions |
|---|---|---|---|---|---|---|
| **Intake** | Case folder, market, `owner_info.yaml`, bill PDFs/images | Typed bill records, monthly summary, completeness, owner info, synthetic label | `parse_bill_pdfs`, `completeness`, `monthly_summary` | `scope2-baseline` | `prompts/intake.md`, market config, approved lessons | Read the case folder; write only its trace |
| **QA / red-team** | Intake output, tool results, gates, owner answers, savings output | QA flags, plain owner questions, blocked state, red-team challenges, resolved-flag notes | `completeness`, `monthly_summary`, `compute_scope2` | `scope2-baseline`, `correction-loop` | `prompts/qa_redteam.md`, gates config, approved lessons | Write `owner_questions.json`; never change bills or config |
| **Savings** | Baseline, completeness, intake output, challenges, previous result | Low/base/high ranges, gate results, verdict, reasons, responses, base-only revision | `sizing`, `pv_model` | `savings-and-financing` | `prompts/savings.md`, market config, gates config, approved lessons | Read config; never write config; revision limited to the base case |
| **Financing** | Savings case, annual bill, owner facts, financing catalogue | Per-option verdicts, eligibility met/unmet/unknown, proxy-rate labels, skip reason | `compare_loans` | `savings-and-financing` | `prompts/financing.md`, market config catalogue, gates config, approved lessons | Read-only; no lender contact and no approval |
| **Reporter** | Full run log, synthetic flag | Draft owner summary and application pack | none | none | `prompts/reporter.md`, reporting templates | Write drafts only; cannot release them |
| **Orchestrator** | Case path, market, mock flag, owner answers, question round | Ordered traces, `run_log.json`, `status.json`, run folder | none | none | `prompts/orchestrator.md`, `config/gates.yaml` | Enforce gates, caps, tool allowlists and the review gate |
| **Founder review** | All traces, financing claims, drafts | `pending_review`, `approved`, `rejected`, or an edit | none (review CLI and reviewer view) | none | Founder judgement, `review.py` | Approve, reject or edit wording; release files |

## Design note

The team is split by decision type. Intake and QA decide whether the data is
usable. Savings decides what the numbers say. Financing decides which loan
options fit. The reporter only writes. The orchestrator enforces the rules.
The founder keeps the release decision.

The workflow is long-running and repeatable: the same case can be re-run after
owner answers, a rejected revision, a corrected bill, or a reviewer edit. Each
run gets its own folder and its own trace, so improvements are visible over
time.

## Division of work and handoffs

1. **Owner to intake:** bills and business details.
2. **Intake to QA:** typed records, totals, coverage and flags.
3. **QA to owner:** only plain-language questions that cannot be resolved from the bills.
4. **QA to savings:** the baseline and gate context.
5. **Savings to challenge:** a low/base/high case with gate results.
6. **Challenge back to savings:** typed challenges, each answered and optionally revised on the base case only.
7. **Savings to financing:** only when the verdict is `recommended`.
8. **Financing to founder:** options, criteria and proxy rates.
9. **Founder to reporter:** approval to draft.
10. **Reporter to reviewer:** drafts, held until a decision.
11. **Reviewer to owner:** final files or the rejection reason.

## Agent decisions versus harness rules

This matches the README's split.

| Agents decide | The harness enforces |
|---|---|
| Which anomalies matter and how to word owner questions | Config validator: no blank, unsourced, stale, future-dated or mis-ordered values |
| Where inside the config bounds the base case sits | Gates from `config/gates.yaml` |
| How to answer each red-team challenge | A revision can never improve a gate result |
| How to explain a verdict in plain language | Every number must trace to the run log, and banned words ("approved", "guaranteed") are refused |
| Which financing criteria are met, unmet or unknown | Round limit on owner questions; drafts withheld until approval |

## Deterministic code for calculations

All calculations live in `tools.py` and are called by agents:

- `parse_bill_pdfs` for bill extraction,
- `completeness` and `monthly_summary` for the baseline,
- `compute_scope2` for emissions,
- `sizing` for system size,
- `pv_model` for savings ranges and gates,
- `compare_loans` for debt service, DSCR, affordability and ranking.

`reporting.py` renders the documents deterministically, and `review.py`
performs the approve/reject/edit actions.

## Owner-retained decisions

The founder, not an agent, retains:

- every config value, its source and its date,
- every gate threshold,
- approval or rejection of every run,
- approval of wording edits,
- which lessons are approved for future prompts,
- whether reviewer mode is enabled.

The system recommends. It never approves a loan.
