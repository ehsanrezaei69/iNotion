from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from inotion.db import connect, ensure_schema
from inotion.paths import db_path, default_timezone


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


_STATUS_FA = {
    "todo": "باید انجام شود",
    "doing": "در حال انجام",
    "done": "انجام شده",
}


def _status_change_detail(old: str, new: str, titles: dict[str, str] | None = None) -> str:
    names = dict(_STATUS_FA)
    if titles:
        names.update(titles)
    before = names.get(old, old)
    after = names.get(new, new)
    return f"از «{before}» به «{after}»"


_DEFAULT_COLUMNS = (
    ("todo", "باید انجام شود", 0, 0),
    ("doing", "در حال انجام", 1, 0),
    ("done", "انجام شده", 2, 1),
)
_MAX_BOARD_COLUMNS = 8
_COLUMN_PALETTE = (
    "#6d5ce7",
    "#e8a13c",
    "#22b573",
    "#3b82f6",
    "#8b5cf6",
    "#14b8a6",
    "#f97316",
    "#ec4899",
)
_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def default_column_color(key: str, is_done: bool, position: int) -> str:
    if key == "todo":
        return "#6d5ce7"
    if key == "doing":
        return "#e8a13c"
    if is_done or key == "done":
        return "#22b573"
    extras = [c for c in _COLUMN_PALETTE if c not in {"#6d5ce7", "#e8a13c", "#22b573"}]
    return extras[int(position) % len(extras)]


def normalize_column_color(value: Any, *, key: str, is_done: bool, position: int) -> str:
    text = str(value or "").strip()
    if _COLOR_RE.match(text):
        return text.lower()
    return default_column_color(key, is_done, position)


def _local_today() -> date:
    """«امروز» به وقت محلی تیم (INOTION_TZ، پیش‌فرض Asia/Tehran)، نه UTC سرور."""
    try:
        tz = ZoneInfo(default_timezone() or "Asia/Tehran")
    except Exception:  # noqa: BLE001
        tz = ZoneInfo("Asia/Tehran")
    return datetime.now(tz).date()


def _today_str() -> str:
    return _local_today().isoformat()


