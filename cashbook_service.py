"""Daily Cashbook & Cash Reconciliation service for Voice Khata.

All opening, closing, daily, and monthly cashflow totals are computed
deterministically in Python using integer paise.
"""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from database import DEFAULT_DB_PATH, get_connection, init_db
from ledger import LedgerValidationError, format_inr, rupees_to_paise

VALID_CASHBOOK_METHODS = ("cash", "bank", "upi", "other")
VALID_ENTRY_TYPES = ("IN", "OUT")


class CashbookError(ValueError):
    """Base error for cashbook operations."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _today_local_iso() -> str:
    return datetime.now().astimezone().date().isoformat()


def _serialize_cashbook_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    r = dict(row)
    amt = int(r["amount_paise"])
    return {
        "id": int(r["id"]),
        "shop_id": str(r["shop_id"]),
        "entry_date": str(r["entry_date"]),
        "entry_type": str(r["entry_type"]),
        "payment_method": str(r["payment_method"]),
        "amount_paise": amt,
        "amount_formatted": format_inr(amt),
        "description": str(r["description"]),
        "customer_id": r["customer_id"],
        "supplier_id": r["supplier_id"],
        "invoice_id": r["invoice_id"],
        "customer_name": r.get("customer_name") or "",
        "supplier_name": r.get("supplier_name") or "",
        "invoice_number": r.get("invoice_number") or "",
        "reference_type": str(r["reference_type"]),
        "reference_id": str(r["reference_id"]),
        "created_at": str(r["created_at"]),
    }


def record_cashbook_entry_in_conn(
    conn: sqlite3.Connection,
    entry_type: str,
    payment_method: str,
    amount_paise: int,
    description: str = "",
    entry_date: str | None = None,
    customer_id: int | None = None,
    supplier_id: int | None = None,
    invoice_id: int | None = None,
    reference_type: str = "",
    reference_id: str = "",
    shop_id: str = "default",
) -> dict[str, Any]:
    """Insert a cashbook entry atomically, preventing duplicate reference postings."""
    if entry_type not in VALID_ENTRY_TYPES:
        raise CashbookError(f"Invalid cashbook entry type '{entry_type}'.")
    method = (payment_method or "cash").strip().lower()
    if method not in VALID_CASHBOOK_METHODS:
        raise CashbookError(f"Invalid payment method '{payment_method}'.")
    if not isinstance(amount_paise, int) or isinstance(amount_paise, bool) or amount_paise <= 0:
        raise CashbookError("Cashbook amount must be positive.")

    resolved_date = (entry_date or "").strip() or _today_local_iso()

    if reference_type and reference_id:
        existing = conn.execute(
            """
            SELECT id FROM cashbook_entries
            WHERE shop_id = ? AND reference_type = ? AND reference_id = ?
            """,
            (shop_id, reference_type, reference_id),
        ).fetchone()
        if existing is not None:
            return {"id": int(existing["id"]), "skipped_duplicate": True}

    now_iso = _utc_now_iso()
    cur = conn.execute(
        """
        INSERT INTO cashbook_entries (
            shop_id, entry_date, entry_type, payment_method, amount_paise,
            description, customer_id, supplier_id, invoice_id,
            reference_type, reference_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            shop_id,
            resolved_date,
            entry_type,
            method,
            int(amount_paise),
            description.strip(),
            customer_id,
            supplier_id,
            invoice_id,
            reference_type,
            reference_id,
            now_iso,
        ),
    )
    return {"id": int(cur.lastrowid), "skipped_duplicate": False}


