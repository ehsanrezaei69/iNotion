/** لایه دسترسی به API بک‌اند آینوشن */
import type {
  AgentMessage, AiProvider, AttAdminDay, AttAdminMonth, AttMonth, Attachment, AttendanceMe, BoardColumn,
  AuthMethods, Board, BoardMember, Comment, ActivityItem, DailyStats, DashboardTask, Filters,
  InboxData, LateRuleDay, LateRulePerson, MeResponse, Priority, Recurrence, Subtask, Tag, Task, TaskStatus,
  TimeLog, TimeLogSummary, UserSearchResult, UserSettings,
} from "./types";

/* ── رویدادهای سراسری اتصال و نشست ── */
export const SESSION_EXPIRED_EVENT = "inotion:session-expired";
export const NET_STATUS_EVENT = "inotion:net-status";
export const SESSION_EXPIRED_MSG = "نشست شما منقضی شده؛ دوباره وارد شوید";
export const NETWORK_DOWN_MSG =
  "اتصال به سرور برقرار نیست. اگر VPN روشن است، آن را خاموش کنید یا دامنهٔ a1pardis.ir را در VPN مستقیم (Direct) کنید.";

export class ApiError extends Error {
  /** کد HTTP؛ صفر یعنی پاسخی از سرور نرسید */
  status: number;
  /** متن خام detail سرور */
  detail: string;
  /** خطای شبکه (Failed to fetch) — سرور در دسترس نبود */
  network: boolean;
  constructor(status: number, detail: string, message?: string, network = false) {
    super(message ?? friendlyError(status, detail));
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.network = network;
  }
}

const PERSIAN_RE = /[؀-ۿ]/;
const RATE_LIMIT_MSG = "تعداد درخواست‌ها زیاد است؛ کمی صبر کنید و دوباره تلاش کنید";
const KNOWN_DETAILS: [RegExp, string][] = [
  [/too soon/i, "کد قبلی همین الان فرستاده شده؛ کمی صبر کنید و دوباره درخواست دهید"],
  [/too many|rate.?limit/i, RATE_LIMIT_MSG],
  [/invalid iranian mobile/i, "شمارهٔ موبایل معتبر نیست"],
  [/phone not allowed/i, "این شماره اجازهٔ ورود ندارد"],
  [/email not allowed/i, "این ایمیل اجازهٔ ورود ندارد"],
  [/invalid email/i, "ایمیل معتبر نیست"],
  [/code expired/i, "کد منقضی شده؛ دوباره درخواست کد بدهید"],
  [/wrong code|invalid challenge/i, "کد واردشده درست نیست"],
  [/no code/i, "اول درخواست کد ورود بدهید"],
  [/invalid credentials/i, "ایمیل یا رمز عبور درست نیست"],
  [/login required|not authenticated/i, SESSION_EXPIRED_MSG],
  [/auth disabled|not enabled/i, "این روش ورود فعال نیست"],
  [/name is required/i, "نام کامل الزامی است"],
  [/board not found/i, "برد پیدا نشد یا به آن دسترسی ندارید"],
  [/read.?only|viewer/i, "دسترسی شما به این برد فقط مشاهده است"],
  [/email send failed/i, "ارسال ایمیل ناموفق بود؛ دوباره تلاش کنید"],
];

/** متن خطای فارسی برای نمایش؛ detail فارسی سرور دست‌نخورده نمایش داده می‌شود */
export function friendlyError(status: number, detail: string): string {
  const d = (detail || "").trim();
  if (status === 0) return NETWORK_DOWN_MSG;
  if (d && PERSIAN_RE.test(d)) return d;
  for (const [re, msg] of KNOWN_DETAILS) if (re.test(d)) return msg;
  if (status === 429) return RATE_LIMIT_MSG;
  if (status === 401) return SESSION_EXPIRED_MSG;
  if (status === 403) return "اجازهٔ این کار را ندارید؛ ممکن است دسترسی شما فقط مشاهده باشد";
  if (status === 404) return "مورد درخواستی پیدا نشد";
  if (status === 413) return "حجم فایل بیش از حد مجاز است";
  if (status === 422) return "اطلاعات ارسالی معتبر نیست";
  if (status === 400) return d ? `درخواست نامعتبر است (${d})` : "درخواست نامعتبر است";
  if (status === 502 || status === 503 || status === 504) {
    return "سرور موقتاً در دسترس نیست؛ کمی بعد دوباره تلاش کنید";
  }
  if (status >= 500) return "خطای سرور؛ کمی بعد دوباره تلاش کنید";
  return d || `خطای ${status}`;
}

