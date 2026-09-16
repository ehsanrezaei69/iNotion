/** نوار فیلتر و جستجو — جمع‌شونده با چیپ‌های فعال */
import { useEffect, useRef, useState } from "react";
import { useApp } from "../store";
import { Icon } from "./Icon";
import { JalaliDateInput } from "./JalaliDateInput";
import { faDateShort, faNum, PRIORITY_FA, STATUS_FA } from "../utils/fa";

export function FilterBar() {
  const { filters, setFilters, clearFilters, tags } = useApp();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState(filters.q);
  const timer = useRef<number | null>(null);

  useEffect(() => setQ(filters.q), [filters.q]);

  const activeCount = Object.values(filters).filter((v) => v !== "").length;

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

  return (
    <div className={`filter-bar glass ${open ? "open" : ""}`} id="filter-bar">
      <button type="button" className="filter-toggle" onClick={() => setOpen((v) => !v)}>
        <Icon name="filter" size={15} />
        <span>{open ? "بستن فیلترها" : "فیلتر و جستجو"}</span>
        {activeCount > 0 && <span className="filter-count">{faNum(activeCount)}</span>}
        <Icon name="chevron-down" size={14} className={`filter-chev ${open ? "rot" : ""}`} />
      </button>

      {open && (
        <div className="filter-controls">
          <div className="filter-search">
            <Icon name="search" size={15} />
            <input
              type="search"
              enterKeyHint="search"
              placeholder="جستجو در عنوان و توضیحات…"
              value={q}
              onChange={(e) => onQ(e.target.value)}
            />
          </div>
          <select
            className="input select"
            value={filters.status}
            onChange={(e) => setFilters({ status: e.target.value })}
            aria-label="وضعیت"
          >
            <option value="">همه وضعیت‌ها</option>
            <option value="todo">{STATUS_FA.todo}</option>
            <option value="doing">{STATUS_FA.doing}</option>
            <option value="done">{STATUS_FA.done}</option>
          </select>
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
          <select
            className="input select"
            value={filters.tag}
            onChange={(e) => setFilters({ tag: e.target.value })}
            aria-label="برچسب"
          >
            <option value="">همه برچسب‌ها</option>
            {tags.map((t) => (
              <option key={t.name} value={t.name}>
                {t.name}
              </option>
            ))}
          </select>
          <label className="filter-date">
            <span>از تاریخ</span>
            <JalaliDateInput
              value={filters.due_after}
              onChange={(v) => setFilters({ due_after: v })}
              placeholder="از…"
            />
          </label>
          <label className="filter-date">
            <span>تا تاریخ</span>
            <JalaliDateInput
              value={filters.due_before}
              onChange={(v) => setFilters({ due_before: v })}
              placeholder="تا…"
            />
          </label>
          {activeCount > 0 && (
            <button className="btn btn-ghost btn-sm" onClick={clearFilters}>
              <Icon name="x" size={13} />
              پاک کردن
            </button>
          )}
        </div>
      )}

      {activeCount > 0 && (
        <div className="filter-chips">
          {filters.q && chip(`جستجو: ${filters.q}`, "q")}
          {filters.status && chip(`وضعیت: ${STATUS_FA[filters.status] || filters.status}`, "status")}
          {filters.priority &&
            chip(`اولویت: ${PRIORITY_FA[filters.priority] || filters.priority}`, "priority")}
          {filters.tag && chip(`برچسب: ${filters.tag}`, "tag")}
          {filters.due_after && chip(`از ${faDateShort(filters.due_after)}`, "due_after")}
          {filters.due_before && chip(`تا ${faDateShort(filters.due_before)}`, "due_before")}
        </div>
      )}
    </div>
  );
}
