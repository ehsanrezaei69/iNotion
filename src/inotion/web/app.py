from __future__ import annotations

import traceback
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from inotion.paths import default_timezone
from inotion.repository import Repository
from inotion.util_dt import parse_local_datetime
from inotion.web import agent_runner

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


class AgentPayload(BaseModel):
    instruction: str = Field(..., min_length=1)
    include_tasks: bool = True


def create_app() -> FastAPI:
    app = FastAPI(title="iNotion Web", version="0.3")

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"https?://(127\.0\.0\.1|localhost)(:\d+)?",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def repo() -> Repository:
        return Repository()

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/tasks")
    def list_tasks() -> list[dict[str, Any]]:
        r = repo()
        try:
            return r.list_tasks()
        finally:
            r.close()

    @app.post("/api/tasks")
    def create_task(payload: TaskCreate) -> dict[str, Any]:
        r = repo()
        try:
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
        finally:
            r.close()

    @app.patch("/api/tasks/{task_id}")
    def patch_task(task_id: int, payload: TaskPatch) -> dict[str, Any]:
        r = repo()
        try:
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
        finally:
            r.close()

    @app.delete("/api/tasks/{task_id}")
    def delete_task(task_id: int) -> dict[str, bool]:
        r = repo()
        try:
            if not r.delete_task(task_id):
                raise HTTPException(status_code=404, detail="not found")
            return {"ok": True}
        finally:
            r.close()

    @app.put("/api/board")
    def put_board(payload: BoardPayload) -> dict[str, str]:
        r = repo()
        try:
            board = {
                "todo": payload.todo,
                "doing": payload.doing,
                "done": payload.done,
            }
            r.apply_board(board)
            return {"status": "saved"}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        finally:
            r.close()

    @app.post("/api/agent")
    def run_agent(payload: AgentPayload) -> dict[str, Any]:
        r = repo()
        try:
            ctx = None
            if payload.include_tasks:
                ctx = agent_runner.scrub_context(agent_runner.snapshot_tasks(r))
            plan = agent_runner.plan_with_openai(payload.instruction.strip(), context=ctx)
            summary = str(plan.get("summary") or "").strip()
            log = agent_runner.execute_plan(r, plan)
            return {"summary": summary, "log": log, "raw_actions": plan.get("actions")}
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(
                status_code=500,
                detail=f"{e}\n{traceback.format_exc()}",
            ) from e
        finally:
            r.close()

    @app.get("/")
    def index() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.is_file():
            raise HTTPException(status_code=500, detail="static UI missing")
        return FileResponse(index_path)

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


def get_static_dir() -> Path:
    return STATIC_DIR
