/** سربرگ شناور + زنگ اعلان‌ها */
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useApp } from "../store";
import { Icon } from "./Icon";
import { Logo } from "./Logo";
import { faDateShort, faNum, PRIORITY_FA } from "../utils/fa";
import { boardDisplayName } from "./Sidebar";
import type { ViewId } from "../types";

export const VIEW_TITLES: Record<ViewId, string> = {
  board: "برد",
  attendance: "حضور و غیاب",
  inbox: "ورودی",
  today: "امروز",
  upcoming: "آینده",
  list: "لیست",
  calendar: "تقویم",
  mine: "وظایف سپرده شده",
};

export function Header() {
  const {
    view, inbox, openTask, openNewTask, setMobileBoardsOpen, boards,
    currentBoardId, setSettingsOpen, setPaletteOpen, readOnly,
  } = useApp();
  const [ddOpen, setDdOpen] = useState(false);
  const [ddPos, setDdPos] = useState({ top: 64, left: 12 });
  const wrapRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const bellRef = useRef<HTMLButtonElement>(null);

  const toggleInbox = () => {
    if (ddOpen) {
      setDdOpen(false);
      return;
    }
    const r = bellRef.current?.getBoundingClientRect();
    if (r) {
      const width = Math.min(310, window.innerWidth - 24);
      let left = r.left;
      if (left + width > window.innerWidth - 12) left = Math.max(12, window.innerWidth - 12 - width);
      if (left < 12) left = 12;
      setDdPos({ top: r.bottom + 10, left });
    }
    setDdOpen(true);
  };

  useEffect(() => {
    if (!ddOpen) return;
    const h = (e: MouseEvent) => {
      const t = e.target as Node;
      if (wrapRef.current?.contains(t) || panelRef.current?.contains(t)) return;
      setDdOpen(false);
    };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [ddOpen]);

  const total = inbox?.total || 0;
  const board = boards.find((b) => Number(b.id) === Number(currentBoardId));

  return (
    <header className="app-header glass" id="app-header">
      <div className="header-start">
        <span className="header-mark mobile-only">
          <Logo size={28} glow />
        </span>
        <button
          type="button"
          className="mobile-board-btn"
          onClick={() => setMobileBoardsOpen(true)}
          aria-label="تغییر برد"
        >
          <Icon name="layers" size={16} />
          <span>{board ? boardDisplayName(board) : "انتخاب برد"}</span>
          <Icon name="chevron-down" size={14} />
        </button>
        <h2 className="header-title desktop-only">{VIEW_TITLES[view]}</h2>
      </div>

      <div className="header-actions">
        <button
          className="header-search desktop-only"
          onClick={() => setPaletteOpen(true)}
          aria-label="جستجو"
        >
          <Icon name="search" size={15} />
          <span>جستجو…</span>
          <kbd className="kbd">⌘K</kbd>
        </button>

        <div className="inbox-wrap" ref={wrapRef}>
          <button
            ref={bellRef}
            className="icon-btn"
            onClick={toggleInbox}
            title="اعلان‌ها"
            aria-label="اعلان‌ها"
          >
            <Icon name="bell" size={18} />
            {total > 0 && <span className="inbox-badge">{faNum(total > 9 ? "۹+" : total)}</span>}
          </button>
          {ddOpen && createPortal(
            <>
            <button
              type="button"
              className="inbox-dd-veil"
              aria-label="بستن اعلان‌ها"
              onClick={() => setDdOpen(false)}
            />
            <div
              className="inbox-dd glass-strong"
              role="dialog"
              aria-label="اعلان‌ها"
              ref={panelRef}
              style={{ top: ddPos.top, left: ddPos.left }}
            >
              <div className="inbox-dd-head">مرور امروز</div>
              {!total && (
                <div className="inbox-empty">
                  <Icon name="check-circle" size={22} />
                  همه چیز مرتب است
                </div>
              )}
              {!!inbox?.overdue?.length && (
                <>
                  <div className="inbox-sec">عقب‌افتاده</div>
                  {inbox.overdue.slice(0, 5).map((t) => (
                    <button
                      key={`o${t.id}`}
                      className="inbox-item"
                      onClick={() => {
                        setDdOpen(false);
                        openTask(t.id, t.board_id || null);
                      }}
                    >
                      <span className="inbox-dot overdue" />
                      <span className="inbox-item-body">
                        <span className="inbox-item-title">{t.title}</span>
                        <span className="inbox-item-meta">{faDateShort(t.due_at)}</span>
                      </span>
                    </button>
                  ))}
                </>
              )}
              {!!inbox?.due_today?.length && (
                <>
                  <div className="inbox-sec">امروز</div>
                  {inbox.due_today.slice(0, 5).map((t) => (
                    <button
                      key={`t${t.id}`}
                      className="inbox-item"
                      onClick={() => {
                        setDdOpen(false);
                        openTask(t.id, t.board_id || null);
                      }}
                    >
                      <span className="inbox-dot today" />
                      <span className="inbox-item-body">
                        <span className="inbox-item-title">{t.title}</span>
                        <span className="inbox-item-meta">{PRIORITY_FA[t.priority]}</span>
                      </span>
                    </button>
                  ))}
                </>
              )}
            </div>
            </>,
            document.body,
          )}
        </div>

        <button
          className="btn btn-primary btn-add"
          onClick={openNewTask}
          disabled={readOnly}
          title={readOnly ? "دسترسی شما به این برد فقط مشاهده است" : undefined}
        >
          <Icon name="plus" size={16} />
          <span className="desktop-only">تسک جدید</span>
        </button>
        <button
          className="icon-btn mobile-only"
          onClick={() => setSettingsOpen(true)}
          title="تنظیمات"
          aria-label="تنظیمات"
        >
          <Icon name="settings" size={18} />
        </button>
      </div>
    </header>
  );
}
