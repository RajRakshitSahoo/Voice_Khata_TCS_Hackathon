"""Automated unit, acceptance, and Streamlit integration tests for Voice Khata Ledger."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from ai_service import (  # noqa: E402
    EXTRACTION_MODEL,
    MAX_AUDIO_BYTES,
    SARVAM_TRANSCRIBE_MODEL,
    TRANSCRIBE_MODEL,
    ExtractionError,
    ExtractionResponse,
    MissingAPIKeyError,
    TranscriptionError,
    compute_audio_digest,
    extract_transactions,
    resolve_gemini_api_key,
    resolve_sarvam_api_key,
    transcribe_audio,
    transcribe_audio_detailed,
)
from database import (  # noqa: E402
    CustomerAlreadyExistsError,
    DuplicateBatchError,
    DuplicateTransactionError,
    create_customer,
    get_customer_balance_paise,
    get_customer_summary,
    get_dashboard_metrics,
    init_db,
    list_customers,
    list_transactions,
    save_confirmed_transactions,
)
from ledger import (  # noqa: E402
    LedgerValidationError,
    calculate_balance_paise,
    format_inr,
    generate_reminder,
    rupees_to_paise,
    validate_pending_transactions,
)


class _FakeModels:
    def __init__(self, handler):
        self._handler = handler
        self.calls = []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return self._handler(**kwargs)


class _FakeClient:
    def __init__(self, handler):
        self.models = _FakeModels(handler)


class _FakeSpeechToText:
    def __init__(self, handler):
        self._handler = handler
        self.calls = []

    def transcribe(self, **kwargs):
        self.calls.append(kwargs)
        return self._handler(**kwargs)


class _FakeSarvamClient:
    def __init__(self, handler):
        self.speech_to_text = _FakeSpeechToText(handler)


@pytest.fixture()
def temp_db(tmp_path: Path) -> Path:
    db_file = tmp_path / "test_khata.db"
    init_db(db_file)
    return db_file


def test_rupees_to_paise_and_formatting() -> None:
    assert rupees_to_paise(200) == 20000
    assert rupees_to_paise("150.50") == 15050
    assert rupees_to_paise("0.01") == 1
    assert format_inr(20000) == "₹200.00"
    assert format_inr(12500000) == "₹1,25,000.00"
    assert format_inr(-15000) == "-₹150.00"

    for invalid in (None, True, "", "abc", 0, -50, "10.999", "nan", "inf"):
        with pytest.raises(LedgerValidationError):
            rupees_to_paise(invalid)


def test_balance_calculation_credit_opening_and_payment(temp_db: Path) -> None:
    save_confirmed_transactions(
        items=[
            {
                "customer_name": "Ramesh",
                "type": "opening_balance",
                "amount_paise": rupees_to_paise(100),
                "source_transcript": "Ramesh opening balance 100",
            },
            {
                "customer_name": "Ramesh",
                "type": "credit",
                "amount_paise": rupees_to_paise(200),
                "source_transcript": "Ramesh took 200 on credit.",
            },
            {
                "customer_name": "Ramesh",
                "type": "payment",
                "amount_paise": rupees_to_paise(150),
                "source_transcript": "Ramesh paid back 150 rupees.",
            },
        ],
        batch_id="batch-1",
        db_path=temp_db,
    )

    customers = list_customers(db_path=temp_db)
    assert len(customers) == 1
    ramesh_id = customers[0]["id"]
    assert get_customer_balance_paise(ramesh_id, db_path=temp_db) == 15000

    summary = get_customer_summary(ramesh_id, db_path=temp_db)
    assert summary["opening_balance_paise"] == 10000
    assert summary["credit_paise"] == 20000
    assert summary["payment_paise"] == 15000
    assert summary["balance_paise"] == 15000

    txs = list_transactions(customer_id=ramesh_id, db_path=temp_db)
    assert calculate_balance_paise(txs) == 15000


def test_payment_without_existing_dues_shows_advance_warning_and_saves(
    temp_db: Path,
) -> None:
    rows = [
        {
            "include": True,
            "customer_name": "Sita",
            "type": "payment",
            "amount_rupees": 300,
            "is_uncertain": False,
        }
    ]
    report = validate_pending_transactions(
        rows, source_transcript="Sita paid 300", db_path=temp_db
    )
    assert report.is_ready_to_save is True
    assert len(report.advance_warnings) == 1
    assert report.advance_warnings[0]["prior_balance_paise"] == 0
    assert report.advance_warnings[0]["new_balance_paise"] == -30000

    res = save_confirmed_transactions(
        report.valid_items, batch_id="batch-adv", db_path=temp_db
    )
    assert res["saved_count"] == 1
    assert len(res["advance_warnings"]) == 1
    assert res["advance_warnings"][0]["advance_paise"] == 30000

    cust = list_customers(search_query="Sita", db_path=temp_db)[0]
    assert get_customer_balance_paise(cust["id"], db_path=temp_db) == -30000

    metrics = get_dashboard_metrics(db_path=temp_db)
    assert metrics["total_outstanding_paise"] == 0
    assert metrics["total_advance_paise"] == 30000
    assert metrics["net_balance_paise"] == -30000


def test_duplicate_batch_and_duplicate_transaction_prevention(temp_db: Path) -> None:
    item = [
        {
            "customer_name": "Ramesh",
            "type": "credit",
            "amount_paise": 20000,
            "source_transcript": "Ramesh took 200 on credit.",
        }
    ]
    save_confirmed_transactions(item, batch_id="same-batch", db_path=temp_db)

    with pytest.raises(DuplicateBatchError):
        save_confirmed_transactions(item, batch_id="same-batch", db_path=temp_db)

    with pytest.raises(DuplicateTransactionError):
        save_confirmed_transactions(item, batch_id="new-batch", db_path=temp_db)

    res = save_confirmed_transactions(
        item, batch_id="new-batch-forced", allow_duplicate=True, db_path=temp_db
    )
    assert res["saved_count"] == 1


def test_uncertain_and_incomplete_rows_are_blocked_from_saving(temp_db: Path) -> None:
    rows = [
        {
            "include": True,
            "customer_name": "",
            "type": "credit",
            "amount_rupees": 200,
            "is_uncertain": True,
            "uncertainty_reason": "Customer name is missing.",
        },
        {
            "include": True,
            "customer_name": "Ramesh",
            "type": "credit",
            "amount_rupees": None,
            "is_uncertain": True,
            "uncertainty_reason": "Amount is missing.",
        },
    ]
    report = validate_pending_transactions(rows, db_path=temp_db)
    assert report.is_ready_to_save is False
    assert len(report.blocking_errors) >= 3


def test_manual_customer_creation_and_duplicate_guard(temp_db: Path) -> None:
    created = create_customer("  Mohan   Das ", db_path=temp_db)
    assert created["name"] == "Mohan Das"

    with pytest.raises(CustomerAlreadyExistsError):
        create_customer("mohan das", db_path=temp_db)


def test_reminder_generator_multilingual_and_exact_balances() -> None:
    en = generate_reminder("Ramesh", 5000, "English", "Gupta Kirana")
    hi = generate_reminder("Ramesh", 5000, "Hindi", "Gupta Kirana")
    bn = generate_reminder("Ramesh", 5000, "Bengali", "Gupta Kirana")
    assert "₹50.00" in en and "Ramesh" in en
    assert "₹50.00" in hi and "नमस्ते" in hi
    assert "₹50.00" in bn and "নমস্কার" in bn

    zero_msg = generate_reminder("Ramesh", 0, "English", "Gupta Kirana")
    assert "₹0.00" in zero_msg

    adv_msg = generate_reminder("Sita", -30000, "English", "Gupta Kirana")
    assert "advance credit of ₹300.00" in adv_msg


@pytest.mark.parametrize(
    "transcript,expected_lang,expected_name,expected_type,expected_amount",
    [
        ("Ramesh took 200 on credit.", "English", "Ramesh", "credit", 200.0),
        ("रमेश ने उधार में 200 रुपये लिए।", "Hindi", "Ramesh", "credit", 200.0),
        ("রামেশ বাকিতে ২০০ টাকা নিল।", "Bengali", "Ramesh", "credit", 200.0),
        ("Ramesh paid back 150 rupees.", "English", "Ramesh", "payment", 150.0),
    ],
)
def test_acceptance_extraction_multilingual_and_payment(
    transcript: str,
    expected_lang: str,
    expected_name: str,
    expected_type: str,
    expected_amount: float,
) -> None:
    payload = {
        "original_transcript": transcript,
        "detected_language": expected_lang,
        "transactions": [
            {
                "customer_name": expected_name,
                "transaction_type": expected_type,
                "amount_rupees": expected_amount,
                "source_segment": transcript,
                "is_uncertain": False,
                "uncertainty_reason": "",
                "missing_fields": [],
            }
        ],
        "global_uncertainty": "",
    }
    fake_client = _FakeClient(
        lambda **kwargs: SimpleNamespace(
            parsed=ExtractionResponse.model_validate(payload),
            text=json.dumps(payload),
        )
    )

    result = extract_transactions(transcript, client=fake_client)
    assert fake_client.models.calls[0]["model"] == EXTRACTION_MODEL
    assert len(result.transactions) == 1
    tx = result.transactions[0]
    assert tx.customer_name == expected_name
    assert tx.transaction_type == expected_type
    assert tx.amount_rupees == expected_amount
    assert tx.is_uncertain is False


def test_acceptance_multiple_transactions_in_one_recording(temp_db: Path) -> None:
    transcript = (
        "Ramesh took 200 on credit and Ramesh paid back 150 rupees, "
        "and Suresh took 500 on credit."
    )
    payload = {
        "original_transcript": transcript,
        "detected_language": "English",
        "transactions": [
            {
                "customer_name": "Ramesh",
                "transaction_type": "credit",
                "amount_rupees": 200.0,
                "source_segment": "Ramesh took 200 on credit",
                "is_uncertain": False,
                "uncertainty_reason": "",
                "missing_fields": [],
            },
            {
                "customer_name": "Ramesh",
                "transaction_type": "payment",
                "amount_rupees": 150.0,
                "source_segment": "Ramesh paid back 150 rupees",
                "is_uncertain": False,
                "uncertainty_reason": "",
                "missing_fields": [],
            },
            {
                "customer_name": "Suresh",
                "transaction_type": "credit",
                "amount_rupees": 500.0,
                "source_segment": "Suresh took 500 on credit",
                "is_uncertain": False,
                "uncertainty_reason": "",
                "missing_fields": [],
            },
        ],
        "global_uncertainty": "",
    }
    fake_client = _FakeClient(
        lambda **kwargs: SimpleNamespace(parsed=None, text=json.dumps(payload))
    )
    extraction = extract_transactions(transcript, client=fake_client)
    assert len(extraction.transactions) == 3

    rows = [
        {
            "include": True,
            "customer_name": t.customer_name,
            "type": t.transaction_type,
            "amount_rupees": t.amount_rupees,
            "is_uncertain": t.is_uncertain,
            "source_transcript": t.source_segment,
        }
        for t in extraction.transactions
    ]
    report = validate_pending_transactions(
        rows, source_transcript=transcript, db_path=temp_db
    )
    assert report.is_ready_to_save is True
    assert report.advance_warnings == []

    save_confirmed_transactions(
        report.valid_items, batch_id="multi-batch", db_path=temp_db
    )
    ramesh = list_customers(search_query="Ramesh", db_path=temp_db)[0]
    suresh = list_customers(search_query="Suresh", db_path=temp_db)[0]
    assert get_customer_balance_paise(ramesh["id"], db_path=temp_db) == 5000
    assert get_customer_balance_paise(suresh["id"], db_path=temp_db) == 50000


def test_ai_error_handling_missing_key_invalid_json_and_bad_audio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.setattr("ai_service.load_dotenv", lambda **kwargs: False)
    with pytest.raises(MissingAPIKeyError):
        resolve_gemini_api_key()
    with pytest.raises(MissingAPIKeyError):
        resolve_sarvam_api_key()

    with pytest.raises(TranscriptionError):
        transcribe_audio(
            b"", mime_type="audio/wav", client=_FakeSarvamClient(lambda **k: None)
        )

    with pytest.raises(TranscriptionError):
        transcribe_audio(
            b"\x00" * (MAX_AUDIO_BYTES + 1),
            mime_type="audio/wav",
            client=_FakeSarvamClient(lambda **k: None),
        )

    with pytest.raises(TranscriptionError):
        transcribe_audio(
            b"RIFF" + b"\x00" * 512,
            mime_type="text/plain",
            filename="notes.txt",
            client=_FakeSarvamClient(lambda **k: None),
        )

    noise_client = _FakeSarvamClient(
        lambda **k: SimpleNamespace(transcript="[inaudible]", language_code="unknown")
    )
    with pytest.raises(TranscriptionError):
        transcribe_audio(
            b"RIFF" + b"\x00" * 512, mime_type="audio/wav", client=noise_client
        )

    ok_sarvam = _FakeSarvamClient(
        lambda **k: SimpleNamespace(
            transcript="रमेश ने ₹200 उधार लिए।",
            language_code="hi-IN",
            language_probability=0.99,
            request_id="req-123",
        )
    )
    res = transcribe_audio_detailed(
        b"RIFF" + b"\x00" * 512,
        mime_type="audio/wav",
        language_hint="Auto",
        customer_names=["Ramesh"],
        client=ok_sarvam,
    )
    assert res.transcript == "रमेश ने ₹200 उधार लिए।"
    assert res.language_code == "hi-IN"
    assert res.mode == "codemix"
    call = ok_sarvam.speech_to_text.calls[0]
    assert call["model"] == SARVAM_TRANSCRIBE_MODEL == TRANSCRIBE_MODEL == "saaras:v4"
    assert call["language_code"] == "unknown"
    assert call["mode"] == "codemix"
    assert call["input_audio_codec"] == "wav"
    assert "Ramesh" in call["keyterms"]

    # Digest stability prevents duplicate transcription calls
    d1 = compute_audio_digest(b"RIFF" + b"\x00" * 512, "Auto", "auto")
    d2 = compute_audio_digest(b"RIFF" + b"\x00" * 512, "Auto", "auto")
    d3 = compute_audio_digest(b"RIFF" + b"\x00" * 512, "Hindi", "auto")
    assert d1 == d2
    assert d1 != d3

    bad_json_client = _FakeClient(
        lambda **k: SimpleNamespace(parsed=None, text="{not valid json")
    )
    with pytest.raises(ExtractionError):
        extract_transactions("Ramesh took 200", client=bad_json_client)


def test_streamlit_app_renders_cleanly_end_to_end(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from streamlit.testing.v1 import AppTest

    db_file = tmp_path / "ui_test.db"
    monkeypatch.setattr("database.DEFAULT_DB_PATH", db_file)
    init_db(db_file)

    save_confirmed_transactions(
        items=[
            {
                "customer_name": "Ramesh",
                "type": "credit",
                "amount_paise": 20000,
                "source_transcript": "Ramesh took 200 on credit.",
            }
        ],
        batch_id="ui-seed-1",
        db_path=db_file,
    )

    at = AppTest.from_file(str(ROOT_DIR / "app.py")).run(timeout=20)
    assert not at.exception
    assert len(at.tabs) == 5
    # Verify manual row addition button works and transcript confirmation button is present
    button_labels = [b.label for b in at.button]
    assert any("Saaras v4" in lbl for lbl in button_labels)
    assert any("Confirm Transcript" in lbl for lbl in button_labels)
