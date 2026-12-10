from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from inotion.repository import Repository
from inotion.web import attendance as att
from inotion.web import auth_routes, jalali as jal
from inotion.web import settings_web

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/attendance", tags=["attendance"])

YESTERDAY_CHECKOUT_CODE = "yesterday_checkout_time_required"


class CheckoutTimeRequired(HTTPException):
    """خروج دیروز بیرون از پنجرهٔ شب‌کاری؛ کاربر باید ساعت واقعی خروج را بدهد.

    API این را با کد ۴۰۹ و بدنهٔ payload() برمی‌گرداند. دستیار فقط detail را می‌بیند.
    """

    def __init__(self, work_date: str, *, admin: bool) -> None:
        super().__init__(status_code=409, detail=att.yesterday_checkout_message(work_date, admin=admin))
        self.work_date = work_date
        self.admin = admin

    def payload(self) -> dict[str, Any]:
        return {
            "detail": self.detail,
            "code": YESTERDAY_CHECKOUT_CODE,
            "needs_time": True,
            "field": "check_out",
            "work_date": self.work_date,
            "work_date_jalali": jal.jalali_iso(self.work_date),
            "pending_on_submit": not self.admin,
        }


def _work_date_or_400(raw: str | None, *, default_today: bool = True) -> str:
    if not raw:
        if default_today:
            return att.work_date_of(att.now_local())
        raise HTTPException(status_code=400, detail="تاریخ کاری لازم است")
    try:
        return att.normalize_work_date(raw)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"تاریخ کاری نامعتبر است: {raw}") from e


def _identity(request: Request) -> str:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=401, detail="login required")
    owner = auth_routes.session_owner_id(request)
    if not owner:
        raise HTTPException(status_code=401, detail="login required")
    return owner


def _user_phone(identity: str, r: Repository) -> str | None:
    u = r.get_user_by_login(identity) or r.get_user_by_email(identity)
    if not u:
        return identity if identity.startswith("09") else None
    return u.get("phone") or (identity if str(identity).startswith("09") else None)


def _is_admin(request: Request, r: Repository, identity: str) -> bool:
    return att.identity_is_admin(
        identity,
        _user_phone(identity, r),
        settings_web.attendance_admin_phones_raw(),
    )


def _require_admin(request: Request, r: Repository, identity: str) -> None:
    if not _is_admin(request, r, identity):
        raise HTTPException(status_code=403, detail="فقط ادمین می‌تواند این بخش را ببیند")


def _excuse_for(r: Repository, identity: str, work_date: str) -> datetime | None:
    """دیرترین پایان مرخصی ساعتی تأییدشدهٔ آن روز (حتی اگر داخل بازهٔ دورکاری باشد)."""
    if not work_date:
        return None
    return att.latest_hourly_excuse(r.approved_leaves_covering(identity, work_date), work_date)


def _decorate(
    day: dict[str, Any] | None,
    *,
    now: datetime | None = None,
    excused_until: datetime | None = None,
    r: Repository | None = None,
) -> dict[str, Any] | None:
    if not day:
        return None
    wd = str(day.get("work_date") or "")
    ident = str(day.get("user_identity") or "")
    try:
        extra = int(day.get("extra_deduct_minutes") or 0)
        late_enabled, grace_end = True, None
        if r is not None and ident and wd:
            late_enabled, grace_end = r.late_rule_for_date(ident, wd)
        stats = att.summarize_day(
            check_in_at=day.get("check_in_at"),
            check_out_at=day.get("check_out_at"),
            extra_deduct_minutes=extra,
            overtime_minutes=int(day.get("overtime_minutes") or 0),
            now=now,
            excused_until=excused_until,
            late_enabled=late_enabled,
            grace_end=grace_end,
        )
    except (TypeError, ValueError) as exc:
        # یک ردیف خراب قدیمی نباید کل صفحه را ۵۰۰ کند.
        log.warning("attendance day %s (%s %s) skipped: %s", day.get("id"), ident, wd, exc)
        out = dict(day)
        out["invalid"] = True
        out["date"] = _safe_date_pack(wd)
        return out
    out = dict(day)
    out.update(stats)
    out["late_rule_enabled"] = late_enabled
    out["late_grace"] = att.format_grace(grace_end or att.GRACE_END)
    if wd:
        out["date"] = _safe_date_pack(wd)
    return out


def _date_pack(work_date: str) -> dict[str, Any]:
    info = jal.date_info(work_date)
    info["off"] = att.is_off_day(work_date)
    info["off_reason"] = att.off_reason(work_date)
    return info


def _safe_date_pack(work_date: str) -> dict[str, Any] | None:
    if not work_date:
        return None
    try:
        return _date_pack(work_date)
    except (TypeError, ValueError) as exc:
        log.warning("bad attendance date %r skipped: %s", work_date, exc)
        return None


def _with_pending(r: Repository, identity: str, work_date: str, day: dict[str, Any] | None) -> dict[str, Any]:
    """روز با درخواست‌های در انتظارِ همان روز، برای بررسی ترتیب ورود/خروج پیش از صف مدیر.

    اگر ورود روزی هنوز در انتظار تأیید است، خروج همان روز هم باید بتواند در صف برود.
    """
    out = dict(day or {})
    out["work_date"] = work_date
    for field, key in (("check_in", "check_in_at"), ("check_out", "check_out_at")):
        if not out.get(key):
            pending = r.pending_correction_for(identity, work_date, field)
            if pending:
                out[key] = pending.get("proposed_at")
    return out


