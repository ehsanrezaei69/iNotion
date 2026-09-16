from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


def _sms_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phone: str, name: str) -> TestClient:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "acl.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "1")
    monkeypatch.setenv("INOTION_AUTH_METHOD", "sms")
    monkeypatch.setenv("INOTION_PISHGAM_OTP_URL", "https://smsapi.example.test/otp")
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN", "test-token")
    captured: dict[str, str] = {}

    def fake_send(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
        captured["code"] = code
        return True, "ok"

    from inotion.web import pishgam_otp
    from inotion.web.app import create_app

    monkeypatch.setattr(pishgam_otp, "send_otp_sms", fake_send)
    c = TestClient(create_app())
    assert c.post("/api/auth/sms/request", json={"phone": phone}).status_code == 200
    vr = c.post("/api/auth/sms/verify", json={"phone": phone, "code": captured["code"], "name": name})
    assert vr.status_code == 200, vr.text
    return c


def test_assign_does_not_share_whole_board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    owner = _sms_client(tmp_path, monkeypatch, "09125080014", "احسان")
    other = _sms_client(tmp_path, monkeypatch, "09121112233", "کارمند")

    boards = owner.get("/api/task-boards").json()
    bid = next(b["id"] for b in boards if b.get("is_owner"))
    created = owner.post(
        f"/api/task-boards/{bid}/tasks",
        json={"title": "خصوصی", "assignee_email": "09121112233"},
    )
    assert created.status_code == 200, created.text

    other_boards = other.get("/api/task-boards").json()
    other_ids = {int(b["id"]) for b in other_boards}
    assert bid not in other_ids

    hidden = other.get(f"/api/task-boards/{bid}/tasks")
    assert hidden.status_code == 404

    mine = other.get("/api/tasks/mine").json()
    assert any(t.get("title") == "خصوصی" for t in mine)


def test_explicit_share_and_unshare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    owner = _sms_client(tmp_path, monkeypatch, "09125080014", "احسان")
    other = _sms_client(tmp_path, monkeypatch, "09121112233", "کارمند")
    bid = next(b["id"] for b in owner.get("/api/task-boards").json() if b.get("is_owner"))
    owner.post(f"/api/task-boards/{bid}/tasks", json={"title": "بعد از اشتراک"})

    shared = owner.post(f"/api/task-boards/{bid}/share", json={"user": "09121112233", "role": "editor"})
    assert shared.status_code == 200, shared.text
    other_ids = {int(b["id"]) for b in other.get("/api/task-boards").json()}
    assert bid in other_ids
    titles = {t["title"] for t in other.get(f"/api/task-boards/{bid}/tasks").json()}
    assert "بعد از اشتراک" in titles

    gone = owner.delete(f"/api/task-boards/{bid}/share?user=09121112233")
    assert gone.status_code == 200, gone.text
    assert bid not in {int(b["id"]) for b in other.get("/api/task-boards").json()}
    assert other.get(f"/api/task-boards/{bid}/tasks").status_code == 404
