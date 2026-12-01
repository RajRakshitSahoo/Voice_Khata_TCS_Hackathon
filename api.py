"""FastAPI backend for Voice Khata desktop-first website.

Bridges the React + TypeScript frontend to the existing Python backend
(`database.py`, `ledger.py`, `ai_service.py`) and existing SQLite database
without modifying existing ledger or database logic.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google.genai import types
from pydantic import BaseModel, Field

from ai_service import (
    EXTRACTION_MODEL,
    GEMINI_LIVE_SAMPLE_RATE,
    GEMINI_LIVE_TRANSCRIBE_MODEL,
    SARVAM_TRANSCRIBE_MODEL,
    AIServiceError,
    ExtractionError,
    MissingAPIKeyError,
    TranscriptionError,
    build_live_transcribe_config,
    compute_audio_digest,
    create_genai_live_client,
    extract_transactions,
    format_detected_language,
    has_gemini_api_key,
    has_sarvam_api_key,
    transcribe_audio_detailed,
)
import database as db_mod
from database import (
    AliasConflictError,
    CustomerAlreadyExistsError,
    CustomerNotFoundError,
    DatabaseError,
    DuplicateBatchError,
    DuplicateTransactionError,
    add_customer_alias,
    batch_exists,
    create_customer,
    delete_customer_alias,
    find_potential_duplicate_customers,
    get_customer_summary,
    get_dashboard_metrics,
    init_db,
    list_customer_aliases,
    list_customer_summaries,
    list_customers,
    list_transactions,
    merge_duplicate_customers,
    resolve_customer_identity,
    save_confirmed_transactions,
)
from routers.analytics import router as analytics_router
from routers.billing import router as billing_router
from routers.cashbook import router as cashbook_router
from routers.inventory import router as inventory_router
from routers.reminders import router as reminders_router
from routers.suppliers import router as suppliers_router
from ledger import (
    TRANSACTION_TYPE_LABELS,
    format_inr,
    generate_reminder,
    validate_pending_transactions,
)

SETTINGS_PATH = Path(os.environ.get("VOICE_KHATA_SETTINGS", "shop_settings.json"))
FRONTEND_DIST = Path(__file__).resolve().parent / "frontend" / "dist"

DEFAULT_SETTINGS: dict[str, Any] = {
    "shop_id": "default",
    "shop_name": "Gupta Kirana & General Store",
    "owner_name": "Rajesh Gupta",
    "location": "Main Bazaar",
    "default_language": "Auto",
    "ui_language": "en",
    "gst_registered": False,
    "gstin": "",
    "state_name": "Odisha",
    "allow_negative_stock": False,
}

# Bounded in-memory cache to prevent duplicate Sarvam transcription calls
_STT_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()
_STT_CACHE_MAX = 64

# Track active and recently finished live WebSocket session IDs to prevent duplicate requests
_ACTIVE_LIVE_SESSIONS: set[str] = set()
_COMPLETED_LIVE_SESSIONS: OrderedDict[str, bool] = OrderedDict()
_LIVE_SESSION_HISTORY_MAX = 128


def _db_path() -> str:
    return os.environ.get("VOICE_KHATA_DB", str(db_mod.DEFAULT_DB_PATH))


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db(db_path=_db_path())
    yield


app = FastAPI(title="Voice Khata API", version="1.0.0", lifespan=_lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(inventory_router)
app.include_router(billing_router)
app.include_router(suppliers_router)
app.include_router(cashbook_router)
app.include_router(reminders_router)
app.include_router(analytics_router)


def _load_settings() -> dict[str, Any]:
    if SETTINGS_PATH.exists():
        try:
            raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            merged = dict(DEFAULT_SETTINGS)
            for k, default_val in DEFAULT_SETTINGS.items():
                if isinstance(default_val, bool):
                    if isinstance(raw.get(k), bool):
                        merged[k] = raw[k]
                elif isinstance(raw.get(k), str):
                    if k in ("gstin", "state_name"):
                        merged[k] = raw[k].strip()
                    elif raw[k].strip():
                        merged[k] = raw[k].strip()
            return merged
        except Exception:
            pass
    return dict(DEFAULT_SETTINGS)


def _save_settings(data: dict[str, Any]) -> dict[str, Any]:
    merged = dict(DEFAULT_SETTINGS)
    for k, default_val in DEFAULT_SETTINGS.items():
        if isinstance(default_val, bool):
            merged[k] = bool(data.get(k, default_val))
        else:
            val = str(data.get(k) or "").strip()
            if k in ("gstin", "state_name"):
                merged[k] = val
            else:
                merged[k] = val or str(default_val)
    SETTINGS_PATH.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return merged


def _balance_status(outstanding_paise: int, advance_paise: int) -> str:
    if outstanding_paise > 0:
        return "due"
    if advance_paise > 0:
        return "advance"
    return "settled"


def _parse_utc_to_local_date(ts_str: str) -> datetime:
    dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    return dt.astimezone()


def _serialize_transaction(tx: dict[str, Any]) -> dict[str, Any]:
    transcript = (tx.get("source_transcript") or "").strip()
    is_voice = bool(transcript) and not transcript.startswith("[Manual") and transcript != "Manual entry"
    amount_paise = int(tx["amount_paise"])
    pay_alloc = int(tx.get("payment_allocated_paise") or 0)
    adv_adj = int(tx.get("advance_adjustment_paise") or 0)
    res_out = int(tx.get("resulting_outstanding_paise") or 0)
    res_adv = int(tx.get("resulting_advance_paise") or 0)
    return {
        **tx,
        "amount_formatted": format_inr(amount_paise),
        "type_label": TRANSACTION_TYPE_LABELS.get(tx["type"], tx["type"]),
        "source_kind": "Voice" if is_voice else "Manual",
        "source_display": transcript if transcript else "Manual entry",
        "description": tx.get("description") or "",
        "payment_allocated_formatted": format_inr(pay_alloc),
        "advance_adjustment_formatted": format_inr(adv_adj, show_sign=True) if adv_adj != 0 else "₹0.00",
        "resulting_outstanding_formatted": format_inr(res_out),
        "resulting_advance_formatted": format_inr(res_adv),
        "status": "Confirmed",
    }


def _serialize_customer(cust: dict[str, Any]) -> dict[str, Any]:
    outstanding = int(cust.get("outstanding_paise", max(0, int(cust["balance_paise"]))))
    advance = int(cust.get("advance_paise", abs(min(0, int(cust["balance_paise"])))))
    bal = int(cust["balance_paise"])
    return {
        **cust,
        "outstanding_paise": outstanding,
        "advance_paise": advance,
        "outstanding_formatted": format_inr(outstanding),
        "advance_formatted": format_inr(advance),
        "advance_used_formatted": format_inr(int(cust.get("advance_used_paise") or 0)),
        "credit_formatted": format_inr(int(cust["credit_paise"])),
        "opening_balance_formatted": format_inr(int(cust["opening_balance_paise"])),
        "payment_formatted": format_inr(int(cust["payment_paise"])),
        "balance_formatted": format_inr(bal),
        "has_both_balances": outstanding > 0 and advance > 0,
        "status": _balance_status(outstanding, advance),
    }


class SettingsPayload(BaseModel):
    shop_id: str = Field(default="default", max_length=64)
    shop_name: str = Field(min_length=1, max_length=100)
    owner_name: str = Field(default="Shopkeeper", max_length=100)
    location: str = Field(default="Main Bazaar", max_length=100)
    default_language: Literal["Auto", "Hindi", "Bengali", "English"] = "Auto"
    ui_language: Literal["en", "hi", "bn"] = "en"
    gst_registered: bool = False
    gstin: str = Field(default="", max_length=20)
    state_name: str = Field(default="Odisha", max_length=60)
    allow_negative_stock: bool = False


class ExtractRequest(BaseModel):
    transcript: str = Field(min_length=1)


class PendingRowInput(BaseModel):
    include: bool = True
    customer_name: str = ""
    extracted_name: str = ""
    selected_customer_id: int | None = None
    identity_decision: Literal["auto", "use_existing", "create_new"] = "auto"
    save_alias: bool = True
    type: str = "CREDIT_PURCHASE"
    amount_rupees: float | str | None = None
    amount: float | str | None = None
    amount_type: Literal["EXACT", "FRACTION"] = "EXACT"
    numerator: int | None = None
    denominator: int | None = None
    fraction_base: Literal["CURRENT_OUTSTANDING", "ORIGINAL_CREDIT"] | None = None
    description: str = ""
    is_uncertain: bool = False
    reviewed_by_user: bool = False
    uncertainty_reason: str = ""
    source_transcript: str = ""


class ValidateBatchRequest(BaseModel):
    rows: list[PendingRowInput]
    source_transcript: str = ""


class ConfirmBatchRequest(BaseModel):
    rows: list[PendingRowInput]
    source_transcript: str = ""
    batch_id: str = Field(min_length=1)
    allow_duplicate: bool = False


class CreateCustomerRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    force_create: bool = False


class AddAliasRequest(BaseModel):
    alias_name: str = Field(min_length=1, max_length=100)
    reassign: bool = False


class MergeCustomersRequest(BaseModel):
    source_customer_id: int
    target_customer_id: int


@app.get("/api/health")
def api_health() -> dict[str, Any]:
    init_db(db_path=_db_path())
    return {
        "status": "ok",
        "sarvam_ready": has_sarvam_api_key(),
        "gemini_ready": has_gemini_api_key(),
        "stt_model": SARVAM_TRANSCRIBE_MODEL,
        "live_stt_model": GEMINI_LIVE_TRANSCRIBE_MODEL,
        "live_audio_format": f"audio/pcm;rate={GEMINI_LIVE_SAMPLE_RATE}",
        "extraction_model": EXTRACTION_MODEL,
    }


@app.get("/api/settings")
def api_get_settings() -> dict[str, Any]:
    return _load_settings()


@app.put("/api/settings")
def api_update_settings(payload: SettingsPayload) -> dict[str, Any]:
    return _save_settings(payload.model_dump())


@app.get("/api/dashboard")
def api_dashboard() -> dict[str, Any]:
    try:
        dbp = _db_path()
        metrics = get_dashboard_metrics(recent_limit=12, top_customers_limit=10, db_path=dbp)
        all_txs = list_transactions(db_path=dbp)
        all_customers = list_customer_summaries(db_path=dbp)
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    today_local = datetime.now().astimezone().date()
    credit_today_paise = 0
    payment_today_paise = 0
    transactions_today_count = 0

    for tx in all_txs:
        try:
            local_dt = _parse_utc_to_local_date(tx["created_at"])
        except Exception:
            continue
        if local_dt.date() == today_local:
            transactions_today_count += 1
            if tx["type"] in ("credit", "CREDIT_PURCHASE"):
                credit_today_paise += int(tx["amount_paise"])
            elif tx["type"] in ("payment", "PAYMENT", "FRACTIONAL_PAYMENT", "ADVANCE_DEPOSIT"):
                payment_today_paise += int(tx["amount_paise"])

    notifications: list[dict[str, Any]] = []
    if not has_sarvam_api_key():
        notifications.append(
            {
                "id": "missing-sarvam",
                "level": "warning",
                "key": "missing_sarvam",
                "params": {},
                "title": "Sarvam AI Key Missing",
                "message": "Set SARVAM_API_KEY in .env to enable Saaras v4 voice transcription.",
            }
        )
    if not has_gemini_api_key():
        notifications.append(
            {
                "id": "missing-gemini",
                "level": "warning",
                "key": "missing_gemini",
                "params": {},
                "title": "Gemini API Key Missing",
                "message": "Set GEMINI_API_KEY in .env to enable structured transaction extraction.",
            }
        )

    for cust in all_customers:
        adv = int(cust.get("advance_paise") or 0)
        if adv > 0:
            notifications.append(
                {
                    "id": f"adv-{cust['id']}",
                    "level": "info",
                    "key": "advance_wallet",
                    "params": {"name": cust["name"], "amount": format_inr(adv)},
                    "title": f"Advance wallet on {cust['name']}",
                    "message": f"{cust['name']} has {format_inr(adv)} in advance wallet.",
                }
            )
    for cust in metrics["top_outstanding_customers"][:3]:
        notifications.append(
            {
                "id": f"due-{cust['id']}",
                "level": "due",
                "key": "outstanding_due",
                "params": {
                    "name": cust["name"],
                    "amount": format_inr(int(cust["outstanding_paise"])),
                },
                "title": f"Outstanding due: {cust['name']}",
                "message": f"Current outstanding balance is {format_inr(int(cust['outstanding_paise']))}.",
            }
        )

    return {
        "total_outstanding_paise": int(metrics["total_outstanding_paise"]),
        "total_outstanding_formatted": format_inr(int(metrics["total_outstanding_paise"])),
        "total_advance_paise": int(metrics["total_advance_paise"]),
        "total_advance_formatted": format_inr(int(metrics["total_advance_paise"])),
        "net_balance_paise": int(metrics["net_balance_paise"]),
        "net_balance_formatted": format_inr(int(metrics["net_balance_paise"])),
        "credit_today_paise": credit_today_paise,
        "credit_today_formatted": format_inr(credit_today_paise),
        "payment_today_paise": payment_today_paise,
        "payment_today_formatted": format_inr(payment_today_paise),
        "transactions_today_count": transactions_today_count,
        "total_customers": int(metrics["total_customers"]),
        "total_transactions": int(metrics["total_transactions"]),
        "due_customers_count": len(
            [c for c in all_customers if int(c["outstanding_paise"]) > 0]
        ),
        "top_outstanding_customers": [
            _serialize_customer(c) for c in metrics["top_outstanding_customers"]
        ],
        "recent_transactions": [
            _serialize_transaction(t) for t in metrics["recent_transactions"]
        ],
        "notifications": notifications,
    }


@app.post("/api/voice/transcribe")
async def api_voice_transcribe(
    file: UploadFile = File(...),
    language_hint: str = Form("Auto"),
    mode: Literal["auto", "codemix", "transcribe"] = Form("auto"),
) -> dict[str, Any]:
    audio_bytes = await file.read()
    digest = compute_audio_digest(audio_bytes, language_hint=language_hint, mode=mode)

    cached = _STT_CACHE.get(digest)
    if cached is not None:
        _STT_CACHE.move_to_end(digest)
        return {**cached, "cached": True, "digest": digest}

    try:
        known_names = [c["name"] for c in list_customers(db_path=_db_path())]
        result = transcribe_audio_detailed(
            audio_bytes=audio_bytes,
            mime_type=file.content_type,
            language_hint=language_hint,
            filename=file.filename,
            customer_names=known_names,
            mode=mode,
        )
    except MissingAPIKeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TranscriptionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AIServiceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        del audio_bytes

    payload = {
        "transcript": result.transcript,
        "language_code": result.language_code,
        "language_label": format_detected_language(result.language_code),
        "language_probability": result.language_probability,
        "mode": result.mode,
        "request_id": result.request_id,
    }
    _STT_CACHE[digest] = payload
    while len(_STT_CACHE) > _STT_CACHE_MAX:
        _STT_CACHE.popitem(last=False)

    return {**payload, "cached": False, "digest": digest}


async def _safe_ws_send_json(websocket: WebSocket, data: dict[str, Any]) -> bool:
    try:
        await websocket.send_json(data)
        return True
    except Exception:
        return False


@app.websocket("/api/voice/live")
async def api_voice_live(
    websocket: WebSocket,
    language_hint: str = Query("Auto"),
    session_id: str = Query(""),
) -> None:
    """Bi-directional WebSocket proxy for Gemini 3.5 Transcribe Live.

    Receives 16kHz 16-bit mono PCM chunks from the browser and streams back
    interim and final transcripts while keeping GEMINI_API_KEY strictly on the backend.
    """
    await websocket.accept()
    resolved_session_id = session_id.strip() or uuid.uuid4().hex

    if (
        resolved_session_id in _ACTIVE_LIVE_SESSIONS
        or resolved_session_id in _COMPLETED_LIVE_SESSIONS
    ):
        await _safe_ws_send_json(
            websocket,
            {
                "type": "error",
                "code": "duplicate_session",
                "recoverable": False,
                "message": "Duplicate live transcription session rejected.",
            },
        )
        await websocket.close(code=1008)
        return

    _ACTIVE_LIVE_SESSIONS.add(resolved_session_id)
    audio_queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=256)
    stop_requested = False
    client_disconnected = False

    try:
        try:
            live_client = create_genai_live_client()
        except MissingAPIKeyError as exc:
            await _safe_ws_send_json(
                websocket,
                {
                    "type": "error",
                    "code": "missing_api_key",
                    "recoverable": False,
                    "message": str(exc),
                },
            )
            await websocket.close(code=1008)
            return

        known_names = [c["name"] for c in list_customers(db_path=_db_path())]
        pcm_mime = f"audio/pcm;rate={GEMINI_LIVE_SAMPLE_RATE}"

        async def ws_reader() -> None:
            nonlocal stop_requested, client_disconnected
            try:
                while True:
                    msg = await websocket.receive()
                    msg_type = msg.get("type")
                    if msg_type == "websocket.disconnect":
                        client_disconnected = True
                        break
                    chunk = msg.get("bytes")
                    if chunk is not None:
                        if len(chunk) > 0:
                            try:
                                audio_queue.put_nowait(bytes(chunk))
                            except asyncio.QueueFull:
                                # Drop oldest chunk under extreme backpressure to stay real-time
                                with suppress(asyncio.QueueEmpty):
                                    audio_queue.get_nowait()
                                audio_queue.put_nowait(bytes(chunk))
                        continue
                    text_data = msg.get("text")
                    if text_data:
                        try:
                            ctrl = json.loads(text_data)
                        except json.JSONDecodeError:
                            continue
                        ctrl_type = ctrl.get("type")
                        if ctrl_type == "stop":
                            stop_requested = True
                            break
                        if ctrl_type == "ping":
                            await _safe_ws_send_json(websocket, {"type": "pong"})
            except WebSocketDisconnect:
                client_disconnected = True
            except Exception:
                client_disconnected = True
            finally:
                with suppress(asyncio.QueueFull):
                    audio_queue.put_nowait(None)

        async def gemini_bridge() -> None:
            resume_handle: str | None = None
            max_reconnects = 2

            for attempt in range(max_reconnects + 1):
                if client_disconnected:
                    return

                cfg = build_live_transcribe_config(
                    language_hint=language_hint,
                    customer_names=known_names,
                    resume_handle=resume_handle,
                )
                reconnect_requested = False

                try:
                    async with live_client.aio.live.connect(
                        model=GEMINI_LIVE_TRANSCRIBE_MODEL,
                        config=cfg,
                    ) as session:
                        await _safe_ws_send_json(
                            websocket,
                            {
                                "type": "ready",
                                "model": GEMINI_LIVE_TRANSCRIBE_MODEL,
                                "sample_rate": GEMINI_LIVE_SAMPLE_RATE,
                                "language_hint": language_hint,
                                "session_id": resolved_session_id,
                                "resumed": attempt > 0,
                            },
                        )

                        async def upstream() -> None:
                            while True:
                                chunk = await audio_queue.get()
                                if chunk is None:
                                    # Flush trailing silence for clean VAD finalization
                                    await session.send_realtime_input(
                                        audio=types.Blob(
                                            data=b"\x00" * 5120,
                                            mime_type=pcm_mime,
                                        )
                                    )
                                    await session.send_realtime_input(
                                        audio_stream_end=True
                                    )
                                    return
                                await session.send_realtime_input(
                                    audio=types.Blob(data=chunk, mime_type=pcm_mime)
                                )

                        async def downstream() -> None:
                            nonlocal resume_handle, reconnect_requested
                            async for response in session.receive():
                                if response.session_resumption_update:
                                    upd = response.session_resumption_update
                                    if getattr(upd, "resumable", False) and getattr(
                                        upd, "new_handle", None
                                    ):
                                        resume_handle = str(upd.new_handle)

                                if response.go_away is not None:
                                    reconnect_requested = True
                                    await _safe_ws_send_json(
                                        websocket,
                                        {
                                            "type": "status",
                                            "status": "reconnecting",
                                            "message": "Live session refreshing; preserving transcript...",
                                        },
                                    )
                                    return

                                sc = response.server_content
                                if not sc:
                                    continue

                                interim = getattr(sc, "interim_input_transcription", None)
                                if interim and getattr(interim, "text", None):
                                    await _safe_ws_send_json(
                                        websocket,
                                        {
                                            "type": "interim",
                                            "text": str(interim.text),
                                            "language_code": getattr(
                                                interim, "language_code", None
                                            ),
                                        },
                                    )

                                final = getattr(sc, "input_transcription", None)
                                if final and getattr(final, "text", None):
                                    await _safe_ws_send_json(
                                        websocket,
                                        {
                                            "type": "final",
                                            "text": str(final.text),
                                            "language_code": getattr(
                                                final, "language_code", None
                                            ),
                                        },
                                    )

                        up_task = asyncio.create_task(upstream())
                        down_task = asyncio.create_task(downstream())

                        try:
                            done, _ = await asyncio.wait(
                                {up_task, down_task},
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            for finished in done:
                                if not finished.cancelled():
                                    finished.result()
                            if up_task in done and not down_task.done():
                                # Wait briefly after audio_stream_end for final committed transcript
                                with suppress(asyncio.TimeoutError):
                                    await asyncio.wait_for(down_task, timeout=2.2)
                                if down_task.done() and not down_task.cancelled():
                                    down_task.result()
                        finally:
                            for task in (up_task, down_task):
                                if not task.done():
                                    task.cancel()
                                    with suppress(asyncio.CancelledError, Exception):
                                        await task

                        if stop_requested or client_disconnected:
                            if stop_requested and not client_disconnected:
                                await _safe_ws_send_json(
                                    websocket,
                                    {
                                        "type": "stopped",
                                        "session_id": resolved_session_id,
                                    },
                                )
                            return

                        if not reconnect_requested:
                            return
                except Exception as exc:
                    if stop_requested or client_disconnected:
                        if stop_requested and not client_disconnected:
                            await _safe_ws_send_json(
                                websocket,
                                {
                                    "type": "stopped",
                                    "session_id": resolved_session_id,
                                },
                            )
                        return
                    if attempt < max_reconnects:
                        await _safe_ws_send_json(
                            websocket,
                            {
                                "type": "status",
                                "status": "reconnecting",
                                "attempt": attempt + 1,
                                "message": "Connection interrupted — reconnecting live stream...",
                            },
                        )
                        await asyncio.sleep(0.4)
                        continue
                    await _safe_ws_send_json(
                        websocket,
                        {
                            "type": "error",
                            "code": "connection_interrupted",
                            "recoverable": True,
                            "message": (
                                f"Live transcription connection interrupted ({type(exc).__name__}). "
                                "Any captured transcript is preserved."
                            ),
                        },
                    )
                    return

        reader_task = asyncio.create_task(ws_reader())
        bridge_task = asyncio.create_task(gemini_bridge())
        try:
            done, pending = await asyncio.wait(
                {reader_task, bridge_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if reader_task in done and bridge_task in pending:
                # Client sent stop or disconnected; allow bridge to flush final transcript and send 'stopped'
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(bridge_task, timeout=5.0)
            for t in (reader_task, bridge_task):
                if not t.done():
                    t.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await t
        finally:
            for t in (reader_task, bridge_task):
                if not t.done():
                    t.cancel()
    finally:
        _ACTIVE_LIVE_SESSIONS.discard(resolved_session_id)
        _COMPLETED_LIVE_SESSIONS[resolved_session_id] = True
        while len(_COMPLETED_LIVE_SESSIONS) > _LIVE_SESSION_HISTORY_MAX:
            _COMPLETED_LIVE_SESSIONS.popitem(last=False)
        with suppress(Exception):
            await websocket.close()


@app.post("/api/voice/extract")
def api_voice_extract(payload: ExtractRequest) -> dict[str, Any]:
    dbp = _db_path()
    try:
        known_names = [c["name"] for c in list_customers(db_path=dbp)]
        extraction = extract_transactions(
            transcript=payload.transcript,
            known_customers=known_names,
        )
    except MissingAPIKeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AIServiceError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    enriched_transactions: list[dict[str, Any]] = []
    for t in extraction.transactions:
        item_dict = t.model_dump()
        extracted_name = (item_dict.get("customer_name") or "").strip()
        if extracted_name:
            resolution = resolve_customer_identity(extracted_name, db_path=dbp)
        else:
            resolution = {
                "extracted_name": "",
                "normalized_name": "",
                "transliterated_name": "",
                "confidence": "LOW",
                "status": "new_customer",
                "reason": "Customer name is missing.",
                "matched_customer": None,
                "candidates": [],
            }
        item_dict["identity_resolution"] = resolution
        enriched_transactions.append(item_dict)

    return {
        "batch_id": uuid.uuid4().hex,
        "original_transcript": extraction.original_transcript,
        "detected_language": extraction.detected_language,
        "global_uncertainty": extraction.global_uncertainty,
        "transactions": enriched_transactions,
    }


def _format_validation_report(report: Any) -> dict[str, Any]:
    return {
        "is_ready_to_save": report.is_ready_to_save,
        "blocking_errors": report.blocking_errors,
        "new_customers": report.new_customers,
        "identity_matches": getattr(report, "identity_matches", []),
        "previews": report.previews,
        "advance_warnings": [
            {
                **w,
                "prior_balance_formatted": format_inr(w["prior_balance_paise"]),
                "payment_formatted": format_inr(w["payment_paise"]),
                "new_balance_formatted": format_inr(w["new_balance_paise"]),
                "advance_formatted": format_inr(w.get("new_advance_paise", abs(w["new_balance_paise"]))),
                "payment_allocated_formatted": format_inr(w.get("payment_allocated_paise", 0)),
                "advance_added_formatted": format_inr(w.get("advance_added_paise", 0)),
            }
            for w in report.advance_warnings
        ],
        "duplicate_warnings": [
            {
                **d,
                "amount_formatted": format_inr(d["amount_paise"]),
            }
            for d in report.duplicate_warnings
        ],
        "valid_items": report.valid_items,
    }


@app.post("/api/transactions/validate")
def api_validate_transactions(payload: ValidateBatchRequest) -> dict[str, Any]:
    rows = [r.model_dump() for r in payload.rows]
    report = validate_pending_transactions(
        rows=rows,
        source_transcript=payload.source_transcript,
        db_path=_db_path(),
    )
    return _format_validation_report(report)


@app.post("/api/transactions/confirm")
def api_confirm_transactions(payload: ConfirmBatchRequest) -> dict[str, Any]:
    dbp = _db_path()
    if batch_exists(payload.batch_id, db_path=dbp):
        raise HTTPException(
            status_code=409,
            detail="These transactions were already saved (duplicate confirmation prevented).",
        )

    rows = [r.model_dump() for r in payload.rows]
    report = validate_pending_transactions(
        rows=rows,
        source_transcript=payload.source_transcript,
        db_path=dbp,
    )
    if not report.is_ready_to_save:
        raise HTTPException(
            status_code=422,
            detail="; ".join(report.blocking_errors) or "Transactions are incomplete or unreviewed.",
        )

    try:
        result = save_confirmed_transactions(
            items=report.valid_items,
            batch_id=payload.batch_id,
            allow_duplicate=payload.allow_duplicate,
            db_path=dbp,
        )
    except DuplicateBatchError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DuplicateTransactionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "saved_count": result["saved_count"],
        "batch_id": result["batch_id"],
        "created_customers": result["created_customers"],
        "advance_warnings": [
            {
                **w,
                "prior_balance_formatted": format_inr(w["prior_balance_paise"]),
                "payment_formatted": format_inr(w["payment_paise"]),
                "new_balance_formatted": format_inr(w["new_balance_paise"]),
                "advance_formatted": format_inr(w["advance_paise"]),
            }
            for w in result["advance_warnings"]
        ],
        "saved_transactions": [
            {
                **tx,
                "amount_formatted": format_inr(tx["amount_paise"]),
                "resulting_balance_formatted": format_inr(tx["resulting_balance_paise"]),
            }
            for tx in result["saved_transactions"]
        ],
    }


@app.get("/api/customers")
def api_list_customers(q: str = Query("", max_length=100)) -> dict[str, Any]:
    try:
        customers = list_customer_summaries(search_query=q, db_path=_db_path())
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"customers": [_serialize_customer(c) for c in customers]}


@app.post("/api/customers", status_code=201)
def api_create_customer(payload: CreateCustomerRequest) -> dict[str, Any]:
    try:
        dbp = _db_path()
        created = create_customer(
            payload.name,
            force_create=payload.force_create,
            db_path=dbp,
        )
        summary = get_customer_summary(int(created["id"]), db_path=dbp)
        return _serialize_customer(summary)
    except CustomerAlreadyExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/customers/duplicates")
def api_list_duplicate_customers() -> dict[str, Any]:
    try:
        dbp = _db_path()
        groups = find_potential_duplicate_customers(db_path=dbp)
        serialized_groups = []
        for g in groups:
            serialized_custs = []
            for c in g["customers"]:
                summary = get_customer_summary(int(c["id"]), db_path=dbp)
                serialized_custs.append(_serialize_customer(summary))
            serialized_groups.append(
                {
                    "group_key": g["group_key"],
                    "confidence": g["confidence"],
                    "reason": g["reason"],
                    "customers": serialized_custs,
                }
            )
        return {"duplicates": serialized_groups}
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/customers/merge")
def api_merge_customers(payload: MergeCustomersRequest) -> dict[str, Any]:
    try:
        dbp = _db_path()
        result = merge_duplicate_customers(
            source_customer_id=payload.source_customer_id,
            target_customer_id=payload.target_customer_id,
            db_path=dbp,
        )
        target_summary = get_customer_summary(
            int(result["target_customer_id"]), db_path=dbp
        )
        return {
            **result,
            "customer": _serialize_customer(target_summary),
        }
    except CustomerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, AliasConflictError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/customers/resolve")
def api_resolve_customer(name: str = Query(..., min_length=1, max_length=100)) -> dict[str, Any]:
    try:
        return resolve_customer_identity(name, db_path=_db_path())
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/customers/{customer_id}")
def api_get_customer(customer_id: int) -> dict[str, Any]:
    try:
        dbp = _db_path()
        summary = get_customer_summary(customer_id, db_path=dbp)
        txs = list_transactions(customer_id=customer_id, db_path=dbp)
    except CustomerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "customer": _serialize_customer(summary),
        "transactions": [_serialize_transaction(t) for t in txs],
    }


@app.get("/api/customers/{customer_id}/aliases")
def api_list_customer_aliases(customer_id: int) -> dict[str, Any]:
    try:
        dbp = _db_path()
        get_customer_summary(customer_id, db_path=dbp)
        aliases = list_customer_aliases(customer_id=customer_id, db_path=dbp)
        return {"aliases": aliases}
    except CustomerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/customers/{customer_id}/aliases", status_code=201)
def api_add_customer_alias(customer_id: int, payload: AddAliasRequest) -> dict[str, Any]:
    try:
        alias = add_customer_alias(
            customer_id=customer_id,
            alias_name=payload.alias_name,
            source="manual",
            reassign=payload.reassign,
            db_path=_db_path(),
        )
        return {"alias": alias}
    except CustomerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AliasConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.delete("/api/customers/{customer_id}/aliases/{alias_id}")
def api_delete_customer_alias(customer_id: int, alias_id: int) -> dict[str, Any]:
    try:
        dbp = _db_path()
        get_customer_summary(customer_id, db_path=dbp)
        deleted = delete_customer_alias(alias_id=alias_id, db_path=dbp)
        if not deleted:
            raise HTTPException(status_code=404, detail="Alias not found.")
        return {"deleted": True, "alias_id": alias_id}
    except CustomerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/transactions")
def api_list_transactions(
    customer_id: int | None = Query(None),
    tx_type: str = Query("all"),
    q: str = Query(""),
) -> dict[str, Any]:
    try:
        txs = list_transactions(customer_id=customer_id, tx_type=tx_type, db_path=_db_path())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    needle = q.strip().casefold()
    serialized = [_serialize_transaction(t) for t in txs]
    if needle:
        serialized = [
            t
            for t in serialized
            if needle in t["customer_name"].casefold()
            or needle in (t.get("source_display") or "").casefold()
            or needle in t["type"].casefold()
        ]
    return {"transactions": serialized}


@app.get("/api/reminders")
def api_generate_reminder(
    customer_id: int = Query(...),
    language: Literal["English", "Hindi", "Bengali"] = Query("English"),
) -> dict[str, Any]:
    try:
        summary = get_customer_summary(customer_id, db_path=_db_path())
    except CustomerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DatabaseError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    settings = _load_settings()
    outstanding = int(summary["outstanding_paise"])
    advance = int(summary["advance_paise"])
    reminder_text = generate_reminder(
        customer_name=summary["name"],
        balance_paise=outstanding,
        language=language,
        business_name=settings["shop_name"],
        advance_paise=advance,
    )
    return {
        "customer": _serialize_customer(summary),
        "language": language,
        "shop_name": settings["shop_name"],
        "reminder_text": reminder_text,
    }


if FRONTEND_DIST.exists() and (FRONTEND_DIST / "index.html").exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found")
        target = FRONTEND_DIST / full_path
        if full_path and target.is_file():
            return FileResponse(str(target))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