def _is_report_staff(u: dict[str, Any], env_raw: str | None) -> bool:
    return not att.identity_is_admin(
        u.get("identity") or u.get("email"),
        u.get("phone"),
        env_raw,
    )


def linked_identities(r: Repository, ident: str) -> list[str]:
    """همهٔ شناسه‌های یک حساب: نشست، موبایل، ایمیل و ایمیل دوم."""
    key = (ident or "").strip().lower()
    user = r.get_user_by_login(key) if key else None
    found: list[str] = []
    for cand in (
        key,
        (user or {}).get("phone"),
        (user or {}).get("email"),
        (user or {}).get("alt_email"),
    ):
        text = str(cand or "").strip().lower()
        if text and text not in found:
            found.append(text)
    return found


def resolve_attendance_identity(r: Repository, ident: str, work_date: str | None = None) -> str:
    """حضور را روی همان شناسه‌ای پیدا می‌کند که ورود زنده با آن ذخیره شده است."""
    cands = linked_identities(r, ident)
    if not cands:
        return (ident or "").strip().lower()
    if work_date:
        for cand in cands:
            if r.get_attendance_day(cand, work_date):
                return cand
    best = ""
    best_date = ""
    for cand in cands:
        rows = r.list_my_attendance(cand, limit=1)
        stamp = str((rows[0].get("work_date") if rows else "") or "")
        if stamp >= best_date and rows:
            best = cand
            best_date = stamp
    if best:
        return best
    user = r.get_user_by_login(cands[0])
    phone = str((user or {}).get("phone") or "").strip().lower()
    return phone or cands[0]


def _user_label(r: Repository, identity: str) -> dict[str, Any]:
    u = r.get_user_by_login(identity) or r.get_user_by_email(identity) or {}
    return {
        "identity": identity,
        "name": u.get("name") or identity,
        "phone": u.get("phone") or (identity if str(identity).startswith("09") else None),
    }


class PunchBody(BaseModel):
    source: Literal["live", "manual"] = "live"
    at: str | None = None
    work_date: str | None = None
    user: str | None = None  # admin-only: punch for someone else
    reason: str | None = Field(None, max_length=400)


class DeductBody(BaseModel):
    minutes: int = Field(..., ge=1, le=720)
    reason: str = Field(..., min_length=2, max_length=240)
    source: Literal["live", "manual"] = "live"
    work_date: str | None = None
    user: str | None = None


class RemoteDayBody(BaseModel):
    date: str = Field(..., min_length=8, max_length=12)
    minutes: int = Field(..., ge=1, le=12 * 60)
    task_ids: list[int] = Field(default_factory=list, max_length=30)


class LeaveBody(BaseModel):
    leave_type: Literal["daily", "hourly", "sick", "remote"] = "daily"
    start_date: str = Field(..., min_length=8, max_length=12)
    end_date: str = Field(..., min_length=8, max_length=12)
    start_time: str | None = None
    end_time: str | None = None
    minutes: int | None = Field(None, ge=15, le=12 * 60)
    reason: str | None = Field(None, max_length=400)
    days: list[RemoteDayBody] | None = Field(None, max_length=31)


class LeaveStatusBody(BaseModel):
    status: Literal["approved", "rejected"]


class CorrectionBody(BaseModel):
    field: Literal["check_in", "check_out"]
    work_date: str = Field(..., min_length=8, max_length=12)
    at: str = Field(..., min_length=8)
    reason: str | None = Field(None, max_length=400)


class CorrectionStatusBody(BaseModel):
    status: Literal["approved", "rejected"]


class AdminCorrectBody(BaseModel):
    user: str = Field(..., min_length=3)
    work_date: str = Field(..., min_length=8, max_length=12)
    check_in_at: str | None = None
    check_out_at: str | None = None
    note: str | None = None


class LateRuleDayBody(BaseModel):
    weekday: int | str
    enabled: bool
    grace: str = "09:00"
    exit_time: str | None = None


class LateRulesBody(BaseModel):
    user: str = Field(..., min_length=2)
    days: list[LateRuleDayBody] = Field(..., min_length=1, max_length=7)


