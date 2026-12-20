# Enercred: team and workflow

**Tagline:** Turning Energy Data into Credit Access

This note describes the agent team, the workflow, and what the harness decides
versus what an agent decides.

## Workflow diagram

```mermaid
flowchart TD
    A[Owner uploads bills and business details] --> B[Intake agent]
    B --> C[QA / red-team: data checks]
    C -->|plain questions| D[Owner answers]
    D --> C
    C --> E[Savings agent: size and model]
    E --> F[QA / red-team: challenge the case]
    F --> G[Savings agent: answer each challenge]
    G -->|recommended| H[Financing agent]
    G -->|not recommended or needs data| I[Financing skipped with a reason]
    H --> J[Founder review]
    I --> J
    J --> K[Reporter drafts owner summary and pack]
    K --> L{Reviewer decision}
    L -->|Approve| M[Owner sees final summary and pack]
    L -->|Reject| N[Owner sees the reason]
    L -->|Edit wording| K
```

## Annotated roles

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
4. **QA to savings:** the baseline and the gate context.
5. **Savings to challenge:** a low/base/high case with gate results.
6. **Challenge back to savings:** typed challenges, each answered and optionally revised on the base case only.
7. **Savings to financing:** only when the verdict is `recommended`.
8. **Financing to founder:** options, criteria and proxy rates.
9. **Founder to reporter:** approval to draft.
10. **Reporter to reviewer:** drafts, held until a decision.
11. **Reviewer to owner:** final files or the rejection reason.

## Agent decisions vs harness/controller rules

**Agents decide:**

- how to read and flag bill problems,
- which owner questions are needed,
- how to explain a savings result,
- how to answer a red-team challenge,
- which loan option fits best,
- how to phrase the owner summary.

**The harness/controller enforces:**

- which tools each agent may call (`allowed_tools` in `agents/*.py`),
- gate values from `config/gates.yaml`; a blank required gate blocks the run,
- the maximum owner-question rounds,
- the mock LLM fixture in mock mode,
- the figure-traceability check that rejects untraceable numbers,
- the founder review gate that withholds drafts,
- the reviewer-mode switch and the approve/reject/edit rules,
- the run log and status file layout.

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

- approval or rejection of every run,
- approval of wording edits,
- gate thresholds and config values,
- which lessons are approved for future prompts,
- whether reviewer mode is enabled.

The system recommends. It never approves a loan.
