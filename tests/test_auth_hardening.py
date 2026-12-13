"""Auth hardening: OTP attempt limit, name-before-delete, master OTP scope, session secret,
cookie lifetime, rate limiting, generic provider errors, headers/CSP, docs, CORS."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

ADMIN = "09125080014"
EMP = "09121112233"


def _sms_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, ok: bool = True) -> tuple[TestClient, dict[str, str]]:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "auth.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "1")
    monkeypatch.setenv("INOTION_AUTH_METHOD", "sms")
    monkeypatch.setenv("INOTION_PISHGAM_OTP_URL", "https://smsapi.example.test/otp")
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN", "test-token")
    monkeypatch.setenv("INOTION_PISHGAM_OTP_ID", "100481")
    monkeypatch.setenv("INOTION_PISHGAM_SENDER_NUMBER", "5000123")
    monkeypatch.delenv("INOTION_ADMIN_PHONES", raising=False)
    monkeypatch.delenv("INOTION_COOKIE_SECURE", raising=False)
    captured: dict[str, str] = {}

    def fake_send(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
        captured["code"] = code
        captured["mobile"] = mobile
        if not ok:
            return False, "HTTP 401: provider-secret-token-xyz invalid"
        return True, "ok"

    from inotion.web import pishgam_otp
    from inotion.web.app import create_app

    monkeypatch.setattr(pishgam_otp, "send_otp_sms", fake_send)
    return TestClient(create_app()), captured


def _wrong(code: str) -> str:
    return "111111" if code != "111111" else "222222"


# ── 9a: OTP wrong-attempt limit ──────────────────────────────────────────────

def test_otp_locked_after_five_wrong_attempts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, cap = _sms_app(tmp_path, monkeypatch)
    assert c.post("/api/auth/sms/request", json={"phone": EMP}).status_code == 200
    bad = _wrong(cap["code"])
    for _ in range(4):
        r = c.post("/api/auth/sms/verify", json={"phone": EMP, "code": bad, "name": "کارمند"})
        assert r.status_code == 400 and r.json()["detail"] == "wrong code"
    r = c.post("/api/auth/sms/verify", json={"phone": EMP, "code": bad, "name": "کارمند"})
    assert r.status_code == 429
    assert r.json()["detail"] == "تعداد تلاش بیش از حد است؛ کد جدید بگیرید"
    # the right code no longer works: the challenge is gone
    r = c.post("/api/auth/sms/verify", json={"phone": EMP, "code": cap["code"], "name": "کارمند"})
    assert r.status_code == 400
    assert c.get("/api/auth/me").json()["logged_in"] is False


# ── 9b: name check happens before the challenge is consumed ──────────────────

def test_missing_name_keeps_challenge_for_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, cap = _sms_app(tmp_path, monkeypatch)
    assert c.post("/api/auth/sms/request", json={"phone": EMP}).status_code == 200
    r = c.post("/api/auth/sms/verify", json={"phone": EMP, "code": cap["code"]})
    assert r.status_code == 400 and r.json()["detail"] == "نام کامل الزامی است"
    r = c.post("/api/auth/sms/verify", json={"phone": EMP, "code": cap["code"], "name": "کارمند تازه"})
    assert r.status_code == 200, r.text
    assert c.get("/api/auth/me").json()["name"] == "کارمند تازه"


def _sms_login(c: TestClient, cap: dict[str, str], name: str | None = None) -> int:
    c.cookies.clear()
    assert c.post("/api/auth/sms/request", json={"phone": EMP}).status_code == 200
    body: dict[str, str] = {"phone": EMP, "code": cap["code"]}
    if name is not None:
        body["name"] = name
    return c.post("/api/auth/sms/verify", json=body).status_code


def test_named_user_logs_in_without_name_and_login_never_renames(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c, cap = _sms_app(tmp_path, monkeypatch)
    assert _sms_login(c, cap, "نام اول") == 200
    # ورود بعدی: نام لازم نیست
    assert _sms_login(c, cap) == 200
    assert c.get("/api/auth/me").json()["name"] == "نام اول"
    # نامی که هنگام ورود فرستاده شود، نام موجود را عوض نمی‌کند
    assert _sms_login(c, cap, "نام دیگر") == 200
    assert c.get("/api/auth/me").json()["name"] == "نام اول"
    # تغییر نام بعد از ورود، از تنظیمات
    r = c.post("/api/users/set-name", json={"user": EMP, "name": "نام تازه"})
    assert r.status_code == 200, r.text
    assert c.get("/api/auth/me").json()["name"] == "نام تازه"


# ── 9c: master OTP is scoped ─────────────────────────────────────────────────

def test_master_otp_disabled_without_phone_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = _sms_app(tmp_path, monkeypatch)
    monkeypatch.setenv("INOTION_MASTER_OTP", "135790")
    r = c.post("/api/auth/sms/verify", json={"phone": EMP, "code": "135790", "name": "x"})
    assert r.status_code == 400
    assert c.get("/api/auth/me").json()["logged_in"] is False


def test_master_otp_only_listed_non_admin_phones(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = _sms_app(tmp_path, monkeypatch)
    monkeypatch.setenv("INOTION_MASTER_OTP", "135790")
    monkeypatch.setenv("INOTION_MASTER_OTP_PHONES", f"۰۹۱۲۱۱۱۲۲۳۳, {ADMIN}")
    # admin phone is never accepted, even when listed
    r = c.post("/api/auth/sms/verify", json={"phone": ADMIN, "code": "135790", "name": "مدیر"})
    assert r.status_code == 400
    # an unlisted phone is rejected
    r = c.post("/api/auth/sms/verify", json={"phone": "09129998877", "code": "135790", "name": "x"})
    assert r.status_code == 400
    # the listed employee phone (given in Persian digits) works
    r = c.post("/api/auth/sms/verify", json={"phone": EMP, "code": "135790", "name": "کارمند"})
    assert r.status_code == 200, r.text
    me = c.get("/api/auth/me").json()
    assert me["phone"] == EMP and me["is_admin"] is False


# ── 9d: weak session secret refuses to start ─────────────────────────────────

@pytest.mark.parametrize(
    "secret",
    [None, "dev-only-change-INOTION_SESSION_SECRET", "short-secret", "حداقل-۳۲-کاراکتر-تصادفی-قوی-تغییر-بده"],
)
def test_weak_session_secret_blocks_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, secret: str | None
) -> None:
    _sms_app(tmp_path, monkeypatch)
    if secret is None:
        monkeypatch.delenv("INOTION_SESSION_SECRET", raising=False)
    else:
        monkeypatch.setenv("INOTION_SESSION_SECRET", secret)
    from inotion.web.app import create_app

    with pytest.raises(RuntimeError, match="INOTION_SESSION_SECRET"):
        with TestClient(create_app()):
            pass


def test_strong_secret_starts_and_auth_off_ignores_secret(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _sms_app(tmp_path, monkeypatch)
    monkeypatch.delenv("INOTION_PISHGAM_OTP_URL", raising=False)  # not required any more
    from inotion.web.app import create_app

    with TestClient(create_app()) as c:
        assert c.get("/api/health").status_code == 200
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "0")
    monkeypatch.delenv("INOTION_SESSION_SECRET", raising=False)
    with TestClient(create_app()) as c:
        assert c.get("/api/health").status_code == 200


@pytest.mark.parametrize(
    "missing", ["INOTION_PISHGAM_TOKEN", "INOTION_PISHGAM_OTP_ID", "INOTION_PISHGAM_SENDER_NUMBER"]
)
def test_sms_startup_requires_pishgam_send_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    _sms_app(tmp_path, monkeypatch)
    monkeypatch.delenv("INOTION_PISHGAM_OTP_URL", raising=False)  # no longer needed
    monkeypatch.delenv(missing)
    from inotion.web.app import create_app

    with pytest.raises(RuntimeError, match=missing):
        with TestClient(create_app()):
            pass


# ── 9e: cookie lifetime ──────────────────────────────────────────────────────

def test_session_cookie_lasts_30_days(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, cap = _sms_app(tmp_path, monkeypatch)
    c.post("/api/auth/sms/request", json={"phone": EMP})
    r = c.post("/api/auth/sms/verify", json={"phone": EMP, "code": cap["code"], "name": "کارمند"})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    assert "inotion_session=" in cookie and "Max-Age=2592000" in cookie


# ── 9f: rate limiting ────────────────────────────────────────────────────────

def test_sms_request_rate_limited_per_phone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = _sms_app(tmp_path, monkeypatch)
    from inotion.repository import Repository

    for _ in range(5):
        assert c.post("/api/auth/sms/request", json={"phone": EMP}).status_code == 200
        repo = Repository()
        repo.delete_otp_challenge(EMP)  # skip the 60 s resend cooldown
        repo.close()
    r = c.post("/api/auth/sms/request", json={"phone": EMP})
    assert r.status_code == 429
    assert r.json()["detail"] == "تعداد درخواست‌ها زیاد است؛ چند دقیقه بعد دوباره تلاش کنید"
    assert int(r.headers["retry-after"]) > 0


def test_sms_request_rate_limited_per_ip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = _sms_app(tmp_path, monkeypatch)
    hdr = {"X-Real-IP": "203.0.113.7"}
    for i in range(20):
        r = c.post("/api/auth/sms/request", json={"phone": f"0912000{i:04d}"}, headers=hdr)
        assert r.status_code == 200, (i, r.text)
    assert c.post("/api/auth/sms/request", json={"phone": "09129990000"}, headers=hdr).status_code == 429
    other = {"X-Real-IP": "203.0.113.8"}
    assert c.post("/api/auth/sms/request", json={"phone": "09129990000"}, headers=other).status_code == 200


def test_verify_failures_rate_limited_per_ip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, cap = _sms_app(tmp_path, monkeypatch)
    hdr = {"X-Real-IP": "198.51.100.1"}
    for i in range(10):
        r = c.post("/api/auth/sms/verify", json={"phone": f"0912100{i:04d}", "code": "123456"}, headers=hdr)
        assert r.status_code == 400
    r = c.post("/api/auth/sms/verify", json={"phone": "09121009999", "code": "123456"}, headers=hdr)
    assert r.status_code == 429
    # a different client is unaffected and successful logins are not counted
    c.post("/api/auth/sms/request", json={"phone": EMP})
    ok = c.post(
        "/api/auth/sms/verify",
        json={"phone": EMP, "code": cap["code"], "name": "کارمند"},
        headers={"X-Real-IP": "198.51.100.2"},
    )
    assert ok.status_code == 200


def test_password_login_rate_limited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = _sms_app(tmp_path, monkeypatch)
    monkeypatch.setenv("INOTION_AUTH_METHODS", "sms,password")
    for _ in range(10):
        r = c.post("/api/auth/password/login", json={"email": "nobody@example.com", "password": "wrongpass"})
        assert r.status_code == 401
    r = c.post("/api/auth/password/login", json={"email": "nobody@example.com", "password": "wrongpass"})
    assert r.status_code == 429


def test_rate_limiter_window_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    from inotion.web import auth_routes

    now = [1000.0]
    monkeypatch.setattr(auth_routes.time, "monotonic", lambda: now[0])
    lim = auth_routes.RateLimiter()
    for _ in range(3):
        assert lim.retry_after("k", 3, 60) is None
        lim.hit("k", 60)
    assert lim.retry_after("k", 3, 60) == 60
    now[0] += 61
    assert lim.retry_after("k", 3, 60) is None


# ── 9g: provider errors are not echoed ───────────────────────────────────────

def test_sms_provider_error_is_generic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c, _ = _sms_app(tmp_path, monkeypatch, ok=False)
    r = c.post("/api/auth/sms/request", json={"phone": EMP})
    assert r.status_code == 502
    assert "provider-secret-token" not in r.text
    assert r.json()["detail"] == "ارسال پیامک ناموفق بود؛ کمی بعد دوباره تلاش کنید"


def test_email_send_error_is_generic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _sms_app(tmp_path, monkeypatch)
    monkeypatch.setenv("INOTION_AUTH_METHODS", "sms,email")
    from inotion.repository import Repository
    from inotion.web import auth_routes
    from inotion.web.app import create_app

    repo = Repository()
    repo.upsert_user_email("a@example.com", name="الف")
    repo.close()

    def boom(email: str, code: str) -> None:
        raise RuntimeError("smtp password=hunter2 rejected")

    monkeypatch.setattr(auth_routes, "_send_email_otp", boom)
    c = TestClient(create_app())
    r = c.post("/api/auth/email/request", json={"email": "a@example.com"})
    assert r.status_code == 502
    assert "hunter2" not in r.text
    assert r.json()["detail"] == "ارسال ایمیل ناموفق بود؛ کمی بعد دوباره تلاش کنید"


# ── 10: security headers + CSP ───────────────────────────────────────────────

def test_security_headers_and_csp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "h.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "0")
    monkeypatch.delenv("INOTION_COOKIE_SECURE", raising=False)
    from inotion.web import app as appmod

    static = tmp_path / "static"
    static.mkdir()
    inline = '\n    (function(){document.documentElement.dataset.t="x"})();\n  '
    (static / "index.html").write_text(
        f'<!DOCTYPE html><html><head><script>{inline}</script>'
        '<script type="module" src="/static/assets/main.js"></script></head>'
        "<body>iNotion</body></html>",
        encoding="utf-8",
    )
    monkeypatch.setattr(appmod, "STATIC_DIR", static)
    c = TestClient(appmod.create_app())

    page = c.get("/")
    assert page.status_code == 200
    h = page.headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "strict-transport-security" not in h
    csp = h["content-security-policy"]
    for part in (
        "default-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "form-action 'self'",
    ):
        assert part in csp
    hashes = appmod.inline_script_hashes(f"<script>{inline}</script>")
    assert len(hashes) == 1 and f"script-src 'self' {hashes[0]}" in csp
    assert "unsafe-inline' https://cdn" not in csp

    api = c.get("/api/health")
    assert api.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" not in api.headers

    old = tmp_path / "old.html"
    old.write_text("<html><body>old</body></html>", encoding="utf-8")
    monkeypatch.setenv("INOTION_OLD_INDEX", str(old))
    old_csp = c.get("/old/").headers["content-security-policy"]
    assert "https://cdn.jsdelivr.net" in old_csp

    monkeypatch.setenv("INOTION_COOKIE_SECURE", "1")
    c2 = TestClient(appmod.create_app())
    assert c2.get("/api/health").headers["strict-transport-security"] == "max-age=31536000"


# ── 11: API docs off by default ──────────────────────────────────────────────

def test_docs_disabled_unless_enabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "d.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "0")
    from inotion.web.app import create_app

    c = TestClient(create_app())
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(path).status_code == 404, path
    monkeypatch.setenv("INOTION_ENABLE_DOCS", "1")
    c = TestClient(create_app())
    assert c.get("/openapi.json").status_code == 200
    assert c.get("/docs").status_code == 200


# ── 12: CORS default under secure cookies ────────────────────────────────────

def test_cors_default_is_production_origin_when_secure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import re

    from inotion.web import settings_web

    monkeypatch.delenv("INOTION_CORS_ORIGIN_REGEX", raising=False)
    monkeypatch.setenv("INOTION_COOKIE_SECURE", "1")
    rx = settings_web.cors_allow_regex()
    assert re.fullmatch(rx, "https://task.a1pardis.ir")
    assert not re.fullmatch(rx, "http://localhost:5173")
    assert not re.fullmatch(rx, "http://task.a1pardis.ir")
    monkeypatch.setenv("INOTION_CORS_ORIGIN_REGEX", r"https://example\.test")
    assert settings_web.cors_allow_regex() == r"https://example\.test"
    monkeypatch.delenv("INOTION_CORS_ORIGIN_REGEX")
    monkeypatch.delenv("INOTION_COOKIE_SECURE")
    assert re.fullmatch(settings_web.cors_allow_regex(), "http://localhost:5173")

    monkeypatch.setenv("INOTION_COOKIE_SECURE", "1")
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "cors.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "0")
    from inotion.web.app import create_app

    c = TestClient(create_app())
    pre = {"Access-Control-Request-Method": "GET"}
    bad = c.options("/api/health", headers={"Origin": "http://localhost:5173", **pre})
    assert "access-control-allow-origin" not in bad.headers
    good = c.options("/api/health", headers={"Origin": "https://task.a1pardis.ir", **pre})
    assert good.headers["access-control-allow-origin"] == "https://task.a1pardis.ir"
