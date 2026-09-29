/** پالت دستورات — ⌘K */
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { useApp } from "../store";
import { AgentMark, Icon, type IconName } from "./Icon";
import { faNum } from "../utils/fa";

interface Cmd {
  icon: IconName;
  label: string;
  shortcut?: string;
  action: () => void;
}

export function CommandPalette() {
  const {
    paletteOpen, setPaletteOpen, openNewTask, setView, toggleTheme,
    setAgentOpen, setFilters, toast,
  } = useApp();
  const [q, setQ] = useState("");
  const [idx, setIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const commands: Cmd[] = useMemo(
    () => [
      { icon: "plus", label: "تسک جدید", shortcut: "C", action: () => openNewTask() },
      { icon: "kanban", label: "نمای برد", shortcut: "۱", action: () => setView("board") },
      { icon: "list", label: "نمای لیست", shortcut: "۲", action: () => setView("list") },
      { icon: "calendar", label: "نمای تقویم", shortcut: "۳", action: () => setView("calendar") },
      { icon: "sun", label: "امروز", shortcut: "۴", action: () => setView("today") },
      { icon: "upcoming", label: "آینده", action: () => setView("upcoming") },
      { icon: "user", label: "وظایف سپرده شده", shortcut: "۵", action: () => setView("mine") },
      { icon: "attendance", label: "حضور و غیاب", action: () => setView("attendance") },
      { icon: "moon", label: "تغییر حالت روشن و تاریک", action: () => toggleTheme() },
      { icon: "sparkles", label: "باز و بسته کردن دستیار هوشمند", action: () => setAgentOpen((v) => !v) },
      { icon: "zap", label: "فیلتر: اولویت فوری", action: () => setFilters({ priority: "high" }) },
      {
        icon: "digest",
        label: "خلاصه روزانه با پیامک",
        action: () => {
          toast("در حال آماده‌سازی خلاصه روزانه…", "info");
          api
            .dailyDigest()
            .then((d) => toast(d.digest?.slice(0, 80) || "خلاصه آماده شد", "success", 6000))
            .catch(() => toast("ارسال خلاصه ممکن نشد", "error"));
        },
      },
    ],
    [openNewTask, setView, toggleTheme, setAgentOpen, setFilters, toast],
  );

  const items = useMemo(() => {
    const lq = q.trim();
    if (!lq) return commands;
    return commands.filter((c) => c.label.includes(lq));
  }, [commands, q]);

  useEffect(() => {
    if (paletteOpen) {
      setQ("");
      setIdx(0);
      window.setTimeout(() => inputRef.current?.focus(), 60);
    }
  }, [paletteOpen]);

  useEffect(() => setIdx(0), [q]);

  if (!paletteOpen) return null;

  const run = (i: number) => {
    const c = items[i];
    if (!c) return;
    setPaletteOpen(false);
    c.action();
  };

  return (
    <div className="palette-veil" onClick={(e) => e.target === e.currentTarget && setPaletteOpen(false)}>
      <div className="palette glass-strong" role="dialog" aria-label="پالت دستورات">
        <div className="palette-input">
          <Icon name="command" size={17} />
          <input
            ref={inputRef}
            placeholder="دستور یا بخش مورد نظر…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setPaletteOpen(false);
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setIdx((i) => Math.min(items.length - 1, i + 1));
              }
              if (e.key === "ArrowUp") {
                e.preventDefault();
                setIdx((i) => Math.max(0, i - 1));
              }
              if (e.key === "Enter") run(idx);
            }}
          />
          <kbd className="kbd">خروج</kbd>
        </div>
        <div className="palette-list">
          {items.length === 0 && <div className="palette-empty">دستوری یافت نشد</div>}
          {items.map((c, i) => (
            <button
              key={c.label}
              className={`palette-item ${i === idx ? "active" : ""}`}
              onMouseEnter={() => setIdx(i)}
              onClick={() => run(i)}
            >
              <span className="palette-ico">
                {c.icon === "sparkles" ? <AgentMark size={16} /> : <Icon name={c.icon} size={16} />}
              </span>
              <span className="palette-label">{faNum(c.label)}</span>
              {c.shortcut && <kbd className="kbd">{c.shortcut}</kbd>}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
