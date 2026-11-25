/** تنظیم نام و تعداد لیست‌های کانبان همین برد */
import { useEffect, useState } from "react";
import { api } from "../api";
import { useApp } from "../store";
import { faNum } from "../utils/fa";
import { Icon } from "./Icon";

export function BoardListsButton() {
  const { currentBoardId, columns, toast, reloadColumns, refresh } = useApp();
  const [open, setOpen] = useState(false);
  const [names, setNames] = useState<Record<string, string>>({});
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setNames((prev) => {
      const next = { ...prev };
      columns.forEach((col) => {
        if (next[col.key] === undefined) next[col.key] = col.title;
      });
      return next;
    });
  }, [columns, open]);

  const show = () => {
    const next: Record<string, string> = {};
    columns.forEach((col) => {
      next[col.key] = col.title;
    });
    setNames(next);
    setDraft("");
    setOpen(true);
  };

  const saveNames = async () => {
    if (!currentBoardId) return;
    setBusy(true);
    try {
      for (const col of columns) {
        const title = (names[col.key] || "").trim();
        if (title && title !== col.title) {
          await api.renameBoardColumn(currentBoardId, col.key, title);
        }
      }
      await reloadColumns();
      toast("نام لیست‌ها ذخیره شد");
      setOpen(false);
    } catch (e) {
      toast(e instanceof Error ? e.message : "ذخیره نام‌ها نشد", "error");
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
      await api.addBoardColumn(currentBoardId, title);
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
                نام هر لیست را عوض کنید. لیست تازه قبل از لیست پایان کار می‌نشیند. لیستی که تسک دارد حذف نمی‌شود.
              </p>
              <div className="list-editor-rows">
                {columns.map((col) => {
                  const locked = col.is_done || col.task_count > 0;
                  const reason = col.is_done
                    ? "لیست پایان کار فقط تغییر نام دارد"
                    : "این لیست تسک دارد";
                  return (
                    <div key={col.key} className="list-editor-row">
                      <i className={`list-editor-dot ${col.is_done ? "is-done" : ""}`} />
                      <input
                        className="input"
                        value={names[col.key] ?? col.title}
                        maxLength={40}
                        aria-label={`نام ${col.title}`}
                        onChange={(e) => setNames((prev) => ({ ...prev, [col.key]: e.target.value }))}
                      />
                      <span className="list-editor-count">{faNum(col.task_count)}</span>
                      <button
                        type="button"
                        className="icon-btn sm danger"
                        aria-label={locked ? reason : "حذف لیست"}
                        title={locked ? reason : "حذف لیست خالی"}
                        disabled={locked || busy}
                        onClick={() => void removeList(col.key)}
                      >
                        <Icon name="trash" size={14} />
                      </button>
                    </div>
                  );
                })}
              </div>
              {columns.length < 8 && (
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
              <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => void saveNames()}>
                ذخیره نام‌ها
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
