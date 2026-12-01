"""Supplier Management FastAPI routes."""

from __future__ import annotations

import os
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

import database as db_mod
from supplier_service import (
    DuplicateSupplierError,
    SupplierError,
    SupplierNotFoundError,
    create_supplier,
    export_supplier_ledger_csv,
    get_supplier_dashboard,
    get_supplier_detail,
    list_suppliers,
    record_supplier_transaction,
)

router = APIRouter(tags=["suppliers"])


def _db_path() -> str:
    return os.environ.get("VOICE_KHATA_DB", str(db_mod.DEFAULT_DB_PATH))


def _resolve_shop_id(x_shop_id: str | None) -> str:
    return (x_shop_id or "").strip() or "default"


class SupplierCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default="", max_length=30)
    address: str = Field(default="", max_length=200)
    opening_payable_rupees: float | str = 0
    preferred_language: str = Field(default="Hindi", max_length=30)
    notes: str = Field(default="", max_length=300)


class SupplierTxRequest(BaseModel):
    supplier_id: int
    type: Literal["PURCHASE", "PAYMENT", "OPENING_BALANCE"]
    amount_rupees: float | str
    payment_method: Literal["cash", "upi", "bank", "credit", "other"] = "cash"
    description: str = Field(default="", max_length=200)
    batch_id: str = Field(default="", max_length=64)


@router.get("/api/suppliers/dashboard")
def api_supplier_dashboard(
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return get_supplier_dashboard(shop_id=_resolve_shop_id(x_shop_id), db_path=_db_path())


@router.get("/api/suppliers")
def api_list_suppliers(
    q: str = Query(""),
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return {
        "suppliers": list_suppliers(
            search=q, shop_id=_resolve_shop_id(x_shop_id), db_path=_db_path()
        )
    }


@router.post("/api/suppliers", status_code=201)
def api_create_supplier(
    payload: SupplierCreateRequest,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    try:
        return create_supplier(
            name=payload.name,
            phone=payload.phone,
            address=payload.address,
            opening_payable_rupees=payload.opening_payable_rupees,
            preferred_language=payload.preferred_language,
            notes=payload.notes,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    except DuplicateSupplierError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SupplierError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/suppliers/{supplier_id}")
def api_get_supplier_detail(
    supplier_id: int,
    date_from: str = Query(""),
    date_to: str = Query(""),
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    try:
        return get_supplier_detail(
            supplier_id=supplier_id,
            date_from=date_from,
            date_to=date_to,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    except SupplierNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/suppliers/{supplier_id}/csv")
def api_export_supplier_csv(
    supplier_id: int,
    date_from: str = Query(""),
    date_to: str = Query(""),
    x_shop_id: str | None = Header(default=None),
) -> Response:
    try:
        csv_text = export_supplier_ledger_csv(
            supplier_id=supplier_id,
            date_from=date_from,
            date_to=date_to,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
        return Response(
            content=csv_text,
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="supplier-{supplier_id}-ledger.csv"'
            },
        )
    except SupplierNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/supplier-transactions", status_code=201)
def api_create_supplier_tx(
    payload: SupplierTxRequest,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    try:
        return record_supplier_transaction(
            supplier_id=payload.supplier_id,
            tx_type=payload.type,
            amount_rupees=payload.amount_rupees,
            payment_method=payload.payment_method,
            description=payload.description,
            batch_id=payload.batch_id,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    except SupplierNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SupplierError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
