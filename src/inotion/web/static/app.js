/**
 * iNotion Frontend — v0.8
 * Views: Board (Kanban), Inbox, Today, Upcoming, List, Calendar, Mine
 * Features: Filters, Agent (SSE streaming), Voice (Whisper), Reminders, Comments, Subtasks
 */
"use strict";

// ── Global state ──────────────────────────────────────────────────────────────
let boards = [];
let currentBoardId = null;
let currentTasks = [];
let currentView = "board";
let editingTaskId = null;
// Tracks the board the currently-open modal task belongs to.
// May differ from currentBoardId in cross-board views (mine, inbox, today, upcoming).
let editingBoardId = null;
let sortableInstances = [];
let calYear = new Date().getFullYear();
let calMonth = new Date().getMonth();
let mediaRecorder = null;
let audioChunks = [];
let isRecording = false;
let agentVisible = true;
let filterDebounceTimer = null;
const currentFilters = { q: "", status: "", priority: "", tag: "", due_after: "", due_before: "" };

// ── Init ──────────────────────────────────────────────────────────────────────
(async function init() {
  await detectAuth();
  setInterval(pollReminders, 60000);
  pollReminders();
})();

async function detectAuth() {
  try {
    const res = await fetch("/api/health");
    if (!res.ok) throw new Error("server error");
    const boards_res = await fetch("/api/task-boards");
    if (boards_res.status === 401) {
      showAuthGate();
    } else {
      showApp();
      await loadBoards();
    }
  } catch {
    showApp();
    await loadBoards();
  }
}

function showAuthGate() {
  el("auth-gate").classList.remove("hidden");
  el("app").classList.add("hidden");
  fetch("/api/auth/methods").then(r => r.json()).then(d => {
    if (d.method === "sms") {
      el("sms-form-wrap").classList.remove("hidden");
      el("google-btn-wrap").classList.add("hidden");
    }
  }).catch(() => {});
}

function showApp() {
  el("auth-gate").classList.add("hidden");
  el("app").classList.remove("hidden");
  fetch("/api/auth/me").then(r => r.json()).then(d => {
    if (d.logged_in) {
      const badge = el("user-badge");
      badge.textContent = d.name || d.phone || d.email || "";
      badge.classList.remove("hidden");
      el("logout-link").classList.remove("hidden");
    }
  }).catch(() => {});
  // Request notification permission early
  if (Notification.permission === "default") {
    Notification.requestPermission();
  }
}

// ── Auth (SMS OTP) ────────────────────────────────────────────────────────────
async function sendOtp() {
  const phone = el("sms-phone").value.trim();
  const res = await apiFetch("/api/auth/sms/send", "POST", { phone });
  if (res.ok) {
    el("sms-step1").classList.add("hidden");
    el("sms-step2").classList.remove("hidden");
  } else {
    const d = await res.json().catch(() => ({}));
    showError("auth-error", d.detail || "خطا در ارسال OTP");
  }
}

async function verifyOtp() {
  const phone = el("sms-phone").value.trim();
  const code = el("sms-otp").value.trim();
  const res = await apiFetch("/api/auth/sms/verify", "POST", { phone, code });
  if (res.ok) { window.location.reload(); }
  else {
    const d = await res.json().catch(() => ({}));
    showError("auth-error", d.detail || "کد نادرست است");
  }
}

// ── Boards ────────────────────────────────────────────────────────────────────
async function loadBoards() {
  const res = await fetch("/api/task-boards");
  if (!res.ok) return;
  boards = await res.json();
  renderBoardSelect();
  if (boards.length) {
    currentBoardId = currentBoardId || boards[0].id;
    el("board-select").value = currentBoardId;
    await loadTagsForFilter();
    await switchView(currentView);
  }
}

function renderBoardSelect() {
  const sel = el("board-select");
  sel.innerHTML = boards.map(b => `<option value="${b.id}">${b.title}</option>`).join("");
}

async function onBoardChange(val) {
  currentBoardId = parseInt(val);
  await loadTagsForFilter();
  await switchView(currentView);
}

async function loadTagsForFilter() {
  if (!currentBoardId) return;
  const res = await fetch(`/api/task-boards/${currentBoardId}/tags`);
  if (!res.ok) return;
  const tags = await res.json();
  const sel = el("filter-tag");
  sel.innerHTML = '<option value="">همه برچسب‌ها</option>' +
    tags.map(t => `<option value="${t.name}" style="color:${t.color}">${t.name}</option>`).join("");
}

