# sme-loan-navigator
SME loan application tool turning electricity bills into a cost-ranked comparison of financing routes

## Run the app locally (Step 10)

This app is local-only. Do not deploy it, add hosting/tunnel config, or expose it publicly.

1. Install dependencies (do this yourself):
   - `pip install -r requirements.txt`
2. Set mock mode in your local `.env` (do not commit `.env`):
   - `APP_MOCK_LLM=1`
3. Run the app bound to localhost only:
   - `streamlit run app.py --server.address localhost --server.headless true`

Reviewer view:
- Set `REVIEWER_MODE=1` to show the founder reviewer on the site.
- This is a local prototype switch, not real access control. Do not rely on it to protect data.

Notes:
- The app is a thin UI: it calls `pipeline.run_case` and reads files from the run folder. No business logic is in `app.py`.
- Uploads are stored in a temporary folder and deleted after the run finishes or fails (kept only while waiting for your answers). Only run outputs are kept.
- The final owner summary/application pack is shown only after founder approval (`python run.py review --run <run_folder> --approve`).
