/** تقویم شمسی تسک‌ها — ماه جلالی واقعی با روزهای هفته فارسی */
import { useMemo, useState } from "react";
import { useApp } from "../store";
import { Icon } from "./Icon";
import {
  faNum, gregorianToJalali, jalaliMonthLength, jalaliToGregorian,
  JALALI_MONTHS, WEEK_DAYS_FA, ymd,
} from "../utils/fa";
import type { Task } from "../types";

export function CalendarView() {
  const { tasks, openTask } = useApp();
  const now = new Date();
  const todayJ = gregorianToJalali(now.getFullYear(), now.getMonth() + 1, now.getDate());
  const [jy, setJy] = useState(todayJ.jy);
  const [jm, setJm] = useState(todayJ.jm);

  const byDay = useMemo(() => {
    const m: Record<string, Task[]> = {};
    tasks.forEach((t) => {
      if (t.due_at) {
        const d = t.due_at.slice(0, 10);
        (m[d] = m[d] || []).push(t);
      }
    });
    return m;
  }, [tasks]);

  const shift = (dir: number) => {
    let m = jm + dir;
    let y = jy;
    if (m < 1) {
      m = 12;
      y -= 1;
    }
    if (m > 12) {
      m = 1;
      y += 1;
    }
    setJy(y);
    setJm(m);
  };

  // ساخت شبکه ماه
  const first = jalaliToGregorian(jy, jm, 1);
  const pad = (new Date(first.gy, first.gm - 1, first.gd).getDay() + 1) % 7; // شنبه = ۰
  const len = jalaliMonthLength(jy, jm);
  const todayYmd = ymd(now.getFullYear(), now.getMonth() + 1, now.getDate());

  const cells: ({ jd: number; gYmd: string; off: boolean; isToday: boolean } | null)[] = [];
  for (let i = 0; i < pad; i++) cells.push(null);
  for (let d = 1; d <= len; d++) {
    const g = jalaliToGregorian(jy, jm, d);
    const dt = new Date(g.gy, g.gm - 1, g.gd);
    const gy = ymd(g.gy, g.gm, g.gd);
    cells.push({
      jd: d,
      gYmd: gy,
      off: dt.getDay() === 4 || dt.getDay() === 5, // پنجشنبه و جمعه
      isToday: gy === todayYmd,
    });
  }

  return (
    <section className="view calendar-view">
      <div className="cal-head glass">
        <button className="icon-btn" onClick={() => shift(1)} aria-label="ماه بعد">
          <Icon name="chevron-right" size={18} />
        </button>
        <h2 className="cal-title">
          {JALALI_MONTHS[jm - 1]} {faNum(jy)}
        </h2>
        <button className="icon-btn" onClick={() => shift(-1)} aria-label="ماه قبل">
          <Icon name="chevron-left" size={18} />
        </button>
      </div>
      <div className="cal-week">
        {WEEK_DAYS_FA.map((d) => (
          <span key={d}>{d}</span>
        ))}
      </div>
      <div className="cal-grid glass">
        {cells.map((c, i) =>
          c === null ? (
            <div key={`e${i}`} className="cal-cell empty" />
          ) : (
            <div
              key={c.gYmd}
              className={`cal-cell ${c.isToday ? "today" : ""} ${c.off ? "off" : ""}`}
            >
              <span className="cal-day">{faNum(c.jd)}</span>
              <div className="cal-tasks">
                {(byDay[c.gYmd] || []).slice(0, 3).map((t) => (
                  <button
                    key={t.id}
                    className={`cal-task prio-${t.priority} ${t.status === "done" ? "done" : ""}`}
                    onClick={() => openTask(t.id, t.board_id || null)}
                    title={t.title}
                  >
                    {t.title}
                  </button>
                ))}
                {(byDay[c.gYmd] || []).length > 2 && (
                  <span className="cal-more">
                    <span className="cal-more-desk">
                      {(byDay[c.gYmd] || []).length > 3
                        ? `${faNum((byDay[c.gYmd] || []).length - 3)} مورد دیگر`
                        : ""}
                    </span>
                    <span className="cal-more-mob">+{faNum((byDay[c.gYmd] || []).length - 2)}</span>
                  </span>
                )}
              </div>
            </div>
          ),
        )}
      </div>
    </section>
  );
}
