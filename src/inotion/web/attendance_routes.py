from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from inotion.repository import Repository
from inotion.web import attendance as att
from inotion.web import auth_routes, settings_web

router = APIRouter(prefix="/api/attendance", tags=["attendance"])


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


def _decorate(day: dict[str, Any] | None, *, now: datetime | None = None) -> dict[str, Any] | None:
    if not day:
        return None
    extra = int(day.get("extra_deduct_minutes") or 0)
    stats = att.summarize_day(
        check_in_at=day.get("check_in_at"),
        check_out_at=day.get("check_out_at"),
        extra_deduct_minutes=extra,
        now=now,
    )
    out = dict(day)
    out.update(stats)
    return out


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


class DeductBody(BaseModel):
    minutes: int = Field(..., ge=1, le=720)
    reason: str = Field(..., min_length=2, max_length=240)
    source: Literal["live", "manual"] = "live"
    work_date: str | None = None
    user: str | None = None


class LeaveBody(BaseModel):
    leave_type: Literal["daily", "hourly", "sick", "remote"] = "daily"
    start_date: str = Field(..., min_length=8, max_length=12)
    end_date: str = Field(..., min_length=8, max_length=12)
    start_time: str | None = None
    end_time: str | None = None
    minutes: int | None = Field(None, ge=15, le=12 * 60)
    reason: str | None = Field(None, max_length=400)


class LeaveStatusBody(BaseModel):
    status: Literal["approved", "rejected"]


class AdminCorrectBody(BaseModel):
    user: str = Field(..., min_length=3)
    work_date: str = Field(..., min_length=8, max_length=12)
    check_in_at: str | None = None
    check_out_at: str | None = None
    note: str | None = None


@router.get("/me")
def attendance_me(request: Request) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        today = att.work_date_of(att.now_local())
        day = _decorate(r.get_attendance_day(ident, today))
        y = att.yesterday_date()
        yday = r.get_attendance_day(ident, y)
        open_yesterday = None
        can_close_yday_live = False
        if yday and yday.get("check_in_at") and not yday.get("check_out_at"):
            open_yesterday = _decorate(yday)
            can_close_yday_live = att.can_live_close_yesterday()
        history = [_decorate(d) for d in r.list_my_attendance(ident, limit=14)]
        leaves = r.list_leave_requests(identity=ident, limit=20)
        admin = _is_admin(request, r, ident)
        now = att.now_local()
        month = r.list_attendance_range(ident, *att.month_bounds(now.year, now.month))
        month_net = 0
        month_penalty = 0
        month_extra = 0
        for d in month:
            stats = att.summarize_day(
                check_in_at=d.get("check_in_at"),
                check_out_at=d.get("check_out_at"),
                extra_deduct_minutes=int(d.get("extra_deduct_minutes") or 0),
            )
            if d.get("check_out_at"):
                month_net += int(stats["net_minutes"])
            month_penalty += int(stats["late_penalty_minutes"])
            month_extra += int(stats["extra_deduct_minutes"])
        wd = att.workdays_in_month(now.year, now.month)
        covering = r.approved_leave_covering(ident, today)
        return {
            "today": today,
            "weekend": att.is_weekend(today),
            "is_admin": admin,
            "policy": {
                "optional_start": "08:00",
                "grace_end": "09:00",
                "penalty": "هر ۶۰ دقیقه تأخیر = ۲۰ دقیقه کسر",
                "expected_hours": 8,
                "weekend": "پنجشنبه و جمعه",
                "early_leave_penalty": False,
                "lunch_deducted": False,
                "overtime": False,
                "yesterday_live_until": "12:00",
            },
            "day": day,
            "open_yesterday": open_yesterday,
            "can_close_yesterday_live": can_close_yday_live,
            "history": history,
            "leaves": leaves,
            "on_leave": bool(covering and covering.get("leave_type") != "remote"),
            "on_remote": bool(covering and covering.get("leave_type") == "remote"),
            "month": {
                "year": now.year,
                "month": now.month,
                "workdays": wd,
                "expected_minutes": wd * att.EXPECTED_NET_MINUTES,
                "expected_label": att.fmt_hhmm(wd * att.EXPECTED_NET_MINUTES),
                "net_minutes": month_net,
                "net_label": att.fmt_hhmm(month_net),
                "late_penalty_minutes": month_penalty,
                "extra_deduct_minutes": month_extra,
                "overtime_minutes": 0,
            },
        }
    finally:
        r.close()


