from __future__ import annotations

import mimetypes
import os
import traceback
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from inotion.paths import data_dir, default_timezone
from inotion.repository import Repository
from inotion.util_dt import parse_local_datetime
from inotion.web import attendance as att, auth_routes, settings_web
from inotion.web.agent_runner import stream_agent
from inotion.web.voice_transcribe import transcribe_audio

mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")

STATIC_DIR = Path(__file__).resolve().parent / "static"
ATTACHMENTS_DIR = data_dir() / "attachments"
ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)


# ── Pydantic models ───────────────────────────────────────────────────────────

class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1)
    body: str | None = None
    status: str = "todo"
    tags: list[str] = Field(default_factory=list)
    due_at: str | None = None
    priority: Literal["high", "medium", "low"] = "medium"
    parent_id: int | None = None
    assignee_email: str | None = None
    recurrence: Literal["daily", "weekly", "monthly"] | None = None


class TaskPatch(BaseModel):
    title: str | None = None
    body: str | None = None
    status: str | None = None
    due_at: str | None = None
    clear_due: bool = False
    tags: list[str] | None = None
    position: int | None = None
    priority: Literal["high", "medium", "low"] | None = None
    assignee_email: str | None = None
    recurrence: Literal["daily", "weekly", "monthly", "none"] | None = None


class BoardPayload(BaseModel):
    todo: list[int] = Field(default_factory=list)
    doing: list[int] = Field(default_factory=list)
    done: list[int] = Field(default_factory=list)
    columns: dict[str, list[int]] | None = None


class ColumnTitle(BaseModel):
    title: str = Field(..., min_length=1, max_length=40)


class ColumnOrderItem(BaseModel):
    key: str = Field(..., min_length=1, max_length=40)
    title: str = Field(..., min_length=1, max_length=40)
    color: str | None = None


class ColumnOrder(BaseModel):
    items: list[ColumnOrderItem] = Field(..., min_length=1, max_length=8)


class KanbanBoardCreate(BaseModel):
    title: str = Field(..., min_length=1)


class AgentStreamPayload(BaseModel):
    message: str = Field(..., min_length=1)
    board_id: int | None = None
    # When auth is off, client may send chosen provider; when auth is on, DB setting wins.
    ai_provider: Literal["openai", "deepseek"] | None = None


class UserSettingsOut(BaseModel):
    ai_provider: Literal["openai", "deepseek"]
    persist_available: bool
    theme: Literal["light", "dark"] | None = None
    accent: str | None = None
    density: Literal["comfortable", "compact"] | None = None
    bg: str | None = None


class UserSettingsPatch(BaseModel):
    ai_provider: Literal["openai", "deepseek"] | None = None
    theme: Literal["light", "dark"] | None = None
    accent: str | None = None
    density: Literal["comfortable", "compact"] | None = None
    bg: str | None = None


class BoardSharePayload(BaseModel):
    user: str = Field(..., min_length=3)
    role: Literal["viewer", "editor"] = "editor"


class UserSetNamePayload(BaseModel):
    user: str = Field(..., min_length=3)
    name: str = Field(..., min_length=1, max_length=120)


class CommentPayload(BaseModel):
    body: str = Field(..., min_length=1)


class ReminderPayload(BaseModel):
    remind_at: str = Field(..., description="ISO datetime e.g. 2026-04-25T09:00:00")


class TimeLogPayload(BaseModel):
    minutes_spent: int = Field(..., ge=1, le=24 * 60)
    note: str | None = None


# ── Dependency helpers ────────────────────────────────────────────────────────

def _session_owner(request: Request) -> str | None:
    if settings_web.auth_enabled():
        return auth_routes.session_owner_id(request)
    return None


def _settings_out(r: Repository) -> UserSettingsOut:
    p = r.get_ai_provider()
    if p not in ("openai", "deepseek"):
        p = "deepseek"
    prefs = r.get_ui_prefs()
    accent = prefs.get("accent")
    dens = prefs.get("density")
    theme = prefs.get("theme")
    return UserSettingsOut(
        ai_provider=p,  # type: ignore[arg-type]
        persist_available=bool(settings_web.auth_enabled()),
        theme=theme if theme in ("light", "dark") else None,
        accent=str(accent) if accent else None,
        density=dens if dens in ("comfortable", "compact") else None,
        bg=str(prefs["bg"]) if prefs.get("bg") else None,
    )


