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
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or db_path()
        self._conn = connect(self._path)
        init_schema(self._conn)

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn

    def close(self) -> None:
        self._conn.close()

    def _next_position(self, status: str) -> int:
        row = self._conn.execute(
            "SELECT COALESCE(MAX(position), -1) AS m FROM tasks WHERE status = ?",
            (status,),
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

    def add_task(
        self,
        title: str,
        *,
        body: str | None = None,
        due_at: str | None = None,
        tags: Iterable[str] | None = None,
        status: str = "todo",
    ) -> int:
        now = _utc_now_iso()
        pos = self._next_position(status)
        cur = self._conn.cursor()
        cur.execute(
            """
            INSERT INTO tasks(title, body, status, due_at, position, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (title, body, status, due_at, pos, now, now),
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
        row = self._conn.execute(
            """
            SELECT t.*, GROUP_CONCAT(g.name, ', ') AS tags
            FROM tasks t
            LEFT JOIN task_tags tt ON tt.task_id = t.id
            LEFT JOIN tags g ON g.id = tt.tag_id
            WHERE t.id = ?
            GROUP BY t.id
            """,
            (task_id,),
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
        all_ids = {int(r["id"]) for r in self._conn.execute("SELECT id FROM tasks").fetchall()}
        if seen != all_ids:
            raise ValueError("board must list every task id exactly once")
        now = _utc_now_iso()
        cur = self._conn.cursor()
        for st, tid, pos in flat:
            cur.execute(
                "UPDATE tasks SET status = ?, position = ?, updated_at = ? WHERE id = ?",
                (st, pos, now, tid),
            )
            if cur.rowcount != 1:
                raise ValueError(f"task {tid} missing")
        self._conn.commit()

    def set_task_tags(self, task_id: int, tag_names: list[str]) -> None:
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
            row_st = self._conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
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
            fields.append("position = ?")
            params.append(self._next_position(status))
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
        cur = self._conn.execute(
            f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?",
            params,
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_task(self, task_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def add_tags(self, task_id: int, names: Iterable[str]) -> None:
        cur = self._conn.cursor()
        for raw in names:
            gid = self._ensure_tag(cur, raw)
            cur.execute(
                "INSERT OR IGNORE INTO task_tags(task_id, tag_id) VALUES (?, ?)",
                (task_id, gid),
            )
        self._conn.commit()

    def remove_tag(self, task_id: int, tag_name: str) -> bool:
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
        rows = self._conn.execute(
            """
            SELECT g.name AS name, COUNT(tt.task_id) AS task_count
            FROM tags g
            LEFT JOIN task_tags tt ON tt.tag_id = g.id
            GROUP BY g.id
            ORDER BY g.name COLLATE NOCASE
            """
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
