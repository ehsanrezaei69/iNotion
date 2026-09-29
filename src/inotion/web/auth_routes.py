from __future__ import annotations

import hmac
import hashlib
import os
import secrets
import smtplib
import base64
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any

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

        code = f"{secrets.randbelow(900_000) + 100_000:06d}"
        chash = _hash_otp(phone, code)
        exp = datetime.now(timezone.utc) + timedelta(minutes=_otp_ttl_minutes())
        exp_s = exp.replace(microsecond=0).isoformat().replace("+00:00", "Z")
        r.replace_otp_challenge(phone, chash, exp_s)
    finally:
        r.close()

    ok, detail = pishgam_otp.send_otp_sms(mobile=phone, code=code)
    if not ok:
        r2 = Repository()
        try:
            r2.delete_otp_challenge(phone)
        finally:
            r2.close()
        raise HTTPException(status_code=502, detail=detail)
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

    def _finish_sms_login(r: Repository) -> None:
        existing = r.get_user_by_email(phone)
        has_name = bool(existing and (existing.get("name") or "").strip())
        if not has_name and not name_in:
            raise HTTPException(status_code=400, detail="نام کامل الزامی است")
        r.upsert_user_phone(phone, name=name_in)

    # Same master OTP fallback as Filimo_Analytics (works without SMS challenge).
    master = os.environ.get("INOTION_MASTER_OTP", os.environ.get("MASTER_OTP", "")).strip()
    if master and len(code) == len(master) and hmac.compare_digest(code, master):
        r = Repository()
        try:
            r.delete_otp_challenge(phone)
            _finish_sms_login(r)
            user = r.get_user_by_login(phone)
            canonical = str(user["email"]) if user else phone
        finally:
            r.close()
        request.session.clear()
        request.session["phone"] = phone
        request.session["email"] = canonical
        return {"ok": True}

    r = Repository()
    try:
        row = r.get_otp_challenge(phone)
        if not row:
            raise HTTPException(status_code=400, detail="no code — request OTP first")
        try:
            if datetime.now(timezone.utc) > _parse_iso_utc(str(row["expires_at"])):
                r.delete_otp_challenge(phone)
                raise HTTPException(status_code=400, detail="code expired")
        except HTTPException:
            raise
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="invalid challenge") from None

        if not hmac.compare_digest(str(row["code_hash"]), _hash_otp(phone, code)):
            raise HTTPException(status_code=400, detail="wrong code")

        r.delete_otp_challenge(phone)
        _finish_sms_login(r)
    finally:
        r.close()

    request.session.clear()
    request.session["phone"] = phone
    return {"ok": True}


@router.post("/email/request")
def email_request_otp(body: EmailOtpRequestBody) -> dict[str, Any]:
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
        r2 = Repository()
        try:
            r2.delete_otp_challenge(email)
        finally:
            r2.close()
        raise HTTPException(status_code=502, detail=f"email send failed: {exc}") from exc
    return {"ok": True}


@router.post("/email/verify")
def email_verify_otp(request: Request, body: EmailOtpVerifyBody) -> dict[str, Any]:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=503, detail="auth disabled")
    if not settings_web.auth_method_enabled("email"):
        raise HTTPException(status_code=503, detail="Email auth not enabled")
    email = body.email.strip().lower()
    code = normalize_otp_code(body.code)
    r = Repository()
    try:
        row = r.get_otp_challenge(email)
        if not row:
            raise HTTPException(status_code=400, detail="no code — request OTP first")
        if datetime.now(timezone.utc) > _parse_iso_utc(str(row["expires_at"])):
            r.delete_otp_challenge(email)
            raise HTTPException(status_code=400, detail="code expired")
        if not hmac.compare_digest(str(row["code_hash"]), _hash_otp(email, code)):
            raise HTTPException(status_code=400, detail="wrong code")
        r.delete_otp_challenge(email)
        r.upsert_user_email(email)
    finally:
        r.close()
    request.session.clear()
    request.session["email"] = email
    return {"ok": True}


@router.post("/password/login")
def password_login(request: Request, body: PasswordLoginBody) -> dict[str, Any]:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=503, detail="auth disabled")
    if not settings_web.auth_method_enabled("password"):
        raise HTTPException(status_code=503, detail="Password auth not enabled")
    email = body.email.strip().lower()
    r = Repository()
    try:
        row = r.get_user_by_login(email)
        if not row:
            raise HTTPException(status_code=401, detail="invalid credentials")
        if not _verify_password(body.password, row.get("password_hash")):
            raise HTTPException(status_code=401, detail="invalid credentials")
        canonical = str(row["email"])
        phone = str(row["phone"]) if row.get("phone") else None
    finally:
        r.close()
    request.session.clear()
    # Always bind session to canonical identity (phone account after merge).
    request.session["email"] = canonical
    if phone:
        request.session["phone"] = phone
    return {"ok": True, "identity": canonical}


@router.post("/manual/create-user")
def manual_create_user(body: ManualUserCreateBody) -> dict[str, Any]:
    """
    Emergency/manual provisioning when email OTP delivery fails.
    Protected by INOTION_ADMIN_BOOTSTRAP_TOKEN.
    """
    expected = os.environ.get("INOTION_ADMIN_BOOTSTRAP_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="admin bootstrap token is not configured")
    if not hmac.compare_digest(expected, body.admin_token.strip()):
        raise HTTPException(status_code=403, detail="forbidden")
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
