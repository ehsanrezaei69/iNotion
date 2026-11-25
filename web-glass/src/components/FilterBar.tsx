/** نوار فیلتر و جستجو — جستجوی همیشه دیده + فیلترهای جمع‌شونده */
import { useEffect, useRef, useState } from "react";
import { useApp } from "../store";
import { Icon } from "./Icon";
import { JalaliDateInput } from "./JalaliDateInput";
import { faDateShort, faNum, PRIORITY_FA, STATUS_FA } from "../utils/fa";

export function FilterBar() {
  const { filters, setFilters, clearFilters, tags, columns } = useApp();
  const [open, setOpen] = useState(false);
  const [box, setBox] = useState(false);
  const [q, setQ] = useState(filters.q);
  const timer = useRef<number | null>(null);
  const collapseTimer = useRef<number | null>(null);

  useEffect(() => () => {
    if (collapseTimer.current) window.clearTimeout(collapseTimer.current);
  }, []);

  useEffect(() => setQ(filters.q), [filters.q]);

  const extraCount = ["status", "priority", "tag", "due_after", "due_before"].filter(
    (k) => filters[k as keyof typeof filters] !== "",
  ).length;
  const activeCount = extraCount + (filters.q ? 1 : 0);

  const onQ = (v: string) => {
    setQ(v);
    if (timer.current) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setFilters({ q: v.trim() }), 400);
  };

  const chip = (label: string, key: keyof typeof filters) => (
    <button key={key} className="chip chip-active" onClick={() => setFilters({ [key]: "" })}>
      {label}
      <Icon name="x" size={12} />
    </button>
  );

  const toggle = () => {
    if (collapseTimer.current) {
      window.clearTimeout(collapseTimer.current);
      collapseTimer.current = null;
    }
    if (open) {
      setOpen(false);
      collapseTimer.current = window.setTimeout(() => setBox(false), 380);
    } else {
      setBox(true);
      setOpen(true);
    }
  };

  return (
    <div className="filter-wrap" id="filter-bar">
      <div className={`filter-bar glass ${box ? "box" : ""} ${open ? "open" : ""}`}>
        <div className="filter-main">
          <div className="filter-search">
            <Icon name="search" size={16} />
            <input
              type="search"
              enterKeyHint="search"
              placeholder="جستجو در تسک‌ها…"
              value={q}
              onChange={(e) => onQ(e.target.value)}
              aria-label="جستجو"
            />
            {q && (
              <button
                type="button"
                className="filter-search-clear"
                onClick={() => {
                  setQ("");
                  setFilters({ q: "" });
                }}
                aria-label="پاک کردن جستجو"
              >
                <Icon name="x" size={13} />
              </button>
            )}
          </div>
          <button
            type="button"
            className={`filter-more ${open ? "on" : ""} ${extraCount > 0 ? "active" : ""}`}
            onClick={toggle}
            aria-label="فیلترها"
            aria-expanded={open}
          >
            <Icon name="filter" size={16} />
            {extraCount > 0 && <span className="filter-count">{faNum(extraCount)}</span>}
          </button>
        </div>

        <div className="filter-controls" aria-hidden={!open} {...(!open ? { inert: true } : {})}>
          <label className="filter-field">
              <span>وضعیت</span>
              <select
                className="input select"
                value={filters.status}
                onChange={(e) => setFilters({ status: e.target.value })}
                aria-label="وضعیت"
              >
                <option value="">همه وضعیت‌ها</option>
                {columns.map((col) => (
                  <option key={col.key} value={col.key}>{col.title}</option>
                ))}
              </select>
            </label>
            <label className="filter-field">
              <span>اولویت</span>
              <select
                className="input select"
                value={filters.priority}
                onChange={(e) => setFilters({ priority: e.target.value })}
                aria-label="اولویت"
              >
                <option value="">همه اولویت‌ها</option>
                <option value="high">{PRIORITY_FA.high}</option>
                <option value="medium">{PRIORITY_FA.medium}</option>
                <option value="low">{PRIORITY_FA.low}</option>
              </select>
            </label>
            <label className="filter-field">
              <span>برچسب</span>
              <select
                className="input select"
                value={filters.tag}
                onChange={(e) => setFilters({ tag: e.target.value })}
                aria-label="برچسب"
              >
                <option value="">همه برچسب‌ها</option>
                {tags.filter((t) => (t.task_count ?? 1) > 0).map((t) => (
                  <option key={t.name} value={t.name}>
                    {t.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="filter-field filter-date">
              <JalaliDateInput
                label="از تاریخ"
                value={filters.due_after}
                onChange={(v) => setFilters({ due_after: v })}
                placeholder="از تاریخ"
              />
            </label>
            <label className="filter-field filter-date">
              <JalaliDateInput
                label="تا تاریخ"
                value={filters.due_before}
                onChange={(v) => setFilters({ due_before: v })}
                placeholder="تا تاریخ"
              />
            </label>
            {activeCount > 0 && (
              <button type="button" className="btn btn-ghost btn-sm filter-clear" onClick={() => {
                setQ("");
                clearFilters();
              }}>
                <Icon name="x" size={13} />
                پاک کردن فیلترها
              </button>
            )}
          </div>
      </div>

      {!open && activeCount > 0 && (
        <div className="filter-chips">
          {filters.q && chip(`جستجو: ${filters.q}`, "q")}
          {filters.status && chip(columns.find((col) => col.key === filters.status)?.title || STATUS_FA[filters.status] || filters.status, "status")}
          {filters.priority && chip(PRIORITY_FA[filters.priority] || filters.priority, "priority")}
          {filters.tag && chip(filters.tag, "tag")}
          {filters.due_after && chip(`از ${faDateShort(filters.due_after)}`, "due_after")}
          {filters.due_before && chip(`تا ${faDateShort(filters.due_before)}`, "due_before")}
        </div>
      )}
    </div>
  );
}
