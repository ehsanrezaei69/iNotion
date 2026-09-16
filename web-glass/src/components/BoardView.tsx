/** نمای برد: خوشامد، آمار، نوار حضور و کانبان درگ‌اند‌دراپ */
import { useEffect, useMemo, useState } from "react";
import {
  DndContext, MouseSensor, TouchSensor, useDroppable, useSensor, useSensors,
  type DragEndEvent, DragOverlay, type DragStartEvent,
} from "@dnd-kit/core";
import { SortableContext, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { api } from "../api";
import { useApp } from "../store";
import { KanbanCard } from "./KanbanCard";
import { Icon } from "./Icon";
import { faClock, faNum, greeting } from "../utils/fa";
import type { Task, TaskStatus } from "../types";

const COLS: { id: TaskStatus; title: string; dot: string }[] = [
  { id: "todo", title: "باید انجام شود", dot: "var(--status-todo)" },
  { id: "doing", title: "در حال انجام", dot: "var(--status-doing)" },
  { id: "done", title: "انجام شده", dot: "var(--status-done)" },
];

function KanbanColumn({
  id, title, dot, items, mobileTab, onOpen,
}: {
  id: TaskStatus;
  title: string;
  dot: string;
  items: Task[];
  mobileTab: TaskStatus;
  onOpen: (t: Task) => void;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: `col-${id}` });
  return (
    <div className={`kcol glass ${mobileTab === id ? "mob-active" : ""} ${isOver ? "over" : ""}`}>
      <div className="kcol-head">
        <span className="kcol-title">
          <i className="kcol-dot" style={{ background: dot, color: dot }} />
          {title}
        </span>
        <span className="kcol-count">{faNum(items.length)}</span>
      </div>
      <SortableContext items={items.map((t) => t.id)} strategy={verticalListSortingStrategy}>
        <div ref={setNodeRef} className="kcol-cards" data-status={id}>
          {items.map((t) => (
            <KanbanCard key={t.id} task={t} onOpen={() => onOpen(t)} />
          ))}
          {items.length === 0 && <div className="kcol-empty">تسکی اینجا نیست</div>}
        </div>
      </SortableContext>
    </div>
  );
}