function showNewBoardModal() { el("new-board-modal").classList.remove("hidden"); el("new-board-title").focus(); }
function closeNewBoardModal() { el("new-board-modal").classList.add("hidden"); }

async function createBoard() {
  const title = el("new-board-title").value.trim();
  if (!title) return;
  const res = await apiFetch("/api/task-boards", "POST", { title });
  if (res.ok) {
    closeNewBoardModal();
    el("new-board-title").value = "";
    await loadBoards();
    const b = await res.json();
    currentBoardId = b.id;
    el("board-select").value = currentBoardId;
    await switchView(currentView);
  } else { toast("خطا در ایجاد برد", "error"); }
}

// ── Views ─────────────────────────────────────────────────────────────────────
async function switchView(view) {
  currentView = view;
  document.querySelectorAll(".nav-btn").forEach(b => b.classList.toggle("active", b.dataset.view === view));
  document.querySelectorAll(".view-section").forEach(s => s.classList.add("hidden"));

  let tasks = [];
  if (view === "board") {
    el("view-board").classList.remove("hidden");
    tasks = await fetchBoardTasks();
    currentTasks = tasks;
    renderKanban(tasks);
    return;
  }
  if (view === "calendar") {
    el("view-calendar").classList.remove("hidden");
    tasks = await fetchFilteredTasks();
    currentTasks = tasks;
    renderCalendar(tasks);
    return;
  }

  // list-based views
  el("view-list").classList.remove("hidden");
  const titles = { inbox: "📥 ورودی", today: "☀️ امروز", upcoming: "📅 آینده", list: "📄 لیست", mine: "👤 وظایف من" };
  el("list-view-title").textContent = titles[view] || "تسک‌ها";

  if (view === "inbox") tasks = await apiGet("/api/tasks/inbox");
  else if (view === "today") tasks = await apiGet("/api/tasks/today");
  else if (view === "upcoming") tasks = await apiGet("/api/tasks/upcoming?days=21");
  else if (view === "mine") tasks = await apiGet("/api/tasks/mine");
  else tasks = await fetchFilteredTasks();

  currentTasks = tasks;
  renderTaskList(tasks);
}

async function fetchBoardTasks() {
  if (!currentBoardId) return [];
  const params = buildFilterParams();
  const url = params.toString()
    ? `/api/tasks/filter?board_id=${currentBoardId}&${params}`
    : `/api/task-boards/${currentBoardId}/tasks`;
  const res = await fetch(url);
  return res.ok ? await res.json() : [];
}

function hasActiveFilters() {
  return Object.values(currentFilters).some(v => v !== "");
}

async function fetchFilteredTasks() {
  const params = buildFilterParams();
  if (currentBoardId) params.set("board_id", currentBoardId);
  const res = await fetch(`/api/tasks/filter?${params}`);
  return res.ok ? await res.json() : [];
}

function buildFilterParams() {
  const p = new URLSearchParams();
  if (currentFilters.q) p.set("q", currentFilters.q);
  if (currentFilters.status) p.set("status", currentFilters.status);
  if (currentFilters.priority) p.set("priority", currentFilters.priority);
  if (currentFilters.tag) p.set("tag", currentFilters.tag);
  if (currentFilters.due_after) p.set("due_after", currentFilters.due_after);
  if (currentFilters.due_before) p.set("due_before", currentFilters.due_before);
  return p;
}

async function apiGet(url) {
  const res = await fetch(url);
  return res.ok ? await res.json() : [];
}

// ── Filters ───────────────────────────────────────────────────────────────────
function debounceFilters() {
  clearTimeout(filterDebounceTimer);
  filterDebounceTimer = setTimeout(applyFilters, 400);
}

async function applyFilters() {
  currentFilters.q = el("filter-q").value.trim();
  currentFilters.status = el("filter-status").value;
  currentFilters.priority = el("filter-priority").value;
  currentFilters.tag = el("filter-tag").value;
  currentFilters.due_after = el("filter-due-after").value;
  currentFilters.due_before = el("filter-due-before").value;
  renderFilterChips();
  await switchView(currentView);
}

