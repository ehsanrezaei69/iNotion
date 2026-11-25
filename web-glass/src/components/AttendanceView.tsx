/** نمای حضور و غیاب — پنل من + پنل مدیر */
import { useCallback, useEffect, useState, type MouseEvent } from "react";
import { api } from "../api";
import { useApp } from "../store";
import { Icon } from "./Icon";
import { AttDateTimeModal, AttDeductModal, AttLeaveModal, AttMonthModal, AttOvertimeModal } from "./AttendanceModals";
import { AttendanceLateRules } from "./AttendanceLateRules";
import {
  ATT_STATUS_FA, faClock, faDateFull, faDateShort, faNum, fmtMinutesFa, tehranClock,
  LEAVE_STATUS_FA, LEAVE_TYPE_FA, todayYmd,
} from "../utils/fa";
import type { AttAdminDay, AttAdminMonth, AttMonth, AttendanceMe, RemoteDayPlan } from "../types";

const POLICY_HINT =
  "ورود ۸ تا ۹ جریمه ندارد. بعد از ۹، هر ۶۰ دقیقه تأخیر ۲۰ دقیقه کسر می‌شود. خروج زودتر و ناهار کسر نمی‌شود. اضافه‌کار خودکار نداریم؛ افزایش ساعتی که خودتان ثبت کنید همان لحظه به خالص اضافه می‌شود. تعطیل: پنجشنبه، جمعه و تعطیلات رسمی. دورکاری فقط با تأیید مدیر و بدون افزودن ساعت است.";

function graceHour(grace?: string): string {
  if (!grace || !grace.includes(":")) return "۹";
  const [h, m] = grace.split(":");
  if (!m || m === "00") return String(Number(h));
  return grace;
}

