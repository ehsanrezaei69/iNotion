/** نمای برد: سوییچر برد + فیلتر + کانبان درگ‌اند‌دراپ — مینیمال */
import { useEffect, useMemo, useRef, useState } from "react";
import {
  DndContext, PointerSensor, TouchSensor, useDroppable, useSensor, useSensors,
  type DragEndEvent, DragOverlay, type DragStartEvent,
} from "@dnd-kit/core";
import { SortableContext, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { api } from "../api";
import { useApp } from "../store";
import { KanbanCard } from "./KanbanCard";
import { Icon } from "./Icon";
import { FilterBar } from "./FilterBar";
import { faNum } from "../utils/fa";
import { boardDisplayName } from "../utils/board";
import type { Task, TaskStatus } from "../types";

const COLS: { id: TaskStatus; title: string; dot: string }[] = [
  { id: "todo", title: "باید انجام شود", dot: "var(--c-todo)" },
  { id: "doing", title: "در حال انجام", dot: "var(--c-doing)" },
  { id: "done", title: "انجام شده", dot: "var(--c-done)" },
];

/* ── سوییچر برد — کشویی مینیمال با مدیریت بردها ── */
function BoardSwitcher() {
  const {
    boards, currentBoardId, setBoard, setNewBoardOpen, setShareOpen,
    refreshBoards, toast,
  } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const h = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [open]);

  const board = boards.find((b) => Number(b.id) === Number(currentBoardId));

  const deleteBoard = async () => {
    const b = boards.find((x) => Number(x.id) === Number(currentBoardId));
    if (!b) {
      toast("بردی انتخاب نشده است", "error");
      return;
    }
    if (b.is_owner === 0 || b.is_owner === false) {
      toast("فقط مالک برد می‌تواند آن را حذف کند", "error");
      return;
    }
    const n = typeof b.task_count === "number" ? b.task_count : null;
    const warn =
      n != null
        ? `برد «${b.title}» با ${faNum(n)} تسک برای همیشه حذف می‌شود. مطمئنید؟`
        : `برد «${b.title}» و همه تسک‌هایش حذف می‌شوند. مطمئنید؟`;
    if (!window.confirm(warn)) return;
    try {
      await api.deleteBoard(b.id);
      toast("برد حذف شد");
      setOpen(false);
      await refreshBoards();
    } catch (e) {
      toast(e instanceof Error ? e.message : "حذف برد ناموفق بود", "error");
    }
  };

  return (
    <div className="bswitch" ref={ref}>
      <button
        type="button"
        className="bswitch-btn"
        onClick={() => setOpen((v) => !v)}
        aria-label="تغییر برد"
        aria-expanded={open}
      >
        <Icon name="layers" size={16} />
        <span className="bswitch-name">{board ? boardDisplayName(board) : "انتخاب برد"}</span>
        <Icon name="chevron-down" size={14} />
      </button>
      {open && (
        <div className="menu-dd bswitch-dd">
          <div className="menu-dd-head">بردها</div>
          {boards.length === 0 && <p className="pane-empty">بردی وجود ندارد</p>}
          {boards.map((b) => {
            const shared = b.is_owner === 0 || b.is_owner === false;
            const active = Number(b.id) === Number(currentBoardId);
            return (
              <button
                key={b.id}
                className={`menu-item ${active ? "active" : ""}`}
                onClick={() => {
                  setBoard(b.id);
                  setOpen(false);
                }}
              >
                <span className="board-dot" aria-hidden="true" />
                <span className="bswitch-item-name">{boardDisplayName(b)}</span>
                {shared && <Icon name="users" size={13} className="board-shared" />}
                {typeof b.task_count === "number" && (
                  <span className="board-count">{faNum(b.task_count)}</span>
                )}
                {active && <Icon name="check" size={15} className="bswitch-check" />}
              </button>
            );
          })}
          <div className="menu-sep" />
          <button
            className="menu-item"
            onClick={() => {
              setOpen(false);
              setNewBoardOpen(true);
            }}
          >
            <Icon name="plus" size={15} />
            برد جدید
          </button>
          <button
            className="menu-item"
            onClick={() => {
              setOpen(false);
              setShareOpen(true);
            }}
          >
            <Icon name="share" size={15} />
            اشتراک برد با تیم
          </button>
          <button className="menu-item danger" onClick={() => void deleteBoard()}>
            <Icon name="trash" size={15} />
            حذف برد فعلی
          </button>
        </div>
      )}
    </div>
  );
}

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
    <div className={`kcol ${mobileTab === id ? "mob-active" : ""} ${isOver ? "over" : ""}`}>
      <div className="kcol-head">
        <span className="kcol-title">
          <i className="kcol-dot" style={{ background: dot }} />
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
  const { tasks, setTasks, currentBoardId, filters, toast, openTask, openNewTask } = useApp();
  const [mobileTab, setMobileTab] = useState<TaskStatus>("todo");
  const [activeId, setActiveId] = useState<number | null>(null);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 200, tolerance: 8 } }),
  );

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
      await api.saveLayout(
        currentBoardId,
        {
          todo: next.todo.map((t) => t.id),
          doing: next.doing.map((t) => t.id),
          done: next.done.map((t) => t.id),
        },
        tasks.filter((t) => !t.parent_id),
      );
    } catch {
      toast("خطا در ذخیره ترتیب", "error");
    }
  };

  return (
    <section className="view board-view">
      <div className="view-toolbar">
        <BoardSwitcher />
        <div className="toolbar-end">
          <button className="btn btn-primary btn-sm" onClick={openNewTask}>
            <Icon name="plus" size={15} />
            کار جدید
          </button>
        </div>
      </div>

      <FilterBar />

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

      <DndContext sensors={sensors} onDragStart={onDragStart} onDragEnd={onDragEnd}>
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
