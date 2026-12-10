"""Regression tests for attendance defects (overtime, deductions, leave, Jalali, holidays)."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

TZ = ZoneInfo("Asia/Tehran")
ADMIN = "09125080014"
EMP = "09121112233"
OTP = "135790"


_SENT_CODES: dict[str, str] = {}


def _fake_send_otp(*, mobile: str, code: str, timeout: float = 25.0) -> tuple[bool, str]:
    _SENT_CODES[mobile] = code
    return True, "ok"


def _login(app, phone: str, name: str) -> TestClient:
    """ورود با جریان واقعی OTP (ارسال پیامک شبیه‌سازی شده)؛ کد مستر برای مدیر کار نمی‌کند."""
    c = TestClient(app)
    r = c.post("/api/auth/sms/request", json={"phone": phone})
    assert r.status_code == 200, r.text
    r = c.post("/api/auth/sms/verify", json={"phone": phone, "code": _SENT_CODES[phone], "name": name})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> dict[str, datetime]:
    state = {"now": datetime(2026, 9, 9, 10, 0, tzinfo=TZ)}  # Wednesday 1405-06-18
    monkeypatch.setattr("inotion.web.attendance.now_local", lambda: state["now"])
    return state


@pytest.fixture
def clients(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, TestClient]:
    monkeypatch.setenv("INOTION_COOKIE_SECURE", "0")
    monkeypatch.setenv("INOTION_DB", str(tmp_path / "fix.db"))
    monkeypatch.setenv("INOTION_AUTH_ENABLED", "1")
    monkeypatch.setenv("INOTION_AUTH_METHOD", "sms")
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN", "test")
    monkeypatch.setenv("INOTION_PISHGAM_OTP_ID", "1")
    monkeypatch.setenv("INOTION_PISHGAM_SENDER_NUMBER", "5000")
    monkeypatch.setattr("inotion.web.pishgam_otp.send_otp_sms", _fake_send_otp)
    from inotion.web.app import create_app

    app = create_app()
    return _login(app, ADMIN, "مدیر"), _login(app, EMP, "کارمند")


def _repo():
    from inotion.repository import Repository

    return Repository()


# ── 1. overtime ───────────────────────────────────────────────────────────


def test_employee_overtime_is_pending_until_admin_approves(clients, clock) -> None:
    admin, emp = clients
    assert emp.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200
    assert emp.post("/api/attendance/deduct", json={"minutes": 30, "reason": "بانک"}).status_code == 200

    r = emp.post("/api/attendance/overtime", json={"minutes": 720, "reason": "خودم"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pending"] is True and body["request"]["kind"] == "overtime"
    assert body["day"]["overtime_minutes"] == 0
    repo = _repo()
    assert int((repo.get_attendance_day(EMP, "2026-09-09") or {}).get("overtime_minutes") or 0) == 0
    repo.close()
    me = emp.get("/api/attendance/me").json()
    assert any(h["id"] == body["request"]["id"] for h in me["pending_hour_requests"])

    queue = admin.get("/api/attendance/admin/day").json()["pending_hour_requests"]
    req = next(h for h in queue if h["id"] == body["request"]["id"])
    ok = admin.post(f"/api/attendance/hours/{req['id']}/status", json={"status": "approved"})
    assert ok.status_code == 200, ok.text
    repo = _repo()
    day = repo.get_attendance_day(EMP, "2026-09-09") or {}
    assert int(day["overtime_minutes"]) == 720
    assert int(day["extra_deduct_minutes"]) == 30  # افزودنی است؛ کسر روز پاک نمی‌شود
    repo.close()
    again = admin.post(f"/api/attendance/hours/{req['id']}/status", json={"status": "approved"})
    assert again.status_code == 400

    future = emp.post(
        "/api/attendance/overtime", json={"minutes": 60, "reason": "فردا", "work_date": "2026-09-10"}
    )
    assert future.status_code == 400


def test_admin_overtime_for_employee_is_immediate(clients, clock) -> None:
    admin, emp = clients
    assert emp.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200
    r = admin.post("/api/attendance/overtime", json={"minutes": 90, "reason": "جلسه", "user": EMP})
    assert r.status_code == 200, r.text
    assert r.json()["applied"] is True
    assert r.json()["day"]["overtime_minutes"] == 90
    other = emp.post("/api/attendance/overtime", json={"minutes": 90, "reason": "برای مدیر", "user": ADMIN})
    assert other.status_code == 403


# ── 2. deductions ─────────────────────────────────────────────────────────


def test_employee_cannot_delete_admin_or_legacy_deductions(clients, clock) -> None:
    admin, emp = clients
    assert emp.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200
    own = emp.post("/api/attendance/deduct", json={"minutes": 20, "reason": "بانک"}).json()["day"]
    boss = admin.post(
        "/api/attendance/deduct", json={"minutes": 45, "reason": "غیبت", "user": EMP}
    ).json()["day"]
    own_id = own["deductions"][0]["id"]
    boss_id = next(d["id"] for d in boss["deductions"] if d["reason"] == "غیبت")

    repo = _repo()
    day_id = int(repo.get_attendance_day(EMP, "2026-09-09")["id"])
    repo._conn.execute(
        "INSERT INTO attendance_deductions(day_id, minutes, reason, source, created_at) "
        "VALUES (?, 15, 'قدیمی', 'manual', '2026-01-01T00:00:00Z')",
        (day_id,),
    )
    repo._conn.commit()
    legacy_id = next(d["id"] for d in repo.get_attendance_day(EMP, "2026-09-09")["deductions"] if d["reason"] == "قدیمی")
    repo.close()

    me = emp.get("/api/attendance/me").json()
    locks = {d["id"]: d["admin_locked"] for d in me["day"]["deductions"]}
    assert locks == {own_id: False, boss_id: True, legacy_id: True}

    assert emp.delete(f"/api/attendance/deduct/{boss_id}").status_code == 403
    assert emp.delete(f"/api/attendance/deduct/{legacy_id}").status_code == 403
    assert emp.delete(f"/api/attendance/deduct/{own_id}").status_code == 200
    assert admin.delete(f"/api/attendance/deduct/{boss_id}").status_code == 200
    assert admin.delete(f"/api/attendance/deduct/{legacy_id}").status_code == 200


def test_approved_monthly_deduction_is_locked_for_employee(clients, clock) -> None:
    from inotion.web.attendance import queue_declared_days

    admin, emp = clients
    repo = _repo()
    queue_declared_days(repo, EMP, [{"date": "2026-09-01", "start": "9", "end": "17"}])
    queued = queue_declared_days(
        repo, EMP, [{"date": "2026-09-01", "start": "9", "end": "17", "adjust_hours": -1}]
    )
    assert queued["applied_days"] == 1  # روز بدون کسر: کسر همان لحظه
    ded = repo.get_attendance_day(EMP, "2026-09-01")["deductions"][0]
    assert ded["admin_locked"] is False
    queue_declared_days(repo, EMP, [{"date": "2026-09-01", "start": "9", "end": "17", "adjust_hours": -2}])
    req = repo.pending_hour_request_for(EMP, "2026-09-01")
    repo.set_hour_request_status(int(req["id"]), "approved", ADMIN)
    ded = repo.get_attendance_day(EMP, "2026-09-01")["deductions"][0]
    assert ded["minutes"] == 120 and ded["admin_locked"] is True
    repo.close()
    assert emp.delete(f"/api/attendance/deduct/{ded['id']}").status_code == 403


# ── 4. Jalali ─────────────────────────────────────────────────────────────


def test_esfand_length_and_month_bounds() -> None:
    from inotion.web import jalali as jal

    assert jal.jalali_month_length(1403, 12) == 30
    assert jal.jalali_month_length(1404, 12) == 29
    assert jal.jalali_month_length(1408, 12) == 30
    assert jal.jalali_to_gregorian(1403, 12, 30) == (2025, 3, 20)
    assert jal.jalali_month_bounds(1403, 12) == ("2025-02-19", "2025-03-20")
    assert jal.jalali_month_bounds(1404, 12) == ("2026-02-20", "2026-03-20")
    # هر روز میلادی دقیقاً در یک ماه شمسی است (بدون هم‌پوشانی یا جا افتادن).
    expected = date(2024, 3, 20)
    for jy in range(1403, 1410):
        for jm in range(1, 13):
            start, end = jal.jalali_month_bounds(jy, jm)
            assert start == expected.isoformat(), (jy, jm)
            expected = date.fromisoformat(end) + timedelta(days=1)
    from inotion.web.attendance import month_expected

    assert month_expected(1404, 12)["end"] == "2026-03-20"


def test_parse_date_input_accepts_jalali_persian_and_iso() -> None:
    from inotion.web.jalali import parse_date_input

    assert parse_date_input("1404/09/19") == "2025-12-10"
    assert parse_date_input("۱۴۰۴/۰۹/۱۹") == "2025-12-10"
    assert parse_date_input("١٤٠٤-٩-١٩") == "2025-12-10"
    assert parse_date_input("1405-09-25") == "2026-12-16"
    assert parse_date_input("2026-12-16T09:00") == "2026-12-16"
    for bad in ("foo", "1404/13/01", "1404/12/30", "2026-02-30", "0005-01-01", ""):
        with pytest.raises(ValueError):
            parse_date_input(bad)


# ── 5. leave ──────────────────────────────────────────────────────────────


def test_leave_dates_are_normalized_and_validated(clients, clock) -> None:
    admin, emp = clients
    r = emp.post(
        "/api/attendance/leave",
        json={"leave_type": "daily", "start_date": "۱۴۰۵/۰۹/۲۵", "end_date": "1405-09-26"},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["leave"]["start_date"], r.json()["leave"]["end_date"]) == ("2026-12-16", "2026-12-17")

    bad = [
        {"leave_type": "daily", "start_date": "2026-10-05", "end_date": "2026-10-01"},
        {"leave_type": "daily", "start_date": "2026-10-01", "end_date": "2026-11-15"},
        {"leave_type": "daily", "start_date": "foo-bar-x", "end_date": "2026-10-01"},
        {"leave_type": "hourly", "start_date": "2026-10-05", "end_date": "2026-10-05",
         "start_time": "08:00", "end_time": "10:"},
        {"leave_type": "hourly", "start_date": "2026-10-05", "end_date": "2026-10-05",
         "start_time": "11:00", "end_time": "10:00"},
        {"leave_type": "hourly", "start_date": "2026-10-05", "end_date": "2026-10-06", "minutes": 60},
        {"leave_type": "daily", "start_date": "1405/09/26", "end_date": "1405/09/27"},  # هم‌پوشان
    ]
    for payload in bad:
        resp = emp.post("/api/attendance/leave", json=payload)
        assert resp.status_code == 400, (payload, resp.text)

    hourly = emp.post(
        "/api/attendance/leave",
        json={"leave_type": "hourly", "start_date": "2026-10-05", "end_date": "2026-10-05",
              "start_time": "08:30", "minutes": 90},
    )
    assert hourly.status_code == 200, hourly.text
    assert hourly.json()["leave"]["end_time"] == "10:00"
    clash = emp.post(
        "/api/attendance/leave",
        json={"leave_type": "hourly", "start_date": "2026-10-05", "end_date": "2026-10-05",
              "start_time": "09:30", "end_time": "11:00"},
    )
    assert clash.status_code == 400
    later = emp.post(
        "/api/attendance/leave",
        json={"leave_type": "hourly", "start_date": "2026-10-05", "end_date": "2026-10-05",
              "start_time": "15:00", "end_time": "16:00"},
    )
    assert later.status_code == 200, later.text


def test_hourly_leave_inside_remote_keeps_remote_status(clients, clock) -> None:
    admin, emp = clients
    remote = emp.post(
        "/api/attendance/leave",
        json={
            "leave_type": "remote",
            "start_date": "2026-09-08",
            "end_date": "2026-09-09",
            "days": [{"date": "1405/06/17", "minutes": 240}, {"date": "2026-09-09", "minutes": 240}],
        },
    )
    assert remote.status_code == 200, remote.text
    hourly = emp.post(
        "/api/attendance/leave",
        json={"leave_type": "hourly", "start_date": "2026-09-09", "end_date": "2026-09-09",
              "start_time": "09:00", "end_time": "10:30"},
    )
    assert hourly.status_code == 200, hourly.text
    for lid in (remote.json()["leave"]["id"], hourly.json()["leave"]["id"]):
        assert admin.post(f"/api/attendance/leave/{lid}/status", json={"status": "approved"}).status_code == 200
    twice = admin.post(f"/api/attendance/leave/{hourly.json()['leave']['id']}/status", json={"status": "rejected"})
    assert twice.status_code == 400

    me = emp.get("/api/attendance/me").json()
    assert me["on_remote"] is True
    assert {lv["leave_type"] for lv in me["today_leaves"]} == {"remote", "hourly"}
    team = admin.get("/api/attendance/admin/day?date=2026-09-09").json()
    row = next(x for x in team["rows"] if x.get("phone") == EMP)
    assert row["status"] == "remote"

    clock["now"] = datetime(2026, 9, 9, 10, 40, tzinfo=TZ)
    day = emp.post("/api/attendance/check-in", json={"source": "live"}).json()["day"]
    assert day["work_mode"] == "remote"
    me = emp.get("/api/attendance/me").json()
    assert me["day"]["late_minutes"] == 10  # مرخصی ساعتی تا ۱۰:۳۰ تأخیر را پوشش می‌دهد


def test_bad_legacy_leave_rows_do_not_500(clients, clock) -> None:
    admin, emp = clients
    repo = _repo()
    for start, end, end_time, status in (
        ("1404/09/19", "1404/09/19", None, "pending"),
        ("garbage", "garbage", None, "pending"),
        ("2026-09-09", "2026-09-09", "10:", "approved"),
        ("2026-09-02", "2026-09-02", "abc", "approved"),
    ):
        repo._conn.execute(
            "INSERT INTO leave_requests(user_identity, leave_type, start_date, end_date, end_time, minutes, "
            "status, created_at, updated_at) VALUES (?, 'hourly', ?, ?, ?, 30, ?, 'x', 'x')",
            (EMP, start, end, end_time, status),
        )
    repo._conn.commit()
    repo.close()
    assert emp.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200
    assert emp.get("/api/attendance/me").status_code == 200
    assert admin.get("/api/attendance/admin/day").status_code == 200
    assert admin.get(f"/api/attendance/admin/staff-month?user={EMP}").status_code == 200

    from inotion.db import init_schema

    repo = _repo()
    init_schema(repo._conn)  # مهاجرت: تاریخ شمسی قدیمی به میلادی
    dates = {r["start_date"] for r in repo._conn.execute("SELECT start_date FROM leave_requests")}
    repo.close()
    assert "2025-12-10" in dates and "1404/09/19" not in dates and "garbage" in dates


# ── 6. /correct identity + policy ─────────────────────────────────────────


def test_correct_uses_attendance_identity_and_queues_old_days(
    clients, clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from inotion.web import attendance_routes

    admin, emp = clients
    repo = _repo()
    repo._conn.execute("UPDATE users SET email='emp@example.com' WHERE phone=?", (EMP,))
    repo._conn.commit()
    repo.punch_check_in(EMP, at_iso="2026-09-09T05:00:00Z", source="live", work_date="2026-09-09")
    repo.close()
    real_identity = attendance_routes._identity

    def as_email(request):  # کارمند با ایمیل وارد شده، ولی حضورش با موبایل ذخیره شده
        if request.session.get("phone") == EMP:
            return "emp@example.com"
        return real_identity(request)

    monkeypatch.setattr(attendance_routes, "_identity", as_email)

    r = emp.post(
        "/api/attendance/correct",
        json={"field": "check_out", "work_date": "2026-09-09", "at": "2026-09-09T17:00"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["applied"] is True
    repo = _repo()
    assert repo._attendance_row("emp@example.com", "2026-09-09") is None
    assert (repo.get_attendance_day(EMP, "2026-09-09") or {}).get("check_out_at")
    repo.close()

    old_in = emp.post(
        "/api/attendance/correct",
        json={"field": "check_in", "work_date": "1405/06/10", "at": "2026-09-01T09:00"},
    )
    assert old_in.status_code == 200, old_in.text
    assert old_in.json()["pending"] is True and old_in.json()["approval_reason"] == "past_day"
    old_out = emp.post(
        "/api/attendance/correct",
        json={"field": "check_out", "work_date": "2026-09-01", "at": "2026-09-01T17:00"},
    )
    assert old_out.status_code == 200, old_out.text  # ورودِ در انتظار برای ترتیب حساب می‌شود
    repo = _repo()
    assert repo.get_attendance_day(EMP, "2026-09-01") is None
    out_id = int(old_out.json()["correction"]["id"])
    in_id = int(old_in.json()["correction"]["id"])
    repo.close()
    first = admin.post(f"/api/attendance/correct/{out_id}/status", json={"status": "approved"})
    assert first.status_code == 400 and "ورود" in first.json()["detail"]
    assert admin.post(f"/api/attendance/correct/{in_id}/status", json={"status": "approved"}).status_code == 200
    assert admin.post(f"/api/attendance/correct/{out_id}/status", json={"status": "approved"}).status_code == 200
    again = admin.post(f"/api/attendance/correct/{in_id}/status", json={"status": "rejected"})
    assert again.status_code == 400

    yday_in = emp.post(
        "/api/attendance/check-in",
        json={"source": "manual", "at": "08:30", "work_date": "2026-09-08"},
    )
    assert yday_in.status_code == 200 and yday_in.json().get("pending") is not True
    yday_out = emp.post(
        "/api/attendance/check-out",
        json={"source": "manual", "at": "17:00", "work_date": "2026-09-08"},
    )
    assert yday_out.json()["pending"] is True and yday_out.json()["approval_reason"] == "yesterday_checkout"
    old_manual = emp.post(
        "/api/attendance/check-in",
        json={"source": "manual", "at": "08:30", "work_date": "2026-09-02"},
    )
    assert old_manual.json()["pending"] is True and old_manual.json()["approval_reason"] == "past_day"


# ── 7. review status ──────────────────────────────────────────────────────


def test_review_methods_require_pending_and_valid_status(clients, clock) -> None:
    admin, emp = clients
    assert emp.post("/api/attendance/check-in", json={"source": "live"}).status_code == 200
    first = emp.post("/api/attendance/check-in", json={"source": "manual", "at": "09:30", "reason": "۱"}).json()
    second = emp.post("/api/attendance/correct",
                      json={"field": "check_in", "work_date": "2026-09-09", "at": "2026-09-09T08:45"}).json()
    repo = _repo()
    old = repo.get_attendance_correction(int(first["correction"]["id"]))
    assert old["status"] == "rejected"  # درخواست تازه جای قبلی را گرفت
    with pytest.raises(ValueError):
        repo.set_attendance_correction_status(int(old["id"]), "approved", ADMIN)
    with pytest.raises(ValueError):
        repo.set_attendance_correction_status(int(second["correction"]["id"]), "pending", ADMIN)
    with pytest.raises(ValueError):
        repo.set_attendance_correction_status(int(second["correction"]["id"]), "yes", ADMIN)
    lv = repo.create_leave_request(EMP, leave_type="daily", start_date="2026-10-10", end_date="2026-10-10",
                                   start_time=None, end_time=None, minutes=None, reason=None)
    with pytest.raises(ValueError):
        repo.set_leave_status(int(lv["id"]), "pending", ADMIN)
    hr = repo.upsert_pending_hour_request(EMP, work_date="2026-09-09", minutes=-30, reason=None)
    with pytest.raises(ValueError):
        repo.set_hour_request_status(int(hr["id"]), "APPROVE", ADMIN)
    assert repo.set_hour_request_status(int(hr["id"]), "rejected", ADMIN)["status"] == "rejected"
    with pytest.raises(ValueError):
        repo.set_hour_request_status(int(hr["id"]), "approved", ADMIN)
    day = repo.get_attendance_day(EMP, "2026-09-09")
    repo.close()
    assert int(day["extra_deduct_minutes"]) == 0
    stale = admin.post(f"/api/attendance/correct/{old['id']}/status", json={"status": "approved"})
    assert stale.status_code == 400

    from inotion.web.agent_tools import AgentCtx, execute_tool

    boss = AgentCtx(repo=_repo(), identity=ADMIN, board_id=None, is_admin=True)
    out = execute_tool("admin_review_correction", {"correction_id": second["correction"]["id"], "status": "ok"}, boss)
    assert "approved" in out
    boss.repo.close()


# ── 8. 400 instead of 500 ─────────────────────────────────────────────────


def test_bad_input_returns_400_not_500(clients, clock) -> None:
    admin, emp = clients
    repo = _repo()
    before = repo._conn.execute("SELECT COUNT(*) AS c FROM attendance_days").fetchone()["c"]
    repo.close()
    cases = [
        admin.post("/api/attendance/admin/correct",
                   json={"user": EMP, "work_date": "2026-09-07", "check_in_at": "not-a-date"}),
        admin.post("/api/attendance/admin/correct",
                   json={"user": EMP, "work_date": "2026-09-07", "check_in_at": "2026-09-01T09:00"}),
        admin.post("/api/attendance/admin/correct",
                   json={"user": EMP, "work_date": "2026-09-07",
                         "check_in_at": "2026-09-07T17:00", "check_out_at": "2026-09-07T09:00"}),
        admin.post("/api/attendance/admin/correct", json={"user": EMP, "work_date": "xx-yy-zz"}),
        admin.get("/api/attendance/admin/day?date=foo"),
        emp.post("/api/attendance/correct", json={"field": "check_in", "work_date": "1404-99-99", "at": "09:00:00"}),
        emp.post("/api/attendance/correct", json={"field": "check_in", "work_date": "2026-09-07", "at": "garbage!"}),
        emp.post("/api/attendance/deduct", json={"minutes": 5, "reason": "xx", "work_date": "bad-date"}),
    ]
    for resp in cases:
        assert resp.status_code == 400, resp.text
    repo = _repo()
    after = repo._conn.execute("SELECT COUNT(*) AS c FROM attendance_days").fetchone()["c"]
    repo.close()
    assert after == before
    good = admin.post("/api/attendance/admin/correct",
                      json={"user": EMP, "work_date": "1405/06/16",
                            "check_in_at": "2026-09-07T09:00", "check_out_at": "2026-09-07T17:00"})
    assert good.status_code == 200, good.text
    assert admin.get("/api/attendance/admin/day?date=1405/06/16").json()["date"] == "2026-09-07"


# ── 9. monthly import ─────────────────────────────────────────────────────


def test_month_import_rejects_future_days(clients, clock) -> None:
    from inotion.web.attendance import queue_declared_days

    repo = _repo()
    with pytest.raises(ValueError, match="هنوز نرسیده"):
        queue_declared_days(
            repo,
            EMP,
            [
                {"date": "2026-09-08", "start": "9", "end": "17"},
                {"date": "2026-09-12", "start": "9", "end": "17", "adjust_hours": 12},
            ],
        )
    assert repo.get_attendance_day(EMP, "2026-09-08") is None
    assert repo.get_attendance_day(EMP, "2026-09-12") is None
    ok = queue_declared_days(
        repo, EMP, [{"day": 17, "start": "9", "end": "17"}, {"day": 25, "start": "0", "end": "0"}], month=6
    )
    assert ok["applied_days"] == 1 and ok["skipped_days"] == 1
    with pytest.raises(ValueError):
        queue_declared_days(repo, EMP, [{"day": 31, "start": "9", "end": "17"}], month=7)  # مهر ۳۰ روزه
    repo.close()


# ── 10. holidays ──────────────────────────────────────────────────────────


def test_holidays_cover_1406_to_1408() -> None:
    from inotion.web import jalali as jal
    from inotion.web.attendance import month_expected

    jal.reload_holidays()
    assert jal.holiday_title("2027-06-15") == "عاشورا"  # 1406, estimated
    assert jal.holiday_title("2030-02-05") == "عید فطر"  # 1408, estimated
    assert jal.holiday_title("2026-03-21") == "عید نوروز / عید فطر"
    for jy in (1406, 1407, 1408):
        start, _ = jal.jalali_month_bounds(jy, 1)
        _, end = jal.jalali_month_bounds(jy, 12)
        lunar = [d for d in jal.iter_dates(start, end) if d in jal._LUNAR_ESTIMATED]
        assert len(lunar) >= 15, jy
    tir = month_expected(1406, 3)
    assert {h["date"] for h in tir["holidays"]} >= {"2027-06-14", "2027-06-15"}
    assert jal.lunar_coverage_last_date() >= "2030-03-01"


def test_holiday_override_file_and_coverage_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from inotion.web import jalali as jal

    path = tmp_path / "holidays.json"
    path.write_text(
        json.dumps(
            [
                {"date": "1409/01/12", "title": "روز جمهوری"},
                {"date": "2030-04-20", "title": "تعطیلی ویژه"},
                {"date": "2027-06-15", "remove": True},
                {"date": "not a date", "title": "x"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv(jal.HOLIDAYS_FILE_ENV, str(path))
    try:
        jal.reload_holidays()
        assert jal.holiday_title("2030-04-20") == "تعطیلی ویژه"
        assert jal.is_public_holiday("2027-06-15") is False
        assert jal.lunar_coverage_last_date() == "2030-04-20"
        path.write_text(json.dumps({"holidays": [{"date": "2031-01-01", "title": "x"}],
                                    "remove": ["2027-06-14"]}), encoding="utf-8")
        jal.reload_holidays()
        assert jal.is_public_holiday("2027-06-14") is False and jal.is_public_holiday("2031-01-01")
    finally:
        monkeypatch.delenv(jal.HOLIDAYS_FILE_ENV)
        jal.reload_holidays()
    assert jal.is_public_holiday("2027-06-15") is True

    with caplog.at_level(logging.WARNING, logger="inotion.web.jalali"):
        assert jal._warn_if_coverage_ending("2030-03-01", today=date(2030, 2, 1)) is True
        assert jal._warn_if_coverage_ending("2030-03-01", today=date(2026, 12, 10)) is False
    assert "only known until 2030-03-20" in caplog.text
