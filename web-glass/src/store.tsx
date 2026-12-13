/** مدیریت وضعیت سراسری آینوشن */
import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
  type ReactNode,
} from "react";
import {
  api, ApiError, NET_STATUS_EVENT, NETWORK_DOWN_MSG, SESSION_EXPIRED_EVENT, SESSION_EXPIRED_MSG,
  isAbortError, isNetDown, isNetworkError,
} from "./api";
import type {
  AiProvider, AttendanceMe, Board, BoardColumn, DailyStats, Filters, InboxData, MeResponse,
  Tag, Task, TaskStatus, ViewId,
} from "./types";
import { faDateTime } from "./utils/fa";

export interface Toast {
  id: number;
  msg: string;
  type: "success" | "error" | "info";
}

export interface TaskModalState {
  mode: "new" | "edit";
  taskId?: number;
  boardId?: number;
}

interface AppState {
  booted: boolean;
  loggedIn: boolean;
  me: MeResponse | null;
  isAdmin: boolean;
  boards: Board[];
  columns: BoardColumn[];
  currentBoardId: number | null;
  view: ViewId;
  tasks: Task[];
  filters: Filters;
  tags: Tag[];
  theme: "light" | "dark";
  density: "comfortable" | "compact";
  bg: string;
  accent: string;
  agentOpen: boolean;
  aiProvider: AiProvider;
  aiPersist: boolean;
  inbox: InboxData | null;
  stats: DailyStats | null;
  attCache: AttendanceMe | null;
  taskModal: TaskModalState | null;
  newBoardOpen: boolean;
  shareOpen: boolean;
  settingsOpen: boolean;
  paletteOpen: boolean;
  mobileBoardsOpen: boolean;
  kanbanTab: TaskStatus;
  toasts: Toast[];
  /** سرور از دسترس خارج است (خطای شبکه) — داده‌ها حفظ می‌شوند */
  netDown: boolean;
  /** در حال تلاش دوباره برای اتصال */
  retrying: boolean;
  /** پیام روی صفحهٔ ورود (مثلاً انقضای نشست) */
  authNotice: string;
  /** خطای راه‌اندازی (سرور در دسترس نبود) — به جای صفحهٔ ورود نمایش داده می‌شود */
  bootError: string;
  /** برد فعلی برای کاربر فقط‌مشاهده است (role === "viewer") */
  readOnly: boolean;
}

interface AppActions {
  toast: (msg: string, type?: Toast["type"], duration?: number) => void;
  setView: (v: ViewId) => void;
  setBoard: (id: number) => void;
  setFilters: (f: Partial<Filters>) => void;
  clearFilters: () => void;
  refresh: () => Promise<void>;
  refreshBoards: () => Promise<void>;
  reloadColumns: () => Promise<void>;
  toggleTheme: () => void;
  toggleDensity: () => void;
  setBg: (v: string) => void;
  setAccent: (v: string) => void;
  setAgentOpen: (v: boolean | ((p: boolean) => boolean)) => void;
  setAiProvider: (p: AiProvider) => void;
  setAiPersist: (v: boolean) => void;
  openTask: (taskId: number, boardId?: number | null) => void;
  openNewTask: () => void;
  closeTaskModal: () => void;
  setNewBoardOpen: (v: boolean) => void;
  setShareOpen: (v: boolean) => void;
  setSettingsOpen: (v: boolean) => void;
  setPaletteOpen: (v: boolean) => void;
  setMobileBoardsOpen: (v: boolean) => void;
  setKanbanTab: (v: TaskStatus) => void;
  setAttCache: (a: AttendanceMe | null) => void;
  setIsAdmin: (v: boolean) => void;
  setTasks: (t: Task[]) => void;
  loadInbox: () => Promise<void>;
  loadStats: () => Promise<void>;
  reloadSettings: () => Promise<void>;
  afterLogin: () => Promise<void>;
  /** پروفایل (/api/auth/me) را دوباره بخوان؛ مثلاً بعد از تغییر نام */
  refreshMe: () => Promise<void>;
  retryConnection: () => Promise<void>;
  /** آیا کاربر روی این برد اجازهٔ نوشتن دارد؟ (برد ناشناخته/بدون role → بله) */
  canEditBoard: (boardId?: number | null) => boolean;
}

export const READ_ONLY_MSG = "دسترسی شما به این برد فقط مشاهده است";

const Ctx = createContext<(AppState & AppActions) | null>(null);

