/** لایه دسترسی به API بک‌اند آینوشن */
import type {
  AgentMessage, AiProvider, AttAdminDay, AttAdminMonth, Attachment, AttendanceMe,
  AuthMethods, Board, BoardMember, Comment, ActivityItem, DailyStats, Filters,
  InboxData, MeResponse, Priority, Recurrence, Subtask, Tag, Task, TaskStatus,
  TimeLog, TimeLogSummary, UserSearchResult, UserSettings,
} from "./types";

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

async function req<T>(url: string, method = "GET", body?: unknown): Promise<T> {
  const opts: RequestInit = { method, headers: {} };
  if (body !== undefined) {
    (opts.headers as Record<string, string>)["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(url, opts);
  if (!res.ok) {
    let detail = `خطای ${res.status}`;
    try {
      const d = await res.json();
      if (d?.detail) detail = typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

interface LayoutColumn {
  key: string;
  position: number;
  is_done?: boolean;
}

/** نگاشت سه ستون ثابت این رابط به ستون‌های واقعی برد + نگه‌داشتن تسک‌های ستون‌های دیگر */
function mapLayoutToColumns(
  layout: { todo: number[]; doing: number[]; done: number[] },
  cols: LayoutColumn[],
  rootTasks: { id: number; status: string; position: number }[],
): Record<string, number[]> {
  const sorted = [...cols].sort((a, b) => a.position - b.position);
  const keys = new Set(sorted.map((c) => c.key));
  const open = sorted.filter((c) => !c.is_done);
  const first = sorted[0].key;
  const resolve = (k: "todo" | "doing" | "done"): string => {
    if (keys.has(k)) return k;
    if (k === "done") return sorted.find((c) => c.is_done)?.key ?? sorted[sorted.length - 1].key;
    if (k === "doing") return (open[1] ?? open[0])?.key ?? first;
    return open[0]?.key ?? first;
  };
  const out: Record<string, number[]> = {};
  sorted.forEach((c) => {
    out[c.key] = [];
  });
  const placed = new Set<number>();
  (["todo", "doing", "done"] as const).forEach((k) => {
    const target = resolve(k);
    layout[k].forEach((id) => {
      if (placed.has(id)) return;
      placed.add(id);
      out[target].push(id);
    });
  });
  /* تسک‌های ستون‌های سفارشی که در این رابط نمایش داده نمی‌شوند، سر جای خود بمانند */
  [...rootTasks]
    .sort((a, b) => a.position - b.position)
    .forEach((t) => {
      if (placed.has(t.id)) return;
      placed.add(t.id);
      out[keys.has(t.status) ? t.status : first].push(t.id);
    });
  return out;
}

/* ── احراز هویت ── */
export const api = {
  health: () => req<{ status: string }>("/api/health"),
  authMethods: () => req<AuthMethods>("/api/auth/methods"),
  me: () => req<MeResponse>("/api/auth/me"),
  smsRequest: (phone: string) => req("/api/auth/sms/request", "POST", { phone }),
  smsVerify: (phone: string, code: string, name: string | null) =>
    req("/api/auth/sms/verify", "POST", { phone, code, name }),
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
  boardTasks: (boardId: number) => req<Task[]>(`/api/task-boards/${boardId}/tasks`),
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
  /**
   * ذخیرهٔ چیدمان کانبان با کلیدهای واقعی ستون‌های برد (مثل web-glass).
   * بردهای دارای ستون سفارشی چیدمان ثابت todo/doing/done را رد می‌کنند (400)،
   * و سرور می‌خواهد هر تسک ریشه دقیقاً یک‌بار در payload باشد.
   */
  saveLayout: async (
    boardId: number,
    layout: { todo: number[]; doing: number[]; done: number[] },
    rootTasks: { id: number; status: string; position: number }[] = [],
  ) => {
    let cols: LayoutColumn[] = [];
    try {
      cols = await req<LayoutColumn[]>(`/api/task-boards/${boardId}/columns`);
    } catch {
      cols = [];
    }
    if (!cols.length) return req(`/api/task-boards/${boardId}/layout`, "PUT", layout);
    return req(`/api/task-boards/${boardId}/layout`, "PUT", {
      columns: mapLayoutToColumns(layout, cols, rootTasks),
    });
  },
  boardTags: (boardId: number) => req<Tag[]>(`/api/task-boards/${boardId}/tags`),

  filterTasks: (filters: Filters, boardId?: number | null) => {
    const p = new URLSearchParams();
    if (filters.q) p.set("q", filters.q);
    if (filters.status) p.set("status", filters.status);
    if (filters.priority) p.set("priority", filters.priority);
    if (filters.tag) p.set("tag", filters.tag);
    if (filters.due_after) p.set("due_after", filters.due_after);
    if (filters.due_before) p.set("due_before", filters.due_before);
    if (boardId) p.set("board_id", String(boardId));
    return req<Task[]>(`/api/tasks/filter?${p.toString()}`);
  },
  inboxTasks: () => req<Task[]>("/api/tasks/inbox"),
  todayTasks: () => req<Task[]>("/api/tasks/today"),
  upcomingTasks: (days = 21) => req<Task[]>(`/api/tasks/upcoming?days=${days}`),
  myTasks: () => req<Task[]>("/api/tasks/mine"),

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
  dueReminders: () =>
    req<{ id: number; task_id: number; task_title: string; remind_at: string }[]>(
      "/api/reminders/due",
    ),

  /* ── اعلان‌ها و آمار ── */
  inbox: () => req<InboxData>("/api/inbox"),
  dailyStats: () => req<DailyStats>("/api/stats/daily"),

  /* ── تنظیمات کاربر ── */
  userSettings: () => req<UserSettings>("/api/user/settings"),
  patchUserSettings: (provider: AiProvider) =>
    req<UserSettings>("/api/user/settings", "PATCH", { ai_provider: provider }),

  /* ── حضور و غیاب ── */
  attendanceMe: () => req<AttendanceMe>("/api/attendance/me"),
  checkIn: (payload: Record<string, unknown>) =>
    req<{ pending?: boolean }>("/api/attendance/check-in", "POST", payload),
  checkOut: (payload: Record<string, unknown>) =>
    req<{ pending?: boolean }>("/api/attendance/check-out", "POST", payload),
  deduct: (minutes: number, reason: string) =>
    req("/api/attendance/deduct", "POST", { minutes, reason, source: "live" }),
  deleteDeduct: (id: number) => req(`/api/attendance/deduct/${id}`, "DELETE"),
  leave: (payload: Record<string, unknown>) => req("/api/attendance/leave", "POST", payload),
  leaveStatus: (id: number, status: string) =>
    req(`/api/attendance/leave/${id}/status`, "POST", { status }),
  correctionStatus: (id: number, status: string) =>
    req(`/api/attendance/correct/${id}/status`, "POST", { status }),
  adminDay: (date: string) =>
    req<AttAdminDay>(`/api/attendance/admin/day?date=${encodeURIComponent(date)}`),
  adminMonth: () => req<AttAdminMonth>("/api/attendance/admin/month"),

  /* ── دستیار ── */
  agentHistory: (boardId?: number | null) =>
    req<{ role: string; text?: string; content?: string }[]>(
      `/api/agent/history${boardId ? `?board_id=${boardId}` : ""}`,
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
  const res = await fetch(`/api/task-boards/${boardId}/tasks/${taskId}/attachments`, {
    method: "POST",
    body: fd,
  });
  if (!res.ok) throw new ApiError(res.status, "خطا در آپلود فایل");
  return res.json();
}

/** تبدیل صدا به متن */
export async function transcribeAudio(blob: Blob): Promise<string> {
  const fd = new FormData();
  fd.append("audio", blob, "voice.webm");
  const res = await fetch("/api/voice/transcribe", { method: "POST", body: fd });
  if (!res.ok) {
    let detail = "خطای سرور";
    try {
      const err = await res.json();
      detail = err.detail || detail;
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  const data = await res.json();
  return data.text || "";
}

/** استریم پیام دستیار با SSE */
export async function streamAgent(
  message: string,
  boardId: number | null,
  provider: AiProvider,
  onChunk: (text: string) => void,
): Promise<void> {
  const res = await fetch("/api/agent/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, board_id: boardId, ai_provider: provider }),
  });
  if (!res.ok || !res.body) {
    throw new ApiError(res.status, "اتصال به دستیار ممکن نشد");
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let full = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const lines = buf.split("\n");
    buf = lines.pop() || "";
    for (const line of lines) {
      if (!line.startsWith("data: ")) continue;
      const data = line.slice(6);
      if (data === "[DONE]") break;
      if (data.startsWith("[ERROR]")) throw new ApiError(500, data.slice(7).trim());
      full += data.replace(/\\n/g, "\n");
      onChunk(full);
    }
  }
}

export type { AgentMessage };
