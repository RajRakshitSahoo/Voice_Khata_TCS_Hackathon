"""End-to-end API tests for Voice Khata FastAPI backend and built React SPA."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import api as api_module  # noqa: E402
from database import init_db  # noqa: E402


@pytest.fixture()
def api_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    db_file = tmp_path / "api_test.db"
    settings_file = tmp_path / "shop_settings.json"
    monkeypatch.setenv("VOICE_KHATA_DB", str(db_file))
    monkeypatch.setattr(api_module, "SETTINGS_PATH", settings_file)
    api_module._STT_CACHE.clear()
    init_db(db_file)
    return TestClient(api_module.app)


def test_health_settings_and_spa_serving(api_client: TestClient) -> None:
    res = api_client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["stt_model"] == "gemini-3.5-flash-lite"
    assert body["live_stt_model"] == "gemini-3.5-transcribe-live"
    assert body["extraction_model"] == "gemini-3.5-flash-lite"

    upd = api_client.put(
        "/api/settings",
        json={
            "shop_name": "Shanti General Store",
            "owner_name": "Rakesh Kumar",
            "location": "Station Road",
            "default_language": "Hindi",
        },
    )
    assert upd.status_code == 200
    assert upd.json()["shop_name"] == "Shanti General Store"

    spa = api_client.get("/")
    assert spa.status_code == 200
    assert "Voice Khata" in spa.text


def test_voice_transcribe_deduplication_extract_confirm_and_reminders(
    api_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    stt_calls = 0

    def fake_transcribe(**kwargs):
        nonlocal stt_calls
        stt_calls += 1
        return SimpleNamespace(
            transcript="Ramesh took 200 rupees on credit.",
            language_code="en-IN",
            language_probability=0.98,
            request_id="req-1",
            mode="transcribe",
        )

    def fake_extract(**kwargs):
        return SimpleNamespace(
            original_transcript="Ramesh took 200 rupees on credit.",
            detected_language="English",
            global_uncertainty="",
            transactions=[
                SimpleNamespace(
                    model_dump=lambda: {
                        "customer_name": "Ramesh",
                        "transaction_type": "credit",
                        "amount_rupees": 200.0,
                        "source_segment": "Ramesh took 200 rupees on credit.",
                        "is_uncertain": False,
                        "uncertainty_reason": "",
                        "missing_fields": [],
                    }
                )
            ],
        )

    monkeypatch.setattr(api_module, "transcribe_audio_detailed", fake_transcribe)
    monkeypatch.setattr(api_module, "extract_transactions", fake_extract)

    wav_bytes = b"RIFF" + b"\x00" * 512
    r1 = api_client.post(
        "/api/voice/transcribe",
        files={"file": ("clip.wav", wav_bytes, "audio/wav")},
        data={"language_hint": "Auto", "mode": "auto"},
    )
    assert r1.status_code == 200
    assert r1.json()["cached"] is False
    assert r1.json()["transcript"] == "Ramesh took 200 rupees on credit."

    # Identical duplicate transcription request uses cache without calling Sarvam again
    r2 = api_client.post(
        "/api/voice/transcribe",
        files={"file": ("clip.wav", wav_bytes, "audio/wav")},
        data={"language_hint": "Auto", "mode": "auto"},
    )
    assert r2.status_code == 200
    assert r2.json()["cached"] is True
    assert stt_calls == 1

    ext = api_client.post(
        "/api/voice/extract",
        json={"transcript": r1.json()["transcript"]},
    )
    assert ext.status_code == 200
    batch_id = ext.json()["batch_id"]
    assert len(ext.json()["transactions"]) == 1

    payload = {
        "batch_id": batch_id,
        "source_transcript": r1.json()["transcript"],
        "allow_duplicate": False,
        "rows": [
            {
                "include": True,
                "customer_name": "Ramesh",
                "type": "credit",
                "amount_rupees": 200,
                "is_uncertain": False,
                "reviewed_by_user": True,
                "uncertainty_reason": "",
                "source_transcript": r1.json()["transcript"],
            }
        ],
    }
    conf = api_client.post("/api/transactions/confirm", json=payload)
    assert conf.status_code == 200
    assert conf.json()["saved_count"] == 1

    # Duplicate batch confirmation prevented
    dup_conf = api_client.post("/api/transactions/confirm", json=payload)
    assert dup_conf.status_code == 409

    dash = api_client.get("/api/dashboard").json()
    assert dash["total_outstanding_paise"] == 20000
    assert dash["credit_today_paise"] == 20000
    assert dash["total_customers"] == 1

    custs = api_client.get("/api/customers?q=Ram").json()["customers"]
    assert len(custs) == 1
    ramesh_id = custs[0]["id"]

    rem = api_client.get(f"/api/reminders?customer_id={ramesh_id}&language=Hindi").json()
    assert "₹200.00" in rem["reminder_text"]
    assert "Ramesh" in rem["reminder_text"]


def test_websocket_live_transcribe_interim_final_duplicate_and_interruption(
    api_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    api_module._ACTIVE_LIVE_SESSIONS.clear()
    api_module._COMPLETED_LIVE_SESSIONS.clear()

    sent_chunks: list[bytes] = []

    class FakeLiveSession:
        def __init__(self, fail_midstream: bool = False):
            self.fail_midstream = fail_midstream
            self._ended = False

        async def send_realtime_input(self, **kwargs):
            audio = kwargs.get("audio")
            if audio is not None:
                sent_chunks.append(audio.data)
            if kwargs.get("audio_stream_end"):
                self._ended = True

        async def receive(self):
            yield SimpleNamespace(
                session_resumption_update=SimpleNamespace(
                    resumable=True, new_handle="resume-tok-1"
                ),
                go_away=None,
                server_content=SimpleNamespace(
                    interim_input_transcription=SimpleNamespace(
                        text="Ramesh took 200", language_code="en-IN"
                    ),
                    input_transcription=None,
                ),
            )
            if self.fail_midstream:
                raise ConnectionResetError("Simulated drop")
            yield SimpleNamespace(
                session_resumption_update=None,
                go_away=None,
                server_content=SimpleNamespace(
                    interim_input_transcription=None,
                    input_transcription=SimpleNamespace(
                        text="Ramesh took 200 rupees on credit.",
                        language_code="en-IN",
                    ),
                ),
            )
            import asyncio
            while not self._ended:
                await asyncio.sleep(0.02)

    class FakeLiveCtx:
        def __init__(self, fail_first: bool = False):
            self._attempt = 0
            self._fail_first = fail_first

        def connect(self, **kwargs):
            self._attempt += 1
            fail_now = self._fail_first and self._attempt == 1

            class _CM:
                async def __aenter__(self_inner):
                    return FakeLiveSession(fail_midstream=fail_now)

                async def __aexit__(self_inner, *args):
                    return False

            return _CM()

    fake_live_client = SimpleNamespace(
        aio=SimpleNamespace(live=FakeLiveCtx(fail_first=True))
    )
    monkeypatch.setattr(api_module, "create_genai_live_client", lambda: fake_live_client)

    with api_client.websocket_connect(
        "/api/voice/live?language_hint=Auto&session_id=live-sess-1"
    ) as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready"
        assert ready["model"] == "gemini-3.5-transcribe-live"
        assert ready["sample_rate"] == 16000

        ws.send_bytes(b"\x01\x02" * 800)
        interim = ws.receive_json()
        assert interim["type"] == "interim"
        assert interim["text"] == "Ramesh took 200"

        # Simulated drop triggers transparent reconnect with resume_handle
        reconn = ws.receive_json()
        assert reconn["type"] == "status"
        assert reconn["status"] == "reconnecting"

        resumed_ready = ws.receive_json()
        assert resumed_ready["type"] == "ready"
        assert resumed_ready["resumed"] is True

        events = []
        for _ in range(3):
            ev = ws.receive_json()
            events.append(ev)
            if ev["type"] == "final":
                break
        assert any(
            e["type"] == "final" and e["text"] == "Ramesh took 200 rupees on credit."
            for e in events
        )

        ws.send_text(json.dumps({"type": "stop"}))
        # Drain until stopped frame
        for _ in range(4):
            ev = ws.receive_json()
            if ev["type"] == "stopped":
                break
        assert ev["type"] == "stopped"

    assert len(sent_chunks) >= 1

    # Duplicate session_id is rejected
    with api_client.websocket_connect(
        "/api/voice/live?language_hint=Auto&session_id=live-sess-1"
    ) as ws_dup:
        err = ws_dup.receive_json()
        assert err["type"] == "error"
        assert err["code"] == "duplicate_session"


def _flatten_keys(obj: dict, prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for k, v in obj.items():
        path = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            flat.update(_flatten_keys(v, path))
        else:
            flat[path] = str(v)
    return flat


def test_i18n_locale_parity_and_financial_terminology() -> None:
    locales_dir = ROOT_DIR / "frontend" / "src" / "i18n" / "locales"
    en = json.loads((locales_dir / "en.json").read_text(encoding="utf-8"))
    hi = json.loads((locales_dir / "hi.json").read_text(encoding="utf-8"))
    bn = json.loads((locales_dir / "bn.json").read_text(encoding="utf-8"))

    en_flat = _flatten_keys(en)
    hi_flat = _flatten_keys(hi)
    bn_flat = _flatten_keys(bn)

    assert set(en_flat.keys()) == set(hi_flat.keys())
    assert set(en_flat.keys()) == set(bn_flat.keys())
    assert all(val.strip() for val in en_flat.values())
    assert all(val.strip() for val in hi_flat.values())
    assert all(val.strip() for val in bn_flat.values())

    assert en["terms"]["outstandingBalance"] == "Outstanding Balance"
    assert en["terms"]["advanceBalance"] == "Advance Balance"
    assert en["terms"]["creditGiven"] == "Credit Given"
    assert en["terms"]["paymentReceived"] == "Payment Received"
    assert en["terms"]["remainingAmount"] == "Remaining Amount"
    assert en["terms"]["customerLedger"] == "Customer Ledger"

    assert hi["terms"]["outstandingBalance"] == "बाकी रकम"
    assert hi["terms"]["advanceBalance"] == "अग्रिम जमा"
    assert hi["terms"]["creditGiven"] == "उधार दिया"
    assert hi["terms"]["paymentReceived"] == "पैसे मिले"
    assert hi["terms"]["remainingAmount"] == "बची हुई रकम"
    assert hi["terms"]["customerLedger"] == "ग्राहक का खाता"

    assert bn["terms"]["outstandingBalance"] == "বকেয়া টাকা"
    assert bn["terms"]["advanceBalance"] == "অগ্রিম জমা"
    assert bn["terms"]["creditGiven"] == "ধার দেওয়া"
    assert bn["terms"]["paymentReceived"] == "টাকা জমা"
    assert bn["terms"]["remainingAmount"] == "বাকি টাকা"
    assert bn["terms"]["customerLedger"] == "গ্রাহকের খাতা"


def test_ui_language_persistence_and_notification_keys(api_client: TestClient) -> None:
    initial = api_client.get("/api/settings").json()
    assert initial["ui_language"] == "en"

    saved_hi = api_client.put(
        "/api/settings",
        json={
            "shop_name": initial["shop_name"],
            "owner_name": initial["owner_name"],
            "location": initial["location"],
            "default_language": initial["default_language"],
            "ui_language": "hi",
        },
    )
    assert saved_hi.status_code == 200
    assert saved_hi.json()["ui_language"] == "hi"
    assert api_client.get("/api/settings").json()["ui_language"] == "hi"

    saved_bn = api_client.put(
        "/api/settings",
        json={
            "shop_name": initial["shop_name"],
            "owner_name": initial["owner_name"],
            "location": initial["location"],
            "default_language": initial["default_language"],
            "ui_language": "bn",
        },
    )
    assert saved_bn.status_code == 200
    assert saved_bn.json()["ui_language"] == "bn"
    assert api_client.get("/api/settings").json()["ui_language"] == "bn"

    # Seed an advance + due and check structured notification keys
    res_save = api_client.post(
        "/api/transactions/confirm",
        json={
            "batch_id": "i18n-notif-seed-1",
            "source_transcript": "Ramesh took 500; Sita paid 300 advance",
            "allow_duplicate": False,
            "rows": [
                {
                    "include": True,
                    "customer_name": "Ramesh",
                    "type": "credit",
                    "amount_rupees": 500,
                    "is_uncertain": False,
                    "reviewed_by_user": True,
                    "uncertainty_reason": "",
                    "source_transcript": "Ramesh took 500",
                },
                {
                    "include": True,
                    "customer_name": "Sita",
                    "type": "payment",
                    "amount_rupees": 300,
                    "is_uncertain": False,
                    "reviewed_by_user": True,
                    "uncertainty_reason": "",
                    "source_transcript": "Sita gave 300 in advance",
                },
            ],
        },
    )
    assert res_save.status_code == 200

    dash = api_client.get("/api/dashboard").json()
    notif_keys = {n.get("key") for n in dash["notifications"]}
    assert "outstanding_due" in notif_keys
    assert "advance_wallet" in notif_keys

