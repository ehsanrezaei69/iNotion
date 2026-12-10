from __future__ import annotations

import base64
import hashlib
import logging
import mimetypes
import os
import re
import secrets
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.datastructures import MutableHeaders
from starlette.middleware.sessions import SessionMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from inotion.paths import attachments_dir, default_timezone, legacy_attachments_dir
from inotion.repository import Repository
from inotion.util_dt import parse_local_datetime
from inotion.web import attendance as att, auth_routes, settings_web
from inotion.web.agent_runner import stream_agent
from inotion.web.ir_phone import normalize_ir_mobile
from inotion.web.voice_transcribe import transcribe_audio

mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_VOICE_BYTES = 10 * 1024 * 1024
# اضافهٔ مجاز Content-Length نسبت به سقف فایل (boundary و هدرهای multipart)
_MULTIPART_SLACK = 64 * 1024

MSG_READ_ONLY = "دسترسی شما به این برد فقط خواندنی است"
MSG_TOO_LARGE = "حجم فایل بیش از ۱۰ مگابایت است"
MSG_AGENT_FAILED = "خطای داخلی در اجرای دستیار؛ کمی بعد دوباره تلاش کنید"
MSG_NOT_ALLOWED = "اجازهٔ این کار را ندارید"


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
    message: str = Field(..., min_length=1, max_length=4000)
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


def require_login(request: Request) -> str | None:
    """۴۰۱ اگر ورود فعال است و نشست ندارد؛ شناسهٔ کاربر را برمی‌گرداند."""
    if not settings_web.auth_enabled():
        return None
    owner = _session_owner(request)
    if not owner:
        raise HTTPException(status_code=401, detail="login required")
    return owner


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


def _open_board_repo(board_id: int, request: Request, *, write: bool) -> Repository:
    """یک Repository محدود به برد؛ ۴۰۴ بدون دسترسی، ۴۰۳ برای نوشتن با نقش بیننده."""
    if settings_web.auth_enabled():
        owner = _session_owner(request)
        if not owner:
            raise HTTPException(status_code=401, detail="login required")
        r = Repository(owner_email=owner, board_id=board_id)
    else:
        r = Repository(board_id=board_id)
    role = r.board_role(board_id)
    if role is None:
        r.close()
        raise HTTPException(status_code=404, detail="board not found")
    if write and role not in ("owner", "editor"):
        r.close()
        raise HTTPException(status_code=403, detail=MSG_READ_ONLY)
    return r


def get_repo_board(board_id: int, request: Request) -> Iterator[Repository]:
    r = _open_board_repo(board_id, request, write=False)
    try:
        yield r
    finally:
        r.close()


def get_repo_board_write(board_id: int, request: Request) -> Iterator[Repository]:
    r = _open_board_repo(board_id, request, write=True)
    try:
        yield r
    finally:
        r.close()


RepoDash = Annotated[Repository, Depends(get_repo_dashboard)]
RepoBoard = Annotated[Repository, Depends(get_repo_board)]
RepoBoardW = Annotated[Repository, Depends(get_repo_board_write)]
LoginRequired = Annotated[str | None, Depends(require_login)]


def _require_task(r: Repository, task_id: int) -> None:
    """تسک باید روی همان بردِ مسیر باشد؛ وگرنه ۴۰۴ (جلوگیری از IDOR)."""
    if not r.task_in_scope(task_id):
        raise HTTPException(status_code=404, detail="task not found")


def _same_identity(a: str | None, b: str | None) -> bool:
    x = (a or "").strip().lower()
    return bool(x) and x == (b or "").strip().lower()


def _child_write_allowed(r: Repository, board_id: int | None, author: str | None) -> None:
    """حذف کامنت/پیوست: دسترسی به برد + (نویسنده یا مالک برد) + نقش غیر بیننده."""
    role = r.board_role(int(board_id)) if board_id is not None else None
    if role is None:
        raise HTTPException(status_code=404, detail="not found")
    if role not in ("owner", "editor"):
        raise HTTPException(status_code=403, detail=MSG_READ_ONLY)
    if role == "owner" or _same_identity(author, r.owner_email):
        return
    raise HTTPException(status_code=403, detail=MSG_NOT_ALLOWED)


# ── Uploads ───────────────────────────────────────────────────────────────────

