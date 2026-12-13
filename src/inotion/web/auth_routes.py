from __future__ import annotations

import hmac
import hashlib
import logging
import math
import os
import secrets
import smtplib
import base64
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, TypeVar

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from inotion.calendar_google import build_web_flow
from inotion.paths import client_secret_path
from inotion.repository import Repository
from inotion.web import settings_web
from inotion.web.ir_phone import normalize_ir_mobile, normalize_otp_code
from inotion.web import pishgam_otp

router = APIRouter(prefix="/api/auth", tags=["auth"])
logger = logging.getLogger(__name__)

T = TypeVar("T")

MSG_TOO_MANY = "تعداد درخواست‌ها زیاد است؛ چند دقیقه بعد دوباره تلاش کنید"
MSG_OTP_LOCKED = "تعداد تلاش بیش از حد است؛ کد جدید بگیرید"
MSG_SMS_FAILED = "ارسال پیامک ناموفق بود؛ کمی بعد دوباره تلاش کنید"
MSG_EMAIL_FAILED = "ارسال ایمیل ناموفق بود؛ کمی بعد دوباره تلاش کنید"
# فرانت (web-glass/AuthGate) با همین متن تشخیص می‌دهد که باید فیلد نام را نشان دهد.
MSG_NAME_REQUIRED = "نام کامل الزامی است"
OTP_MAX_ATTEMPTS = 5

# (limit, window_seconds)
REQUEST_PER_IDENTITY = (5, 600)
REQUEST_PER_IP = (20, 600)
VERIFY_PER_IP = (10, 300)
VERIFY_PER_IDENTITY = (10, 300)


# ── Rate limiting (in-process, per worker) ────────────────────────────────────

class RateLimiter:
    """پنجرهٔ لغزان ساده در حافظهٔ پروسه؛ بدون وابستگی خارجی."""

    def __init__(self, max_keys: int = 50_000) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys

    @staticmethod
    def _prune(q: deque[float], window: float, now: float) -> None:
        while q and now - q[0] >= window:
            q.popleft()

    def retry_after(self, key: str, limit: int, window: float) -> int | None:
        """اگر سقف پر شده، ثانیه‌های باقی‌مانده تا آزاد شدن؛ وگرنه None. چیزی ثبت نمی‌کند."""
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(key)
            if not q:
                return None
            self._prune(q, window, now)
            if len(q) < limit:
                return None
            return max(1, math.ceil(window - (now - q[0])))

    def hit(self, key: str, window: float) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) >= self._max_keys:
                self._sweep(now, window)
            q = self._hits.setdefault(key, deque())
            self._prune(q, window, now)
            q.append(now)

    def _sweep(self, now: float, window: float) -> None:
        for k in list(self._hits):
            q = self._hits[k]
            self._prune(q, window, now)
            if not q:
                del self._hits[k]
        if len(self._hits) >= self._max_keys:
            self._hits.clear()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_DEFAULT_LIMITER = RateLimiter()

Rule = tuple[str, int, int]


def _limiter(request: Request) -> RateLimiter:
    lim = getattr(request.app.state, "auth_rate_limiter", None)
    return lim if isinstance(lim, RateLimiter) else _DEFAULT_LIMITER


def client_ip(request: Request) -> str:
    """X-Real-IP (nginx آن را از IP واقعی کاربر پشت CDN پر می‌کند)، وگرنه IP اتصال."""
    real = (request.headers.get("x-real-ip") or "").strip()
    if real:
        return real[:64]
    return request.client.host if request.client else "unknown"


def _rl_check(request: Request, rules: list[Rule]) -> None:
    lim = _limiter(request)
    waits = [w for key, limit, window in rules if (w := lim.retry_after(key, limit, window))]
    if waits:
        raise HTTPException(
            status_code=429,
            detail=MSG_TOO_MANY,
            headers={"Retry-After": str(max(waits))},
        )


def _rl_record(request: Request, rules: list[Rule]) -> None:
    lim = _limiter(request)
    for key, _limit, window in rules:
        lim.hit(key, window)