def person_month_payload(r: Repository, identity: str, jy: int, jm: int) -> dict[str, Any]:
    """تقویم یک ماه برای یک نفر: ورود، خروج، کسر، افزایش و خالص هر روز."""
    if jm < 1 or jm > 12 or jy < 1300 or jy > 1500:
        raise HTTPException(status_code=400, detail="ماه نامعتبر است")
    month_meta = att.month_expected(jy, jm, jalali=True)
    month = r.list_attendance_range(identity, month_meta["start"], month_meta["end"])
    month_net = 0
    month_penalty = 0
    month_extra = 0
    month_ot = 0
    by_date = {str(d.get("work_date")): d for d in month}
    month_days = []
    for d in jal.iter_dates(month_meta["start"], month_meta["end"]):
        row = by_date.get(d) or {}
        info = jal.date_info(d)
        late_enabled, grace_end = r.late_rule_for_date(identity, d)
        try:
            stats = att.summarize_day(
                check_in_at=row.get("check_in_at"),
                check_out_at=row.get("check_out_at"),
                extra_deduct_minutes=int(row.get("extra_deduct_minutes") or 0),
                overtime_minutes=int(row.get("overtime_minutes") or 0),
                excused_until=_excuse_for(r, identity, d),
                late_enabled=late_enabled,
                grace_end=grace_end,
            )
            check_in = att.local_hhmm(row.get("check_in_at"))
            check_out = att.local_hhmm(row.get("check_out_at"))
        except (TypeError, ValueError) as exc:
            log.warning("month view: attendance row %s (%s %s) skipped: %s", row.get("id"), identity, d, exc)
            month_days.append({
                "date": d,
                "jalali": info.get("jalali"),
                "weekday": info.get("weekday"),
                "label": info.get("short") or info.get("label"),
                "holiday": info.get("holiday"),
                "weekend": att.is_weekend(d),
                "off_reason": att.off_reason(d),
                "check_in": None,
                "check_out": None,
                "extra_deduct_minutes": 0,
                "overtime_minutes": 0,
                "late_penalty_minutes": 0,
                "late_rule_enabled": late_enabled,
                "net_label": None,
                "invalid": True,
            })
            continue
        if row.get("check_out_at"):
            month_net += att.worked_minutes_without_late(stats)
        month_penalty += int(stats["late_penalty_minutes"])
        month_extra += int(stats["extra_deduct_minutes"])
        month_ot += int(stats["overtime_minutes"])
        month_days.append({
            "date": d,
            "jalali": info.get("jalali"),
            "weekday": info.get("weekday"),
            "label": info.get("short") or info.get("label"),
            "holiday": info.get("holiday"),
            "weekend": att.is_weekend(d),
            "off_reason": att.off_reason(d),
            "check_in": check_in,
            "check_out": check_out,
            "extra_deduct_minutes": int(row.get("extra_deduct_minutes") or 0),
            "overtime_minutes": int(row.get("overtime_minutes") or 0),
            "late_penalty_minutes": int(stats["late_penalty_minutes"]),
            "late_rule_enabled": late_enabled,
            "net_label": stats["net_label"] if row.get("check_in_at") else None,
        })
    return {
        **month_meta,
        "year": jy,
        "month": jm,
        "net_minutes": month_net,
        "net_label": att.fmt_hhmm(month_net),
        "late_penalty_minutes": month_penalty,
        "extra_deduct_minutes": month_extra,
        "overtime_minutes": month_ot,
        "days": month_days,
    }


def find_report_staff(r: Repository, query: str) -> dict[str, Any] | None:
    """همکار گزارش تیم را با نام، موبایل یا ایمیل پیدا می‌کند. مدیر در این فهرست نیست."""
    needle = (query or "").strip().lower()
    if not needle:
        return None
    env_raw = settings_web.attendance_admin_phones_raw()
    exact: dict[str, Any] | None = None
    named: list[dict[str, Any]] = []
    for u in r.list_staff_identities():
        if not _is_report_staff(u, env_raw):
            continue
        identity = str(u.get("identity") or "").strip().lower()
        phone = str(u.get("phone") or "").strip().lower()
        email = str(u.get("email") or "").strip().lower()
        name = str(u.get("name") or "").strip().lower()
        if needle in {identity, phone, email}:
            exact = u
            break
        if needle and needle in name:
            named.append(u)
    if exact:
        return exact
    if len(named) > 1:
        names = "، ".join(str(u.get("name") or "") for u in named[:6])
        raise HTTPException(status_code=409, detail=f"چند همکار با این نام هست: {names}")
    return named[0] if named else None


def attendance_home_payload(
    r: Repository, ident: str, jy: int | None = None, jm: int | None = None
) -> dict[str, Any]:
    """همان نمای شخصی حضور: جمع ماه، امروز، ۱۴ روز و درخواست‌ها."""
    ident = resolve_attendance_identity(r, ident)
    today = att.work_date_of(att.now_local())
    day = _decorate(
        r.get_attendance_day(ident, today),
        excused_until=_excuse_for(r, ident, today),
        r=r,
    )
    y = att.yesterday_date()
    yday = r.get_attendance_day(ident, y)
    open_yesterday = None
    can_close_yday_live = False
    yday_needs_time = False
    if yday and yday.get("check_in_at") and not yday.get("check_out_at"):
        open_yesterday = _decorate(yday, excused_until=_excuse_for(r, ident, y), r=r)
        can_close_yday_live = att.can_live_close_yesterday()
        yday_needs_time = not can_close_yday_live
    history = [
        _decorate(d, excused_until=_excuse_for(r, ident, str(d.get("work_date") or "")), r=r)
        for d in r.list_my_attendance(ident, limit=14)
    ]
    leaves = r.list_leave_requests(identity=ident, limit=20)
    now = att.now_local()
    cur_y, cur_m = att.jalali_month_of(now)
    if jy is None or jm is None:
        jy, jm = cur_y, cur_m
    month_payload = person_month_payload(r, ident, jy, jm)
    rule_on, rule_grace = r.late_rule_for_date(ident, today)
    covering = r.approved_leaves_covering(ident, today)
    pending_corr = r.list_attendance_corrections(identity=ident, status="pending", limit=20)
    pending_hours = r.list_hour_requests(identity=ident, status="pending", limit=40)
    return {
        "today": today,
        "today_info": _date_pack(today),
        "weekend": att.is_weekend(today),
        "holiday": att.is_public_holiday(today),
        "off_day": att.is_off_day(today),
        "off_reason": att.off_reason(today),
        "late_rule": {"enabled": rule_on, "grace": att.format_grace(rule_grace)},
        "policy": {
            "optional_start": "08:00",
            "grace_end": "09:00",
            "penalty": "هر ۶۰ دقیقه تأخیر = ۲۰ دقیقه کسر",
            "expected_hours": att.EXPECTED_HOURS_PER_DAY,
            "weekend": "پنجشنبه و جمعه",
            "holidays": "تعطیلات رسمی شمسی",
            "early_leave_penalty": False,
            "lunch_deducted": False,
            "overtime": False,
            "yesterday_live_until": att.format_grace(att.OVERNIGHT_CLOSE_UNTIL),
        },
        "day": day,
        "open_yesterday": open_yesterday,
        "can_close_yesterday_live": can_close_yday_live,
        "yesterday_checkout_needs_time": yday_needs_time,
        "history": history,
        "leaves": leaves,
        "pending_corrections": pending_corr,
        "pending_hour_requests": pending_hours,
        "on_leave": any(lv.get("leave_type") != "remote" for lv in covering),
        "on_remote": any(lv.get("leave_type") == "remote" for lv in covering),
        "today_leaves": covering,
        "month": month_payload,
    }


