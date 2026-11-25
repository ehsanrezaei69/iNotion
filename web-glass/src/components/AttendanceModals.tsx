/** مودال‌های حضور: انتخاب تاریخ و ساعت (شمسی + میلادی)، مرخصی، کسر ساعت */
import { useEffect, useState } from "react";
import { api } from "../api";
import type { AttMonth, AttMonthDay, DashboardTask, TaskStatus } from "../types";
import { useApp } from "../store";
import { Icon } from "./Icon";
import {
  ATT_STATUS_FA, enNum, faClock, faDateFull, faDateShort, faNum, gregorianToJalali, GREG_MONTHS_FA,
  jalaliMonthLength, jalaliToGregorian, JALALI_MONTHS, LEAVE_TYPE_FA, parseYmd,
  STATUS_FA, todayYmd, WEEK_DAYS_SHORT, ymd,
} from "../utils/fa";

/* ── تقویم شمسی کوچک ── */
export function MiniJalaliCal({
  jy, jm, selected, rangeEnd, onPick, onShift, marks,
}: {
  jy: number;
  jm: number;
  selected: string | null;
  rangeEnd?: string | null;
  onPick: (gYmd: string) => void;
  onShift: (dir: number) => void;
  marks?: Record<string, { kind: string; label: string }>;
}) {
  const first = jalaliToGregorian(jy, jm, 1);
  const pad = (new Date(first.gy, first.gm - 1, first.gd).getDay() + 1) % 7;
  const len = jalaliMonthLength(jy, jm);
  const cells: ({ d: number; g: string; off: boolean } | null)[] = [];
  for (let i = 0; i < pad; i++) cells.push(null);
  for (let d = 1; d <= len; d++) {
    const g = jalaliToGregorian(jy, jm, d);
    const dt = new Date(g.gy, g.gm - 1, g.gd);
    cells.push({ d, g: ymd(g.gy, g.gm, g.gd), off: dt.getDay() === 4 || dt.getDay() === 5 });
  }
  return (
    <div className="mini-cal">
      <div className="mini-cal-head">
        <button type="button" className="icon-btn sm" onClick={() => onShift(1)} aria-label="ماه بعد">
          <Icon name="chevron-right" size={15} />
        </button>
        <b>
          {JALALI_MONTHS[jm - 1]} {faNum(jy)}
        </b>
        <button type="button" className="icon-btn sm" onClick={() => onShift(-1)} aria-label="ماه قبل">
          <Icon name="chevron-left" size={15} />
        </button>
      </div>
      <div className="mini-cal-week">
        {WEEK_DAYS_SHORT.map((d, i) => (
          <span key={i}>{d}</span>
        ))}
      </div>
      <div className="mini-cal-grid">
        {cells.map((c, i) =>
          c === null ? (
            <span key={`e${i}`} />
          ) : (
            <button
              key={c.g}
              type="button"
              className={`mini-cal-day ${c.g === selected || c.g === rangeEnd ? "selected" : ""} ${
                selected && rangeEnd && c.g > selected && c.g < rangeEnd ? "in-range" : ""
              } ${c.off ? "off" : ""} ${marks?.[c.g] ? `mark mark-${marks[c.g].kind}` : ""}`}
              onClick={() => onPick(c.g)}
            >
              <span>{faNum(c.d)}</span>
              {marks?.[c.g] && <em>{marks[c.g].label}</em>}
            </button>
          ),
        )}
      </div>
    </div>
  );
}

/* ── مودال انتخاب تاریخ و ساعت ── */
export interface DtSubmit {
  at: string;
  ymd: string;
  reason: string;
}

