from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from inotion.web.agent_tools import AgentCtx, execute_tool
from inotion.repository import Repository


def _authed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phone: str, name: str) -> TestClient:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "agent.db"))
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


def test_agent_lists_only_own_saved_tags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "saved.db"))
    sara = Repository(owner_email="sara")
    reza = Repository(owner_email="reza")
    try:
        sara.add_task("کار", tags=["فقط-سارا"])
        own = execute_tool("list_my_tags", {"q": "فقط"}, AgentCtx(repo=sara, identity="sara", board_id=None, is_admin=False))
        other = execute_tool("list_my_tags", {}, AgentCtx(repo=reza, identity="reza", board_id=None, is_admin=False))
    finally:
        sara.close()
        reza.close()
    assert "فقط-سارا" in own
    assert "فقط-سارا" not in other


def test_agent_cannot_see_other_board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _authed(tmp_path, monkeypatch, "09121110001", "علی")
    b = TestClient(a.app)
    captured: dict[str, str] = {}

    def fake_send(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
        captured["code"] = code
        return True, "ok"

    from inotion.web import pishgam_otp

    monkeypatch.setattr(pishgam_otp, "send_otp_sms", fake_send)
    assert b.post("/api/auth/sms/request", json={"phone": "09121110002"}).status_code == 200
    assert b.post(
        "/api/auth/sms/verify",
        json={"phone": "09121110002", "code": captured["code"], "name": "رضا"},
    ).status_code == 200

    boards_a = a.get("/api/task-boards").json()
    bid_a = boards_a[0]["id"]
    t = a.post(f"/api/task-boards/{bid_a}/tasks", json={"title": "مخفی علی"}).json()
    tid = t["id"]

    r = Repository(owner_email="09121110002")
    ctx = AgentCtx(repo=r, identity="09121110002", board_id=None, is_admin=False)
    out = execute_tool("update_task", {"task_id": tid, "title": "هک"}, ctx)
    r.close()
    assert "error" in out or '"ok": false' in out.replace(" ", "")
    assert "هک" not in (a.get(f"/api/task-boards/{bid_a}/tasks/{tid}").json().get("title") or "")


def test_agent_leave_is_pending(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _authed(tmp_path, monkeypatch, "09121110003", "مینا")
    r = Repository(owner_email="09121110003")
    ctx = AgentCtx(repo=r, identity="09121110003", board_id=None, is_admin=False)
    out = execute_tool(
        "request_leave",
        {"leave_type": "daily", "start_date": "2099-01-10", "end_date": "2099-01-10", "reason": "سفر"},
        ctx,
    )
    r.close()
    assert "pending" in out
    me = c.get("/api/attendance/me").json()
    leaves = me.get("leaves") or []
    assert any(x.get("status") == "pending" and x.get("reason") == "سفر" for x in leaves)


def test_list_tags_only_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _authed(tmp_path, monkeypatch, "09121110004", "سارا")
    boards = a.get("/api/task-boards").json()
    bid = boards[0]["id"]
    a.post(f"/api/task-boards/{bid}/tasks", json={"title": "کار من", "tags": ["شخصی-سارا"]})
    tags = a.get(f"/api/task-boards/{bid}/tags").json()
    names = [t["name"] for t in tags]
    assert "شخصی-سارا" in names

    captured: dict[str, str] = {}

    def fake_send(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
        captured["code"] = code
        return True, "ok"

    from inotion.web import pishgam_otp

    monkeypatch.setattr(pishgam_otp, "send_otp_sms", fake_send)
    b = TestClient(a.app)
    assert b.post("/api/auth/sms/request", json={"phone": "09121110005"}).status_code == 200
    assert b.post(
        "/api/auth/sms/verify",
        json={"phone": "09121110005", "code": captured["code"], "name": "رضا"},
    ).status_code == 200
    a.post(f"/api/task-boards/{bid}/share", json={"user": "09121110005", "role": "editor"})
    b.post(f"/api/task-boards/{bid}/tasks", json={"title": "کار رضا", "tags": ["مال-رضا"]})
    names_a = [t["name"] for t in a.get(f"/api/task-boards/{bid}/tags").json()]
    names_b = [t["name"] for t in b.get(f"/api/task-boards/{bid}/tags").json()]
    assert "مال-رضا" not in names_a
    assert "شخصی-سارا" not in names_b
    assert "مال-رضا" in names_b


def test_agent_cancel_own_pending_leave(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _authed(tmp_path, monkeypatch, "09121110006", "نرگس")
    r = Repository(owner_email="09121110006")
    ctx = AgentCtx(repo=r, identity="09121110006", board_id=None, is_admin=False)
    out = execute_tool(
        "request_leave",
        {"leave_type": "daily", "start_date": "2099-03-01", "end_date": "2099-03-01", "reason": "کار شخصی"},
        ctx,
    )
    assert "pending" in out
    me = c.get("/api/attendance/me").json()
    lid = next(x["id"] for x in me["leaves"] if x.get("status") == "pending")
    cancel = execute_tool("cancel_my_request", {"kind": "leave", "request_id": lid}, ctx)
    r.close()
    compact = cancel.replace(" ", "")
    assert '"ok":true' in compact and '"cancelled":true' in compact
    me2 = c.get("/api/attendance/me").json()
    assert not any(x.get("id") == lid for x in (me2.get("leaves") or []))