@router.get("/me")
def attendance_me(
    request: Request, jy: int | None = None, jm: int | None = None
) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        payload = attendance_home_payload(r, ident, jy, jm)
        payload["is_admin"] = _is_admin(request, r, ident)
        return payload
    finally:
        r.close()


def _hide_contact(value: Any) -> Any:
    hidden = {"user_identity", "phone", "identity", "alt_email", "email", "owner_email"}
    if isinstance(value, dict):
        return {key: _hide_contact(item) for key, item in value.items() if key not in hidden}
    if isinstance(value, list):
        return [_hide_contact(item) for item in value]
    return value


@router.get("/admin/staff-home")
def admin_staff_home(
    request: Request,
    user: str,
    jy: int | None = None,
    jm: int | None = None,
) -> dict[str, Any]:
    """نمای شخصی حضور یک همکار، همان چیزی که خودش می‌بیند. فقط مدیر."""
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        staff = find_report_staff(r, user)
        if not staff:
            raise HTTPException(status_code=404, detail="همکار در گزارش تیم پیدا نشد")
        target = str(staff.get("identity") or "").strip().lower()
        payload = attendance_home_payload(r, target, jy, jm)
        payload["is_admin"] = False
        payload["name"] = staff.get("name") or target
        return _hide_contact(payload)
    finally:
        r.close()


def _resolve_target(
    r: Repository, ident: str, user: str | None, *, admin: bool, work_date: str | None = None
) -> str:
    """صاحب روز: خود کاربر یا (فقط برای مدیر) همکار دیگر، روی همان شناسه‌ای که حضور با آن ذخیره شده."""
    requested = ident
    if user and not r.same_person(user, ident):
        if not admin:
            raise HTTPException(status_code=403, detail="فقط ادمین می‌تواند برای دیگران ثبت کند")
        requested = user
    return resolve_attendance_identity(r, requested.strip().lower(), work_date)


def _parse_punch_at(at: str | None, source: str, work_date: str | None = None) -> datetime:
    if source == "manual":
        if not at:
            raise HTTPException(status_code=400, detail="برای ثبت دستی، ساعت را وارد کنید")
        raw = str(at).strip().translate(att._FA_DIGITS)
        clock_only = "-" not in raw and "T" not in raw.upper() and " " not in raw
        if clock_only:
            try:
                hhmm = att.normalize_hhmm(raw)
                day = datetime.fromisoformat(
                    att.normalize_work_date(work_date) if work_date else att.work_date_of(att.now_local())
                ).date()
            except ValueError as e:
                raise HTTPException(status_code=400, detail="ساعت یا تاریخ کاری نامعتبر است") from e
            hour, minute = (int(part) for part in hhmm.split(":"))
            return datetime(day.year, day.month, day.day, hour, minute, tzinfo=att.tz())
        try:
            return att.parse_local_wall(raw)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
    return att.now_local()


