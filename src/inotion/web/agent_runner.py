from __future__ import annotations

import json
import os
from datetime import timedelta
from typing import Any

from inotion.calendar_google import create_event, get_calendar_service_from_token_json
from inotion.paths import default_timezone
from inotion.repository import Repository
from inotion.util_dt import parse_local_datetime


def _system_prompt(tz: str) -> str:
    return f"""You are iNotion's planner agent. The user manages tasks in SQLite and may use Google Calendar.
Timezone for interpreting dates/times without offset: {tz}.

Return ONLY valid JSON (no markdown) with this shape:
{{
  "summary": "one short line in Persian describing what you did",
  "actions": [
    {{"type": "create_task", "title": "string", "status": "todo|doing|done", "tags": ["optional"], "body": null, "board_id": 0, "due_local": "YYYY-MM-DD or YYYY-MM-DD HH:MM optional"}},
    {{"type": "update_task", "id": 1, "title": null, "status": null, "body": null, "due_local": null, "clear_due": false}},
    {{"type": "delete_task", "id": 1}},
    {{"type": "create_calendar_event", "title": "string", "start_local": "YYYY-MM-DD HH:MM", "minutes": 60, "description": "", "reminder_minutes_before": [60]}}
  ]
}}

Rules:
- When the snapshot lists multiple boards (dashboard), each create_task MUST set board_id to the target board id shown in headers (### Board N: ...). Omit board_id only when a single-board context is obvious.
- Prefer create_task for new work items from a bullet list.
- For meetings, use create_calendar_event with start_local in {tz}. Set minutes (duration). 
- reminder_minutes_before is a list of minutes before start for BOTH popup and email reminders on Google Calendar (e.g. [60] = one hour before; can use [30, 60] for two reminders).
- If user says "فردا ساعت ۱۵:۳۰" interpret relative to "today" in {tz} when parsing start_local as YYYY-MM-DD HH:MM.
- Use update_task/delete_task when referring to existing ids from context.
- If no actionable items, return actions: [] and explain in summary.
- due_local is wall time in {tz}; omit field if unknown.
"""


def plan_with_openai(user_text: str, *, context: str | None = None) -> dict[str, Any]:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    try:
        from openai import OpenAI
    except ImportError as e:
        raise RuntimeError("openai package not installed; pip install 'inotion[web]'") from e

    model = os.environ.get("INOTION_AGENT_MODEL", "gpt-4.1-mini")
    client = OpenAI(api_key=api_key)
    user_block = user_text.strip()
    if context:
        user_block = f"Current tasks snapshot:\n{context}\n\nUser request:\n{user_block}"
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": _system_prompt(default_timezone())},
            {"role": "user", "content": user_block},
        ],
        response_format={"type": "json_object"},
        temperature=0.2,
    )
    raw = resp.choices[0].message.content or "{}"
    return json.loads(raw)


def _parse_reminders(raw: Any) -> list[int]:
    if raw is None:
        return [60]
    if isinstance(raw, int):
        return [max(0, raw)]
    if isinstance(raw, list):
        out: list[int] = []
        for x in raw:
            try:
                out.append(max(0, int(x)))
            except (TypeError, ValueError):
                continue
        return out or [60]
    try:
        return [max(0, int(raw))]
    except (TypeError, ValueError):
        return [60]


