/** مودال تسک — جزئیات کامل: زیرتسک، پیوست، گفتگو، تاریخچه، زمان */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, attachmentDownloadUrl, uploadAttachment } from "../api";
import { useApp } from "../store";
import { Icon } from "./Icon";
import { JalaliDateInput } from "./JalaliDateInput";
import {
  enNum, faDateFull, faDateTime, faNum, fmtMinutesFa, LEAVE_STATUS_FA, PRIORITY_FA, RECURRENCE_FA, STATUS_FA,
  toDatetimeLocalValue,
} from "../utils/fa";
import type {
  ActivityItem, Attachment, BoardColumn, Comment, Priority, Recurrence, Subtask,
  TaskRemoteDay, TaskStatus, TimeLog, TimeLogSummary, UserSearchResult,
} from "../types";

type Tab = "details" | "subtasks" | "comments" | "activity" | "time";

const ACTION_FA: Record<string, string> = {
  created: "ایجاد شد",
  updated: "ویرایش شد",
  status: "تغییر وضعیت",
  commented: "گفتگو",
  logged_time: "ثبت زمان",
};

function activityDetail(detail?: string | null): string {
  if (!detail) return "";
  return detail
    .replaceAll("doing", STATUS_FA.doing)
    .replaceAll("todo", STATUS_FA.todo)
    .replaceAll("done", STATUS_FA.done);
}

