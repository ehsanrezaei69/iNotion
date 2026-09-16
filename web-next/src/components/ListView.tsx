/** نمای لیستی تسک‌ها با زیرتب‌های مینیمال (امروز، ورودی، آینده، من، همه) */
import { useApp } from "../store";
import { Icon, type IconName } from "./Icon";
import { FilterBar } from "./FilterBar";
import { dueClass, faDateShort, faNum, PRIORITY_FA, RECURRENCE_FA, STATUS_FA } from "../utils/fa";
import type { ViewId } from "../types";

const TABS: { id: ViewId; label: string; icon: IconName }[] = [
  { id: "today", label: "امروز", icon: "sun" },
  { id: "inbox", label: "ورودی", icon: "inbox" },
  { id: "upcoming", label: "آینده", icon: "upcoming" },
  { id: "mine", label: "وظایف من", icon: "user" },
  { id: "list", label: "همه", icon: "list" },
];

export function ListView({ view }: { view: ViewId }) {
  const { tasks, openTask, setView } = useApp();

  return (
    <section className="view list-view">
      <div className="sub-tabs" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={view === t.id}
            className={`sub-tab ${view === t.id ? "active" : ""}`}
            onClick={() => setView(t.id)}
          >
            <Icon name={t.icon} size={15} />
            {t.label}
          </button>
        ))}
        <span className="sub-tabs-count">{faNum(tasks.length)} کار</span>
      </div>

      {view === "list" && <FilterBar />}

      {tasks.length === 0 ? (
        <div className="empty">
          <Icon name="check-circle" size={34} />
          <p>هیچ کاری اینجا نیست</p>
        </div>
      ) : (
        <div className="task-rows">
          {tasks.map((t) => {
            const dc = dueClass(t.due_at);
            return (
              <button
                key={t.id}
                className="task-row"
                onClick={() => openTask(t.id, t.board_id || null)}
              >
                <span className={`row-status status-${t.status}`} title={STATUS_FA[t.status]}>
                  {t.status === "done" ? (
                    <Icon name="check-circle" size={18} />
                  ) : t.status === "doing" ? (
                    <Icon name="timer" size={18} />
                  ) : (
                    <Icon name="check-circle" size={18} className="row-todo-ico" />
                  )}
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
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
