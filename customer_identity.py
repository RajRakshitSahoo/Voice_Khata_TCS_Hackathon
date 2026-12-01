"""Centralized customer name normalization, Devanagari/Bengali transliteration,
and confidence-based identity matching for Voice Khata.

Design principles:
- Never use lossy normalization as the customer's stored display name.
- Preserve original Unicode scripts (Devanagari, Bengali, Latin) cleanly via NFC.
- Handle Hindi/Bengali/English honorifics (ji, जी, shri, etc.) only in matching keys.
- Use deterministic phonetic transliteration + explicit alias matching.
- Never silently merge distinct customers based on approximate spelling similarity.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Literal

ConfidenceLevel = Literal["HIGH", "MEDIUM", "LOW"]

# Honorific prefixes and suffixes stripped strictly for comparison keys.
# Attached '-ji' (e.g. "Ramji") is NOT blindly stripped here so names like "Balaji"/"Ramji"
# are never corrupted silently; attached '-ji' is handled only as a MEDIUM candidate check.
LEADING_HONORIFICS = {
    "mr",
    "mrs",
    "ms",
    "miss",
    "dr",
    "shri",
    "sri",
    "shree",
    "smt",
    "bhai",
    "श्री",
    "श्रीमती",
    "डॉ",
    "শ্রী",
    "শ্রীমতী",
}

TRAILING_HONORIFICS = {
    "ji",
    "jee",
    "g",
    "sir",
    "madam",
    "maam",
    "bhai",
    "bhaiya",
    "bhaisahab",
    "sahab",
    "saheb",
    "sahib",
    "babu",
    "dada",
    "da",
    "di",
    "didi",
    "chacha",
    "kaka",
    "mama",
    "uncle",
    "aunty",
    "जी",
    "साहब",
    "साहेब",
    "भाई",
    "भैया",
    "बाबू",
    "दादा",
    "दीदी",
    "चाचा",
    "काका",
    "मामा",
    "अंकल",
    "जी।",
    "জি",
    "বাবু",
    "দা",
    "দাদা",
    "দিদি",
    "ভাই",
}

# Punctuation characters replaced with space during matching normalization.
_PUNCT_RE = re.compile(r"[^\w\s\u0900-\u097F\u0980-\u09FF]+", flags=re.UNICODE)
_ZERO_WIDTH_RE = re.compile(r"[\u200B-\u200F\uFEFF]")
_MULTI_SPACE_RE = re.compile(r"\s+")
_DEVANAGARI_CHAR_RE = re.compile(r"[\u0900-\u097F]")
_BENGALI_CHAR_RE = re.compile(r"[\u0980-\u09FF]")

# --- Devanagari character tables -------------------------------------------------

_DEVA_CONSONANTS: dict[str, str] = {
    "क": "k",
    "क़": "k",
    "ख": "kh",
    "ख़": "kh",
    "ग": "g",
    "ग़": "g",
    "घ": "gh",
    "ङ": "n",
    "च": "ch",
    "छ": "chh",
    "ज": "j",
    "ज़": "z",
    "झ": "jh",
    "ञ": "n",
    "ट": "t",
    "ठ": "th",
    "ड": "d",
    "ड़": "r",
    "ढ": "dh",
    "ढ़": "rh",
    "ण": "n",
    "त": "t",
    "थ": "th",
    "द": "d",
    "ध": "dh",
    "न": "n",
    "ऩ": "n",
    "प": "p",
    "फ": "ph",
    "फ़": "f",
    "ब": "b",
    "भ": "bh",
    "म": "m",
    "य": "y",
    "य़": "y",
    "र": "r",
    "ऱ": "r",
    "ल": "l",
    "ळ": "l",
    "व": "v",
    "श": "sh",
    "ष": "sh",
    "स": "s",
    "ह": "h",
}

_DEVA_INDEPENDENT_VOWELS: dict[str, str] = {
    "अ": "a",
    "आ": "aa",
    "इ": "i",
    "ई": "ee",
    "उ": "u",
    "ऊ": "oo",
    "ऋ": "ri",
    "ए": "e",
    "ऐ": "ai",
    "ओ": "o",
    "औ": "au",
    "ऑ": "o",
    "ऍ": "e",
    "अं": "an",
    "अः": "ah",
}

_DEVA_MATRAS: dict[str, str] = {
    "ा": "aa",
    "ि": "i",
    "ी": "ee",
    "ु": "u",
    "ू": "oo",
    "ृ": "ri",
    "े": "e",
    "ै": "ai",
    "ो": "o",
    "ौ": "au",
    "ॉ": "o",
    "ॅ": "e",
}

_DEVA_DIGITS: dict[str, str] = {
    "०": "0",
    "१": "1",
    "२": "2",
    "३": "3",
    "४": "4",
    "५": "5",
    "६": "6",
    "७": "7",
    "८": "8",
    "९": "9",
}

_DEVA_VIRAMA = "्"
_DEVA_NUKTA = "़"
_DEVA_ANUSVARA = "ं"
_DEVA_CHANDRABINDU = "ँ"
_DEVA_VISARGA = "ः"

_LABIAL_DEVA = {"प", "फ", "फ़", "ब", "भ", "म"}

# --- Bengali character tables ----------------------------------------------------

_BENG_CONSONANTS: dict[str, str] = {
    "ক": "k",
    "খ": "kh",
    "গ": "g",
    "ঘ": "gh",
    "ঙ": "n",
    "চ": "ch",
    "ছ": "chh",
    "জ": "j",
    "ঝ": "jh",
    "ঞ": "n",
    "ট": "t",
    "ঠ": "th",
    "ড": "d",
    "ড়": "r",
    "ঢ": "dh",
    "ঢ়": "rh",
    "ণ": "n",
    "ত": "t",
    "থ": "th",
    "দ": "d",
    "ধ": "dh",
    "ন": "n",
    "প": "p",
    "ফ": "ph",
    "ব": "b",
    "ভ": "bh",
    "ম": "m",
    "য": "y",
    "য়": "y",
    "র": "r",
    "ল": "l",
    "শ": "sh",
    "ষ": "sh",
    "স": "s",
    "হ": "h",
}

_BENG_INDEPENDENT_VOWELS: dict[str, str] = {
    "অ": "a",
    "আ": "aa",
    "ই": "i",
    "ঈ": "ee",
    "উ": "u",
    "ঊ": "oo",
    "ঋ": "ri",
    "এ": "e",
    "ঐ": "oi",
    "ও": "o",
    "ঔ": "ou",
}

_BENG_MATRAS: dict[str, str] = {
    "া": "aa",
    "ি": "i",
    "ী": "ee",
    "ু": "u",
    "ূ": "oo",
    "ৃ": "ri",
    "ে": "e",
    "ৈ": "oi",
    "ো": "o",
    "ৌ": "ou",
}

_BENG_DIGITS: dict[str, str] = {
    "০": "0",
    "১": "1",
    "২": "2",
    "৩": "3",
    "৪": "4",
    "৫": "5",
    "৬": "6",
    "৭": "7",
    "৮": "8",
    "৯": "9",
}

_BENG_VIRAMA = "্"
_BENG_NUKTA = "়"
_BENG_ANUSVARA = "ং"
_BENG_CHANDRABINDU = "ঁ"
_BENG_VISARGA = "ঃ"
_LABIAL_BENG = {"প", "ফ", "ব", "ভ", "ম"}


def clean_display_name(name: str) -> str:
    """Apply Unicode NFC normalization and collapse extraneous whitespace for display.

    Preserves the original script, casing, and characters without lossy edits.
    """
    nfc = unicodedata.normalize("NFC", name or "")
    cleaned = _ZERO_WIDTH_RE.sub("", nfc)
    # Strip leading/trailing stray punctuation while preserving internal periods/hyphens
    cleaned = cleaned.strip().strip(",;:|।॥")
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


def _strip_honorific_tokens(tokens: list[str]) -> list[str]:
    trimmed = list(tokens)
    while len(trimmed) > 1 and trimmed[0].casefold() in LEADING_HONORIFICS:
        trimmed.pop(0)
    while len(trimmed) > 1 and trimmed[-1].casefold() in TRAILING_HONORIFICS:
        trimmed.pop()
    return trimmed


def normalize_for_matching(name: str, strip_honorifics: bool = False) -> str:
    """Normalize name cleanly for key comparison (NFC, punctuation, whitespace, case).

    Does NOT alter the stored display name.
    """
    nfc = unicodedata.normalize("NFC", name or "")
    no_zw = _ZERO_WIDTH_RE.sub("", nfc)
    no_punct = _PUNCT_RE.sub(" ", no_zw)
    collapsed = _MULTI_SPACE_RE.sub(" ", no_punct).strip()
    if not collapsed:
        return ""
    tokens = [tok.casefold() for tok in collapsed.split(" ") if tok]
    if strip_honorifics:
        tokens = _strip_honorific_tokens(tokens)
    return " ".join(tokens)


def _transliterate_deva_word(word: str) -> str:
    """Transliterate a single Devanagari word into natural Hindi-Roman phonetics."""
    # Group nukta with preceding base character so lookup handles क़/ज़/ड़/फ़ cleanly
    chars: list[str] = []
    for ch in word:
        if ch == _DEVA_NUKTA and chars:
            combined = chars[-1] + ch
            chars[-1] = combined if combined in _DEVA_CONSONANTS else chars[-1]
        elif ch in _DEVA_DIGITS:
            chars.append(_DEVA_DIGITS[ch])
        else:
            chars.append(ch)

    # First pass: parse into phonological units
    # Each unit is ("V", roman_vowel), ("C", roman_cons, raw_cons, has_virama, explicit_matra | None), or ("OTHER", ch)
    units: list[tuple[Any, ...]] = []
    i = 0
    n = len(chars)
    while i < n:
        ch = chars[i]
        # Handle common conjuncts क्ष, त्र, ज्ञ, श्र cleanly
        if (
            i + 2 < n
            and chars[i + 1] == _DEVA_VIRAMA
            and (ch, chars[i + 2]) in {("क", "ष"), ("त", "र"), ("ज", "ञ"), ("श", "र")}
        ):
            conj_map = {
                ("क", "ष"): "ksh",
                ("त", "र"): "tr",
                ("ज", "ञ"): "gy",
                ("श", "र"): "shr",
            }
            cons_roman = conj_map[(ch, chars[i + 2])]
            raw_cons = chars[i + 2]
            i += 3
            has_virama = False
            matra: str | None = None
            if i < n and chars[i] == _DEVA_VIRAMA:
                has_virama = True
                i += 1
            elif i < n and chars[i] in _DEVA_MATRAS:
                matra = _DEVA_MATRAS[chars[i]]
                i += 1
            units.append(["C", cons_roman, raw_cons, has_virama, matra])
            continue

        if ch in _DEVA_INDEPENDENT_VOWELS:
            units.append(["V", _DEVA_INDEPENDENT_VOWELS[ch]])
            i += 1
        elif ch in _DEVA_CONSONANTS:
            cons_roman = _DEVA_CONSONANTS[ch]
            i += 1
            has_virama = False
            matra = None
            if i < n and chars[i] == _DEVA_VIRAMA:
                has_virama = True
                i += 1
            elif i < n and chars[i] in _DEVA_MATRAS:
                matra = _DEVA_MATRAS[chars[i]]
                i += 1
            units.append(["C", cons_roman, ch, has_virama, matra])
        elif ch == _DEVA_ANUSVARA:
            next_is_labial = i + 1 < n and chars[i + 1] in _LABIAL_DEVA
            units.append(["NASAL", "m" if next_is_labial else "n"])
            i += 1
        elif ch == _DEVA_CHANDRABINDU:
            units.append(["NASAL", "n"])
            i += 1
        elif ch == _DEVA_VISARGA:
            units.append(["NASAL", "h"])
            i += 1
        else:
            units.append(["OTHER", ch])
            i += 1

    # Second pass: emit Roman with Hindi schwa deletion
    out: list[str] = []
    u_len = len(units)
    for idx, unit in enumerate(units):
        kind = unit[0]
        if kind == "V":
            out.append(unit[1])
        elif kind == "NASAL":
            out.append(unit[1])
        elif kind == "OTHER":
            out.append(unit[1])
        else:
            _, cons_roman, _raw, has_virama, matra = unit
            out.append(cons_roman)
            if has_virama:
                continue
            if matra is not None:
                out.append(matra)
                continue

            # Inherent schwa ('a'): decide whether to keep or delete
            is_last = idx == u_len - 1
            # Also treat consonant right before only OTHER/end?
            if is_last:
                # Final schwa deletion (रमेश -> ramesh, मोहन -> mohan, सोहन -> sohan)
                # Exception: very short single-consonant token ("म" -> "ma")
                if u_len == 1:
                    out.append("a")
                continue

            prev_unit = units[idx - 1] if idx > 0 else None
            next_unit = units[idx + 1] if idx + 1 < u_len else None

            prev_ends_with_vowel = False
            if prev_unit is not None:
                if prev_unit[0] == "V":
                    prev_ends_with_vowel = True
                elif prev_unit[0] == "C" and not prev_unit[3]:
                    # Had matra or emitted 'a'
                    prev_ends_with_vowel = True

            next_starts_cv_explicit = (
                next_unit is not None
                and next_unit[0] == "C"
                and (not next_unit[3])
                and (next_unit[4] is not None)
            )
            # Example: अमलान -> अ(V), म(C, no matra), ला(C, matra='aa'), न(C)
            # Here prev is V and next is C with matra 'aa' -> schwa deleted -> amlan!
            if prev_ends_with_vowel and next_starts_cv_explicit:
                continue

            out.append("a")

    return "".join(out)


def _transliterate_bengali_word(word: str) -> str:
    """Transliterate a single Bengali word into Latin phonetics."""
    chars: list[str] = []
    for ch in word:
        if ch == _BENG_NUKTA and chars:
            combined = chars[-1] + ch
            chars[-1] = combined if combined in _BENG_CONSONANTS else chars[-1]
        elif ch in _BENG_DIGITS:
            chars.append(_BENG_DIGITS[ch])
        else:
            chars.append(ch)

    units: list[list[Any]] = []
    i = 0
    n = len(chars)
    while i < n:
        ch = chars[i]
        if ch in _BENG_INDEPENDENT_VOWELS:
            units.append(["V", _BENG_INDEPENDENT_VOWELS[ch]])
            i += 1
        elif ch in _BENG_CONSONANTS:
            cons_roman = _BENG_CONSONANTS[ch]
            i += 1
            has_virama = False
            matra: str | None = None
            # Handle y-phala (্য) minimally: after initial consonant keep e/y
            if i < n and chars[i] == _BENG_VIRAMA:
                has_virama = True
                i += 1
            elif i < n and chars[i] in _BENG_MATRAS:
                matra = _BENG_MATRAS[chars[i]]
                i += 1
            units.append(["C", cons_roman, ch, has_virama, matra])
        elif ch == _BENG_ANUSVARA:
            next_is_labial = i + 1 < n and chars[i + 1] in _LABIAL_BENG
            units.append(["NASAL", "m" if next_is_labial else "n"])
            i += 1
        elif ch == _BENG_CHANDRABINDU:
            units.append(["NASAL", "n"])
            i += 1
        elif ch == _BENG_VISARGA:
            units.append(["NASAL", "h"])
            i += 1
        else:
            units.append(["OTHER", ch])
            i += 1

    out: list[str] = []
    u_len = len(units)
    for idx, unit in enumerate(units):
        kind = unit[0]
        if kind in ("V", "NASAL", "OTHER"):
            out.append(unit[1])
            continue
        _, cons_roman, _raw, has_virama, matra = unit
        out.append(cons_roman)
        if has_virama:
            continue
        if matra is not None:
            out.append(matra)
            continue
        if idx == u_len - 1 and u_len > 1:
            continue
        prev_unit = units[idx - 1] if idx > 0 else None
        next_unit = units[idx + 1] if idx + 1 < u_len else None
        prev_vowel = prev_unit is not None and (
            prev_unit[0] == "V" or (prev_unit[0] == "C" and not prev_unit[3])
        )
        next_explicit = (
            next_unit is not None
            and next_unit[0] == "C"
            and (not next_unit[3])
            and (next_unit[4] is not None)
        )
        if prev_vowel and next_explicit:
            continue
        out.append("a")
    return "".join(out)


def transliterate_to_roman(text: str) -> str:
    """Transliterate Devanagari and Bengali text into normalized lowercase Roman text.

    Latin words pass through lowercased with preserved word boundaries.
    """
    normalized = unicodedata.normalize("NFC", text or "")
    normalized = _ZERO_WIDTH_RE.sub("", normalized)
    normalized = _PUNCT_RE.sub(" ", normalized)
    words = [w for w in _MULTI_SPACE_RE.sub(" ", normalized).strip().split(" ") if w]
    result_words: list[str] = []
    for word in words:
        if _DEVANAGARI_CHAR_RE.search(word):
            result_words.append(_transliterate_deva_word(word).casefold())
        elif _BENGALI_CHAR_RE.search(word):
            result_words.append(_transliterate_bengali_word(word).casefold())
        else:
            result_words.append(word.casefold())
    return " ".join(w for w in result_words if w)


def canonical_roman_key(roman_text: str) -> str:
    """Normalize common, unambiguous Indian-Roman spelling variants.

    Examples:
    - deepak / dipak -> dipak
    - peeyush / piyush -> piyush
    - lakshmi / laxmi -> lakshmi
    - aalok / alok -> alok
    - suneel / sunil -> sunil
    - tiwari / tiwary -> tivari
    - double letters: mittal -> mital, siddharth -> sidharth (keeps distinct names distinct)
    """
    text = (roman_text or "").strip().casefold()
    if not text:
        return ""
    tokens: list[str] = []
    for tok in text.split():
        t = tok
        # Common Indian spelling conventions that do NOT change identity
        t = t.replace("x", "ksh")
        t = t.replace("ee", "i").replace("ii", "i")
        t = t.replace("oo", "u").replace("uu", "u")
        t = t.replace("aa", "a")
        t = t.replace("w", "v")
        t = t.replace("ph", "f")
        t = t.replace("q", "k")
        if len(t) > 2 and t.endswith("y"):
            t = t[:-1] + "i"
        # Collapse double consonants/vowels into single character
        deduped: list[str] = []
        for ch in t:
            if not deduped or deduped[-1] != ch:
                deduped.append(ch)
        tokens.append("".join(deduped))
    return " ".join(tokens)


def ambiguous_roman_key(roman_text: str) -> str:
    """Looser phonetic key ONLY for MEDIUM-confidence human confirmation prompts.

    Captures genuine transliteration ambiguities such as:
    - v/b (Vinod vs Binod, Vijay vs Bijay)
    - sh/s (Vikas vs Vikash, Ashish vs Asis)
    - z/j (Raza vs Raja, Zakir vs Jakir)
    - au/ou/o (Gaurav vs Gourav vs Gorav)
    - chh/ch (Chhatra vs Chatra)
    - internal weak schwa omission in 3+ syllable words (Amalan vs Amlan, Kamalesh vs Kamlesh)
    Never used for automatic HIGH-confidence merging!
    """
    base = canonical_roman_key(roman_text)
    if not base:
        return ""
    tokens: list[str] = []
    for tok in base.split():
        t = tok
        t = t.replace("chh", "ch")
        t = t.replace("sh", "s")
        t = t.replace("b", "v")
        t = t.replace("z", "j")
        t = t.replace("ou", "au").replace("au", "o")
        # Strip weak internal 'a' between consonants in >=5-char words (e.g. kamalesh -> kamlesh)
        if len(t) >= 5:
            chars = list(t)
            filtered = [chars[0]]
            for idx in range(1, len(chars) - 1):
                if (
                    chars[idx] == "a"
                    and chars[idx - 1] not in "aeiou"
                    and chars[idx + 1] not in "aeiou"
                ):
                    continue
                filtered.append(chars[idx])
            filtered.append(chars[-1])
            t = "".join(filtered)
        tokens.append(t)
    return " ".join(tokens)


@dataclass
class NameSignature:
    """All normalized matching forms computed from an input or stored name."""

    original_display: str
    exact_folded: str
    honorific_stripped: str
    roman_raw: str
    roman_canonical: str
    roman_ambiguous: str
    first_token_canonical: str
    tokens_canonical: list[str] = field(default_factory=list)
    attached_ji_roman: str = ""


def build_name_signature(name: str) -> NameSignature:
    """Compute normalized, honorific-stripped, and transliterated signatures."""
    display = clean_display_name(name)
    exact_folded = normalize_for_matching(display, strip_honorifics=False)
    stripped = normalize_for_matching(display, strip_honorifics=True) or exact_folded
    roman_raw = transliterate_to_roman(stripped)
    roman_canonical = canonical_roman_key(roman_raw)
    roman_ambiguous = ambiguous_roman_key(roman_raw)
    tokens_canon = [t for t in roman_canonical.split() if t]
    first_token = tokens_canon[0] if tokens_canon else ""

    attached_ji = ""
    if len(tokens_canon) == 1:
        single = tokens_canon[0]
        if single.endswith("ji") and len(single) > 3:
            attached_ji = single[:-2]

    return NameSignature(
        original_display=display,
        exact_folded=exact_folded,
        honorific_stripped=stripped,
        roman_raw=roman_raw,
        roman_canonical=roman_canonical,
        roman_ambiguous=roman_ambiguous,
        first_token_canonical=first_token,
        tokens_canonical=tokens_canon,
        attached_ji_roman=attached_ji,
    )


def resolve_customer_from_records(
    extracted_name: str,
    customers: list[dict[str, Any]],
    aliases: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resolve an extracted customer name against existing customers and aliases.

    Returns a dictionary with:
    - extracted_name: cleaned original name
    - normalized_name: exact_folded form
    - transliterated_name: roman_canonical form
    - confidence: "HIGH" | "MEDIUM" | "LOW"
    - status: "existing_match" | "alias_match" | "needs_confirmation" | "ambiguous_candidates" | "new_customer"
    - reason: human-readable explanation
    - matched_customer: customer dict (when HIGH) or primary suggested candidate (when MEDIUM)
    - candidates: list of candidate customer dicts
    """
    sig = build_name_signature(extracted_name)
    if not sig.exact_folded:
        return {
            "extracted_name": "",
            "normalized_name": "",
            "transliterated_name": "",
            "confidence": "LOW",
            "status": "new_customer",
            "reason": "Customer name is empty.",
            "matched_customer": None,
            "candidates": [],
        }

    cust_by_id: dict[int, dict[str, Any]] = {int(c["id"]): c for c in customers}
    cust_sigs: dict[int, NameSignature] = {
        int(c["id"]): build_name_signature(str(c["name"])) for c in customers
    }

    aliases = aliases or []
    alias_records: list[tuple[dict[str, Any], NameSignature]] = []
    for al in aliases:
        cid = int(al["customer_id"])
        if cid in cust_by_id:
            al_name = str(al.get("alias_name") or al.get("normalized_alias") or "")
            alias_records.append((al, build_name_signature(al_name)))

    # 1. Exact primary customer name match (case-insensitive / NFC / spacing)
    exact_cust_ids = [
        cid for cid, csig in cust_sigs.items() if csig.exact_folded == sig.exact_folded
    ]
    if len(exact_cust_ids) == 1:
        matched = cust_by_id[exact_cust_ids[0]]
        return {
            "extracted_name": sig.original_display,
            "normalized_name": sig.exact_folded,
            "transliterated_name": sig.roman_canonical,
            "confidence": "HIGH",
            "status": "existing_match",
            "reason": f"Exact customer match for '{matched['name']}'.",
            "matched_customer": matched,
            "candidates": [matched],
        }

    # 2. Exact confirmed alias match
    exact_alias_cids: list[int] = []
    for al, asig in alias_records:
        norm_stored = str(al.get("normalized_alias") or "").casefold()
        if asig.exact_folded == sig.exact_folded or norm_stored == sig.exact_folded:
            cid = int(al["customer_id"])
            if cid not in exact_alias_cids:
                exact_alias_cids.append(cid)
    if len(exact_alias_cids) == 1:
        matched = cust_by_id[exact_alias_cids[0]]
        return {
            "extracted_name": sig.original_display,
            "normalized_name": sig.exact_folded,
            "transliterated_name": sig.roman_canonical,
            "confidence": "HIGH",
            "status": "alias_match",
            "reason": f"Matched confirmed alias for '{matched['name']}'.",
            "matched_customer": matched,
            "candidates": [matched],
        }

    # 3. Honorific-stripped exact match (e.g., "Ramesh ji" -> "Ramesh", "रमेश जी" -> "रमेश")
    stripped_cids: list[int] = []
    for cid, csig in cust_sigs.items():
        if csig.honorific_stripped == sig.honorific_stripped and sig.honorific_stripped:
            if cid not in stripped_cids:
                stripped_cids.append(cid)
    for al, asig in alias_records:
        if asig.honorific_stripped == sig.honorific_stripped and sig.honorific_stripped:
            cid = int(al["customer_id"])
            if cid not in stripped_cids:
                stripped_cids.append(cid)

    if len(stripped_cids) == 1:
        matched = cust_by_id[stripped_cids[0]]
        return {
            "extracted_name": sig.original_display,
            "normalized_name": sig.exact_folded,
            "transliterated_name": sig.roman_canonical,
            "confidence": "HIGH",
            "status": "existing_match",
            "reason": f"Matched '{matched['name']}' after normalizing honorifics.",
            "matched_customer": matched,
            "candidates": [matched],
        }
    if len(stripped_cids) > 1:
        cands = [cust_by_id[cid] for cid in stripped_cids]
        return {
            "extracted_name": sig.original_display,
            "normalized_name": sig.exact_folded,
            "transliterated_name": sig.roman_canonical,
            "confidence": "MEDIUM",
            "status": "ambiguous_candidates",
            "reason": f"Multiple existing customers match '{sig.original_display}'. Please choose one.",
            "matched_customer": cands[0],
            "candidates": cands,
        }

    # 4. Canonical transliteration match (e.g. "रमेश" <-> "Ramesh", "सुरेश जी" <-> "Suresh")
    canon_cids: list[int] = []
    if sig.roman_canonical:
        for cid, csig in cust_sigs.items():
            if csig.roman_canonical == sig.roman_canonical:
                if cid not in canon_cids:
                    canon_cids.append(cid)
        for al, asig in alias_records:
            if asig.roman_canonical == sig.roman_canonical:
                cid = int(al["customer_id"])
                if cid not in canon_cids:
                    canon_cids.append(cid)

    if len(canon_cids) == 1:
        matched = cust_by_id[canon_cids[0]]
        return {
            "extracted_name": sig.original_display,
            "normalized_name": sig.exact_folded,
            "transliterated_name": sig.roman_canonical,
            "confidence": "HIGH",
            "status": "existing_match",
            "reason": f"Matched transliteration of existing customer '{matched['name']}'.",
            "matched_customer": matched,
            "candidates": [matched],
        }
    if len(canon_cids) > 1:
        cands = [cust_by_id[cid] for cid in canon_cids]
        return {
            "extracted_name": sig.original_display,
            "normalized_name": sig.exact_folded,
            "transliterated_name": sig.roman_canonical,
            "confidence": "MEDIUM",
            "status": "ambiguous_candidates",
            "reason": f"Multiple existing customers share the name '{sig.roman_canonical}'. Please choose one.",
            "matched_customer": cands[0],
            "candidates": cands,
        }

    # 5. MEDIUM confidence checks (require explicit user confirmation, NEVER auto-merge):
    #    5a. Ambiguous transliteration key (v/b, sh/s, z/j, au/ou, weak medial schwa)
    #    5b. Attached '-ji' fallback ("Ramji" when "Ram" exists)
    #    5c. Single-token first-name match against a multi-word customer (or vice versa)
    medium_cids: list[int] = []
    medium_reasons: list[str] = []

    if sig.roman_ambiguous and len(sig.roman_ambiguous) >= 3:
        for cid, csig in cust_sigs.items():
            if csig.roman_ambiguous == sig.roman_ambiguous and cid not in medium_cids:
                medium_cids.append(cid)
                medium_reasons.append("ambiguous transliteration")
        for al, asig in alias_records:
            if asig.roman_ambiguous == sig.roman_ambiguous:
                cid = int(al["customer_id"])
                if cid not in medium_cids:
                    medium_cids.append(cid)
                    medium_reasons.append("ambiguous alias transliteration")

    if sig.attached_ji_roman:
        for cid, csig in cust_sigs.items():
            if csig.roman_canonical == sig.attached_ji_roman and cid not in medium_cids:
                medium_cids.append(cid)
                medium_reasons.append("possible '-ji' suffix")

    # Multi-word vs single-word first name check (strict exact token match, >= 3 chars)
    if sig.first_token_canonical and len(sig.first_token_canonical) >= 3:
        for cid, csig in cust_sigs.items():
            if (
                len(sig.tokens_canonical) == 1
                and len(csig.tokens_canonical) > 1
                and csig.first_token_canonical == sig.first_token_canonical
            ) or (
                len(sig.tokens_canonical) > 1
                and len(csig.tokens_canonical) == 1
                and sig.first_token_canonical == csig.first_token_canonical
            ):
                if cid not in medium_cids:
                    medium_cids.append(cid)
                    medium_reasons.append("first-name match")

    if medium_cids:
        cands = [cust_by_id[cid] for cid in medium_cids]
        return {
            "extracted_name": sig.original_display,
            "normalized_name": sig.exact_folded,
            "transliterated_name": sig.roman_canonical,
            "confidence": "MEDIUM",
            "status": "needs_confirmation",
            "reason": (
                f"Possible existing customer match ({', '.join(dict.fromkeys(medium_reasons))}): "
                f"{', '.join(c['name'] for c in cands[:3])}. Please confirm before saving."
            ),
            "matched_customer": cands[0],
            "candidates": cands,
        }

    # 6. LOW confidence: safe to create a new customer
    return {
        "extracted_name": sig.original_display,
        "normalized_name": sig.exact_folded,
        "transliterated_name": sig.roman_canonical,
        "confidence": "LOW",
        "status": "new_customer",
        "reason": f"No existing match for '{sig.original_display}'. A new customer account will be created.",
        "matched_customer": None,
        "candidates": [],
    }


