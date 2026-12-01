"""WhatsApp Payment Reminder History & 6-Language routes."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

import database as db_mod
from database import CustomerNotFoundError
from reminder_service import (
    get_reminder_preview,
    list_reminder_history,
    log_reminder_action,
)

router = APIRouter(tags=["reminders"])


def _db_path() -> str:
    return os.environ.get("VOICE_KHATA_DB", str(db_mod.DEFAULT_DB_PATH))


def _resolve_shop_id(x_shop_id: str | None) -> str:
    return (x_shop_id or "").strip() or "default"


def _load_shop_name() -> str:
    import api as api_module

    return str(api_module._load_settings().get("shop_name") or "Our Shop")


class ReminderLogRequest(BaseModel):
    customer_id: int
    language: Literal["English", "Hindi", "Bengali", "Odia", "Tamil", "Telugu"] = "English"
    message_text: str = Field(min_length=1)
    status: Literal["PREPARED", "MARKED_REMINDED", "SNOOZED"] = "MARKED_REMINDED"
    due_date: str = ""
    snoozed_until: str = ""


@router.get("/api/reminders/preview")
def api_reminder_preview(
    customer_id: int = Query(...),
    language: Literal["English", "Hindi", "Bengali", "Odia", "Tamil", "Telugu"] = Query("English"),
    due_date: str = Query(""),
    phone: str = Query(""),
) -> dict[str, Any]:
    try:
        return get_reminder_preview(
            customer_id=customer_id,
            language=language,
            business_name=_load_shop_name(),
            due_date=due_date,
            phone=phone,
            db_path=_db_path(),
        )
    except CustomerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/reminders/history")
def api_reminder_history(
    customer_id: int | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return {
        "history": list_reminder_history(
            customer_id=customer_id,
            limit=limit,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    }


@router.post("/api/reminders/log", status_code=201)
def api_log_reminder(
    payload: ReminderLogRequest,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    try:
        return log_reminder_action(
            customer_id=payload.customer_id,
            language=payload.language,
            message_text=payload.message_text,
            status=payload.status,
            due_date=payload.due_date,
            snoozed_until=payload.snoozed_until,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    except CustomerNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