def _request_rules(request: Request, kind: str, ident: str) -> list[Rule]:
    ip = client_ip(request)
    return [
        (f"{kind}:req:id:{ident}", *REQUEST_PER_IDENTITY),
        (f"{kind}:req:ip:{ip}", *REQUEST_PER_IP),
    ]


def _verify_rules(request: Request, ident: str) -> list[Rule]:
    ip = client_ip(request)
    return [
        (f"verify:ip:{ip}", *VERIFY_PER_IP),
        (f"verify:id:{ident}", *VERIFY_PER_IDENTITY),
    ]


class _AuthFailure(HTTPException):
    """خطای ورود که در سقف تلاش‌های ناموفق شمرده می‌شود."""


def _guard_failures(request: Request, rules: list[Rule], fn: Callable[[], T]) -> T:
    """فقط تلاش‌های ناموفق شمرده می‌شوند تا ورود هم‌زمان یک دفتر پشت یک IP قفل نشود."""
    _rl_check(request, rules)
    try:
        return fn()
    except _AuthFailure:
        _rl_record(request, rules)
        raise


def _mask(ident: str) -> str:
    s = ident or ""
    return (s[:4] + "***" + s[-2:]) if len(s) > 6 else "***"


def session_owner_id(request: Request) -> str | None:
    if request.session.get("phone"):
        return str(request.session["phone"])
    em = request.session.get("email")
    return em.strip().lower() if em else None


def _base_url(request: Request) -> str:
    pub = settings_web.public_base_url()
    if pub:
        return pub
    return str(request.base_url).rstrip("/")


def _hash_otp(phone: str, code: str) -> str:
    key = settings_web.otp_pepper().encode()
    return hmac.new(key, f"{phone}:{code}".encode(), "sha256").hexdigest()


def _send_email_otp(email: str, code: str) -> None:
    host = os.environ.get("INOTION_SMTP_HOST", "").strip()
    port = int(os.environ.get("INOTION_SMTP_PORT", "587"))
    user = os.environ.get("INOTION_SMTP_USER", "").strip()
    password = os.environ.get("INOTION_SMTP_PASS", "").strip()
    sender = os.environ.get("INOTION_SMTP_FROM", user).strip()
    if not host or not user or not password or not sender:
        raise RuntimeError("SMTP config missing (INOTION_SMTP_HOST/USER/PASS/FROM)")
    msg = EmailMessage()
    msg["Subject"] = "iNotion login code"
    msg["From"] = sender
    msg["To"] = email
    msg.set_content(f"Your iNotion login code is: {code}\nThis code expires in {_otp_ttl_minutes()} minutes.")
    with smtplib.SMTP(host=host, port=port, timeout=20) as smtp:
        smtp.starttls()
        smtp.login(user, password)
        smtp.send_message(msg)


def _hash_password(password: str, *, salt: bytes | None = None) -> str:
    s = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), s, 120_000)
    return f"pbkdf2_sha256$120000${base64.b64encode(s).decode()}${base64.b64encode(dk).decode()}"


