"""Automated tests for Billing/GST, Suppliers, Cashbook, 6-Language Reminders, and Analytics."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import api as api_module  # noqa: E402
from billing_service import calculate_invoice_lines  # noqa: E402
from database import create_customer, init_db, save_confirmed_transactions  # noqa: E402


@pytest.fixture()
def biz_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    db_file = tmp_path / "biz_test.db"
    settings_file = tmp_path / "shop_settings.json"
    monkeypatch.setenv("VOICE_KHATA_DB", str(db_file))
    monkeypatch.setattr(api_module, "SETTINGS_PATH", settings_file)
    init_db(db_file)
    return TestClient(api_module.app)


def test_gst_calculations_inclusive_exclusive_cgst_sgst_igst_and_discounts() -> None:
    # Exclusive 18% Intra-state: 2 * 100 - 20 disc = 180 taxable; 18% = 32.40 (CGST 16.20 + SGST 16.20), total = 212.40
    lines_ex, tot_ex = calculate_invoice_lines(
        items=[
            {
                "item_name": "Soap",
                "quantity": 2,
                "unit_price_rupees": 100,
                "discount_rupees": 20,
                "gst_percent": 18,
            }
        ],
        is_gst_invoice=True,
        supply_type="INTRA_STATE",
        pricing_mode="EXCLUSIVE",
    )
    assert tot_ex["taxable_paise"] == 18000
    assert tot_ex["cgst_paise"] == 1620
    assert tot_ex["sgst_paise"] == 1620
    assert tot_ex["igst_paise"] == 0
    assert tot_ex["grand_total_paise"] == 21240

    # Inclusive 12% Inter-state: total 112.00 -> taxable = 100.00, IGST = 12.00
    lines_in, tot_in = calculate_invoice_lines(
        items=[
            {
                "item_name": "Ghee",
                "quantity": 1,
                "unit_price_rupees": 112,
                "gst_percent": 12,
            }
        ],
        is_gst_invoice=True,
        supply_type="INTER_STATE",
        pricing_mode="INCLUSIVE",
    )
    assert tot_in["taxable_paise"] == 10000
    assert tot_in["igst_paise"] == 1200
    assert tot_in["cgst_paise"] == 0
    assert tot_in["grand_total_paise"] == 11200
    assert lines_in[0]["line_total_paise"] == 11200


def test_billing_stock_integration_gst_guard_and_idempotency(
    biz_client: TestClient,
) -> None:
    # Create product with 10 pcs @ ₹80 purchase, ₹100 selling, 5% GST
    prod = biz_client.post(
        "/api/products",
        json={
            "name": "Sugar",
            "sku": "SUG-1",
            "unit": "kg",
            "purchase_price_rupees": 40,
            "selling_price_rupees": 50,
            "initial_stock": 10,
            "gst_percent": 5,
        },
    ).json()
    pid = prod["id"]

    # Shop is NOT GST-registered by default -> GST Sale must be rejected
    bad_gst = biz_client.post(
        "/api/invoices",
        json={
            "invoice_type": "SALE",
            "is_gst_invoice": True,
            "payment_method": "cash",
            "items": [{"product_id": pid, "item_name": "Sugar", "quantity": 2, "unit_price_rupees": 50, "gst_percent": 5}],
        },
    )
    assert bad_gst.status_code == 400

    # Enable GST registration in settings
    biz_client.put(
        "/api/settings",
        json={
            "shop_name": "Gupta Kirana",
            "gst_registered": True,
            "gstin": "21ABCDE1234F1Z5",
        },
    )

    # Create draft partial-paid GST sale invoice for customer Ramesh (total = 4*50 + 5% = 210, paid = 100)
    draft = biz_client.post(
        "/api/invoices",
        json={
            "invoice_type": "SALE",
            "invoice_date": "2026-12-01",
            "party_name": "Ramesh",
            "is_gst_invoice": True,
            "supply_type": "INTRA_STATE",
            "pricing_mode": "EXCLUSIVE",
            "paid_rupees": 100,
            "payment_method": "cash",
            "items": [{"product_id": pid, "item_name": "Sugar", "quantity": 4, "unit_price_rupees": 50, "gst_percent": 5}],
        },
    )
    assert draft.status_code == 201
    inv = draft.json()
    assert inv["invoice_number"] == "INV-20261201-001"
    assert inv["status"] == "DRAFT"
    assert inv["payment_status"] == "PARTIAL"
    assert inv["grand_total_paise"] == 21000

    # Confirm invoice twice -> second confirm is idempotent, no double stock deduction or double cashbook!
    c1 = biz_client.post(f"/api/invoices/{inv['id']}/confirm").json()
    c2 = biz_client.post(f"/api/invoices/{inv['id']}/confirm").json()
    assert c1["status"] == "CONFIRMED"
    assert c2["status"] == "CONFIRMED"

    # Stock decreased from 10 to 6 once
    prods = biz_client.get("/api/products").json()["products"]
    assert prods[0]["stock_qty"] == 6.0

    # Customer Ramesh outstanding = 210 - 100 = 110.00 (11000 paise)
    custs = biz_client.get("/api/customers").json()["customers"]
    assert len(custs) == 1
    assert custs[0]["outstanding_paise"] == 11000

    # Cashbook has exactly ₹100.00 IN (never unpaid ₹110 credit!)
    cb = biz_client.get("/api/cashbook/summary?date_from=2026-12-01&date_to=2026-12-01").json()
    assert cb["cash_received_paise"] == 10000

    # Sequential numbering continues cleanly to 002
    inv2 = biz_client.post(
        "/api/invoices",
        json={
            "invoice_type": "EXPENSE",
            "invoice_date": "2026-12-01",
            "party_name": "Electricity",
            "paid_rupees": 300,
            "payment_method": "upi",
            "confirm_immediately": True,
            "items": [{"item_name": "Shop Electricity", "quantity": 1, "unit_price_rupees": 300}],
        },
    ).json()
    assert inv2["invoice_number"] == "INV-20261201-002"

    # HTML & PDF exports work
    html_res = biz_client.get(f"/api/invoices/{inv['id']}/html")
    assert html_res.status_code == 200
    assert "INV-20261201-001" in html_res.text

    pdf_res = biz_client.get(f"/api/invoices/{inv['id']}/pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-1.4")


def test_suppliers_overpayment_cashbook_and_isolation(biz_client: TestClient) -> None:
    supp = biz_client.post(
        "/api/suppliers",
        json={
            "name": "Mahavir Traders",
            "phone": "9876543210",
            "opening_payable_rupees": 1000,
        },
    ).json()
    sid = supp["id"]
    assert supp["payable_paise"] == 100000

    # Record purchase of ₹500 -> payable = ₹1500
    biz_client.post(
        "/api/supplier-transactions",
        json={"supplier_id": sid, "type": "PURCHASE", "amount_rupees": 500, "payment_method": "credit"},
    )
    # Overpay ₹1800 in cash -> payable becomes 0, advance_paid becomes ₹300 (never negative payable!)
    pay = biz_client.post(
        "/api/supplier-transactions",
        json={"supplier_id": sid, "type": "PAYMENT", "amount_rupees": 1800, "payment_method": "cash"},
    ).json()
    assert pay["resulting_payable_paise"] == 0
    assert pay["resulting_advance_paise"] == 30000

    # Cashbook reflects ₹1800 OUT
    cb_entries = biz_client.get("/api/cashbook/entries").json()["entries"]
    assert any(e["entry_type"] == "OUT" and e["amount_paise"] == 180000 for e in cb_entries)

    # Workspace isolation
    assert biz_client.get("/api/suppliers", headers={"X-Shop-Id": "other"}).json()["suppliers"] == []


def test_cashbook_opening_closing_duplicate_and_voice_payment_sync(
    biz_client: TestClient,
) -> None:
    # Day 1 opening cash IN 500
    biz_client.post(
        "/api/cashbook/entries",
        json={
            "entry_type": "IN",
            "payment_method": "cash",
            "amount_rupees": 500,
            "entry_date": "2026-11-30",
            "description": "Opening float",
            "reference_id": "open-float-1",
        },
    )
    # Duplicate reference_id rejected
    dup = biz_client.post(
        "/api/cashbook/entries",
        json={
            "entry_type": "IN",
            "payment_method": "cash",
            "amount_rupees": 500,
            "entry_date": "2026-11-30",
            "reference_id": "open-float-1",
        },
    )
    assert dup.status_code == 400

    # Day 2 cash IN 200 & OUT 80 -> opening=500, in=200, out=80, closing=620
    biz_client.post(
        "/api/cashbook/entries",
        json={"entry_type": "IN", "payment_method": "cash", "amount_rupees": 200, "entry_date": "2026-12-01"},
    )
    biz_client.post(
        "/api/cashbook/entries",
        json={"entry_type": "OUT", "payment_method": "cash", "amount_rupees": 80, "entry_date": "2026-12-01"},
    )
    summary = biz_client.get("/api/cashbook/summary?date_from=2026-12-01&date_to=2026-12-01").json()
    assert summary["opening_cash_paise"] == 50000
    assert summary["cash_received_paise"] == 20000
    assert summary["cash_paid_paise"] == 8000
    assert summary["expected_closing_cash_paise"] == 62000

    # Credit sale via ledger does NOT post to cashbook, whereas payment DOES
    dbp = api_module._db_path()
    save_confirmed_transactions(
        items=[{"customer_name": "Mohan", "type": "CREDIT_PURCHASE", "amount_paise": 40000}],
        batch_id="cb-credit-1",
        db_path=dbp,
    )
    all_cb = biz_client.get("/api/cashbook/entries").json()["entries"]
    assert not any("Mohan" in e["description"] for e in all_cb)

    save_confirmed_transactions(
        items=[{"customer_name": "Mohan", "type": "PAYMENT", "amount_paise": 15000}],
        batch_id="cb-pay-1",
        db_path=dbp,
    )
    all_cb2 = biz_client.get("/api/cashbook/entries").json()["entries"]
    assert any("Mohan" in e["description"] and e["amount_paise"] == 15000 for e in all_cb2)


def test_six_language_reminders_and_analytics_profit(biz_client: TestClient) -> None:
    dbp = api_module._db_path()
    c = create_customer("Sita", db_path=dbp)
    save_confirmed_transactions(
        items=[{"customer_name": "Sita", "type": "CREDIT_PURCHASE", "amount_paise": 75000}],
        batch_id="rem-seed-1",
        db_path=dbp,
    )
    for lang in ("English", "Hindi", "Bengali", "Odia", "Tamil", "Telugu"):
        res = biz_client.get(f"/api/reminders/preview?customer_id={c['id']}&language={lang}")
        assert res.status_code == 200
        body = res.json()
        assert "₹750.00" in body["reminder_text"]
        assert body["whatsapp_url"].startswith("https://wa.me/")

    log = biz_client.post(
        "/api/reminders/log",
        json={
            "customer_id": c["id"],
            "language": "Odia",
            "message_text": "Test reminder",
            "status": "MARKED_REMINDED",
        },
    )
    assert log.status_code == 201
    assert len(biz_client.get("/api/reminders/history").json()["history"]) == 1

    # Analytics gross profit calculation
    prod = biz_client.post(
        "/api/products",
        json={
            "name": "Tea Pack",
            "purchase_price_rupees": 70,
            "selling_price_rupees": 100,
            "initial_stock": 10,
        },
    ).json()
    biz_client.post(
        "/api/invoices",
        json={
            "invoice_type": "SALE",
            "payment_method": "cash",
            "confirm_immediately": True,
            "items": [{"product_id": prod["id"], "item_name": "Tea Pack", "quantity": 2, "unit_price_rupees": 100}],
        },
    )
    an = biz_client.get("/api/analytics?preset=today").json()
    assert an["profit"]["has_sufficient_cost_data"] is True
    # Sales revenue includes 750 (Sita credit) + 200 (Tea Pack) = 950; COGS = 2*70 = 140; Gross profit = 810
    assert an["profit"]["cogs_paise"] == 14000
    assert an["profit"]["gross_profit_paise"] == 81000
