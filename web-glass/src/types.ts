/** مدل‌های داده آینوشن — منطبق بر API بک‌اند */

export type TaskStatus = string;

export interface BoardColumn {
  key: string;
  title: string;
  position: number;
  is_done: boolean;
  task_count: number;
  color?: string;
}
export type Priority = "high" | "medium" | "low";
export type Recurrence = "daily" | "weekly" | "monthly" | null;
export type AiProvider = "openai" | "deepseek";

export interface Task {
  id: number;
  board_id?: number;
  board_title?: string;
  title: string;
  body?: string | null;
  status: TaskStatus;
  status_color?: string | null;
  priority: Priority;
  due_at?: string | null;
  reminder_at?: string | null;
  subtask_count?: number;
  subtask_lines?: string | null;
  assignee_name?: string | null;
  assigned_by?: string | null;
  assigned_by_name?: string | null;
  mirror_status?: string | null;
  tags?: string | null;
  tag_colors?: string | null;
  position: number;
  parent_id?: number | null;
  assignee_email?: string | null;
  recurrence?: Recurrence;
  created_at?: string;
  updated_at?: string;
  remote_days?: TaskRemoteDay[];
}

export interface TaskRemoteDay {
  leave_id: number;
  date: string;
  minutes: number;
  status: "pending" | "approved" | "rejected";
}

export interface RemoteTaskRef {
  id: number;
  title: string;
  status?: string | null;
}

export interface RemoteDayPlan {
  date: string;
  minutes: number;
  tasks: RemoteTaskRef[];
}

export interface DashboardTask {
  id: number;
  title: string;
  status: TaskStatus;
  board_id?: number | null;
  board_title?: string;
}

export interface Board {
  id: number;
  title: string;
  is_owner?: number | boolean;
  owner_name?: string | null;
  owner_email?: string | null;
  task_count?: number;
  /** نقش کاربر فعلی روی برد؛ viewer روی هر نوشتن 403 می‌گیرد */
  role?: "owner" | "editor" | "viewer" | string;
}

/** /api/users/search فقط همین سه فیلد را برمی‌گرداند (بدون ایمیل/موبایل) */
export interface UserSearchResult {
  identity?: string;
  name?: string;
  username?: string | null;
}

export interface BoardMember {
  user_email: string;
  role: "owner" | "editor" | "viewer";
}

export interface Subtask {
  id: number;
  title: string;
  status: TaskStatus;
}

export interface Attachment {
  id: number;
  filename: string;
  size_bytes?: number;
  /** GET /api/attachments/{id}/download (کنترل دسترسی سمت سرور) */
  download_url?: string;
}

export interface Comment {
  id: number;
  body: string;
  author_email: string;
  created_at: string;
}

export interface ActivityItem {
  id: number;
  action: string;
  detail?: string | null;
  created_at: string;
}

export interface TimeLog {
  id: number;
  actor_email: string;
  minutes_spent: number;
  note?: string | null;
  created_at: string;
}

export interface TimeLogSummary {
  total_minutes: number;
  by_user: { actor_email: string; total_minutes: number }[];
}

export interface Tag {
  name: string;
  color: string;
  task_count?: number;
}

export interface InboxData {
  overdue: Task[];
  due_today: Task[];
  reminders: { id: number; task_id: number; task_title: string; remind_at: string }[];
  total: number;
}

export interface DailyStats {
  today_done: number;
  today_total: number;
  total_done: number;
  total: number;
  pct: number;
}

export interface AuthMethods {
  methods: string[];
}

export interface MeResponse {
  logged_in: boolean;
  /** شناسهٔ ورود (شماره یا ایمیل) */
  identity?: string;
  name?: string;
  email?: string;
  phone?: string;
  is_admin?: boolean;
}

export interface UserSettings {
  ai_provider: AiProvider;
  persist_available: boolean;
  theme?: "light" | "dark" | null;
  accent?: string | null;
  density?: "comfortable" | "compact" | null;
  bg?: string | null;
}

export interface AgentMessage {
  role: "user" | "assistant";
  text: string;
  streaming?: boolean;
  error?: boolean;
  /** رویداد confirm_required همین پاسخ: متن دقیق دکمه‌ها و زمان انقضا (ms از epoch) */
  confirm?: { confirmText: string; cancelText: string; expiresAt: number | null };
}

