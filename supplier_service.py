"""Supplier Management & Payables Accounting service for Voice Khata.

Maintains supplier payables and supplier advance/overpayments completely
separate from customer receivables and customer advance wallets.
All arithmetic uses integer paise in Python.
"""

from __future__ import annotations

import csv
import io
import sqlite3
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from cashbook_service import VALID_CASHBOOK_METHODS, record_cashbook_entry_in_conn
from database import DEFAULT_DB_PATH, get_connection, init_db
from ledger import LedgerValidationError, format_inr, rupees_to_paise


class SupplierError(ValueError):
    """Base error for supplier operations."""


class SupplierNotFoundError(SupplierError):
    """Raised when a supplier does not exist in the active shop workspace."""


class DuplicateSupplierError(SupplierError):
    """Raised when creating a duplicate supplier name in the same shop."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _today_local_iso() -> str:
    return datetime.now().astimezone().date().isoformat()


def _parse_utc_to_local_date(ts_str: str) -> str:
    dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    return dt.astimezone().date().isoformat()


def _apply_supplier_step(
    payable_paise: int,
    advance_paid_paise: int,
    tx_type: str,
    amount_paise: int,
) -> tuple[int, int]:
    if amount_paise <= 0:
        raise SupplierError("Transaction amount must be positive.")
    if tx_type == "OPENING_BALANCE":
        payable_paise += amount_paise
    elif tx_type == "PURCHASE":
        used_adv = min(advance_paid_paise, amount_paise)
        advance_paid_paise -= used_adv
        payable_paise += amount_paise - used_adv
    elif tx_type == "PAYMENT":
        allocated = min(payable_paise, amount_paise)
        payable_paise -= allocated
        overpayment = amount_paise - allocated
        advance_paid_paise += overpayment
    else:
        raise SupplierError(f"Unsupported supplier transaction type '{tx_type}'.")
    return payable_paise, advance_paid_paise


def _reconcile_supplier_in_conn(conn: sqlite3.Connection, supplier_id: int) -> tuple[int, int]:
    rows = conn.execute(
        """
        SELECT id, type, amount_paise, resulting_payable_paise, resulting_advance_paise
        FROM supplier_transactions
        WHERE supplier_id = ?
        ORDER BY id ASC
        """,
        (int(supplier_id),),
    ).fetchall()
    payable = 0
    advance = 0
    for r in rows:
        payable, advance = _apply_supplier_step(
            payable, advance, str(r["type"]), int(r["amount_paise"])
        )
        if (
            int(r["resulting_payable_paise"]) != payable
            or int(r["resulting_advance_paise"]) != advance
        ):
            conn.execute(
                """
                UPDATE supplier_transactions
                SET resulting_payable_paise = ?, resulting_advance_paise = ?
                WHERE id = ?
                """,
                (payable, advance, int(r["id"])),
            )
    conn.execute(
        "UPDATE suppliers SET payable_paise = ?, advance_paid_paise = ? WHERE id = ?",
        (payable, advance, int(supplier_id)),
    )
    return payable, advance


def _serialize_supplier(row: sqlite3.Row | dict[str, Any], tx_count: int = 0) -> dict[str, Any]:
    r = dict(row)
    payable = int(r["payable_paise"])
    advance = int(r["advance_paid_paise"])
    opening = int(r["opening_payable_paise"])
    return {
        "id": int(r["id"]),
        "shop_id": str(r["shop_id"]),
        "name": str(r["name"]),
        "phone": str(r["phone"]),
        "address": str(r["address"]),
        "opening_payable_paise": opening,
        "opening_payable_formatted": format_inr(opening),
        "payable_paise": payable,
        "payable_formatted": format_inr(payable),
        "advance_paid_paise": advance,
        "advance_paid_formatted": format_inr(advance),
        "preferred_language": str(r["preferred_language"]),
        "notes": str(r["notes"]),
        "transaction_count": int(r.get("transaction_count", tx_count) or 0),
        "status": "payable" if payable > 0 else ("advance" if advance > 0 else "settled"),
        "created_at": str(r["created_at"]),
    }


def _serialize_supplier_tx(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    r = dict(row)
    amt = int(r["amount_paise"])
    res_pay = int(r["resulting_payable_paise"])
    res_adv = int(r["resulting_advance_paise"])
    return {
        "id": int(r["id"]),
        "shop_id": str(r["shop_id"]),
        "supplier_id": int(r["supplier_id"]),
        "supplier_name": str(r.get("supplier_name") or ""),
        "type": str(r["type"]),
        "amount_paise": amt,
        "amount_formatted": format_inr(amt),
        "payment_method": str(r["payment_method"]),
        "reference_id": str(r["reference_id"]),
        "description": str(r["description"]),
        "resulting_payable_paise": res_pay,
        "resulting_payable_formatted": format_inr(res_pay),
        "resulting_advance_paise": res_adv,
        "resulting_advance_formatted": format_inr(res_adv),
        "created_at": str(r["created_at"]),
        "batch_id": str(r["batch_id"]),
    }


def create_supplier(
    name: str,
    phone: str = "",
    address: str = "",
    opening_payable_rupees: int | float | str | Decimal = 0,
    preferred_language: str = "Hindi",
    notes: str = "",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    cleaned_name = " ".join((name or "").strip().split())
    if not cleaned_name:
        raise SupplierError("Supplier name is required.")

    try:
        opening_paise = (
            0
            if Decimal(str(opening_payable_rupees or 0)) == 0
            else rupees_to_paise(opening_payable_rupees)
        )
    except (LedgerValidationError, InvalidOperation) as exc:
        raise SupplierError(str(exc)) from exc

    init_db(db_path)
    now_iso = _utc_now_iso()
    with get_connection(db_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE;")
            dup = conn.execute(
                "SELECT id FROM suppliers WHERE shop_id = ? AND name = ? COLLATE NOCASE",
                (shop_id, cleaned_name),
            ).fetchone()
            if dup is not None:
                raise DuplicateSupplierError(f"Supplier '{cleaned_name}' already exists.")

            cur = conn.execute(
                """
                INSERT INTO suppliers (
                    shop_id, name, phone, address, opening_payable_paise,
                    payable_paise, advance_paid_paise, preferred_language, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    shop_id,
                    cleaned_name,
                    phone.strip(),
                    address.strip(),
                    opening_paise,
                    opening_paise,
                    preferred_language.strip() or "Hindi",
                    notes.strip(),
                    now_iso,
                ),
            )
            supplier_id = int(cur.lastrowid)
            if opening_paise > 0:
                conn.execute(
                    """
                    INSERT INTO supplier_transactions (
                        shop_id, supplier_id, type, amount_paise, payment_method,
                        reference_id, description, resulting_payable_paise,
                        resulting_advance_paise, created_at, batch_id
                    ) VALUES (?, ?, 'OPENING_BALANCE', ?, 'credit', '', 'Opening payable balance', ?, 0, ?, ?)
                    """,
                    (
                        shop_id,
                        supplier_id,
                        opening_paise,
                        opening_paise,
                        now_iso,
                        f"supp-open-{supplier_id}",
                    ),
                )
            row = conn.execute(
                "SELECT * FROM suppliers WHERE id = ?", (supplier_id,)
            ).fetchone()
            conn.commit()
            return _serialize_supplier(row, tx_count=1 if opening_paise > 0 else 0)
        except Exception:
            conn.rollback()
            raise


