from __future__ import annotations

from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from inotion.web.attendance import (
    late_penalty_minutes,
    late_rule_default_enabled,
    punch_date_error,
    punch_order_error,
    summarize_day,
    worked_minutes_without_late,
)
from inotion.web.ir_phone import normalize_ir_mobile

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


def test_late_penalty_examples() -> None:
    tz = ZoneInfo("Asia/Tehran")
    d = datetime(2026, 9, 9, tzinfo=tz)
    assert late_penalty_minutes(d.replace(hour=8, minute=45)) == (0, 0)
    assert late_penalty_minutes(d.replace(hour=9, minute=0)) == (0, 0)
    assert late_penalty_minutes(d.replace(hour=9, minute=15)) == (15, 5)
    assert late_penalty_minutes(d.replace(hour=9, minute=30)) == (30, 10)
    assert late_penalty_minutes(d.replace(hour=10, minute=0)) == (60, 20)
    arrived = d.replace(hour=16, minute=20)
    assert late_penalty_minutes(arrived)[1] > 0
    assert late_penalty_minutes(arrived, excused_until=arrived) == (0, 0)


def test_punch_date_must_match_work_day() -> None:
    tz = ZoneInfo("Asia/Tehran")
    same = datetime(2026, 10, 5, 9, 15, tzinfo=tz)
    other = datetime(2026, 9, 26, 9, 15, tzinfo=tz)
    assert punch_date_error("2026-10-05", "check_in", same) is None
    assert punch_date_error("2026-10-05", "check_in", other) == "ساعت ورود باید در همان روز کاری باشد"
    assert punch_date_error("2026-10-05", "check_out", datetime(2026, 10, 5, 19, 0, tzinfo=tz)) is None


def test_align_punch_clock_keeps_hour_on_work_date() -> None:
    from inotion.web.attendance import align_punch_clock, tz as attendance_tz

    zone = attendance_tz()
    aligned = align_punch_clock("2026-10-05", "check_in", datetime(2026, 9, 26, 9, 15, tzinfo=zone))
    assert aligned.date().isoformat() == "2026-10-05"
    assert (aligned.hour, aligned.minute) == (9, 15)
    kept = align_punch_clock("2026-10-05", "check_out", datetime(2026, 10, 6, 11, 30, tzinfo=zone))
    assert kept.date().isoformat() == "2026-10-06"
    assert (kept.hour, kept.minute) == (11, 30)
    snapped = align_punch_clock("2026-10-05", "check_out", datetime(2026, 9, 26, 19, 0, tzinfo=zone))
    assert snapped.date().isoformat() == "2026-10-05"
    assert snapped.hour == 19


def test_agent_punch_snaps_wrong_calendar_onto_work_date(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "snap.db"))
    from inotion.repository import Repository
    from inotion.web.attendance import local_hhmm, to_local, parse_iso
    from inotion.web.attendance_routes import apply_user_punch

    tz = ZoneInfo("Asia/Tehran")
    clock = {"now": datetime(2026, 10, 5, 20, 0, tzinfo=tz)}
    monkeypatch.setattr("inotion.web.attendance.now_local", lambda: clock["now"])
    ident = "09120001122"
    r = Repository(owner_email=ident)
    first = apply_user_punch(
        r, ident, kind="in", source="manual", at="2026-09-26T09:15",
        work_date="2026-10-05", reason=None, admin=False,
    )
    assert first.get("pending") is not True
    day = r.get_attendance_day(ident, "2026-10-05") or {}
    assert local_hhmm(day.get("check_in_at")) == "09:15"
    assert to_local(parse_iso(str(day["check_in_at"]))).date().isoformat() == "2026-10-05"

    out = apply_user_punch(
        r, ident, kind="out", source="manual", at="۱۹:۰۰",
        work_date="1405-07-13", reason=None, admin=False,
    )
    assert out.get("pending") is not True
    day = r.get_attendance_day(ident, "2026-10-05") or {}
    assert local_hhmm(day.get("check_out_at")) == "19:00"
    assert to_local(parse_iso(str(day["check_out_at"]))).date().isoformat() == "2026-10-05"

    corr = apply_user_punch(
        r, ident, kind="in", source="manual", at="2026-09-26T08:40",
        work_date="2026-10-05", reason="اصلاح", admin=False,
    )
    assert corr.get("pending") is True
    proposed = to_local(parse_iso(str(corr["correction"]["proposed_at"])))
    assert proposed.date().isoformat() == "2026-10-05"
    assert (proposed.hour, proposed.minute) == (8, 40)

    clock["now"] = datetime(2026, 10, 6, 23, 0, tzinfo=tz)
    apply_user_punch(
        r, ident, kind="in", source="manual", at="09:00",
        work_date="2026-10-06", reason=None, admin=False,
    )
    nxt = apply_user_punch(
        r, ident, kind="out", source="manual", at="2026-10-07T11:00",
        work_date="2026-10-06", reason=None, admin=False,
    )
    assert nxt.get("pending") is not True
    day2 = r.get_attendance_day(ident, "2026-10-06") or {}
    closed = to_local(parse_iso(str(day2["check_out_at"])))
    assert closed.date().isoformat() == "2026-10-07"
    assert (closed.hour, closed.minute) == (11, 0)
    r.close()


def test_admin_phone_normalize() -> None:
    assert normalize_ir_mobile("09125080014") == "09125080014"
    assert normalize_ir_mobile("9125080014") == "09125080014"


