/** نمای برد: خوشامد، آمار، نوار حضور و کانبان درگ‌اند‌دراپ */
import { useEffect, useMemo, useState } from "react";
import {
  DndContext, MouseSensor, TouchSensor, useDroppable, useSensor, useSensors,
  type CollisionDetection, type DragEndEvent, DragOverlay, type DragStartEvent,
} from "@dnd-kit/core";
import { SortableContext, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { api } from "../api";
import { useApp } from "../store";
import { KanbanCard } from "./KanbanCard";
import { AttDateTimeModal } from "./AttendanceModals";
import { Icon } from "./Icon";
import { faClock, faNum, greeting, todayYmd } from "../utils/fa";
import { pickKanbanDropId, reorderKanbanColumns, type DropRect } from "../utils/kanbanLayout";
import { BoardListsButton } from "./BoardLists";
import type { BoardColumn, Task, TaskStatus } from "../types";

const kanbanCollision: CollisionDetection = (args) => {
  if (!args.pointerCoordinates) return [];
  const rects: DropRect[] = [];
  for (const container of args.droppableContainers) {
    const rect = args.droppableRects.get(container.id);
    if (!rect) continue;
    rects.push({
      id: container.id,
      top: rect.top,
      left: rect.left,
      right: rect.left + rect.width,
      bottom: rect.top + rect.height,
      height: rect.height,
    });
  }
  const id = pickKanbanDropId(args.pointerCoordinates, args.active.id, rects);
  return id == null ? [] : [{ id }];
};

const DOTS = ["var(--status-todo)", "var(--status-doing)", "#3b82f6", "#8b5cf6", "#14b8a6", "#f97316", "#ec4899"];

function columnDot(col: BoardColumn, index: number): string {
  if (col.color) return col.color;
  if (col.is_done) return "var(--status-done)";
  return DOTS[index % DOTS.length];
}

function KanbanColumn({
  id, title, dot, items, mobileTab, onOpen, readOnly,
}: {
  id: TaskStatus;
  title: string;
  dot: string;
  items: Task[];
  mobileTab: TaskStatus;
  onOpen: (t: Task) => void;
  readOnly: boolean;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: `col-${id}` });
  return (
    <div
      ref={setNodeRef}
      className={`kcol-slot ${mobileTab === id ? "mob-active" : ""} ${isOver ? "over" : ""}`}
    >
      <div className="kcol glass">
        <div className="kcol-head">
          <span className="kcol-title">
            <i className="kcol-dot" style={{ background: dot, color: dot }} />
            {title}
          </span>
          <span className="kcol-count">{faNum(items.length)}</span>
        </div>
        <SortableContext items={items.map((t) => t.id)} strategy={verticalListSortingStrategy}>
          <div className="kcol-cards" data-status={id}>
            {items.map((t) => (
              <KanbanCard key={t.id} task={t} onOpen={() => onOpen(t)} dragDisabled={readOnly} />
            ))}
            {items.length === 0 && <div className="kcol-empty">تسکی اینجا نیست</div>}
          </div>
        </SortableContext>
      </div>
    </div>
  );
}