def _verify_password(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        algo, rounds_s, salt_b64, hash_b64 = encoded.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        rounds = int(rounds_s)
        salt = base64.b64decode(salt_b64.encode())
        expected = base64.b64decode(hash_b64.encode())
    except Exception:  # noqa: BLE001
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return hmac.compare_digest(actual, expected)


def _parse_iso_utc(s: str) -> datetime:
    t = s.replace("Z", "+00:00")
    return datetime.fromisoformat(t)


def _otp_cooldown_seconds() -> int:
    try:
        return max(30, int(os.environ.get("INOTION_OTP_RESEND_SECONDS", "60")))
    except ValueError:
        return 60


def _otp_ttl_minutes() -> int:
    try:
        return max(2, min(30, int(os.environ.get("INOTION_OTP_TTL_MINUTES", "5"))))
    except ValueError:
        return 5


@router.get("/methods")
def auth_methods() -> dict[str, Any]:
    """Frontend uses this to decide which login UI to show."""
    return {
        "auth_enabled": settings_web.auth_enabled(),
        "method": settings_web.auth_method() if settings_web.auth_enabled() else None,
        "methods": settings_web.auth_methods() if settings_web.auth_enabled() else [],
    }


@router.get("/me")
def auth_me(request: Request) -> dict[str, Any]:
    if not settings_web.auth_enabled():
        return {"auth": False, "email": None, "phone": None, "method": None}
    method = settings_web.auth_method()
    owner = session_owner_id(request)
    if not owner:
        return {"auth": True, "logged_in": False, "method": method}
    r = Repository()
    try:
        u = r.get_user_by_login(owner) or r.get_user_by_email(owner)
    finally:
        r.close()
    phone = (u.get("phone") if u else None) or (owner if request.session.get("phone") else None)
    alt = (u.get("alt_email") if u else None) or None
    email = alt or (owner if (request.session.get("email") and "@" in owner) else None)
    from inotion.web.attendance import identity_is_admin

    return {
        "auth": True,
        "logged_in": True,
        "method": method,
        "identity": owner,
        "email": email,
        "phone": phone,
        "name": u.get("name") if u else None,
        "picture": u.get("picture") if u else None,
        "has_calendar": bool(u and u.get("calendar_credentials_json")),
        "is_admin": identity_is_admin(owner, phone, settings_web.attendance_admin_phones_raw()),
    }


class SmsOtpRequestBody(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)


class SmsOtpVerifyBody(BaseModel):
    phone: str = Field(..., min_length=10, max_length=20)
    code: str = Field(..., min_length=4, max_length=12)
    name: str | None = Field(None, min_length=1, max_length=120)


class EmailOtpRequestBody(BaseModel):
    email: str = Field(..., min_length=6, max_length=254)
    username: str | None = Field(None, min_length=3, max_length=32)


class EmailOtpVerifyBody(BaseModel):
    email: str = Field(..., min_length=6, max_length=254)
    code: str = Field(..., min_length=4, max_length=12)


class PasswordLoginBody(BaseModel):
    email: str = Field(..., min_length=6, max_length=254)
    password: str = Field(..., min_length=6, max_length=128)


class ManualUserCreateBody(BaseModel):
    email: str = Field(..., min_length=6, max_length=254)
    password: str = Field(..., min_length=6, max_length=128)
    name: str = Field(..., min_length=1, max_length=120)
    username: str | None = Field(None, min_length=3, max_length=32)
    admin_token: str = Field(..., min_length=8, max_length=256)


def _check_challenge(r: Repository, ident: str, code: str) -> None:
    """کد را با چالش ذخیره‌شده مقایسه می‌کند؛ بعد از ۵ تلاش اشتباه چالش پاک می‌شود.

    موفق → بدون خطا برمی‌گردد (چالش هنوز پاک نشده). ناموفق → _AuthFailure.
    """
    row = r.get_otp_challenge(ident)
    if not row:
        raise _AuthFailure(status_code=400, detail="no code — request OTP first")
    if int(row.get("attempts") or 0) >= OTP_MAX_ATTEMPTS:
        r.delete_otp_challenge(ident)
        raise _AuthFailure(status_code=429, detail=MSG_OTP_LOCKED)
    try:
        expired = datetime.now(timezone.utc) > _parse_iso_utc(str(row["expires_at"]))
    except (TypeError, ValueError):
        raise _AuthFailure(status_code=400, detail="invalid challenge") from None
    if expired:
        r.delete_otp_challenge(ident)
        raise _AuthFailure(status_code=400, detail="code expired")
    if not hmac.compare_digest(str(row["code_hash"]), _hash_otp(ident, code)):
        attempts = r.register_otp_failure(int(row["id"]))
        if attempts >= OTP_MAX_ATTEMPTS:
            r.delete_otp_challenge(ident)
            raise _AuthFailure(status_code=429, detail=MSG_OTP_LOCKED)
        raise _AuthFailure(status_code=400, detail="wrong code")


def _master_otp_allowed(phone: str) -> bool:
    """کد مستر فقط برای شماره‌های INOTION_MASTER_OTP_PHONES و هرگز برای مدیرها."""
    from inotion.web.attendance import identity_is_admin  # noqa: PLC0415

    if phone not in settings_web.master_otp_phones():
        return False
    return not identity_is_admin(phone, phone, settings_web.attendance_admin_phones_raw())


@router.post("/sms/request")
def sms_request_otp(request: Request, body: SmsOtpRequestBody) -> dict[str, Any]:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=503, detail="auth disabled")
    if not settings_web.auth_method_enabled("sms"):
        raise HTTPException(status_code=503, detail="SMS auth not enabled (INOTION_AUTH_METHOD)")
    phone = normalize_ir_mobile(body.phone)
    if not phone:
        raise HTTPException(status_code=400, detail="invalid Iranian mobile number")
    allow = settings_web.allowed_phones()
    if allow is not None and phone not in allow:
        raise HTTPException(status_code=403, detail="phone not allowed")
    rules = _request_rules(request, "sms", phone)
    _rl_check(request, rules)

    r = Repository()
    try:
        row = r.get_otp_challenge(phone)
        if row:
            try:
                created = _parse_iso_utc(str(row["created_at"]))
                if datetime.now(timezone.utc) - created < timedelta(seconds=_otp_cooldown_seconds()):
                    raise HTTPException(
                        status_code=429,
                        detail="too soon — wait before requesting a new code",
                    )
            except (TypeError, ValueError):
                pass

        _rl_record(request, rules)
        code = f"{secrets.randbelow(900_000) + 100_000:06d}"
        chash = _hash_otp(phone, code)
        exp = datetime.now(timezone.utc) + timedelta(minutes=_otp_ttl_minutes())
        exp_s = exp.replace(microsecond=0).isoformat().replace("+00:00", "Z")
        r.replace_otp_challenge(phone, chash, exp_s)
    finally:
        r.close()

    ok, detail = pishgam_otp.send_otp_sms(mobile=phone, code=code)
    if not ok:
        logger.warning("SMS OTP send failed for %s: %s", _mask(phone), detail)
        r2 = Repository()
        try:
            r2.delete_otp_challenge(phone)
        finally:
            r2.close()
        raise HTTPException(status_code=502, detail=MSG_SMS_FAILED)
    return {"ok": True}