def _agent_is_admin(r: Repository, identity: str) -> bool:
    u = r.get_user_by_login(identity) or r.get_user_by_email(identity) or {}
    phone = u.get("phone") or (identity if str(identity).startswith("09") else None)
    return att.identity_is_admin(identity, phone, settings_web.attendance_admin_phones_raw())


def _resolve_agent_ai_provider(r: Repository, payload_ai: str | None) -> str:
    if settings_web.auth_enabled():
        return r.get_ai_provider()
    p = (payload_ai or "").strip().lower() if payload_ai else ""
    if p in ("openai", "deepseek"):
        return p
    return r.get_ai_provider()


def get_repo_dashboard(request: Request) -> Iterator[Repository]:
    if settings_web.auth_enabled():
        owner = _session_owner(request)
        if not owner:
            raise HTTPException(status_code=401, detail="login required")
        r = Repository(owner_email=owner)
    else:
        r = Repository()
    try:
        yield r
    finally:
        r.close()


def get_repo_board(board_id: int, request: Request) -> Iterator[Repository]:
    if settings_web.auth_enabled():
        owner = _session_owner(request)
        if not owner:
            raise HTTPException(status_code=401, detail="login required")
        probe = Repository(owner_email=owner)
        if not probe.board_owned(board_id):
            probe.close()
            raise HTTPException(status_code=404, detail="board not found")
        probe.close()
        r = Repository(owner_email=owner, board_id=board_id)
        if not r.board_exists(board_id):
            r.close()
            raise HTTPException(status_code=404, detail="board not found")
    else:
        r = Repository(board_id=board_id)
        if not r.board_exists(board_id):
            r.close()
            raise HTTPException(status_code=404, detail="board not found")
    try:
        yield r
    finally:
        r.close()


RepoDash = Annotated[Repository, Depends(get_repo_dashboard)]
RepoBoard = Annotated[Repository, Depends(get_repo_board)]


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if settings_web.auth_enabled():
        methods = settings_web.auth_methods()
        if "google" in methods:
            if not settings_web.google_redirect_uri():
                raise RuntimeError(
                    "INOTION_GOOGLE_REDIRECT_URI is required when INOTION_AUTH_METHOD=google"
                )
        if "sms" in methods:
            if not settings_web.pishgam_otp_url() or not settings_web.pishgam_token():
                raise RuntimeError(
                    "SMS auth requires INOTION_PISHGAM_OTP_URL and INOTION_PISHGAM_TOKEN"
                )
        if "email" in methods:
            if not os.environ.get("INOTION_SMTP_HOST", "").strip():
                raise RuntimeError("Email auth requires SMTP env vars")
    yield


# ── App factory ───────────────────────────────────────────────────────────────

