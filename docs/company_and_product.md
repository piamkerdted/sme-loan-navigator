# Enercred: company and product brief

**Turning energy data into credit access.**

> Course prototype for *AI Coding in Finance* (Fall 2026) · built by **Kanitnuch Kerdted** · synthetic data only · estimates, not financial advice

## Company

Enercred is an AI-native company prototype. A team of agents reads a small business's electricity bills, sizes a rooftop solar project, stress-tests the savings, compares financing routes, and hands a lender-ready pack to a human founder for approval. The customer sees nothing until the founder approves.



The company is a prototype built for the AICoding in Finance final project.
It runs locally and uses synthetic data.

## Customer

The customer is an SME owner or finance manager at a small manufacturer with
metered grid electricity and a usable roof, in Singapore or Thailand.

A concrete example: a 45-person precision-engineering shop in Singapore paying
about S$150,000 a year for electricity. A large customer has asked for
emissions data, and the owner suspects rooftop solar would cut the bill. The
shop has no sustainability team and little time.

The prototype targets "trigger SMEs": firms with a reason to act, such as a
customer or bank asking for emissions data, electricity as a significant cost,
or an equipment purchase already planned.

The owner is not a finance specialist. Output must be readable without jargon.

## Problem

An SME owner usually gets three disconnected things:

1. Electricity bills that are hard to total and often contain errors.
2. An installer quote with a single optimistic savings number.
3. A list of loan products with different rates, fees and criteria.

Nothing connects the bill to the savings to the loan. The owner cannot tell
which number is measured, which is estimated, and which is assumed.

## Product

Enercred runs a repeatable workflow:

1. Read the bills and build a baseline.
2. Check the data and ask the owner only for what is genuinely missing.
3. Size a rooftop solar system and model low/base/high savings.
4. Red-team the result and answer each challenge.
5. Compare financing options when the savings case is recommended.
6. Hold the result for founder review.
7. Release the owner summary and application pack only after approval.

The product recommends. It never says a loan is approved or guaranteed.

## What the customer receives

- **Owner summary:** the recommendation in plain words, the reasons, the
  savings range, payback, and the best loan option if one passes.
- **Application pack:** the baseline and source trail, QA resolutions,
  challenges and answers, savings checks, assumptions, financing comparison,
  and the criteria still to confirm with a lender.

Both state: estimates only, not financial advice, and no lender approval is
implied.

## How quality is judged

- **Traceability:** every displayed number comes from a bill, a config entry
  with a source and effective date, or a deterministic tool result.
- **Honesty about uncertainty:** low/base/high ranges, estimated tags, and
  explicit reasons when a result is not recommended.
- **Gate discipline:** thresholds come from `config/gates.yaml`, not an
  agent's opinion.
- **No overclaiming:** verdicts are `likely`, `uncertain`, or `not eligible`.
  The words `approved` and `guaranteed` are banned outside quoted product names.
- **Repeatability:** synthetic cases and automated tests reproduce results.
- **Human review:** the founder approves, rejects, or edits before release.

## Scope and constraints

Prototype scope:

- Singapore and Thailand market configs,
- rooftop PV and energy-efficiency project types,
- synthetic bills and owner details,
- local Streamlit delivery,
- founder review and plain-language owner output.

Current constraints:

- Only synthetic data has been used. No real SME bills and no lender validation.
- The tested user journey is Singapore. The Thailand config and synthetic case
  exist but are not part of the verified user test.
- The bill parser expects text-based PDFs in English. Scanned or photographed
  bills are not supported.
- Interest rates are proxies, not bank quotes.
- Gate thresholds are founder judgment, not lender policy.
- Documented verification runs in mock mode.
- Scope 2 (purchased electricity) only.
- Enercred recommends and never approves. Outputs are estimates, not financial
  advice.

Not in scope: real lender APIs or automatic loan decisions, real customer
data, public hosting, and legal or financial advice.
