/** مودال‌های برد: ساخت با قالب + اشتراک‌گذاری */
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useApp } from "../store";
import { Icon, type IconName } from "./Icon";
import { faNum } from "../utils/fa";
import type { BoardMember, UserSearchResult } from "../types";
import { boardDisplayName } from "./Sidebar";

const TEMPLATES: {
  id: string;
  name: string;
  desc: string;
  icon: IconName;
  tasks: { title: string; status: "todo" | "doing"; priority: "high" | "medium" | "low" }[];
}[] = [
  { id: "blank", name: "خالی", desc: "شروع از صفر", icon: "plus", tasks: [] },
  {
    id: "personal", name: "شخصی", desc: "کارهای هفتگی", icon: "user",
    tasks: [
      { title: "برنامه‌ریزی هفتگی", status: "todo", priority: "high" },
      { title: "پاسخ به ایمیل‌ها", status: "todo", priority: "medium" },
      { title: "مرور اهداف ماهانه", status: "doing", priority: "medium" },
    ],
  },
  {
    id: "sprint", name: "اسپرینت", desc: "برنامه تیم توسعه", icon: "zap",
    tasks: [
      { title: "تعریف اهداف اسپرینت", status: "todo", priority: "high" },
      { title: "تقسیم وظایف تیم", status: "todo", priority: "high" },
      { title: "نوشتن تست‌ها", status: "doing", priority: "medium" },
      { title: "جلسه مرور و بازخورد", status: "todo", priority: "low" },
    ],
  },
  {
    id: "review", name: "مرور هفتگی", desc: "برنامه، اجرا، مرور", icon: "repeat",
    tasks: [
      { title: "مرور هفته گذشته", status: "todo", priority: "high" },
      { title: "تعیین اولویت‌های هفته جاری", status: "todo", priority: "high" },
      { title: "بررسی پیشرفت اهداف", status: "doing", priority: "medium" },
    ],
  },
];

