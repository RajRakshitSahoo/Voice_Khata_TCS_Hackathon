"""Core accounting engine: integer paise math, fractional payments, advance wallets, and reminders."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Iterable

from database import (
    CREDIT_TYPES,
    DEFAULT_DB_PATH,
    PAYMENT_TYPES,
    VALID_TRANSACTION_TYPES,
    _apply_step_to_balances,
    check_recent_duplicate,
    get_customer_by_id,
    get_customer_by_name,
    get_customer_original_credit_base_paise,
    get_customer_wallet_paise,
    normalize_customer_name,
    resolve_customer_identity,
)

MAX_TRANSACTION_RUPEES = Decimal("100000000")  # ₹10 crore sanity cap per entry

COMMON_FRACTIONS = (
    (1, 2),
    (1, 3),
    (1, 4),
    (1, 5),
    (1, 8),
    (2, 3),
    (2, 5),
    (3, 4),
    (3, 5),
    (5, 8),
)

TRANSACTION_TYPE_LABELS = {
    "CREDIT_PURCHASE": "Credit Purchase (Udhar)",
    "PAYMENT": "Payment (Jama)",
    "ADVANCE_DEPOSIT": "Advance Deposit (Wallet)",
    "ADVANCE_ADJUSTMENT": "Advance Adjustment",
    "FRACTIONAL_PAYMENT": "Fractional Payment",
    "credit": "Credit (Udhar / Given)",
    "payment": "Payment (Jama / Received)",
    "opening_balance": "Opening Balance (Previous Due)",
}


class LedgerValidationError(ValueError):
    """Raised when an amount, fraction, or transaction record fails validation."""


def rupees_to_paise(amount: int | float | str | Decimal | None) -> int:
    """Convert a rupee amount into integer paise using exact Decimal arithmetic.

    Rejects None, booleans, non-numeric strings, NaN/Inf, <= 0, and > 2 decimal places.
    """
    if amount is None or isinstance(amount, bool):
        raise LedgerValidationError("Amount is required.")

    try:
        dec = Decimal(str(amount).strip())
    except (InvalidOperation, ValueError) as exc:
        raise LedgerValidationError(f"Invalid amount '{amount}'.") from exc

    if not dec.is_finite():
        raise LedgerValidationError("Amount must be a finite number.")
    if dec <= 0:
        raise LedgerValidationError("Amount must be greater than zero.")
    if dec > MAX_TRANSACTION_RUPEES:
        raise LedgerValidationError(
            f"Amount exceeds maximum allowed single entry (₹{MAX_TRANSACTION_RUPEES:,.0f})."
        )

    exponent = dec.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise LedgerValidationError(
            "Amount cannot have more than 2 decimal places (paise)."
        )

    paise_dec = (dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(paise_dec)


def paise_to_rupees(paise: int) -> Decimal:
    """Convert integer paise to a 2-decimal-place Decimal in rupees."""
    return (Decimal(int(paise)) / Decimal("100")).quantize(Decimal("0.01"))


def _format_indian_integer(num_str: str) -> str:
    """Group digits using the Indian numbering system (3,2,2,...)."""
    if len(num_str) <= 3:
        return num_str
    last_three = num_str[-3:]
    rest = num_str[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    return ",".join(reversed(groups)) + "," + last_three


def format_inr(paise: int, show_sign: bool = False) -> str:
    """Format integer paise as an Indian Rupee string, e.g. ₹1,25,000.00."""
    value = int(paise)
    sign = ""
    if value < 0:
        sign = "-"
        value = abs(value)
    elif show_sign and value > 0:
        sign = "+"

    rupees_part = value // 100
    paise_part = value % 100
    grouped = _format_indian_integer(str(rupees_part))
    return f"{sign}₹{grouped}.{paise_part:02d}"


def calculate_fractional_payment_paise(
    base_paise: int,
    numerator: int,
    denominator: int,
) -> tuple[int, int]:
    """Calculate fractional payment using exact Python Decimal arithmetic.

    paid = base * numerator / denominator (rounded half-up to nearest paisa)
    remaining = max(0, base - paid)
    """
    if base_paise <= 0:
        raise LedgerValidationError(
            "Cannot calculate fractional payment because there is no positive reference balance."
        )
    if (
        not isinstance(numerator, int)
        or isinstance(numerator, bool)
        or not isinstance(denominator, int)
        or isinstance(denominator, bool)
        or numerator <= 0
        or denominator <= 0
        or numerator > denominator
        or denominator > 100
    ):
        raise LedgerValidationError(
            f"Invalid fraction {numerator}/{denominator}. Expected positive fraction <= 1."
        )

    base_rupees = Decimal(int(base_paise)) / Decimal("100")
    paid_rupees = (
        base_rupees * Decimal(numerator) / Decimal(denominator)
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    paid_paise = int(
        (paid_rupees * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )
    if paid_paise <= 0:
        raise LedgerValidationError(
            "Calculated fractional payment rounds to ₹0.00. Please enter an exact amount."
        )

    remaining_paise = max(0, int(base_paise) - paid_paise)
    return paid_paise, remaining_paise


def calculate_wallet_from_transactions(
    transactions: Iterable[dict[str, Any]],
) -> dict[str, int]:
    """Replay chronological transactions to compute non-negative outstanding and advance."""
    outstanding = 0
    advance = 0
    for tx in transactions:
        tx_type = str(tx.get("type", ""))
        amount_paise = int(tx.get("amount_paise", 0))
        if tx_type not in VALID_TRANSACTION_TYPES:
            raise LedgerValidationError(f"Unsupported transaction type: {tx_type}")
        step = _apply_step_to_balances(
            outstanding=outstanding,
            advance=advance,
            tx_type=tx_type,
            amount_paise=amount_paise,
        )
        outstanding = step["outstanding_paise"]
        advance = step["advance_paise"]

    return {
        "outstanding_paise": outstanding,
        "advance_paise": advance,
        "net_balance_paise": outstanding - advance,
    }


def calculate_balance_paise(transactions: Iterable[dict[str, Any]]) -> int:
    """Compute net customer balance (outstanding - advance) in paise."""
    wallet = calculate_wallet_from_transactions(transactions)
    return wallet["net_balance_paise"]


def summarize_transactions(transactions: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Compute credit, opening_balance, payment, advance, and outstanding totals in paise."""
    credit_paise = 0
    opening_balance_paise = 0
    payment_paise = 0
    outstanding = 0
    advance = 0

    for tx in transactions:
        tx_type = str(tx.get("type", ""))
        amount_paise = int(tx.get("amount_paise", 0))
        if tx_type in CREDIT_TYPES:
            credit_paise += amount_paise
        elif tx_type == "opening_balance":
            opening_balance_paise += amount_paise
        elif tx_type in PAYMENT_TYPES or tx_type == "ADVANCE_DEPOSIT":
            payment_paise += amount_paise
        elif tx_type != "ADVANCE_ADJUSTMENT":
            raise LedgerValidationError(f"Unsupported transaction type: {tx_type}")

        step = _apply_step_to_balances(
            outstanding=outstanding,
            advance=advance,
            tx_type=tx_type,
            amount_paise=amount_paise,
        )
        outstanding = step["outstanding_paise"]
        advance = step["advance_paise"]

    return {
        "credit_paise": credit_paise,
        "opening_balance_paise": opening_balance_paise,
        "payment_paise": payment_paise,
        "outstanding_paise": outstanding,
        "advance_paise": advance,
        "balance_paise": outstanding - advance,
    }


