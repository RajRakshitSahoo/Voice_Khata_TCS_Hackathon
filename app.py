"""Voice Khata Ledger — Streamlit application for Indian small-business accounting."""

from __future__ import annotations

import uuid
from typing import Any

import pandas as pd
import streamlit as st

from ai_service import (
    AIServiceError,
    ExtractionError,
    ExtractionResponse,
    MissingAPIKeyError,
    TranscriptionError,
    compute_audio_digest,
    extract_transactions,
    format_detected_language,
    has_gemini_api_key,
    has_sarvam_api_key,
    transcribe_audio_detailed,
)
from database import (
    CustomerAlreadyExistsError,
    DatabaseError,
    DuplicateBatchError,
    DuplicateTransactionError,
    batch_exists,
    create_customer,
    get_customer_summary,
    get_dashboard_metrics,
    init_db,
    list_customer_summaries,
    list_customers,
    list_transactions,
    save_confirmed_transactions,
)
from ledger import (
    TRANSACTION_TYPE_LABELS,
    format_inr,
    generate_reminder,
    validate_pending_transactions,
)

st.set_page_config(
    page_title="Voice Khata Ledger",
    page_icon="📒",
    layout="wide",
    initial_sidebar_state="collapsed",
)

CUSTOM_CSS = """
<style>
    :root {
        --vk-primary: #0F5132;
        --vk-primary-light: #E8F5EE;
        --vk-accent: #B45309;
        --vk-bg-card: #FFFFFF;
        --vk-border: #E2E8F0;
        --vk-text-muted: #475569;
    }

    .block-container {
        padding-top: 1.25rem;
        padding-bottom: 2.5rem;
        max-width: 1200px;
    }

    .vk-header {
        background: linear-gradient(135deg, #0F5132 0%, #146C43 100%);
        color: #FFFFFF;
        padding: 1.15rem 1.4rem;
        border-radius: 14px;
        margin-bottom: 1rem;
        display: flex;
        flex-wrap: wrap;
        justify-content: space-between;
        align-items: center;
        gap: 0.75rem;
        box-shadow: 0 4px 14px rgba(15, 81, 50, 0.14);
    }

    .vk-header h1 {
        margin: 0;
        font-size: 1.55rem;
        font-weight: 700;
        color: #FFFFFF;
        letter-spacing: -0.01em;
    }

    .vk-subtitle {
        margin: 0.2rem 0 0 0;
        font-size: 0.9rem;
        color: #D1FAE5;
    }

    .vk-badge {
        display: inline-block;
        padding: 0.3rem 0.7rem;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        background: rgba(255, 255, 255, 0.16);
        color: #FFFFFF;
        border: 1px solid rgba(255, 255, 255, 0.25);
    }

    .vk-badge-warn {
        background: #FEF3C7;
        color: #92400E;
        border-color: #F59E0B;
    }

    .vk-kpi-card {
        background: var(--vk-bg-card);
        border: 1px solid var(--vk-border);
        border-left: 4px solid var(--vk-primary);
        border-radius: 12px;
        padding: 0.9rem 1rem;
        margin-bottom: 0.6rem;
        box-shadow: 0 1px 3px rgba(15, 23, 42, 0.05);
    }

    .vk-kpi-label {
        font-size: 0.8rem;
        font-weight: 600;
        color: var(--vk-text-muted);
        text-transform: uppercase;
        letter-spacing: 0.03em;
    }

    .vk-kpi-value {
        font-size: 1.45rem;
        font-weight: 700;
        color: #0F172A;
        font-variant-numeric: tabular-nums;
        margin-top: 0.2rem;
    }

    .vk-kpi-sub {
        font-size: 0.78rem;
        color: var(--vk-text-muted);
        margin-top: 0.15rem;
    }

    .stTabs [data-baseweb="tab-list"] {
        gap: 0.35rem;
        flex-wrap: wrap;
    }

    .stTabs [data-baseweb="tab"] {
        border-radius: 8px;
        padding: 0.45rem 0.9rem;
        font-weight: 600;
    }

    @media (max-width: 768px) {
        .block-container {
            padding-left: 0.85rem;
            padding-right: 0.85rem;
            padding-top: 0.75rem;
        }
        .vk-header {
            padding: 1rem;
        }
        .vk-header h1 {
            font-size: 1.25rem;
        }
        .vk-kpi-value {
            font-size: 1.2rem;
        }
    }
</style>
"""


