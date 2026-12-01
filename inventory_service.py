"""Inventory Management service for Voice Khata.

Uses integer milli-units (1 unit = 1000 milli-units) and integer paise
with Python Decimal for all stock and valuation arithmetic.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from database import DEFAULT_DB_PATH, get_connection, init_db
from ledger import LedgerValidationError, format_inr, rupees_to_paise

VALID_GST_BPS = (0, 500, 1200, 1800, 2800)
VALID_UNITS = ("piece", "kg", "gram", "litre", "ml", "packet", "box", "dozen", "bottle", "bag")


class InventoryError(ValueError):
    """Base error for inventory validation and stock safeguards."""


class InsufficientStockError(InventoryError):
    """Raised when stock OUT or sale exceeds available stock and negative stock is disallowed."""


class ProductNotFoundError(InventoryError):
    """Raised when a product does not exist in the active shop workspace."""


class DuplicateSkuError(InventoryError):
    """Raised when attempting to create or rename a product to an existing SKU in the shop."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def qty_to_milli(qty: int | float | str | Decimal | None, allow_zero: bool = False) -> int:
    """Convert a decimal quantity (e.g. 1.5 kg) into integer milli-units (1500)."""
    if qty is None or isinstance(qty, bool):
        raise InventoryError("Quantity is required.")
    try:
        dec = Decimal(str(qty).strip())
    except (InvalidOperation, ValueError) as exc:
        raise InventoryError(f"Invalid quantity '{qty}'.") from exc
    if not dec.is_finite():
        raise InventoryError("Quantity must be finite.")
    if allow_zero and dec < 0:
        raise InventoryError("Quantity cannot be negative.")
    if not allow_zero and dec <= 0:
        raise InventoryError("Quantity must be greater than zero.")
    exp = dec.as_tuple().exponent
    if isinstance(exp, int) and exp < -3:
        raise InventoryError("Quantity supports at most 3 decimal places.")
    return int((dec * Decimal("1000")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def milli_to_qty_str(milli: int) -> str:
    dec = (Decimal(int(milli)) / Decimal("1000")).normalize()
    s = format(dec, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def milli_to_qty_float(milli: int) -> float:
    return float(Decimal(int(milli)) / Decimal("1000"))


def gst_percent_to_bps(gst_percent: int | float | str | None) -> int:
    if gst_percent is None or str(gst_percent).strip() == "":
        return 0
    try:
        dec = Decimal(str(gst_percent).strip())
    except (InvalidOperation, ValueError) as exc:
        raise InventoryError(f"Invalid GST percentage '{gst_percent}'.") from exc
    bps = int((dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if bps not in VALID_GST_BPS:
        raise InventoryError("GST percentage must be one of 0%, 5%, 12%, 18%, or 28%.")
    return bps


def _calc_line_value_paise(stock_milli: int, unit_price_paise: int) -> int:
    if stock_milli <= 0 or unit_price_paise <= 0:
        return 0
    val = (
        Decimal(int(stock_milli)) * Decimal(int(unit_price_paise)) / Decimal("1000")
    ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(val)


def _serialize_product(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    r = dict(row)
    stock_milli = int(r["stock_milli"])
    thresh_milli = int(r["low_stock_threshold_milli"])
    purch_paise = int(r["purchase_price_paise"])
    sell_paise = int(r["selling_price_paise"])
    gst_bps = int(r["gst_rate_bps"])
    is_out = stock_milli <= 0
    is_low = (not is_out) and (stock_milli <= thresh_milli)
    purch_val = _calc_line_value_paise(stock_milli, purch_paise)
    sell_val = _calc_line_value_paise(stock_milli, sell_paise)
    return {
        "id": int(r["id"]),
        "shop_id": str(r["shop_id"]),
        "name": str(r["name"]),
        "sku": str(r["sku"]),
        "category": str(r["category"]),
        "unit": str(r["unit"]),
        "purchase_price_paise": purch_paise,
        "purchase_price_formatted": format_inr(purch_paise),
        "selling_price_paise": sell_paise,
        "selling_price_formatted": format_inr(sell_paise),
        "stock_milli": stock_milli,
        "stock_qty": milli_to_qty_float(stock_milli),
        "stock_qty_display": milli_to_qty_str(stock_milli),
        "low_stock_threshold_milli": thresh_milli,
        "low_stock_threshold_qty": milli_to_qty_float(thresh_milli),
        "gst_rate_bps": gst_bps,
        "gst_percent": gst_bps // 100,
        "is_out_of_stock": is_out,
        "is_low_stock": is_low,
        "stock_status": "out_of_stock" if is_out else ("low_stock" if is_low else "in_stock"),
        "purchase_value_paise": purch_val,
        "purchase_value_formatted": format_inr(purch_val),
        "selling_value_paise": sell_val,
        "selling_value_formatted": format_inr(sell_val),
        "is_active": bool(r["is_active"]),
        "created_at": str(r["created_at"]),
        "updated_at": str(r["updated_at"]),
    }


def _generate_sku(conn: sqlite3.Connection, shop_id: str, name: str) -> str:
    prefix = "".join(ch for ch in name.upper() if ch.isalnum())[:4] or "ITEM"
    count = conn.execute(
        "SELECT COUNT(*) AS cnt FROM products WHERE shop_id = ?", (shop_id,)
    ).fetchone()["cnt"]
    seq = int(count) + 1
    while True:
        candidate = f"{prefix}-{seq:03d}"
        exists = conn.execute(
            "SELECT 1 FROM products WHERE shop_id = ? AND sku = ?",
            (shop_id, candidate),
        ).fetchone()
        if not exists:
            return candidate
        seq += 1


def create_product(
    name: str,
    sku: str = "",
    category: str = "General",
    unit: str = "piece",
    purchase_price_rupees: int | float | str | Decimal = 0,
    selling_price_rupees: int | float | str | Decimal = 0,
    initial_stock: int | float | str | Decimal = 0,
    low_stock_threshold: int | float | str | Decimal = 5,
    gst_percent: int | float | str = 0,
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    cleaned_name = " ".join((name or "").strip().split())
    if not cleaned_name:
        raise InventoryError("Product name is required.")

    cleaned_category = " ".join((category or "General").strip().split()) or "General"
    cleaned_unit = (unit or "piece").strip().lower() or "piece"

    try:
        purch_paise = (
            0
            if Decimal(str(purchase_price_rupees or 0)) == 0
            else rupees_to_paise(purchase_price_rupees)
        )
        sell_paise = (
            0
            if Decimal(str(selling_price_rupees or 0)) == 0
            else rupees_to_paise(selling_price_rupees)
        )
    except (LedgerValidationError, InvalidOperation) as exc:
        raise InventoryError(str(exc)) from exc

    stock_milli = qty_to_milli(initial_stock, allow_zero=True)
    thresh_milli = qty_to_milli(low_stock_threshold, allow_zero=True)
    gst_bps = gst_percent_to_bps(gst_percent)

    init_db(db_path)
    now_iso = _utc_now_iso()
    with get_connection(db_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cleaned_sku = " ".join((sku or "").strip().split()).upper()
            if not cleaned_sku:
                cleaned_sku = _generate_sku(conn, shop_id, cleaned_name)
            else:
                dup = conn.execute(
                    "SELECT id FROM products WHERE shop_id = ? AND sku = ?",
                    (shop_id, cleaned_sku),
                ).fetchone()
                if dup is not None:
                    raise DuplicateSkuError(f"SKU '{cleaned_sku}' already exists.")

            cur = conn.execute(
                """
                INSERT INTO products (
                    shop_id, name, sku, category, unit,
                    purchase_price_paise, selling_price_paise,
                    stock_milli, low_stock_threshold_milli, gst_rate_bps,
                    is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    shop_id,
                    cleaned_name,
                    cleaned_sku,
                    cleaned_category,
                    cleaned_unit,
                    purch_paise,
                    sell_paise,
                    stock_milli,
                    thresh_milli,
                    gst_bps,
                    now_iso,
                    now_iso,
                ),
            )
            product_id = int(cur.lastrowid)
            if stock_milli > 0:
                conn.execute(
                    """
                    INSERT INTO inventory_movements (
                        shop_id, product_id, movement_type, delta_milli,
                        resulting_stock_milli, unit_cost_paise,
                        reference_type, reference_id, note, created_at
                    ) VALUES (?, ?, 'STOCK_IN', ?, ?, ?, 'OPENING_STOCK', ?, 'Opening stock', ?)
                    """,
                    (
                        shop_id,
                        product_id,
                        stock_milli,
                        stock_milli,
                        purch_paise,
                        f"open-{product_id}",
                        now_iso,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM products WHERE id = ?", (product_id,)
            ).fetchone()
            conn.commit()
            return _serialize_product(row)
        except Exception:
            conn.rollback()
            raise


def update_product(
    product_id: int,
    name: str | None = None,
    sku: str | None = None,
    category: str | None = None,
    unit: str | None = None,
    purchase_price_rupees: int | float | str | Decimal | None = None,
    selling_price_rupees: int | float | str | Decimal | None = None,
    low_stock_threshold: int | float | str | Decimal | None = None,
    gst_percent: int | float | str | None = None,
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    init_db(db_path)
    now_iso = _utc_now_iso()
    with get_connection(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM products WHERE id = ? AND shop_id = ? AND is_active = 1",
            (int(product_id), shop_id),
        ).fetchone()
        if existing is None:
            raise ProductNotFoundError(f"Product id {product_id} not found.")

        next_name = (
            " ".join(name.strip().split()) if name is not None else str(existing["name"])
        )
        if not next_name:
            raise InventoryError("Product name cannot be empty.")

        next_sku = (
            " ".join(sku.strip().split()).upper()
            if sku is not None and sku.strip()
            else str(existing["sku"])
        )
        if next_sku != str(existing["sku"]):
            dup = conn.execute(
                "SELECT id FROM products WHERE shop_id = ? AND sku = ? AND id != ?",
                (shop_id, next_sku, int(product_id)),
            ).fetchone()
            if dup is not None:
                raise DuplicateSkuError(f"SKU '{next_sku}' already exists.")

        next_cat = (
            " ".join(category.strip().split()) or "General"
            if category is not None
            else str(existing["category"])
        )
        next_unit = (
            unit.strip().lower() or "piece" if unit is not None else str(existing["unit"])
        )

        try:
            next_purch = (
                int(existing["purchase_price_paise"])
                if purchase_price_rupees is None
                else (
                    0
                    if Decimal(str(purchase_price_rupees)) == 0
                    else rupees_to_paise(purchase_price_rupees)
                )
            )
            next_sell = (
                int(existing["selling_price_paise"])
                if selling_price_rupees is None
                else (
                    0
                    if Decimal(str(selling_price_rupees)) == 0
                    else rupees_to_paise(selling_price_rupees)
                )
            )
        except (LedgerValidationError, InvalidOperation) as exc:
            raise InventoryError(str(exc)) from exc

        next_thresh = (
            int(existing["low_stock_threshold_milli"])
            if low_stock_threshold is None
            else qty_to_milli(low_stock_threshold, allow_zero=True)
        )
        next_gst = (
            int(existing["gst_rate_bps"])
            if gst_percent is None
            else gst_percent_to_bps(gst_percent)
        )

        conn.execute(
            """
            UPDATE products
            SET name = ?, sku = ?, category = ?, unit = ?,
                purchase_price_paise = ?, selling_price_paise = ?,
                low_stock_threshold_milli = ?, gst_rate_bps = ?, updated_at = ?
            WHERE id = ? AND shop_id = ?
            """,
            (
                next_name,
                next_sku,
                next_cat,
                next_unit,
                next_purch,
                next_sell,
                next_thresh,
                next_gst,
                now_iso,
                int(product_id),
                shop_id,
            ),
        )
        conn.commit()
        updated = conn.execute(
            "SELECT * FROM products WHERE id = ?", (int(product_id),)
        ).fetchone()
        return _serialize_product(updated)


def delete_product(
    product_id: int,
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Delete or safely archive a product.

    Blocks deletion if positive stock remains; archives (is_active=0) if movement history exists
    so audit logs and invoices remain intact.
    """
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM products WHERE id = ? AND shop_id = ? AND is_active = 1",
            (int(product_id), shop_id),
        ).fetchone()
        if row is None:
            raise ProductNotFoundError(f"Product id {product_id} not found.")
        if int(row["stock_milli"]) > 0:
            raise InventoryError(
                f"Cannot delete '{row['name']}' while {milli_to_qty_str(int(row['stock_milli']))} "
                f"{row['unit']} remains in stock. Adjust stock to 0 first."
            )
        has_movements = conn.execute(
            "SELECT 1 FROM inventory_movements WHERE product_id = ? LIMIT 1",
            (int(product_id),),
        ).fetchone()
        has_invoices = conn.execute(
            "SELECT 1 FROM invoice_items WHERE product_id = ? LIMIT 1",
            (int(product_id),),
        ).fetchone()
        if has_movements or has_invoices:
            conn.execute(
                "UPDATE products SET is_active = 0, updated_at = ? WHERE id = ?",
                (_utc_now_iso(), int(product_id)),
            )
            conn.commit()
            return {"deleted": True, "archived": True, "product_id": int(product_id)}
        conn.execute("DELETE FROM products WHERE id = ?", (int(product_id),))
        conn.commit()
        return {"deleted": True, "archived": False, "product_id": int(product_id)}


def apply_stock_movement_in_conn(
    conn: sqlite3.Connection,
    product_id: int,
    movement_type: str,
    delta_milli: int,
    shop_id: str = "default",
    allow_negative_stock: bool = False,
    unit_cost_paise: int | None = None,
    reference_type: str = "",
    reference_id: str = "",
    note: str = "",
) -> dict[str, Any]:
    """Atomically apply a stock delta inside an active SQLite transaction."""
    if reference_type and reference_id:
        existing_ref = conn.execute(
            """
            SELECT id, resulting_stock_milli FROM inventory_movements
            WHERE shop_id = ? AND product_id = ? AND reference_type = ? AND reference_id = ?
            """,
            (shop_id, int(product_id), reference_type, reference_id),
        ).fetchone()
        if existing_ref is not None:
            return {
                "movement_id": int(existing_ref["id"]),
                "resulting_stock_milli": int(existing_ref["resulting_stock_milli"]),
                "skipped_duplicate": True,
            }

    prod = conn.execute(
        "SELECT * FROM products WHERE id = ? AND shop_id = ? AND is_active = 1",
        (int(product_id), shop_id),
    ).fetchone()
    if prod is None:
        raise ProductNotFoundError(f"Product id {product_id} not found.")

    current_milli = int(prod["stock_milli"])
    new_milli = current_milli + int(delta_milli)
    if new_milli < 0 and not allow_negative_stock:
        raise InsufficientStockError(
            f"Insufficient stock for '{prod['name']}': available "
            f"{milli_to_qty_str(current_milli)} {prod['unit']}, requested "
            f"{milli_to_qty_str(abs(int(delta_milli)))} {prod['unit']}."
        )

    now_iso = _utc_now_iso()
    cost_paise = (
        int(prod["purchase_price_paise"])
        if unit_cost_paise is None
        else int(unit_cost_paise)
    )
    conn.execute(
        "UPDATE products SET stock_milli = ?, updated_at = ? WHERE id = ?",
        (new_milli, now_iso, int(product_id)),
    )
    cur = conn.execute(
        """
        INSERT INTO inventory_movements (
            shop_id, product_id, movement_type, delta_milli,
            resulting_stock_milli, unit_cost_paise,
            reference_type, reference_id, note, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            shop_id,
            int(product_id),
            movement_type,
            int(delta_milli),
            new_milli,
            cost_paise,
            reference_type,
            reference_id,
            note,
            now_iso,
        ),
    )
    return {
        "movement_id": int(cur.lastrowid),
        "resulting_stock_milli": new_milli,
        "skipped_duplicate": False,
    }


def record_stock_movement(
    product_id: int,
    movement_type: str,
    quantity: int | float | str | Decimal,
    note: str = "",
    allow_negative_stock: bool = False,
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Record manual STOCK_IN, STOCK_OUT, or ADJUSTMENT (target stock level)."""
    if movement_type not in ("STOCK_IN", "STOCK_OUT", "ADJUSTMENT"):
        raise InventoryError(f"Unsupported movement type '{movement_type}'.")

    init_db(db_path)
    with get_connection(db_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE;")
            prod = conn.execute(
                "SELECT * FROM products WHERE id = ? AND shop_id = ? AND is_active = 1",
                (int(product_id), shop_id),
            ).fetchone()
            if prod is None:
                raise ProductNotFoundError(f"Product id {product_id} not found.")

            if movement_type == "ADJUSTMENT":
                target_milli = qty_to_milli(quantity, allow_zero=True)
                delta_milli = target_milli - int(prod["stock_milli"])
                if delta_milli == 0:
                    raise InventoryError("Adjusted stock matches current stock.")
            elif movement_type == "STOCK_IN":
                delta_milli = qty_to_milli(quantity, allow_zero=False)
            else:
                delta_milli = -qty_to_milli(quantity, allow_zero=False)

            mov = apply_stock_movement_in_conn(
                conn=conn,
                product_id=int(product_id),
                movement_type=movement_type,
                delta_milli=delta_milli,
                shop_id=shop_id,
                allow_negative_stock=allow_negative_stock,
                note=note.strip(),
            )
            updated_row = conn.execute(
                "SELECT * FROM products WHERE id = ?", (int(product_id),)
            ).fetchone()
            conn.commit()
            return {
                "product": _serialize_product(updated_row),
                "movement_id": mov["movement_id"],
            }
        except Exception:
            conn.rollback()
            raise


def list_products(
    search: str = "",
    category: str = "all",
    stock_filter: str = "all",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    clauses = ["shop_id = ?", "is_active = 1"]
    params: list[Any] = [shop_id]

    q = (search or "").strip()
    if q:
        clauses.append("(name LIKE ? COLLATE NOCASE OR sku LIKE ? COLLATE NOCASE)")
        params.extend([f"%{q}%", f"%{q}%"])
    if category and category != "all":
        clauses.append("category = ? COLLATE NOCASE")
        params.append(category)

    where_sql = " AND ".join(clauses)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM products WHERE {where_sql} ORDER BY name COLLATE NOCASE ASC",
            tuple(params),
        ).fetchall()

    items = [_serialize_product(r) for r in rows]
    if stock_filter == "low":
        items = [p for p in items if p["is_low_stock"]]
    elif stock_filter == "out":
        items = [p for p in items if p["is_out_of_stock"]]
    return items


def get_inventory_dashboard(
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    products = list_products(shop_id=shop_id, db_path=db_path)
    total_qty_milli = sum(max(0, int(p["stock_milli"])) for p in products)
    total_purch_paise = sum(int(p["purchase_value_paise"]) for p in products)
    total_sell_paise = sum(int(p["selling_value_paise"]) for p in products)
    low_stock = [p for p in products if p["is_low_stock"]]
    out_of_stock = [p for p in products if p["is_out_of_stock"]]
    categories = sorted({p["category"] for p in products})

    return {
        "total_products": len(products),
        "total_quantity_display": milli_to_qty_str(total_qty_milli),
        "total_quantity": milli_to_qty_float(total_qty_milli),
        "purchase_value_paise": total_purch_paise,
        "purchase_value_formatted": format_inr(total_purch_paise),
        "selling_value_paise": total_sell_paise,
        "selling_value_formatted": format_inr(total_sell_paise),
        "low_stock_count": len(low_stock),
        "out_of_stock_count": len(out_of_stock),
        "low_stock_products": low_stock,
        "out_of_stock_products": out_of_stock,
        "categories": categories,
    }


def list_product_movements(
    product_id: int | None = None,
    limit: int = 100,
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    clauses = ["m.shop_id = ?"]
    params: list[Any] = [shop_id]
    if product_id is not None:
        clauses.append("m.product_id = ?")
        params.append(int(product_id))
    where_sql = " AND ".join(clauses)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT m.*, p.name AS product_name, p.sku AS product_sku, p.unit AS product_unit
            FROM inventory_movements m
            INNER JOIN products p ON p.id = m.product_id
            WHERE {where_sql}
            ORDER BY m.id DESC
            LIMIT ?
            """,
            (*params, int(limit)),
        ).fetchall()
    return [
        {
            "id": int(r["id"]),
            "product_id": int(r["product_id"]),
            "product_name": str(r["product_name"]),
            "product_sku": str(r["product_sku"]),
            "product_unit": str(r["product_unit"]),
            "movement_type": str(r["movement_type"]),
            "delta_milli": int(r["delta_milli"]),
            "delta_display": (
                ("+" if int(r["delta_milli"]) > 0 else "")
                + milli_to_qty_str(int(r["delta_milli"]))
            ),
            "resulting_stock_milli": int(r["resulting_stock_milli"]),
            "resulting_stock_display": milli_to_qty_str(int(r["resulting_stock_milli"])),
            "unit_cost_paise": int(r["unit_cost_paise"]),
            "unit_cost_formatted": format_inr(int(r["unit_cost_paise"])),
            "reference_type": str(r["reference_type"]),
            "reference_id": str(r["reference_id"]),
            "note": str(r["note"]),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]
