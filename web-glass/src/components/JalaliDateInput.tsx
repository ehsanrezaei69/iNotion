/** ورودی تاریخ شمسی — دکمه + پاپ‌اور تقویم جلالی (بدون عدد لاتین) */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Icon";
import { MiniJalaliCal } from "./AttendanceModals";
import { enNum, faDateShort, faNum, gregorianToJalali, parseYmd, todayYmd, ymd } from "../utils/fa";

const POP_W = 268;

export function JalaliDateInput({
  value,
  onChange,
  placeholder = "انتخاب تاریخ…",
  withTime = false,
  label,
  icon = "calendar",
}: {
  value: string; // YYYY-MM-DD یا YYYY-MM-DDTHH:MM (میلادی، برای API)
  onChange: (v: string) => void;
  placeholder?: string;
  withTime?: boolean;
  label?: string;
  icon?: "calendar" | "bell";
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const popRef = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ top: 12, left: 12, width: POP_W });

  const datePart = value ? value.slice(0, 10) : "";
  const timePart = withTime && value.includes("T") ? value.slice(11, 16) : "";
  const [hh, setHh] = useState("09");
  const [mm, setMm] = useState("00");

  useEffect(() => {
    if (timePart) {
      const [h, m] = timePart.split(":");
      setHh(h || "09");
      setMm(m || "00");
    }
  }, [timePart]);

  useLayoutEffect(() => {
    if (!open || !ref.current) return;
    const place = () => {
      const btn = ref.current?.querySelector(".jdate-btn") as HTMLElement | null;
      if (!btn) return;
      const r = btn.getBoundingClientRect();
      const popW = Math.min(POP_W, window.innerWidth - 32);
      const popH = popRef.current?.offsetHeight || (withTime ? 320 : 280);
      const mobile = window.innerWidth < 1024;
      let top: number;
      let left: number;
      if (mobile) {
        left = Math.max(16, Math.round((window.innerWidth - popW) / 2));
        top = Math.max(12, window.innerHeight - popH - 96);
      } else {
        top = r.bottom + 8;
        if (top + popH > window.innerHeight - 12) {
          top = Math.max(12, r.top - popH - 8);
        }
        left = r.right - popW;
        if (left < 12) left = 12;
        if (left + popW > window.innerWidth - 12) left = window.innerWidth - popW - 12;
      }
      setPos({ top, left, width: popW });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, withTime]);

  useEffect(() => {
    if (!open) return;
    const h = (e: MouseEvent) => {
      const t = e.target as Node;
      if (ref.current?.contains(t) || popRef.current?.contains(t)) return;
      setOpen(false);
    };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [open]);

  const base = datePart || todayYmd();
  const j = gregorianToJalali(...(Object.values(parseYmd(base)) as [number, number, number]));
  const [vj, setVj] = useState({ jy: j.jy, jm: j.jm });

  useEffect(() => {
    if (open) {
      const b = datePart || todayYmd();
      const jj = gregorianToJalali(...(Object.values(parseYmd(b)) as [number, number, number]));
      setVj({ jy: jj.jy, jm: jj.jm });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const emit = (gYmd: string, h = hh, m = mm) => {
    onChange(withTime ? `${gYmd}T${h}:${m}` : gYmd);
  };

  const shift = (dir: number) => {
    let m = vj.jm + dir;
    let y = vj.jy;
    if (m < 1) { m = 12; y -= 1; }
    if (m > 12) { m = 1; y += 1; }
    setVj({ jy: y, jm: m });
  };

  const setTime = (h: string, m: string) => {
    const hc = String(Math.max(0, Math.min(23, parseInt(enNum(h), 10) || 0))).padStart(2, "0");
    const mc = String(Math.max(0, Math.min(59, parseInt(enNum(m), 10) || 0))).padStart(2, "0");
    setHh(hc); setMm(mc);
    if (datePart) emit(datePart, hc, mc);
  };

  const display = datePart
    ? faDateShort(datePart) + (withTime && timePart ? ` · ${faNum(timePart)}` : "")
    : placeholder;

  const plusDays = (n: number) => {
    const d = new Date();
    d.setDate(d.getDate() + n);
    return ymd(d.getFullYear(), d.getMonth() + 1, d.getDate());
  };
  const hotToday = todayYmd();
  const hotTomorrow = plusDays(1);
  const hotWeek = plusDays(7);
  const marks: Record<string, { kind: string; label: string }> = {
    [hotToday]: { kind: "today", label: "امروز" },
    [hotTomorrow]: { kind: "tomorrow", label: "فردا" },
    [hotWeek]: { kind: "week", label: "هفته بعد" },
  };

  const pop = open && createPortal(
    <div
      ref={popRef}
      className={`jdate-pop jdate-pop-portal glass-strong ${withTime ? "has-time" : ""}`}
      style={{ top: pos.top, left: pos.left, width: pos.width }}
    >
      <MiniJalaliCal
        jy={vj.jy}
        jm={vj.jm}
        selected={datePart || null}
        marks={marks}
        onPick={(g) => {
          emit(g);
          if (!withTime) setOpen(false);
        }}
        onShift={shift}
      />
      {withTime && (
        <div className="time-row compact">
          <span className="field-label">ساعت</span>
          <div className="time-inputs">
            <input
              className="input time-in"
              inputMode="numeric"
              value={faNum(hh)}
              onChange={(e) => setTime(e.target.value, mm)}
            />
            <span>:</span>
            <input
              className="input time-in"
              inputMode="numeric"
              value={faNum(mm)}
              onChange={(e) => setTime(hh, e.target.value)}
            />
          </div>
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setOpen(false)}>
            تأیید
          </button>
        </div>
      )}
      <div className="jdate-quick">
        <button
          type="button"
          onClick={() => {
            emit(todayYmd());
            if (!withTime) setOpen(false);
          }}
        >
          امروز
        </button>
        <button
          type="button"
          onClick={() => {
            const d = new Date();
            d.setDate(d.getDate() + 1);
            emit(ymd(d.getFullYear(), d.getMonth() + 1, d.getDate()));
            if (!withTime) setOpen(false);
          }}
        >
          فردا
        </button>
        <button
          type="button"
          onClick={() => {
            const d = new Date();
            d.setDate(d.getDate() + 7);
            emit(ymd(d.getFullYear(), d.getMonth() + 1, d.getDate()));
            if (!withTime) setOpen(false);
          }}
        >
          هفته بعد
        </button>
      </div>
    </div>,
    document.body,
  );

  return (
    <div className="jdate" ref={ref}>
      <button
        type="button"
        className={`input jdate-btn ${datePart ? "" : "empty"} ${label ? "has-label" : ""}`}
        onClick={() => setOpen((v) => !v)}
        aria-label={label || placeholder}
      >
        <span className="jdate-row">
          <Icon name={icon} size={15} />
          {label && <span className="jdate-label">{label}</span>}
          {(datePart || !label) && <span className="jdate-value">{display}</span>}
          {datePart && (
            <span
              className="jdate-clear"
              role="button"
              aria-label="حذف تاریخ"
              onClick={(e) => {
                e.stopPropagation();
                onChange("");
              }}
            >
              <Icon name="x" size={13} />
            </span>
          )}
        </span>
      </button>
      {pop}
    </div>
  );
}
