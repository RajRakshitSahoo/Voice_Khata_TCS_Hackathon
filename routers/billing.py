"""GST & Non-GST Billing FastAPI routes."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

import database as db_mod
from billing_service import (
    BillingError,
    InvoiceNotFoundError,
    build_invoice_whatsapp_text,
    confirm_invoice,
    create_or_update_draft_invoice,
    get_invoice,
    list_invoices,
    render_invoice_html,
    render_invoice_pdf,
)
from inventory_service import InsufficientStockError, InventoryError

router = APIRouter(tags=["billing"])


def _db_path() -> str:
    return os.environ.get("VOICE_KHATA_DB", str(db_mod.DEFAULT_DB_PATH))


def _resolve_shop_id(x_shop_id: str | None) -> str:
    return (x_shop_id or "").strip() or "default"


def _load_shop_settings() -> dict[str, Any]:
    import api as api_module

    return api_module._load_settings()


class InvoiceItemInput(BaseModel):
    product_id: int | None = None
    item_name: str = Field(default="", max_length=150)
    unit: str = Field(default="piece", max_length=24)
    quantity: int | float | str = 1
    unit_price_rupees: int | float | str | None = None
    cost_price_rupees: int | float | str | None = None
    discount_rupees: int | float | str = 0
    gst_percent: int | float | str | None = None


class InvoiceDraftRequest(BaseModel):
    invoice_type: Literal["SALE", "PURCHASE", "EXPENSE"]
    invoice_date: str = ""
    customer_id: int | None = None
    supplier_id: int | None = None
    party_name: str = ""
    party_phone: str = ""
    is_gst_invoice: bool = False
    supply_type: Literal["INTRA_STATE", "INTER_STATE"] = "INTRA_STATE"
    pricing_mode: Literal["EXCLUSIVE", "INCLUSIVE"] = "EXCLUSIVE"
    invoice_discount_rupees: int | float | str = 0
    paid_rupees: int | float | str | None = None
    payment_method: Literal["cash", "upi", "bank", "credit", "other"] = "cash"
    notes: str = ""
    confirm_immediately: bool = False
    items: list[InvoiceItemInput]


class ConfirmInvoiceRequest(BaseModel):
    allow_negative_stock: bool | None = None


@router.get("/api/invoices")
def api_list_invoices(
    q: str = Query(""),
    invoice_type: str = Query("all"),
    payment_status: str = Query("all"),
    date_from: str = Query(""),
    date_to: str = Query(""),
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return {
        "invoices": list_invoices(
            search=q,
            invoice_type=invoice_type,
            payment_status=payment_status,
            date_from=date_from,
            date_to=date_to,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    }


@router.post("/api/invoices", status_code=201)
def api_create_invoice(
    payload: InvoiceDraftRequest,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    settings = _load_shop_settings()
    shop_id = _resolve_shop_id(x_shop_id)
    try:
        inv = create_or_update_draft_invoice(
            invoice_type=payload.invoice_type,
            items=[i.model_dump() for i in payload.items],
            invoice_date=payload.invoice_date,
            customer_id=payload.customer_id,
            supplier_id=payload.supplier_id,
            party_name=payload.party_name,
            party_phone=payload.party_phone,
            is_gst_invoice=payload.is_gst_invoice,
            supply_type=payload.supply_type,
            pricing_mode=payload.pricing_mode,
            invoice_discount_rupees=payload.invoice_discount_rupees,
            paid_rupees=payload.paid_rupees,
            payment_method=payload.payment_method,
            notes=payload.notes,
            shop_gst_registered=bool(settings.get("gst_registered", False)),
            shop_id=shop_id,
            db_path=_db_path(),
        )
        if payload.confirm_immediately:
            inv = confirm_invoice(
                invoice_id=int(inv["id"]),
                allow_negative_stock=bool(settings.get("allow_negative_stock", False)),
                shop_id=shop_id,
                db_path=_db_path(),
            )
        return inv
    except InsufficientStockError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (BillingError, InventoryError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/api/invoices/{invoice_id}")
def api_update_draft_invoice(
    invoice_id: int,
    payload: InvoiceDraftRequest,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    settings = _load_shop_settings()
    try:
        return create_or_update_draft_invoice(
            invoice_id=invoice_id,
            invoice_type=payload.invoice_type,
            items=[i.model_dump() for i in payload.items],
            invoice_date=payload.invoice_date,
            customer_id=payload.customer_id,
            supplier_id=payload.supplier_id,
            party_name=payload.party_name,
            party_phone=payload.party_phone,
            is_gst_invoice=payload.is_gst_invoice,
            supply_type=payload.supply_type,
            pricing_mode=payload.pricing_mode,
            invoice_discount_rupees=payload.invoice_discount_rupees,
            paid_rupees=payload.paid_rupees,
            payment_method=payload.payment_method,
            notes=payload.notes,
            shop_gst_registered=bool(settings.get("gst_registered", False)),
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    except InvoiceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (BillingError, InventoryError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/invoices/{invoice_id}/confirm")
def api_confirm_invoice(
    invoice_id: int,
    payload: ConfirmInvoiceRequest | None = None,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    settings = _load_shop_settings()
    allow_neg = (
        payload.allow_negative_stock
        if payload and payload.allow_negative_stock is not None
        else bool(settings.get("allow_negative_stock", False))
    )
    try:
        return confirm_invoice(
            invoice_id=invoice_id,
            allow_negative_stock=allow_neg,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    except InvoiceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InsufficientStockError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (BillingError, InventoryError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/invoices/{invoice_id}")
def api_get_invoice(
    invoice_id: int,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    settings = _load_shop_settings()
    try:
        inv = get_invoice(invoice_id, shop_id=_resolve_shop_id(x_shop_id), db_path=_db_path())
        return {
            **inv,
            "whatsapp_summary": build_invoice_whatsapp_text(
                inv, shop_name=str(settings.get("shop_name") or "Voice Khata")
            ),
        }
    except InvoiceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/invoices/{invoice_id}/html")
def api_invoice_html(
    invoice_id: int,
    x_shop_id: str | None = Header(default=None),
) -> HTMLResponse:
    settings = _load_shop_settings()
    try:
        inv = get_invoice(invoice_id, shop_id=_resolve_shop_id(x_shop_id), db_path=_db_path())
    except InvoiceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    doc = render_invoice_html(
        inv,
        shop_name=str(settings.get("shop_name") or "Voice Khata"),
        shop_gstin=str(settings.get("gstin") or ""),
        shop_address=str(settings.get("location") or ""),
    )
    return HTMLResponse(
        content=doc,
        headers={
            "Content-Disposition": f'attachment; filename="{inv["invoice_number"]}.html"'
        },
    )


@router.get("/api/invoices/{invoice_id}/pdf")
def api_invoice_pdf(
    invoice_id: int,
    x_shop_id: str | None = Header(default=None),
) -> Response:
    settings = _load_shop_settings()
    try:
        inv = get_invoice(invoice_id, shop_id=_resolve_shop_id(x_shop_id), db_path=_db_path())
    except InvoiceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    pdf_bytes = render_invoice_pdf(
        inv, shop_name=str(settings.get("shop_name") or "Voice Khata")
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{inv["invoice_number"]}.pdf"'
        },
    )
