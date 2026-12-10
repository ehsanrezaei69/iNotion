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
from inotion.web.agent_tools import TOOLS, AgentCtx, execute_tool

_PROVIDER_TIMEOUT = 90.0  # seconds — applied to both connect and read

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
    is_admin: bool = False,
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

    snap_bid = board_id if board_id and repo.board_owned(int(board_id)) else None
    snapshot = repo.task_snapshot(snap_bid)
    ctx = AgentCtx(repo=repo, identity=owner_email, board_id=snap_bid, is_admin=is_admin)
    from inotion.web import attendance as att  # noqa: PLC0415
    from inotion.web import jalali as jal  # noqa: PLC0415

    today = att.work_date_of(att.now_local())
    jy, jm = att.jalali_month_of(att.now_local())
    today_info = jal.date_info(today)
    system_prompt = (
        "تو دستیار هوشمند آینوشن هستی. از طرف کاربر لاگین‌شده کار می‌کنی و باید هر کاری را که "
        "خود کاربر در اپ می‌تواند انجام دهد با ابزارها انجام بدهی: تسک، برد، نظر، زمان، یادآور، "
        "حضور و غیاب، مرخصی، کسر کار، و تنظیمات.\n"
        "قوانین حریم و دسترسی:\n"
        "- فقط داده‌ها و بردهایی که همین کاربر به آن‌ها دسترسی دارد.\n"
        "- برد یا تسک دیگران را نشان نده و تغییر نده.\n"
        "- ساعت ورود/خروج تکی را اگر از قبل ثبت شده مستقیم عوض نکن؛ درخواست pending بساز. "
        "اولین ثبت دستی امروز می‌تواند همان لحظه اعمال شود.\n"
        "- در punch_manual همیشه work_date را بفرست و at را فقط ساعت بده، مثل 09:15. "
        "تاریخ کامل یک روز دیگر را داخل at نگذار و از پیام‌های قبلی کپی نکن. "
        "اگر تاریخ at با work_date یکی نباشد، سرور فقط ساعت را روی همان work_date ثبت می‌کند.\n"
        f"- امروز {today_info.get('weekday')} {today_info.get('label')} است و سال شمسی جاری {jy} است. "
        f"ماه جاری {jal.JALALI_MONTHS[jm - 1]} است.\n"
        "- برای ثبت یکجای روزهای یک ماه فقط یک بار import_month_hours را صدا بزن. "
        "فیلد month را بفرست و year را نفرست، مگر کاربر خودش عدد سال را نوشته باشد. "
        "شهریور بدون سال یعنی ماه ۶ از همین سال جاری، نه ۱۴۰۲ و نه ۱۴۰۳ و نه ۱۴۰۴. "
        "هر آیتم فقط day و start و end دارد. روزهای ۰ و . و خالی را اصلاً در items نگذار و برایشان ۰۰:۰۰ نساز. "
        "ساعت را به ۲۴ساعته تبدیل نکن؛ همان ۹:۴۰ و ۶:۳۰ را بفرست. تبدیل صبح و عصر با سرور است. "
        "اگر کاربر گفت جز یک روز همه ورود صبح و خروج عصر است، همان را بفرست. "
        "خط کسر مثل «-:۳۰» یعنی adjust_hours برابر -0.5 و «-۲:۳۰» یعنی -2.5.\n"
        "- بعد از این ابزار، فیلد message را عیناً برای کاربر تکرار کن. عدد را از خودت نساز و ابزار را دوباره صدا نزن.\n"
        "- کسر تکی با add_deduction و افزایش تکی با add_overtime همان لحظه اعمال می‌شود.\n"
        "- اگر کاربر خواست تاریخچه چت پاک شود، clear_chat_history را صدا بزن.\n"
        "- مرخصی و دورکاری همیشه درخواست است تا مدیر تأیید کند.\n"
        "- دورکاری بدون days ثبت نمی‌شود. هر روز بازه باید minutes داشته باشد؛ "
        "task_ids اختیاری است و فقط از تسک‌های داشبورد همین کاربر. "
        "ساعت دورکاری به خالص حضور اضافه نمی‌شود و مدیر همان جزئیات را تأیید می‌کند.\n"
        "- کاربر می‌تواند درخواست مرخصی یا اصلاح ساعت در انتظار خودش را با cancel_my_request لغو کند.\n"
        "- تأیید/رد مرخصی یا اصلاح ساعت فقط اگر کاربر مدیر حضور باشد.\n"
        "- مدیر حضور برای تقویم ماه یک همکار admin_staff_month را صدا می‌زند؛ جزئیات روزهای خودش را با آن نساز. "
        "نمای شخصی همان همکار (جمع ماه، امروز، ۱۴ روز، مرخصی و دورکاری) با admin_staff_home است.\n"
        "- مدیر حضور قانون کسر تأخیر هر همکار را با admin_list_late_rules و admin_set_late_rules تنظیم می‌کند. "
        "grace ساعت ورود است. exit_time ساعت خروج همان روز است و فقط ذخیره و نمایش می‌شود و در محاسبه اثری ندارد. "
        "کسر تأخیر از خالص ساعت کم نمی‌شود. ساعت موظف هر روز کاری ۸٫۸ ساعت است.\n"
        "- تغییر وضعیت تسک در تاریخچه همان تسک با تاریخ و ساعت ثبت می‌شود.\n"
        "- لیست‌های کانبان برای هر برد جدا هستند. نام و تعداد را با list_board_columns، "
        "rename_board_column، add_board_column، save_board_columns و delete_board_column عوض کن. "
        "ترتیب، نام و رنگ دایره هر لیست با save_board_columns است؛ color مثل #6d5ce7. "
        "هر لیست خالی، حتی پایان کار، حذف می‌شود؛ لیستِ دارای تسک و آخرین لیست حذف نمی‌شوند.\n"
        "- برچسب‌های قبلی خود کاربر با list_my_tags است و برای هر کس جدا می‌ماند. "
        "موقع برچسب زدن از همین فهرست انتخاب کن. برچسب تازه با فیلد tags تسک ذخیره می‌شود و در همین فهرست می‌ماند.\n"
        "- پاسخ را فارسی بده مگر کاربر انگلیسی حرف بزند.\n"
        "- ابزار را به حدس ترجیح بده. برای ثبت ماه، فقط همان message ابزار را بگو و شمارش را عوض نکن.\n"
        "- اگر ابزار خطا داد همان را شفاف بگو؛ دسترسی را دور نزن.\n\n"
        f"نقش: {'مدیر حضور' if is_admin else 'کارمند'}\n"
        f"تسک‌های برد جاری:\n{snapshot}"
    )

    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for m in history:
        messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": user_message})

    full_response = ""
    max_rounds = 8
    switched_to_fallback = active_provider != ai_provider  # already switched above if key was missing

    for _round in range(max_rounds):
        current_text = ""
        tool_calls_acc: dict[int, dict[str, Any]] = {}
        finish_reason = None
        try:
            stream = client.chat.completions.create(
                model=model,
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
                stream=True,
                temperature=0.3,
            )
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
        except Exception as exc:  # noqa: BLE001
            if not switched_to_fallback and _is_retryable_error(exc):
                fallback = _fallback_provider(active_provider)
                fb_client, fb_model, fb_err = _make_chat_client(fallback)
                if not fb_err:
                    short_err = str(exc)[:80].replace("\n", " ")
                    notice = (
                        f"⚠️ {active_provider} خطا داد ({short_err})، "
                        f"به‌طور خودکار از {fallback} استفاده می‌شود."
                    )
                    yield f"data: {notice}\\n\n\n"
                    client, model, active_provider = fb_client, fb_model, fallback
                    switched_to_fallback = True
                    continue
            yield f"data: [ERROR] {exc}\n\n"
            return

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
            tool_result = execute_tool(tool_name, args, ctx)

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
