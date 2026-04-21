"""Send OTP via Pishgam Rayan SMS API v2.2
Docs: https://smsapi.pishgamrayan.com (راهنمای وب‌سرویس پیشگام رایان)

Endpoint : POST https://smsapi.pishgamrayan.com/Messages/SendOtp
Auth     : Authorization: <TOKEN>   (NO "Bearer" prefix per docs)
Success  : response body statusCode == 32

Required env variables:
  INOTION_PISHGAM_TOKEN          – API token from the panel
  INOTION_PISHGAM_OTP_ID         – otpId of the OTP template (e.g. 100481)
  INOTION_PISHGAM_SENDER_NUMBER  – your SMS line number (e.g. 50003XXXXX)

Optional env variables:
  INOTION_PISHGAM_FAIL_TEXT_MARKERS  – comma-separated substrings that indicate
                                        failure even on HTTP 200
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)

BASE_URL = "https://smsapi.pishgamrayan.com"
OTP_ENDPOINT = f"{BASE_URL}/Messages/SendOtp"

# statusCode == 32 means "OTP SMS sent" per official docs
OTP_SUCCESS_STATUS = 32


def _to_pishgam_number(phone: str) -> str:
    """Convert 09XXXXXXXXX (iNotion internal format) to 989XXXXXXXXX (Pishgam format)."""
    digits = "".join(c for c in phone if c.isdigit())
    if digits.startswith("09") and len(digits) == 11:
        return "98" + digits[1:]       # 09121234567 → 989121234567
    if digits.startswith("989") and len(digits) == 12:
        return digits                  # already correct
    if digits.startswith("98") and len(digits) == 12:
        return digits
    # Fallback — return as-is, Pishgam will reject it with statusCode 30
    return digits


def send_otp_sms(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
    """
    Send an OTP code to `mobile` via Pishgam /Messages/SendOtp.

    Returns (success: bool, detail: str).
    `mobile` is expected in 09XXXXXXXXX format (as returned by normalize_ir_mobile).
    """
    token = os.environ.get("INOTION_PISHGAM_TOKEN", "").strip()
    otp_id_raw = os.environ.get("INOTION_PISHGAM_OTP_ID", "").strip()
    sender_number = os.environ.get("INOTION_PISHGAM_SENDER_NUMBER", "").strip()

    if not token:
        return False, "INOTION_PISHGAM_TOKEN is not set."
    if not otp_id_raw or not otp_id_raw.isdigit():
        return False, "INOTION_PISHGAM_OTP_ID is not set or is not a number."
    if not sender_number:
        return False, "INOTION_PISHGAM_SENDER_NUMBER is not set."

    recipient = _to_pishgam_number(mobile)
    otp_id = int(otp_id_raw)

    # Template "کد ورود به پنل {0}" → parameters = [code]
    body: dict[str, Any] = {
        "otpId": otp_id,
        "parameters": [code],
        "senderNumber": sender_number,
        "recipientNumbers": [recipient],
    }

    headers = {
        # Pishgam docs: Authorization: <token>  (no Bearer prefix)
        "Authorization": token,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    logger.info(
        "Sending Pishgam OTP",
        extra={"recipient": recipient, "otpId": otp_id},
    )

    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(OTP_ENDPOINT, headers=headers, json=body)
    except httpx.RequestError as exc:
        return False, f"Network error: {exc}"

    raw = (resp.text or "")[:800]

    if resp.status_code >= 400:
        return False, f"HTTP {resp.status_code}: {raw}"

    # Parse statusCode from body
    try:
        data = resp.json()
        status_code = int(data.get("statusCode", -1))
    except (ValueError, KeyError, TypeError):
        status_code = -1

    if status_code == OTP_SUCCESS_STATUS:
        logger.info("Pishgam OTP sent OK", extra={"statusCode": status_code})
        return True, f"statusCode={status_code} (OK)"

    # Check optional failure text markers
    fail_raw = os.environ.get("INOTION_PISHGAM_FAIL_TEXT_MARKERS", "").strip()
    if fail_raw:
        low = raw.lower()
        for m in fail_raw.lower().split(","):
            m = m.strip()
            if m and m in low:
                return False, f"Provider body indicates failure (marker={m!r}): {raw}"

    logger.warning("Pishgam OTP non-success", extra={"statusCode": status_code, "body": raw[:300]})
    return False, f"statusCode={status_code}: {raw[:300]}"


async def send_sms(phone: str, message: str, timeout: float = 10.0) -> bool:
    """
    Send a plain SMS (not OTP) via Pishgam /Messages/Send.
    Used for Daily Digest and similar notifications.
    Returns True on success (statusCode in {1, 2}).
    """
    token = os.environ.get("INOTION_PISHGAM_TOKEN", "").strip()
    sender_number = os.environ.get("INOTION_PISHGAM_SENDER_NUMBER", "").strip()
    if not token or not sender_number:
        return False

    recipient = _to_pishgam_number(phone)
    body: dict[str, Any] = {
        "senderNumber": sender_number,
        "messageBodies": [message[:160]],
        "recipientNumbers": [recipient],
    }
    headers = {
        "Authorization": token,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{BASE_URL}/Messages/Send", headers=headers, json=body)
        data = resp.json()
        return int(data.get("statusCode", -1)) in {1, 2}
    except Exception:  # noqa: BLE001
        return False