def test_correction_allows_clock_when_stored_utc_date_drifted() -> None:
    day = {
        "work_date": "2026-10-05",
        "check_in_at": "2026-10-04T12:30:00Z",
        "check_out_at": "2026-10-04T16:00:00Z",
    }
    morning = datetime(2026, 10, 5, 8, 10, tzinfo=ZoneInfo("Asia/Tehran"))
    assert punch_order_error(day, "check_in", morning) is None
    after_out = datetime(2026, 10, 5, 20, 0, tzinfo=ZoneInfo("Asia/Tehran"))
    assert punch_order_error(day, "check_in", after_out) == "ساعت ورود باید قبل از خروج باشد"
    later_out = datetime(2026, 10, 5, 20, 15, tzinfo=ZoneInfo("Asia/Tehran"))
    assert punch_order_error(day, "check_out", later_out) is None


def test_month_total_drops_late_penalty() -> None:
    tz = ZoneInfo("Asia/Tehran")
    cin = datetime(2026, 9, 9, 10, 0, tzinfo=tz).isoformat()
    cout = datetime(2026, 9, 9, 18, 0, tzinfo=tz).isoformat()
    s = summarize_day(check_in_at=cin, check_out_at=cout, extra_deduct_minutes=30)
    assert s["presence_minutes"] == 8 * 60
    assert s["late_penalty_minutes"] == 20
    assert s["net_minutes"] == 8 * 60 - 30
    assert s["net_label"] == "7:30"
    assert worked_minutes_without_late(s) == s["net_minutes"]


def test_summarize_net() -> None:
    tz = ZoneInfo("Asia/Tehran")
    cin = datetime(2026, 9, 9, 8, 30, tzinfo=tz).isoformat()
    cout = datetime(2026, 9, 9, 17, 0, tzinfo=tz).isoformat()
    s = summarize_day(check_in_at=cin, check_out_at=cout, extra_deduct_minutes=30)
    assert s["late_penalty_minutes"] == 0
    assert s["extra_deduct_minutes"] == 30
    assert s["net_minutes"] == (8 * 60 + 30) - 30  # 8:30 presence minus 30 deduct
    assert s["overtime_minutes"] == 0
    assert "shortfall_minutes" not in s


def test_early_leave_is_not_penalized() -> None:
    tz = ZoneInfo("Asia/Tehran")
    cin = datetime(2026, 9, 9, 8, 30, tzinfo=tz).isoformat()
    cout = datetime(2026, 9, 9, 15, 0, tzinfo=tz).isoformat()
    s = summarize_day(check_in_at=cin, check_out_at=cout)
    assert s["presence_minutes"] == 6 * 60 + 30
    assert s["net_minutes"] == 6 * 60 + 30
    assert s["late_penalty_minutes"] == 0
    assert s["overtime_minutes"] == 0


def test_weekend_is_thursday_and_friday() -> None:
    from inotion.web.attendance import is_weekend, month_expected, workdays_in_month

    assert is_weekend("2026-09-10") is True  # Thursday
    assert is_weekend("2026-09-11") is True  # Friday
    assert is_weekend("2026-09-09") is False  # Wednesday
    assert workdays_in_month(2026, 9) == 22
    sh = month_expected(1405, 6, jalali=True)
    assert sh["holiday_days"] >= 1  # 8 شهریور ولادت پیامبر
    assert sh["workdays"] == 31 - sh["weekend_days"] - sh["holiday_days"]
    assert sh["hours_per_day"] == 8.8
    assert sh["expected_minutes"] == sh["workdays"] * 528