def record_supplier_transaction_in_conn(
    conn: sqlite3.Connection,
    supplier_id: int,
    tx_type: str,
    amount_paise: int,
    payment_method: str = "credit",
    description: str = "",
    reference_id: str = "",
    batch_id: str = "",
    post_to_cashbook: bool = True,
    invoice_id: int | None = None,
    entry_date: str | None = None,
    shop_id: str = "default",
) -> dict[str, Any]:
    if tx_type not in ("PURCHASE", "PAYMENT", "OPENING_BALANCE"):
        raise SupplierError(f"Unsupported supplier transaction type '{tx_type}'.")
    if amount_paise <= 0:
        raise SupplierError("Amount must be positive.")

    supp = conn.execute(
        "SELECT * FROM suppliers WHERE id = ? AND shop_id = ?",
        (int(supplier_id), shop_id),
    ).fetchone()
    if supp is None:
        raise SupplierNotFoundError(f"Supplier id {supplier_id} not found.")

    resolved_batch = (batch_id or "").strip() or uuid.uuid4().hex
    if batch_id:
        existing_b = conn.execute(
            """
            SELECT * FROM supplier_transactions
            WHERE shop_id = ? AND supplier_id = ? AND batch_id = ? AND type = ?
            """,
            (shop_id, int(supplier_id), resolved_batch, tx_type),
        ).fetchone()
        if existing_b is not None:
            return _serialize_supplier_tx(
                {**dict(existing_b), "supplier_name": str(supp["name"])}
            )

    payable, advance = _reconcile_supplier_in_conn(conn, int(supplier_id))
    new_payable, new_advance = _apply_supplier_step(payable, advance, tx_type, amount_paise)
    now_iso = _utc_now_iso()

    cur = conn.execute(
        """
        INSERT INTO supplier_transactions (
            shop_id, supplier_id, type, amount_paise, payment_method,
            reference_id, description, resulting_payable_paise,
            resulting_advance_paise, created_at, batch_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            shop_id,
            int(supplier_id),
            tx_type,
            int(amount_paise),
            payment_method,
            reference_id,
            description.strip(),
            new_payable,
            new_advance,
            now_iso,
            resolved_batch,
        ),
    )
    tx_id = int(cur.lastrowid)
    conn.execute(
        "UPDATE suppliers SET payable_paise = ?, advance_paid_paise = ? WHERE id = ?",
        (new_payable, new_advance, int(supplier_id)),
    )

    if post_to_cashbook and tx_type == "PAYMENT" and payment_method in VALID_CASHBOOK_METHODS:
        record_cashbook_entry_in_conn(
            conn=conn,
            entry_type="OUT",
            payment_method=payment_method,
            amount_paise=int(amount_paise),
            description=description.strip() or f"Payment to supplier {supp['name']}",
            entry_date=entry_date,
            supplier_id=int(supplier_id),
            invoice_id=invoice_id,
            reference_type="SUPPLIER_TX",
            reference_id=f"stx-{tx_id}",
            shop_id=shop_id,
        )

    row = conn.execute(
        """
        SELECT st.*, s.name AS supplier_name
        FROM supplier_transactions st
        INNER JOIN suppliers s ON s.id = st.supplier_id
        WHERE st.id = ?
        """,
        (tx_id,),
    ).fetchone()
    return _serialize_supplier_tx(row)


def record_supplier_transaction(
    supplier_id: int,
    tx_type: str,
    amount_rupees: int | float | str | Decimal,
    payment_method: str = "cash",
    description: str = "",
    batch_id: str = "",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    try:
        amount_paise = rupees_to_paise(amount_rupees)
    except (LedgerValidationError, InvalidOperation) as exc:
        raise SupplierError(str(exc)) from exc

    init_db(db_path)
    with get_connection(db_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE;")
            res = record_supplier_transaction_in_conn(
                conn=conn,
                supplier_id=supplier_id,
                tx_type=tx_type,
                amount_paise=amount_paise,
                payment_method=payment_method,
                description=description,
                batch_id=batch_id,
                post_to_cashbook=True,
                shop_id=shop_id,
            )
            conn.commit()
            return res
        except Exception:
            conn.rollback()
            raise


def list_suppliers(
    search: str = "",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    clauses = ["s.shop_id = ?"]
    params: list[Any] = [shop_id]
    q = (search or "").strip()
    if q:
        clauses.append("(s.name LIKE ? COLLATE NOCASE OR s.phone LIKE ? COLLATE NOCASE)")
        params.extend([f"%{q}%", f"%{q}%"])
    where_sql = " AND ".join(clauses)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT s.*, COUNT(st.id) AS transaction_count
            FROM suppliers s
            LEFT JOIN supplier_transactions st ON st.supplier_id = s.id
            WHERE {where_sql}
            GROUP BY s.id
            ORDER BY s.payable_paise DESC, s.name COLLATE NOCASE ASC
            """,
            tuple(params),
        ).fetchall()
    return [_serialize_supplier(r) for r in rows]