def apply_user_punch(
    r: Repository,
    ident: str,
    *,
    kind: Literal["in", "out"],
    source: Literal["live", "manual"],
    at: str | None,
    work_date: str | None,
    reason: str | None,
    admin: bool,
    user: str | None = None,
) -> dict[str, Any]:
    """ورود/خروج زنده یا دستی — همان سیاست API برای دستیار هم استفاده می‌شود.

    خروج زندهٔ دیروز فقط تا ۰۶:۰۰ (شب‌کاری واقعی) با همان ساعت واقعی ثبت می‌شود؛ بعد از آن
    CheckoutTimeRequired (۴۰۹) می‌دهد تا کاربر ساعت واقعی خروج را دستی بفرستد.
    ثبت دستی کارمند طبق att.manual_approval_reason مستقیم یا با تأیید مدیر است.
    """
    if user and not admin and not r.same_person(user, ident):
        raise HTTPException(status_code=403, detail="فقط ادمین می‌تواند برای دیگران ثبت کند")
    requested = (user or ident).strip().lower()
    when = _parse_punch_at(at, source, work_date)
    if work_date:
        wd = _work_date_or_400(work_date)
    else:
        wd = att.work_date_of(when)
    now = att.now_local()
    today = att.work_date_of(now)
    yesterday = att.yesterday_date(now)
    field: Literal["check_in", "check_out"] = "check_in" if kind == "in" else "check_out"
    if source == "manual":
        when = att.align_punch_clock(wd, field, when)

    if kind == "in":
        if source == "live" and wd != today:
            raise HTTPException(status_code=400, detail="ورود زنده فقط برای امروز است؛ برای روز دیگر ثبت دستی بزن")
    elif source == "live":
        if not work_date:
            today_day = r.get_attendance_day(resolve_attendance_identity(r, requested, today), today)
            yday = r.get_attendance_day(resolve_attendance_identity(r, requested, yesterday), yesterday)
            if today_day and today_day.get("check_in_at") and not today_day.get("check_out_at"):
                wd = today
            elif yday and yday.get("check_in_at") and not yday.get("check_out_at"):
                wd = yesterday
            else:
                wd = today
        if wd == yesterday:
            # فراموشی خروج: بستن صبح روز بعد ساعت‌ها حضور جعلی می‌سازد.
            if not att.can_live_close_yesterday(now):
                raise CheckoutTimeRequired(wd, admin=admin)
        elif wd != today:
            raise HTTPException(
                status_code=400,
                detail="خروج زنده فقط برای امروز یا شیفت شب دیروز است؛ برای روزهای قبل ساعت واقعی را دستی ثبت کن",
            )
    target = resolve_attendance_identity(r, requested, wd)

    existing = r.get_attendance_day(target, wd)
    existing_val = (existing or {}).get("check_in_at" if kind == "in" else "check_out_at")
    approval = (
        att.manual_approval_reason(wd, field, has_value=bool(existing_val), admin=admin, now=now)
        if source == "manual"
        else None
    )
    if approval:
        pending = r.list_attendance_corrections(identity=target, status="pending", limit=40)
        same = [
            c for c in pending
            if str(c.get("work_date") or "") == wd and c.get("field") == field
        ]
        order_err = att.punch_order_error(_with_pending(r, target, wd, existing), field, when)
        if order_err:
            raise HTTPException(status_code=400, detail=order_err)
        if same:
            return {
                "ok": True,
                "pending": True,
                "already_submitted": True,
                "count": len(same),
                "correction": same[0],
                "day": _decorate(existing, r=r),
                "message": "درخواست ورود/خروج برای این روز از قبل ثبت شده و منتظر تأیید مدیر است",
            }
        try:
            corr = r.create_attendance_correction(
                target,
                work_date=wd,
                field=field,
                proposed_at=att.to_utc_iso(when),
                reason=reason,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {
            "ok": True,
            "pending": True,
            "queued_future": approval == "future",
            "approval_reason": approval,
            "correction": corr,
            "day": _decorate(existing, r=r),
            "message": att.APPROVAL_MESSAGES[approval],
        }
    if source == "manual" and existing_val and admin:
        try:
            day = r.apply_punch_field(
                target, wd, field=field, at_iso=att.to_utc_iso(when), source="manual"
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "applied": True, "day": _decorate(day, r=r)}
    try:
        if kind == "in":
            day = r.punch_check_in(target, at_iso=att.to_utc_iso(when), source=source, work_date=wd)
        else:
            day = r.punch_check_out(target, at_iso=att.to_utc_iso(when), source=source, work_date=wd)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "day": _decorate(day, r=r)}


@router.post("/check-in")
def check_in(request: Request, body: PunchBody) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        return apply_user_punch(
            r, ident,
            kind="in", source=body.source, at=body.at,
            work_date=body.work_date, reason=body.reason, user=body.user,
            admin=_is_admin(request, r, ident),
        )
    finally:
        r.close()


@router.post("/check-out", response_model=None)
def check_out(request: Request, body: PunchBody) -> dict[str, Any] | JSONResponse:
    ident = _identity(request)
    r = Repository()
    try:
        return apply_user_punch(
            r, ident,
            kind="out", source=body.source, at=body.at,
            work_date=body.work_date, reason=body.reason, user=body.user,
            admin=_is_admin(request, r, ident),
        )
    except CheckoutTimeRequired as e:
        return JSONResponse(status_code=409, content=e.payload())
    finally:
        r.close()


@router.post("/deduct")
def deduct(request: Request, body: DeductBody) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        admin = _is_admin(request, r, ident)
        work_date = _work_date_or_400(body.work_date)
        target = _resolve_target(r, ident, body.user, admin=admin, work_date=work_date)
        try:
            day = r.add_attendance_deduction(
                target,
                work_date,
                minutes=body.minutes,
                reason=body.reason,
                source=body.source,
                created_by=ident,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "day": _decorate(day, r=r)}
    finally:
        r.close()


OVERTIME_PENDING_MESSAGE = "درخواست افزایش ساعت ثبت شد و پس از تأیید مدیر اعمال می‌شود"


def request_overtime(
    r: Repository,
    ident: str,
    *,
    minutes: int,
    reason: str,
    admin: bool,
    work_date: str | None = None,
    user: str | None = None,
) -> dict[str, Any]:
    """افزایش ساعت: مدیر همان لحظه اعمال می‌کند؛ کارمند برای خودش فقط درخواست تأیید می‌سازد.

    همین تابع باید برای ابزار add_overtime دستیار هم استفاده شود (admin=ctx.is_admin).
    """
    wd = _work_date_or_400(work_date)
    if wd > att.work_date_of(att.now_local()):
        raise HTTPException(status_code=400, detail="برای روز آینده نمی‌توان افزایش ساعت ثبت کرد")
    if int(minutes) < 1 or int(minutes) > 12 * 60:
        raise HTTPException(status_code=400, detail="مدت افزایش باید بین ۱ دقیقه و ۱۲ ساعت باشد")
    target = _resolve_target(r, ident, user, admin=admin, work_date=wd)
    if admin:
        try:
            day = r.add_attendance_overtime(target, wd, minutes=int(minutes), reason=reason)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "applied": True, "day": _decorate(day, r=r), "message": "افزایش ساعت اعمال شد"}
    try:
        req = r.create_overtime_request(target, work_date=wd, minutes=int(minutes), reason=reason)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {
        "ok": True,
        "pending": True,
        "request": req,
        "day": _decorate(r.get_attendance_day(target, wd), r=r),
        "message": OVERTIME_PENDING_MESSAGE,
    }


