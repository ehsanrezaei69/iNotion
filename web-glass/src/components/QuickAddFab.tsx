/** دکمه شناور افزودن سریع — روی موبایل به کپسول داک‌مانند تبدیل می‌شود */
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useApp } from "../store";
import { Icon } from "./Icon";
import { faDateShort, parseNlp, PRIORITY_FA } from "../utils/fa";

export function QuickAddFab() {
  const { currentBoardId, toast, refresh, loadStats, agentOpen, view, kanbanTab, readOnly } = useApp();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (agentOpen || view !== "board" || readOnly) setOpen(false);
  }, [agentOpen, view, readOnly]);

  useEffect(() => {
    if (!open) return;
    const t = window.setTimeout(() => inputRef.current?.focus(), 320);
    return () => window.clearTimeout(t);
  }, [open]);

  /* بینندهٔ برد نمی‌تواند تسک بسازد */
  if (agentOpen || view !== "board" || readOnly) return null;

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
        status: window.matchMedia("(max-width: 899px)").matches ? kanbanTab : "doing",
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
      <div className="fab-surface">
        <button
          type="button"
          className="fab-close"
          onClick={close}
          tabIndex={open ? 0 : -1}
          aria-hidden={!open}
          aria-label="بستن افزودن سریع"
        >
          <Icon name="x" size={16} />
        </button>
        <input
          ref={inputRef}
          className="fab-input"
          placeholder="مثلاً: پیگیری فاکتور، فردا، فوری"
          value={text}
          tabIndex={open ? 0 : -1}
          aria-hidden={!open}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void submit();
            if (e.key === "Escape") close();
          }}
        />
        <button
          type="button"
          className="fab-btn"
          onClick={() => (open ? void submit() : setOpen(true))}
          disabled={open && !text.trim()}
          title={open ? "ثبت تسک" : "افزودن سریع تسک"}
          aria-label={open ? "ثبت تسک" : "افزودن سریع تسک"}
          aria-expanded={open}
        >
          <Icon name={open ? "send" : "plus"} size={open ? 18 : 22} />
        </button>
      </div>
    </div>
  );
}
