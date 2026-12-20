# Enercred: company and product brief

**Turning energy data into credit access.**

> Course prototype for *AI Coding in Finance* (Fall 2026) · built by **Kanitnuch Kerdted** · synthetic data only · estimates, not financial advice

## Company

Enercred is an AI-native company prototype. A team of agents reads a small business's electricity bills, sizes a rooftop solar project, stress-tests the savings, compares financing routes, and hands a lender-ready pack to a human founder for approval. The customer sees nothing until the founder approves.

A team of agents reads the bills, checks data quality, models low/base/high solar savings, challenges the result, and compares financing options. Deterministic Python tools perform the calculations; the agents interpret inputs and explain results. A human founder sets the assumptions and gates, reviews every run, and approves, edits, or rejects the output before the customer sees it.

Enercred recommends. It does not approve loans or guarantee eligibility.

The prototype was built for the *AI Coding in Finance* final project. It runs locally and uses synthetic data only.

## Customer and users

The primary customer is an SME owner or finance manager at a small manufacturer with metered grid electricity and a usable roof, in Singapore or Thailand.

A representative example is a 45-person precision-engineering shop in Singapore paying about S$150,000 a year for electricity. A large customer has asked for emissions data, and the owner suspects rooftop solar could reduce the bill. The business has no sustainability team and limited time.

Enercred targets SMEs with a reason to act: a customer or bank has requested emissions data, electricity is a significant cost, or an equipment purchase is already planned.

There are three roles:

- **Customer:** uploads 12 months of bills, enters business details, and answers short follow-up questions. Receives a plain-language owner summary and application pack after founder approval.
- **Founder / reviewer:** sets configuration and screening gates; reviews evidence, flags, challenges and financing results; then approves, edits, or rejects each run.
- **Lender:** a downstream reader, not an app user. Receives a standardised, source-traced application pack with outstanding criteria identified.

## Problem

SMEs often face three disconnected tasks:

1. Electricity bills that are difficult to consolidate and may contain data issues.
2. Solar proposals that present savings without making uncertainty clear.
3. Financing options with different costs and eligibility criteria.

The SME is left to connect the bill, potential savings and financing route. It can be difficult to distinguish measured figures from estimates and assumptions.

## Product

Enercred runs a controlled workflow:

1. **Intake:** extracts bill data into structured monthly records with source-file and page references.
2. **Data QA:** checks completeness, duplicates, unit inconsistencies and unusual consumption. It asks the owner only for information that is genuinely missing, with a maximum of two question rounds before escalation.
3. **Solar assessment:** sizes a rooftop PV system and models low/base/high savings using configured assumptions.
4. **Red-team review:** challenges the savings case; the system answers each challenge and re-applies the gates. A revision cannot improve a gate result by narrowing the uncertainty range.
5. **Financing comparison:** when the savings case is recommended, compares the catalogue options, ranks them by total cost to the SME, and checks eligibility evidence. At least two options are shown.
6. **Reporting:** drafts the owner summary and application pack using logged figures.
7. **Founder review:** holds the draft until the founder approves, edits, or rejects it with a reason.

If the evidence is insufficient or a gate fails, Enercred can decline to recommend and explain what needs to change. Financing is skipped when the savings case is not recommended.

## What the customer receives

- **Owner summary:** a plain-language explanation of the result, key reasons, estimated savings range, payback and financing options where applicable.
- **Application pack:** the electricity baseline and source trail, QA flags and resolutions, red-team challenges and responses, savings checks, assumptions, financing comparison, and criteria that still need lender confirmation.

Outputs distinguish evidence from estimates and assumptions. They state that they are estimates only, are not financial advice, and do not imply lender approval.

## User test: Singapore case 2

The clean-control synthetic case `cases/synthetic/sg_demo_sme_2` completed the documented end-to-end journey. It reached `recommended` with 12/12 months of bills and annual consumption of 508,599 kWh. It required no owner questions; three red-team challenges were answered; two financing options were compared; and the founder approval path was exercised.

This is the verified Singapore user journey. The documented verification run uses mock mode: the real parser, tools, gates and harness run, but a live language model does not read the PDFs.

Full detail: `docs/singapore_2_test_case.md`.

## Quality and controls

- **Traceability:** displayed figures must come from a bill, a sourced configuration entry, or a deterministic tool result recorded in the run log.
- **Uncertainty:** low/base/high cases and explicit reasons are used where inputs are estimates or evidence is incomplete.
- **Gate discipline:** thresholds are configured in `config/gates.yaml`; they are founder hypotheses, not lender policy.
- **Config validation:** runs stop if configuration values are blank, unsourced, stale, future-dated or mis-ordered.
- **No overclaiming:** verdicts use `likely`, `uncertain` or `not eligible`; the system must not describe a loan as approved or guaranteed.
- **Human accountability:** the founder reviews every run and decides which corrections become permanent.
- **Repeatability:** synthetic cases and automated tests are used to reproduce and check results.

## Scope and constraints

**Included in the prototype**
- Singapore and Thailand market configurations.
- Synthetic SME details and electricity bills.
- Rooftop solar PV assessment and financing comparison.
- Local Streamlit customer interface and founder reviewer.
- Founder approval before outputs are released.

**Current limitations**
- Only synthetic data has been used; there are no real-SME tests or lender validations.
- Singapore case 2 is the verified end-to-end user test. The Thailand configuration and synthetic case exist but have not been verified end to end.
- The parser supports text-based English PDFs, not scanned bills or photographs.
- Rooftop PV is the only modelled project. Energy-efficiency projects may appear in financing eligibility lists but are not modelled.
- Solar capex, yield, self-consumption, operating costs, roof-area assumptions, loan share and tenor use founder estimates. Yield has no independent source.
- Interest rates are proxies, not bank quotes. Financing results that depend on proxy rates remain uncertain; criteria requiring manual confirmation are not assumed to be met.
- Savings use year-one figures and a single tariff. Degradation, tariff escalation and time-of-use pricing are not modelled.
- Scope 2 purchased-electricity emissions only; Scope 1 and Scope 3 are excluded.
- Quarterly monitoring is not built.
- The reviewer mode is a local switch, not authentication. The prototype has one reviewer, file-based storage and no public hosting.
- Legal, referral-fee, data-protection and model-governance requirements have not been checked for either market.

## Not in scope

Real lender APIs or automatic loan decisions, real customer data, public hosting, scanned or non-English bill processing, energy-efficiency project modelling, and legal or financial advice.

## Product principle

Enercred starts with the SME's practical question—what could rooftop solar save on the electricity bill?—and treats financing as the means to fund a worthwhile project, not as the starting point. It favours standardised evidence and honest uncertainty over confident but unsupported recommendations.