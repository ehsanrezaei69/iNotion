from __future__ import annotations

import csv
import io
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from inotion.db import connect, init_schema
from inotion.paths import db_path


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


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
        init_schema(self._conn)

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

    def _owner_where_t(self) -> tuple[str, list[Any]]:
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
        if self._owner:
            parts.append(f"{alias}.owner_email = ?")
            params.append(self._owner)
        if self._board_id is not None:
            parts.append(f"{alias}.board_id = ?")
            params.append(self._board_id)
        if not parts:
            return "", []
        return " AND " + " AND ".join(parts), params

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
            return row is not None
        return self.board_exists(bid)

    def _default_board_id(self) -> int:
        owner = self._owner_insert_value()
        row = self._conn.execute(
            """
            SELECT id FROM boards
            WHERE owner_email = ?
            ORDER BY position ASC, id ASC
            LIMIT 1
            """,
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
            """
            SELECT COALESCE(MAX(position), -1) AS m
            FROM tasks
            WHERE status = ? AND board_id = ?
            """,
            (status, board_id),
        ).fetchone()
        return int(row["m"]) + 1 if row else 0

    def _ensure_tag(self, cur: sqlite3.Cursor, name: str) -> int:
        name = name.strip()
        if not name:
            raise ValueError("Tag name cannot be empty")
        cur.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", (name,))
        row = cur.execute("SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
        assert row is not None
        return int(row["id"])

    def list_kanban_boards(self) -> list[dict[str, Any]]:
        owner = self._owner_insert_value()
        if self._owner:
            rows = self._conn.execute(
                """
                SELECT b.id, b.title, b.position, b.created_at, b.updated_at,
                  (SELECT COUNT(*) FROM tasks t WHERE t.board_id = b.id) AS task_count
                FROM boards b
                WHERE b.owner_email = ?
                ORDER BY b.position ASC, b.id ASC
                """,
                (owner,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT b.id, b.title, b.position, b.created_at, b.updated_at,
                  (SELECT COUNT(*) FROM tasks t WHERE t.board_id = b.id) AS task_count
                FROM boards b
                ORDER BY b.owner_email COLLATE NOCASE, b.position ASC, b.id ASC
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
            """
            INSERT INTO boards(owner_email, title, position, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (owner, title.strip(), pos, now, now),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def delete_kanban_board(self, board_id: int) -> bool:
        bid = int(board_id)
        if not self.board_owned(bid):
            return False
        row = self._conn.execute(
            "SELECT owner_email FROM boards WHERE id = ?", (bid,)
        ).fetchone()
        if not row:
            return False
        owner_key = str(row["owner_email"] or "")
        cnt = self._conn.execute(
            "SELECT COUNT(*) AS c FROM boards WHERE owner_email = ?", (owner_key,)
        ).fetchone()
        if int(cnt["c"]) <= 1:
            raise ValueError("cannot delete the last board")
        self._conn.execute("DELETE FROM tasks WHERE board_id = ?", (bid,))
        self._conn.execute("DELETE FROM boards WHERE id = ?", (bid,))
        self._conn.commit()
        return True

    def add_task(
        self,
        title: str,
        *,
        body: str | None = None,
        due_at: str | None = None,
        tags: Iterable[str] | None = None,
        status: str = "todo",
        board_id: int | None = None,
    ) -> int:
        now = _utc_now_iso()
        bid = self._resolve_board_for_insert(board_id)
        pos = self._next_position(status, bid)
        owner = self._owner_insert_value()
        cur = self._conn.cursor()
        cur.execute(
            """
            INSERT INTO tasks(title, body, status, due_at, position, owner_email, board_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (title, body, status, due_at, pos, owner, bid, now, now),
        )
        tid = int(cur.lastrowid)
        for t in tags or []:
            gid = self._ensure_tag(cur, t)
            cur.execute(
                "INSERT OR IGNORE INTO task_tags(task_id, tag_id) VALUES (?, ?)",
                (tid, gid),
            )
        self._conn.commit()
        return tid

    def get_task(self, task_id: int) -> dict[str, Any] | None:
        ow, op = self._owner_where_t()
        bw, bp = self._board_where_t()
        row = self._conn.execute(
            f"""
            SELECT t.*, GROUP_CONCAT(g.name, ', ') AS tags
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
    ) -> list[dict[str, Any]]:
        where: list[str] = ["1 = 1"]
        params: list[Any] = []
        ow, op = self._owner_where_t()
        if ow:
            where.append("t.owner_email = ?")
            params.append(op[0])
        bw, bp = self._board_where_t()
        if bw:
            where.append("t.board_id = ?")
            params.append(bp[0])

        if status:
            where.append("t.status = ?")
            params.append(status)

        if q:
            where.append("(t.title LIKE ? OR IFNULL(t.body,'') LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like])

        for name in tag_names or []:
            where.append(
                """
                EXISTS (
                  SELECT 1 FROM task_tags tt2
                  JOIN tags g2 ON g2.id = tt2.tag_id
                  WHERE tt2.task_id = t.id AND g2.name = ? COLLATE NOCASE
                )
                """
            )
            params.append(name.strip())

        sql = f"""
            SELECT t.*, GROUP_CONCAT(g.name, ', ') AS tags
            FROM tasks t
            LEFT JOIN task_tags tt ON tt.task_id = t.id
            LEFT JOIN tags g ON g.id = tt.tag_id
            WHERE {' AND '.join(where)}
            GROUP BY t.id
            ORDER BY CASE t.status WHEN 'todo' THEN 0 WHEN 'doing' THEN 1 ELSE 2 END,
                     t.position ASC,
                     t.id ASC
        """

        rows = self._conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def apply_board(self, board: dict[str, list[int]]) -> None:
        allowed = {"todo", "doing", "done"}
        flat: list[tuple[str, int, int]] = []
        for st, ids in board.items():
            if st not in allowed:
                raise ValueError(f"invalid column: {st}")
            for pos, tid in enumerate(ids):
                flat.append((st, int(tid), pos))
        seen: set[int] = set()
        for st, tid, _pos in flat:
            if tid in seen:
                raise ValueError("duplicate task id in board payload")
            seen.add(tid)
        bid = self._effective_board_for_apply()
        all_ids = {
            int(r["id"])
            for r in self._conn.execute("SELECT id FROM tasks WHERE board_id = ?", (bid,)).fetchall()
        }
        if seen != all_ids:
            raise ValueError("board must list every task id exactly once")
        now = _utc_now_iso()
        cur = self._conn.cursor()
        for st, tid, pos in flat:
            cur.execute(
                """
                UPDATE tasks SET status = ?, position = ?, updated_at = ?
                WHERE id = ? AND board_id = ?
                """,
                (st, pos, now, tid, bid),
            )
            if cur.rowcount != 1:
                raise ValueError(f"task {tid} missing")
        self._conn.commit()

    def set_task_tags(self, task_id: int, tag_names: list[str]) -> None:
        if not self.get_task(task_id):
            return
        cur = self._conn.cursor()
        cur.execute("DELETE FROM task_tags WHERE task_id = ?", (task_id,))
        for raw in tag_names:
            gid = self._ensure_tag(cur, raw.strip())
            if raw.strip():
                cur.execute(
                    "INSERT OR IGNORE INTO task_tags(task_id, tag_id) VALUES (?, ?)",
                    (task_id, gid),
                )
        self._conn.commit()

    def update_task(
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
    ) -> bool:
        fields: list[str] = []
        params: list[Any] = []
        if title is not None:
            fields.append("title = ?")
            params.append(title)
        if body is not None:
            fields.append("body = ?")
            params.append(body)
        status_changed = False
        if status is not None:
            tw, tp = self._task_where_sql("tasks")
            row_st = self._conn.execute(
                f"SELECT status, board_id FROM tasks WHERE id = ?{tw}",
                (task_id, *tp),
            ).fetchone()
            cur_st = row_st["status"] if row_st else None
            status_changed = cur_st is not None and cur_st != status
            fields.append("status = ?")
            params.append(status)
        if clear_due:
            fields.append("due_at = NULL")
        elif due_at is not None:
            fields.append("due_at = ?")
            params.append(due_at)
        if position is not None:
            fields.append("position = ?")
            params.append(position)
        elif status is not None and status_changed:
            bid_for_pos = self._board_id
            if bid_for_pos is None and status is not None:
                tw, tp = self._task_where_sql("tasks")
                rbd = self._conn.execute(
                    f"SELECT board_id FROM tasks WHERE id = ?{tw}",
                    (task_id, *tp),
                ).fetchone()
                bid_for_pos = int(rbd["board_id"]) if rbd and rbd["board_id"] is not None else self._default_board_id()
            else:
                bid_for_pos = bid_for_pos or self._default_board_id()
            fields.append("position = ?")
            params.append(self._next_position(str(status), int(bid_for_pos)))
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
            f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?{tw}",
            (*params, *tp),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_task(self, task_id: int) -> bool:
        tw, tp = self._task_where_sql("tasks")
        cur = self._conn.execute(f"DELETE FROM tasks WHERE id = ?{tw}", (task_id, *tp))
        self._conn.commit()
        return cur.rowcount > 0

    def add_tags(self, task_id: int, names: Iterable[str]) -> None:
        if not self.get_task(task_id):
            return
        cur = self._conn.cursor()
        for raw in names:
            gid = self._ensure_tag(cur, raw)
            cur.execute(
                "INSERT OR IGNORE INTO task_tags(task_id, tag_id) VALUES (?, ?)",
                (task_id, gid),
            )
        self._conn.commit()

    def remove_tag(self, task_id: int, tag_name: str) -> bool:
        if not self.get_task(task_id):
            return False
        row = self._conn.execute(
            "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (tag_name.strip(),)
        ).fetchone()
        if not row:
            return False
        gid = int(row["id"])
        cur = self._conn.execute(
            "DELETE FROM task_tags WHERE task_id = ? AND tag_id = ?",
            (task_id, gid),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def list_tags(self) -> list[dict[str, Any]]:
        if self._owner and self._board_id is not None:
            rows = self._conn.execute(
                """
                SELECT g.name AS name,
                  (SELECT COUNT(*) FROM task_tags tt2
                   JOIN tasks t2 ON t2.id = tt2.task_id
                   WHERE tt2.tag_id = g.id AND t2.owner_email = ? AND t2.board_id = ?) AS task_count
                FROM tags g
                ORDER BY g.name COLLATE NOCASE
                """,
                (self._owner, self._board_id),
            ).fetchall()
        elif self._owner:
            rows = self._conn.execute(
                """
                SELECT g.name AS name,
                  (SELECT COUNT(*) FROM task_tags tt2
                   JOIN tasks t2 ON t2.id = tt2.task_id
                   WHERE tt2.tag_id = g.id AND t2.owner_email = ?) AS task_count
                FROM tags g
                ORDER BY g.name COLLATE NOCASE
                """,
                (self._owner,),
            ).fetchall()
        else:
            bw = ""
            bp: list[Any] = []
            if self._board_id is not None:
                bw = " AND t2.board_id = ?"
                bp = [self._board_id]
            rows = self._conn.execute(
                f"""
                SELECT g.name AS name,
                  (SELECT COUNT(*) FROM task_tags tt2
                   JOIN tasks t2 ON t2.id = tt2.task_id
                   WHERE tt2.tag_id = g.id{bw}) AS task_count
                FROM tags g
                ORDER BY g.name COLLATE NOCASE
                """,
                tuple(bp),
            ).fetchall()
        return [dict(r) for r in rows]

    def export_json(self, rows: list[dict[str, Any]]) -> str:
        return json.dumps(rows, ensure_ascii=False, indent=2)

    def export_csv(self, rows: list[dict[str, Any]]) -> str:
        if not rows:
            return ""
        buf = io.StringIO()
        fieldnames = list(rows[0].keys())
        w = csv.DictWriter(buf, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
        return buf.getvalue()

    # --- Users (Google login + per-user Calendar token) ---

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
        row = self._conn.execute("SELECT id, calendar_credentials_json FROM users WHERE email = ?", (email_l,)).fetchone()
        if row is None:
            cal = calendar_credentials_json
            self._conn.execute(
                """
                INSERT INTO users(google_sub, email, name, picture, calendar_credentials_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (google_sub, email_l, name, picture, cal, now, now),
            )
        else:
            cal = calendar_credentials_json
            if cal is None:
                cal = row["calendar_credentials_json"]
            self._conn.execute(
                """
                UPDATE users SET google_sub = ?, name = ?, picture = ?, calendar_credentials_json = ?, updated_at = ?
                WHERE email = ?
                """,
                (google_sub, name, picture, cal, now, email_l),
            )
        self._conn.commit()

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM users WHERE email = ?", (email.strip().lower(),)
        ).fetchone()
        return dict(row) if row else None

    def get_calendar_credentials_json(self, email: str) -> str | None:
        row = self._conn.execute(
            "SELECT calendar_credentials_json FROM users WHERE email = ?",
            (email.strip().lower(),),
        ).fetchone()
        if not row or not row["calendar_credentials_json"]:
            return None
        return str(row["calendar_credentials_json"])

    def upsert_user_phone(self, phone: str) -> None:
        """SMS login: store normalized phone in ``users.email``; ``google_sub`` = ``sms:<phone>``."""
        now = _utc_now_iso()
        p = phone.strip()
        sub = f"sms:{p}"
        row = self._conn.execute("SELECT id FROM users WHERE email = ?", (p,)).fetchone()
        if row is None:
            self._conn.execute(
                """
                INSERT INTO users(google_sub, email, name, picture, calendar_credentials_json, created_at, updated_at)
                VALUES (?, ?, NULL, NULL, NULL, ?, ?)
                """,
                (sub, p, now, now),
            )
        else:
            self._conn.execute(
                "UPDATE users SET google_sub = ?, updated_at = ? WHERE email = ?",
                (sub, now, p),
            )
        self._conn.commit()

    def replace_otp_challenge(self, phone: str, code_hash: str, expires_at: str) -> None:
        now = _utc_now_iso()
        self._conn.execute("DELETE FROM otp_challenges WHERE phone = ?", (phone,))
        self._conn.execute(
            """
            INSERT INTO otp_challenges(phone, code_hash, expires_at, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (phone, code_hash, expires_at, now),
        )
        self._conn.commit()

    def get_otp_challenge(self, phone: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM otp_challenges WHERE phone = ? ORDER BY id DESC LIMIT 1",
            (phone,),
        ).fetchone()
        return dict(row) if row else None

    def delete_otp_challenge(self, phone: str) -> None:
        self._conn.execute("DELETE FROM otp_challenges WHERE phone = ?", (phone,))
        self._conn.commit()
