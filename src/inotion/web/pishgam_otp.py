"""Send OTP delivery requests to Pishgam Rayan SMS API (REST).

مستندات رسمی: https://smsapi.pishgamrayan.com/swagger/ … بخش «ارسال پیامک OTP».

آدرس و بدنهٔ JSON باید دقیقاً مطابق Swagger پنل شما باشد. این ماژول:
- ``INOTION_PISHGAM_OTP_URL``: آدرس کامل متد OTP از Swagger (مثلاً ``https://smsapi.pishgamrayan.com/...``)
- ``INOTION_PISHGAM_TOKEN``: توکن (پیش‌فرض: هدر ``Authorization: Bearer <token>``)
- ``INOTION_PISHGAM_BODY_TEMPLATE_JSON``: اختیاری — رشتهٔ JSON با جایگزین‌های ``__MOBILE__`` و ``__CODE__``
- ``INOTION_PISHGAM_TOKEN_QUERY_PARAM``: اختیاری — نام پارامتر query؛ مقدار = ``INOTION_PISHGAM_TOKEN`` (برای APIهای بدون Bearer)
- ``INOTION_PISHGAM_SKIP_AUTH_HEADER``: اختیاری — ``1`` برای ارسال بدون هدر توکن (معمولاً همراه query)
- ``INOTION_PISHGAM_AUTH_HEADER`` / ``INOTION_PISHGAM_AUTH_SCHEME``: هدر غیر استاندارد (مثلاً ``X-API-Key`` و scheme خالی)

اگر ``INOTION_PISHGAM_BODY_TEMPLATE_JSON`` خالی باشد و ``INOTION_PISHGAM_TEMPLATE_ID`` عدد معتبر باشد،
یک بدنهٔ نمونهٔ «الگو + پارامتر کد» ساخته می‌شود (در صورت تفاوت با API واقعی، حتماً قالب JSON را در env ست کنید).
"""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.parse import quote

import httpx


def _auth_headers() -> dict[str, str]:
    if os.environ.get("INOTION_PISHGAM_SKIP_AUTH_HEADER", "").strip().lower() in (
        "1",
        "true",
        "yes",
    ):
        return {}
    token = os.environ.get("INOTION_PISHGAM_TOKEN", "").strip()
    header_name = os.environ.get("INOTION_PISHGAM_AUTH_HEADER", "Authorization").strip() or "Authorization"
    scheme = os.environ.get("INOTION_PISHGAM_AUTH_SCHEME", "Bearer").strip()
    if header_name.lower() == "authorization" and (not scheme or scheme.lower() == "bearer"):
        return {"Authorization": f"Bearer {token}"}
    # scheme خالی → فقط مقدار توکن در هدر (مثلاً Api-Key: <token>)
    return {header_name: f"{scheme} {token}".strip() if scheme else token}


def _url_with_query_token(url: str, token: str) -> str:
    """اگر INOTION_PISHGAM_TOKEN_QUERY_PARAM ست باشد، توکن به query اضافه می‌شود (برای APIهایی که Bearer ندارند)."""
    param = os.environ.get("INOTION_PISHGAM_TOKEN_QUERY_PARAM", "").strip()
    if not param or not token:
        return url
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}{quote(param, safe='')}={quote(token, safe='')}"


def _build_json_body(mobile: str, code: str) -> Any:
    raw = os.environ.get("INOTION_PISHGAM_BODY_TEMPLATE_JSON", "").strip()
    if raw:
        replaced = raw.replace("__MOBILE__", mobile).replace("__CODE__", code)
        try:
            return json.loads(replaced)
        except json.JSONDecodeError as e:
            raise ValueError(
                f"INOTION_PISHGAM_BODY_TEMPLATE_JSON is not valid JSON after substitution: {e}"
            ) from e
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
    url = _url_with_query_token(url, token)

    extra_headers_raw = os.environ.get("INOTION_PISHGAM_EXTRA_HEADERS_JSON", "").strip()
    headers: dict[str, str] = {"Content-Type": "application/json", "Accept": "application/json"}
    headers.update(_auth_headers())
    if extra_headers_raw:
        try:
            headers.update({str(k): str(v) for k, v in json.loads(extra_headers_raw).items()})
        except json.JSONDecodeError as e:
            return False, f"INOTION_PISHGAM_EXTRA_HEADERS_JSON invalid JSON: {e}"

    try:
        body = _build_json_body(mobile, code)
    except ValueError as e:
        return False, str(e)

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


async def send_sms(phone: str, message: str, timeout: float = 10.0) -> bool:
    """
    Send an arbitrary SMS (not OTP) via Pishgam API.
    Uses the same URL/token/headers as OTP but with a plain text body.
    Returns True on success, False on failure.
    Requires INOTION_PISHGAM_OTP_URL and INOTION_PISHGAM_TOKEN to be set.
    """
    url = os.environ.get("INOTION_PISHGAM_OTP_URL", "").strip()
    token = os.environ.get("INOTION_PISHGAM_TOKEN", "").strip()
    if not url or not token:
        return False

    headers = {**_auth_headers(), "Content-Type": "application/json"}
    extra_raw = os.environ.get("INOTION_PISHGAM_EXTRA_HEADERS_JSON", "").strip()
    if extra_raw:
        try:
            headers.update(json.loads(extra_raw))
        except (json.JSONDecodeError, TypeError):
            pass

    # Generic body — providers typically accept a "text" field for plain SMS
    body: dict[str, Any] = {
        "mobileNumber": phone,
        "text": message,
    }
    template_id_raw = os.environ.get("INOTION_PISHGAM_TEMPLATE_ID", "").strip()
    if template_id_raw.isdigit():
        body["templateId"] = int(template_id_raw)

    method = os.environ.get("INOTION_PISHGAM_HTTP_METHOD", "POST").strip().upper() or "POST"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(method, url, headers=headers, json=body)
        return resp.status_code < 400
    except Exception:  # noqa: BLE001
        return False
