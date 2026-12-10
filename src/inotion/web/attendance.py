"""Attendance rules for iNotion (Asia/Tehran).

Company policy
--------------
- Optional arrival 08:00–09:00 (no delay). After 09:00: penalty = delay_minutes // 3
  (15→5, 30→10, 60→20).
- Early checkout is NOT penalized. Lunch/rest is NOT deducted.
- No overtime. Month-end report is actual net hours only.
- Weekend: Thursday + Friday, plus official Shamsi holidays.
- Expected hours use the current Jalali month (workdays × 8.8h).
- Remote work only with admin approval.
- Yesterday's open shift can be closed live only inside the overnight window
  (before 06:00 next day, a real night shift). Later, the real checkout time must
  be entered and goes to the admin as a correction.
- Manual punches by staff for today (and yesterday's check-in) apply directly.
  Older days, yesterday's checkout, future days and changes to an existing punch
  wait for admin approval.
- Overtime requested by staff for themselves waits for admin approval.
"""

from __future__ import annotations

import logging
import re
from calendar import monthrange
from datetime import date as date_cls, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from inotion.paths import default_timezone
from inotion.web import jalali as jal
from inotion.web.ir_phone import normalize_ir_mobile

log = logging.getLogger(__name__)

_HHMM_RE = re.compile(r"^\d{1,2}:\d{2}$")

TZ_NAME = "Asia/Tehran"
GRACE_END = time(9, 0, 0)
OPTIONAL_START = time(8, 0, 0)
EXPECTED_HOURS_PER_DAY = 8.8
EXPECTED_NET_MINUTES = round(EXPECTED_HOURS_PER_DAY * 60)  # ۵۲۸ دقیقه = ۸٫۸ ساعت
WEEKEND_WEEKDAYS = {3, 4}  # Thursday, Friday
# A checkout stamped on the next calendar day still belongs to the work day until
# this clock (manual/admin entries for night shifts).
LIVE_YESTERDAY_UNTIL = time(12, 0, 0)
# Live close of yesterday's open shift is recorded as-is only before this clock.
OVERNIGHT_CLOSE_UNTIL = time(6, 0, 0)
DEFAULT_ADMIN_PHONES = ("09125080014",)
LEAVE_TYPES = ("daily", "hourly", "sick", "remote")
REMOTE_MAX_DAYS = 31
REMOTE_MAX_TASKS = 30
LEAVE_MAX_DAYS = 31
HOURLY_LEAVE_MIN_MINUTES = 15
HOURLY_LEAVE_MAX_MINUTES = 12 * 60


def tz() -> ZoneInfo:
    return ZoneInfo(default_timezone() or TZ_NAME)


def normalize_remote_days(
    start: str, end: str, days: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """هر روز بازهٔ دورکاری باید ساعت داشته باشد. تسک اختیاری است.

    تاریخ‌ها (شروع، پایان و هر روز) می‌توانند شمسی یا میلادی باشند و میلادی ذخیره می‌شوند.
    """
    try:
        start = normalize_work_date(start)
        end = normalize_work_date(end)
    except ValueError:
        raise ValueError("بازه تاریخ دورکاری نامعتبر است") from None
    span = list(jal.iter_dates(start, end))
    if not span:
        raise ValueError("بازه تاریخ دورکاری نامعتبر است")
    if len(span) > REMOTE_MAX_DAYS:
        raise ValueError("بازه دورکاری حداکثر ۳۱ روز است")
    if not days:
        raise ValueError("برای هر روز دورکاری ساعت را وارد کنید")
    by: dict[str, dict[str, Any]] = {}
    for raw in days:
        try:
            date = normalize_work_date(str((raw or {}).get("date") or ""))
        except ValueError:
            raise ValueError("تاریخ روز دورکاری نامعتبر است") from None
        if date in by:
            raise ValueError("هر روز دورکاری فقط یک بار ثبت می‌شود")
        try:
            minutes = int(raw.get("minutes"))
        except (TypeError, ValueError):
            raise ValueError("ساعت دورکاری را برای هر روز وارد کنید") from None
        if minutes < 1 or minutes > 12 * 60:
            raise ValueError("ساعت دورکاری هر روز باید بین ۱ دقیقه و ۱۲ ساعت باشد")
        ids: list[int] = []
        for tid in raw.get("task_ids") or []:
            try:
                number = int(tid)
            except (TypeError, ValueError):
                raise ValueError("شناسه تسک نامعتبر است") from None
            if number not in ids:
                ids.append(number)
        if len(ids) > REMOTE_MAX_TASKS:
            raise ValueError("برای هر روز حداکثر ۳۰ تسک می‌توان انتخاب کرد")
        by[date] = {"date": date, "minutes": minutes, "task_ids": ids}
    if set(by) != set(span):
        raise ValueError("ساعت دورکاری باید برای همه روزهای انتخاب‌شده وارد شود")
    return [by[day] for day in span]


def now_local() -> datetime:
    return datetime.now(tz())


def to_local(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz())
    return dt.astimezone(tz())


def to_utc_iso(dt: datetime) -> str:
    return dt.astimezone(ZoneInfo("UTC")).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(raw: str) -> datetime:
    s = (raw or "").strip()
    if not s:
        raise ValueError("empty datetime")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz())
    return dt


