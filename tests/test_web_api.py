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


def test_health_and_tasks_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(tmp_path, monkeypatch)
    assert c.get("/api/health").json() == {"status": "ok"}
    assert c.get("/api/tasks").json() == []


def test_create_patch_delete_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(tmp_path, monkeypatch)
    r = c.post("/api/tasks", json={"title": "Web task", "tags": ["x"], "status": "todo"})
    assert r.status_code == 200
    tid = r.json()["id"]
    pr = c.patch(
        f"/api/tasks/{tid}",
        json={"title": "Updated", "tags": ["y"], "status": "doing"},
    )
    assert pr.status_code == 200
    assert pr.json()["title"] == "Updated"
    assert pr.json()["status"] == "doing"
    board = c.put("/api/board", json={"todo": [], "doing": [tid], "done": []})
    assert board.status_code == 200
    dr = c.delete(f"/api/tasks/{tid}")
    assert dr.status_code == 200


def test_index_html(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(tmp_path, monkeypatch)
    r = c.get("/")
    assert r.status_code == 200
    assert "iNotion" in r.text
