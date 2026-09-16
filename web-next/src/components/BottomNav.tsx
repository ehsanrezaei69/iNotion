/** ناوبری پایین موبایل — مینیمال */
import { useApp } from "../store";
import { Icon, type IconName } from "./Icon";
import type { ViewId } from "../types";

const ITEMS: { id: ViewId; label: string; icon: IconName }[] = [
  { id: "home", label: "خانه", icon: "home" },
  { id: "board", label: "برد", icon: "kanban" },
  { id: "today", label: "کارها", icon: "sun" },
  { id: "attendance", label: "حضور", icon: "attendance" },
  { id: "agent", label: "دستیار", icon: "sparkles" },
];

/* نماهای لیستی زیرمجموعه «کارها» هستند */
const TASK_VIEWS: ViewId[] = ["today", "inbox", "upcoming", "mine", "list"];

export function BottomNav() {
  const { view, setView } = useApp();
  return (
    <nav className="bottom-nav" aria-label="منوی موبایل">
      {ITEMS.map((it) => {
        const active = it.id === "today" ? TASK_VIEWS.includes(view) : view === it.id;
        return (
          <button
            key={it.id}
            className={`bnav-item ${active ? "active" : ""}`}
            onClick={() => setView(it.id)}
            aria-current={active ? "page" : undefined}
          >
            <Icon name={it.icon} size={20} />
            <span>{it.label}</span>
          </button>
        );
      })}
    </nav>
  );
}
