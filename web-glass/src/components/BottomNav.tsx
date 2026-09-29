/** ناوبری پایین موبایل + برگه انتخاب برد */
import { useApp } from "../store";
import { AgentMark, Icon, type IconName } from "./Icon";
import { faNum } from "../utils/fa";
import { boardDisplayName } from "./Sidebar";
import type { ViewId } from "../types";

const ITEMS: { id: ViewId | "agent"; label: string; icon: IconName }[] = [
  { id: "board", label: "برد", icon: "kanban" },
  { id: "attendance", label: "حضور", icon: "attendance" },
  { id: "today", label: "امروز", icon: "sun" },
  { id: "calendar", label: "تقویم", icon: "calendar" },
  { id: "agent", label: "دستیار", icon: "sparkles" },
];

export function BottomNav() {
  const { view, setView, setAgentOpen, agentOpen } = useApp();
  return (
    <nav className="bottom-nav" aria-label="منوی موبایل">
      {ITEMS.map((it) => {
        const active = it.id === "agent" ? agentOpen : !agentOpen && view === it.id;
        return (
          <button
            key={it.id}
            className={`bnav-item ${active ? "active" : ""}`}
            onClick={() => {
              if (it.id === "agent") {
                setAgentOpen(true);
                return;
              }
              setAgentOpen(false);
              setView(it.id as ViewId);
            }}
            aria-label={it.label}
            aria-current={active ? "page" : undefined}
            title={it.label}
          >
            {it.id === "agent" ? <AgentMark size={22} /> : <Icon name={it.icon} size={22} />}
          </button>
        );
      })}
    </nav>
  );
}

export function MobileBoardSheet() {
  const { mobileBoardsOpen, setMobileBoardsOpen, boards, currentBoardId, setBoard, setNewBoardOpen } =
    useApp();
  if (!mobileBoardsOpen) return null;
  return (
    <div className="sheet-veil" onClick={(e) => e.target === e.currentTarget && setMobileBoardsOpen(false)}>
      <div className="sheet glass-strong" role="dialog" aria-label="انتخاب برد">
        <span className="sheet-handle" />
        <div className="sheet-head">
          <h3>انتخاب برد</h3>
          <button className="icon-btn" onClick={() => setMobileBoardsOpen(false)} aria-label="بستن">
            <Icon name="x" size={16} />
          </button>
        </div>
        <div className="sheet-list">
          {boards.length === 0 && <p className="pane-empty">بردی وجود ندارد</p>}
          {boards.map((b) => {
            const shared = b.is_owner === 0 || b.is_owner === false;
            const active = Number(b.id) === Number(currentBoardId);
            return (
              <button
                key={b.id}
                className={`sheet-item ${active ? "active" : ""}`}
                onClick={() => {
                  setBoard(b.id);
                  setMobileBoardsOpen(false);
                }}
              >
                <span className="board-dot" />
                <span className="sheet-item-body">
                  <b>{boardDisplayName(b)}</b>
                  <small>
                    {shared ? "برد مشترک" : "برد من"}
                    {typeof b.task_count === "number" ? ` · ${faNum(b.task_count)} تسک` : ""}
                  </small>
                </span>
                {active && <Icon name="check" size={16} className="sheet-check" />}
              </button>
            );
          })}
        </div>
        <button
          className="btn btn-glass btn-full"
          onClick={() => {
            setMobileBoardsOpen(false);
            setNewBoardOpen(true);
          }}
        >
          <Icon name="plus" size={15} />
          برد جدید
        </button>
      </div>
    </div>
  );
}
