# Enercred

**Turning Energy Data into Credit Access**

Built by **Kanitnuch Kerdted**.

## What Enercred is

Enercred is an AI-native company prototype that helps small and medium-sized
enterprises (SMEs) in Southeast Asia turn their electricity bills into a
solar savings case, a financing comparison, and a lender-ready pack.

The prototype is a local Streamlit application backed by a team of agents and
deterministic Python tools. It recommends; it never approves a loan.

## Customer

SME owners in Singapore and Thailand who are considering rooftop solar and
need to understand:

- what their bills actually say,
- how much solar could save,
- which loan options exist,
- what a lender would still need to confirm.

## The problem

Electricity bills are messy: months are missing, bills are duplicated, units
switch between kWh and MWh, and tariffs change. Solar quotes are optimistic,
and loan terms are hard to compare. An SME owner can end up with a confident
number that no one can trace back to a bill or a source.

## The product

Enercred runs a repeatable workflow:

1. Read the bills and build a baseline.
2. Check the data and ask the owner only for what is genuinely missing.
3. Size a rooftop solar system and model low/base/high savings.
4. Red-team the result and answer each challenge.
5. Compare financing options when the savings case is recommended.
6. Hold the result for founder review.
7. Release the owner summary and application pack only after approval.

## What the customer receives

- An **owner summary** in plain language: the recommendation, the reasons,
  the expected savings range, and the financing view.
- An **application pack** with the baseline, checks, assumptions, loan
  comparison, and criteria still to confirm with a lender.
- A clear statement that these are estimates, not financial advice, and that
  no lender approval is implied.

## How quality is judged

- Every number comes from a bill, a sourced config entry, or a deterministic
  tool result. Agents never type their own figures.
- Every figure carries a tag (`measured`, `estimated`, `assumed`) and a source.
- Thresholds live in `config/gates.yaml`.
- The test suite covers parsing, gates, savings revision, financing, reporting,
  reviewer actions, and owner screens.
- A human founder reviews each run before anything is released.

## Scope

In scope: rooftop PV and energy-efficiency cases, bill baselines, savings
ranges, loan comparison, founder review, and owner-facing reports for
Singapore and Thailand synthetic data.

Out of scope for this prototype: real lender integrations, real customer data,
production hosting, and automatic loan approval.

## Setup

Requirements: Python 3.9+ and the packages in `requirements.txt`.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create a local `.env` (never commit it) with mock mode on:

```text
APP_MOCK_LLM=1
```

## Run

```bash
streamlit run app.py --server.address localhost --server.headless true
```

Reviewer mode on the same local app:

```bash
REVIEWER_MODE=1 streamlit run app.py --server.address localhost --server.headless true
```

`REVIEWER_MODE` is a local prototype switch, not real access control.

Run the pipeline from the command line:

```bash
python run.py run --case cases/synthetic/sg_demo_sme_2 --market singapore --mock-llm
```

Review a pending run:

```bash
python run.py review --run runs/<run_folder> --show
```

## Tests

```bash
python -m pytest -q
```

## Dependencies

See `requirements.txt`. The main ones are Streamlit, ReportLab, PyYAML,
python-dotenv, and pytest.

## File guide

| Path | What it is |
|---|---|
| `app.py` | Streamlit owner app and reviewer view; UI only |
| `pipeline.py` | Public entry point: `run_case(...)` |
| `agents/` | Agent implementations and the orchestrator |
| `agents/orchestrator.py` | Runs the flow, applies gates, writes `run_log.json` and `status.json` |
| `prompts/` | One prompt per agent |
| `tools.py` | Deterministic calculations: parsing, completeness, savings, sizing, loan comparison |
| `config/` | Market settings and `gates.yaml` |
| `cases/synthetic/` | Synthetic Singapore and Thailand cases |
| `runs/` | Run folders, logs and drafts |
| `review.py` | Founder review queue, evidence, approve/reject/edit |
| `reporting.py` | Deterministic owner summary and application pack rendering |
| `plain_language.py` | Shared owner-facing wording |
| `web_support.py` | App helpers: validation, status mapping, display safety |
| `lessons_store.py` | Corrections and approved lessons |
| `scripts/` | Synthetic case generation and project utilities |
| `docs/` | Company, team/workflow, and verification notes |
| `tests/` | Automated tests |

## Repository

GitHub: <https://github.com/piamkerdted/sme-loan-navigator>

## Data and safety

- Only synthetic data is used in the checked-in cases.
- Never commit real SME data or credentials.
- `.env`, real case data, raw bills, and local uploads are excluded by
  `.gitignore`.
- Thai outputs are labelled synthetic.
