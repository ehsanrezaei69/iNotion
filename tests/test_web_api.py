from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient


def _client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "webtest.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "0")
    from inotion.web.app import create_app

    return TestClient(create_app())


def test_health_and_board_tasks_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(tmp_path, monkeypatch)
    assert c.get("/api/health").json() == {"status": "ok"}
    boards = c.get("/api/task-boards").json()
    assert len(boards) >= 1
    bid = boards[0]["id"]
    assert c.get(f"/api/task-boards/{bid}/tasks").json() == []


def test_create_patch_delete_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(tmp_path, monkeypatch)
    boards = c.get("/api/task-boards").json()
    bid = boards[0]["id"]
    r = c.post(
        f"/api/task-boards/{bid}/tasks",
        json={"title": "Web task", "tags": ["x"], "status": "todo"},
    )
    assert r.status_code == 200
    tid = r.json()["id"]
    pr = c.patch(
        f"/api/task-boards/{bid}/tasks/{tid}",
        json={"title": "Updated", "tags": ["y"], "status": "doing"},
    )
    assert pr.status_code == 200
    assert pr.json()["title"] == "Updated"
    assert pr.json()["status"] == "doing"
    board = c.put(
        f"/api/task-boards/{bid}/layout",
        json={"todo": [], "doing": [tid], "done": []},
    )
    assert board.status_code == 200
    dr = c.delete(f"/api/task-boards/{bid}/tasks/{tid}")
    assert dr.status_code == 200


def test_index_html(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(tmp_path, monkeypatch)
    r = c.get("/")
    assert r.status_code == 200
    assert "iNotion" in r.text


def test_board_spa_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(tmp_path, monkeypatch)
    boards = c.get("/api/task-boards").json()
    bid = boards[0]["id"]
    r = c.get(f"/b/{bid}")
    assert r.status_code == 200
    assert "iNotion" in r.text


def test_user_settings_default_auth_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(tmp_path, monkeypatch)
    r = c.get("/api/user/settings")
    assert r.status_code == 200
    data = r.json()
    assert data["ai_provider"] == "deepseek"
    assert data["persist_available"] is False
    bad = c.patch(
        "/api/user/settings", json={"ai_provider": "openai"}
    )
    assert bad.status_code == 400


def test_time_log_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(tmp_path, monkeypatch)
    boards = c.get("/api/task-boards").json()
    bid = boards[0]["id"]
    created = c.post(f"/api/task-boards/{bid}/tasks", json={"title": "Timer task"})
    assert created.status_code == 200
    tid = created.json()["id"]
    log = c.post(
        f"/api/task-boards/{bid}/tasks/{tid}/time-logs",
        json={"minutes_spent": 25, "note": "focus session"},
    )
    assert log.status_code == 200
    listed = c.get(f"/api/task-boards/{bid}/tasks/{tid}/time-logs")
    assert listed.status_code == 200
    data = listed.json()
    assert data["summary"]["total_minutes"] == 25
    assert len(data["items"]) == 1