def execute_plan(
    repo: Repository,
    plan: dict[str, Any],
    *,
    calendar_credentials_json: str | None = None,
) -> list[str]:
    """Apply actions from LLM JSON; returns human-readable log lines."""
    log: list[str] = []
    actions = plan.get("actions")
    if not isinstance(actions, list):
        return ["خطا: actions باید آرایه باشد."]
    tz = default_timezone()
    for i, raw in enumerate(actions):
        if not isinstance(raw, dict):
            log.append(f"رد شد #{i+1}: ورودی نامعتبر")
            continue
        typ = raw.get("type")
        try:
            if typ == "create_task":
                title = str(raw.get("title") or "").strip()
                if not title:
                    log.append("create_task: عنوان خالی")
                    continue
                st = str(raw.get("status") or "todo").lower()
                if st not in ("todo", "doing", "done"):
                    st = "todo"
                tags = raw.get("tags") or []
                tags_list = [str(x).strip() for x in tags if str(x).strip()] if isinstance(tags, list) else []
                body = raw.get("body")
                body_s = None if body is None else str(body)
                due_local = raw.get("due_local")
                due_at = None
                if due_local:
                    due_at = parse_local_datetime(str(due_local).strip(), tz).isoformat()
                bid_raw = raw.get("board_id")
                bid: int | None = None
                if bid_raw is not None and str(bid_raw).strip() != "":
                    try:
                        bid = int(bid_raw)
                    except (TypeError, ValueError):
                        bid = None
                tid = repo.add_task(title, body=body_s, due_at=due_at, tags=tags_list, status=st, board_id=bid)
                log.append(f"تسک #{tid} ساخته شد: {title}")
            elif typ == "update_task":
                tid = int(raw["id"])
                title_s = None if raw.get("title") is None else str(raw["title"])
                body_s = None if raw.get("body") is None else str(raw["body"])
                st_s = None
                if raw.get("status") is not None:
                    st_s = str(raw["status"]).lower()
                    if st_s not in ("todo", "doing", "done"):
                        st_s = None
                clear_due = bool(raw.get("clear_due"))
                due_at = None
                if raw.get("due_local") and not clear_due:
                    due_at = parse_local_datetime(str(raw["due_local"]).strip(), tz).isoformat()
                has_core = any(
                    x is not None for x in (title_s, body_s, st_s, due_at)
                ) or clear_due
                if has_core:
                    repo.update_task(
                        tid,
                        title=title_s,
                        body=body_s,
                        status=st_s,
                        due_at=due_at,
                        clear_due=clear_due,
                    )
                tags = raw.get("tags")
                if isinstance(tags, list):
                    repo.set_task_tags(tid, [str(x).strip() for x in tags if str(x).strip()])
                log.append(f"update_task #{tid}")
            elif typ == "delete_task":
                tid = int(raw["id"])
                if repo.delete_task(tid):
                    log.append(f"تسک #{tid} حذف شد")
                else:
                    log.append(f"تسک #{tid} پیدا نشد")
            elif typ == "create_calendar_event":
                title = str(raw.get("title") or "").strip()
                start_local = str(raw.get("start_local") or "").strip()
                if not title or not start_local:
                    log.append("calendar: عنوان یا زمان ناقص")
                    continue
                if not calendar_credentials_json:
                    log.append(
                        "calendar: توکن تقویم ذخیره نشده — با «ادامه با Google» وارد شو تا Calendar به‌همراه لاگین ذخیره شود."
                    )
                    continue
                minutes = int(raw.get("minutes") or 45)
                desc = str(raw.get("description") or "")
                reminders = _parse_reminders(raw.get("reminder_minutes_before"))
                st_dt = parse_local_datetime(start_local, tz)
                en_dt = st_dt + timedelta(minutes=minutes)
                service, _creds = get_calendar_service_from_token_json(calendar_credentials_json)
                ev = create_event(
                    service,
                    summary=title,
                    start=st_dt,
                    end=en_dt,
                    description=desc,
                    timezone=tz,
                    reminders_minutes_before=reminders,
                )
                link = ev.get("htmlLink") or ""
                log.append(f"رویداد تقویم (+یادآوری {reminders} دقیقه قبل): {title} → {link}")
            else:
                log.append(f"نوع ناشناخته: {typ}")
        except Exception as e:  # noqa: BLE001 — surface to user log
            log.append(f"خطا در action #{i+1}: {e}")
    return log


def snapshot_tasks(repo: Repository, limit: int = 80) -> str:
    rows = repo.list_tasks()[:limit]
    lines = []
    for r in rows:
        tags = r.get("tags") or ""
        due = r.get("due_at") or ""
        lines.append(f"#{r['id']} [{r.get('status')}] {r.get('title')} | tags:{tags} | due:{due}")
    return "\n".join(lines) if lines else "(no tasks)"


def snapshot_all_boards(repo: Repository, *, limit_per_board: int = 35) -> str:
    boards = repo.list_kanban_boards()
    if not boards:
        return "(no boards)"
    parts: list[str] = []
    for b in boards:
        bid = int(b["id"])
        title = str(b.get("title") or "")
        br = Repository(repo.db_file, owner_email=repo.owner_email, board_id=bid)
        try:
            rows = br.list_tasks()[:limit_per_board]
            parts.append(f"### Board {bid}: {title}")
            if not rows:
                parts.append("(no tasks)")
            else:
                for r in rows:
                    tags = r.get("tags") or ""
                    due = r.get("due_at") or ""
                    parts.append(
                        f"  #{r['id']} [{r.get('status')}] {r.get('title')} | tags:{tags} | due:{due}"
                    )
        finally:
            br.close()
    return "\n".join(parts)


def scrub_context(text: str, max_len: int = 12000) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 20] + "\n...(truncated)"