export function BoardView() {
  const {
    tasks, setTasks, currentBoardId, filters, toast, openTask, stats, me,
    attCache, setAttCache, setView,
  } = useApp();
  const [mobileTab, setMobileTab] = useState<TaskStatus>("todo");
  const [activeId, setActiveId] = useState<number | null>(null);

  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 8 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 420, tolerance: 14 } }),
  );

  useEffect(() => {
    document.body.classList.toggle("is-dnd", activeId != null);
    return () => document.body.classList.remove("is-dnd");
  }, [activeId]);

  const cols = useMemo(() => {
    const map: Record<TaskStatus, Task[]> = { todo: [], doing: [], done: [] };
    tasks.forEach((t) => {
      if (!t.parent_id && map[t.status]) map[t.status].push(t);
    });
    (Object.keys(map) as TaskStatus[]).forEach((k) =>
      map[k].sort((a, b) => a.position - b.position),
    );
    return map;
  }, [tasks]);

  const hasFilters = Object.values(filters).some((v) => v !== "");
  const activeTask = activeId != null ? tasks.find((t) => t.id === activeId) : null;

  const onDragStart = (e: DragStartEvent) => setActiveId(Number(e.active.id));
  const onDragCancel = () => setActiveId(null);

  const onDragEnd = async (e: DragEndEvent) => {
    setActiveId(null);
    const { active, over } = e;
    if (!over || !currentBoardId) return;
    if (hasFilters) {
      toast("برای ذخیره ترتیب، فیلترها را پاک کنید", "info");
      return;
    }
    const taskId = Number(active.id);
    const task = tasks.find((t) => t.id === taskId);
    if (!task) return;

    // مقصد: ستون یا کارت دیگر
    let targetStatus: TaskStatus;
    let overTaskId: number | null = null;
    const overId = String(over.id);
    if (overId.startsWith("col-")) {
      targetStatus = overId.slice(4) as TaskStatus;
    } else {
      overTaskId = Number(overId);
      const overTask = tasks.find((t) => t.id === overTaskId);
      if (!overTask) return;
      targetStatus = overTask.status;
    }

    // ساخت آرایه‌های جدید
    const next: Record<TaskStatus, Task[]> = {
      todo: [...cols.todo],
      doing: [...cols.doing],
      done: [...cols.done],
    };
    const fromIdx = next[task.status].findIndex((t) => t.id === taskId);
    if (fromIdx < 0) return;
    const [moved] = next[task.status].splice(fromIdx, 1);
    const movedTask = { ...moved, status: targetStatus };
    let insertAt = next[targetStatus].length;
    if (overTaskId != null) {
      const oi = next[targetStatus].findIndex((t) => t.id === overTaskId);
      if (oi >= 0) insertAt = oi;
    }
    next[targetStatus].splice(insertAt, 0, movedTask);

    if (task.status === targetStatus && overTaskId === taskId) return;

    // به‌روزرسانی خوش‌بینانه
    const merged = [...next.todo, ...next.doing, ...next.done].map((t, i) => ({
      ...t,
      position: i,
    }));
    const others = tasks.filter((t) => t.parent_id);
    setTasks([...merged, ...others]);

    try {
      await api.saveLayout(currentBoardId, {
        todo: next.todo.map((t) => t.id),
        doing: next.doing.map((t) => t.id),
        done: next.done.map((t) => t.id),
      });
    } catch {
      toast("خطا در ذخیره ترتیب", "error");
    }
  };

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
  const R = 26;
  const CIRC = 2 * Math.PI * R;

  return (
    <section className="view board-view">
      <div className="hero">
        <div className="hero-text">
          <h1 className="hero-title">
            {greeting()}
            {me?.name ? (
              <>
                ، <span className="hero-name">{me.name}</span>
              </>
            ) : (
              ""
            )}
          </h1>
          <p className="hero-date">
            {new Date().toLocaleDateString("fa-IR", { dateStyle: "full" })}
          </p>
        </div>
        {stats && (
          <div className="hero-stats glass">
            <div className="stat-ring" role="img" aria-label={`پیشرفت ${faNum(pct)} درصد`}>
              <svg viewBox="0 0 64 64" width="66" height="66">
                <defs>
                  <linearGradient id="ringGrad" x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0" stopColor="#7db4ff" />
                    <stop offset="1" stopColor="#1d4ed8" />
                  </linearGradient>
                </defs>
                <circle cx="32" cy="32" r={R} className="ring-bg" />
                <circle
                  cx="32"
                  cy="32"
                  r={R}
                  className="ring-fill"
                  strokeDasharray={CIRC}
                  strokeDashoffset={CIRC - (CIRC * pct) / 100}
                />
              </svg>
              <span className="ring-label">{faNum(pct)}٪</span>
            </div>
            <div className="stat-cells">
              <div className="stat-cell">
                <b>
                  {faNum(stats.today_done)}
                  <small>/{faNum(stats.today_total)}</small>
                </b>
                <span>امروز</span>
              </div>
              <div className="stat-sep" />
              <div className="stat-cell">
                <b>
                  {faNum(stats.total_done)}
                  <small>/{faNum(stats.total)}</small>
                </b>
                <span>کل انجام‌شده</span>
              </div>
            </div>
          </div>
        )}
      </div>

      {attCache && (
        <div className="att-bar glass">
          <span className="att-bar-ico">
            <Icon name="attendance" size={18} />
          </span>
          <div className="att-bar-meta">
            <strong>حضور امروز</strong>
            <span>{attStatus}</span>
            {attCache.open_yesterday && (
              <em className="att-warn">
                دیروز خروج ثبت نشده
                {attCache.can_close_yesterday_live
                  ? " — تا ظهر می‌توانید زنده ببندید"
                  : " — ثبت دستی بزنید"}
              </em>
            )}
          </div>
          <div className="att-bar-actions">
            <button className="btn btn-primary btn-sm" disabled={!canIn} onClick={() => punch("in")}>
              ورود
            </button>
            <button className="btn btn-glass btn-sm" disabled={!canOut} onClick={() => punch("out")}>
              خروج
            </button>
            <button className="btn btn-ghost btn-sm" onClick={() => setView("attendance")}>
              جزئیات
            </button>
          </div>
        </div>
      )}

      <div className="kanban-tabs mobile-only" role="tablist">
        {COLS.map((c) => (
          <button
            key={c.id}
            role="tab"
            aria-selected={mobileTab === c.id}
            className={`ktab ${mobileTab === c.id ? "active" : ""}`}
            onClick={() => setMobileTab(c.id)}
          >
            {c.title}
            <span className="ktab-count">{faNum(cols[c.id].length)}</span>
          </button>
        ))}
      </div>

      <DndContext
        sensors={sensors}
        onDragStart={onDragStart}
        onDragEnd={onDragEnd}
        onDragCancel={onDragCancel}
        autoScroll={{ threshold: { x: 0.1, y: 0.12 }, acceleration: 10 }}
      >
        <div className="kanban">
          {COLS.map((c) => (
            <KanbanColumn
              key={c.id}
              id={c.id}
              title={c.title}
              dot={c.dot}
              items={cols[c.id]}
              mobileTab={mobileTab}
              onOpen={(t) => openTask(t.id, t.board_id || currentBoardId)}
            />
          ))}
        </div>
        <DragOverlay>
          {activeTask ? (
            <div className={`kcard prio-${activeTask.priority} drag-overlay`}>
              <span className="kcard-accent" />
              <div className="kcard-title">{activeTask.title}</div>
            </div>
          ) : null}
        </DragOverlay>
      </DndContext>
    </section>
  );
}
