"""WhatsApp Payment Reminders service for Voice Khata (6 Indian languages).

Supports English, Hindi, Bengali, Odia, Tamil, and Telugu templates using
verified SQLite outstanding & advance balances. Uses WhatsApp click-to-chat
(never sends automatically or claims delivery).
"""

from __future__ import annotations

import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from database import (
    DEFAULT_DB_PATH,
    CustomerNotFoundError,
    get_connection,
    get_customer_summary,
    init_db,
    list_transactions,
)
from ledger import format_inr

SUPPORTED_REMINDER_LANGUAGES = (
    "English",
    "Hindi",
    "Bengali",
    "Odia",
    "Tamil",
    "Telugu",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def build_six_language_reminder_text(
    customer_name: str,
    outstanding_paise: int,
    advance_paise: int = 0,
    language: str = "English",
    business_name: str = "Our Shop",
    last_tx_date: str = "",
    due_date: str = "",
) -> str:
    """Generate a polite payment reminder strictly from Python-verified DB balances."""
    lang = language if language in SUPPORTED_REMINDER_LANGUAGES else "English"
    out_str = format_inr(max(0, int(outstanding_paise)))
    adv_str = format_inr(max(0, int(advance_paise)))
    shop = business_name or "Our Shop"

    if outstanding_paise <= 0 and advance_paise > 0:
        templates = {
            "English": (
                f"Namaste {customer_name}, thank you from {shop}. "
                f"Your outstanding due is ₹0.00 and you have an advance balance of {adv_str} in your khata."
            ),
            "Hindi": (
                f"नमस्ते {customer_name} जी, {shop} की ओर से धन्यवाद। "
                f"आपका बकाया ₹0.00 है और आपके खाते में {adv_str} अग्रिम जमा है।"
            ),
            "Bengali": (
                f"নমস্কার {customer_name}, {shop}-এর পক্ষ থেকে ধন্যবাদ। "
                f"আপনার বকেয়া ₹0.00 এবং খাতায় {adv_str} অগ্রিম জমা রয়েছে।"
            ),
            "Odia": (
                f"ନମସ୍କାର {customer_name}, {shop} ତରଫରୁ ଧନ୍ୟବାଦ। "
                f"ଆପଣଙ୍କର ବକେୟା ₹0.00 ଏବଂ ଖାତାରେ {adv_str} ଅଗ୍ରିମ ଜମା ଅଛି।"
            ),
            "Tamil": (
                f"வணக்கம் {customer_name}, {shop} சார்பாக நன்றி. "
                f"உங்கள் நிலுவை ₹0.00 மற்றும் கணக்கில் {adv_str} முன்பணம் உள்ளது."
            ),
            "Telugu": (
                f"నమస్కారం {customer_name}, {shop} తరపున ధన్యవాదాలు. "
                f"మీ బాకీ ₹0.00 మరియు ఖాతాలో {adv_str} అడ్వాన్స్ జమ ఉంది."
            ),
        }
        return templates[lang]

    if outstanding_paise <= 0:
        templates = {
            "English": f"Namaste {customer_name}, your khata account with {shop} is completely settled (₹0.00 due). Thank you!",
            "Hindi": f"नमस्ते {customer_name} जी, {shop} के साथ आपका खाता चुकता है (बकाया ₹0.00)। धन्यवाद!",
            "Bengali": f"নমস্কার {customer_name}, {shop}-এর সাথে আপনার হিসাব পরিশোধিত (বকেয়া ₹0.00)। ধন্যবাদ!",
            "Odia": f"ନମସ୍କାର {customer_name}, {shop} ସହିତ ଆପଣଙ୍କ ଖାତା ପରିଶୋଧ ହୋଇଛି (ବକେୟା ₹0.00)। ଧନ୍ୟବାଦ!",
            "Tamil": f"வணக்கம் {customer_name}, {shop} கணக்கு முழுவதும் தீர்க்கப்பட்டது (நிலுவை ₹0.00). நன்றி!",
            "Telugu": f"నమస్కారం {customer_name}, {shop} ఖాతా పూర్తిగా చెల్లించబడింది (బాకీ ₹0.00). ధన్యవాదాలు!",
        }
        return templates[lang]

    adv_notes = {
        "English": f" (Separate advance balance: {adv_str})" if advance_paise > 0 else "",
        "Hindi": f" (अलग अग्रिम जमा: {adv_str})" if advance_paise > 0 else "",
        "Bengali": f" (পৃথক অগ্রিম জমা: {adv_str})" if advance_paise > 0 else "",
        "Odia": f" (ପୃଥକ ଅଗ୍ରିମ ଜମା: {adv_str})" if advance_paise > 0 else "",
        "Tamil": f" (தனி முன்பணம்: {adv_str})" if advance_paise > 0 else "",
        "Telugu": f" (ప్రత్యేక అడ్వాన్స్ జమ: {adv_str})" if advance_paise > 0 else "",
    }
    date_notes = {
        "English": (f" Last entry: {last_tx_date}." if last_tx_date else "")
        + (f" Due by: {due_date}." if due_date else ""),
        "Hindi": (f" अंतिम लेन-देन: {last_tx_date}।" if last_tx_date else "")
        + (f" देय तिथि: {due_date}।" if due_date else ""),
        "Bengali": (f" শেষ লেনদেন: {last_tx_date}।" if last_tx_date else "")
        + (f" পরিশোধের তারিখ: {due_date}।" if due_date else ""),
        "Odia": (f" ଶେଷ କାରବାର: {last_tx_date}।" if last_tx_date else "")
        + (f" ଦେୟ ତାରିଖ: {due_date}।" if due_date else ""),
        "Tamil": (f" கடைசி பரிவர்த்தனை: {last_tx_date}." if last_tx_date else "")
        + (f" செலுத்த வேண்டிய தேதி: {due_date}." if due_date else ""),
        "Telugu": (f" చివరి లావాదేవీ: {last_tx_date}." if last_tx_date else "")
        + (f" చెల్లింపు తేదీ: {due_date}." if due_date else ""),
    }

    templates = {
        "English": (
            f"Namaste {customer_name}, a gentle reminder from {shop}: "
            f"your current outstanding balance is {out_str}.{adv_notes['English']}{date_notes['English']} "
            f"Kindly clear it at your convenience. Thank you!"
        ),
        "Hindi": (
            f"नमस्ते {customer_name} जी, {shop} की ओर से विनम्र निवेदन है कि "
            f"आपकी वर्तमान बाकी रकम {out_str} है।{adv_notes['Hindi']}{date_notes['Hindi']} "
            f"कृपया सुविधा अनुसार भुगतान करें। धन्यवाद!"
        ),
        "Bengali": (
            f"নমস্কার {customer_name}, {shop} থেকে বিনীত অনুরোধ: "
            f"আপনার বর্তমান বকেয়া টাকা {out_str}।{adv_notes['Bengali']}{date_notes['Bengali']} "
            f"অনুগ্রহ করে সুবিধামতো পরিশোধ করুন। ধন্যবাদ!"
        ),
        "Odia": (
            f"ନମସ୍କାର {customer_name}, {shop} ପକ୍ଷରୁ ବିନମ୍ର ଅନୁରୋଧ: "
            f"ଆପଣଙ୍କର ବର୍ତ୍ତମାନ ବକେୟା ରାଶି {out_str} ଅଟେ।{adv_notes['Odia']}{date_notes['Odia']} "
            f"ଦୟାକରି ସୁବିଧା ଅନୁସାରେ ପରିଶୋଧ କରନ୍ତୁ। ଧନ୍ୟବାଦ!"
        ),
        "Tamil": (
            f"வணக்கம் {customer_name}, {shop} சார்பாக அன்பான நினைவூட்டல்: "
            f"உங்கள் தற்போதைய நிலுவைத் தொகை {out_str}.{adv_notes['Tamil']}{date_notes['Tamil']} "
            f"வசதிக்கேற்ப செலுத்தவும். நன்றி!"
        ),
        "Telugu": (
            f"నమస్కారం {customer_name}, {shop} తరపున వినయపూర్వకమైన గుర్తు: "
            f"మీ ప్రస్తుత బాకీ మొత్తం {out_str}.{adv_notes['Telugu']}{date_notes['Telugu']} "
            f"దయచేసి వీలున్నప్పుడు చెల్లించండి. ధన్యవాదాలు!"
        ),
    }
    return templates[lang]


def build_whatsapp_click_to_chat_url(message_text: str, phone: str = "") -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) == 10:
        digits = f"91{digits}"
    encoded = urllib.parse.quote(message_text)
    if digits:
        return f"https://wa.me/{digits}?text={encoded}"
    return f"https://wa.me/?text={encoded}"


