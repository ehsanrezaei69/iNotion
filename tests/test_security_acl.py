"""ACL regressions: task sub-resource IDOR, comment/attachment ownership, viewer role,
user rename/search, uploads, legacy agent, digest SMS, assigned-task board."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

A = "09125080014"  # default admin phone
B = "09121112233"
C = "09123334455"


def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "sec.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "1")
    monkeypatch.setenv("INOTION_AUTH_METHOD", "sms")
    monkeypatch.setenv("INOTION_PISHGAM_OTP_URL", "https://smsapi.example.test/otp")
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN", "test-token")
    monkeypatch.delenv("INOTION_ADMIN_PHONES", raising=False)
    monkeypatch.delenv("INOTION_ATTACHMENTS_DIR", raising=False)


def _login(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phone: str, name: str) -> TestClient:
    _env(tmp_path, monkeypatch)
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


def _own_board(c: TestClient) -> int:
    return int(next(b["id"] for b in c.get("/api/task-boards").json() if b.get("is_owner")))


def _task(c: TestClient, bid: int, **kw: Any) -> dict[str, Any]:
    r = c.post(f"/api/task-boards/{bid}/tasks", json={"title": "t", **kw})
    assert r.status_code == 200, r.text
    return r.json()


# ── Fix 2: sub-resources must belong to the board in the path ────────────────

def test_task_subresources_require_task_on_path_board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    b = _login(tmp_path, monkeypatch, B, "بهرام")
    ba, bb = _own_board(a), _own_board(b)
    secret = _task(a, ba, title="محرمانه")
    tid = secret["id"]
    assert a.post(f"/api/task-boards/{ba}/tasks/{tid}/comments", json={"body": "راز"}).status_code == 200
    sub = _task(a, ba, title="زیر", parent_id=tid)
    assert sub["parent_id"] == tid

    base = f"/api/task-boards/{bb}/tasks/{tid}"
    for path in ("", "/subtasks", "/attachments", "/comments", "/activity", "/time-logs"):
        assert b.get(base + path).status_code == 404, path
    assert b.patch(base, json={"title": "هک"}).status_code == 404
    assert b.delete(base).status_code == 404
    assert b.post(base + "/comments", json={"body": "x"}).status_code == 404
    assert b.post(base + "/time-logs", json={"minutes_spent": 5}).status_code == 404
    assert b.post(base + "/reminders", json={"remind_at": "2099-01-01T09:00"}).status_code == 404
    assert b.delete(base + "/reminders").status_code == 404
    up = b.post(base + "/attachments", files={"file": ("x.txt", b"hi", "text/plain")})
    assert up.status_code == 404
    # owner still sees everything intact
    comments = a.get(f"/api/task-boards/{ba}/tasks/{tid}/comments").json()
    assert [c["body"] for c in comments] == ["راز"]
    assert a.get(f"/api/task-boards/{ba}/tasks/{tid}").json()["title"] == "محرمانه"


def test_parent_must_be_on_same_board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    b = _login(tmp_path, monkeypatch, B, "بهرام")
    ba, bb = _own_board(a), _own_board(b)
    tid = _task(a, ba)["id"]
    r = b.post(f"/api/task-boards/{bb}/tasks", json={"title": "دزدکی", "parent_id": tid})
    assert r.status_code == 400
    assert a.get(f"/api/task-boards/{ba}/tasks/{tid}/subtasks").json() == []
    # parent on another board of the same owner is also rejected
    other = a.post("/api/task-boards", json={"title": "دوم"}).json()["id"]
    assert a.post(f"/api/task-boards/{other}/tasks", json={"title": "x", "parent_id": tid}).status_code == 400


def test_assignee_mirror_subresources_still_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    b = _login(tmp_path, monkeypatch, B, "بهرام")
    ba = _own_board(a)
    _task(a, ba, title="سپرده", assignee_email=B)
    mine = [t for t in b.get("/api/tasks/mine").json() if t["title"] == "سپرده"]
    assert len(mine) == 1
    copy = mine[0]
    path = f"/api/task-boards/{copy['board_id']}/tasks/{copy['id']}"
    assert b.get(path).status_code == 200
    assert b.post(path + "/comments", json={"body": "انجام می‌دهم"}).status_code == 200
    assert b.get(path + "/comments").json()[0]["body"] == "انجام می‌دهم"
    assert b.get(path + "/activity").status_code == 200


# ── Fix 15: assigned task stays on the board it was created on ───────────────

def test_editor_assigned_task_stays_on_shared_board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    b = _login(tmp_path, monkeypatch, B, "بهرام")
    c = _login(tmp_path, monkeypatch, C, "کاوه")
    ba = _own_board(a)
    assert a.post(f"/api/task-boards/{ba}/share", json={"user": B, "role": "editor"}).status_code == 200
    made = _task(b, ba, title="برای کاوه", assignee_email=C)
    assert made["board_id"] == ba
    titles = {t["title"] for t in a.get(f"/api/task-boards/{ba}/tasks").json()}
    assert "برای کاوه" in titles
    assert any(t["title"] == "برای کاوه" for t in c.get("/api/tasks/mine").json())
    # owner's second board keeps its assigned task too
    second = a.post("/api/task-boards", json={"title": "دوم"}).json()["id"]
    t2 = _task(a, second, title="روی برد دوم", assignee_email=C)
    assert t2["board_id"] == second
    assert any(t["title"] == "روی برد دوم" for t in a.get(f"/api/task-boards/{second}/tasks").json())


# ── Fix 3: comment / attachment delete ownership ─────────────────────────────

def test_comment_delete_requires_author_or_board_owner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    b = _login(tmp_path, monkeypatch, B, "بهرام")
    c = _login(tmp_path, monkeypatch, C, "کاوه")
    ba = _own_board(a)
    a.post(f"/api/task-boards/{ba}/share", json={"user": B, "role": "editor"})
    tid = _task(a, ba)["id"]
    base = f"/api/task-boards/{ba}/tasks/{tid}/comments"
    c_owner = a.post(base, json={"body": "مالک"}).json()["id"]
    c_b1 = b.post(base, json={"body": "ب۱"}).json()["id"]
    c_b2 = b.post(base, json={"body": "ب۲"}).json()["id"]

    assert c.delete(f"/api/comments/{c_b1}").status_code == 404  # no board access
    assert b.delete(f"/api/comments/{c_owner}").status_code == 403  # not the author
    assert b.delete(f"/api/comments/{c_b1}").status_code == 200  # own comment
    assert a.delete(f"/api/comments/{c_b2}").status_code == 200  # board owner
    assert [x["body"] for x in a.get(base).json()] == ["مالک"]


def test_attachment_delete_download_acl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    b = _login(tmp_path, monkeypatch, B, "بهرام")
    c = _login(tmp_path, monkeypatch, C, "کاوه")
    ba = _own_board(a)
    a.post(f"/api/task-boards/{ba}/share", json={"user": B, "role": "editor"})
    tid = _task(a, ba)["id"]
    base = f"/api/task-boards/{ba}/tasks/{tid}/attachments"
    up_a = a.post(base, files={"file": ("گزارش ماه.pdf", b"%PDF-1", "application/pdf")})
    assert up_a.status_code == 200, up_a.text
    att_a = up_a.json()
    assert att_a["download_url"] == f"/api/attachments/{att_a['id']}/download"
    att_b = b.post(base, files={"file": ("../../evil.html", b"<script>x</script>", "text/html")}).json()

    listed = a.get(base).json()
    assert {x["id"] for x in listed} == {att_a["id"], att_b["id"]}
    assert all("stored_path" not in x and x["download_url"] for x in listed)

    # stored under <dir of INOTION_DB>/attachments, never outside it
    stored = list((tmp_path / "attachments").rglob("*"))
    files = [p for p in stored if p.is_file()]
    assert len(files) == 2
    assert all(p.resolve().is_relative_to((tmp_path / "attachments").resolve()) for p in files)

    dl = b.get(att_a["download_url"])
    assert dl.status_code == 200
    assert dl.content == b"%PDF-1"
    assert dl.headers["content-type"].startswith("application/pdf")
    cd = dl.headers["content-disposition"]
    assert cd.startswith("attachment;") and "filename*=UTF-8''" in cd
    assert "%DA%AF%D8%B2%D8%A7%D8%B1%D8%B4" in cd  # «گزارش» percent-encoded
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert c.get(att_a["download_url"]).status_code == 404

    assert c.delete(f"/api/attachments/{att_b['id']}").status_code == 404
    assert b.delete(f"/api/attachments/{att_a['id']}").status_code == 403
    assert b.delete(f"/api/attachments/{att_b['id']}").status_code == 200
    assert a.get(att_a["download_url"]).status_code == 200
    assert a.delete(f"/api/attachments/{att_a['id']}").status_code == 200
    assert not [p for p in (tmp_path / "attachments").rglob("*") if p.is_file()]


def test_attachment_upload_size_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    ba = _own_board(a)
    tid = _task(a, ba)["id"]
    big = b"x" * (10 * 1024 * 1024 + 1)
    r = a.post(f"/api/task-boards/{ba}/tasks/{tid}/attachments", files={"file": ("big.bin", big)})
    assert r.status_code == 413
    ok = a.post(f"/api/task-boards/{ba}/tasks/{tid}/attachments", files={"file": ("ok.bin", b"x" * 1024)})
    assert ok.status_code == 200


def test_attachments_dir_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from inotion.paths import attachments_dir, legacy_attachments_dir

    monkeypatch.setenv("INOTION_DB", str(tmp_path / "data" / "inotion.db"))
    monkeypatch.delenv("INOTION_ATTACHMENTS_DIR", raising=False)
    assert attachments_dir() == tmp_path / "data" / "attachments"
    monkeypatch.setenv("INOTION_ATTACHMENTS_DIR", str(tmp_path / "files"))
    assert attachments_dir() == tmp_path / "files"
    monkeypatch.delenv("INOTION_ATTACHMENTS_DIR")
    monkeypatch.delenv("INOTION_DB")
    assert attachments_dir() == legacy_attachments_dir()


# ── Fix 4: viewer is read-only ───────────────────────────────────────────────

def test_viewer_cannot_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    v = _login(tmp_path, monkeypatch, B, "بیننده")
    ba = _own_board(a)
    tid = _task(a, ba, title="دیدنی")["id"]
    assert a.post(f"/api/task-boards/{ba}/share", json={"user": B, "role": "viewer"}).status_code == 200
    roles = {b["id"]: b["role"] for b in v.get("/api/task-boards").json()}
    assert roles[ba] == "viewer"

    t = f"/api/task-boards/{ba}/tasks/{tid}"
    assert v.get(f"/api/task-boards/{ba}/tasks").status_code == 200
    assert v.get(t).status_code == 200
    assert v.get(t + "/comments").status_code == 200
    assert v.get(f"/api/task-boards/{ba}/columns").status_code == 200

    writes = [
        v.post(f"/api/task-boards/{ba}/tasks", json={"title": "نه"}),
        v.patch(t, json={"title": "نه"}),
        v.delete(t),
        v.put(f"/api/task-boards/{ba}/layout", json={"todo": [tid], "doing": [], "done": []}),
        v.post(f"/api/task-boards/{ba}/columns", json={"title": "لیست"}),
        v.patch(f"/api/task-boards/{ba}/columns/todo", json={"title": "x"}),
        v.delete(f"/api/task-boards/{ba}/columns/doing"),
        v.post(t + "/comments", json={"body": "نه"}),
        v.post(t + "/attachments", files={"file": ("a.txt", b"a", "text/plain")}),
        v.post(t + "/reminders", json={"remind_at": "2099-01-01T09:00"}),
        v.delete(t + "/reminders"),
        v.post(t + "/time-logs", json={"minutes_spent": 5}),
        v.post(f"/api/task-boards/{ba}/tasks", json={"title": "زیر", "parent_id": tid}),
    ]
    assert [w.status_code for w in writes] == [403] * len(writes)
    comment = a.post(t + "/comments", json={"body": "مالک"}).json()["id"]
    assert v.delete(f"/api/comments/{comment}").status_code == 403
    assert a.get(t).json()["title"] == "دیدنی"
    # promoting to editor restores write access
    a.post(f"/api/task-boards/{ba}/share", json={"user": B, "role": "editor"})
    assert v.patch(t, json={"title": "ویرایش"}).status_code == 200


# ── Fix 5: set-name and user search ──────────────────────────────────────────

def test_set_name_permissions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = _login(tmp_path, monkeypatch, A, "مدیر")
    b = _login(tmp_path, monkeypatch, B, "بهرام")
    from inotion.repository import Repository

    repo = Repository()
    repo.upsert_user_phone("09120000099")  # SMS signup without a name
    repo.close()

    assert b.post("/api/users/set-name", json={"user": A, "name": "هک"}).status_code == 403
    assert admin.get("/api/auth/me").json()["name"] == "مدیر"
    assert b.post("/api/users/set-name", json={"user": B, "name": "بهرام جدید"}).status_code == 200
    assert b.get("/api/auth/me").json()["name"] == "بهرام جدید"
    assert b.post("/api/users/set-name", json={"user": "09120000099", "name": "تازه"}).status_code == 200
    # once named, only self/admin may change it
    assert b.post("/api/users/set-name", json={"user": "09120000099", "name": "دوباره"}).status_code == 403
    assert admin.post("/api/users/set-name", json={"user": B, "name": "بهرام"}).status_code == 200
    assert admin.post("/api/users/set-name", json={"user": "09129999999", "name": "x"}).status_code == 404


def test_user_search_named_only_minimal_fields(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    _login(tmp_path, monkeypatch, B, "بهرام")
    from inotion.repository import Repository

    repo = Repository()
    repo.upsert_user_phone("09120000088")  # unnamed
    repo.close()
    found = a.get("/api/users/search?q=0912000008&limit=20").json()
    assert found == []
    allu = a.get("/api/users/search?q=&limit=50").json()
    assert {u["identity"] for u in allu} == {A, B}
    assert all(set(u) == {"identity", "name", "username"} for u in allu)
    by_phone = a.get(f"/api/users/search?q={B}").json()
    assert [u["name"] for u in by_phone] == ["بهرام"]


# ── Fix 6: voice transcribe auth + size ──────────────────────────────────────

def test_voice_requires_login_and_limits_size(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _env(tmp_path, monkeypatch)
    from inotion.web import app as appmod

    async def fake_transcribe(content: bytes, filename: str) -> str:
        return "سلام"

    monkeypatch.setattr(appmod, "transcribe_audio", fake_transcribe)
    anon = TestClient(appmod.create_app())
    assert anon.post("/api/voice/transcribe", files={"audio": ("v.webm", b"abc")}).status_code == 401
    a = _login(tmp_path, monkeypatch, A, "احسان")
    assert a.post("/api/voice/transcribe", files={"audio": ("v.webm", b"abc")}).json() == {"text": "سلام"}
    big = b"x" * (10 * 1024 * 1024 + 1)
    assert a.post("/api/voice/transcribe", files={"audio": ("v.webm", big)}).status_code == 413


# ── Fix 7: legacy /api/agent ─────────────────────────────────────────────────

def test_legacy_agent_hides_traceback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    b = _login(tmp_path, monkeypatch, B, "بهرام")
    from inotion.web import app as appmod

    def boom(*args: Any, **kwargs: Any):
        raise ValueError("internal-secret-detail /etc/passwd")
        yield  # pragma: no cover

    monkeypatch.setattr(appmod, "stream_agent", boom)
    r = a.post("/api/agent", json={"instruction": "سلام"})
    assert r.status_code == 500
    assert "internal-secret-detail" not in r.text and "Traceback" not in r.text
    assert "دستیار" in r.json()["detail"]
    assert a.post("/api/agent", json={"instruction": "x", "board_id": "abc"}).status_code == 400
    assert a.post("/api/agent", json={"instruction": "x", "board_id": True}).status_code == 400
    assert a.post("/api/agent", json={"instruction": "x", "board_id": _own_board(b)}).status_code == 404


# ── Fix 8: daily digest SMS really gets sent ─────────────────────────────────

def test_daily_digest_sends_sms(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    from inotion.web import agent_runner, pishgam_otp

    sent: dict[str, str] = {}

    async def fake_send_sms(phone: str, message: str, timeout: float = 10.0) -> bool:
        sent["phone"] = phone
        sent["message"] = message
        return True

    monkeypatch.setattr(agent_runner, "generate_daily_digest", lambda repo, owner: "خلاصهٔ امروز")
    monkeypatch.setattr(pishgam_otp, "send_sms", fake_send_sms)
    r = a.post("/api/agent/daily-digest")
    assert r.status_code == 200, r.text
    assert r.json() == {"digest": "خلاصهٔ امروز", "sms_sent": True}
    assert sent == {"phone": A, "message": "خلاصهٔ امروز"}


# ── Fix 14: "today" is Tehran-local ──────────────────────────────────────────

def test_today_uses_team_timezone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from inotion import repository as repomod
    from inotion.web import app as appmod

    # UTC+14 and UTC-11 are always on different calendar dates.
    for tz in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):
        monkeypatch.setenv("INOTION_TZ", tz)
        expected = datetime.now(ZoneInfo(tz)).date().isoformat()
        assert repomod._today_str() == expected
        assert appmod._local_today_iso() == expected


def test_today_and_inbox_match_full_iso_due(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "today.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "0")
    monkeypatch.setenv("INOTION_TZ", "Asia/Tehran")
    from inotion.web.app import _local_today_iso, create_app

    c = TestClient(create_app())
    bid = c.get("/api/task-boards").json()[0]["id"]
    today = _local_today_iso()
    made = c.post(f"/api/task-boards/{bid}/tasks", json={"title": "امروز", "due_at": f"{today}T23:30"})
    assert made.status_code == 200, made.text
    assert made.json()["due_at"].startswith(today)
    assert any(t["title"] == "امروز" for t in c.get("/api/tasks/today").json())
    assert any(t["title"] == "امروز" for t in c.get("/api/tasks/upcoming?days=0").json())
    assert any(t["title"] == "امروز" for t in c.get("/api/inbox").json()["due_today"])
    assert c.get("/api/stats/daily").json()["today_total"] == 1


# ── Agent stream hygiene (requested by the agent-tools owner) ────────────────

def test_agent_stream_limits_and_hides_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    from inotion.web import app as appmod

    assert a.post("/api/agent/stream", json={"message": "x" * 4001}).status_code == 422

    def boom(*args: Any, **kwargs: Any):
        raise ValueError("db-password=hunter2")
        yield  # pragma: no cover

    monkeypatch.setattr(appmod, "stream_agent", boom)
    r = a.post("/api/agent/stream", json={"message": "سلام"})
    assert r.status_code == 200
    assert "hunter2" not in r.text
    assert "data: [ERROR] دستیار با خطا روبه‌رو شد." in r.text


def test_clear_agent_history_without_board_clears_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _login(tmp_path, monkeypatch, A, "احسان")
    b = _login(tmp_path, monkeypatch, B, "بهرام")
    from inotion.repository import Repository

    ba = _own_board(a)
    repo = Repository()
    repo.save_agent_message(ba, A, "user", "روی برد")
    repo.save_agent_message(None, A, "user", "بدون برد")
    repo.save_agent_message(None, B, "user", "مال بهرام")
    repo.close()
    assert len(a.get("/api/agent/history").json()) == 2
    assert a.delete("/api/agent/history").json() == {"ok": True, "removed": 2}
    assert a.get("/api/agent/history").json() == []
    assert a.get(f"/api/agent/history?board_id={ba}").json() == []
    assert [m["content"] for m in b.get("/api/agent/history").json()] == ["مال بهرام"]