def punch_date_error(work_date: str, field: str, when: datetime) -> str | None:
    """ورود باید در همان روز کاری باشد؛ وگرنه ساعت خالص چند روز حساب می‌شود."""
    local_day = to_local(when).date()
    wd = datetime.fromisoformat(work_date).date()
    if field == "check_in" and local_day != wd:
        return "ساعت ورود باید در همان روز کاری باشد"
    if field == "check_out" and local_day != wd:
        next_day = wd + timedelta(days=1)
        if not (local_day == next_day and to_local(when).time() <= LIVE_YESTERDAY_UNTIL):
            return "ساعت خروج باید در همان روز کاری باشد"
    return None


def align_punch_clock(work_date: str, field: str, when: datetime) -> datetime:
    """ساعت را روی روز کاری می‌گذارد.

    دستیار گاهی تاریخ یک روز دیگر را همراه ساعت درست می‌فرستد.
    در آن حالت فقط ساعت و دقیقه می‌ماند و روی work_date نوشته می‌شود.
    خروج تا ساعت ۱۲ روز بعد، برای بستن دیروز، حفظ می‌شود.
    """
    local = to_local(when).replace(microsecond=0)
    wd = datetime.fromisoformat(normalize_work_date(work_date)).date()
    if local.date() == wd:
        return local
    if field == "check_out":
        next_day = wd + timedelta(days=1)
        if local.date() == next_day and local.time() <= LIVE_YESTERDAY_UNTIL:
            return local
    return datetime(wd.year, wd.month, wd.day, local.hour, local.minute, local.second, tzinfo=tz())


def clock_on_work_date(raw: str | datetime, work_date: str, *, field: str) -> datetime:
    """ساعت را برای مقایسه روی همان روز کاری می‌گذارد.

    بعضی ورود و خروج‌های دستی با تاریخ UTCِ روز قبل ذخیره شده‌اند،
    در حالی که work_date روز درست است. مقایسه باید با ساعت محلی باشد،
    نه با لحظهٔ مطلق، وگرنه اصلاح ساعت برای همان روز رد می‌شود.
    خروج تا ۱۲ ظهر روز بعد، برای بستن دیروز، سر جایش می‌ماند.
    """
    local = raw if isinstance(raw, datetime) else parse_iso(str(raw))
    local = to_local(local).replace(microsecond=0)
    if not work_date:
        return local
    wd = datetime.fromisoformat(work_date).date()
    if local.date() == wd:
        return local
    if field == "check_out":
        nxt = wd + timedelta(days=1)
        if local.date() == nxt and local.time() <= LIVE_YESTERDAY_UNTIL:
            return local
    return datetime(wd.year, wd.month, wd.day, local.hour, local.minute, tzinfo=tz())


def punch_order_error(day: dict | None, field: str, when: datetime) -> str | None:
    """اگر ساعت پیشنهادی با ورود/خروج موجود جور نباشد، متن خطا را برمی‌گرداند.

    این بررسی موقع ثبت است تا درخواست نامعتبر به صف مدیر نرسد.
    """
    row = day or {}
    wd = str(row.get("work_date") or "")
    if field == "check_out":
        cin = row.get("check_in_at")
        if not cin:
            return "اول باید ورود ثبت شود"
        if clock_on_work_date(when, wd, field="check_out") <= clock_on_work_date(str(cin), wd, field="check_in"):
            return "ساعت خروج باید بعد از ورود باشد"
    elif field == "check_in":
        cout = row.get("check_out_at")
        if cout and clock_on_work_date(when, wd, field="check_in") >= clock_on_work_date(str(cout), wd, field="check_out"):
            return "ساعت ورود باید قبل از خروج باشد"
    return None


def parse_local_wall(raw: str) -> datetime:
    """Parse HTML datetime-local (YYYY-MM-DDTHH:MM) as Tehran wall time."""
    s = (raw or "").strip().replace(" ", "T")
    if not s:
        raise ValueError("empty datetime")
    if s.endswith("Z") or "+" in s[10:]:
        return parse_iso(s)
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=tz())
        except ValueError:
            continue
    return parse_iso(raw)


def work_date_of(dt: datetime) -> str:
    return to_local(dt).date().isoformat()


def is_weekend(work_date: str) -> bool:
    y, m, d = (int(x) for x in work_date.split("-"))
    return datetime(y, m, d, tzinfo=tz()).weekday() in WEEKEND_WEEKDAYS


def is_public_holiday(work_date: str) -> bool:
    return jal.is_public_holiday(work_date)


def is_off_day(work_date: str) -> bool:
    return is_weekend(work_date) or is_public_holiday(work_date)


def off_reason(work_date: str) -> str | None:
    if is_weekend(work_date):
        wd = datetime.fromisoformat(work_date).weekday()
        return "پنجشنبه" if wd == 3 else "جمعه"
    return jal.holiday_title(work_date)