export function AttDateTimeModal({
  open, title, workDate, hour = 8, minute = 30, timeOn = true,
  onClose, onSubmit,
}: {
  open: boolean;
  title: string;
  workDate: string;
  hour?: number;
  minute?: number;
  timeOn?: boolean;
  onClose: () => void;
  onSubmit: (r: DtSubmit) => void;
}) {
  const [g, setG] = useState(() => parseYmd(workDate));
  const [hhText, setHhText] = useState(String(hour).padStart(2, "0"));
  const [mmText, setMmText] = useState(String(minute).padStart(2, "0"));
  const [reason, setReason] = useState("");
  const [clockError, setClockError] = useState("");

  useEffect(() => {
    if (open) {
      setG(parseYmd(workDate));
      setHhText(String(hour).padStart(2, "0"));
      setMmText(String(minute).padStart(2, "0"));
      setReason("");
      setClockError("");
    }
  }, [open, workDate, hour, minute]);

  if (!open) return null;

  const j = gregorianToJalali(g.gy, g.gm, g.gd);
  const shift = (dir: number) => {
    let m = j.jm + dir;
    let y = j.jy;
    if (m < 1) { m = 12; y -= 1; }
    if (m > 12) { m = 1; y += 1; }
    const ng = jalaliToGregorian(y, m, Math.min(j.jd, 29));
    setG(ng);
  };

  const submit = () => {
    const day = ymd(g.gy, g.gm, g.gd);
    let hv = 0;
    let mv = 0;
    if (timeOn) {
      const digits = (raw: string) => enNum(raw).replace(/\D/g, "");
      hv = parseInt(digits(hhText), 10);
      mv = parseInt(digits(mmText), 10);
      if (!digits(hhText) || !digits(mmText) || Number.isNaN(hv) || Number.isNaN(mv) || hv > 23 || mv > 59) {
        setClockError("ساعت را درست وارد کنید، مثلاً ۰۹ و ۳۰");
        return;
      }
    }
    const at = `${day}T${String(hv).padStart(2, "0")}:${String(mv).padStart(2, "0")}`;
    onSubmit({ at, ymd: day, reason: reason.trim() });
    onClose();
  };

  return (
    <div className="modal-veil" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal glass-strong modal-sm" role="dialog" aria-modal="true">
        <div className="modal-head">
          <h3>{title}</h3>
          <button className="icon-btn" onClick={onClose} aria-label="بستن">
            <Icon name="x" size={17} />
          </button>
        </div>
        <div className="modal-body">
          <MiniJalaliCal
            jy={j.jy}
            jm={j.jm}
            selected={ymd(g.gy, g.gm, g.gd)}
            onPick={(gy) => setG(parseYmd(gy))}
            onShift={shift}
          />
          {timeOn && (
            <div className="time-row">
              <span className="field-label">ساعت</span>
              <div className="time-inputs">
                <input
                  className="input time-in"
                  inputMode="numeric"
                  dir="ltr"
                  aria-label="ساعت"
                  value={faNum(hhText)}
                  onChange={(e) => {
                    setClockError("");
                    setHhText(enNum(e.target.value).replace(/\D/g, "").slice(0, 2));
                  }}
                />
                <span>:</span>
                <input
                  className="input time-in"
                  inputMode="numeric"
                  dir="ltr"
                  aria-label="دقیقه"
                  value={faNum(mmText)}
                  onChange={(e) => {
                    setClockError("");
                    setMmText(enNum(e.target.value).replace(/\D/g, "").slice(0, 2));
                  }}
                />
              </div>
            </div>
          )}
          <label className="field">
            <span className="field-label">توضیح برای مدیر (در صورت اصلاح)</span>
            <input
              className="input"
              maxLength={400}
              placeholder="مثلاً ورود قبلی اشتباه ثبت شده بود"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <p className="modal-hint center">
            {faDateFull(ymd(g.gy, g.gm, g.gd))}
            {timeOn && ` · ساعت ${faNum(hhText || "۰۰")}:${faNum(mmText || "۰۰")}`}
          </p>
          {clockError && <p className="modal-hint center">{clockError}</p>}
          {ymd(g.gy, g.gm, g.gd) > todayYmd() && (
            <p className="modal-hint center">
              برای روزهای آینده به‌صورت درخواست ثبت می‌شود و پس از تأیید مدیر اعمال می‌گردد.
            </p>
          )}
        </div>
        <div className="modal-foot">
          <button className="btn btn-primary" onClick={submit}>
            <Icon name="check" size={15} />
            ثبت
          </button>
          <button className="btn btn-ghost" onClick={onClose}>انصراف</button>
        </div>
      </div>
    </div>
  );
}

