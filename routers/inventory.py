"""Inventory & Product Management FastAPI routes."""

from __future__ import annotations

import os
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

import database as db_mod
from inventory_service import (
    DuplicateSkuError,
    InsufficientStockError,
    InventoryError,
    ProductNotFoundError,
    create_product,
    delete_product,
    get_inventory_dashboard,
    list_product_movements,
    list_products,
    record_stock_movement,
    update_product,
)

router = APIRouter(tags=["inventory"])


def _db_path() -> str:
    return os.environ.get("VOICE_KHATA_DB", str(db_mod.DEFAULT_DB_PATH))


def _resolve_shop_id(x_shop_id: str | None) -> str:
    cleaned = (x_shop_id or "").strip()
    return cleaned or "default"


class ProductCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    sku: str = Field(default="", max_length=40)
    category: str = Field(default="General", max_length=60)
    unit: str = Field(default="piece", max_length=24)
    purchase_price_rupees: float | str = 0
    selling_price_rupees: float | str = 0
    initial_stock: float | str = 0
    low_stock_threshold: float | str = 5
    gst_percent: int | float | str = 0


class ProductUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    sku: str | None = Field(default=None, max_length=40)
    category: str | None = Field(default=None, max_length=60)
    unit: str | None = Field(default=None, max_length=24)
    purchase_price_rupees: float | str | None = None
    selling_price_rupees: float | str | None = None
    low_stock_threshold: float | str | None = None
    gst_percent: int | float | str | None = None


class StockMovementRequest(BaseModel):
    movement_type: Literal["STOCK_IN", "STOCK_OUT", "ADJUSTMENT"]
    quantity: float | str
    note: str = Field(default="", max_length=200)
    allow_negative_stock: bool = False


@router.get("/api/inventory/dashboard")
def api_inventory_dashboard(
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return get_inventory_dashboard(shop_id=_resolve_shop_id(x_shop_id), db_path=_db_path())


@router.get("/api/inventory/movements")
def api_inventory_movements(
    product_id: int | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return {
        "movements": list_product_movements(
            product_id=product_id,
            limit=limit,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    }


@router.get("/api/products")
def api_list_products(
    q: str = Query(""),
    category: str = Query("all"),
    stock_filter: Literal["all", "low", "out"] = Query("all"),
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return {
        "products": list_products(
            search=q,
            category=category,
            stock_filter=stock_filter,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    }


@router.post("/api/products", status_code=201)
def api_create_product(
    payload: ProductCreateRequest,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    try:
        return create_product(
            name=payload.name,
            sku=payload.sku,
            category=payload.category,
            unit=payload.unit,
            purchase_price_rupees=payload.purchase_price_rupees,
            selling_price_rupees=payload.selling_price_rupees,
            initial_stock=payload.initial_stock,
            low_stock_threshold=payload.low_stock_threshold,
            gst_percent=payload.gst_percent,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    except DuplicateSkuError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InventoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/api/products/{product_id}")
def api_update_product(
    product_id: int,
    payload: ProductUpdateRequest,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    try:
        return update_product(
            product_id=product_id,
            name=payload.name,
            sku=payload.sku,
            category=payload.category,
            unit=payload.unit,
            purchase_price_rupees=payload.purchase_price_rupees,
            selling_price_rupees=payload.selling_price_rupees,
            low_stock_threshold=payload.low_stock_threshold,
            gst_percent=payload.gst_percent,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    except ProductNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DuplicateSkuError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InventoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/api/products/{product_id}")
def api_delete_product(
    product_id: int,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    try:
        return delete_product(
            product_id=product_id,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    except ProductNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InventoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/products/{product_id}/stock")
def api_record_stock(
    product_id: int,
    payload: StockMovementRequest,
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    try:
        return record_stock_movement(
            product_id=product_id,
            movement_type=payload.movement_type,
            quantity=payload.quantity,
            note=payload.note,
            allow_negative_stock=payload.allow_negative_stock,
            shop_id=_resolve_shop_id(x_shop_id),
            db_path=_db_path(),
        )
    except ProductNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InsufficientStockError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except InventoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