@router.post("/sms/verify")
def sms_verify_otp(request: Request, body: SmsOtpVerifyBody) -> dict[str, Any]:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=503, detail="auth disabled")
    if not settings_web.auth_method_enabled("sms"):
        raise HTTPException(status_code=503, detail="SMS auth not enabled")
    phone = normalize_ir_mobile(body.phone)
    if not phone:
        raise HTTPException(status_code=400, detail="invalid Iranian mobile number")
    allow = settings_web.allowed_phones()
    if allow is not None and phone not in allow:
        raise HTTPException(status_code=403, detail="phone not allowed")

    code = normalize_otp_code(body.code)
    name_in = (body.name or "").strip() or None

    def _signup_name(r: Repository) -> str | None:
        """نام فقط در اولین ورود ثبت می‌شود؛ کاربر نام‌دار با ورود نامش عوض نمی‌شود
        (تغییر نام بعد از ورود، از تنظیمات است).

        قبل از پاک کردن چالش صدا زده می‌شود؛ وگرنه تلاش دوباره با نام «no code» می‌گیرد.
        """
        existing = r.get_user_by_email(phone)
        if existing and (existing.get("name") or "").strip():
            return None
        if not name_in:
            raise HTTPException(status_code=400, detail=MSG_NAME_REQUIRED)
        return name_in

    def _verify() -> str | None:
        master = settings_web.master_otp_code()
        r = Repository()
        try:
            if (
                master
                and len(code) == len(master)
                and hmac.compare_digest(code.encode("utf-8"), master.encode("utf-8"))
                and _master_otp_allowed(phone)
            ):
                new_name = _signup_name(r)
                r.delete_otp_challenge(phone)
                r.upsert_user_phone(phone, name=new_name)
                user = r.get_user_by_login(phone)
                return str(user["email"]) if user else phone
            _check_challenge(r, phone, code)
            new_name = _signup_name(r)
            r.delete_otp_challenge(phone)
            r.upsert_user_phone(phone, name=new_name)
            return None
        finally:
            r.close()

    canonical = _guard_failures(request, _verify_rules(request, phone), _verify)
    request.session.clear()
    request.session["phone"] = phone
    if canonical:
        request.session["email"] = canonical
    return {"ok": True}


