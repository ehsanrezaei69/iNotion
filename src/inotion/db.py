from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 12


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def connect(db_file: Path) -> sqlite3.Connection:
    db_file.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False is safe here: each request gets its own Repository
    # instance, and WAL mode handles concurrent readers/writers at the file level.
    conn = sqlite3.connect(
        db_file,
        detect_types=sqlite3.PARSE_DECLTYPES,
        check_same_thread=False,
    )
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
            username TEXT UNIQUE,
            phone TEXT UNIQUE,
            password_hash TEXT,
            name TEXT,
            picture TEXT,
            calendar_credentials_json TEXT,
            ai_provider TEXT NOT NULL DEFAULT 'deepseek'
                CHECK (ai_provider IN ('deepseek', 'openai')),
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
        
        CREATE TABLE IF NOT EXISTS board_members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
            user_email TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'editor' CHECK (role IN ('viewer', 'editor')),
            created_at TEXT NOT NULL,
            UNIQUE(board_id, user_email)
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
            priority TEXT NOT NULL DEFAULT 'medium'
                CHECK (priority IN ('high', 'medium', 'low')),
            parent_id INTEGER,
            assignee_email TEXT,
            recurrence TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            color TEXT NOT NULL DEFAULT '#6366f1'
        );

        CREATE TABLE IF NOT EXISTS task_tags (
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
            PRIMARY KEY (task_id, tag_id)
        );

        CREATE TABLE IF NOT EXISTS attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            size_bytes INTEGER,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS agent_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            board_id INTEGER,
            owner_email TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            remind_at TEXT NOT NULL,
            sent INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS task_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            author_email TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS task_activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            actor_email TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS task_time_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            actor_email TEXT NOT NULL,
            minutes_spent INTEGER NOT NULL CHECK (minutes_spent > 0),
            note TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS otp_challenges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT NOT NULL,
            code_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
        CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(due_at);
        CREATE INDEX IF NOT EXISTS idx_tasks_status_position ON tasks(status, position);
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


def _add_col(conn: sqlite3.Connection, existing: set[str], table: str, col: str, dfn: str) -> None:
    """ALTER TABLE … ADD COLUMN only when column is absent."""
    if col not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {dfn}")
        existing.add(col)