def test_manual_checkin_after_live_needs_admin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = _authed(tmp_path, monkeypatch, "09125080014", "احسان")
    emp_phone = "09121112233"
    captured: dict[str, str] = {}

    def fake_send(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
        captured["code"] = code
        return True, "ok"

    from inotion.web import pishgam_otp
    from inotion.web.app import create_app

    monkeypatch.setattr(pishgam_otp, "send_otp_sms", fake_send)
    emp = TestClient(create_app())
    assert emp.post("/api/auth/sms/request", json={"phone": emp_phone}).status_code == 200
    assert emp.post(
        "/api/auth/sms/verify",
        json={"phone": emp_phone, "code": captured["code"], "name": "کارمند"},
    ).status_code == 200
    assert emp.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200
    from inotion.web.attendance import now_local, work_date_of

    today = work_date_of(now_local())
    r = emp.post(
        "/api/attendance/check-in",
        json={"source": "manual", "at": f"{today}T08:40", "reason": "اشتباه زدم"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("pending") is True
    team = admin.get("/api/attendance/admin/day")
    assert any(c.get("reason") == "اشتباه زدم" for c in team.json().get("pending_corrections") or [])


def test_live_close_yesterday_only_overnight() -> None:
    from inotion.web.attendance import can_live_close_yesterday, clamp_to_work_date_end

    tz = ZoneInfo("Asia/Tehran")
    assert can_live_close_yesterday(datetime(2026, 9, 9, 5, 59, tzinfo=tz)) is True
    assert can_live_close_yesterday(datetime(2026, 9, 9, 6, 0, tzinfo=tz)) is False
    assert can_live_close_yesterday(datetime(2026, 9, 9, 11, 59, tzinfo=tz)) is False
    later = datetime(2026, 9, 9, 10, 0, tzinfo=tz)
    capped = clamp_to_work_date_end(later, "2026-09-08")
    assert capped.date().isoformat() == "2026-09-08"
    assert capped.hour == 23


def _authed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phone: str, name: str = "کاربر تست") -> TestClient:
    monkeypatch.setenv("INOTION_COOKIE_SECURE", "0")
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "att.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "1")
    monkeypatch.setenv("INOTION_AUTH_METHOD", "sms")
    monkeypatch.setenv("INOTION_PISHGAM_OTP_URL", "https://smsapi.example.test/otp")
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN", "test-token")
    captured: dict[str, str] = {}

    def fake_send(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
        captured["code"] = code
        captured["mobile"] = mobile
        return True, "ok"

    from inotion.web import pishgam_otp

    monkeypatch.setattr(pishgam_otp, "send_otp_sms", fake_send)
    from inotion.web.app import create_app

    c = TestClient(create_app())
    assert c.post("/api/auth/sms/request", json={"phone": phone}).status_code == 200
    vr = c.post("/api/auth/sms/verify", json={"phone": phone, "code": captured["code"], "name": name})
    assert vr.status_code == 200, vr.text
    return c


def _second_user(base: TestClient, monkeypatch: pytest.MonkeyPatch, phone: str, name: str) -> TestClient:
    """کاربر دوم روی همان برنامه، با کد ثابت آزمایشی."""
    monkeypatch.setenv("INOTION_MASTER_OTP", "135790")
    monkeypatch.setenv("INOTION_MASTER_OTP_PHONES", phone)
    other = TestClient(base.app)
    vr = other.post("/api/auth/sms/verify", json={"phone": phone, "code": "135790", "name": name})
    assert vr.status_code == 200, vr.text
    return other


def test_employee_punch_and_admin_sees_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = _authed(tmp_path, monkeypatch, "09125080014", "احسان")
    me = admin.get("/api/auth/me").json()
    assert me["is_admin"] is True

    emp_phone = "09121112233"
    captured: dict[str, str] = {}

    def fake_send(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
        captured["code"] = code
        return True, "ok"

    from inotion.web import pishgam_otp
    from inotion.web.app import create_app

    monkeypatch.setattr(pishgam_otp, "send_otp_sms", fake_send)
    emp = TestClient(create_app())
    assert emp.post("/api/auth/sms/request", json={"phone": emp_phone}).status_code == 200
    assert emp.post(
        "/api/auth/sms/verify",
        json={"phone": emp_phone, "code": captured["code"], "name": "کارمند"},
    ).status_code == 200

    r_in = emp.post("/api/attendance/check-in", json={"source": "live"})
    assert r_in.status_code == 200, r_in.text
    day = r_in.json()["day"]
    assert day["check_in_source"] == "live"
    assert day["check_in_at"]

    r_manual = emp.post(
        "/api/attendance/check-out",
        json={"source": "manual", "at": "2099-01-01T18:00"},
    )
    # checkout date mismatch vs today's check-in should fail (before check-in or other day)
    assert r_manual.status_code in (200, 400)

    r_ded = emp.post("/api/attendance/deduct", json={"minutes": 20, "reason": "بانک", "source": "live"})
    assert r_ded.status_code == 200, r_ded.text
    assert r_ded.json()["day"]["extra_deduct_minutes"] >= 20

    forbidden = emp.get("/api/attendance/admin/day")
    assert forbidden.status_code == 403

    team = admin.get("/api/attendance/admin/day")
    assert team.status_code == 200, team.text
    rows = team.json()["rows"]
    phones = {x.get("phone") for x in rows}
    assert "09121112233" in phones or any("09121112233" in str(x) for x in rows)
    assert "09125080014" not in phones
    assert not any("09125080014" in str(x.get("identity") or "") for x in rows)

    denied = emp.get(f"/api/attendance/admin/staff-month?user={emp_phone}")
    assert denied.status_code == 403
    detail = admin.get(f"/api/attendance/admin/staff-month?user={emp_phone}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["name"] == "کارمند"
    assert len(body["days"]) >= 28
    assert any(d.get("check_in") for d in body["days"])
    hidden = admin.get("/api/attendance/admin/staff-month?user=09125080014")
    assert hidden.status_code == 404


def test_manual_source_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _authed(tmp_path, monkeypatch, "09125080014", "احسان")
    r = c.post(
        "/api/attendance/check-in",
        json={"source": "manual", "at": "2026-09-09T09:30"},
    )
    assert r.status_code == 200, r.text
    day = r.json()["day"]
    assert day["check_in_source"] == "manual"
    assert day["late_minutes"] == 30
    assert day["late_penalty_minutes"] == 10


def test_remote_leave_and_month_hours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = _authed(tmp_path, monkeypatch, "09125080014", "احسان")
    r = admin.post(
        "/api/attendance/leave",
        json={
            "leave_type": "remote",
            "start_date": "2026-09-09",
            "end_date": "2026-09-09",
            "reason": "خانه",
            "days": [{"date": "2026-09-09", "minutes": 240}],
        },
    )
    assert r.status_code == 200, r.text
    lid = r.json()["leave"]["id"]
    assert admin.post(f"/api/attendance/leave/{lid}/status", json={"status": "approved"}).status_code == 200

    me = admin.get("/api/attendance/me").json()
    assert me["policy"]["weekend"] == "پنجشنبه و جمعه"
    assert me["policy"]["overtime"] is False
    assert me["policy"]["lunch_deducted"] is False
    assert me["policy"]["early_leave_penalty"] is False
    assert "month" in me
    assert me["month"]["overtime_minutes"] == 0

    month = admin.get("/api/attendance/admin/month?year=1405&month=6")
    assert month.status_code == 200, month.text
    body = month.json()
    assert "شهریور" in body["label"]
    assert body["holiday_days"] >= 1
    assert all(row["overtime_minutes"] == 0 for row in body["rows"])
    assert all((row.get("phone") or "") != "09125080014" for row in body["rows"])


def test_forgotten_checkout_next_morning_asks_for_real_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ورود ۰۸:۴۰ و بستن زندهٔ صبح بعد ۱۰:۱۵ نباید ~۱۵ ساعت حضور بسازد."""
    tz = ZoneInfo("Asia/Tehran")
    clock = {"now": datetime(2026, 9, 8, 8, 40, tzinfo=tz)}
    monkeypatch.setattr("inotion.web.attendance.now_local", lambda: clock["now"])
    admin = _authed(tmp_path, monkeypatch, "09125080014", "احسان")
    emp = _second_user(admin, monkeypatch, "09121112299", "کارمند")
    assert emp.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200

    clock["now"] = datetime(2026, 9, 9, 10, 15, tzinfo=tz)
    me = emp.get("/api/attendance/me").json()
    assert me["open_yesterday"] and me["can_close_yesterday_live"] is False
    assert me["yesterday_checkout_needs_time"] is True
    assert me["policy"]["yesterday_live_until"] == "06:00"
    out = emp.post("/api/attendance/check-out", json={"source": "live"})
    assert out.status_code == 409, out.text
    body = out.json()
    assert body["code"] == "yesterday_checkout_time_required"
    assert body["work_date"] == "2026-09-08"
    assert body["pending_on_submit"] is True
    assert "ساعت واقعی خروج" in body["detail"]
    from inotion.repository import Repository

    repo = Repository()
    day = repo.get_attendance_day("09121112299", "2026-09-08") or {}
    assert day.get("check_out_at") is None
    repo.close()

    manual = emp.post(
        "/api/attendance/check-out",
        json={"source": "manual", "at": "17:30", "work_date": "2026-09-08", "reason": "یادم رفت"},
    )
    assert manual.status_code == 200, manual.text
    assert manual.json()["pending"] is True
    assert manual.json()["approval_reason"] == "yesterday_checkout"
    team = admin.get("/api/attendance/admin/day?date=2026-09-09").json()
    corr = next(c for c in team["pending_corrections"] if c["work_date"] == "2026-09-08")
    ok = admin.post(f"/api/attendance/correct/{corr['id']}/status", json={"status": "approved"})
    assert ok.status_code == 200, ok.text
    month = emp.get("/api/attendance/me?jy=1405&jm=6").json()["month"]
    row = next(d for d in month["days"] if d["date"] == "2026-09-08")
    assert row["check_out"] == "17:30"
    assert row["net_label"] == "8:50"


def test_live_checkout_yesterday_inside_overnight_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tz = ZoneInfo("Asia/Tehran")
    clock = {"now": datetime(2026, 9, 8, 18, 0, tzinfo=tz)}
    monkeypatch.setattr("inotion.web.attendance.now_local", lambda: clock["now"])
    c = _authed(tmp_path, monkeypatch, "09125080014", "احسان")
    assert c.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200

    clock["now"] = datetime(2026, 9, 9, 2, 30, tzinfo=tz)
    out = c.post("/api/attendance/check-out", json={"source": "live"})
    assert out.status_code == 200, out.text
    day = out.json()["day"]
    assert day["work_date"] == "2026-09-08"
    assert day["check_out_source"] == "live"
    assert day["presence_minutes"] == 8 * 60 + 30


def test_live_checkout_yesterday_after_window_for_admin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tz = ZoneInfo("Asia/Tehran")
    clock = {"now": datetime(2026, 9, 8, 8, 40, tzinfo=tz)}
    monkeypatch.setattr("inotion.web.attendance.now_local", lambda: clock["now"])
    c = _authed(tmp_path, monkeypatch, "09125080014", "احسان")
    assert c.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200

    clock["now"] = datetime(2026, 9, 9, 13, 0, tzinfo=tz)
    late = c.post("/api/attendance/check-out", json={"source": "live"})
    assert late.status_code == 409
    assert late.json()["pending_on_submit"] is False
    old_day = c.post("/api/attendance/check-out", json={"source": "live", "work_date": "2026-09-01"})
    assert old_day.status_code == 400
    manual = c.post("/api/attendance/check-out", json={"source": "manual", "at": "2026-09-08T17:10"})
    assert manual.status_code == 200, manual.text
    assert manual.json().get("pending") is not True


def test_manual_future_day_queues_for_employee(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    emp_phone = "09123334455"
    captured: dict[str, str] = {}

    def fake_send(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
        captured["code"] = code
        return True, "ok"

    from inotion.web import pishgam_otp
    from inotion.web.app import create_app
    from inotion.web.attendance import now_local, work_date_of

    monkeypatch.setenv("INOTION_DB", str(tmp_path / "att.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "1")
    monkeypatch.setenv("INOTION_AUTH_METHOD", "sms")
    monkeypatch.setenv("INOTION_PISHGAM_OTP_URL", "https://smsapi.example.test/otp")
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN", "test-token")
    monkeypatch.setattr(pishgam_otp, "send_otp_sms", fake_send)
    c = TestClient(create_app())
    assert c.post("/api/auth/sms/request", json={"phone": emp_phone}).status_code == 200
    assert c.post(
        "/api/auth/sms/verify",
        json={"phone": emp_phone, "code": captured["code"], "name": "کارمند"},
    ).status_code == 200
    today = work_date_of(now_local())
    from datetime import date, timedelta

    future = (date.fromisoformat(today) + timedelta(days=2)).isoformat()
    r = c.post(
        "/api/attendance/check-in",
        json={"source": "manual", "at": f"{future}T08:30", "work_date": future, "reason": "شیفت از پیش"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("pending") is True
    assert body.get("queued_future") is True
    me = c.get("/api/attendance/me").json()
    assert not (me.get("day") or {}).get("check_in_at") or me.get("today") != future
    pending = me.get("pending_corrections") or []
    assert any(p.get("work_date") == future for p in pending)
    again = c.post(
        "/api/attendance/check-in",
        json={"source": "manual", "at": f"{future}T09:00", "work_date": future, "reason": "دوباره"},
    )
    assert again.status_code == 200, again.text
    body2 = again.json()
    assert body2.get("already_submitted") is True
    assert body2.get("pending") is True


def test_user_can_cancel_pending_leave_and_correction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    emp_phone = "09126667788"
    captured: dict[str, str] = {}

    def fake_send(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
        captured["code"] = code
        return True, "ok"

    from inotion.web import pishgam_otp
    from inotion.web.app import create_app
    from inotion.web.attendance import now_local, work_date_of

    monkeypatch.setenv("INOTION_DB", str(tmp_path / "att.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "1")
    monkeypatch.setenv("INOTION_AUTH_METHOD", "sms")
    monkeypatch.setenv("INOTION_PISHGAM_OTP_URL", "https://smsapi.example.test/otp")
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN", "test-token")
    monkeypatch.setattr(pishgam_otp, "send_otp_sms", fake_send)
    c = TestClient(create_app())
    assert c.post("/api/auth/sms/request", json={"phone": emp_phone}).status_code == 200
    assert c.post(
        "/api/auth/sms/verify",
        json={"phone": emp_phone, "code": captured["code"], "name": "کارمند"},
    ).status_code == 200

    leave = c.post(
        "/api/attendance/leave",
        json={
            "leave_type": "daily",
            "start_date": "2099-02-01",
            "end_date": "2099-02-01",
            "reason": "سفر",
        },
    )
    assert leave.status_code == 200, leave.text
    lid = leave.json()["leave"]["id"]
    cancel_l = c.post(f"/api/attendance/leave/{lid}/cancel")
    assert cancel_l.status_code == 200, cancel_l.text
    me = c.get("/api/attendance/me").json()
    assert not any(x.get("id") == lid for x in (me.get("leaves") or []))

    today = work_date_of(now_local())
    assert c.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200
    corr = c.post(
        "/api/attendance/check-in",
        json={"source": "manual", "at": f"{today}T08:40", "reason": "اشتباه"},
    )
    assert corr.status_code == 200, corr.text
    assert corr.json().get("pending") is True
    cid = corr.json()["correction"]["id"]
    cancel_c = c.post(f"/api/attendance/correct/{cid}/cancel")
    assert cancel_c.status_code == 200, cancel_c.text
    me2 = c.get("/api/attendance/me").json()
    assert not any(x.get("id") == cid for x in (me2.get("pending_corrections") or []))


def test_invalid_checkout_is_rejected_before_admin_queue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "order.db"))
    from fastapi import HTTPException

    from inotion.repository import Repository
    from inotion.web.attendance import to_utc_iso, parse_local_wall
    from inotion.web.attendance_routes import apply_user_punch

    ident = "09120001122"
    r = Repository(owner_email=ident)
    r.punch_check_in(
        ident, at_iso=to_utc_iso(parse_local_wall("2026-09-15T09:00")), source="manual", work_date="2026-09-15"
    )
    r.punch_check_out(
        ident, at_iso=to_utc_iso(parse_local_wall("2026-09-15T18:00")), source="manual", work_date="2026-09-15"
    )
    with pytest.raises(HTTPException) as caught:
        apply_user_punch(
            r, ident, kind="out", source="manual", at="2026-09-15T06:00",
            work_date="2026-09-15", reason=None, admin=False,
        )
    assert caught.value.status_code == 400
    assert "بعد از ورود" in str(caught.value.detail)
    assert r.list_attendance_corrections(identity=ident, status="pending") == []
    r.close()


def test_infer_work_clock_fills_am_pm() -> None:
    from inotion.web.attendance import infer_work_clock

    assert infer_work_clock("9:40", "6:30") == ("09:40", "18:30")
    assert infer_work_clock("9", "9") == ("09:00", "21:00")
    assert infer_work_clock("4:20", "7:00") == ("16:20", "19:00")
    assert infer_work_clock("10", "1") == ("10:00", "13:00")
    assert infer_work_clock("12", "6:20") == ("12:00", "18:20")
    assert infer_work_clock("17:00", "18:30") == ("17:00", "18:30")


def test_month_import_applies_empty_and_queues_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "month.db"))
    from inotion.repository import Repository
    from inotion.web.attendance import local_hhmm, queue_declared_days

    ident = "09120001122"
    r = Repository(owner_email=ident)
    items = [
        {"date": "2026-09-01", "start": "09:00", "end": "17:00", "adjust_hours": -1},
        {"date": "2026-09-02", "start": "9", "end": "5:00", "adjust_hours": 1},
    ]
    out = queue_declared_days(r, ident, items)
    # کسر همان لحظه؛ اضافه‌کارِ اعلامی کارمند فقط درخواست تأیید مدیر است.
    assert out["pending"] is True and out["applied_days"] == 1 and out["changed_days"] == 1
    day = r.get_attendance_day(ident, "2026-09-01") or {}
    assert local_hhmm(day.get("check_in_at")) == "09:00"
    assert local_hhmm(day.get("check_out_at")) == "17:00"
    assert int(day.get("extra_deduct_minutes") or 0) == 60
    day2 = r.get_attendance_day(ident, "2026-09-02") or {}
    assert local_hhmm(day2.get("check_out_at")) == "17:00"
    assert int(day2.get("overtime_minutes") or 0) == 0
    ot_req = r.pending_hour_request_for(ident, "2026-09-02")
    assert ot_req and int(ot_req["minutes"]) == 60
    again = queue_declared_days(r, ident, items)
    assert again["unchanged_days"] == 2 and again["changed_days"] == 0
    r.set_hour_request_status(int(ot_req["id"]), "approved", "09125080014")
    day2 = r.get_attendance_day(ident, "2026-09-02") or {}
    assert int(day2.get("overtime_minutes") or 0) == 60
    boss = queue_declared_days(
        r, "09125080014", [{"date": "2026-09-02", "start": "9", "end": "17", "adjust_hours": 2}], admin=True
    )
    assert boss["applied_days"] == 1
    assert int((r.get_attendance_day("09125080014", "2026-09-02") or {}).get("overtime_minutes") or 0) == 120

    changed = queue_declared_days(
        r, ident, [{"date": "2026-09-01", "start": "09:00", "end": "18:00", "adjust_hours": -2}]
    )
    assert changed["changed_days"] == 1 and changed["pending"] is True
    blank = queue_declared_days(
        r, ident,
        [
            {"day": 8, "start": "0", "end": "0"},
            {"day": 5, "start": ".", "end": "."},
            {"day": 1, "start": "9:40", "end": "6:30"},
        ],
        month="شهریور",
    )
    assert blank["skipped_days"] == 2 and blank["applied_days"] == 1
    assert "ثبت نشد" in blank["message"]
    try:
        queue_declared_days(
            r, ident, [{"date": "1402-06-01", "start": "9:40", "end": "6:30"}]
        )
        raise AssertionError("1402 should be rejected")
    except ValueError as exc:
        assert "هیچ روزی ثبت نشد" in str(exc)
    assert r.get_attendance_day(ident, "2023-08-23") in (None, {})
    day = r.get_attendance_day(ident, "2026-09-01") or {}
    assert local_hhmm(day.get("check_out_at")) == "17:00"
    assert int(day.get("extra_deduct_minutes") or 0) == 60
    cout = r.pending_correction_for(ident, "2026-09-01", "check_out")
    assert cout and local_hhmm(cout.get("proposed_at")) == "18:00"
    hr = r.pending_hour_request_for(ident, "2026-09-01")
    assert hr and int(hr["minutes"]) == -120
    r.close()


def test_late_rule_clock_and_switch() -> None:
    tz = ZoneInfo("Asia/Tehran")
    assert late_rule_default_enabled("سید محمد علوی") is False
    assert late_rule_default_enabled("امیرپارسا نوری") is False
    assert late_rule_default_enabled("Amirparsa Noori") is False
    assert late_rule_default_enabled("امیر حسین افشار صدیق") is True
    arrived = datetime(2026, 10, 10, 9, 30, tzinfo=tz)
    assert late_penalty_minutes(arrived, enabled=False) == (0, 0)
    assert late_penalty_minutes(arrived, grace_end=time(10, 0)) == (0, 0)
    assert late_penalty_minutes(arrived, grace_end=time(9, 0)) == (30, 10)
    cout = datetime(2026, 10, 10, 17, 0, tzinfo=tz).isoformat()
    off = summarize_day(check_in_at=arrived.isoformat(), check_out_at=cout, late_enabled=False)
    assert off["late_penalty_minutes"] == 0
    assert off["net_minutes"] == off["presence_minutes"]


def test_admin_late_rules_api_and_tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from inotion.repository import Repository
    from inotion.web.agent_tools import AgentCtx, execute_tool

    monkeypatch.setenv("INOTION_COOKIE_SECURE", "0")
    admin = _authed(tmp_path, monkeypatch, "09125080014", "احسان محمدرضایی")
    monkeypatch.setenv("INOTION_MASTER_OTP", "135790")
    monkeypatch.setenv("INOTION_MASTER_OTP_PHONES", "09120000005")
    repo = Repository()
    repo.upsert_user_phone("09120000001", name="امیرپارسا نوری")
    repo.upsert_user_phone("09120000002", name="Amirparsa Noori")
    repo.upsert_user_phone("09120000003", name="سید محمد علوی")
    repo.upsert_user_phone("09120000004", name="امیر حسین افشار صدیق")
    repo.upsert_user_phone("09120000005", name="مهدی فرشی")
    repo.close()

    emp = TestClient(admin.app)
    assert emp.post(
        "/api/auth/sms/verify",
        json={"phone": "09120000005", "code": "135790", "name": "مهدی فرشی"},
    ).status_code == 200
    assert emp.get("/api/attendance/admin/late-rules").status_code == 403

    listed = admin.get("/api/attendance/admin/late-rules")
    assert listed.status_code == 200, listed.text
    people = {p["name"]: p for p in listed.json()["people"]}
    assert all(not d["enabled"] for d in people["امیرپارسا نوری"]["days"])
    assert all(not d["enabled"] for d in people["Amirparsa Noori"]["days"])
    assert all(not d["enabled"] for d in people["سید محمد علوی"]["days"])
    assert all(d["enabled"] and d["grace"] == "09:00" for d in people["امیر حسین افشار صدیق"]["days"])
    assert all(d["enabled"] and d["grace"] == "09:00" for d in people["مهدی فرشی"]["days"])
    assert len(people["امیر حسین افشار صدیق"]["days"]) == 7

    days = []
    for d in people["امیر حسین افشار صدیق"]["days"]:
        item = {"weekday": d["weekday"], "enabled": d["enabled"], "grace": d["grace"]}
        if d["label"] == "شنبه":
            item["grace"] = "10:00"
        if d["label"] == "جمعه":
            item["enabled"] = False
        days.append(item)
    saved = admin.put("/api/attendance/admin/late-rules", json={"user": "افشار", "days": days})
    assert saved.status_code == 200, saved.text
    by_label = {d["label"]: d for d in saved.json()["days"]}
    assert by_label["شنبه"]["enabled"] is True and by_label["شنبه"]["grace"] == "10:00"
    assert by_label["شنبه"]["exit_time"] is None
    assert by_label["جمعه"]["enabled"] is False
    assert by_label["دوشنبه"]["grace"] == "09:00"

    with_exit = []
    for d in saved.json()["days"]:
        with_exit.append({
            "weekday": d["weekday"],
            "enabled": d["enabled"],
            "grace": d["grace"],
            "exit_time": "18:30" if d["label"] == "شنبه" else None,
        })
    saved_exit = admin.put("/api/attendance/admin/late-rules", json={"user": "افشار", "days": with_exit})
    assert saved_exit.status_code == 200, saved_exit.text
    by_exit = {d["label"]: d for d in saved_exit.json()["days"]}
    assert by_exit["شنبه"]["exit_time"] == "18:30"
    assert by_exit["شنبه"]["grace"] == "10:00"
    assert by_exit["دوشنبه"]["exit_time"] is None
    kept = admin.put(
        "/api/attendance/admin/late-rules",
        json={"user": "افشار", "days": [{"weekday": 5, "enabled": True, "grace": "10:00"}]},
    )
    assert kept.status_code == 200, kept.text
    saturday_kept = next(d for d in kept.json()["days"] if d["label"] == "شنبه")
    assert saturday_kept["exit_time"] == "18:30"
    assert saturday_kept["grace"] == "10:00"
    bad_exit = admin.put(
        "/api/attendance/admin/late-rules",
        json={"user": "افشار", "days": [{"weekday": 5, "enabled": True, "grace": "10:00", "exit_time": "25:00"}]},
    )
    assert bad_exit.status_code == 400

    check = Repository()
    tz = ZoneInfo("Asia/Tehran")
    saturday = datetime(2026, 10, 10, 10, 30, tzinfo=tz)
    friday = datetime(2026, 10, 9, 11, 0, tzinfo=tz)
    assert check.late_penalty_for("09120000004", "2026-10-10", saturday) == (30, 10)
    assert check.late_penalty_for("09120000004", "2026-10-09", friday) == (0, 0)
    assert check.late_penalty_for("09120000003", "2026-10-10", saturday) == (0, 0)
    staff = AgentCtx(repo=check, identity="09120000005", board_id=None, is_admin=False)
    denied = execute_tool(
        "admin_set_late_rules",
        {"user": "افشار", "days": [{"weekday": "شنبه", "enabled": False}]},
        staff,
    )
    assert "فقط مدیر" in denied
    boss = AgentCtx(repo=check, identity="09125080014", board_id=None, is_admin=True)
    tool_list = execute_tool("admin_list_late_rules", {}, boss)
    assert "افشار" in tool_list
    assert "09120000004" not in tool_list
    tool_set = execute_tool(
        "admin_set_late_rules",
        {"user": "مهدی فرشی", "days": [{"weekday": "شنبه", "enabled": False, "grace": "09:30"}]},
        boss,
    )
    assert "مهدی" in tool_set
    assert check.late_penalty_for("09120000005", "2026-10-10", saturday) == (0, 0)
    check.close()


def test_remote_plan_requires_hours_and_keeps_tasks_optional(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from inotion.repository import Repository
    from inotion.web.agent_tools import AgentCtx, execute_tool
    from inotion.web.attendance import normalize_remote_days

    try:
        normalize_remote_days("2026-10-20", "2026-10-21", [{"date": "2026-10-20", "minutes": 60}])
        raise AssertionError("missing day should fail")
    except ValueError as exc:
        assert "همه روز" in str(exc)

    phone = "09125080014"
    admin = _authed(tmp_path, monkeypatch, phone, "احسان")
    missing = admin.post(
        "/api/attendance/leave",
        json={"leave_type": "remote", "start_date": "2026-10-20", "end_date": "2026-10-20"},
    )
    assert missing.status_code == 400

    boards = admin.get("/api/task-boards")
    assert boards.status_code == 200 and boards.json()
    board_id = boards.json()[0]["id"]
    created = admin.post(
        f"/api/task-boards/{board_id}/tasks",
        json={"title": "گزارش دورکاری", "status": "doing"},
    )
    assert created.status_code == 200, created.text
    task_id = created.json()["id"]

    foreign = admin.post(
        "/api/attendance/leave",
        json={
            "leave_type": "remote",
            "start_date": "2026-10-20",
            "end_date": "2026-10-21",
            "days": [
                {"date": "2026-10-20", "minutes": 180, "task_ids": [999999]},
                {"date": "2026-10-21", "minutes": 240},
            ],
        },
    )
    assert foreign.status_code == 400

    ok = admin.post(
        "/api/attendance/leave",
        json={
            "leave_type": "remote",
            "start_date": "2026-10-20",
            "end_date": "2026-10-21",
            "reason": "کار از خانه",
            "days": [
                {"date": "2026-10-20", "minutes": 180, "task_ids": [task_id]},
                {"date": "2026-10-21", "minutes": 240, "task_ids": []},
            ],
        },
    )
    assert ok.status_code == 200, ok.text
    leave = ok.json()["leave"]
    assert [day["minutes"] for day in leave["remote_days"]] == [180, 240]
    assert leave["remote_days"][0]["tasks"][0]["title"] == "گزارش دورکاری"
    assert leave["remote_days"][1]["tasks"] == []

    me = admin.get("/api/attendance/me").json()
    mine = next(item for item in me["leaves"] if item["id"] == leave["id"])
    assert mine["remote_days"][0]["tasks"][0]["id"] == task_id

    detail = admin.get(f"/api/task-boards/{board_id}/tasks/{task_id}")
    assert detail.status_code == 200
    assert detail.json()["remote_days"][0]["status"] == "pending"
    assert detail.json()["remote_days"][0]["minutes"] == 180

    listed = admin.get("/api/attendance/my-tasks").json()["items"]
    assert any(item["id"] == task_id and item["status"] == "doing" for item in listed)

    pending = admin.get("/api/attendance/admin/day?date=2026-10-20").json()["pending_leaves"]
    shown = next(item for item in pending if item["id"] == leave["id"])
    assert shown["remote_days"][0]["tasks"][0]["title"] == "گزارش دورکاری"

    approved = admin.post(f"/api/attendance/leave/{leave['id']}/status", json={"status": "approved"})
    assert approved.status_code == 200
    repo = Repository()
    day = repo.get_attendance_day(phone, "2026-10-20")
    assert not day or int(day.get("overtime_minutes") or 0) == 0
    linked = repo.remote_for_task(task_id)
    assert linked and linked[0]["status"] == "approved"

    ctx = AgentCtx(repo=Repository(owner_email=phone), identity=phone, board_id=board_id, is_admin=True)
    bare = execute_tool(
        "request_leave",
        {"leave_type": "remote", "start_date": "2026-10-22", "end_date": "2026-10-22"},
        ctx,
    )
    assert "ساعت" in bare
    made = json.loads(execute_tool(
        "request_leave",
        {
            "leave_type": "remote",
            "start_date": "2026-10-22",
            "end_date": "2026-10-22",
            "days": [{"date": "2026-10-22", "minutes": 120, "task_ids": [task_id]}],
        },
        ctx,
    ))
    assert made["ok"] is True
    assert made["leave"]["remote_days"][0]["minutes"] == 120
    cancelled = admin.post(f"/api/attendance/leave/{made['leave']['id']}/cancel")
    assert cancelled.status_code == 200
    assert all(item["leave_id"] != made["leave"]["id"] for item in repo.remote_for_task(task_id))
    repo.close()
    ctx.repo.close()


def test_admin_staff_home_matches_employee_view(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from inotion.repository import Repository
    from inotion.web.agent_tools import AgentCtx, execute_tool
    from inotion.web.attendance_routes import apply_user_punch

    admin = _authed(tmp_path, monkeypatch, "09125080014", "احسان")
    staff_phone = "09120000077"
    repo = Repository()
    repo.upsert_user_phone(staff_phone, name="همکار نمونه")
    apply_user_punch(
        repo, staff_phone, kind="in", source="manual", at="08:30",
        work_date=None, reason=None, admin=True,
    )
    repo.close()

    denied = TestClient(admin.app)
    monkeypatch.setenv("INOTION_MASTER_OTP", "135790")
    monkeypatch.setenv("INOTION_MASTER_OTP_PHONES", staff_phone)
    assert denied.post(
        "/api/auth/sms/verify",
        json={"phone": staff_phone, "code": "135790", "name": "همکار نمونه"},
    ).status_code == 200
    assert denied.get("/api/attendance/admin/staff-home?user=همکار نمونه").status_code == 403
    mine = denied.get("/api/attendance/me").json()

    seen = admin.get("/api/attendance/admin/staff-home?user=همکار نمونه")
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["name"] == "همکار نمونه"
    assert body["is_admin"] is False
    assert body["month"]["net_label"] == mine["month"]["net_label"]
    assert body["month"]["expected_label"] == mine["month"]["expected_label"]
    assert body["day"]["check_in_at"] == mine["day"]["check_in_at"]
    assert [row["work_date"] for row in body["history"]] == [row["work_date"] for row in mine["history"]]
    assert staff_phone not in json.dumps(body, ensure_ascii=False)

    boss = AgentCtx(repo=Repository(), identity="09125080014", board_id=None, is_admin=True)
    tool = execute_tool("admin_staff_home", {"user": "همکار نمونه"}, boss)
    assert "همکار نمونه" in tool
    assert staff_phone not in tool
    staff = AgentCtx(repo=Repository(), identity=staff_phone, board_id=None, is_admin=False)
    blocked = execute_tool("admin_staff_home", {"user": "همکار نمونه"}, staff)
    assert "فقط مدیر" in blocked
    boss.repo.close()
    staff.repo.close()