# شنبه تا جمعه. عدد همان datetime.weekday است: دوشنبه = ۰.
LATE_WEEK: tuple[tuple[int, str], ...] = (
    (5, "شنبه"),
    (6, "یکشنبه"),
    (0, "دوشنبه"),
    (1, "سه‌شنبه"),
    (2, "چهارشنبه"),
    (3, "پنجشنبه"),
    (4, "جمعه"),
)


def late_rule_default_enabled(name: str) -> bool:
    """کسر تأخیر پیش‌فرض روشن است، مگر برای نام‌هایی که مدیر فعلاً خاموش خواسته."""
    text = name or ""
    folded = text.casefold()
    if "علوی" in text:
        return False
    if "امیرپارسا" in text or "amirparsa" in folded:
        return False
    return True


def parse_grace_clock(raw: str) -> time:
    text = (raw or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
    if ":" not in text:
        raise ValueError("ساعت را مثل ۰۹:۰۰ وارد کنید")
    hour_s, minute_s = text.split(":", 1)
    try:
        hour, minute = int(hour_s), int(minute_s[:2])
    except ValueError as e:
        raise ValueError("ساعت را مثل ۰۹:۰۰ وارد کنید") from e
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError("ساعت را مثل ۰۹:۰۰ وارد کنید")
    return time(hour, minute, 0)


def format_grace(value: time) -> str:
    return f"{value.hour:02d}:{value.minute:02d}"


def coerce_weekday(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("روز هفته نامعتبر است")
    if isinstance(value, int) or (isinstance(value, str) and value.strip().lstrip("-").isdigit()):
        weekday = int(value)
        if 0 <= weekday <= 6:
            return weekday
        raise ValueError("روز هفته نامعتبر است")
    label = str(value or "").strip()
    for weekday, name in LATE_WEEK:
        if label == name:
            return weekday
    raise ValueError("روز هفته نامعتبر است")


def late_penalty_minutes(
    check_in: datetime,
    *,
    excused_until: datetime | None = None,
    grace_end: time | None = None,
    enabled: bool = True,
) -> tuple[int, int]:
    """Return (delay_minutes, penalty_minutes) vs the person's grace clock.

    excused_until is a local time covered by approved hourly leave, so lateness
    up to that moment is not deducted. enabled=False means this weekday has no
    late deduction for that person.
    """
    if not enabled:
        return 0, 0
    end_clock = grace_end or GRACE_END
    local = to_local(check_in)
    grace = local.replace(hour=end_clock.hour, minute=end_clock.minute, second=0, microsecond=0)
    begin = grace
    if excused_until is not None:
        until = to_local(excused_until)
        if until > begin:
            begin = until
    if local <= begin:
        return 0, 0
    delay = int((local - begin).total_seconds() // 60)
    return delay, delay // 3


def hourly_excuse_until(leave: dict[str, Any] | None, work_date: str) -> datetime | None:
    """End of an approved hourly leave on this date, if it can cover lateness."""
    if not leave or str(leave.get("leave_type") or "") != "hourly":
        return None
    if str(leave.get("status") or "approved") != "approved":
        return None
    if str(leave.get("start_date") or "") > work_date or str(leave.get("end_date") or "") < work_date:
        return None
    end = str(leave.get("end_time") or "").strip()
    if not end:
        return None
    try:
        hour, minute = (int(x) for x in normalize_hhmm(end).split(":"))
        y, m, d = (int(x) for x in work_date.split("-"))
        return datetime(y, m, d, hour, minute, tzinfo=tz())
    except (TypeError, ValueError):
        log.warning("leave %s has a bad end_time %r; ignored", leave.get("id"), end)
        return None


def latest_hourly_excuse(leaves: list[dict[str, Any]] | None, work_date: str) -> datetime | None:
    """از میان همهٔ مرخصی‌های تأییدشدهٔ آن روز، دیرترین پایان مرخصی ساعتی."""
    best: datetime | None = None
    for leave in leaves or []:
        until = hourly_excuse_until(leave, work_date)
        if until is not None and (best is None or until > best):
            best = until
    return best


def _clock_minutes(raw: str) -> int:
    """ساعت HH:MM (ارقام فارسی هم) را به دقیقه از نیمه‌شب تبدیل می‌کند؛ «10:» یا «9» رد می‌شود."""
    text = str(raw or "").strip().translate(_FA_DIGITS).replace("٫", ":").replace(".", ":")
    if not _HHMM_RE.match(text):
        raise ValueError(f"ساعت نامعتبر: {raw}")
    hour, minute = (int(x) for x in normalize_hhmm(text).split(":"))
    return hour * 60 + minute


def normalize_leave_request(
    *,
    leave_type: str,
    start_date: str,
    end_date: str,
    start_time: str | None = None,
    end_time: str | None = None,
    minutes: int | None = None,
) -> dict[str, Any]:
    """تاریخ و ساعت مرخصی را یکدست و بررسی می‌کند.

    تاریخ شمسی یا میلادی پذیرفته و میلادی برگردانده می‌شود. پایان نباید قبل از شروع باشد
    و بازه حداکثر ۳۱ روز است. مرخصی ساعتی فقط یک روز است؛ ساعت‌ها HH:MM و پایان بعد از
    شروع. اگر فقط شروع و مدت آمده باشد، پایان حساب می‌شود (و برعکس).
    """
    if leave_type not in LEAVE_TYPES:
        raise ValueError("نوع مرخصی نامعتبر است")
    try:
        start = normalize_work_date(start_date)
    except ValueError:
        raise ValueError(f"تاریخ شروع نامعتبر است: {start_date}") from None
    try:
        end = normalize_work_date(end_date or start_date)
    except ValueError:
        raise ValueError(f"تاریخ پایان نامعتبر است: {end_date}") from None
    if end < start:
        raise ValueError("تاریخ پایان از شروع کوچک‌تر است")
    span = (date_cls.fromisoformat(end) - date_cls.fromisoformat(start)).days + 1
    if span > LEAVE_MAX_DAYS:
        raise ValueError("بازه مرخصی حداکثر ۳۱ روز است؛ برای بیشتر، چند درخواست جدا ثبت کنید")
    try:
        base_minutes = int(minutes) if minutes not in (None, "") else None
    except (TypeError, ValueError):
        raise ValueError("مدت مرخصی نامعتبر است") from None
    out: dict[str, Any] = {
        "start_date": start,
        "end_date": end,
        "start_time": None,
        "end_time": None,
        "minutes": base_minutes,
    }
    if leave_type != "hourly":
        return out
    if start != end:
        raise ValueError("مرخصی ساعتی فقط برای یک روز است")
    try:
        begin = _clock_minutes(start_time) if start_time not in (None, "") else None
        finish = _clock_minutes(end_time) if end_time not in (None, "") else None
    except (TypeError, ValueError):
        raise ValueError("ساعت مرخصی را مثل ۰۹:۳۰ وارد کنید") from None
    dur = base_minutes
    if begin is not None and finish is not None:
        if finish <= begin:
            raise ValueError("ساعت پایان مرخصی باید بعد از شروع باشد")
        dur = finish - begin
    elif begin is not None and dur is not None:
        finish = begin + dur
    elif finish is not None and dur is not None:
        begin = finish - dur
    if dur is None:
        raise ValueError("برای مرخصی ساعتی، مدت یا ساعت شروع و پایان را وارد کنید")
    if dur < HOURLY_LEAVE_MIN_MINUTES or dur > HOURLY_LEAVE_MAX_MINUTES:
        raise ValueError("مدت مرخصی ساعتی باید بین ۱۵ دقیقه و ۱۲ ساعت باشد")
    if begin is not None and finish is not None:
        if begin < 0 or finish > 24 * 60 - 1:
            raise ValueError("مرخصی ساعتی باید در همان روز تمام شود")
        out["start_time"] = f"{begin // 60:02d}:{begin % 60:02d}"
        out["end_time"] = f"{finish // 60:02d}:{finish % 60:02d}"
    out["minutes"] = dur
    return out


def clock_ranges_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """دو مرخصی ساعتی هم‌روز فقط وقتی هم‌پوشان‌اند که هر دو ساعت داشته باشند و بازه‌شان تداخل کند."""
    try:
        a0, a1 = _clock_minutes(str(a.get("start_time"))), _clock_minutes(str(a.get("end_time")))
        b0, b1 = _clock_minutes(str(b.get("start_time"))), _clock_minutes(str(b.get("end_time")))
    except (TypeError, ValueError):
        return False
    return a0 < b1 and b0 < a1


def fmt_hhmm(minutes: int) -> str:
    sign = "−" if minutes < 0 else ""
    m = abs(int(minutes))
    return f"{sign}{m // 60}:{m % 60:02d}"


def summarize_day(
    *,
    check_in_at: str | None,
    check_out_at: str | None,
    extra_deduct_minutes: int = 0,
    overtime_minutes: int = 0,
    now: datetime | None = None,
    excused_until: datetime | None = None,
    late_enabled: bool = True,
    grace_end: time | None = None,
) -> dict:
    late_m = 0
    penalty = 0
    presence = 0
    open_shift = False
    if check_in_at:
        cin = parse_iso(check_in_at)
        late_m, penalty = late_penalty_minutes(
            cin, excused_until=excused_until, grace_end=grace_end, enabled=late_enabled
        )
        end = parse_iso(check_out_at) if check_out_at else (now or now_local())
        if not check_out_at:
            open_shift = True
        delta = to_local(end) - to_local(cin)
        presence = max(0, int(delta.total_seconds() // 60))
    extra = max(0, int(extra_deduct_minutes or 0))
    ot = max(0, int(overtime_minutes or 0))
    # جریمه دیرکرد فقط جدا نشان داده می‌شود و از خالص روز یا ماه کم نمی‌شود.
    net = max(0, presence - extra + ot)
    return {
        "late_minutes": late_m,
        "late_penalty_minutes": penalty,
        "presence_minutes": presence,
        "extra_deduct_minutes": extra,
        "net_minutes": net,
        "expected_minutes": EXPECTED_NET_MINUTES,
        "open_shift": open_shift,
        "net_label": fmt_hhmm(net),
        "presence_label": fmt_hhmm(presence),
        "overtime_minutes": ot,
    }


def worked_minutes_without_late(stats: dict) -> int:
    """ساعت نهایی ماه، بدون کسر تأخیر. کسر دستی و افزایش ساعت سر جایشان می‌مانند."""
    return max(
        0,
        int(stats.get("presence_minutes") or 0)
        - int(stats.get("extra_deduct_minutes") or 0)
        + int(stats.get("overtime_minutes") or 0),
    )


def admin_phones_from_env(raw: str | None) -> set[str]:
    phones: set[str] = set()
    text = (raw or "").strip()
    if not text:
        for p in DEFAULT_ADMIN_PHONES:
            n = normalize_ir_mobile(p)
            if n:
                phones.add(n)
        return phones
    for part in text.split(","):
        n = normalize_ir_mobile(part)
        if n:
            phones.add(n)
    return phones


def identity_is_admin(identity: str | None, phone: str | None, env_raw: str | None) -> bool:
    allowed = admin_phones_from_env(env_raw)
    for cand in (phone, identity):
        n = normalize_ir_mobile(cand or "")
        if n and n in allowed:
            return True
    return False


def can_live_close_yesterday(now: datetime | None = None) -> bool:
    """Yesterday's open shift is closed live (at the real time) only before 06:00 local.

    That is a genuine night shift. Later in the morning the shift was simply
    forgotten; the real checkout time has to be entered instead.
    """
    local = to_local(now or now_local())
    return local.time() < OVERNIGHT_CLOSE_UNTIL


def yesterday_checkout_message(work_date: str, *, admin: bool = False) -> str:
    label = jal.jalali_short(work_date)
    tail = (
        "با «خروج دستی» برای همان روز ثبت کنید."
        if admin
        else "با «خروج دستی» برای همان روز بفرستید تا پس از تأیید مدیر ثبت شود."
    )
    return (
        f"خروج روز {label} ثبت نشده است و خروج زنده فقط تا ساعت ۶ صبح روز بعد ثبت می‌شود. "
        f"ساعت واقعی خروج آن روز را {tail}"
    )


# چرا ثبت دستی کارمند باید منتظر تأیید مدیر بماند.
APPROVAL_MESSAGES = {
    "existing": "درخواست اصلاح ساعت ثبت شد و منتظر تأیید مدیر است",
    "future": "درخواست ورود/خروج برای روز آینده ثبت شد و پس از تأیید مدیر اعمال می‌شود",
    "past_day": "ثبت دستی برای روزهای قبل از دیروز پس از تأیید مدیر اعمال می‌شود؛ درخواست ثبت شد",
    "yesterday_checkout": "ساعت خروج دیروز ثبت شد و پس از تأیید مدیر اعمال می‌شود",
}


def manual_approval_reason(
    work_date: str,
    field: str,
    *,
    has_value: bool,
    admin: bool,
    now: datetime | None = None,
) -> str | None:
    """None یعنی ثبت دستی همان لحظه اعمال می‌شود؛ وگرنه کلید APPROVAL_MESSAGES.

    مدیر همیشه مستقیم ثبت می‌کند. کارمند: امروز مستقیم، ورود دیروز مستقیم،
    خروج دیروز (فراموشی خروج)، روزهای قبل‌تر، روز آینده و تغییر ساعت موجود با تأیید مدیر.
    """
    if admin:
        return None
    if has_value:
        return "existing"
    current = now or now_local()
    today = work_date_of(current)
    yesterday = yesterday_date(current)
    if work_date > today:
        return "future"
    if work_date < yesterday:
        return "past_day"
    if work_date == yesterday and field == "check_out":
        return "yesterday_checkout"
    return None


def end_of_work_date(work_date: str) -> datetime:
    y, m, d = (int(x) for x in work_date.split("-"))
    return datetime(y, m, d, 23, 59, 59, tzinfo=tz())


def clamp_to_work_date_end(when: datetime, work_date: str) -> datetime:
    """Keep live checkout of a past day from spilling into the next calendar day."""
    local = to_local(when)
    end = end_of_work_date(work_date)
    return local if local <= end else end


def yesterday_date(now: datetime | None = None) -> str:
    return (to_local(now or now_local()).date() - timedelta(days=1)).isoformat()


def month_bounds(year: int, month: int) -> tuple[str, str]:
    """Gregorian month bounds (legacy). Prefer jalali_month_bounds for payroll."""
    last = monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last:02d}"


def workdays_in_range(start: str, end: str) -> int:
    n = 0
    for d in jal.iter_dates(start, end):
        if not is_off_day(d):
            n += 1
    return n


def workdays_in_month(year: int, month: int) -> int:
    start, end = month_bounds(year, month)
    return workdays_in_range(start, end)


def jalali_month_of(dt: datetime | None = None) -> tuple[int, int]:
    local = to_local(dt or now_local()).date()
    jy, jm, _ = jal.gregorian_to_jalali(local.year, local.month, local.day)
    return jy, jm


def current_month_bounds(dt: datetime | None = None) -> tuple[str, str, int, int]:
    jy, jm = jalali_month_of(dt)
    start, end = jal.jalali_month_bounds(jy, jm)
    return start, end, jy, jm


def month_expected(year: int, month: int, *, jalali: bool = True) -> dict:
    if jalali or year < 1600:
        start, end = jal.jalali_month_bounds(year, month)
        jy, jm = year, month
    else:
        start, end = month_bounds(year, month)
        jy, jm, _ = jal.gregorian_to_jalali(year, month, 1)
    weekends = holidays = 0
    work = 0
    holiday_items = []
    for d in jal.iter_dates(start, end):
        if is_weekend(d):
            weekends += 1
        elif is_public_holiday(d):
            holidays += 1
            holiday_items.append({"date": d, **jal.date_info(d)})
        else:
            work += 1
    expected = work * EXPECTED_NET_MINUTES
    return {
        "year": jy,
        "month": jm,
        "jalali": True,
        "label": f"{jal.JALALI_MONTHS[jm - 1]} {jal.fa_digits(jy)}",
        "start": start,
        "end": end,
        "workdays": work,
        "weekend_days": weekends,
        "holiday_days": holidays,
        "holidays": holiday_items,
        "expected_minutes": expected,
        "expected_label": fmt_hhmm(expected),
        "hours_per_day": EXPECTED_HOURS_PER_DAY,
    }


def local_hhmm(raw: str | None) -> str | None:
    if not raw:
        return None
    return to_local(parse_iso(str(raw))).strftime("%H:%M")


def normalize_work_date(raw: str) -> str:
    """تاریخ شمسی یا میلادی (با / یا -، ارقام فارسی) → میلادی ISO. نامعتبر: ValueError."""
    return jal.parse_date_input(raw)


_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_hhmm(raw: str) -> str:
    text = (raw or "").strip().translate(_FA_DIGITS).replace(".", ":")
    parts = text.split(":")
    h = int(parts[0])
    m = int(parts[1]) if len(parts) > 1 and parts[1] != "" else 0
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"ساعت نامعتبر: {raw}")
    return f"{h:02d}:{m:02d}"


def infer_work_clock(start: str, end: str) -> tuple[str, str]:
    """ساعت شروع و پایان را بدون AM/PM به بازهٔ کاری منطقی تبدیل می‌کند.

    اگر پایان قبل از شروع باشد، پایان بعدازظهر است.
    اگر شروع خیلی صبح باشد و پایان هم هنوز صبح و بعد از شروع، هر دو بعدازظهرند
    (مثل ۴:۲۰ تا ۷ که ۱۶:۲۰ تا ۱۹ است). ساعت‌هایی که از قبل ۲۴ساعته‌اند دست نمی‌خورند.
    """
    s = normalize_hhmm(start)
    e = normalize_hhmm(end)
    sh, sm = (int(x) for x in s.split(":"))
    eh, em = (int(x) for x in e.split(":"))
    if sh >= 13 or eh >= 13:
        if (eh, em) <= (sh, sm):
            raise ValueError("ساعت پایان باید بعد از شروع باشد")
        return s, e
    if (eh, em) <= (sh, sm) and eh < 12:
        eh += 12
    elif sh < 8 and eh < 12 and (eh, em) > (sh, sm):
        sh += 12
        eh += 12
    if (eh, em) <= (sh, sm):
        raise ValueError("ساعت پایان باید بعد از شروع باشد")
    return f"{sh:02d}:{sm:02d}", f"{eh:02d}:{em:02d}"


_BLANK_CLOCKS = {
    "", "0", "00", "0:0", "0:00", "00:00", "00:0",
    ".", "-", "?", "ـ", "ندارم", "خالی", "none", "null",
}


def _clock_blank(raw: Any) -> bool:
    text = ("" if raw is None else str(raw)).strip().translate(_FA_DIGITS)
    text = text.replace(" ", "").replace("٫", ":")
    if text.endswith("."):
        text = text[:-1]
    return text.lower() in _BLANK_CLOCKS


def _month_number(raw: Any) -> int | None:
    if raw is None or raw == "":
        return None
    from inotion.web import jalali as jal  # noqa: PLC0415

    text = str(raw).strip().translate(_FA_DIGITS).replace("‌", "")
    if text.isdigit():
        n = int(text)
        return n if 1 <= n <= 12 else None
    for i, name in enumerate(jal.JALALI_MONTHS, start=1):
        if name in text:
            return i
    return None


def _current_jalali_year() -> int:
    return jalali_month_of(now_local())[0]


def _work_date_of_item(raw: dict[str, Any], *, year: int | None, month: int | None) -> str:
    day = raw.get("day")
    if day not in (None, ""):
        if month is None:
            raise ValueError("ماه را هم بفرست؛ روزِ تنها کافی نیست")
        y = int(year) if year else _current_jalali_year()
        try:
            d = int(str(day).translate(_FA_DIGITS))
        except ValueError:
            raise ValueError(f"روز نامعتبر است: {day}") from None
        if not 1 <= d <= jal.jalali_month_length(y, int(month)):
            raise ValueError(
                f"روز {d} در {jal.JALALI_MONTHS[int(month) - 1]} {y} وجود ندارد و هیچ روزی ثبت نشد"
            )
        gy, gm, gd = jal.jalali_to_gregorian(y, int(month), d)
        return f"{gy:04d}-{gm:02d}-{gd:02d}"
    if raw.get("date"):
        return normalize_work_date(str(raw["date"]))
    raise ValueError("برای هر روز date یا day لازم است")


def _guard_jalali_year(work_date: str, *, year: int | None) -> tuple[int, int, int]:
    gy, gm, gd = (int(x) for x in work_date.split("-"))
    from inotion.web import jalali as jal  # noqa: PLC0415

    jy, jm, jd = jal.gregorian_to_jalali(gy, gm, gd)
    current = _current_jalali_year()
    allowed = int(year) if year else current
    if jy != allowed or not (current - 1 <= jy <= current):
        raise ValueError(
            f"هیچ روزی ثبت نشد. تاریخ {jy:04d}-{jm:02d}-{jd:02d} مال سال {jy} است "
            f"و سال جاری {current} است. اگر کاربر سال را ننوشته، شهریور یعنی {current}-06. "
            f"سال را حدس نزن و ۱۴۰۲ نفرست."
        )
    return jy, jm, jd


def _queue_punch(repo: Any, identity: str, work_date: str, field: str, desired: str) -> None:
    when = parse_local_wall(f"{work_date}T{desired}")
    repo.create_attendance_correction(
        identity,
        work_date=work_date,
        field=field,
        proposed_at=to_utc_iso(when),
        reason="ثبت ماهانه",
    )


def queue_declared_days(
    repo: Any,
    identity: str,
    items: list[dict[str, Any]],
    *,
    year: int | None = None,
    month: int | str | None = None,
    admin: bool = False,
) -> dict[str, Any]:
    """ثبت یکجای روزهای ماه.

    اول همهٔ تاریخ‌ها بررسی می‌شود و اگر سال با سال جاری نخواند یا روزی هنوز نرسیده باشد
    هیچ چیز نوشته نمی‌شود. روز ۰، نقطه یا بدون ساعت رد می‌شود.
    فیلد خالی همان لحظه ثبت می‌شود. اگر از قبل مقدار دیگری داشته باشد فقط درخواست می‌ماند.
    کسر ساعت همان لحظه اعمال می‌شود، اما اضافه‌کارِ کارمند (admin=False) فقط درخواست تأیید مدیر است.
    """
    from inotion.web.attendance_routes import resolve_attendance_identity  # noqa: PLC0415

    month_no = _month_number(month)
    if month not in (None, "") and month_no is None:
        raise ValueError("نام ماه شناخته نشد")
    today = work_date_of(now_local())
    prepared: list[dict[str, Any]] = []
    future_days: list[str] = []
    for raw in items:
        if not isinstance(raw, dict):
            raise ValueError("هر روز باید یک شیء باشد")
        work_date = _work_date_of_item(raw, year=year, month=month_no)
        jy, jm, jd = _guard_jalali_year(work_date, year=year)
        blank = _clock_blank(raw.get("start")) or _clock_blank(raw.get("end"))
        if work_date > today and not blank:
            future_days.append(f"{jy:04d}-{jm:02d}-{jd:02d}")
            continue
        if blank:
            prepared.append({
                "skip": True,
                "date": work_date,
                "jy": jy,
                "jm": jm,
                "jd": jd,
            })
            continue
        try:
            start, end = infer_work_clock(str(raw["start"]), str(raw["end"]))
        except ValueError as e:
            raise ValueError(f"{e} ({jy:04d}-{jm:02d}-{jd:02d})") from e
        minutes = int(round(float(raw.get("adjust_hours") or 0) * 60))
        if minutes < -12 * 60 or minutes > 12 * 60:
            raise ValueError("کسر یا اضافه‌کار هر روز حداکثر ۱۲ ساعت است و هیچ روزی ثبت نشد")
        prepared.append({
            "skip": False,
            "raw": raw,
            "date": work_date,
            "start": start,
            "end": end,
            "jy": jy,
            "jm": jm,
            "jd": jd,
        })
    if future_days:
        raise ValueError(
            "هیچ روزی ثبت نشد. این روزها هنوز نرسیده‌اند و ساعتشان را نمی‌توان از قبل ثبت کرد: "
            + "، ".join(future_days)
        )

    rows: list[dict[str, Any]] = []
    applied = queued = unchanged = skipped = 0
    caller = identity
    for item in prepared:
        work_date = item["date"]
        if item["skip"]:
            skipped += 1
            rows.append({
                "date": work_date,
                "jalali_day": item["jd"],
                "skipped": True,
                "reason": "روز صفر یا خالی ثبت نمی‌شود",
            })
            continue
        # همان شناسه‌ای که حضور این روز با آن ذخیره شده (موبایل یا ایمیل).
        identity = resolve_attendance_identity(repo, caller, work_date)
        raw = item["raw"]
        start, end = item["start"], item["end"]
        minutes = int(round(float(raw.get("adjust_hours") or 0) * 60))
        target_deduct = abs(minutes) if minutes < 0 else 0
        target_ot = minutes if minutes > 0 else 0
        day = repo.get_attendance_day(identity, work_date) or {}
        have_in = local_hhmm(day.get("check_in_at"))
        have_out = local_hhmm(day.get("check_out_at"))
        have_deduct = int(day.get("extra_deduct_minutes") or 0)
        have_ot = int(day.get("overtime_minutes") or 0)
        day_actions: list[str] = []

        for field, desired, have in (
            ("check_in", start, have_in),
            ("check_out", end, have_out),
        ):
            pending = repo.pending_correction_for(identity, work_date, field)
            proposed = local_hhmm((pending or {}).get("proposed_at"))
            if have == desired:
                if pending and proposed != desired:
                    repo.delete_pending_correction(int(pending["id"]), identity)
                    day_actions.append(f"{field}:dropped_stale")
                else:
                    day_actions.append(f"{field}:unchanged")
                continue
            if not have:
                try:
                    repo.apply_punch_field(
                        identity,
                        work_date,
                        field=field,
                        at_iso=to_utc_iso(parse_local_wall(f"{work_date}T{desired}")),
                        source="manual",
                    )
                    if pending:
                        repo.delete_pending_correction(int(pending["id"]), identity)
                    day_actions.append(f"{field}:applied")
                except ValueError:
                    if pending and proposed == desired:
                        day_actions.append(f"{field}:already_pending")
                    else:
                        _queue_punch(repo, identity, work_date, field, desired)
                        day_actions.append(f"{field}:queued")
                continue
            if pending and proposed == desired:
                day_actions.append(f"{field}:already_pending")
                continue
            _queue_punch(repo, identity, work_date, field, desired)
            day_actions.append(f"{field}:queued")

        hour_pending = repo.pending_hour_request_for(identity, work_date)
        hours_match = have_deduct == target_deduct and have_ot == target_ot
        if hours_match:
            if hour_pending and int(hour_pending.get("minutes") or 0) != minutes:
                repo.delete_pending_hour_request(int(hour_pending["id"]), identity)
                day_actions.append("adjust:dropped_stale")
            else:
                day_actions.append("adjust:unchanged")
        elif minutes > 0 and not admin:
            # اضافه‌کارِ اعلامی کارمند بدون تأیید مدیر اعمال نمی‌شود.
            if hour_pending and int(hour_pending.get("minutes") or 0) == minutes:
                day_actions.append("adjust:already_pending")
            else:
                repo.upsert_pending_hour_request(
                    identity, work_date=work_date, minutes=minutes, reason="ثبت ماهانه"
                )
                day_actions.append("adjust:queued")
        elif have_deduct == 0 and have_ot == 0:
            if minutes:
                repo.apply_signed_hours(identity, work_date, minutes, created_by=identity)
            if hour_pending:
                repo.delete_pending_hour_request(int(hour_pending["id"]), identity)
            day_actions.append("adjust:applied" if minutes else "adjust:unchanged")
        elif hour_pending and int(hour_pending.get("minutes") or 0) == minutes:
            day_actions.append("adjust:already_pending")
        else:
            repo.upsert_pending_hour_request(
                identity, work_date=work_date, minutes=minutes, reason="ثبت ماهانه"
            )
            day_actions.append("adjust:queued")

        if any(a.endswith(":queued") for a in day_actions):
            queued += 1
        elif any(a.endswith(":applied") for a in day_actions):
            applied += 1
        else:
            unchanged += 1
        rows.append({
            "date": work_date,
            "jalali_day": item["jd"],
            "start": start,
            "end": end,
            "adjust_minutes": minutes,
            "actions": day_actions,
        })
    label = "این ماه"
    if prepared:
        label = f"{jal.JALALI_MONTHS[prepared[0]['jm'] - 1]} {prepared[0]['jy']}"
    skipped_days = [str(r["jalali_day"]) for r in rows if r.get("skipped")]
    message = (
        f"نتیجه قطعی {label}: {applied} روز همین حالا ثبت شد. "
        f"{queued} روز (ساعتِ از قبل ثبت‌شده یا اضافه‌کار) فقط درخواست تأیید مدیر شد. "
        f"{unchanged} روز از قبل همین مقدار را داشت و دست نخورد. "
        f"{skipped} روز چون ۰ یا نقطه یا خالی بود ثبت نشد"
        + (f" (روزهای {', '.join(skipped_days)})" if skipped_days else "")
        + f". جزئیات را در حضور، روی ماه {label} ببین؛ اگر الان ماه دیگری باز است با فلش به {label} برو."
    )
    return {
        "ok": True,
        "pending": queued > 0,
        "days": applied + queued + unchanged,
        "applied_days": applied,
        "changed_days": queued,
        "unchanged_days": unchanged,
        "skipped_days": skipped,
        "items": rows,
        "message": message,
    }