def add_manual_cashbook_entry(
    entry_type: str,
    payment_method: str,
    amount_rupees: int | float | str | Decimal,
    description: str = "",
    entry_date: str | None = None,
    customer_id: int | None = None,
    supplier_id: int | None = None,
    reference_id: str = "",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    try:
        amount_paise = rupees_to_paise(amount_rupees)
    except (LedgerValidationError, InvalidOperation) as exc:
        raise CashbookError(str(exc)) from exc

    init_db(db_path)
    with get_connection(db_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE;")
            ref_type = "MANUAL" if reference_id else ""
            res = record_cashbook_entry_in_conn(
                conn=conn,
                entry_type=entry_type,
                payment_method=payment_method,
                amount_paise=amount_paise,
                description=description,
                entry_date=entry_date,
                customer_id=customer_id,
                supplier_id=supplier_id,
                reference_type=ref_type,
                reference_id=reference_id,
                shop_id=shop_id,
            )
            if res["skipped_duplicate"]:
                raise CashbookError("Duplicate cashbook entry prevented.")
            row = conn.execute(
                """
                SELECT cb.*, c.name AS customer_name, s.name AS supplier_name, i.invoice_number AS invoice_number
                FROM cashbook_entries cb
                LEFT JOIN customers c ON c.id = cb.customer_id
                LEFT JOIN suppliers s ON s.id = cb.supplier_id
                LEFT JOIN invoices i ON i.id = cb.invoice_id
                WHERE cb.id = ?
                """,
                (res["id"],),
            ).fetchone()
            conn.commit()
            return _serialize_cashbook_row(row)
        except Exception:
            conn.rollback()
            raise


def list_cashbook_entries(
    date_from: str = "",
    date_to: str = "",
    payment_method: str = "all",
    entry_type: str = "all",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    clauses = ["cb.shop_id = ?"]
    params: list[Any] = [shop_id]
    if date_from:
        clauses.append("cb.entry_date >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("cb.entry_date <= ?")
        params.append(date_to)
    if payment_method and payment_method != "all":
        clauses.append("cb.payment_method = ?")
        params.append(payment_method)
    if entry_type and entry_type != "all":
        clauses.append("cb.entry_type = ?")
        params.append(entry_type)

    where_sql = " AND ".join(clauses)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT cb.*, c.name AS customer_name, s.name AS supplier_name, i.invoice_number AS invoice_number
            FROM cashbook_entries cb
            LEFT JOIN customers c ON c.id = cb.customer_id
            LEFT JOIN suppliers s ON s.id = cb.supplier_id
            LEFT JOIN invoices i ON i.id = cb.invoice_id
            WHERE {where_sql}
            ORDER BY cb.entry_date DESC, cb.id DESC
            """,
            tuple(params),
        ).fetchall()
    return [_serialize_cashbook_row(r) for r in rows]


def get_cashbook_summary(
    date_from: str = "",
    date_to: str = "",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Compute opening cash, daily inflows/outflows, closing cash, and monthly totals in Python."""
    init_db(db_path)
    today_str = _today_local_iso()
    start_str = date_from or today_str
    end_str = date_to or today_str
    month_prefix = today_str[:7]  # YYYY-MM

    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT entry_date, entry_type, payment_method, amount_paise
            FROM cashbook_entries
            WHERE shop_id = ?
            ORDER BY entry_date ASC, id ASC
            """,
            (shop_id,),
        ).fetchall()

    opening_cash = 0
    period_cash_in = 0
    period_cash_out = 0
    period_all_in = 0
    period_all_out = 0
    monthly_in = 0
    monthly_out = 0
    method_totals: dict[str, dict[str, int]] = {
        m: {"in_paise": 0, "out_paise": 0} for m in VALID_CASHBOOK_METHODS
    }

    for r in rows:
        d = str(r["entry_date"])
        etype = str(r["entry_type"])
        method = str(r["payment_method"])
        amt = int(r["amount_paise"])

        if d < start_str and method == "cash":
            opening_cash += amt if etype == "IN" else -amt

        if start_str <= d <= end_str:
            if etype == "IN":
                period_all_in += amt
                if method == "cash":
                    period_cash_in += amt
                if method in method_totals:
                    method_totals[method]["in_paise"] += amt
            else:
                period_all_out += amt
                if method == "cash":
                    period_cash_out += amt
                if method in method_totals:
                    method_totals[method]["out_paise"] += amt

        if d.startswith(month_prefix):
            if etype == "IN":
                monthly_in += amt
            else:
                monthly_out += amt

    expected_closing_cash = opening_cash + period_cash_in - period_cash_out
    return {
        "date_from": start_str,
        "date_to": end_str,
        "opening_cash_paise": opening_cash,
        "opening_cash_formatted": format_inr(opening_cash),
        "cash_received_paise": period_cash_in,
        "cash_received_formatted": format_inr(period_cash_in),
        "cash_paid_paise": period_cash_out,
        "cash_paid_formatted": format_inr(period_cash_out),
        "expected_closing_cash_paise": expected_closing_cash,
        "expected_closing_cash_formatted": format_inr(expected_closing_cash),
        "total_inflow_paise": period_all_in,
        "total_inflow_formatted": format_inr(period_all_in),
        "total_outflow_paise": period_all_out,
        "total_outflow_formatted": format_inr(period_all_out),
        "monthly_inflow_paise": monthly_in,
        "monthly_inflow_formatted": format_inr(monthly_in),
        "monthly_outflow_paise": monthly_out,
        "monthly_outflow_formatted": format_inr(monthly_out),
        "by_method": {
            m: {
                "in_paise": vals["in_paise"],
                "out_paise": vals["out_paise"],
                "in_formatted": format_inr(vals["in_paise"]),
                "out_formatted": format_inr(vals["out_paise"]),
            }
            for m, vals in method_totals.items()
        },
    }


def export_cashbook_csv(
    date_from: str = "",
    date_to: str = "",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> str:
    entries = list_cashbook_entries(
        date_from=date_from, date_to=date_to, shop_id=shop_id, db_path=db_path
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "ID",
            "Date",
            "Type",
            "Method",
            "Amount (INR)",
            "Description",
            "Customer",
            "Supplier",
            "Invoice",
            "Created At (UTC)",
        ]
    )
    for e in entries:
        writer.writerow(
            [
                e["id"],
                e["entry_date"],
                e["entry_type"],
                e["payment_method"].upper(),
                f"{e['amount_paise'] / 100:.2f}",
                e["description"],
                e["customer_name"],
                e["supplier_name"],
                e["invoice_number"],
                e["created_at"],
            ]
        )
    return buf.getvalue()
