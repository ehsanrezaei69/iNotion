/** مدیریت وضعیت سراسری آینوشن */
import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
  type ReactNode,
} from "react";
import { api, ApiError } from "./api";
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
}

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

  const stateRef = useRef({ view, currentBoardId, filters });
  stateRef.current = { view, currentBoardId, filters };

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
    async (v: ViewId, boardId: number | null, f: Filters): Promise<Task[]> => {
      try {
        if (v === "board") {
          if (!boardId) return [];
          const hasFilter = Object.values(f).some((x) => x !== "");
          return hasFilter ? await api.filterTasks(f, boardId) : await api.boardTasks(boardId);
        }
        if (v === "inbox") return await api.inboxTasks();
        if (v === "today") return await api.todayTasks();
        if (v === "upcoming") return await api.upcomingTasks(21);
        if (v === "mine") return await api.myTasks();
        return await api.filterTasks(f, boardId);
      } catch {
        return [];
      }
    },
    [],
  );

  const refresh = useCallback(async () => {
    const { view: v, currentBoardId: b, filters: f } = stateRef.current;
    if (v === "attendance") return;
    setTasks(await fetchTasks(v, b, f));
  }, [fetchTasks]);

  const loadTags = useCallback(async (boardId: number | null) => {
    if (!boardId) {
      setTags([]);
      return;
    }
    try {
      setTags(await api.boardTags(boardId));
    } catch {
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
    if (!boardId) {
      setColumns(DEFAULT_COLUMNS);
      return;
    }
    try {
      const list = await api.boardColumns(boardId);
      setColumns(list.length ? list : DEFAULT_COLUMNS);
    } catch {
      setColumns(DEFAULT_COLUMNS);
    }
  }, []);

  const refreshBoards = useCallback(async () => {
    try {
      const list = await api.listBoards();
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
        await loadTags(active);
        await loadColumns(active);
      }
      /* همگام‌سازی تسک‌ها پس از تعیین برد — رفع باگ برد خالی در بارگذاری اولیه */
      const { view: v, currentBoardId: b, filters: f } = stateRef.current;
      if (v !== "attendance") {
        setTasks(await fetchTasks(v, b, f));
      }
    } catch {
      /* silent */
    }
  }, [loadTags, loadColumns, fetchTasks]);

  const setView = useCallback(
    (v: ViewId) => {
      setViewState(v);
      stateRef.current.view = v;
      void fetchTasks(v, stateRef.current.currentBoardId, stateRef.current.filters).then(setTasks);
    },
    [fetchTasks],
  );

  const setBoard = useCallback(
    (id: number) => {
      setCurrentBoardId(id);
      stateRef.current.currentBoardId = id;
      void loadColumns(id);
      void loadTags(id);
      void fetchTasks(stateRef.current.view, id, stateRef.current.filters).then(setTasks);
    },
    [fetchTasks, loadTags, loadColumns],
  );

  const reloadColumns = useCallback(async () => {
    await loadColumns(stateRef.current.currentBoardId);
  }, [loadColumns]);

  const setFilters = useCallback(
    (f: Partial<Filters>) => {
      setFiltersState((prev) => {
        const next = { ...prev, ...f };
        stateRef.current.filters = next;
        void fetchTasks(stateRef.current.view, stateRef.current.currentBoardId, next).then(setTasks);
        return next;
      });
    },
    [fetchTasks],
  );

  const clearFilters = useCallback(() => {
    setFiltersState(EMPTY_FILTERS);
    stateRef.current.filters = EMPTY_FILTERS;
    void fetchTasks(stateRef.current.view, stateRef.current.currentBoardId, EMPTY_FILTERS).then(
      setTasks,
    );
  }, [fetchTasks]);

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

  const afterLogin = useCallback(async () => {
    setLoggedIn(true);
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

  /* ── بوت ── */
  useEffect(() => {
    (async () => {
      try {
        await api.health();
        try {
          await api.listBoards();
          await afterLogin();
        } catch (e) {
          if (e instanceof ApiError && e.status === 401) {
            setLoggedIn(false);
          } else {
            await afterLogin();
          }
        }
      } catch {
        setLoggedIn(false);
      } finally {
        setBooted(true);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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

  const openNewTask = useCallback(() => {
    if (!stateRef.current.currentBoardId) {
      toast("اول یک برد انتخاب کنید", "error");
      return;
    }
    setTaskModal({ mode: "new" });
  }, [toast]);

  const closeTaskModal = useCallback(() => setTaskModal(null), []);

  const value = useMemo(
    () => ({
      booted, loggedIn, me, isAdmin, boards, columns, currentBoardId, view, tasks, filters, tags,
      theme, density, bg, accent, agentOpen, aiProvider, aiPersist, inbox, stats, attCache,
      taskModal, newBoardOpen, shareOpen, settingsOpen, paletteOpen, mobileBoardsOpen, kanbanTab, toasts,
      toast, setView, setBoard, setFilters, clearFilters, refresh, refreshBoards, reloadColumns,
      toggleTheme, toggleDensity, setBg, setAccent, setAgentOpen, setAiProvider, setAiPersist,
      openTask, openNewTask, closeTaskModal, setNewBoardOpen, setShareOpen,
      setSettingsOpen, setPaletteOpen, setMobileBoardsOpen, setKanbanTab, setAttCache, setIsAdmin,
      loadInbox, loadStats, reloadSettings, afterLogin, setTasks,
    }),
    [
      booted, loggedIn, me, isAdmin, boards, columns, currentBoardId, view, tasks, filters, tags,
      theme, density, bg, accent, agentOpen, aiProvider, aiPersist, inbox, stats, attCache,
      taskModal, newBoardOpen, shareOpen, settingsOpen, paletteOpen, mobileBoardsOpen, kanbanTab, toasts,
      toast, setView, setBoard, setFilters, clearFilters, refresh, refreshBoards, reloadColumns,
      toggleTheme, toggleDensity, setBg, setAccent, setAgentOpen, openTask, openNewTask, closeTaskModal,
      loadInbox, loadStats, reloadSettings, afterLogin,
    ],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppState & AppActions {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp خارج از Provider");
  return v;
}
