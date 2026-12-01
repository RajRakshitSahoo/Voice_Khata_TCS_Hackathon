"""GST and Non-GST Billing service for Voice Khata.

Supports Sale Invoices, Purchase Invoices, and Expense Bills with:
- Exact Python Decimal GST math (0%, 5%, 12%, 18%, 28%; CGST+SGST vs IGST)
- Explicit GST-exclusive and GST-inclusive pricing
- Concurrency-safe sequential invoice numbering (INV-YYYYMMDD-001)
- Atomic integration with Inventory, Customer Ledger, Supplier Ledger, and Cashbook
- Idempotent confirmation preventing double-posting
- Printable HTML and valid PDF export
"""

from __future__ import annotations

import html
import sqlite3
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from cashbook_service import VALID_CASHBOOK_METHODS, record_cashbook_entry_in_conn
from database import (
    DEFAULT_DB_PATH,
    _apply_step_to_balances,
    _reconcile_customer_in_conn,
    get_connection,
    init_db,
)
from inventory_service import (
    apply_stock_movement_in_conn,
    gst_percent_to_bps,
    milli_to_qty_float,
    milli_to_qty_str,
    qty_to_milli,
)
from ledger import LedgerValidationError, format_inr, rupees_to_paise
from supplier_service import record_supplier_transaction_in_conn

VALID_INVOICE_TYPES = ("SALE", "PURCHASE", "EXPENSE")
VALID_SUPPLY_TYPES = ("INTRA_STATE", "INTER_STATE")
VALID_PRICING_MODES = ("EXCLUSIVE", "INCLUSIVE")
VALID_PAYMENT_METHODS = ("cash", "upi", "bank", "credit", "other")


class BillingError(ValueError):
    """Base error for billing and GST operations."""