function RemoteDayLines({ days }: { days?: RemoteDayPlan[] }) {
  if (!days?.length) return null;
  return (
    <ul className="remote-review-days">
      {days.map((day) => (
        <li key={day.date}>
          <div className="remote-review-top">
            <b>{faDateShort(day.date)}</b>
            <span className="remote-hours">{fmtMinutesFa(day.minutes)}</span>
          </div>
          <div className="remote-chips">
            {day.tasks?.length ? (
              day.tasks.map((task) => (
                <span key={task.id} className="remote-chip is-static">{task.title}</span>
              ))
            ) : (
              <span className="remote-none">بدون تسک</span>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

function SourceBadge({ src }: { src?: string }) {
  if (src === "manual") return <span className="src-badge manual">دستی</span>;
  if (src === "live") return <span className="src-badge live">زنده</span>;
  return null;
}

export function AttendanceView() {
  const { toast, setAttCache, setIsAdmin, boards, currentBoardId } = useApp();
  const [data, setData] = useState<AttendanceMe | null>(null);
  const [staffView, setStaffView] = useState<AttendanceMe | null>(null);
  const [staffError, setStaffError] = useState("");
  const [error, setError] = useState(false);
  const [dtOpen, setDtOpen] = useState<null | {
    title: string;
    workDate: string;
    kind: "in" | "out";
    hour: number;
    minute: number;
  }>(null);
  const [leaveOpen, setLeaveOpen] = useState(false);
  const [deductOpen, setDeductOpen] = useState(false);
  const [overtimeOpen, setOvertimeOpen] = useState(false);
  const [monthOpen, setMonthOpen] = useState(false);
  const [cursor, setCursor] = useState<{ y: number; m: number } | null>(null);
  const [adminDate, setAdminDate] = useState<string | null>(null);
  const [adminDay, setAdminDay] = useState<AttAdminDay | null>(null);
  const [adminMonth, setAdminMonth] = useState<AttAdminMonth | null>(null);
  const [adminPickOpen, setAdminPickOpen] = useState(false);
  const [staffWho, setStaffWho] = useState<{ identity: string; name: string } | null>(null);
  const [staffMonth, setStaffMonth] = useState<AttMonth | null>(null);
  const board = boards.find((b) => Number(b.id) === Number(currentBoardId));
  const sharedBoard = board?.is_owner === 0 || board?.is_owner === false;
  const staffQuery = sharedBoard ? String(board?.owner_email || board?.owner_name || "").trim() : "";

  const load = useCallback(async () => {
    try {
      const d = await api.attendanceMe(cursor?.y, cursor?.m);
      setData(d);
      setAttCache(d);
      setIsAdmin(Boolean(d.is_admin));
      setError(false);
      if (d.is_admin && staffQuery) {
        try {
          setStaffView(await api.adminStaffHome(staffQuery, cursor?.y, cursor?.m));
          setStaffError("");
        } catch (e) {
          setStaffView(null);
          setStaffError(e instanceof Error ? e.message : "حضور این همکار پیدا نشد");
        }
      } else {
        setStaffView(null);
        setStaffError("");
      }
      if (d.is_admin) {
        const ds = adminDate || d.today;
        try {
          setAdminDay(await api.adminDay(ds));
        } catch {
          setAdminDay(null);
        }
        try {
          setAdminMonth(await api.adminMonth());
        } catch {
          setAdminMonth(null);
        }
      }
    } catch {
      setError(true);
    }
  }, [adminDate, cursor, setAttCache, setIsAdmin, staffQuery]);

  useEffect(() => {
    void load();
  }, [load]);

  const openStaffMonth = async (identity: string, name: string, y?: number, m?: number) => {
    try {
      const month = await api.adminStaffMonth(
        identity,
        y,
        m,
        y && m ? undefined : (adminDate || data?.today),
      );
      setStaffWho({ identity, name: month.name || name });
      setStaffMonth(month);
    } catch (e) {
      toast(e instanceof Error ? e.message : "جزئیات ماه باز نشد", "error");
    }
  };

  const shiftStaffMonth = (dir: number) => {
    if (!staffWho || !staffMonth?.year || !staffMonth.month) return;
    let y = staffMonth.year;
    let m = staffMonth.month + dir;
    if (m < 1) {
      m = 12;
      y -= 1;
    }
    if (m > 12) {
      m = 1;
      y += 1;
    }
    void openStaffMonth(staffWho.identity, staffWho.name, y, m);
  };

  const punch = async (kind: "in" | "out", source: "live" | "manual", extra: Record<string, unknown> = {}) => {
    try {
      const fn = kind === "in" ? api.checkIn : api.checkOut;
      const d = await fn({ source, ...extra });
      if (d.pending) toast(d.message || "درخواست ثبت شد — منتظر تأیید مدیر", "info");
      else toast(kind === "in" ? "ورود ثبت شد" : "خروج ثبت شد");
      await load();
    } catch (e) {
      toast(e instanceof Error ? e.message : "ثبت نشد", "error");
    }
  };

  const cancelCorrection = async (id: number, e?: MouseEvent) => {
    e?.preventDefault();
    e?.stopPropagation();
    try {
      await api.cancelCorrection(id);
      toast("درخواست اصلاح لغو شد", "info");
      await load();
    } catch (err) {
      toast(err instanceof Error ? err.message : "لغو نشد", "error");
    }
  };

  const cancelLeaveReq = async (id: number, e?: MouseEvent) => {
    e?.preventDefault();
    e?.stopPropagation();
    try {
      await api.cancelLeave(id);
      toast("درخواست مرخصی لغو شد", "info");
      await load();
    } catch (err) {
      toast(err instanceof Error ? err.message : "لغو نشد", "error");
    }
  };

  const cancelHourReq = async (id: number, e?: MouseEvent) => {
    e?.preventDefault();
    e?.stopPropagation();
    try {
      await api.cancelHour(id);
      toast("درخواست ساعت لغو شد", "info");
      await load();
    } catch (err) {
      toast(err instanceof Error ? err.message : "لغو نشد", "error");
    }
  };

  const manual = (kind: "in" | "out", workDate?: string) => {
    const wd = workDate || data?.today || todayYmd();
    const hist = (data?.history || []).find((h) => h.work_date === wd);
    const day = wd === data?.today ? data?.day : hist;
    let hour = kind === "in" ? 8 : 17;
    let minute = kind === "in" ? 30 : 0;
    const iso = kind === "in" ? day?.check_in_at : day?.check_out_at;
    const clock = tehranClock(iso);
    if (clock) {
      hour = clock.hour;
      minute = clock.minute;
    }
    setDtOpen({
      title: kind === "in" ? "ورود دستی و اصلاح ورود" : "خروج دستی و اصلاح خروج",
      workDate: wd,
      kind,
      hour,
      minute,
    });
  };

  if (error) {
    return (
      <section className="view">
        <div className="empty glass">
          <Icon name="attendance" size={34} />
          <p>برای حضور و غیاب باید وارد حساب شوید</p>
        </div>
      </section>
    );
  }
  if (!data) {
    return (
      <section className="view">
        <div className="empty glass">
          <p>در حال بارگذاری…</p>
        </div>
      </section>
    );
  }

  const readOnly = Boolean(data.is_admin && staffQuery);
  const source = data.is_admin ? (staffQuery ? staffView : null) : data;
  const who = source?.name || board?.owner_name || "همکار";
  const day = source?.day;
  const month = source?.month;
  const shiftMonth = (dir: number) => {
    const y0 = cursor?.y ?? month?.year;
    const m0 = cursor?.m ?? month?.month;
    if (!y0 || !m0) return;
    let m = m0 + dir;
    let y = y0;
    if (m < 1) {
      m = 12;
      y -= 1;
    }
    if (m > 12) {
      m = 1;
      y += 1;
    }
    setCursor({ y, m });
  };

  return (
    <section className="view attendance-view">
      <h2 className="view-heading">
        <Icon name="attendance" size={22} />
        حضور و غیاب
      </h2>
      <p className="att-policy">{POLICY_HINT}</p>

      {readOnly && !source && (
        <div className="att-card glass">
          <p className="pane-empty">{staffError || "در حال بارگذاری حضور این همکار…"}</p>
        </div>
      )}
      {source && (
      <div className="att-grid">
        {/* جمع ماه */}
        {month && (
          <div className="att-card glass">
            <div className="att-month-head">
              <button type="button" className="icon-btn" aria-label="ماه قبل" onClick={() => shiftMonth(-1)}>
                <Icon name="chevron-right" size={16} />
              </button>
              <h3 className="att-card-title">
                <Icon name="calendar-days" size={17} />
                جمع ساعت {month.label || "این ماه"}
              </h3>
              <button type="button" className="icon-btn" aria-label="ماه بعد" onClick={() => shiftMonth(1)}>
                <Icon name="chevron-left" size={16} />
              </button>
            </div>
            <div className="kpi-grid">
              <div className="kpi">
                <b>{faNum(month.net_label)}</b>
                <span>خالص ثبت‌شده</span>
              </div>
              <div className="kpi">
                <b>{faNum(month.expected_label)}</b>
                <span>
                  موظف
                  <br />
                  {faNum(month.workdays)}×{faNum(String(month.hours_per_day ?? 8.8).replace(".", "٫"))}
                </span>
              </div>
              <div className="kpi">
                <b>{faNum(month.late_penalty_minutes)} دقیقه</b>
                <span>کسر تأخیر</span>
              </div>
              <div className="kpi">
                <b>{faNum(month.overtime_minutes || 0)} دقیقه</b>
                <span>افزایش ساعت</span>
              </div>
            </div>
            <button type="button" className="btn btn-glass btn-sm att-detail-btn" onClick={() => setMonthOpen(true)}>
              دیدن جزئیات
            </button>
            <p className="att-note">
              روز کاری {faNum(month.workdays)} · پنجشنبه و جمعه {faNum(month.weekend_days || 0)} ·
              تعطیل رسمی {faNum(month.holiday_days || 0)}
            </p>
          </div>
        )}

        {/* وضعیت من */}
        <div className="att-card glass">
          <h3 className="att-card-title">
            <Icon name="user" size={17} />
            {readOnly ? `وضعیت امروز ${who}` : "وضعیت من امروز"}
          </h3>
          {day ? (
            <div className="kpi-grid six">
              <div className="kpi">
                <b>
                  {faClock(day.check_in_at)} <SourceBadge src={day.check_in_source} />
                </b>
                <span>ورود</span>
              </div>
              <div className="kpi">
                <b>
                  {faClock(day.check_out_at)} <SourceBadge src={day.check_out_source} />
                </b>
                <span>خروج</span>
              </div>
              <div className="kpi">
                <b>{day.late_rule_enabled === false ? "—" : `${faNum(day.late_minutes || 0)} د`}</b>
                <span>
                  {day.late_rule_enabled === false
                    ? "تأخیر خاموش"
                    : `تأخیر بعد ${faNum(graceHour(day.late_grace))}`}
                </span>
              </div>
              <div className="kpi">
                <b>{day.late_rule_enabled === false ? "خاموش" : `${faNum(day.late_penalty_minutes || 0)} د`}</b>
                <span>کسر تأخیر</span>
              </div>
              <div className="kpi">
                <b>{faNum(day.extra_deduct_minutes || 0)} د</b>
                <span>کسر روزانه</span>
              </div>
              <div className="kpi">
                <b>{faNum(day.net_label || "۰:۰۰")}</b>
                <span>خالص حضور</span>
              </div>
            </div>
          ) : (
            <p className="pane-empty">هنوز ورود امروز ثبت نشده است</p>
          )}
          {source.late_rule && !source.late_rule.enabled && (
            <p className="att-note">کسر تأخیر امروز {readOnly ? "برای این همکار" : "برای شما"} خاموش است.</p>
          )}
          {source.late_rule?.enabled && source.late_rule.grace && source.late_rule.grace !== "09:00" && (
            <p className="att-note">کسر تأخیر امروز از ساعت {faNum(source.late_rule.grace)} حساب می‌شود.</p>
          )}
          {(source.pending_corrections || []).some((c) => c.work_date === source.today) && (
            <p className="att-note">
              {(source.pending_corrections || [])
                .filter((c) => c.work_date === source.today)
                .map((c) => (c.field === "check_in" ? "اصلاح ورود" : "اصلاح خروج"))
                .join(" و ")}{" "}
              امروز در انتظار تأیید مدیر است.
            </p>
          )}
          {!readOnly && (
          <div className="att-actions">
            <button
              className="btn btn-primary btn-sm"
              disabled={!!day?.check_in_at}
              onClick={() => punch("in", "live")}
            >
              <Icon name="log-in" size={14} />
              ورود زنده
            </button>
            <button className="btn btn-glass btn-sm" onClick={() => punch("out", "live")}>
              <Icon name="logout" size={14} />
              خروج زنده
            </button>
            <button className="btn btn-glass btn-sm" onClick={() => manual("in")}>
              <Icon name="calendar" size={14} />
              ورود دستی
            </button>
            <button className="btn btn-glass btn-sm" onClick={() => manual("out")}>
              <Icon name="calendar" size={14} />
              خروج دستی
            </button>
            <button className="btn btn-glass btn-sm" onClick={() => setDeductOpen(true)}>کسر ساعت</button>
            <button className="btn btn-glass btn-sm" onClick={() => setOvertimeOpen(true)}>افزایش ساعت</button>
          </div>
          )}
          {!readOnly && (
          <p className="att-note">
            ورود و خروج دستی را برای امروز یا روزهای آینده از تقویم همین صفحه ثبت کنید.
            اگر ساعت قبلی وجود داشته باشد یا تاریخ آینده باشد، درخواست برای تأیید مدیر می‌رود. کسر کار همان لحظه اعمال می‌شود.
          </p>
          )}
          {!!day?.deductions?.length && (
            <div className="att-deds">
              <b>کسرهای امروز</b>
              {day.deductions.map((x) => (
                <div key={x.id} className="att-ded">
                  <span>
                    {faNum(x.minutes)} دقیقه — {x.reason} <SourceBadge src={x.source} />
                  </span>
                  {!readOnly && (
                  <button
                    className="icon-btn sm danger"
                    aria-label="حذف کسر"
                    onClick={async () => {
                      await api.deleteDeduct(x.id).catch(() => toast("حذف نشد", "error"));
                      await load();
                    }}
                  >
                    <Icon name="x" size={13} />
                  </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        {/* تاریخچه ۱۴ روز */}
        <div className="att-card glass att-span">
          <h3 className="att-card-title">
            <Icon name="history" size={17} />
            {readOnly ? `۱۴ روز اخیر ${who}` : "۱۴ روز اخیر من"}
          </h3>
          <div className="table-wrap">
            <table className="table table-stack">
              <thead>
                <tr>
                  <th>تاریخ</th>
                  <th>ورود</th>
                  <th>خروج</th>
                  <th>کسر تأخیر</th>
                  <th>خالص</th>
                </tr>
              </thead>
              <tbody>
                {(source.history || []).map((h) => {
                  const pending = (source.pending_corrections || []).filter(
                    (c) => c.work_date === h.work_date,
                  );
                  const pin = pending.find((c) => c.field === "check_in");
                  const pout = pending.find((c) => c.field === "check_out");
                  return (
                    <tr key={h.work_date}>
                      <td data-label="تاریخ">{h.date?.short || faDateShort(h.work_date)}</td>
                      <td data-label="ورود" className={readOnly ? undefined : "cell-btn"} onClick={readOnly ? undefined : () => manual("in", h.work_date)}>
                        {faClock(h.check_in_at)} <SourceBadge src={h.check_in_source} />
                        {pin && (
                          <em className="pending-note">
                            اصلاح در انتظار
                            {!readOnly && (
                            <button
                              type="button"
                              className="pending-dismiss"
                              aria-label="لغو درخواست اصلاح"
                              onClick={(e) => void cancelCorrection(pin.id, e)}
                            >
                              <Icon name="x" size={11} />
                            </button>
                            )}
                          </em>
                        )}
                      </td>
                      <td data-label="خروج" className={readOnly ? undefined : "cell-btn"} onClick={readOnly ? undefined : () => manual("out", h.work_date)}>
                        {faClock(h.check_out_at)} <SourceBadge src={h.check_out_source} />
                        {pout && (
                          <em className="pending-note">
                            اصلاح در انتظار
                            {!readOnly && (
                            <button
                              type="button"
                              className="pending-dismiss"
                              aria-label="لغو درخواست اصلاح"
                              onClick={(e) => void cancelCorrection(pout.id, e)}
                            >
                              <Icon name="x" size={11} />
                            </button>
                            )}
                          </em>
                        )}
                      </td>
                      <td data-label="کسر تأخیر">
                        {h.late_rule_enabled === false ? "خاموش" : faNum(h.late_penalty_minutes || 0)}
                      </td>
                      <td data-label="خالص">{faNum(h.net_label || "—")}</td>
                    </tr>
                  );
                })}
                {!source.history?.length && (
                  <tr>
                    <td colSpan={5} className="pane-empty">خالی است</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {(source.pending_corrections || []).some((c) => !(source.history || []).some((h) => h.work_date === c.work_date)) && (
            <div className="att-deds">
              {(source.pending_corrections || [])
                .filter((c) => !(source.history || []).some((h) => h.work_date === c.work_date))
                .map((c) => (
                  <div key={c.id} className="att-ded">
                    <span>
                      {c.field === "check_in" ? "اصلاح ورود" : "اصلاح خروج"} {faDateShort(c.work_date)} در انتظار تأیید
                    </span>
                    {!readOnly && (
                    <button
                      type="button"
                      className="pending-dismiss"
                      aria-label="لغو درخواست اصلاح"
                      onClick={(e) => void cancelCorrection(c.id, e)}
                    >
                      <Icon name="x" size={11} />
                    </button>
                    )}
                  </div>
                ))}
            </div>
          )}
        </div>

        {!readOnly && (
        <div className="att-card glass">
          <h3 className="att-card-title">
            <Icon name="sun" size={17} />
            درخواست مرخصی و دورکاری
          </h3>
          <p className="att-note">بعد از تأیید مدیر ثبت می‌شود. برای دورکاری ساعت هر روز اجباری است و به خالص حضور اضافه نمی‌شود.</p>
          <button type="button" className="btn btn-glass btn-sm" onClick={() => setLeaveOpen(true)}>
            ثبت درخواست
          </button>
        </div>
        )}

        {/* مرخصی‌های من */}
        <div className={`att-card glass${readOnly ? " att-span" : ""}`}>
          <h3 className="att-card-title">
            <Icon name="sun" size={17} />
            {readOnly ? `مرخصی و دورکاری ${who}` : "مرخصی‌های من"}
          </h3>
          <div className="leave-list">
            {(source.leaves || []).map((l) => (
              <div key={l.id} className={`leave-row ${l.leave_type === "remote" ? "is-remote" : ""}`}>
                <div className="leave-row-main">
                  <span className={`chip leave-${l.status}`}>{LEAVE_STATUS_FA[l.status]}</span>
                  <span>
                    {faDateShort(l.start_date)} تا {faDateShort(l.end_date)} · {LEAVE_TYPE_FA[l.leave_type]}
                  </span>
                  {l.status === "pending" && !readOnly && (
                    <button
                      type="button"
                      className="pending-dismiss"
                      aria-label="لغو درخواست مرخصی"
                      onClick={(e) => void cancelLeaveReq(l.id, e)}
                    >
                      <Icon name="x" size={11} />
                    </button>
                  )}
                </div>
                {l.leave_type === "remote" && <RemoteDayLines days={l.remote_days} />}
              </div>
            ))}
            {!source.leaves?.length && <p className="pane-empty">مرخصی ثبت‌شده‌ای نیست</p>}
          </div>
        </div>

        {(source.pending_hour_requests || []).length > 0 && (
          <div className={`att-card glass${readOnly ? " att-span" : ""}`}>
            <h3 className="att-card-title">
              <Icon name="timer" size={17} />
              کسر و اضافه‌کار در انتظار
            </h3>
            <div className="leave-list">
              {(source.pending_hour_requests || []).map((h) => (
                <div key={h.id} className="leave-row">
                  <span className="chip leave-pending">در انتظار</span>
                  <span>
                    {faDateShort(h.work_date)} · {h.minutes < 0 ? "کسر" : "اضافه"}{" "}
                    {faNum(Math.abs(h.minutes))} دقیقه
                  </span>
                  {!readOnly && (
                  <button
                    type="button"
                    className="pending-dismiss"
                    aria-label="لغو درخواست ساعت"
                    onClick={(e) => void cancelHourReq(h.id, e)}
                  >
                    <Icon name="x" size={11} />
                  </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
      )}

      {/* ── پنل مدیر ── */}
      {data.is_admin && (
        <div className="att-admin">
          <AttendanceLateRules onSaved={() => void load()} />
          {adminDay && (
          <>
          <div className="att-card glass att-span">
            <h3 className="att-card-title">
              <Icon name="users" size={17} />
              گزارش تیم
            </h3>
            <div className="att-admin-bar">
              <button className="btn btn-glass btn-sm" onClick={() => setAdminPickOpen(true)}>
                <Icon name="calendar" size={14} />
                {adminDay.date_info?.label || faDateFull(adminDay.date)}
              </button>
              <span className="chip">حاضر {faNum(adminDay.counts.present)}</span>
              <span className="chip chip-high">غایب {faNum(adminDay.counts.absent)}</span>
              <span className="chip">مرخصی {faNum(adminDay.counts.leave)}</span>
              <span className="chip">دورکاری {faNum(adminDay.counts.remote || 0)}</span>
              <span className="chip chip-medium">بدون خروج {faNum(adminDay.counts.open)}</span>
            </div>
            <div className="table-wrap">
              <table className="table table-stack">
                <thead>
                  <tr>
                    <th>همکار</th>
                    <th>وضعیت</th>
                    <th>ورود</th>
                    <th>خروج</th>
                    <th>تأخیر و کسر</th>
                    <th>کسر روزانه</th>
                    <th>خالص</th>
                    <th>جزئیات</th>
                  </tr>
                </thead>
                <tbody>
                  {(adminDay.rows || []).map((r) => (
                    <tr key={r.identity}>
                      <td data-label="همکار">
                        {r.name || "—"}
                        <small className="cell-sub" dir="ltr">{r.phone || r.identity}</small>
                      </td>
                      <td data-label="وضعیت">
                        <span className={`chip att-${r.status}`}>{ATT_STATUS_FA[r.status] || r.status}</span>
                      </td>
                      <td data-label="ورود">
                        {faClock(r.day?.check_in_at)} <SourceBadge src={r.day?.check_in_source} />
                      </td>
                      <td data-label="خروج">
                        {faClock(r.day?.check_out_at)} <SourceBadge src={r.day?.check_out_source} />
                      </td>
                      <td data-label="تأخیر و کسر">
                        {!r.day?.check_in_at
                          ? "—"
                          : r.day.late_rule_enabled === false
                            ? "خاموش"
                            : `${faNum(r.day.late_minutes || 0)} / ${faNum(r.day.late_penalty_minutes || 0)}`}
                      </td>
                      <td data-label="کسر روزانه">{faNum(r.day?.extra_deduct_minutes || 0)}</td>
                      <td data-label="خالص">{faNum(r.day?.net_label || "—")}</td>
                      <td data-label="جزئیات">
                        <button
                          type="button"
                          className="btn btn-glass btn-sm att-row-detail"
                          onClick={() => void openStaffMonth(r.identity, r.name || "همکار")}
                        >
                          جزئیات
                        </button>
                      </td>
                    </tr>
                  ))}
                  {!adminDay.rows?.length && (
                    <tr>
                      <td colSpan={8} className="pane-empty">همکاری نیست</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {adminMonth && (
            <div className="att-card glass att-span">
              <h3 className="att-card-title">
                <Icon name="calendar-days" size={17} />
                جمع ساعت {adminMonth.label || `${faNum(adminMonth.year)}/${faNum(adminMonth.month)}`}
              </h3>
              <div className="table-wrap">
                <table className="table table-stack">
                  <thead>
                    <tr>
                      <th>همکار</th>
                      <th>روز بسته‌شده</th>
                      <th>خالص</th>
                      <th>موظف</th>
                      <th>کسر تأخیر</th>
                      <th>اضافه‌کار</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(adminMonth.rows || []).map((r) => (
                      <tr key={r.identity}>
                        <td data-label="همکار">
                          {r.name || "—"}
                          <small className="cell-sub" dir="ltr">{r.phone || r.identity}</small>
                        </td>
                        <td data-label="روز بسته‌شده">
                          {faNum(r.closed_days || 0)} / {faNum(r.workdays || 0)}
                        </td>
                        <td data-label="خالص">{faNum(r.net_label || "۰:۰۰")}</td>
                        <td data-label="موظف">{faNum(r.expected_label || "—")}</td>
                        <td data-label="کسر تأخیر">{faNum(r.late_penalty_minutes || 0)}</td>
                        <td data-label="اضافه‌کار">{faNum(r.overtime_minutes || 0)}</td>
                      </tr>
                    ))}
                    {!adminMonth.rows?.length && (
                      <tr>
                        <td colSpan={6} className="pane-empty">خالی است</td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="att-card glass">
            <h3 className="att-card-title">
              <Icon name="pencil" size={17} />
              اصلاح‌های در انتظار تأیید
            </h3>
            {(adminDay.pending_corrections || []).map((c) => (
              <div key={c.id} className="member-row">
                <div className="member-info">
                  <b>{c.name || c.user_identity}</b>
                  <small>
                    {c.field === "check_in" ? "ورود" : "خروج"} · {faDateShort(c.work_date)} ·{" "}
                    {faClock(c.proposed_at)} {c.reason ? `· ${c.reason}` : ""}
                  </small>
                </div>
                <div className="row-actions">
                  <button
                    className="btn btn-primary btn-sm"
                    onClick={async () => {
                      try {
                        await api.correctionStatus(c.id, "approved");
                        toast("اصلاح تأیید شد");
                        await load();
                      } catch (e) {
                        toast(e instanceof Error ? e.message : "انجام نشد", "error");
                      }
                    }}
                  >
                    تأیید
                  </button>
                  <button
                    className="btn btn-ghost btn-sm"
                    onClick={async () => {
                      try {
                        await api.correctionStatus(c.id, "rejected");
                        toast("اصلاح رد شد", "info");
                        await load();
                      } catch (e) {
                        toast(e instanceof Error ? e.message : "انجام نشد", "error");
                      }
                    }}
                  >
                    رد
                  </button>
                </div>
              </div>
            ))}
            {!adminDay.pending_corrections?.length && (
              <p className="pane-empty">اصلاح معلقی نیست</p>
            )}
          </div>

          <div className="att-card glass">
            <h3 className="att-card-title">
              <Icon name="timer" size={17} />
              کسر و اضافه‌کار در انتظار تأیید
            </h3>
            {(adminDay.pending_hour_requests || []).map((h) => (
              <div key={h.id} className="member-row">
                <div className="member-info">
                  <b>{h.name || h.user_identity}</b>
                  <small>
                    {faDateShort(h.work_date)} · {h.minutes < 0 ? "کسر" : "اضافه"}{" "}
                    {faNum(Math.abs(h.minutes))} دقیقه
                  </small>
                </div>
                <div className="row-actions">
                  <button
                    className="btn btn-primary btn-sm"
                    onClick={async () => {
                      try {
                        await api.hourStatus(h.id, "approved");
                        toast("ساعت تأیید شد");
                        await load();
                      } catch (e) {
                        toast(e instanceof Error ? e.message : "انجام نشد", "error");
                      }
                    }}
                  >
                    تأیید
                  </button>
                  <button
                    className="btn btn-ghost btn-sm"
                    onClick={async () => {
                      try {
                        await api.hourStatus(h.id, "rejected");
                        toast("رد شد", "info");
                        await load();
                      } catch (e) {
                        toast(e instanceof Error ? e.message : "انجام نشد", "error");
                      }
                    }}
                  >
                    رد
                  </button>
                </div>
              </div>
            ))}
            {!adminDay.pending_hour_requests?.length && (
              <p className="pane-empty">درخواست معلقی نیست</p>
            )}
          </div>

          <div className="att-card glass">
            <h3 className="att-card-title">
              <Icon name="sun" size={17} />
              مرخصی و دورکاری در انتظار تأیید
            </h3>
            {(adminDay.pending_leaves || []).map((l) => (
              <div key={l.id} className={`member-row ${l.leave_type === "remote" ? "remote-review" : ""}`}>
                <div className="member-info">
                  <b>{l.name || l.user_identity}</b>
                  <small>
                    {LEAVE_TYPE_FA[l.leave_type]} · {faDateShort(l.start_date)} تا{" "}
                    {faDateShort(l.end_date)} {l.reason ? `· ${l.reason}` : ""}
                  </small>
                  {l.leave_type === "remote" && <RemoteDayLines days={l.remote_days} />}
                </div>
                <div className="row-actions">
                  <button
                    className="btn btn-primary btn-sm"
                    onClick={async () => {
                      try {
                        await api.leaveStatus(l.id, "approved");
                        toast(l.leave_type === "remote" ? "دورکاری تأیید شد" : "مرخصی تأیید شد");
                        await load();
                      } catch (e) {
                        toast(e instanceof Error ? e.message : "انجام نشد", "error");
                      }
                    }}
                  >
                    تأیید
                  </button>
                  <button
                    className="btn btn-ghost btn-sm"
                    onClick={async () => {
                      try {
                        await api.leaveStatus(l.id, "rejected");
                        toast(l.leave_type === "remote" ? "دورکاری رد شد" : "مرخصی رد شد", "info");
                        await load();
                      } catch (e) {
                        toast(e instanceof Error ? e.message : "انجام نشد", "error");
                      }
                    }}
                  >
                    رد
                  </button>
                </div>
              </div>
            ))}
            {!adminDay.pending_leaves?.length && <p className="pane-empty">درخواست معلقی نیست</p>}
          </div>
          </>
          )}
        </div>
      )}

      {/* مودال‌ها */}
      <AttDateTimeModal
        open={!!dtOpen}
        title={dtOpen?.title || ""}
        workDate={dtOpen?.workDate || todayYmd()}
        hour={dtOpen?.hour}
        minute={dtOpen?.minute}
        onClose={() => setDtOpen(null)}
        onSubmit={({ at, ymd: picked, reason }) => {
          if (dtOpen) void punch(dtOpen.kind, "manual", { at, work_date: picked, reason });
        }}
      />
      <AttDateTimeModal
        open={adminPickOpen}
        title="تاریخ گزارش تیم"
        workDate={adminDate || data.today}
        timeOn={false}
        onClose={() => setAdminPickOpen(false)}
        onSubmit={({ ymd }) => setAdminDate(ymd)}
      />
      <AttLeaveModal open={leaveOpen} onClose={() => setLeaveOpen(false)} onDone={load} />
      <AttDeductModal open={deductOpen} onClose={() => setDeductOpen(false)} onDone={load} />
      <AttOvertimeModal open={overtimeOpen} onClose={() => setOvertimeOpen(false)} onDone={load} />
      <AttMonthModal open={monthOpen} month={month} onClose={() => setMonthOpen(false)} onShift={shiftMonth} />
      <AttMonthModal
        open={!!staffWho}
        month={staffMonth}
        title={staffWho && staffMonth?.label ? `جزئیات ${staffWho.name} · ${staffMonth.label}` : undefined}
        onClose={() => {
          setStaffWho(null);
          setStaffMonth(null);
        }}
        onShift={shiftStaffMonth}
      />
    </section>
  );
}
