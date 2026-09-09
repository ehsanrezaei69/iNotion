from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient


def test_sms_request_verify_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "sms.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "1")
    monkeypatch.setenv("INOTION_AUTH_METHOD", "sms")
    monkeypatch.setenv("INOTION_PISHGAM_OTP_URL", "https://smsapi.example.test/otp")
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN", "test-token")

    captured: dict[str, str] = {}

    def fake_send(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
        captured["mobile"] = mobile
        captured["code"] = code
        return True, "ok"

    from inotion.web import pishgam_otp

    monkeypatch.setattr(pishgam_otp, "send_otp_sms", fake_send)

    from inotion.web.app import create_app

    c = TestClient(create_app())
    r1 = c.post("/api/auth/sms/request", json={"phone": "09123456789"})
    assert r1.status_code == 200, r1.text
    assert captured["mobile"] == "09123456789"
    assert len(captured["code"]) == 6

    r2 = c.post(
        "/api/auth/sms/verify",
        json={"phone": "09123456789", "code": captured["code"], "name": "کاربر تست"},
    )
    assert r2.status_code == 200, r2.text

    me = c.get("/api/auth/me").json()
    assert me["auth"] is True
    assert me["logged_in"] is True
    assert me["phone"] == "09123456789"

    boards = c.get("/api/task-boards").json()
    assert isinstance(boards, list)
    assert len(boards) >= 1