function clearFilters() {
  el("filter-q").value = "";
  el("filter-status").value = "";
  el("filter-priority").value = "";
  el("filter-tag").value = "";
  el("filter-due-after").value = "";
  el("filter-due-before").value = "";
  Object.keys(currentFilters).forEach(k => currentFilters[k] = "");
  renderFilterChips();
  switchView(currentView);
}

function renderFilterChips() {
  const chips = [];
  if (currentFilters.q) chips.push(`<span class="chip" onclick="clearFilter('q')">🔍 ${currentFilters.q} ✕</span>`);
  if (currentFilters.status) chips.push(`<span class="chip" onclick="clearFilter('status')">وضعیت: ${currentFilters.status} ✕</span>`);
  if (currentFilters.priority) chips.push(`<span class="chip chip-${currentFilters.priority}" onclick="clearFilter('priority')">اولویت: ${currentFilters.priority} ✕</span>`);
  if (currentFilters.tag) chips.push(`<span class="chip" onclick="clearFilter('tag')">برچسب: ${currentFilters.tag} ✕</span>`);
  if (currentFilters.due_after) chips.push(`<span class="chip" onclick="clearFilter('due_after')">از: ${currentFilters.due_after} ✕</span>`);
  if (currentFilters.due_before) chips.push(`<span class="chip" onclick="clearFilter('due_before')">تا: ${currentFilters.due_before} ✕</span>`);
  el("active-filter-chips").innerHTML = chips.join("");
}

function clearFilter(key) {
  currentFilters[key] = "";
  const map = { q: "filter-q", status: "filter-status", priority: "filter-priority", tag: "filter-tag", due_after: "filter-due-after", due_before: "filter-due-before" };
  if (map[key]) el(map[key]).value = "";
  renderFilterChips();
  switchView(currentView);
}

// ── Kanban render ─────────────────────────────────────────────────────────────
function renderKanban(tasks) {
  sortableInstances.forEach(s => s.destroy());
  sortableInstances = [];
  const cols = { todo: [], doing: [], done: [] };
  tasks.forEach(t => { if (!t.parent_id && cols[t.status]) cols[t.status].push(t); });
  for (const [status, list] of Object.entries(cols)) {
    const container = el(`col-${status}`);
    el(`count-${status}`).textContent = list.length;
    container.innerHTML = list.sort((a, b) => a.position - b.position)
      .map(t => renderKanbanCard(t)).join("");
    sortableInstances.push(Sortable.create(container, {
      group: "kanban",
      animation: 150,
      onEnd: onKanbanDragEnd,
    }));
  }
}

function renderKanbanCard(t) {
  const due = t.due_at ? t.due_at.slice(0, 10) : null;
  const dueCls = due ? getDueCls(due) : "";
  const tags = t.tags ? t.tags.split(", ").filter(Boolean) : [];
  const colors = t.tag_colors ? t.tag_colors.split(", ") : [];
  const tagHtml = tags.map((n, i) =>
    `<span class="tag-chip" style="background:${colors[i] || '#6366f1'}20;border-color:${colors[i] || '#6366f1'};color:${colors[i] || '#6366f1'}">${n}</span>`
  ).join("");
  const recIcon = t.recurrence ? ` <span title="${t.recurrence}">🔄</span>` : "";
  return `
    <div class="kanban-card prio-${t.priority}" data-id="${t.id}" onclick="openTask(${t.id}, ${t.board_id || 'null'})">
      <div class="card-title">${escHtml(t.title)}${recIcon}</div>
      <div class="card-meta">
        <span class="badge badge-${t.priority}">${t.priority}</span>
        ${due ? `<span class="due-badge ${dueCls}">${due}</span>` : ""}
        ${t.assignee_email ? `<span class="assignee-chip" title="${t.assignee_email}">👤</span>` : ""}
      </div>
      ${tagHtml ? `<div class="card-tags">${tagHtml}</div>` : ""}
    </div>`;
}

function getDueCls(due) {
  const today = new Date().toISOString().slice(0, 10);
  if (due < today) return "overdue";
  const soon = new Date(); soon.setDate(soon.getDate() + 3);
  if (due <= soon.toISOString().slice(0, 10)) return "due-soon";
  return "";
}

