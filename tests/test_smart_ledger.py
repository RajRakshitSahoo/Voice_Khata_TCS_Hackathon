"""Comprehensive tests for Smart Customer Ledger: fractional payments and advance wallet."""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import api as api_module  # noqa: E402
from ai_service import extract_transactions, has_gemini_api_key  # noqa: E402
from database import (  # noqa: E402
    DuplicateBatchError,
    DuplicateTransactionError,
    get_customer_summary,
    get_customer_wallet_paise,
    init_db,
    list_transactions,
    save_confirmed_transactions,
)
from ledger import (  # noqa: E402
    COMMON_FRACTIONS,
    LedgerValidationError,
    calculate_fractional_payment_paise,
    rupees_to_paise,
    validate_pending_transactions,
)


@pytest.fixture()
def smart_db(tmp_path: Path) -> Path:
    db_file = tmp_path / "smart_khata.db"
    init_db(db_file)
    return db_file


@pytest.mark.parametrize("num,den", COMMON_FRACTIONS)
def test_all_common_fractions_and_decimal_rounding(num: int, den: int) -> None:
    paid, rem = calculate_fractional_payment_paise(100000, num, den)  # ₹1,000.00
    assert paid + rem == 100000
    assert paid > 0

    # Rounding edge case: ₹100.00 * 1/3 = ₹33.33 (3333 paise), remaining = ₹66.67 (6667 paise)
    p_third, r_third = calculate_fractional_payment_paise(10000, 1, 3)
    assert p_third == 3333
    assert r_third == 6667

    with pytest.raises(LedgerValidationError):
        calculate_fractional_payment_paise(0, 1, 2)


def test_consecutive_partial_payments_and_original_credit_base(smart_db: Path) -> None:
    # Step 1: Ram takes ₹1,000 credit
    save_confirmed_transactions(
        [
            {
                "customer_name": "Ram",
                "type": "CREDIT_PURCHASE",
                "amount_paise": rupees_to_paise(1000),
                "description": "Groceries",
                "source_transcript": "Ram took products worth 1000.",
            }
        ],
        batch_id="frac-1",
        db_path=smart_db,
    )

    # Step 2: Consecutive 1/2 of current outstanding (₹1000 -> ₹500 paid, ₹500 due)
    rep1 = validate_pending_transactions(
        [
            {
                "include": True,
                "customer_name": "Ram",
                "type": "FRACTIONAL_PAYMENT",
                "amount_type": "FRACTION",
                "numerator": 1,
                "denominator": 2,
                "fraction_base": "CURRENT_OUTSTANDING",
            }
        ],
        db_path=smart_db,
    )
    assert rep1.is_ready_to_save
    assert rep1.valid_items[0]["amount_paise"] == 50000
    save_confirmed_transactions(rep1.valid_items, batch_id="frac-2", db_path=smart_db)

    summary = get_customer_summary(1, db_path=smart_db)
    assert summary["outstanding_paise"] == 50000
    assert summary["advance_paise"] == 0

    # Step 3: Next 1/2 of current outstanding (₹500 -> ₹250 paid, ₹250 due)
    rep2 = validate_pending_transactions(
        [
            {
                "include": True,
                "customer_name": "Ram",
                "type": "FRACTIONAL_PAYMENT",
                "amount_type": "FRACTION",
                "numerator": 1,
                "denominator": 2,
                "fraction_base": "CURRENT_OUTSTANDING",
                "source_transcript": "Ram paid half again.",
            }
        ],
        db_path=smart_db,
    )
    assert rep2.valid_items[0]["amount_paise"] == 25000
    save_confirmed_transactions(rep2.valid_items, batch_id="frac-3", db_path=smart_db)
    assert get_customer_wallet_paise(1, db_path=smart_db)["outstanding_paise"] == 25000

    # Step 4: Explicit ORIGINAL_CREDIT base: 1/4 of original ₹1,000 = ₹250 -> clears remaining ₹250!
    rep3 = validate_pending_transactions(
        [
            {
                "include": True,
                "customer_name": "Ram",
                "type": "FRACTIONAL_PAYMENT",
                "amount_type": "FRACTION",
                "numerator": 1,
                "denominator": 4,
                "fraction_base": "ORIGINAL_CREDIT",
                "source_transcript": "Ram paid one fourth of original credit.",
            }
        ],
        db_path=smart_db,
    )
    assert rep3.valid_items[0]["amount_paise"] == 25000
    save_confirmed_transactions(rep3.valid_items, batch_id="frac-4", db_path=smart_db)
    wallet = get_customer_wallet_paise(1, db_path=smart_db)
    assert wallet["outstanding_paise"] == 0
    assert wallet["advance_paise"] == 0