const DEFAULT_COLUMNS: BoardColumn[] = [
  { key: "todo", title: "باید انجام شود", position: 0, is_done: false, task_count: 0, color: "#6d5ce7" },
  { key: "doing", title: "در حال انجام", position: 1, is_done: false, task_count: 0, color: "#e8a13c" },
  { key: "done", title: "انجام شده", position: 2, is_done: true, task_count: 0, color: "#22b573" },
];

const EMPTY_FILTERS: Filters = {
  q: "", status: "", priority: "", tag: "", due_after: "", due_before: "",
};

let toastSeq = 1;

/** خطای گذرا: داده‌های فعلی دور ریخته نشود */
function isTransient(e: unknown): boolean {
  return (
    isNetworkError(e) ||
    (e instanceof ApiError && (e.status === 401 || e.status === 429 || e.status >= 500))
  );
}

/** کلید زمینهٔ فهرست تسک‌ها؛ تغییر آن یعنی داده‌های قبلی متعلق به نمای دیگری است */
function tasksCtxKey(v: ViewId, boardId: number | null): string {
  const boardless = v === "inbox" || v === "today" || v === "upcoming" || v === "mine";
  return `${v}|${boardless ? "" : boardId ?? ""}`;
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [booted, setBooted] = useState(false);
  const [loggedIn, setLoggedIn] = useState(false);
  const [me, setMe] = useState<MeResponse | null>(null);
  const [isAdmin, setIsAdmin] = useState(false);
  const [boards, setBoards] = useState<Board[]>([]);
  const [columns, setColumns] = useState<BoardColumn[]>(DEFAULT_COLUMNS);
  const [currentBoardId, setCurrentBoardId] = useState<number | null>(null);
  const [view, setViewState] = useState<ViewId>("board");
  const [tasks, setTasks] = useState<Task[]>([]);
  const [filters, setFiltersState] = useState<Filters>(EMPTY_FILTERS);
  const [tags, setTags] = useState<Tag[]>([]);
  const [theme, setTheme] = useState<"light" | "dark">(
    () => (localStorage.getItem("inotion-theme") as "light" | "dark") || "light",
  );
  const [density, setDensity] = useState<"comfortable" | "compact">("comfortable");
  const [bg, setBgState] = useState<string>(
    () => localStorage.getItem("inotion-bg") || "default",
  );
  const [accent, setAccentState] = useState<string>(
    () => localStorage.getItem("inotion-accent") || "blue",
  );
  const [agentOpen, setAgentOpen] = useState<boolean>(
    () => window.innerWidth >= 1100 && localStorage.getItem("inotion-agent") !== "0",
  );
  const [aiProvider, setAiProvider] = useState<AiProvider>("deepseek");
  const [aiPersist, setAiPersist] = useState(false);
  const [inbox, setInbox] = useState<InboxData | null>(null);
  const [stats, setStats] = useState<DailyStats | null>(null);
  const [attCache, setAttCache] = useState<AttendanceMe | null>(null);
  const [taskModal, setTaskModal] = useState<TaskModalState | null>(null);
  const [newBoardOpen, setNewBoardOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [mobileBoardsOpen, setMobileBoardsOpen] = useState(false);
  const [kanbanTab, setKanbanTab] = useState<TaskStatus>("todo");
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [netDown, setNetDownState] = useState<boolean>(() => isNetDown());
  const [retrying, setRetrying] = useState(false);
  const [authNotice, setAuthNotice] = useState("");
  const [bootError, setBootError] = useState("");

  const stateRef = useRef({ view, currentBoardId, filters });
  stateRef.current = { view, currentBoardId, filters };
  const loggedInRef = useRef(loggedIn);
  loggedInRef.current = loggedIn;

  /* شمارنده/لغوکنندهٔ درخواست‌ها: پاسخ کند و قدیمی نمای فعلی را بازنویسی نکند */
  const taskSeq = useRef(0);
  const taskAbort = useRef<AbortController | null>(null);
  const shownTasksKey = useRef("");
  /* آخرین فهرست موفق هر نما/برد/فیلتر — برای نمایش هنگام قطعی اتصال */
  const tasksCache = useRef(new Map<string, Task[]>());
  const colSeq = useRef(0);
  const colBoard = useRef<number | null>(null);
  const tagSeq = useRef(0);
  const tagBoard = useRef<number | null>(null);

  /* ── تم ── */
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("inotion-theme", theme);
  }, [theme]);
  useEffect(() => {
    document.documentElement.setAttribute("data-density", density);
  }, [density]);
  useEffect(() => {
    document.documentElement.setAttribute("data-accent", accent);
    localStorage.setItem("inotion-accent", accent);
  }, [accent]);
  useEffect(() => {
    localStorage.setItem("inotion-agent", agentOpen ? "1" : "0");
  }, [agentOpen]);

  const toast = useCallback((msg: string, type: Toast["type"] = "success", duration = 3500) => {
    const id = toastSeq++;
    setToasts((t) => [...t, { id, msg, type }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), duration);
  }, []);

  /* ── بارگذاری تسک‌ها بر اساس نمای فعلی ── */
  const fetchTasks = useCallback(
    async (v: ViewId, boardId: number | null, f: Filters, signal?: AbortSignal): Promise<Task[]> => {
      if (v === "board") {
        if (!boardId) return [];
        const hasFilter = Object.values(f).some((x) => x !== "");
        return hasFilter ? api.filterTasks(f, boardId, signal) : api.boardTasks(boardId, signal);
      }
      if (v === "inbox") return api.inboxTasks(signal);
      if (v === "today") return api.todayTasks(signal);
      if (v === "upcoming") return api.upcomingTasks(21, signal);
      if (v === "mine") return api.myTasks(signal);
      return api.filterTasks(f, boardId, signal);
    },
    [],
  );

  /**
   * فقط پاسخ آخرین درخواست اعمال می‌شود (درخواست قبلی abort می‌شود).
   * خطای گذرا (شبکه/429/5xx/401): آخرین دادهٔ موفق همان نما (از کش) یا داده‌های فعلی حفظ می‌شود.
   */
  const loadTasks = useCallback(
    async (v: ViewId, boardId: number | null, f: Filters) => {
      const seq = ++taskSeq.current;
      taskAbort.current?.abort();
      const ctrl = new AbortController();
      taskAbort.current = ctrl;
      const key = tasksCtxKey(v, boardId);
      const cacheKey = `${key}|${JSON.stringify(f)}`;
      try {
        const list = await fetchTasks(v, boardId, f, ctrl.signal);
        if (seq !== taskSeq.current) return;
        shownTasksKey.current = key;
        const cache = tasksCache.current;
        cache.delete(cacheKey);
        cache.set(cacheKey, list);
        if (cache.size > 30) {
          const oldest = cache.keys().next().value;
          if (oldest !== undefined) cache.delete(oldest);
        }
        setTasks(list);
      } catch (e) {
        if (seq !== taskSeq.current || isAbortError(e)) return;
        const transient = isTransient(e);
        const cached = transient ? tasksCache.current.get(cacheKey) : undefined;
        if (cached) {
          shownTasksKey.current = key;
          setTasks(cached);
        } else if (!(transient && shownTasksKey.current === key)) {
          /* نمای دیگری بود یا داده واقعاً در دسترس نیست (403/404) */
          shownTasksKey.current = key;
          setTasks([]);
        }
        if (e instanceof ApiError && !e.network && e.status !== 401) toast(e.message, "error");
      } finally {
        if (taskAbort.current === ctrl) taskAbort.current = null;
      }
    },
    [fetchTasks, toast],
  );

  const refresh = useCallback(async () => {
    const { view: v, currentBoardId: b, filters: f } = stateRef.current;
    if (v === "attendance") return;
    await loadTasks(v, b, f);
  }, [loadTasks]);

  const loadTags = useCallback(async (boardId: number | null) => {
    const seq = ++tagSeq.current;
    if (!boardId) {
      tagBoard.current = null;
      setTags([]);
      return;
    }
    try {
      const list = await api.boardTags(boardId);
      if (seq !== tagSeq.current) return;
      tagBoard.current = boardId;
      setTags(list);
    } catch (e) {
      if (seq !== tagSeq.current) return;
      if (isTransient(e) && tagBoard.current === boardId) return;
      tagBoard.current = boardId;
      setTags([]);
    }
  }, []);

  const loadInbox = useCallback(async () => {
    try {
      setInbox(await api.inbox());
    } catch {
      /* silent */
    }
  }, []);

  const loadStats = useCallback(async () => {
    try {
      setStats(await api.dailyStats());
    } catch {
      /* silent */
    }
  }, []);

  const loadColumns = useCallback(async (boardId: number | null) => {
    const seq = ++colSeq.current;
    if (!boardId) {
      colBoard.current = null;
      setColumns(DEFAULT_COLUMNS);
      return;
    }
    try {
      const list = await api.boardColumns(boardId);
      if (seq !== colSeq.current) return;
      colBoard.current = boardId;
      setColumns(list.length ? list : DEFAULT_COLUMNS);
    } catch (e) {
      if (seq !== colSeq.current) return;
      /* ستون‌های همان برد را با خطای گذرا دور نریز */
      if (isTransient(e) && colBoard.current === boardId) return;
      colBoard.current = boardId;
      setColumns(DEFAULT_COLUMNS);
    }
  }, []);

  const refreshBoards = useCallback(async () => {
    let list: Board[];
    try {
      list = await api.listBoards();
    } catch {
      /* بردهای فعلی حفظ می‌شوند */
      return;
    }
    setBoards(list);
    const cur = stateRef.current.currentBoardId;
    const active = list.length && (!cur || !list.some((b) => Number(b.id) === Number(cur)))
      ? list[0].id
      : cur;
    if (list.length && active && active !== cur) {
      setCurrentBoardId(active);
      stateRef.current.currentBoardId = active;
    }
    if (active) {
      await Promise.all([loadTags(active), loadColumns(active)]);
    }
    /* همگام‌سازی تسک‌ها پس از تعیین برد — رفع باگ برد خالی در بارگذاری اولیه */
    const { view: v, currentBoardId: b, filters: f } = stateRef.current;
    if (v !== "attendance") {
      await loadTasks(v, b, f);
    }
  }, [loadTags, loadColumns, loadTasks]);

  const setView = useCallback(
    (v: ViewId) => {
      setViewState(v);
      stateRef.current.view = v;
      void loadTasks(v, stateRef.current.currentBoardId, stateRef.current.filters);
    },
    [loadTasks],
  );

  const setBoard = useCallback(
    (id: number) => {
      setCurrentBoardId(id);
      stateRef.current.currentBoardId = id;
      void loadColumns(id);
      void loadTags(id);
      void loadTasks(stateRef.current.view, id, stateRef.current.filters);
    },
    [loadTasks, loadTags, loadColumns],
  );

  const reloadColumns = useCallback(async () => {
    await loadColumns(stateRef.current.currentBoardId);
  }, [loadColumns]);

  const setFilters = useCallback(
    (f: Partial<Filters>) => {
      const next = { ...stateRef.current.filters, ...f };
      stateRef.current.filters = next;
      setFiltersState(next);
      void loadTasks(stateRef.current.view, stateRef.current.currentBoardId, next);
    },
    [loadTasks],
  );

  const clearFilters = useCallback(() => {
    setFiltersState(EMPTY_FILTERS);
    stateRef.current.filters = EMPTY_FILTERS;
    void loadTasks(stateRef.current.view, stateRef.current.currentBoardId, EMPTY_FILTERS);
  }, [loadTasks]);

  /* ── ورود ── */
  const reloadSettings = useCallback(async () => {
    try {
      const s = await api.userSettings();
      setAiPersist(Boolean(s.persist_available));
      if (s.persist_available) {
        setAiProvider(s.ai_provider === "openai" ? "openai" : "deepseek");
        if (s.theme === "light" || s.theme === "dark") setTheme(s.theme);
        if (s.accent) setAccentState(s.accent);
        if (s.density === "comfortable" || s.density === "compact") setDensity(s.density);
        if (s.bg) {
          setBgState(s.bg);
          localStorage.setItem("inotion-bg", s.bg);
        }
      } else {
        const ls = localStorage.getItem("inotion-ai-provider");
        setAiProvider(
          ls === "openai" || ls === "deepseek"
            ? ls
            : s.ai_provider === "openai"
              ? "openai"
              : "deepseek",
        );
      }
    } catch {
      /* silent */
    }
  }, []);

  const refreshMe = useCallback(async () => {
    const d = await api.me();
    setMe(d);
    setIsAdmin(Boolean(d.is_admin));
  }, []);

  const afterLogin = useCallback(async () => {
    loggedInRef.current = true;
    setLoggedIn(true);
    setAuthNotice("");
    setBootError("");
    try {
      const d = await api.me();
      setMe(d);
      setIsAdmin(Boolean(d.is_admin));
    } catch {
      /* silent */
    }
    await refreshBoards();
    void loadInbox();
    void loadStats();
    await reloadSettings();
    try {
      setAttCache(await api.attendanceMe());
    } catch {
      /* کاربر بدون ماژول حضور */
    }
    if (typeof Notification !== "undefined" && Notification.permission === "default") {
      void Notification.requestPermission();
    }
  }, [refreshBoards, loadInbox, loadStats, reloadSettings]);

  /* ── بوت ──
   * خطای شبکه/سرور در راه‌اندازی کاربر را «خارج» نمی‌کند؛ صفحهٔ «اتصال برقرار نیست» با تلاش دوباره
   * نمایش داده می‌شود. فقط 401 واقعی به صفحهٔ ورود می‌برد. */
  const booting = useRef(false);
  const boot = useCallback(async () => {
    if (booting.current) return;
    booting.current = true;
    try {
      try {
        await api.health();
      } catch (e) {
        setBootError(e instanceof ApiError ? e.message : NETWORK_DOWN_MSG);
        return;
      }
      try {
        await api.listBoards();
        await afterLogin();
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          setBootError("");
          setLoggedIn(false);
        } else if (isNetworkError(e)) {
          setBootError(NETWORK_DOWN_MSG);
        } else {
          await afterLogin();
        }
      }
    } finally {
      booting.current = false;
      setBooted(true);
    }
  }, [afterLogin]);

  useEffect(() => {
    void boot();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /* ── انقضای نشست: بازگشت به صفحهٔ ورود با پیام ── */
  useEffect(() => {
    const onExpired = () => {
      if (!loggedInRef.current) return;
      loggedInRef.current = false;
      taskAbort.current?.abort();
      setLoggedIn(false);
      setAuthNotice(SESSION_EXPIRED_MSG);
      setMe(null);
      setIsAdmin(false);
      setTaskModal(null);
      setNewBoardOpen(false);
      setShareOpen(false);
      setSettingsOpen(false);
      setPaletteOpen(false);
      setMobileBoardsOpen(false);
      /* داده‌های حساب قبلی پیش از ورود دوباره نمایش داده نشود */
      setBoards([]);
      setTasks([]);
      shownTasksKey.current = "";
      tasksCache.current.clear();
      setInbox(null);
      setStats(null);
      setAttCache(null);
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired);
  }, []);

  /* ── وضعیت اتصال: بنر دائمی، بدون خروج و بدون پاک شدن داده ── */
  const recoverRef = useRef<() => Promise<void>>(async () => {});
  recoverRef.current = async () => {
    if (bootError || !booted) {
      await boot();
      return;
    }
    if (!loggedInRef.current) return;
    await refreshBoards();
    void loadInbox();
    void loadStats();
  };

  useEffect(() => {
    const onNet = (e: Event) => {
      const down = Boolean((e as CustomEvent<{ down: boolean }>).detail?.down);
      setNetDownState(down);
      /* اتصال برگشت: داده‌ها را تازه کن */
      if (!down) void recoverRef.current();
    };
    window.addEventListener(NET_STATUS_EVENT, onNet);
    return () => window.removeEventListener(NET_STATUS_EVENT, onNet);
  }, []);

  /* تا وقتی قطع است (یا راه‌اندازی ناموفق بوده)، هر ۱۵ ثانیه و هنگام online شدن مرورگر دوباره بسنج */
  useEffect(() => {
    if (!netDown && !bootError) return;
    const ping = () => {
      if (bootError) void boot();
      else void api.health().catch(() => {});
    };
    const t = window.setInterval(ping, 15000);
    window.addEventListener("online", ping);
    return () => {
      window.clearInterval(t);
      window.removeEventListener("online", ping);
    };
  }, [netDown, bootError, boot]);

  const retryConnection = useCallback(async () => {
    setRetrying(true);
    try {
      if (bootError) {
        await boot();
        return;
      }
      await api.health();
      /* اگر قبلاً قطع نبود، رویداد بازگشت نمی‌آید؛ خودمان تازه کنیم */
      if (!netDown) await recoverRef.current();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : NETWORK_DOWN_MSG, "error", 5000);
    } finally {
      setRetrying(false);
    }
  }, [bootError, boot, netDown, toast]);

  /* ── پولینگ یادآورها و اعلان‌ها ── */
  useEffect(() => {
    if (!loggedIn) return;
    const seen = new Set<number>();
    const fire = (r: { id: number; task_title: string; remind_at: string }) => {
      if (seen.has(r.id)) return;
      seen.add(r.id);
      const when = faDateTime(r.remind_at);
      if (typeof Notification !== "undefined" && Notification.permission === "granted") {
        try {
          new Notification(`آینوشن — یادآور: ${r.task_title}`, {
            body: when,
            tag: `inotion-reminder-${r.id}`,
            lang: "fa",
            requireInteraction: true,
          });
        } catch {
          /* برخی مرورگرها Notification را در iframe محدود می‌کنند */
        }
      }
      toast(`یادآور: ${r.task_title} — ${when}`, "info", 10000);
    };
    const pollReminders = async () => {
      try {
        const due = await api.dueReminders();
        due.forEach(fire);
      } catch {
        /* silent */
      }
    };
    void pollReminders();
    const t1 = window.setInterval(pollReminders, 20000);
    const t2 = window.setInterval(() => void loadInbox(), 120000);
    const onVis = () => {
      if (document.visibilityState === "visible") void pollReminders();
    };
    document.addEventListener("visibilitychange", onVis);
    window.addEventListener("focus", pollReminders);
    return () => {
      window.clearInterval(t1);
      window.clearInterval(t2);
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("focus", pollReminders);
    };
  }, [loggedIn, loadInbox, toast]);

  const toggleTheme = useCallback(
    () => setTheme((t) => (t === "dark" ? "light" : "dark")),
    [],
  );
  const toggleDensity = useCallback(
    () => setDensity((d) => (d === "compact" ? "comfortable" : "compact")),
    [],
  );
  const setBg = useCallback((v: string) => {
    setBgState(v);
    localStorage.setItem("inotion-bg", v);
  }, []);
  const setAccent = useCallback((v: string) => {
    setAccentState(v);
  }, []);

  const openTask = useCallback((taskId: number, boardId?: number | null) => {
    const cached = stateRef.current && tasks.find((t) => t.id === taskId);
    const resolved = boardId || cached?.board_id || stateRef.current.currentBoardId;
    if (!resolved) return;
    setTaskModal({ mode: "edit", taskId, boardId: resolved });
  }, [tasks]);

  const canEditBoard = useCallback(
    (boardId?: number | null) => {
      if (!boardId) return true;
      const b = boards.find((x) => Number(x.id) === Number(boardId));
      return !b || b.role !== "viewer";
    },
    [boards],
  );
  const readOnly = !canEditBoard(currentBoardId);

  const openNewTask = useCallback(() => {
    if (!stateRef.current.currentBoardId) {
      toast("اول یک برد انتخاب کنید", "error");
      return;
    }
    if (!canEditBoard(stateRef.current.currentBoardId)) {
      toast(READ_ONLY_MSG, "info");
      return;
    }
    setTaskModal({ mode: "new" });
  }, [toast, canEditBoard]);

  const closeTaskModal = useCallback(() => setTaskModal(null), []);

  const value = useMemo(
    () => ({
      booted, loggedIn, me, isAdmin, boards, columns, currentBoardId, view, tasks, filters, tags,
      theme, density, bg, accent, agentOpen, aiProvider, aiPersist, inbox, stats, attCache,
      taskModal, newBoardOpen, shareOpen, settingsOpen, paletteOpen, mobileBoardsOpen, kanbanTab, toasts,
      netDown, retrying, authNotice, bootError, readOnly,
      toast, setView, setBoard, setFilters, clearFilters, refresh, refreshBoards, reloadColumns,
      toggleTheme, toggleDensity, setBg, setAccent, setAgentOpen, setAiProvider, setAiPersist,
      openTask, openNewTask, closeTaskModal, setNewBoardOpen, setShareOpen,
      setSettingsOpen, setPaletteOpen, setMobileBoardsOpen, setKanbanTab, setAttCache, setIsAdmin,
      loadInbox, loadStats, reloadSettings, afterLogin, refreshMe, setTasks, retryConnection, canEditBoard,
    }),
    [
      booted, loggedIn, me, isAdmin, boards, columns, currentBoardId, view, tasks, filters, tags,
      theme, density, bg, accent, agentOpen, aiProvider, aiPersist, inbox, stats, attCache,
      taskModal, newBoardOpen, shareOpen, settingsOpen, paletteOpen, mobileBoardsOpen, kanbanTab, toasts,
      netDown, retrying, authNotice, bootError, readOnly,
      toast, setView, setBoard, setFilters, clearFilters, refresh, refreshBoards, reloadColumns,
      toggleTheme, toggleDensity, setBg, setAccent, setAgentOpen, openTask, openNewTask, closeTaskModal,
      loadInbox, loadStats, reloadSettings, afterLogin, refreshMe, retryConnection, canEditBoard,
    ],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppState & AppActions {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp خارج از Provider");
  return v;
}