export function TaskModal() {
  const {
    taskModal, closeTaskModal, currentBoardId, tasks, toast, refresh, loadStats, loadInbox,
    columns: boardColumns, canEditBoard,
  } = useApp();
  const isNew = taskModal?.mode === "new";
  const boardId = taskModal?.boardId || currentBoardId;
  /* نقش viewer روی برد این تسک: سرور هر نوشتن را با 403 رد می‌کند */
  const readOnly = !canEditBoard(boardId);
  const [columns, setColumns] = useState<BoardColumn[]>(boardColumns);

  const [tab, setTab] = useState<Tab>("details");
  const [title, setTitle] = useState("");
  const [status, setStatus] = useState<TaskStatus>("todo");
  const [priority, setPriority] = useState<Priority>("medium");
  const [due, setDue] = useState("");
  const [recurrence, setRecurrence] = useState<Recurrence | "">("");
  const [tagsStr, setTagsStr] = useState("");
  const [tagDraft, setTagDraft] = useState("");
  const [savedTags, setSavedTags] = useState<string[]>([]);
  const [body, setBody] = useState("");
  const [reminderAt, setReminderAt] = useState("");
  const [assigneeId, setAssigneeId] = useState("");
  const [assigneeLabel, setAssigneeLabel] = useState("");
  const [assignedBy, setAssignedBy] = useState("");
  const [assignedByName, setAssignedByName] = useState("");
  const [suggest, setSuggest] = useState<UserSearchResult[]>([]);
  const [suggestOpen, setSuggestOpen] = useState(false);
  const [suggestIdx, setSuggestIdx] = useState(-1);
  const suggestTimer = useRef<number | null>(null);

  const [subtasks, setSubtasks] = useState<Subtask[]>([]);
  const [newSub, setNewSub] = useState("");
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [comments, setComments] = useState<Comment[]>([]);
  const [newComment, setNewComment] = useState("");
  const [activity, setActivity] = useState<ActivityItem[]>([]);
  const [timeLogs, setTimeLogs] = useState<TimeLog[]>([]);
  const [timeSummary, setTimeSummary] = useState<TimeLogSummary | null>(null);
  const [logMin, setLogMin] = useState("");
  const [logNote, setLogNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [remoteDays, setRemoteDays] = useState<TaskRemoteDay[]>([]);

  const taskId = taskModal?.taskId;

  /* ── بارگذاری ── */
  const loadSub = useCallback(async () => {
    if (!boardId || !taskId) return;
    try {
      setSubtasks(await api.subtasks(boardId, taskId));
    } catch { /* silent */ }
  }, [boardId, taskId]);
  const loadAtt = useCallback(async () => {
    if (!boardId || !taskId) return;
    try {
      setAttachments(await api.attachments(boardId, taskId));
    } catch { /* silent */ }
  }, [boardId, taskId]);
  const loadComments = useCallback(async () => {
    if (!boardId || !taskId) return;
    try {
      setComments(await api.comments(boardId, taskId));
    } catch { /* silent */ }
  }, [boardId, taskId]);
  const loadActivity = useCallback(async () => {
    if (!boardId || !taskId) return;
    try {
      setActivity(await api.activity(boardId, taskId));
    } catch { /* silent */ }
  }, [boardId, taskId]);
  useEffect(() => {
    if (!boardId || Number(boardId) === Number(currentBoardId)) {
      setColumns(boardColumns);
      return;
    }
    let live = true;
    api.boardColumns(boardId).then((list) => {
      if (live && list.length) setColumns(list);
    }).catch(() => {});
    return () => {
      live = false;
    };
  }, [boardId, currentBoardId, boardColumns]);

  useEffect(() => {
    if (!taskModal) return;
    let live = true;
    api.myTags().then((rows) => {
      if (live) setSavedTags(rows.map((row) => row.name).filter(Boolean));
    }).catch(() => {});
    return () => {
      live = false;
    };
  }, [taskModal]);

  const loadTime = useCallback(async () => {
    if (!boardId || !taskId) return;
    try {
      const d = await api.timeLogs(boardId, taskId);
      setTimeLogs(d.items || []);
      setTimeSummary(d.summary || null);
    } catch { /* silent */ }
  }, [boardId, taskId]);

  useEffect(() => {
    if (!taskModal) return;
    setTab("details");
    setSuggestOpen(false);
    if (taskModal.mode === "new") {
      setTitle(""); setStatus("todo"); setPriority("medium"); setDue("");
      setRecurrence(""); setTagsStr(""); setTagDraft(""); setBody(""); setReminderAt("");
      setAssigneeId(""); setAssigneeLabel("");
      setAssignedBy(""); setAssignedByName("");
      setSubtasks([]); setAttachments([]); setComments([]); setActivity([]);
      setTimeLogs([]); setTimeSummary(null); setRemoteDays([]);
      return;
    }
    if (!boardId || !taskId) return;
    (async () => {
      try {
        const t = await api.getTask(boardId, taskId);
        setTitle(t.title || "");
        setStatus(t.status || "todo");
        setPriority(t.priority || "medium");
        setDue(t.due_at ? t.due_at.slice(0, 10) : "");
        setTagsStr(t.tags || "");
        setTagDraft("");
        setBody(t.body || "");
        setRecurrence(t.recurrence || "");
        setReminderAt(toDatetimeLocalValue(t.reminder_at));
        setAssignedBy((t.assigned_by || "").trim());
        setAssignedByName((t.assigned_by_name || "").trim());
        setRemoteDays(t.remote_days || []);
        const id = (t.assignee_email || "").trim();
        if (id) {
          try {
            const users = await api.searchUsers(id, 20);
            const match = users.find((u) => (u.identity || "").toLowerCase() === id.toLowerCase());
            setAssigneeId(id);
            setAssigneeLabel(match?.name ? `${match.name} · ${id}` : id);
          } catch {
            setAssigneeId(id);
            setAssigneeLabel(id);
          }
        } else {
          setAssigneeId(""); setAssigneeLabel("");
        }
      } catch {
        toast("تسک پیدا نشد", "error");
        closeTaskModal();
      }
      void loadSub(); void loadAtt(); void loadComments(); void loadActivity(); void loadTime();
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [taskModal]);

  /* ── پیشنهاد مسئول ── */
  const searchUsers = (q: string) => {
    setAssigneeLabel(q);
    if (!q.trim()) setAssigneeId("");
    else if (assigneeId && !q.includes(assigneeId)) setAssigneeId("");
    if (suggestTimer.current) window.clearTimeout(suggestTimer.current);
    suggestTimer.current = window.setTimeout(async () => {
      try {
        const users = await api.searchUsers(q.trim(), 20);
        setSuggest(users);
        setSuggestOpen(true);
        setSuggestIdx(-1);
      } catch { /* silent */ }
    }, 180);
  };

  const pickUser = (u: UserSearchResult) => {
    const identity = u.identity || "";
    if (!(u.name || "").trim()) {
      toast("این کاربر نام ندارد؛ اول برایش نام تعریف کنید", "error");
      return;
    }
    setAssigneeId(identity);
    setAssigneeLabel(`${u.name} · ${identity}`);
    setSuggestOpen(false);
  };

  /* ── ذخیره ── */
  const save = async () => {
    if (!title.trim()) {
      toast("عنوان تسک نمی‌تواند خالی باشد", "error");
      return;
    }
    if (assigneeLabel.trim() && !assigneeId) {
      toast("مسئول را از فهرست پیشنهادها انتخاب کنید", "error");
      return;
    }
    const payload = {
      title: title.trim(),
      body,
      status,
      priority,
      due_at: due || null,
      clear_due: !due,
      tags: tagsStr.split(",").map((t) => t.trim()).filter(Boolean),
      assignee_email: assignedBy ? undefined : (assigneeId || null),
      recurrence: (recurrence || null) as Recurrence,
    };
    const targetBoard = boardId || currentBoardId;
    setBusy(true);
    try {
      let tid = taskId;
      if (isNew) {
        const row = await api.createTask(currentBoardId!, payload);
        tid = row.id;
        toast("تسک ساخته شد");
      } else {
        await api.patchTask(boardId!, taskId!, payload);
        toast("تسک به‌روزرسانی شد");
      }
      if (targetBoard && tid) {
        try {
          if (reminderAt) {
            if (typeof Notification !== "undefined" && Notification.permission === "default") {
              void Notification.requestPermission();
            }
            await api.addReminder(targetBoard, tid, reminderAt);
          } else if (!isNew) {
            await api.clearReminders(targetBoard, tid);
          }
        } catch (re) {
          toast(re instanceof Error ? re.message : "یادآور ذخیره نشد", "error");
        }
      }
      closeTaskModal();
      await refresh();
      void loadStats(); void loadInbox();
    } catch (e) {
      toast(e instanceof Error ? e.message : "ذخیره نشد", "error");
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!taskId || !boardId || !window.confirm("این تسک برای همیشه حذف شود؟")) return;
    try {
      await api.deleteTask(boardId, taskId);
      toast("تسک حذف شد", "info");
      closeTaskModal();
      await refresh();
      void loadStats(); void loadInbox();
    } catch (e) {
      toast(e instanceof Error ? e.message : "حذف نشد", "error");
    }
  };

  const addTagName = (name: string) => {
    const t = name.trim();
    if (!t) return;
    const cur = tagsStr.split(",").map((x) => x.trim()).filter(Boolean);
    if (!cur.some((x) => x.toLowerCase() === t.toLowerCase())) setTagsStr([...cur, t].join(", "));
    setTagDraft("");
  };

  const addTag = () => addTagName(tagDraft);

  const addSubtask = async () => {
    if (!taskId || !boardId || !newSub.trim()) return;
    try {
      await api.createTask(boardId, {
        title: newSub.trim(), parent_id: taskId, status: "todo", priority: "medium",
      });
      setNewSub("");
      void loadSub();
      void refresh();
    } catch (e) { toast(e instanceof Error ? e.message : "زیرتسک ساخته نشد", "error"); }
  };

  /* خطای نوشتن (مثلاً 403 برای بینندهٔ برد) نمایش داده شود، نه بی‌صدا */
  const failToast = (fallback: string) => (e: unknown) => {
    toast(e instanceof Error ? e.message : fallback, "error");
  };

  const toggleSub = async (id: number, done: boolean) => {
    if (!boardId) return;
    await api.patchTask(boardId, id, { status: done ? "done" : "todo" }).catch(failToast("ثبت نشد"));
    void loadSub();
    void refresh();
  };

  const deleteSub = async (id: number) => {
    if (!boardId) return;
    await api.deleteTask(boardId, id).catch(failToast("حذف نشد"));
    void loadSub();
    void refresh();
  };

  const onUpload = async (file?: File | null) => {
    if (!file || !boardId || !taskId) return;
    try {
      await uploadAttachment(boardId, taskId, file);
      toast("فایل پیوست شد");
      void loadAtt();
    } catch (e) {
      toast(e instanceof Error ? e.message : "آپلود نشد", "error");
    }
  };

  const addComment = async () => {
    if (!taskId || !boardId || !newComment.trim()) return;
    try {
      await api.addComment(boardId, taskId, newComment.trim());
      setNewComment("");
      void loadComments();
    } catch { toast("نظر ثبت نشد", "error"); }
  };

  const addLog = async () => {
    const mins = parseInt(enNum(logMin), 10);
    if (!taskId || !boardId || !Number.isFinite(mins) || mins <= 0) {
      toast("دقیقه معتبر وارد کنید", "error");
      return;
    }
    try {
      await api.addTimeLog(boardId, taskId, mins, logNote.trim() || null);
      setLogMin(""); setLogNote("");
      toast("زمان ثبت شد");
      void loadTime(); void loadActivity();
    } catch (e) {
      toast(e instanceof Error ? e.message : "ثبت نشد", "error");
    }
  };

  if (!taskModal) return null;

  const TABS: { id: Tab; label: string; icon: Parameters<typeof Icon>[0]["name"] }[] = [
    { id: "details", label: "جزئیات", icon: "pencil" },
    { id: "subtasks", label: "زیرتسک‌ها", icon: "list" },
    { id: "comments", label: "گفتگو", icon: "message" },
    { id: "activity", label: "تاریخچه", icon: "history" },
    { id: "time", label: "زمان", icon: "timer" },
  ];

  return (
    <div className="modal-veil" onClick={(e) => e.target === e.currentTarget && closeTaskModal()}>
      <div className="modal glass-strong task-modal" role="dialog" aria-modal="true">
        <div className="modal-head">
          <h3>
            {isNew ? "تسک جدید" : readOnly ? "جزئیات تسک" : "ویرایش تسک"}
            {readOnly && <span className="ro-badge">فقط مشاهده</span>}
          </h3>
          <button className="icon-btn" onClick={closeTaskModal} aria-label="بستن">
            <Icon name="x" size={17} />
          </button>
        </div>

        {!isNew && (
          <div className="seg-tabs" role="tablist">
            {TABS.map((t) => (
              <button
                key={t.id}
                role="tab"
                aria-selected={tab === t.id}
                className={`seg-tab ${tab === t.id ? "active" : ""}`}
                onClick={() => setTab(t.id)}
              >
                <Icon name={t.icon} size={14} />
                {t.label}
              </button>
            ))}
          </div>
        )}

        <div className="modal-body">
          {(isNew || tab === "details") && (
            <div className="form">
              {/* بینندهٔ برد: همهٔ کنترل‌ها غیرفعال (لینک‌های دانلود پیوست فعال می‌مانند) */}
              <fieldset className="ro-fieldset" disabled={readOnly}>
              <input
                className="input input-title"
                type="text"
                placeholder="عنوان تسک…"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                autoFocus={isNew}
                onKeyDown={(e) => e.key === "Enter" && isNew && save()}
              />
              <div className="form-grid">
                <label className="field">
                  <span className="field-label">وضعیت</span>
                  <select className="input select" value={status} onChange={(e) => setStatus(e.target.value)}>
                    {columns.map((col) => (
                      <option key={col.key} value={col.key}>{col.title}</option>
                    ))}
                    {!columns.some((col) => col.key === status) && (
                      <option value={status}>{STATUS_FA[status] || status}</option>
                    )}
                  </select>
                </label>
                <label className="field">
                  <span className="field-label">اولویت</span>
                  <select className="input select" value={priority} onChange={(e) => setPriority(e.target.value as Priority)}>
                    <option value="high">{PRIORITY_FA.high}</option>
                    <option value="medium">{PRIORITY_FA.medium}</option>
                    <option value="low">{PRIORITY_FA.low}</option>
                  </select>
                </label>
                <label className="field">
                  <span className="field-label">سررسید</span>
                  <JalaliDateInput value={due} onChange={setDue} placeholder="بدون سررسید" />
                </label>
                <label className="field">
                  <span className="field-label">تکرار</span>
                  <select className="input select" value={recurrence ?? ""} onChange={(e) => setRecurrence(e.target.value as Recurrence | "")}>
                    <option value="">یک‌بار</option>
                    <option value="daily">{RECURRENCE_FA.daily}</option>
                    <option value="weekly">{RECURRENCE_FA.weekly}</option>
                    <option value="monthly">{RECURRENCE_FA.monthly}</option>
                  </select>
                </label>
              </div>

              {assignedBy ? (
                <p className="assigned-from">از طرف {assignedByName || "همکار"}</p>
              ) : (
              <label className="field">
                <span className="field-label">مسئول انجام</span>
                <div className="assignee">
                  <input
                    className="input"
                    type="text"
                    placeholder="جستجو با نام، ایمیل یا موبایل…"
                    value={assigneeLabel}
                    autoComplete="off"
                    onFocus={() => searchUsers(assigneeLabel)}
                    onChange={(e) => searchUsers(e.target.value)}
                    onKeyDown={(e) => {
                      if (!suggestOpen || !suggest.length) return;
                      if (e.key === "ArrowDown") {
                        e.preventDefault();
                        setSuggestIdx((i) => Math.min(suggest.length - 1, i + 1));
                      } else if (e.key === "ArrowUp") {
                        e.preventDefault();
                        setSuggestIdx((i) => Math.max(0, i - 1));
                      } else if (e.key === "Enter" && suggestIdx >= 0) {
                        e.preventDefault();
                        pickUser(suggest[suggestIdx]);
                      } else if (e.key === "Escape") {
                        setSuggestOpen(false);
                      }
                    }}
                    onBlur={() => window.setTimeout(() => setSuggestOpen(false), 180)}
                  />
                  {suggestOpen && (
                    <div className="suggest glass-strong">
                      {suggest.length === 0 && (
                        <div className="suggest-empty">کاربری پیدا نشد</div>
                      )}
                      {suggest.map((u, i) => (
                        <button
                          key={(u.identity || "") + i}
                          type="button"
                          className={`suggest-item ${i === suggestIdx ? "active" : ""}`}
                          onMouseDown={(e) => {
                            e.preventDefault();
                            pickUser(u);
                          }}
                        >
                          <span className="avatar xs">{(u.name || "؟").charAt(0)}</span>
                          <span className="suggest-name">{u.name || "بدون نام"}</span>
                          <span className="suggest-meta" dir="ltr">
                            {u.identity}
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
                  {assigneeId && (
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm assignee-clear"
                      onClick={() => {
                        setAssigneeId("");
                        setAssigneeLabel("");
                      }}
                    >
                      بدون مسئول
                    </button>
                  )}
                </div>
              </label>
              )}

              {!isNew && remoteDays.length > 0 && (
                <div className="task-remote">
                  <span className="field-label">دورکاری</span>
                  {remoteDays.map((day) => (
                    <div key={`${day.leave_id}-${day.date}`} className="task-remote-row">
                      <div className="remote-review-top">
                        <b>{faDateFull(day.date)}</b>
                        <span>{fmtMinutesFa(day.minutes)}</span>
                      </div>
                      <span className={`chip leave-${day.status}`}>{LEAVE_STATUS_FA[day.status] || day.status}</span>
                    </div>
                  ))}
                </div>
              )}

              <div className="field">
                <span className="field-label">برچسب‌ها</span>
                <div className="tag-entry">
                <input
                  className="input"
                  type="text"
                  enterKeyHint="enter"
                  placeholder="برچسب بنویسید یا از قبلی‌ها انتخاب کنید"
                  value={tagDraft}
                  onChange={(e) => setTagDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      addTag();
                    } else if (e.key === "Backspace" && !tagDraft) {
                      const cur = tagsStr.split(",").map((x) => x.trim()).filter(Boolean);
                      cur.pop();
                      setTagsStr(cur.join(", "));
                    }
                  }}
                />
                <button
                  type="button"
                  className="tag-add"
                  aria-label="افزودن برچسب"
                  disabled={!tagDraft.trim()}
                  onClick={addTag}
                >
                  <Icon name="send" size={15} />
                </button>
                </div>
                {(() => {
                  const chosen = tagsStr.split(",").map((x) => x.trim()).filter(Boolean);
                  const q = tagDraft.trim().toLowerCase();
                  const picks = savedTags.filter((name) => {
                    if (chosen.some((x) => x.toLowerCase() === name.toLowerCase())) return false;
                    return !q || name.toLowerCase().includes(q);
                  }).slice(0, 8);
                  if (!picks.length) return null;
                  return (
                    <div className="tag-saved" role="listbox" aria-label="برچسب‌های قبلی">
                      {picks.map((name) => (
                        <button
                          key={name}
                          type="button"
                          className="tag-saved-item"
                          role="option"
                          onClick={() => addTagName(name)}
                        >
                          {name}
                        </button>
                      ))}
                    </div>
                  );
                })()}
                {tagsStr.trim() && (
                  <div className="tag-pills">
                    {tagsStr.split(",").map((t) => t.trim()).filter(Boolean).map((t) => (
                      <span key={t} className="tag-pill">
                        {t}
                        <button
                          type="button"
                          aria-label={`حذف برچسب ${t}`}
                          onClick={() => {
                            const cur = tagsStr.split(",").map((x) => x.trim()).filter((x) => x && x !== t);
                            setTagsStr(cur.join(", "));
                          }}
                        >
                          <Icon name="x" size={11} />
                        </button>
                      </span>
                    ))}
                  </div>
                )}
              </div>
              <label className="field">
                <span className="field-label">توضیحات</span>
                <textarea
                  className="input textarea"
                  rows={4}
                  placeholder="توضیحات تسک…"
                  value={body}
                  onChange={(e) => setBody(e.target.value)}
                />
              </label>

              <label className="field field-reminder">
                <JalaliDateInput
                  icon="bell"
                  label="یادآور"
                  value={reminderAt}
                  onChange={setReminderAt}
                  withTime
                  placeholder="بدون یادآور"
                />
              </label>

              {!isNew && (
                <>
                  <div className="field">
                    <span className="field-label">پیوست‌ها</span>
                    <div className="att-list">
                      {attachments.map((a) => (
                        <div key={a.id} className="att-item">
                          <Icon name="paperclip" size={14} />
                          <a
                            className="att-name att-link"
                            href={attachmentDownloadUrl(a)}
                            download={a.filename}
                            title={`دانلود ${a.filename}`}
                          >
                            {a.filename}
                          </a>
                          <a
                            className="icon-btn sm"
                            href={attachmentDownloadUrl(a)}
                            download={a.filename}
                            aria-label={`دانلود ${a.filename}`}
                            title="دانلود"
                          >
                            <Icon name="download" size={13} />
                          </a>
                          {!readOnly && (
                            <button
                              className="icon-btn sm danger"
                              onClick={async () => {
                                await api.deleteAttachment(a.id).catch(failToast("پیوست حذف نشد"));
                                void loadAtt();
                              }}
                              aria-label="حذف پیوست"
                            >
                              <Icon name="trash" size={13} />
                            </button>
                          )}
                        </div>
                      ))}
                      {attachments.length === 0 && readOnly && <p className="pane-empty">پیوستی نیست</p>}
                      {!readOnly && (
                        <label className="att-add">
                          <Icon name="plus" size={14} />
                          افزودن فایل
                          <input type="file" hidden onChange={(e) => { void onUpload(e.target.files?.[0]); e.target.value = ""; }} />
                        </label>
                      )}
                    </div>
                  </div>
                </>
              )}
              </fieldset>
            </div>
          )}

          {!isNew && tab === "subtasks" && (
            <div className="pane">
              <div className="sub-list">
                {subtasks.map((s) => (
                  <div key={s.id} className={`sub-item ${s.status === "done" ? "done" : ""}`}>
                    <button
                      type="button"
                      className={`check ${s.status === "done" ? "on" : ""}`}
                      onClick={() => toggleSub(s.id, s.status !== "done")}
                      disabled={readOnly}
                      aria-label="تغییر وضعیت"
                    >
                      <span className="check-mark" aria-hidden="true">
                        <svg viewBox="0 0 24 24" width="14" height="14">
                          <path d="M5 12.5 10 17.5 19 7" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
                        </svg>
                      </span>
                    </button>
                    <span className="sub-title">{s.title}</span>
                    {!readOnly && (
                      <button className="icon-btn sm danger" onClick={() => deleteSub(s.id)} aria-label="حذف">
                        <Icon name="trash" size={13} />
                      </button>
                    )}
                  </div>
                ))}
                {subtasks.length === 0 && <p className="pane-empty">زیرتسکی نیست</p>}
              </div>
              {!readOnly && (
              <div className="inline-add">
                <input
                  className="input"
                  placeholder="زیرتسک جدید…"
                  value={newSub}
                  onChange={(e) => setNewSub(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && addSubtask()}
                />
                <button className="btn btn-glass btn-sm" onClick={addSubtask}>
                  <Icon name="plus" size={14} />
                </button>
              </div>
              )}
            </div>
          )}

          {!isNew && tab === "comments" && (
            <div className="pane">
              <div className="comment-list">
                {comments.map((c) => (
                  <div key={c.id} className="comment">
                    <span className="avatar xs">{c.author_email.charAt(0).toUpperCase()}</span>
                    <div className="comment-body">
                      <div className="comment-head">
                        <b>{c.author_email}</b>
                        <span>{faDateTime(c.created_at)}</span>
                      </div>
                      <p>{c.body}</p>
                    </div>
                    {!readOnly && (
                      <button
                        className="icon-btn sm danger"
                        onClick={async () => {
                          await api.deleteComment(c.id).catch(failToast("نظر حذف نشد"));
                          void loadComments();
                        }}
                        aria-label="حذف نظر"
                      >
                        <Icon name="trash" size={13} />
                      </button>
                    )}
                  </div>
                ))}
                {comments.length === 0 && <p className="pane-empty">هنوز گفتگویی نیست</p>}
              </div>
              {!readOnly && (
              <div className="inline-add">
                <input
                  className="input"
                  placeholder="نظر شما…"
                  value={newComment}
                  onChange={(e) => setNewComment(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && addComment()}
                />
                <button className="btn btn-primary btn-sm" onClick={addComment}>
                  <Icon name="send" size={14} />
                </button>
              </div>
              )}
            </div>
          )}

          {!isNew && tab === "activity" && (
            <div className="pane">
              {activity.length === 0 && <p className="pane-empty">فعالیتی ثبت نشده است</p>}
              <div className="timeline">
                {activity.map((a) => (
                  <div key={a.id} className={`timeline-item ${a.action === "status" ? "is-status" : ""}`}>
                    <span className="timeline-dot" />
                    <div>
                      <b>{ACTION_FA[a.action] || a.action}</b>
                      {a.detail && <span className="timeline-detail">{activityDetail(a.detail)}</span>}
                      <time className="timeline-date" dateTime={a.created_at}>{faDateTime(a.created_at)}</time>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {!isNew && tab === "time" && (
            <div className="pane">
              <div className="time-summary glass">
                <Icon name="timer" size={18} />
                <div>
                  <b>{fmtMinutesFa(timeSummary?.total_minutes)}</b>
                  <span>مجموع زمان ثبت‌شده</span>
                </div>
              </div>
              {!!timeSummary?.by_user?.length && (
                <div className="time-users">
                  {timeSummary.by_user.map((u) => (
                    <span key={u.actor_email} className="chip">
                      {u.actor_email || "ناشناس"}: {fmtMinutesFa(u.total_minutes)}
                    </span>
                  ))}
                </div>
              )}
              <div className="comment-list">
                {timeLogs.map((l) => (
                  <div key={l.id} className="comment">
                    <span className="avatar xs">{(l.actor_email || "؟").charAt(0).toUpperCase()}</span>
                    <div className="comment-body">
                      <div className="comment-head">
                        <b>{l.actor_email || "ناشناس"}</b>
                        <span>{faDateTime(l.created_at)}</span>
                      </div>
                      <p>
                        {fmtMinutesFa(l.minutes_spent)}
                        {l.note ? ` — ${l.note}` : ""}
                      </p>
                    </div>
                  </div>
                ))}
                {timeLogs.length === 0 && <p className="pane-empty">زمانی ثبت نشده است</p>}
              </div>
              {!readOnly && (
              <div className="inline-add">
                <input
                  className="input time-min"
                  inputMode="numeric"
                  placeholder="دقیقه"
                  value={logMin}
                  onChange={(e) => setLogMin(e.target.value.replace(/[^۰-۹0-9]/g, ""))}
                />
                <input
                  className="input"
                  placeholder="توضیح (اختیاری)"
                  value={logNote}
                  onChange={(e) => setLogNote(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && addLog()}
                />
                <button className="btn btn-glass btn-sm" onClick={addLog}>ثبت</button>
              </div>
              )}
            </div>
          )}
        </div>

        <div className="modal-foot">
          {!readOnly && (
            <button className="btn btn-primary" onClick={save} disabled={busy}>
              <Icon name="check" size={16} />
              {isNew ? "ساخت تسک" : "ذخیره تغییرات"}
            </button>
          )}
          {!isNew && !readOnly && (
            <button className="btn btn-danger-ghost" onClick={remove}>
              <Icon name="trash" size={15} />
              حذف
            </button>
          )}
          <button className="btn btn-ghost" onClick={closeTaskModal}>{readOnly ? "بستن" : "انصراف"}</button>
        </div>
      </div>
    </div>
  );
}
