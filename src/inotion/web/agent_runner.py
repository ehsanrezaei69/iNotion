"""
Agent runner — DeepSeek (default) or OpenAI, streaming + tool calling (OpenAI-compatible API).
Conversation history is persisted in agent_messages table per board/user.

Provider strategy:
  - Default: deepseek (overridden by user DB setting or INOTION_DEFAULT_AI_PROVIDER env)
  - Automatic fallback: if the chosen provider fails (missing key, timeout, connection error),
    the other provider is tried automatically and the user is notified inline.
"""
from __future__ import annotations

import json
import os
from typing import Any, Generator

from inotion.repository import Repository

_PROVIDER_TIMEOUT = 90.0  # seconds — applied to both connect and read


TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "create_task",
            "description": "یک تسک جدید ایجاد می‌کند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "عنوان تسک"},
                    "body": {"type": "string", "description": "توضیحات تسک (اختیاری)"},
                    "status": {"type": "string", "enum": ["todo", "doing", "done"]},
                    "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                    "due_at": {"type": "string", "description": "تاریخ سررسید به فرمت YYYY-MM-DD (اختیاری)"},
                    "tags": {"type": "array", "items": {"type": "string"}, "description": "برچسب‌ها"},
                    "assignee_email": {"type": "string", "description": "ایمیل مسئول (اختیاری)"},
                    "recurrence": {"type": "string", "enum": ["daily", "weekly", "monthly"], "description": "تکرار (اختیاری)"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bulk_create_tasks",
            "description": "چند تسک را یک‌باره ایجاد می‌کند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                                "due_at": {"type": "string"},
                                "tags": {"type": "array", "items": {"type": "string"}},
                            },
                            "required": ["title"],
                        },
                        "description": "لیست تسک‌ها",
                    }
                },
                "required": ["items"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_task",
            "description": "یک تسک موجود را به‌روزرسانی می‌کند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer"},
                    "title": {"type": "string"},
                    "status": {"type": "string", "enum": ["todo", "doing", "done"]},
                    "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                    "due_at": {"type": "string", "description": "YYYY-MM-DD"},
                    "body": {"type": "string"},
                    "assignee_email": {"type": "string"},
                    "recurrence": {"type": "string", "enum": ["daily", "weekly", "monthly", "none"]},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "complete_task",
            "description": "وضعیت تسک را به 'done' تغییر می‌دهد.",
            "parameters": {
                "type": "object",
                "properties": {"task_id": {"type": "integer"}},
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_task",
            "description": "یک تسک را حذف می‌کند.",
            "parameters": {
                "type": "object",
                "properties": {"task_id": {"type": "integer"}},
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_subtasks",
            "description": "چند زیرتسک زیر یک تسک اصلی ایجاد می‌کند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "parent_id": {"type": "integer", "description": "شناسه تسک اصلی"},
                    "titles": {"type": "array", "items": {"type": "string"}, "description": "عنوان زیرتسک‌ها"},
                },
                "required": ["parent_id", "titles"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "filter_tasks",
            "description": "تسک‌ها را با فیلترهای ترکیبی جستجو می‌کند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": ["todo", "doing", "done", "all"]},
                    "priority": {"type": "string", "enum": ["high", "medium", "low", "all"]},
                    "tag": {"type": "string", "description": "نام برچسب"},
                    "assignee_email": {"type": "string"},
                    "due_before": {"type": "string", "description": "YYYY-MM-DD"},
                    "due_after": {"type": "string", "description": "YYYY-MM-DD"},
                    "q": {"type": "string", "description": "جستجوی متن آزاد"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reprioritize_all",
            "description": "اولویت همه تسک‌ها را بر اساس موعد سررسید مرتب می‌کند.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "summarize_progress",
            "description": "خلاصه‌ای از وضعیت تمام تسک‌ها برمی‌گرداند.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_reminder",
            "description": "یادآور برای یک تسک تنظیم می‌کند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer"},
                    "remind_at": {"type": "string", "description": "ISO datetime مثلاً 2026-04-25T09:00:00"},
                },
                "required": ["task_id", "remind_at"],
            },
        },
    },
]


