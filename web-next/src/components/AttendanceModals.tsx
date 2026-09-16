/** مودال‌های حضور: انتخاب تاریخ و ساعت (شمسی + میلادی)، مرخصی، کسر ساعت */
import { useEffect, useState } from "react";
import { api } from "../api";
import { useApp } from "../store";
import { Icon } from "./Icon";
import {
  ATT_STATUS_FA, enNum, faClock, faDateFull, faNum, gregorianToJalali, GREG_MONTHS_FA,
  jalaliMonthLength, jalaliToGregorian, JALALI_MONTHS, LEAVE_TYPE_FA, parseYmd,
  todayYmd, WEEK_DAYS_SHORT, ymd,
} from "../utils/fa";

/* ── تقویم شمسی کوچک ── */
export function MiniJalaliCal({
  jy, jm, selected, rangeEnd, onPick, onShift,
}: {
  jy: number;
  jm: number;
  selected: string | null;
  rangeEnd?: string | null;
  onPick: (gYmd: string) => void;
  onShift: (dir: number) => void;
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
              } ${c.off ? "off" : ""}`}
              onClick={() => onPick(c.g)}
            >
              {faNum(c.d)}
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
  const [hh, setHh] = useState(hour);
  const [mm, setMm] = useState(minute);
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (open) {
      setG(parseYmd(workDate));
      setHh(hour);
      setMm(minute);
      setReason("");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, workDate]);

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
    const at = `${ymd(g.gy, g.gm, g.gd)}T${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
    onSubmit({ at, ymd: ymd(g.gy, g.gm, g.gd), reason: reason.trim() });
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
                  value={faNum(String(hh).padStart(2, "0"))}
                  onChange={(e) => setHh(Math.max(0, Math.min(23, parseInt(enNum(e.target.value), 10) || 0)))}
                />
                <span>:</span>
                <input
                  className="input time-in"
                  inputMode="numeric"
                  value={faNum(String(mm).padStart(2, "0"))}
                  onChange={(e) => setMm(Math.max(0, Math.min(59, parseInt(enNum(e.target.value), 10) || 0)))}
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
            {timeOn && ` · ساعت ${faNum(String(hh).padStart(2, "0"))}:${faNum(String(mm).padStart(2, "0"))}`}
          </p>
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
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  const pick = (gy: string) => {
    if (!start || (start && end)) {
      setStart(gy);
      setEnd(null);
    } else if (gy < start) {
      setEnd(start);
      setStart(gy);
    } else {
      setEnd(gy);
    }
    if (type === "hourly") setEnd(null);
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

  return (
    <div className="modal-veil" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal glass-strong modal-sm" role="dialog" aria-modal="true">
        <div className="modal-head">
          <h3>درخواست مرخصی و دورکاری</h3>
          <button className="icon-btn" onClick={onClose} aria-label="بستن">
            <Icon name="x" size={17} />
          </button>
        </div>
        <div className="modal-body">
          <div className="seg-tabs">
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

/* ── مودال کسر ساعت ── */
export function AttDeductModal({
  open, onClose, onDone,
}: {
  open: boolean;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const { toast } = useApp();
  const [minutes, setMinutes] = useState(30);
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (open) {
      setMinutes(30);
      setReason("");
    }
  }, [open]);

  if (!open) return null;

  const submit = async () => {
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
          <label className="field">
            <span className="field-label">مدت</span>
            <select className="input select" value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
              <option value={15}>۱۵ دقیقه</option>
              <option value={30}>۳۰ دقیقه</option>
              <option value={60}>۱ ساعت</option>
              <option value={90}>۱٫۵ ساعت</option>
              <option value={120}>۲ ساعت</option>
            </select>
          </label>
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

export { ATT_STATUS_FA, LEAVE_TYPE_FA, faClock, faDateFull, faNum, GREG_MONTHS_FA };