def find_duplicate_customer_candidates(
    customers: list[dict[str, Any]],
    aliases: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Identify existing duplicate customer groups (e.g. 'सोहन' and 'Sohan') for manual review.

    Never merges records automatically; groups customers sharing canonical or ambiguous
    transliteration keys so the shopkeeper can review and resolve them safely.
    """
    canon_groups: dict[str, list[dict[str, Any]]] = {}
    for c in customers:
        sig = build_name_signature(str(c["name"]))
        key = sig.roman_canonical or sig.exact_folded
        if not key:
            continue
        canon_groups.setdefault(key, []).append(c)

    duplicates: list[dict[str, Any]] = []
    seen_pair_keys: set[tuple[int, ...]] = set()

    for key, members in canon_groups.items():
        if len(members) > 1:
            sorted_m = sorted(members, key=lambda m: int(m["id"]))
            id_tuple = tuple(int(m["id"]) for m in sorted_m)
            seen_pair_keys.add(id_tuple)
            duplicates.append(
                {
                    "group_key": key,
                    "confidence": "HIGH",
                    "reason": f"Same canonical name ('{key}') across scripts or honorifics.",
                    "customers": sorted_m,
                }
            )

    ambig_groups: dict[str, list[dict[str, Any]]] = {}
    for c in customers:
        sig = build_name_signature(str(c["name"]))
        key = sig.roman_ambiguous
        if key and len(key) >= 3:
            ambig_groups.setdefault(key, []).append(c)

    for key, members in ambig_groups.items():
        if len(members) > 1:
            sorted_m = sorted(members, key=lambda m: int(m["id"]))
            id_tuple = tuple(int(m["id"]) for m in sorted_m)
            if id_tuple in seen_pair_keys:
                continue
            seen_pair_keys.add(id_tuple)
            duplicates.append(
                {
                    "group_key": key,
                    "confidence": "MEDIUM",
                    "reason": f"Similar transliteration ('{key}'). Verify before merging.",
                    "customers": sorted_m,
                }
            )

    # Also detect if any customer's name canonically matches an alias owned by another customer
    if aliases:
        cust_by_id = {int(c["id"]): c for c in customers}
        sigs_by_id = {int(c["id"]): build_name_signature(str(c["name"])) for c in customers}
        for al in aliases:
            owner_id = int(al["customer_id"])
            al_sig = build_name_signature(str(al.get("alias_name") or ""))
            if not al_sig.roman_canonical:
                continue
            for cid, csig in sigs_by_id.items():
                if cid == owner_id:
                    continue
                if csig.roman_canonical == al_sig.roman_canonical:
                    pair = tuple(sorted([owner_id, cid]))
                    if pair in seen_pair_keys:
                        continue
                    seen_pair_keys.add(pair)
                    duplicates.append(
                        {
                            "group_key": al_sig.roman_canonical,
                            "confidence": "HIGH",
                            "reason": f"Customer '{cust_by_id[cid]['name']}' matches alias '{al['alias_name']}' of '{cust_by_id[owner_id]['name']}'.",
                            "customers": [cust_by_id[pair[0]], cust_by_id[pair[1]]],
                        }
                    )

    return duplicates