def test_all_seven_advance_wallet_scenarios_and_dual_balances(smart_db: Path) -> None:
    # A. Credit Purchase: ₹500 -> outstanding=500, advance=0
    save_confirmed_transactions(
        [
            {
                "customer_name": "Ram",
                "type": "CREDIT_PURCHASE",
                "amount_paise": 50000,
                "description": "Rice & Dal",
                "source_transcript": "Ram took products worth 500, note it down.",
            }
        ],
        batch_id="sc-a",
        db_path=smart_db,
    )
    w = get_customer_wallet_paise(1, db_path=smart_db)
    assert (w["outstanding_paise"], w["advance_paise"]) == (50000, 0)

    # B. Normal Payment: ₹300 -> outstanding=200, advance=0
    save_confirmed_transactions(
        [
            {
                "customer_name": "Ram",
                "type": "PAYMENT",
                "amount_paise": 30000,
                "source_transcript": "Ram paid 300.",
            }
        ],
        batch_id="sc-b",
        db_path=smart_db,
    )
    w = get_customer_wallet_paise(1, db_path=smart_db)
    assert (w["outstanding_paise"], w["advance_paise"]) == (20000, 0)

    # C. Overpayment / Advance: outstanding=200, pay 700 -> 200 settles due, 500 into advance
    save_confirmed_transactions(
        [
            {
                "customer_name": "Ram",
                "type": "PAYMENT",
                "amount_paise": 70000,
                "source_transcript": "Ram gave 700, keep the remaining money in his khata.",
            }
        ],
        batch_id="sc-c",
        db_path=smart_db,
    )
    w = get_customer_wallet_paise(1, db_path=smart_db)
    assert (w["outstanding_paise"], w["advance_paise"]) == (0, 50000)

    # E. Purchase using advance: advance=500, purchase 300 -> advance=200, outstanding=0
    rep_e = validate_pending_transactions(
        [
            {
                "include": True,
                "customer_name": "Ram",
                "type": "CREDIT_PURCHASE",
                "amount_rupees": 300,
            }
        ],
        db_path=smart_db,
    )
    prev_e = rep_e.previews[0]
    assert prev_e["advance_used_paise"] == 30000
    assert prev_e["new_outstanding_paise"] == 0
    assert prev_e["new_advance_paise"] == 20000
    save_confirmed_transactions(rep_e.valid_items, batch_id="sc-e", db_path=smart_db)
    w = get_customer_wallet_paise(1, db_path=smart_db)
    assert (w["outstanding_paise"], w["advance_paise"]) == (0, 20000)

    # F. Purchase exceeding advance: advance=200, purchase 350 -> advance=0, outstanding=150
    rep_f = validate_pending_transactions(
        [
            {
                "include": True,
                "customer_name": "Ram",
                "type": "CREDIT_PURCHASE",
                "amount_rupees": 350,
            }
        ],
        db_path=smart_db,
    )
    prev_f = rep_f.previews[0]
    assert prev_f["advance_used_paise"] == 20000
    assert prev_f["new_outstanding_paise"] == 15000
    assert prev_f["new_advance_paise"] == 0
    save_confirmed_transactions(rep_f.valid_items, batch_id="sc-f", db_path=smart_db)
    w = get_customer_wallet_paise(1, db_path=smart_db)
    assert (w["outstanding_paise"], w["advance_paise"]) == (15000, 0)

    # Customer with BOTH outstanding and advance: add ₹500 ADVANCE_DEPOSIT while ₹150 outstanding
    save_confirmed_transactions(
        [
            {
                "customer_name": "Ram",
                "type": "ADVANCE_DEPOSIT",
                "amount_paise": 50000,
                "source_transcript": "Ram gave 500 in advance.",
            }
        ],
        batch_id="sc-both",
        db_path=smart_db,
    )
    w = get_customer_wallet_paise(1, db_path=smart_db)
    assert (w["outstanding_paise"], w["advance_paise"]) == (15000, 50000)

    # G. Fractional payment when both exist: outstanding=150, advance=500 -> pay 1/2 of 150 = 75, advance stays 500!
    rep_g = validate_pending_transactions(
        [
            {
                "include": True,
                "customer_name": "Ram",
                "type": "FRACTIONAL_PAYMENT",
                "amount_type": "FRACTION",
                "numerator": 1,
                "denominator": 2,
            }
        ],
        db_path=smart_db,
    )
    assert rep_g.valid_items[0]["amount_paise"] == 7500
    save_confirmed_transactions(rep_g.valid_items, batch_id="sc-g", db_path=smart_db)
    w = get_customer_wallet_paise(1, db_path=smart_db)
    assert (w["outstanding_paise"], w["advance_paise"]) == (7500, 50000)

    # D. Advance without existing dues on a fresh customer Sita
    save_confirmed_transactions(
        [
            {
                "customer_name": "Sita",
                "type": "ADVANCE_DEPOSIT",
                "amount_paise": 100000,
                "source_transcript": "Sita gave 1000 in advance.",
            }
        ],
        batch_id="sc-d",
        db_path=smart_db,
    )
    w_sita = get_customer_wallet_paise(2, db_path=smart_db)
    assert (w_sita["outstanding_paise"], w_sita["advance_paise"]) == (0, 100000)

    # Duplicate prevention still enforced
    with pytest.raises(DuplicateBatchError):
        save_confirmed_transactions(
            [{"customer_name": "Sita", "type": "ADVANCE_DEPOSIT", "amount_paise": 100000}],
            batch_id="sc-d",
            db_path=smart_db,
        )
    with pytest.raises(DuplicateTransactionError):
        save_confirmed_transactions(
            [
                {
                    "customer_name": "Sita",
                    "type": "ADVANCE_DEPOSIT",
                    "amount_paise": 100000,
                    "source_transcript": "Sita gave 1000 in advance.",
                }
            ],
            batch_id="sc-d-dup",
            db_path=smart_db,
        )


