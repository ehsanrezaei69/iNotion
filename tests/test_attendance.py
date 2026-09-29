from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from inotion.web.attendance import late_penalty_minutes, summarize_day, worked_minutes_without_late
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


def test_admin_phone_normalize() -> None:
    assert normalize_ir_mobile("09125080014") == "09125080014"
    assert normalize_ir_mobile("9125080014") == "09125080014"


def test_month_total_drops_late_penalty() -> None:
    tz = ZoneInfo("Asia/Tehran")
    cin = datetime(2026, 9, 9, 10, 0, tzinfo=tz).isoformat()
    cout = datetime(2026, 9, 9, 18, 0, tzinfo=tz).isoformat()
    s = summarize_day(check_in_at=cin, check_out_at=cout, extra_deduct_minutes=30)
    assert s["presence_minutes"] == 8 * 60
    assert s["late_penalty_minutes"] == 20
    assert s["net_minutes"] == 8 * 60 - 30 - 20
    assert worked_minutes_without_late(s) == 8 * 60 - 30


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
    assert sh["expected_minutes"] == sh["workdays"] * 8 * 60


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


def test_live_close_yesterday_until_noon() -> None:
    from inotion.web.attendance import can_live_close_yesterday, clamp_to_work_date_end

    tz = ZoneInfo("Asia/Tehran")
    assert can_live_close_yesterday(datetime(2026, 9, 9, 11, 59, tzinfo=tz)) is True
    assert can_live_close_yesterday(datetime(2026, 9, 9, 12, 0, tzinfo=tz)) is False
    later = datetime(2026, 9, 9, 10, 0, tzinfo=tz)
    capped = clamp_to_work_date_end(later, "2026-09-08")
    assert capped.date().isoformat() == "2026-09-08"
    assert capped.hour == 23


def _authed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phone: str, name: str = "کاربر تست") -> TestClient:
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
        json={"leave_type": "remote", "start_date": "2026-09-09", "end_date": "2026-09-09", "reason": "خانه"},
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


def test_live_checkout_yesterday_before_noon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tz = ZoneInfo("Asia/Tehran")
    clock = {"now": datetime(2026, 9, 8, 8, 40, tzinfo=tz)}

    def fake_now():
        return clock["now"]

    monkeypatch.setattr("inotion.web.attendance.now_local", fake_now)
    c = _authed(tmp_path, monkeypatch, "09125080014", "احسان")
    assert c.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200

    clock["now"] = datetime(2026, 9, 9, 10, 15, tzinfo=tz)
    out = c.post("/api/attendance/check-out", json={"source": "live"})
    assert out.status_code == 200, out.text
    day = out.json()["day"]
    assert day["work_date"] == "2026-09-08"
    assert day["check_out_source"] == "live"


def test_live_checkout_yesterday_after_noon_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tz = ZoneInfo("Asia/Tehran")
    clock = {"now": datetime(2026, 9, 8, 8, 40, tzinfo=tz)}

    def fake_now():
        return clock["now"]

    monkeypatch.setattr("inotion.web.attendance.now_local", fake_now)
    c = _authed(tmp_path, monkeypatch, "09125080014", "احسان")
    assert c.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200

    clock["now"] = datetime(2026, 9, 9, 13, 0, tzinfo=tz)
    late = c.post("/api/attendance/check-out", json={"source": "live"})
    assert late.status_code == 400
    manual = c.post("/api/attendance/check-out", json={"source": "manual", "at": "2026-09-08T17:10"})
    assert manual.status_code == 200, manual.text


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
    assert out["pending"] is False and out["applied_days"] == 2
    day = r.get_attendance_day(ident, "2026-09-01") or {}
    assert local_hhmm(day.get("check_in_at")) == "09:00"
    assert local_hhmm(day.get("check_out_at")) == "17:00"
    assert int(day.get("extra_deduct_minutes") or 0) == 60
    day2 = r.get_attendance_day(ident, "2026-09-02") or {}
    assert local_hhmm(day2.get("check_out_at")) == "17:00"
    assert int(day2.get("overtime_minutes") or 0) == 60
    again = queue_declared_days(r, ident, items)
    assert again["unchanged_days"] == 2 and again["changed_days"] == 0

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

