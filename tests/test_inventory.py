"""Automated tests for Module 1: Inventory Management."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import api as api_module  # noqa: E402
from database import init_db  # noqa: E402
from inventory_service import (  # noqa: E402
    InsufficientStockError,
    InventoryError,
    create_product,
    delete_product,
    get_inventory_dashboard,
    list_product_movements,
    list_products,
    record_stock_movement,
)


@pytest.fixture()
def inv_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    db_file = tmp_path / "inv_test.db"
    settings_file = tmp_path / "shop_settings.json"
    monkeypatch.setenv("VOICE_KHATA_DB", str(db_file))
    monkeypatch.setattr(api_module, "SETTINGS_PATH", settings_file)
    init_db(db_file)
    return TestClient(api_module.app)


def test_product_creation_stock_in_out_and_valuation(inv_client: TestClient) -> None:
    res = inv_client.post(
        "/api/products",
        json={
            "name": "Basmati Rice",
            "sku": "RICE-5KG",
            "category": "Grains",
            "unit": "kg",
            "purchase_price_rupees": 60,
            "selling_price_rupees": 80,
            "initial_stock": 20,
            "low_stock_threshold": 5,
            "gst_percent": 5,
        },
    )
    assert res.status_code == 201
    prod = res.json()
    pid = prod["id"]
    assert prod["stock_qty"] == 20.0
    assert prod["purchase_value_paise"] == 120000  # 20 * 60 = 1200.00
    assert prod["selling_value_paise"] == 160000   # 20 * 80 = 1600.00

    # Stock IN 5.5 kg
    in_res = inv_client.post(
        f"/api/products/{pid}/stock",
        json={"movement_type": "STOCK_IN", "quantity": 5.5, "note": "New bag"},
    )
    assert in_res.status_code == 200
    assert in_res.json()["product"]["stock_qty"] == 25.5

    # Stock OUT 22 kg -> leaves 3.5 kg (triggers low_stock since threshold=5)
    out_res = inv_client.post(
        f"/api/products/{pid}/stock",
        json={"movement_type": "STOCK_OUT", "quantity": 22, "note": "Counter sale"},
    )
    assert out_res.status_code == 200
    updated = out_res.json()["product"]
    assert updated["stock_qty"] == 3.5
    assert updated["is_low_stock"] is True
    assert updated["is_out_of_stock"] is False

    # Insufficient stock prevention (requesting 10 kg when only 3.5 kg available)
    bad_out = inv_client.post(
        f"/api/products/{pid}/stock",
        json={"movement_type": "STOCK_OUT", "quantity": 10, "note": "Too much"},
    )
    assert bad_out.status_code == 422

    # Dashboard & filter check
    dash = inv_client.get("/api/inventory/dashboard").json()
    assert dash["total_products"] == 1
    assert dash["low_stock_count"] == 1
    assert dash["out_of_stock_count"] == 0

    low_list = inv_client.get("/api/products?stock_filter=low").json()["products"]
    assert len(low_list) == 1

    # Workspace isolation: another shop_id sees 0 products
    other_shop = inv_client.get(
        "/api/products", headers={"X-Shop-Id": "shop-b"}
    ).json()["products"]
    assert other_shop == []


def test_delete_safeguard_and_out_of_stock_adjustment(tmp_path: Path) -> None:
    dbp = tmp_path / "del.db"
    init_db(dbp)
    p = create_product(
        name="Mustard Oil",
        unit="litre",
        purchase_price_rupees=140,
        selling_price_rupees=165,
        initial_stock=3,
        low_stock_threshold=2,
        db_path=dbp,
    )
    # Cannot delete with positive stock
    with pytest.raises(InventoryError):
        delete_product(p["id"], db_path=dbp)

    # Adjust stock to 0 -> out of stock
    record_stock_movement(p["id"], "ADJUSTMENT", 0, note="Empty", db_path=dbp)
    dash = get_inventory_dashboard(db_path=dbp)
    assert dash["out_of_stock_count"] == 1

    # Deleting now archives safely while keeping movement audit
    del_res = delete_product(p["id"], db_path=dbp)
    assert del_res["deleted"] is True
    assert del_res["archived"] is True
    assert list_products(db_path=dbp) == []
    assert len(list_product_movements(product_id=p["id"], db_path=dbp)) == 2