async function onKanbanDragEnd(evt) {
  if (!currentBoardId) return;
  // Don't save layout when filters are active (board would be incomplete)
  if (hasActiveFilters()) {
    toast("برای ذخیره ترتیب، فیلترها را پاک کنید", "info");
    return;
  }
  const board = { todo: [], doing: [], done: [] };
  for (const status of ["todo", "doing", "done"]) {
    el(`col-${status}`).querySelectorAll(".kanban-card[data-id]").forEach(c => {
      board[status].push(parseInt(c.dataset.id));
    });
  }
  const res = await apiFetch(`/api/task-boards/${currentBoardId}/layout`, "PUT", board);
  if (!res.ok) toast("خطا در ذخیره ترتیب", "error");
}

// ── Task list render ──────────────────────────────────────────────────────────
function renderTaskList(tasks) {
  const container = el("task-list-container");
  if (!tasks.length) { container.innerHTML = '<p class="empty-state">هیچ تسکی یافت نشد.</p>'; return; }
  container.innerHTML = `
    <table class="task-table">
      <thead><tr>
        <th>عنوان</th><th>وضعیت</th><th>اولویت</th><th>سررسید</th><th>برچسب</th><th>برد</th>
      </tr></thead>
      <tbody>
        ${tasks.map(t => {
          const due = t.due_at ? t.due_at.slice(0, 10) : "—";
          const dueCls = t.due_at ? getDueCls(t.due_at.slice(0, 10)) : "";
          return `<tr class="task-row" onclick="openTask(${t.id}, ${t.board_id || 'null'})">
            <td>${escHtml(t.title)}${t.recurrence ? ' 🔄' : ''}</td>
            <td><span class="status-badge status-${t.status}">${t.status}</span></td>
            <td><span class="badge badge-${t.priority}">${t.priority}</span></td>
            <td class="${dueCls}">${due}</td>
            <td>${t.tags || "—"}</td>
            <td>${t.board_title || "—"}</td>
          </tr>`;
        }).join("")}
      </tbody>
    </table>`;
}

