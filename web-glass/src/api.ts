/** لایه دسترسی به API بک‌اند آینوشن */
import type {
  AgentMessage, AiProvider, AttAdminDay, AttAdminMonth, AttMonth, Attachment, AttendanceMe, BoardColumn,
  AuthMethods, Board, BoardMember, Comment, ActivityItem, DailyStats, DashboardTask, Filters,
  InboxData, LateRuleDay, LateRulePerson, MeResponse, Priority, Recurrence, Subtask, Tag, Task, TaskStatus,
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
  saveLayout: (boardId: number, layout: { columns: Record<string, number[]> }) =>
    req(`/api/task-boards/${boardId}/layout`, "PUT", layout),
  boardColumns: (boardId: number) => req<BoardColumn[]>(`/api/task-boards/${boardId}/columns`),
  addBoardColumn: (boardId: number, title: string) =>
    req<BoardColumn>(`/api/task-boards/${boardId}/columns`, "POST", { title }),
  renameBoardColumn: (boardId: number, key: string, title: string) =>
    req<BoardColumn>(`/api/task-boards/${boardId}/columns/${encodeURIComponent(key)}`, "PATCH", { title }),
  deleteBoardColumn: (boardId: number, key: string) =>
    req<{ ok: boolean }>(`/api/task-boards/${boardId}/columns/${encodeURIComponent(key)}`, "DELETE"),
  saveBoardColumns: (boardId: number, items: { key: string; title: string; color?: string }[]) =>
    req<BoardColumn[]>(`/api/task-boards/${boardId}/columns`, "PUT", { items }),
  boardTags: (boardId: number) => req<Tag[]>(`/api/task-boards/${boardId}/tags`),
  myTags: (q = "") => req<{ name: string }[]>(`/api/me/tags${q ? `?q=${encodeURIComponent(q)}` : ""}`),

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
  agentHistory: (boardId?: number | null) =>
    req<{ role: string; text?: string; content?: string }[]>(
      `/api/agent/history${boardId ? `?board_id=${boardId}` : ""}`,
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
  const res = await fetch(`/api/task-boards/${boardId}/tasks/${taskId}/attachments`, {
    method: "POST",
    body: fd,
  });
  if (!res.ok) throw new ApiError(res.status, "خطا در آپلود فایل");
  return res.json();
}

/** تبدیل صدا به متن */
export async function transcribeAudio(blob: Blob): Promise<string> {
  const type = blob.type || "audio/webm";
  const ext = type.includes("mp4") ? "m4a" : type.includes("ogg") ? "ogg" : "webm";
  const fd = new FormData();
  fd.append("audio", blob, `voice.${ext}`);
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