def create_app() -> FastAPI:
    app = FastAPI(title="iNotion Web", version="0.8", lifespan=lifespan)

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings_web.session_secret(),
        session_cookie="inotion_session",
        max_age=365 * 24 * 3600,  # 1 year
        same_site="lax",
        https_only=settings_web.cookie_secure(),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=settings_web.cors_allow_regex(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def font_content_type(request: Request, call_next):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        path = request.url.path.lower()
        if path.endswith(".woff2"):
            response.headers["content-type"] = "font/woff2"
            response.headers.setdefault("access-control-allow-origin", "*")
        elif path.endswith(".woff"):
            response.headers["content-type"] = "font/woff"
        return response

    app.include_router(auth_routes.router)
    from inotion.web import attendance_routes

    app.include_router(attendance_routes.router)

    # ── Health ────────────────────────────────────────────────────────────────

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    # ── Boards ────────────────────────────────────────────────────────────────

    @app.get("/api/task-boards")
    def list_task_boards(r: RepoDash) -> list[dict[str, Any]]:
        if settings_web.auth_enabled() and r.owner_email and not r.list_kanban_boards():
            r.create_kanban_board("اصلی")
        return r.list_kanban_boards()

    @app.post("/api/task-boards")
    def create_task_board(payload: KanbanBoardCreate, r: RepoDash) -> dict[str, Any]:
        bid = r.create_kanban_board(payload.title.strip())
        for b in r.list_kanban_boards():
            if int(b["id"]) == bid:
                return dict(b)
        raise HTTPException(status_code=500, detail="created board not found")

    @app.delete("/api/task-boards/{board_id}")
    def delete_task_board(board_id: int, r: RepoDash) -> dict[str, bool]:
        try:
            if not r.delete_kanban_board(board_id):
                raise HTTPException(status_code=404, detail="board not found")
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True}

    @app.get("/api/task-boards/{board_id}/columns")
    def list_board_columns(board_id: int, r: RepoBoard) -> list[dict[str, Any]]:
        return r.list_board_columns(board_id)

    @app.post("/api/task-boards/{board_id}/columns")
    def add_board_column(board_id: int, payload: ColumnTitle, r: RepoBoard) -> dict[str, Any]:
        try:
            return r.add_board_column(board_id, payload.title)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.put("/api/task-boards/{board_id}/columns")
    def save_board_columns(board_id: int, payload: ColumnOrder, r: RepoBoard) -> list[dict[str, Any]]:
        try:
            return r.save_board_columns(
                board_id,
                [{"key": item.key, "title": item.title, "color": item.color} for item in payload.items],
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.patch("/api/task-boards/{board_id}/columns/{key}")
    def rename_board_column(
        board_id: int, key: str, payload: ColumnTitle, r: RepoBoard
    ) -> dict[str, Any]:
        try:
            return r.rename_board_column(board_id, key, payload.title)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.delete("/api/task-boards/{board_id}/columns/{key}")
    def delete_board_column(board_id: int, key: str, r: RepoBoard) -> dict[str, bool]:
        try:
            r.delete_board_column(board_id, key)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True}

    @app.get("/api/task-boards/{board_id}/members")
    def list_board_members(board_id: int, r: RepoDash) -> list[dict[str, Any]]:
        if not r.board_owned(board_id):
            raise HTTPException(status_code=404, detail="board not found")
        return r.list_board_members(board_id)

    @app.post("/api/task-boards/{board_id}/share")
    def share_board(board_id: int, payload: BoardSharePayload, r: RepoDash) -> dict[str, bool]:
        target = payload.user.strip().lower()
        if not target:
            raise HTTPException(status_code=400, detail="user required")
        # Accept email or phone identity that already exists as a named user.
        matches = r.list_users(q=target, limit=20, named_only=True)
        identity = next(
            (
                (u.get("identity") or u.get("email") or "").strip().lower()
                for u in matches
                if (u.get("identity") or u.get("email") or "").strip().lower() == target
            ),
            None,
        )
        if not identity:
            raise HTTPException(
                status_code=400,
                detail="user not found — pick a named team member (email or mobile)",
            )
        try:
            r.share_board(board_id, identity, payload.role)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True}

    @app.delete("/api/task-boards/{board_id}/share")
    def unshare_board(board_id: int, r: RepoDash, user: str = "") -> dict[str, bool]:
        target = user.strip().lower()
        if not target:
            raise HTTPException(status_code=400, detail="user required")
        try:
            ok = r.unshare_board(board_id, target)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if not ok:
            raise HTTPException(status_code=404, detail="member not found")
        return {"ok": True}

    @app.get("/api/users/search")
    def search_users(r: RepoDash, q: str = "", limit: int = 20) -> list[dict[str, Any]]:
        # Empty q returns named users for assignee dropdown on focus.
        return r.list_users(q=q, limit=limit, named_only=True)

    @app.post("/api/users/set-name")
    def set_user_display_name(payload: UserSetNamePayload, r: RepoDash) -> dict[str, Any]:
        """Let a signed-in teammate set display name for a user (e.g. SMS signup without name)."""
        target = payload.user.strip()
        matches = r.list_users(q=target, limit=20, named_only=False)
        identity = next(
            (
                (u.get("identity") or u.get("email") or u.get("phone") or "").strip()
                for u in matches
                if target.lower() in (
                    (u.get("identity") or "").lower(),
                    (u.get("email") or "").lower(),
                    (u.get("phone") or "").lower(),
                )
                or target.lower() == (u.get("identity") or "").lower()
            ),
            None,
        )
        if not identity:
            # direct phone/email even if not in fuzzy list
            row = r.get_user_by_email(target)
            if not row and target.isdigit():
                row = r.get_user_by_email(target)
            identity = (row.get("email") if row else "") or ""
        if not identity:
            raise HTTPException(status_code=404, detail="user not found")
        if not r.set_user_name(identity, payload.name.strip()):
            raise HTTPException(status_code=404, detail="user not found")
        return {"ok": True, "identity": identity, "name": payload.name.strip()}

    # ── Board tasks ───────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tasks")
    def list_board_tasks(r: RepoBoard) -> list[dict[str, Any]]:
        return r.list_tasks()

    @app.post("/api/task-boards/{board_id}/tasks")
    def create_board_task(board_id: int, payload: TaskCreate, r: RepoBoard, request: Request) -> dict[str, Any]:
        due_norm = _parse_due(payload.due_at)
        owner = _session_owner(request) or r.owner_email or ""
        try:
            tid = r.add_task(
                payload.title.strip(),
                body=payload.body,
                status=payload.status,
                tags=[t.strip() for t in payload.tags if t.strip()],
                due_at=due_norm,
                priority=payload.priority,
                parent_id=payload.parent_id,
                assignee_email=payload.assignee_email,
                recurrence=payload.recurrence,
                actor_email=owner,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        row = r.get_task(tid)
        if not row:
            raise HTTPException(status_code=500, detail="created but not found")
        return row

    @app.get("/api/task-boards/{board_id}/tasks/{task_id}")
    def get_board_task(board_id: int, task_id: int, r: RepoBoard) -> dict[str, Any]:
        row = r.get_task(task_id)
        if not row:
            raise HTTPException(status_code=404, detail="task not found")
        row["remote_days"] = r.remote_for_task(task_id)
        return row

    @app.patch("/api/task-boards/{board_id}/tasks/{task_id}")
    def patch_board_task(
        board_id: int, task_id: int, payload: TaskPatch, r: RepoBoard, request: Request
    ) -> dict[str, Any]:
        clear_due = payload.clear_due
        due_norm: str | None = None
        fields_set = getattr(payload, "model_fields_set", set())
        if "due_at" in fields_set and not (payload.due_at or "").strip():
            clear_due = True
        elif payload.due_at is not None:
            raw = str(payload.due_at).strip()
            if raw == "":
                clear_due = True
            else:
                due_norm = _parse_due(raw)
        assignee_arg: str | None = None
        if "assignee_email" in fields_set:
            assignee_arg = (payload.assignee_email or "").strip()
        owner = _session_owner(request) or r.owner_email or ""
        try:
            ok = r.update_task(
            task_id,
            title=payload.title,
            body=payload.body,
            status=payload.status,
            due_at=due_norm,
            clear_due=clear_due,
            position=payload.position,
            priority=payload.priority,
            assignee_email=assignee_arg,
            recurrence=payload.recurrence,
            actor_email=owner,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if payload.tags is not None:
            # Only apply tags if the task was found (update_task returned True) or
            # exists independently — avoid false 200 when the task doesn't exist.
            if not ok and not r.get_task(task_id):
                raise HTTPException(status_code=404, detail="task not found")
            r.set_task_tags(task_id, [t.strip() for t in payload.tags if t.strip()])
            ok = True
        if not ok:
            raise HTTPException(status_code=404, detail="task not found or no changes")
        row = r.get_task(task_id)
        if not row:
            raise HTTPException(status_code=404, detail="not found")
        return row

    @app.delete("/api/task-boards/{board_id}/tasks/{task_id}")
    def delete_board_task(board_id: int, task_id: int, r: RepoBoard) -> dict[str, bool]:
        if not r.delete_task(task_id):
            raise HTTPException(status_code=404, detail="not found")
        return {"ok": True}

    @app.put("/api/task-boards/{board_id}/layout")
    def put_board_layout(board_id: int, payload: BoardPayload, r: RepoBoard, request: Request) -> dict[str, str]:
        try:
            layout = payload.columns if payload.columns is not None else {
                "todo": payload.todo,
                "doing": payload.doing,
                "done": payload.done,
            }
            r.apply_board(
                layout,
                actor_email=_session_owner(request) or r.owner_email or "",
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"status": "saved"}

    # ── Subtasks ──────────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tasks/{task_id}/subtasks")
    def list_subtasks(board_id: int, task_id: int, r: RepoBoard) -> list[dict[str, Any]]:
        return r.list_subtasks(task_id)

    # ── Attachments ───────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tasks/{task_id}/attachments")
    def list_attachments(board_id: int, task_id: int, r: RepoBoard) -> list[dict[str, Any]]:
        return r.list_attachments(task_id)

    @app.post("/api/task-boards/{board_id}/tasks/{task_id}/attachments")
    async def upload_attachment(
        board_id: int, task_id: int, r: RepoBoard, file: UploadFile = File(...)
    ) -> dict[str, Any]:
        if not r.get_task(task_id):
            raise HTTPException(status_code=404, detail="task not found")
        content = await file.read()
        size = len(content)
        fname = file.filename or "upload"
        task_att_dir = ATTACHMENTS_DIR / str(task_id)
        task_att_dir.mkdir(parents=True, exist_ok=True)
        safe_name = fname.replace("/", "_").replace("..", "_")
        dest = task_att_dir / safe_name
        # avoid overwrite
        counter = 1
        while dest.exists():
            stem, ext = os.path.splitext(safe_name)
            dest = task_att_dir / f"{stem}_{counter}{ext}"
            counter += 1
        dest.write_bytes(content)
        att_id = r.add_attachment(task_id, fname, str(dest), size)
        return {"id": att_id, "filename": fname, "size_bytes": size}

    @app.delete("/api/attachments/{att_id}")
    def delete_attachment(att_id: int, r: RepoDash) -> dict[str, bool]:
        info = r.delete_attachment(att_id)
        if not info:
            raise HTTPException(status_code=404, detail="attachment not found")
        try:
            Path(info["stored_path"]).unlink(missing_ok=True)
        except Exception:
            pass
        return {"ok": True}

    # ── Comments ──────────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tasks/{task_id}/comments")
    def list_comments(board_id: int, task_id: int, r: RepoBoard) -> list[dict[str, Any]]:
        return r.list_comments(task_id)

    @app.post("/api/task-boards/{board_id}/tasks/{task_id}/comments")
    def add_comment(
        board_id: int, task_id: int, payload: CommentPayload, r: RepoBoard, request: Request
    ) -> dict[str, Any]:
        owner = _session_owner(request) or r.owner_email or "anonymous"
        cid = r.add_comment(task_id, owner, payload.body.strip())
        return {"id": cid, "task_id": task_id, "body": payload.body, "author_email": owner}

    @app.delete("/api/comments/{comment_id}")
    def delete_comment(comment_id: int, r: RepoDash) -> dict[str, bool]:
        ok = r.delete_comment(comment_id)
        if not ok:
            raise HTTPException(status_code=404, detail="comment not found")
        return {"ok": True}

    # ── Activity log ──────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tasks/{task_id}/activity")
    def list_activity(board_id: int, task_id: int, r: RepoBoard) -> list[dict[str, Any]]:
        return r.list_activity(task_id)

    # ── Time tracking ─────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tasks/{task_id}/time-logs")
    def list_time_logs(board_id: int, task_id: int, r: RepoBoard) -> dict[str, Any]:
        if not r.get_task(task_id):
            raise HTTPException(status_code=404, detail="task not found")
        return {
            "items": r.list_time_logs(task_id),
            "summary": r.time_summary(task_id),
        }

    @app.post("/api/task-boards/{board_id}/tasks/{task_id}/time-logs")
    def add_time_log(
        board_id: int,
        task_id: int,
        payload: TimeLogPayload,
        r: RepoBoard,
        request: Request,
    ) -> dict[str, Any]:
        actor = _session_owner(request) or r.owner_email or "anonymous"
        try:
            log_id = r.add_time_log(task_id, actor, payload.minutes_spent, payload.note)
        except ValueError as e:
            detail = str(e)
            if detail == "task not found":
                raise HTTPException(status_code=404, detail=detail) from e
            raise HTTPException(status_code=400, detail=detail) from e
        return {
            "id": log_id,
            "task_id": task_id,
            "actor_email": actor,
            "minutes_spent": payload.minutes_spent,
            "note": payload.note,
        }

    # ── Reminders ─────────────────────────────────────────────────────────────

    @app.post("/api/task-boards/{board_id}/tasks/{task_id}/reminders")
    def add_reminder(
        board_id: int, task_id: int, payload: ReminderPayload, r: RepoBoard
    ) -> dict[str, Any]:
        if not r.get_task(task_id):
            raise HTTPException(status_code=404, detail="task not found")
        try:
            rid = r.add_reminder(task_id, payload.remind_at)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        row = r.get_task(task_id) or {}
        return {
            "id": rid,
            "task_id": task_id,
            "remind_at": row.get("reminder_at") or payload.remind_at,
        }

    @app.delete("/api/task-boards/{board_id}/tasks/{task_id}/reminders")
    def clear_reminders(board_id: int, task_id: int, r: RepoBoard) -> dict[str, Any]:
        if not r.get_task(task_id):
            raise HTTPException(status_code=404, detail="task not found")
        n = r.clear_unsent_reminders(task_id)
        return {"ok": True, "cleared": n}

    @app.get("/api/reminders/due")
    def due_reminders(r: RepoDash) -> list[dict[str, Any]]:
        """Polled by frontend for browser notifications; marked sent after delivery."""
        due = r.list_due_reminders()
        for rem in due:
            r.mark_reminder_sent(rem["id"])
        return due

    # ── Notification inbox (bell icon in header) ──────────────────────────────

    @app.get("/api/inbox")
    def inbox_notifications(r: RepoDash) -> dict[str, Any]:
        """Combines overdue tasks + due today + pending reminders for the bell icon."""
        from datetime import date as _date  # noqa: PLC0415
        today = _date.today().isoformat()
        all_tasks = r.list_tasks()
        overdue = [
            t for t in all_tasks
            if t.get("due_at") and t["due_at"][:10] < today and t["status"] != "done"
        ]
        due_today = [
            t for t in all_tasks
            if t.get("due_at") and t["due_at"][:10] == today and t["status"] != "done"
        ]
        reminders = r.list_due_reminders()
        return {
            "overdue": overdue,
            "due_today": due_today,
            "reminders": reminders,
            "total": len(overdue) + len(due_today) + len(reminders),
        }

    # ── Daily stats widget ────────────────────────────────────────────────────

    @app.get("/api/stats/daily")
    def daily_stats(r: RepoDash) -> dict[str, Any]:
        """Progress widget data: done/total for today + streak."""
        from datetime import date as _date  # noqa: PLC0415
        today = _date.today().isoformat()
        all_tasks = r.list_tasks()
        root_tasks = [t for t in all_tasks if not t.get("parent_id")]
        today_tasks = [
            t for t in root_tasks
            if t.get("due_at") and t["due_at"][:10] == today
        ]
        done_today = [t for t in today_tasks if t["status"] == "done"]
        total_tasks = len(root_tasks)
        done_total = len([t for t in root_tasks if t["status"] == "done"])
        return {
            "today_done": len(done_today),
            "today_total": len(today_tasks),
            "total_done": done_total,
            "total": total_tasks,
            "pct": round(done_total / total_tasks * 100) if total_tasks else 0,
        }

    # ── Filtered views ────────────────────────────────────────────────────────

    @app.get("/api/tasks/inbox")
    def inbox(r: RepoDash) -> list[dict[str, Any]]:
        return r.list_inbox()

    @app.get("/api/tasks/today")
    def today_view(r: RepoDash) -> list[dict[str, Any]]:
        return r.list_today()

    @app.get("/api/tasks/upcoming")
    def upcoming_view(r: RepoDash, days: int = 14) -> list[dict[str, Any]]:
        return r.list_upcoming(days)

    @app.get("/api/tasks/mine")
    def my_tasks(r: RepoDash) -> list[dict[str, Any]]:
        return r.list_mine()

    @app.get("/api/tasks/filter")
    def filter_tasks(
        r: RepoDash,
        status: str | None = None,
        priority: str | None = None,
        tag: str | None = None,
        assignee_email: str | None = None,
        due_before: str | None = None,
        due_after: str | None = None,
        q: str | None = None,
        board_id: int | None = None,
    ) -> list[dict[str, Any]]:
        return r.filter_tasks(
            status=status,
            priority=priority,
            tag=tag,
            assignee_email=assignee_email,
            due_before=due_before,
            due_after=due_after,
            q=q,
            board_id=board_id,
        )

    @app.get("/api/tasks/search")
    def search_tasks(q: str, r: RepoDash) -> list[dict[str, Any]]:
        return r.list_tasks(q=q)

    # ── Tags ──────────────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tags")
    def list_tags(r: RepoBoard) -> list[dict[str, Any]]:
        return r.list_tags()

    @app.get("/api/me/tags")
    def my_saved_tags(r: RepoDash, q: str = "") -> list[dict[str, Any]]:
        return r.list_saved_tags(q)

    # ── User settings (LLM) ───────────────────────────────────────────────────

    @app.get("/api/user/settings", response_model=UserSettingsOut)
    def user_settings_get(r: RepoDash) -> UserSettingsOut:
        return _settings_out(r)

    @app.patch("/api/user/settings")
    def user_settings_patch(body: UserSettingsPatch, r: RepoDash) -> UserSettingsOut:
        if not settings_web.auth_enabled():
            raise HTTPException(
                status_code=400,
                detail="saving LLM choice requires sign-in; use client override when auth is disabled",
            )
        if body.ai_provider:
            try:
                r.set_ai_provider(body.ai_provider)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
        prefs = {
            k: v
            for k, v in {
                "theme": body.theme,
                "accent": body.accent,
                "density": body.density,
                "bg": body.bg,
            }.items()
            if v
        }
        if prefs:
            r.set_ui_prefs(prefs)
        return _settings_out(r)

    # ── Agent — streaming SSE ─────────────────────────────────────────────────

    @app.post("/api/agent/stream")
    def agent_stream(payload: AgentStreamPayload, r: RepoDash, request: Request) -> StreamingResponse:
        owner = _session_owner(request) or r.owner_email or ""
        bid = payload.board_id
        prov = _resolve_agent_ai_provider(r, payload.ai_provider)

        def generate():
            try:
                yield from stream_agent(
                    payload.message.strip(),
                    r,
                    bid,
                    owner,
                    ai_provider=prov,
                    is_admin=_agent_is_admin(r, owner) if owner else False,
                )
            except Exception as exc:  # noqa: BLE001
                err = str(exc).replace("\n", " ")
                yield f"data: [ERROR] {err}\n\n"

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/agent/daily-digest")
    def agent_daily_digest(r: RepoDash, request: Request) -> dict[str, str]:
        """Generate a ≤160-char Persian SMS digest and optionally send via Pishgam."""
        from inotion.web.agent_runner import generate_daily_digest  # noqa: PLC0415
        owner = _session_owner(request) or r.owner_email or ""
        try:
            text = generate_daily_digest(r, owner)
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e

        # Send via Pishgam if SMS auth is enabled and owner is a phone number
        sms_sent = False
        if settings_web.auth_enabled() and settings_web.auth_method_enabled("sms") and owner:
            try:
                from inotion.web import pishgam_otp  # noqa: PLC0415
                import asyncio  # noqa: PLC0415
                result = asyncio.get_event_loop().run_until_complete(
                    pishgam_otp.send_sms(owner, text)
                )
                sms_sent = result
            except Exception:  # noqa: BLE001
                pass  # digest still returned even if SMS fails

        return {"digest": text, "sms_sent": sms_sent}

    @app.get("/api/agent/history")
    def agent_history(r: RepoDash, board_id: int | None = None) -> list[dict[str, Any]]:
        owner = r.owner_email or ""
        return r.load_agent_messages(board_id, owner, limit=60)

    @app.delete("/api/agent/history")
    def clear_agent_history(r: RepoDash, board_id: int | None = None) -> dict[str, Any]:
        owner = r.owner_email or ""
        removed = r.clear_agent_messages(board_id, owner)
        return {"ok": True, "removed": removed}

    # ── Voice — Whisper ───────────────────────────────────────────────────────

    @app.post("/api/voice/transcribe")
    async def voice_transcribe(audio: UploadFile = File(...)) -> dict[str, str]:
        content = await audio.read()
        if not content:
            raise HTTPException(status_code=400, detail="empty audio file")
        try:
            text = await transcribe_audio(content, audio.filename or "voice.webm")
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=503, detail=f"transcription failed: {e}") from e
        return {"text": text}

    # ── Legacy /api/agent (kept for backward compat) ──────────────────────────

    @app.post("/api/agent")
    def run_agent_legacy(payload: dict[str, Any], r: RepoDash, request: Request) -> dict[str, Any]:
        """Non-streaming agent endpoint kept for CLI backward compatibility.
        Buffers stream_agent() output and returns a single JSON response.
        """
        instruction = str(payload.get("instruction") or "").strip()
        if not instruction:
            raise HTTPException(status_code=400, detail="instruction required")
        owner = _session_owner(request) or r.owner_email or ""
        board_id = payload.get("board_id")
        raw_ai = payload.get("ai_provider")
        p_ai: str | None = str(raw_ai) if raw_ai is not None else None
        prov = _resolve_agent_ai_provider(r, p_ai)
        try:
            chunks: list[str] = []
            for line in stream_agent(
                instruction, r, board_id, owner, ai_provider=prov,
                is_admin=_agent_is_admin(r, owner) if owner else False,
            ):
                # strip SSE framing ("data: ...\n\n") to collect plain text
                if line.startswith("data: "):
                    text = line[6:].rstrip("\n")
                    if text and text not in ("[DONE]",) and not text.startswith("[ERROR]"):
                        chunks.append(text.replace("\\n", "\n"))
                    elif text.startswith("[ERROR]"):
                        raise RuntimeError(text[7:].strip())
            return {"summary": "".join(chunks).strip(), "log": []}
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"{e}\n{traceback.format_exc()}") from e

    # ── SPA catch-all ─────────────────────────────────────────────────────────

    @app.get("/")
    def index() -> FileResponse:
        return _spa_file()

    @app.get("/b/{board_id}")
    def board_spa(board_id: int) -> FileResponse:
        return _spa_file()

    @app.get("/view/{view_name}")
    def view_spa(view_name: str) -> FileResponse:
        return _spa_file()

    @app.get("/old")
    @app.get("/old/")
    def old_index() -> FileResponse:
        p = Path(os.environ.get("INOTION_OLD_INDEX", "/opt/inotion/dist-old/index.html"))
        if not p.is_file():
            raise HTTPException(status_code=404, detail="old UI missing")
        return FileResponse(
            p,
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate",
                "Pragma": "no-cache",
            },
        )

    @app.get("/new")
    @app.get("/new/")
    def new_to_root() -> RedirectResponse:
        return RedirectResponse(url="/", status_code=301)

    @app.api_route("/manifest.json", methods=["GET", "HEAD"])
    def web_manifest() -> FileResponse:
        p = STATIC_DIR / "manifest.json"
        if not p.is_file():
            raise HTTPException(status_code=404, detail="manifest missing")
        return FileResponse(
            p,
            media_type="application/manifest+json",
            headers={"Cache-Control": "no-cache"},
        )

    @app.api_route("/sw.js", methods=["GET", "HEAD"])
    def service_worker() -> FileResponse:
        p = STATIC_DIR / "sw.js"
        if not p.is_file():
            raise HTTPException(status_code=404, detail="service worker missing")
        return FileResponse(
            p,
            media_type="application/javascript",
            headers={
                "Cache-Control": "no-cache",
                "Service-Worker-Allowed": "/",
            },
        )

    old_static = Path(os.environ.get("INOTION_OLD_STATIC", "/opt/inotion/old-static"))
    if old_static.is_dir():
        app.mount("/old/static", StaticFiles(directory=str(old_static)), name="old_static")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


def _spa_file() -> FileResponse:
    p = STATIC_DIR / "index.html"
    if not p.is_file():
        raise HTTPException(status_code=500, detail="static UI missing")
    return FileResponse(
        p,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
        },
    )


def _parse_due(raw: str | None) -> str | None:
    if not raw or not str(raw).strip():
        return None
    try:
        return parse_local_datetime(str(raw).strip(), default_timezone()).isoformat()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


def get_static_dir() -> Path:
    return STATIC_DIR
