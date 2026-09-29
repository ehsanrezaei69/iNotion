"""Normalize Iranian mobile numbers for SMS login (09xxxxxxxxx)."""

from __future__ import annotations

# Persian (U+06F0–U+06F9) and Arabic-Indic (U+0660–U+0669) → ASCII.
_DIGIT_MAP = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)
_INVISIBLE = str.maketrans("", "", "\u200c\u200d\u200e\u200f\ufeff")


def normalize_ir_mobile(raw: str) -> str | None:
    ascii_raw = (raw or "").translate(_DIGIT_MAP)
    digits = "".join(c for c in ascii_raw if "0" <= c <= "9")
    if not digits:
        return None
    if digits.startswith("0098"):
        digits = digits[4:]
    elif digits.startswith("98") and len(digits) >= 12:
        digits = digits[2:]
    if len(digits) == 10 and digits[0] == "9":
        digits = "0" + digits
    if len(digits) == 11 and digits.startswith("09"):
        return digits
    return None


def normalize_otp_code(raw: str) -> str:
    """OTP entry: Persian/Arabic digits become ASCII; spaces and bidi marks drop."""
    text = (raw or "").translate(_DIGIT_MAP).translate(_INVISIBLE)
    return "".join(text.split())