class InvoiceNotFoundError(BillingError):
    """Raised when an invoice does not exist in the active shop workspace."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _today_local_iso() -> str:
    return datetime.now().astimezone().date().isoformat()


def _to_paise_allow_zero(amount: int | float | str | Decimal | None) -> int:
    if amount is None or str(amount).strip() == "":
        return 0
    try:
        dec = Decimal(str(amount).strip())
    except (InvalidOperation, ValueError) as exc:
        raise BillingError(f"Invalid amount '{amount}'.") from exc
    if dec == 0:
        return 0
    try:
        return rupees_to_paise(dec)
    except LedgerValidationError as exc:
        raise BillingError(str(exc)) from exc


def calculate_invoice_lines(
    items: list[dict[str, Any]],
    is_gst_invoice: bool,
    supply_type: str,
    pricing_mode: str,
    invoice_discount_paise: int = 0,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Compute exact integer-paise GST and totals in Python Decimal."""
    if not items:
        raise BillingError("At least one invoice item is required.")
    if supply_type not in VALID_SUPPLY_TYPES:
        raise BillingError(f"Invalid supply type '{supply_type}'.")
    if pricing_mode not in VALID_PRICING_MODES:
        raise BillingError(f"Invalid pricing mode '{pricing_mode}'.")
    if invoice_discount_paise < 0:
        raise BillingError("Discount cannot be negative.")

    computed_lines: list[dict[str, Any]] = []
    subtotal_paise = 0
    line_discount_total = 0

    raw_lines: list[dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        item_name = " ".join(str(item.get("item_name") or "").strip().split())
        if not item_name:
            raise BillingError(f"Item {idx}: Item name is required.")
        qty_milli = qty_to_milli(item.get("quantity", 1), allow_zero=False)
        unit = str(item.get("unit") or "piece").strip().lower() or "piece"
        unit_price_paise = _to_paise_allow_zero(item.get("unit_price_rupees"))
        cost_price_paise = _to_paise_allow_zero(item.get("cost_price_rupees", 0))
        disc_paise = _to_paise_allow_zero(item.get("discount_rupees", 0))
        gst_bps = gst_percent_to_bps(item.get("gst_percent", 0)) if is_gst_invoice else 0

        gross_paise = int(
            (
                Decimal(qty_milli) * Decimal(unit_price_paise) / Decimal("1000")
            ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
        if disc_paise > gross_paise:
            raise BillingError(f"Item {idx} ({item_name}): Discount exceeds line amount.")

        net_paise = gross_paise - disc_paise
        subtotal_paise += gross_paise
        line_discount_total += disc_paise
        raw_lines.append(
            {
                "product_id": item.get("product_id"),
                "item_name": item_name,
                "unit": unit,
                "quantity_milli": qty_milli,
                "unit_price_paise": unit_price_paise,
                "cost_price_paise": cost_price_paise,
                "discount_paise": disc_paise,
                "gst_rate_bps": gst_bps,
                "net_paise": net_paise,
            }
        )

    total_net_before_inv_disc = sum(l["net_paise"] for l in raw_lines)
    if invoice_discount_paise > total_net_before_inv_disc:
        raise BillingError("Invoice discount cannot exceed item subtotal.")

    taxable_sum = 0
    cgst_sum = 0
    sgst_sum = 0
    igst_sum = 0
    gst_sum = 0
    grand_sum = 0

    # Allocate optional invoice-level discount proportionally across lines so GST stays exact
    remaining_inv_disc = invoice_discount_paise
    for idx, line in enumerate(raw_lines):
        if invoice_discount_paise > 0 and total_net_before_inv_disc > 0:
            if idx == len(raw_lines) - 1:
                extra_disc = remaining_inv_disc
            else:
                extra_disc = int(
                    (
                        Decimal(invoice_discount_paise)
                        * Decimal(line["net_paise"])
                        / Decimal(total_net_before_inv_disc)
                    ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                )
                extra_disc = min(extra_disc, remaining_inv_disc, line["net_paise"])
            remaining_inv_disc -= extra_disc
            effective_net = line["net_paise"] - extra_disc
        else:
            effective_net = line["net_paise"]

        gst_bps = line["gst_rate_bps"]
        if gst_bps == 0:
            taxable = effective_net
            gst_amt = 0
            line_total = effective_net
        elif pricing_mode == "EXCLUSIVE":
            taxable = effective_net
            gst_amt = int(
                (
                    Decimal(taxable) * Decimal(gst_bps) / Decimal("10000")
                ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            )
            line_total = taxable + gst_amt
        else:  # INCLUSIVE
            line_total = effective_net
            taxable = int(
                (
                    Decimal(line_total)
                    * Decimal("10000")
                    / (Decimal("10000") + Decimal(gst_bps))
                ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            )
            gst_amt = line_total - taxable

        if supply_type == "INTER_STATE":
            igst = gst_amt
            cgst = 0
            sgst = 0
        else:
            cgst = gst_amt // 2
            sgst = gst_amt - cgst
            igst = 0

        taxable_sum += taxable
        cgst_sum += cgst
        sgst_sum += sgst
        igst_sum += igst
        gst_sum += gst_amt
        grand_sum += line_total

        computed_lines.append(
            {
                "product_id": line["product_id"],
                "item_name": line["item_name"],
                "unit": line["unit"],
                "quantity_milli": line["quantity_milli"],
                "unit_price_paise": line["unit_price_paise"],
                "cost_price_paise": line["cost_price_paise"],
                "discount_paise": line["discount_paise"],
                "gst_rate_bps": gst_bps,
                "taxable_paise": taxable,
                "cgst_paise": cgst,
                "sgst_paise": sgst,
                "igst_paise": igst,
                "gst_amount_paise": gst_amt,
                "line_total_paise": line_total,
            }
        )

    totals = {
        "subtotal_paise": subtotal_paise,
        "discount_paise": line_discount_total + invoice_discount_paise,
        "taxable_paise": taxable_sum,
        "cgst_paise": cgst_sum,
        "sgst_paise": sgst_sum,
        "igst_paise": igst_sum,
        "gst_total_paise": gst_sum,
        "grand_total_paise": grand_sum,
    }
    return computed_lines, totals


def _next_invoice_number_in_conn(
    conn: sqlite3.Connection, shop_id: str, invoice_date: str
) -> str:
    ymd = invoice_date.replace("-", "")
    prefix = f"INV-{ymd}-"
    rows = conn.execute(
        """
        SELECT invoice_number FROM invoices
        WHERE shop_id = ? AND invoice_number LIKE ?
        """,
        (shop_id, f"{prefix}%"),
    ).fetchall()
    max_seq = 0
    for r in rows:
        tail = str(r["invoice_number"])[len(prefix) :]
        if tail.isdigit():
            max_seq = max(max_seq, int(tail))
    return f"{prefix}{max_seq + 1:03d}"


def _serialize_invoice(
    inv_row: sqlite3.Row | dict[str, Any],
    item_rows: list[sqlite3.Row | dict[str, Any]],
) -> dict[str, Any]:
    r = dict(inv_row)
    items = []
    for it in item_rows:
        ir = dict(it)
        items.append(
            {
                "id": int(ir["id"]),
                "product_id": ir["product_id"],
                "item_name": str(ir["item_name"]),
                "unit": str(ir["unit"]),
                "quantity_milli": int(ir["quantity_milli"]),
                "quantity": milli_to_qty_float(int(ir["quantity_milli"])),
                "quantity_display": milli_to_qty_str(int(ir["quantity_milli"])),
                "unit_price_paise": int(ir["unit_price_paise"]),
                "unit_price_formatted": format_inr(int(ir["unit_price_paise"])),
                "cost_price_paise": int(ir["cost_price_paise"]),
                "discount_paise": int(ir["discount_paise"]),
                "discount_formatted": format_inr(int(ir["discount_paise"])),
                "gst_rate_bps": int(ir["gst_rate_bps"]),
                "gst_percent": int(ir["gst_rate_bps"]) // 100,
                "taxable_paise": int(ir["taxable_paise"]),
                "taxable_formatted": format_inr(int(ir["taxable_paise"])),
                "cgst_paise": int(ir["cgst_paise"]),
                "sgst_paise": int(ir["sgst_paise"]),
                "igst_paise": int(ir["igst_paise"]),
                "gst_amount_paise": int(ir["gst_amount_paise"]),
                "gst_amount_formatted": format_inr(int(ir["gst_amount_paise"])),
                "line_total_paise": int(ir["line_total_paise"]),
                "line_total_formatted": format_inr(int(ir["line_total_paise"])),
            }
        )

    grand = int(r["grand_total_paise"])
    paid = int(r["paid_paise"])
    balance_due = max(0, grand - paid)
    return {
        "id": int(r["id"]),
        "shop_id": str(r["shop_id"]),
        "invoice_number": str(r["invoice_number"]),
        "invoice_type": str(r["invoice_type"]),
        "invoice_date": str(r["invoice_date"]),
        "status": str(r["status"]),
        "customer_id": r["customer_id"],
        "supplier_id": r["supplier_id"],
        "party_name": str(r["party_name"]),
        "party_phone": str(r["party_phone"]),
        "is_gst_invoice": bool(r["is_gst_invoice"]),
        "supply_type": str(r["supply_type"]),
        "pricing_mode": str(r["pricing_mode"]),
        "subtotal_paise": int(r["subtotal_paise"]),
        "subtotal_formatted": format_inr(int(r["subtotal_paise"])),
        "discount_paise": int(r["discount_paise"]),
        "discount_formatted": format_inr(int(r["discount_paise"])),
        "taxable_paise": int(r["taxable_paise"]),
        "taxable_formatted": format_inr(int(r["taxable_paise"])),
        "cgst_paise": int(r["cgst_paise"]),
        "cgst_formatted": format_inr(int(r["cgst_paise"])),
        "sgst_paise": int(r["sgst_paise"]),
        "sgst_formatted": format_inr(int(r["sgst_paise"])),
        "igst_paise": int(r["igst_paise"]),
        "igst_formatted": format_inr(int(r["igst_paise"])),
        "gst_total_paise": int(r["gst_total_paise"]),
        "gst_total_formatted": format_inr(int(r["gst_total_paise"])),
        "grand_total_paise": grand,
        "grand_total_formatted": format_inr(grand),
        "paid_paise": paid,
        "paid_formatted": format_inr(paid),
        "balance_due_paise": balance_due,
        "balance_due_formatted": format_inr(balance_due),
        "payment_status": str(r["payment_status"]),
        "payment_method": str(r["payment_method"]),
        "notes": str(r["notes"]),
        "created_at": str(r["created_at"]),
        "updated_at": str(r["updated_at"]),
        "items": items,
    }


def _compute_payment_status(grand_total_paise: int, paid_paise: int) -> str:
    if paid_paise <= 0:
        return "UNPAID"
    if paid_paise >= grand_total_paise:
        return "PAID"
    return "PARTIAL"


def create_or_update_draft_invoice(
    invoice_type: str,
    items: list[dict[str, Any]],
    invoice_id: int | None = None,
    invoice_date: str | None = None,
    customer_id: int | None = None,
    supplier_id: int | None = None,
    party_name: str = "",
    party_phone: str = "",
    is_gst_invoice: bool = False,
    supply_type: str = "INTRA_STATE",
    pricing_mode: str = "EXCLUSIVE",
    invoice_discount_rupees: int | float | str = 0,
    paid_rupees: int | float | str | None = None,
    payment_method: str = "cash",
    notes: str = "",
    shop_gst_registered: bool = False,
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    if invoice_type not in VALID_INVOICE_TYPES:
        raise BillingError(f"Unsupported invoice type '{invoice_type}'.")
    if payment_method not in VALID_PAYMENT_METHODS:
        raise BillingError(f"Unsupported payment method '{payment_method}'.")
    if invoice_type == "SALE" and is_gst_invoice and not shop_gst_registered:
        raise BillingError(
            "Shop is not GST-registered. Enable GST registration in Settings or create a Non-GST invoice."
        )

    inv_date = (invoice_date or "").strip() or _today_local_iso()
    inv_disc_paise = _to_paise_allow_zero(invoice_discount_rupees)

    init_db(db_path)
    now_iso = _utc_now_iso()
    with get_connection(db_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE;")

            # Enrich product unit/cost_price from catalog when product_id is linked
            enriched_items: list[dict[str, Any]] = []
            for it in items:
                copy_it = dict(it)
                pid = copy_it.get("product_id")
                if pid is not None:
                    prod = conn.execute(
                        "SELECT * FROM products WHERE id = ? AND shop_id = ? AND is_active = 1",
                        (int(pid), shop_id),
                    ).fetchone()
                    if prod is not None:
                        copy_it.setdefault("item_name", str(prod["name"]))
                        if not str(copy_it.get("item_name") or "").strip():
                            copy_it["item_name"] = str(prod["name"])
                        if not copy_it.get("unit"):
                            copy_it["unit"] = str(prod["unit"])
                        if copy_it.get("cost_price_rupees") is None:
                            copy_it["cost_price_rupees"] = Decimal(
                                int(prod["purchase_price_paise"])
                            ) / Decimal("100")
                        if copy_it.get("unit_price_rupees") is None:
                            default_p = (
                                prod["purchase_price_paise"]
                                if invoice_type == "PURCHASE"
                                else prod["selling_price_paise"]
                            )
                            copy_it["unit_price_rupees"] = Decimal(int(default_p)) / Decimal("100")
                        if copy_it.get("gst_percent") is None:
                            copy_it["gst_percent"] = int(prod["gst_rate_bps"]) // 100
                enriched_items.append(copy_it)

            computed_lines, totals = calculate_invoice_lines(
                items=enriched_items,
                is_gst_invoice=is_gst_invoice,
                supply_type=supply_type,
                pricing_mode=pricing_mode,
                invoice_discount_paise=inv_disc_paise,
            )

            grand = totals["grand_total_paise"]
            if paid_rupees is None or str(paid_rupees).strip() == "":
                paid_paise = 0 if payment_method == "credit" else grand
            else:
                paid_paise = _to_paise_allow_zero(paid_rupees)
            if paid_paise > grand:
                raise BillingError("Paid amount cannot exceed invoice grand total.")
            if payment_method == "credit" and paid_paise > 0:
                raise BillingError("Credit payment method cannot have a paid amount > 0; use cash/upi/bank for partial payment.")

            pay_status = _compute_payment_status(grand, paid_paise)

            resolved_party = party_name.strip()
            if customer_id is not None and not resolved_party:
                c = conn.execute(
                    "SELECT name FROM customers WHERE id = ?", (int(customer_id),)
                ).fetchone()
                if c:
                    resolved_party = str(c["name"])
            if supplier_id is not None and not resolved_party:
                s = conn.execute(
                    "SELECT name FROM suppliers WHERE id = ? AND shop_id = ?",
                    (int(supplier_id), shop_id),
                ).fetchone()
                if s:
                    resolved_party = str(s["name"])

            if invoice_id is not None:
                existing = conn.execute(
                    "SELECT * FROM invoices WHERE id = ? AND shop_id = ?",
                    (int(invoice_id), shop_id),
                ).fetchone()
                if existing is None:
                    raise InvoiceNotFoundError(f"Invoice id {invoice_id} not found.")
                if existing["status"] != "DRAFT":
                    raise BillingError(
                        f"Invoice {existing['invoice_number']} is already {existing['status']} and cannot be edited."
                    )
                conn.execute(
                    """
                    UPDATE invoices
                    SET invoice_type = ?, invoice_date = ?, customer_id = ?, supplier_id = ?,
                        party_name = ?, party_phone = ?, is_gst_invoice = ?, supply_type = ?,
                        pricing_mode = ?, subtotal_paise = ?, discount_paise = ?, taxable_paise = ?,
                        cgst_paise = ?, sgst_paise = ?, igst_paise = ?, gst_total_paise = ?,
                        grand_total_paise = ?, paid_paise = ?, payment_status = ?, payment_method = ?,
                        notes = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        invoice_type,
                        inv_date,
                        customer_id,
                        supplier_id,
                        resolved_party,
                        party_phone.strip(),
                        1 if is_gst_invoice else 0,
                        supply_type,
                        pricing_mode,
                        totals["subtotal_paise"],
                        totals["discount_paise"],
                        totals["taxable_paise"],
                        totals["cgst_paise"],
                        totals["sgst_paise"],
                        totals["igst_paise"],
                        totals["gst_total_paise"],
                        grand,
                        paid_paise,
                        pay_status,
                        payment_method,
                        notes.strip(),
                        now_iso,
                        int(invoice_id),
                    ),
                )
                conn.execute("DELETE FROM invoice_items WHERE invoice_id = ?", (int(invoice_id),))
                target_id = int(invoice_id)
            else:
                inv_no = _next_invoice_number_in_conn(conn, shop_id, inv_date)
                cur = conn.execute(
                    """
                    INSERT INTO invoices (
                        shop_id, invoice_number, invoice_type, invoice_date, status,
                        customer_id, supplier_id, party_name, party_phone,
                        is_gst_invoice, supply_type, pricing_mode,
                        subtotal_paise, discount_paise, taxable_paise,
                        cgst_paise, sgst_paise, igst_paise, gst_total_paise, grand_total_paise,
                        paid_paise, payment_status, payment_method, notes, posted_batch_id,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'DRAFT', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?)
                    """,
                    (
                        shop_id,
                        inv_no,
                        invoice_type,
                        inv_date,
                        customer_id,
                        supplier_id,
                        resolved_party,
                        party_phone.strip(),
                        1 if is_gst_invoice else 0,
                        supply_type,
                        pricing_mode,
                        totals["subtotal_paise"],
                        totals["discount_paise"],
                        totals["taxable_paise"],
                        totals["cgst_paise"],
                        totals["sgst_paise"],
                        totals["igst_paise"],
                        totals["gst_total_paise"],
                        grand,
                        paid_paise,
                        pay_status,
                        payment_method,
                        notes.strip(),
                        now_iso,
                        now_iso,
                    ),
                )
                target_id = int(cur.lastrowid)

            for cl in computed_lines:
                conn.execute(
                    """
                    INSERT INTO invoice_items (
                        invoice_id, product_id, item_name, unit, quantity_milli,
                        unit_price_paise, cost_price_paise, discount_paise, gst_rate_bps,
                        taxable_paise, cgst_paise, sgst_paise, igst_paise,
                        gst_amount_paise, line_total_paise
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        target_id,
                        cl["product_id"],
                        cl["item_name"],
                        cl["unit"],
                        cl["quantity_milli"],
                        cl["unit_price_paise"],
                        cl["cost_price_paise"],
                        cl["discount_paise"],
                        cl["gst_rate_bps"],
                        cl["taxable_paise"],
                        cl["cgst_paise"],
                        cl["sgst_paise"],
                        cl["igst_paise"],
                        cl["gst_amount_paise"],
                        cl["line_total_paise"],
                    ),
                )

            inv_row = conn.execute("SELECT * FROM invoices WHERE id = ?", (target_id,)).fetchone()
            item_rows = conn.execute(
                "SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id ASC", (target_id,)
            ).fetchall()
            conn.commit()
            return _serialize_invoice(inv_row, item_rows)
        except Exception:
            conn.rollback()
            raise


def _post_customer_tx_in_conn(
    conn: sqlite3.Connection,
    customer_id: int,
    tx_type: str,
    amount_paise: int,
    description: str,
    batch_id: str,
) -> None:
    if amount_paise <= 0:
        return
    prior_out, prior_adv = _reconcile_customer_in_conn(conn, customer_id)
    step = _apply_step_to_balances(prior_out, prior_adv, tx_type, amount_paise)
    now_iso = _utc_now_iso()
    conn.execute(
        """
        INSERT INTO transactions (
            customer_id, type, amount_paise, extracted_customer_name,
            source_transcript, description, amount_type,
            payment_allocated_paise, advance_adjustment_paise,
            resulting_outstanding_paise, resulting_advance_paise,
            created_at, batch_id
        ) VALUES (?, ?, ?, '', '', ?, 'EXACT', ?, ?, ?, ?, ?, ?)
        """,
        (
            customer_id,
            tx_type,
            amount_paise,
            description,
            step["payment_allocated_paise"],
            step["advance_adjustment_paise"],
            step["outstanding_paise"],
            step["advance_paise"],
            now_iso,
            batch_id,
        ),
    )
    conn.execute(
        "UPDATE customers SET outstanding_paise = ?, advance_paise = ? WHERE id = ?",
        (step["outstanding_paise"], step["advance_paise"], customer_id),
    )


def confirm_invoice(
    invoice_id: int,
    allow_negative_stock: bool = False,
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Atomically confirm a draft invoice: update stock, customer/supplier ledger, and cashbook.

    Idempotent: confirming an already-CONFIRMED invoice returns it without double-posting.
    """
    init_db(db_path)
    now_iso = _utc_now_iso()
    with get_connection(db_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE;")
            inv = conn.execute(
                "SELECT * FROM invoices WHERE id = ? AND shop_id = ?",
                (int(invoice_id), shop_id),
            ).fetchone()
            if inv is None:
                raise InvoiceNotFoundError(f"Invoice id {invoice_id} not found.")

            item_rows = conn.execute(
                "SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id ASC",
                (int(invoice_id),),
            ).fetchall()

            if inv["status"] == "CONFIRMED":
                conn.commit()
                return _serialize_invoice(inv, item_rows)
            if inv["status"] != "DRAFT":
                raise BillingError(f"Cannot confirm invoice with status '{inv['status']}'.")

            inv_no = str(inv["invoice_number"])
            inv_type = str(inv["invoice_type"])
            inv_date = str(inv["invoice_date"])
            grand = int(inv["grand_total_paise"])
            paid = int(inv["paid_paise"])
            unpaid = max(0, grand - paid)
            method = str(inv["payment_method"])
            batch_id = f"inv-{inv['id']}-{uuid.uuid4().hex[:8]}"

            # 1. Stock movements (atomic with invoice confirmation)
            if inv_type in ("SALE", "PURCHASE"):
                for it in item_rows:
                    pid = it["product_id"]
                    if pid is None:
                        continue
                    qty_m = int(it["quantity_milli"])
                    delta = -qty_m if inv_type == "SALE" else qty_m
                    mtype = "SALE_INVOICE" if inv_type == "SALE" else "PURCHASE_INVOICE"
                    apply_stock_movement_in_conn(
                        conn=conn,
                        product_id=int(pid),
                        movement_type=mtype,
                        delta_milli=delta,
                        shop_id=shop_id,
                        allow_negative_stock=allow_negative_stock,
                        unit_cost_paise=int(it["unit_price_paise"]) if inv_type == "PURCHASE" else None,
                        reference_type="INVOICE",
                        reference_id=inv_no,
                        note=f"{inv_type} {inv_no}",
                    )

            # 2. Ledger postings (Customer for SALE, Supplier for PURCHASE)
            if inv_type == "SALE" and unpaid > 0:
                cust_id = inv["customer_id"]
                if cust_id is None:
                    party = str(inv["party_name"]).strip()
                    if not party:
                        raise BillingError(
                            "Customer is required for credit or partially paid sale invoices."
                        )
                    existing_c = conn.execute(
                        "SELECT id FROM customers WHERE name = ? COLLATE NOCASE",
                        (party,),
                    ).fetchone()
                    if existing_c:
                        cust_id = int(existing_c["id"])
                    else:
                        c_cur = conn.execute(
                            "INSERT INTO customers (name, outstanding_paise, advance_paise, created_at) VALUES (?, 0, 0, ?)",
                            (party, now_iso),
                        )
                        cust_id = int(c_cur.lastrowid)
                    conn.execute(
                        "UPDATE invoices SET customer_id = ? WHERE id = ?",
                        (cust_id, int(invoice_id)),
                    )
                _post_customer_tx_in_conn(
                    conn=conn,
                    customer_id=int(cust_id),
                    tx_type="CREDIT_PURCHASE",
                    amount_paise=unpaid,
                    description=f"Sale Invoice {inv_no}",
                    batch_id=batch_id,
                )

            if inv_type == "PURCHASE" and inv["supplier_id"] is not None:
                supp_id = int(inv["supplier_id"])
                if grand > 0:
                    record_supplier_transaction_in_conn(
                        conn=conn,
                        supplier_id=supp_id,
                        tx_type="PURCHASE",
                        amount_paise=grand,
                        payment_method="credit",
                        description=f"Purchase Invoice {inv_no}",
                        reference_id=inv_no,
                        batch_id=f"{batch_id}-purch",
                        post_to_cashbook=False,
                        invoice_id=int(invoice_id),
                        entry_date=inv_date,
                        shop_id=shop_id,
                    )
                if paid > 0:
                    record_supplier_transaction_in_conn(
                        conn=conn,
                        supplier_id=supp_id,
                        tx_type="PAYMENT",
                        amount_paise=paid,
                        payment_method=method if method in VALID_CASHBOOK_METHODS else "cash",
                        description=f"Payment for Purchase {inv_no}",
                        reference_id=inv_no,
                        batch_id=f"{batch_id}-pay",
                        post_to_cashbook=False,
                        invoice_id=int(invoice_id),
                        entry_date=inv_date,
                        shop_id=shop_id,
                    )

            # 3. Cashbook posting (only for actual cash/bank/upi paid portion, never credit)
            if paid > 0 and method in VALID_CASHBOOK_METHODS:
                cb_type = "IN" if inv_type == "SALE" else "OUT"
                record_cashbook_entry_in_conn(
                    conn=conn,
                    entry_type=cb_type,
                    payment_method=method,
                    amount_paise=paid,
                    description=f"{inv_type.title()} Invoice {inv_no}"
                    + (f" ({inv['party_name']})" if inv["party_name"] else ""),
                    entry_date=inv_date,
                    customer_id=inv["customer_id"],
                    supplier_id=inv["supplier_id"],
                    invoice_id=int(invoice_id),
                    reference_type="INVOICE",
                    reference_id=inv_no,
                    shop_id=shop_id,
                )

            conn.execute(
                """
                UPDATE invoices
                SET status = 'CONFIRMED', posted_batch_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (batch_id, now_iso, int(invoice_id)),
            )
            updated_inv = conn.execute(
                "SELECT * FROM invoices WHERE id = ?", (int(invoice_id),)
            ).fetchone()
            conn.commit()
            return _serialize_invoice(updated_inv, item_rows)
        except Exception:
            conn.rollback()
            raise


def list_invoices(
    search: str = "",
    invoice_type: str = "all",
    payment_status: str = "all",
    date_from: str = "",
    date_to: str = "",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    clauses = ["shop_id = ?"]
    params: list[Any] = [shop_id]
    if search.strip():
        q = f"%{search.strip()}%"
        clauses.append("(invoice_number LIKE ? COLLATE NOCASE OR party_name LIKE ? COLLATE NOCASE)")
        params.extend([q, q])
    if invoice_type and invoice_type != "all":
        clauses.append("invoice_type = ?")
        params.append(invoice_type)
    if payment_status and payment_status != "all":
        clauses.append("payment_status = ?")
        params.append(payment_status)
    if date_from:
        clauses.append("invoice_date >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("invoice_date <= ?")
        params.append(date_to)

    where_sql = " AND ".join(clauses)
    with get_connection(db_path) as conn:
        inv_rows = conn.execute(
            f"SELECT * FROM invoices WHERE {where_sql} ORDER BY invoice_date DESC, id DESC",
            tuple(params),
        ).fetchall()
        results = []
        for inv in inv_rows:
            items = conn.execute(
                "SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id ASC",
                (int(inv["id"]),),
            ).fetchall()
            results.append(_serialize_invoice(inv, items))
        return results


def get_invoice(
    invoice_id: int,
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        inv = conn.execute(
            "SELECT * FROM invoices WHERE id = ? AND shop_id = ?",
            (int(invoice_id), shop_id),
        ).fetchone()
        if inv is None:
            raise InvoiceNotFoundError(f"Invoice id {invoice_id} not found.")
        items = conn.execute(
            "SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id ASC",
            (int(invoice_id),),
        ).fetchall()
        return _serialize_invoice(inv, items)


def build_invoice_whatsapp_text(invoice: dict[str, Any], shop_name: str = "Voice Khata") -> str:
    lines = [
        f"*{shop_name}* — {invoice['invoice_type']} Invoice",
        f"Invoice No: {invoice['invoice_number']}",
        f"Date: {invoice['invoice_date']}",
    ]
    if invoice["party_name"]:
        lines.append(f"Party: {invoice['party_name']}")
    lines.append(f"Total: {invoice['grand_total_formatted']}")
    if invoice["is_gst_invoice"]:
        lines.append(f"GST Included/Added: {invoice['gst_total_formatted']}")
    lines.append(f"Paid: {invoice['paid_formatted']} | Status: {invoice['payment_status']}")
    if invoice["balance_due_paise"] > 0:
        lines.append(f"Balance Due: {invoice['balance_due_formatted']}")
    return "\n".join(lines)


def render_invoice_html(
    invoice: dict[str, Any],
    shop_name: str = "Voice Khata",
    shop_gstin: str = "",
    shop_address: str = "",
) -> str:
    rows_html = "\n".join(
        f"""
        <tr>
          <td>{html.escape(it['item_name'])}</td>
          <td>{html.escape(it['quantity_display'])} {html.escape(it['unit'])}</td>
          <td style="text-align:right">{html.escape(it['unit_price_formatted'])}</td>
          <td style="text-align:right">{it['gst_percent']}%</td>
          <td style="text-align:right">{html.escape(it['line_total_formatted'])}</td>
        </tr>
        """
        for it in invoice["items"]
    )
    gst_block = ""
    if invoice["is_gst_invoice"]:
        if invoice["supply_type"] == "INTER_STATE":
            gst_block = f"<p>IGST: <strong>{html.escape(invoice['igst_formatted'])}</strong></p>"
        else:
            gst_block = (
                f"<p>CGST: <strong>{html.escape(invoice['cgst_formatted'])}</strong> | "
                f"SGST: <strong>{html.escape(invoice['sgst_formatted'])}</strong></p>"
            )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{html.escape(invoice['invoice_number'])}</title>
  <style>
    body {{ font-family: Arial, sans-serif; color: #282E2B; max-width: 780px; margin: 24px auto; padding: 20px; border: 1px solid #D8D4C5; }}
    h1 {{ color: #173D32; margin: 0 0 4px 0; }}
    .meta {{ display: flex; justify-content: space-between; margin-bottom: 18px; font-size: 13px; }}
    table {{ width: 100%; border-collapse: collapse; margin: 16px 0; font-size: 13px; }}
    th, td {{ border-bottom: 1px solid #E2DFD2; padding: 8px; text-align: left; }}
    th {{ background: #F6F5EF; color: #173D32; }}
    .totals {{ text-align: right; font-size: 14px; }}
  </style>
</head>
<body>
  <div class="meta">
    <div>
      <h1>{html.escape(shop_name)}</h1>
      <div>{html.escape(shop_address)}</div>
      {f"<div>GSTIN: {html.escape(shop_gstin)}</div>" if shop_gstin else ""}
    </div>
    <div style="text-align:right">
      <div><strong>{html.escape(invoice['invoice_type'])} INVOICE</strong></div>
      <div>No: {html.escape(invoice['invoice_number'])}</div>
      <div>Date: {html.escape(invoice['invoice_date'])}</div>
      <div>Status: {html.escape(invoice['payment_status'])}</div>
    </div>
  </div>
  <div><strong>Party:</strong> {html.escape(invoice['party_name'] or 'Walk-in')} {html.escape(invoice['party_phone'])}</div>
  <table>
    <thead>
      <tr>
        <th>Item</th><th>Qty</th><th style="text-align:right">Rate</th><th style="text-align:right">GST</th><th style="text-align:right">Total</th>
      </tr>
    </thead>
    <tbody>{rows_html}</tbody>
  </table>
  <div class="totals">
    <p>Taxable: {html.escape(invoice['taxable_formatted'])}</p>
    {gst_block}
    <p style="font-size:16px"><strong>Grand Total: {html.escape(invoice['grand_total_formatted'])}</strong></p>
    <p>Paid ({html.escape(invoice['payment_method'].upper())}): {html.escape(invoice['paid_formatted'])} | Balance Due: {html.escape(invoice['balance_due_formatted'])}</p>
  </div>
</body>
</html>"""


def _pdf_escape(text: str) -> str:
    ascii_safe = text.replace("₹", "Rs.").encode("latin-1", "replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def render_invoice_pdf(invoice: dict[str, Any], shop_name: str = "Voice Khata") -> bytes:
    """Generate a standards-compliant minimal PDF-1.4 document for the invoice."""
    lines = [
        f"{shop_name} - {invoice['invoice_type']} INVOICE",
        f"Invoice No: {invoice['invoice_number']}   Date: {invoice['invoice_date']}",
        f"Party: {invoice['party_name'] or 'Walk-in'}   Status: {invoice['payment_status']}",
        "------------------------------------------------------------",
    ]
    for it in invoice["items"]:
        lines.append(
            f"{it['item_name'][:24]:<24} {it['quantity_display']} {it['unit']}  "
            f"GST {it['gst_percent']}%  {it['line_total_formatted']}"
        )
    lines.append("------------------------------------------------------------")
    lines.append(f"Taxable: {invoice['taxable_formatted']}")
    if invoice["is_gst_invoice"]:
        if invoice["supply_type"] == "INTER_STATE":
            lines.append(f"IGST: {invoice['igst_formatted']}")
        else:
            lines.append(
                f"CGST: {invoice['cgst_formatted']}   SGST: {invoice['sgst_formatted']}"
            )
    lines.append(f"GRAND TOTAL: {invoice['grand_total_formatted']}")
    lines.append(
        f"Paid ({invoice['payment_method'].upper()}): {invoice['paid_formatted']}   "
        f"Due: {invoice['balance_due_formatted']}"
    )

    stream_ops = ["BT", "/F1 11 Tf", "50 770 Td", "16 TL"]
    for idx, ln in enumerate(lines):
        if idx == 0:
            stream_ops.append(f"({_pdf_escape(ln)}) Tj")
        else:
            stream_ops.append(f"T* ({_pdf_escape(ln)}) Tj")
    stream_ops.append("ET")
    stream_data = "\n".join(stream_ops).encode("latin-1")

    objs: list[bytes] = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_data)} >>\nstream\n".encode("latin-1")
        + stream_data
        + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Courier >> endobj\n",
    ]

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(buf)