def test_legacy_sqlite_database_migrates_without_losing_data(tmp_path: Path) -> None:
    legacy_db = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            created_at TEXT NOT NULL
        );
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            type TEXT NOT NULL CHECK (type IN ('credit', 'payment', 'opening_balance')),
            amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
            source_transcript TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            batch_id TEXT NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT
        );
        INSERT INTO customers (id, name, created_at) VALUES (1, 'Mohan', '2026-11-30 10:00:00');
        INSERT INTO transactions (customer_id, type, amount_paise, source_transcript, created_at, batch_id)
        VALUES
            (1, 'credit', 20000, 'Mohan took 200', '2026-11-30 10:01:00', 'b1'),
            (1, 'payment', 35000, 'Mohan paid 350', '2026-11-30 10:02:00', 'b2');
        """
    )
    conn.commit()
    conn.close()

    init_db(legacy_db)
    summary = get_customer_summary(1, db_path=legacy_db)
    assert summary["name"] == "Mohan"
    assert summary["outstanding_paise"] == 0
    assert summary["advance_paise"] == 15000
    assert summary["transaction_count"] == 2
    txs = list_transactions(customer_id=1, db_path=legacy_db)
    assert len(txs) == 2


def test_api_validation_preview_and_save_workflow(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    db_file = tmp_path / "smart_api.db"
    monkeypatch.setenv("VOICE_KHATA_DB", str(db_file))
    init_db(db_file)
    client = TestClient(api_module.app)

    # Seed ₹200 advance for Ram
    save_confirmed_transactions(
        [{"customer_name": "Ram", "type": "ADVANCE_DEPOSIT", "amount_paise": 20000}],
        batch_id="seed-adv",
        db_path=db_file,
    )

    val = client.post(
        "/api/transactions/validate",
        json={
            "source_transcript": "Ram took products worth 300",
            "rows": [
                {
                    "include": True,
                    "customer_name": "Ram",
                    "type": "CREDIT_PURCHASE",
                    "amount_rupees": 300,
                    "amount_type": "EXACT",
                    "description": "Shop products",
                }
            ],
        },
    )
    assert val.status_code == 200
    preview = val.json()["previews"][0]
    assert preview["customer_name"] == "Ram"
    assert preview["display_action"] == "Purchase"
    assert preview["amount_formatted"] == "₹300.00"
    assert preview["advance_used_formatted"] == "₹200.00"
    assert preview["new_outstanding_formatted"] == "₹100.00"
    assert preview["new_advance_formatted"] == "₹0.00"

    conf = client.post(
        "/api/transactions/confirm",
        json={
            "batch_id": "api-smart-1",
            "source_transcript": "Ram took products worth 300",
            "allow_duplicate": False,
            "rows": [
                {
                    "include": True,
                    "customer_name": "Ram",
                    "type": "CREDIT_PURCHASE",
                    "amount_rupees": 300,
                    "amount_type": "EXACT",
                    "description": "Shop products",
                }
            ],
        },
    )
    assert conf.status_code == 200
    cust = client.get("/api/customers/1").json()["customer"]
    assert cust["outstanding_formatted"] == "₹100.00"
    assert cust["advance_formatted"] == "₹0.00"


@pytest.mark.skipif(not has_gemini_api_key(), reason="GEMINI_API_KEY not configured")
@pytest.mark.parametrize(
    "utterance,expected_type,expected_amount_type,expected_num,expected_den,expected_amt",
    [
        ("Ram ने आधे पैसे दे दिए।", "FRACTIONAL_PAYMENT", "FRACTION", 1, 2, None),
        ("Ram paid half.", "FRACTIONAL_PAYMENT", "FRACTION", 1, 2, None),
        ("রাম অর্ধেক টাকা দিয়েছে।", "FRACTIONAL_PAYMENT", "FRACTION", 1, 2, None),
        ("Ram took products worth 500, note it down.", "CREDIT_PURCHASE", "EXACT", None, None, 500.0),
        ("Ram gave 1000 in advance.", "ADVANCE_DEPOSIT", "EXACT", None, None, 1000.0),
    ],
)
def test_live_gemini_multilingual_smart_extraction(
    utterance: str,
    expected_type: str,
    expected_amount_type: str,
    expected_num: int | None,
    expected_den: int | None,
    expected_amt: float | None,
) -> None:
    res = extract_transactions(utterance, known_customers=["Ram", "Sita"])
    assert len(res.transactions) == 1
    tx = res.transactions[0]
    assert tx.transaction_type == expected_type
    assert tx.amount_type == expected_amount_type
    assert tx.numerator == expected_num
    assert tx.denominator == expected_den
    assert tx.amount == expected_amt
