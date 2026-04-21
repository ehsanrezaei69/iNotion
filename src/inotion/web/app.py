from __future__ import annotations

import traceback
from collections.abc import Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from inotion.paths import default_timezone
from inotion.repository import Repository
from inotion.util_dt import parse_local_datetime
from inotion.web import agent_runner, auth_routes, settings_web

STATIC_DIR = Path(__file__).resolve().parent / "static"


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1)
    body: str | None = None
    status: Literal["todo", "doing", "done"] = "todo"
    tags: list[str] = Field(default_factory=list)
    due_at: str | None = None


class TaskPatch(BaseModel):
    title: str | None = None
    body: str | None = None
    status: Literal["todo", "doing", "done"] | None = None
    due_at: str | None = None
    clear_due: bool = False
    tags: list[str] | None = None
    position: int | None = None


class BoardPayload(BaseModel):
    todo: list[int] = Field(default_factory=list)
    doing: list[int] = Field(default_factory=list)
    done: list[int] = Field(default_factory=list)


class KanbanBoardCreate(BaseModel):
    title: str = Field(..., min_length=1)


class AgentPayload(BaseModel):
    instruction: str = Field(..., min_length=1)
    include_tasks: bool = True
    scope: Literal["dashboard", "board"] = "board"
    board_id: int | None = None


