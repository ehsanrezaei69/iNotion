from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 17

logger = logging.getLogger(__name__)

# init_schema می‌نویسد و قفل نوشتن SQLite را می‌گیرد؛ برای هر فایل در هر پروسه یک بار کافی است.
_SCHEMA_READY: set[tuple[str, int, int]] = set()
_SCHEMA_LOCK = threading.Lock()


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


def _schema_key(db_file: Path) -> tuple[str, int, int] | None:
    try:
        st = os.stat(db_file)
    except OSError:
        return None
    # inode را هم در کلید می‌گذاریم تا اگر فایل پاک و دوباره ساخته شد، اسکیما دوباره اجرا شود.
    return (str(Path(db_file).resolve()), int(st.st_dev), int(st.st_ino))


def ensure_schema(conn: sqlite3.Connection, db_file: Path) -> None:
    """init_schema فقط یک بار برای هر فایل دیتابیس در هر پروسه."""
    key = _schema_key(db_file)
    if key is not None and key in _SCHEMA_READY:
        return
    with _SCHEMA_LOCK:
        key = _schema_key(db_file)
        if key is not None and key in _SCHEMA_READY:
            return
        init_schema(conn)
        key = _schema_key(db_file)
        if key is not None:
            _SCHEMA_READY.add(key)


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
                CHECK (length(trim(status)) > 0),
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
            assigned_by TEXT,
            mirror_id INTEGER,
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

        CREATE TABLE IF NOT EXISTS person_tags (
            owner_key TEXT NOT NULL,
            name TEXT NOT NULL COLLATE NOCASE,
            used_at TEXT NOT NULL,
            PRIMARY KEY (owner_key, name)
        );

        CREATE TABLE IF NOT EXISTS attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            size_bytes INTEGER,
            uploaded_by TEXT,
            content_type TEXT,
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
            attempts INTEGER NOT NULL DEFAULT 0,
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
    _add_col(conn, t_cols, "tasks", "assigned_by",    "TEXT")
    _add_col(conn, t_cols, "tasks", "mirror_id",      "INTEGER")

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

    otp_cols = {r[1] for r in conn.execute("PRAGMA table_info(otp_challenges)").fetchall()}
    _add_col(conn, otp_cols, "otp_challenges", "attempts", "INTEGER NOT NULL DEFAULT 0")
    att_cols = {r[1] for r in conn.execute("PRAGMA table_info(attachments)").fetchall()}
    _add_col(conn, att_cols, "attachments", "uploaded_by", "TEXT")
    _add_col(conn, att_cols, "attachments", "content_type", "TEXT")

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
    _add_col(conn, u_cols, "users", "ui_prefs", "TEXT")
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

        CREATE TABLE IF NOT EXISTS attendance_days (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_identity TEXT NOT NULL,
            work_date TEXT NOT NULL,
            check_in_at TEXT,
            check_out_at TEXT,
            check_in_source TEXT NOT NULL DEFAULT 'live'
                CHECK (check_in_source IN ('live', 'manual')),
            check_out_source TEXT CHECK (check_out_source IN ('live', 'manual')),
            late_minutes INTEGER NOT NULL DEFAULT 0,
            late_penalty_minutes INTEGER NOT NULL DEFAULT 0,
            extra_deduct_minutes INTEGER NOT NULL DEFAULT 0,
            work_mode TEXT NOT NULL DEFAULT 'office'
                CHECK (work_mode IN ('office', 'remote')),
            note TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(user_identity, work_date)
        );
        CREATE TABLE IF NOT EXISTS attendance_deductions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            day_id INTEGER NOT NULL REFERENCES attendance_days(id) ON DELETE CASCADE,
            minutes INTEGER NOT NULL CHECK (minutes > 0 AND minutes <= 720),
            reason TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'live' CHECK (source IN ('live', 'manual')),
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS leave_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_identity TEXT NOT NULL,
            leave_type TEXT NOT NULL CHECK (leave_type IN ('daily', 'hourly', 'sick', 'remote')),
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            start_time TEXT,
            end_time TEXT,
            minutes INTEGER,
            reason TEXT,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'approved', 'rejected')),
            reviewer_identity TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_attendance_days_user_date
          ON attendance_days(user_identity, work_date);
        CREATE INDEX IF NOT EXISTS idx_attendance_days_date ON attendance_days(work_date);
        CREATE INDEX IF NOT EXISTS idx_attendance_deductions_day ON attendance_deductions(day_id);
        CREATE INDEX IF NOT EXISTS idx_leave_user ON leave_requests(user_identity, start_date);
        CREATE INDEX IF NOT EXISTS idx_leave_status ON leave_requests(status);
        CREATE TABLE IF NOT EXISTS attendance_corrections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_identity TEXT NOT NULL,
            work_date TEXT NOT NULL,
            field TEXT NOT NULL CHECK (field IN ('check_in', 'check_out')),
            proposed_at TEXT NOT NULL,
            current_at TEXT,
            reason TEXT,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'approved', 'rejected')),
            reviewer_identity TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_att_corr_user ON attendance_corrections(user_identity, work_date);
        CREATE INDEX IF NOT EXISTS idx_att_corr_status ON attendance_corrections(status);
        """
    )

    # attendance_days.work_mode — added after first attendance schema
    try:
        ad_cols = {r[1] for r in conn.execute("PRAGMA table_info(attendance_days)").fetchall()}
        _add_col(conn, ad_cols, "attendance_days", "work_mode", "TEXT NOT NULL DEFAULT 'office'")
        _add_col(conn, ad_cols, "attendance_days", "overtime_minutes", "INTEGER NOT NULL DEFAULT 0")
    except sqlite3.OperationalError:
        pass

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attendance_hour_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_identity TEXT NOT NULL,
            work_date TEXT NOT NULL,
            minutes INTEGER NOT NULL,
            reason TEXT,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'approved', 'rejected')),
            reviewer_identity TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_att_hour_user
          ON attendance_hour_requests(user_identity, work_date, status)
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attendance_late_rules (
            user_identity TEXT NOT NULL,
            weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
            enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
            grace_time TEXT NOT NULL DEFAULT '09:00',
            exit_time TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (user_identity, weekday)
        )
        """
    )
    try:
        lr_cols = {r[1] for r in conn.execute("PRAGMA table_info(attendance_late_rules)").fetchall()}
        _add_col(conn, lr_cols, "attendance_late_rules", "exit_time", "TEXT")
    except sqlite3.OperationalError:
        pass
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS leave_remote_days (
            leave_id INTEGER NOT NULL,
            work_date TEXT NOT NULL,
            minutes INTEGER NOT NULL,
            PRIMARY KEY (leave_id, work_date)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS leave_remote_tasks (
            leave_id INTEGER NOT NULL,
            work_date TEXT NOT NULL,
            task_id INTEGER NOT NULL,
            PRIMARY KEY (leave_id, work_date, task_id)
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_leave_remote_task
          ON leave_remote_tasks(task_id)
        """
    )

    # widen leave_type CHECK to include remote
    row_sql = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='leave_requests'"
    ).fetchone()
    ddl = (row_sql["sql"] or "") if row_sql else ""
    if ddl and "remote" not in ddl:
        conn.executescript(
            """
            ALTER TABLE leave_requests RENAME TO leave_requests_old;
            CREATE TABLE leave_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_identity TEXT NOT NULL,
                leave_type TEXT NOT NULL CHECK (leave_type IN ('daily', 'hourly', 'sick', 'remote')),
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                start_time TEXT,
                end_time TEXT,
                minutes INTEGER,
                reason TEXT,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'approved', 'rejected')),
                reviewer_identity TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO leave_requests(
              id, user_identity, leave_type, start_date, end_date, start_time, end_time,
              minutes, reason, status, reviewer_identity, created_at, updated_at
            )
            SELECT id, user_identity, leave_type, start_date, end_date, start_time, end_time,
              minutes, reason, status, reviewer_identity, created_at, updated_at
            FROM leave_requests_old;
            DROP TABLE leave_requests_old;
            CREATE INDEX IF NOT EXISTS idx_leave_user ON leave_requests(user_identity, start_date);
            CREATE INDEX IF NOT EXISTS idx_leave_status ON leave_requests(status);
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

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS board_columns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            board_id INTEGER NOT NULL,
            key TEXT NOT NULL,
            title TEXT NOT NULL,
            position INTEGER NOT NULL,
            is_done INTEGER NOT NULL DEFAULT 0,
            UNIQUE (board_id, key)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_board_columns_board ON board_columns(board_id, position)"
    )
    bc_cols = {r[1] for r in conn.execute("PRAGMA table_info(board_columns)").fetchall()}
    _add_col(conn, bc_cols, "board_columns", "color", "TEXT")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS person_tags (
            owner_key TEXT NOT NULL,
            name TEXT NOT NULL COLLATE NOCASE,
            used_at TEXT NOT NULL,
            PRIMARY KEY (owner_key, name)
        )
        """
    )
    _seed_board_columns(conn)
    _drop_task_status_enum(conn)
    _migrate_attendance_audit(conn)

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


def _migrate_attendance_audit(conn: sqlite3.Connection) -> None:
    """Attendance: who created a deduction, additive overtime requests, ISO leave dates.

    - attendance_deductions.created_by: NULL on legacy rows = treated as admin-created.
    - attendance_hour_requests.kind: 'set' (monthly import, replaces the day's
      adjustment) or 'overtime' (staff overtime request, added on approval).
    - leave_requests saved with Jalali or slash dates are rewritten as Gregorian ISO.
    Idempotent; safe to run on every start.
    """
    try:
        ded_cols = {r[1] for r in conn.execute("PRAGMA table_info(attendance_deductions)").fetchall()}
        _add_col(conn, ded_cols, "attendance_deductions", "created_by", "TEXT")
        hr_cols = {r[1] for r in conn.execute("PRAGMA table_info(attendance_hour_requests)").fetchall()}
        _add_col(conn, hr_cols, "attendance_hour_requests", "kind", "TEXT NOT NULL DEFAULT 'set'")
    except sqlite3.OperationalError:
        pass
    from inotion.web.jalali import is_iso_date, parse_date_input  # noqa: PLC0415

    rows = conn.execute("SELECT id, start_date, end_date FROM leave_requests").fetchall()
    for row in rows:
        start, end = row["start_date"], row["end_date"]
        if is_iso_date(start) and is_iso_date(end):
            continue
        try:
            fixed_start = parse_date_input(start)
            fixed_end = parse_date_input(end)
        except ValueError:
            continue
        conn.execute(
            "UPDATE leave_requests SET start_date=?, end_date=? WHERE id=?",
            (fixed_start, fixed_end, int(row["id"])),
        )


def _seed_board_columns(conn: sqlite3.Connection) -> None:
    defaults = (
        ("todo", "باید انجام شود", 0, 0),
        ("doing", "در حال انجام", 1, 0),
        ("done", "انجام شده", 2, 1),
    )
    for board in conn.execute("SELECT id FROM boards").fetchall():
        bid = int(board["id"])
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM board_columns WHERE board_id = ?", (bid,)
        ).fetchone()
        if int(count["c"]) > 0:
            continue
        for key, title, pos, done in defaults:
            conn.execute(
                """
                INSERT INTO board_columns(board_id, key, title, position, is_done)
                VALUES (?, ?, ?, ?, ?)
                """,
                (bid, key, title, pos, done),
            )


def _fk_violations(conn: sqlite3.Connection) -> int:
    return len(conn.execute("PRAGMA foreign_key_check").fetchall())


def _drop_task_status_enum(conn: sqlite3.Connection) -> None:
    """وضعیت تسک دیگر به سه مقدار ثابت محدود نیست؛ هر لیست برد کلید خودش را دارد.

    بازسازی جدول tasks طبق روش ۱۲ مرحله‌ای SQLite. «PRAGMA foreign_keys = OFF» داخل
    تراکنش باز بی‌اثر است؛ اگر روشن بماند DROP TABLE tasks همهٔ کامنت‌ها، پیوست‌ها،
    یادآورها، فعالیت‌ها، زمان‌ها و برچسب‌ها را cascade پاک می‌کند. پس اول تراکنش باز را
    commit می‌کنیم، FK را خاموش و بررسی می‌کنیم، و بازسازی را در یک تراکنش صریح انجام می‌دهیم.
    """
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'tasks'"
    ).fetchone()
    sql = (row["sql"] or "") if row else ""
    if "todo" not in sql or "doing" not in sql or "done" not in sql:
        return
    new_sql = re.sub(
        r"CHECK\s*\(\s*status\s+IN\s*\(\s*'todo'\s*,\s*'doing'\s*,\s*'done'\s*\)\s*\)",
        "CHECK (length(trim(status)) > 0)",
        sql,
        count=1,
        flags=re.IGNORECASE,
    )
    if new_sql == sql:
        return
    new_sql = re.sub(
        r"^\s*CREATE\s+TABLE\s+(?:\"tasks\"|tasks)\b", "CREATE TABLE tasks__cols", new_sql, count=1,
        flags=re.IGNORECASE,
    )
    if "tasks__cols" not in new_sql:
        raise RuntimeError("tasks rebuild: unexpected CREATE TABLE statement")
    names = [r["name"] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()]
    colsql = ", ".join(f'"{n}"' for n in names)

    if conn.in_transaction:
        conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    fk_state = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    if int(fk_state) != 0:
        raise RuntimeError("tasks rebuild aborted: could not disable foreign keys")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            before = _fk_violations(conn)
            conn.execute("DROP TABLE IF EXISTS tasks__cols")
            conn.execute(new_sql)
            conn.execute(f"INSERT INTO tasks__cols ({colsql}) SELECT {colsql} FROM tasks")
            conn.execute("DROP TABLE tasks")
            conn.execute("ALTER TABLE tasks__cols RENAME TO tasks")
            for stmt in (
                "CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status)",
                "CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(due_at)",
                "CREATE INDEX IF NOT EXISTS idx_tasks_status_position ON tasks(status, position)",
                "CREATE INDEX IF NOT EXISTS idx_tasks_owner ON tasks(owner_email)",
                "CREATE INDEX IF NOT EXISTS idx_tasks_board ON tasks(board_id)",
                "CREATE INDEX IF NOT EXISTS idx_tasks_parent ON tasks(parent_id)",
                "CREATE INDEX IF NOT EXISTS idx_tasks_assignee ON tasks(assignee_email)",
            ):
                conn.execute(stmt)
            after = _fk_violations(conn)
            if after > before:
                raise RuntimeError(
                    f"tasks rebuild aborted: foreign_key_check found {after - before} new violations"
                )
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    logger.info("tasks table rebuilt without fixed status CHECK")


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
