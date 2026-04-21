"""Legacy SQLite: boards table without owner_email caused /api/task-boards to 500."""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("fastapi")


def test_init_schema_migrates_minimal_boards_table(tmp_path: Path) -> None:
    db = tmp_path / "legacy.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT INTO meta VALUES ('schema_version', '1')")
    conn.execute("CREATE TABLE boards (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL)")
    conn.execute("INSERT INTO boards(title) VALUES ('قدیمی')")
    conn.execute(
        """
        CREATE TABLE tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            body TEXT,
            status TEXT NOT NULL DEFAULT 'todo',
            due_at TEXT,
            calendar_event_id TEXT,
            position INTEGER NOT NULL DEFAULT 0,
            owner_email TEXT NOT NULL DEFAULT '',
            board_id INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()

    from inotion.db import connect, init_schema

    c2 = connect(db)
    init_schema(c2)
    cols = {r[1] for r in c2.execute("PRAGMA table_info(boards)").fetchall()}
    assert "owner_email" in cols
    assert "position" in cols
    rows = c2.execute(
        """
        SELECT b.id, b.title, b.position, b.created_at, b.updated_at,
          (SELECT COUNT(*) FROM tasks t WHERE t.board_id = b.id) AS task_count
        FROM boards b
        WHERE b.owner_email = ?
        """,
        ("",),
    ).fetchall()
    assert len(rows) == 1
    c2.close()
