# Enercred

**Turning energy data into credit access.**

> Course prototype for *AI Coding in Finance* (Fall 2026) · built by **Kanitnuch Kerdted** · synthetic data only · estimates, not financial advice

Enercred is an AI-native company prototype. A team of agents reads a small business's electricity bills, sizes a rooftop solar project, stress-tests the savings, compares financing routes, and hands a lender-ready pack to a human founder for approval. The customer sees nothing until the founder approves.

**Jump to:** [Why it exists](#why-enercred-exists) · [Who it is for](#who-it-is-for) · [User test: Singapore case 2](#user-test-singapore-case-2) · [How it works](#how-it-works) · [Constraints](#current-constraints) · [Roadmap](#roadmap) · [Quickstart](#quickstart) · [File guide](#file-guide)

---

## Why Enercred exists

### The gap

Small and medium-sized enterprises (SMEs) are being asked for emissions data by customers and banks, and many could save money with rooftop solar. Very few get as far as a funded project.

- **They do not start.** A 2025 PwC and Gprnt study of Singapore SMEs, as reported by Eco-Business, found about three in four had not started a sustainability programme, 82% had no budget set aside, and four in five did not know what was in it for them.
- **They rarely use "green finance" as such.** A global ICC–Sage survey reports that only about 1% of surveyed SMEs had received green finance, and that many fund climate measures through ordinary loans and overdrafts. The OECD likewise notes limited SME demand, driven by low awareness, limited capacity and regulatory uncertainty.
- **Lenders find small loans expensive to assess.** Published studies of Chinese and European banks find that small firms receive a small share of green lending. Each small loan needs data checking, project assessment and paperwork that costs roughly the same as a large one.
- **Support exists, but matching is manual.** Schemes such as Singapore's EFS-Green and Thai bank solar loans exist, yet getting an SME from a pile of bills to the right loan is still hand-held advisory work.

### The bet

1. **SMEs act on savings, not labels.** Enercred starts from "what would solar save on your bill?", and treats financing as the means.
2. **Lenders need standardised, traceable files.** Every figure in an Enercred pack traces to a bill, a sourced config entry, or a deterministic tool result.
3. **Honesty beats confidence.** When inputs are too uncertain, Enercred refuses to recommend and says what would fix it.
4. **A human stays accountable.** The founder sets the rules and approves every run before release.

### Why agents

Electricity bills are messy: months go missing, bills repeat, units switch between kWh and MWh, one month spikes. Reading and questioning that data is judgment work that agents do well. The numbers that follow must be exact and auditable, so all arithmetic stays in plain Python. Agents reason and write, tools calculate, and the harness enforces the rules.

### Why a human founder

Setting thresholds, choosing assumptions and deciding whether a result is safe to release are judgment calls under uncertainty, and they affect an SME's borrowing. An agent cannot be accountable for them, and the evidence needed to calibrate them (lender policy, real outcomes) does not exist yet. So the founder sets the rules, approves every run, and decides which corrections become permanent.

---

## Who it is for

### Users and roles

| Role | Who | What they do | What they get |
|---|---|---|---|
| **Customer (end user)** | Owner or finance manager of a small manufacturer with metered electricity | Uploads 12 months of bills, enters business details, answers short questions | A plain-language owner summary and an application pack, released only after approval |
| **Founder / reviewer** | The company owner (the course author in this prototype) | Sets config and gates, reviews each run, approves, edits wording or rejects with a reason, approves lessons | Full evidence for every run: gates, challenges, flags, financing verdicts |
| **Lender (downstream reader)** | Credit or SME banking officer | Reads the application pack. Not a user of the app today | A standardised, source-traced file with open criteria listed |

### The customer, concretely

A 45-person precision-engineering shop in Singapore. The owner pays about S$150,000 a year for electricity, has been asked for emissions data by a large customer, and suspects rooftop solar would cut the bill. They have no sustainability team and little time. They want to know what it would save, whether it is worth it, and how to pay for it.

**Who the prototype targets (trigger SMEs).** The segment is defined by a reason to act, because general awareness is low. A target SME has at least one of:

1. a large customer or bank has asked for emissions data,
2. electricity is a significant cost line,
3. an equipment purchase is already planned.

**Fit:** small manufacturers and similar sites with metered grid electricity and a usable roof (precision engineering, electronics, food processing), in Singapore or Thailand.

### Jobs to be done

- "Show me what my bills really say, and tell me what is missing."
- "Tell me whether solar is worth it, and how sure you are."
- "Show me my financing options, whatever their label, ranked by what they cost me."
- "Give me something I can hand to a lender or a customer."

### Who it is not for

- Sites with no metered electricity data, or fuel-dominated emissions (Scope 1 is not modelled).
- Anyone looking for a loan decision. Enercred recommends and never approves.
- Real customer data. Only synthetic data is supported in this prototype.

---

## User test: Singapore case 2

The end-to-end user journey was tested with **synthetic Singapore case 2** (`cases/synthetic/sg_demo_sme_2`), through the customer website and the founder review.

Case 2 is a **clean control**: twelve complete, consistent bills with no planted problems. It tests the happy path, where the system should run from upload to founder review without false alarms or owner questions. The harder paths (missing month, repeated file, kWh/MWh mix-up, spike) are covered by the stress case, `cases/synthetic/sg_demo_sme`, and by the automated tests.

### How it was run

1. Start the app in mock mode and open the customer site.
2. Select **Singapore**, upload the 12 case bills, enter the business details, tick the consent box and press **Run check**.
3. Watch the six stages move from waiting to running to done.
4. If the bills raise problems, the owner answers short questions. On case 2 none are expected, because the year is complete and consistent.
5. The site shows only "A reviewer is checking your results."
6. The founder reviews the evidence and **approves, edits or rejects** with a reason. Each decision is logged.
7. After approval the owner sees the summary and pack. After a rejection the owner sees the reason.

### What the test demonstrates

| Behaviour | Why it matters |
|---|---|
| Missing or invalid config stops the run before anything is calculated | Harness rule: no unsourced or stale inputs |
| Owner is asked only about genuine data problems, with a round limit | Respects the owner's time and stops endless loops |
| A clean year raises no false alarms | QA does not invent problems, so owners are not asked questions they cannot answer |
| Totals come from deterministic tools and every figure traces to a bill or source | Auditable numbers |
| Red-team challenges the savings case and a revision can never improve a gate | Prevents a "pass" by narrowing the uncertainty the gate measures |
| Financing runs only when savings are recommended | No financing advice on a weak case |
| The customer sees nothing until the founder approves | Human accountability |

### How the case 2 data was generated

**Why synthetic.** No real SME bills were available. Real bills would need consent, anonymisation and data-protection checks, and they would come without ground truth. Synthetic bills let the tests check that the system finds exactly the problems that were planted.

**How it was built.** A seeded script in `scripts/` writes 12 monthly electricity bills as PDFs.

- **Prices come from the config.** Each bill uses the Singapore tariff in `config/singapore.yaml`, so energy charge = kWh × tariff. The bills do not carry the emission factor, which the pipeline reads from config.
- **Scale and shape are realistic for the segment.** The Singapore cases model a 45-person precision-engineering shop with a 2,000 m² roof and mild month-to-month variation. Precision engineering is a typical Singapore SME segment: metered grid electricity, a sizable roof, and customers or banks that may ask for emissions data.
- **Scale: the target was about 1,000 MWh a year, scaled from Santak.** Santak Holdings, a listed Singapore precision-engineering group, reports total energy consumption of 963 MWh for FY2024 (1,711 MWh for FY2023), calculated from its compiled electricity bills. The intended site size was about 1,000 MWh a year, in the same band as that group disclosure. The generated case 1 actually totals 521 MWh across 11 billed months, so it represents a smaller single site rather than the whole group; case 2 totals 509 MWh. This is a plausibility check, not a source. The disclosure is group-level, the synthetic firm is smaller, and no real company's bills or data were used.
- **Case 2 is a clean control.** It has twelve complete, consistent bills and no planted problems. Case 1 is the stress case, with a missing month, a repeated file, a kWh/MWh mix-up and a spike, which mirror common real bill failures.
- **Everything is labelled.** Every page is stamped "SYNTHETIC", and the company, account number and address are fake.
- **It is reproducible.** A fixed random seed produces identical bills on every run.
- **The pipeline cannot cheat.** The answer key (correct kWh, costs and planted errors) is stored apart from the bills and is read only by tests.

| Case 2 parameter | Value |
|---|---|
| Business profile | Precision engineering, 45 employees, S$4.2M revenue, 60% local shareholding, 8 years in business, 2,000 m² roof. The same profile as case 1, so only the bills differ |
| Annual electricity use | 508,599 kWh across 12 months |
| Annual electricity cost | S$145,408.48, which equals kWh × tariff |
| Tariff | S$0.2859 per kWh |
| Planted problems | None: no missing months, repeated files or flagged bills |
| Random seed | `20261220` (`sg_demo_sme_2` in `scripts/generate_synthetic_cases.py`) |
| How it differs from case 1 | Case 1 plants four errors. Case 2 has none, so the pair checks that the system neither misses planted errors nor invents them |

**Why it is a fair test, and where it falls short.** Because the correct values and any planted errors are known, the output can be measured against the key, including the case where the right answer is "no problems". The bills are deliberately simpler than real ones: one tariff line, no other charges, clean text layout. Case 2 therefore tests the logic of the harness, not accuracy on real utility documents.

### Observed result for case 2

| Item | Expected from the answer key | Observed |
|---|---|---|
| Months found / completeness | 12 of 12, completeness 1.0 | 12 of 12, completeness 1.0 |
| Total electricity | 508,599 kWh, S$145,408.48 | 508,599 kWh, S$145,408.48 |
| Data problems raised to the owner | None | None: no QA flags and no owner questions |
| Savings verdict and the gate that decided it | Set by the gates and inputs | `recommended`; every savings gate passed. The tightest was range width: 0.3671 against the 0.5 limit |
| Red-team challenges and responses | At least one challenge, each answered | 3 challenges (optimistic assumptions, tariff date, range width), each answered |
| Financing | Runs only if the verdict is "recommended" | Ran: 2 options shown (`efs_green_fixed_assets`, `efs_sme_fixed_assets`), both `uncertain`, both with proxy rates |
| Founder decision and reason | Founder's call | Approved in the verification run (reviewer action); approval needs no separate reason |
| What the owner saw | Status message until approval, then the approved summary and pack | "A reviewer is checking your results." until approval, then the approved summary, financing table and pack downloads |

Test evidence and screenshots live in `docs/` (see [Verification](#verification)).

---

## How it works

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

### The agent team

| Agent | Does | Calls these tools | Cannot |
|---|---|---|---|
| **Intake** | Reads each bill into structured records with source file and page | bill parser, `monthly_summary` | Do arithmetic |
| **QA / red-team** | Flags missing months, duplicates, unit errors and spikes; writes plain-language owner questions; later challenges the savings case | `completeness`, `monthly_summary` | Resolve its own challenges |
| **Savings** | Chooses assumptions inside config bounds, runs sizing and the PV model, applies gates, answers challenges | sizing tool, `pv_model` | Narrow or collapse low/high cases, or improve a gate by revising |
| **Financing** | Compares every catalogue option, ranks by total cost to the SME, checks eligibility, labels proxy rates | `compare_loans` | Say "approved" or "guaranteed" |
| **Reporter** | Drafts the owner summary and application pack from logged figures | placeholder filler | Type a number it was not given |
| **Orchestrator** | Runs the flow, enforces gates and the round limit, writes `run_log.json` and `status.json` | all of the above | Skip the founder review |

### Agent decisions versus harness rules

| Agents decide | The harness enforces |
|---|---|
| Which anomalies matter and how to word owner questions | Config validator: no blank, unsourced, stale, future-dated or mis-ordered values |
| Where inside the config bounds the base case sits | Gates from `config/gates.yaml` |
| How to answer each red-team challenge | A revision can never improve a gate result |
| How to explain a verdict in plain language | Every number must trace to the run log, and banned words ("approved", "guaranteed") are refused |
| Which financing criteria are met, unmet or unknown | Round limit on owner questions; drafts withheld until approval |

### Founder decisions and approvals

- every config value, its source and its date
- every gate threshold (founder hypotheses, to be calibrated with a lender)
- each run: approve, edit wording, or reject, with a reason (logged to `corrections.csv`)
- which lessons from corrections become permanent

### Gates (`config/gates.yaml`)

| Gate | Value | Meaning |
|---|---|---|
| `min_completeness` | 0.9 | At least 11 of 12 months of bills |
| `max_estimated_share` | 0.10 | At most 10% of annual kWh may be estimated |
| `max_owner_question_rounds` | 2 | Then escalate to the founder |
| `worth_it` | 5 years | Maximum base-case payback |
| `affordability` | 0.80 | Maximum share of savings that loan repayments may use |
| `min_dscr_low_case` | 1.10 | Savings must still cover repayments in the low case |
| `max_savings_range_width` | 0.50 | Low-to-high range too wide means too uncertain to recommend |
| `min_eligibility_evidence` | 1.0 | "Likely eligible" needs every criterion evidenced |
| `min_options_shown` | 2 | Always show at least two financing options |
| `review_days` | 180 | Maximum age of a sourced input before it is stale |

---

## Verification

- **Automated tests** cover bill parsing, the QA flags, gates, the savings revision rule, financing, reporting, reviewer actions and owner screens. Run `python -m pytest -q`.
- **Answer-key tests** compare parser and QA output against known injected errors in the synthetic bills (a missing month, a duplicate, a kWh/MWh mix-up and a spike). The pipeline never reads the answer key.
- **A bug found and fixed.** In one run, the red-team response replaced the low and high cases with base values, the range-width gate passed trivially, and the verdict flipped to "recommended". The fix keeps low and high at their configured bounds, re-runs every gate after a revision, and rejects any revision that improves a result. A regression test covers it.
- **A leak caught by the harness.** The number-trace check flagged a config-derived "S$30m" that had been written into a pack. Reports now use generic wording and a test guards it.
- **Stop rules observed.** Runs stopped on missing LLM configuration, missing config values and insufficient bills, each with a plain-language message.
- **Recovery.** Corrections and lessons are plain files under version control, so a bad lesson or edit can be reverted with Git.

---

## Current constraints

Read these before relying on any output.

**Data**
- Only synthetic data has been used. No real SME bills and no lender validation.
- The tested user journey is **Singapore**. A Thailand config and synthetic case exist but are not part of the verified user test.
- The bill parser expects text-based PDFs in English. Scanned or photographed bills are not supported.

**Inputs and assumptions**
- Solar capex, yield, self-consumption, opex, roof area per kWp, loan share and tenor are **founder estimates** informed by published ranges and installer figures. Yield has no independent source.
- **Interest rates are proxies**, not bank quotes. Any financing verdict that depends on one stays "uncertain", and eligibility criteria that need manual confirmation are never assumed met.
- Singapore export credit is a proxy from wholesale prices, and Thailand assumes no export.
- Savings use year-one figures with a single tariff. No degradation, tariff escalation, or time-of-use pricing.
- Gate thresholds are founder judgment, not lender policy.

**Behaviour**
- With the current input ranges, Singapore case 2 passes the range-width gate (0.3671 against the 0.5 limit) and runs financing. A case can still end as "not recommended now" when another savings gate fails; that is the intended refusal, and financing is then skipped.
- Documented verification runs in **mock mode**. Mock mode runs the real parser, tools, gates and harness, but not a live language model reading the PDFs.

**Scope**
- Scope 2 (purchased electricity) only. No Scope 1 or Scope 3.
- Rooftop PV is the only modelled project. Efficiency projects appear in eligibility lists but are not modelled.
- The quarterly monitoring run is not built.

**Product and operations**
- `REVIEWER_MODE` is a local switch, not authentication. There is a single reviewer, file-based storage and no hosting.
- Referral-fee, advice, data-protection and model-governance rules have not been checked for any market.
- Enercred recommends and never approves. Outputs are estimates, not financial advice.

---

## Roadmap

Not built unless ticked.

### Next: make the evidence stronger
- [ ] Replace proxy rates with bank quotes and installer quotes for capex, yield and opex
- [ ] Narrow the yield and self-consumption ranges with a site-specific solar simulation
- [ ] Run the live-model path on real PDFs and record accuracy and cost
- [ ] Run the Thailand case end to end
- [ ] Quarterly monitoring run: new bills, actual versus plan, refreshed catalogue
- [ ] GitHub Actions to run the tests on every push

### Then: widen the product
- [ ] Support scanned bills and photos, and Thai and Bahasa bills
- [ ] Time-of-use tariffs, degradation and tariff escalation
- [ ] Efficiency retrofits and battery storage as modelled projects
- [ ] Customer questionnaire answers drawn from the baseline
- [ ] Reviewer queue with several reviewers and real authentication
- [ ] Lender-side portfolio view: files, data-confidence mix, exceptions

### Later: scale
- [ ] Scope 1 and Scope 3 estimates
- [ ] Accounting-software integration for bill intake
- [ ] Pool-ready data fields so small green loans can be grouped consistently
- [ ] Regulatory review in each market, then hosted pilots with a lender

### Business model (hypothesis, untested)
Free to the SME, with a lender or programme paying per qualified file. Neutrality safeguards: always show at least two options, rank by cost to the SME, and disclose any referral fee.

---

## Quickstart

Requirements: Python 3.9+ and the packages in `requirements.txt`.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

In `.env`, set mock mode (no API key needed):

```text
APP_MOCK_LLM=1
```

Live-model runs additionally need `LLM_MODEL` and `LLM_API_KEY`. Never commit `.env`.

### Run the customer site

```bash
python -m streamlit run app.py --server.port 8501 --server.address localhost --server.headless true
```

### Run the founder reviewer (second terminal)

```bash
REVIEWER_MODE=1 python -m streamlit run app.py --server.port 8502 --server.address localhost --server.headless true
```

The reviewer view is a local prototype switch, not access control.

### Run the pipeline from the command line

```bash
python run.py run --case cases/synthetic/sg_demo_sme_2 --market singapore --mock-llm
python run.py review --run runs/<run_folder> --show
```

### Run the tests

```bash
python -m pytest -q
```

---

## Configuration

| File | Holds |
|---|---|
| `config/singapore.yaml` | Grid factor, tariff, PV assumptions and the financing catalogue for Singapore |
| `config/thailand.yaml` | The same for Thailand |
| `config/gates.yaml` | The founder's thresholds |

Every entry has a `value`, a `source` and an `effective_date`, and may carry a `verified_on` date. `config_validator.py` stops the run if any entry is blank, unsourced, stale, dated in the future, or out of order (for example, low above base).

## Dependencies

See `requirements.txt`. The main ones are Streamlit, ReportLab, PyYAML, python-dotenv, a PDF text reader for bill parsing, and pytest.

## File guide

| Path | What it is |
|---|---|
| `app.py` | Streamlit customer site and founder reviewer; UI only |
| `pipeline.py` | Public entry point: `run_case(...)` |
| `run.py` | Command-line runner and review commands |
| `agents/` | Agent implementations and the orchestrator |
| `prompts/` | One prompt file per agent |
| `tools.py` | Deterministic calculations: parsing, completeness, sizing, PV model, loan comparison |
| `config/` | Market settings and gates, each value with source and date |
| `config_validator.py` | Blocks runs on invalid config |
| `reporting.py` | Deterministic owner summary and application pack rendering |
| `review.py` | Founder review: queue, evidence, approve, edit, reject |
| `lessons_store.py`, `lessons/` | Corrections and approved lessons |
| `web_support.py` | App helpers: status mapping, display safety |
| `cases/synthetic/` | Synthetic Singapore and Thailand cases |
| `runs/` | Run folders, logs and drafts (ignored by Git except the sample run) |
| `scripts/` | Synthetic case generation and utilities |
| `docs/` | Company brief, team and workflow, configuration and verification notes |
| `tests/` | Automated tests |
| `AGENTS.md`, `opencode.json`, `.opencode/skills/` | Development brief, permissions and skills used with OpenCode while building |

## Data and safety

- Only synthetic data is checked in. Never commit real SME data or credentials.
- `.env`, real case data, raw bills and local uploads are excluded by `.gitignore`.
- Uploaded files go to a temporary folder and are deleted after the run.
- Outputs carry a synthetic label when the bills are marked synthetic.
- Estimates only, not financial advice. No lender approval is implied.

## Sources

Figures in [Why Enercred exists](#why-enercred-exists) are as reported in the studies named and were gathered in December 2026. Check the originals before citing them.

- PwC and Gprnt study of Singapore SMEs, as reported by Eco-Business (2025)
- ICC–Sage global SME climate finance survey
- OECD note on SME sustainable finance
- Enterprise Singapore: EFS-Green
- Published studies of SME shares in green lending in China and Europe

## Repository

GitHub (public): <https://github.com/piamkerdted/sme-loan-navigator>

Built by **Kanitnuch Kerdted**, *AI Coding in Finance*, Fall 2026.