/** نمای خانه — خلوت و مینیمال: خوشامد، افزودن سریع، کارهای امروز */
import { useState } from "react";
import { api } from "../api";
import { useApp } from "../store";
import { Icon, type IconName } from "./Icon";
import {
  faClock, faDateShort, faNum, greeting, parseNlp, PRIORITY_FA,
} from "../utils/fa";
import type { Task, ViewId } from "../types";

const PILLS: { id: ViewId; label: string; icon: IconName }[] = [
  { id: "board", label: "برد", icon: "kanban" },
  { id: "inbox", label: "ورودی", icon: "inbox" },
  { id: "calendar", label: "تقویم", icon: "calendar" },
  { id: "attendance", label: "حضور و غیاب", icon: "attendance" },
  { id: "agent", label: "دستیار هوشمند", icon: "sparkles" },
];

export function HomeView() {
  const {
    me, stats, tasks, attCache, setAttCache, setView, openTask,
    toast, refresh, loadStats, currentBoardId,
  } = useApp();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);

  const parsed = text.trim() ? parseNlp(text) : null;
  const hasHints = parsed && (parsed.due_at || parsed.priority !== "medium");

  /* ── افزودن سریع ── */
  const submit = async () => {
    const raw = text.trim();
    if (!raw || busy) return;
    if (!currentBoardId) {
      toast("اول یک برد انتخاب کنید", "error");
      return;
    }
    const p = parseNlp(raw);
    setBusy(true);
    try {
      await api.createTask(currentBoardId, {
        title: p.title,
        priority: p.priority,
        due_at: p.due_at,
        status: "todo",
      });
      toast(`تسک «${raw.slice(0, 40)}» اضافه شد`);
      setText("");
      await refresh();
      void loadStats();
    } catch (e) {
      toast(e instanceof Error ? e.message : "ایجاد نشد", "error");
    } finally {
      setBusy(false);
    }
  };

  /* ── تیک زدن سریع ── */
  const toggleDone = async (t: Task) => {
    const boardId = t.board_id || currentBoardId;
    if (!boardId) return;
    const next = t.status === "done" ? "todo" : "done";
    try {
      await api.patchTask(boardId, t.id, { status: next });
      await refresh();
      void loadStats();
    } catch (e) {
      toast(e instanceof Error ? e.message : "به‌روزرسانی نشد", "error");
    }
  };

  /* ── حضور ── */
  const punch = async (kind: "in" | "out") => {
    try {
      const fn = kind === "in" ? api.checkIn : api.checkOut;
      const d = await fn({ source: "live" });
      if (d.pending) toast("درخواست اصلاح ثبت شد — منتظر تأیید مدیر", "info");
      else toast(kind === "in" ? "ورود ثبت شد" : "خروج ثبت شد");
      setAttCache(await api.attendanceMe());
    } catch (e) {
      toast(e instanceof Error ? e.message : "ثبت نشد", "error");
    }
  };

  const day = attCache?.day;
  const canIn = !!attCache && !day?.check_in_at;
  const canOut =
    !!attCache &&
    ((!!day?.check_in_at && !day.check_out_at) ||
      (!!attCache.open_yesterday && !!attCache.can_close_yesterday_live));

  let attStatus = "هنوز ورود نکرده‌اید";
  if (day?.check_in_at && !day.check_out_at) attStatus = `ورود ${faClock(day.check_in_at)}`;
  else if (day?.check_in_at && day.check_out_at)
    attStatus = `خروج ${faClock(day.check_out_at)} · خالص ${faNum(day.net_label || "")}`;
  else if (attCache?.on_remote) attStatus = "امروز دورکاری تأییدشده";
  else if (attCache?.on_leave) attStatus = "امروز در مرخصی تأییدشده";
  else if (attCache?.off_day) attStatus = `امروز تعطیل است (${attCache.off_reason || "آخر هفته"})`;

  const pct = stats?.pct || 0;

  return (
    <section className="view home-view">
      <div className="home-col">
        <header className="home-head">
          <h1 className="home-title">
            {greeting()}
            {me?.name ? `، ${me.name}` : ""}
          </h1>
          <p className="home-date">
            {new Date().toLocaleDateString("fa-IR", { dateStyle: "full" })}
          </p>
        </header>

        <div className={`quickbox ${text.trim() ? "filled" : ""}`}>
          <input
            className="quickbox-input"
            placeholder="کار جدید بنویس… مثلاً: پیگیری فاکتور، فردا، فوری"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && void submit()}
            aria-label="افزودن سریع کار"
          />
          {hasHints && (
            <div className="quickbox-hints">
              {parsed.priority === "high" && (
                <span className="chip chip-high">
                  <Icon name="zap" size={12} />
                  {PRIORITY_FA.high}
                </span>
              )}
              {parsed.priority === "low" && (
                <span className="chip chip-low">{PRIORITY_FA.low}</span>
              )}
              {parsed.due_at && (
                <span className="chip">
                  <Icon name="calendar" size={12} />
                  {faDateShort(parsed.due_at)}
                </span>
              )}
            </div>
          )}
          <button
            className="quickbox-send"
            onClick={() => void submit()}
            disabled={!text.trim() || busy}
            aria-label="ایجاد کار"
            title="ایجاد کار"
          >
            <Icon name="arrow-left" size={17} />
          </button>
        </div>

        <div className="home-pills">
          {PILLS.map((p) => (
            <button key={p.id} className="home-pill" onClick={() => setView(p.id)}>
              <Icon name={p.icon} size={15} />
              {p.label}
            </button>
          ))}
        </div>

        {attCache && (
          <div className="home-att">
            <span className="home-att-ico">
              <Icon name="attendance" size={17} />
            </span>
            <span className="home-att-status">
              {attStatus}
              {attCache.open_yesterday && (
                <em className="att-warn">
                  {" "}
                  — دیروز خروج ثبت نشده
                  {attCache.can_close_yesterday_live ? " (تا ظهر زنده ببندید)" : ""}
                </em>
              )}
            </span>
            <span className="home-att-actions">
              <button
                className="btn btn-primary btn-sm"
                disabled={!canIn}
                onClick={() => punch("in")}
              >
                ورود
              </button>
              <button
                className="btn btn-outline btn-sm"
                disabled={!canOut}
                onClick={() => punch("out")}
              >
                خروج
              </button>
              <button className="btn btn-ghost btn-sm" onClick={() => setView("attendance")}>
                جزئیات
              </button>
            </span>
          </div>
        )}

        <div className="home-today">
          <div className="home-sec-head">
            <h2>کارهای امروز</h2>
            {stats && stats.today_total > 0 && (
              <span className="home-sec-count">
                {faNum(stats.today_done)} از {faNum(stats.today_total)}
              </span>
            )}
            <button className="home-sec-link" onClick={() => setView("today")}>
              همه
              <Icon name="chevron-left" size={14} />
            </button>
          </div>

          {stats && stats.today_total > 0 && (
            <div className="home-progress" role="img" aria-label={`پیشرفت ${faNum(pct)} درصد`}>
              <span className="home-progress-fill" style={{ width: `${pct}%` }} />
            </div>
          )}

          {tasks.length === 0 ? (
            <div className="home-empty">
              <Icon name="check-circle" size={26} />
              <p>برای امروز کاری نداری — از بالای صفحه کار جدید بساز یا از دستیار کمک بگیر.</p>
            </div>
          ) : (
            <div className="home-rows">
              {tasks.slice(0, 7).map((t) => (
                <div key={t.id} className={`hrow ${t.status === "done" ? "done" : ""}`}>
                  <button
                    className={`hrow-check ${t.status === "done" ? "on" : ""}`}
                    onClick={() => void toggleDone(t)}
                    aria-label={t.status === "done" ? "برگرداندن" : "انجام شد"}
                    title={t.status === "done" ? "برگرداندن" : "انجام شد"}
                  >
                    <Icon name="check" size={13} />
                  </button>
                  <button
                    className="hrow-title"
                    onClick={() => openTask(t.id, t.board_id || null)}
                  >
                    {t.title}
                  </button>
                  <span className={`hrow-prio prio-${t.priority}`} title={PRIORITY_FA[t.priority]} />
                  {t.due_at && (
                    <span className="hrow-due">
                      <Icon name="calendar" size={12} />
                      {faDateShort(t.due_at)}
                    </span>
                  )}
                </div>
              ))}
              {tasks.length > 7 && (
                <button className="home-more" onClick={() => setView("today")}>
                  {faNum(tasks.length - 7)} کار دیگر…
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
