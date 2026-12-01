"""AI integration for Voice Khata Ledger.

- Speech-to-Text: Sarvam AI (`saaras:v4` via official `sarvamai` SDK)
  Supports Hindi, Bengali, English, automatic language detection,
  and code-mixed speech while preserving original spoken languages.
- Transaction Extraction: Google Gemini (`gemini-3.5-flash-lite` via `google-genai` SDK)
  Extracts structured JSON transactions without calculating balances.

Audio bytes are kept strictly in memory during processing and never saved to disk.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field, ValidationError, model_validator
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError as SarvamApiError

SARVAM_TRANSCRIBE_MODEL = "saaras:v4"
GEMINI_LIVE_TRANSCRIBE_MODEL = "gemini-3.5-transcribe-live"
GEMINI_LIVE_SAMPLE_RATE = 16000
TRANSCRIBE_MODEL = SARVAM_TRANSCRIBE_MODEL
EXTRACTION_MODEL = "gemini-3.5-flash-lite"

MIN_AUDIO_BYTES = 128
MAX_AUDIO_BYTES = 25 * 1024 * 1024  # 25 MB safety limit for synchronous upload

LANGUAGE_CODE_HINTS: dict[str, str] = {
    "Auto": "unknown",
    "Hindi": "hi-IN",
    "Bengali": "bn-IN",
    "English": "en-IN",
}

GEMINI_LANGUAGE_CODE_HINTS: dict[str, list[str] | None] = {
    "Auto": None,
    "Hindi": ["hi-IN"],
    "Bengali": ["bn-IN"],
    "English": ["en-IN"],
}

LANGUAGE_DISPLAY_NAMES: dict[str, str] = {
    "hi-IN": "Hindi (hi-IN)",
    "bn-IN": "Bengali (bn-IN)",
    "en-IN": "English (en-IN)",
    "unknown": "Auto-detected",
}

SUPPORTED_AUDIO_FORMATS: dict[str, tuple[str, str, str]] = {
    ".wav": ("recording.wav", "audio/wav", "wav"),
    ".wave": ("recording.wav", "audio/wav", "wave"),
    ".mp3": ("recording.mp3", "audio/mpeg", "mp3"),
    ".m4a": ("recording.m4a", "audio/mp4", "x-m4a"),
    ".mp4": ("recording.mp4", "audio/mp4", "mp4"),
    ".ogg": ("recording.ogg", "audio/ogg", "ogg"),
    ".opus": ("recording.opus", "audio/opus", "opus"),
    ".webm": ("recording.webm", "audio/webm", "webm"),
    ".flac": ("recording.flac", "audio/flac", "flac"),
    ".aac": ("recording.aac", "audio/aac", "aac"),
    ".amr": ("recording.amr", "audio/amr", "amr"),
}

MIME_TO_FORMAT: dict[str, tuple[str, str, str]] = {
    "audio/wav": ("recording.wav", "audio/wav", "wav"),
    "audio/x-wav": ("recording.wav", "audio/x-wav", "x-wav"),
    "audio/wave": ("recording.wav", "audio/wave", "wave"),
    "audio/mpeg": ("recording.mp3", "audio/mpeg", "mpeg"),
    "audio/mp3": ("recording.mp3", "audio/mp3", "mp3"),
    "audio/mp4": ("recording.m4a", "audio/mp4", "mp4"),
    "audio/x-m4a": ("recording.m4a", "audio/x-m4a", "x-m4a"),
    "audio/m4a": ("recording.m4a", "audio/mp4", "x-m4a"),
    "audio/ogg": ("recording.ogg", "audio/ogg", "ogg"),
    "audio/opus": ("recording.opus", "audio/opus", "opus"),
    "audio/webm": ("recording.webm", "audio/webm", "webm"),
    "audio/flac": ("recording.flac", "audio/flac", "flac"),
    "audio/x-flac": ("recording.flac", "audio/x-flac", "x-flac"),
    "audio/aac": ("recording.aac", "audio/aac", "aac"),
}

DEFAULT_DOMAIN_VOCABULARY = [
    "udhar",
    "udhaar",
    "baki",
    "bakite",
    "khata",
    "jama",
    "rupees",
    "taka",
    "rupaye",
    "opening balance",
    "purana hisab",
]

EXTRACTION_SYSTEM_INSTRUCTION = """You are a precise Indian small-business accounting (Khata) parser.
Your ONLY job is to interpret spoken or typed transcripts into structured JSON.
Python handles ALL financial arithmetic; NEVER calculate balances or fractional rupee amounts.