@router.post("/email/request")
def email_request_otp(request: Request, body: EmailOtpRequestBody) -> dict[str, Any]:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=503, detail="auth disabled")
    if not settings_web.auth_method_enabled("email"):
        raise HTTPException(status_code=503, detail="Email auth not enabled")
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="invalid email")
    allow = settings_web.allowed_emails()
    if allow is not None and email not in allow:
        raise HTTPException(status_code=403, detail="email not allowed")
    rules = _request_rules(request, "email", email)
    _rl_check(request, rules)
    r = Repository()
    try:
        row = r.get_otp_challenge(email)
        if row:
            try:
                created = _parse_iso_utc(str(row["created_at"]))
                if datetime.now(timezone.utc) - created < timedelta(seconds=_otp_cooldown_seconds()):
                    raise HTTPException(status_code=429, detail="too soon — wait before requesting a new code")
            except (TypeError, ValueError):
                pass
        _rl_record(request, rules)
        code = f"{secrets.randbelow(900_000) + 100_000:06d}"
        chash = _hash_otp(email, code)
        exp = datetime.now(timezone.utc) + timedelta(minutes=_otp_ttl_minutes())
        exp_s = exp.replace(microsecond=0).isoformat().replace("+00:00", "Z")
        r.replace_otp_challenge(email, chash, exp_s)
        r.upsert_user_email(email, username=body.username)
    finally:
        r.close()
    try:
        _send_email_otp(email, code)
    except Exception as exc:  # noqa: BLE001
        logger.exception("email OTP send failed for %s", _mask(email))
        r2 = Repository()
        try:
            r2.delete_otp_challenge(email)
        finally:
            r2.close()
        raise HTTPException(status_code=502, detail=MSG_EMAIL_FAILED) from exc
    return {"ok": True}


@router.post("/email/verify")
def email_verify_otp(request: Request, body: EmailOtpVerifyBody) -> dict[str, Any]:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=503, detail="auth disabled")
    if not settings_web.auth_method_enabled("email"):
        raise HTTPException(status_code=503, detail="Email auth not enabled")
    email = body.email.strip().lower()
    code = normalize_otp_code(body.code)

    def _verify() -> None:
        r = Repository()
        try:
            _check_challenge(r, email, code)
            r.delete_otp_challenge(email)
            r.upsert_user_email(email)
        finally:
            r.close()

    _guard_failures(request, _verify_rules(request, email), _verify)
    request.session.clear()
    request.session["email"] = email
    return {"ok": True}


_DUMMY_PASSWORD_HASH = _hash_password(secrets.token_urlsafe(16))


@router.post("/password/login")
def password_login(request: Request, body: PasswordLoginBody) -> dict[str, Any]:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=503, detail="auth disabled")
    if not settings_web.auth_method_enabled("password"):
        raise HTTPException(status_code=503, detail="Password auth not enabled")
    email = body.email.strip().lower()

    def _login() -> tuple[str, str | None]:
        r = Repository()
        try:
            row = r.get_user_by_login(email)
            if not row:
                _verify_password(body.password, _DUMMY_PASSWORD_HASH)  # زمان پاسخ یکسان
                raise _AuthFailure(status_code=401, detail="invalid credentials")
            if not _verify_password(body.password, row.get("password_hash")):
                raise _AuthFailure(status_code=401, detail="invalid credentials")
            return str(row["email"]), (str(row["phone"]) if row.get("phone") else None)
        finally:
            r.close()

    canonical, phone = _guard_failures(request, _verify_rules(request, email), _login)
    request.session.clear()
    # Always bind session to canonical identity (phone account after merge).
    request.session["email"] = canonical
    if phone:
        request.session["phone"] = phone
    return {"ok": True, "identity": canonical}