class Repository:
    """Task store. owner_email scopes rows; board_id (when set) scopes to one Kanban board."""

    def __init__(
        self,
        path: Path | None = None,
        *,
        owner_email: str | None = None,
        board_id: int | None = None,
    ) -> None:
        self._path = path or db_path()
        self._owner = owner_email.strip().lower() if owner_email else None
        self._board_id = board_id
        self._conn = connect(self._path)
        ensure_schema(self._conn, self._path)

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn

    @property
    def owner_email(self) -> str | None:
        return self._owner

    @property
    def board_id(self) -> int | None:
        return self._board_id

    @property
    def db_file(self) -> Path:
        return self._path

    def close(self) -> None:
        self._conn.close()

    def _owner_insert_value(self) -> str:
        return self._owner or ""

    def _accessible_board_ids(self) -> list[int]:
        """Boards that current user can access (owned + explicitly shared)."""
        if not self._owner:
            rows = self._conn.execute(
                "SELECT id FROM boards WHERE IFNULL(owner_email, '') = '' ORDER BY id ASC"
            ).fetchall()
            return [int(r["id"]) for r in rows]
        rows = self._conn.execute(
            """
            SELECT b.id
            FROM boards b
            WHERE b.owner_email = ?
            UNION
            SELECT bm.board_id AS id
            FROM board_members bm
            WHERE bm.user_email = ?
            ORDER BY id ASC
            """,
            (self._owner, self._owner),
        ).fetchall()
        return [int(r["id"]) for r in rows]

    def _owner_where_t(self) -> tuple[str, list[Any]]:
        if self._owner and self._board_id is not None:
            return "", []
        if self._owner:
            return " AND t.owner_email = ?", [self._owner]
        return "", []

    def _board_where_t(self) -> tuple[str, list[Any]]:
        if self._board_id is not None:
            return " AND t.board_id = ?", [self._board_id]
        return "", []

    def _task_where_sql(self, alias: str = "tasks") -> tuple[str, list[Any]]:
        parts: list[str] = []
        params: list[Any] = []
        if self._owner and self._board_id is None:
            parts.append(f"{alias}.owner_email = ?")
            params.append(self._owner)
        if self._board_id is not None:
            parts.append(f"{alias}.board_id = ?")
            params.append(self._board_id)
        if not parts:
            return "", []
        return " AND " + " AND ".join(parts), params

    # ── Board helpers ─────────────────────────────────────────────────────────

    def board_exists(self, board_id: int) -> bool:
        row = self._conn.execute("SELECT 1 FROM boards WHERE id = ?", (int(board_id),)).fetchone()
        return row is not None

    def board_owned(self, board_id: int) -> bool:
        bid = int(board_id)
        if self._owner:
            row = self._conn.execute(
                "SELECT 1 FROM boards WHERE id = ? AND owner_email = ?",
                (bid, self._owner),
            ).fetchone()
            if row is not None:
                return True
            shared = self._conn.execute(
                "SELECT 1 FROM board_members WHERE board_id = ? AND user_email = ?",
                (bid, self._owner),
            ).fetchone()
            return shared is not None
        return self.board_exists(bid)

    def board_role(self, board_id: int) -> str | None:
        """'owner' | 'editor' | 'viewer' | None (بدون دسترسی)."""
        bid = int(board_id)
        if not self._owner:
            return "owner" if self.board_exists(bid) else None
        row = self._conn.execute(
            "SELECT owner_email FROM boards WHERE id = ?", (bid,)
        ).fetchone()
        if row is None:
            return None
        if str(row["owner_email"] or "").strip().lower() == self._owner:
            return "owner"
        member = self._conn.execute(
            "SELECT role FROM board_members WHERE board_id = ? AND user_email = ?",
            (bid, self._owner),
        ).fetchone()
        if member is None:
            return None
        return "editor" if str(member["role"] or "") == "editor" else "viewer"

    def board_writable(self, board_id: int) -> bool:
        return self.board_role(board_id) in ("owner", "editor")

    def task_in_scope(self, task_id: int) -> bool:
        """تسک در محدودهٔ این مخزن هست؟ (برای مخزن برد: فقط تسک‌های همان برد)."""
        tw, tp = self._task_where_sql("tasks")
        row = self._conn.execute(
            f"SELECT 1 FROM tasks WHERE id = ?{tw}", (int(task_id), *tp)
        ).fetchone()
        return row is not None

    def _default_board_id(self) -> int:
        owner = self._owner_insert_value()
        row = self._conn.execute(
            "SELECT id FROM boards WHERE owner_email = ? ORDER BY position ASC, id ASC LIMIT 1",
            (owner,),
        ).fetchone()
        if row:
            return int(row["id"])
        return self.create_kanban_board("اصلی")

    def _resolve_board_for_insert(self, explicit: int | None) -> int:
        if self._board_id is not None:
            return self._board_id
        if explicit is not None:
            e = int(explicit)
            if self._owner and not self.board_owned(e):
                raise ValueError("board_id not allowed for this user")
            if not self.board_exists(e):
                raise ValueError("invalid board_id")
            return e
        return self._default_board_id()

    def _effective_board_for_apply(self) -> int:
        if self._board_id is not None:
            return self._board_id
        if self._owner:
            raise ValueError("board scope required for this operation")
        return self._default_board_id()

    def _next_position(self, status: str, board_id: int) -> int:
        row = self._conn.execute(
            "SELECT COALESCE(MAX(position), -1) AS m FROM tasks WHERE status = ? AND board_id = ?",
            (status, board_id),
        ).fetchone()
        return int(row["m"]) + 1 if row else 0

    def _prepend_position(self, status: str, board_id: int) -> int:
        """جایگاه سرِ ستون — تسک جدید / تغییر وضعیت از مودال، نه درگ‌ودراپ."""
        row = self._conn.execute(
            "SELECT COALESCE(MIN(position), 1) AS m FROM tasks WHERE status = ? AND board_id = ?",
            (status, board_id),
        ).fetchone()
        return int(row["m"]) - 1 if row else 0

    def _board_owner_email(self, board_id: int) -> str:
        row = self._conn.execute("SELECT owner_email FROM boards WHERE id = ?", (int(board_id),)).fetchone()
        return str(row["owner_email"] or "") if row else ""

    def _ensure_tag(self, cur: sqlite3.Cursor, name: str, color: str = "#6366f1") -> int:
        name = name.strip()
        if not name:
            raise ValueError("Tag name cannot be empty")
        cur.execute(
            "INSERT OR IGNORE INTO tags(name, color) VALUES (?, ?)",
            (name, color),
        )
        row = cur.execute(
            "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        assert row is not None
        return int(row["id"])

    # ── Kanban board CRUD ─────────────────────────────────────────────────────

    def list_kanban_boards(self) -> list[dict[str, Any]]:
        owner = self._owner_insert_value()
        owner_name_sql = """
                  COALESCE(
                    NULLIF(TRIM(u.name), ''),
                    NULLIF(TRIM(b.owner_email), ''),
                    '—'
                  ) AS owner_name
        """
        owner_join_sql = """
                LEFT JOIN users u ON (
                  LOWER(u.email) = LOWER(b.owner_email)
                  OR (u.phone IS NOT NULL AND u.phone = b.owner_email)
                  OR (u.alt_email IS NOT NULL AND LOWER(u.alt_email) = LOWER(b.owner_email))
                )
        """
        if self._owner:
            rows = self._conn.execute(
                f"""
                SELECT b.id, b.title, b.position, b.created_at, b.updated_at,
                  b.owner_email,
                  {owner_name_sql},
                  CASE WHEN b.owner_email = ? THEN 1 ELSE 0 END AS is_owner,
                  CASE WHEN b.owner_email = ? THEN 'owner' ELSE IFNULL(bm.role, 'viewer') END AS role,
                  (SELECT COUNT(*) FROM tasks t WHERE t.board_id = b.id) AS task_count
                FROM boards b
                LEFT JOIN board_members bm ON bm.board_id = b.id AND bm.user_email = ?
                {owner_join_sql}
                WHERE b.owner_email = ? OR bm.user_email = ?
                ORDER BY b.position ASC, b.id ASC
                """,
                (owner, owner, owner, owner, owner),
            ).fetchall()
        else:
            rows = self._conn.execute(
                f"""
                SELECT b.id, b.title, b.position, b.created_at, b.updated_at,
                  b.owner_email,
                  {owner_name_sql},
                  1 AS is_owner,
                  'owner' AS role,
                  (SELECT COUNT(*) FROM tasks t WHERE t.board_id = b.id) AS task_count
                FROM boards b
                {owner_join_sql}
                WHERE IFNULL(b.owner_email, '') = ''
                ORDER BY b.position ASC, b.id ASC
                """
            ).fetchall()
        return [dict(r) for r in rows]

    def create_kanban_board(self, title: str) -> int:
        owner = self._owner_insert_value()
        now = _utc_now_iso()
        row = self._conn.execute(
            "SELECT COALESCE(MAX(position), -1) AS m FROM boards WHERE owner_email = ?",
            (owner,),
        ).fetchone()
        pos = int(row["m"]) + 1 if row else 0
        cur = self._conn.cursor()
        cur.execute(
            "INSERT INTO boards(owner_email, title, position, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (owner, title.strip(), pos, now, now),
        )
        bid = int(cur.lastrowid)
        self._conn.commit()
        self.ensure_board_columns(bid)
        return bid

    def is_board_owner(self, board_id: int) -> bool:
        """True only if current user owns the board (not merely shared)."""
        bid = int(board_id)
        if not self._owner:
            return self.board_exists(bid)
        row = self._conn.execute(
            "SELECT 1 FROM boards WHERE id = ? AND owner_email = ?",
            (bid, self._owner),
        ).fetchone()
        return row is not None

    def delete_kanban_board(self, board_id: int) -> bool:
        bid = int(board_id)
        # Shared viewers/editors must not delete someone else's board.
        if not self.is_board_owner(bid):
            return False
        row = self._conn.execute("SELECT owner_email FROM boards WHERE id = ?", (bid,)).fetchone()
        if not row:
            return False
        owner_key = str(row["owner_email"] or "")
        cnt = self._conn.execute(
            "SELECT COUNT(*) AS c FROM boards WHERE owner_email = ?", (owner_key,)
        ).fetchone()
        if int(cnt["c"]) <= 1:
            raise ValueError("نمی‌توان آخرین برد را حذف کرد")
        self._conn.execute("DELETE FROM board_members WHERE board_id = ?", (bid,))
        self._conn.execute("DELETE FROM board_columns WHERE board_id = ?", (bid,))
        self._conn.execute("DELETE FROM agent_messages WHERE board_id = ?", (bid,))
        self._conn.execute("DELETE FROM tasks WHERE board_id = ?", (bid,))
        self._conn.execute("DELETE FROM boards WHERE id = ?", (bid,))
        self._conn.commit()
        return True

    # ── Task CRUD ─────────────────────────────────────────────────────────────

    def add_task(
        self,
        title: str,
        *,
        body: str | None = None,
        due_at: str | None = None,
        tags: Iterable[str] | None = None,
        status: str = "todo",
        board_id: int | None = None,
        priority: str = "medium",
        parent_id: int | None = None,
        assignee_email: str | None = None,
        recurrence: str | None = None,
        actor_email: str | None = None,
    ) -> int:
        now = _utc_now_iso()
        bid = self._resolve_board_for_insert(board_id)
        if parent_id is not None:
            prow = self._conn.execute(
                "SELECT board_id FROM tasks WHERE id = ?", (int(parent_id),)
            ).fetchone()
            if prow is None or prow["board_id"] is None or int(prow["board_id"]) != int(bid):
                raise ValueError("تسک والد در این برد پیدا نشد")
        status = self._status_for_insert(bid, status, parent_id)
        pos = (
            self._next_position(status, bid)
            if parent_id is not None
            else self._prepend_position(status, bid)
        )
        owner = self._owner_insert_value() or self._board_owner_email(bid)
        cur = self._conn.cursor()
        cur.execute(
            """
            INSERT INTO tasks(
                title, body, status, due_at, position, owner_email, board_id,
                priority, parent_id, assignee_email, recurrence,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title, body, status, due_at, pos, owner, bid,
                priority, parent_id,
                assignee_email.strip().lower() if assignee_email else None,
                recurrence,
                now, now,
            ),
        )
        tid = int(cur.lastrowid)
        clean_tags: list[str] = []
        for t in tags or []:
            gid = self._ensure_tag(cur, t)
            cur.execute(
                "INSERT OR IGNORE INTO task_tags(task_id, tag_id) VALUES (?, ?)", (tid, gid)
            )
            clean_tags.append(t)
        self._conn.commit()
        self.remember_tags(clean_tags)
        self.add_activity(tid, actor_email or owner, "created", f"تسک «{title}» ایجاد شد")
        if parent_id:
            self.propagate_linked_task(int(parent_id))
        else:
            self.propagate_linked_task(tid)
        return tid

    def get_task(self, task_id: int) -> dict[str, Any] | None:
        ow, op = self._owner_where_t()
        bw, bp = self._board_where_t()
        row = self._conn.execute(
            f"""
            SELECT t.*,
              (SELECT r.remind_at FROM reminders r WHERE r.task_id = t.id AND IFNULL(r.sent, 0) = 0 ORDER BY r.remind_at ASC LIMIT 1) AS reminder_at,
              (SELECT COUNT(*) FROM tasks c WHERE c.parent_id = t.id) AS subtask_count,
              (SELECT group_concat(s, char(30)) FROM (SELECT c.status || char(31) || c.title AS s FROM tasks c WHERE c.parent_id = t.id ORDER BY c.position, c.id)) AS subtask_lines,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assignee_email) OR u.phone = t.assignee_email LIMIT 1) AS assignee_name,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assigned_by) OR u.phone = t.assigned_by LIMIT 1) AS assigned_by_name,
              (SELECT m.status FROM tasks m WHERE m.id = t.mirror_id) AS mirror_status,
              GROUP_CONCAT(g.name, ', ') AS tags,
              GROUP_CONCAT(g.color, ', ') AS tag_colors
            FROM tasks t
            LEFT JOIN task_tags tt ON tt.task_id = t.id
            LEFT JOIN tags g ON g.id = tt.tag_id
            WHERE t.id = ?{ow}{bw}
            GROUP BY t.id
            """,
            (task_id, *op, *bp),
        ).fetchone()
        return dict(row) if row else None

    def list_tasks(
        self,
        *,
        status: str | None = None,
        tag_names: list[str] | None = None,
        q: str | None = None,
        priority: str | None = None,
        assignee_email: str | None = None,
        parent_id: int | None = None,
        include_subtasks: bool = False,
    ) -> list[dict[str, Any]]:
        where: list[str] = ["1=1"]
        params: list[Any] = []
        ow, op = self._owner_where_t()
        if ow:
            where.append("t.owner_email = ?")
            params.append(op[0])
        bw, bp = self._board_where_t()
        if bw:
            where.append("t.board_id = ?")
            params.append(bp[0])
        if not include_subtasks:
            where.append("t.parent_id IS NULL")
        if status:
            where.append("t.status = ?")
            params.append(status)
        if priority:
            where.append("t.priority = ?")
            params.append(priority)
        if assignee_email:
            where.append("t.assignee_email = ?")
            params.append(assignee_email.strip().lower())
        if parent_id is not None:
            where.append("t.parent_id = ?")
            params.append(parent_id)
        if q:
            where.append("(t.title LIKE ? OR IFNULL(t.body,'') LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like])
        for name in tag_names or []:
            where.append(
                "EXISTS (SELECT 1 FROM task_tags tt2 JOIN tags g2 ON g2.id=tt2.tag_id "
                "WHERE tt2.task_id=t.id AND g2.name=? COLLATE NOCASE)"
            )
            params.append(name.strip())

        sql = f"""
            SELECT t.*,
              (SELECT r.remind_at FROM reminders r WHERE r.task_id = t.id AND IFNULL(r.sent, 0) = 0 ORDER BY r.remind_at ASC LIMIT 1) AS reminder_at,
              (SELECT COUNT(*) FROM tasks c WHERE c.parent_id = t.id) AS subtask_count,
              (SELECT group_concat(s, char(30)) FROM (SELECT c.status || char(31) || c.title AS s FROM tasks c WHERE c.parent_id = t.id ORDER BY c.position, c.id)) AS subtask_lines,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assignee_email) OR u.phone = t.assignee_email LIMIT 1) AS assignee_name,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assigned_by) OR u.phone = t.assigned_by LIMIT 1) AS assigned_by_name,
              (SELECT m.status FROM tasks m WHERE m.id = t.mirror_id) AS mirror_status,
              GROUP_CONCAT(g.name, ', ') AS tags,
              GROUP_CONCAT(g.color, ', ') AS tag_colors
            FROM tasks t
            LEFT JOIN task_tags tt ON tt.task_id = t.id
            LEFT JOIN tags g ON g.id = tt.tag_id
            WHERE {' AND '.join(where)}
            GROUP BY t.id
            ORDER BY
              CASE t.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
              CASE t.status WHEN 'todo' THEN 0 WHEN 'doing' THEN 1 ELSE 2 END,
              t.position ASC, t.id ASC
        """
        rows = self._conn.execute(sql, params).fetchall()
        return self._with_status_color([dict(r) for r in rows])

    def filter_tasks(
        self,
        *,
        status: str | None = None,
        priority: str | None = None,
        tag: str | None = None,
        assignee_email: str | None = None,
        due_before: str | None = None,
        due_after: str | None = None,
        q: str | None = None,
        board_id: int | None = None,
        include_subtasks: bool = False,
    ) -> list[dict[str, Any]]:
        """Comprehensive filter — all params are optional, all combined with AND."""
        where: list[str] = ["1=1"]
        params: list[Any] = []
        if self._owner:
            where.append("t.owner_email = ?")
            params.append(self._owner)
        eff_board = board_id if board_id is not None else self._board_id
        if eff_board is not None:
            if self._owner and not self.board_owned(int(eff_board)):
                return []
            where.append("t.board_id = ?")
            params.append(eff_board)
        if not include_subtasks:
            where.append("t.parent_id IS NULL")
        if status and status != "all":
            where.append("t.status = ?")
            params.append(status)
        if priority and priority != "all":
            where.append("t.priority = ?")
            params.append(priority)
        if assignee_email:
            where.append("t.assignee_email = ?")
            params.append(assignee_email.strip().lower())
        if due_before:
            where.append("t.due_at IS NOT NULL AND t.due_at <= ?")
            params.append(due_before)
        if due_after:
            where.append("t.due_at IS NOT NULL AND t.due_at >= ?")
            params.append(due_after)
        if q:
            where.append("(t.title LIKE ? OR IFNULL(t.body,'') LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like])
        if tag:
            where.append(
                "EXISTS (SELECT 1 FROM task_tags tt2 JOIN tags g2 ON g2.id=tt2.tag_id "
                "WHERE tt2.task_id=t.id AND g2.name=? COLLATE NOCASE)"
            )
            params.append(tag.strip())

        sql = f"""
            SELECT t.*,
              (SELECT r.remind_at FROM reminders r WHERE r.task_id = t.id AND IFNULL(r.sent, 0) = 0 ORDER BY r.remind_at ASC LIMIT 1) AS reminder_at,
              (SELECT COUNT(*) FROM tasks c WHERE c.parent_id = t.id) AS subtask_count,
              (SELECT group_concat(s, char(30)) FROM (SELECT c.status || char(31) || c.title AS s FROM tasks c WHERE c.parent_id = t.id ORDER BY c.position, c.id)) AS subtask_lines,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assignee_email) OR u.phone = t.assignee_email LIMIT 1) AS assignee_name,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assigned_by) OR u.phone = t.assigned_by LIMIT 1) AS assigned_by_name,
              (SELECT m.status FROM tasks m WHERE m.id = t.mirror_id) AS mirror_status,
              GROUP_CONCAT(g.name, ', ') AS tags,
              GROUP_CONCAT(g.color, ', ') AS tag_colors
            FROM tasks t
            LEFT JOIN task_tags tt ON tt.task_id = t.id
            LEFT JOIN tags g ON g.id = tt.tag_id
            WHERE {' AND '.join(where)}
            GROUP BY t.id
            ORDER BY
              CASE t.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
              t.due_at ASC NULLS LAST,
              t.position ASC
        """
        return self._with_status_color([dict(r) for r in self._conn.execute(sql, params).fetchall()])

    def list_inbox(self) -> list[dict[str, Any]]:
        """Root tasks without a due date."""
        where = ["t.due_at IS NULL", "t.parent_id IS NULL"]
        params: list[Any] = []
        if self._owner:
            where.append("t.owner_email = ?")
            params.append(self._owner)
        if self._board_id is not None:
            where.append("t.board_id = ?")
            params.append(self._board_id)
        sql = f"""
            SELECT t.*,
              (SELECT r.remind_at FROM reminders r WHERE r.task_id = t.id AND IFNULL(r.sent, 0) = 0 ORDER BY r.remind_at ASC LIMIT 1) AS reminder_at,
              (SELECT COUNT(*) FROM tasks c WHERE c.parent_id = t.id) AS subtask_count,
              (SELECT group_concat(s, char(30)) FROM (SELECT c.status || char(31) || c.title AS s FROM tasks c WHERE c.parent_id = t.id ORDER BY c.position, c.id)) AS subtask_lines,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assignee_email) OR u.phone = t.assignee_email LIMIT 1) AS assignee_name,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assigned_by) OR u.phone = t.assigned_by LIMIT 1) AS assigned_by_name,
              (SELECT m.status FROM tasks m WHERE m.id = t.mirror_id) AS mirror_status,
              GROUP_CONCAT(g.name, ', ') AS tags,
              GROUP_CONCAT(g.color, ', ') AS tag_colors
            FROM tasks t
            LEFT JOIN task_tags tt ON tt.task_id=t.id
            LEFT JOIN tags g ON g.id=tt.tag_id
            WHERE {' AND '.join(where)}
            GROUP BY t.id
            ORDER BY
              CASE t.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
              t.position ASC
        """
        return self._with_status_color([dict(r) for r in self._conn.execute(sql, params).fetchall()])

    def list_today(self) -> list[dict[str, Any]]:
        """Root tasks due today or currently in progress."""
        today = _today_str()
        where = ["(substr(t.due_at, 1, 10) = ? OR t.status = 'doing')", "t.parent_id IS NULL"]
        params: list[Any] = [today]
        if self._owner:
            where.append("t.owner_email = ?")
            params.append(self._owner)
        if self._board_id is not None:
            where.append("t.board_id = ?")
            params.append(self._board_id)
        sql = f"""
            SELECT t.*,
              (SELECT r.remind_at FROM reminders r WHERE r.task_id = t.id AND IFNULL(r.sent, 0) = 0 ORDER BY r.remind_at ASC LIMIT 1) AS reminder_at,
              (SELECT COUNT(*) FROM tasks c WHERE c.parent_id = t.id) AS subtask_count,
              (SELECT group_concat(s, char(30)) FROM (SELECT c.status || char(31) || c.title AS s FROM tasks c WHERE c.parent_id = t.id ORDER BY c.position, c.id)) AS subtask_lines,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assignee_email) OR u.phone = t.assignee_email LIMIT 1) AS assignee_name,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assigned_by) OR u.phone = t.assigned_by LIMIT 1) AS assigned_by_name,
              (SELECT m.status FROM tasks m WHERE m.id = t.mirror_id) AS mirror_status,
              GROUP_CONCAT(g.name, ', ') AS tags,
              GROUP_CONCAT(g.color, ', ') AS tag_colors
            FROM tasks t
            LEFT JOIN task_tags tt ON tt.task_id=t.id
            LEFT JOIN tags g ON g.id=tt.tag_id
            WHERE {' AND '.join(where)}
            GROUP BY t.id
            ORDER BY
              CASE t.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
              t.position ASC
        """
        return self._with_status_color([dict(r) for r in self._conn.execute(sql, params).fetchall()])

    def list_upcoming(self, days: int = 14) -> list[dict[str, Any]]:
        """Root tasks due in the next N days."""
        today = _today_str()
        end = (_local_today() + timedelta(days=days)).isoformat()
        where = [
            "t.due_at IS NOT NULL",
            "substr(t.due_at, 1, 10) >= ?",
            "substr(t.due_at, 1, 10) <= ?",
            "t.parent_id IS NULL",
        ]
        params: list[Any] = [today, end]
        if self._owner:
            where.append("t.owner_email = ?")
            params.append(self._owner)
        if self._board_id is not None:
            where.append("t.board_id = ?")
            params.append(self._board_id)
        sql = f"""
            SELECT t.*,
              (SELECT r.remind_at FROM reminders r WHERE r.task_id = t.id AND IFNULL(r.sent, 0) = 0 ORDER BY r.remind_at ASC LIMIT 1) AS reminder_at,
              (SELECT COUNT(*) FROM tasks c WHERE c.parent_id = t.id) AS subtask_count,
              (SELECT group_concat(s, char(30)) FROM (SELECT c.status || char(31) || c.title AS s FROM tasks c WHERE c.parent_id = t.id ORDER BY c.position, c.id)) AS subtask_lines,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assignee_email) OR u.phone = t.assignee_email LIMIT 1) AS assignee_name,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assigned_by) OR u.phone = t.assigned_by LIMIT 1) AS assigned_by_name,
              (SELECT m.status FROM tasks m WHERE m.id = t.mirror_id) AS mirror_status,
              GROUP_CONCAT(g.name, ', ') AS tags,
              GROUP_CONCAT(g.color, ', ') AS tag_colors
            FROM tasks t
            LEFT JOIN task_tags tt ON tt.task_id=t.id
            LEFT JOIN tags g ON g.id=tt.tag_id
            WHERE {' AND '.join(where)}
            GROUP BY t.id
            ORDER BY t.due_at ASC,
              CASE t.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END
        """
        return self._with_status_color([dict(r) for r in self._conn.execute(sql, params).fetchall()])

    def list_mine(self) -> list[dict[str, Any]]:
        """All tasks assigned to the current user — cross-board."""
        if not self._owner:
            return []
        sql = """
            SELECT t.*,
              b.title AS board_title,
              (SELECT r.remind_at FROM reminders r WHERE r.task_id = t.id AND IFNULL(r.sent, 0) = 0 ORDER BY r.remind_at ASC LIMIT 1) AS reminder_at,
              (SELECT COUNT(*) FROM tasks c WHERE c.parent_id = t.id) AS subtask_count,
              (SELECT group_concat(s, char(30)) FROM (SELECT c.status || char(31) || c.title AS s FROM tasks c WHERE c.parent_id = t.id ORDER BY c.position, c.id)) AS subtask_lines,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assignee_email) OR u.phone = t.assignee_email LIMIT 1) AS assignee_name,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assigned_by) OR u.phone = t.assigned_by LIMIT 1) AS assigned_by_name,
              (SELECT m.status FROM tasks m WHERE m.id = t.mirror_id) AS mirror_status,
              GROUP_CONCAT(g.name, ', ') AS tags,
              GROUP_CONCAT(g.color, ', ') AS tag_colors
            FROM tasks t
            LEFT JOIN boards b ON b.id = t.board_id
            LEFT JOIN task_tags tt ON tt.task_id=t.id
            LEFT JOIN tags g ON g.id=tt.tag_id
            WHERE t.parent_id IS NULL AND (
              (IFNULL(t.assigned_by, '') != '' AND LOWER(t.owner_email) = ?)
              OR (
                LOWER(IFNULL(t.assignee_email, '')) = ?
                AND LOWER(IFNULL(t.owner_email, '')) != ?
                AND NOT EXISTS (
                  SELECT 1 FROM tasks copy
                  WHERE copy.mirror_id = t.id
                    AND LOWER(copy.owner_email) = ?
                    AND IFNULL(copy.assigned_by, '') != ''
                )
              )
            )
            GROUP BY t.id
            ORDER BY
              CASE t.status WHEN 'done' THEN 1 ELSE 0 END,
              t.due_at ASC NULLS LAST,
              CASE t.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END
        """
        me = self._owner
        return self._with_status_color([dict(r) for r in self._conn.execute(sql, (me, me, me, me)).fetchall()])

    def list_subtasks(self, parent_id: int) -> list[dict[str, Any]]:
        if not self.task_in_scope(parent_id):
            return []
        sql = """
            SELECT t.*,
              (SELECT r.remind_at FROM reminders r WHERE r.task_id = t.id AND IFNULL(r.sent, 0) = 0 ORDER BY r.remind_at ASC LIMIT 1) AS reminder_at,
              (SELECT COUNT(*) FROM tasks c WHERE c.parent_id = t.id) AS subtask_count,
              (SELECT group_concat(s, char(30)) FROM (SELECT c.status || char(31) || c.title AS s FROM tasks c WHERE c.parent_id = t.id ORDER BY c.position, c.id)) AS subtask_lines,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assignee_email) OR u.phone = t.assignee_email LIMIT 1) AS assignee_name,
              (SELECT u.name FROM users u WHERE LOWER(u.email) = LOWER(t.assigned_by) OR u.phone = t.assigned_by LIMIT 1) AS assigned_by_name,
              (SELECT m.status FROM tasks m WHERE m.id = t.mirror_id) AS mirror_status,
              GROUP_CONCAT(g.name, ', ') AS tags,
              GROUP_CONCAT(g.color, ', ') AS tag_colors
            FROM tasks t
            LEFT JOIN task_tags tt ON tt.task_id=t.id
            LEFT JOIN tags g ON g.id=tt.tag_id
            WHERE t.parent_id = ?
            GROUP BY t.id
            ORDER BY t.position ASC, t.id ASC
        """
        return [dict(r) for r in self._conn.execute(sql, (parent_id,)).fetchall()]

    def ensure_board_columns(self, board_id: int) -> None:
        bid = int(board_id)
        count = self._conn.execute(
            "SELECT COUNT(*) AS c FROM board_columns WHERE board_id = ?", (bid,)
        ).fetchone()
        if int(count["c"]) > 0:
            return
        for key, title, pos, done in _DEFAULT_COLUMNS:
            self._conn.execute(
                """
                INSERT INTO board_columns(board_id, key, title, position, is_done)
                VALUES (?, ?, ?, ?, ?)
                """,
                (bid, key, title, pos, done),
            )
        self._conn.commit()

    def _with_status_color(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        boards = {int(row["board_id"]) for row in rows if row.get("board_id")}
        if not boards:
            return rows
        marks = ",".join("?" * len(boards))
        found = self._conn.execute(
            f"SELECT board_id, key, color, is_done, position FROM board_columns WHERE board_id IN ({marks})",
            tuple(boards),
        ).fetchall()
        lookup: dict[tuple[int, str], str] = {}
        for row in found:
            lookup[(int(row["board_id"]), str(row["key"]))] = normalize_column_color(
                row["color"],
                key=str(row["key"]),
                is_done=bool(row["is_done"]),
                position=int(row["position"]),
            )
        for row in rows:
            bid = row.get("board_id")
            if bid is None:
                continue
            row["status_color"] = lookup.get((int(bid), str(row.get("status") or "")))
        return rows

    def list_board_columns(self, board_id: int) -> list[dict[str, Any]]:
        bid = int(board_id)
        self.ensure_board_columns(bid)
        rows = self._conn.execute(
            """
            SELECT c.key, c.title, c.position, c.is_done, c.color,
              (SELECT COUNT(*) FROM tasks t
                WHERE t.board_id = c.board_id AND t.status = c.key
                  AND t.parent_id IS NULL) AS task_count
            FROM board_columns c
            WHERE c.board_id = ?
            ORDER BY c.position ASC, c.id ASC
            """,
            (bid,),
        ).fetchall()
        return [
            {
                "key": row["key"],
                "title": row["title"],
                "position": int(row["position"]),
                "is_done": bool(row["is_done"]),
                "task_count": int(row["task_count"]),
                "color": normalize_column_color(
                    row["color"],
                    key=row["key"],
                    is_done=bool(row["is_done"]),
                    position=int(row["position"]),
                ),
            }
            for row in rows
        ]

    def _column_titles(self, board_id: int | None) -> dict[str, str]:
        if not board_id:
            return {}
        return {col["key"]: col["title"] for col in self.list_board_columns(int(board_id))}

    def _status_for_insert(self, board_id: int, status: str | None, parent_id: int | None) -> str:
        chosen = (status or "todo").strip() or "todo"
        if parent_id is not None:
            return chosen if chosen in {"todo", "doing", "done"} else "todo"
        cols = self.list_board_columns(board_id)
        keys = {col["key"] for col in cols}
        if chosen in keys:
            return chosen
        opens = [col for col in cols if not col["is_done"]]
        return (opens or cols)[0]["key"]

    def _require_column_status(self, board_id: int, status: str, parent_id: int | None) -> str:
        chosen = status.strip()
        if parent_id is not None:
            if chosen not in {"todo", "doing", "done"}:
                raise ValueError("وضعیت زیرتسک نامعتبر است")
            return chosen
        keys = {col["key"] for col in self.list_board_columns(board_id)}
        if chosen not in keys:
            raise ValueError("این لیست در برد نیست")
        return chosen

    def rename_board_column(self, board_id: int, key: str, title: str) -> dict[str, Any]:
        bid = int(board_id)
        name = (title or "").strip()
        if not name or len(name) > 40:
            raise ValueError("نام لیست باید بین ۱ تا ۴۰ نویسه باشد")
        cols = self.list_board_columns(bid)
        if not any(col["key"] == key for col in cols):
            raise ValueError("این لیست پیدا نشد")
        if any(col["title"] == name and col["key"] != key for col in cols):
            raise ValueError("لیستی با این نام وجود دارد")
        self._conn.execute(
            "UPDATE board_columns SET title = ? WHERE board_id = ? AND key = ?",
            (name, bid, key),
        )
        self._conn.commit()
        return next(col for col in self.list_board_columns(bid) if col["key"] == key)

    def add_board_column(self, board_id: int, title: str) -> dict[str, Any]:
        bid = int(board_id)
        name = (title or "").strip()
        if not name or len(name) > 40:
            raise ValueError("نام لیست باید بین ۱ تا ۴۰ نویسه باشد")
        cols = self.list_board_columns(bid)
        if len(cols) >= _MAX_BOARD_COLUMNS:
            raise ValueError("هر برد حداکثر ۸ لیست دارد")
        if any(col["title"] == name for col in cols):
            raise ValueError("لیستی با این نام وجود دارد")
        keys = {col["key"] for col in cols}
        n = 1
        while f"c{n}" in keys:
            n += 1
        key = f"c{n}"
        done = next((col for col in cols if col["is_done"]), cols[-1])
        pos = int(done["position"])
        used = {str(col.get("color") or "").lower() for col in cols}
        color = next(
            (item for item in _COLUMN_PALETTE if item not in used),
            default_column_color(key, False, pos),
        )
        self._conn.execute(
            "UPDATE board_columns SET position = position + 1 WHERE board_id = ? AND position >= ?",
            (bid, pos),
        )
        self._conn.execute(
            """
            INSERT INTO board_columns(board_id, key, title, position, is_done, color)
            VALUES (?, ?, ?, ?, 0, ?)
            """,
            (bid, key, name, pos, color),
        )
        self._conn.commit()
        return next(col for col in self.list_board_columns(bid) if col["key"] == key)

    def save_board_columns(self, board_id: int, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """نام و ترتیب همهٔ لیست‌های یک برد را یک‌جا ذخیره می‌کند."""
        bid = int(board_id)
        cols = self.list_board_columns(bid)
        current = {col["key"]: col for col in cols}
        if len(items) != len(cols):
            raise ValueError("باید همه لیست‌های همین برد را با هم بفرستید")
        seen: set[str] = set()
        cleaned: list[tuple[str, str, str]] = []
        for item in items:
            key = str(item.get("key") or "").strip()
            title = str(item.get("title") or "").strip()
            if key not in current:
                raise ValueError("این لیست پیدا نشد")
            if key in seen:
                raise ValueError("یک لیست دو بار آمده است")
            if not title or len(title) > 40:
                raise ValueError("نام لیست باید بین ۱ تا ۴۰ نویسه باشد")
            seen.add(key)
            raw_color = item.get("color")
            if raw_color is None or not str(raw_color).strip():
                color = str(current[key]["color"])
            else:
                text = str(raw_color).strip()
                if not _COLOR_RE.match(text):
                    raise ValueError("رنگ لیست نامعتبر است")
                color = text.lower()
            cleaned.append((key, title, color))
        if len({title for _key, title, _color in cleaned}) != len(cleaned):
            raise ValueError("لیستی با این نام وجود دارد")
        for pos, (key, title, color) in enumerate(cleaned):
            self._conn.execute(
                """
                UPDATE board_columns
                SET title = ?, position = ?, color = ?
                WHERE board_id = ? AND key = ?
                """,
                (title, pos, color, bid, key),
            )
        self._conn.commit()
        return self.list_board_columns(bid)

    def delete_board_column(self, board_id: int, key: str) -> None:
        bid = int(board_id)
        cols = self.list_board_columns(bid)
        col = next((item for item in cols if item["key"] == key), None)
        if col is None:
            raise ValueError("این لیست پیدا نشد")
        if int(col["task_count"]) > 0:
            raise ValueError("این لیست تسک دارد و حذف نمی‌شود")
        if len(cols) <= 1:
            raise ValueError("آخرین لیست را نمی‌توان حذف کرد")
        self._conn.execute(
            "DELETE FROM board_columns WHERE board_id = ? AND key = ?", (bid, key)
        )
        self._conn.commit()

    def apply_board(self, board: dict[str, list[int]], *, actor_email: str | None = None) -> None:
        """Update status + position for root-level tasks in a Kanban layout."""
        bid_for_cols = self._effective_board_for_apply()
        allowed = {col["key"] for col in self.list_board_columns(bid_for_cols)}
        titles = {col["key"]: col["title"] for col in self.list_board_columns(bid_for_cols)}
        flat: list[tuple[str, int, int]] = []
        for st, ids in board.items():
            if st not in allowed:
                raise ValueError(f"invalid column: {st}")
            for pos, tid in enumerate(ids):
                flat.append((st, int(tid), pos))
        seen: set[int] = set()
        for _st, tid, _pos in flat:
            if tid in seen:
                raise ValueError("duplicate task id in board payload")
            seen.add(tid)
        bid = self._effective_board_for_apply()
        all_ids = {
            int(r["id"])
            for r in self._conn.execute(
                "SELECT id FROM tasks WHERE board_id = ? AND parent_id IS NULL", (bid,)
            ).fetchall()
        }
        if seen != all_ids:
            raise ValueError("board must list every root task id exactly once")
        previous = {
            int(row["id"]): str(row["status"] or "")
            for row in self._conn.execute(
                "SELECT id, status FROM tasks WHERE board_id = ? AND parent_id IS NULL",
                (bid,),
            ).fetchall()
        }
        now = _utc_now_iso()
        cur = self._conn.cursor()
        changed: list[tuple[int, str, str]] = []
        for st, tid, pos in flat:
            cur.execute(
                "UPDATE tasks SET status=?, position=?, updated_at=? WHERE id=? AND board_id=?",
                (st, pos, now, tid, bid),
            )
            if cur.rowcount != 1:
                raise ValueError(f"task {tid} missing")
            old_status = previous.get(tid)
            if old_status and old_status != st:
                changed.append((tid, old_status, st))
        self._conn.commit()
        actor = (actor_email or self._owner or "").strip()
        for tid, old_status, new_status in changed:
            self.add_activity(
                tid, actor, "status", _status_change_detail(old_status, new_status, titles)
            )

    def update_task(  # noqa: C901
        self,
        task_id: int,
        *,
        title: str | None = None,
        body: str | None = None,
        status: str | None = None,
        due_at: str | None = None,
        clear_due: bool = False,
        position: int | None = None,
        calendar_event_id: str | None = None,
        clear_calendar_event: bool = False,
        priority: str | None = None,
        assignee_email: str | None = None,
        recurrence: str | None = None,
        actor_email: str | None = None,
    ) -> bool:
        old = self.get_task(task_id)
        fields: list[str] = []
        params: list[Any] = []
        changes: list[str] = []
        if title is not None:
            fields.append("title = ?")
            params.append(title)
            if old and old.get("title") != title:
                changes.append(f"عنوان به «{title}» تغییر کرد")
        if body is not None:
            fields.append("body = ?")
            params.append(body)
        if priority is not None:
            fields.append("priority = ?")
            params.append(priority)
            if old and old.get("priority") != priority:
                changes.append(f"اولویت به {priority} تغییر کرد")
        if assignee_email is not None:
            normalized_assignee = assignee_email.strip().lower() if assignee_email else None
            fields.append("assignee_email = ?")
            params.append(normalized_assignee)
            if old and old.get("assignee_email") != normalized_assignee:
                changes.append(f"مسئول به {assignee_email} تغییر کرد")
        if recurrence is not None:
            fields.append("recurrence = ?")
            params.append(recurrence or None)
        status_changed = False
        cur_st = None
        status_titles: dict[str, str] = {}
        if status is not None:
            tw, tp = self._task_where_sql("tasks")
            row_st = self._conn.execute(
                f"SELECT status, board_id, parent_id FROM tasks WHERE id = ?{tw}", (task_id, *tp)
            ).fetchone()
            cur_st = row_st["status"] if row_st else None
            if row_st and row_st["board_id"]:
                status = self._require_column_status(
                    int(row_st["board_id"]), status, row_st["parent_id"]
                )
                status_titles = self._column_titles(int(row_st["board_id"]))
            status_changed = cur_st is not None and cur_st != status
            fields.append("status = ?")
            params.append(status)
        if clear_due:
            fields.append("due_at = NULL")
        elif due_at is not None:
            fields.append("due_at = ?")
            params.append(due_at)
            if old and old.get("due_at") != due_at:
                changes.append(f"موعد به {due_at} تغییر کرد")
        if position is not None:
            fields.append("position = ?")
            params.append(position)
        elif status is not None and status_changed and not (old and old.get("parent_id")):
            tw2, tp2 = self._task_where_sql("tasks")
            rbd = self._conn.execute(
                f"SELECT board_id FROM tasks WHERE id = ?{tw2}", (task_id, *tp2)
            ).fetchone()
            bid_for_pos = int(rbd["board_id"]) if rbd and rbd["board_id"] else self._default_board_id()
            fields.append("position = ?")
            params.append(self._prepend_position(str(status), bid_for_pos))
        if clear_calendar_event:
            fields.append("calendar_event_id = NULL")
        elif calendar_event_id is not None:
            fields.append("calendar_event_id = ?")
            params.append(calendar_event_id)
        if not fields:
            return False
        fields.append("updated_at = ?")
        params.append(_utc_now_iso())
        params.append(task_id)
        tw, tp = self._task_where_sql("tasks")
        cur = self._conn.execute(
            f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?{tw}", (*params, *tp)
        )
        self._conn.commit()
        ok = cur.rowcount > 0

        # auto-create recurring copy when completing
        if ok and status == "done":
            updated = self.get_task(task_id)
            if updated and updated.get("recurrence"):
                self._spawn_recurrence(updated)

        actor = actor_email or self._owner or ""
        if ok and status_changed and status is not None and cur_st:
            self.add_activity(
                task_id, actor, "status", _status_change_detail(str(cur_st), status, status_titles)
            )
        if ok and changes:
            self.add_activity(task_id, actor, "updated", " | ".join(changes))
        if ok:
            fresh = self._conn.execute(
                "SELECT assigned_by, mirror_id FROM tasks WHERE id=?", (task_id,)
            ).fetchone()
            if (
                status_changed
                and status == "done"
                and fresh
                and fresh["assigned_by"]
                and fresh["mirror_id"]
            ):
                mirror_id = int(fresh["mirror_id"])
                mirror = self._conn.execute(
                    "SELECT status FROM tasks WHERE id=?", (mirror_id,)
                ).fetchone()
                mirror_status = str(mirror["status"]) if mirror and mirror["status"] else ""
                self._conn.execute(
                    "UPDATE tasks SET status='done', updated_at=? WHERE id=?",
                    (_utc_now_iso(), mirror_id),
                )
                self._conn.commit()
                if mirror_status and mirror_status != "done":
                    self.add_activity(
                        mirror_id, actor, "status", _status_change_detail(mirror_status, "done")
                    )
            parent = old.get("parent_id") if old else None
            if parent:
                self.propagate_linked_task(int(parent))
            else:
                self.propagate_linked_task(task_id)
        return ok

    def _spawn_recurrence(self, task: dict[str, Any]) -> None:
        """Create next recurring task instance when current one is completed."""
        rec = task.get("recurrence")
        if not rec:
            return
        due = task.get("due_at")
        if due:
            try:
                d = date.fromisoformat(due[:10])
                if rec == "daily":
                    d += timedelta(days=1)
                elif rec == "weekly":
                    d += timedelta(weeks=1)
                elif rec == "monthly":
                    import calendar
                    month = d.month % 12 + 1
                    year = d.year + (d.month // 12)
                    day = min(d.day, calendar.monthrange(year, month)[1])
                    d = d.replace(year=year, month=month, day=day)
                new_due = d.isoformat()
            except (ValueError, AttributeError):
                new_due = None
        else:
            new_due = None
        # preserve tags from the completed instance
        raw_tags = task.get("tags") or ""
        tags = [t.strip() for t in raw_tags.split(",") if t.strip()]

        self.add_task(
            task["title"],
            body=task.get("body"),
            due_at=new_due,
            status="todo",
            board_id=task.get("board_id"),
            priority=task.get("priority", "medium"),
            assignee_email=task.get("assignee_email"),
            recurrence=rec,
            tags=tags,
            actor_email="system",
        )

    def _raw_task(self, task_id: int) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM tasks WHERE id=?", (int(task_id),)).fetchone()
        return dict(row) if row else None

    def _primary_board_id(self, identity: str) -> int | None:
        key = self._user_identity_key(identity)
        if not key:
            return None
        row = self._conn.execute(
            "SELECT id FROM boards WHERE LOWER(owner_email)=? ORDER BY id ASC LIMIT 1",
            (key,),
        ).fetchone()
        return int(row["id"]) if row else None

    def _copy_linked_content(self, src_id: int, dst_id: int) -> None:
        src = self._raw_task(src_id)
        if src is None:
            return
        now = _utc_now_iso()
        self._conn.execute(
            """
            UPDATE tasks
            SET title=?, body=?, due_at=?, priority=?, updated_at=?
            WHERE id=?
            """,
            (
                src.get("title") or "",
                src.get("body"),
                src.get("due_at"),
                src.get("priority") or "medium",
                now,
                int(dst_id),
            ),
        )
        cur = self._conn.cursor()
        cur.execute("DELETE FROM task_tags WHERE task_id=?", (int(dst_id),))
        tags = self._conn.execute(
            """
            SELECT g.name FROM task_tags tt
            JOIN tags g ON g.id = tt.tag_id
            WHERE tt.task_id=?
            """,
            (int(src_id),),
        ).fetchall()
        for tag in tags:
            gid = self._ensure_tag(cur, tag["name"])
            cur.execute(
                "INSERT OR IGNORE INTO task_tags(task_id, tag_id) VALUES (?, ?)",
                (int(dst_id), gid),
            )
        dst = self._raw_task(dst_id)
        if dst is not None:
            self._sync_subtasks(
                int(src_id),
                int(dst_id),
                str(dst.get("owner_email") or ""),
                dst.get("board_id"),
            )
        self._conn.commit()

    def _sync_subtasks(
        self,
        src_id: int,
        dst_id: int,
        dst_owner: str,
        dst_board: int | None,
    ) -> None:
        src_kids = [
            dict(r)
            for r in self._conn.execute(
                "SELECT * FROM tasks WHERE parent_id=? ORDER BY position, id",
                (int(src_id),),
            )
        ]
        dst_kids = [
            dict(r)
            for r in self._conn.execute(
                "SELECT id FROM tasks WHERE parent_id=? ORDER BY position, id",
                (int(dst_id),),
            )
        ]
        now = _utc_now_iso()
        for i, kid in enumerate(src_kids):
            if i < len(dst_kids):
                self._conn.execute(
                    """
                    UPDATE tasks
                    SET title=?, body=?, status=?, position=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        kid.get("title") or "",
                        kid.get("body"),
                        kid.get("status") or "todo",
                        int(kid.get("position") or i),
                        now,
                        int(dst_kids[i]["id"]),
                    ),
                )
            else:
                self._conn.execute(
                    """
                    INSERT INTO tasks(
                      title, body, status, position, owner_email, board_id, priority,
                      parent_id, created_at, updated_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        kid.get("title") or "",
                        kid.get("body"),
                        kid.get("status") or "todo",
                        int(kid.get("position") or i),
                        dst_owner,
                        dst_board,
                        kid.get("priority") or "medium",
                        int(dst_id),
                        now,
                        now,
                    ),
                )
        for extra in dst_kids[len(src_kids):]:
            self._conn.execute("DELETE FROM tasks WHERE id=?", (int(extra["id"]),))

    def propagate_linked_task(self, task_id: int) -> None:
        """محتوا بین تسک اصلی و نسخهٔ مسئول همگام می‌ماند؛ وضعیت جداست."""
        row = self._raw_task(task_id)
        if row is None or row.get("parent_id"):
            return
        if (row.get("assigned_by") or "").strip():
            mirror = row.get("mirror_id")
            if mirror:
                self._copy_linked_content(int(row["id"]), int(mirror))
            return
        self._ensure_assignee_copy(row)

    def _ensure_assignee_copy(self, row: dict[str, Any]) -> None:
        assignee = (row.get("assignee_email") or "").strip().lower()
        owner = (row.get("owner_email") or "").strip().lower()
        mirror_id = row.get("mirror_id")
        if not assignee or assignee == owner:
            if mirror_id:
                mid = int(mirror_id)
                self._conn.execute("DELETE FROM tasks WHERE id=? OR parent_id=?", (mid, mid))
                self._conn.execute(
                    "UPDATE tasks SET mirror_id=NULL, updated_at=? WHERE id=?",
                    (_utc_now_iso(), int(row["id"])),
                )
                self._conn.commit()
            return
        dest = self._primary_board_id(assignee)
        if dest is None:
            now = _utc_now_iso()
            cur = self._conn.execute(
                "INSERT INTO boards(owner_email, title, position, created_at, updated_at) VALUES (?,?,0,?,?)",
                (assignee, "کارهای من", now, now),
            )
            dest = int(cur.lastrowid)
            self._conn.commit()
            self.ensure_board_columns(dest)
        existing = self._raw_task(int(mirror_id)) if mirror_id else None
        if existing and (existing.get("owner_email") or "").strip().lower() == assignee:
            self._copy_linked_content(int(row["id"]), int(existing["id"]))
            return
        if mirror_id:
            mid = int(mirror_id)
            self._conn.execute("DELETE FROM tasks WHERE id=? OR parent_id=?", (mid, mid))
        # تسک اصلی روی همان بردی می‌ماند که ساخته شده (مثلاً برد اشتراکی)؛
        # فقط نسخهٔ مسئول روی برد اصلی خود مسئول ساخته می‌شود.
        now = _utc_now_iso()
        pos = self._prepend_position("todo", dest)
        cur = self._conn.execute(
            """
            INSERT INTO tasks(
              title, body, status, due_at, position, owner_email, board_id, priority,
              assignee_email, recurrence, assigned_by, mirror_id, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                row.get("title") or "",
                row.get("body"),
                "todo",
                row.get("due_at"),
                pos,
                assignee,
                dest,
                row.get("priority") or "medium",
                None,
                None,
                owner,
                int(row["id"]),
                now,
                now,
            ),
        )
        new_id = int(cur.lastrowid)
        self._conn.execute(
            "UPDATE tasks SET mirror_id=? WHERE id=?",
            (new_id, int(row["id"])),
        )
        self._conn.commit()
        self._copy_linked_content(int(row["id"]), new_id)

    def delete_task(self, task_id: int) -> bool:
        tw, tp = self._task_where_sql("tasks")
        raw = self._conn.execute(
            f"SELECT * FROM tasks WHERE id = ?{tw}", (task_id, *tp)
        ).fetchone()
        if raw is None:
            return False
        raw_d = dict(raw)
        if raw_d.get("assigned_by") and raw_d.get("mirror_id"):
            self._conn.execute("DELETE FROM tasks WHERE parent_id = ?", (task_id,))
            self._conn.execute(f"DELETE FROM tasks WHERE id = ?{tw}", (task_id, *tp))
            self._conn.execute(
                "UPDATE tasks SET assignee_email=NULL, mirror_id=NULL, updated_at=? WHERE id=?",
                (_utc_now_iso(), int(raw_d["mirror_id"])),
            )
            self._conn.commit()
            return True
        if raw_d.get("mirror_id") and not raw_d.get("assigned_by"):
            mid = int(raw_d["mirror_id"])
            self._conn.execute("DELETE FROM tasks WHERE parent_id = ? OR id = ?", (mid, mid))
        parent = raw_d.get("parent_id")
        self._conn.execute(f"DELETE FROM tasks WHERE parent_id = ?{tw}", (task_id, *tp))
        cur = self._conn.execute(f"DELETE FROM tasks WHERE id = ?{tw}", (task_id, *tp))
        self._conn.commit()
        if cur.rowcount > 0 and parent:
            self.propagate_linked_task(int(parent))
        return cur.rowcount > 0

    # ── Tags ──────────────────────────────────────────────────────────────────

    def set_task_tags(self, task_id: int, tag_names: list[str]) -> None:
        if not self.get_task(task_id):
            return
        cur = self._conn.cursor()
        cur.execute("DELETE FROM task_tags WHERE task_id = ?", (task_id,))
        kept: list[str] = []
        for raw in tag_names:
            name = raw.strip()
            if not name:
                continue
            gid = self._ensure_tag(cur, name)
            cur.execute(
                "INSERT OR IGNORE INTO task_tags(task_id, tag_id) VALUES (?, ?)", (task_id, gid)
            )
            kept.append(name)
        self._conn.commit()
        self.remember_tags(kept)
        self.propagate_linked_task(task_id)

    def add_tags(self, task_id: int, names: Iterable[str]) -> None:
        if not self.get_task(task_id):
            return
        cur = self._conn.cursor()
        kept: list[str] = []
        for raw in names:
            gid = self._ensure_tag(cur, raw)
            cur.execute(
                "INSERT OR IGNORE INTO task_tags(task_id, tag_id) VALUES (?, ?)", (task_id, gid)
            )
            kept.append(raw)
        self._conn.commit()
        self.remember_tags(kept)

    def remove_tag(self, task_id: int, tag_name: str) -> bool:
        if not self.get_task(task_id):
            return False
        row = self._conn.execute(
            "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (tag_name.strip(),)
        ).fetchone()
        if not row:
            return False
        cur = self._conn.execute(
            "DELETE FROM task_tags WHERE task_id = ? AND tag_id = ?", (task_id, int(row["id"]))
        )
        self._conn.commit()
        return cur.rowcount > 0

    def list_tags(self) -> list[dict[str, Any]]:
        """فقط برچسب‌های خود کاربر — حتی اگر مدیر باشد همهٔ برد را نمی‌بیند."""
        owner = (self._owner or "").strip().lower()
        params: list[Any] = []
        where = ["1=1"]
        if owner:
            where.append(
                "("
                "LOWER(IFNULL(t2.assignee_email, '')) = ? "
                "OR (IFNULL(t2.assignee_email, '') = '' AND LOWER(IFNULL(t2.owner_email, '')) = ?)"
                ")"
            )
            params.extend([owner, owner])
        if self._board_id is not None:
            where.append("t2.board_id = ?")
            params.append(self._board_id)
        rows = self._conn.execute(
            f"""
            SELECT g.id, g.name, g.color, COUNT(t2.id) AS task_count
            FROM tags g
            JOIN task_tags tt2 ON tt2.tag_id = g.id
            JOIN tasks t2 ON t2.id = tt2.task_id
            WHERE {' AND '.join(where)}
            GROUP BY g.id
            HAVING COUNT(t2.id) > 0
            ORDER BY g.name COLLATE NOCASE
            """,
            tuple(params),
        ).fetchall()
        return [dict(r) for r in rows]

    def remember_tags(self, names: Iterable[str]) -> None:
        """برچسب نوشته‌شده در فهرست شخصی همین کاربر می‌ماند، حتی اگر بعداً از تسک برداشته شود."""
        owner = (self._owner or "").strip().lower()
        if not owner:
            return
        now = _utc_now_iso()
        wrote = False
        for raw in names:
            name = " ".join(str(raw).split())[:60]
            if not name:
                continue
            self._conn.execute(
                """
                INSERT INTO person_tags(owner_key, name, used_at) VALUES (?, ?, ?)
                ON CONFLICT(owner_key, name) DO UPDATE SET used_at = excluded.used_at
                """,
                (owner, name, now),
            )
            wrote = True
        if wrote:
            self._conn.commit()

    def list_saved_tags(self, q: str = "") -> list[dict[str, Any]]:
        """فهرست برچسب‌های قبلی همین کاربر، جدیدترها اول. به برد جاری محدود نیست."""
        owner = (self._owner or "").strip().lower()
        if not owner:
            return []
        self._conn.execute(
            """
            INSERT OR IGNORE INTO person_tags(owner_key, name, used_at)
            SELECT ?, g.name, MAX(COALESCE(NULLIF(t.updated_at, ''), t.created_at, ''))
            FROM tasks t
            JOIN task_tags tt ON tt.task_id = t.id
            JOIN tags g ON g.id = tt.tag_id
            WHERE LOWER(IFNULL(t.owner_email, '')) = ?
            GROUP BY g.name COLLATE NOCASE
            """,
            (owner, owner),
        )
        self._conn.commit()
        needle = " ".join((q or "").split())
        sql = "SELECT name FROM person_tags WHERE owner_key = ?"
        params: list[Any] = [owner]
        if needle:
            sql += " AND name LIKE ? COLLATE NOCASE"
            params.append(f"%{needle}%")
        sql += " ORDER BY used_at DESC, name COLLATE NOCASE LIMIT 100"
        rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [{"name": str(r["name"])} for r in rows]

    # ── Attachments ───────────────────────────────────────────────────────────

    def add_attachment(
        self,
        task_id: int,
        filename: str,
        stored_path: str,
        size_bytes: int | None = None,
        *,
        uploaded_by: str | None = None,
        content_type: str | None = None,
    ) -> int:
        now = _utc_now_iso()
        cur = self._conn.execute(
            """
            INSERT INTO attachments(
              task_id, filename, stored_path, size_bytes, uploaded_by, content_type, created_at
            ) VALUES (?,?,?,?,?,?,?)
            """,
            (
                task_id,
                filename,
                stored_path,
                size_bytes,
                (uploaded_by or "").strip().lower() or None,
                content_type,
                now,
            ),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def list_attachments(self, task_id: int) -> list[dict[str, Any]]:
        if not self.task_in_scope(task_id):
            return []
        rows = self._conn.execute(
            "SELECT * FROM attachments WHERE task_id = ? ORDER BY id ASC", (task_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def get_attachment(self, att_id: int) -> dict[str, Any] | None:
        """پیوست به‌همراه برد تسک و مالک برد (برای بررسی دسترسی)."""
        row = self._conn.execute(
            """
            SELECT a.*, t.board_id AS board_id, b.owner_email AS board_owner
            FROM attachments a
            JOIN tasks t ON t.id = a.task_id
            LEFT JOIN boards b ON b.id = t.board_id
            WHERE a.id = ?
            """,
            (int(att_id),),
        ).fetchone()
        return dict(row) if row else None

    def delete_attachment(self, att_id: int) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM attachments WHERE id = ?", (att_id,)).fetchone()
        if not row:
            return None
        info = dict(row)
        self._conn.execute("DELETE FROM attachments WHERE id = ?", (att_id,))
        self._conn.commit()
        return info

    # ── Comments ──────────────────────────────────────────────────────────────

    def add_comment(self, task_id: int, author_email: str, body: str) -> int:
        if not self.task_in_scope(task_id):
            raise ValueError("task not found")
        now = _utc_now_iso()
        cur = self._conn.execute(
            "INSERT INTO task_comments(task_id, author_email, body, created_at) VALUES (?,?,?,?)",
            (task_id, author_email, body, now),
        )
        self._conn.commit()
        self.add_activity(task_id, author_email, "commented", body[:120])
        return int(cur.lastrowid)

    def list_comments(self, task_id: int) -> list[dict[str, Any]]:
        if not self.task_in_scope(task_id):
            return []
        rows = self._conn.execute(
            "SELECT * FROM task_comments WHERE task_id = ? ORDER BY id ASC", (task_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def get_comment(self, comment_id: int) -> dict[str, Any] | None:
        """کامنت به‌همراه برد تسک و مالک برد (برای بررسی دسترسی)."""
        row = self._conn.execute(
            """
            SELECT c.*, t.board_id AS board_id, b.owner_email AS board_owner
            FROM task_comments c
            JOIN tasks t ON t.id = c.task_id
            LEFT JOIN boards b ON b.id = t.board_id
            WHERE c.id = ?
            """,
            (int(comment_id),),
        ).fetchone()
        return dict(row) if row else None

    def delete_comment(self, comment_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM task_comments WHERE id = ?", (comment_id,))
        self._conn.commit()
        return cur.rowcount > 0

    # ── Activity log ──────────────────────────────────────────────────────────

    def add_activity(self, task_id: int, actor_email: str, action: str, detail: str | None = None) -> None:
        now = _utc_now_iso()
        self._conn.execute(
            "INSERT INTO task_activity(task_id, actor_email, action, detail, created_at) VALUES (?,?,?,?,?)",
            (task_id, actor_email, action, detail, now),
        )
        self._conn.commit()

    def list_activity(self, task_id: int, limit: int = 50) -> list[dict[str, Any]]:
        if not self.task_in_scope(task_id):
            return []
        rows = self._conn.execute(
            "SELECT * FROM task_activity WHERE task_id = ? ORDER BY id DESC LIMIT ?",
            (task_id, limit),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    # ── Time logs ─────────────────────────────────────────────────────────────

    def add_time_log(self, task_id: int, actor_email: str, minutes_spent: int, note: str | None = None) -> int:
        mins = int(minutes_spent)
        if mins <= 0:
            raise ValueError("minutes_spent must be positive")
        if not self.get_task(task_id):
            raise ValueError("task not found")
        now = _utc_now_iso()
        cur = self._conn.execute(
            """
            INSERT INTO task_time_logs(task_id, actor_email, minutes_spent, note, created_at)
            VALUES (?,?,?,?,?)
            """,
            (task_id, (actor_email or "anonymous").strip(), mins, note, now),
        )
        self._conn.commit()
        self.add_activity(task_id, (actor_email or "anonymous").strip(), "logged_time", f"{mins}m")
        return int(cur.lastrowid)

    def list_time_logs(self, task_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM task_time_logs WHERE task_id = ? ORDER BY id DESC",
            (task_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def time_summary(self, task_id: int) -> dict[str, Any]:
        total_row = self._conn.execute(
            "SELECT COALESCE(SUM(minutes_spent),0) AS total_minutes FROM task_time_logs WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        by_user_rows = self._conn.execute(
            """
            SELECT actor_email, SUM(minutes_spent) AS total_minutes
            FROM task_time_logs
            WHERE task_id = ?
            GROUP BY actor_email
            ORDER BY total_minutes DESC, actor_email ASC
            """,
            (task_id,),
        ).fetchall()
        return {
            "total_minutes": int(total_row["total_minutes"]) if total_row else 0,
            "by_user": [
                {"actor_email": str(r["actor_email"] or ""), "total_minutes": int(r["total_minutes"] or 0)}
                for r in by_user_rows
            ],
        }

    # ── Reminders ─────────────────────────────────────────────────────────────

    def add_reminder(self, task_id: int, remind_at: str, *, replace_unsent: bool = True) -> int:
        from inotion.paths import default_timezone
        from inotion.util_dt import normalize_to_utc_iso

        utc = normalize_to_utc_iso(str(remind_at), default_timezone())
        now = _utc_now_iso()
        if replace_unsent:
            self._conn.execute(
                "DELETE FROM reminders WHERE task_id = ? AND IFNULL(sent, 0) = 0",
                (int(task_id),),
            )
        cur = self._conn.execute(
            "INSERT INTO reminders(task_id, remind_at, sent, created_at) VALUES (?,?,0,?)",
            (int(task_id), utc, now),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def clear_unsent_reminders(self, task_id: int) -> int:
        cur = self._conn.execute(
            "DELETE FROM reminders WHERE task_id = ? AND IFNULL(sent, 0) = 0",
            (int(task_id),),
        )
        self._conn.commit()
        return int(cur.rowcount or 0)

    def list_due_reminders(self) -> list[dict[str, Any]]:
        """یادآورهای نرسیده که زمان‌شان گذشته — مقایسه با UTC، زمان محلی تهران."""
        from inotion.paths import default_timezone
        from inotion.util_dt import normalize_to_utc_iso

        now = _utc_now_iso()
        owner_sql = ""
        params: list[Any] = []
        if self._owner:
            owner = self._owner.strip().lower()
            owner_sql = (
                " AND (LOWER(IFNULL(t.owner_email,'')) = ? "
                "OR LOWER(IFNULL(t.assignee_email,'')) = ?)"
            )
            params.extend([owner, owner])
        rows = self._conn.execute(
            f"""
            SELECT r.*, t.title AS task_title, t.owner_email, t.assignee_email, t.board_id
            FROM reminders r
            JOIN tasks t ON t.id = r.task_id
            WHERE IFNULL(r.sent, 0) = 0{owner_sql}
            ORDER BY r.remind_at ASC
            """,
            params,
        ).fetchall()
        tz = default_timezone()
        due: list[dict[str, Any]] = []
        for row in rows:
            raw = str(row["remind_at"] or "")
            try:
                utc = normalize_to_utc_iso(raw, tz)
            except ValueError:
                continue
            if utc <= now:
                item = dict(row)
                item["remind_at"] = utc
                due.append(item)
        return due

    def mark_reminder_sent(self, reminder_id: int) -> None:
        self._conn.execute("UPDATE reminders SET sent=1 WHERE id=?", (reminder_id,))
        self._conn.commit()

    def list_reminders_for_task(self, task_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM reminders WHERE task_id = ? ORDER BY remind_at ASC", (task_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    # ── Agent message history ──────────────────────────────────────────────────

    def save_agent_message(self, board_id: int | None, owner_email: str, role: str, content: str) -> None:
        now = _utc_now_iso()
        self._conn.execute(
            "INSERT INTO agent_messages(board_id, owner_email, role, content, created_at) VALUES (?,?,?,?,?)",
            (board_id, owner_email, role, content, now),
        )
        self._conn.commit()

    def load_agent_messages(self, board_id: int | None, owner_email: str, limit: int = 40) -> list[dict[str, Any]]:
        if board_id is not None:
            rows = self._conn.execute(
                """
                SELECT role, content FROM agent_messages
                WHERE board_id = ? AND owner_email = ?
                ORDER BY id DESC LIMIT ?
                """,
                (board_id, owner_email, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT role, content FROM agent_messages
                WHERE owner_email = ?
                ORDER BY id DESC LIMIT ?
                """,
                (owner_email, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def clear_agent_messages(self, board_id: int | None, owner_email: str) -> int:
        if board_id is not None:
            cur = self._conn.execute(
                "DELETE FROM agent_messages WHERE board_id = ? AND owner_email = ?",
                (board_id, owner_email),
            )
        else:
            # هم‌خوان با load_agent_messages(None) که همهٔ پیام‌های کاربر را برمی‌گرداند.
            cur = self._conn.execute(
                "DELETE FROM agent_messages WHERE owner_email = ?",
                (owner_email,),
            )
        self._conn.commit()
        return int(cur.rowcount)

    def task_snapshot(self, board_id: int | None = None) -> str:
        """Compact text snapshot of all root tasks for the Agent system prompt."""
        where = ["t.parent_id IS NULL"]
        params: list[Any] = []
        if self._owner:
            where.append("t.owner_email = ?")
            params.append(self._owner)
        eff = board_id if board_id is not None else self._board_id
        if eff is not None:
            where.append("t.board_id = ?")
            params.append(eff)
        rows = self._conn.execute(
            f"""
            SELECT t.id, t.title, t.status, t.priority, t.due_at,
              t.assignee_email, t.recurrence,
              GROUP_CONCAT(g.name, ',') AS tags
            FROM tasks t
            LEFT JOIN task_tags tt ON tt.task_id=t.id
            LEFT JOIN tags g ON g.id=tt.tag_id
            WHERE {' AND '.join(where)}
            GROUP BY t.id
            ORDER BY
              CASE t.priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
              t.due_at ASC NULLS LAST
            """,
            params,
        ).fetchall()
        if not rows:
            return "(هیچ تسکی وجود ندارد)"
        lines = []
        today = _today_str()
        for r in rows:
            overdue = ""
            if r["due_at"] and r["due_at"][:10] < today and r["status"] != "done":
                overdue = " [OVERDUE]"
            lines.append(
                f"- #{r['id']} {r['title']} [{r['status']}] "
                f"prio={r['priority']} due={r['due_at'] or '—'}{overdue} "
                f"tags={r['tags'] or ''} assignee={r['assignee_email'] or ''}"
            )
        return "\n".join(lines)

    # ── Users / auth ──────────────────────────────────────────────────────────

    def upsert_user_google(
        self,
        *,
        google_sub: str,
        email: str,
        name: str | None,
        picture: str | None,
        calendar_credentials_json: str | None = None,
    ) -> None:
        now = _utc_now_iso()
        email_l = email.strip().lower()
        row = self._conn.execute(
            "SELECT id, calendar_credentials_json FROM users WHERE email = ?", (email_l,)
        ).fetchone()
        if row is None:
            self._conn.execute(
                """
                INSERT INTO users(google_sub, email, name, picture, calendar_credentials_json, created_at, updated_at, ai_provider)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'deepseek')
                """,
                (google_sub, email_l, name, picture, calendar_credentials_json, now, now),
            )
        else:
            cal = calendar_credentials_json or row["calendar_credentials_json"]
            self._conn.execute(
                "UPDATE users SET google_sub=?, name=?, picture=?, calendar_credentials_json=?, updated_at=? WHERE email=?",
                (google_sub, name, picture, cal, now, email_l),
            )
        self._conn.commit()

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM users WHERE email = ?", (email.strip().lower(),)
        ).fetchone()
        return dict(row) if row else None

    def get_user_by_login(self, login: str) -> dict[str, Any] | None:
        """Resolve login by primary email, phone, or linked alt_email."""
        key = (login or "").strip().lower()
        if not key:
            return None
        row = self._conn.execute(
            """
            SELECT * FROM users
            WHERE LOWER(email) = ?
               OR (phone IS NOT NULL AND phone = ?)
               OR (alt_email IS NOT NULL AND LOWER(alt_email) = ?)
            LIMIT 1
            """,
            (key, key, key),
        ).fetchone()
        return dict(row) if row else None

    def merge_user_into(self, source_email: str, target_email: str) -> dict[str, Any]:
        """Merge source account into target. Target email remains the canonical identity.

        Transfers boards/tasks/memberships/activity, copies password/username/alt_email
        onto target, then deletes the source user row.
        """
        src = (source_email or "").strip().lower()
        dst = (target_email or "").strip().lower()
        if not src or not dst or src == dst:
            raise ValueError("invalid merge identities")
        source = self.get_user_by_email(src)
        target = self.get_user_by_email(dst)
        if not source:
            raise ValueError(f"source user not found: {src}")
        if not target:
            raise ValueError(f"target user not found: {dst}")

        # board_members: drop source rows that would collide, then rename the rest
        bm_cols = {r[1] for r in self._conn.execute("PRAGMA table_info(board_members)").fetchall()}
        if "user_email" in bm_cols:
            self._conn.execute(
                """
                DELETE FROM board_members
                WHERE LOWER(user_email) = ?
                  AND board_id IN (
                    SELECT board_id FROM board_members WHERE LOWER(user_email) = ?
                  )
                """,
                (src, dst),
            )
            self._conn.execute(
                "UPDATE board_members SET user_email = ? WHERE LOWER(user_email) = ?",
                (dst, src),
            )

        # Rewrite ownership / identity refs
        for table, col in (
            ("boards", "owner_email"),
            ("tasks", "owner_email"),
            ("tasks", "assignee_email"),
            ("agent_messages", "owner_email"),
            ("task_activity", "actor_email"),
            ("task_comments", "author_email"),
            ("task_time_logs", "actor_email"),
            ("attendance_days", "user_identity"),
            ("leave_requests", "user_identity"),
        ):
            cols = {r[1] for r in self._conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if col not in cols:
                continue
            self._conn.execute(
                f"UPDATE {table} SET {col} = ? WHERE LOWER(IFNULL({col}, '')) = ?",
                (dst, src),
            )

        # Drop self-memberships on boards the target now owns
        self._conn.execute(
            """
            DELETE FROM board_members
            WHERE LOWER(user_email) = ?
              AND board_id IN (SELECT id FROM boards WHERE LOWER(owner_email) = ?)
            """,
            (dst, dst),
        )

        # Prefer keeping a real email as alt_email when merging email → phone
        alt = src if "@" in src else (source.get("alt_email") or None)
        if alt and alt == dst:
            alt = None
        name = (target.get("name") or "").strip() or (source.get("name") or "").strip() or None
        username = target.get("username") or source.get("username")
        pw = target.get("password_hash") or source.get("password_hash")
        now = _utc_now_iso()
        # Free unique fields on source before copying onto target.
        self._conn.execute(
            "UPDATE users SET username = NULL, alt_email = NULL, updated_at = ? WHERE LOWER(email) = ?",
            (now, src),
        )
        self._conn.execute(
            """
            UPDATE users SET
              alt_email = COALESCE(?, alt_email),
              username = COALESCE(?, username),
              password_hash = COALESCE(?, password_hash),
              name = COALESCE(?, name),
              updated_at = ?
            WHERE LOWER(email) = ?
            """,
            (alt, username, pw, name, now, dst),
        )
        self._conn.execute("DELETE FROM users WHERE LOWER(email) = ?", (src,))
        self._conn.commit()
        merged = self.get_user_by_email(dst)
        return {
            "ok": True,
            "canonical": dst,
            "alt_email": (merged or {}).get("alt_email"),
            "phone": (merged or {}).get("phone"),
            "name": (merged or {}).get("name"),
        }

    def get_ai_provider(self) -> str:
        """Preferred LLM for the Agent: 'deepseek' (default) or 'openai'."""
        import os  # noqa: PLC0415

        default = (os.getenv("INOTION_DEFAULT_AI_PROVIDER") or "deepseek").strip().lower()
        if default not in ("openai", "deepseek"):
            default = "deepseek"
        if not self._owner:
            return default
        row = self.get_user_by_email(self._owner)
        if not row:
            return default
        raw = row.get("ai_provider") or "deepseek"
        p = str(raw).strip().lower()
        return p if p in ("openai", "deepseek") else "deepseek"

    def set_ai_provider(self, provider: str) -> None:
        if not self._owner:
            raise ValueError("no user context")
        p = provider.strip().lower()
        if p not in ("openai", "deepseek"):
            raise ValueError("invalid ai_provider")
        self._conn.execute(
            "UPDATE users SET ai_provider = ?, updated_at = ? WHERE email = ?",
            (p, _utc_now_iso(), self._owner),
        )
        self._conn.commit()

    def get_ui_prefs(self) -> dict[str, Any]:
        empty: dict[str, Any] = {}
        if not self._owner:
            return empty
        row = self.get_user_by_email(self._owner) or self.get_user_by_login(self._owner)
        if not row:
            return empty
        raw = row.get("ui_prefs")
        if not raw:
            return empty
        try:
            data = json.loads(str(raw))
        except (TypeError, ValueError):
            return empty
        return data if isinstance(data, dict) else empty

    def set_ui_prefs(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not self._owner:
            raise ValueError("no user context")
        allowed_theme = {"light", "dark"}
        allowed_density = {"comfortable", "compact"}
        allowed_accent = {"blue", "purple", "green", "orange", "rose", "teal", "amber", "indigo"}
        cur = self.get_ui_prefs()
        if "theme" in patch and patch["theme"] in allowed_theme:
            cur["theme"] = patch["theme"]
        if "accent" in patch and patch["accent"] in allowed_accent:
            cur["accent"] = patch["accent"]
        if "density" in patch and patch["density"] in allowed_density:
            cur["density"] = patch["density"]
        if "bg" in patch and isinstance(patch["bg"], str) and patch["bg"].strip():
            cur["bg"] = patch["bg"].strip()[:40]
        self._conn.execute(
            "UPDATE users SET ui_prefs = ?, updated_at = ? WHERE LOWER(email) = ? OR phone = ?",
            (json.dumps(cur, ensure_ascii=False), _utc_now_iso(), self._owner.lower(), self._owner),
        )
        self._conn.commit()
        return cur

    def get_calendar_credentials_json(self, email: str) -> str | None:
        row = self._conn.execute(
            "SELECT calendar_credentials_json FROM users WHERE email = ?", (email.strip().lower(),)
        ).fetchone()
        if not row or not row["calendar_credentials_json"]:
            return None
        return str(row["calendar_credentials_json"])

    def upsert_user_phone(self, phone: str, *, name: str | None = None) -> None:
        now = _utc_now_iso()
        p = phone.strip()
        sub = f"sms:{p}"
        name_norm = name.strip() if name and name.strip() else None
        row = self._conn.execute("SELECT id FROM users WHERE email = ?", (p,)).fetchone()
        if row is None:
            self._conn.execute(
                """
                INSERT INTO users(
                  google_sub, email, phone, name, picture, calendar_credentials_json,
                  created_at, updated_at, ai_provider
                ) VALUES (?,?,?,?,NULL,NULL,?,?,'deepseek')
                """,
                (sub, p, p, name_norm, now, now),
            )
        else:
            self._conn.execute(
                """
                UPDATE users
                SET google_sub=?,
                    phone=COALESCE(phone, ?),
                    name=COALESCE(?, name),
                    updated_at=?
                WHERE email=?
                """,
                (sub, p, name_norm, now, p),
            )
        self._conn.commit()

    def upsert_user_email(
        self,
        email: str,
        *,
        name: str | None = None,
        username: str | None = None,
        password_hash: str | None = None,
    ) -> None:
        now = _utc_now_iso()
        em = email.strip().lower()
        sub = f"email:{em}"
        row = self._conn.execute("SELECT id FROM users WHERE email = ?", (em,)).fetchone()
        username_norm = username.strip().lower() if username else None
        name_norm = name.strip() if name and name.strip() else None
        if row is None:
            if not name_norm:
                raise ValueError("name is required for new users")
            self._conn.execute(
                """
                INSERT INTO users(
                  google_sub, email, username, phone, password_hash, name, picture,
                  calendar_credentials_json, created_at, updated_at, ai_provider
                ) VALUES (?,?,?,NULL,?,?,NULL,NULL,?,?,'deepseek')
                """,
                (sub, em, username_norm, password_hash, name_norm, now, now),
            )
        else:
            self._conn.execute(
                "UPDATE users SET google_sub=?, username=COALESCE(?, username), password_hash=COALESCE(?, password_hash), name=COALESCE(?, name), updated_at=? WHERE email=?",
                (sub, username_norm, password_hash, name_norm, now, em),
            )
        self._conn.commit()

    def delete_user(self, email: str) -> bool:
        """Remove a user account and board memberships. Boards/tasks they own are left intact."""
        em = email.strip().lower()
        if not em:
            return False
        cur = self._conn.execute("DELETE FROM board_members WHERE LOWER(user_email) = ?", (em,))
        cur2 = self._conn.execute("DELETE FROM users WHERE LOWER(email) = ?", (em,))
        # clear assignee on tasks pointing at this user
        self._conn.execute(
            "UPDATE tasks SET assignee_email = NULL WHERE LOWER(IFNULL(assignee_email,'')) = ?",
            (em,),
        )
        self._conn.commit()
        return (cur2.rowcount or 0) > 0 or (cur.rowcount or 0) > 0

    def set_user_name(self, email: str, name: str) -> bool:
        em = email.strip().lower()
        name_norm = name.strip()
        if not em or not name_norm:
            return False
        cur = self._conn.execute(
            "UPDATE users SET name = ?, updated_at = ? WHERE LOWER(email) = ?",
            (name_norm, _utc_now_iso(), em),
        )
        self._conn.commit()
        return (cur.rowcount or 0) > 0

    def list_users(
        self,
        q: str = "",
        limit: int = 20,
        *,
        named_only: bool = True,
        force_named: bool = False,
    ) -> list[dict[str, Any]]:
        """Search users by name/username/email/phone for assign/share pickers.

        By default only returns users that have a non-empty display name.
        Empty query returns the first N named users (for dropdown on focus).
        When searching by phone/email digits, unnamed users are included so they
        can be found and named.
        """
        lim = max(1, min(50, int(limit)))
        qn = q.strip().lower()
        digits = "".join(ch for ch in qn if ch.isdigit())
        identity_search = bool(qn) and ("@" in qn or len(digits) >= 4)
        require_named = force_named or (named_only and not identity_search)
        named_sql = "AND name IS NOT NULL AND trim(name) != ''" if require_named else ""
        if not qn:
            rows = self._conn.execute(
                f"""
                SELECT email, username, phone, alt_email, name
                FROM users
                WHERE 1=1 {named_sql}
                ORDER BY name COLLATE NOCASE, email COLLATE NOCASE
                LIMIT ?
                """,
                (lim,),
            ).fetchall()
        else:
            term = f"%{qn}%"
            rows = self._conn.execute(
                f"""
                SELECT email, username, phone, alt_email, name
                FROM users
                WHERE (LOWER(email) LIKE ?
                   OR (username IS NOT NULL AND LOWER(username) LIKE ?)
                   OR (phone IS NOT NULL AND phone LIKE ?)
                   OR (alt_email IS NOT NULL AND LOWER(alt_email) LIKE ?)
                   OR (name IS NOT NULL AND LOWER(name) LIKE ?))
                  {named_sql}
                ORDER BY
                  CASE WHEN name IS NULL OR trim(name) = '' THEN 1 ELSE 0 END,
                  name COLLATE NOCASE,
                  email COLLATE NOCASE
                LIMIT ?
                """,
                (term, term, term, term, term, lim),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            identity = (d.get("email") or d.get("phone") or "").strip()
            name = (d.get("name") or "").strip()
            d["identity"] = identity
            meta_bits = [x for x in (d.get("phone"), d.get("alt_email"), identity) if x]
            # unique preserve order
            seen: set[str] = set()
            meta = " · ".join(x for x in meta_bits if not (x in seen or seen.add(x)))  # type: ignore[func-returns-value]
            if name and meta:
                d["label"] = f"{name} · {meta}"
            elif name:
                d["label"] = name
            elif meta:
                d["label"] = f"بدون نام · {meta}"
            else:
                d["label"] = ""
            out.append(d)
        return out

    def ensure_board_member(self, board_id: int, user_email: str, role: str = "editor") -> None:
        """Grant board access. Only call from explicit share, never from task assign."""
        bid = int(board_id)
        target = (user_email or "").strip().lower()
        if not target or role not in ("viewer", "editor"):
            return
        row = self._conn.execute("SELECT owner_email FROM boards WHERE id = ?", (bid,)).fetchone()
        if not row:
            return
        owner = str(row["owner_email"] or "").strip().lower()
        if target == owner:
            return
        # Prefer editor if already a member with weaker role.
        existing = self._conn.execute(
            "SELECT role FROM board_members WHERE board_id = ? AND user_email = ?",
            (bid, target),
        ).fetchone()
        if existing and existing["role"] == "editor":
            return
        now = _utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO board_members(board_id, user_email, role, created_at)
            VALUES (?,?,?,?)
            ON CONFLICT(board_id, user_email) DO UPDATE SET
              role = CASE
                WHEN board_members.role = 'editor' OR excluded.role = 'editor' THEN 'editor'
                ELSE excluded.role
              END
            """,
            (bid, target, role, now),
        )
        self._conn.commit()

    def share_board(self, board_id: int, user_email: str, role: str = "editor") -> None:
        if not self._owner:
            raise ValueError("no user context")
        bid = int(board_id)
        target = user_email.strip().lower()
        if role not in ("viewer", "editor"):
            raise ValueError("invalid role")
        row = self._conn.execute("SELECT owner_email FROM boards WHERE id = ?", (bid,)).fetchone()
        if not row:
            raise ValueError("board not found")
        owner = str(row["owner_email"] or "").strip().lower()
        if owner != self._owner:
            raise ValueError("only board owner can share")
        if target == owner:
            return
        self.ensure_board_member(bid, target, role=role)

    def unshare_board(self, board_id: int, user_email: str) -> bool:
        if not self._owner:
            raise ValueError("no user context")
        bid = int(board_id)
        target = user_email.strip().lower()
        row = self._conn.execute("SELECT owner_email FROM boards WHERE id = ?", (bid,)).fetchone()
        if not row:
            raise ValueError("board not found")
        owner = str(row["owner_email"] or "").strip().lower()
        if owner != self._owner:
            raise ValueError("only board owner can unshare")
        if target == owner:
            raise ValueError("cannot remove board owner")
        cur = self._conn.execute(
            "DELETE FROM board_members WHERE board_id = ? AND user_email = ?",
            (bid, target),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def list_board_members(self, board_id: int) -> list[dict[str, Any]]:
        bid = int(board_id)
        rows = self._conn.execute(
            """
            SELECT b.owner_email AS user_email, 'owner' AS role
            FROM boards b WHERE b.id = ?
            UNION ALL
            SELECT bm.user_email, bm.role
            FROM board_members bm
            WHERE bm.board_id = ?
            ORDER BY role DESC, user_email COLLATE NOCASE
            """,
            (bid, bid),
        ).fetchall()
        return [dict(r) for r in rows]

    def replace_otp_challenge(self, phone: str, code_hash: str, expires_at: str) -> None:
        now = _utc_now_iso()
        self._conn.execute("DELETE FROM otp_challenges WHERE phone = ?", (phone,))
        self._conn.execute(
            "INSERT INTO otp_challenges(phone, code_hash, expires_at, created_at) VALUES (?,?,?,?)",
            (phone, code_hash, expires_at, now),
        )
        self._conn.commit()

    def get_otp_challenge(self, phone: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM otp_challenges WHERE phone = ? ORDER BY id DESC LIMIT 1", (phone,)
        ).fetchone()
        return dict(row) if row else None

    def delete_otp_challenge(self, phone: str) -> None:
        self._conn.execute("DELETE FROM otp_challenges WHERE phone = ?", (phone,))
        self._conn.commit()

    def register_otp_failure(self, challenge_id: int) -> int:
        """یک تلاش اشتباه ثبت می‌کند و تعداد کل تلاش‌های اشتباه را برمی‌گرداند."""
        self._conn.execute(
            "UPDATE otp_challenges SET attempts = IFNULL(attempts, 0) + 1 WHERE id = ?",
            (int(challenge_id),),
        )
        self._conn.commit()
        row = self._conn.execute(
            "SELECT attempts FROM otp_challenges WHERE id = ?", (int(challenge_id),)
        ).fetchone()
        return int(row["attempts"] or 0) if row else 0

    # ── Attendance ────────────────────────────────────────────────────────────

    def _user_identity_key(self, identity: str) -> str:
        return (identity or "").strip().lower()

    def list_staff_identities(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT email, phone, name, username
            FROM users
            ORDER BY name COLLATE NOCASE, email COLLATE NOCASE
            """
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["identity"] = d.get("email") or d.get("phone")
            out.append(d)
        return out

    def _identity_aliases(self, identity: str) -> list[str]:
        key = self._user_identity_key(identity)
        user = self.get_user_by_login(key) if key else None
        found: list[str] = []
        for cand in (
            key,
            (user or {}).get("phone"),
            (user or {}).get("email"),
            (user or {}).get("alt_email"),
        ):
            text = str(cand or "").strip().lower()
            if text and text not in found:
                found.append(text)
        return found or ([key] if key else [])

    def ensure_default_late_rules(self) -> None:
        """برای هر کاربر، اگر قانونی ذخیره نشده، پیش‌فرض هفته را یک‌بار می‌سازد."""
        if getattr(self, "_late_seeded", False):
            return
        self._late_seeded = True
        from inotion.web.attendance import late_rule_default_enabled  # noqa: PLC0415

        now = _utc_now_iso()
        for user in self.list_staff_identities():
            ident = self._user_identity_key(str(user.get("identity") or ""))
            if not ident:
                continue
            count = self._conn.execute(
                "SELECT COUNT(*) AS c FROM attendance_late_rules WHERE user_identity = ?",
                (ident,),
            ).fetchone()["c"]
            if int(count) > 0:
                continue
            enabled = 1 if late_rule_default_enabled(str(user.get("name") or "")) else 0
            for weekday in range(7):
                self._conn.execute(
                    """
                    INSERT INTO attendance_late_rules(
                      user_identity, weekday, enabled, grace_time, updated_at
                    ) VALUES (?, ?, ?, '09:00', ?)
                    """,
                    (ident, weekday, enabled, now),
                )
        self._conn.commit()

    def _late_map(self) -> dict[str, dict[int, tuple[bool, time]]]:
        self.ensure_default_late_rules()
        cached = getattr(self, "_late_map_cache", None)
        if cached is not None:
            return cached
        from datetime import time as time_cls

        from inotion.web.attendance import GRACE_END, format_grace, parse_grace_clock  # noqa: PLC0415

        out: dict[str, dict[int, tuple[bool, time_cls]]] = {}

        rows = self._conn.execute(
            "SELECT user_identity, weekday, enabled, grace_time, exit_time FROM attendance_late_rules"
        ).fetchall()
        exits: dict[str, dict[int, str]] = {}
        for row in rows:
            ident = str(row["user_identity"] or "").strip().lower()
            try:
                grace = parse_grace_clock(str(row["grace_time"] or "09:00"))
            except ValueError:
                grace = GRACE_END
            weekday = int(row["weekday"])
            out.setdefault(ident, {})[weekday] = (bool(int(row["enabled"])), grace)
            raw_exit = str(row["exit_time"] or "").strip()
            if raw_exit:
                try:
                    exits.setdefault(ident, {})[weekday] = format_grace(parse_grace_clock(raw_exit))
                except ValueError:
                    pass
        self._late_exit_cache = exits
        self._late_map_cache = out
        return out

    def late_rule_for_date(self, identity: str, work_date: str) -> tuple[bool, time]:
        from inotion.web.attendance import GRACE_END  # noqa: PLC0415

        weekday = datetime.fromisoformat(work_date).weekday()
        mapped = self._late_map()
        for alias in self._identity_aliases(identity):
            days = mapped.get(alias)
            if days and weekday in days:
                return days[weekday]
        return True, GRACE_END

    def late_rules_view(self, identity: str) -> list[dict[str, Any]]:
        from inotion.web.attendance import GRACE_END, LATE_WEEK, format_grace  # noqa: PLC0415

        mapped = self._late_map()
        days_map: dict[int, tuple[bool, time]] | None = None
        for alias in self._identity_aliases(identity):
            if alias in mapped:
                days_map = mapped[alias]
                break
        exits = getattr(self, "_late_exit_cache", None) or {}
        exit_map: dict[int, str] | None = None
        for alias in self._identity_aliases(identity):
            if alias in exits:
                exit_map = exits[alias]
                break
        view: list[dict[str, Any]] = []
        for weekday, label in LATE_WEEK:
            enabled, grace = (True, GRACE_END)
            if days_map and weekday in days_map:
                enabled, grace = days_map[weekday]
            view.append({
                "weekday": weekday,
                "label": label,
                "enabled": enabled,
                "grace": format_grace(grace),
                "exit_time": (exit_map or {}).get(weekday),
            })
        return view

    def set_late_rules(self, identity: str, days: list[dict[str, Any]]) -> list[dict[str, Any]]:
        from inotion.web.attendance import coerce_weekday, format_grace, parse_grace_clock  # noqa: PLC0415

        ident = self._user_identity_key(identity)
        if not ident:
            raise ValueError("همکار نامعتبر است")
        if not days:
            raise ValueError("حداقل یک روز را مشخص کنید")
        self.ensure_default_late_rules()
        now = _utc_now_iso()
        seen: set[int] = set()
        for day in days:
            if "enabled" not in day:
                raise ValueError("برای هر روز باید روشن یا خاموش بودن کسر مشخص شود")
            weekday = coerce_weekday(day.get("weekday"))
            if weekday in seen:
                raise ValueError("یک روز هفته دو بار آمده است")
            seen.add(weekday)
            grace = format_grace(parse_grace_clock(str(day.get("grace") or "09:00")))
            enabled = 1 if day.get("enabled") else 0
            if "exit_time" in day:
                raw_exit = day.get("exit_time")
                if raw_exit is None or not str(raw_exit).strip():
                    exit_time = None
                else:
                    exit_time = format_grace(parse_grace_clock(str(raw_exit)))
                self._conn.execute(
                    """
                    INSERT INTO attendance_late_rules(
                      user_identity, weekday, enabled, grace_time, exit_time, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_identity, weekday) DO UPDATE SET
                      enabled = excluded.enabled,
                      grace_time = excluded.grace_time,
                      exit_time = excluded.exit_time,
                      updated_at = excluded.updated_at
                    """,
                    (ident, weekday, enabled, grace, exit_time, now),
                )
            else:
                self._conn.execute(
                    """
                    INSERT INTO attendance_late_rules(
                      user_identity, weekday, enabled, grace_time, updated_at
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(user_identity, weekday) DO UPDATE SET
                      enabled = excluded.enabled,
                      grace_time = excluded.grace_time,
                      updated_at = excluded.updated_at
                    """,
                    (ident, weekday, enabled, grace, now),
                )
        self._conn.commit()
        self._late_map_cache = None
        self._late_exit_cache = None
        return self.late_rules_view(ident)

    def late_penalty_for(self, identity: str, work_date: str, when: datetime) -> tuple[int, int]:
        from inotion.web.attendance import late_penalty_minutes  # noqa: PLC0415

        enabled, grace = self.late_rule_for_date(identity, work_date)
        return late_penalty_minutes(when, enabled=enabled, grace_end=grace)

    def same_person(self, a: str | None, b: str | None) -> bool:
        """دو شناسه (موبایل، ایمیل، ایمیل دوم) مال یک حساب‌اند؟"""
        ka, kb = self._user_identity_key(a or ""), self._user_identity_key(b or "")
        if not ka or not kb:
            return False
        if ka == kb:
            return True
        return kb in self._identity_aliases(ka)

    def _identity_filter(self, identity: str, column: str = "user_identity") -> tuple[str, list[str]]:
        aliases = self._identity_aliases(identity) or [self._user_identity_key(identity)]
        marks = ",".join("?" * len(aliases))
        return f"LOWER({column}) IN ({marks})", list(aliases)

    @staticmethod
    def _review_status(status: Any) -> str:
        value = str(status or "").strip().lower()
        if value not in ("approved", "rejected"):
            raise ValueError("وضعیت بررسی باید approved یا rejected باشد")
        return value

    def _attendance_row(self, identity: str, work_date: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            """
            SELECT * FROM attendance_days
            WHERE LOWER(user_identity) = ? AND work_date = ?
            """,
            (self._user_identity_key(identity), work_date),
        ).fetchone()
        return dict(row) if row else None

    def get_attendance_day(self, identity: str, work_date: str) -> dict[str, Any] | None:
        day = self._attendance_row(identity, work_date)
        if not day:
            return None
        day["deductions"] = self.list_attendance_deductions(int(day["id"]))
        extra = sum(int(x["minutes"]) for x in day["deductions"])
        day["extra_deduct_minutes"] = extra
        return day

    def list_attendance_deductions(self, day_id: int) -> list[dict[str, Any]]:
        """کسرهای روز. admin_locked یعنی کسر را مدیر گذاشته/تأیید کرده یا قدیمی است و کارمند حذفش نمی‌کند."""
        rows = self._conn.execute(
            """
            SELECT d.*, a.user_identity AS day_owner
            FROM attendance_deductions d
            JOIN attendance_days a ON a.id = d.day_id
            WHERE d.day_id = ? ORDER BY d.id ASC
            """,
            (int(day_id),),
        ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            owner = item.pop("day_owner", None)
            item["admin_locked"] = not self.same_person(item.get("created_by"), owner)
            out.append(item)
        return out

    def list_my_attendance(self, identity: str, *, limit: int = 21) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT * FROM attendance_days
            WHERE LOWER(user_identity) = ?
            ORDER BY work_date DESC
            LIMIT ?
            """,
            (self._user_identity_key(identity), max(1, min(90, int(limit)))),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["deductions"] = self.list_attendance_deductions(int(d["id"]))
            d["extra_deduct_minutes"] = sum(int(x["minutes"]) for x in d["deductions"])
            out.append(d)
        return out

    def list_attendance_for_date(self, work_date: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM attendance_days WHERE work_date = ? ORDER BY check_in_at ASC",
            (work_date,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["deductions"] = self.list_attendance_deductions(int(d["id"]))
            d["extra_deduct_minutes"] = sum(int(x["minutes"]) for x in d["deductions"])
            out.append(d)
        return out

    def _refresh_day_totals(self, day_id: int) -> None:
        from inotion.web.attendance import parse_iso  # noqa: PLC0415

        row = self._conn.execute("SELECT * FROM attendance_days WHERE id = ?", (int(day_id),)).fetchone()
        if not row:
            return
        extra = self._conn.execute(
            "SELECT COALESCE(SUM(minutes), 0) AS s FROM attendance_deductions WHERE day_id = ?",
            (int(day_id),),
        ).fetchone()["s"]
        late_m, penalty = 0, 0
        if row["check_in_at"]:
            late_m, penalty = self.late_penalty_for(
                str(row["user_identity"] or ""),
                str(row["work_date"] or ""),
                parse_iso(str(row["check_in_at"])),
            )
        self._conn.execute(
            """
            UPDATE attendance_days
            SET extra_deduct_minutes = ?, late_minutes = ?, late_penalty_minutes = ?, updated_at = ?
            WHERE id = ?
            """,
            (int(extra or 0), late_m, penalty, _utc_now_iso(), int(day_id)),
        )

    def ensure_attendance_day(self, identity: str, work_date: str) -> dict[str, Any]:
        ident = self._user_identity_key(identity)
        existing = self._attendance_row(ident, work_date)
        if existing:
            return existing
        now = _utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO attendance_days(
              user_identity, work_date, check_in_source, late_minutes, late_penalty_minutes,
              extra_deduct_minutes, created_at, updated_at
            ) VALUES (?, ?, 'live', 0, 0, 0, ?, ?)
            """,
            (ident, work_date, now, now),
        )
        self._conn.commit()
        return self._attendance_row(ident, work_date) or {}

    def punch_check_in(
        self,
        identity: str,
        *,
        at_iso: str,
        source: str,
        work_date: str,
    ) -> dict[str, Any]:
        ident = self._user_identity_key(identity)
        src = "manual" if source == "manual" else "live"
        from inotion.web.attendance import parse_iso, punch_date_error  # noqa: PLC0415

        when = parse_iso(at_iso)
        date_err = punch_date_error(work_date, "check_in", when)
        if date_err:
            raise ValueError(date_err)
        day = self._attendance_row(ident, work_date)
        if day and day.get("check_in_at"):
            raise ValueError("برای این روز قبلاً ورود ثبت شده")
        late_m, penalty = self.late_penalty_for(ident, work_date, when)
        now = _utc_now_iso()
        covering = self.approved_leaves_covering(ident, work_date)
        mode = "remote" if any(lv.get("leave_type") == "remote" for lv in covering) else "office"
        if day:
            self._conn.execute(
                """
                UPDATE attendance_days
                SET check_in_at=?, check_in_source=?, late_minutes=?, late_penalty_minutes=?,
                    work_mode=?, updated_at=?
                WHERE id=?
                """,
                (at_iso, src, late_m, penalty, mode, now, int(day["id"])),
            )
        else:
            self._conn.execute(
                """
                INSERT INTO attendance_days(
                  user_identity, work_date, check_in_at, check_out_at, check_in_source,
                  late_minutes, late_penalty_minutes, extra_deduct_minutes, work_mode,
                  created_at, updated_at
                ) VALUES (?, ?, ?, NULL, ?, ?, ?, 0, ?, ?, ?)
                """,
                (ident, work_date, at_iso, src, late_m, penalty, mode, now, now),
            )
        self._conn.commit()
        return self.get_attendance_day(ident, work_date) or {}

    def punch_check_out(
        self,
        identity: str,
        *,
        at_iso: str,
        source: str,
        work_date: str,
    ) -> dict[str, Any]:
        ident = self._user_identity_key(identity)
        src = "manual" if source == "manual" else "live"
        from inotion.web.attendance import parse_iso, punch_date_error  # noqa: PLC0415

        when = parse_iso(at_iso)
        date_err = punch_date_error(work_date, "check_out", when)
        if date_err:
            raise ValueError(date_err)
        day = self._attendance_row(ident, work_date)
        if not day or not day.get("check_in_at"):
            raise ValueError("اول باید ورود ثبت شود")
        if day.get("check_out_at"):
            raise ValueError("برای این روز قبلاً خروج ثبت شده")
        from inotion.web.attendance import clock_on_work_date  # noqa: PLC0415

        if clock_on_work_date(when, work_date, field="check_out") <= clock_on_work_date(
            str(day["check_in_at"]), work_date, field="check_in"
        ):
            raise ValueError("ساعت خروج باید بعد از ورود باشد")
        now = _utc_now_iso()
        self._conn.execute(
            """
            UPDATE attendance_days
            SET check_out_at=?, check_out_source=?, updated_at=?
            WHERE id=?
            """,
            (at_iso, src, now, int(day["id"])),
        )
        self._conn.commit()
        return self.get_attendance_day(ident, work_date) or {}

    def apply_punch_field(
        self,
        identity: str,
        work_date: str,
        *,
        field: str,
        at_iso: str,
        source: str = "manual",
    ) -> dict[str, Any]:
        ident = self._user_identity_key(identity)
        src = "manual" if source == "manual" else "live"
        from inotion.web.attendance import (  # noqa: PLC0415
            clock_on_work_date,
            parse_iso,
            punch_date_error,
        )

        when = parse_iso(at_iso)
        date_err = punch_date_error(work_date, field, when)
        if date_err:
            raise ValueError(date_err)
        day = self._attendance_row(ident, work_date)
        now = _utc_now_iso()
        if field == "check_in":
            if day and day.get("check_out_at") and clock_on_work_date(
                when, work_date, field="check_in"
            ) >= clock_on_work_date(str(day["check_out_at"]), work_date, field="check_out"):
                raise ValueError("ساعت ورود باید قبل از خروج باشد")
            late_m, penalty = self.late_penalty_for(ident, work_date, when)
            if day:
                self._conn.execute(
                    """
                    UPDATE attendance_days
                    SET check_in_at=?, check_in_source=?, late_minutes=?, late_penalty_minutes=?, updated_at=?
                    WHERE id=?
                    """,
                    (at_iso, src, late_m, penalty, now, int(day["id"])),
                )
            else:
                self._conn.execute(
                    """
                    INSERT INTO attendance_days(
                      user_identity, work_date, check_in_at, check_in_source,
                      late_minutes, late_penalty_minutes, extra_deduct_minutes, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (ident, work_date, at_iso, src, late_m, penalty, now, now),
                )
        elif field == "check_out":
            if not day or not day.get("check_in_at"):
                raise ValueError("اول باید ورود ثبت شود")
            if clock_on_work_date(when, work_date, field="check_out") <= clock_on_work_date(
                str(day["check_in_at"]), work_date, field="check_in"
            ):
                raise ValueError("ساعت خروج باید بعد از ورود باشد")
            self._conn.execute(
                """
                UPDATE attendance_days SET check_out_at=?, check_out_source=?, updated_at=? WHERE id=?
                """,
                (at_iso, src, now, int(day["id"])),
            )
        else:
            raise ValueError("فیلد نامعتبر است")
        self._conn.commit()
        return self.get_attendance_day(ident, work_date) or {}

    def create_attendance_correction(
        self,
        identity: str,
        *,
        work_date: str,
        field: str,
        proposed_at: str,
        reason: str | None,
    ) -> dict[str, Any]:
        ident = self._user_identity_key(identity)
        from inotion.web.attendance import parse_iso, punch_date_error  # noqa: PLC0415

        date_err = punch_date_error(work_date, field, parse_iso(proposed_at))
        if date_err:
            raise ValueError(date_err)
        day = self._attendance_row(ident, work_date)
        current = None
        if field == "check_in":
            current = (day or {}).get("check_in_at")
        elif field == "check_out":
            current = (day or {}).get("check_out_at")
        else:
            raise ValueError("فیلد نامعتبر است")
        now = _utc_now_iso()
        self._conn.execute(
            """
            UPDATE attendance_corrections
            SET status='rejected', updated_at=?
            WHERE LOWER(user_identity)=? AND work_date=? AND field=? AND status='pending'
            """,
            (now, ident, work_date, field),
        )
        cur = self._conn.execute(
            """
            INSERT INTO attendance_corrections(
              user_identity, work_date, field, proposed_at, current_at, reason, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (ident, work_date, field, proposed_at, current, (reason or "").strip() or None, now, now),
        )
        self._conn.commit()
        row = self._conn.execute(
            "SELECT * FROM attendance_corrections WHERE id=?", (cur.lastrowid,)
        ).fetchone()
        return dict(row) if row else {}

    def list_attendance_corrections(
        self,
        *,
        identity: str | None = None,
        status: str | None = None,
        limit: int = 80,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM attendance_corrections WHERE 1=1"
        args: list[Any] = []
        if identity:
            who, who_args = self._identity_filter(identity)
            sql += f" AND {who}"
            args.extend(who_args)
        if status:
            sql += " AND status=?"
            args.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(max(1, min(200, int(limit))))
        return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    def get_attendance_correction(self, corr_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM attendance_corrections WHERE id=?", (int(corr_id),)
        ).fetchone()
        return dict(row) if row else None

    def set_attendance_correction_status(
        self, corr_id: int, status: str, reviewer: str
    ) -> dict[str, Any] | None:
        """فقط درخواست در انتظار تأیید یا رد می‌شود؛ درخواست قدیمی/ردشده ساعت کهنه را اعمال نمی‌کند."""
        status = self._review_status(status)
        row = self.get_attendance_correction(corr_id)
        if not row:
            return None
        if str(row.get("status") or "") != "pending":
            raise ValueError("این درخواست اصلاح دیگر در انتظار نیست و قابل بررسی دوباره نیست")
        if status == "approved" and str(row["field"]) == "check_out":
            day = self._attendance_row(str(row["user_identity"]), str(row["work_date"])) or {}
            if not day.get("check_in_at") and self.pending_correction_for(
                str(row["user_identity"]), str(row["work_date"]), "check_in"
            ):
                raise ValueError("اول درخواست ورود همین روز را تأیید کنید، بعد خروج را")
        if status == "approved":
            self.apply_punch_field(
                str(row["user_identity"]),
                str(row["work_date"]),
                field=str(row["field"]),
                at_iso=str(row["proposed_at"]),
                source="manual",
            )
        self._conn.execute(
            """
            UPDATE attendance_corrections
            SET status=?, reviewer_identity=?, updated_at=?
            WHERE id=?
            """,
            (status, self._user_identity_key(reviewer), _utc_now_iso(), int(corr_id)),
        )
        self._conn.commit()
        return self.get_attendance_correction(corr_id)

    def admin_set_attendance(
        self,
        identity: str,
        work_date: str,
        *,
        check_in_at: str | None,
        check_out_at: str | None,
        note: str | None = None,
    ) -> dict[str, Any]:
        ident = self._user_identity_key(identity)
        from inotion.web.attendance import (  # noqa: PLC0415
            clock_on_work_date,
            normalize_work_date,
            parse_iso,
            punch_date_error,
        )

        # همه‌چیز قبل از ساختن ردیف خالی بررسی می‌شود.
        work_date = normalize_work_date(work_date)
        if check_in_at:
            err = punch_date_error(work_date, "check_in", parse_iso(check_in_at))
            if err:
                raise ValueError(err)
        if check_out_at:
            err = punch_date_error(work_date, "check_out", parse_iso(check_out_at))
            if err:
                raise ValueError(err)
        current = self._attendance_row(ident, work_date) or {}
        cin = check_in_at if check_in_at is not None else current.get("check_in_at")
        cout = check_out_at if check_out_at is not None else current.get("check_out_at")
        if cout and not cin:
            raise ValueError("اول باید ورود ثبت شود")
        if cin and cout and clock_on_work_date(str(cout), work_date, field="check_out") <= clock_on_work_date(
            str(cin), work_date, field="check_in"
        ):
            raise ValueError("ساعت خروج باید بعد از ورود باشد")
        day = self.ensure_attendance_day(ident, work_date)
        late_m, penalty = (0, 0)
        if cin:
            late_m, penalty = self.late_penalty_for(ident, work_date, parse_iso(cin))
        now = _utc_now_iso()
        self._conn.execute(
            """
            UPDATE attendance_days SET
              check_in_at = ?,
              check_out_at = ?,
              check_in_source = CASE WHEN ? IS NOT NULL THEN 'manual' ELSE check_in_source END,
              check_out_source = CASE WHEN ? IS NOT NULL THEN 'manual' ELSE check_out_source END,
              late_minutes = ?,
              late_penalty_minutes = ?,
              note = COALESCE(?, note),
              updated_at = ?
            WHERE id = ?
            """,
            (cin, cout, check_in_at, check_out_at, late_m, penalty, note, now, int(day["id"])),
        )
        self._conn.commit()
        return self.get_attendance_day(ident, work_date) or {}

    def add_attendance_deduction(
        self,
        identity: str,
        work_date: str,
        *,
        minutes: int,
        reason: str,
        source: str,
        created_by: str | None = None,
    ) -> dict[str, Any]:
        """created_by: ثبت‌کننده. خالی یعنی خود صاحب روز (مثل دستیار برای خود کاربر)."""
        ident = self._user_identity_key(identity)
        day = self._attendance_row(ident, work_date)
        if not day or not day.get("check_in_at"):
            raise ValueError("اول باید ورود ثبت شود")
        src = "manual" if source == "manual" else "live"
        author = self._user_identity_key(created_by or "") or self._user_identity_key(str(day["user_identity"]))
        self._conn.execute(
            """
            INSERT INTO attendance_deductions(day_id, minutes, reason, source, created_at, created_by)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (int(day["id"]), int(minutes), reason.strip(), src, _utc_now_iso(), author),
        )
        self._refresh_day_totals(int(day["id"]))
        self._conn.commit()
        return self.get_attendance_day(ident, work_date) or {}

    def add_attendance_overtime(
        self,
        identity: str,
        work_date: str,
        *,
        minutes: int,
        reason: str,
    ) -> dict[str, Any]:
        ident = self._user_identity_key(identity)
        day = self._attendance_row(ident, work_date)
        if not day or not day.get("check_in_at"):
            raise ValueError("اول باید ورود ثبت شود")
        extra = int(minutes)
        if extra < 1:
            raise ValueError("مدت افزایش نامعتبر است")
        now = _utc_now_iso()
        self._conn.execute(
            """
            UPDATE attendance_days
            SET overtime_minutes = COALESCE(overtime_minutes, 0) + ?,
                note = COALESCE(?, note),
                updated_at = ?
            WHERE id = ?
            """,
            (extra, (reason or "").strip() or None, now, int(day["id"])),
        )
        self._conn.commit()
        return self.get_attendance_day(ident, work_date) or {}

    def delete_attendance_deduction(self, identity: str, deduct_id: int, *, admin: bool) -> bool:
        """مدیر هر کسری را حذف می‌کند. کارمند فقط کسری را که خودش روی روز خودش گذاشته.

        کسر قدیمی (بدون created_by)، کسر ثبت‌شده توسط مدیر و کسر تأییدشده (ثبت ماهانه)
        قفل است و PermissionError می‌دهد. نبودن کسر یا روزِ شخص دیگر: False.
        """
        row = self._conn.execute(
            """
            SELECT d.id, d.day_id, d.created_by, a.user_identity
            FROM attendance_deductions d
            JOIN attendance_days a ON a.id = d.day_id
            WHERE d.id = ?
            """,
            (int(deduct_id),),
        ).fetchone()
        if not row:
            return False
        if not admin:
            if not self.same_person(identity, str(row["user_identity"])):
                return False
            if not self.same_person(row["created_by"], identity):
                raise PermissionError("این کسر را مدیر ثبت یا تأیید کرده و فقط مدیر می‌تواند آن را حذف کند")
        self._conn.execute("DELETE FROM attendance_deductions WHERE id = ?", (int(deduct_id),))
        self._refresh_day_totals(int(row["day_id"]))
        self._conn.commit()
        return True

    def pending_correction_for(
        self, identity: str, work_date: str, field: str
    ) -> dict[str, Any] | None:
        who, args = self._identity_filter(identity)
        row = self._conn.execute(
            f"""
            SELECT * FROM attendance_corrections
            WHERE {who} AND work_date=? AND field=? AND status='pending'
            ORDER BY id DESC LIMIT 1
            """,
            (*args, work_date, field),
        ).fetchone()
        return dict(row) if row else None

    def delete_pending_correction(self, corr_id: int, identity: str) -> bool:
        row = self.get_attendance_correction(corr_id)
        if not row or str(row.get("status")) != "pending":
            return False
        if not self.same_person(str(row["user_identity"]), identity):
            raise PermissionError("فقط ثبت‌کننده می‌تواند این درخواست را لغو کند")
        self._conn.execute("DELETE FROM attendance_corrections WHERE id=?", (int(corr_id),))
        self._conn.commit()
        return True

    def pending_hour_request_for(self, identity: str, work_date: str) -> dict[str, Any] | None:
        """درخواست «ثبت ماهانه» در انتظار برای آن روز (نه درخواست اضافه‌کار جداگانه)."""
        who, args = self._identity_filter(identity)
        row = self._conn.execute(
            f"""
            SELECT * FROM attendance_hour_requests
            WHERE {who} AND work_date=? AND status='pending' AND COALESCE(kind, 'set')='set'
            ORDER BY id DESC LIMIT 1
            """,
            (*args, work_date),
        ).fetchone()
        return dict(row) if row else None

    def list_hour_requests(
        self, *, identity: str | None = None, status: str | None = None, limit: int = 80
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM attendance_hour_requests WHERE 1=1"
        args: list[Any] = []
        if identity:
            who, who_args = self._identity_filter(identity)
            sql += f" AND {who}"
            args.extend(who_args)
        if status:
            sql += " AND status=?"
            args.append(status)
        sql += " ORDER BY work_date ASC, id DESC LIMIT ?"
        args.append(max(1, min(400, int(limit))))
        return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    def get_hour_request(self, req_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM attendance_hour_requests WHERE id=?", (int(req_id),)
        ).fetchone()
        return dict(row) if row else None

    def delete_pending_hour_request(self, req_id: int, identity: str) -> bool:
        row = self.get_hour_request(req_id)
        if not row or str(row.get("status")) != "pending":
            return False
        if not self.same_person(str(row["user_identity"]), identity):
            raise PermissionError("فقط ثبت‌کننده می‌تواند این درخواست را لغو کند")
        self._conn.execute("DELETE FROM attendance_hour_requests WHERE id=?", (int(req_id),))
        self._conn.commit()
        return True

    def upsert_pending_hour_request(
        self, identity: str, *, work_date: str, minutes: int, reason: str | None
    ) -> dict[str, Any]:
        """درخواست «ثبت ماهانه»: با تأیید، کسر/اضافهٔ آن روز را با همین عدد جایگزین می‌کند."""
        ident = self._user_identity_key(identity)
        now = _utc_now_iso()
        who, who_args = self._identity_filter(ident)
        self._conn.execute(
            f"""
            DELETE FROM attendance_hour_requests
            WHERE {who} AND work_date=? AND status='pending' AND COALESCE(kind, 'set')='set'
            """,
            (*who_args, work_date),
        )
        cur = self._conn.execute(
            """
            INSERT INTO attendance_hour_requests(
              user_identity, work_date, minutes, reason, status, kind, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'pending', 'set', ?, ?)
            """,
            (ident, work_date, int(minutes), (reason or "").strip() or None, now, now),
        )
        self._conn.commit()
        return self.get_hour_request(int(cur.lastrowid)) or {}

    def create_overtime_request(
        self, identity: str, *, work_date: str, minutes: int, reason: str | None
    ) -> dict[str, Any]:
        """درخواست افزایش ساعت کارمند برای خودش؛ با تأیید مدیر به اضافه‌کار آن روز افزوده می‌شود."""
        ident = self._user_identity_key(identity)
        extra = int(minutes)
        if extra < 1 or extra > 12 * 60:
            raise ValueError("مدت افزایش باید بین ۱ دقیقه و ۱۲ ساعت باشد")
        day = self._attendance_row(ident, work_date)
        if not day or not day.get("check_in_at"):
            raise ValueError("اول باید ورود ثبت شود")
        now = _utc_now_iso()
        cur = self._conn.execute(
            """
            INSERT INTO attendance_hour_requests(
              user_identity, work_date, minutes, reason, status, kind, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'pending', 'overtime', ?, ?)
            """,
            (ident, work_date, extra, (reason or "").strip() or None, now, now),
        )
        self._conn.commit()
        return self.get_hour_request(int(cur.lastrowid)) or {}

    def apply_signed_hours(
        self, identity: str, work_date: str, minutes: int, *, created_by: str | None = None
    ) -> dict[str, Any]:
        """کسر/اضافهٔ روز را با یک عدد علامت‌دار جایگزین می‌کند.

        created_by ثبت‌کنندهٔ کسر است؛ با تأیید مدیر شناسهٔ مدیر می‌آید تا کارمند نتواند حذفش کند.
        خالی یعنی خود صاحب روز.
        """
        day = self.ensure_attendance_day(identity, work_date)
        deduct = abs(int(minutes)) if int(minutes) < 0 else 0
        overtime = int(minutes) if int(minutes) > 0 else 0
        now = _utc_now_iso()
        author = self._user_identity_key(created_by or "") or self._user_identity_key(str(day["user_identity"]))
        self._conn.execute("DELETE FROM attendance_deductions WHERE day_id=?", (int(day["id"]),))
        if deduct:
            self._conn.execute(
                """
                INSERT INTO attendance_deductions(day_id, minutes, reason, source, created_at, created_by)
                VALUES (?, ?, ?, 'manual', ?, ?)
                """,
                (int(day["id"]), deduct, "ثبت ماهانه", now, author),
            )
        self._refresh_day_totals(int(day["id"]))
        self._conn.execute(
            "UPDATE attendance_days SET overtime_minutes=?, updated_at=? WHERE id=?",
            (overtime, now, int(day["id"])),
        )
        self._conn.commit()
        return self.get_attendance_day(identity, work_date) or {}

    def set_hour_request_status(self, req_id: int, status: str, reviewer: str) -> dict[str, Any] | None:
        status = self._review_status(status)
        row = self.get_hour_request(req_id)
        if not row:
            return None
        if str(row.get("status") or "") != "pending":
            raise ValueError("این درخواست ساعت دیگر در انتظار نیست و قابل بررسی دوباره نیست")
        if status == "approved":
            if str(row.get("kind") or "set") == "overtime":
                self.add_attendance_overtime(
                    str(row["user_identity"]),
                    str(row["work_date"]),
                    minutes=int(row["minutes"]),
                    reason=str(row.get("reason") or ""),
                )
            else:
                self.apply_signed_hours(
                    str(row["user_identity"]),
                    str(row["work_date"]),
                    int(row["minutes"]),
                    created_by=reviewer,
                )
        self._conn.execute(
            """
            UPDATE attendance_hour_requests
            SET status=?, reviewer_identity=?, updated_at=?
            WHERE id=?
            """,
            (status, self._user_identity_key(reviewer), _utc_now_iso(), int(req_id)),
        )
        self._conn.commit()
        return self.get_hour_request(req_id)

    def create_leave_request(
        self,
        identity: str,
        *,
        leave_type: str,
        start_date: str,
        end_date: str,
        start_time: str | None,
        end_time: str | None,
        minutes: int | None,
        reason: str | None,
        remote_days: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """تاریخ‌ها (شمسی یا میلادی) میلادی ذخیره می‌شوند و بازه/ساعت/هم‌پوشانی بررسی می‌شود."""
        from inotion.web.attendance import normalize_leave_request, normalize_remote_days  # noqa: PLC0415

        clean = normalize_leave_request(
            leave_type=leave_type,
            start_date=start_date,
            end_date=end_date,
            start_time=start_time,
            end_time=end_time,
            minutes=minutes,
        )
        start_date, end_date = clean["start_date"], clean["end_date"]
        start_time, end_time, minutes = clean["start_time"], clean["end_time"], clean["minutes"]
        if leave_type == "remote":
            if not remote_days:
                raise ValueError("برای هر روز دورکاری ساعت را وارد کنید")
            remote_days = normalize_remote_days(start_date, end_date, remote_days)
            task_ids = [int(tid) for day in remote_days for tid in (day.get("task_ids") or [])]
            self._assert_dashboard_tasks(identity, task_ids)
        self._assert_no_leave_overlap(
            identity,
            {
                "leave_type": leave_type,
                "start_date": start_date,
                "end_date": end_date,
                "start_time": start_time,
                "end_time": end_time,
            },
        )
        now = _utc_now_iso()
        try:
            cur = self._conn.execute(
                """
                INSERT INTO leave_requests(
                  user_identity, leave_type, start_date, end_date, start_time, end_time,
                  minutes, reason, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    self._user_identity_key(identity),
                    leave_type,
                    start_date,
                    end_date,
                    start_time,
                    end_time,
                    minutes,
                    (reason or "").strip() or None,
                    now,
                    now,
                ),
            )
            leave_id = int(cur.lastrowid)
            if leave_type == "remote" and remote_days:
                self._write_remote_plan(leave_id, remote_days)
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        row = self._conn.execute("SELECT * FROM leave_requests WHERE id = ?", (leave_id,)).fetchone()
        out = dict(row) if row else {}
        if out:
            self._attach_remote_days([out])
        return out

    def _assert_no_leave_overlap(self, identity: str, new: dict[str, Any]) -> None:
        """مرخصی/دورکاری در انتظار یا تأییدشدهٔ هم‌پوشان رد می‌شود.

        مجاز: مرخصی ساعتی داخل بازهٔ دورکاری، و دو مرخصی ساعتی هم‌روز با ساعت‌های جدا.
        """
        from inotion.web.attendance import clock_ranges_overlap  # noqa: PLC0415

        who, args = self._identity_filter(identity)
        rows = self._conn.execute(
            f"""
            SELECT * FROM leave_requests
            WHERE {who} AND status IN ('pending', 'approved')
              AND start_date <= ? AND end_date >= ?
            """,
            (*args, new["end_date"], new["start_date"]),
        ).fetchall()
        kind = str(new["leave_type"])
        for row in rows:
            old = dict(row)
            other = str(old.get("leave_type") or "")
            if {kind, other} == {"hourly", "remote"}:
                continue
            if kind == "hourly" and other == "hourly" and not clock_ranges_overlap(new, old):
                continue
            state = "تأییدشده" if old.get("status") == "approved" else "در انتظار"
            raise ValueError(
                f"برای این بازه از قبل درخواست {state} ثبت شده است "
                f"({old.get('start_date')} تا {old.get('end_date')}). اول آن را لغو یا ویرایش کنید."
            )

    def list_leave_requests(
        self,
        *,
        identity: str | None = None,
        status: str | None = None,
        limit: int = 80,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM leave_requests WHERE 1=1"
        args: list[Any] = []
        if identity:
            who, who_args = self._identity_filter(identity)
            sql += f" AND {who}"
            args.extend(who_args)
        if status:
            sql += " AND status = ?"
            args.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(max(1, min(200, int(limit))))
        rows = [dict(r) for r in self._conn.execute(sql, args).fetchall()]
        self._attach_remote_days(rows)
        return rows

    def set_leave_status(self, leave_id: int, status: str, reviewer: str) -> dict[str, Any] | None:
        status = self._review_status(status)
        current = self._conn.execute(
            "SELECT status FROM leave_requests WHERE id = ?", (int(leave_id),)
        ).fetchone()
        if not current:
            return None
        if str(current["status"] or "") != "pending":
            raise ValueError("این درخواست مرخصی دیگر در انتظار نیست و قابل بررسی دوباره نیست")
        cur = self._conn.execute(
            """
            UPDATE leave_requests
            SET status = ?, reviewer_identity = ?, updated_at = ?
            WHERE id = ? AND status = 'pending'
            """,
            (status, self._user_identity_key(reviewer), _utc_now_iso(), int(leave_id)),
        )
        self._conn.commit()
        if not cur.rowcount:
            return None
        row = self._conn.execute("SELECT * FROM leave_requests WHERE id = ?", (int(leave_id),)).fetchone()
        out = dict(row) if row else None
        if out:
            self._attach_remote_days([out])
        return out

    def cancel_own_leave_request(self, leave_id: int, identity: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM leave_requests WHERE id = ?", (int(leave_id),)
        ).fetchone()
        if not row:
            return None
        data = dict(row)
        if not self.same_person(str(data["user_identity"]), identity):
            raise PermissionError("فقط ثبت‌کننده می‌تواند این درخواست را لغو کند")
        if str(data.get("status") or "") != "pending":
            raise ValueError("فقط درخواست در انتظار قابل لغو است")
        self._attach_remote_days([data])
        self._conn.execute("DELETE FROM leave_remote_tasks WHERE leave_id = ?", (int(leave_id),))
        self._conn.execute("DELETE FROM leave_remote_days WHERE leave_id = ?", (int(leave_id),))
        self._conn.execute("DELETE FROM leave_requests WHERE id = ?", (int(leave_id),))
        self._conn.commit()
        return data

    def cancel_own_attendance_correction(self, corr_id: int, identity: str) -> dict[str, Any] | None:
        row = self.get_attendance_correction(corr_id)
        if not row:
            return None
        if not self.same_person(str(row["user_identity"]), identity):
            raise PermissionError("فقط ثبت‌کننده می‌تواند این درخواست را لغو کند")
        if str(row.get("status") or "") != "pending":
            raise ValueError("فقط درخواست در انتظار قابل لغو است")
        self._conn.execute("DELETE FROM attendance_corrections WHERE id = ?", (int(corr_id),))
        self._conn.commit()
        return row

    def _accessible_board_sql(self, aliases: list[str]) -> tuple[str, list[str]]:
        marks = ",".join("?" * len(aliases))
        sql = (
            f"SELECT id FROM boards WHERE LOWER(owner_email) IN ({marks}) "
            f"UNION SELECT board_id FROM board_members WHERE LOWER(user_email) IN ({marks})"
        )
        return sql, [*aliases, *aliases]

    def list_dashboard_tasks(self, identity: str, *, limit: int = 400) -> list[dict[str, Any]]:
        """تسک‌های ریشه روی بردهایی که همین کاربر می‌بیند."""
        aliases = self._identity_aliases(identity)
        if not aliases:
            return []
        board_sql, board_args = self._accessible_board_sql(aliases)
        rows = self._conn.execute(
            f"""
            SELECT t.id, t.title, t.status, t.board_id, b.title AS board_title
            FROM tasks t
            JOIN boards b ON b.id = t.board_id
            WHERE t.parent_id IS NULL
              AND t.board_id IN ({board_sql})
            ORDER BY
              CASE t.status WHEN 'doing' THEN 0 WHEN 'todo' THEN 1 ELSE 2 END,
              t.position ASC, t.id ASC
            LIMIT ?
            """,
            (*board_args, max(1, min(500, int(limit)))),
        ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "title": r["title"] or "",
                "status": r["status"] or "todo",
                "board_id": int(r["board_id"]) if r["board_id"] is not None else None,
                "board_title": r["board_title"] or "",
            }
            for r in rows
        ]

    def _assert_dashboard_tasks(self, identity: str, task_ids: list[int]) -> None:
        ids = sorted({int(item) for item in task_ids})
        if not ids:
            return
        aliases = self._identity_aliases(identity)
        if not aliases:
            raise ValueError("فقط تسک‌های داشبورد خودتان را می‌توانید به دورکاری وصل کنید")
        board_sql, board_args = self._accessible_board_sql(aliases)
        marks = ",".join("?" * len(ids))
        row = self._conn.execute(
            f"""
            SELECT COUNT(*) AS c
            FROM tasks t
            WHERE t.parent_id IS NULL
              AND t.id IN ({marks})
              AND t.board_id IN ({board_sql})
            """,
            (*ids, *board_args),
        ).fetchone()
        if int(row["c"]) != len(ids):
            raise ValueError("فقط تسک‌های داشبورد خودتان را می‌توانید به دورکاری وصل کنید")

    def _write_remote_plan(self, leave_id: int, days: list[dict[str, Any]]) -> None:
        for day in days:
            self._conn.execute(
                """
                INSERT INTO leave_remote_days(leave_id, work_date, minutes)
                VALUES (?, ?, ?)
                """,
                (int(leave_id), str(day["date"]), int(day["minutes"])),
            )
            for task_id in day.get("task_ids") or []:
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO leave_remote_tasks(leave_id, work_date, task_id)
                    VALUES (?, ?, ?)
                    """,
                    (int(leave_id), str(day["date"]), int(task_id)),
                )

    def _attach_remote_days(self, rows: list[dict[str, Any]]) -> None:
        ids = [int(r["id"]) for r in rows if str(r.get("leave_type") or "") == "remote" and r.get("id")]
        plans: dict[int, list[dict[str, Any]]] = {item: [] for item in ids}
        tasks_by: dict[tuple[int, str], list[dict[str, Any]]] = {}
        if ids:
            marks = ",".join("?" * len(ids))
            for task in self._conn.execute(
                f"""
                SELECT rt.leave_id, rt.work_date, rt.task_id, t.title, t.status
                FROM leave_remote_tasks rt
                LEFT JOIN tasks t ON t.id = rt.task_id
                WHERE rt.leave_id IN ({marks})
                ORDER BY rt.work_date, rt.task_id
                """,
                ids,
            ).fetchall():
                key = (int(task["leave_id"]), str(task["work_date"]))
                tasks_by.setdefault(key, []).append(
                    {
                        "id": int(task["task_id"]),
                        "title": task["title"] or "تسک حذف‌شده",
                        "status": task["status"],
                    }
                )
            for day in self._conn.execute(
                f"""
                SELECT leave_id, work_date, minutes
                FROM leave_remote_days
                WHERE leave_id IN ({marks})
                ORDER BY work_date
                """,
                ids,
            ).fetchall():
                leave_id = int(day["leave_id"])
                date = str(day["work_date"])
                plans.setdefault(leave_id, []).append(
                    {
                        "date": date,
                        "minutes": int(day["minutes"]),
                        "tasks": tasks_by.get((leave_id, date), []),
                    }
                )
        for row in rows:
            if str(row.get("leave_type") or "") == "remote":
                row["remote_days"] = plans.get(int(row["id"]), []) if row.get("id") else []

    def remote_for_task(self, task_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT d.work_date, d.minutes, l.id AS leave_id, l.status
            FROM leave_remote_tasks rt
            JOIN leave_remote_days d
              ON d.leave_id = rt.leave_id AND d.work_date = rt.work_date
            JOIN leave_requests l ON l.id = rt.leave_id
            WHERE rt.task_id = ? AND l.status IN ('pending', 'approved')
            ORDER BY d.work_date, l.id
            """,
            (int(task_id),),
        ).fetchall()
        return [
            {
                "leave_id": int(row["leave_id"]),
                "date": str(row["work_date"]),
                "minutes": int(row["minutes"]),
                "status": str(row["status"]),
            }
            for row in rows
        ]

    _LEAVE_PRIORITY = {"daily": 0, "sick": 0, "remote": 1, "hourly": 2}

    def approved_leaves_covering(self, identity: str, work_date: str) -> list[dict[str, Any]]:
        """همهٔ مرخصی/دورکاری‌های تأییدشدهٔ آن روز؛ روزانه/استعلاجی، بعد دورکاری، بعد ساعتی."""
        who, args = self._identity_filter(identity)
        rows = self._conn.execute(
            f"""
            SELECT * FROM leave_requests
            WHERE {who}
              AND status = 'approved'
              AND start_date <= ?
              AND end_date >= ?
            ORDER BY id DESC
            """,
            (*args, work_date, work_date),
        ).fetchall()
        out = [dict(r) for r in rows]
        out.sort(key=lambda lv: self._LEAVE_PRIORITY.get(str(lv.get("leave_type") or ""), 3))
        return out

    def approved_leave_covering(self, identity: str, work_date: str) -> dict[str, Any] | None:
        """مهم‌ترین مرخصی تأییدشدهٔ آن روز. برای همه از approved_leaves_covering استفاده کنید."""
        rows = self.approved_leaves_covering(identity, work_date)
        return rows[0] if rows else None

    def approved_leaves_on_date(self, work_date: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT * FROM leave_requests
            WHERE status = 'approved' AND start_date <= ? AND end_date >= ?
            """,
            (work_date, work_date),
        ).fetchall()
        return [dict(r) for r in rows]

    def list_attendance_range(
        self, identity: str | None, start: str, end: str
    ) -> list[dict[str, Any]]:
        if identity:
            rows = self._conn.execute(
                """
                SELECT * FROM attendance_days
                WHERE LOWER(user_identity) = ? AND work_date >= ? AND work_date <= ?
                ORDER BY work_date ASC
                """,
                (self._user_identity_key(identity), start, end),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT * FROM attendance_days
                WHERE work_date >= ? AND work_date <= ?
                ORDER BY user_identity, work_date
                """,
                (start, end),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["deductions"] = self.list_attendance_deductions(int(d["id"]))
            d["extra_deduct_minutes"] = sum(int(x["minutes"]) for x in d["deductions"])
            out.append(d)
        return out

    # ── Export helpers ────────────────────────────────────────────────────────

    def export_json(self, rows: list[dict[str, Any]]) -> str:
        return json.dumps(rows, ensure_ascii=False, indent=2)

    def export_csv(self, rows: list[dict[str, Any]]) -> str:
        if not rows:
            return ""
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
        return buf.getvalue()
