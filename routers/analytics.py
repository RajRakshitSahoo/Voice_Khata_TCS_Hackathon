"""Business Analytics FastAPI routes."""

from __future__ import annotations

import os
from typing import Any, Literal

from fastapi import APIRouter, Header, Query

import database as db_mod
from analytics_service import get_business_analytics

router = APIRouter(tags=["analytics"])


def _db_path() -> str:
    return os.environ.get("VOICE_KHATA_DB", str(db_mod.DEFAULT_DB_PATH))


def _resolve_shop_id(x_shop_id: str | None) -> str:
    return (x_shop_id or "").strip() or "default"


@router.get("/api/analytics")
def api_business_analytics(
    preset: Literal[
        "today", "7d", "30d", "current_month", "prev_month", "custom"
    ] = Query("30d"),
    date_from: str = Query(""),
    date_to: str = Query(""),
    x_shop_id: str | None = Header(default=None),
) -> dict[str, Any]:
    return get_business_analytics(
        preset=preset,
        date_from=date_from,
        date_to=date_to,
        shop_id=_resolve_shop_id(x_shop_id),
        db_path=_db_path(),
    )