_SAFE_CTYPE = re.compile(r"^[A-Za-z0-9][\w.+-]{0,63}/[A-Za-z0-9][\w.+-]{0,99}$")
_UNSAFE_NAME = re.compile(r"[^\w.\- ()\[\]]+", re.UNICODE)


async def _read_limited(upload: UploadFile, limit: int) -> bytes:
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=MSG_TOO_LARGE)
    return data


def _clean_content_type(raw: str | None, filename: str) -> str:
    ct = (raw or "").split(";", 1)[0].strip().lower()
    if ct and _SAFE_CTYPE.match(ct):
        return ct
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def _safe_stored_name(filename: str) -> str:
    base = Path(filename.replace("\\", "/")).name.strip() or "upload"
    base = _UNSAFE_NAME.sub("_", base).strip(" .") or "upload"
    stem, ext = os.path.splitext(base)
    return f"{secrets.token_hex(8)}_{stem[:80]}{ext[:16]}"


def _attachment_roots() -> list[Path]:
    roots: list[Path] = []
    for root in (attachments_dir(), legacy_attachments_dir()):
        try:
            rr = root.resolve()
        except OSError:
            continue
        if rr not in roots:
            roots.append(rr)
    return roots


def _attachment_file(info: dict[str, Any]) -> Path | None:
    """مسیر واقعی فایل پیوست، فقط داخل پوشه‌های پیوست (مسیر جدید یا قدیمی)."""
    roots = _attachment_roots()
    stored = str(info.get("stored_path") or "")
    if not stored:
        return None
    name = Path(stored).name
    candidates = [Path(stored)] + [root / str(info.get("task_id")) / name for root in roots]
    for cand in candidates:
        try:
            real = cand.resolve()
        except OSError:
            continue
        if not any(real.is_relative_to(root) for root in roots):
            continue
        if real.is_file():
            return real
    return None


def _content_disposition(filename: str) -> str:
    ascii_name = filename.encode("ascii", "ignore").decode().replace('"', "").replace("\\", "")
    ascii_name = re.sub(r"[\r\n]", "", ascii_name).strip() or "download"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"


def _public_attachment(row: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in row.items() if k not in ("stored_path", "board_owner")}
    out["download_url"] = f"/api/attachments/{int(row['id'])}/download"
    return out


def _warn_legacy_attachments() -> None:
    try:
        new = attachments_dir().resolve()
        old = legacy_attachments_dir().resolve()
        if old == new or not old.is_dir():
            return
        if any(p.is_file() for p in old.rglob("*")):
            logger.warning(
                "Attachments exist in the legacy directory %s but new uploads go to %s. "
                "Copy them (e.g. `cp -a %s/. %s/`) so they survive container rebuilds; "
                "downloads still fall back to the legacy path meanwhile.",
                old, new, old, new,
            )
    except OSError:
        logger.exception("could not inspect legacy attachments directory")


# ── Security headers / CSP ────────────────────────────────────────────────────

_CSP_BASE: dict[str, str] = {
    "default-src": "'self'",
    "script-src": "'self'",
    "style-src": "'self' 'unsafe-inline'",
    "img-src": "'self' data: blob:",
    "font-src": "'self' data:",
    "connect-src": "'self'",
    "media-src": "'self' blob:",
    "object-src": "'none'",
    "frame-ancestors": "'none'",
    "base-uri": "'self'",
    "form-action": "'self'",
}

# UI قدیمی (/old): Sortable از jsDelivr، فونت گوگل، و onclick درون‌خطی.
_CSP_LEGACY_EXTRA = {
    "script-src": "'self' 'unsafe-inline' https://cdn.jsdelivr.net",
    "style-src": "'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src": "'self' data: https://fonts.gstatic.com",
}

_CSP_DOCS_EXTRA = {
    "script-src": "'self' 'unsafe-inline' https://cdn.jsdelivr.net",
    "style-src": "'self' 'unsafe-inline' https://cdn.jsdelivr.net",
    "img-src": "'self' data: blob: https://fastapi.tiangolo.com",
}

