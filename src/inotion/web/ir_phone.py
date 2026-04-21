"""Normalize Iranian mobile numbers for SMS login (09xxxxxxxxx)."""

from __future__ import annotations


def normalize_ir_mobile(raw: str) -> str | None:
    digits = "".join(c for c in raw if c.isdigit())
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