export function isNetworkError(e: unknown): boolean {
  return e instanceof ApiError && e.network;
}

export function isAbortError(e: unknown): boolean {
  return (
    (typeof DOMException !== "undefined" && e instanceof DOMException && e.name === "AbortError") ||
    (e instanceof Error && e.name === "AbortError")
  );
}

/* وضعیت اتصال؛ رویداد فقط هنگام تغییر فرستاده می‌شود */
let netDown = false;
function setNetDown(down: boolean) {
  if (netDown === down) return;
  netDown = down;
  window.dispatchEvent(new CustomEvent(NET_STATUS_EVENT, { detail: { down } }));
}
export function isNetDown(): boolean {
  return netDown;
}

/** مسیرهای ورود: 401 آن‌ها یعنی «رمز/کد اشتباه»، نه انقضای نشست */
function isAuthEndpoint(url: string): boolean {
  return url.startsWith("/api/auth/");
}

/**
 * پیش از اعلام انقضای نشست با /api/auth/me (همیشه 200) تأیید می‌کنیم؛
 * چون برخی مسیرها (مثلاً حضور بدون هویت وقتی احراز هویت خاموش است) 401 می‌دهند بی‌آنکه نشستی منقضی شده باشد.
 * چند 401 همزمان فقط یک بررسی می‌سازند.
 */
let sessionCheck: Promise<void> | null = null;
function verifySessionExpired(): void {
  if (sessionCheck) return;
  sessionCheck = fetch("/api/auth/me", { credentials: "same-origin" })
    .then((r) => (r.ok ? r.json() : null))
    .then((me: { auth?: boolean; logged_in?: boolean } | null) => {
      if (me && me.auth !== false && me.logged_in === false) {
        window.dispatchEvent(new CustomEvent(SESSION_EXPIRED_EVENT));
      }
    })
    .catch(() => {
      /* شبکه: خروج نزن */
    })
    .finally(() => {
      sessionCheck = null;
    });
}

/** detail سرور به متن: رشته، یا شیء با message/detail، یا آرایهٔ خطای اعتبارسنجی FastAPI */
function detailText(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const first = detail[0] as { msg?: unknown } | undefined;
    if (first && typeof first.msg === "string") return first.msg;
  } else if (detail && typeof detail === "object") {
    const o = detail as Record<string, unknown>;
    for (const k of ["message", "detail", "msg", "error"]) {
      if (typeof o[k] === "string" && o[k]) return o[k] as string;
    }
  }
  return detail == null ? "" : JSON.stringify(detail);
}

async function readDetail(res: Response): Promise<string> {
  try {
    const d = await res.json();
    if (d?.detail != null) return detailText(d.detail);
  } catch {
    /* ignore */
  }
  return "";
}

/**
 * fetch مرکزی همهٔ درخواست‌های API:
 *  - خطای شبکه (TypeError: Failed to fetch) → ApiError شبکه + اعلام قطعی اتصال؛ کاربر خارج نمی‌شود
 *  - رسیدن هر پاسخ HTTP → اعلام برقراری اتصال
 *  - 401 روی مسیرهای غیر ورود → رویداد انقضای نشست
 *  - پاسخ غیر OK → ApiError با detail سرور
 */
