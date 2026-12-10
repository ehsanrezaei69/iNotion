/** نمای لیستی تسک‌ها (ورودی، امروز، آینده، لیست، وظایف من) */
import { useApp } from "../store";
import { Icon } from "./Icon";
import { TaskPersonMark } from "./KanbanCard";
import { dueClass, faDateShort, PRIORITY_FA, RECURRENCE_FA, STATUS_FA } from "../utils/fa";
import type { ViewId } from "../types";

const TITLES: Record<string, { label: string; icon: Parameters<typeof Icon>[0]["name"] }> = {
  inbox: { label: "ورودی", icon: "inbox" },
  today: { label: "امروز", icon: "sun" },
  upcoming: { label: "آینده", icon: "upcoming" },
  list: { label: "همه تسک‌ها", icon: "list" },
  mine: { label: "وظایف سپرده شده", icon: "user" },
};

export function ListView({ view }: { view: ViewId }) {
  const { tasks, openTask, columns, currentBoardId } = useApp();
  const meta = TITLES[view] || TITLES.list;

  return (
    <section className="view list-view">
      <h2 className="view-heading">
        <Icon name={meta.icon} size={22} />
        {meta.label}
        <span className="view-heading-count">{tasks.length.toLocaleString("fa-IR")}</span>
      </h2>
      {tasks.length === 0 ? (
        <div className="empty glass">
          <Icon name="check-circle" size={34} />
          <p>هیچ تسکی اینجا نیست</p>
        </div>
      ) : (
        <div className="task-rows glass">
          {tasks.map((t) => {
            const dc = dueClass(t.due_at);
            const col = columns.find((c) => c.key === t.status);
            const done = Boolean(col?.is_done || t.status === "done");
            const doing = t.status === "doing";
            const onThisBoard = t.board_id == null || Number(t.board_id) === Number(currentBoardId);
            const mark = (onThisBoard && col?.color) || t.status_color || col?.color || (done ? "#22b573" : doing ? "#e8a13c" : "#6d5ce7");
            return (
              <button
                key={t.id}
                className="task-row"
                onClick={() => openTask(t.id, t.board_id || null)}
              >
                <span
                  className="row-status"
                  title={col?.title || STATUS_FA[t.status] || t.status}
                  style={{ color: mark }}
                >
                  <Icon name={done ? "check-circle" : doing ? "timer" : "list"} size={18} />
                </span>
                <span className="row-title">
                  {t.title}
                  {t.recurrence && (
                    <span className="row-rec" title={`تکرار ${RECURRENCE_FA[t.recurrence]}`}>
                      <Icon name="repeat" size={12} />
                    </span>
                  )}
                </span>
                <span className={`prio-chip prio-chip-${t.priority} desktop-only`}>
                  <i />
                  {PRIORITY_FA[t.priority]}
                </span>
                <span className={`row-due ${dc}`}>
                  {t.due_at ? faDateShort(t.due_at) : "—"}
                </span>
                <span className="row-board desktop-only">{t.board_title || "—"}</span>
                <TaskPersonMark task={t} />
                {(t.subtask_count || 0) > 0 && (
                  <span className="row-sub" title="زیرتسک دارد">
                    <Icon name="list" size={14} />
                  </span>
                )}
                {t.reminder_at && (
                  <span className="row-bell" title="یادآور دارد">
                    <Icon name="bell" size={14} />
                  </span>
                )}
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