def _display_action_name(tx_type: str, numerator: int | None, denominator: int | None) -> str:
    if tx_type in CREDIT_TYPES:
        return "Purchase"
    if tx_type == "FRACTIONAL_PAYMENT":
        if numerator and denominator:
            return f"Fractional Payment ({numerator}/{denominator})"
        return "Fractional Payment"
    if tx_type in PAYMENT_TYPES:
        return "Payment"
    if tx_type == "ADVANCE_DEPOSIT":
        return "Advance Deposit"
    if tx_type == "ADVANCE_ADJUSTMENT":
        return "Advance Adjustment"
    if tx_type == "opening_balance":
        return "Opening Balance"
    return tx_type


@dataclass
class ValidationReport:
    """Result of validating proposed transactions prior to DB commit."""

    valid_items: list[dict[str, Any]] = field(default_factory=list)
    previews: list[dict[str, Any]] = field(default_factory=list)
    blocking_errors: list[str] = field(default_factory=list)
    advance_warnings: list[dict[str, Any]] = field(default_factory=list)
    duplicate_warnings: list[dict[str, Any]] = field(default_factory=list)
    new_customers: list[str] = field(default_factory=list)
    identity_matches: list[dict[str, Any]] = field(default_factory=list)

    @property
    def is_ready_to_save(self) -> bool:
        return len(self.blocking_errors) == 0 and len(self.valid_items) > 0