def _execute_tool(name: str, args: dict[str, Any], repo: Repository) -> str:
    """Execute a tool call and return a JSON-serializable result string."""
    try:
        if name == "create_task":
            tid = repo.add_task(
                args["title"],
                body=args.get("body"),
                status=args.get("status", "todo"),
                priority=args.get("priority", "medium"),
                due_at=args.get("due_at"),
                tags=args.get("tags", []),
                assignee_email=args.get("assignee_email"),
                recurrence=args.get("recurrence"),
                actor_email="agent",
            )
            return json.dumps({"ok": True, "id": tid, "title": args["title"]}, ensure_ascii=False)

        elif name == "bulk_create_tasks":
            ids = []
            for it in args.get("items", []):
                tid = repo.add_task(
                    it["title"],
                    priority=it.get("priority", "medium"),
                    due_at=it.get("due_at"),
                    tags=it.get("tags", []),
                    actor_email="agent",
                )
                ids.append(tid)
            return json.dumps({"ok": True, "created": len(ids), "ids": ids}, ensure_ascii=False)

        elif name == "update_task":
            tid = int(args["task_id"])
            rec = args.get("recurrence")
            repo.update_task(
                tid,
                title=args.get("title"),
                body=args.get("body"),
                status=args.get("status"),
                priority=args.get("priority"),
                due_at=args.get("due_at"),
                assignee_email=args.get("assignee_email"),
                recurrence=None if rec == "none" else rec,
                actor_email="agent",
            )
            return json.dumps({"ok": True, "id": tid}, ensure_ascii=False)

        elif name == "complete_task":
            tid = int(args["task_id"])
            repo.update_task(tid, status="done", actor_email="agent")
            return json.dumps({"ok": True, "id": tid, "status": "done"}, ensure_ascii=False)

        elif name == "delete_task":
            tid = int(args["task_id"])
            ok = repo.delete_task(tid)
            return json.dumps({"ok": ok, "id": tid}, ensure_ascii=False)

        elif name == "create_subtasks":
            pid = int(args["parent_id"])
            titles = args.get("titles", [])
            ids = []
            for t in titles:
                sid = repo.add_task(
                    t, parent_id=pid, actor_email="agent"
                )
                ids.append(sid)
            return json.dumps({"ok": True, "parent_id": pid, "subtask_ids": ids}, ensure_ascii=False)

        elif name == "filter_tasks":
            results = repo.filter_tasks(
                status=args.get("status"),
                priority=args.get("priority"),
                tag=args.get("tag"),
                assignee_email=args.get("assignee_email"),
                due_before=args.get("due_before"),
                due_after=args.get("due_after"),
                q=args.get("q"),
            )
            summary = [
                {"id": r["id"], "title": r["title"], "status": r["status"],
                 "priority": r["priority"], "due_at": r["due_at"]}
                for r in results
            ]
            return json.dumps({"count": len(summary), "tasks": summary}, ensure_ascii=False)

        elif name == "reprioritize_all":
            tasks = repo.list_tasks()
            sorted_tasks = sorted(tasks, key=lambda t: (t["due_at"] or "9999", t["id"]))
            n = len(sorted_tasks)
            for i, t in enumerate(sorted_tasks):
                p = "high" if i < n // 3 else ("medium" if i < 2 * n // 3 else "low")
                if n == 1:
                    p = "medium"
                repo.update_task(t["id"], priority=p, actor_email="agent")
            return json.dumps({"ok": True, "updated": n}, ensure_ascii=False)

        elif name == "summarize_progress":
            snapshot = repo.task_snapshot()
            return json.dumps({"snapshot": snapshot}, ensure_ascii=False)

        elif name == "set_reminder":
            rid = repo.add_reminder(int(args["task_id"]), args["remind_at"])
            return json.dumps({"ok": True, "reminder_id": rid}, ensure_ascii=False)

        else:
            return json.dumps({"error": f"unknown tool: {name}"}, ensure_ascii=False)

    except Exception as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def _fallback_provider(primary: str) -> str:
    """Return the other provider when the primary one is unavailable."""
    return "openai" if primary == "deepseek" else "deepseek"


