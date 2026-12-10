/** نوار کناری اصلی — شیشه‌ای، شناور، راست‌چین */
import { useApp } from "../store";
import { AgentMark, Icon, type IconName } from "./Icon";
import { Logo } from "./Logo";
import { faNum } from "../utils/fa";
import type { ViewId } from "../types";

const NAV: { id: ViewId; label: string; icon: IconName }[] = [
  { id: "board", label: "برد", icon: "kanban" },
  { id: "attendance", label: "حضور و غیاب", icon: "attendance" },
  { id: "inbox", label: "ورودی", icon: "inbox" },
  { id: "today", label: "امروز", icon: "sun" },
  { id: "upcoming", label: "آینده", icon: "upcoming" },
  { id: "list", label: "لیست", icon: "list" },
  { id: "calendar", label: "تقویم", icon: "calendar" },
  { id: "mine", label: "وظایف سپرده شده", icon: "user" },
];

export function boardDisplayName(b: {
  title: string;
  is_owner?: number | boolean;
  owner_name?: string | null;
  owner_email?: string | null;
}): string {
  const ownerLabel = (b.owner_name || b.owner_email || "").trim();
  const shared = b.is_owner === 0 || b.is_owner === false;
  if (ownerLabel) return shared ? `${b.title} · ${ownerLabel}` : b.title;
  return b.title;
}

export function Sidebar() {
  const {
    view, setView, boards, currentBoardId, setBoard, setPaletteOpen,
    setNewBoardOpen, setShareOpen, toggleTheme, toggleDensity, theme,
    setAgentOpen, setSettingsOpen, me, toast, refreshBoards, readOnly,
  } = useApp();

  const ownedCount = boards.filter((b) => !(b.is_owner === 0 || b.is_owner === false)).length;
  const lastBoard = ownedCount <= 1;

  const deleteBoard = async () => {
    if (lastBoard) return;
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
    const { api } = await import("../api");
    try {
      await api.deleteBoard(b.id);
      toast("برد حذف شد");
      await refreshBoards();
    } catch (e) {
      toast(e instanceof Error ? e.message : "حذف برد ناموفق بود", "error");
    }
  };

  return (
    <aside className="sidebar glass" aria-label="ناوبری اصلی">
      <div className="side-brand">
        <Logo size={38} glow className="side-logo" />
        <span className="side-name">
          آینوشن
          <small>فضای کاری هوشمند</small>
        </span>
      </div>

      <button type="button" className="side-search" onClick={() => setPaletteOpen(true)}>
        <Icon name="search" size={16} />
        <span className="side-search-label">جستجو و دستور…</span>
        <kbd className="kbd">⌘K</kbd>
      </button>

      <nav className="side-nav" aria-label="بخش‌ها">
        {NAV.map((n) => (
          <button
            key={n.id}
            className={`nav-item ${view === n.id ? "active" : ""}`}
            onClick={() => setView(n.id)}
          >
            <Icon name={n.icon} size={18} />
            <span>{n.label}</span>
          </button>
        ))}
      </nav>

      <div className="side-boards">
        <div className="side-section-head">
          <span>بردها</span>
          <button
            className="icon-btn sm"
            onClick={() => setNewBoardOpen(true)}
            title="برد جدید"
            aria-label="برد جدید"
          >
            <Icon name="plus" size={15} />
          </button>
        </div>
        <div className="side-board-list">
          {boards.map((b) => {
            const shared = b.is_owner === 0 || b.is_owner === false;
            const active = Number(b.id) === Number(currentBoardId);
            return (
              <button
                key={b.id}
                className={`board-item ${active ? "active" : ""}`}
                onClick={() => setBoard(b.id)}
                title={shared ? "برد مشترک" : "برد من"}
              >
                <span className="board-dot" aria-hidden="true" />
                <span className="board-name">{boardDisplayName(b)}</span>
                {shared && <Icon name="users" size={13} className="board-shared" />}
                {typeof b.task_count === "number" && (
                  <span className="board-count">{faNum(b.task_count)}</span>
                )}
              </button>
            );
          })}
        </div>
        <div className="side-board-actions">
          {!readOnly && (
            <button className="mini-btn" onClick={() => setShareOpen(true)} title="اشتراک برد با تیم">
              <Icon name="share" size={14} />
              اشتراک
            </button>
          )}
          <button
            type="button"
            className="mini-btn danger"
            onClick={deleteBoard}
            disabled={lastBoard}
            title={lastBoard ? "آخرین برد را نمی‌توان حذف کرد" : "حذف برد فعلی"}
          >
            <Icon name="trash" size={14} />
            حذف برد
          </button>
        </div>
      </div>

      <div className="side-footer">
        <div className="side-tools">
          <button
            className="icon-btn"
            onClick={toggleTheme}
            title={theme === "dark" ? "حالت روشن" : "حالت تاریک"}
            aria-label="تغییر تم"
          >
            <Icon name={theme === "dark" ? "sun" : "moon"} size={17} />
          </button>
          <button className="icon-btn" onClick={toggleDensity} title="تراکم نمایش" aria-label="تراکم نمایش">
            <Icon name="rows" size={17} />
          </button>
          <button
            className="icon-btn"
            onClick={() => setAgentOpen((v) => !v)}
            title="دستیار هوشمند"
            aria-label="دستیار هوشمند"
          >
            <AgentMark size={18} />
          </button>
          <button className="icon-btn" onClick={() => setSettingsOpen(true)} title="تنظیمات" aria-label="تنظیمات">
            <Icon name="settings" size={17} />
          </button>
        </div>
        {me?.logged_in && (
          <div className="side-user">
            <span className="avatar" aria-hidden="true">
              {(me.name || me.phone || me.email || "؟").trim().charAt(0)}
            </span>
            <span className="side-user-name">{me.name || me.phone || me.email}</span>
            <a href="/api/auth/logout" className="icon-btn" title="خروج از حساب" aria-label="خروج">
              <Icon name="logout" size={16} />
            </a>
          </div>
        )}
      </div>
    </aside>
  );
}