export function BoardView() {
  const {
    tasks, setTasks, currentBoardId, filters, toast, openTask, stats, me,
    attCache, setAttCache, setView, kanbanTab, setKanbanTab, isAdmin, columns, refresh, readOnly,
  } = useApp();
  const mobileTab = kanbanTab;
  const setMobileTab = setKanbanTab;
  const [activeId, setActiveId] = useState<number | null>(null);
  const [manualOpen, setManualOpen] = useState<null | { kind: "in" | "out" }>(null);

  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 8 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 650, tolerance: 24 } }),
  );

  useEffect(() => {
    document.body.classList.toggle("is-dnd", activeId != null);
    return () => document.body.classList.remove("is-dnd");
  }, [activeId]);

  useEffect(() => {
    if (!columns.some((col) => col.key === mobileTab) && columns[0]) {
      setKanbanTab(columns[0].key);
    }
  }, [columns, mobileTab, setKanbanTab]);

  const cols = useMemo(() => {
    const map: Record<string, Task[]> = {};
    columns.forEach((col) => {
      map[col.key] = [];
    });
    const fallback = columns[0]?.key;
    tasks.forEach((t) => {
      if (t.parent_id) return;
      const key = map[t.status] ? t.status : fallback;
      if (key) map[key].push(t);
    });
    Object.values(map).forEach((list) => list.sort((a, b) => a.position - b.position));
    return map;
  }, [tasks, columns]);

  const hasFilters = Object.values(filters).some((v) => v !== "");
  const activeTask = activeId != null ? tasks.find((t) => t.id === activeId) : null;

  const onDragStart = (e: DragStartEvent) => setActiveId(Number(e.active.id));
  const onDragCancel = () => setActiveId(null);

  const onDragEnd = async (e: DragEndEvent) => {
    setActiveId(null);
    const { active, over } = e;
    if (!over || !currentBoardId || readOnly) return;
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

    const fromKey = cols[task.status] ? task.status : columns[0]?.key;
    if (!fromKey || !cols[targetStatus]) return;
    const next = reorderKanbanColumns(cols, taskId, fromKey, targetStatus, overTaskId);
    if (!next) return;

    const merged = columns.flatMap((col) => next[col.key] || []).map((t, i) => ({
      ...t,
      position: i,
    }));
    const others = tasks.filter((t) => t.parent_id);
    setTasks([...merged, ...others]);

    try {
      await api.saveLayout(currentBoardId, {
        columns: Object.fromEntries(columns.map((col) => [col.key, (next[col.key] || []).map((t) => t.id)])),
      });
    } catch (e) {
      /* مثلاً 403 برای بینندهٔ برد یا 400 برای ستون نامعتبر: پیام سرور + بازگرداندن چیدمان */
      toast(e instanceof Error && e.message ? e.message : "خطا در ذخیره ترتیب", "error");
      void refresh();
    }
  };

  const punch = async (kind: "in" | "out", extra: Record<string, unknown> = {}) => {
    try {
      const fn = kind === "in" ? api.checkIn : api.checkOut;
      const d = await fn({ source: extra.source === "manual" ? "manual" : "live", ...extra });
      if (d.pending) toast(d.message || "درخواست ثبت شد — منتظر تأیید مدیر", "info");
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

      {attCache && !isAdmin && !attCache.is_admin && (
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
              ورود زنده
            </button>
            <button className="btn btn-glass btn-sm" disabled={!canOut} onClick={() => punch("out")}>
              خروج زنده
            </button>
            <button className="btn btn-glass btn-sm" onClick={() => setManualOpen({ kind: "in" })}>
              ورود دستی
            </button>
            <button className="btn btn-glass btn-sm" onClick={() => setManualOpen({ kind: "out" })}>
              خروج دستی
            </button>
            <button className="btn btn-ghost btn-sm att-bar-more" onClick={() => setView("attendance")}>
              جزئیات حضور
            </button>
          </div>
        </div>
      )}

      <div className="kanban-tools">
        {readOnly ? (
          <span className="ro-badge" title="دسترسی شما به این برد فقط مشاهده است">
            <Icon name="eye" size={13} />
            فقط مشاهده
          </span>
        ) : (
          <BoardListsButton />
        )}
      </div>

      <div className={`kanban-tabs mobile-only ${columns.length > 3 ? "is-scroll" : ""}`} role="tablist">
        {columns.map((c) => (
          <button
            key={c.key}
            role="tab"
            aria-selected={mobileTab === c.key}
            className={`ktab ${mobileTab === c.key ? "active" : ""}`}
            onClick={() => setMobileTab(c.key)}
          >
            {c.title}
            <span className="ktab-count">{faNum((cols[c.key] || []).length)}</span>
          </button>
        ))}
      </div>

      <DndContext
        sensors={sensors}
        collisionDetection={kanbanCollision}
        onDragStart={onDragStart}
        onDragEnd={onDragEnd}
        onDragCancel={onDragCancel}
        autoScroll={{ threshold: { x: 0.1, y: 0.12 }, acceleration: 10 }}
      >
        <div className={`kanban ${columns.length > 4 ? "is-scroll" : ""} cols-${Math.min(columns.length, 4)}`}>
          {columns.map((c, index) => (
            <KanbanColumn
              key={c.key}
              id={c.key}
              title={c.title}
              dot={columnDot(c, index)}
              items={cols[c.key] || []}
              mobileTab={mobileTab}
              readOnly={readOnly}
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
      <AttDateTimeModal
        open={!!manualOpen}
        title={manualOpen?.kind === "out" ? "خروج دستی" : "ورود دستی"}
        workDate={attCache?.today || todayYmd()}
        hour={manualOpen?.kind === "out" ? 17 : 8}
        minute={manualOpen?.kind === "out" ? 0 : 30}
        onClose={() => setManualOpen(null)}
        onSubmit={(r) => {
          if (!manualOpen) return;
          void punch(manualOpen.kind, { source: "manual", at: r.at, work_date: r.ymd, reason: r.reason });
        }}
      />
    </section>
  );
}