def _make_chat_client(
    provider: str,
    timeout: float = _PROVIDER_TIMEOUT,
) -> tuple[Any, str, str | None]:
    """
    Build an OpenAI SDK client. DeepSeek uses the same wire protocol (base_url override).
    Returns (client, model_id, error_message). On failure client may be a dummy; check error_message.
    """
    try:
        from openai import OpenAI
    except ImportError:
        return None, "", "openai package not installed"  # type: ignore[return-value]

    p = (provider or "deepseek").strip().lower()
    if p not in ("openai", "deepseek"):
        p = "deepseek"

    if p == "deepseek":
        key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        if not key:
            return None, "", "DEEPSEEK_API_KEY not set"
        client = OpenAI(api_key=key, base_url="https://api.deepseek.com", timeout=timeout)
        return client, "deepseek-chat", None

    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        return None, "", "OPENAI_API_KEY not set"
    return OpenAI(api_key=key, timeout=timeout), "gpt-4o-mini", None


def _is_retryable_error(exc: Exception) -> bool:
    """Return True for errors where switching provider makes sense (timeout / connection)."""
    cls_name = type(exc).__name__.lower()
    msg = str(exc).lower()
    retryable_keywords = ("timeout", "timed out", "connection", "connect", "network", "unreachable")
    return any(k in cls_name or k in msg for k in retryable_keywords)


def stream_agent(
    user_message: str,
    repo: Repository,
    board_id: int | None,
    owner_email: str,
    ai_provider: str = "deepseek",
) -> Generator[str, None, None]:
    """
    Yield SSE-formatted text chunks.
    Format: "data: <text>\\n\\n"
    Sentinel: "data: [DONE]\\n\\n"

    Automatic fallback: if the chosen provider is unavailable (missing key, timeout,
    or connection error) the other provider is tried and the user is notified inline.
    """
    client, model, err = _make_chat_client(ai_provider)
    active_provider = ai_provider

    if err:
        # Primary provider is not configured — try the other one automatically
        fallback = _fallback_provider(ai_provider)
        client, model, err2 = _make_chat_client(fallback)
        if err2:
            yield f"data: [ERROR] {err}\n\n"
            return
        notice = f"⚠️ {ai_provider} در دسترس نیست ({err})، به‌طور خودکار از {fallback} استفاده می‌شود."
        yield f"data: {notice}\\n\n\n"
        active_provider = fallback

    # load conversation history
    history = repo.load_agent_messages(board_id, owner_email, limit=40)
    repo.save_agent_message(board_id, owner_email, "user", user_message)

    snapshot = repo.task_snapshot(board_id)
    system_prompt = (
        "تو Taskflow Agent هستی — یک دستیار هوشمند مدیریت وظایف با ابزارهایی برای ایجاد، "
        "ویرایش، حذف و فیلتر کردن تسک‌ها.\n"
        "قوانین:\n"
        "- پاسخ‌ها را به فارسی بده مگر اینکه کاربر به انگلیسی صحبت کند.\n"
        "- ابزارها را ترجیح بده به جای حدس زدن.\n"
        "- بعد از هر عملیات ابزار، خلاصه‌ای کوتاه بگو چه اتفاقی افتاد.\n"
        "- وقتی کاربر می‌گوید 'امروز چی کار کنم' لیست تسک‌های high priority و in progress را بده.\n\n"
        f"تسک‌های فعلی workspace:\n{snapshot}"
    )

    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for m in history:
        messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": user_message})

    full_response = ""
    max_rounds = 6
    switched_to_fallback = active_provider != ai_provider  # already switched above if key was missing

    for _round in range(max_rounds):
        try:
            stream = client.chat.completions.create(
                model=model,
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
                stream=True,
                temperature=0.3,
            )
        except Exception as exc:  # noqa: BLE001
            if not switched_to_fallback and _is_retryable_error(exc):
                fallback = _fallback_provider(active_provider)
                fb_client, fb_model, fb_err = _make_chat_client(fallback)
                if not fb_err:
                    short_err = str(exc)[:80].replace("\n", " ")
                    notice = f"⚠️ {active_provider} خطا داد ({short_err})، به‌طور خودکار از {fallback} استفاده می‌شود."
                    yield f"data: {notice}\\n\n\n"
                    client, model, active_provider = fb_client, fb_model, fallback
                    switched_to_fallback = True
                    try:
                        stream = client.chat.completions.create(
                            model=model,
                            messages=messages,
                            tools=TOOLS,
                            tool_choice="auto",
                            stream=True,
                            temperature=0.3,
                        )
                    except Exception as exc2:  # noqa: BLE001
                        yield f"data: [ERROR] {exc2}\n\n"
                        return
                else:
                    yield f"data: [ERROR] {exc}\n\n"
                    return
            else:
                yield f"data: [ERROR] {exc}\n\n"
                return

        current_text = ""
        tool_calls_acc: dict[int, dict[str, Any]] = {}
        finish_reason = None

        for chunk in stream:
            delta = chunk.choices[0].delta if chunk.choices else None
            if delta is None:
                continue
            finish_reason = chunk.choices[0].finish_reason

            # stream text tokens
            if delta.content:
                current_text += delta.content
                full_response += delta.content
                safe = delta.content.replace("\n", "\\n")
                yield f"data: {safe}\n\n"

            # accumulate tool call fragments
            if delta.tool_calls:
                for tc in delta.tool_calls:
                    idx = tc.index
                    if idx not in tool_calls_acc:
                        tool_calls_acc[idx] = {
                            "id": tc.id or "",
                            "name": tc.function.name or "" if tc.function else "",
                            "args_str": "",
                        }
                    if tc.id:
                        tool_calls_acc[idx]["id"] = tc.id
                    if tc.function:
                        if tc.function.name:
                            tool_calls_acc[idx]["name"] = tc.function.name
                        if tc.function.arguments:
                            tool_calls_acc[idx]["args_str"] += tc.function.arguments

        if current_text:
            messages.append({"role": "assistant", "content": current_text})

        if not tool_calls_acc or finish_reason == "stop":
            break

        # execute tool calls
        tool_results: list[dict[str, Any]] = []
        assistant_tool_msg: dict[str, Any] = {
            "role": "assistant",
            "content": None,
            "tool_calls": [],
        }
        for idx in sorted(tool_calls_acc):
            tc = tool_calls_acc[idx]
            try:
                args = json.loads(tc["args_str"]) if tc["args_str"] else {}
            except json.JSONDecodeError:
                args = {}
            tool_name = tc["name"]
            tool_result = _execute_tool(tool_name, args, repo)
            notice = f"\n⚙️ [{tool_name}] → {tool_result[:120]}...\n" if len(tool_result) > 120 else f"\n⚙️ [{tool_name}] → {tool_result}\n"
            yield f"data: {notice.replace(chr(10), '\\n')}\n\n"

            assistant_tool_msg["tool_calls"].append({
                "id": tc["id"],
                "type": "function",
                "function": {"name": tool_name, "arguments": tc["args_str"]},
            })
            tool_results.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": tool_result,
            })

        messages.append(assistant_tool_msg)
        messages.extend(tool_results)

    # persist assistant reply
    if full_response.strip():
        repo.save_agent_message(board_id, owner_email, "assistant", full_response)

    yield "data: [DONE]\n\n"