@router.post("/overtime")
def add_overtime(request: Request, body: DeductBody) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        return request_overtime(
            r,
            ident,
            minutes=body.minutes,
            reason=body.reason,
            admin=_is_admin(request, r, ident),
            work_date=body.work_date,
            user=body.user,
        )
    finally:
        r.close()


@router.delete("/deduct/{deduct_id}")
def delete_deduct(deduct_id: int, request: Request) -> dict[str, bool]:
    ident = _identity(request)
    r = Repository()
    try:
        admin = _is_admin(request, r, ident)
        try:
            ok = r.delete_attendance_deduction(ident, deduct_id, admin=admin)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e)) from e
        if not ok:
            raise HTTPException(status_code=404, detail="کسر یافت نشد")
        return {"ok": True}
    finally:
        r.close()


@router.post("/leave")
def create_leave(request: Request, body: LeaveBody) -> dict[str, Any]:
    """تاریخ شمسی یا میلادی پذیرفته و میلادی ذخیره می‌شود؛ بازه، ساعت و هم‌پوشانی در مخزن بررسی می‌شود."""
    ident = _identity(request)
    remote_days = None
    if body.leave_type == "remote":
        try:
            remote_days = att.normalize_remote_days(
                body.start_date,
                body.end_date,
                [day.model_dump() for day in (body.days or [])],
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
    r = Repository()
    try:
        try:
            row = r.create_leave_request(
                ident,
                leave_type=body.leave_type,
                start_date=body.start_date,
                end_date=body.end_date,
                start_time=body.start_time,
                end_time=body.end_time,
                minutes=body.minutes,
                reason=body.reason,
                remote_days=remote_days,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "leave": row}
    finally:
        r.close()


@router.get("/my-tasks")
def my_dashboard_tasks(request: Request) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        return {"items": r.list_dashboard_tasks(ident)}
    finally:
        r.close()


@router.get("/leave")
def list_leave(request: Request, status: str | None = None) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        admin = _is_admin(request, r, ident)
        rows = r.list_leave_requests(
            identity=None if admin else ident,
            status=status,
            limit=120 if admin else 40,
        )
        if admin:
            for row in rows:
                row.update(_user_label(r, str(row["user_identity"])))
        return {"is_admin": admin, "items": rows}
    finally:
        r.close()


@router.post("/leave/{leave_id}/status")
def set_leave_status(leave_id: int, body: LeaveStatusBody, request: Request) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        try:
            row = r.set_leave_status(leave_id, body.status, ident)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if not row:
            raise HTTPException(status_code=404, detail="مرخصی یافت نشد")
        return {"ok": True, "leave": row}
    finally:
        r.close()


@router.post("/leave/{leave_id}/cancel")
def cancel_own_leave(leave_id: int, request: Request) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        try:
            row = r.cancel_own_leave_request(leave_id, ident)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e)) from e
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if not row:
            raise HTTPException(status_code=404, detail="مرخصی یافت نشد")
        return {"ok": True, "cancelled": True, "leave": row}
    finally:
        r.close()


@router.get("/admin/day")
def admin_day(request: Request, date: str | None = None) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        work_date = _work_date_or_400(date)
        env_raw = settings_web.attendance_admin_phones_raw()
        staff = [u for u in r.list_staff_identities() if _is_report_staff(u, env_raw)]
        days = {str(d["user_identity"]).lower(): d for d in r.list_attendance_for_date(work_date)}
        leave_by: dict[str, list[dict[str, Any]]] = {}
        for x in r.approved_leaves_on_date(work_date):
            leave_by.setdefault(str(x["user_identity"]).lower(), []).append(x)
        rows = []
        for u in staff:
            uid = str(u.get("identity") or "").lower()
            if not uid:
                continue
            keys = [k for k in dict.fromkeys([uid, str(u.get("phone") or "").lower()]) if k]
            raw_day = next((days[k] for k in keys if k in days), None)
            day = _decorate(raw_day, r=r)
            lvs: list[dict[str, Any]] = []
            for k in keys:
                lvs.extend(x for x in leave_by.get(k, []) if x not in lvs)
            remote = any(x.get("leave_type") == "remote" for x in lvs)
            away = [x for x in lvs if x.get("leave_type") != "remote"]
            lv = (away or lvs or [None])[0]
            if remote and day and day.get("check_in_at"):
                status = "open" if day.get("open_shift") else "remote"
            elif remote:
                status = "remote"
            elif day and day.get("check_in_at"):
                status = "open" if day.get("open_shift") else "present"
            elif lv:
                status = "leave"
            elif att.is_weekend(work_date):
                status = "weekend"
            elif att.is_public_holiday(work_date):
                status = "holiday"
            else:
                status = "absent"
            rows.append(
                {
                    "identity": uid,
                    "name": u.get("name") or uid,
                    "phone": u.get("phone"),
                    "status": status,
                    "leave": lv,
                    "leaves": lvs,
                    "day": day,
                }
            )
        pending = r.list_leave_requests(status="pending", limit=50)
        for p in pending:
            p.update(_user_label(r, str(p["user_identity"])))
            p["start_info"] = _safe_date_pack(str(p["start_date"]))
            p["end_info"] = _safe_date_pack(str(p["end_date"]))
        pending_corr = r.list_attendance_corrections(status="pending", limit=50)
        for p in pending_corr:
            p.update(_user_label(r, str(p["user_identity"])))
            p["date"] = _safe_date_pack(str(p["work_date"]))
        pending_hours = r.list_hour_requests(status="pending", limit=80)
        for p in pending_hours:
            p.update(_user_label(r, str(p["user_identity"])))
            p["date"] = _safe_date_pack(str(p["work_date"]))
        present = sum(1 for x in rows if x["status"] in ("present", "open"))
        return {
            "date": work_date,
            "date_info": _date_pack(work_date),
            "weekend": att.is_weekend(work_date),
            "holiday": att.is_public_holiday(work_date),
            "off_day": att.is_off_day(work_date),
            "off_reason": att.off_reason(work_date),
            "counts": {
                "staff": len(rows),
                "present": present,
                "absent": sum(1 for x in rows if x["status"] == "absent"),
                "leave": sum(1 for x in rows if x["status"] == "leave"),
                "remote": sum(1 for x in rows if x["status"] == "remote"),
                "open": sum(1 for x in rows if x["status"] == "open"),
                "holiday": sum(1 for x in rows if x["status"] == "holiday"),
            },
            "rows": rows,
            "pending_leaves": pending,
            "pending_corrections": pending_corr,
            "pending_hour_requests": pending_hours,
        }
    finally:
        r.close()


