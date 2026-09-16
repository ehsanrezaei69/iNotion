/** نوار بالای مینیمال — لوگو راست، اقدامات چپ */
import { useEffect, useRef, useState } from "react";
import { useApp } from "../store";
import { Icon } from "./Icon";
import { Logo } from "./Logo";
import { faDateShort, faNum, PRIORITY_FA } from "../utils/fa";

export function TopBar() {
  const {
    inbox, openTask, setPaletteOpen, toggleTheme, theme,
    toggleDensity, density, setSettingsOpen, me,
  } = useApp();
  const [ddOpen, setDdOpen] = useState(false);
  const [userOpen, setUserOpen] = useState(false);
  const ddRef = useRef<HTMLDivElement>(null);
  const userRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!ddOpen && !userOpen) return;
    const h = (e: MouseEvent) => {
      if (ddRef.current && !ddRef.current.contains(e.target as Node)) setDdOpen(false);
      if (userRef.current && !userRef.current.contains(e.target as Node)) setUserOpen(false);
    };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [ddOpen, userOpen]);

  const total = inbox?.total || 0;

  return (
    <header className="topbar" id="app-header">
      <div className="topbar-start">
        <Logo size={26} />
        <span className="topbar-sep" aria-hidden="true" />
        <span className="topbar-name">آینوشن</span>
      </div>

      <div className="topbar-actions">
        <button
          className="icon-btn"
          onClick={() => setPaletteOpen(true)}
          title="جستجو و دستور (⌘K)"
          aria-label="جستجو"
        >
          <Icon name="search" size={18} />
        </button>

        <div className="inbox-wrap" ref={ddRef}>
          <button
            className="icon-btn"
            onClick={() => setDdOpen((v) => !v)}
            title="اعلان‌ها"
            aria-label="اعلان‌ها"
          >
            <Icon name="bell" size={18} />
            {total > 0 && <span className="inbox-badge">{faNum(total > 9 ? "۹+" : total)}</span>}
          </button>
          {ddOpen && (
            <div className="inbox-dd menu-dd">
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
          )}
        </div>

        <button
          className="icon-btn"
          onClick={toggleTheme}
          title={theme === "dark" ? "حالت روشن" : "حالت تاریک"}
          aria-label="تغییر تم"
        >
          <Icon name={theme === "dark" ? "sun" : "moon"} size={18} />
        </button>

        {me?.logged_in && (
          <div className="user-wrap" ref={userRef}>
            <button
              className="avatar avatar-btn"
              onClick={() => setUserOpen((v) => !v)}
              title={me.name || me.phone || me.email}
              aria-label="منوی کاربر"
            >
              {(me.name || me.phone || me.email || "؟").trim().charAt(0)}
            </button>
            {userOpen && (
              <div className="menu-dd user-dd">
                <div className="menu-user">
                  <b>{me.name || "کاربر"}</b>
                  <small dir="ltr">{faNum(me.phone || me.email || "")}</small>
                </div>
                <button
                  className="menu-item"
                  onClick={() => {
                    setUserOpen(false);
                    setSettingsOpen(true);
                  }}
                >
                  <Icon name="settings" size={16} />
                  تنظیمات
                </button>
                <button
                  className="menu-item"
                  onClick={() => {
                    setUserOpen(false);
                    toggleDensity();
                  }}
                >
                  <Icon name="rows" size={16} />
                  تراکم: {density === "compact" ? "فشرده" : "راحت"}
                </button>
                <div className="menu-sep" />
                <a href="/api/auth/logout" className="menu-item danger">
                  <Icon name="logout" size={16} />
                  خروج از حساب
                </a>
              </div>
            )}
          </div>
        )}
      </div>
    </header>
  );
}
