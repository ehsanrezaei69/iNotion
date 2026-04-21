"""Send OTP delivery requests to Pishgam Rayan SMS API (REST).

مستندات رسمی: https://smsapi.pishgamrayan.com/swagger/ … بخش «ارسال پیامک OTP».

آدرس و بدنهٔ JSON باید دقیقاً مطابق Swagger پنل شما باشد. این ماژول:
- ``INOTION_PISHGAM_OTP_URL``: آدرس کامل متد OTP از Swagger (مثلاً ``https://smsapi.pishgamrayan.com/...``)
- ``INOTION_PISHGAM_TOKEN``: توکن (پیش‌فرض: هدر ``Authorization: Bearer <token>``)
- ``INOTION_PISHGAM_BODY_TEMPLATE_JSON``: اختیاری — رشتهٔ JSON با جایگزین‌های ``__MOBILE__`` و ``__CODE__``

اگر ``INOTION_PISHGAM_BODY_TEMPLATE_JSON`` خالی باشد و ``INOTION_PISHGAM_TEMPLATE_ID`` عدد معتبر باشد،
یک بدنهٔ نمونهٔ «الگو + پارامتر کد» ساخته می‌شود (در صورت تفاوت با API واقعی، حتماً قالب JSON را در env ست کنید).
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx


def _auth_headers() -> dict[str, str]:
    token = os.environ.get("INOTION_PISHGAM_TOKEN", "").strip()
    header_name = os.environ.get("INOTION_PISHGAM_AUTH_HEADER", "Authorization").strip() or "Authorization"
    scheme = os.environ.get("INOTION_PISHGAM_AUTH_SCHEME", "Bearer").strip() or "Bearer"
    if header_name.lower() == "authorization" and scheme.lower() == "bearer":
        return {"Authorization": f"Bearer {token}"}
    return {header_name: f"{scheme} {token}".strip() if scheme else token}


def _build_json_body(mobile: str, code: str) -> Any:
    raw = os.environ.get("INOTION_PISHGAM_BODY_TEMPLATE_JSON", "").strip()
    if raw:
        replaced = raw.replace("__MOBILE__", mobile).replace("__CODE__", code)
        return json.loads(replaced)
    tid = os.environ.get("INOTION_PISHGAM_TEMPLATE_ID", "").strip()
    if tid.isdigit():
        return {
            "mobileNumber": mobile,
            "templateId": int(tid),
            "parameters": [{"name": "Code", "value": code}],
        }
    if tid:
        return {
            "mobileNumber": mobile,
            "templateId": tid,
            "parameters": [{"name": "Code", "value": code}],
        }
    return {
        "mobile": mobile,
        "code": code,
    }


def send_otp_sms(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
    """
    POST JSON to ``INOTION_PISHGAM_OTP_URL``. Returns (success, detail for logs / errors).
    """
    url = os.environ.get("INOTION_PISHGAM_OTP_URL", "").strip()
    if not url:
        return False, "INOTION_PISHGAM_OTP_URL is not set (copy full OTP endpoint URL from Swagger)."
    token = os.environ.get("INOTION_PISHGAM_TOKEN", "").strip()
    if not token:
        return False, "INOTION_PISHGAM_TOKEN is not set."

    extra_headers_raw = os.environ.get("INOTION_PISHGAM_EXTRA_HEADERS_JSON", "").strip()
    headers: dict[str, str] = {"Content-Type": "application/json", "Accept": "application/json"}
    headers.update(_auth_headers())
    if extra_headers_raw:
        headers.update({str(k): str(v) for k, v in json.loads(extra_headers_raw).items()})

    body = _build_json_body(mobile, code)
    method = os.environ.get("INOTION_PISHGAM_HTTP_METHOD", "POST").strip().upper() or "POST"

    with httpx.Client(timeout=timeout) as client:
        resp = client.request(method, url, headers=headers, json=body)

    text = (resp.text or "")[:800]
    if resp.status_code >= 400:
        return False, f"HTTP {resp.status_code}: {text}"

    fail_raw = os.environ.get("INOTION_PISHGAM_FAIL_TEXT_MARKERS", "").strip()
    if fail_raw:
        low = text.lower()
        for m in fail_raw.lower().split(","):
            m = m.strip()
            if m and m in low:
                return False, f"provider body may indicate failure: {text}"

    return True, f"HTTP {resp.status_code} {text[:200]}".strip()