def _resolve_target(request: Request, r: Repository, ident: str, user: str | None) -> str:
    if not user:
        return ident
    if not _is_admin(request, r, ident):
        raise HTTPException(status_code=403, detail="فقط ادمین می‌تواند برای دیگران ثبت کند")
    return user.strip().lower()


def _parse_punch_at(body: PunchBody, source: str) -> datetime:
    if source == "manual":
        if not body.at:
            raise HTTPException(status_code=400, detail="برای ثبت دستی، ساعت را وارد کنید")
        try:
            return att.parse_local_wall(body.at)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
    return att.now_local()


@router.post("/check-in")
def check_in(request: Request, body: PunchBody) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        target = _resolve_target(request, r, ident, body.user)
        source = body.source
        when = _parse_punch_at(body, source)
        work_date = body.work_date or att.work_date_of(when)
        if source == "live" and work_date != att.work_date_of(att.now_local()):
            raise HTTPException(status_code=400, detail="ورود زنده فقط برای امروز است؛ برای روز دیگر ثبت دستی بزن")
        try:
            day = r.punch_check_in(target, at_iso=att.to_utc_iso(when), source=source, work_date=work_date)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "day": _decorate(day)}
    finally:
        r.close()


@router.post("/check-out")
def check_out(request: Request, body: PunchBody) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        target = _resolve_target(request, r, ident, body.user)
        source = body.source
        when = _parse_punch_at(body, source)
        work_date = body.work_date or att.work_date_of(when)
        if source == "live" and not body.work_date:
            today = att.work_date_of(att.now_local())
            today_day = r.get_attendance_day(target, today)
            if today_day and today_day.get("check_in_at") and not today_day.get("check_out_at"):
                work_date = today
            else:
                y = att.yesterday_date()
                yday = r.get_attendance_day(target, y)
                if yday and yday.get("check_in_at") and not yday.get("check_out_at"):
                    if not att.can_live_close_yesterday():
                        raise HTTPException(
                            status_code=400,
                            detail="فرصت بستن زندهٔ خروج دیروز تا ۱۲ ظهر بود؛ الان فقط ثبت دستی بزن",
                        )
                    work_date = y
                else:
                    work_date = today
        elif source == "live" and body.work_date == att.yesterday_date() and not att.can_live_close_yesterday():
            raise HTTPException(
                status_code=400,
                detail="فرصت بستن زندهٔ خروج دیروز تا ۱۲ ظهر بود؛ الان فقط ثبت دستی بزن",
            )
        if source == "live" and work_date != att.work_date_of(att.now_local()):
            when = att.clamp_to_work_date_end(when, work_date)
        try:
            day = r.punch_check_out(target, at_iso=att.to_utc_iso(when), source=source, work_date=work_date)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "day": _decorate(day)}
    finally:
        r.close()


@router.post("/deduct")
def deduct(request: Request, body: DeductBody) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        target = _resolve_target(request, r, ident, body.user)
        work_date = body.work_date or att.work_date_of(att.now_local())
        try:
            day = r.add_attendance_deduction(
                target,
                work_date,
                minutes=body.minutes,
                reason=body.reason,
                source=body.source,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "day": _decorate(day)}
    finally:
        r.close()


@router.delete("/deduct/{deduct_id}")
def delete_deduct(deduct_id: int, request: Request) -> dict[str, bool]:
    ident = _identity(request)
    r = Repository()
    try:
        admin = _is_admin(request, r, ident)
        ok = r.delete_attendance_deduction(ident, deduct_id, admin=admin)
        if not ok:
            raise HTTPException(status_code=404, detail="کسر یافت نشد")
        return {"ok": True}
    finally:
        r.close()


@router.post("/leave")
def create_leave(request: Request, body: LeaveBody) -> dict[str, Any]:
    ident = _identity(request)
    if body.end_date < body.start_date:
        raise HTTPException(status_code=400, detail="تاریخ پایان از شروع کوچک‌تر است")
    if body.leave_type == "hourly" and not body.minutes:
        raise HTTPException(status_code=400, detail="برای مرخصی ساعتی، مدت دقیقه را وارد کنید")
    r = Repository()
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
        )
        return {"ok": True, "leave": row}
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
        row = r.set_leave_status(leave_id, body.status, ident)
        if not row:
            raise HTTPException(status_code=404, detail="مرخصی یافت نشد")
        return {"ok": True, "leave": row}
    finally:
        r.close()