def _roll_month(r: Repository, identity: str, days: list[dict[str, Any]]) -> dict[str, int]:
    net = penalty = extra = ot = 0
    closed = 0
    for d in days:
        wd = str(d.get("work_date") or "")
        try:
            late_enabled, grace_end = r.late_rule_for_date(identity, wd) if wd else (True, None)
            stats = att.summarize_day(
                check_in_at=d.get("check_in_at"),
                check_out_at=d.get("check_out_at"),
                extra_deduct_minutes=int(d.get("extra_deduct_minutes") or 0),
                overtime_minutes=int(d.get("overtime_minutes") or 0),
                late_enabled=late_enabled,
                grace_end=grace_end,
            )
        except (TypeError, ValueError) as exc:
            log.warning("month roll: attendance row %s (%s %s) skipped: %s", d.get("id"), identity, wd, exc)
            continue
        penalty += int(stats["late_penalty_minutes"])
        extra += int(stats["extra_deduct_minutes"])
        ot += int(stats["overtime_minutes"])
        if d.get("check_out_at"):
            net += att.worked_minutes_without_late(stats)
            closed += 1
    return {
        "net_minutes": net,
        "late_penalty_minutes": penalty,
        "extra_deduct_minutes": extra,
        "overtime_minutes": ot,
        "closed_days": closed,
    }


@router.get("/admin/month")
def admin_month(request: Request, year: int | None = None, month: int | None = None) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        now = att.now_local()
        if year is None or month is None:
            jy, jm = att.jalali_month_of(now)
        elif int(year) < 1600:
            jy, jm = int(year), int(month)
        else:
            jy, jm, _ = jal.gregorian_to_jalali(int(year), int(month), 1)
        y = jy
        m = jm
        meta = att.month_expected(jy, jm, jalali=True)
        start, end = meta["start"], meta["end"]
        wd = meta["workdays"]
        expected = meta["expected_minutes"]
        env_raw = settings_web.attendance_admin_phones_raw()
        days = r.list_attendance_range(None, start, end)
        by_user: dict[str, list[dict[str, Any]]] = {}
        for d in days:
            by_user.setdefault(str(d["user_identity"]).lower(), []).append(d)
        rows = []
        for u in r.list_staff_identities():
            if not _is_report_staff(u, env_raw):
                continue
            uid = str(u.get("identity") or "").lower()
            if not uid:
                continue
            roll = _roll_month(r, uid, by_user.get(uid, []))
            rows.append(
                {
                    "identity": uid,
                    "name": u.get("name") or uid,
                    "phone": u.get("phone"),
                    "workdays": wd,
                    "expected_minutes": expected,
                    "expected_label": att.fmt_hhmm(expected),
                    "net_minutes": roll["net_minutes"],
                    "net_label": att.fmt_hhmm(roll["net_minutes"]),
                    "late_penalty_minutes": roll["late_penalty_minutes"],
                    "extra_deduct_minutes": roll["extra_deduct_minutes"],
                    "closed_days": roll["closed_days"],
                    "overtime_minutes": roll["overtime_minutes"],
                }
            )
        return {**meta, "year": y, "month": m, "rows": rows}
    finally:
        r.close()


def late_rules_payload(r: Repository) -> dict[str, Any]:
    env_raw = settings_web.attendance_admin_phones_raw()
    people = []
    for u in r.list_staff_identities():
        if not _is_report_staff(u, env_raw):
            continue
        ident = str(u.get("identity") or "").strip().lower()
        if not ident:
            continue
        people.append({
            "identity": ident,
            "name": u.get("name") or ident,
            "days": r.late_rules_view(ident),
        })
    return {"people": people}


def save_late_rules(r: Repository, user: str, days: list[dict[str, Any]]) -> dict[str, Any]:
    staff = find_report_staff(r, user)
    if not staff:
        raise HTTPException(status_code=404, detail="همکار در گزارش تیم پیدا نشد")
    ident = str(staff.get("identity") or "")
    try:
        saved = r.set_late_rules(ident, days)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "name": staff.get("name"), "identity": ident.lower(), "days": saved}


@router.get("/admin/late-rules")
def admin_late_rules(request: Request) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        return late_rules_payload(r)
    finally:
        r.close()


@router.put("/admin/late-rules")
def admin_set_late_rules(body: LateRulesBody, request: Request) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        days = [d.model_dump(exclude_unset=True) for d in body.days]
        return save_late_rules(r, body.user, days)
    finally:
        r.close()