_INLINE_SCRIPT_RE = re.compile(r"<script\b([^>]*)>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
_SPA_CSP_CACHE: dict[str, Any] = {}


def _csp(extra: dict[str, str] | None = None, script_hashes: list[str] | None = None) -> str:
    policy = dict(_CSP_BASE)
    policy.update(extra or {})
    if script_hashes:
        policy["script-src"] = policy["script-src"] + " " + " ".join(script_hashes)
    return "; ".join(f"{k} {v}" for k, v in policy.items())


def inline_script_hashes(html: str) -> list[str]:
    """sha256 اسکریپت‌های درون‌خطی index.html (مثل اسکریپت تم گلس) برای CSP."""
    out: list[str] = []
    for attrs, body in _INLINE_SCRIPT_RE.findall(html):
        if re.search(r"\bsrc\s*=", attrs, re.IGNORECASE) or not body.strip():
            continue
        # مرورگر پیش از هش، CRLF را به LF تبدیل می‌کند.
        text = body.replace("\r\n", "\n").replace("\r", "\n")
        digest = base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode()
        token = f"'sha256-{digest}'"
        if token not in out:
            out.append(token)
    return out


def _spa_csp() -> str:
    p = STATIC_DIR / "index.html"
    try:
        mtime = p.stat().st_mtime_ns
    except OSError:
        return _csp()
    cached = _SPA_CSP_CACHE.get(str(p))
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        html = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return _csp()
    if "cdn.jsdelivr.net" in html:
        # نسخهٔ قدیمی (فقط در توسعه، وقتی build گلس روی static سوار نشده)
        policy = _csp(_CSP_LEGACY_EXTRA)
    else:
        policy = _csp(script_hashes=inline_script_hashes(html))
    _SPA_CSP_CACHE[str(p)] = (mtime, policy)
    return policy


def csp_for_path(path: str) -> str:
    if path == "/old" or path.startswith("/old/"):
        return _csp(_CSP_LEGACY_EXTRA)
    if settings_web.docs_enabled() and (path.startswith("/docs") or path.startswith("/redoc")):
        return _csp(_CSP_DOCS_EXTRA)
    return _spa_csp()


class SecurityHeadersMiddleware:
    """هدرهای امنیتی روی همهٔ پاسخ‌ها؛ CSP فقط برای HTML."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path") or "/")
        secure = settings_web.cookie_secure()

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
                if secure:
                    headers.setdefault("Strict-Transport-Security", "max-age=31536000")
                ctype = (headers.get("content-type") or "").lower()
                if ctype.startswith("text/html") and "content-security-policy" not in headers:
                    headers["Content-Security-Policy"] = csp_for_path(path)
            await send(message)

        await self.app(scope, receive, send_wrapper)


_UPLOAD_PATH_RE = re.compile(r"^/api/task-boards/\d+/tasks/\d+/attachments/?$")


class UploadSizeLimitMiddleware:
    """درخواست آپلود بزرگ‌تر از سقف را قبل از خواندن بدنه رد می‌کند (Content-Length)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("method") == "POST":
            path = str(scope.get("path") or "")
            limit = None
            if path == "/api/voice/transcribe":
                limit = MAX_VOICE_BYTES
            elif _UPLOAD_PATH_RE.match(path):
                limit = MAX_ATTACHMENT_BYTES
            if limit is not None:
                for k, v in scope.get("headers") or []:
                    if k == b"content-length":
                        try:
                            size = int(v.decode("latin-1"))
                        except ValueError:
                            size = 0
                        if size > limit + _MULTIPART_SLACK:
                            resp = JSONResponse({"detail": MSG_TOO_LARGE}, status_code=413)
                            await resp(scope, receive, send)
                            return
                        break
        await self.app(scope, receive, send)


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # مسیرهای sync و استریم دستیار در thread pool اجرا می‌شوند؛ پیش‌فرض ۴۰ thread با چند استریم
    # هم‌زمان و ارسال پیامک ۲۵ ثانیه‌ای پر می‌شود و بقیهٔ درخواست‌ها منتظر می‌مانند.
    try:
        import anyio.to_thread  # noqa: PLC0415

        anyio.to_thread.current_default_thread_limiter().total_tokens = int(
            os.environ.get("INOTION_THREADPOOL_SIZE", "100")
        )
    except (ImportError, ValueError):  # pragma: no cover
        pass
    if settings_web.auth_enabled():
        if settings_web.session_secret_is_weak():
            raise RuntimeError(
                "INOTION_SESSION_SECRET must be a random value of at least "
                f"{settings_web.MIN_SESSION_SECRET_LEN} characters when auth is enabled"
            )
        methods = settings_web.auth_methods()
        if "google" in methods:
            if not settings_web.google_redirect_uri():
                raise RuntimeError(
                    "INOTION_GOOGLE_REDIRECT_URI is required when INOTION_AUTH_METHOD=google"
                )
        if "sms" in methods:
            missing = settings_web.missing_pishgam_env()
            if missing:
                raise RuntimeError("SMS auth requires " + ", ".join(missing))
        if "email" in methods:
            if not os.environ.get("INOTION_SMTP_HOST", "").strip():
                raise RuntimeError("Email auth requires SMTP env vars")
    _warn_legacy_attachments()
    yield


# ── App factory ───────────────────────────────────────────────────────────────

def create_app() -> FastAPI:
    docs = settings_web.docs_enabled()
    app = FastAPI(
        title="iNotion Web",
        version="0.8",
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.auth_rate_limiter = auth_routes.RateLimiter()

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings_web.session_secret(),
        session_cookie="inotion_session",
        max_age=settings_web.session_max_age_seconds(),  # 30 days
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

    app.add_middleware(UploadSizeLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)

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
    def add_board_column(board_id: int, payload: ColumnTitle, r: RepoBoardW) -> dict[str, Any]:
        try:
            return r.add_board_column(board_id, payload.title)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.put("/api/task-boards/{board_id}/columns")
    def save_board_columns(board_id: int, payload: ColumnOrder, r: RepoBoardW) -> list[dict[str, Any]]:
        try:
            return r.save_board_columns(
                board_id,
                [{"key": item.key, "title": item.title, "color": item.color} for item in payload.items],
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.patch("/api/task-boards/{board_id}/columns/{key}")
    def rename_board_column(
        board_id: int, key: str, payload: ColumnTitle, r: RepoBoardW
    ) -> dict[str, Any]:
        try:
            return r.rename_board_column(board_id, key, payload.title)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @app.delete("/api/task-boards/{board_id}/columns/{key}")
    def delete_board_column(board_id: int, key: str, r: RepoBoardW) -> dict[str, bool]:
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
        # فقط کاربران نام‌دار و فقط فیلدهایی که پیشنهادگر مسئول/اشتراک لازم دارد.
        rows = r.list_users(q=q, limit=limit, named_only=True, force_named=True)
        return [
            {
                "identity": u.get("identity") or "",
                "name": u.get("name") or "",
                "username": u.get("username") or None,
            }
            for u in rows
            if (u.get("name") or "").strip()
        ]

    @app.post("/api/users/set-name")
    def set_user_display_name(
        payload: UserSetNamePayload, r: RepoDash, request: Request
    ) -> dict[str, Any]:
        """نام نمایشی: خود کاربر، مدیر، یا کاربری که هنوز نام ندارد (مثلاً ثبت‌نام پیامکی بی‌نام)."""
        target = payload.user.strip()
        row = r.get_user_by_login(target)
        if not row:
            phone = normalize_ir_mobile(target)
            row = r.get_user_by_login(phone) if phone else None
        if not row:
            raise HTTPException(status_code=404, detail="user not found")
        identity = str(row.get("email") or "").strip()
        if settings_web.auth_enabled():
            me = (_session_owner(request) or "").strip()
            me_row = r.get_user_by_login(me) if me else None
            is_self = _same_identity(me, identity) or bool(
                me_row and _same_identity(str(me_row.get("email") or ""), identity)
            )
            unnamed = not (row.get("name") or "").strip()
            if not (is_self or unnamed or (me and _agent_is_admin(r, me))):
                raise HTTPException(
                    status_code=403, detail="فقط خود کاربر یا مدیر می‌تواند نام را تغییر دهد"
                )
        if not identity or not r.set_user_name(identity, payload.name.strip()):
            raise HTTPException(status_code=404, detail="user not found")
        return {"ok": True, "identity": identity, "name": payload.name.strip()}

    # ── Board tasks ───────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tasks")
    def list_board_tasks(r: RepoBoard) -> list[dict[str, Any]]:
        return r.list_tasks()

    @app.post("/api/task-boards/{board_id}/tasks")
    def create_board_task(
        board_id: int, payload: TaskCreate, r: RepoBoardW, request: Request
    ) -> dict[str, Any]:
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
        board_id: int, task_id: int, payload: TaskPatch, r: RepoBoardW, request: Request
    ) -> dict[str, Any]:
        _require_task(r, task_id)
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
            r.set_task_tags(task_id, [t.strip() for t in payload.tags if t.strip()])
            ok = True
        if not ok:
            raise HTTPException(status_code=404, detail="task not found or no changes")
        row = r.get_task(task_id)
        if not row:
            raise HTTPException(status_code=404, detail="not found")
        return row

    @app.delete("/api/task-boards/{board_id}/tasks/{task_id}")
    def delete_board_task(board_id: int, task_id: int, r: RepoBoardW) -> dict[str, bool]:
        _require_task(r, task_id)
        if not r.delete_task(task_id):
            raise HTTPException(status_code=404, detail="not found")
        return {"ok": True}

    @app.put("/api/task-boards/{board_id}/layout")
    def put_board_layout(
        board_id: int, payload: BoardPayload, r: RepoBoardW, request: Request
    ) -> dict[str, str]:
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
        _require_task(r, task_id)
        return r.list_subtasks(task_id)

    # ── Attachments ───────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tasks/{task_id}/attachments")
    def list_attachments(board_id: int, task_id: int, r: RepoBoard) -> list[dict[str, Any]]:
        _require_task(r, task_id)
        return [_public_attachment(a) for a in r.list_attachments(task_id)]

    @app.post("/api/task-boards/{board_id}/tasks/{task_id}/attachments")
    async def upload_attachment(
        board_id: int,
        task_id: int,
        r: RepoBoardW,
        request: Request,
        file: UploadFile = File(...),
    ) -> dict[str, Any]:
        _require_task(r, task_id)
        content = await _read_limited(file, MAX_ATTACHMENT_BYTES)
        size = len(content)
        fname = (file.filename or "upload").strip()[:255] or "upload"
        task_att_dir = attachments_dir() / str(int(task_id))
        task_att_dir.mkdir(parents=True, exist_ok=True)
        dest = task_att_dir / _safe_stored_name(fname)
        dest.write_bytes(content)
        uploader = _session_owner(request) or r.owner_email or ""
        att_id = r.add_attachment(
            task_id,
            fname,
            str(dest),
            size,
            uploaded_by=uploader,
            content_type=_clean_content_type(file.content_type, fname),
        )
        return {
            "id": att_id,
            "filename": fname,
            "size_bytes": size,
            "download_url": f"/api/attachments/{att_id}/download",
        }

    @app.get("/api/attachments/{att_id}/download")
    def download_attachment(att_id: int, r: RepoDash) -> FileResponse:
        info = r.get_attachment(att_id)
        if not info or info.get("board_id") is None or r.board_role(int(info["board_id"])) is None:
            raise HTTPException(status_code=404, detail="attachment not found")
        path = _attachment_file(info)
        if path is None:
            raise HTTPException(status_code=404, detail="attachment file missing")
        fname = str(info.get("filename") or path.name)
        ctype = _clean_content_type(info.get("content_type"), fname)
        return FileResponse(
            path,
            media_type=ctype,
            headers={
                "Content-Disposition": _content_disposition(fname),
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "Cache-Control": "private, no-store",
            },
        )

    @app.delete("/api/attachments/{att_id}")
    def delete_attachment(att_id: int, r: RepoDash) -> dict[str, bool]:
        info = r.get_attachment(att_id)
        if not info:
            raise HTTPException(status_code=404, detail="attachment not found")
        _child_write_allowed(r, info.get("board_id"), info.get("uploaded_by"))
        path = _attachment_file(info)
        if not r.delete_attachment(att_id):
            raise HTTPException(status_code=404, detail="attachment not found")
        if path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.warning("could not remove attachment file %s", path)
        return {"ok": True}

    # ── Comments ──────────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tasks/{task_id}/comments")
    def list_comments(board_id: int, task_id: int, r: RepoBoard) -> list[dict[str, Any]]:
        _require_task(r, task_id)
        return r.list_comments(task_id)

    @app.post("/api/task-boards/{board_id}/tasks/{task_id}/comments")
    def add_comment(
        board_id: int, task_id: int, payload: CommentPayload, r: RepoBoardW, request: Request
    ) -> dict[str, Any]:
        _require_task(r, task_id)
        owner = _session_owner(request) or r.owner_email or "anonymous"
        try:
            cid = r.add_comment(task_id, owner, payload.body.strip())
        except ValueError as e:
            raise HTTPException(status_code=404, detail="task not found") from e
        return {"id": cid, "task_id": task_id, "body": payload.body, "author_email": owner}

    @app.delete("/api/comments/{comment_id}")
    def delete_comment(comment_id: int, r: RepoDash) -> dict[str, bool]:
        info = r.get_comment(comment_id)
        if not info:
            raise HTTPException(status_code=404, detail="comment not found")
        _child_write_allowed(r, info.get("board_id"), info.get("author_email"))
        if not r.delete_comment(comment_id):
            raise HTTPException(status_code=404, detail="comment not found")
        return {"ok": True}

    # ── Activity log ──────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tasks/{task_id}/activity")
    def list_activity(board_id: int, task_id: int, r: RepoBoard) -> list[dict[str, Any]]:
        _require_task(r, task_id)
        return r.list_activity(task_id)

    # ── Time tracking ─────────────────────────────────────────────────────────

    @app.get("/api/task-boards/{board_id}/tasks/{task_id}/time-logs")
    def list_time_logs(board_id: int, task_id: int, r: RepoBoard) -> dict[str, Any]:
        _require_task(r, task_id)
        return {
            "items": r.list_time_logs(task_id),
            "summary": r.time_summary(task_id),
        }

    @app.post("/api/task-boards/{board_id}/tasks/{task_id}/time-logs")
    def add_time_log(
        board_id: int,
        task_id: int,
        payload: TimeLogPayload,
        r: RepoBoardW,
        request: Request,
    ) -> dict[str, Any]:
        _require_task(r, task_id)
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
        board_id: int, task_id: int, payload: ReminderPayload, r: RepoBoardW
    ) -> dict[str, Any]:
        _require_task(r, task_id)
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
    def clear_reminders(board_id: int, task_id: int, r: RepoBoardW) -> dict[str, Any]:
        _require_task(r, task_id)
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
        today = _local_today_iso()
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
        today = _local_today_iso()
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
            except Exception:  # noqa: BLE001
                logger.exception("agent stream failed")
                yield "data: [ERROR] دستیار با خطا روبه‌رو شد.\n\n"

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/agent/daily-digest")
    async def agent_daily_digest(r: RepoDash, request: Request) -> dict[str, Any]:
        """Generate a ≤160-char Persian SMS digest and optionally send via Pishgam."""
        from inotion.web.agent_runner import generate_daily_digest  # noqa: PLC0415

        owner = _session_owner(request) or r.owner_email or ""
        try:
            text = await run_in_threadpool(generate_daily_digest, r, owner)
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e

        # Send via Pishgam if SMS auth is enabled and the user has a mobile number.
        sms_sent = False
        if settings_web.auth_enabled() and settings_web.auth_method_enabled("sms") and owner:
            phone = normalize_ir_mobile(owner)
            if not phone:
                u = r.get_user_by_login(owner) or {}
                phone = normalize_ir_mobile(str(u.get("phone") or ""))
            if phone:
                from inotion.web import pishgam_otp  # noqa: PLC0415

                try:
                    sms_sent = bool(await pishgam_otp.send_sms(phone, text))
                except Exception:  # noqa: BLE001
                    logger.exception("daily digest SMS failed")  # digest still returned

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
    async def voice_transcribe(
        _user: LoginRequired, audio: UploadFile = File(...)
    ) -> dict[str, str]:
        content = await _read_limited(audio, MAX_VOICE_BYTES)
        if not content:
            raise HTTPException(status_code=400, detail="empty audio file")
        try:
            text = await transcribe_audio(content, audio.filename or "voice.webm")
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            logger.exception("voice transcription failed")
            raise HTTPException(status_code=503, detail="تبدیل صدا به متن ناموفق بود") from e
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
        raw_bid = payload.get("board_id")
        board_id: int | None = None
        if raw_bid is not None and raw_bid != "":
            if isinstance(raw_bid, bool):
                raise HTTPException(status_code=400, detail="board_id نامعتبر است")
            try:
                board_id = int(str(raw_bid).strip())
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="board_id نامعتبر است") from None
            if not r.board_owned(board_id):
                raise HTTPException(status_code=404, detail="board not found")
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
            logger.exception("legacy /api/agent failed")
            raise HTTPException(status_code=500, detail=MSG_AGENT_FAILED) from e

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


def _local_today_iso() -> str:
    """تاریخ امروز به وقت تهران (INOTION_TZ)، نه UTC سرور."""
    return att.now_local().date().isoformat()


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