@router.get("/admin/day")
def admin_day(request: Request, date: str | None = None) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        work_date = date or att.work_date_of(att.now_local())
        staff = r.list_staff_identities()
        days = {str(d["user_identity"]).lower(): d for d in r.list_attendance_for_date(work_date)}
        leaves = r.approved_leaves_on_date(work_date)
        leave_by = {str(x["user_identity"]).lower(): x for x in leaves}
        rows = []
        for u in staff:
            uid = str(u.get("identity") or "").lower()
            if not uid:
                continue
            day = _decorate(days.get(uid))
            lv = leave_by.get(uid)
            remote = bool(lv and lv.get("leave_type") == "remote")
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
            else:
                status = "absent"
            rows.append(
                {
                    "identity": uid,
                    "name": u.get("name") or uid,
                    "phone": u.get("phone"),
                    "status": status,
                    "leave": lv,
                    "day": day,
                }
            )
        pending = r.list_leave_requests(status="pending", limit=50)
        for p in pending:
            p.update(_user_label(r, str(p["user_identity"])))
        present = sum(1 for x in rows if x["status"] in ("present", "open"))
        return {
            "date": work_date,
            "weekend": att.is_weekend(work_date),
            "counts": {
                "staff": len(rows),
                "present": present,
                "absent": sum(1 for x in rows if x["status"] == "absent"),
                "leave": sum(1 for x in rows if x["status"] == "leave"),
                "remote": sum(1 for x in rows if x["status"] == "remote"),
                "open": sum(1 for x in rows if x["status"] == "open"),
            },
            "rows": rows,
            "pending_leaves": pending,
        }
    finally:
        r.close()


def _roll_month(days: list[dict[str, Any]]) -> dict[str, int]:
    net = penalty = extra = 0
    closed = 0
    for d in days:
        stats = att.summarize_day(
            check_in_at=d.get("check_in_at"),
            check_out_at=d.get("check_out_at"),
            extra_deduct_minutes=int(d.get("extra_deduct_minutes") or 0),
        )
        penalty += int(stats["late_penalty_minutes"])
        extra += int(stats["extra_deduct_minutes"])
        if d.get("check_out_at"):
            net += int(stats["net_minutes"])
            closed += 1
    return {
        "net_minutes": net,
        "late_penalty_minutes": penalty,
        "extra_deduct_minutes": extra,
        "closed_days": closed,
    }


@router.get("/admin/month")
def admin_month(request: Request, year: int | None = None, month: int | None = None) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        now = att.now_local()
        y = int(year or now.year)
        m = int(month or now.month)
        start, end = att.month_bounds(y, m)
        wd = att.workdays_in_month(y, m)
        expected = wd * att.EXPECTED_NET_MINUTES
        days = r.list_attendance_range(None, start, end)
        by_user: dict[str, list[dict[str, Any]]] = {}
        for d in days:
            by_user.setdefault(str(d["user_identity"]).lower(), []).append(d)
        rows = []
        for u in r.list_staff_identities():
            uid = str(u.get("identity") or "").lower()
            if not uid:
                continue
            roll = _roll_month(by_user.get(uid, []))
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
                    "overtime_minutes": 0,
                }
            )
        return {"year": y, "month": m, "workdays": wd, "rows": rows}
    finally:
        r.close()


@router.post("/admin/correct")
def admin_correct(request: Request, body: AdminCorrectBody) -> dict[str, Any]:
    ident = _identity(request)
    r = Repository()
    try:
        _require_admin(request, r, ident)
        cin = att.to_utc_iso(att.parse_local_wall(body.check_in_at)) if body.check_in_at else None
        cout = att.to_utc_iso(att.parse_local_wall(body.check_out_at)) if body.check_out_at else None
        day = r.admin_set_attendance(
            body.user,
            body.work_date,
            check_in_at=cin,
            check_out_at=cout,
            note=body.note,
        )
        return {"ok": True, "day": _decorate(day)}
    finally:
        r.close()
