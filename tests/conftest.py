from __future__ import annotations

import pytest

# A real deployment must set a long random secret (the app refuses to start
# with auth enabled otherwise); tests use a fixed strong one.
TEST_SESSION_SECRET = "test-session-secret-0123456789abcdef0123456789abcdef"


@pytest.fixture(autouse=True)
def _strong_session_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_SESSION_SECRET", TEST_SESSION_SECRET)
    # کوکی امن فقط روی HTTPS است؛ کلاینت تست روی HTTP است و کوکی Secure را برنمی‌گرداند.
    monkeypatch.delenv("INOTION_COOKIE_SECURE", raising=False)
    for var in ("INOTION_MASTER_OTP", "MASTER_OTP", "INOTION_MASTER_OTP_PHONES", "INOTION_ENABLE_DOCS"):
        monkeypatch.delenv(var, raising=False)