Rules:
1. Supported languages: English, Hindi, Bengali, and code-switched Hinglish/Benglish.
2. Supported transaction_type values:
   - "CREDIT_PURCHASE": customer takes goods or money on credit (e.g., "took products worth 500", "took on credit", "udhar", "उधार", "बकाया", "বাকিতে", "বাকি নিল", "credit pe", "note it down").
   - "PAYMENT": customer pays money towards dues or gives cash that may exceed dues ("paid 300", "gave 1000, keep remaining in khata", "paid back", "jama", "दिए", "जमा", "দিল", "শোধ", "পরিশোধ", "ফেরত").
   - "ADVANCE_DEPOSIT": customer explicitly deposits money in advance / wallet ("gave 1000 in advance", "advance jama", "एडवांस जमा", "অগ্রিম জমা").
   - "ADVANCE_ADJUSTMENT": explicitly adjusting/applying existing advance wallet balance against dues.
   - "FRACTIONAL_PAYMENT": customer pays a fraction/part of their dues without stating an exact rupee amount:
     * Hindi examples: "Ram ने आधे पैसे दे दिए" (1/2), "एक चौथाई रकम जमा की" (1/4), "तीन चौथाई पैसे दे दिए" (3/4), "एक तिहाई" (1/3), "दो तिहाई" (2/3), "दो बटा पांच" / "पांचवां हिस्सा" (2/5, 1/5).
     * Bengali examples: "রাম অর্ধেক টাকা দিয়েছে" (1/2), "এক চতুর্থাংশ" / "সিকি" (1/4), "তিন চতুর্থাংশ" (3/4), "এক তৃতীয়াংশ" (1/3).
     * English examples: "Ram paid half" (1/2), "one-third" (1/3), "one-quarter" / "one-fourth" (1/4), "one-fifth" (1/5), "one-eighth" (1/8), "two-thirds" (2/3), "two-fifths" (2/5), "three-fourths" / "three-quarters" (3/4), "three-fifths" (3/5), "five-eighths" (5/8).
   - "opening_balance": previously existing debt / carried-forward balance ("opening balance", "previous due", "purana hisab", "पिछला बकाया", "পুরানো বাকি").
3. Amount & Fraction fields:
   - For exact amounts: set `amount_type` = "EXACT", `amount` = numeric INR value, `numerator` = null, `denominator` = null, `fraction_base` = null.
   - For fractional payments: set `amount_type` = "FRACTION", `transaction_type` = "FRACTIONAL_PAYMENT", `amount` = null, `numerator` = integer numerator, `denominator` = integer denominator.
   - `fraction_base`: default to "CURRENT_OUTSTANDING". Set to "ORIGINAL_CREDIT" ONLY when the speaker explicitly refers to the original/initial credit bill (e.g. "half of original credit", "पहले उधार का आधा", "আসল বাকির অর্ধেক").
4. Multi-transaction utterances: Return ALL transactions as separate items in `transactions`.
5. Strict honesty on uncertainty:
   - NEVER guess a missing customer name, amount, fraction, or transaction type.
   - If the speaker uses an unresolved pronoun ("He paid two-fifths" without naming who) or omits the name, set `customer_name` = null, `is_uncertain` = true, and add "customer_name" to `missing_fields`.
   - If `amount_type` is "EXACT" and the rupee amount is missing/unclear, set `amount` = null, `is_uncertain` = true, and add "amount" to `missing_fields`.
   - Provide a short `description` (e.g., "Products on credit", "Half payment", "Advance deposit") and `uncertainty_reason` when uncertain.