/* ── حضور و غیاب ── */
export interface AttDeduction {
  id: number;
  minutes: number;
  reason: string;
  source?: string;
}

export interface AttDay {
  check_in_at?: string | null;
  check_out_at?: string | null;
  check_in_source?: string;
  check_out_source?: string;
  late_minutes?: number;
  late_penalty_minutes?: number;
  late_rule_enabled?: boolean;
  late_grace?: string;
  extra_deduct_minutes?: number;
  net_label?: string;
  deductions?: AttDeduction[];
}

export interface LateRuleDay {
  weekday: number;
  label: string;
  enabled: boolean;
  grace: string;
  exit_time?: string | null;
}

export interface LateRulePerson {
  identity: string;
  name: string;
  days: LateRuleDay[];
}

export interface AttHistoryRow extends AttDay {
  work_date: string;
  date?: { short?: string };
}

export interface AttLeave {
  id: number;
  leave_type: "daily" | "hourly" | "sick" | "remote";
  start_date: string;
  end_date: string;
  status: "pending" | "approved" | "rejected";
  reason?: string;
  user_identity?: string;
  name?: string;
  remote_days?: RemoteDayPlan[];
}

export interface AttHourRequest {
  id: number;
  user_identity: string;
  name?: string;
  work_date: string;
  minutes: number;
  reason?: string;
}

export interface AttCorrection {
  id: number;
  user_identity: string;
  name?: string;
  field: "check_in" | "check_out";
  work_date: string;
  proposed_at: string;
  reason?: string;
}

export interface AttMonth {
  name?: string;
  identity?: string;
  label?: string;
  net_label: string;
  expected_label: string;
  workdays: number;
  hours_per_day?: number;
  weekend_days?: number;
  holiday_days?: number;
  late_penalty_minutes: number;
  overtime_minutes?: number;
  year?: number;
  month?: number;
  days?: AttMonthDay[];
}

export interface AttMonthDay {
  date: string;
  jalali?: string;
  weekday?: string;
  label?: string;
  holiday?: string | null;
  weekend?: boolean;
  off_reason?: string | null;
  check_in?: string | null;
  check_out?: string | null;
  extra_deduct_minutes?: number;
  overtime_minutes?: number;
  late_penalty_minutes?: number;
  net_label?: string | null;
}

export interface AttendanceMe {
  today: string;
  name?: string;
  is_admin: boolean;
  late_rule?: { enabled: boolean; grace: string };
  day?: AttDay | null;
  history: AttHistoryRow[];
  leaves: AttLeave[];
  month?: AttMonth | null;
  policy?: {
    optional_start?: string;
    grace_end?: string;
    penalty?: string;
    expected_hours?: number;
    weekend?: string;
    holidays?: string;
    early_leave_penalty?: boolean;
    lunch_deducted?: boolean;
    overtime?: boolean;
    yesterday_live_until?: string;
  } | null;
  on_remote?: boolean;
  on_leave?: boolean;
  off_day?: boolean;
  off_reason?: string;
  open_yesterday?: boolean;
  can_close_yesterday_live?: boolean;
  pending_corrections?: AttCorrection[];
  pending_hour_requests?: AttHourRequest[];
}

export interface AttAdminDayRow {
  identity: string;
  name?: string;
  phone?: string;
  status: string;
  day?: AttDay;
}

export interface AttAdminDay {
  date: string;
  date_info?: { label?: string };
  counts: { present: number; absent: number; leave: number; remote?: number; open: number };
  rows: AttAdminDayRow[];
  pending_leaves: AttLeave[];
  pending_corrections: AttCorrection[];
  pending_hour_requests?: AttHourRequest[];
}

export interface AttAdminMonthRow {
  identity: string;
  name?: string;
  phone?: string;
  closed_days?: number;
  workdays?: number;
  net_label?: string;
  expected_label?: string;
  late_penalty_minutes?: number;
  overtime_minutes?: number;
}

export interface AttAdminMonth {
  label?: string;
  year: number;
  month: number;
  rows: AttAdminMonthRow[];
}

export type ViewId =
  | "board"
  | "attendance"
  | "inbox"
  | "today"
  | "upcoming"
  | "list"
  | "calendar"
  | "mine";

export interface Filters {
  q: string;
  status: string;
  priority: string;
  tag: string;
  due_after: string;
  due_before: string;
}