def migrate_schema(conn: sqlite3.Connection) -> None:  # noqa: C901
    """Incremental migrations — safe to run on every startup."""
    t_cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
    _add_col(conn, t_cols, "tasks", "position",       "INTEGER NOT NULL DEFAULT 0")
    _add_col(conn, t_cols, "tasks", "owner_email",    "TEXT NOT NULL DEFAULT ''")
    _add_col(conn, t_cols, "tasks", "board_id",       "INTEGER")
    _add_col(conn, t_cols, "tasks", "priority",       "TEXT NOT NULL DEFAULT 'medium'")
    _add_col(conn, t_cols, "tasks", "parent_id",      "INTEGER")
    _add_col(conn, t_cols, "tasks", "assignee_email", "TEXT")
    _add_col(conn, t_cols, "tasks", "recurrence",     "TEXT")

    tag_cols = {r[1] for r in conn.execute("PRAGMA table_info(tags)").fetchall()}
    _add_col(conn, tag_cols, "tags", "color", "TEXT NOT NULL DEFAULT '#6366f1'")

    # step 1: ensure core tables exist (no indices that reference new columns yet)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            google_sub TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            name TEXT,
            picture TEXT,
            calendar_credentials_json TEXT,
            ai_provider TEXT NOT NULL DEFAULT 'deepseek'
                CHECK (ai_provider IN ('deepseek', 'openai')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS boards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS board_members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
            user_email TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'editor' CHECK (role IN ('viewer', 'editor')),
            created_at TEXT NOT NULL,
            UNIQUE(board_id, user_email)
        );
        CREATE TABLE IF NOT EXISTS otp_challenges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT NOT NULL,
            code_hash TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            size_bytes INTEGER,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS agent_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            board_id INTEGER,
            owner_email TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            remind_at TEXT NOT NULL,
            sent INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS task_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            author_email TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS task_activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            actor_email TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS task_time_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            actor_email TEXT NOT NULL,
            minutes_spent INTEGER NOT NULL CHECK (minutes_spent > 0),
            note TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_otp_phone ON otp_challenges(phone);
        """
    )

    # step 2: add missing columns to boards BEFORE creating board-related indices
    bc = {r[1] for r in conn.execute("PRAGMA table_info(boards)").fetchall()}
    stamp = _now_iso()
    _add_col(conn, bc, "boards", "owner_email", "TEXT NOT NULL DEFAULT ''")
    _add_col(conn, bc, "boards", "position",    "INTEGER NOT NULL DEFAULT 0")
    _add_col(conn, bc, "boards", "created_at",  "TEXT NOT NULL DEFAULT ''")
    _add_col(conn, bc, "boards", "updated_at",  "TEXT NOT NULL DEFAULT ''")
    conn.execute(
        "UPDATE boards SET created_at=?, updated_at=? WHERE trim(created_at)='' OR trim(updated_at)=''",
        (stamp, stamp),
    )

    # normalize assignee_email to lowercase for any rows stored with mixed case
    conn.execute(
        "UPDATE tasks SET assignee_email = LOWER(assignee_email) "
        "WHERE assignee_email IS NOT NULL AND assignee_email != LOWER(assignee_email)"
    )

    u_cols = {r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    _add_col(
        conn,
        u_cols,
        "users",
        "ai_provider",
        "TEXT NOT NULL DEFAULT 'deepseek'",
    )
    _add_col(conn, u_cols, "users", "username", "TEXT")
    _add_col(conn, u_cols, "users", "phone", "TEXT")
    _add_col(conn, u_cols, "users", "password_hash", "TEXT")
    _add_col(conn, u_cols, "users", "alt_email", "TEXT")
    conn.execute(
        "UPDATE users SET ai_provider = 'deepseek' "
        "WHERE ai_provider IS NULL OR trim(ai_provider) = '' "
        "OR LOWER(ai_provider) NOT IN ('deepseek', 'openai')"
    )

    # step 3: now all columns exist — create indices safely
    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_tasks_owner ON tasks(owner_email);
        CREATE INDEX IF NOT EXISTS idx_tasks_board ON tasks(board_id);
        CREATE INDEX IF NOT EXISTS idx_tasks_parent ON tasks(parent_id);
        CREATE INDEX IF NOT EXISTS idx_tasks_assignee ON tasks(assignee_email);
        CREATE INDEX IF NOT EXISTS idx_boards_owner ON boards(owner_email);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_users_alt_email_unique
          ON users(alt_email) WHERE alt_email IS NOT NULL AND trim(alt_email) <> '';
        CREATE INDEX IF NOT EXISTS idx_board_members_board ON board_members(board_id);
        CREATE INDEX IF NOT EXISTS idx_board_members_user ON board_members(user_email);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_unique
          ON users(username) WHERE username IS NOT NULL AND trim(username) <> '';
        CREATE UNIQUE INDEX IF NOT EXISTS idx_users_phone_unique
          ON users(phone) WHERE phone IS NOT NULL AND trim(phone) <> '';
        CREATE INDEX IF NOT EXISTS idx_reminders_remind_at ON reminders(remind_at, sent);
        CREATE INDEX IF NOT EXISTS idx_task_comments_task ON task_comments(task_id);
        CREATE INDEX IF NOT EXISTS idx_task_activity_task ON task_activity(task_id);
        CREATE INDEX IF NOT EXISTS idx_task_time_logs_task ON task_time_logs(task_id);
        CREATE INDEX IF NOT EXISTS idx_task_time_logs_actor ON task_time_logs(actor_email);
        CREATE INDEX IF NOT EXISTS idx_agent_messages_board ON agent_messages(board_id, owner_email);
        CREATE INDEX IF NOT EXISTS idx_attachments_task ON attachments(task_id);
        """
    )

    now = _now_iso()
    if conn.execute("SELECT COUNT(*) AS c FROM boards").fetchone()["c"] == 0:
        conn.execute(
            "INSERT INTO boards(owner_email,title,position,created_at,updated_at) VALUES ('',?,0,?,?)",
            ("اصلی", now, now),
        )

    # backfill board_id for orphan tasks
    for row in conn.execute("SELECT id, owner_email FROM tasks WHERE board_id IS NULL").fetchall():
        oid = row["owner_email"] or ""
        bid = conn.execute(
            "SELECT id FROM boards WHERE owner_email=? ORDER BY id LIMIT 1", (oid,)
        ).fetchone()
        if not bid:
            conn.execute(
                "INSERT INTO boards(owner_email,title,position,created_at,updated_at) VALUES (?,?,0,?,?)",
                (oid, "اصلی", now, now),
            )
            bid = conn.execute(
                "SELECT id FROM boards WHERE owner_email=? ORDER BY id DESC LIMIT 1", (oid,)
            ).fetchone()
        conn.execute("UPDATE tasks SET board_id=? WHERE id=?", (int(bid["id"]), int(row["id"])))

    # bump version
    row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    if row is not None:
        try:
            v = int(row["value"])
        except (TypeError, ValueError):
            v = 1
        if v < SCHEMA_VERSION:
            conn.execute("UPDATE meta SET value=? WHERE key='schema_version'", (str(SCHEMA_VERSION),))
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