@router.get("/admin/staff-month")
def admin_staff_month(
    request: Request,
    user: str,
    year: int | None = None,
    month: int | None = None,
    date: str | None = None,
) -> dict[str, Any]:
    """تقویم ماه یک همکار برای گزارش تیم. فقط مدیر."""
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        staff = find_report_staff(r, user)
        if not staff:
            raise HTTPException(status_code=404, detail="همکار در گزارش تیم پیدا نشد")
        target = str(staff.get("identity") or "").strip().lower()
        if year is not None and month is not None:
            jy, jm = int(year), int(month)
        elif date:
            try:
                wd = att.normalize_work_date(date)
            except ValueError as e:
                raise HTTPException(status_code=400, detail="تاریخ نامعتبر است") from e
            gy, gm, gd = (int(part) for part in wd.split("-"))
            jy, jm, _ = jal.gregorian_to_jalali(gy, gm, gd)
        else:
            jy, jm = att.jalali_month_of(att.now_local())
        payload = person_month_payload(r, target, jy, jm)
        payload["identity"] = target
        payload["name"] = staff.get("name") or target
        return payload
    finally:
        r.close()


@router.post("/admin/correct")
def admin_correct(request: Request, body: AdminCorrectBody) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        # اول همه‌چیز بررسی می‌شود؛ ورودی خراب ۴۰۰ است و ردیف خالی ساخته نمی‌شود.
        work_date = _work_date_or_400(body.work_date, default_today=False)
        try:
            cin = att.to_utc_iso(att.parse_local_wall(body.check_in_at)) if body.check_in_at else None
            cout = att.to_utc_iso(att.parse_local_wall(body.check_out_at)) if body.check_out_at else None
        except ValueError as e:
            raise HTTPException(status_code=400, detail="ساعت ورود یا خروج نامعتبر است") from e
        target = resolve_attendance_identity(r, body.user, work_date)
        try:
            day = r.admin_set_attendance(
                target,
                work_date,
                check_in_at=cin,
                check_out_at=cout,
                note=body.note,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "day": _decorate(day, r=r)}
    finally:
        r.close()


@router.post("/correct")
def request_correction(request: Request, body: CorrectionBody) -> dict[str, Any]:
    """ثبت/اصلاح دستی یک ساعت. کارمند: طبق att.manual_approval_reason مستقیم یا در صف مدیر."""
    ident = _identity(request)
    work_date = _work_date_or_400(body.work_date, default_today=False)
    try:
        when = att.parse_local_wall(body.at)
    except ValueError as e:
        raise HTTPException(status_code=400, detail="ساعت نامعتبر است") from e
    date_err = att.punch_date_error(work_date, body.field, when)
    if date_err:
        raise HTTPException(status_code=400, detail=date_err)
    r = Repository()
    try:
        admin = _is_admin(request, r, ident)
        target = resolve_attendance_identity(r, ident, work_date)
        existing = r.get_attendance_day(target, work_date)
        at_iso = att.to_utc_iso(when)
        has = False
        if existing:
            has = bool(existing.get("check_in_at") if body.field == "check_in" else existing.get("check_out_at"))
        approval = att.manual_approval_reason(work_date, body.field, has_value=has, admin=admin)
        if not approval:
            try:
                day = r.apply_punch_field(
                    target, work_date, field=body.field, at_iso=at_iso, source="manual"
                )
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
            return {"ok": True, "applied": True, "day": _decorate(day, r=r)}
        order_err = att.punch_order_error(_with_pending(r, target, work_date, existing), body.field, when)
        if order_err:
            raise HTTPException(status_code=400, detail=order_err)
        try:
            corr = r.create_attendance_correction(
                target,
                work_date=work_date,
                field=body.field,
                proposed_at=at_iso,
                reason=body.reason,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {
            "ok": True,
            "pending": True,
            "approval_reason": approval,
            "message": att.APPROVAL_MESSAGES[approval],
            "correction": corr,
            "day": _decorate(existing, r=r),
        }
    finally:
        r.close()


@router.post("/correct/{corr_id}/status")
def set_correction_status(corr_id: int, body: CorrectionStatusBody, request: Request) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        try:
            row = r.set_attendance_correction_status(corr_id, body.status, ident)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if not row:
            raise HTTPException(status_code=404, detail="درخواست اصلاح یافت نشد")
        return {"ok": True, "correction": row}
    finally:
        r.close()


@router.post("/correct/{corr_id}/cancel")
def cancel_own_correction(corr_id: int, request: Request) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        try:
            row = r.cancel_own_attendance_correction(corr_id, ident)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e)) from e
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if not row:
            raise HTTPException(status_code=404, detail="درخواست اصلاح یافت نشد")
        return {"ok": True, "cancelled": True, "correction": row}
    finally:
        r.close()


@router.post("/hours/{req_id}/cancel")
def cancel_own_hour(req_id: int, request: Request) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        try:
            ok = r.delete_pending_hour_request(req_id, ident)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e)) from e
        if not ok:
            raise HTTPException(status_code=404, detail="درخواست کسر یا اضافه‌کار یافت نشد")
        return {"ok": True, "cancelled": True}
    finally:
        r.close()


@router.post("/hours/{req_id}/status")
def set_hour_status(req_id: int, body: CorrectionStatusBody, request: Request) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        try:
            row = r.set_hour_request_status(req_id, body.status, ident)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if not row:
            raise HTTPException(status_code=404, detail="درخواست کسر یا اضافه‌کار یافت نشد")
        return {"ok": True, "request": row}
    finally:
        r.close()
