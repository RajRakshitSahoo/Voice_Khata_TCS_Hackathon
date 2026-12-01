"""Tests for Customer Identity Resolution, Hindi/Hinglish Transliteration, and Alias Management."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import api as api_module  # noqa: E402
from customer_identity import (  # noqa: E402
    build_name_signature,
    clean_display_name,
    normalize_for_matching,
    resolve_customer_from_records,
)
from database import (  # noqa: E402
    AliasConflictError,
    CustomerAlreadyExistsError,
    add_customer_alias,
    create_customer,
    delete_customer_alias,
    find_potential_duplicate_customers,
    get_customer_summary,
    init_db,
    list_customer_aliases,
    list_customer_summaries,
    list_transactions,
    merge_duplicate_customers,
    resolve_customer_identity,
    save_confirmed_transactions,
)
from ledger import validate_pending_transactions  # noqa: E402


@pytest.fixture()
def id_db(tmp_path: Path) -> Path:
    db_file = tmp_path / "identity_test.db"
    init_db(db_file)
    return db_file


@pytest.fixture()
def id_api_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    db_file = tmp_path / "identity_api.db"
    settings_file = tmp_path / "shop_settings.json"
    monkeypatch.setenv("VOICE_KHATA_DB", str(db_file))
    monkeypatch.setattr(api_module, "SETTINGS_PATH", settings_file)
    init_db(db_file)
    return TestClient(api_module.app)


@pytest.mark.parametrize(
    ("existing_name", "incoming_name"),
    [
        ("Ramesh", "रमेश"),
        ("रमेश", "Ramesh"),
        ("Suresh", "सुरेश"),
        ("सुरेश", "Suresh"),
        ("Mohan", "मोहन"),
        ("मोहन", "Mohan"),
        ("Ramesh", "रमेश जी"),
        ("Ramesh ji", "रमेश जी"),
        ("रमेश जी", "Ramesh"),
        ("Ramesh", "Shri Ramesh ji."),
    ],
)
def test_high_confidence_hindi_hinglish_and_honorific_matching(
    id_db: Path, existing_name: str, incoming_name: str
) -> None:
    created = create_customer(existing_name, db_path=id_db)
    res = resolve_customer_identity(incoming_name, db_path=id_db)
    assert res["confidence"] == "HIGH"
    assert res["matched_customer"] is not None
    assert int(res["matched_customer"]["id"]) == int(created["id"])
    # Original display name must never be replaced by lossy normalization
    assert clean_display_name(existing_name) == created["name"]
    assert res["extracted_name"] == clean_display_name(incoming_name)


def test_confirmed_aliases_and_manual_management(id_db: Path) -> None:
    ramesh = create_customer("Ramesh", db_path=id_db)
    cid = int(ramesh["id"])

    al1 = add_customer_alias(cid, "रमेश", source="manual", db_path=id_db)
    al2 = add_customer_alias(cid, "Ramesh Bhaiya", source="manual", db_path=id_db)
    assert al1["normalized_alias"] == normalize_for_matching("रमेश")
    assert al2["normalized_alias"] == "ramesh bhaiya"

    aliases = list_customer_aliases(cid, db_path=id_db)
    assert len(aliases) == 2

    # Confirmed alias resolves cleanly with HIGH confidence
    res = resolve_customer_identity("Ramesh Bhaiya", db_path=id_db)
    assert res["confidence"] == "HIGH"
    assert res["status"] == "alias_match"
    assert int(res["matched_customer"]["id"]) == cid

    # Alias search finds customer in summary list
    found = list_customer_summaries(search_query="Bhaiya", db_path=id_db)
    assert len(found) == 1
    assert int(found[0]["id"]) == cid

    # Removing alias stops custom non-transliteration alias match
    assert delete_customer_alias(int(al2["id"]), db_path=id_db) is True
    assert len(list_customer_aliases(cid, db_path=id_db)) == 1


@pytest.mark.parametrize(
    ("existing_name", "distinct_name"),
    [
        ("Ramesh", "Rakesh"),
        ("Ramesh", "Mahesh"),
        ("Ramesh", "Suresh"),
        ("Mohan", "Sohan"),
        ("Anil", "Sunil"),
        ("Sita", "Gita"),
        ("Ram", "Shyam"),
        ("Komal", "Kamal"),
    ],
)
def test_genuinely_different_similar_names_remain_distinct(
    id_db: Path, existing_name: str, distinct_name: str
) -> None:
    c1 = create_customer(existing_name, db_path=id_db)
    res = resolve_customer_identity(distinct_name, db_path=id_db)
    assert res["confidence"] == "LOW"
    assert res["status"] == "new_customer"
    assert res["matched_customer"] is None

    c2 = create_customer(distinct_name, db_path=id_db)
    assert int(c2["id"]) != int(c1["id"])


def test_ambiguous_transliteration_triggers_medium_confidence(id_db: Path) -> None:
    vinod = create_customer("Binod", db_path=id_db)
    res = resolve_customer_identity("विनोद", db_path=id_db)
    assert res["confidence"] == "MEDIUM"
    assert res["status"] == "needs_confirmation"
    assert any(int(c["id"]) == int(vinod["id"]) for c in res["candidates"])

    # Validation must block auto-saving MEDIUM confidence until shopkeeper confirms or creates new
    rep_blocked = validate_pending_transactions(
        rows=[
            {
                "include": True,
                "customer_name": "विनोद",
                "type": "CREDIT_PURCHASE",
                "amount_rupees": 250,
            }
        ],
        db_path=id_db,
    )
    assert rep_blocked.is_ready_to_save is False
    assert len(rep_blocked.identity_matches) == 1
    assert rep_blocked.identity_matches[0]["confidence"] == "MEDIUM"
    assert rep_blocked.identity_matches[0]["needs_confirmation"] is True

    # Confirming the suggested customer unblocks and preserves alias cleanly
    rep_confirmed = validate_pending_transactions(
        rows=[
            {
                "include": True,
                "customer_name": "Binod",
                "extracted_name": "विनोद",
                "selected_customer_id": int(vinod["id"]),
                "identity_decision": "use_existing",
                "type": "CREDIT_PURCHASE",
                "amount_rupees": 250,
            }
        ],
        db_path=id_db,
    )
    assert rep_confirmed.is_ready_to_save is True
    assert rep_confirmed.valid_items[0]["customer_id"] == int(vinod["id"])

    # Or explicitly choosing create_new lets shopkeeper keep विनोद as a separate customer
    rep_new = validate_pending_transactions(
        rows=[
            {
                "include": True,
                "customer_name": "विनोद",
                "extracted_name": "विनोद",
                "identity_decision": "create_new",
                "type": "CREDIT_PURCHASE",
                "amount_rupees": 250,
            }
        ],
        db_path=id_db,
    )
    assert rep_new.is_ready_to_save is True
    assert "विनोद" in rep_new.new_customers


def test_duplicate_alias_assignment_prevented_and_explicit_reassign_works(
    id_db: Path,
) -> None:
    c1 = create_customer("Ramesh", db_path=id_db)
    c2 = create_customer("Suresh", db_path=id_db)

    add_customer_alias(int(c1["id"]), "Chacha", source="manual", db_path=id_db)

    # Assigning same normalized alias (even with punctuation/casing) to c2 must raise AliasConflictError
    with pytest.raises(AliasConflictError):
        add_customer_alias(int(c2["id"]), "  chacha! ", source="manual", db_path=id_db)

    # Cannot steal another customer's primary name as an alias without merging
    with pytest.raises(AliasConflictError):
        add_customer_alias(int(c1["id"]), "Suresh", source="manual", db_path=id_db)

    # Explicit reassign=True resolves conflict cleanly
    reassigned = add_customer_alias(
        int(c2["id"]), "Chacha", source="manual", reassign=True, db_path=id_db
    )
    assert int(reassigned["customer_id"]) == int(c2["id"])
    assert len(list_customer_aliases(int(c1["id"]), db_path=id_db)) == 0
    assert len(list_customer_aliases(int(c2["id"]), db_path=id_db)) == 1

    # Also test manual create_customer prevents accidental duplicate across scripts
    with pytest.raises(CustomerAlreadyExistsError):
        create_customer("रमेश", db_path=id_db)


def test_legacy_migration_preserves_duplicates_balances_and_supports_manual_merge(
    tmp_path: Path,
) -> None:
    legacy_db = tmp_path / "legacy_dup.db"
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
            type TEXT NOT NULL,
            amount_paise INTEGER NOT NULL,
            source_transcript TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            batch_id TEXT NOT NULL
        );
        INSERT INTO customers (id, name, created_at) VALUES (5, 'सोहन', '2026-10-01 10:00:00');
        INSERT INTO customers (id, name, created_at) VALUES (7, 'Sohan', '2026-10-02 10:00:00');
        INSERT INTO transactions (id, customer_id, type, amount_paise, source_transcript, created_at, batch_id)
            VALUES (1, 5, 'credit', 500000, 'सोहन ने 5000 उधार लिए', '2026-10-01 10:00:00', 'b1');
        INSERT INTO transactions (id, customer_id, type, amount_paise, source_transcript, created_at, batch_id)
            VALUES (2, 7, 'payment', 40000, 'Sohan paid 400', '2026-10-02 10:00:00', 'b2');
        """
    )
    conn.commit()
    conn.close()

    # Running init_db must safely migrate without auto-merging or altering balances/amounts/IDs
    init_db(legacy_db)

    s5 = get_customer_summary(5, db_path=legacy_db)
    s7 = get_customer_summary(7, db_path=legacy_db)
    assert s5["name"] == "सोहन"
    assert s5["outstanding_paise"] == 500000
    assert s5["advance_paise"] == 0
    assert s7["name"] == "Sohan"
    assert s7["outstanding_paise"] == 0
    assert s7["advance_paise"] == 40000

    # Duplicate detector flags (सोहन, Sohan) for manual review
    dup_groups = find_potential_duplicate_customers(db_path=legacy_db)
    assert len(dup_groups) == 1
    assert {int(c["id"]) for c in dup_groups[0]["customers"]} == {5, 7}

    # Shopkeeper manually merges 5 ('सोहन') into primary 7 ('Sohan')
    merged = merge_duplicate_customers(
        source_customer_id=5, target_customer_id=7, db_path=legacy_db
    )
    assert merged["target_customer_id"] == 7
    assert merged["target_customer_name"] == "Sohan"
    assert merged["moved_transactions"] == 1
    # 5000 due + 400 paid = 4600.00 (460000 paise) outstanding
    assert merged["outstanding_paise"] == 460000
    assert merged["advance_paise"] == 0

    # Primary customer ID preserved, secondary stored as alias, historical tx amounts untouched
    txs = list_transactions(customer_id=7, db_path=legacy_db)
    assert len(txs) == 2
    assert sorted(t["amount_paise"] for t in txs) == [40000, 500000]
    aliases = list_customer_aliases(customer_id=7, db_path=legacy_db)
    assert any(a["alias_name"] == "सोहन" and a["source"] == "merge" for a in aliases)


