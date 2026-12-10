/** تنظیم نام، ترتیب، رنگ و تعداد لیست‌های کانبان همین برد */
import { Fragment, useState } from "react";
import { api } from "../api";
import { useApp } from "../store";
import { faNum } from "../utils/fa";
import { Icon } from "./Icon";
import type { BoardColumn } from "../types";

const LIST_COLORS = ["#6d5ce7", "#e8a13c", "#22b573", "#3b82f6", "#8b5cf6", "#14b8a6", "#f97316", "#ec4899"];

type Row = { key: string; title: string; task_count: number; is_done: boolean; color: string };

function toRows(columns: BoardColumn[]): Row[] {
  return columns.map((col, index) => ({
    key: col.key,
    title: col.title,
    task_count: col.task_count,
    is_done: col.is_done,
    color: col.color || LIST_COLORS[index % LIST_COLORS.length],
  }));
}

export function BoardListsButton() {
  const { currentBoardId, columns, tasks, filters, toast, reloadColumns, refresh } = useApp();
  const filtered = Object.values(filters).some((v) => v !== "");
  const countFor = (key: string, fallback: number) => {
    if (filtered) return fallback;
    return tasks.reduce((n, t) => n + (!t.parent_id && t.status === key ? 1 : 0), 0);
  };
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<Row[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [paint, setPaint] = useState<string | null>(null);

  const show = () => {
    setRows(toRows(columns));
    setDraft("");
    setPaint(null);
    setOpen(true);
  };

  const move = (index: number, dir: -1 | 1) => {
    const next = index + dir;
    if (next < 0 || next >= rows.length) return;
    setRows((prev) => {
      const copy = [...prev];
      const [item] = copy.splice(index, 1);
      copy.splice(next, 0, item);
      return copy;
    });
  };

  const save = async () => {
    if (!currentBoardId) return;
    const items = rows.map((row) => ({ key: row.key, title: row.title.trim(), color: row.color }));
    if (items.some((item) => !item.title)) {
      toast("نام لیست خالی نماند", "error");
      return;
    }
    setBusy(true);
    try {
      const saved = await api.saveBoardColumns(currentBoardId, items);
      setRows(toRows(saved));
      await reloadColumns();
      toast("لیست‌ها ذخیره شد");
      setOpen(false);
    } catch (e) {
      toast(e instanceof Error ? e.message : "ذخیره لیست‌ها نشد", "error");
    } finally {
      setBusy(false);
    }
  };

  const addList = async () => {
    if (!currentBoardId) return;
    const title = draft.trim();
    if (!title) return;
    setBusy(true);
    try {
      const items = rows.map((row) => ({ key: row.key, title: row.title.trim() || row.title, color: row.color }));
      if (items.some((item) => !item.title)) {
        toast("اول نام لیست‌های فعلی را کامل کنید", "error");
        return;
      }
      await api.saveBoardColumns(currentBoardId, items);
      await api.addBoardColumn(currentBoardId, title);
      const saved = await api.boardColumns(currentBoardId);
      setRows(toRows(saved));
      setDraft("");
      await reloadColumns();
      toast("لیست اضافه شد");
    } catch (e) {
      toast(e instanceof Error ? e.message : "لیست اضافه نشد", "error");
    } finally {
      setBusy(false);
    }
  };

  const removeList = async (key: string) => {
    if (!currentBoardId) return;
    setBusy(true);
    try {
      await api.deleteBoardColumn(currentBoardId, key);
      setRows((prev) => prev.filter((row) => row.key !== key));
      await reloadColumns();
      await refresh();
      toast("لیست حذف شد");
    } catch (e) {
      toast(e instanceof Error ? e.message : "حذف نشد", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <button type="button" className="btn btn-glass btn-sm" onClick={show}>
        <Icon name="rows" size={14} />
        لیست‌ها
      </button>
      {open && (
        <div className="modal-veil" onClick={(e) => e.target === e.currentTarget && setOpen(false)}>
          <div className="modal glass-strong list-editor" role="dialog" aria-modal="true" aria-labelledby="list-editor-title">
            <div className="modal-head">
              <h3 id="list-editor-title">لیست‌های این برد</h3>
              <button type="button" className="icon-btn" aria-label="بستن" onClick={() => setOpen(false)}>
                <Icon name="x" size={16} />
              </button>
            </div>
            <div className="modal-body">
              <p className="modal-hint">
                نام هر لیست را عوض کنید، با فلش‌ها جایش را عوض کنید و با دایرهٔ رنگی، رنگ همان لیست را انتخاب کنید. این رنگ در ورودی هم روی نشانهٔ تسک دیده می‌شود. لیست خالی حذف می‌شود.
              </p>
              <div className="list-editor-rows">
                {rows.map((col, index) => {
                  const count = countFor(col.key, col.task_count);
                  const lastList = rows.length <= 1;
                  const blocked = count > 0 || lastList;
                  const reason = count > 0
                    ? "این لیست تسک دارد"
                    : "آخرین لیست حذف نمی‌شود";
                  return (
                    <Fragment key={col.key}>
                    <div className="list-editor-row">
                      <div className="list-editor-move">
                        <button
                          type="button"
                          className="icon-btn sm"
                          aria-label={`بالاتر بردن ${col.title}`}
                          disabled={busy || index === 0}
                          onClick={() => move(index, -1)}
                        >
                          <Icon name="chevron-up" size={14} />
                        </button>
                        <button
                          type="button"
                          className="icon-btn sm"
                          aria-label={`پایین‌تر بردن ${col.title}`}
                          disabled={busy || index === rows.length - 1}
                          onClick={() => move(index, 1)}
                        >
                          <Icon name="chevron-down" size={14} />
                        </button>
                      </div>
                      <button
                        type="button"
                        className="list-editor-dot"
                        style={{ background: col.color, color: col.color }}
                        aria-label={`رنگ ${col.title}`}
                        aria-expanded={paint === col.key}
                        onClick={() => setPaint((cur) => (cur === col.key ? null : col.key))}
                      />
                      <input
                        className="input"
                        value={col.title}
                        maxLength={40}
                        aria-label={`نام ${col.title}`}
                        onChange={(e) => {
                          const title = e.target.value;
                          setRows((prev) => prev.map((row) => (row.key === col.key ? { ...row, title } : row)));
                        }}
                      />
                      <span className="list-editor-count">{faNum(count)}</span>
                      <button
                        type="button"
                        className="icon-btn sm danger"
                        aria-label={blocked ? reason : "حذف لیست"}
                        title={blocked ? reason : "حذف لیست خالی"}
                        disabled={blocked || busy}
                        onClick={() => void removeList(col.key)}
                      >
                        <Icon name="trash" size={14} />
                      </button>
                    </div>
                    {paint === col.key && (
                      <div className="list-color-pop" role="listbox" aria-label={`انتخاب رنگ ${col.title}`}>
                        {LIST_COLORS.map((color) => (
                          <button
                            key={color}
                            type="button"
                            className={`list-color-swatch${col.color === color ? " on" : ""}`}
                            style={{ background: color, color }}
                            aria-label={color}
                            onClick={() => {
                              setRows((prev) => prev.map((row) => (row.key === col.key ? { ...row, color } : row)));
                              setPaint(null);
                            }}
                          />
                        ))}
                      </div>
                    )}
                    </Fragment>
                  );
                })}
              </div>
              {rows.length < 8 && (
                <div className="list-editor-add">
                  <input
                    className="input"
                    placeholder="نام لیست تازه"
                    value={draft}
                    maxLength={40}
                    onChange={(e) => setDraft(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && void addList()}
                  />
                  <button type="button" className="btn btn-glass btn-sm" disabled={busy || !draft.trim()} onClick={() => void addList()}>
                    <Icon name="plus" size={14} />
                    افزودن
                  </button>
                </div>
              )}
            </div>
            <div className="modal-foot">
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>بستن</button>
              <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => void save()}>
                ذخیره
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