def get_reminder_preview(
    customer_id: int,
    language: str = "English",
    business_name: str = "Our Shop",
    due_date: str = "",
    phone: str = "",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    summary = get_customer_summary(customer_id, db_path=db_path)
    txs = list_transactions(customer_id=customer_id, limit=1, db_path=db_path)
    last_tx_date = str(txs[0]["created_at"])[:10] if txs else ""
    outstanding = int(summary["outstanding_paise"])
    advance = int(summary["advance_paise"])
    msg = build_six_language_reminder_text(
        customer_name=str(summary["name"]),
        outstanding_paise=outstanding,
        advance_paise=advance,
        language=language,
        business_name=business_name,
        last_tx_date=last_tx_date,
        due_date=due_date,
    )
    return {
        "customer_id": int(summary["id"]),
        "customer_name": str(summary["name"]),
        "outstanding_paise": outstanding,
        "outstanding_formatted": format_inr(outstanding),
        "advance_paise": advance,
        "advance_formatted": format_inr(advance),
        "last_transaction_date": last_tx_date,
        "due_date": due_date,
        "language": language if language in SUPPORTED_REMINDER_LANGUAGES else "English",
        "reminder_text": msg,
        "whatsapp_url": build_whatsapp_click_to_chat_url(msg, phone=phone),
    }


def log_reminder_action(
    customer_id: int,
    language: str,
    message_text: str,
    status: str = "MARKED_REMINDED",
    due_date: str = "",
    snoozed_until: str = "",
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    if status not in ("PREPARED", "MARKED_REMINDED", "SNOOZED"):
        raise ValueError(f"Invalid reminder status '{status}'.")
    summary = get_customer_summary(customer_id, db_path=db_path)
    init_db(db_path)
    now_iso = _utc_now_iso()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO reminder_history (
                shop_id, customer_id, language, message_text,
                outstanding_paise, advance_paise, due_date,
                status, snoozed_until, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                shop_id,
                int(customer_id),
                language,
                message_text.strip(),
                int(summary["outstanding_paise"]),
                int(summary["advance_paise"]),
                due_date.strip(),
                status,
                snoozed_until.strip(),
                now_iso,
            ),
        )
        conn.commit()
        row = conn.execute(
            """
            SELECT rh.*, c.name AS customer_name
            FROM reminder_history rh
            INNER JOIN customers c ON c.id = rh.customer_id
            WHERE rh.id = ?
            """,
            (int(cur.lastrowid),),
        ).fetchone()
    return _serialize_reminder_history(row)


def _serialize_reminder_history(row: Any) -> dict[str, Any]:
    r = dict(row)
    return {
        "id": int(r["id"]),
        "shop_id": str(r["shop_id"]),
        "customer_id": int(r["customer_id"]),
        "customer_name": str(r["customer_name"]),
        "language": str(r["language"]),
        "message_text": str(r["message_text"]),
        "outstanding_paise": int(r["outstanding_paise"]),
        "outstanding_formatted": format_inr(int(r["outstanding_paise"])),
        "advance_paise": int(r["advance_paise"]),
        "advance_formatted": format_inr(int(r["advance_paise"])),
        "due_date": str(r["due_date"]),
        "status": str(r["status"]),
        "snoozed_until": str(r["snoozed_until"]),
        "created_at": str(r["created_at"]),
    }


def list_reminder_history(
    customer_id: int | None = None,
    limit: int = 50,
    shop_id: str = "default",
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    init_db(db_path)
    clauses = ["rh.shop_id = ?"]
    params: list[Any] = [shop_id]
    if customer_id is not None:
        clauses.append("rh.customer_id = ?")
        params.append(int(customer_id))
    where_sql = " AND ".join(clauses)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT rh.*, c.name AS customer_name
            FROM reminder_history rh
            INNER JOIN customers c ON c.id = rh.customer_id
            WHERE {where_sql}
            ORDER BY rh.id DESC
            LIMIT ?
            """,
            (*params, int(limit)),
        ).fetchall()
    return [_serialize_reminder_history(r) for r in rows]