def _init_session_state() -> None:
    defaults: dict[str, Any] = {
        "current_transcript": "",
        "stt_detected_language": "",
        "stt_confidence": None,
        "stt_mode_used": "",
        "transcript_confirmed": False,
        "transcription_cache": {},
        "last_transcribed_digest": None,
        "duplicate_stt_skipped": False,
        "detected_language": "",
        "global_uncertainty": "",
        "pending_rows": [],
        "pending_batch_id": uuid.uuid4().hex,
        "editor_version": 0,
        "confirmed_batches": set(),
        "last_save_summary": None,
        "shop_name": "My Kirana Store",
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def _status_label(balance_paise: int) -> str:
    if balance_paise > 0:
        return "Due"
    if balance_paise < 0:
        return "Advance"
    return "Settled"


def _tx_type_display(tx_type: str) -> str:
    return TRANSACTION_TYPE_LABELS.get(tx_type, tx_type)


def _extraction_to_editor_rows(extraction: ExtractionResponse) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in extraction.transactions:
        rows.append(
            {
                "include": True,
                "customer_name": item.customer_name or "",
                "type": item.transaction_type or "credit",
                "amount_rupees": float(item.amount_rupees) if item.amount_rupees is not None else None,
                "needs_review": bool(item.is_uncertain),
                "uncertainty_reason": item.uncertainty_reason or "",
                "source_segment": item.source_segment or extraction.original_transcript,
            }
        )
    return rows


def _load_extraction_into_state(extraction: ExtractionResponse) -> None:
    st.session_state["current_transcript"] = extraction.original_transcript
    st.session_state["detected_language"] = extraction.detected_language
    st.session_state["global_uncertainty"] = extraction.global_uncertainty
    st.session_state["pending_rows"] = _extraction_to_editor_rows(extraction)
    st.session_state["pending_batch_id"] = uuid.uuid4().hex
    st.session_state["editor_version"] += 1
    st.session_state["last_save_summary"] = None


def _render_header(sarvam_ready: bool, gemini_ready: bool) -> None:
    all_ready = sarvam_ready and gemini_ready
    badge_cls = "vk-badge" if all_ready else "vk-badge vk-badge-warn"
    if all_ready:
        badge_txt = "Sarvam Saaras v4 + Gemini Ready"
    elif not sarvam_ready and not gemini_ready:
        badge_txt = "API Keys Required"
    elif not sarvam_ready:
        badge_txt = "Sarvam API Key Required"
    else:
        badge_txt = "Gemini API Key Required"
    st.markdown(
        f"""
        <div class="vk-header">
            <div>
                <h1>📒 Voice Khata Ledger</h1>
                <p class="vk-subtitle">वॉयस खाता लेजर • ভয়েস খাতা লেজার — Simple Voice Accounting</p>
            </div>
            <span class="{badge_cls}">{badge_txt}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_sidebar() -> None:
    with st.sidebar:
        st.subheader("Store Settings")
        st.session_state["shop_name"] = st.text_input(
            "Shop / Business Name",
            value=st.session_state["shop_name"],
            help="Used in polite customer payment reminders.",
        )
        st.divider()
        if has_sarvam_api_key():
            st.success("SARVAM_API_KEY detected (Saaras v4 STT).")
        else:
            st.warning(
                "SARVAM_API_KEY not found. Add it to `.env` or `.streamlit/secrets.toml` "
                "to enable Sarvam Saaras v4 voice transcription."
            )
        if has_gemini_api_key():
            st.success("GEMINI_API_KEY detected (Gemini 3.5 Flash-Lite).")
        else:
            st.warning(
                "GEMINI_API_KEY not found. Add it to `.env` or `.streamlit/secrets.toml` "
                "to enable AI transaction extraction. Manual ledger features remain available."
            )
        st.caption(
            "Security: Original voice recordings are processed in memory only and never stored on disk. "
            "All balances are computed deterministically from SQLite in integer paise."
        )


def _render_dashboard() -> None:
    try:
        metrics = get_dashboard_metrics(recent_limit=10, top_customers_limit=8)
    except DatabaseError as exc:
        st.error(f"Could not load dashboard metrics: {exc}")
        return

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.markdown(
            f"""
            <div class="vk-kpi-card">
                <div class="vk-kpi-label">Total Outstanding</div>
                <div class="vk-kpi-value">{format_inr(metrics["total_outstanding_paise"])}</div>
                <div class="vk-kpi-sub">Advance credits: {format_inr(metrics["total_advance_paise"])}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col2:
        st.markdown(
            f"""
            <div class="vk-kpi-card">
                <div class="vk-kpi-label">Total Customers</div>
                <div class="vk-kpi-value">{metrics["total_customers"]}</div>
                <div class="vk-kpi-sub">Active khata accounts</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col3:
        st.markdown(
            f"""
            <div class="vk-kpi-card">
                <div class="vk-kpi-label">Total Transactions</div>
                <div class="vk-kpi-value">{metrics["total_transactions"]}</div>
                <div class="vk-kpi-sub">Auditable ledger entries</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col4:
        due_count = len(metrics["top_outstanding_customers"])
        st.markdown(
            f"""
            <div class="vk-kpi-card">
                <div class="vk-kpi-label">Net Khata Balance</div>
                <div class="vk-kpi-value">{format_inr(metrics["net_balance_paise"])}</div>
                <div class="vk-kpi-sub">Customers with dues: {due_count}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    left_col, right_col = st.columns([1, 1.3], gap="large")

    with left_col:
        st.subheader("Customers with Highest Outstanding")
        top_customers = metrics["top_outstanding_customers"]
        if not top_customers:
            st.info("No pending customer dues yet.")
        else:
            df_top = pd.DataFrame(
                [
                    {
                        "Customer": c["name"],
                        "Credit": format_inr(c["credit_paise"]),
                        "Payments": format_inr(c["payment_paise"]),
                        "Outstanding": format_inr(c["balance_paise"]),
                    }
                    for c in top_customers
                ]
            )
            st.dataframe(df_top, width="stretch", hide_index=True)

    with right_col:
        st.subheader("Recent Transactions")
        recent = metrics["recent_transactions"]
        if not recent:
            st.info("No transactions recorded yet. Use Voice Entry to add your first entry.")
        else:
            df_recent = pd.DataFrame(
                [
                    {
                        "Date (UTC)": r["created_at"],
                        "Customer": r["customer_name"],
                        "Type": _tx_type_display(r["type"]),
                        "Amount": format_inr(r["amount_paise"]),
                        "Source": r["source_transcript"] or "Manual entry",
                    }
                    for r in recent
                ]
            )
            st.dataframe(df_recent, width="stretch", hide_index=True)


def _render_voice_entry(sarvam_ready: bool, gemini_ready: bool) -> None:
    st.subheader("Step 1: Record or Upload Voice Transaction")

    if not sarvam_ready:
        st.warning(
            "SARVAM_API_KEY is not configured. Add it to `.env` or `.streamlit/secrets.toml` "
            "to enable Sarvam AI Saaras v4 speech-to-text."
        )
    if not gemini_ready:
        st.warning(
            "GEMINI_API_KEY is not configured. Add it to `.env` or `.streamlit/secrets.toml` "
            "to enable Gemini Flash-Lite transaction extraction. Manual rows remain available."
        )

    if st.session_state["last_save_summary"]:
        summary = st.session_state["last_save_summary"]
        st.success(
            f"Saved {summary['saved_count']} transaction(s) to the ledger "
            f"(Batch `{summary['batch_id'][:8]}`)."
        )
        if summary.get("created_customers"):
            st.info(
                "Created new customer account(s): "
                + ", ".join(summary["created_customers"])
            )
        for adv in summary.get("advance_warnings", []):
            st.warning(
                f"Advance-payment recorded for **{adv['customer_name']}**: "
                f"Prior balance was {format_inr(adv['prior_balance_paise'])}, "
                f"payment received was {format_inr(adv['payment_paise'])}. "
                f"New balance is {format_inr(adv['new_balance_paise'])} "
                f"(Advance credit of {format_inr(adv['advance_paise'])})."
            )

    lang_col, mode_col, hint_col = st.columns([1, 1.1, 1.8])
    with lang_col:
        language_hint = st.selectbox(
            "Language Hint",
            options=["Auto", "Hindi", "Bengali", "English"],
            index=0,
            help="Auto detects Hindi, Bengali, English, or code-mixed speech automatically.",
        )
    with mode_col:
        mode_labels = {
            "Auto (Smart Code-Mix)": "auto",
            "Code-Mixed (codemix)": "codemix",
            "Standard (transcribe)": "transcribe",
        }
        selected_mode_label = st.selectbox(
            "Transcription Mode",
            options=list(mode_labels.keys()),
            index=0,
            help="Preserves original spoken language; Code-Mixed handles Hinglish/Benglish naturally.",
        )
        selected_stt_mode = mode_labels[selected_mode_label]
    with hint_col:
        st.caption(
            "Examples: *'Ramesh took 200 on credit'* • "
            "*'रमेश ने उधार में 200 रुपये लिए'* • "
            "*'রমেশ বাকিতে ২০০ টাকা নিল'*"
        )

    mic_col, upload_col = st.columns(2)
    with mic_col:
        recorded_audio = st.audio_input(
            "Record using Microphone",
            help="Tap the mic, speak clearly, and stop when done.",
        )
    with upload_col:
        uploaded_audio = st.file_uploader(
            "Audio Upload Fallback",
            type=["wav", "mp3", "m4a", "ogg", "webm", "flac", "aac"],
            help="Upload a recorded audio clip if microphone input is unavailable.",
        )

    active_audio = recorded_audio or uploaded_audio
    process_col, manual_row_col = st.columns([1.2, 1])

    with process_col:
        if st.button(
            "🎙️ Transcribe Audio (Saaras v4)",
            type="primary",
            width="stretch",
            disabled=(active_audio is None or not sarvam_ready),
        ):
            try:
                audio_bytes = active_audio.getvalue()
                mime_type = getattr(active_audio, "type", None)
                filename = getattr(active_audio, "name", None)
                digest = compute_audio_digest(
                    audio_bytes, language_hint=language_hint, mode=selected_stt_mode
                )

                cached = st.session_state["transcription_cache"].get(digest)
                if cached is not None:
                    st.session_state["current_transcript"] = cached["transcript"]
                    st.session_state["stt_detected_language"] = cached["detected_language"]
                    st.session_state["stt_confidence"] = cached["language_probability"]
                    st.session_state["stt_mode_used"] = cached["mode"]
                    st.session_state["duplicate_stt_skipped"] = True
                else:
                    known_names = [c["name"] for c in list_customers()]
                    with st.spinner("Transcribing audio with Sarvam AI Saaras v4..."):
                        stt_result = transcribe_audio_detailed(
                            audio_bytes=audio_bytes,
                            mime_type=mime_type,
                            language_hint=language_hint,
                            filename=filename,
                            customer_names=known_names,
                            mode=selected_stt_mode,
                        )
                    detected_label = format_detected_language(stt_result.language_code)
                    st.session_state["transcription_cache"][digest] = {
                        "transcript": stt_result.transcript,
                        "detected_language": detected_label,
                        "language_probability": stt_result.language_probability,
                        "mode": stt_result.mode,
                    }
                    st.session_state["current_transcript"] = stt_result.transcript
                    st.session_state["stt_detected_language"] = detected_label
                    st.session_state["stt_confidence"] = stt_result.language_probability
                    st.session_state["stt_mode_used"] = stt_result.mode
                    st.session_state["duplicate_stt_skipped"] = False

                # Audio bytes are not persisted anywhere on disk.
                del audio_bytes
                st.session_state["last_transcribed_digest"] = digest
                st.session_state["transcript_confirmed"] = False
                st.session_state["pending_rows"] = []
                st.session_state["global_uncertainty"] = ""
                st.session_state["detected_language"] = ""
                st.session_state["last_save_summary"] = None
                st.rerun()
            except MissingAPIKeyError as exc:
                st.error(str(exc))
            except TranscriptionError as exc:
                st.error(str(exc))
            except AIServiceError as exc:
                st.error(f"Speech recognition error: {exc}")

    with manual_row_col:
        if st.button("➕ Add Manual Transaction Row", width="stretch"):
            st.session_state["pending_rows"].append(
                {
                    "include": True,
                    "customer_name": "",
                    "type": "credit",
                    "amount_rupees": None,
                    "needs_review": False,
                    "uncertainty_reason": "",
                    "source_segment": st.session_state["current_transcript"] or "Manual entry",
                }
            )
            st.session_state["pending_batch_id"] = uuid.uuid4().hex
            st.session_state["editor_version"] += 1
            st.session_state["last_save_summary"] = None
            st.rerun()

    st.divider()
    st.markdown("#### Step 2: Review & Confirm Transcript")
    st.caption(
        "Verify or edit the transcribed text before running transaction extraction."
    )

    if st.session_state["duplicate_stt_skipped"]:
        st.info(
            "Loaded cached transcript for this exact recording (duplicate transcription request skipped)."
        )

    if st.session_state["stt_detected_language"]:
        conf = st.session_state["stt_confidence"]
        conf_str = f" ({conf * 100:.0f}% confidence)" if conf is not None else ""
        mode_str = (
            f" • Mode: `{st.session_state['stt_mode_used']}`"
            if st.session_state["stt_mode_used"]
            else ""
        )
        st.caption(
            f"Sarvam Saaras v4 Detected Language: **{st.session_state['stt_detected_language']}**"
            f"{conf_str}{mode_str}"
        )

    edited_transcript = st.text_area(
        "Transcript (Review & Edit before Extraction)",
        key="current_transcript",
        height=95,
        placeholder="Spoken transcript will appear here. You can also type or edit Hindi, Bengali, or English text directly...",
        label_visibility="collapsed",
    )

    extract_col, clear_col = st.columns([1.4, 0.8])
    with extract_col:
        if st.button(
            "✅ Confirm Transcript & Extract Transactions",
            type="primary" if edited_transcript.strip() and not st.session_state["pending_rows"] else "secondary",
            width="stretch",
            disabled=(not edited_transcript.strip() or not gemini_ready),
        ):
            try:
                known_names = [c["name"] for c in list_customers()]
                with st.spinner("Extracting transactions with Gemini 3.5 Flash-Lite..."):
                    extraction = extract_transactions(
                        transcript=edited_transcript,
                        known_customers=known_names,
                    )
                st.session_state["transcript_confirmed"] = True
                st.session_state["duplicate_stt_skipped"] = False
                _load_extraction_into_state(extraction)
                st.rerun()
            except (MissingAPIKeyError, ExtractionError, AIServiceError) as exc:
                st.error(str(exc))

    with clear_col:
        if st.button("🧹 Clear Draft", width="stretch"):
            st.session_state["pending_rows"] = []
            st.session_state["global_uncertainty"] = ""
            st.session_state["detected_language"] = ""
            st.session_state["stt_detected_language"] = ""
            st.session_state["stt_confidence"] = None
            st.session_state["stt_mode_used"] = ""
            st.session_state["transcript_confirmed"] = False
            st.session_state["duplicate_stt_skipped"] = False
            st.session_state["pending_batch_id"] = uuid.uuid4().hex
            st.session_state["editor_version"] += 1
            st.session_state["last_save_summary"] = None
            st.rerun()

    if st.session_state["detected_language"]:
        st.caption(f"Extraction Language: **{st.session_state['detected_language']}**")

    if st.session_state["global_uncertainty"]:
        st.warning(f"Clarification needed: {st.session_state['global_uncertainty']}")

    if st.session_state["pending_rows"]:
        _render_confirmation_section(edited_transcript)


def _render_confirmation_section(transcript_text: str) -> None:
    st.divider()
    st.markdown("#### Review & Confirm Proposed Transactions")
    st.caption(
        "Edit customer name, transaction type, or amount before saving. "
        "Transactions flagged as **Needs Review** must be verified and unchecked before confirmation."
    )

    editor_df = pd.DataFrame(st.session_state["pending_rows"])
    editor_df["include"] = editor_df["include"].astype(bool)
    editor_df["needs_review"] = editor_df["needs_review"].astype(bool)
    editor_df["customer_name"] = editor_df["customer_name"].fillna("").astype(str)
    editor_df["type"] = editor_df["type"].fillna("credit").astype(str)
    editor_df["amount_rupees"] = pd.to_numeric(editor_df["amount_rupees"], errors="coerce").astype("float64")
    editor_df["uncertainty_reason"] = editor_df["uncertainty_reason"].fillna("").astype(str)
    editor_df["source_segment"] = editor_df["source_segment"].fillna("").astype(str)
    editor_key = f"pending_editor_{st.session_state['editor_version']}"

    edited_df = st.data_editor(
        editor_df,
        key=editor_key,
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        column_config={
            "include": st.column_config.CheckboxColumn(
                "Confirm?",
                default=True,
                help="Uncheck to skip saving this row.",
            ),
            "customer_name": st.column_config.TextColumn(
                "Customer Name",
                required=False,
                help="Existing or new customer name.",
            ),
            "type": st.column_config.SelectboxColumn(
                "Transaction Type",
                options=["credit", "payment", "opening_balance"],
                required=True,
            ),
            "amount_rupees": st.column_config.NumberColumn(
                "Amount (₹)",
                min_value=0.01,
                step=1.0,
                format="%.2f",
            ),
            "needs_review": st.column_config.CheckboxColumn(
                "Needs Review",
                default=False,
                help="Uncheck once you have verified uncertain or missing details.",
            ),
            "uncertainty_reason": st.column_config.TextColumn(
                "AI Notes",
                disabled=True,
            ),
            "source_segment": st.column_config.TextColumn(
                "Source Phrase",
            ),
        },
    )

    rows_for_validation: list[dict[str, Any]] = []
    for record in edited_df.to_dict(orient="records"):
        raw_amount = record.get("amount_rupees")
        if pd.isna(raw_amount):
            raw_amount = None
        needs_review = bool(record.get("needs_review", False))
        rows_for_validation.append(
            {
                "include": bool(record.get("include", True)),
                "customer_name": "" if pd.isna(record.get("customer_name")) else str(record.get("customer_name") or ""),
                "type": "" if pd.isna(record.get("type")) else str(record.get("type") or ""),
                "amount_rupees": raw_amount,
                "is_uncertain": needs_review,
                "reviewed_by_user": not needs_review,
                "uncertainty_reason": "" if pd.isna(record.get("uncertainty_reason")) else str(record.get("uncertainty_reason") or ""),
                "source_transcript": (
                    "" if pd.isna(record.get("source_segment")) else str(record.get("source_segment") or "")
                ) or transcript_text,
            }
        )

    report = validate_pending_transactions(
        rows_for_validation,
        source_transcript=transcript_text,
    )

    if report.new_customers:
        st.info(
            "New customer(s) will be added automatically on confirmation: "
            + ", ".join(report.new_customers)
        )

    for adv in report.advance_warnings:
        st.warning(
            f"⚠️ **Advance-Payment Warning (Row {adv['row']} — {adv['customer_name']}):** "
            f"Current outstanding balance is {format_inr(adv['prior_balance_paise'])}, "
            f"which is less than the payment of {format_inr(adv['payment_paise'])}. "
            f"Saving will record an advance/negative balance of {format_inr(adv['new_balance_paise'])}."
        )

    allow_duplicate = False
    if report.duplicate_warnings:
        for dup in report.duplicate_warnings:
            st.warning(
                f"⚠️ **Possible Duplicate (Row {dup['row']}):** "
                f"{dup['customer_name']} ({dup['type']}, {format_inr(dup['amount_paise'])}) "
                f"was already saved at {dup['existing_created_at']}."
            )
        allow_duplicate = st.checkbox(
            "Confirm this is a separate new transaction (allow duplicate)",
            value=False,
            key=f"allow_dup_{st.session_state['pending_batch_id']}",
        )

    if report.blocking_errors:
        for err in report.blocking_errors:
            st.error(err)

    batch_id = st.session_state["pending_batch_id"]
    already_committed = (
        batch_id in st.session_state["confirmed_batches"] or batch_exists(batch_id)
    )

    if st.button(
        "✅ Confirm & Save to Ledger",
        type="primary",
        width="stretch",
        disabled=(not report.is_ready_to_save or already_committed),
        key=f"confirm_btn_{batch_id}",
    ):
        try:
            result = save_confirmed_transactions(
                items=report.valid_items,
                batch_id=batch_id,
                allow_duplicate=allow_duplicate,
            )
            st.session_state["confirmed_batches"].add(batch_id)
            st.session_state["last_save_summary"] = result
            st.session_state["pending_rows"] = []
            st.session_state["global_uncertainty"] = ""
            st.session_state["pending_batch_id"] = uuid.uuid4().hex
            st.session_state["editor_version"] += 1
            st.rerun()
        except DuplicateBatchError as exc:
            st.warning(str(exc))
        except DuplicateTransactionError as exc:
            st.warning(str(exc))
        except (ValueError, DatabaseError) as exc:
            st.error(f"Could not save transactions: {exc}")


def _render_customer_ledger() -> None:
    st.subheader("Customer Ledger")

    top_left, top_right = st.columns([1.6, 1], gap="large")
    with top_left:
        search_query = st.text_input(
            "Search customers by name",
            placeholder="Type a customer name...",
        )
    with top_right:
        with st.expander("➕ Add Customer Manually"):
            with st.form("add_customer_form", clear_on_submit=True):
                new_name = st.text_input("Customer Name", placeholder="e.g., Suresh Sharma")
                submitted = st.form_submit_button("Add Customer", width="stretch")
                if submitted:
                    try:
                        created = create_customer(new_name)
                        st.success(f"Added customer '{created['name']}'.")
                        st.rerun()
                    except CustomerAlreadyExistsError as exc:
                        st.warning(str(exc))
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))

    try:
        customers = list_customer_summaries(search_query=search_query)
    except DatabaseError as exc:
        st.error(f"Failed to load customers: {exc}")
        return

    if not customers:
        st.info("No matching customers found.")
        return

    df_customers = pd.DataFrame(
        [
            {
                "Customer": c["name"],
                "Credit": format_inr(c["credit_paise"]),
                "Opening Debt": format_inr(c["opening_balance_paise"]),
                "Payments": format_inr(c["payment_paise"]),
                "Balance": format_inr(c["balance_paise"]),
                "Status": _status_label(int(c["balance_paise"])),
                "Entries": c["transaction_count"],
            }
            for c in customers
        ]
    )
    st.dataframe(df_customers, width="stretch", hide_index=True)

    st.divider()
    options = {
        f"{c['name']} ({format_inr(c['balance_paise'])})": int(c["id"])
        for c in customers
    }
    selected_label = st.selectbox("Inspect Customer Statement", options=list(options.keys()))
    selected_id = options[selected_label]

    summary = get_customer_summary(selected_id)
    balance_paise = int(summary["balance_paise"])

    if balance_paise < 0:
        st.warning(
            f"**Advance / Negative Balance Notice:** {summary['name']} has an advance credit of "
            f"{format_inr(abs(balance_paise))} (Balance: {format_inr(balance_paise)})."
        )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total Credit", format_inr(summary["credit_paise"]))
    m2.metric("Opening Debt", format_inr(summary["opening_balance_paise"]))
    m3.metric("Total Payments", format_inr(summary["payment_paise"]))
    m4.metric("Current Balance", format_inr(balance_paise))

    txs = list_transactions(customer_id=selected_id)
    if not txs:
        st.info("No transactions recorded for this customer yet.")
    else:
        df_tx = pd.DataFrame(
            [
                {
                    "Date (UTC)": t["created_at"],
                    "Type": _tx_type_display(t["type"]),
                    "Amount": format_inr(t["amount_paise"]),
                    "Source Transcript": t["source_transcript"] or "Manual entry",
                }
                for t in txs
            ]
        )
        st.dataframe(df_tx, width="stretch", hide_index=True)


def _render_transaction_history() -> None:
    st.subheader("Transaction History")

    try:
        customers = list_customers()
    except DatabaseError as exc:
        st.error(f"Could not load customers: {exc}")
        return

    f1, f2 = st.columns(2)
    with f1:
        customer_choices: dict[str, int | None] = {"All Customers": None}
        for c in customers:
            customer_choices[c["name"]] = int(c["id"])
        selected_cust = st.selectbox("Filter by Customer", options=list(customer_choices.keys()))
    with f2:
        type_choices = {
            "All Types": "all",
            "Credit (Udhar)": "credit",
            "Payment (Jama)": "payment",
            "Opening Balance": "opening_balance",
        }
        selected_type_label = st.selectbox("Filter by Type", options=list(type_choices.keys()))

    try:
        txs = list_transactions(
            customer_id=customer_choices[selected_cust],
            tx_type=type_choices[selected_type_label],
        )
    except DatabaseError as exc:
        st.error(f"Could not load transactions: {exc}")
        return

    if not txs:
        st.info("No transactions match the selected filters.")
        return

    df_hist = pd.DataFrame(
        [
            {
                "Date (UTC)": t["created_at"],
                "Customer": t["customer_name"],
                "Transaction Type": _tx_type_display(t["type"]),
                "Amount": format_inr(t["amount_paise"]),
                "Transaction Source": t["source_transcript"] or "Manual entry",
            }
            for t in txs
        ]
    )
    st.dataframe(df_hist, width="stretch", hide_index=True)


def _render_reminders() -> None:
    st.subheader("Polite Payment Reminders")
    st.caption(
        "Amounts are inserted directly in Python from verified SQLite ledger balances. "
        "Reminders are never sent automatically."
    )

    try:
        customers = list_customer_summaries()
    except DatabaseError as exc:
        st.error(f"Could not load customers: {exc}")
        return

    if not customers:
        st.info("Add a customer or record a transaction first to generate reminders.")
        return

    col1, col2 = st.columns([1.4, 1])
    with col1:
        cust_map = {
            f"{c['name']} — {format_inr(c['balance_paise'])} ({_status_label(int(c['balance_paise']))})": c
            for c in customers
        }
        selected_label = st.selectbox("Select Customer", options=list(cust_map.keys()))
        selected_customer = cust_map[selected_label]
    with col2:
        reminder_lang = st.selectbox(
            "Reminder Language",
            options=["English", "Hindi", "Bengali"],
            index=0,
        )

    balance_paise = int(selected_customer["balance_paise"])
    st.metric(
        f"Current Outstanding Balance ({selected_customer['name']})",
        format_inr(balance_paise),
    )

    if balance_paise < 0:
        st.warning(
            f"{selected_customer['name']} currently has an advance balance of "
            f"{format_inr(abs(balance_paise))}. No payment is due."
        )
    elif balance_paise == 0:
        st.info(f"{selected_customer['name']} has no pending dues.")

    reminder_text = generate_reminder(
        customer_name=selected_customer["name"],
        balance_paise=balance_paise,
        language=reminder_lang,
        business_name=st.session_state["shop_name"],
    )

    st.text_area(
        "Generated Reminder (Copy or Edit)",
        value=reminder_text,
        height=140,
        key=f"reminder_area_{selected_customer['id']}_{reminder_lang}_{balance_paise}",
    )
    st.markdown("**Quick Copy:**")
    st.code(reminder_text, language=None)


def main() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
    init_db()
    _init_session_state()
    sarvam_ready = has_sarvam_api_key()
    gemini_ready = has_gemini_api_key()
    _render_sidebar()
    _render_header(sarvam_ready, gemini_ready)

    tab_dash, tab_voice, tab_ledger, tab_history, tab_reminders = st.tabs(
        [
            "📊 Dashboard",
            "🎙️ Voice Entry",
            "📒 Customer Ledger",
            "🧾 Transaction History",
            "💬 Reminders",
        ]
    )

    with tab_dash:
        _render_dashboard()
    with tab_voice:
        _render_voice_entry(sarvam_ready, gemini_ready)
    with tab_ledger:
        _render_customer_ledger()
    with tab_history:
        _render_transaction_history()
    with tab_reminders:
        _render_reminders()


if __name__ == "__main__":
    main()