def get_supplier_detail(
    supplier_id: int,
    date_from: str = "",
    date_to: str = "",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        supp = conn.execute(
            "SELECT * FROM suppliers WHERE id = ? AND shop_id = ?",
            (int(supplier_id), shop_id),
        ).fetchone()
        if supp is None:
            raise SupplierNotFoundError(f"Supplier id {supplier_id} not found.")
        _reconcile_supplier_in_conn(conn, int(supplier_id))
        conn.commit()
        supp_fresh = conn.execute(
            "SELECT * FROM suppliers WHERE id = ?", (int(supplier_id),)
        ).fetchone()
        tx_rows = conn.execute(
            """
            SELECT st.*, s.name AS supplier_name
            FROM supplier_transactions st
            INNER JOIN suppliers s ON s.id = st.supplier_id
            WHERE st.supplier_id = ? AND st.shop_id = ?
            ORDER BY st.id DESC
            """,
            (int(supplier_id), shop_id),
        ).fetchall()

    txs = [_serialize_supplier_tx(r) for r in tx_rows]
    if date_from or date_to:
        filtered: list[dict[str, Any]] = []
        for t in txs:
            local_d = _parse_utc_to_local_date(t["created_at"])
            if date_from and local_d < date_from:
                continue
            if date_to and local_d > date_to:
                continue
            filtered.append(t)
        txs = filtered

    return {
        "supplier": _serialize_supplier(supp_fresh, tx_count=len(tx_rows)),
        "transactions": txs,
    }


def get_supplier_dashboard(
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    suppliers = list_suppliers(shop_id=shop_id, db_path=db_path)
    total_payables = sum(int(s["payable_paise"]) for s in suppliers)
    total_advance_paid = sum(int(s["advance_paid_paise"]) for s in suppliers)
    pending_suppliers = [s for s in suppliers if int(s["payable_paise"]) > 0]

    today_str = _today_local_iso()
    payments_today = 0
    purchases_today = 0
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT type, amount_paise, created_at FROM supplier_transactions WHERE shop_id = ?",
            (shop_id,),
        ).fetchall()
    for r in rows:
        try:
            d = _parse_utc_to_local_date(str(r["created_at"]))
        except Exception:
            continue
        if d == today_str:
            if r["type"] == "PAYMENT":
                payments_today += int(r["amount_paise"])
            elif r["type"] == "PURCHASE":
                purchases_today += int(r["amount_paise"])

    return {
        "total_suppliers": len(suppliers),
        "total_payables_paise": total_payables,
        "total_payables_formatted": format_inr(total_payables),
        "total_advance_paid_paise": total_advance_paid,
        "total_advance_paid_formatted": format_inr(total_advance_paid),
        "payments_today_paise": payments_today,
        "payments_today_formatted": format_inr(payments_today),
        "purchases_today_paise": purchases_today,
        "purchases_today_formatted": format_inr(purchases_today),
        "pending_suppliers_count": len(pending_suppliers),
        "pending_suppliers": pending_suppliers,
    }


def export_supplier_ledger_csv(
    supplier_id: int,
    date_from: str = "",
    date_to: str = "",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> str:
    detail = get_supplier_detail(
        supplier_id=supplier_id,
        date_from=date_from,
        date_to=date_to,
        shop_id=shop_id,
        db_path=db_path,
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Tx ID",
            "Supplier",
            "Type",
            "Amount (INR)",
            "Method",
            "Description",
            "Resulting Payable (INR)",
            "Resulting Advance Paid (INR)",
            "Created At (UTC)",
        ]
    )
    for t in detail["transactions"]:
        writer.writerow(
            [
                t["id"],
                t["supplier_name"],
                t["type"],
                f"{t['amount_paise'] / 100:.2f}",
                t["payment_method"],
                t["description"],
                f"{t['resulting_payable_paise'] / 100:.2f}",
                f"{t['resulting_advance_paise'] / 100:.2f}",
                t["created_at"],
            ]
        )
    return buf.getvalue()
