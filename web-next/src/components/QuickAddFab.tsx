/** دکمه شناور افزودن سریع با درک زبان فارسی (فردا، مهم…) */
import { useState } from "react";
import { api } from "../api";
import { useApp } from "../store";
import { Icon } from "./Icon";
import { faDateShort, parseNlp, PRIORITY_FA } from "../utils/fa";

export function QuickAddFab() {
  const { currentBoardId, toast, refresh, loadStats } = useApp();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");

  const parsed = text.trim() ? parseNlp(text) : null;
  const hasHints = parsed && (parsed.due_at || parsed.priority !== "medium");

  const close = () => {
    setOpen(false);
    setText("");
  };

  const submit = async () => {
    const raw = text.trim();
    if (!raw || !currentBoardId) return;
    const p = parseNlp(raw);
    try {
      await api.createTask(currentBoardId, {
        title: p.title,
        priority: p.priority,
        due_at: p.due_at,
        status: "todo",
      });
      toast(`تسک «${raw.slice(0, 40)}» اضافه شد`);
      close();
      await refresh();
      void loadStats();
    } catch (e) {
      toast(e instanceof Error ? e.message : "ایجاد نشد", "error");
    }
  };

  return (
    <div className={`fab ${open ? "open" : ""}`}>
      {open && (
        <div className="fab-sheet glass-strong">
          <div className="fab-row">
            <input
              className="fab-input"
              placeholder="مثلاً: پیگیری فاکتور، فردا، فوری"
              value={text}
              autoFocus
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void submit();
                if (e.key === "Escape") close();
              }}
            />
            <button className="btn btn-primary btn-sm" onClick={submit} disabled={!text.trim()}>
              <Icon name="plus" size={15} />
            </button>
          </div>
          {hasHints && (
            <div className="fab-hints">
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
        </div>
      )}
      <button
        className="fab-btn"
        onClick={() => (open ? close() : setOpen(true))}
        title="افزودن سریع تسک"
        aria-label="افزودن سریع تسک"
      >
        <Icon name={open ? "x" : "plus"} size={22} />
      </button>
    </div>
  );
}
