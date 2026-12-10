"""ابزارهای دستیار — همان دسترسی و سیاست‌های کاربر در اپ، بدون دور زدن ACL."""
from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

from fastapi import HTTPException

from inotion.repository import Repository
from inotion.web import attendance as att

_ACCENTS = {"blue", "purple", "green", "orange", "rose", "teal", "amber", "indigo"}


@dataclass
class AgentCtx:
    repo: Repository
    identity: str
    board_id: int | None
    is_admin: bool


def _j(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def _err(msg: str) -> str:
    return _j({"ok": False, "error": msg})


@contextmanager
def _board_repo(ctx: AgentCtx, board_id: int | None = None) -> Iterator[Repository]:
    bid = board_id if board_id is not None else ctx.board_id
    if bid is None:
        yield ctx.repo
        return
    if not ctx.repo.board_owned(int(bid)):
        raise PermissionError("به این برد دسترسی ندارید")
    extra = Repository(owner_email=ctx.identity, board_id=int(bid))
    try:
        yield extra
    finally:
        extra.close()


def _resolve_task(ctx: AgentCtx, task_id: int) -> tuple[dict[str, Any], Repository, bool]:
    """برمی‌گرداند (task, repo, must_close). اگر دسترسی نباشد PermissionError."""
    tid = int(task_id)
    row = ctx.repo._conn.execute(  # noqa: SLF001
        "SELECT id, board_id, owner_email FROM tasks WHERE id = ?", (tid,)
    ).fetchone()
    if not row:
        raise PermissionError("تسک یافت نشد")
    bid = int(row["board_id"]) if row["board_id"] is not None else None
    if bid is None or not ctx.repo.board_owned(bid):
        raise PermissionError("به این تسک دسترسی ندارید")
    r = Repository(owner_email=ctx.identity, board_id=bid)
    task = r.get_task(tid)
    if not task:
        r.close()
        raise PermissionError("به این تسک دسترسی ندارید")
    return task, r, True


TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "create_task",
            "description": "تسک جدید در برد جاری (یا برد مشخص‌شده‌ای که کاربر به آن دسترسی دارد) می‌سازد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "body": {"type": "string"},
                    "status": {
                        "type": "string",
                        "description": "کلید لیست همین برد. پیش‌فرض todo، doing، done. برای لیست سفارشی اول list_board_columns.",
                    },
                    "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                    "due_at": {"type": "string", "description": "YYYY-MM-DD"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "assignee_email": {"type": "string"},
                    "recurrence": {"type": "string", "enum": ["daily", "weekly", "monthly"]},
                    "remind_at": {
                        "type": "string",
                        "description": "زمان یادآور به وقت محلی تهران، مثلاً 2026-09-22T09:00",
                    },
                    "board_id": {"type": "integer"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bulk_create_tasks",
            "description": "چند تسک یک‌باره در برد جاری می‌سازد.",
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
            "description": "ویرایش تسکی که کاربر به برد آن دسترسی دارد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer"},
                    "title": {"type": "string"},
                    "status": {
                        "type": "string",
                        "description": "کلید لیست همین برد. پیش‌فرض todo، doing، done. برای لیست سفارشی اول list_board_columns.",
                    },
                    "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                    "due_at": {"type": "string"},
                    "body": {"type": "string"},
                    "assignee_email": {"type": "string"},
                    "recurrence": {"type": "string", "enum": ["daily", "weekly", "monthly", "none"]},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "remind_at": {
                        "type": "string",
                        "description": "زمان یادآور محلی تهران؛ رشته خالی برای حذف یادآور",
                    },
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_board_columns",
            "description": "لیست‌های کانبان همین برد را برمی‌گرداند: کلید، نام، تعداد تسک و اینکه لیست پایان کار است یا نه.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_board_column",
            "description": "یک لیست جدید به کانبان برد جاری اضافه می‌کند. حداکثر ۸ لیست. نام تکراری قبول نمی‌شود.",
            "parameters": {
                "type": "object",
                "properties": {"title": {"type": "string", "description": "نام لیست، تا ۴۰ نویسه"}},
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rename_board_column",
            "description": "نام یک لیست کانبان برد جاری را عوض می‌کند. key را از list_board_columns بگیر.",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "title": {"type": "string"},
                },
                "required": ["key", "title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_board_columns",
            "description": (
                "نام و ترتیب همه لیست‌های کانبان برد جاری را یک‌جا ذخیره می‌کند. "
                "items باید همه کلیدهای فعلی را داشته باشد، به ترتیبی که باید دیده شوند. "
                "جابه‌جایی دو نام با هم هم با همین ابزار انجام می‌شود."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "key": {"type": "string"},
                                "title": {"type": "string"},
                                "color": {"type": "string", "description": "رنگ دایره لیست مثل #6d5ce7. اگر نفرستی رنگ قبلی می‌ماند."},
                            },
                            "required": ["key", "title"],
                        },
                    },
                },
                "required": ["items"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_board_column",
            "description": (
                "لیست خالی کانبان را حذف می‌کند، حتی اگر لیست پایان کار باشد. "
                "لیستی که تسکِ اصلی دارد حذف نمی‌شود. آخرین لیست برد هم حذف نمی‌شود."
            ),
            "parameters": {
                "type": "object",
                "properties": {"key": {"type": "string"}},
                "required": ["key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "complete_task",
            "description": "وضعیت تسک را انجام‌شده می‌کند.",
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
            "description": "حذف تسکی که کاربر به برد آن دسترسی دارد.",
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
            "description": "زیرتسک زیر یک تسک اصلی می‌سازد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "parent_id": {"type": "integer"},
                    "titles": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["parent_id", "titles"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_comment",
            "description": "نظر روی تسک می‌گذارد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer"},
                    "body": {"type": "string"},
                },
                "required": ["task_id", "body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "log_time",
            "description": "ثبت زمان کار روی تسک (دقیقه).",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer"},
                    "minutes": {"type": "integer"},
                    "note": {"type": "string"},
                },
                "required": ["task_id", "minutes"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_reminder",
            "description": (
                "یادآور تسک را تنظیم می‌کند (جایگزین یادآور قبلی). "
                "زمان به وقت محلی تهران: YYYY-MM-DDTHH:MM. وقتی موعد برسد اعلان می‌آید."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer"},
                    "remind_at": {
                        "type": "string",
                        "description": "زمان محلی تهران مثلاً 2026-09-22T09:00",
                    },
                },
                "required": ["task_id", "remind_at"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clear_reminder",
            "description": "یادآور ثبت‌نشدهٔ تسک را حذف می‌کند.",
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
            "name": "filter_tasks",
            "description": "جستجو و فیلتر تسک‌های بردهای در دسترس کاربر.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "description": "کلید لیست، یا all برای همه. پیش‌فرض todo، doing، done.",
                    },
                    "priority": {"type": "string", "enum": ["high", "medium", "low", "all"]},
                    "tag": {"type": "string"},
                    "assignee_email": {"type": "string"},
                    "due_before": {"type": "string"},
                    "due_after": {"type": "string"},
                    "q": {"type": "string"},
                    "board_id": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "summarize_progress",
            "description": "خلاصه وضعیت تسک‌های برد جاری (نه برد دیگران).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_boards",
            "description": "لیست بردهایی که کاربر مالک یا عضو آن‌هاست.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_board",
            "description": "برد جدید برای خود کاربر می‌سازد.",
            "parameters": {
                "type": "object",
                "properties": {"title": {"type": "string"}},
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "share_board",
            "description": "اشتراک برد با عضو تیم. فقط مالک برد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "board_id": {"type": "integer"},
                    "user": {"type": "string", "description": "ایمیل یا موبایل عضو"},
                    "role": {"type": "string", "enum": ["viewer", "editor"]},
                },
                "required": ["user"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "attendance_status",
            "description": "وضعیت حضور امروز، ماه، مرخصی‌ها و درخواست‌های در انتظار خود کاربر.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_in_live",
            "description": "ورود زنده برای همین لحظه (فقط امروز).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_out_live",
            "description": "خروج زنده برای همین لحظه.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "punch_manual",
            "description": (
                "ثبت دستی ورود یا خروج. برای امروز اگر اولین ثبت باشد اعمال می‌شود؛ "
                "اگر ساعت قبلی وجود داشته باشد یا تاریخ آینده باشد، درخواست برای تأیید مدیر ثبت می‌شود. "
                "تغییر مستقیم ساعت ثبت‌شده بدون درخواست ممکن نیست. "
                "work_date روز مورد نظر است. at فقط ساعت همان روز است، مثل 09:15. "
                "تاریخ روز دیگری را داخل at کپی نکن؛ اگر کپی شود سرور همان ساعت را روی work_date می‌نویسد."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["in", "out"]},
                    "at": {"type": "string", "description": "فقط ساعت محلی مثل 09:15 یا 19:00. تاریخ نگذار."},
                    "work_date": {"type": "string", "description": "روز کاری، میلادی YYYY-MM-DD یا شمسی YYYY-MM-DD"},
                    "reason": {"type": "string"},
                },
                "required": ["kind", "at"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "import_month_hours",
            "description": (
                "ثبت یکجای ساعت شروع و پایان روزهای یک ماه. "
                "سال را نفرست مگر کاربر خودش عدد سال را نوشته باشد. "
                "اگر فقط اسم ماه را گفت، month همان ماه است و سال را سرور از امروز می‌گذارد. "
                "هر روز فقط day عددی است، نه تاریخ کامل. روزهای ۰ و . و خالی را در items نگذار؛ اگر بگذاری ثبت نمی‌شوند. "
                "ساعت را همان‌طور که کاربر نوشته بفرست، بدون تبدیل AM/PM. سرور ورود را صبح و خروج را بعدازظهر می‌گذارد، "
                "مگر روزی که کاربر گفته هر دو بعدازظهرند (مثل ۴:۲۰ تا ۷). "
                "adjust_hours منفی کسر است (نیم‌ساعت = -0.5 و ۲:۳۰ = -2.5) و مثبت افزایش. "
                "این ابزار را برای یک درخواست فقط یک بار صدا بزن. پاسخ را عیناً از فیلد message بگو و عدد دیگری نساز."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "month": {
                        "type": "string",
                        "description": "نام یا شماره ماه. شهریور یعنی 6. سال را داخل این فیلد ننویس.",
                    },
                    "year": {
                        "type": "integer",
                        "description": "فقط اگر کاربر عدد سال را نوشته باشد. در غیر این صورت حذف شود.",
                    },
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "day": {"type": "integer", "description": "شماره روز در همان ماه، مثل 1 تا 31"},
                                "date": {"type": "string", "description": "فقط در صورت ضرورت. سال غلط باعث رد شدن کل درخواست می‌شود."},
                                "start": {"type": "string", "description": "ساعت شروع همان‌طور که نوشته شده، مثل 9:40"},
                                "end": {"type": "string", "description": "ساعت پایان همان‌طور که نوشته شده، مثل 6:30"},
                                "adjust_hours": {
                                    "type": "number",
                                    "description": "۰ یعنی بدون کسر و افزایش. منفی کسر، مثبت افزایش.",
                                },
                            },
                            "required": ["day", "start", "end"],
                        },
                    }
                },
                "required": ["month", "items"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_overtime",
            "description": "افزایش ساعت کاری همان روز — بلافاصله به خالص اضافه می‌شود و نیاز به تأیید مدیر ندارد. اول باید ورود ثبت شده باشد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "minutes": {"type": "integer", "description": "دقیقه. اگر کاربر به ساعت گفت تبدیل کن: ۲ ساعت = 120"},
                    "reason": {"type": "string"},
                    "work_date": {"type": "string"},
                },
                "required": ["minutes", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clear_chat_history",
            "description": "پاک کردن تاریخچهٔ گفتگوی دستیار برای همین کاربر. تسک و حضور را پاک نمی‌کند.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_deduction",
            "description": "کسر کار — بلافاصله اعمال می‌شود و نیاز به تأیید مدیر ندارد.",
            "parameters": {
                "type": "object",
                "properties": {
                    "minutes": {"type": "integer", "description": "دقیقه. اگر کاربر به ساعت گفت تبدیل کن: ۲ ساعت = 120"},
                    "reason": {"type": "string"},
                    "work_date": {"type": "string"},
                },
                "required": ["minutes", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_leave",
            "description": (
                "ثبت درخواست مرخصی یا دورکاری (pending تا تأیید مدیر). "
                "برای دورکاری فیلد days اجباری است: هر روز بازه یک date و minutes. "
                "task_ids اختیاری و فقط از تسک‌های داشبورد همین کاربر. "
                "ساعت دورکاری به خالص حضور اضافه نمی‌شود."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "leave_type": {"type": "string", "enum": ["daily", "hourly", "sick", "remote"]},
                    "start_date": {"type": "string"},
                    "end_date": {"type": "string"},
                    "start_time": {"type": "string"},
                    "end_time": {"type": "string"},
                    "minutes": {"type": "integer"},
                    "reason": {"type": "string"},
                    "days": {
                        "type": "array",
                        "description": "فقط دورکاری. برای هر روز: date، minutes، و task_ids اختیاری.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "date": {"type": "string"},
                                "minutes": {"type": "integer"},
                                "task_ids": {"type": "array", "items": {"type": "integer"}},
                            },
                            "required": ["date", "minutes"],
                        },
                    },
                },
                "required": ["leave_type", "start_date", "end_date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_my_requests",
            "description": "وضعیت درخواست‌های مرخصی و اصلاح ساعت خود کاربر (قابل لغو با cancel_my_request).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_my_request",
            "description": (
                "لغو درخواست مرخصی یا اصلاح ساعت در انتظار که خود کاربر ثبت کرده است. "
                "درخواست تأیید یا رد شده قابل لغو نیست."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["leave", "correction", "hour"]},
                    "request_id": {"type": "integer"},
                },
                "required": ["kind", "request_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "admin_review_leave",
            "description": (
                "تأیید یا رد مرخصی یا دورکاری. فقط مدیر حضور. "
                "برای دورکاری، پاسخ شامل ساعت هر روز و تسک‌های وصل‌شده است."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "leave_id": {"type": "integer"},
                    "status": {"type": "string", "enum": ["approved", "rejected"]},
                },
                "required": ["leave_id", "status"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "admin_review_correction",
            "description": "تأیید یا رد درخواست اصلاح ساعت. فقط مدیر حضور.",
            "parameters": {
                "type": "object",
                "properties": {
                    "correction_id": {"type": "integer"},
                    "status": {"type": "string", "enum": ["approved", "rejected"]},
                },
                "required": ["correction_id", "status"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "admin_list_late_rules",
            "description": (
                "قانون کسر تأخیر همه همکاران را برمی‌گرداند: برای هر روز هفته روشن یا خاموش، "
                "و ساعت شروع کسر. فقط مدیر حضور. شماره تلفن برنمی‌گردد."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "admin_set_late_rules",
            "description": (
                "قانون کسر تأخیر یک همکار را برای روزهای داده‌شده ذخیره می‌کند. فقط مدیر حضور. "
                "user نام همکار است. هر آیتم days یک روز است: weekday یکی از شنبه، یکشنبه، دوشنبه، "
                "سه‌شنبه، چهارشنبه، پنجشنبه، جمعه. enabled یعنی آن روز کسر تأخیر حساب شود. "
                "grace ساعت ورود و شروع کسر مثل 09:00. exit_time ساعت خروج همان روز است و فقط ذخیره می‌شود؛ "
                "در تأخیر، کسر و خالص اثری ندارد. اگر exit_time نفرستید، ساعت خروج قبلی همان روز می‌ماند. "
                "روزهایی که در days نیستند عوض نمی‌شوند. کسر تأخیر از خالص ساعت کم نمی‌شود."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "user": {"type": "string", "description": "نام همکار"},
                    "days": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "weekday": {"type": "string"},
                                "enabled": {"type": "boolean"},
                                "grace": {"type": "string"},
                                "exit_time": {
                                    "type": "string",
                                    "description": "ساعت خروج همان روز، مثل 18:00. فقط ذخیره و نمایش.",
                                },
                            },
                            "required": ["weekday", "enabled"],
                        },
                    },
                },
                "required": ["user", "days"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "admin_staff_home",
            "description": (
                "نمای شخصی حضور یک همکار، همان جمع ماه و وضعیت امروز و ۱۴ روز اخیر و مرخصی و دورکاری که خودش می‌بیند. "
                "فقط مدیر حضور. user نام یا ایمیل صاحب برد است. این ابزار چیزی ثبت نمی‌کند."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "user": {"type": "string", "description": "نام یا ایمیل همکار"},
                },
                "required": ["user"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "admin_staff_month",
            "description": (
                "تقویم حضور یک همکار برای یک ماه شمسی، همان جزئیات گزارش تیم: "
                "ورود، خروج، کسر، افزایش و خالص هر روز. فقط مدیر حضور. "
                "user نام یا موبایل همکار است. year و month را نفرست مگر کاربر خودش ماه یا سال را گفته باشد."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "user": {"type": "string", "description": "نام یا موبایل همکار"},
                    "year": {"type": "integer", "description": "سال شمسی، فقط اگر کاربر نوشته باشد"},
                    "month": {"type": "integer", "description": "شماره ماه شمسی ۱ تا ۱۲"},
                },
                "required": ["user"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "admin_review_hour",
            "description": "تأیید یا رد درخواست کسر یا اضافه‌کار یک روز. فقط مدیر حضور.",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {"type": "integer"},
                    "status": {"type": "string", "enum": ["approved", "rejected"]},
                },
                "required": ["request_id", "status"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_settings",
            "description": "تغییر تنظیمات خود کاربر: مدل هوش مصنوعی، تم، رنگ پایه، تراکم، پس‌زمینه.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ai_provider": {"type": "string", "enum": ["deepseek", "openai"]},
                    "theme": {"type": "string", "enum": ["light", "dark"]},
                    "accent": {
                        "type": "string",
                        "enum": ["blue", "purple", "green", "orange", "rose", "teal", "amber", "indigo"],
                    },
                    "density": {"type": "string", "enum": ["comfortable", "compact"]},
                    "bg": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_settings",
            "description": "خواندن تنظیمات فعلی کاربر.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_task",
            "description": "جزئیات یک تسک که کاربر به برد آن دسترسی دارد، شامل روزهای دورکاری وصل‌شده.",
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
            "name": "list_users",
            "description": "جستجوی اعضای نام‌دار تیم برای مسئول‌کردن یا اشتراک برد. اطلاعات برد دیگران برنمی‌گردد.",
            "parameters": {
                "type": "object",
                "properties": {"q": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_board",
            "description": "حذف برد. فقط مالک برد؛ آخرین برد حذف نمی‌شود.",
            "parameters": {
                "type": "object",
                "properties": {"board_id": {"type": "integer"}},
                "required": ["board_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_board_members",
            "description": "اعضای بردی که کاربر به آن دسترسی دارد.",
            "parameters": {
                "type": "object",
                "properties": {"board_id": {"type": "integer"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "unshare_board",
            "description": "حذف اشتراک برد. فقط مالک.",
            "parameters": {
                "type": "object",
                "properties": {
                    "board_id": {"type": "integer"},
                    "user": {"type": "string"},
                },
                "required": ["user"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "my_overview",
            "description": "خلاصه کار خود کاربر: امروز، ورودی، وظایف من، حضور امروز.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_my_tags",
            "description": "برچسب‌های ذخیره‌شدهٔ همین کاربر از همهٔ بردها، برای انتخاب سریع. q اختیاری است و داخل نام جستجو می‌کند.",
            "parameters": {
                "type": "object",
                "properties": {
                    "q": {"type": "string", "description": "بخشی از نام برچسب"},
                },
            },
        },
    },
]


def _punch(ctx: AgentCtx, kind: str, source: str, at: str | None = None, work_date: str | None = None, reason: str | None = None) -> str:
    from inotion.web.attendance_routes import apply_user_punch

    try:
        out = apply_user_punch(
            ctx.repo,
            ctx.identity,
            kind=kind,  # type: ignore[arg-type]
            source=source,  # type: ignore[arg-type]
            at=at,
            work_date=work_date,
            reason=reason,
            admin=ctx.is_admin,
        )
        return _j(out)
    except HTTPException as e:
        detail = e.detail if isinstance(e.detail, str) else str(e.detail)
        return _err(detail)


def execute_tool(name: str, args: dict[str, Any], ctx: AgentCtx) -> str:
    try:
        return _execute(name, args or {}, ctx)
    except PermissionError as e:
        return _err(str(e))
    except HTTPException as e:
        detail = e.detail if isinstance(e.detail, str) else str(e.detail)
        return _err(detail)
    except Exception as exc:  # noqa: BLE001
        return _err(str(exc))


def _execute(name: str, args: dict[str, Any], ctx: AgentCtx) -> str:
    if name == "create_task":
        with _board_repo(ctx, args.get("board_id")) as r:
            tid = r.add_task(
                args["title"],
                body=args.get("body"),
                status=args.get("status", "todo"),
                priority=args.get("priority", "medium"),
                due_at=args.get("due_at"),
                tags=args.get("tags", []),
                assignee_email=args.get("assignee_email"),
                recurrence=args.get("recurrence"),
                actor_email=ctx.identity,
            )
            rid = None
            if args.get("remind_at"):
                rid = r.add_reminder(tid, str(args["remind_at"]))
            out: dict[str, Any] = {"ok": True, "id": tid, "title": args["title"]}
            if rid is not None:
                out["reminder_id"] = rid
            return _j(out)

    if name == "bulk_create_tasks":
        ids = []
        with _board_repo(ctx) as r:
            for it in args.get("items", []):
                ids.append(
                    r.add_task(
                        it["title"],
                        priority=it.get("priority", "medium"),
                        due_at=it.get("due_at"),
                        tags=it.get("tags", []),
                        actor_email=ctx.identity,
                    )
                )
        return _j({"ok": True, "created": len(ids), "ids": ids})

    if name == "update_task":
        _task, r, close = _resolve_task(ctx, int(args["task_id"]))
        try:
            rec = args.get("recurrence")
            r.update_task(
                int(args["task_id"]),
                title=args.get("title"),
                body=args.get("body"),
                status=args.get("status"),
                priority=args.get("priority"),
                due_at=args.get("due_at"),
                assignee_email=args.get("assignee_email"),
                recurrence=None if rec == "none" else rec,
                actor_email=ctx.identity,
            )
            if "tags" in args and args["tags"] is not None:
                r.set_task_tags(int(args["task_id"]), [str(t).strip() for t in args["tags"] if str(t).strip()])
            if "remind_at" in args:
                raw = args.get("remind_at")
                if raw in (None, ""):
                    r.clear_unsent_reminders(int(args["task_id"]))
                else:
                    r.add_reminder(int(args["task_id"]), str(raw))
            return _j({"ok": True, "id": int(args["task_id"])})
        finally:
            if close:
                r.close()

    if name == "list_board_columns":
        if not ctx.board_id:
            return _err("بردی انتخاب نشده")
        with _board_repo(ctx) as r:
            return _j({"columns": r.list_board_columns(int(ctx.board_id))})

    if name == "add_board_column":
        if not ctx.board_id:
            return _err("بردی انتخاب نشده")
        with _board_repo(ctx) as r:
            try:
                col = r.add_board_column(int(ctx.board_id), str(args.get("title") or ""))
            except ValueError as e:
                return _err(str(e))
            return _j({"ok": True, "column": col})

    if name == "rename_board_column":
        if not ctx.board_id:
            return _err("بردی انتخاب نشده")
        with _board_repo(ctx) as r:
            try:
                col = r.rename_board_column(
                    int(ctx.board_id), str(args.get("key") or ""), str(args.get("title") or "")
                )
            except ValueError as e:
                return _err(str(e))
            return _j({"ok": True, "column": col})

    if name == "save_board_columns":
        if not ctx.board_id:
            return _err("بردی انتخاب نشده")
        with _board_repo(ctx) as r:
            try:
                cols = r.save_board_columns(int(ctx.board_id), list(args.get("items") or []))
            except ValueError as e:
                return _err(str(e))
            return _j({"ok": True, "columns": cols})

    if name == "delete_board_column":
        if not ctx.board_id:
            return _err("بردی انتخاب نشده")
        with _board_repo(ctx) as r:
            try:
                r.delete_board_column(int(ctx.board_id), str(args.get("key") or ""))
            except ValueError as e:
                return _err(str(e))
            return _j({"ok": True})

    if name == "complete_task":
        _task, r, close = _resolve_task(ctx, int(args["task_id"]))
        try:
            r.update_task(int(args["task_id"]), status="done", actor_email=ctx.identity)
            return _j({"ok": True, "id": int(args["task_id"]), "status": "done"})
        finally:
            if close:
                r.close()

    if name == "delete_task":
        _task, r, close = _resolve_task(ctx, int(args["task_id"]))
        try:
            ok = r.delete_task(int(args["task_id"]))
            return _j({"ok": ok, "id": int(args["task_id"])})
        finally:
            if close:
                r.close()

    if name == "create_subtasks":
        _task, r, close = _resolve_task(ctx, int(args["parent_id"]))
        try:
            ids = [r.add_task(t, parent_id=int(args["parent_id"]), actor_email=ctx.identity) for t in args.get("titles", [])]
            return _j({"ok": True, "parent_id": int(args["parent_id"]), "subtask_ids": ids})
        finally:
            if close:
                r.close()

    if name == "add_comment":
        _task, r, close = _resolve_task(ctx, int(args["task_id"]))
        try:
            cid = r.add_comment(int(args["task_id"]), ctx.identity, str(args["body"]).strip())
            return _j({"ok": True, "comment_id": cid})
        finally:
            if close:
                r.close()

    if name == "log_time":
        _task, r, close = _resolve_task(ctx, int(args["task_id"]))
        try:
            minutes = int(args["minutes"])
            if minutes < 1 or minutes > 24 * 60:
                return _err("مدت زمان نامعتبر است")
            lid = r.add_time_log(int(args["task_id"]), ctx.identity, minutes, args.get("note"))
            return _j({"ok": True, "time_log_id": lid, "minutes": minutes})
        finally:
            if close:
                r.close()

    if name == "set_reminder":
        _task, r, close = _resolve_task(ctx, int(args["task_id"]))
        try:
            rid = r.add_reminder(int(args["task_id"]), args["remind_at"])
            return _j({"ok": True, "reminder_id": rid, "remind_at": args["remind_at"]})
        finally:
            if close:
                r.close()

    if name == "clear_reminder":
        _task, r, close = _resolve_task(ctx, int(args["task_id"]))
        try:
            n = r.clear_unsent_reminders(int(args["task_id"]))
            return _j({"ok": True, "cleared": n})
        finally:
            if close:
                r.close()

    if name == "filter_tasks":
        bid = args.get("board_id")
        if bid is not None and not ctx.repo.board_owned(int(bid)):
            return _err("به این برد دسترسی ندارید")
        st = args.get("status")
        pr = args.get("priority")
        results = ctx.repo.filter_tasks(
            status=None if st in (None, "all") else st,
            priority=None if pr in (None, "all") else pr,
            tag=args.get("tag"),
            assignee_email=args.get("assignee_email"),
            due_before=args.get("due_before"),
            due_after=args.get("due_after"),
            q=args.get("q"),
            board_id=int(bid) if bid is not None else ctx.board_id,
        )
        summary = [
            {"id": r["id"], "title": r["title"], "status": r["status"], "priority": r["priority"], "due_at": r["due_at"]}
            for r in results[:40]
        ]
        return _j({"count": len(results), "tasks": summary})

    if name == "summarize_progress":
        if ctx.board_id is not None and not ctx.repo.board_owned(ctx.board_id):
            return _err("به این برد دسترسی ندارید")
        return _j({"snapshot": ctx.repo.task_snapshot(ctx.board_id)})

    if name == "list_boards":
        boards = [
            {"id": b["id"], "title": b["title"], "role": b.get("role"), "task_count": b.get("task_count")}
            for b in ctx.repo.list_kanban_boards()
        ]
        return _j({"boards": boards})

    if name == "create_board":
        title = str(args.get("title") or "").strip()
        if not title:
            return _err("عنوان برد لازم است")
        bid = ctx.repo.create_kanban_board(title)
        return _j({"ok": True, "id": bid, "title": title})

    if name == "share_board":
        bid = int(args.get("board_id") or ctx.board_id or 0)
        if not bid:
            return _err("برد مشخص نیست")
        if not ctx.repo.is_board_owner(bid):
            return _err("فقط مالک برد می‌تواند اشتراک بگذارد")
        user = str(args.get("user") or "").strip().lower()
        role = args.get("role") or "editor"
        matches = ctx.repo.list_users(q=user, limit=20, named_only=True)
        identity = next(
            (
                (u.get("identity") or u.get("email") or "").strip().lower()
                for u in matches
                if (u.get("identity") or u.get("email") or "").strip().lower() == user
            ),
            None,
        )
        if not identity:
            return _err("کاربر پیدا نشد — فقط اعضای نام‌دار تیم")
        ctx.repo.share_board(bid, identity, role)
        return _j({"ok": True, "board_id": bid, "user": identity, "role": role})

    if name == "attendance_status":
        ident = ctx.identity
        today = att.work_date_of(att.now_local())
        day = ctx.repo.get_attendance_day(ident, today)
        leaves = ctx.repo.list_leave_requests(identity=ident, limit=15)
        pending = ctx.repo.list_attendance_corrections(identity=ident, status="pending", limit=15)
        now = att.now_local()
        jy, jm = att.jalali_month_of(now)
        month_meta = att.month_expected(jy, jm, jalali=True)
        return _j({
            "today": today,
            "is_admin": ctx.is_admin,
            "day": day,
            "month_label": month_meta.get("label"),
            "pending_leaves": [x for x in leaves if x.get("status") == "pending"],
            "recent_leaves": leaves[:8],
            "pending_corrections": pending,
        })

    if name == "check_in_live":
        return _punch(ctx, "in", "live")

    if name == "check_out_live":
        return _punch(ctx, "out", "live")

    if name == "punch_manual":
        kind = args.get("kind")
        if kind not in ("in", "out"):
            return _err("kind باید in یا out باشد")
        return _punch(ctx, kind, "manual", args.get("at"), args.get("work_date"), args.get("reason"))

    if name == "import_month_hours":
        items = args.get("items") or []
        if not isinstance(items, list) or not items:
            return _err("لیست روزها خالی است")
        if len(items) > 40:
            return _err("حداکثر ۴۰ روز در هر بار")
        try:
            return _j(att.queue_declared_days(
                ctx.repo,
                ctx.identity,
                items,
                year=args.get("year"),
                month=args.get("month"),
            ))
        except (ValueError, KeyError, TypeError) as e:
            return _err(str(e))

    if name == "add_deduction":
        ident = ctx.identity
        minutes = int(args["minutes"])
        if minutes < 1 or minutes > 720:
            return _err("دقیقه کسر نامعتبر است")
        wd = args.get("work_date") or att.work_date_of(att.now_local())
        day = ctx.repo.add_attendance_deduction(
            ident, wd, minutes=minutes, reason=str(args["reason"]), source="manual"
        )
        return _j({"ok": True, "applied": True, "day": day, "message": "کسر کار بلافاصله اعمال شد"})

    if name == "add_overtime":
        minutes = int(args["minutes"])
        if minutes < 1 or minutes > 720:
            return _err("دقیقه افزایش نامعتبر است")
        wd = args.get("work_date") or att.work_date_of(att.now_local())
        try:
            day = ctx.repo.add_attendance_overtime(
                ctx.identity, wd, minutes=minutes, reason=str(args["reason"])
            )
        except ValueError as e:
            return _err(str(e))
        return _j({"ok": True, "applied": True, "day": day, "message": "افزایش ساعت بلافاصله اعمال شد"})

    if name == "clear_chat_history":
        removed = ctx.repo.clear_agent_messages(ctx.board_id, ctx.identity)
        return _j({"ok": True, "removed": removed, "message": "تاریخچه گفتگو پاک شد"})

    if name == "request_leave":
        start = args["start_date"]
        end = args["end_date"]
        if end < start:
            return _err("تاریخ پایان از شروع کوچک‌تر است")
        lt = args.get("leave_type") or "daily"
        if lt == "hourly" and not args.get("minutes"):
            return _err("برای مرخصی ساعتی مدت دقیقه لازم است")
        remote_days = None
        if lt == "remote":
            try:
                remote_days = att.normalize_remote_days(start, end, args.get("days") or [])
            except ValueError as e:
                return _err(str(e))
        existing = ctx.repo.list_leave_requests(identity=ctx.identity, limit=40)
        dup = [
            x for x in existing
            if x.get("status") == "pending"
            and str(x.get("start_date")) == start
            and str(x.get("end_date")) == end
            and str(x.get("leave_type") or "") == lt
        ]
        if dup:
            return _j({
                "ok": True,
                "pending": True,
                "already_submitted": True,
                "count": len(dup),
                "leave": dup[0],
                "message": "این درخواست مرخصی از قبل ثبت شده و منتظر تأیید مدیر است",
            })
        try:
            row = ctx.repo.create_leave_request(
                ctx.identity,
                leave_type=lt,
                start_date=start,
                end_date=end,
                start_time=args.get("start_time"),
                end_time=args.get("end_time"),
                minutes=args.get("minutes"),
                reason=args.get("reason"),
                remote_days=remote_days,
            )
        except ValueError as e:
            return _err(str(e))
        message = (
            "درخواست دورکاری ثبت شد و منتظر تأیید مدیر است"
            if lt == "remote"
            else "درخواست مرخصی ثبت شد و منتظر تأیید مدیر است"
        )
        return _j({
            "ok": True,
            "pending": True,
            "leave": row,
            "message": message,
        })

    if name == "list_my_requests":
        leaves = ctx.repo.list_leave_requests(identity=ctx.identity, limit=30)
        corrs = ctx.repo.list_attendance_corrections(identity=ctx.identity, limit=30)
        hours = ctx.repo.list_hour_requests(identity=ctx.identity, status="pending", limit=40)
        return _j({
            "leaves": leaves,
            "corrections": corrs,
            "hour_requests": hours,
            "pending_leave_count": sum(1 for x in leaves if x.get("status") == "pending"),
            "pending_correction_count": sum(1 for x in corrs if x.get("status") == "pending"),
            "pending_hour_count": len(hours),
        })

    if name == "cancel_my_request":
        kind = str(args.get("kind") or "").strip()
        rid = int(args["request_id"])
        if kind == "leave":
            row = ctx.repo.cancel_own_leave_request(rid, ctx.identity)
            if not row:
                return _err("مرخصی یافت نشد")
            return _j({"ok": True, "cancelled": True, "kind": "leave", "leave": row})
        if kind == "correction":
            row = ctx.repo.cancel_own_attendance_correction(rid, ctx.identity)
            if not row:
                return _err("درخواست اصلاح یافت نشد")
            return _j({"ok": True, "cancelled": True, "kind": "correction", "correction": row})
        if kind == "hour":
            ok = ctx.repo.delete_pending_hour_request(rid, ctx.identity)
            if not ok:
                return _err("درخواست کسر یا اضافه‌کار یافت نشد")
            return _j({"ok": True, "cancelled": True, "kind": "hour", "request_id": rid})
        return _err("kind باید leave یا correction یا hour باشد")

    if name == "admin_review_leave":
        if not ctx.is_admin:
            return _err("فقط مدیر حضور می‌تواند مرخصی را بررسی کند")
        row = ctx.repo.set_leave_status(int(args["leave_id"]), args["status"], ctx.identity)
        if not row:
            return _err("مرخصی یافت نشد")
        return _j({"ok": True, "leave": row})

    if name == "admin_review_correction":
        if not ctx.is_admin:
            return _err("فقط مدیر حضور می‌تواند اصلاح ساعت را بررسی کند")
        row = ctx.repo.set_attendance_correction_status(int(args["correction_id"]), args["status"], ctx.identity)
        if not row:
            return _err("درخواست اصلاح یافت نشد")
        return _j({"ok": True, "correction": row})

    if name == "admin_list_late_rules":
        if not ctx.is_admin:
            return _err("فقط مدیر حضور می‌تواند قانون کسر تأخیر را ببیند")
        from inotion.web.attendance_routes import late_rules_payload

        payload = late_rules_payload(ctx.repo)
        people = [
            {"name": p.get("name"), "days": p.get("days")}
            for p in payload.get("people") or []
        ]
        return _j({"people": people})

    if name == "admin_set_late_rules":
        if not ctx.is_admin:
            return _err("فقط مدیر حضور می‌تواند قانون کسر تأخیر را تنظیم کند")
        from inotion.web.attendance_routes import save_late_rules

        try:
            out = save_late_rules(ctx.repo, str(args.get("user") or ""), list(args.get("days") or []))
        except HTTPException as e:
            return _err(str(e.detail))
        out.pop("identity", None)
        return _j(out)

    if name == "admin_staff_home":
        if not ctx.is_admin:
            return _err("فقط مدیر حضور می‌تواند حضور همکار را ببیند")
        from inotion.web.attendance_routes import attendance_home_payload, find_report_staff

        try:
            staff = find_report_staff(ctx.repo, str(args.get("user") or ""))
        except HTTPException as e:
            return _err(str(e.detail))
        if not staff:
            return _err("همکار در گزارش تیم پیدا نشد")
        payload = attendance_home_payload(ctx.repo, str(staff.get("identity") or ""))
        day = payload.get("day") or {}
        month = payload.get("month") or {}
        leaves = [
            {
                "type": item.get("leave_type"),
                "status": item.get("status"),
                "start": item.get("start_date"),
                "end": item.get("end_date"),
                "days": [
                    {"date": d.get("date"), "minutes": d.get("minutes"), "tasks": [t.get("title") for t in (d.get("tasks") or [])]}
                    for d in (item.get("remote_days") or [])
                ],
            }
            for item in (payload.get("leaves") or [])[:12]
        ]
        history = [
            {
                "date": row.get("work_date"),
                "in": row.get("check_in_at"),
                "out": row.get("check_out_at"),
                "net": row.get("net_label"),
            }
            for row in (payload.get("history") or [])[:14]
        ]
        return _j({
            "name": staff.get("name"),
            "today_in": day.get("check_in_at"),
            "today_out": day.get("check_out_at"),
            "today_net": day.get("net_label"),
            "month": month.get("label"),
            "month_net": month.get("net_label"),
            "month_expected": month.get("expected_label"),
            "history": history,
            "leaves": leaves,
        })

    if name == "admin_staff_month":
        if not ctx.is_admin:
            return _err("فقط مدیر حضور می‌تواند جزئیات ماه همکار را ببیند")
        from inotion.web.attendance_routes import find_report_staff, person_month_payload

        try:
            staff = find_report_staff(ctx.repo, str(args.get("user") or ""))
        except HTTPException as e:
            return _err(str(e.detail))
        if not staff:
            return _err("همکار در گزارش تیم پیدا نشد")
        jy = args.get("year")
        jm = args.get("month")
        if jy is None or jm is None:
            jy, jm = att.jalali_month_of()
        try:
            payload = person_month_payload(ctx.repo, str(staff.get("identity") or ""), int(jy), int(jm))
        except HTTPException as e:
            return _err(str(e.detail))
        days = [
            {
                "date": d.get("label") or d.get("date"),
                "in": d.get("check_in"),
                "out": d.get("check_out"),
                "deduct": d.get("extra_deduct_minutes") or 0,
                "overtime": d.get("overtime_minutes") or 0,
                "late": d.get("late_penalty_minutes") or 0,
                "net": d.get("net_label"),
                "off": d.get("off_reason") or d.get("holiday"),
            }
            for d in payload.get("days") or []
            if d.get("check_in") or d.get("off_reason") or d.get("holiday")
        ]
        return _j({
            "ok": True,
            "name": staff.get("name"),
            "label": payload.get("label"),
            "net_label": payload.get("net_label"),
            "late_penalty_minutes": payload.get("late_penalty_minutes"),
            "days": days,
        })

    if name == "admin_review_hour":
        if not ctx.is_admin:
            return _err("فقط مدیر حضور می‌تواند کسر یا اضافه‌کار را بررسی کند")
        row = ctx.repo.set_hour_request_status(int(args["request_id"]), args["status"], ctx.identity)
        if not row:
            return _err("درخواست یافت نشد")
        return _j({"ok": True, "request": row})

    if name == "update_settings":
        changed: dict[str, Any] = {}
        if args.get("ai_provider") in ("deepseek", "openai"):
            ctx.repo.set_ai_provider(args["ai_provider"])
            changed["ai_provider"] = args["ai_provider"]
        prefs_patch = {k: args[k] for k in ("theme", "accent", "density", "bg") if k in args and args[k]}
        if prefs_patch:
            if prefs_patch.get("accent") and prefs_patch["accent"] not in _ACCENTS:
                return _err("رنگ پایه نامعتبر است")
            changed["ui"] = ctx.repo.set_ui_prefs(prefs_patch)
        if not changed:
            return _err("هیچ تنظیم معتبری ارسال نشد")
        return _j({"ok": True, "changed": changed, "client_prefs": ctx.repo.get_ui_prefs()})

    if name == "get_settings":
        return _j({
            "ai_provider": ctx.repo.get_ai_provider(),
            "ui": ctx.repo.get_ui_prefs(),
            "is_admin": ctx.is_admin,
        })

    if name == "get_task":
        task, r, close = _resolve_task(ctx, int(args["task_id"]))
        try:
            comments = r.list_comments(int(args["task_id"]))[-8:]
            task["remote_days"] = r.remote_for_task(int(args["task_id"]))
            return _j({"ok": True, "task": task, "recent_comments": comments})
        finally:
            if close:
                r.close()

    if name == "list_users":
        users = ctx.repo.list_users(q=str(args.get("q") or ""), limit=20, named_only=True)
        out = [
            {
                "identity": u.get("identity") or u.get("email"),
                "name": u.get("name"),
                "phone": u.get("phone"),
            }
            for u in users
        ]
        return _j({"users": out})

    if name == "delete_board":
        bid = int(args["board_id"])
        if not ctx.repo.is_board_owner(bid):
            return _err("فقط مالک برد می‌تواند آن را حذف کند")
        try:
            ok = ctx.repo.delete_kanban_board(bid)
        except ValueError as e:
            return _err(str(e))
        if not ok:
            return _err("برد یافت نشد")
        return _j({"ok": True, "id": bid})

    if name == "list_board_members":
        bid = int(args.get("board_id") or ctx.board_id or 0)
        if not bid:
            return _err("برد مشخص نیست")
        if not ctx.repo.board_owned(bid):
            return _err("به این برد دسترسی ندارید")
        return _j({"members": ctx.repo.list_board_members(bid)})

    if name == "unshare_board":
        bid = int(args.get("board_id") or ctx.board_id or 0)
        if not bid:
            return _err("برد مشخص نیست")
        if not ctx.repo.is_board_owner(bid):
            return _err("فقط مالک برد می‌تواند اشتراک را بردارد")
        user = str(args.get("user") or "").strip().lower()
        try:
            ok = ctx.repo.unshare_board(bid, user)
        except ValueError as e:
            return _err(str(e))
        return _j({"ok": bool(ok), "board_id": bid, "user": user})

    if name == "my_overview":
        today = att.work_date_of(att.now_local())
        day = ctx.repo.get_attendance_day(ctx.identity, today)
        return _j({
            "today_tasks": [
                {"id": t["id"], "title": t["title"], "status": t["status"], "priority": t["priority"]}
                for t in ctx.repo.list_today()[:20]
            ],
            "inbox": [
                {"id": t["id"], "title": t["title"], "status": t["status"]}
                for t in ctx.repo.list_inbox()[:20]
            ],
            "mine": [
                {"id": t["id"], "title": t["title"], "status": t["status"], "priority": t["priority"]}
                for t in ctx.repo.list_mine()[:20]
            ],
            "attendance_today": day,
        })

    if name == "list_my_tags":
        with _board_repo(ctx) as r:
            return _j({"tags": r.list_saved_tags(str(args.get("q") or ""))})

    return _err(f"ابزار ناشناخته: {name}")
