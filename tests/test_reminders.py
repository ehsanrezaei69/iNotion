from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from inotion.paths import default_timezone
from inotion.repository import Repository
from inotion.util_dt import normalize_to_utc_iso


def test_normalize_local_tehran_to_utc() -> None:
    utc = normalize_to_utc_iso("2026-09-22T09:00", "Asia/Tehran")
    assert utc.endswith("Z")
    assert utc.startswith("2026-09-22T05:30")


def test_reminder_fires_on_past_local_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "rem.db"))
    monkeypatch.setenv("INOTION_TZ", "Asia/Tehran")
    ident = "09120001122"
    r = Repository(owner_email=ident)
    try:
        bid = r.create_kanban_board("برد یادآور")
        rb = Repository(owner_email=ident, board_id=bid)
        try:
            tid = rb.add_task("تسک یادآور")
            tz = ZoneInfo(default_timezone())
            past = (datetime.now(tz) - timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M")
            rid = rb.add_reminder(tid, past)
            task = rb.get_task(tid)
            assert task and task.get("reminder_at")
            assert str(task["reminder_at"]).endswith("Z")
            due = rb.list_due_reminders()
            assert any(x["id"] == rid for x in due)

            future = (datetime.now(tz) + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")
            rb.add_reminder(tid, future)
            due2 = rb.list_due_reminders()
            assert due2 == []
            task2 = rb.get_task(tid)
            assert task2 and task2.get("reminder_at")
        finally:
            rb.close()
    finally:
        r.close()


def test_due_endpoint_marks_sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "rem2.db"))
    monkeypatch.setenv("INOTION_TZ", "Asia/Tehran")
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "1")
    monkeypatch.setenv("INOTION_AUTH_METHOD", "sms")
    monkeypatch.setenv("INOTION_PISHGAM_OTP_URL", "https://smsapi.example.test/otp")
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN", "test-token")
    captured: dict[str, str] = {}

    def fake_send(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
        captured["code"] = code
        return True, "ok"

    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from inotion.web import pishgam_otp
    from inotion.web.app import create_app

    monkeypatch.setattr(pishgam_otp, "send_otp_sms", fake_send)
    c = TestClient(create_app())
    phone = "09120003344"
    assert c.post("/api/auth/sms/request", json={"phone": phone}).status_code == 200
    assert c.post(
        "/api/auth/sms/verify",
        json={"phone": phone, "code": captured["code"], "name": "آوا"},
    ).status_code == 200
    bid = c.get("/api/task-boards").json()[0]["id"]
    task = c.post(f"/api/task-boards/{bid}/tasks", json={"title": "زنگ"}).json()
    tid = task["id"]
    tz = ZoneInfo("Asia/Tehran")
    past = (datetime.now(tz) - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M")
    add = c.post(f"/api/task-boards/{bid}/tasks/{tid}/reminders", json={"remind_at": past})
    assert add.status_code == 200, add.text
    got = c.get(f"/api/task-boards/{bid}/tasks/{tid}").json()
    assert got.get("reminder_at")
    due = c.get("/api/reminders/due")
    assert due.status_code == 200, due.text
    rows = due.json()
    assert len(rows) == 1
    assert rows[0]["task_title"] == "زنگ"
    again = c.get("/api/reminders/due").json()
    assert again == []
    after = c.get(f"/api/task-boards/{bid}/tasks/{tid}").json()
    assert not after.get("reminder_at")
