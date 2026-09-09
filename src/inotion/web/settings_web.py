from __future__ import annotations

import os
from typing import Literal


def auth_enabled() -> bool:
    return os.environ.get("INOTION_AUTH_ENABLED", "").strip().lower() in ("1", "true", "yes")


def auth_method() -> Literal["sms", "google", "email"]:
    v = os.environ.get("INOTION_AUTH_METHOD", "sms").strip().lower()
    if v == "google":
        return "google"
    if v == "email":
        return "email"
    return "sms"


def auth_methods() -> list[Literal["sms", "google", "email", "password"]]:
    """
    Multi-method auth support.
    Priority:
      1) INOTION_AUTH_METHODS (comma-separated, e.g. "sms,email,password")
      2) legacy INOTION_AUTH_METHOD (single value)
    """
    raw = os.environ.get("INOTION_AUTH_METHODS", "").strip().lower()
    if not raw:
        legacy = auth_method()
        return [legacy]
    allowed = {"sms", "google", "email", "password"}
    out: list[Literal["sms", "google", "email", "password"]] = []
    for part in (x.strip().lower() for x in raw.split(",")):
        if part in allowed and part not in out:
            out.append(part)  # type: ignore[arg-type]
    return out or [auth_method()]


def auth_method_enabled(name: Literal["sms", "google", "email", "password"]) -> bool:
    return name in auth_methods()


def session_secret() -> str:
    return os.environ.get("INOTION_SESSION_SECRET", "dev-only-change-INOTION_SESSION_SECRET")


def otp_pepper() -> str:
    return os.environ.get("INOTION_OTP_PEPPER", "").strip() or session_secret()


def google_redirect_uri() -> str | None:
    u = os.environ.get("INOTION_GOOGLE_REDIRECT_URI", "").strip()
    return u or None


def public_base_url() -> str | None:
    """e.g. https://task.a1pardis.ir — used for OAuth token exchange behind reverse proxy."""
    u = os.environ.get("INOTION_PUBLIC_BASE_URL", "").strip().rstrip("/")
    return u or None


def allowed_emails() -> set[str] | None:
    raw = os.environ.get("INOTION_AUTH_ALLOWED_EMAILS", "").strip()
    if not raw:
        return None
    return {x.strip().lower() for x in raw.split(",") if x.strip()}


def allowed_phones() -> set[str] | None:
    raw = os.environ.get("INOTION_AUTH_ALLOWED_PHONES", "").strip()
    if not raw:
        return None
    return {x.strip() for x in raw.split(",") if x.strip()}


def pishgam_otp_url() -> str | None:
    u = os.environ.get("INOTION_PISHGAM_OTP_URL", "").strip()
    return u or None


def pishgam_token() -> str | None:
    t = os.environ.get("INOTION_PISHGAM_TOKEN", "").strip()
    return t or None


def oauth_scopes() -> list[str]:
    return [
        "openid",
        "https://www.googleapis.com/auth/userinfo.email",
        "https://www.googleapis.com/auth/userinfo.profile",
        "https://www.googleapis.com/auth/calendar.events",
    ]


def cors_allow_regex() -> str:
    custom = os.environ.get("INOTION_CORS_ORIGIN_REGEX", "").strip()
    if custom:
        return custom
    return r"https?://(127\.0\.0\.1|localhost|task\.a1pardis\.ir)(:\d+)?"


def cookie_secure() -> bool:
    return os.environ.get("INOTION_COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes")


def attendance_admin_phones_raw() -> str:
    return os.environ.get("INOTION_ADMIN_PHONES", "").strip()
