# Singapore case 2 test

The end-to-end user journey was tested with **synthetic Singapore case 2** (`cases/synthetic/sg_demo_sme_2`), through the customer website and the founder review.

Case 2 is a **clean control**: twelve complete, consistent bills with no planted problems. It tests the happy path, where the system should run from upload to founder review without false alarms or owner questions. The harder paths (missing month, repeated file, kWh/MWh mix-up, spike) are covered by the stress case, `cases/synthetic/sg_demo_sme`, and by the automated tests.

## How it was run

1. Start the app in mock mode and open the customer site.
2. Select **Singapore**, upload the 12 case bills, enter the business details, tick the consent box and press **Run check**.
3. Watch the six stages move from waiting to running to done.
4. If the bills raise problems, the owner answers short questions. On case 2 none are expected, because the year is complete and consistent.
5. The site shows only "A reviewer is checking your results."
6. The founder reviews the evidence and **approves, edits or rejects** with a reason. Each decision is logged.
7. After approval the owner sees the summary and pack. After a rejection the owner sees the reason.

## What the test demonstrates

| Behaviour | Why it matters |
|---|---|
| Missing or invalid config stops the run before anything is calculated | Harness rule: no unsourced or stale inputs |
| Owner is asked only about genuine data problems, with a round limit | Respects the owner's time and stops endless loops |
| A clean year raises no false alarms | QA does not invent problems, so owners are not asked questions they cannot answer |
| Totals come from deterministic tools and every figure traces to a bill or source | Auditable numbers |
| Red-team challenges the savings case and a revision can never improve a gate | Prevents a "pass" by narrowing the uncertainty the gate measures |
| Financing runs only when savings are recommended | No financing advice on a weak case |
| The customer sees nothing until the founder approves | Human accountability |

## How the case 2 data was generated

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

## Observed result for case 2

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

This is the detailed version of the short Singapore case 2 summary in the README.
