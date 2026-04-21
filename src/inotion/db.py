from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 7


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def connect(db_file: Path) -> sqlite3.Connection:
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_file, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            google_sub TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            name TEXT,
            picture TEXT,
            calendar_credentials_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS boards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_email TEXT NOT NULL,
            title TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            body TEXT,
            status TEXT NOT NULL DEFAULT 'todo'
                CHECK (status IN ('todo', 'doing', 'done')),
            due_at TEXT,
            calendar_event_id TEXT,
            position INTEGER NOT NULL DEFAULT 0,
            owner_email TEXT NOT NULL DEFAULT '',
            board_id INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE
        );

        CREATE TABLE IF NOT EXISTS task_tags (
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
            PRIMARY KEY (task_id, tag_id)
        );

        CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
        CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(due_at);
        CREATE INDEX IF NOT EXISTS idx_tasks_status_position ON tasks(status, position);

        CREATE TABLE IF NOT EXISTS otp_challenges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT NOT NULL,
            code_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_otp_phone ON otp_challenges(phone);
        """
    )
    migrate_schema(conn)
    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
    conn.commit()


def migrate_schema(conn: sqlite3.Connection) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    if cols and "position" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    if cols and "owner_email" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN owner_email TEXT NOT NULL DEFAULT ''")

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            google_sub TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            name TEXT,
            picture TEXT,
            calendar_credentials_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS boards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_email TEXT NOT NULL,
            title TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )

    # دیتابیس‌های قدیمی: جدول boards بدون owner_email/position/… — کوئری‌های وب 500 می‌دادند
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='boards'"
    ).fetchone():
        def _board_cols() -> set[str]:
            return {r[1] for r in conn.execute("PRAGMA table_info(boards)").fetchall()}

        bc = _board_cols()
        if bc:
            stamp = _now_iso()
            if "owner_email" not in bc:
                conn.execute(
                    "ALTER TABLE boards ADD COLUMN owner_email TEXT NOT NULL DEFAULT ''"
                )
                bc = _board_cols()
            if "position" not in bc:
                conn.execute(
                    "ALTER TABLE boards ADD COLUMN position INTEGER NOT NULL DEFAULT 0"
                )
                bc = _board_cols()
            if "created_at" not in bc:
                conn.execute("ALTER TABLE boards ADD COLUMN created_at TEXT NOT NULL DEFAULT ''")
                bc = _board_cols()
            if "updated_at" not in bc:
                conn.execute("ALTER TABLE boards ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''")
            conn.execute(
                """
                UPDATE boards
                SET created_at = ?, updated_at = ?
                WHERE (created_at IS NULL OR trim(created_at) = '')
                   OR (updated_at IS NULL OR trim(updated_at) = '')
                """,
                (stamp, stamp),
            )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS otp_challenges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT NOT NULL,
            code_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_otp_phone ON otp_challenges(phone)")

    cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    if cols and "board_id" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN board_id INTEGER")

    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tasks'"
    ).fetchone():
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_owner ON tasks(owner_email)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_board ON tasks(board_id)")
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='boards'"
    ).fetchone():
        conn.execute("CREATE INDEX IF NOT EXISTS idx_boards_owner ON boards(owner_email)")

    now = _now_iso()
    if conn.execute("SELECT COUNT(*) AS c FROM boards").fetchone()["c"] == 0:
        conn.execute(
            "INSERT INTO boards(owner_email, title, position, created_at, updated_at) VALUES ('', ?, 0, ?, ?)",
            ("اصلی", now, now),
        )

    for row in conn.execute("SELECT id, owner_email, board_id FROM tasks WHERE board_id IS NULL").fetchall():
        oid = row["owner_email"] or ""
        bid = conn.execute(
            "SELECT id FROM boards WHERE owner_email = ? ORDER BY id LIMIT 1",
            (oid,),
        ).fetchone()
        if not bid:
            conn.execute(
                "INSERT INTO boards(owner_email, title, position, created_at, updated_at) VALUES (?, ?, 0, ?, ?)",
                (oid, "اصلی", now, now),
            )
            bid = conn.execute(
                "SELECT id FROM boards WHERE owner_email = ? ORDER BY id DESC LIMIT 1",
                (oid,),
            ).fetchone()
        conn.execute("UPDATE tasks SET board_id = ? WHERE id = ?", (int(bid["id"]), int(row["id"])))

    row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    if row is not None:
        try:
            v = int(row["value"])
        except (TypeError, ValueError):
            v = 1
        if v < SCHEMA_VERSION:
            conn.execute(
                "UPDATE meta SET value = ? WHERE key = 'schema_version'",
                (str(SCHEMA_VERSION),),
            )
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()


def row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {k: row[k] for k in row.keys()}
