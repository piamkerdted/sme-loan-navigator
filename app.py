"""Local Streamlit owner app. No business logic here."""

from __future__ import annotations

import logging
from pathlib import Path

import streamlit as st

from agents.base import load_env
import pipeline
from web_support import (
    AGENT_STEPS,
    MAX_UPLOAD_BYTES,
    cleanup_temp_case,
    config_validation_errors,
    create_temp_case,
    env_mock_llm,
    final_pack_paths,
    friendly_error_message,
    list_markets,
    load_financing_table,
    load_owner_questions,
    make_progress_callback,
    missing_llm_config,
    owner_notes,
    read_status,
    review_details,
    sanitize_display_text,
    save_owner_answers,
    status_screen,
    savings_verdict,
    validate_upload,
)

load_env(override=False)

APP_LOG = Path(".tmp_uploads/app.log")
APP_LOG.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(filename=str(APP_LOG), level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _log(event: str, **fields):
    # Never log file names or file contents.
    safe = {k: v for k, v in fields.items() if k not in {"filename", "file_name", "content", "files"}}
    logging.info("%s %s", event, safe)


def _init_state():
    st.session_state.setdefault("run_dir", None)
    st.session_state.setdefault("temp_case_dir", None)
    st.session_state.setdefault("run_in_progress", False)
    st.session_state.setdefault("progress", {k: "waiting" for k, _ in AGENT_STEPS})
    st.session_state.setdefault("last_error", "")
    st.session_state.setdefault("owner_question_round", 0)
    st.session_state.setdefault("owner_answers", {})


def _set_progress(agent: str, state: str):
    # Map internal agent names to visible steps.
    step_map = {
        "intake": "intake",
        "qa_redteam:qa": "qa_redteam:qa",
        "savings": "savings",
        "qa_redteam:challenge": "qa_redteam:challenge",
        "financing": "financing",
        "reporter": "reporter",
    }
    key = step_map.get(agent)
    if key:
        st.session_state.progress[key] = state
        # when QA starts, mark previous done as done etc.
        if state == "running":
            seen = False
            for step_key, _ in AGENT_STEPS:
                if step_key == key:
                    seen = True
                    continue
                if not seen and st.session_state.progress.get(step_key) == "waiting":
                    st.session_state.progress[step_key] = "done"


def _render_progress():
    st.subheader("Progress")
    cols = st.columns(len(AGENT_STEPS))
    labels = {"waiting": "Waiting", "running": "Running", "done": "Done"}
    for col, (key, label) in zip(cols, AGENT_STEPS):
        state = st.session_state.progress.get(key, "waiting")
        col.metric(label, labels.get(state, "Waiting"))


def _run_case(case_dir: Path, market: str, owner_answers=None, question_round: int = 0):
    run_dir_holder = {"path": st.session_state.get("run_dir")}

    def cb(agent: str, state: str):
        _set_progress(agent, state)
        if run_dir_holder.get("path"):
            # callback from pipeline may also write status.json
            pass

    run_path = pipeline.run_case(
        str(case_dir),
        market,
        mock_llm=env_mock_llm(),
        owner_answers=owner_answers,
        progress_callback=cb,
        pause_for_input=True,
        question_round=question_round,
    )
    st.session_state.run_dir = run_path
    run_dir_holder["path"] = run_path
    return run_path


def _render_setup_blockers(errors: dict[str, list[str]]):
    st.error("Setup is incomplete. A team member needs to finish setup before this can run.")
    st.caption("Developer setup details (no values changed by the app):")
    for name, items in errors.items():
        st.write(f"**{name}**")
        for item in items[:15]:
            st.write(f"- {item}")
        if len(items) > 15:
            st.write(f"- ... and {len(items) - 15} more")


def _render_footer_note(mock_on: bool):
    st.caption(f"Mock mode: {'on' if mock_on else 'off'}")


def _render_llm_config_blocker(missing: list[str]):
    st.error("The app is not ready to run in live mode yet.")
    st.write(
        "Mock mode is off, but some required setup details for the AI service are missing. "
        "A team member needs to finish setup before this check can run."
    )
    st.caption("Developer setup details (names only; no values shown):")
    st.write("Missing: " + ", ".join(missing))
    st.write(
        "To run locally without the AI service, set `APP_MOCK_LLM=1` in `.env` or in the command line."
    )


def _render_needs_input(run_dir: str):
    st.warning("We need a few more details from you before we can continue.")
    questions = load_owner_questions(run_dir)
    if not questions:
        st.info("Please refresh to check for the latest questions.")
        return
    for note in owner_notes(run_dir):
        st.write(sanitize_display_text(note))
    with st.form("owner_questions_form"):
        answers = {}
        for q in questions:
            qid = str(q.get("id"))
            label = sanitize_display_text(str(q.get("question") or "Please provide more details."))
            answers[qid] = st.text_input(label, key=f"q_{qid}")
        submitted = st.form_submit_button("Send answers")
    if submitted:
        save_owner_answers(run_dir, answers)
        # Accumulate answers so reruns (new run folders) can reuse them.
        current = dict(st.session_state.get("owner_answers") or {})
        current.update({k: v for k, v in answers.items() if str(v).strip() != ""})
        st.session_state.owner_answers = current
        st.session_state.owner_question_round = int(st.session_state.get("owner_question_round", 0)) + 1
        st.session_state.run_in_progress = True
        try:
            case_dir = st.session_state.get("temp_case_dir")
            if not case_dir:
                st.session_state.last_error = "This session expired. Please upload your bills and run the check again."
            else:
                _run_case(
                    Path(case_dir),
                    st.session_state.get("market", "singapore"),
                    owner_answers=current,
                    question_round=st.session_state.owner_question_round,
                )
        except Exception as e:
            _log("rerun_error", error_type=type(e).__name__)
            st.session_state.last_error = friendly_error_message(e)
        finally:
            st.session_state.run_in_progress = False
            latest = st.session_state.get("run_dir")
            status = read_status(latest) if latest else {}
            if status_screen(status.get("status")) != "needs_input":
                cleanup_temp_case(st.session_state.get("temp_case_dir"))
                st.session_state.temp_case_dir = None
        st.rerun()


def _render_blocked(status: dict):
    st.error("We could not finish this check yet.")
    st.write(sanitize_display_text(status.get("message") or "Some information is missing. Please check your bills and details, then try again."))
    items = status.get("owner_message_items") or []
    if items:
        st.write("What we found:")
        for item in items:
            st.write(f"- {sanitize_display_text(str(item))}")
    st.write("What you can do next:")
    st.write("- Make sure you uploaded clear electricity bills for the full year.")
    st.write("- Check the details you entered (roof area, business size, and local ownership).")
    st.write("- Try again after adding the missing information.")


def _render_review_details(run_dir: str):
    details = review_details(run_dir)
    st.write(f"Savings result: {sanitize_display_text(details['verdict']) or 'not available yet'}")
    for reason in details["reasons"]:
        st.write(f"- {sanitize_display_text(str(reason))}")
    if details["challenge_response"]:
        st.write("Checks and answers:")
        for item in details["challenge_response"]:
            if not isinstance(item, dict):
                continue
            message = sanitize_display_text(str(item.get("message") or "A check was raised."))
            response = sanitize_display_text(str(item.get("response") or "No response was recorded."))
            st.write(f"- {message} — {response}")
    if details["financing_verdicts"]:
        st.write("Financing verdicts:")
        for item in details["financing_verdicts"]:
            st.write(
                f"- {sanitize_display_text(item['option'])}: "
                f"{sanitize_display_text(item['verdict'])}"
                + (f" (rate basis: {sanitize_display_text(item['rate_basis'])})" if item["rate_basis"] else "")
            )
    for skip in details["stage_skips"]:
        if isinstance(skip, dict):
            stage = sanitize_display_text(str(skip.get("stage") or "a stage"))
            reason = sanitize_display_text(str(skip.get("reason") or "did not run"))
            st.write(f"- Skipped {stage}: {reason}")


def _render_pending_review(run_dir: str):
    st.info("A reviewer is checking your results.")
    st.write("Your draft is saved. You can come back and press Refresh to see if it is ready.")
    _render_review_details(run_dir)
    if st.button("Refresh"):
        st.rerun()


def _render_rejected(status: dict, run_dir: str | None = None):
    st.error("This result could not be released.")
    reason = status.get("reason") or status.get("message")
    if not reason and run_dir:
        from web_support import read_run_log
        log = read_run_log(run_dir)
        reason = ((log.get("review") or {}).get("reason"))
    reason = sanitize_display_text(reason or "A reviewer asked for changes before this can be shared.")
    st.write(f"Reason: {reason}")


def _render_ready(run_dir: str):
    st.success("Your results are ready.")
    finals = final_pack_paths(run_dir)
    owner_path = finals.get("owner_summary")
    pack_path = finals.get("application_pack")
    pdf_path = finals.get("owner_summary_pdf")

    if not owner_path or not pack_path:
        st.warning("The final result files are not available yet. Please refresh later.")
        return

    owner_text = sanitize_display_text(owner_path.read_text(encoding="utf-8"))
    st.subheader("Your summary")
    st.markdown(owner_text)
    _render_review_details(run_dir)

    verdict = savings_verdict(run_dir)
    if verdict == "not recommended now":
        st.subheader("Why this is not recommended now")
        st.write("Based on the information available, this does not look like a good fit right now. The summary above explains why and what could help.")
    else:
        st.subheader("Financing comparison")
        rows = load_financing_table(run_dir)
        if rows:
            safe_rows = []
            for row in rows:
                safe_rows.append({k: sanitize_display_text(str(v)) for k, v in row.items()})
            st.table(safe_rows)
        else:
            st.write("No financing comparison is available for this result.")

    st.subheader("Downloads")
    with open(owner_path, "rb") as fh:
        st.download_button("Download owner summary (Markdown)", data=fh.read(), file_name="owner_summary.md")
    with open(pack_path, "rb") as fh:
        st.download_button("Download application pack (Markdown)", data=fh.read(), file_name="application_pack.md")
    if pdf_path:
        with open(pdf_path, "rb") as fh:
            st.download_button("Download owner summary (PDF)", data=fh.read(), file_name="owner_summary.pdf")


def main():
    st.set_page_config(page_title="Energy Saving Loan Navigator", layout="wide")
    _init_state()

    st.title("Energy Saving Loan Navigator")
    st.info("Synthetic demo data only. Estimates, not financial advice. No lender approval is implied.")

    with st.expander("What these words mean"):
        st.write("**Payback**: how long it may take for savings to cover the upfront cost.")
        st.write("**Savings range**: a low-to-high estimate, because real savings can change.")
        st.write("**Loan repayments**: the money you pay back each month for a loan.")

    mock_on = env_mock_llm()

    errors = config_validation_errors()
    if errors:
        _render_setup_blockers(errors)
        _render_footer_note(mock_on)
        return

    missing_llm = [] if mock_on else missing_llm_config()
    if missing_llm:
        _render_llm_config_blocker(missing_llm)

    markets = list_markets()
    market = st.selectbox("Market", options=markets, index=0 if markets else None)
    st.session_state.market = market

    st.subheader("Upload your bills")
    uploaded = st.file_uploader(
        "Electricity bills (PDF, PNG, or JPG)",
        type=["pdf", "png", "jpg", "jpeg"],
        accept_multiple_files=True,
        disabled=st.session_state.run_in_progress,
    )
    upload_errors = []
    total_size = 0
    for f in uploaded or []:
        size = getattr(f, "size", 0) or 0
        total_size += size
        err = validate_upload(f.name, size)
        if err:
            upload_errors.append(err)
    if total_size > 50 * 1024 * 1024:
        upload_errors.append("Total upload size is too large. Please upload fewer or smaller files.")
    for err in sorted(set(upload_errors)):
        st.error(err)

    st.subheader("Business details")
    c1, c2 = st.columns(2)
    with c1:
        roof_area = st.number_input("Roof area (m²)", min_value=0.0, value=0.0, step=1.0)
        employees = st.number_input("Number of employees", min_value=0, value=0, step=1)
        local_share = st.number_input("Local ownership (%)", min_value=0.0, max_value=100.0, value=0.0, step=1.0)
    with c2:
        annual_revenue = st.number_input("Annual revenue", min_value=0.0, value=0.0, step=1000.0)
        project_type = st.text_input("Project type", value="rooftop_pv")

    consent = st.checkbox("These files are anonymised and I have permission to use them.")

    can_run = bool(consent and uploaded and not upload_errors and market and not st.session_state.run_in_progress)
    run_clicked = st.button("Run check", disabled=not can_run)

    if run_clicked:
        st.session_state.last_error = ""
        if not missing_llm:
            st.session_state.run_in_progress = True
            st.session_state.progress = {k: "waiting" for k, _ in AGENT_STEPS}
            st.session_state.owner_question_round = 0
            st.session_state.owner_answers = {}
            temp_case = None
            succeeded = False
            try:
                owner_info = {
                    "roof_area_m2": roof_area,
                    "employees": int(employees),
                    "local_shareholding_pct": local_share / 100.0 if local_share > 1 else local_share,
                    "annual_revenue": annual_revenue,
                    "project_type": project_type.strip() or "rooftop_pv",
                    "synthetic": False,
                }
                uploads_payload = [{"name": f.name, "data": f.getvalue()} for f in uploaded]
                temp_case = create_temp_case(owner_info, uploads_payload)
                st.session_state.temp_case_dir = str(temp_case)
                _log("run_started", market=market, upload_count=len(uploads_payload))
                run_path = _run_case(temp_case, market, owner_answers=None, question_round=0)
                st.session_state.run_dir = run_path
                succeeded = True
                _log("run_finished", status=read_status(run_path).get("status"))
            except Exception as e:
                _log("run_failed", error_type=type(e).__name__)
                st.session_state.last_error = friendly_error_message(e)
            finally:
                st.session_state.run_in_progress = False
                latest = st.session_state.get("run_dir")
                status = read_status(latest) if latest else {}
                # Keep the uploaded bills while we may still need owner answers.
                if not succeeded or status_screen(status.get("status")) != "needs_input":
                    cleanup_temp_case(temp_case)
                    st.session_state.temp_case_dir = None
            st.rerun()

    _render_progress()

    if st.session_state.last_error:
        st.error(st.session_state.last_error)

    run_dir = st.session_state.get("run_dir")
    if not run_dir:
        _render_footer_note(mock_on)
        return

    status = read_status(run_dir)
    screen = status_screen(status.get("status", ""))
    st.caption(f"Run reference: {Path(run_dir).name}")

    if screen == "processing":
        st.info("We are checking your bills and preparing your result.")
        if st.button("Refresh status"):
            st.rerun()
    elif screen == "needs_input":
        _render_needs_input(run_dir)
    elif screen == "blocked":
        _render_blocked(status)
    elif screen == "pending_review":
        _render_pending_review(run_dir)
    elif screen == "rejected":
        _render_rejected(status, run_dir)
    elif screen == "ready":
        _render_ready(run_dir)
    else:
        st.error(friendly_error_message(status.get("message")))
        _log("ui_error_state", status=status.get("status"))

    _render_footer_note(mock_on)


if __name__ == "__main__":
    main()