// ── Calendar ──────────────────────────────────────────────────────────────────
function renderCalendar(tasks) {
  const label = new Date(calYear, calMonth, 1).toLocaleDateString("fa-IR", { year: "numeric", month: "long" });
  el("calendar-month-label").textContent = label;
  const byDay = {};
  tasks.forEach(t => {
    if (t.due_at) {
      const d = t.due_at.slice(0, 10);
      (byDay[d] = byDay[d] || []).push(t);
    }
  });
  const firstDay = new Date(calYear, calMonth, 1).getDay(); // 0=Sun
  const daysInMonth = new Date(calYear, calMonth + 1, 0).getDate();
  const today = new Date().toISOString().slice(0, 10);
  let html = "";
  for (let i = 0; i < firstDay; i++) html += '<div class="cal-cell empty"></div>';
  for (let d = 1; d <= daysInMonth; d++) {
    const dateStr = `${calYear}-${String(calMonth + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const isToday = dateStr === today;
    const dayTasks = byDay[dateStr] || [];
    html += `<div class="cal-cell${isToday ? " cal-today" : ""}">
      <div class="cal-day-num">${d}</div>
      ${dayTasks.map(t => `<div class="cal-task prio-${t.priority}" onclick="openTask(${t.id}, ${t.board_id || 'null'})">${escHtml(t.title)}</div>`).join("")}
    </div>`;
  }
  el("calendar-grid").innerHTML = html;
}

function calPrevMonth() { calMonth--; if (calMonth < 0) { calMonth = 11; calYear--; } renderCalendar(currentTasks); }
function calNextMonth() { calMonth++; if (calMonth > 11) { calMonth = 0; calYear++; } renderCalendar(currentTasks); }

// ── Task Modal ────────────────────────────────────────────────────────────────
function showNewTaskModal() {
  editingTaskId = null;
  el("modal-title-label").textContent = "تسک جدید";
  el("task-title-input").value = "";
  el("task-status-input").value = "todo";
  el("task-priority-input").value = "medium";
  el("task-due-input").value = "";
  el("task-tags-input").value = "";
  el("task-body-input").value = "";
  el("task-assignee-input").value = "";
  el("task-recurrence-input").value = "";
  el("task-reminder-input").value = "";
  el("delete-task-btn").classList.add("hidden");
  el("subtask-list").innerHTML = "";
  el("attachment-list").innerHTML = "";
  el("comment-section").classList.add("hidden");
  el("activity-section").classList.add("hidden");
  el("task-modal").classList.remove("hidden");
  el("task-title-input").focus();
}

/**
 * Open the task detail modal for any task, even from cross-board views.
 * boardId is resolved in priority order:
 *   1. Explicitly passed by the caller (from task card data)
 *   2. Found in currentTasks (populated by the active view)
 *   3. Falls back to currentBoardId as last resort
 */
async function openTask(taskId, boardId = null) {
  // Resolve the correct board for this task
  const cached = currentTasks.find(t => t.id === taskId);
  const resolvedBoardId = boardId || cached?.board_id || currentBoardId;
  if (!resolvedBoardId) return;

  const res = await fetch(`/api/task-boards/${resolvedBoardId}/tasks/${taskId}`);
  if (!res.ok) return;
  const t = await res.json();

  // Store both so all modal sub-operations use the right board
  editingTaskId = taskId;
  editingBoardId = t.board_id || resolvedBoardId;

  el("modal-title-label").textContent = "ویرایش تسک";
  el("task-title-input").value = t.title || "";
  el("task-status-input").value = t.status || "todo";
  el("task-priority-input").value = t.priority || "medium";
  el("task-due-input").value = t.due_at ? t.due_at.slice(0, 10) : "";
  el("task-tags-input").value = t.tags || "";
  el("task-body-input").value = t.body || "";
  el("task-assignee-input").value = t.assignee_email || "";
  el("task-recurrence-input").value = t.recurrence || "";
  el("delete-task-btn").classList.remove("hidden");
  el("comment-section").classList.remove("hidden");
  el("activity-section").classList.remove("hidden");
  el("task-modal").classList.remove("hidden");
  loadSubtasks(taskId);
  loadAttachments(taskId);
  loadComments(taskId);
  loadActivity(taskId);
}

function closeTaskModal() {
  el("task-modal").classList.add("hidden");
  editingTaskId = null;
  editingBoardId = null;
}
function modalBgClick(e) { if (e.target === el("task-modal")) closeTaskModal(); }

async function saveTask() {
  const title = el("task-title-input").value.trim();
  if (!title) { toast("عنوان تسک نمی‌تواند خالی باشد", "error"); return; }
  const payload = {
    title,
    body: el("task-body-input").value,
    status: el("task-status-input").value,
    priority: el("task-priority-input").value,
    due_at: el("task-due-input").value || null,
    tags: el("task-tags-input").value.split(",").map(t => t.trim()).filter(Boolean),
    assignee_email: el("task-assignee-input").value.trim() || null,
    recurrence: el("task-recurrence-input").value || null,
  };
  if (editingTaskId) {
    await apiFetch(`/api/task-boards/${editingBoardId}/tasks/${editingTaskId}`, "PATCH", payload);
    toast("تسک به‌روزرسانی شد");
  } else {
    await apiFetch(`/api/task-boards/${currentBoardId}/tasks`, "POST", payload);
    toast("تسک ایجاد شد");
  }
  closeTaskModal();
  await switchView(currentView);
}

async function deleteCurrentTask() {
  if (!editingTaskId || !confirm("آیا مطمئن هستید؟")) return;
  await apiFetch(`/api/task-boards/${editingBoardId}/tasks/${editingTaskId}`, "DELETE");
  closeTaskModal();
  toast("تسک حذف شد", "error");
  await switchView(currentView);
}

// ── Subtasks ──────────────────────────────────────────────────────────────────
async function loadSubtasks(taskId) {
  const res = await fetch(`/api/task-boards/${editingBoardId}/tasks/${taskId}/subtasks`);
  const subtasks = res.ok ? await res.json() : [];
  el("subtask-list").innerHTML = subtasks.map(s => `
    <div class="subtask-item">
      <input type="checkbox" ${s.status === "done" ? "checked" : ""}
        onchange="toggleSubtask(${s.id}, this.checked)" />
      <span>${escHtml(s.title)}</span>
      <button class="btn-icon" onclick="deleteSubtask(${s.id})">🗑️</button>
    </div>`).join("");
}

function subtaskKeydown(e) { if (e.key === "Enter") addSubtask(); }

async function addSubtask() {
  if (!editingTaskId) return;
  const title = el("new-subtask-input").value.trim();
  if (!title) return;
  await apiFetch(`/api/task-boards/${editingBoardId}/tasks`, "POST", {
    title, parent_id: editingTaskId, status: "todo", priority: "medium",
  });
  el("new-subtask-input").value = "";
  loadSubtasks(editingTaskId);
}

async function toggleSubtask(id, done) {
  await apiFetch(`/api/task-boards/${editingBoardId}/tasks/${id}`, "PATCH", { status: done ? "done" : "todo" });
}

async function deleteSubtask(id) {
  await apiFetch(`/api/task-boards/${editingBoardId}/tasks/${id}`, "DELETE");
  loadSubtasks(editingTaskId);
}

// ── Attachments ───────────────────────────────────────────────────────────────
async function loadAttachments(taskId) {
  const res = await fetch(`/api/task-boards/${editingBoardId}/tasks/${taskId}/attachments`);
  const atts = res.ok ? await res.json() : [];
  el("attachment-list").innerHTML = atts.map(a => `
    <div class="attachment-item">
      <span>📎 ${escHtml(a.filename)}</span>
      <button class="btn-icon" onclick="deleteAtt(${a.id})">🗑️</button>
    </div>`).join("");
}

async function uploadAttachment() {
  if (!editingTaskId) return;
  const file = el("attachment-file").files[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(`/api/task-boards/${editingBoardId}/tasks/${editingTaskId}/attachments`, { method: "POST", body: fd });
  if (res.ok) { toast("فایل آپلود شد"); loadAttachments(editingTaskId); }
  else toast("خطا در آپلود", "error");
  el("attachment-file").value = "";
}

async function deleteAtt(attId) {
  await apiFetch(`/api/attachments/${attId}`, "DELETE");
  loadAttachments(editingTaskId);
}

// ── Comments ──────────────────────────────────────────────────────────────────
async function loadComments(taskId) {
  const res = await fetch(`/api/task-boards/${editingBoardId}/tasks/${taskId}/comments`);
  const comments = res.ok ? await res.json() : [];
  el("comment-list").innerHTML = comments.map(c => `
    <div class="comment-item">
      <span class="comment-author">${c.author_email}</span>
      <span class="comment-body">${escHtml(c.body)}</span>
      <span class="comment-date">${c.created_at.slice(0, 16)}</span>
      <button class="btn-icon" onclick="deleteCommentItem(${c.id})">🗑️</button>
    </div>`).join("");
}

function commentKeydown(e) { if (e.key === "Enter") addComment(); }

async function addComment() {
  if (!editingTaskId) return;
  const body = el("new-comment-input").value.trim();
  if (!body) return;
  await apiFetch(`/api/task-boards/${editingBoardId}/tasks/${editingTaskId}/comments`, "POST", { body });
  el("new-comment-input").value = "";
  loadComments(editingTaskId);
}

async function deleteCommentItem(id) {
  await apiFetch(`/api/comments/${id}`, "DELETE");
  loadComments(editingTaskId);
}

// ── Activity ──────────────────────────────────────────────────────────────────
async function loadActivity(taskId) {
  const res = await fetch(`/api/task-boards/${editingBoardId}/tasks/${taskId}/activity`);
  const acts = res.ok ? await res.json() : [];
  el("activity-list").innerHTML = acts.map(a => `
    <div class="activity-item">
      <span class="activity-action">${a.action}</span>
      <span class="activity-detail">${escHtml(a.detail || "")}</span>
      <span class="activity-date">${a.created_at.slice(0, 16)}</span>
    </div>`).join("") || '<p class="empty-state">هیچ فعالیتی ثبت نشده.</p>';
}

// ── Reminders ─────────────────────────────────────────────────────────────────
async function saveReminder() {
  if (!editingTaskId) return;
  const val = el("task-reminder-input").value;
  if (!val) return;
  await apiFetch(`/api/task-boards/${editingBoardId}/tasks/${editingTaskId}/reminders`, "POST", { remind_at: val });
  toast("یادآور ثبت شد");
}

async function pollReminders() {
  try {
    const res = await fetch("/api/reminders/due");
    if (!res.ok) return;
    const due = await res.json();
    due.forEach(r => {
      if (Notification.permission === "granted") {
        new Notification(`iNotion یادآور: ${r.task_title}`, {
          body: `موعد: ${r.remind_at}`,
          icon: "/static/favicon.ico",
        });
      } else if (Notification.permission !== "denied") {
        Notification.requestPermission().then(p => {
          if (p === "granted") new Notification(`iNotion: ${r.task_title}`);
        });
      }
      toast(`🔔 یادآور: ${r.task_title}`, "info", 8000);
    });
  } catch { /* silent */ }
}

// ── Agent (SSE Streaming) ─────────────────────────────────────────────────────
function toggleAgent() {
  agentVisible = !agentVisible;
  el("agent-sidebar").classList.toggle("hidden", !agentVisible);
  el("agent-toggle-btn").textContent = agentVisible ? "✕ Agent" : "🤖 Agent";
}

function agentKeydown(e) { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendAgentMessage(); } }

async function sendAgentMessage() {
  const input = el("agent-input");
  const msg = input.value.trim();
  if (!msg) return;
  input.value = "";
  appendAgentBubble("user", msg);
  el("agent-messages").querySelector(".agent-empty-hint")?.remove();

  const thinkingEl = appendAgentBubble("assistant", "...", true);
  let fullText = "";

  try {
    const res = await fetch("/api/agent/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: msg, board_id: currentBoardId }),
    });
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop();
      for (const line of lines) {
        if (!line.startsWith("data: ")) continue;
        const data = line.slice(6);
        if (data === "[DONE]") break;
        if (data.startsWith("[ERROR]")) { thinkingEl.textContent = data; break; }
        const text = data.replace(/\\n/g, "\n");
        fullText += text;
        thinkingEl.textContent = fullText;
        el("agent-messages").scrollTop = el("agent-messages").scrollHeight;
      }
    }
  } catch (e) {
    thinkingEl.textContent = `خطا: ${e.message}`;
  }

  // refresh view after agent may have mutated tasks
  await switchView(currentView);
}

function appendAgentBubble(role, text, isStreaming = false) {
  const wrap = document.createElement("div");
  wrap.className = `agent-bubble agent-${role}`;
  if (isStreaming) wrap.classList.add("streaming");
  wrap.textContent = text;
  el("agent-messages").appendChild(wrap);
  el("agent-messages").scrollTop = el("agent-messages").scrollHeight;
  return wrap;
}

// ── Voice (Whisper) ───────────────────────────────────────────────────────────
async function startRecording() {
  if (isRecording) return;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    audioChunks = [];
    mediaRecorder = new MediaRecorder(stream, { mimeType: "audio/webm" });
    mediaRecorder.ondataavailable = e => audioChunks.push(e.data);
    mediaRecorder.start();
    isRecording = true;
    el("mic-btn").classList.add("recording");
    el("mic-btn").title = "در حال ضبط... رها کنید تا ارسال شود";
  } catch (e) {
    toast("دسترسی به میکروفون رد شد", "error");
  }
}

function stopRecording() {
  if (!isRecording || !mediaRecorder) return;
  isRecording = false;
  el("mic-btn").classList.remove("recording");
  el("mic-btn").title = "ضبط صدا";
  mediaRecorder.onstop = async () => {
    const blob = new Blob(audioChunks, { type: "audio/webm" });
    const fd = new FormData();
    fd.append("audio", blob, "voice.webm");
    toast("در حال تبدیل صدا به متن...", "info");
    try {
      const res = await fetch("/api/voice/transcribe", { method: "POST", body: fd });
      if (!res.ok) throw new Error("server error");
      const data = await res.json();
      if (data.text) {
        el("agent-input").value = data.text;
        el("agent-input").focus();
        toast("صدا به متن تبدیل شد");
      }
    } catch (e) {
      toast("خطا در تبدیل صدا: " + e.message, "error");
    }
    mediaRecorder.stream.getTracks().forEach(t => t.stop());
  };
  mediaRecorder.stop();
}

// ── Toast ─────────────────────────────────────────────────────────────────────
function toast(msg, type = "success", duration = 3500) {
  const t = document.createElement("div");
  t.className = `toast toast-${type}`;
  t.textContent = msg;
  el("toast-container").appendChild(t);
  setTimeout(() => t.remove(), duration);
}

// ── Helpers ───────────────────────────────────────────────────────────────────
function el(id) { return document.getElementById(id); }
function escHtml(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }

async function apiFetch(url, method = "GET", body = null) {
  const opts = { method, headers: {} };
  if (body) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  return fetch(url, opts);
}

function showError(id, msg) {
  const e = el(id);
  e.textContent = msg;
  e.classList.remove("hidden");
}