function eachIsoDay(start: string, end: string): string[] {
  const out: string[] = [];
  let cur = start.slice(0, 10);
  const last = (end || start).slice(0, 10);
  while (cur <= last && out.length < 32) {
    out.push(cur);
    const [y, m, d] = cur.split("-").map(Number);
    cur = new Date(Date.UTC(y, m - 1, d + 1)).toISOString().slice(0, 10);
  }
  return out;
}

const TASK_TABS: { id: TaskStatus; label: string }[] = [
  { id: "todo", label: STATUS_FA.todo },
  { id: "doing", label: STATUS_FA.doing },
  { id: "done", label: STATUS_FA.done },
];

/* ── مودال مرخصی / دورکاری ── */
export function AttLeaveModal({
  open, onClose, onDone,
}: {
  open: boolean;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const { toast, attCache } = useApp();
  const today = attCache?.today || todayYmd();
  const [type, setType] = useState<"daily" | "hourly" | "sick" | "remote">("daily");
  const [start, setStart] = useState<string | null>(today);
  const [end, setEnd] = useState<string | null>(today);
  const [reason, setReason] = useState("");
  const [hour, setHour] = useState(10);
  const [minute, setMinute] = useState(0);
  const [dur, setDur] = useState(120);
  const [dayDrafts, setDayDrafts] = useState<Record<string, { hours: string; taskIds: number[] }>>({});
  const [boardTasks, setBoardTasks] = useState<DashboardTask[]>([]);
  const [taskNote, setTaskNote] = useState("");
  const [openDay, setOpenDay] = useState<string | null>(null);
  const [taskTab, setTaskTab] = useState<TaskStatus>("doing");
  const [taskQuery, setTaskQuery] = useState("");
  const tj = gregorianToJalali(...Object.values(parseYmd(today)) as [number, number, number]);
  const [jy, setJy] = useState(tj.jy);
  const [jm, setJm] = useState(tj.jm);

  useEffect(() => {
    if (open) {
      const t = attCache?.today || todayYmd();
      const jj = gregorianToJalali(...Object.values(parseYmd(t)) as [number, number, number]);
      setJy(jj.jy); setJm(jj.jm);
      setType("daily"); setStart(t); setEnd(t); setReason("");
      setHour(10); setMinute(0); setDur(120);
      setDayDrafts({}); setBoardTasks([]); setTaskNote("");
      setOpenDay(null); setTaskTab("doing"); setTaskQuery("");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open || type !== "remote") return;
    let dead = false;
    setTaskNote("");
    api.myBoardTasks()
      .then((res) => { if (!dead) setBoardTasks(res.items || []); })
      .catch(() => {
        if (!dead) setTaskNote("فهرست تسک‌ها بار نشد. ساعت را می‌توانید بدون تسک ثبت کنید.");
      });
    return () => { dead = true; };
  }, [open, type]);

  if (!open) return null;

  const pick = (gy: string) => {
    if (type === "hourly") {
      setStart(gy);
      setEnd(null);
      return;
    }
    if (!start || (start && end)) {
      setStart(gy);
      setEnd(null);
    } else if (gy < start) {
      setEnd(start);
      setStart(gy);
    } else {
      setEnd(gy);
    }
  };

  const shift = (dir: number) => {
    let m = jm + dir;
    let y = jy;
    if (m < 1) { m = 12; y -= 1; }
    if (m > 12) { m = 1; y += 1; }
    setJy(y); setJm(m);
  };

  const submit = async () => {
    if (!start) {
      toast("اول تاریخ را از تقویم انتخاب کنید", "error");
      return;
    }
    const payload: Record<string, unknown> = {
      leave_type: type,
      start_date: start,
      end_date: end || start,
      reason: reason.trim(),
    };
    if (type === "hourly") {
      payload.minutes = dur;
      payload.start_time = `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;
      payload.end_date = start;
    }
    if (type === "remote") {
      const span = eachIsoDay(start, end || start);
      if (span.length > 31) {
        toast("بازه دورکاری حداکثر ۳۱ روز است", "error");
        return;
      }
      const days = [];
      for (const date of span) {
        const draft = dayDrafts[date] || { hours: "", taskIds: [] };
        const minutes = hoursToMinutes(draft.hours);
        if (minutes == null) {
          toast(`ساعت دورکاری ${faDateShort(date)} را وارد کنید، مثلاً ۴`, "error");
          return;
        }
        days.push({ date, minutes, task_ids: draft.taskIds });
      }
      payload.days = days;
      payload.end_date = end || start;
    }
    try {
      await api.leave(payload);
      toast(type === "remote" ? "درخواست دورکاری ثبت شد — منتظر تأیید مدیر" : "درخواست مرخصی ثبت شد — منتظر تأیید مدیر");
      onClose();
      await onDone();
    } catch (e) {
      toast(e instanceof Error ? e.message : "ثبت نشد", "error");
    }
  };

  const TYPES = [
    { id: "daily", label: "روزانه", icon: "sun" },
    { id: "hourly", label: "ساعتی", icon: "clock" },
    { id: "sick", label: "استعلاجی", icon: "plus" },
    { id: "remote", label: "دورکاری", icon: "home" },
  ] as const;

  const remoteSpan = type === "remote" && start ? eachIsoDay(start, end || start) : [];
  const query = taskQuery.trim();
  const shownTasks = boardTasks.filter((task) => {
    if (task.status !== taskTab) return false;
    if (!query) return true;
    const title = (task.title || "").toLowerCase();
    const needle = query.toLowerCase();
    return title.includes(needle) || enNum(title).includes(enNum(needle));
  });
  const visibleTasks = shownTasks.slice(0, 40);
  const severalBoards = new Set(visibleTasks.map((task) => task.board_id)).size > 1;

  const patchDay = (date: string, patch: Partial<{ hours: string; taskIds: number[] }>) => {
    setDayDrafts((prev) => {
      const cur = prev[date] || { hours: "", taskIds: [] };
      return { ...prev, [date]: { ...cur, ...patch } };
    });
  };
  const toggleTask = (date: string, id: number) => {
    setDayDrafts((prev) => {
      const cur = prev[date] || { hours: "", taskIds: [] };
      const taskIds = cur.taskIds.includes(id)
        ? cur.taskIds.filter((item) => item !== id)
        : [...cur.taskIds, id];
      return { ...prev, [date]: { ...cur, taskIds } };
    });
  };

  return (
    <div className="modal-veil" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal glass-strong ${type === "remote" ? "modal-remote" : "modal-sm"}`} role="dialog" aria-modal="true">
        <div className="modal-head">
          <h3>درخواست مرخصی و دورکاری</h3>
          <button className="icon-btn" onClick={onClose} aria-label="بستن">
            <Icon name="x" size={17} />
          </button>
        </div>
        <div className="modal-body">
          <div className="seg-tabs seg-flush">
            {TYPES.map((t) => (
              <button
                key={t.id}
                className={`seg-tab ${type === t.id ? "active" : ""}`}
                onClick={() => {
                  setType(t.id);
                  if (t.id === "hourly") setEnd(null);
                }}
              >
                <Icon name={t.icon} size={14} />
                {t.label}
              </button>
            ))}
          </div>
          <MiniJalaliCal
            jy={jy}
            jm={jm}
            selected={start}
            rangeEnd={type === "hourly" ? start : end}
            onPick={pick}
            onShift={shift}
          />
          <p className="modal-hint center">
            {start
              ? end && end !== start
                ? `از ${faDateFull(start)} تا ${faDateFull(end)}`
                : faDateFull(start)
              : "روز شروع و پایان را روی تقویم انتخاب کنید"}
          </p>
          {type === "hourly" && (
            <div className="time-row">
              <span className="field-label">از ساعت</span>
              <div className="time-inputs">
                <input className="input time-in" inputMode="numeric"
                  value={faNum(String(hour).padStart(2, "0"))}
                  onChange={(e) => setHour(Math.max(0, Math.min(23, parseInt(enNum(e.target.value), 10) || 0)))} />
                <span>:</span>
                <input className="input time-in" inputMode="numeric"
                  value={faNum(String(minute).padStart(2, "0"))}
                  onChange={(e) => setMinute(Math.max(0, Math.min(59, parseInt(enNum(e.target.value), 10) || 0)))} />
              </div>
              <span className="field-label">مدت</span>
              <select className="input select grow" value={dur} onChange={(e) => setDur(Number(e.target.value))}>
                <option value={30}>۳۰ دقیقه</option>
                <option value={60}>۱ ساعت</option>
                <option value={90}>۱٫۵ ساعت</option>
                <option value={120}>۲ ساعت</option>
                <option value={180}>۳ ساعت</option>
                <option value={240}>۴ ساعت</option>
              </select>
            </div>
          )}
          {type === "remote" && (
            <div className="remote-plan">
              <p className="field-label">ساعت دورکاری هر روز</p>
              <p className="modal-hint">
                ساعت اجباری است و به خالص حضور اضافه نمی‌شود. وصل کردن تسک اختیاری است.
              </p>
              {remoteSpan.map((date) => {
                const draft = dayDrafts[date] || { hours: "", taskIds: [] };
                const picked = boardTasks.filter((task) => draft.taskIds.includes(task.id));
                const open = openDay === date;
                return (
                  <div key={date} className={`remote-day ${open ? "open" : ""}`}>
                    <div className="remote-day-head">
                      <span className="remote-day-name">{faDateFull(date)}</span>
                      <label className="remote-hour">
                        <input
                          className="input"
                          dir="ltr"
                          inputMode="decimal"
                          enterKeyHint="done"
                          autoComplete="off"
                          placeholder="۴"
                          aria-label={`ساعت دورکاری ${faDateShort(date)}`}
                          value={faNum(draft.hours)}
                          onChange={(e) => patchDay(date, { hours: enNum(e.target.value) })}
                        />
                        <span>ساعت</span>
                      </label>
                      <button
                        type="button"
                        className={`btn btn-glass btn-sm remote-task-toggle ${open ? "on" : ""}`}
                        aria-expanded={open}
                        onClick={() => {
                          setOpenDay(open ? null : date);
                          setTaskQuery("");
                        }}
                      >
                        {draft.taskIds.length ? `${faNum(draft.taskIds.length)} تسک` : "انتخاب تسک"}
                      </button>
                    </div>
                    {picked.length > 0 && (
                      <div className="remote-chips">
                        {picked.map((task) => (
                          <button
                            key={task.id}
                            type="button"
                            className="remote-chip"
                            onClick={() => toggleTask(date, task.id)}
                          >
                            {task.title}
                            <Icon name="x" size={12} />
                          </button>
                        ))}
                      </div>
                    )}
                    {open && (
                      <div className="remote-picker">
                        <div className="seg-tabs seg-inset" role="tablist">
                          {TASK_TABS.map((tab) => (
                            <button
                              key={tab.id}
                              type="button"
                              role="tab"
                              aria-selected={taskTab === tab.id}
                              className={`seg-tab ${taskTab === tab.id ? "active" : ""}`}
                              onClick={() => setTaskTab(tab.id)}
                            >
                              {tab.label}
                            </button>
                          ))}
                        </div>
                        <label className="remote-search">
                          <Icon name="search" size={15} />
                          <input
                            className="input"
                            placeholder="جستجوی تسک"
                            value={taskQuery}
                            onChange={(e) => setTaskQuery(e.target.value)}
                          />
                        </label>
                        {taskNote && <p className="modal-hint">{taskNote}</p>}
                        <div className="remote-task-list">
                          {visibleTasks.map((task) => {
                            const on = draft.taskIds.includes(task.id);
                            return (
                              <button
                                key={task.id}
                                type="button"
                                className={`remote-task ${on ? "on" : ""}`}
                                aria-pressed={on}
                                onClick={() => toggleTask(date, task.id)}
                              >
                                <i className="remote-tick" aria-hidden="true">
                                  {on ? <Icon name="check" size={12} /> : null}
                                </i>
                                <span className="remote-task-title">{task.title}</span>
                                {severalBoards && task.board_title && <small>{task.board_title}</small>}
                              </button>
                            );
                          })}
                          {!visibleTasks.length && (
                            <p className="pane-empty">
                              {query ? "تسکی با این عبارت پیدا نشد" : `در «${STATUS_FA[taskTab]}» تسکی نیست`}
                            </p>
                          )}
                        </div>
                        {shownTasks.length > visibleTasks.length && (
                          <p className="modal-hint">برای دیدن بقیه، جستجو را محدودتر کنید.</p>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          <label className="field">
            <span className="field-label">توضیح (اختیاری)</span>
            <input
              className="input"
              maxLength={400}
              placeholder="مثلاً کار شخصی یا مراجعه به پزشک"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
        </div>
        <div className="modal-foot">
          <button className="btn btn-primary" onClick={submit}>
            <Icon name="check" size={15} />
            ثبت درخواست
          </button>
          <button className="btn btn-ghost" onClick={onClose}>انصراف</button>
        </div>
      </div>
    </div>
  );
}

function hoursToMinutes(raw: string): number | null {
  const text = enNum(raw).trim().replace("٫", ".").replace(",", ".").replace(/\s/g, "");
  if (!text || text === "." || text === ":") return null;
  let minutes = 0;
  if (text.includes(":")) {
    const [hRaw, mRaw = "0"] = text.split(":");
    if (!/^\d{1,2}$/.test(hRaw) || !/^\d{1,2}$/.test(mRaw)) return null;
    minutes = Number(hRaw) * 60 + Number(mRaw);
  } else {
    if (!/^\d{1,2}(\.\d{1,2})?$/.test(text)) return null;
    minutes = Math.round(Number(text) * 60);
  }
  if (!Number.isFinite(minutes) || minutes < 1 || minutes > 12 * 60) return null;
  return minutes;
}

function HourAmountField({
  value, onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="field">
      <span className="field-label">مدت به ساعت</span>
      <input
        className="input hour-amount"
        type="text"
        inputMode="decimal"
        enterKeyHint="done"
        dir="ltr"
        autoComplete="off"
        placeholder="مثلاً ۲ یا ۱٫۵"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </label>
  );
}

/* ── مودال کسر ساعت ── */
export function AttDeductModal({
  open, onClose, onDone,
}: {
  open: boolean;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const { toast } = useApp();
  const [hours, setHours] = useState("");
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (open) {
      setHours("");
      setReason("");
    }
  }, [open]);

  if (!open) return null;

  const submit = async () => {
    const minutes = hoursToMinutes(hours);
    if (minutes == null) {
      toast("مدت را به ساعت بنویسید، مثلاً ۲", "error");
      return;
    }
    if (reason.trim().length < 2) {
      toast("علت کسر را بنویسید", "error");
      return;
    }
    try {
      await api.deduct(minutes, reason.trim());
      toast("کسر ساعت ثبت شد");
      onClose();
      await onDone();
    } catch (e) {
      toast(e instanceof Error ? e.message : "ثبت نشد", "error");
    }
  };

  return (
    <div className="modal-veil" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal glass-strong modal-sm" role="dialog" aria-modal="true">
        <div className="modal-head">
          <h3>کسر از ساعت کاری</h3>
          <button className="icon-btn" onClick={onClose} aria-label="بستن">
            <Icon name="x" size={17} />
          </button>
        </div>
        <div className="modal-body">
          <HourAmountField value={hours} onChange={setHours} />
          <label className="field">
            <span className="field-label">علت کسر</span>
            <input
              className="input"
              maxLength={240}
              placeholder="مثلاً مراجعه به بانک"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
        </div>
        <div className="modal-foot">
          <button className="btn btn-primary" onClick={submit}>
            <Icon name="check" size={15} />
            ثبت کسر
          </button>
          <button className="btn btn-ghost" onClick={onClose}>انصراف</button>
        </div>
      </div>
    </div>
  );
}

export function AttOvertimeModal({
  open, onClose, onDone,
}: {
  open: boolean;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const { toast } = useApp();
  const [hours, setHours] = useState("");
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (open) {
      setHours("");
      setReason("");
    }
  }, [open]);

  if (!open) return null;

  const submit = async () => {
    const minutes = hoursToMinutes(hours);
    if (minutes == null) {
      toast("مدت را به ساعت بنویسید، مثلاً ۲", "error");
      return;
    }
    if (reason.trim().length < 2) {
      toast("علت افزایش را بنویسید", "error");
      return;
    }
    try {
      await api.overtime(minutes, reason.trim());
      toast("افزایش ساعت ثبت شد");
      onClose();
      await onDone();
    } catch (e) {
      toast(e instanceof Error ? e.message : "ثبت نشد", "error");
    }
  };

  return (
    <div className="modal-veil" onClick={onClose}>
      <div className="modal glass" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="افزایش ساعت">
        <div className="modal-head">
          <h3>افزایش ساعت</h3>
          <button className="icon-btn" onClick={onClose} aria-label="بستن"><Icon name="x" size={16} /></button>
        </div>
        <div className="modal-body">
          <HourAmountField value={hours} onChange={setHours} />
          <label className="field">
            <span className="field-label">علت</span>
            <input
              className="input"
              maxLength={240}
              placeholder="مثلاً جلسه بعد از ساعت کاری"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
        </div>
        <div className="modal-foot">
          <button className="btn btn-primary" onClick={submit}>
            <Icon name="check" size={15} />
            ثبت افزایش
          </button>
          <button className="btn btn-ghost" onClick={onClose}>انصراف</button>
        </div>
      </div>
    </div>
  );
}

function dayTone(d: AttMonthDay): string {
  if (d.holiday || d.weekend || d.off_reason) return "off";
  if (d.check_in) return "worked";
  return "";
}

export function AttMonthModal({
  open, month, onClose, onShift, title,
}: {
  open: boolean;
  month: AttMonth | null | undefined;
  onClose: () => void;
  onShift: (dir: number) => void;
  title?: string;
}) {
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => {
    setPicked(null);
  }, [open, month?.year, month?.month]);

  if (!open || !month) return null;
  const days = month.days || [];
  const first = days[0]?.date;
  const pad = first
    ? (new Date(`${first}T12:00:00`).getDay() + 1) % 7
    : 0;
  const selected = days.find((d) => d.date === picked) || null;

  return (
    <div className="modal-veil" onClick={onClose}>
      <div className="modal glass month-modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="جزئیات ماه">
        <div className="modal-head">
          <button type="button" className="icon-btn" aria-label="ماه قبل" onClick={() => onShift(-1)}>
            <Icon name="chevron-right" size={16} />
          </button>
          <h3>{title || `جزئیات ${month.label || "ماه"}`}</h3>
          <button type="button" className="icon-btn" aria-label="ماه بعد" onClick={() => onShift(1)}>
            <Icon name="chevron-left" size={16} />
          </button>
          <button className="icon-btn" onClick={onClose} aria-label="بستن"><Icon name="x" size={16} /></button>
        </div>
        <div className="modal-body">
          <div className="md-week">
            {WEEK_DAYS_SHORT.map((d) => <span key={d}>{d}</span>)}
          </div>
          <div className="md-grid">
            {Array.from({ length: pad }).map((_, i) => <span key={`e${i}`} className="md-cell empty" />)}
            {days.map((d) => {
              const jd = Number((d.jalali || "").slice(-2)) || 0;
              return (
                <button
                  key={d.date}
                  type="button"
                  className={`md-cell ${dayTone(d)} ${picked === d.date ? "on" : ""}`}
                  onClick={() => setPicked(d.date)}
                >
                  <b>{faNum(jd)}</b>
                  {d.check_in && <i className="md-dot" />}
                </button>
              );
            })}
          </div>
          <div className="md-detail">
            {!selected && <p>یک روز را انتخاب کنید.</p>}
            {selected && (
              <>
                <b>{selected.weekday} {selected.label || faDateFull(selected.date)}</b>
                {selected.off_reason && <p>{selected.off_reason}</p>}
                {selected.holiday && <p>تعطیل رسمی: {selected.holiday}</p>}
                <p>ورود: {selected.check_in ? faNum(selected.check_in) : "—"} · خروج: {selected.check_out ? faNum(selected.check_out) : "—"}</p>
                <p>
                  کسر: {faNum(selected.extra_deduct_minutes || 0)} دقیقه
                  {" · "}
                  افزایش: {faNum(selected.overtime_minutes || 0)} دقیقه
                  {selected.late_penalty_minutes ? ` · تأخیر: ${faNum(selected.late_penalty_minutes)}` : ""}
                </p>
                {selected.net_label && <p>خالص: {faNum(selected.net_label)}</p>}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export { ATT_STATUS_FA, LEAVE_TYPE_FA, faClock, faDateFull, faNum, GREG_MONTHS_FA };