def generate_daily_digest(repo: Repository, owner_email: str) -> str:
    """
    Generate a short Persian SMS digest (≤160 chars) of today's tasks using the user's chosen LLM.
    Falls back to the other provider automatically if the primary one is unavailable.
    Returns the digest text, or raises RuntimeError on failure.
    """
    prov = repo.get_ai_provider()
    client, model, err = _make_chat_client(prov)
    if err or client is None:
        fallback = _fallback_provider(prov)
        client, model, err2 = _make_chat_client(fallback)
        if err2 or client is None:
            raise RuntimeError(err or "LLM not configured")

    snapshot = repo.task_snapshot()
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "system",
                "content": (
                    "تو یک دستیار مدیریت وظایف فارسی هستی. "
                    "یک پیام کوتاه پیامکی (حداکثر ۱۶۰ کاراکتر) از وظایف امروز و فردا بساز. "
                    "فقط مهم‌ترین موارد را بیاور. با 'iNotion:' شروع کن."
                ),
            },
            {
                "role": "user",
                "content": f"وظایف workspace:\n{snapshot}\n\nخلاصه کوتاه پیامکی بساز:",
            },
        ],
        max_tokens=100,
        temperature=0.4,
    )
    text = (resp.choices[0].message.content or "").strip()
    return text[:160]