def test_voice_extract_validate_and_fractional_payment_identity_workflow(
    id_api_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Seed existing customer "Ramesh" with ₹1000 outstanding
    dbp = api_module._db_path()
    ramesh = create_customer("Ramesh", db_path=dbp)
    save_confirmed_transactions(
        items=[
            {
                "customer_name": "Ramesh",
                "type": "CREDIT_PURCHASE",
                "amount_paise": 100000,
                "source_transcript": "Ramesh took goods worth 1000",
            }
        ],
        batch_id="seed-ramesh-1000",
        db_path=dbp,
    )

    def fake_extract(**kwargs):
        return SimpleNamespace(
            original_transcript="रमेश ने आधे पैसे दे दिए।",
            detected_language="Hindi",
            global_uncertainty="",
            transactions=[
                SimpleNamespace(
                    model_dump=lambda: {
                        "customer_name": "रमेश",
                        "transaction_type": "FRACTIONAL_PAYMENT",
                        "amount": None,
                        "amount_type": "FRACTION",
                        "numerator": 1,
                        "denominator": 2,
                        "fraction_base": "CURRENT_OUTSTANDING",
                        "description": "Half payment",
                        "source_segment": "रमेश ने आधे पैसे दे दिए।",
                        "is_uncertain": False,
                        "uncertainty_reason": "",
                        "missing_fields": [],
                    }
                )
            ],
        )

    monkeypatch.setattr(api_module, "extract_transactions", fake_extract)

    ext = id_api_client.post(
        "/api/voice/extract",
        json={"transcript": "रमेश ने आधे पैसे दे दिए।"},
    )
    assert ext.status_code == 200
    body = ext.json()
    tx_item = body["transactions"][0]
    id_res = tx_item["identity_resolution"]
    assert id_res["confidence"] == "HIGH"
    assert id_res["matched_customer"]["id"] == int(ramesh["id"])
    assert id_res["matched_customer"]["name"] == "Ramesh"

    # Validate before confirm calculates 1/2 of Ramesh's existing ₹1000 outstanding = ₹500
    val = id_api_client.post(
        "/api/transactions/validate",
        json={
            "source_transcript": body["original_transcript"],
            "rows": [
                {
                    "include": True,
                    "customer_name": "रमेश",
                    "extracted_name": "रमेश",
                    "type": "FRACTIONAL_PAYMENT",
                    "amount_type": "FRACTION",
                    "numerator": 1,
                    "denominator": 2,
                    "fraction_base": "CURRENT_OUTSTANDING",
                    "description": "Half payment",
                    "is_uncertain": False,
                    "reviewed_by_user": True,
                }
            ],
        },
    )
    assert val.status_code == 200
    val_json = val.json()
    assert val_json["is_ready_to_save"] is True
    assert val_json["new_customers"] == []
    assert val_json["previews"][0]["customer_name"] == "Ramesh"
    assert val_json["previews"][0]["extracted_name"] == "रमेश"
    assert val_json["previews"][0]["amount_paise"] == 50000
    assert val_json["previews"][0]["new_outstanding_formatted"] == "₹500.00"

    # Confirm & save resolves to existing Ramesh, stores alias 'रमेश', and does NOT create duplicate customer
    conf = id_api_client.post(
        "/api/transactions/confirm",
        json={
            "batch_id": body["batch_id"],
            "source_transcript": body["original_transcript"],
            "allow_duplicate": False,
            "rows": [
                {
                    "include": True,
                    "customer_name": "रमेश",
                    "extracted_name": "रमेश",
                    "type": "FRACTIONAL_PAYMENT",
                    "amount_type": "FRACTION",
                    "numerator": 1,
                    "denominator": 2,
                    "fraction_base": "CURRENT_OUTSTANDING",
                    "description": "Half payment",
                    "is_uncertain": False,
                    "reviewed_by_user": True,
                }
            ],
        },
    )
    assert conf.status_code == 200
    conf_json = conf.json()
    assert conf_json["created_customers"] == []
    assert conf_json["saved_transactions"][0]["customer_id"] == int(ramesh["id"])
    assert conf_json["saved_transactions"][0]["customer_name"] == "Ramesh"
    assert conf_json["saved_transactions"][0]["extracted_customer_name"] == "रमेश"

    customers_after = id_api_client.get("/api/customers").json()["customers"]
    assert len(customers_after) == 1
    assert customers_after[0]["outstanding_paise"] == 50000
    assert any(a["alias_name"] == "रमेश" for a in customers_after[0]["aliases"])

    # API alias & duplicate management endpoints
    add_dup_alias = id_api_client.post(
        f"/api/customers/{ramesh['id']}/aliases",
        json={"alias_name": "Ramesh ji"},
    )
    assert add_dup_alias.status_code == 201
    list_aliases = id_api_client.get(f"/api/customers/{ramesh['id']}/aliases").json()["aliases"]
    assert len(list_aliases) == 2

    dups_endpoint = id_api_client.get("/api/customers/duplicates")
    assert dups_endpoint.status_code == 200
    assert dups_endpoint.json()["duplicates"] == []
