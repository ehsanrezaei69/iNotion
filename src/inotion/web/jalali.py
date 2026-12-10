"""Jalali (Shamsi) calendar helpers and official Iranian holidays."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, timedelta
from typing import Any, Iterable

log = logging.getLogger(__name__)

HOLIDAYS_FILE_ENV = "INOTION_HOLIDAYS_FILE"
HOLIDAY_WARN_DAYS = 60


def fa_digits(s: str | int) -> str:
    return str(s).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


JALALI_MONTHS = (
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
)
WEEKDAYS_FA = ("دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه")

# Official holidays that fall on a fixed Jalali day every year.
_FIXED_JALALI = (
    (1, 1, "عید نوروز"),
    (1, 2, "عید نوروز"),
    (1, 3, "عید نوروز"),
    (1, 4, "عید نوروز"),
    (1, 12, "روز جمهوری اسلامی"),
    (1, 13, "روز طبیعت"),
    (3, 14, "رحلت امام خمینی"),
    (3, 15, "قیام ۱۵ خرداد"),
    (11, 22, "پیروزی انقلاب اسلامی"),
    (12, 29, "ملی شدن صنعت نفت"),
)

# Lunar / one-off official holidays keyed by Gregorian ISO (1404–1406).
# 1405 list from timestamp.ir; neighbouring years included for payroll continuity.
_LUNAR_AND_SPECIAL: dict[str, str] = {
    # 1404
    "2025-03-31": "عید فطر",
    "2025-04-01": "تعطیل عید فطر",
    "2025-06-06": "عید قربان",
    "2025-06-14": "عید غدیر",
    "2025-07-05": "تاسوعا",
    "2025-07-06": "عاشورا",
    "2025-08-14": "اربعین",
    "2025-08-22": "رحلت پیامبر و شهادت امام حسن",
    "2025-08-23": "شهادت امام رضا",
    "2025-08-31": "شهادت امام حسن عسکری",
    "2025-09-09": "ولادت پیامبر و امام صادق",
    "2025-11-24": "شهادت حضرت فاطمه",
    "2026-01-03": "ولادت امام علی",
    "2026-01-17": "مبعث پیامبر",
    "2026-02-04": "نیمه شعبان",
    "2026-03-09": "شهادت امام علی",
    "2026-03-20": "عید فطر",
    # 1405
    "2026-03-21": "عید نوروز / عید فطر",
    "2026-04-13": "شهادت امام جعفر صادق",
    "2026-05-24": "شهادت امام محمد باقر",
    "2026-05-27": "عید قربان",
    "2026-06-04": "رحلت امام خمینی / عید غدیر",
    "2026-06-24": "تاسوعا",
    "2026-06-25": "عاشورا",
    "2026-07-04": "تعطیلی استان تهران",
    "2026-07-05": "تعطیلی سراسری",
    "2026-07-06": "تعطیلی سراسری",
    "2026-07-07": "تعطیلی استان تهران",
    "2026-08-04": "اربعین",
    "2026-08-12": "رحلت پیامبر و شهادت امام حسن",
    "2026-08-13": "شهادت امام رضا",
    "2026-08-21": "شهادت امام حسن عسکری",
    "2026-08-30": "ولادت پیامبر و امام صادق",
    "2026-11-13": "شهادت حضرت فاطمه",
    "2026-12-23": "ولادت امام علی",
    "2027-01-06": "مبعث پیامبر",
    "2027-01-24": "نیمه شعبان",
    "2027-02-28": "شهادت امام علی",
    "2027-03-10": "عید فطر",
    "2027-03-11": "تعطیل عید فطر",
}

# 1406–1408: ESTIMATED, not the official calendar.
# The official Iranian calendar for these years was not available when this table
# was written, so the dates come from the standard tabular (arithmetic, civil
# epoch 16 July 622) Islamic calendar. That calendar matched the published 1405
# dates from Rajab 1447 onward, but real lunar holidays can still move by ±1 day.
# Once the official calendar is out, correct the dates here or with the file in
# INOTION_HOLIDAYS_FILE (see _load_override_file).
_LUNAR_ESTIMATED: dict[str, str] = {
    # 1406
    "2027-04-03": "شهادت امام جعفر صادق",  # 1448/10/25 AH = 1406/01/14
    "2027-05-17": "عید قربان",  # 1448/12/10 AH = 1406/02/27
    "2027-05-25": "عید غدیر",  # 1448/12/18 AH = 1406/03/04
    "2027-06-14": "تاسوعا",  # 1449/01/09 AH = 1406/03/24
    "2027-06-15": "عاشورا",  # 1449/01/10 AH = 1406/03/25
    "2027-07-25": "اربعین",  # 1449/02/20 AH = 1406/05/03
    "2027-08-02": "رحلت پیامبر و شهادت امام حسن",  # 1449/02/28 AH = 1406/05/11
    "2027-08-03": "شهادت امام رضا",  # 1449/02/29 AH = 1406/05/12
    "2027-08-11": "شهادت امام حسن عسکری",  # 1449/03/08 AH = 1406/05/20
    "2027-08-20": "ولادت پیامبر و امام صادق",  # 1449/03/17 AH = 1406/05/29
    "2027-11-03": "شهادت حضرت فاطمه",  # 1449/06/03 AH = 1406/08/12
    "2027-12-12": "ولادت امام علی",  # 1449/07/13 AH = 1406/09/21
    "2027-12-26": "مبعث پیامبر",  # 1449/07/27 AH = 1406/10/05
    "2028-01-13": "نیمه شعبان",  # 1449/08/15 AH = 1406/10/23
    "2028-02-17": "شهادت امام علی",  # 1449/09/21 AH = 1406/11/28
    "2028-02-27": "عید فطر",  # 1449/10/01 AH = 1406/12/08
    "2028-02-28": "تعطیل عید فطر",  # 1449/10/02 AH = 1406/12/09
    # 1407
    "2028-03-22": "شهادت امام جعفر صادق",  # 1449/10/25 AH = 1407/01/03
    "2028-05-05": "عید قربان",  # 1449/12/10 AH = 1407/02/16
    "2028-05-13": "عید غدیر",  # 1449/12/18 AH = 1407/02/24
    "2028-06-02": "تاسوعا",  # 1450/01/09 AH = 1407/03/13
    "2028-06-03": "عاشورا",  # 1450/01/10 AH = 1407/03/14
    "2028-07-13": "اربعین",  # 1450/02/20 AH = 1407/04/23
    "2028-07-21": "رحلت پیامبر و شهادت امام حسن",  # 1450/02/28 AH = 1407/04/31
    "2028-07-22": "شهادت امام رضا",  # 1450/02/29 AH = 1407/05/01
    "2028-07-30": "شهادت امام حسن عسکری",  # 1450/03/08 AH = 1407/05/09
    "2028-08-08": "ولادت پیامبر و امام صادق",  # 1450/03/17 AH = 1407/05/18
    "2028-10-22": "شهادت حضرت فاطمه",  # 1450/06/03 AH = 1407/08/01
    "2028-11-30": "ولادت امام علی",  # 1450/07/13 AH = 1407/09/10
    "2028-12-14": "مبعث پیامبر",  # 1450/07/27 AH = 1407/09/24
    "2029-01-01": "نیمه شعبان",  # 1450/08/15 AH = 1407/10/12
    "2029-02-05": "شهادت امام علی",  # 1450/09/21 AH = 1407/11/17
    "2029-02-15": "عید فطر",  # 1450/10/01 AH = 1407/11/27
    "2029-02-16": "تعطیل عید فطر",  # 1450/10/02 AH = 1407/11/28
    "2029-03-11": "شهادت امام جعفر صادق",  # 1450/10/25 AH = 1407/12/21
    # 1408
    "2029-04-24": "عید قربان",  # 1450/12/10 AH = 1408/02/05
    "2029-05-02": "عید غدیر",  # 1450/12/18 AH = 1408/02/13
    "2029-05-23": "تاسوعا",  # 1451/01/09 AH = 1408/03/03
    "2029-05-24": "عاشورا",  # 1451/01/10 AH = 1408/03/04
    "2029-07-03": "اربعین",  # 1451/02/20 AH = 1408/04/13
    "2029-07-11": "رحلت پیامبر و شهادت امام حسن",  # 1451/02/28 AH = 1408/04/21
    "2029-07-12": "شهادت امام رضا",  # 1451/02/29 AH = 1408/04/22
    "2029-07-20": "شهادت امام حسن عسکری",  # 1451/03/08 AH = 1408/04/30
    "2029-07-29": "ولادت پیامبر و امام صادق",  # 1451/03/17 AH = 1408/05/08
    "2029-10-12": "شهادت حضرت فاطمه",  # 1451/06/03 AH = 1408/07/21
    "2029-11-20": "ولادت امام علی",  # 1451/07/13 AH = 1408/08/30
    "2029-12-04": "مبعث پیامبر",  # 1451/07/27 AH = 1408/09/14
    "2029-12-22": "نیمه شعبان",  # 1451/08/15 AH = 1408/10/02
    "2030-01-26": "شهادت امام علی",  # 1451/09/21 AH = 1408/11/07
    "2030-02-05": "عید فطر",  # 1451/10/01 AH = 1408/11/17
    "2030-02-06": "تعطیل عید فطر",  # 1451/10/02 AH = 1408/11/18
    "2030-03-01": "شهادت امام جعفر صادق",  # 1451/10/25 AH = 1408/12/11
}

# Lunar coverage starts in 1404 (see _LUNAR_AND_SPECIAL) and ends with this Jalali year.
LUNAR_COVERAGE_LAST_YEAR = 1408
# Fixed (solar) holidays can be computed for any year; keep a wide window.
_FIXED_YEARS = range(1395, 1431)


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        355666
        + 365 * gy
        + (gy2 + 3) // 4
        - (gy2 + 99) // 100
        + (gy2 + 399) // 400
        + gd
        + g_d_m[gm - 1]
    )
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> tuple[int, int, int]:
    jy2 = jy + 1595
    days = -355668 + (365 * jy2) + (jy2 // 33) * 8 + ((jy2 % 33) + 3) // 4 + jd
    if jm < 7:
        days += (jm - 1) * 31
    else:
        days += (jm - 7) * 30 + 186
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        gy += 100 * ((days - 1) // 36524)
        days = (days - 1) % 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = gy % 4 == 0 and (gy % 100 != 0 or gy % 400 == 0)
    sal_a = [0, 31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 1
    for i in range(1, 13):
        v = sal_a[i]
        if gd <= v:
            gm = i
            break
        gd -= v
    return gy, gm, gd


def jalali_month_length(jy: int, jm: int) -> int:
    if jm <= 6:
        return 31
    if jm <= 11:
        return 30
    # اسفند: اگر فردای ۲۹ اسفند همان ۱ فروردین سال بعد باشد، اسفند ۲۹ روزه است.
    gy, gm, gd = jalali_to_gregorian(jy, 12, 29)
    nxt = date(gy, gm, gd) + timedelta(days=1)
    jy2, jm2, _ = gregorian_to_jalali(nxt.year, nxt.month, nxt.day)
    return 29 if (jy2, jm2) == (jy + 1, 1) else 30


_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")


def parse_date_input(raw: Any) -> str:
    """تاریخ ورودی را به تاریخ میلادی ISO تبدیل می‌کند.

    شمسی (۱۴۰۴/۰۹/۱۹ یا 1404-9-19)، ارقام فارسی و عربی، و میلادی ISO
    (2025-12-10، با یا بدون ساعت) پذیرفته می‌شود. تاریخ ناموجود رد می‌شود.
    """
    text = str(raw if raw is not None else "").strip().translate(_DIGITS)
    for mark in ("‎", "‏", "‌", "‪", "‫", "‬"):
        text = text.replace(mark, "")
    text = re.split(r"[T\s]", text, maxsplit=1)[0] if text else text
    text = text.replace("/", "-").replace(".", "-")
    match = _DATE_RE.match(text)
    if not match:
        raise ValueError(f"تاریخ نامعتبر است: {raw}")
    y, m, d = (int(part) for part in match.groups())
    if 1300 <= y <= 1499:
        if not 1 <= m <= 12 or not 1 <= d <= jalali_month_length(y, m):
            raise ValueError(f"تاریخ شمسی نامعتبر است: {raw}")
        gy, gm, gd = jalali_to_gregorian(y, m, d)
        return date(gy, gm, gd).isoformat()
    if 1900 <= y <= 2199:
        try:
            return date(y, m, d).isoformat()
        except ValueError:
            raise ValueError(f"تاریخ میلادی نامعتبر است: {raw}") from None
    raise ValueError(f"تاریخ نامعتبر است: {raw}")


def is_iso_date(raw: Any) -> bool:
    """فقط تاریخ میلادی ذخیره‌شده به شکل YYYY-MM-DD."""
    text = str(raw or "")
    if len(text) != 10:
        return False
    try:
        return 1900 <= date.fromisoformat(text).year <= 2199
    except ValueError:
        return False


def parse_iso_date(work_date: str) -> date:
    y, m, d = (int(x) for x in work_date.split("-"))
    return date(y, m, d)


def to_jalali_tuple(work_date: str) -> tuple[int, int, int]:
    d = parse_iso_date(work_date)
    return gregorian_to_jalali(d.year, d.month, d.day)


def jalali_label(work_date: str) -> str:
    jy, jm, jd = to_jalali_tuple(work_date)
    wd = WEEKDAYS_FA[parse_iso_date(work_date).weekday()]
    return f"{wd} {fa_digits(jd)} {JALALI_MONTHS[jm - 1]} {fa_digits(jy)}"


def jalali_short(work_date: str) -> str:
    jy, jm, jd = to_jalali_tuple(work_date)
    return f"{fa_digits(jd)} {JALALI_MONTHS[jm - 1]} {fa_digits(jy)}"


def jalali_iso(work_date: str) -> str:
    jy, jm, jd = to_jalali_tuple(work_date)
    return f"{jy:04d}-{jm:02d}-{jd:02d}"


def jalali_month_bounds(jy: int, jm: int) -> tuple[str, str]:
    last = jalali_month_length(jy, jm)
    s = date(*jalali_to_gregorian(jy, jm, 1))
    e = date(*jalali_to_gregorian(jy, jm, last))
    return s.isoformat(), e.isoformat()


def iter_dates(start: str, end: str) -> Iterable[str]:
    cur = parse_iso_date(start)
    last = parse_iso_date(end)
    while cur <= last:
        yield cur.isoformat()
        cur += timedelta(days=1)


def _fixed_holiday_map(years: Iterable[int]) -> dict[str, str]:
    out: dict[str, str] = {}
    for jy in years:
        for jm, jd, title in _FIXED_JALALI:
            if jd > jalali_month_length(jy, jm):
                continue
            gy, gm, gd = jalali_to_gregorian(jy, jm, jd)
            out[date(gy, gm, gd).isoformat()] = title
    return out


_HOLIDAYS: dict[str, str] | None = None
_LUNAR_LAST_DATE: str | None = None


def _merge_title(base: str | None, extra: str) -> str:
    if not base or base in extra:
        return extra
    if extra in base:
        return base
    return f"{base} / {extra}"


def _load_override_file(path: str) -> tuple[dict[str, str], set[str]]:
    """فایل JSON تعطیلات اضافه/حذفی را می‌خواند.

    قالب‌های پذیرفته:
      [{"date": "2027-06-14", "title": "تاسوعا"}, {"date": "2027-06-15", "remove": true}]
      {"holidays": [{"date": ..., "title": ...}], "remove": ["2027-06-16", ...]}
    تاریخ می‌تواند شمسی یا میلادی باشد. ردیف خراب نادیده گرفته و ثبت می‌شود.
    """
    add: dict[str, str] = {}
    remove: set[str] = set()
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        log.warning("holiday override file %s could not be read: %s", path, exc)
        return add, remove
    entries: list[Any] = []
    removals: list[Any] = []
    if isinstance(data, list):
        entries = data
    elif isinstance(data, dict):
        entries = list(data.get("holidays") or data.get("add") or [])
        removals = list(data.get("remove") or [])
    else:
        log.warning("holiday override file %s must hold a list or an object", path)
        return add, remove
    for item in removals:
        raw = item.get("date") if isinstance(item, dict) else item
        try:
            remove.add(parse_date_input(raw))
        except ValueError:
            log.warning("holiday override: bad remove date %r", raw)
    for item in entries:
        if not isinstance(item, dict):
            log.warning("holiday override: skipped entry %r", item)
            continue
        try:
            day = parse_date_input(item.get("date"))
        except ValueError:
            log.warning("holiday override: bad date %r", item.get("date"))
            continue
        if item.get("remove"):
            remove.add(day)
            continue
        title = str(item.get("title") or "").strip() or "تعطیل رسمی"
        add[day] = title
    return add, remove


def _warn_if_coverage_ending(last_date: str, today: date | None = None) -> bool:
    """اگر تا پایان آخرین سالِ دارای تعطیلات قمری کمتر از ۶۰ روز مانده باشد هشدار می‌دهد."""
    last = parse_iso_date(last_date)
    jy, _, _ = gregorian_to_jalali(last.year, last.month, last.day)
    year_end = date(*jalali_to_gregorian(jy, 12, jalali_month_length(jy, 12)))
    now = today or date.today()
    if now >= year_end - timedelta(days=HOLIDAY_WARN_DAYS):
        log.warning(
            "official lunar holidays are only known until %s (Jalali %s); add the next year "
            "to jalali._LUNAR_ESTIMATED or to the %s file",
            year_end.isoformat(),
            jy,
            HOLIDAYS_FILE_ENV,
        )
        return True
    return False


def official_holidays() -> dict[str, str]:
    global _HOLIDAYS, _LUNAR_LAST_DATE
    if _HOLIDAYS is None:
        merged = _fixed_holiday_map(_FIXED_YEARS)
        lunar = {**_LUNAR_AND_SPECIAL, **_LUNAR_ESTIMATED}
        path = os.environ.get(HOLIDAYS_FILE_ENV, "").strip()
        removed: set[str] = set()
        if path:
            extra, removed = _load_override_file(path)
            lunar.update(extra)
        for day, title in lunar.items():
            merged[day] = _merge_title(merged.get(day), title)
        for day in removed:
            merged.pop(day, None)
            lunar.pop(day, None)
        _LUNAR_LAST_DATE = max(lunar) if lunar else None
        _HOLIDAYS = merged
        if _LUNAR_LAST_DATE:
            _warn_if_coverage_ending(_LUNAR_LAST_DATE)
    return _HOLIDAYS


def reload_holidays() -> dict[str, str]:
    """کش تعطیلات را پاک می‌کند تا فایل جایگزین دوباره خوانده شود."""
    global _HOLIDAYS, _LUNAR_LAST_DATE
    _HOLIDAYS = None
    _LUNAR_LAST_DATE = None
    return official_holidays()


def lunar_coverage_last_date() -> str | None:
    official_holidays()
    return _LUNAR_LAST_DATE


def holiday_title(work_date: str) -> str | None:
    return official_holidays().get(work_date)


def is_public_holiday(work_date: str) -> bool:
    return work_date in official_holidays()


def date_info(work_date: str) -> dict:
    d = parse_iso_date(work_date)
    jy, jm, jd = gregorian_to_jalali(d.year, d.month, d.day)
    title = holiday_title(work_date)
    return {
        "gregorian": work_date,
        "jalali": f"{jy:04d}-{jm:02d}-{jd:02d}",
        "label": jalali_label(work_date),
        "short": jalali_short(work_date),
        "weekday": WEEKDAYS_FA[d.weekday()],
        "holiday": title,
    }