export function NewBoardModal() {
  const { newBoardOpen, setNewBoardOpen, refreshBoards, setBoard, toast } = useApp();
  const [title, setTitle] = useState("");
  const [tpl, setTpl] = useState("blank");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (newBoardOpen) {
      setTitle("");
      setTpl("blank");
    }
  }, [newBoardOpen]);

  if (!newBoardOpen) return null;

  const create = async () => {
    const t = TEMPLATES.find((x) => x.id === tpl);
    const finalTitle = title.trim() || (tpl !== "blank" ? t!.name : "برد جدید");
    setBusy(true);
    try {
      const b = await api.createBoard(finalTitle);
      for (const task of t?.tasks || []) {
        await api.createTask(b.id, task).catch(() => {});
      }
      setNewBoardOpen(false);
      await refreshBoards();
      setBoard(b.id);
      toast(`برد «${finalTitle}» ساخته شد`);
    } catch {
      toast("خطا در ایجاد برد", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-veil" onClick={(e) => e.target === e.currentTarget && setNewBoardOpen(false)}>
      <div className="modal glass-strong modal-sm" role="dialog" aria-modal="true">
        <div className="modal-head">
          <h3>برد جدید</h3>
          <button className="icon-btn" onClick={() => setNewBoardOpen(false)} aria-label="بستن">
            <Icon name="x" size={17} />
          </button>
        </div>
        <div className="modal-body">
          <input
            className="input"
            placeholder="نام برد…"
            value={title}
            autoFocus
            onChange={(e) => setTitle(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && create()}
          />
          <p className="field-label" style={{ margin: "14px 0 8px" }}>یا از یک قالب شروع کنید</p>
          <div className="tpl-grid">
            {TEMPLATES.map((t) => (
              <button
                key={t.id}
                className={`tpl-card ${tpl === t.id ? "selected" : ""}`}
                onClick={() => setTpl(t.id)}
              >
                <span className="tpl-ico">
                  <Icon name={t.icon} size={18} />
                </span>
                <b>{t.name}</b>
                <small>{t.desc}</small>
              </button>
            ))}
          </div>
        </div>
        <div className="modal-foot">
          <button className="btn btn-primary" onClick={create} disabled={busy}>
            <Icon name="check" size={15} />
            {busy ? "در حال ساخت…" : "ایجاد برد"}
          </button>
          <button className="btn btn-ghost" onClick={() => setNewBoardOpen(false)}>انصراف</button>
        </div>
      </div>
    </div>
  );
}

export function ShareBoardModal() {
  const { shareOpen, setShareOpen, currentBoardId, boards, toast, refreshBoards } = useApp();
  const [members, setMembers] = useState<BoardMember[]>([]);
  const [names, setNames] = useState<Record<string, string>>({});
  const [role, setRole] = useState("editor");
  const [label, setLabel] = useState("");
  const [identity, setIdentity] = useState("");
  const [suggest, setSuggest] = useState<UserSearchResult[]>([]);
  const [suggestOpen, setSuggestOpen] = useState(false);
  const timer = useRef<number | null>(null);

  const board = boards.find((b) => Number(b.id) === Number(currentBoardId));

  const loadMembers = async () => {
    if (!currentBoardId) return;
    try {
      const list = await api.boardMembers(currentBoardId);
      setMembers(list);
      const named = await api.searchUsers("", 50).catch(() => []);
      const map: Record<string, string> = {};
      named.forEach((u) => {
        const id = (u.identity || "").toLowerCase();
        if (id && u.name) map[id] = u.name;
      });
      setNames(map);
    } catch {
      setMembers([]);
    }
  };

  useEffect(() => {
    if (shareOpen) {
      setLabel(""); setIdentity(""); setRole("editor"); setSuggestOpen(false);
      void loadMembers();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shareOpen, currentBoardId]);

  if (!shareOpen) return null;

  const search = (q: string) => {
    setLabel(q);
    setIdentity("");
    if (timer.current) window.clearTimeout(timer.current);
    timer.current = window.setTimeout(async () => {
      try {
        setSuggest(await api.searchUsers(q.trim(), 20));
        setSuggestOpen(true);
      } catch { /* silent */ }
    }, 180);
  };

  const share = async () => {
    if (!identity) {
      toast("یک عضو از فهرست انتخاب کنید", "error");
      return;
    }
    try {
      await api.shareBoard(currentBoardId!, identity, role);
      toast("عضو به برد اضافه شد");
      setLabel(""); setIdentity("");
      await loadMembers();
      await refreshBoards();
    } catch (e) {
      toast(e instanceof Error ? e.message : "اشتراک‌گذاری نشد", "error");
    }
  };

  const roleFa = (r: string) => (r === "owner" ? "مالک" : r === "editor" ? "ویرایشگر" : "بیننده");

  return (
    <div className="modal-veil" onClick={(e) => e.target === e.currentTarget && setShareOpen(false)}>
      <div className="modal glass-strong modal-sm" role="dialog" aria-modal="true">
        <div className="modal-head">
          <h3>اشتراک برد</h3>
          <button className="icon-btn" onClick={() => setShareOpen(false)} aria-label="بستن">
            <Icon name="x" size={17} />
          </button>
        </div>
        <div className="modal-body">
          <p className="modal-hint">
            اعضای این برد آن را می‌بینند و بر اساس نقششان می‌توانند تغییر دهند.
          </p>
          {board && <p className="modal-subject">برد: {boardDisplayName(board)}</p>}

          <div className="member-list">
            {members.length === 0 && <p className="pane-empty">هنوز عضوی ندارد</p>}
            {members.map((m) => {
              const id = (m.user_email || "").toLowerCase();
              return (
                <div key={id} className="member-row">
                  <span className="avatar xs">{(names[id] || id || "؟").charAt(0)}</span>
                  <div className="member-info">
                    <b>{names[id] || id}</b>
                    <small dir="ltr">{id}</small>
                  </div>
                  <span className="chip">{roleFa(m.role)}</span>
                </div>
              );
            })}
          </div>

          <label className="field" style={{ marginTop: 12 }}>
            <span className="field-label">افزودن عضو</span>
            <div className="assignee">
              <input
                className="input"
                placeholder="جستجو با نام، ایمیل یا موبایل…"
                value={label}
                autoComplete="off"
                onFocus={() => search(label)}
                onChange={(e) => search(e.target.value)}
                onBlur={() => window.setTimeout(() => setSuggestOpen(false), 180)}
              />
              {suggestOpen && (
                <div className="suggest glass-strong">
                  {suggest.length === 0 && <div className="suggest-empty">کاربری پیدا نشد</div>}
                  {suggest.map((u, i) => {
                    const uid = u.identity || "";
                    return (
                      <button
                        key={uid + i}
                        type="button"
                        className="suggest-item"
                        onMouseDown={(e) => {
                          e.preventDefault();
                          setIdentity(uid);
                          setLabel(`${u.name || "بدون نام"} · ${uid}`);
                          setSuggestOpen(false);
                        }}
                      >
                        <span className="avatar xs">{(u.name || "؟").charAt(0)}</span>
                        <span className="suggest-name">{u.name || "بدون نام"}</span>
                        <span className="suggest-meta" dir="ltr">{uid}</span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </label>
          <label className="field">
            <span className="field-label">نقش</span>
            <select className="input select" value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="editor">ویرایشگر — می‌تواند تسک بسازد و تغییر دهد</option>
              <option value="viewer">بیننده — فقط مشاهده</option>
            </select>
          </label>
        </div>
        <div className="modal-foot">
          <button className="btn btn-primary" onClick={share}>
            <Icon name="share" size={15} />
            افزودن عضو
          </button>
          <button className="btn btn-ghost" onClick={() => setShareOpen(false)}>بستن</button>
        </div>
      </div>
    </div>
  );
}

const BG_OPTIONS: { id: string }[] = [
  { id: "default" },
  { id: "bg-1" },
  { id: "bg-2" },
  { id: "bg-3" },
  { id: "bg-4" },
  { id: "bg-5" },
  { id: "bg-6" },
  { id: "bg-7" },
];

const ACCENT_OPTIONS: { id: string; label: string; swatch: string }[] = [
  { id: "blue", label: "آبی", swatch: "#3b82f6" },
  { id: "purple", label: "بنفش ایوان پردیس", swatch: "#8b5cf6" },
  { id: "green", label: "سبز پررنگ", swatch: "#059669" },
  { id: "orange", label: "نارنجی", swatch: "#ea580c" },
  { id: "rose", label: "رز", swatch: "#e11d48" },
  { id: "teal", label: "فیروزه‌ای", swatch: "#0d9488" },
  { id: "amber", label: "کهربایی", swatch: "#d97706" },
  { id: "indigo", label: "نیلی", swatch: "#4f46e5" },
];

export function SettingsModal() {
  const {
    settingsOpen, setSettingsOpen, aiProvider, setAiProvider, aiPersist,
    toggleTheme, toast, me, bg, setBg, accent, setAccent, refreshMe,
  } = useApp();
  const [provider, setProvider] = useState(aiProvider);
  const [displayName, setDisplayName] = useState(me?.name || "");

  useEffect(() => {
    if (settingsOpen) setProvider(aiProvider);
  }, [settingsOpen, aiProvider]);

  useEffect(() => {
    if (settingsOpen) setDisplayName(me?.name || "");
  }, [settingsOpen, me?.name]);

  if (!settingsOpen) return null;

  const save = async () => {
    const newName = displayName.trim();
    if (me?.logged_in && newName !== (me.name || "").trim()) {
      if (!newName) {
        toast("نام نمی‌تواند خالی باشد", "error");
        return;
      }
      try {
        await api.setUserName(me.identity || me.phone || me.email || "", newName);
        await refreshMe();
      } catch (e) {
        toast(e instanceof Error ? e.message : "نام ذخیره نشد", "error");
        return;
      }
    }
    if (aiPersist) {
      try {
        const d = await api.patchUserSettings({ ai_provider: provider });
        setAiProvider(d.ai_provider);
      } catch (e) {
        toast(e instanceof Error ? e.message : "ذخیره نشد", "error");
        return;
      }
    } else {
      setAiProvider(provider);
      localStorage.setItem("inotion-ai-provider", provider);
    }
    setSettingsOpen(false);
    toast("تنظیمات ذخیره شد");
  };

  return (
    <div className="modal-veil" onClick={(e) => e.target === e.currentTarget && setSettingsOpen(false)}>
      <div className="modal glass-strong modal-sm" role="dialog" aria-modal="true">
        <div className="modal-head">
          <h3>تنظیمات</h3>
          <button className="icon-btn" onClick={() => setSettingsOpen(false)} aria-label="بستن">
            <Icon name="x" size={17} />
          </button>
        </div>
        <div className="modal-body">
          {me?.logged_in && (
            <label className="field">
              <span className="field-label">نام نمایشی</span>
              <input
                className="input"
                type="text"
                maxLength={120}
                placeholder="نام و نام خانوادگی"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
              />
            </label>
          )}
          <span className="field-label">مدل هوش مصنوعی دستیار</span>
          <div className="model-picker">
            <button
              className={`model-card ${provider === "deepseek" ? "selected" : ""}`}
              onClick={() => setProvider("deepseek")}
            >
              <b>دیپ‌سیک</b>
              <small>پیش‌فرض · سریع و اقتصادی</small>
            </button>
            <button
              className={`model-card ${provider === "openai" ? "selected" : ""}`}
              onClick={() => setProvider("openai")}
            >
              <b>اوپن‌ای</b>
              <small>جی‌پی‌تی‌۴و مینی</small>
            </button>
          </div>
          <p className="modal-hint">
            {aiPersist
              ? "این انتخاب برای حساب شما روی سرور ذخیره می‌شود."
              : "بدون ورود به حساب، انتخاب فقط روی همین مرورگر می‌ماند."}
          </p>

          <div className="settings-extra">
            <span className="field-label">رنگ پایه داشبورد</span>
            <div className="accent-picker" role="listbox" aria-label="رنگ پایه">
              {ACCENT_OPTIONS.map((o) => (
                <button
                  key={o.id}
                  type="button"
                  role="option"
                  aria-selected={accent === o.id}
                  className={`accent-swatch ${accent === o.id ? "selected" : ""}`}
                  style={{ background: o.swatch }}
                  title={o.label}
                  aria-label={`رنگ ${o.label}`}
                  onClick={() => setAccent(o.id)}
                >
                  {accent === o.id && <Icon name="check" size={14} />}
                </button>
              ))}
            </div>
            <p className="accent-current">{ACCENT_OPTIONS.find((o) => o.id === accent)?.label}</p>
            <p className="modal-hint">رنگ پایه فقط روی همین مرورگر ذخیره می‌شود.</p>
          </div>

          <div className="settings-extra">
            <span className="field-label">پس‌زمینه</span>
            <div className="bg-picker">
              {BG_OPTIONS.map((o, i) => (
                <button
                  key={o.id}
                  className={`bg-option ${bg === o.id ? "selected" : ""}`}
                  onClick={() => setBg(o.id)}
                  aria-label={o.id === "default" ? "پس‌زمینه پیش‌فرض" : `پس‌زمینه ${faNum(i)}`}
                >
                  {o.id === "default" ? (
                    <span className="bg-thumb bg-thumb-default" />
                  ) : (
                    <span
                      className="bg-thumb"
                      style={{
                        backgroundImage: `url(${import.meta.env.BASE_URL}bg/${o.id}.jpg)`,
                      }}
                    />
                  )}
                  {bg === o.id && (
                    <span className="bg-check">
                      <Icon name="check" size={12} />
                    </span>
                  )}
                </button>
              ))}
            </div>
            <p className="modal-hint">پس‌زمینه فقط روی همین مرورگر ذخیره می‌شود.</p>
          </div>

          <div className="settings-extra mobile-only">
            <button
              className="btn btn-glass btn-full"
              onClick={() => {
                toggleTheme();
              }}
            >
              <Icon name="moon" size={15} />
              تغییر تم روشن و تاریک
            </button>
            {me?.logged_in && (
              <a href="/api/auth/logout" className="btn btn-danger-ghost btn-full">
                <Icon name="logout" size={15} />
                خروج از حساب
              </a>
            )}
          </div>
        </div>
        <div className="modal-foot">
          <button className="btn btn-primary" onClick={save}>
            <Icon name="check" size={15} />
            ذخیره
          </button>
          <button className="btn btn-ghost" onClick={() => setSettingsOpen(false)}>انصراف</button>
        </div>
      </div>
    </div>
  );
}