@router.post("/manual/create-user")
def manual_create_user(request: Request, body: ManualUserCreateBody) -> dict[str, Any]:
    """
    Emergency/manual provisioning when email OTP delivery fails.
    Protected by INOTION_ADMIN_BOOTSTRAP_TOKEN.
    """
    expected = os.environ.get("INOTION_ADMIN_BOOTSTRAP_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="admin bootstrap token is not configured")

    def _check_token() -> None:
        given = body.admin_token.strip().encode("utf-8")
        if not hmac.compare_digest(expected.encode("utf-8"), given):
            raise _AuthFailure(status_code=403, detail="forbidden")

    _guard_failures(request, [(f"bootstrap:ip:{client_ip(request)}", *VERIFY_PER_IP)], _check_token)
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="invalid email")
    if not body.name.strip():
        raise HTTPException(status_code=400, detail="name is required")
    pw_hash = _hash_password(body.password)
    r = Repository()
    try:
        r.upsert_user_email(email, username=body.username, name=body.name.strip(), password_hash=pw_hash)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    finally:
        r.close()
    return {"ok": True, "email": email, "name": body.name.strip()}


@router.get("/google")
def google_start(request: Request) -> RedirectResponse:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=503, detail="auth disabled")
    if not settings_web.auth_method_enabled("google"):
        raise HTTPException(status_code=503, detail="Google auth disabled — use SMS (INOTION_AUTH_METHOD=sms)")
    redir = settings_web.google_redirect_uri()
    if not redir:
        raise HTTPException(status_code=500, detail="INOTION_GOOGLE_REDIRECT_URI not set")
    secret = client_secret_path()
    if not secret.is_file():
        raise HTTPException(status_code=500, detail="client_secret.json missing")
    state = secrets.token_urlsafe(32)
    request.session["oauth_state"] = state
    flow = build_web_flow(
        client_secret=secret,
        redirect_uri=redir,
        scopes=settings_web.oauth_scopes(),
    )
    url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=state,
    )
    return RedirectResponse(url)


@router.get("/callback")
def google_callback(request: Request, code: str | None = None, state: str | None = None) -> RedirectResponse:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=503, detail="auth disabled")
    if not settings_web.auth_method_enabled("google"):
        raise HTTPException(status_code=503, detail="Google auth disabled")
    if not code or not state:
        raise HTTPException(status_code=400, detail="missing code or state")
    if state != request.session.get("oauth_state"):
        raise HTTPException(status_code=400, detail="invalid oauth state")
    request.session.pop("oauth_state", None)

    redir = settings_web.google_redirect_uri()
    if not redir:
        raise HTTPException(status_code=500, detail="INOTION_GOOGLE_REDIRECT_URI not set")
    secret = client_secret_path()
    flow = build_web_flow(
        client_secret=secret,
        redirect_uri=redir,
        scopes=settings_web.oauth_scopes(),
    )
    base = _base_url(request)
    auth_response = f"{base}/api/auth/callback?{request.url.query}"
    flow.fetch_token(authorization_response=auth_response)
    creds = flow.credentials
    token = creds.token
    if not token:
        raise HTTPException(status_code=400, detail="no access token")
    prof = httpx.get(
        "https://www.googleapis.com/oauth2/v2/userinfo",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
    )
    prof.raise_for_status()
    info = prof.json()
    email = (info.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="no email from Google")
    allow = settings_web.allowed_emails()
    if allow is not None and email not in allow:
        raise HTTPException(status_code=403, detail="email not allowed")

    sub = str(info.get("id") or info.get("sub") or email)
    name = info.get("name")
    picture = info.get("picture")
    cal_json = creds.to_json()

    r = Repository()
    try:
        r.upsert_user_google(
            google_sub=sub,
            email=email,
            name=name,
            picture=picture,
            calendar_credentials_json=cal_json,
        )
    finally:
        r.close()

    request.session["email"] = email
    return RedirectResponse(f"{base}/")


@router.post("/logout")
def logout(request: Request) -> dict[str, bool]:
    request.session.clear()
    return {"ok": True}


@router.get("/logout")
def logout_get(request: Request) -> RedirectResponse:
    request.session.clear()
    base = _base_url(request)
    return RedirectResponse(f"{base}/")