def validate_pending_transactions(
    rows: list[dict[str, Any]],
    source_transcript: str = "",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> ValidationReport:
    """Validate editable confirmation table rows and compute exact wallet previews.

    Supports both exact rupee amounts and fractional payments (calculated in Python Decimal).
    """
    report = ValidationReport()
    included_rows = [r for r in rows if r.get("include", True)]

    if not included_rows:
        report.blocking_errors.append(
            "Select at least one transaction to confirm and save."
        )
        return report

    # Track simulated (outstanding_paise, advance_paise, cycle_credit_paise) per customer
    simulated_wallets: dict[str, tuple[int, int]] = {}
    simulated_cycle_credit: dict[str, int] = {}
    seen_new_customers: set[str] = set()

    for idx, row in enumerate(included_rows, start=1):
        customer_name = normalize_customer_name(str(row.get("customer_name", "")))
        extracted_name = normalize_customer_name(
            str(row.get("extracted_name") or customer_name)
        )
        selected_customer_id = row.get("selected_customer_id") or row.get("customer_id")
        identity_decision = str(row.get("identity_decision") or "auto").strip().lower()
        save_alias = bool(row.get("save_alias", True))

        tx_type = str(row.get("type") or row.get("transaction_type") or "").strip()
        amount_type = str(row.get("amount_type") or "EXACT").strip().upper()
        if tx_type == "FRACTIONAL_PAYMENT":
            amount_type = "FRACTION"
        raw_amount = row.get("amount_rupees")
        if raw_amount is None:
            raw_amount = row.get("amount")

        numerator_raw = row.get("numerator")
        denominator_raw = row.get("denominator")
        fraction_base = str(row.get("fraction_base") or "CURRENT_OUTSTANDING").strip().upper()
        description = str(row.get("description") or "").strip()
        row_transcript = str(
            row.get("source_transcript") or source_transcript or ""
        ).strip()
        is_uncertain = bool(row.get("is_uncertain", False))
        uncertainty_reason = str(row.get("uncertainty_reason", "") or "").strip()

        row_has_error = False
        if not customer_name and selected_customer_id is None:
            report.blocking_errors.append(
                f"Row {idx}: Customer name is missing. Please enter the customer's name."
            )
            row_has_error = True

        if tx_type not in VALID_TRANSACTION_TYPES:
            report.blocking_errors.append(
                f"Row {idx}: Select a valid transaction type."
            )
            row_has_error = True

        if is_uncertain and not row.get("reviewed_by_user", False):
            reason_suffix = f" ({uncertainty_reason})" if uncertainty_reason else ""
            report.blocking_errors.append(
                f"Row {idx}: AI flagged this entry as uncertain{reason_suffix}. "
                "Please verify the details and mark reviewed before saving."
            )
            row_has_error = True

        if row_has_error:
            continue

        # Canonical customer identity resolution (HIGH auto-resolve, MEDIUM confirm, LOW new)
        existing_customer: dict[str, Any] | None = None
        match_confidence = "LOW"
        match_status = "new_customer"
        match_reason = ""
        match_candidates: list[dict[str, Any]] = []

        if selected_customer_id is not None and identity_decision in ("use_existing", "auto"):
            existing_customer = get_customer_by_id(int(selected_customer_id), db_path=db_path)
            if existing_customer is None:
                report.blocking_errors.append(
                    f"Row {idx}: Selected existing customer could not be found."
                )
                continue
            match_confidence = "HIGH"
            match_status = "user_confirmed"
            match_reason = f"Confirmed existing customer '{existing_customer['name']}'."
            match_candidates = [existing_customer]
        elif identity_decision == "create_new":
            # Even when user chooses "create_new", SQLite customers.name is unique COLLATE NOCASE
            res = resolve_customer_identity(customer_name, db_path=db_path)
            if (
                res["confidence"] == "HIGH"
                and res["matched_customer"] is not None
                and str(res["matched_customer"]["name"]).casefold() == customer_name.casefold()
            ):
                existing_customer = res["matched_customer"]
                match_confidence = "HIGH"
                match_status = "existing_match"
                match_reason = res["reason"]
                match_candidates = [existing_customer]
            else:
                match_confidence = "LOW"
                match_status = "new_customer"
                match_reason = f"Creating new customer '{customer_name}'."
        else:
            res = resolve_customer_identity(customer_name, db_path=db_path)
            match_confidence = res["confidence"]
            match_status = res["status"]
            match_reason = res["reason"]
            match_candidates = res["candidates"]
            if match_confidence == "HIGH":
                existing_customer = res["matched_customer"]
            elif match_confidence == "MEDIUM":
                report.identity_matches.append(
                    {
                        "row": idx,
                        "extracted_name": extracted_name or customer_name,
                        "entered_name": customer_name,
                        "confidence": "MEDIUM",
                        "status": match_status,
                        "reason": match_reason,
                        "needs_confirmation": True,
                        "suggested_customer": res["matched_customer"],
                        "candidates": match_candidates,
                    }
                )
                report.blocking_errors.append(f"Row {idx} ({customer_name}): {match_reason}")
                continue

        if existing_customer is not None:
            canonical_name = str(existing_customer["name"])
            cid = int(existing_customer["id"])
            key = f"id:{cid}"
            if match_confidence == "HIGH":
                report.identity_matches.append(
                    {
                        "row": idx,
                        "extracted_name": extracted_name or customer_name,
                        "entered_name": customer_name,
                        "confidence": "HIGH",
                        "status": match_status,
                        "reason": match_reason,
                        "needs_confirmation": False,
                        "suggested_customer": existing_customer,
                        "candidates": match_candidates or [existing_customer],
                    }
                )
            if key not in simulated_wallets:
                wallet = get_customer_wallet_paise(cid, db_path=db_path)
                simulated_wallets[key] = (
                    wallet["outstanding_paise"],
                    wallet["advance_paise"],
                )
                simulated_cycle_credit[key] = get_customer_original_credit_base_paise(
                    cid, db_path=db_path
                )
        else:
            canonical_name = customer_name
            key = f"new:{customer_name.casefold()}"
            report.identity_matches.append(
                {
                    "row": idx,
                    "extracted_name": extracted_name or customer_name,
                    "entered_name": customer_name,
                    "confidence": "LOW",
                    "status": "new_customer",
                    "reason": match_reason or f"New customer '{canonical_name}'.",
                    "needs_confirmation": False,
                    "suggested_customer": None,
                    "candidates": [],
                }
            )
            if key not in simulated_wallets:
                simulated_wallets[key] = (0, 0)
                simulated_cycle_credit[key] = 0
                if key not in seen_new_customers:
                    seen_new_customers.add(key)
                    report.new_customers.append(canonical_name)

        prior_outstanding, prior_advance = simulated_wallets[key]
        cycle_credit = simulated_cycle_credit[key]

        numerator: int | None = None
        denominator: int | None = None
        resolved_fraction_base: str | None = None
        base_paise_used: int | None = None
        amount_paise: int | None = None

        if amount_type == "FRACTION":
            try:
                numerator = int(numerator_raw) if numerator_raw is not None else 0
                denominator = int(denominator_raw) if denominator_raw is not None else 0
            except (TypeError, ValueError):
                report.blocking_errors.append(
                    f"Row {idx}: Invalid fraction numerator or denominator."
                )
                continue

            if fraction_base not in ("CURRENT_OUTSTANDING", "ORIGINAL_CREDIT"):
                fraction_base = "CURRENT_OUTSTANDING"
            resolved_fraction_base = fraction_base

            base_paise_used = (
                cycle_credit
                if fraction_base == "ORIGINAL_CREDIT" and cycle_credit > 0
                else prior_outstanding
            )
            try:
                amount_paise, _ = calculate_fractional_payment_paise(
                    base_paise=base_paise_used,
                    numerator=numerator,
                    denominator=denominator,
                )
            except LedgerValidationError as exc:
                report.blocking_errors.append(f"Row {idx} ({customer_name}): {exc}")
                continue
        else:
            amount_type = "EXACT"
            resolved_fraction_base = None
            try:
                amount_paise = rupees_to_paise(raw_amount)
            except LedgerValidationError as exc:
                report.blocking_errors.append(f"Row {idx}: {exc}")
                continue

        if tx_type == "ADVANCE_ADJUSTMENT" and amount_paise > prior_advance:
            report.blocking_errors.append(
                f"Row {idx} ({customer_name}): Advance adjustment of {format_inr(amount_paise)} "
                f"exceeds available advance balance ({format_inr(prior_advance)})."
            )
            continue

        step = _apply_step_to_balances(
            outstanding=prior_outstanding,
            advance=prior_advance,
            tx_type=tx_type,
            amount_paise=amount_paise,
        )
        new_outstanding = step["outstanding_paise"]
        new_advance = step["advance_paise"]
        simulated_wallets[key] = (new_outstanding, new_advance)

        if tx_type in CREDIT_TYPES or tx_type == "opening_balance":
            simulated_cycle_credit[key] = cycle_credit + amount_paise
        if new_outstanding == 0:
            simulated_cycle_credit[key] = 0

        if tx_type in PAYMENT_TYPES and amount_paise > prior_outstanding:
            report.advance_warnings.append(
                {
                    "row": idx,
                    "customer_name": canonical_name,
                    "prior_balance_paise": prior_outstanding - prior_advance,
                    "prior_outstanding_paise": prior_outstanding,
                    "prior_advance_paise": prior_advance,
                    "payment_paise": amount_paise,
                    "payment_allocated_paise": step["payment_allocated_paise"],
                    "advance_added_paise": step["advance_added_paise"],
                    "new_balance_paise": new_outstanding - new_advance,
                    "new_outstanding_paise": new_outstanding,
                    "new_advance_paise": new_advance,
                }
            )

        dup = check_recent_duplicate(
            customer_name=canonical_name,
            tx_type=tx_type,
            amount_paise=amount_paise,
            source_transcript=row_transcript,
            customer_id=int(existing_customer["id"]) if existing_customer else None,
            db_path=db_path,
        )
        if dup is not None:
            report.duplicate_warnings.append(
                {
                    "row": idx,
                    "customer_name": canonical_name,
                    "type": tx_type,
                    "amount_paise": amount_paise,
                    "existing_created_at": dup["created_at"],
                }
            )

        report.previews.append(
            {
                "row": idx,
                "customer_id": int(existing_customer["id"]) if existing_customer else None,
                "customer_name": canonical_name,
                "extracted_name": extracted_name or customer_name,
                "match_confidence": match_confidence,
                "match_status": match_status,
                "transaction_type": tx_type,
                "display_action": _display_action_name(tx_type, numerator, denominator),
                "description": description,
                "amount_type": amount_type,
                "numerator": numerator,
                "denominator": denominator,
                "fraction_base": resolved_fraction_base,
                "base_amount_paise": base_paise_used,
                "base_amount_formatted": (
                    format_inr(base_paise_used) if base_paise_used is not None else None
                ),
                "amount_paise": amount_paise,
                "amount_formatted": format_inr(amount_paise),
                "prior_outstanding_paise": prior_outstanding,
                "prior_outstanding_formatted": format_inr(prior_outstanding),
                "prior_advance_paise": prior_advance,
                "prior_advance_formatted": format_inr(prior_advance),
                "advance_used_paise": step["advance_used_paise"],
                "advance_used_formatted": format_inr(step["advance_used_paise"]),
                "payment_allocated_paise": step["payment_allocated_paise"],
                "payment_allocated_formatted": format_inr(step["payment_allocated_paise"]),
                "advance_added_paise": step["advance_added_paise"],
                "advance_added_formatted": format_inr(step["advance_added_paise"]),
                "new_outstanding_paise": new_outstanding,
                "new_outstanding_formatted": format_inr(new_outstanding),
                "new_advance_paise": new_advance,
                "new_advance_formatted": format_inr(new_advance),
            }
        )

        report.valid_items.append(
            {
                "customer_id": int(existing_customer["id"]) if existing_customer else None,
                "customer_name": canonical_name,
                "extracted_name": extracted_name or customer_name,
                "identity_decision": "use_existing" if existing_customer else identity_decision,
                "save_alias": save_alias,
                "type": tx_type,
                "amount_paise": amount_paise,
                "source_transcript": row_transcript,
                "description": description,
                "amount_type": amount_type,
                "numerator": numerator,
                "denominator": denominator,
                "fraction_base": resolved_fraction_base,
            }
        )

    return report


def generate_reminder(
    customer_name: str,
    balance_paise: int,
    language: str = "English",
    business_name: str = "Our Shop",
    advance_paise: int | None = None,
) -> str:
    """Generate a polite payment reminder strictly using Python-calculated DB balances.

    Supports English, Hindi, and Bengali. Handles positive dues, zero balance,
    and advance wallet balances cleanly without ever letting AI alter amounts.
    """
    cleaned_name = normalize_customer_name(customer_name) or "Customer"
    shop = normalize_customer_name(business_name) or "Our Shop"
    lang = (language or "English").strip()

    if balance_paise > 0:
        amount_str = format_inr(balance_paise)
        adv_note_en = (
            f" (Note: you also have {format_inr(advance_paise)} in your advance wallet.)"
            if advance_paise and advance_paise > 0
            else ""
        )
        adv_note_hi = (
            f" (नोट: आपके खाते में {format_inr(advance_paise)} एडवांस भी जमा है।)"
            if advance_paise and advance_paise > 0
            else ""
        )
        adv_note_bn = (
            f" (নোট: আপনার অগ্রিম খাতায় {format_inr(advance_paise)} জমাও রয়েছে।)"
            if advance_paise and advance_paise > 0
            else ""
        )
        if lang == "Hindi":
            return (
                f"नमस्ते {cleaned_name} जी,\n"
                f"विनम्र निवेदन है कि {shop} के खाते में आपका कुल बकाया {amount_str} है।{adv_note_hi}\n"
                f"कृपया सुविधा अनुसार भुगतान करने का कष्ट करें।\n"
                f"धन्यवाद!"
            )
        if lang == "Bengali":
            return (
                f"নমস্কার {cleaned_name},\n"
                f"বিনীত অনুরোধ, {shop}-এর খাতায় আপনার মোট বাকি {amount_str} টাকা রয়েছে।{adv_note_bn}\n"
                f"অনুগ্রহ করে আপনার সুবিধামতো টাকা পরিশোধ করবেন।\n"
                f"ধন্যবাদ!"
            )
        return (
            f"Hello {cleaned_name},\n"
            f"This is a polite reminder from {shop} that your current outstanding balance is {amount_str}.{adv_note_en}\n"
            f"Kindly settle the amount at your convenience.\n"
            f"Thank you!"
        )

    if balance_paise == 0 and not (advance_paise and advance_paise > 0):
        zero_str = format_inr(0)
        if lang == "Hindi":
            return (
                f"नमस्ते {cleaned_name} जी,\n"
                f"{shop} के खाते में आपका वर्तमान बकाया {zero_str} है (कोई बकाया शेष नहीं है)।\n"
                f"धन्यवाद!"
            )
        if lang == "Bengali":
            return (
                f"নমস্কার {cleaned_name},\n"
                f"{shop}-এর খাতায় আপনার বর্তমান বাকি {zero_str} (কোনো টাকা বাকি নেই)।\n"
                f"ধন্যবাদ!"
            )
        return (
            f"Hello {cleaned_name},\n"
            f"Your account with {shop} is settled with a current balance of {zero_str}.\n"
            f"Thank you!"
        )

    adv_amount = advance_paise if (advance_paise and advance_paise > 0) else abs(balance_paise)
    advance_str = format_inr(adv_amount)
    if lang == "Hindi":
        return (
            f"नमस्ते {cleaned_name} जी,\n"
            f"{shop} के खाते में आपका कोई बकाया नहीं है। आपके नाम पर {advance_str} की अग्रिम (Advance) राशि जमा है।\n"
            f"धन्यवाद!"
        )
    if lang == "Bengali":
        return (
            f"নমস্কার {cleaned_name},\n"
            f"{shop}-এর খাতায় আপনার কোনো বাকি নেই। আপনার নামে {advance_str} অগ্রিম (Advance) জমা রয়েছে।\n"
            f"ধন্যবাদ!"
        )
    return (
        f"Hello {cleaned_name},\n"
        f"There is no pending due on your account with {shop}. You currently have an advance credit of {advance_str}.\n"
        f"Thank you!"
    )
