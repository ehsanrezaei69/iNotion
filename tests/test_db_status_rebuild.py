"""Rebuilding tasks (dropping the status CHECK) must not cascade-delete child rows."""

from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

CHILD_TABLES = (
    "task_comments",
    "attachments",
    "reminders",
    "task_activity",
    "task_time_logs",
    "task_tags",
)


def _legacy_db_module():
    path = Path(__file__).parent / "fixtures" / "db_77c17be.py"
    spec = importlib.util.spec_from_file_location("inotion_db_77c17be", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _build_legacy_db(db: Path) -> None:
    legacy = _legacy_db_module()
    conn = legacy.connect(db)
    legacy.init_schema(conn)
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='tasks'").fetchone()[0]
    assert "'todo', 'doing', 'done'" in sql  # really the old schema
    now = "2026-01-01T00:00:00Z"
    bid = conn.execute(
        "INSERT INTO boards(owner_email, title, position, created_at, updated_at) VALUES ('u', 'b', 0, ?, ?)",
        (now, now),
    ).lastrowid
    tid = conn.execute(
        "INSERT INTO tasks(title, status, owner_email, board_id, created_at, updated_at) VALUES ('t', 'todo', 'u', ?, ?, ?)",
        (bid, now, now),
    ).lastrowid
    gid = conn.execute("INSERT INTO tags(name) VALUES ('x')").lastrowid
    conn.execute("INSERT INTO task_tags(task_id, tag_id) VALUES (?, ?)", (tid, gid))
    conn.execute(
        "INSERT INTO task_comments(task_id, author_email, body, created_at) VALUES (?, 'u', 'c', ?)",
        (tid, now),
    )
    conn.execute(
        "INSERT INTO attachments(task_id, filename, stored_path, size_bytes, created_at) VALUES (?, 'f', '/x/f', 1, ?)",
        (tid, now),
    )
    conn.execute(
        "INSERT INTO reminders(task_id, remind_at, sent, created_at) VALUES (?, ?, 0, ?)",
        (tid, now, now),
    )
    conn.execute(
        "INSERT INTO task_activity(task_id, actor_email, action, detail, created_at) VALUES (?, 'u', 'created', NULL, ?)",
        (tid, now),
    )
    conn.execute(
        "INSERT INTO task_time_logs(task_id, actor_email, minutes_spent, note, created_at) VALUES (?, 'u', 5, NULL, ?)",
        (tid, now),
    )
    conn.commit()
    conn.close()


def _counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {t: int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]) for t in CHILD_TABLES}


def test_status_check_rebuild_keeps_child_rows(tmp_path: Path) -> None:
    db = tmp_path / "legacy.db"
    _build_legacy_db(db)

    from inotion.db import connect, init_schema

    conn = connect(db)
    before = _counts(conn)
    assert all(v == 1 for v in before.values()), before
    init_schema(conn)

    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='tasks'").fetchone()[0]
    assert "'todo', 'doing', 'done'" not in sql  # the CHECK was really dropped
    assert _counts(conn) == before
    assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 1
    assert int(conn.execute("PRAGMA foreign_keys").fetchone()[0]) == 1
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    # custom column keys work after the rebuild
    conn.execute("UPDATE tasks SET status = 'c1'")
    conn.commit()
    conn.close()


def test_rebuild_survives_open_transaction(tmp_path: Path) -> None:
    """Earlier DML in init_schema leaves a transaction open; the rebuild must still be safe."""
    db = tmp_path / "legacy2.db"
    _build_legacy_db(db)

    from inotion.db import _drop_task_status_enum, connect

    conn = connect(db)
    conn.execute("UPDATE boards SET title = 'b2'")  # opens an implicit transaction
    assert conn.in_transaction
    _drop_task_status_enum(conn)
    assert _counts(conn) == {t: 1 for t in CHILD_TABLES}
    assert conn.execute("SELECT title FROM boards").fetchone()[0] == "b2"
    conn.close()


def test_init_schema_runs_once_per_db(tmp_path: Path, monkeypatch) -> None:
    from inotion import db as dbmod
    from inotion.repository import Repository

    calls: list[int] = []
    real = dbmod.init_schema

    def counting(conn: sqlite3.Connection) -> None:
        calls.append(1)
        real(conn)

    monkeypatch.setattr(dbmod, "init_schema", counting)
    p = tmp_path / "once.db"
    for _ in range(3):
        Repository(p).close()
    assert len(calls) == 1
    Repository(tmp_path / "other.db").close()
    assert len(calls) == 2
