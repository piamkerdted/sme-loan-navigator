# Enercred: company and product brief

**Tagline:** Turning Energy Data into Credit Access

**Founder and product owner:** Kanitnuch Kerdted

## Company

Enercred is an AI-native financial technology company. Its product helps SMEs
in Southeast Asia turn energy data into something a lender can actually use:
a traceable savings case and a financing comparison.

The company is a prototype built for the AICoding in Finance final project.
It runs locally and uses synthetic data.

## Customer

The customer is an SME owner in Singapore or Thailand who:

- pays significant electricity bills,
- owns or leases a roof that could carry solar,
- is considering a loan for the project,
- does not have an energy analyst or a structured lender pack.

The owner is not a finance specialist. The product must be readable without
jargon.

## Problem

An SME owner usually gets three disconnected things:

1. Electricity bills that are hard to total and often contain errors.
2. An installer quote with a single optimistic savings number.
3. A list of loan products with different rates, fees and criteria.

Nothing connects the bill to the savings to the loan. The owner cannot tell
which number is measured, which is estimated, and which is simply assumed.

## Product

Enercred produces a repeatable, reviewable workflow:

- a bill baseline with coverage, duplicates, unit corrections and QA flags,
- a sized rooftop PV case with low, base and high savings,
- gate results that show what passed and what did not,
- a red-team challenge and a documented response,
- a loan comparison with eligibility criteria and proxy-rate labels,
- a founder-reviewed owner summary and application pack.

The product recommends. It never says a loan is approved or guaranteed.

## What the customer receives

- **Owner summary:** the recommendation in plain words, the reasons, the
  savings range, payback, and the best loan option if one passes.
- **Application pack:** the baseline and source trail, QA resolutions,
  challenges and answers, savings checks, assumptions, financing comparison,
  and the criteria still to confirm with a lender.

Both documents state: estimates only, not financial advice, and no lender
approval is implied.

## How quality is judged

- **Traceability:** every displayed number comes from a bill, a config entry
  with a source and effective date, or a deterministic tool result.
- **Honesty about uncertainty:** low/base/high ranges, estimated tags, and
  explicit reasons when a result is not recommended.
- **Gate discipline:** thresholds come from `config/gates.yaml`, not from an
  agent's opinion.
- **No overclaiming:** verdicts are `likely`, `uncertain`, or `not eligible`.
  The words `approved` and `guaranteed` are banned outside quoted product names.
- **Repeatability:** synthetic cases and automated tests reproduce results.
- **Human review:** the founder approves, rejects, or edits before release.

## Scope

Prototype scope:

- Singapore and Thailand market configs,
- rooftop PV and energy-efficiency project types,
- synthetic bills and owner details,
- local Streamlit delivery,
- founder review and plain-language owner output.

Not in scope:

- real lender APIs or automatic loan decisions,
- real customer data,
- public hosting,
- legal or financial advice.
