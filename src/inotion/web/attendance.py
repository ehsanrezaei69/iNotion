"""Attendance rules for iNotion (Asia/Tehran).

Company policy
--------------
- Optional arrival 08:00–09:00 (no delay). After 09:00: penalty = delay_minutes // 3
  (15→5, 30→10, 60→20).
- Early checkout is NOT penalized. Lunch/rest is NOT deducted.
- No overtime. Month-end report is actual net hours only.
- Weekend: Thursday + Friday, plus official Shamsi holidays.
- Expected hours use the current Jalali month (workdays × 8h).
- Remote work only with admin approval.
- Forgotten yesterday checkout can be closed live until 12:00 next day.
- Wrong punch can be resubmitted as manual correction pending admin approval.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from inotion.paths import default_timezone
from inotion.web import jalali as jal
from inotion.web.ir_phone import normalize_ir_mobile

TZ_NAME = "Asia/Tehran"
GRACE_END = time(9, 0, 0)
OPTIONAL_START = time(8, 0, 0)
EXPECTED_NET_MINUTES = 8 * 60
WEEKEND_WEEKDAYS = {3, 4}  # Thursday, Friday
LIVE_YESTERDAY_UNTIL = time(12, 0, 0)
DEFAULT_ADMIN_PHONES = ("09125080014",)
LEAVE_TYPES = ("daily", "hourly", "sick", "remote")


def tz() -> ZoneInfo:
    return ZoneInfo(default_timezone() or TZ_NAME)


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


def late_penalty_minutes(check_in: datetime) -> tuple[int, int]:
    """Return (delay_minutes, penalty_minutes) vs 09:00 local."""
    local = to_local(check_in)
    grace = local.replace(hour=GRACE_END.hour, minute=GRACE_END.minute, second=0, microsecond=0)
    if local <= grace:
        return 0, 0
    delay = int((local - grace).total_seconds() // 60)
    return delay, delay // 3


def fmt_hhmm(minutes: int) -> str:
    sign = "−" if minutes < 0 else ""
    m = abs(int(minutes))
    return f"{sign}{m // 60}:{m % 60:02d}"


def summarize_day(
    *,
    check_in_at: str | None,
    check_out_at: str | None,
    extra_deduct_minutes: int = 0,
    now: datetime | None = None,
) -> dict:
    late_m = 0
    penalty = 0
    presence = 0
    open_shift = False
    if check_in_at:
        cin = parse_iso(check_in_at)
        late_m, penalty = late_penalty_minutes(cin)
        end = parse_iso(check_out_at) if check_out_at else (now or now_local())
        if not check_out_at:
            open_shift = True
        delta = to_local(end) - to_local(cin)
        presence = max(0, int(delta.total_seconds() // 60))
    extra = max(0, int(extra_deduct_minutes or 0))
    # Early leave is not penalized; net is just presence minus late penalty and explicit deducts.
    net = max(0, presence - extra - penalty)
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
        "overtime_minutes": 0,
    }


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
    """Forgotten yesterday checkout can be closed live until 12:00 local."""
    local = to_local(now or now_local())
    return local.hour < 12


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
        "hours_per_day": EXPECTED_NET_MINUTES // 60,
    }