def get_repo_dashboard(request: Request) -> Iterator[Repository]:
    if settings_web.auth_enabled():
        owner = auth_routes.session_owner_id(request)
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
        owner = auth_routes.session_owner_id(request)
        if not owner:
            raise HTTPException(status_code=401, detail="login required")
        r = Repository(owner_email=owner, board_id=board_id)
        if not r.board_owned(board_id):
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings_web.auth_enabled():
        if settings_web.auth_method() == "google":
            if not settings_web.google_redirect_uri():
                raise RuntimeError(
                    "INOTION_GOOGLE_REDIRECT_URI is required when INOTION_AUTH_METHOD=google "
                    "(e.g. https://task.a1pardis.ir/api/auth/callback)"
                )
        elif settings_web.auth_method() == "sms":
            if not settings_web.pishgam_otp_url() or not settings_web.pishgam_token():
                raise RuntimeError(
                    "SMS auth requires INOTION_PISHGAM_OTP_URL and INOTION_PISHGAM_TOKEN "
                    "(see Swagger: ارسال پیامک OTP — https://smsapi.pishgamrayan.com/swagger/)"
                )
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="iNotion Web", version="0.6", lifespan=lifespan)

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings_web.session_secret(),
        session_cookie="inotion_session",
        max_age=14 * 24 * 3600,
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

    app.include_router(auth_routes.router)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/task-boards")
    def list_task_boards(r: RepoDash) -> list[dict[str, Any]]:
        if settings_web.auth_enabled() and r.owner_email and not r.list_kanban_boards():
            r.create_kanban_board("اصلی")
        return r.list_kanban_boards()

    @app.post("/api/task-boards")
    def create_task_board(payload: KanbanBoardCreate, r: RepoDash) -> dict[str, Any]:
        bid = r.create_kanban_board(payload.title.strip())
        boards = r.list_kanban_boards()
        for b in boards:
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

    @app.get("/api/task-boards/{board_id}/tasks")
    def list_board_tasks(r: RepoBoard) -> list[dict[str, Any]]:
        return r.list_tasks()

    @app.post("/api/task-boards/{board_id}/tasks")
    def create_board_task(board_id: int, payload: TaskCreate, r: RepoBoard) -> dict[str, Any]:
        due_norm = None
        if payload.due_at and str(payload.due_at).strip():
            try:
                due_norm = parse_local_datetime(
                    str(payload.due_at).strip(), default_timezone()
                ).isoformat()
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
        tid = r.add_task(
            payload.title.strip(),
            body=payload.body,
            status=payload.status,
            tags=[t.strip() for t in payload.tags if t.strip()],
            due_at=due_norm,
        )
        row = r.get_task(tid)
        if not row:
            raise HTTPException(status_code=500, detail="created but not found")
        return row

    @app.patch("/api/task-boards/{board_id}/tasks/{task_id}")
    def patch_board_task(
        board_id: int, task_id: int, payload: TaskPatch, r: RepoBoard
    ) -> dict[str, Any]:
        clear_due = payload.clear_due
        due_norm: str | None = None
        if payload.due_at is not None:
            raw = str(payload.due_at).strip()
            if raw == "":
                clear_due = True
            else:
                try:
                    due_norm = parse_local_datetime(raw, default_timezone()).isoformat()
                except ValueError as e:
                    raise HTTPException(status_code=400, detail=str(e)) from e
        ok = r.update_task(
            task_id,
            title=payload.title,
            body=payload.body,
            status=payload.status,
            due_at=due_norm,
            clear_due=clear_due,
            position=payload.position,
        )
        tags_updated = payload.tags is not None
        if tags_updated:
            r.set_task_tags(task_id, [t.strip() for t in payload.tags if t.strip()])
        if not ok and not tags_updated:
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
    def put_board_layout(board_id: int, payload: BoardPayload, r: RepoBoard) -> dict[str, str]:
        board = {
            "todo": payload.todo,
            "doing": payload.doing,
            "done": payload.done,
        }
        try:
            r.apply_board(board)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"status": "saved"}

    @app.post("/api/agent")
    def run_agent(payload: AgentPayload, r: RepoDash) -> dict[str, Any]:
        try:
            ctx = None
            if payload.include_tasks:
                if payload.scope == "dashboard":
                    ctx = agent_runner.scrub_context(agent_runner.snapshot_all_boards(r))
                else:
                    bid = payload.board_id
                    if bid is None:
                        raise HTTPException(
                            status_code=400, detail="board_id required when scope is board"
                        )
                    br = Repository(r.db_file, owner_email=r.owner_email, board_id=bid)
                    try:
                        if settings_web.auth_enabled() and r.owner_email and not br.board_owned(bid):
                            raise HTTPException(status_code=404, detail="board not found")
                        if not settings_web.auth_enabled() and not br.board_exists(bid):
                            raise HTTPException(status_code=404, detail="board not found")
                        ctx = agent_runner.scrub_context(agent_runner.snapshot_tasks(br))
                    finally:
                        br.close()
            plan = agent_runner.plan_with_openai(payload.instruction.strip(), context=ctx)
            summary = str(plan.get("summary") or "").strip()
            cal_json = None
            if settings_web.auth_enabled() and r.owner_email:
                cal_json = r.get_calendar_credentials_json(r.owner_email)
            if payload.scope == "dashboard":
                log = agent_runner.execute_plan(r, plan, calendar_credentials_json=cal_json)
            else:
                bid = payload.board_id
                if bid is None:
                    raise HTTPException(
                        status_code=400, detail="board_id required when scope is board"
                    )
                br = Repository(r.db_file, owner_email=r.owner_email, board_id=bid)
                try:
                    if settings_web.auth_enabled() and r.owner_email and not br.board_owned(bid):
                        raise HTTPException(status_code=404, detail="board not found")
                    if not settings_web.auth_enabled() and not br.board_exists(bid):
                        raise HTTPException(status_code=404, detail="board not found")
                    log = agent_runner.execute_plan(br, plan, calendar_credentials_json=cal_json)
                finally:
                    br.close()
            return {"summary": summary, "log": log, "raw_actions": plan.get("actions")}
        except HTTPException:
            raise
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(
                status_code=500,
                detail=f"{e}\n{traceback.format_exc()}",
            ) from e

    @app.get("/")
    def index() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(status_code=500, detail="static UI missing")
        return FileResponse(index_path)

    @app.get("/b/{board_id}")
    def board_spa(board_id: int) -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(status_code=500, detail="static UI missing")
        return FileResponse(index_path)

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


def get_static_dir() -> Path:
    return STATIC_DIR