export async function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(url, { credentials: "same-origin", ...init });
  } catch (e) {
    if (isAbortError(e)) throw e;
    setNetDown(true);
    throw new ApiError(0, e instanceof Error ? e.message : "network error", NETWORK_DOWN_MSG, true);
  }
  setNetDown(false);
  if (!res.ok) {
    const detail = await readDetail(res);
    if (res.status === 401 && !isAuthEndpoint(url)) verifySessionExpired();
    /* detail خالی (مثلاً 413 خود nginx با بدنهٔ HTML) → متن فارسی بر اساس کد وضعیت */
    throw new ApiError(res.status, detail);
  }
  return res;
}

async function req<T>(url: string, method = "GET", body?: unknown, signal?: AbortSignal): Promise<T> {
  const opts: RequestInit = { method, headers: {}, signal };
  if (body !== undefined) {
    (opts.headers as Record<string, string>)["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await apiFetch(url, opts);
  return res.json() as Promise<T>;
}

/**
 * لینک دانلود پیوست (کنترل دسترسی سمت سرور): download_url سرور اگر مسیر هم‌مبدأ /api/ باشد،
 * وگرنه مسیر استاندارد ساخته می‌شود (هرگز URL بیرونی یا javascript:).
 */
export function attachmentDownloadUrl(att: { id: number; download_url?: string | null }): string {
  const u = (att.download_url || "").trim();
  if (/^\/api\/attachments\/\d+\/download$/.test(u)) return u;
  return `/api/attachments/${encodeURIComponent(String(att.id))}/download`;
}

/* ── احراز هویت ── */
export const api = {
  health: () => req<{ status: string }>("/api/health"),
  authMethods: () => req<AuthMethods>("/api/auth/methods"),
  me: () => req<MeResponse>("/api/auth/me"),
  smsRequest: (phone: string) => req("/api/auth/sms/request", "POST", { phone }),
  smsVerify: (phone: string, code: string, name: string | null) =>
    req("/api/auth/sms/verify", "POST", { phone, code, name }),
  /** نام نمایشی خود کاربر (بعد از ورود، از تنظیمات) */
  setUserName: (user: string, name: string) =>
    req<{ ok: boolean; identity: string; name: string }>("/api/users/set-name", "POST", { user, name }),
  emailRequest: (email: string, username: string | null) =>
    req("/api/auth/email/request", "POST", { email, username }),
  emailVerify: (email: string, code: string) =>
    req("/api/auth/email/verify", "POST", { email, code }),
  passwordLogin: (email: string, password: string) =>
    req("/api/auth/password/login", "POST", { email, password }),

  /* ── بردها ── */
  listBoards: () => req<Board[]>("/api/task-boards"),
  createBoard: (title: string) => req<Board>("/api/task-boards", "POST", { title }),
  deleteBoard: (id: number) => req<{ ok: boolean }>(`/api/task-boards/${id}`, "DELETE"),
  boardMembers: (id: number) => req<BoardMember[]>(`/api/task-boards/${id}/members`),
  shareBoard: (id: number, user: string, role: string) =>
    req<{ ok: boolean }>(`/api/task-boards/${id}/share`, "POST", { user, role }),
  searchUsers: (q: string, limit = 20) =>
    req<UserSearchResult[]>(`/api/users/search?q=${encodeURIComponent(q)}&limit=${limit}`),

  /* ── تسک‌ها ── */
  boardTasks: (boardId: number, signal?: AbortSignal) =>
    req<Task[]>(`/api/task-boards/${boardId}/tasks`, "GET", undefined, signal),
  getTask: (boardId: number, taskId: number) =>
    req<Task>(`/api/task-boards/${boardId}/tasks/${taskId}`),
  createTask: (
    boardId: number,
    payload: {
      title: string;
      body?: string | null;
      status?: TaskStatus;
      tags?: string[];
      due_at?: string | null;
      priority?: Priority;
      parent_id?: number | null;
      assignee_email?: string | null;
      recurrence?: Recurrence;
    },
  ) => req<Task>(`/api/task-boards/${boardId}/tasks`, "POST", payload),
  patchTask: (boardId: number, taskId: number, payload: Record<string, unknown>) =>
    req<Task>(`/api/task-boards/${boardId}/tasks/${taskId}`, "PATCH", payload),
  deleteTask: (boardId: number, taskId: number) =>
    req<{ ok: boolean }>(`/api/task-boards/${boardId}/tasks/${taskId}`, "DELETE"),
  saveLayout: (boardId: number, layout: { columns: Record<string, number[]> }) =>
    req(`/api/task-boards/${boardId}/layout`, "PUT", layout),
  boardColumns: (boardId: number, signal?: AbortSignal) =>
    req<BoardColumn[]>(`/api/task-boards/${boardId}/columns`, "GET", undefined, signal),
  addBoardColumn: (boardId: number, title: string) =>
    req<BoardColumn>(`/api/task-boards/${boardId}/columns`, "POST", { title }),
  renameBoardColumn: (boardId: number, key: string, title: string) =>
    req<BoardColumn>(`/api/task-boards/${boardId}/columns/${encodeURIComponent(key)}`, "PATCH", { title }),
  deleteBoardColumn: (boardId: number, key: string) =>
    req<{ ok: boolean }>(`/api/task-boards/${boardId}/columns/${encodeURIComponent(key)}`, "DELETE"),
  saveBoardColumns: (boardId: number, items: { key: string; title: string; color?: string }[]) =>
    req<BoardColumn[]>(`/api/task-boards/${boardId}/columns`, "PUT", { items }),
  boardTags: (boardId: number, signal?: AbortSignal) =>
    req<Tag[]>(`/api/task-boards/${boardId}/tags`, "GET", undefined, signal),
  myTags: (q = "") => req<{ name: string }[]>(`/api/me/tags${q ? `?q=${encodeURIComponent(q)}` : ""}`),

  filterTasks: (filters: Filters, boardId?: number | null, signal?: AbortSignal) => {
    const p = new URLSearchParams();
    if (filters.q) p.set("q", filters.q);
    if (filters.status) p.set("status", filters.status);
    if (filters.priority) p.set("priority", filters.priority);
    if (filters.tag) p.set("tag", filters.tag);
    if (filters.due_after) p.set("due_after", filters.due_after);
    if (filters.due_before) p.set("due_before", filters.due_before);
    if (boardId) p.set("board_id", String(boardId));
    return req<Task[]>(`/api/tasks/filter?${p.toString()}`, "GET", undefined, signal);
  },
  inboxTasks: (signal?: AbortSignal) => req<Task[]>("/api/tasks/inbox", "GET", undefined, signal),
  todayTasks: (signal?: AbortSignal) => req<Task[]>("/api/tasks/today", "GET", undefined, signal),
  upcomingTasks: (days = 21, signal?: AbortSignal) =>
    req<Task[]>(`/api/tasks/upcoming?days=${days}`, "GET", undefined, signal),
  myTasks: (signal?: AbortSignal) => req<Task[]>("/api/tasks/mine", "GET", undefined, signal),

  /* ── زیرتسک / پیوست / نظر / تاریخچه / زمان ── */
  subtasks: (boardId: number, taskId: number) =>
    req<Subtask[]>(`/api/task-boards/${boardId}/tasks/${taskId}/subtasks`),
  attachments: (boardId: number, taskId: number) =>
    req<Attachment[]>(`/api/task-boards/${boardId}/tasks/${taskId}/attachments`),
  deleteAttachment: (attId: number) => req(`/api/attachments/${attId}`, "DELETE"),
  comments: (boardId: number, taskId: number) =>
    req<Comment[]>(`/api/task-boards/${boardId}/tasks/${taskId}/comments`),
  addComment: (boardId: number, taskId: number, body: string) =>
    req<Comment>(`/api/task-boards/${boardId}/tasks/${taskId}/comments`, "POST", { body }),
  deleteComment: (id: number) => req(`/api/comments/${id}`, "DELETE"),
  activity: (boardId: number, taskId: number) =>
    req<ActivityItem[]>(`/api/task-boards/${boardId}/tasks/${taskId}/activity`),
  timeLogs: (boardId: number, taskId: number) =>
    req<{ items: TimeLog[]; summary: TimeLogSummary }>(
      `/api/task-boards/${boardId}/tasks/${taskId}/time-logs`,
    ),
  addTimeLog: (boardId: number, taskId: number, minutes: number, note: string | null) =>
    req(`/api/task-boards/${boardId}/tasks/${taskId}/time-logs`, "POST", {
      minutes_spent: minutes,
      note,
    }),
  addReminder: (boardId: number, taskId: number, remindAt: string) =>
    req(`/api/task-boards/${boardId}/tasks/${taskId}/reminders`, "POST", { remind_at: remindAt }),
  clearReminders: (boardId: number, taskId: number) =>
    req(`/api/task-boards/${boardId}/tasks/${taskId}/reminders`, "DELETE"),
  dueReminders: () =>
    req<{ id: number; task_id: number; task_title: string; remind_at: string }[]>(
      "/api/reminders/due",
    ),

  /* ── اعلان‌ها و آمار ── */
  inbox: () => req<InboxData>("/api/inbox"),
  dailyStats: () => req<DailyStats>("/api/stats/daily"),

  /* ── تنظیمات کاربر ── */
  userSettings: () => req<UserSettings>("/api/user/settings"),
  patchUserSettings: (payload: {
    ai_provider?: AiProvider;
    theme?: "light" | "dark";
    accent?: string;
    density?: "comfortable" | "compact";
    bg?: string;
  }) => req<UserSettings>("/api/user/settings", "PATCH", payload),

  /* ── حضور و غیاب ── */
  attendanceMe: (jy?: number, jm?: number) =>
    req<AttendanceMe>(
      `/api/attendance/me${jy && jm ? `?jy=${jy}&jm=${jm}` : ""}`,
    ),
  checkIn: (payload: Record<string, unknown>) =>
    req<{ pending?: boolean; message?: string }>("/api/attendance/check-in", "POST", payload),
  checkOut: (payload: Record<string, unknown>) =>
    req<{ pending?: boolean; message?: string }>("/api/attendance/check-out", "POST", payload),
  deduct: (minutes: number, reason: string) =>
    req("/api/attendance/deduct", "POST", { minutes, reason, source: "live" }),
  overtime: (minutes: number, reason: string) =>
    req("/api/attendance/overtime", "POST", { minutes, reason, source: "live" }),
  deleteDeduct: (id: number) => req(`/api/attendance/deduct/${id}`, "DELETE"),
  leave: (payload: Record<string, unknown>) => req("/api/attendance/leave", "POST", payload),
  myBoardTasks: () => req<{ items: DashboardTask[] }>("/api/attendance/my-tasks"),
  leaveStatus: (id: number, status: string) =>
    req(`/api/attendance/leave/${id}/status`, "POST", { status }),
  cancelLeave: (id: number) => req(`/api/attendance/leave/${id}/cancel`, "POST", {}),
  correctionStatus: (id: number, status: string) =>
    req(`/api/attendance/correct/${id}/status`, "POST", { status }),
  cancelCorrection: (id: number) => req(`/api/attendance/correct/${id}/cancel`, "POST", {}),
  cancelHour: (id: number) => req(`/api/attendance/hours/${id}/cancel`, "POST", {}),
  hourStatus: (id: number, status: string) =>
    req(`/api/attendance/hours/${id}/status`, "POST", { status }),
  adminDay: (date: string) =>
    req<AttAdminDay>(`/api/attendance/admin/day?date=${encodeURIComponent(date)}`),
  adminMonth: () => req<AttAdminMonth>("/api/attendance/admin/month"),
  lateRules: () => req<{ people: LateRulePerson[] }>("/api/attendance/admin/late-rules"),
  saveLateRules: (
    user: string,
    days: { weekday: number; enabled: boolean; grace: string; exit_time: string | null }[],
  ) =>
    req<{ ok: boolean; name?: string; days: LateRuleDay[] }>("/api/attendance/admin/late-rules", "PUT", {
      user,
      days,
    }),
  adminStaffHome: (user: string, jy?: number, jm?: number) => {
    const q = new URLSearchParams({ user });
    if (jy && jm) {
      q.set("jy", String(jy));
      q.set("jm", String(jm));
    }
    return req<AttendanceMe>(`/api/attendance/admin/staff-home?${q}`);
  },
  adminStaffMonth: (user: string, year?: number, month?: number, date?: string) => {
    const q = new URLSearchParams({ user });
    if (year && month) {
      q.set("year", String(year));
      q.set("month", String(month));
    } else if (date) {
      q.set("date", date);
    }
    return req<AttMonth>(`/api/attendance/admin/staff-month?${q}`);
  },

  /* ── دستیار ── */
  agentHistory: (boardId?: number | null, signal?: AbortSignal) =>
    req<{ role: string; text?: string; content?: string }[]>(
      `/api/agent/history${boardId ? `?board_id=${boardId}` : ""}`,
      "GET",
      undefined,
      signal,
    ),
  clearAgentHistory: (boardId?: number | null) =>
    req<{ ok: boolean }>(
      `/api/agent/history${boardId ? `?board_id=${boardId}` : ""}`,
      "DELETE",
    ),
  dailyDigest: () => req<{ digest: string; sms_sent: boolean }>("/api/agent/daily-digest", "POST", {}),
};

/** آپلود پیوست با FormData */
export async function uploadAttachment(
  boardId: number,
  taskId: number,
  file: File,
): Promise<Attachment> {
  const fd = new FormData();
  fd.append("file", file);
  try {
    const res = await apiFetch(`/api/task-boards/${boardId}/tasks/${taskId}/attachments`, {
      method: "POST",
      body: fd,
    });
    return await res.json();
  } catch (e) {
    /* خطای عمومی/انگلیسی سرور → پیام آپلود؛ پیام فارسی، شبکه، دسترسی و محدودیت حفظ می‌شود */
    if (
      e instanceof ApiError && !e.network && !PERSIAN_RE.test(e.detail) &&
      ![401, 403, 413, 429].includes(e.status)
    ) {
      throw new ApiError(e.status, e.detail, "خطا در آپلود فایل");
    }
    throw e;
  }
}

/** تبدیل صدا به متن */
export async function transcribeAudio(blob: Blob): Promise<string> {
  const type = blob.type || "audio/webm";
  const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
  const fd = new FormData();
  fd.append("audio", blob, `voice.${ext}`);
  const res = await apiFetch("/api/voice/transcribe", { method: "POST", body: fd });
  const data = await res.json();
  return data.text || "";
}

/** اگر تا این مدت هیچ داده‌ای از استریم دستیار نرسد، درخواست قطع می‌شود */
export const AGENT_IDLE_TIMEOUT_MS = 120_000;
export const AGENT_TIMEOUT_MSG = "پاسخی از دستیار نرسید و اتصال قطع شد؛ دوباره تلاش کنید.";

/**
 * رویداد سرور پیش از عملیات مخرب:
 *   event: confirm_required
 *   data:{"type":"confirm_required","summary":"...","actions":[...],"confirm_text":"تأیید","cancel_text":"لغو","expires_in":600}
 */
export interface ConfirmRequiredEvent {
  summary: string;
  actions: { tool?: string; summary?: string }[];
  /** متنی که باید دقیقاً به‌عنوان پیام کاربر فرستاده شود */
  confirmText: string;
  cancelText: string;
  /** ثانیه تا انقضای درخواست تأیید (null = نامعلوم) */
  expiresIn: number | null;
}

export const CONFIRM_TEXT_DEFAULT = "تأیید";
export const CANCEL_TEXT_DEFAULT = "لغو";

function parseConfirmEvent(raw: unknown): ConfirmRequiredEvent {
  const o = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const str = (v: unknown, d: string) => (typeof v === "string" && v.trim() ? v.trim() : d);
  return {
    summary: str(o.summary, ""),
    actions: Array.isArray(o.actions) ? (o.actions as { tool?: string; summary?: string }[]) : [],
    confirmText: str(o.confirm_text, CONFIRM_TEXT_DEFAULT),
    cancelText: str(o.cancel_text, CANCEL_TEXT_DEFAULT),
    expiresIn: typeof o.expires_in === "number" && o.expires_in > 0 ? o.expires_in : null,
  };
}

export interface StreamAgentOptions {
  /** لغو از سمت رابط (مثلاً بسته شدن پنل) */
  signal?: AbortSignal;
  /** رویداد confirm_required سرور (خلاصه همزمان به‌صورت متن هم استریم می‌شود) */
  onConfirmRequired?: (ev: ConfirmRequiredEvent) => void;
  idleTimeoutMs?: number;
}

/** استریم پیام دستیار با SSE + تایم‌اوت بیکاری (AbortController) */
export async function streamAgent(
  message: string,
  boardId: number | null,
  provider: AiProvider,
  onChunk: (text: string) => void,
  opts: StreamAgentOptions = {},
): Promise<void> {
  const ctrl = new AbortController();
  const idleMs = opts.idleTimeoutMs ?? AGENT_IDLE_TIMEOUT_MS;
  let timedOut = false;
  let timer = 0;
  const arm = () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => {
      timedOut = true;
      ctrl.abort();
    }, idleMs);
  };
  const onOuterAbort = () => ctrl.abort();
  if (opts.signal) {
    if (opts.signal.aborted) ctrl.abort();
    else opts.signal.addEventListener("abort", onOuterAbort, { once: true });
  }
  arm();
  try {
    const res = await apiFetch("/api/agent/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, board_id: boardId, ai_provider: provider }),
      signal: ctrl.signal,
    });
    if (!res.body) throw new ApiError(res.status, "", "اتصال به دستیار ممکن نشد");
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    let full = "";
    let eventName = "";
    let finished = false;
    while (!finished) {
      const { done, value } = await reader.read();
      if (done) break;
      arm();
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop() || "";
      for (const rawLine of lines) {
        const line = rawLine.endsWith("\r") ? rawLine.slice(0, -1) : rawLine;
        if (line === "") {
          eventName = "";
          continue;
        }
        /* فیلد event تا خط خالی (پایان فریم) معتبر است */
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
          continue;
        }
        if (!line.startsWith("data:")) continue;
        /* طبق SSE فقط یک فاصلهٔ اختیاری بعد از «data:» حذف می‌شود (data:{json} و data: متن) */
        let data = line.slice(5);
        if (data.startsWith(" ")) data = data.slice(1);

        if (eventName === "confirm_required" || (!eventName && data.startsWith('{"type":"confirm_required"'))) {
          try {
            opts.onConfirmRequired?.(parseConfirmEvent(JSON.parse(data)));
          } catch {
            /* JSON خراب: باز هم دکمه‌های پیش‌فرض را نشان بده؛ خلاصه به‌صورت متن هم آمده */
            opts.onConfirmRequired?.(parseConfirmEvent(null));
          }
          continue;
        }
        /* رویدادهای نام‌دار ناشناخته متن پیام نیستند */
        if (eventName && eventName !== "message") continue;

        if (data === "[DONE]") {
          finished = true;
          break;
        }
        if (data.startsWith("[ERROR]")) {
          const msg = data.slice(7).trim();
          throw new ApiError(500, msg, msg || "خطا در پاسخ دستیار");
        }
        full += data.replace(/\\n/g, "\n");
        onChunk(full);
      }
    }
    if (finished) void reader.cancel().catch(() => {});
  } catch (e) {
    if (timedOut) throw new ApiError(0, "timeout", AGENT_TIMEOUT_MSG);
    /* قطع اتصال وسط استریم (TypeError: network error) */
    if (e instanceof TypeError) throw new ApiError(0, e.message, NETWORK_DOWN_MSG, true);
    throw e;
  } finally {
    window.clearTimeout(timer);
    opts.signal?.removeEventListener("abort", onOuterAbort);
  }
}

export type { AgentMessage };