6. NEVER calculate, add, subtract, or invent customer balances or fractional rupee values.
7. Preserve `original_transcript` faithfully.
"""


class AIServiceError(Exception):
    """Base error for AI transcription and extraction failures."""


class MissingAPIKeyError(AIServiceError):
    """Raised when a required API key is missing or unconfigured."""


class TranscriptionError(AIServiceError):
    """Raised when speech-to-text fails, audio is invalid, or output is unusable."""


class ExtractionError(AIServiceError):
    """Raised when structured transaction extraction fails or returns invalid JSON."""


class TranscriptionResult(BaseModel):
    """Structured speech-to-text output from Sarvam AI saaras:v4."""

    transcript: str
    language_code: str = "unknown"
    language_probability: float | None = None
    request_id: str = ""
    mode: str = "codemix"


class ExtractedTransactionItem(BaseModel):
    """Single structured transaction proposed by the AI extractor."""

    customer_name: str | None = Field(
        default=None,
        description="Customer name if clearly mentioned; null if missing or unclear.",
    )
    transaction_type: Literal[
        "CREDIT_PURCHASE",
        "PAYMENT",
        "ADVANCE_DEPOSIT",
        "ADVANCE_ADJUSTMENT",
        "FRACTIONAL_PAYMENT",
        "opening_balance",
        "credit",
        "payment",
    ] | None = Field(
        default=None,
        description="Structured transaction type, or null if unclear.",
    )
    amount: float | None = Field(
        default=None,
        description="Positive numeric amount in Indian Rupees when amount_type is EXACT; null for FRACTION or missing.",
    )
    amount_type: Literal["EXACT", "FRACTION"] = Field(
        default="EXACT",
        description="EXACT for numeric rupee amounts; FRACTION for partial/fractional payments.",
    )
    numerator: int | None = Field(
        default=None,
        description="Fraction numerator (e.g. 1 for half, 3 for three-fourths) when amount_type is FRACTION.",
    )
    denominator: int | None = Field(
        default=None,
        description="Fraction denominator (e.g. 2 for half, 4 for fourths) when amount_type is FRACTION.",
    )
    fraction_base: Literal["CURRENT_OUTSTANDING", "ORIGINAL_CREDIT"] | None = Field(
        default=None,
        description="Reference base for fractional payment; defaults to CURRENT_OUTSTANDING.",
    )
    description: str = Field(
        default="",
        description="Concise human-readable description of items or payment.",
    )
    source_segment: str = Field(
        default="",
        description="Transcript phrase corresponding to this transaction.",
    )
    is_uncertain: bool = Field(
        default=False,
        description="True if any required detail is missing or ambiguous.",
    )
    uncertainty_reason: str = Field(
        default="",
        description="Human-readable explanation of ambiguity or missing info.",
    )
    missing_fields: list[str] = Field(
        default_factory=list,
        description="List of missing/unclear field names.",
    )

    @model_validator(mode="before")
    @classmethod
    def _accept_legacy_amount_rupees(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("amount") is None and data.get("amount_rupees") is not None:
            copied = dict(data)
            copied["amount"] = copied["amount_rupees"]
            return copied
        return data

    @property
    def amount_rupees(self) -> float | None:
        return self.amount


class ExtractionResponse(BaseModel):
    """Structured extraction output returned by gemini-3.5-flash-lite."""

    original_transcript: str = Field(
        default="",
        description="The original transcript text processed.",
    )
    detected_language: str = Field(
        default="Unknown",
        description="Detected language(s) of the transcript.",
    )
    transactions: list[ExtractedTransactionItem] = Field(
        default_factory=list,
        description="Extracted transaction entries.",
    )
    global_uncertainty: str = Field(
        default="",
        description="Clarification message when the transcript contains no clear transactions.",
    )


def _resolve_secret(
    env_var: str,
    placeholders: tuple[str, ...],
    explicit_key: str | None = None,
) -> str:
    """Resolve an API key from explicit arg, .env/env vars, or Streamlit secrets."""
    load_dotenv(dotenv_path=Path(".env"), override=False)

    candidates: list[str | None] = [
        explicit_key,
        os.environ.get(env_var),
    ]

    try:
        import streamlit as st  # local import so non-UI tests run without Streamlit

        try:
            if env_var in st.secrets:
                candidates.append(str(st.secrets[env_var]))
        except Exception:
            pass
    except Exception:
        pass

    for candidate in candidates:
        if candidate:
            cleaned = candidate.strip()
            if cleaned and cleaned not in placeholders:
                return cleaned

    raise MissingAPIKeyError(
        f"{env_var} is not configured. Add {env_var} to your .env file "
        "or .streamlit/secrets.toml and reload the app."
    )


def resolve_gemini_api_key(explicit_key: str | None = None) -> str:
    """Resolve GEMINI_API_KEY securely without exposing the key in errors."""
    return _resolve_secret(
        "GEMINI_API_KEY",
        ("your_gemini_api_key_here", "YOUR_API_KEY"),
        explicit_key=explicit_key,
    )


def resolve_sarvam_api_key(explicit_key: str | None = None) -> str:
    """Resolve SARVAM_API_KEY securely without exposing the key in errors."""
    return _resolve_secret(
        "SARVAM_API_KEY",
        ("your_sarvam_api_key_here", "YOUR_SARVAM_API_KEY"),
        explicit_key=explicit_key,
    )


def has_gemini_api_key() -> bool:
    """Return True if a usable GEMINI_API_KEY is configured."""
    try:
        resolve_gemini_api_key()
        return True
    except MissingAPIKeyError:
        return False


def has_sarvam_api_key() -> bool:
    """Return True if a usable SARVAM_API_KEY is configured."""
    try:
        resolve_sarvam_api_key()
        return True
    except MissingAPIKeyError:
        return False


def create_genai_client(api_key: str | None = None) -> genai.Client:
    """Create an authenticated google-genai Client."""
    key = resolve_gemini_api_key(api_key)
    return genai.Client(api_key=key)


def create_genai_live_client(api_key: str | None = None) -> genai.Client:
    """Create a google-genai Client configured for Gemini Live v1beta WebSockets."""
    key = resolve_gemini_api_key(api_key)
    return genai.Client(
        api_key=key,
        http_options=types.HttpOptions(api_version="v1beta"),
    )


def build_live_transcribe_config(
    language_hint: str = "Auto",
    customer_names: list[str] | None = None,
    resume_handle: str | None = None,
) -> types.LiveConnectConfig:
    """Build LiveConnectConfig for gemini-3.5-transcribe-live streaming."""
    vocab: list[str] = list(DEFAULT_DOMAIN_VOCABULARY)
    if customer_names:
        for name in customer_names[:100]:
            cleaned = (name or "").strip()
            if cleaned and cleaned not in vocab:
                vocab.append(cleaned)

    language_codes = GEMINI_LANGUAGE_CODE_HINTS.get(language_hint, None)
    return types.LiveConnectConfig(
        response_modalities=["TEXT"],
        session_resumption=types.SessionResumptionConfig(handle=resume_handle),
        input_audio_transcription=types.AudioTranscriptionConfig(
            language_codes=language_codes,
            custom_vocabulary=vocab,
            mode=types.AudioTranscriptionConfigMode.SMART,
        ),
    )


def create_sarvam_client(api_key: str | None = None) -> SarvamAI:
    """Create an authenticated SarvamAI SDK client."""
    key = resolve_sarvam_api_key(api_key)
    return SarvamAI(api_subscription_key=key)


def compute_audio_digest(
    audio_bytes: bytes,
    language_hint: str = "Auto",
    mode: str = "auto",
) -> str:
    """Compute a deterministic digest to prevent duplicate transcription API calls."""
    hasher = hashlib.sha256()
    hasher.update(audio_bytes)
    hasher.update(f"|{language_hint}|{mode}".encode("utf-8"))
    return hasher.hexdigest()


def validate_and_describe_audio(
    audio_bytes: bytes,
    mime_type: str | None = None,
    filename: str | None = None,
) -> tuple[str, str, str]:
    """Validate audio payload size and format; return (upload_filename, mime_type, codec)."""
    if not audio_bytes or len(audio_bytes) < MIN_AUDIO_BYTES:
        raise TranscriptionError(
            "Audio recording is empty or too short. Please check your microphone and record again."
        )
    if len(audio_bytes) > MAX_AUDIO_BYTES:
        raise TranscriptionError(
            "Audio file exceeds the 25 MB limit. Please upload or record a shorter clip."
        )

    normalized_mime = (mime_type or "").split(";")[0].strip().lower()
    if normalized_mime:
        if not normalized_mime.startswith("audio/") and normalized_mime != "application/octet-stream":
            raise TranscriptionError(
                f"Unsupported file type '{normalized_mime}'. Please provide an audio recording (WAV, MP3, M4A, OGG, WebM, FLAC)."
            )
        if normalized_mime in MIME_TO_FORMAT:
            return MIME_TO_FORMAT[normalized_mime]

    if filename:
        ext = Path(filename).suffix.lower()
        if ext in SUPPORTED_AUDIO_FORMATS:
            return SUPPORTED_AUDIO_FORMATS[ext]
        if ext:
            raise TranscriptionError(
                f"Unsupported audio format '{ext}'. Supported formats: WAV, MP3, M4A, OGG, WebM, FLAC, AAC."
            )

    return ("recording.wav", "audio/wav", "wav")


def _is_poor_transcript(text: str) -> bool:
    cleaned = (text or "").strip()
    if not cleaned:
        return True
    lowered = cleaned.lower()
    noise_markers = {"[inaudible]", "(inaudible)", "[silence]", "(silence)", "[noise]", "..."}
    if lowered in noise_markers:
        return True
    letters_or_digits = re.findall(r"[\w\u0900-\u097F\u0980-\u09FF]", cleaned)
    return len(letters_or_digits) < 2


def _resolve_transcription_mode(
    language_hint: str,
    requested_mode: Literal["auto", "codemix", "transcribe"] = "auto",
) -> Literal["codemix", "transcribe"]:
    """Select Sarvam saaras:v4 mode preserving original spoken language & code-mixing.

    - 'transcribe' keeps clean numerals and native script for single-language English.
    - 'codemix' preserves Indic script alongside Latin/English words and customer names.
    """
    if requested_mode in ("codemix", "transcribe"):
        return requested_mode
    if language_hint == "English":
        return "transcribe"
    return "codemix"


def format_detected_language(language_code: str | None) -> str:
    if not language_code:
        return "Auto-detected"
    return LANGUAGE_DISPLAY_NAMES.get(language_code, language_code)


def transcribe_audio_detailed(
    audio_bytes: bytes,
    mime_type: str | None = None,
    language_hint: str = "Auto",
    filename: str | None = None,
    customer_names: list[str] | None = None,
    mode: Literal["auto", "codemix", "transcribe"] = "auto",
    client: SarvamAI | None = None,
) -> TranscriptionResult:
    """Transcribe in-memory audio bytes using Sarvam AI saaras:v4.

    Audio bytes are sent directly from an in-memory buffer and never saved to disk.
    """
    upload_filename, resolved_mime, codec = validate_and_describe_audio(
        audio_bytes=audio_bytes,
        mime_type=mime_type,
        filename=filename,
    )

    language_code = LANGUAGE_CODE_HINTS.get(language_hint, "unknown")
    resolved_mode = _resolve_transcription_mode(language_hint, mode)

    keyterms: list[str] = list(DEFAULT_DOMAIN_VOCABULARY)
    if customer_names:
        for name in customer_names[:80]:
            cleaned = (name or "").strip()
            if cleaned and cleaned not in keyterms:
                keyterms.append(cleaned)

    active_client = client or create_sarvam_client()

    try:
        response = active_client.speech_to_text.transcribe(
            file=(upload_filename, io.BytesIO(audio_bytes), resolved_mime),
            model=SARVAM_TRANSCRIBE_MODEL,
            mode=resolved_mode,
            language_code=language_code,
            input_audio_codec=codec,
            keyterms=keyterms,
        )
    except MissingAPIKeyError:
        raise
    except SarvamApiError as exc:
        status = getattr(exc, "status_code", None)
        status_info = f"HTTP {status}" if status else "API error"
        raise TranscriptionError(
            f"Sarvam AI speech recognition failed ({status_info}). Please check your audio or try again."
        ) from exc
    except Exception as exc:
        raise TranscriptionError(
            f"Speech recognition failed ({type(exc).__name__}). Please try again or type the transcript manually."
        ) from exc

    transcript = (getattr(response, "transcript", None) or "").strip()
    if _is_poor_transcript(transcript):
        raise TranscriptionError(
            "Audio could not be transcribed clearly (silence or background noise). "
            "Please record again or type/edit the transcript manually."
        )

    detected_code = getattr(response, "language_code", None) or language_code
    prob = getattr(response, "language_probability", None)
    req_id = getattr(response, "request_id", None) or ""

    return TranscriptionResult(
        transcript=transcript,
        language_code=str(detected_code),
        language_probability=float(prob) if prob is not None else None,
        request_id=str(req_id),
        mode=resolved_mode,
    )


def transcribe_audio(
    audio_bytes: bytes,
    mime_type: str | None = None,
    language_hint: str = "Auto",
    filename: str | None = None,
    customer_names: list[str] | None = None,
    mode: Literal["auto", "codemix", "transcribe"] = "auto",
    client: SarvamAI | None = None,
) -> str:
    """Convenience wrapper returning only the transcribed text string."""
    result = transcribe_audio_detailed(
        audio_bytes=audio_bytes,
        mime_type=mime_type,
        language_hint=language_hint,
        filename=filename,
        customer_names=customer_names,
        mode=mode,
        client=client,
    )
    return result.transcript


def _strip_json_fences(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _enforce_uncertainty_guards(
    result: ExtractionResponse, transcript: str
) -> ExtractionResponse:
    """Ensure incomplete or invalid AI items are always flagged uncertain."""
    result.original_transcript = transcript
    guarded_items: list[ExtractedTransactionItem] = []

    for item in result.transactions:
        missing = list(item.missing_fields)
        reasons: list[str] = [item.uncertainty_reason] if item.uncertainty_reason else []

        name = (item.customer_name or "").strip() or None
        item.customer_name = name
        if not name:
            if "customer_name" not in missing:
                missing.append("customer_name")
            if not any("customer" in r.lower() or "name" in r.lower() for r in reasons):
                reasons.append("Customer name is missing or unclear.")

        valid_types = (
            "CREDIT_PURCHASE",
            "PAYMENT",
            "ADVANCE_DEPOSIT",
            "ADVANCE_ADJUSTMENT",
            "FRACTIONAL_PAYMENT",
            "opening_balance",
            "credit",
            "payment",
        )
        if item.transaction_type not in valid_types:
            item.transaction_type = None
            if "transaction_type" not in missing:
                missing.append("transaction_type")
            if not any("type" in r.lower() for r in reasons):
                reasons.append("Transaction type is unclear.")

        is_fraction = (
            item.amount_type == "FRACTION"
            or item.transaction_type == "FRACTIONAL_PAYMENT"
        )
        if is_fraction:
            item.amount_type = "FRACTION"
            if item.transaction_type in (None, "payment", "PAYMENT"):
                item.transaction_type = "FRACTIONAL_PAYMENT"
            item.amount = None
            if item.fraction_base not in ("CURRENT_OUTSTANDING", "ORIGINAL_CREDIT"):
                item.fraction_base = "CURRENT_OUTSTANDING"
            if (
                item.numerator is None
                or item.denominator is None
                or item.numerator <= 0
                or item.denominator <= 0
                or item.numerator > item.denominator
            ):
                if "fraction" not in missing:
                    missing.append("fraction")
                if not any("fraction" in r.lower() for r in reasons):
                    reasons.append("Fraction numerator/denominator is missing or invalid.")
        else:
            item.amount_type = "EXACT"
            item.numerator = None
            item.denominator = None
            item.fraction_base = None
            if item.amount is None or item.amount <= 0:
                item.amount = None
                if "amount" not in missing:
                    missing.append("amount")
                if not any("amount" in r.lower() for r in reasons):
                    reasons.append("Transaction amount is missing or invalid.")

        if missing or reasons:
            item.is_uncertain = True
        item.missing_fields = missing
        item.uncertainty_reason = " ".join(r for r in reasons if r).strip()
        guarded_items.append(item)

    result.transactions = guarded_items
    if not result.transactions and not result.global_uncertainty:
        result.global_uncertainty = (
            "No clear customer transaction was detected in the transcript. "
            "Please clarify the customer name, transaction type, and amount."
        )
    return result


def parse_extraction_response(response: Any, transcript: str) -> ExtractionResponse:
    """Parse and validate a Gemini generate_content response into ExtractionResponse."""
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, ExtractionResponse):
        return _enforce_uncertainty_guards(parsed, transcript)

    raw_text = getattr(response, "text", None)
    if not raw_text or not str(raw_text).strip():
        raise ExtractionError(
            "AI returned an empty response while extracting transactions. Please try again."
        )

    cleaned_json = _strip_json_fences(str(raw_text))
    try:
        payload = json.loads(cleaned_json)
        validated = ExtractionResponse.model_validate(payload)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ExtractionError(
            "AI returned invalid JSON during transaction extraction. Please retry or edit manually."
        ) from exc

    return _enforce_uncertainty_guards(validated, transcript)


def extract_transactions(
    transcript: str,
    known_customers: list[str] | None = None,
    client: genai.Client | None = None,
) -> ExtractionResponse:
    """Extract structured transactions from a confirmed transcript using gemini-3.5-flash-lite."""
    cleaned_transcript = (transcript or "").strip()
    if not cleaned_transcript:
        raise ExtractionError("Transcript is empty. Record audio or enter text first.")

    active_client = client or create_genai_client()

    customer_context = ""
    if known_customers:
        sample = ", ".join(known_customers[:100])
        customer_context = (
            f"\nKnown customer names in ledger (prefer exact spelling if matching): {sample}\n"
        )

    prompt = (
        f"{customer_context}"
        "Extract all accounting transactions from this transcript as structured JSON.\n"
        f'Transcript: """{cleaned_transcript}"""'
    )

    config = types.GenerateContentConfig(
        system_instruction=EXTRACTION_SYSTEM_INSTRUCTION,
        temperature=0.0,
        response_mime_type="application/json",
        response_schema=ExtractionResponse,
    )

    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            response = active_client.models.generate_content(
                model=EXTRACTION_MODEL,
                contents=prompt,
                config=config,
            )
            return parse_extraction_response(response, cleaned_transcript)
        except MissingAPIKeyError:
            raise
        except ExtractionError:
            raise
        except Exception as exc:
            last_exc = exc
            status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
            is_transient = status_code in (429, 500, 502, 503, 504) or "503" in str(exc) or "UNAVAILABLE" in str(exc)
            if is_transient and attempt < 2:
                time.sleep(0.8 * (attempt + 1))
                continue
            break

    raise ExtractionError(
        f"Transaction extraction failed ({type(last_exc).__name__}). Please try again."
    ) from last_exc
