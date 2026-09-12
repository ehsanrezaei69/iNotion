"""Jalali (Shamsi) calendar helpers and official Iranian holidays."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable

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
    gy, gm, gd = jalali_to_gregorian(jy, 12, 29)
    nxt = date(gy, gm, gd) + timedelta(days=1)
    jy2, jm2, _ = gregorian_to_jalali(nxt.year, nxt.month, nxt.day)
    return 30 if (jy2, jm2) == (jy + 1, 1) else 29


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
            if jm == 12 and jd == 29 and jalali_month_length(jy, 12) < 29:
                continue
            gy, gm, gd = jalali_to_gregorian(jy, jm, jd)
            out[date(gy, gm, gd).isoformat()] = title
    return out


_HOLIDAYS: dict[str, str] | None = None


def official_holidays() -> dict[str, str]:
    global _HOLIDAYS
    if _HOLIDAYS is None:
        merged = _fixed_holiday_map(range(1403, 1408))
        merged.update(_LUNAR_AND_SPECIAL)
        _HOLIDAYS = merged
    return _HOLIDAYS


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
