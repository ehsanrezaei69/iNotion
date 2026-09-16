/** ورودی تاریخ شمسی — دکمه + پاپ‌اور تقویم جلالی (بدون عدد لاتین) */
import { useEffect, useRef, useState } from "react";
import { Icon } from "./Icon";
import { MiniJalaliCal } from "./AttendanceModals";
import { enNum, faDateShort, faNum, gregorianToJalali, parseYmd, todayYmd, ymd } from "../utils/fa";

export function JalaliDateInput({
  value, onChange, placeholder = "انتخاب تاریخ…", withTime = false,
}: {
  value: string; // YYYY-MM-DD یا YYYY-MM-DDTHH:MM (میلادی، برای API)
  onChange: (v: string) => void;
  placeholder?: string;
  withTime?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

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

  useEffect(() => {
    if (!open) return;
    const h = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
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

  return (
    <div className="jdate" ref={ref}>
      <button
        type="button"
        className={`input jdate-btn ${datePart ? "" : "empty"}`}
        onClick={() => setOpen((v) => !v)}
      >
        <Icon name="calendar" size={15} />
        <span>
          {datePart
            ? faDateShort(datePart) + (withTime && timePart ? ` · ${faNum(timePart)}` : "")
            : placeholder}
        </span>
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
      </button>
      {open && (
        <div className="jdate-pop glass-strong">
          <MiniJalaliCal
            jy={vj.jy}
            jm={vj.jm}
            selected={datePart || null}
            onPick={(g) => {
              emit(g);
              if (!withTime) setOpen(false);
            }}
            onShift={shift}
          />
          {withTime && (
            <div className="time-row" style={{ marginTop: 8 }}>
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
        </div>
      )}
    </div>
  );
}
