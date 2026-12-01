"""Daily Cashbook FastAPI routes."""

from __future__ import annotations

import os
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

import database as db_mod
from cashbook_service import (
    CashbookError,
    add_manual_cashbook_entry,
    export_cashbook_csv,
    get_cashbook_summary,
    list_cashbook_entries,
)

router = APIRouter(tags=["cashbook"])


def _db_path() -> str:
    return os.environ.get("VOICE_KHATA_DB", str(db_mod.DEFAULT_DB_PATH))


def _resolve_shop_id(x_shop_id: str | None) -> str:
    return (x_shop_id or "").strip() or "default"


class CashbookEntryCreate(BaseModel):
    entry_type: Literal["IN", "OUT"]
    payment_method: Literal["cash", "bank", "upi", "other"] = "cash"
    amount_rupees: float | str
    description: str = Field(default="", max_length=200)
    entry_date: str = ""
    customer_id: int | None = None
    supplier_id: int | None = None
    reference_id: str = Field(default="", max_length=64)


@router.get("/api/cashbook/summary")
def api_cashbook_summary(
    date_from: str = Query(""),
    date_to: str = Query(""),
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return get_cashbook_summary(
        date_from=date_from,
        date_to=date_to,
        shop_id=_resolve_shop_id(x_shop_id),
        db_path=_db_path(),
    )


@router.get("/api/cashbook/entries")
def api_list_cashbook_entries(
    date_from: str = Query(""),
    date_to: str = Query(""),
    payment_method: str = Query("all"),
    entry_type: str = Query("all"),
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return {
        "entries": list_cashbook_entries(
            date_from=date_from,
            date_to=date_to,
            payment_method=payment_method,
            entry_type=entry_type,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    }


@router.post("/api/cashbook/entries", status_code=201)
def api_create_cashbook_entry(
    payload: CashbookEntryCreate,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    try:
        return add_manual_cashbook_entry(
            entry_type=payload.entry_type,
            payment_method=payload.payment_method,
            amount_rupees=payload.amount_rupees,
            description=payload.description,
            entry_date=payload.entry_date,
            customer_id=payload.customer_id,
            supplier_id=payload.supplier_id,
            reference_id=payload.reference_id,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    except CashbookError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/cashbook/csv")
def api_export_cashbook_csv(
    date_from: str = Query(""),
    date_to: str = Query(""),
    x_shop_id: str | None = Header(default=None),
) -> Response:
    csv_text = export_cashbook_csv(
        date_from=date_from,
        date_to=date_to,
        shop_id=_resolve_shop_id(x_shop_id),
        db_path=_db_path(),
    )
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cashbook-report.csv"'},
    )
