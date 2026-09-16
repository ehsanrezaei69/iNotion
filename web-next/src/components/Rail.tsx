/** ریل آیکونی مینیمال دسکتاپ — ناوبری اصلی */
import { useApp } from "../store";
import { Icon, type IconName } from "./Icon";
import type { ViewId } from "../types";

const MAIN: { id: ViewId; label: string; icon: IconName }[] = [
  { id: "home", label: "خانه", icon: "home" },
  { id: "board", label: "برد", icon: "kanban" },
  { id: "today", label: "کارها", icon: "sun" },
  { id: "calendar", label: "تقویم", icon: "calendar" },
  { id: "attendance", label: "حضور و غیاب", icon: "attendance" },
];

/* نماهای لیستی زیرمجموعه «کارها» هستند */
const TASK_VIEWS: ViewId[] = ["today", "inbox", "upcoming", "mine", "list"];

export function Rail() {
  const { view, setView } = useApp();

  const isActive = (id: ViewId) =>
    id === "today" ? TASK_VIEWS.includes(view) : view === id;

  return (
    <aside className="rail" aria-label="ناوبری اصلی">
      <nav className="rail-nav">
        {MAIN.map((n) => (
          <button
            key={n.id}
            className={`rail-item ${isActive(n.id) ? "active" : ""}`}
            onClick={() => setView(n.id)}
            title={n.label}
            aria-label={n.label}
            aria-current={isActive(n.id) ? "page" : undefined}
          >
            <Icon name={n.icon} size={20} />
            <span className="rail-tip">{n.label}</span>
          </button>
        ))}
      </nav>
      <div className="rail-foot">
        <button
          className={`rail-item ${view === "agent" ? "active" : ""}`}
          onClick={() => setView("agent")}
          title="دستیار هوشمند"
          aria-label="دستیار هوشمند"
        >
          <Icon name="sparkles" size={20} />
          <span className="rail-tip">دستیار هوشمند</span>
        </button>
      </div>
    </aside>
  );
}
