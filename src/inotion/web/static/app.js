/**
 * iNotion Frontend — v0.9
 * Views: Board (Kanban), Inbox, Today, Upcoming, List, Calendar, Mine
 * Features: Filters, Agent (SSE), Voice (Whisper), Reminders, Comments, Subtasks,
 *           Dark Mode, Command Palette, Keyboard Shortcuts, Quick-Add FAB + NLP,
 *           Inbox Bell, Stats Widget, Board Templates, PWA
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
let cpActiveIndex = -1;
let cpItems = [];
let selectedTemplate = "blank";
let fabOpen = false;
let isLoggedIn = false;  // set to true after successful auth
/** Agent LLM: 'deepseek' | 'openai' — synced with server when logged in, else localStorage */
let userAiProvider = "deepseek";
let currentUserIsAdmin = false;
let attCache = null;
let aiSettingsPersist = false;
const currentFilters = { q: "", status: "", priority: "", tag: "", due_after: "", due_before: "" };

// ── Init ──────────────────────────────────────────────────────────────────────
(async function init() {
  loadTheme();
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.getRegistrations().then((rs) => rs.forEach((r) => r.unregister())).catch(() => {});
  }
  await detectAuth();
  // Only start polling after successful authentication
  if (isLoggedIn) {
    setInterval(pollReminders, 60000);
    setInterval(pollInbox, 120000);
    pollReminders();
  }
})();

async function detectAuth() {
  try {
    const res = await fetch("/api/health");
    if (!res.ok) throw new Error("server error");
    const boards_res = await fetch("/api/task-boards");
    if (boards_res.status === 401) {
      showAuthGate();
    } else {
      isLoggedIn = true;
      showApp();
      await loadBoards();
    }
  } catch {
    isLoggedIn = true;
    showApp();
    await loadBoards();
  }
}

function showAuthGate() {
  el("auth-gate").classList.remove("hidden");
  el("app").classList.add("hidden");
  fetch("/api/auth/methods").then(r => r.json()).then(d => {
    const methods = Array.isArray(d.methods) ? d.methods : (d.method ? [d.method] : []);
    el("sms-form-wrap").classList.toggle("hidden", !methods.includes("sms"));
    el("email-form-wrap").classList.toggle("hidden", !methods.includes("email"));
    el("password-form-wrap").classList.toggle("hidden", !methods.includes("password"));
    el("google-btn-wrap").classList.toggle("hidden", !methods.includes("google"));
  }).catch(() => {});
}

function showApp() {
  el("auth-gate").classList.add("hidden");
  el("app").classList.remove("hidden");
  renderGreeting("");
  fetch("/api/auth/me").then(r => r.json()).then(d => {
    if (d.logged_in) {
      const badge = el("user-badge");
      badge.textContent = d.name || d.phone || d.email || "";
      badge.classList.remove("hidden");
      el("logout-link").classList.remove("hidden");
      renderGreeting(d.name || "");
      currentUserIsAdmin = Boolean(d.is_admin);
      loadAttendanceBar();
    }
  }).catch(() => {});
  if (Notification.permission === "default") Notification.requestPermission();
  // Register keyboard shortcuts globally
  document.addEventListener("keydown", handleGlobalKey);
  pollInbox();
  void loadUserAiSettings();
}

// ── Dark Mode ─────────────────────────────────────────────────────────────────
function loadTheme() {
  const saved = localStorage.getItem("inotion-theme") || "light";
  document.documentElement.setAttribute("data-theme", saved);
  const btn = el("dark-toggle") || null;
  if (btn) btn.textContent = saved === "dark" ? "☀️" : "🌙";
}
function toggleDarkMode() {
  const cur = document.documentElement.getAttribute("data-theme");
  const next = cur === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  localStorage.setItem("inotion-theme", next);
  const btn = document.querySelector(".dark-toggle");
  if (btn) btn.textContent = next === "dark" ? "☀️" : "🌙";
}
function toggleDensity() {
  const cur = document.documentElement.getAttribute("data-density");
  document.documentElement.setAttribute("data-density", cur === "compact" ? "comfortable" : "compact");
}

// ── User settings (AI provider) ─────────────────────────────────────────────
async function loadUserAiSettings() {
  try {
    const r = await fetch("/api/user/settings");
    if (!r.ok) return;
    const d = await r.json();
    aiSettingsPersist = Boolean(d.persist_available);
    if (aiSettingsPersist) {
      userAiProvider = d.ai_provider === "openai" ? "openai" : "deepseek";
    } else {
      const ls = localStorage.getItem("inotion-ai-provider");
      userAiProvider = (ls === "openai" || ls === "deepseek")
        ? ls
        : (d.ai_provider === "openai" ? "openai" : "deepseek");
    }
    const sel = el("setting-ai-provider");
    if (sel) sel.value = userAiProvider;
    const hint = el("ai-settings-hint");
    if (hint) {
      hint.textContent = aiSettingsPersist
        ? "برای این حساب روی سرور ذخیره می‌شود."
        : "بدون ورود، انتخاب فقط روی این مرورگر است و با هر درخواست Agent ارسال می‌شود.";
    }
    updateAgentModelHint();
  } catch { /* */ }
}

function updateAgentModelHint() {
  const h = el("agent-model-hint");
  if (!h) return;
  const label = userAiProvider === "openai" ? "OpenAI (GPT-4o mini)" : "DeepSeek";
  h.textContent = `${label} · ابزار + حافظه`;
}

function openUserSettings() {
  const sel = el("setting-ai-provider");
  if (sel) sel.value = userAiProvider;
  el("user-settings-modal").classList.remove("hidden");
}

function closeUserSettings() {
  el("user-settings-modal").classList.add("hidden");
}

function toggleFilterBar() {
  const bar = el("filter-bar");
  if (!bar) return;
  bar.classList.toggle("filters-open");
  const btn = el("filter-toggle");
  if (btn) btn.textContent = bar.classList.contains("filters-open") ? "🔍 بستن فیلترها" : "🔍 فیلتر و جستجو";
}

let mobileKanbanTab = "todo";

function setMobileKanbanTab(status) {
  mobileKanbanTab = status;
  document.querySelectorAll(".mktab").forEach(b => {
    b.classList.toggle("active", b.dataset.status === status);
  });
  document.querySelectorAll(".kanban-col").forEach(col => {
    col.classList.toggle("is-mobile-active", col.dataset.status === status);
  });
}

async function applyAiSettings() {
  const sel = el("setting-ai-provider");
  const v = (sel && (sel.value === "openai" || sel.value === "deepseek")) ? sel.value : "deepseek";
  if (aiSettingsPersist) {
    const r = await fetch("/api/user/settings", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ai_provider: v }),
    });
    if (!r.ok) {
      toast("ذخیرهٔ تنظیمات ممکن نشد", "error");
      return;
    }
    const d = await r.json();
    userAiProvider = d.ai_provider === "openai" ? "openai" : "deepseek";
  } else {
    userAiProvider = v;
    try {
      localStorage.setItem("inotion-ai-provider", v);
    } catch { /* */ }
  }
  updateAgentModelHint();
  closeUserSettings();
  toast("تنظیمات AI به‌روز شد", "info", 3000);
}

// ── Keyboard shortcuts ────────────────────────────────────────────────────────
function handleGlobalKey(e) {
  const tag = (document.activeElement?.tagName || "").toLowerCase();
  const inInput = tag === "input" || tag === "textarea" || tag === "select";
  // Cmd/Ctrl+K → command palette (always)
  if ((e.metaKey || e.ctrlKey) && e.key === "k") {
    e.preventDefault();
    openCommandPalette();
    return;
  }
  if (inInput) return;
  switch (e.key) {
    case "c": case "C": showNewTaskModal(); break;
    case "f": case "F": el("filter-q")?.focus(); break;
    case "1": switchView("board"); break;
    case "2": switchView("list"); break;
    case "3": switchView("calendar"); break;
    case "4": switchView("today"); break;
    case "5": switchView("mine"); break;
    case "Escape":
      closeTaskModal();
      closeCommandPalette();
      closeFab();
      break;
  }
}

// ── Inbox Bell ────────────────────────────────────────────────────────────────
async function pollInbox() {
  try {
    const res = await fetch("/api/inbox");
    if (!res.ok) return;
    const data = await res.json();
    const total = data.total || 0;
    const badge = el("inbox-badge");
    if (total > 0) {
      badge.textContent = total > 9 ? "9+" : total;
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  } catch { /* silent */ }
}

function toggleInboxDropdown() {
  const dd = el("inbox-dropdown");
  if (!dd.classList.contains("hidden")) {
    dd.classList.add("hidden");
    return;
  }
  loadInboxDropdown();
}

async function loadInboxDropdown() {
  const dd = el("inbox-dropdown");
  dd.innerHTML = '<div class="inbox-empty">در حال بارگذاری...</div>';
  dd.classList.remove("hidden");
  try {
    const res = await fetch("/api/inbox");
    if (!res.ok) throw new Error();
    const data = await res.json();
    let html = "";
    if (data.overdue?.length) {
      html += '<div class="inbox-section-title">⚠️ عقب‌افتاده</div>';
      html += data.overdue.slice(0, 5).map(t => `
        <div class="inbox-item" data-click="open-task" data-task-id="${escHtml(t.id)}" data-board-id="${escHtml(t.board_id || "")}" data-close-inbox="1">
          <div class="inbox-item-dot overdue"></div>
          <div class="inbox-item-text">
            <div class="inbox-item-title">${escHtml(t.title)}</div>
            <div class="inbox-item-meta">${escHtml(t.due_at?.slice(0,10) || "")}</div>
          </div>
        </div>`).join("");
    }
    if (data.due_today?.length) {
      html += '<div class="inbox-section-title">☀️ امروز</div>';
      html += data.due_today.slice(0, 5).map(t => `
        <div class="inbox-item" data-click="open-task" data-task-id="${escHtml(t.id)}" data-board-id="${escHtml(t.board_id || "")}" data-close-inbox="1">
          <div class="inbox-item-dot today"></div>
          <div class="inbox-item-text">
            <div class="inbox-item-title">${escHtml(t.title)}</div>
            <div class="inbox-item-meta">${escHtml(t.priority)}</div>
          </div>
        </div>`).join("");
    }
    if (!html) html = '<div class="inbox-empty">🎉 همه چیز در نظم است!</div>';
    dd.innerHTML = html;
  } catch {
    dd.innerHTML = '<div class="inbox-empty">خطا در بارگذاری</div>';
  }
  // close on outside click
  setTimeout(() => document.addEventListener("click", function handler(e) {
    if (!el("inbox-dropdown").contains(e.target) && e.target !== el("inbox-bell-btn")) {
      el("inbox-dropdown").classList.add("hidden");
      document.removeEventListener("click", handler);
    }
  }), 0);
}

// ── Greeting hero & week strip ────────────────────────────────────────────────
function renderGreeting(name) {
  const title = el("greeting-title");
  if (!title) return;
  const h = new Date().getHours();
  let g = "سلام";
  if (h >= 5 && h < 12) g = "صبح بخیر";
  else if (h >= 12 && h < 15) g = "ظهر بخیر";
  else if (h >= 15 && h < 19) g = "عصر بخیر";
  else if (h >= 19 || h < 5) g = "شب بخیر";
  title.textContent = name ? `${g}، ${name} 👋` : `${g} 👋`;
  const dateEl = el("greeting-date");
  if (dateEl) {
    dateEl.textContent = new Date().toLocaleDateString("fa-IR", { dateStyle: "full" });
  }
}

const WEEK_DAY_NAMES = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"];
const JALALI_MONTHS = ["فروردین","اردیبهشت","خرداد","تیر","مرداد","شهریور","مهر","آبان","آذر","دی","بهمن","اسفند"];
const GREG_MONTHS = ["January","February","March","April","May","June","July","August","September","October","November","December"];
let attDtState = { gy: 2026, gm: 9, gd: 12, hour: 8, minute: 30, timeOn: true, onSubmit: null };

function gregorianToJalali(gy, gm, gd) {
  const gdm = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];
  const gy2 = gm > 2 ? gy + 1 : gy;
  let days = 355666 + 365 * gy + Math.floor((gy2 + 3) / 4) - Math.floor((gy2 + 99) / 100) + Math.floor((gy2 + 399) / 400) + gd + gdm[gm - 1];
  let jy = -1595 + 33 * Math.floor(days / 12053);
  days %= 12053;
  jy += 4 * Math.floor(days / 1461);
  days %= 1461;
  if (days > 365) { jy += Math.floor((days - 1) / 365); days = (days - 1) % 365; }
  let jm, jd;
  if (days < 186) { jm = 1 + Math.floor(days / 31); jd = 1 + (days % 31); }
  else { jm = 7 + Math.floor((days - 186) / 30); jd = 1 + ((days - 186) % 30); }
  return { jy, jm, jd };
}
function jalaliToGregorian(jy, jm, jd) {
  const jy2 = jy + 1595;
  let days = -355668 + (365 * jy2) + Math.floor(jy2 / 33) * 8 + Math.floor(((jy2 % 33) + 3) / 4) + jd;
  days += jm < 7 ? (jm - 1) * 31 : ((jm - 7) * 30) + 186;
  let gy = 400 * Math.floor(days / 146097);
  days %= 146097;
  if (days > 36524) {
    gy += 100 * Math.floor((days - 1) / 36524);
    days = (days - 1) % 36524;
    if (days >= 365) days += 1;
  }
  gy += 4 * Math.floor(days / 1461);
  days %= 1461;
  if (days > 365) { gy += Math.floor((days - 1) / 365); days = (days - 1) % 365; }
  let gd = days + 1;
  const leap = (gy % 4 === 0 && gy % 100 !== 0) || (gy % 400 === 0);
  const sal = [0, 31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  let gm = 1;
  for (let i = 1; i <= 12; i++) {
    if (gd <= sal[i]) { gm = i; break; }
    gd -= sal[i];
  }
  return { gy, gm, gd };
}
function jalaliMonthLength(jy, jm) {
  if (jm <= 6) return 31;
  if (jm <= 11) return 30;
  const g = jalaliToGregorian(jy, 12, 30);
  const n = gregorianToJalali(g.gy, g.gm, g.gd);
  return n.jm === 12 ? 30 : 29;
}
function attYmd(gy, gm, gd) {
  return `${gy}-${String(gm).padStart(2, "0")}-${String(gd).padStart(2, "0")}`;
}
function parseYmd(s) {
  const [y, m, d] = (s || "").split("-").map(Number);
  return { gy: y, gm: m, gd: d };
}
function attDateFa(isoDate) {
  if (!isoDate) return "—";
  const d = new Date(`${isoDate}T12:00:00`);
  if (Number.isNaN(d.getTime())) return isoDate;
  return d.toLocaleDateString("fa-IR", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
}
function attDateShort(isoDate) {
  if (!isoDate) return "—";
  const d = new Date(`${isoDate}T12:00:00`);
  if (Number.isNaN(d.getTime())) return isoDate;
  return d.toLocaleDateString("fa-IR", { day: "numeric", month: "short", year: "numeric" });
}

function attClock(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleTimeString("fa-IR", { hour: "2-digit", minute: "2-digit" });
}
function attSourceBadge(src) {
  if (src === "manual") return `<span class="att-source-manual">دستی</span>`;
  if (src === "live") return `<span class="att-source-live">زنده</span>`;
  return "";
}
function attStatusFa(s) {
  return {
    present: "حاضر", open: "داخل شرکت", absent: "غایب", leave: "مرخصی",
    weekend: "تعطیل", remote: "دورکاری", holiday: "تعطیل رسمی",
  }[s] || s;
}

function attLeaveTypeFa(t) {
  return { daily: "روزانه", hourly: "ساعتی", sick: "استعلاجی", remote: "دورکاری" }[t] || t;
}
function attLeaveStatusFa(s) {
  return { pending: "در انتظار تأیید", approved: "تأیید شد", rejected: "رد شد" }[s] || s;
}

function attPolicyHint(p) {
  if (!p) return "";
  return "ورود ۸ تا ۹ جریمه ندارد. بعد از ۹، هر ۶۰ دقیقه تأخیر ۲۰ دقیقه کسر می‌شود (۱۵→۵، ۳۰→۱۰). خروج زودتر و ناهار/استراحت کسر نمی‌شود. اضافه‌کار نداریم؛ آخر ماه فقط ساعت خالص اعلام می‌شود. تعطیل: پنجشنبه، جمعه و تعطیلات رسمی شمسی. دورکاری فقط با تأیید ادمین. اگر ورود اشتباه زده شد، ورود دستی بزن تا ادمین تأیید کند. اگر خروج دیروز جا ماند، تا ۱۲ ظهر فردا می‌توان زنده بست.";
}

async function loadAttendanceBar() {
  const bar = el("attendance-bar");
  if (!bar) return;
  try {
    const res = await fetch("/api/attendance/me");
    if (res.status === 401) { bar.classList.add("hidden"); return; }
    if (!res.ok) return;
    attCache = await res.json();
    currentUserIsAdmin = Boolean(attCache.is_admin);
    const day = attCache.day;
    let status = "هنوز ورود نزدی";
    if (day?.check_in_at && !day.check_out_at) status = `وارد شدی ${escHtml(attClock(day.check_in_at))} ${attSourceBadge(day.check_in_source)}`;
    else if (day?.check_in_at && day.check_out_at) status = `خروج ${escHtml(attClock(day.check_out_at))} · خالص ${escHtml(day.net_label)}`;
    else if (attCache.on_remote) status = "امروز دورکاری تأییدشده";
    else if (attCache.on_leave) status = "امروز مرخصی تأییدشده داری";
    else if (attCache.off_day) status = `امروز تعطیل است (${escHtml(attCache.off_reason || "پنجشنبه / جمعه / رسمی")})`;
    const warn = attCache.open_yesterday
      ? `<div style="color:var(--warning);font-size:12px;margin-top:4px">دیروز خروج نزدی${attCache.can_close_yesterday_live ? " — تا ۱۲ ظهر می‌توانی زنده ببندی" : " — فرصت زنده تمام شد؛ ثبت دستی بزن"}</div>`
      : "";
    const canIn = !day?.check_in_at;
    const canOut = Boolean(day?.check_in_at && !day.check_out_at)
      || Boolean(attCache.open_yesterday && attCache.can_close_yesterday_live);
    bar.innerHTML = `
      <div class="attendance-bar-meta">
        <strong>حضور امروز</strong>
        <span>${status}</span>${warn}
      </div>
      <div class="attendance-bar-actions">
        <button class="btn btn-sm btn-primary" ${canIn ? "" : "disabled"} onclick="attendancePunch('in','live')">ورود</button>
        <button class="btn btn-sm btn-outline" ${canOut ? "" : "disabled"} onclick="attendancePunch('out','live')">خروج</button>
        <button class="btn btn-sm btn-ghost" onclick="switchView('attendance')">جزئیات</button>
      </div>`;
    bar.classList.remove("hidden");
  } catch { /* silent */ }
}

async function attendancePunch(kind, source, extra = {}) {
  const path = kind === "in" ? "/api/attendance/check-in" : "/api/attendance/check-out";
  const res = await apiFetch(path, "POST", { source, ...extra });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) {
    toast(d.detail || "ثبت نشد", "error");
    return;
  }
  if (d.pending) toast("درخواست اصلاح ثبت شد — منتظر تأیید ادمین");
  else toast(kind === "in" ? "ورود ثبت شد" : "خروج ثبت شد");
  await loadAttendanceBar();
  if (currentView === "attendance") await renderAttendanceView();
}

function attendanceManual(kind, workDate) {
  const today = attCache?.today || attYmd(new Date().getFullYear(), new Date().getMonth() + 1, new Date().getDate());
  const wd = workDate || today;
  const hist = (attCache?.history || []).find(h => h.work_date === wd);
  const day = wd === attCache?.today ? attCache?.day : hist;
  let hour = kind === "in" ? 8 : 17;
  let minute = kind === "in" ? 30 : 0;
  const iso = kind === "in" ? day?.check_in_at : day?.check_out_at;
  if (iso) {
    const dt = new Date(iso);
    if (!Number.isNaN(dt.getTime())) { hour = dt.getHours(); minute = dt.getMinutes(); }
  }
  openAttDateTimeModal({
    title: kind === "in" ? "ورود دستی / اصلاح ورود" : "خروج دستی / اصلاح خروج",
    workDate: wd,
    hour,
    minute,
    timeOn: true,
    onSubmit: ({ at, reason }) => attendancePunch(kind, "manual", { at, work_date: wd, reason }),
  });
}

function openAttDateTimeModal({ title, workDate, hour = 8, minute = 30, timeOn = true, onSubmit }) {
  const { gy, gm, gd } = parseYmd(workDate);
  attDtState = { gy, gm, gd, hour, minute, timeOn, onSubmit };
  el("att-dt-title").textContent = title || "ثبت ساعت";
  el("att-dt-hour").value = String(hour).padStart(2, "0");
  el("att-dt-minute").value = String(minute).padStart(2, "0");
  el("att-dt-reason").value = "";
  el("att-dt-time-row").classList.toggle("hidden", !timeOn);
  renderAttCalendars();
  el("att-dt-modal").classList.remove("hidden");
}
function closeAttDateTimeModal() { el("att-dt-modal")?.classList.add("hidden"); }
function attCalShift(dir) {
  let { jy, jm } = gregorianToJalali(attDtState.gy, attDtState.gm, attDtState.gd);
  jm += dir;
  if (jm < 1) { jm = 12; jy -= 1; }
  if (jm > 12) { jm = 1; jy += 1; }
  const g = jalaliToGregorian(jy, jm, Math.min(attDtState.gd, 29));
  attDtState.gy = g.gy; attDtState.gm = g.gm; attDtState.gd = g.gd;
  renderAttCalendars();
}
function renderAttCalendars() {
  const { gy, gm, gd } = attDtState;
  const j = gregorianToJalali(gy, gm, gd);
  el("att-cal-j-title").textContent = `${JALALI_MONTHS[j.jm - 1]} ${j.jy}`;
  el("att-cal-g-title").textContent = `${GREG_MONTHS[gm - 1]} ${gy}`;
  const jFirst = jalaliToGregorian(j.jy, j.jm, 1);
  const jFirstDate = new Date(jFirst.gy, jFirst.gm - 1, jFirst.gd);
  const jPad = (jFirstDate.getDay() + 1) % 7; // Sat=0
  const jLen = jalaliMonthLength(j.jy, j.jm);
  const jBox = el("att-cal-jalali");
  const jCells = [];
  for (let i = 0; i < jPad; i++) jCells.push("<span></span>");
  for (let d = 1; d <= jLen; d++) {
    const g = jalaliToGregorian(j.jy, j.jm, d);
    const ymd = attYmd(g.gy, g.gm, g.gd);
    const dt = new Date(g.gy, g.gm - 1, g.gd);
    const off = dt.getDay() === 4 || dt.getDay() === 5;
    const sel = g.gy === gy && g.gm === gm && g.gd === gd;
    jCells.push(`<button type="button" class="${sel ? "selected" : ""} ${off ? "off" : ""}" data-click="att-pick-ymd" data-ymd="${escHtml(ymd)}">${d}</button>`);
  }
  jBox.innerHTML = jCells.join("");
  const gFirst = new Date(gy, gm - 1, 1);
  const gPad = gFirst.getDay(); // Sun=0
  const gLen = new Date(gy, gm, 0).getDate();
  const gBox = el("att-cal-greg");
  const gCells = [];
  for (let i = 0; i < gPad; i++) gCells.push('<span></span>');
  for (let d = 1; d <= gLen; d++) {
    const dt = new Date(gy, gm - 1, d);
    const ymd = attYmd(gy, gm, d);
    const off = dt.getDay() === 4 || dt.getDay() === 5;
    const sel = d === gd;
    gCells.push(`<button type="button" class="${sel ? "selected" : ""} ${off ? "off" : ""}" data-click="att-pick-ymd" data-ymd="${escHtml(ymd)}">${d}</button>`);
  }
  gBox.innerHTML = gCells.join("");
  const hh = String(el("att-dt-hour").value || attDtState.hour).padStart(2, "0");
  const mm = String(el("att-dt-minute").value || attDtState.minute).padStart(2, "0");
  el("att-dt-selected").textContent = `${attDateFa(attYmd(gy, gm, gd))}  ·  میلادی ${attYmd(gy, gm, gd)}  ·  ${hh}:${mm}`;
}
function attPickYmd(ymd) {
  const p = parseYmd(ymd);
  attDtState.gy = p.gy; attDtState.gm = p.gm; attDtState.gd = p.gd;
  renderAttCalendars();
}
async function submitAttDateTimeModal() {
  const hour = Math.max(0, Math.min(23, parseInt(el("att-dt-hour").value, 10) || 0));
  const minute = Math.max(0, Math.min(59, parseInt(el("att-dt-minute").value, 10) || 0));
  const ymd = attYmd(attDtState.gy, attDtState.gm, attDtState.gd);
  const at = `${ymd}T${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;
  const reason = (el("att-dt-reason").value || "").trim();
  const fn = attDtState.onSubmit;
  closeAttDateTimeModal();
  if (fn) await fn({ at, ymd, reason });
}

async function attendanceDeduct() {
  el("att-deduct-reason").value = "";
  el("att-deduct-modal").classList.remove("hidden");
}
function closeAttDeductModal() { el("att-deduct-modal")?.classList.add("hidden"); }
async function submitAttDeduct() {
  const minutes = parseInt(el("att-deduct-minutes").value, 10);
  const reason = (el("att-deduct-reason").value || "").trim();
  if (reason.length < 2) { toast("علت را بنویس", "error"); return; }
  const res = await apiFetch("/api/attendance/deduct", "POST", { minutes, reason, source: "live" });
  if (!res.ok) {
    const d = await res.json().catch(() => ({}));
    toast(d.detail || "ثبت نشد", "error");
    return;
  }
  closeAttDeductModal();
  toast("کسر ساعت ثبت شد");
  await loadAttendanceBar();
  await renderAttendanceView();
}

// ── Leave modal (Jalali range picker) ─────────────────────────────────────
let attLeaveState = { jy: 1405, jm: 6, type: "daily", start: null, end: null };

function attendanceLeave() {
  const today = attCache?.today || attYmd(new Date().getFullYear(), new Date().getMonth() + 1, new Date().getDate());
  const j = gregorianToJalali(...Object.values(parseYmd(today)));
  attLeaveState = { jy: j.jy, jm: j.jm, type: "daily", start: today, end: today };
  el("att-leave-reason").value = "";
  el("att-leave-hourly").classList.add("hidden");
  document.querySelectorAll("#att-leave-types .att-type-chip").forEach(b =>
    b.classList.toggle("active", b.dataset.type === "daily"));
  renderAttLeaveCal();
  el("att-leave-modal").classList.remove("hidden");
}
function closeAttLeaveModal() { el("att-leave-modal")?.classList.add("hidden"); }
function setAttLeaveType(t) {
  attLeaveState.type = t;
  document.querySelectorAll("#att-leave-types .att-type-chip").forEach(b =>
    b.classList.toggle("active", b.dataset.type === t));
  el("att-leave-hourly").classList.toggle("hidden", t !== "hourly");
  renderAttLeaveRange();
}
function attLeaveShift(dir) {
  let { jy, jm } = attLeaveState;
  jm += dir;
  if (jm < 1) { jm = 12; jy -= 1; }
  if (jm > 12) { jm = 1; jy += 1; }
  attLeaveState.jy = jy; attLeaveState.jm = jm;
  renderAttLeaveCal();
}
function attLeavePick(ymd) {
  const s = attLeaveState;
  if (!s.start || (s.start && s.end)) { s.start = ymd; s.end = null; }
  else if (ymd < s.start) { s.end = s.start; s.start = ymd; }
  else { s.end = ymd; }
  if (s.type === "hourly") s.end = s.start;
  renderAttLeaveCal();
}
function renderAttLeaveCal() {
  const { jy, jm, start, end, type } = attLeaveState;
  el("att-leave-cal-title").textContent = `${JALALI_MONTHS[jm - 1]} ${jy}`;
  const first = jalaliToGregorian(jy, jm, 1);
  const pad = (new Date(first.gy, first.gm - 1, first.gd).getDay() + 1) % 7;
  const len = jalaliMonthLength(jy, jm);
  const cells = [];
  for (let i = 0; i < pad; i++) cells.push("<span></span>");
  for (let d = 1; d <= len; d++) {
    const g = jalaliToGregorian(jy, jm, d);
    const ymd = attYmd(g.gy, g.gm, g.gd);
    const dt = new Date(g.gy, g.gm - 1, g.gd);
    const off = dt.getDay() === 4 || dt.getDay() === 5;
    const isStart = ymd === start, isEnd = ymd === (end || start);
    const inRange = start && end && ymd > start && ymd < end;
    cells.push(`<button type="button" class="${isStart || isEnd ? "selected" : ""} ${inRange ? "in-range" : ""} ${off ? "off" : ""}" data-click="att-leave-pick" data-ymd="${escHtml(ymd)}">${d}</button>`);
  }
  el("att-leave-cal").innerHTML = cells.join("");
  renderAttLeaveRange();
}
function renderAttLeaveRange() {
  const s = attLeaveState;
  const end = s.end || s.start;
  const rangeTxt = s.start
    ? (s.end && s.end !== s.start ? `${attDateFa(s.start)} تا ${attDateFa(s.end)}` : attDateFa(s.start))
    : "روی تقویم، روز شروع و پایان را انتخاب کن";
  el("att-leave-range").textContent = rangeTxt;
}
async function submitAttLeave() {
  const s = attLeaveState;
  if (!s.start) { toast("اول تاریخ را از تقویم انتخاب کن", "error"); return; }
  const payload = {
    leave_type: s.type,
    start_date: s.start,
    end_date: s.end || s.start,
    reason: (el("att-leave-reason").value || "").trim(),
  };
  if (s.type === "hourly") {
    const hh = Math.max(0, Math.min(23, parseInt(el("att-leave-hour").value, 10) || 0));
    const mm = Math.max(0, Math.min(59, parseInt(el("att-leave-minute").value, 10) || 0));
    payload.minutes = parseInt(el("att-leave-dur").value, 10);
    payload.start_time = `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
    payload.end_date = payload.start_date;
  }
  const res = await apiFetch("/api/attendance/leave", "POST", payload);
  if (!res.ok) {
    const d = await res.json().catch(() => ({}));
    toast(d.detail || "ثبت نشد", "error");
    return;
  }
  closeAttLeaveModal();
  toast(s.type === "remote" ? "درخواست دورکاری ثبت شد — منتظر تأیید ادمین" : "درخواست مرخصی ثبت شد — منتظر تأیید ادمین");
  await renderAttendanceView();
}

function renderMyAttendancePanel(data) {
  const day = data.day;
  const kpis = day ? `
    <div class="att-kpis">
      <div class="att-kpi"><b>${escHtml(attClock(day.check_in_at))} ${attSourceBadge(day.check_in_source)}</b><small>ورود</small></div>
      <div class="att-kpi"><b>${escHtml(attClock(day.check_out_at))} ${attSourceBadge(day.check_out_source)}</b><small>خروج</small></div>
      <div class="att-kpi"><b>${escHtml(day.late_minutes || 0)} د</b><small>تأخیر بعد ۹</small></div>
      <div class="att-kpi"><b>${escHtml(day.late_penalty_minutes || 0)} د</b><small>کسر تأخیر</small></div>
      <div class="att-kpi"><b>${escHtml(day.extra_deduct_minutes || 0)} د</b><small>کسر روزانه</small></div>
      <div class="att-kpi"><b>${escHtml(day.net_label || "0:00")}</b><small>خالص حضور</small></div>
    </div>` : `<p class="empty-state">هنوز ورود امروز ثبت نشده.</p>`;
  const deds = (day?.deductions || []).map(x =>
    `<li>${escHtml(x.minutes)} دقیقه — ${escHtml(x.reason)} ${attSourceBadge(x.source)}
      <button class="btn-icon" data-click="att-delete-deduct" data-id="${escHtml(x.id)}">✕</button></li>`
  ).join("");
  const hist = (data.history || []).map(h => {
    const pending = (data.pending_corrections || []).filter(c => c.work_date === h.work_date);
    const pin = pending.find(c => c.field === "check_in");
    const pout = pending.find(c => c.field === "check_out");
    return `
    <tr>
      <td>${escHtml(h.date?.short || attDateShort(h.work_date))}</td>
      <td class="att-edit-cell" data-click="att-manual" data-kind="in" data-work-date="${escHtml(h.work_date || "")}">${escHtml(attClock(h.check_in_at))} ${attSourceBadge(h.check_in_source)}${pin ? '<div class="att-pending">اصلاح در انتظار</div>' : ""}</td>
      <td class="att-edit-cell" data-click="att-manual" data-kind="out" data-work-date="${escHtml(h.work_date || "")}">${escHtml(attClock(h.check_out_at))} ${attSourceBadge(h.check_out_source)}${pout ? '<div class="att-pending">اصلاح در انتظار</div>' : ""}</td>
      <td>${escHtml(h.late_penalty_minutes || 0)}</td>
      <td>${escHtml(h.net_label || "—")}</td>
    </tr>`;
  }).join("");
  const leaves = (data.leaves || []).map(l =>
    `<li>${escHtml(attDateShort(l.start_date))} تا ${escHtml(attDateShort(l.end_date))} · ${escHtml(attLeaveTypeFa(l.leave_type))} · ${escHtml(attLeaveStatusFa(l.status))}</li>`
  ).join("") || "<li>مرخصی ثبت‌شده‌ای نیست</li>";
  const month = data.month;
  const monthCard = month ? `
    <div class="att-card">
      <h3>جمع ساعت ${escHtml(month.label || "همین ماه")}</h3>
      <div class="att-kpis">
        <div class="att-kpi"><b>${escHtml(month.net_label)}</b><small>خالص ثبت‌شده</small></div>
        <div class="att-kpi"><b>${escHtml(month.expected_label)}</b><small>موظف (${escHtml(month.workdays)} روز × ۸٫۸ ساعت)</small></div>
        <div class="att-kpi"><b>${escHtml(month.late_penalty_minutes)} د</b><small>جمع کسر تأخیر</small></div>
        <div class="att-kpi"><b>۰</b><small>اضافه‌کار نداریم</small></div>
      </div>
      <p style="font-size:12px;color:var(--text-muted)">روز کاری ${escHtml(month.workdays)} · پنجشنبه/جمعه ${escHtml(month.weekend_days || 0)} · تعطیل رسمی ${escHtml(month.holiday_days || 0)}. خروج زودتر و ناهار کسر نمی‌شود.</p>
    </div>` : "";
  return `
    ${monthCard}
    <div class="att-card">
      <h3>وضعیت من</h3>
      ${kpis}
      <div class="att-actions">
        <button class="btn btn-primary" ${day?.check_in_at ? "disabled" : ""} onclick="attendancePunch('in','live')">ورود زنده</button>
        <button class="btn btn-outline" onclick="attendancePunch('out','live')">خروج زنده</button>
        <button class="btn btn-ghost" onclick="attendanceManual('in')">ورود دستی</button>
        <button class="btn btn-ghost" onclick="attendanceManual('out')">خروج دستی</button>
        <button class="btn btn-outline" onclick="attendanceDeduct()">کسر از ساعت کاری</button>
        <button class="btn btn-outline" onclick="attendanceLeave()">مرخصی / دورکاری</button>
      </div>
      ${deds ? `<p style="margin-top:12px;font-weight:700;font-size:12px">کسرهای امروز</p><ul>${deds}</ul>` : ""}
    </div>
    <div class="att-card">
      <h3>۱۴ روز اخیر من</h3>
      <div style="overflow-x:auto"><table class="att-table"><thead><tr>
        <th>تاریخ</th><th>ورود</th><th>خروج</th><th>کسر تأخیر</th><th>خالص</th>
      </tr></thead><tbody>${hist || '<tr><td colspan="5">خالی</td></tr>'}</tbody></table></div>
    </div>
    <div class="att-card">
      <h3>مرخصی‌های من</h3>
      <ul>${leaves}</ul>
    </div>`;
}

async function attendanceDeleteDeduct(id) {
  const res = await apiFetch(`/api/attendance/deduct/${id}`, "DELETE");
  if (!res.ok) { toast("حذف نشد", "error"); return; }
  toast("حذف شد");
  await renderAttendanceView();
}

async function renderAttendanceView() {
  const mine = el("att-my-panel");
  const adminP = el("att-admin-panel");
  const hint = el("att-policy-hint");
  if (!mine) return;
  const res = await fetch("/api/attendance/me");
  if (!res.ok) {
    mine.innerHTML = '<p class="empty-state">برای حضور و غیاب باید وارد حساب شوی.</p>';
    adminP?.classList.add("hidden");
    return;
  }
  const data = await res.json();
  attCache = data;
  currentUserIsAdmin = Boolean(data.is_admin);
  if (hint) hint.textContent = attPolicyHint(data.policy);
  mine.innerHTML = renderMyAttendancePanel(data);
  if (!data.is_admin) {
    adminP?.classList.add("hidden");
    adminP.innerHTML = "";
    return;
  }
  adminP.classList.remove("hidden");
  await renderAdminAttendance(adminP);
}

async function renderAdminAttendance(box, date) {
  const ds = date || (attCache?.today) || new Date().toISOString().slice(0, 10);
  const res = await fetch(`/api/attendance/admin/day?date=${encodeURIComponent(ds)}`);
  if (!res.ok) {
    box.innerHTML = '<p class="empty-state">دسترسی ادمین نیست.</p>';
    return;
  }
  const d = await res.json();
  const rows = (d.rows || []).map(r => {
    const day = r.day || {};
    return `<tr>
      <td>${escHtml(r.name || "")}<div class="att-bar-meta">${escHtml(r.phone || r.identity || "")}</div></td>
      <td class="att-status-${escHtml(r.status)}">${escHtml(attStatusFa(r.status))}</td>
      <td>${escHtml(attClock(day.check_in_at))} ${attSourceBadge(day.check_in_source)}</td>
      <td>${escHtml(attClock(day.check_out_at))} ${attSourceBadge(day.check_out_source)}</td>
      <td>${escHtml(day.late_minutes || 0)} / ${escHtml(day.late_penalty_minutes || 0)}</td>
      <td>${escHtml(day.extra_deduct_minutes || 0)}</td>
      <td>${escHtml(day.net_label || "—")}</td>
    </tr>`;
  }).join("");
  const pending = (d.pending_leaves || []).map(l => `
    <div class="share-member-row">
      <div><strong>${escHtml(l.name || l.user_identity)}</strong>
        <div class="assignee-suggest-meta">${escHtml(attLeaveTypeFa(l.leave_type))} · ${escHtml(attDateShort(l.start_date))} تا ${escHtml(attDateShort(l.end_date))} · ${escHtml(l.reason || "")}</div>
      </div>
      <div>
        <button class="btn btn-sm btn-primary" data-click="att-leave-status" data-id="${escHtml(l.id)}" data-status="approved">تأیید</button>
        <button class="btn btn-sm btn-ghost" data-click="att-leave-status" data-id="${escHtml(l.id)}" data-status="rejected">رد</button>
      </div>
    </div>`).join("") || '<p class="empty-state">درخواست معلقی نیست</p>';
  const pendingCorr = (d.pending_corrections || []).map(c => `
    <div class="share-member-row">
      <div><strong>${escHtml(c.name || c.user_identity)}</strong>
        <div class="assignee-suggest-meta">${c.field === "check_in" ? "ورود" : "خروج"} · ${escHtml(attDateShort(c.work_date))} · ${escHtml(attClock(c.proposed_at))} ${escHtml(c.reason || "")}</div>
      </div>
      <div>
        <button class="btn btn-sm btn-primary" data-click="att-correction-status" data-id="${escHtml(c.id)}" data-status="approved">تأیید</button>
        <button class="btn btn-sm btn-ghost" data-click="att-correction-status" data-id="${escHtml(c.id)}" data-status="rejected">رد</button>
      </div>
    </div>`).join("") || '<p class="empty-state">اصلاح معلقی نیست</p>';
  const counts = d.counts || {};
  box.innerHTML = `
    <div class="att-card">
      <h3>گزارش تیم (فقط ادمین)</h3>
      <div class="att-admin-toolbar">
        <button class="btn btn-sm btn-outline" data-click="att-admin-date" data-date="${escHtml(d.date || "")}">${escHtml(d.date_info?.label || attDateFa(d.date))}</button>
        <span class="chip">حاضر ${escHtml(counts.present)}</span>
        <span class="chip chip-high">غایب ${escHtml(counts.absent)}</span>
        <span class="chip">مرخصی ${escHtml(counts.leave)}</span>
        <span class="chip">دورکاری ${escHtml(counts.remote || 0)}</span>
        <span class="chip chip-medium">بدون خروج ${escHtml(counts.open)}</span>
      </div>
      <div style="overflow-x:auto"><table class="att-table">
        <thead><tr><th>کارمند</th><th>وضعیت</th><th>ورود</th><th>خروج</th><th>تأخیر / کسر</th><th>کسر روزانه</th><th>خالص</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="7">کارمندی نیست</td></tr>'}</tbody>
      </table></div>
    </div>
    <div class="att-card" id="att-admin-month"></div>
    <div class="att-card">
      <h3>اصلاح ورود/خروج در انتظار تأیید</h3>
      ${pendingCorr}
    </div>
    <div class="att-card">
      <h3>مرخصی‌های در انتظار تأیید</h3>
      ${pending}
    </div>`;
  await renderAdminMonth(el("att-admin-month"));
}

function openAttAdminDate(current) {
  openAttDateTimeModal({
    title: "تاریخ گزارش تیم",
    workDate: current,
    timeOn: false,
    onSubmit: ({ ymd }) => renderAdminAttendance(el("att-admin-panel"), ymd),
  });
}

async function attendanceCorrectionStatus(id, status) {
  const res = await apiFetch(`/api/attendance/correct/${id}/status`, "POST", { status });
  if (!res.ok) { toast("انجام نشد", "error"); return; }
  toast(status === "approved" ? "اصلاح تأیید شد" : "اصلاح رد شد");
  await renderAttendanceView();
}

async function renderAdminMonth(box) {
  if (!box) return;
  const res = await fetch("/api/attendance/admin/month");
  if (!res.ok) {
    box.innerHTML = "";
    return;
  }
  const d = await res.json();
  const rows = (d.rows || []).map(r => `
    <tr>
      <td>${escHtml(r.name || "")}<div class="att-bar-meta">${escHtml(r.phone || r.identity || "")}</div></td>
      <td>${escHtml(r.closed_days || 0)} / ${escHtml(r.workdays || 0)}</td>
      <td>${escHtml(r.net_label || "0:00")}</td>
      <td>${escHtml(r.expected_label || "—")}</td>
      <td>${escHtml(r.late_penalty_minutes || 0)}</td>
      <td>۰</td>
    </tr>`).join("");
  box.innerHTML = `
    <h3>جمع ساعت ${escHtml(d.label || `${d.year}/${d.month}`)} (بدون اضافه‌کار)</h3>
    <div style="overflow-x:auto"><table class="att-table">
      <thead><tr><th>کارمند</th><th>روز بسته‌شده</th><th>خالص</th><th>موظف</th><th>کسر تأخیر</th><th>اضافه‌کار</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="6">خالی</td></tr>'}</tbody>
    </table></div>`;
}

async function attendanceLeaveStatus(id, status) {
  const res = await apiFetch(`/api/attendance/leave/${id}/status`, "POST", { status });
  if (!res.ok) { toast("انجام نشد", "error"); return; }
  toast(status === "approved" ? "مرخصی تأیید شد" : "مرخصی رد شد");
  await renderAttendanceView();
}

// ── Stats Widget ──────────────────────────────────────────────────────────────
async function loadStatsWidget() {
  try {
    const res = await fetch("/api/stats/daily");
    if (!res.ok) return;
    const d = await res.json();
    const w = el("stats-widget");
    w.classList.remove("hidden");
    el("stats-today").textContent = `${d.today_done}/${d.today_total}`;
    el("stats-total").textContent = `${d.total_done}/${d.total}`;
    el("stats-pct").textContent = `${d.pct}%`;
    el("stats-bar").style.width = `${d.pct}%`;
  } catch { /* silent */ }
}

// ── Command Palette ───────────────────────────────────────────────────────────
const CP_COMMANDS = [
  { icon: "➕", label: "تسک جدید",            shortcut: "C",    action: () => showNewTaskModal() },
  { icon: "🔍", label: "جستجو",               shortcut: "F",    action: () => el("filter-q")?.focus() },
  { icon: "📋", label: "نمای Board",           shortcut: "1",    action: () => switchView("board") },
  { icon: "📄", label: "نمای لیست",            shortcut: "2",    action: () => switchView("list") },
  { icon: "🗓️", label: "نمای تقویم",           shortcut: "3",    action: () => switchView("calendar") },
  { icon: "☀️", label: "امروز",               shortcut: "4",    action: () => switchView("today") },
  { icon: "📅", label: "آینده",               shortcut: "",     action: () => switchView("upcoming") },
  { icon: "👤", label: "وظایف من",             shortcut: "5",    action: () => switchView("mine") },
  { icon: "🕘", label: "حضور و غیاب", shortcut: "", action: () => switchView("attendance") },
  { icon: "🌙", label: "تغییر حالت روشن/تاریک", shortcut: "",     action: () => toggleDarkMode() },
  { icon: "🤖", label: "Agent را باز/بسته کن", shortcut: "",     action: () => toggleAgent() },
  { icon: "🔴", label: "فیلتر: اولویت بالا",   shortcut: "",     action: () => { el("filter-priority").value="high"; applyFilters(); } },
  { icon: "🔔", label: "Daily Digest SMS",     shortcut: "",     action: () => triggerDailyDigest() },
];

function openCommandPalette() {
  el("command-palette").classList.remove("hidden");
  el("cp-input").value = "";
  filterCommands("");
  setTimeout(() => el("cp-input").focus(), 50);
}
function closeCommandPalette() { el("command-palette").classList.add("hidden"); cpActiveIndex = -1; }

function filterCommands(q) {
  const lq = q.toLowerCase();
  cpItems = CP_COMMANDS.filter(c => !lq || c.label.includes(lq) || c.shortcut.toLowerCase().includes(lq));
  renderCpResults();
}

function renderCpResults() {
  const container = el("cp-results");
  if (!cpItems.length) {
    container.innerHTML = '<div class="cp-empty">دستوری یافت نشد</div>';
    return;
  }
  container.innerHTML = cpItems.map((c, i) => `
    <div class="cp-item${i === cpActiveIndex ? " active" : ""}" data-click="cp-exec" data-idx="${i}">
      <span class="cp-item-icon">${escHtml(c.icon)}</span>
      <span class="cp-item-label">${escHtml(c.label)}</span>
      ${c.shortcut ? `<span class="cp-item-shortcut">${escHtml(c.shortcut)}</span>` : ""}
    </div>`).join("");
}

function executeCpItem(i) {
  closeCommandPalette();
  cpItems[i]?.action();
}

function cpKeydown(e) {
  if (e.key === "Escape") { closeCommandPalette(); return; }
  if (e.key === "ArrowDown") { cpActiveIndex = Math.min(cpActiveIndex + 1, cpItems.length - 1); renderCpResults(); return; }
  if (e.key === "ArrowUp")   { cpActiveIndex = Math.max(cpActiveIndex - 1, 0); renderCpResults(); return; }
  if (e.key === "Enter" && cpActiveIndex >= 0) { executeCpItem(cpActiveIndex); }
}

async function triggerDailyDigest() {
  toast("در حال ارسال Daily Digest...", "info");
  try {
    const res = await apiFetch("/api/agent/daily-digest", "POST", {});
    if (!res.ok) throw new Error();
    const d = await res.json();
    toast(d.digest?.slice(0, 80) || "Digest آماده شد", "success", 6000);
  } catch { toast("خطا در ارسال Digest", "error"); }
}

// ── Quick Add FAB + NLP ───────────────────────────────────────────────────────
function toggleFab() {
  fabOpen = !fabOpen;
  const wrap = el("fab-input-wrap");
  if (fabOpen) {
    wrap.classList.remove("hidden");
    el("fab-input").focus();
  } else {
    closeFab();
  }
}
function closeFab() {
  fabOpen = false;
  el("fab-input-wrap")?.classList.add("hidden");
  el("nlp-preview")?.classList.add("hidden");
  if (el("fab-input")) el("fab-input").value = "";
}

function previewNlp(text) {
  const parsed = parseNlp(text);
  const preview = el("nlp-preview");
  const tags = [];
  if (parsed.priority === "high") tags.push(`<span class="nlp-tag">🔴 مهم</span>`);
  if (parsed.due_at) tags.push(`<span class="nlp-tag">📅 ${escHtml(parsed.due_at)}</span>`);
  if (tags.length) {
    preview.innerHTML = tags.join("");
    preview.classList.remove("hidden");
  } else {
    preview.classList.add("hidden");
  }
}

function parseNlp(text) {
  const today = new Date();
  const result = { title: text, due_at: null, priority: "medium" };
  const lower = text.toLowerCase();
  // Due date keywords (Persian)
  if (lower.includes("فردا") || lower.includes("فردا")) {
    const d = new Date(today); d.setDate(d.getDate() + 1);
    result.due_at = d.toISOString().slice(0, 10);
  } else if (lower.includes("پس‌فردا") || lower.includes("پسفردا")) {
    const d = new Date(today); d.setDate(d.getDate() + 2);
    result.due_at = d.toISOString().slice(0, 10);
  } else if (lower.includes("هفته دیگر") || lower.includes("هفته‌ی دیگر")) {
    const d = new Date(today); d.setDate(d.getDate() + 7);
    result.due_at = d.toISOString().slice(0, 10);
  } else if (lower.includes("ماه دیگر")) {
    const d = new Date(today); d.setMonth(d.getMonth() + 1);
    result.due_at = d.toISOString().slice(0, 10);
  } else if (lower.includes("امروز")) {
    result.due_at = today.toISOString().slice(0, 10);
  }
  // Priority keywords
  if (lower.includes("مهم") || lower.includes("فوری") || lower.includes("ضروری")) {
    result.priority = "high";
  } else if (lower.includes("کم‌اهمیت") || lower.includes("کم اهمیت")) {
    result.priority = "low";
  }
  return result;
}

function fabKeydown(e) {
  if (e.key === "Enter") { e.preventDefault(); quickAddTask(); }
  if (e.key === "Escape") { closeFab(); }
}

async function quickAddTask() {
  const raw = el("fab-input").value.trim();
  if (!raw || !currentBoardId) return;
  const parsed = parseNlp(raw);
  await apiFetch(`/api/task-boards/${currentBoardId}/tasks`, "POST", {
    title: parsed.title,
    priority: parsed.priority,
    due_at: parsed.due_at,
    status: "todo",
  });
  toast(`تسک اضافه شد: ${raw.slice(0, 40)}`);
  closeFab();
  await switchView(currentView);
}

// ── Board Templates ───────────────────────────────────────────────────────────
const TEMPLATES = {
  blank: { tasks: [] },
  personal: {
    tasks: [
      { title: "برنامه‌ریزی هفتگی", status: "todo", priority: "high" },
      { title: "پاسخ به ایمیل‌ها", status: "todo", priority: "medium" },
      { title: "مرور اهداف ماهانه", status: "doing", priority: "medium" },
    ],
  },
  sprint: {
    tasks: [
      { title: "تعریف اهداف Sprint", status: "todo", priority: "high" },
      { title: "تقسیم وظایف تیم", status: "todo", priority: "high" },
      { title: "نوشتن تست‌ها", status: "doing", priority: "medium" },
      { title: "Retrospective جلسه", status: "todo", priority: "low" },
    ],
  },
  review: {
    tasks: [
      { title: "مرور هفته گذشته", status: "todo", priority: "high" },
      { title: "تعیین اولویت‌های هفته جاری", status: "todo", priority: "high" },
      { title: "بررسی پیشرفت اهداف", status: "doing", priority: "medium" },
    ],
  },
};

function selectTemplate(tpl) {
  selectedTemplate = tpl;
  document.querySelectorAll(".template-card").forEach(c => {
    c.classList.toggle("selected", c.dataset.tpl === tpl);
  });
}

async function applyBoardTemplate(boardId) {
  const tpl = TEMPLATES[selectedTemplate] || TEMPLATES.blank;
  for (const t of tpl.tasks) {
    await apiFetch(`/api/task-boards/${boardId}/tasks`, "POST", t);
  }
}

// ── Auth (SMS OTP) ────────────────────────────────────────────────────────────
async function sendOtp() {
  const phone = el("sms-phone").value.trim();
  const res = await apiFetch("/api/auth/sms/request", "POST", { phone });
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
  const name = el("sms-name") ? el("sms-name").value.trim() : "";
  const res = await apiFetch("/api/auth/sms/verify", "POST", { phone, code, name: name || null });
  if (res.ok) { window.location.reload(); }
  else {
    const d = await res.json().catch(() => ({}));
    showError("auth-error", d.detail || "کد نادرست است");
  }
}

async function sendEmailOtp() {
  const email = el("email-input").value.trim();
  const username = el("email-username").value.trim() || null;
  const res = await apiFetch("/api/auth/email/request", "POST", { email, username });
  if (res.ok) {
    el("email-step1").classList.add("hidden");
    el("email-step2").classList.remove("hidden");
  } else {
    const d = await res.json().catch(() => ({}));
    showError("auth-error", d.detail || "خطا در ارسال کد ایمیل");
  }
}

async function verifyEmailOtp() {
  const email = el("email-input").value.trim();
  const code = el("email-otp").value.trim();
  const res = await apiFetch("/api/auth/email/verify", "POST", { email, code });
  if (res.ok) { window.location.reload(); }
  else {
    const d = await res.json().catch(() => ({}));
    showError("auth-error", d.detail || "کد نادرست است");
  }
}

async function loginWithPassword() {
  const email = el("password-email").value.trim();
  const password = el("password-value").value;
  const res = await apiFetch("/api/auth/password/login", "POST", { email, password });
  if (res.ok) { window.location.reload(); }
  else {
    const d = await res.json().catch(() => ({}));
    showError("auth-error", d.detail || "ورود ناموفق");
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
    loadStatsWidget();
    pollInbox();
  }
}

function boardDisplayName(b) {
  const ownerLabel = (b.owner_name || b.owner_email || "").trim();
  const shared = b.is_owner === 0 || b.is_owner === false;
  if (shared && ownerLabel) return `${b.title} · ${ownerLabel}`;
  if (ownerLabel) return `${b.title} · ${ownerLabel}`;
  return b.title || `برد #${b.id}`;
}

function renderBoardSelect() {
  const sel = el("board-select");
  if (sel) {
    sel.innerHTML = boards.map(b => {
      const shared = b.is_owner === 0 || b.is_owner === false;
      const mark = shared ? " 👁" : "";
      return `<option value="${escHtml(b.id)}">${escHtml(boardDisplayName(b))}${mark}</option>`;
    }).join("");
    if (currentBoardId) sel.value = String(currentBoardId);
  }
  syncMobileBoardLabel();
}

function syncMobileBoardLabel() {
  const label = el("mobile-board-label");
  if (!label) return;
  const b = boards.find(x => Number(x.id) === Number(currentBoardId));
  label.textContent = b ? boardDisplayName(b) : "انتخاب برد";
}

function openMobileBoardPicker() {
  const list = el("mobile-board-list");
  const sheet = el("mobile-board-sheet");
  if (!list || !sheet) return;
  if (!boards.length) {
    list.innerHTML = `<div class="mobile-board-empty">بردی نیست</div>`;
  } else {
    list.innerHTML = boards.map(b => {
      const shared = b.is_owner === 0 || b.is_owner === false;
      const active = Number(b.id) === Number(currentBoardId);
      const meta = shared ? "مشترک · ویرایشگر/بیننده" : "برد من";
      const count = typeof b.task_count === "number" ? `${b.task_count} تسک` : "";
      return `<button type="button" class="mobile-board-item ${active ? "active" : ""}"
        data-click="pick-mobile-board" data-board-id="${escHtml(b.id)}">
        <div>
          <strong>${escHtml(boardDisplayName(b))}</strong>
          <div class="mobile-board-meta">${escHtml(meta)}${count ? " · " + escHtml(count) : ""}</div>
        </div>
        <span>${active ? "✓" : ""}</span>
      </button>`;
    }).join("");
  }
  sheet.classList.remove("hidden");
  document.body.style.overflow = "hidden";
}

function closeMobileBoardPicker() {
  const sheet = el("mobile-board-sheet");
  if (sheet) sheet.classList.add("hidden");
  document.body.style.overflow = "";
}

async function pickMobileBoard(id) {
  closeMobileBoardPicker();
  const sel = el("board-select");
  if (sel) sel.value = String(id);
  await onBoardChange(id);
}

// ── Board sharing ─────────────────────────────────────────────────────────────
let shareSuggestItems = [];
let shareSuggestTimer = null;

async function openShareBoardModal() {
  if (!currentBoardId) { toast("اول یک برد انتخاب کن", "error"); return; }
  const b = boards.find(x => x.id === currentBoardId);
  el("share-board-title").textContent = b ? `برد: ${b.title}` : `برد #${currentBoardId}`;
  el("share-user-identity").value = "";
  el("share-user-display").value = "";
  el("share-user-suggest").classList.add("hidden");
  el("share-board-modal").classList.remove("hidden");
  await refreshShareMembers();
}

function closeShareBoardModal() {
  el("share-board-modal").classList.add("hidden");
}

async function refreshShareMembers() {
  const box = el("share-members-list");
  box.innerHTML = "<div class='assignee-suggest-empty'>در حال بارگذاری...</div>";
  const res = await fetch(`/api/task-boards/${currentBoardId}/members`);
  if (!res.ok) {
    box.innerHTML = "<div class='assignee-suggest-empty'>خطا در دریافت اعضا</div>";
    return;
  }
  const members = await res.json();
  if (!members.length) {
    box.innerHTML = "<div class='assignee-suggest-empty'>هنوز عضوی ندارد</div>";
    return;
  }
  // resolve names
  const named = await fetch(`/api/users/search?q=&limit=50`).then(r => r.ok ? r.json() : []).catch(() => []);
  const byId = Object.fromEntries(named.map(u => [(u.identity || u.email || "").toLowerCase(), u]));
  box.innerHTML = members.map(m => {
    const id = (m.user_email || "").toLowerCase();
    const u = byId[id];
    const name = u?.name || id;
    const role = m.role === "owner" ? "مالک" : (m.role === "editor" ? "ویرایشگر" : "بیننده");
    return `<div class="share-member-row">
      <div><strong>${escHtml(name)}</strong><div class="assignee-suggest-meta">${escHtml(id)}</div></div>
      <div style="display:flex;gap:8px;align-items:center">
        <span class="status-badge status-todo">${escHtml(role)}</span>
        ${m.role === "owner" ? "" : `<button type="button" class="btn btn-sm btn-ghost" data-click="unshare-user" data-user="${escHtml(id)}">حذف</button>`}
      </div>
    </div>`;
  }).join("");
}

function openShareUserSuggest() {
  searchUsersForShare(el("share-user-display").value || "");
}

async function searchUsersForShare(query) {
  if (shareSuggestTimer) clearTimeout(shareSuggestTimer);
  shareSuggestTimer = setTimeout(async () => {
    const res = await fetch(`/api/users/search?q=${encodeURIComponent((query || "").trim())}&limit=20`);
    if (!res.ok) return;
    shareSuggestItems = await res.json();
    const box = el("share-user-suggest");
    if (!shareSuggestItems.length) {
      box.innerHTML = `<div class="assignee-suggest-empty">کاربری پیدا نشد</div>`;
      box.classList.remove("hidden");
      return;
    }
    box.innerHTML = shareSuggestItems.map((u, i) => {
      const identity = u.identity || u.email || u.phone || "";
      return `<button type="button" class="assignee-suggest-item"
        data-mousedown="pick-share-user" data-idx="${i}">
        <span class="assignee-suggest-name">${escHtml(u.name || "بدون نام")}</span>
        <span class="assignee-suggest-meta">${escHtml(identity)}</span>
      </button>`;
    }).join("");
    box.classList.remove("hidden");
  }, 180);
}

function pickShareUser(idx) {
  const u = shareSuggestItems[idx];
  if (!u) return;
  const identity = u.identity || u.email || u.phone || "";
  el("share-user-identity").value = identity;
  el("share-user-display").value = `${u.name || ""} · ${identity}`.trim();
  el("share-user-suggest").classList.add("hidden");
}

async function shareCurrentBoard() {
  const user = el("share-user-identity").value.trim();
  const role = el("share-role-input").value || "editor";
  if (!user) {
    toast("یک عضو از لیست انتخاب کن", "error");
    return;
  }
  const res = await apiFetch(`/api/task-boards/${currentBoardId}/share`, "POST", { user, role });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    toast(err.detail || "خطا در اشتراک‌گذاری", "error");
    return;
  }
  toast("عضو به برد اضافه شد");
  el("share-user-identity").value = "";
  el("share-user-display").value = "";
  await refreshShareMembers();
  await loadBoards();
}

async function unshareBoardUser(user) {
  if (!user) return;
  if (!confirm("این عضو از برد حذف شود؟ تسک‌های اختصاص‌داده‌شده در «وظایف من» می‌مانند ولی کل برد را نمی‌بیند.")) return;
  const res = await apiFetch(`/api/task-boards/${currentBoardId}/share?user=${encodeURIComponent(user)}`, "DELETE");
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    toast(err.detail || "حذف نشد", "error");
    return;
  }
  toast("دسترسی برد برداشته شد");
  await refreshShareMembers();
  await loadBoards();
}

async function onBoardChange(val) {
  currentBoardId = parseInt(val, 10);
  syncMobileBoardLabel();
  const sel = el("board-select");
  if (sel && String(sel.value) !== String(currentBoardId)) sel.value = String(currentBoardId);
  await loadTagsForFilter();
  await switchView(currentView);
}

async function deleteCurrentBoard() {
  if (!currentBoardId) { toast("بردی انتخاب نشده", "error"); return; }
  const b = boards.find(x => x.id === currentBoardId);
  if (b && (b.is_owner === 0 || b.is_owner === false)) {
    toast("فقط مالک برد می‌تواند آن را حذف کند", "error");
    return;
  }
  const title = b ? b.title : `#${currentBoardId}`;
  const n = b && typeof b.task_count === "number" ? b.task_count : null;
  const warn = n != null
    ? `برد «${title}» با ${n} تسک برای همیشه حذف می‌شود. مطمئنی؟`
    : `برد «${title}» و همهٔ تسک‌هایش حذف می‌شوند. مطمئنی؟`;
  if (!confirm(warn)) return;
  const res = await apiFetch(`/api/task-boards/${currentBoardId}`, "DELETE");
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    toast(err.detail || "حذف برد ناموفق بود", "error");
    return;
  }
  toast("برد حذف شد");
  currentBoardId = null;
  await loadBoards();
}

async function loadTagsForFilter() {
  if (!currentBoardId) return;
  const res = await fetch(`/api/task-boards/${currentBoardId}/tags`);
  if (!res.ok) return;
  const tags = await res.json();
  const sel = el("filter-tag");
  sel.innerHTML = '<option value="">همه برچسب‌ها</option>' +
    tags.map(t => `<option value="${escHtml(t.name)}" style="color:${safeColor(t.color, "inherit")}">${escHtml(t.name)}</option>`).join("");
}

function showNewBoardModal() { el("new-board-modal").classList.remove("hidden"); el("new-board-title").focus(); }
function closeNewBoardModal() { el("new-board-modal").classList.add("hidden"); }

async function createBoard() {
  const titleInput = el("new-board-title").value.trim();
  const title = titleInput || (selectedTemplate !== "blank" ? templateLabel(selectedTemplate) : "برد جدید");
  const res = await apiFetch("/api/task-boards", "POST", { title });
  if (res.ok) {
    const b = await res.json();
    await applyBoardTemplate(b.id);
    closeNewBoardModal();
    el("new-board-title").value = "";
    selectedTemplate = "blank";
    document.querySelectorAll(".template-card").forEach(c => c.classList.remove("selected"));
    await loadBoards();
    currentBoardId = b.id;
    el("board-select").value = currentBoardId;
    await switchView(currentView);
  } else { toast("خطا در ایجاد برد", "error"); }
}

function templateLabel(tpl) {
  return { personal: "کارهای شخصی", sprint: "اسپرینت", review: "مرور هفتگی" }[tpl] || "برد جدید";
}

// ── Views ─────────────────────────────────────────────────────────────────────
const VIEW_TITLES = {
  board: "📋 برد", inbox: "📥 ورودی", today: "☀️ امروز", upcoming: "📅 آینده",
  list: "📄 لیست", calendar: "🗓️ تقویم", mine: "👤 وظایف من", attendance: "🕘 حضور",
};

async function switchView(view) {
  currentView = view;
  document.querySelectorAll(".nav-btn").forEach(b => b.classList.toggle("active", b.dataset.view === view));
  document.querySelectorAll(".bnav-btn").forEach(b => {
    b.classList.toggle("active", b.dataset.view === view);
  });
  document.querySelectorAll(".view-section").forEach(s => s.classList.add("hidden"));
  const hvt = el("header-view-title");
  if (hvt) hvt.textContent = VIEW_TITLES[view] || "";

  let tasks = [];
  if (view === "board") {
    el("view-board").classList.remove("hidden");
    tasks = await fetchBoardTasks();
    currentTasks = tasks;
    renderKanban(tasks);
    loadAttendanceBar();
    return;
  }
  if (view === "calendar") {
    el("view-calendar").classList.remove("hidden");
    tasks = await fetchFilteredTasks();
    currentTasks = tasks;
    renderCalendar(tasks);
    return;
  }
  if (view === "attendance") {
    el("view-attendance").classList.remove("hidden");
    await renderAttendanceView();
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
  const f = currentFilters;
  if (f.q) chips.push(`<span class="chip" data-click="clear-filter" data-key="q">🔍 ${escHtml(f.q)} ✕</span>`);
  if (f.status) chips.push(`<span class="chip" data-click="clear-filter" data-key="status">وضعیت: ${escHtml(f.status)} ✕</span>`);
  if (f.priority) chips.push(`<span class="chip chip-${escHtml(f.priority)}" data-click="clear-filter" data-key="priority">اولویت: ${escHtml(f.priority)} ✕</span>`);
  if (f.tag) chips.push(`<span class="chip" data-click="clear-filter" data-key="tag">برچسب: ${escHtml(f.tag)} ✕</span>`);
  if (f.due_after) chips.push(`<span class="chip" data-click="clear-filter" data-key="due_after">از: ${escHtml(f.due_after)} ✕</span>`);
  if (f.due_before) chips.push(`<span class="chip" data-click="clear-filter" data-key="due_before">تا: ${escHtml(f.due_before)} ✕</span>`);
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
    const mcount = el(`mcount-${status}`);
    if (mcount) mcount.textContent = list.length;
    container.innerHTML = list.sort((a, b) => a.position - b.position)
      .map(t => renderKanbanCard(t)).join("");
    sortableInstances.push(Sortable.create(container, {
      group: "kanban",
      animation: 150,
      onEnd: onKanbanDragEnd,
    }));
  }
  setMobileKanbanTab(mobileKanbanTab || "todo");
}

function renderKanbanCard(t) {
  const due = t.due_at ? t.due_at.slice(0, 10) : null;
  const dueCls = due ? getDueCls(due) : "";
  const tags = t.tags ? t.tags.split(", ").filter(Boolean) : [];
  const colors = t.tag_colors ? t.tag_colors.split(", ") : [];
  const tagHtml = tags.map((n, i) => {
    const c = safeColor(colors[i]);
    // ~12% alpha tint: #rrggbb → #rrggbb20, #rgb → #rgb2; colours that already carry alpha stay as-is.
    const bg = c.length === 7 ? `${c}20` : c.length === 4 ? `${c}2` : c;
    return `<span class="tag-chip" style="background:${bg};border-color:${c};color:${c}">${escHtml(n)}</span>`;
  }).join("");
  const recIcon = t.recurrence ? ` <span title="${escHtml(t.recurrence)}">🔄</span>` : "";
  const prio = escHtml(t.priority);
  return `
    <div class="kanban-card prio-${prio}" data-id="${escHtml(t.id)}" data-click="open-task" data-task-id="${escHtml(t.id)}" data-board-id="${escHtml(t.board_id || "")}">
      <div class="card-title">${escHtml(t.title)}${recIcon}</div>
      <div class="card-meta">
        <span class="badge badge-${prio}">${prio}</span>
        ${due ? `<span class="due-badge ${dueCls}">${escHtml(due)}</span>` : ""}
        ${t.assignee_email ? `<span class="assignee-chip" title="${escHtml(t.assignee_email)}">👤</span>` : ""}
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
          return `<tr class="task-row" data-click="open-task" data-task-id="${escHtml(t.id)}" data-board-id="${escHtml(t.board_id || "")}">
            <td>${escHtml(t.title)}${t.recurrence ? ' 🔄' : ''}</td>
            <td><span class="status-badge status-${escHtml(t.status)}">${escHtml(t.status)}</span></td>
            <td><span class="badge badge-${escHtml(t.priority)}">${escHtml(t.priority)}</span></td>
            <td class="${dueCls}">${escHtml(due)}</td>
            <td>${escHtml(t.tags || "—")}</td>
            <td>${escHtml(t.board_title || "—")}</td>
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
      ${dayTasks.map(t => `<div class="cal-task prio-${escHtml(t.priority)}" data-click="open-task" data-task-id="${escHtml(t.id)}" data-board-id="${escHtml(t.board_id || "")}">${escHtml(t.title)}</div>`).join("")}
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
  setAssigneePicker("", "");
  el("task-recurrence-input").value = "";
  el("task-reminder-input").value = "";
  el("delete-task-btn").classList.add("hidden");
  el("subtask-list").innerHTML = "";
  el("attachment-list").innerHTML = "";
  el("comment-section").classList.add("hidden");
  el("activity-section").classList.add("hidden");
  el("timelog-section").classList.add("hidden");
  el("timelog-summary").innerHTML = "";
  el("timelog-list").innerHTML = "";
  el("timelog-minutes-input").value = "";
  el("timelog-note-input").value = "";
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
  await hydrateAssigneePicker(t.assignee_email || "");
  el("task-recurrence-input").value = t.recurrence || "";
  el("delete-task-btn").classList.remove("hidden");
  el("comment-section").classList.remove("hidden");
  el("activity-section").classList.remove("hidden");
  el("timelog-section").classList.remove("hidden");
  el("timelog-minutes-input").value = "";
  el("timelog-note-input").value = "";
  el("task-modal").classList.remove("hidden");
  loadSubtasks(taskId);
  loadAttachments(taskId);
  loadComments(taskId);
  loadActivity(taskId);
  loadTimeLogs(taskId);
}

function closeTaskModal() {
  el("task-modal").classList.add("hidden");
  editingTaskId = null;
  editingBoardId = null;
}
function modalBgClick(e) { if (e.target === el("task-modal")) closeTaskModal(); }

let userSuggestTimer = null;
let assigneeSuggestItems = [];
let assigneeSuggestIndex = -1;
let assigneeBlurTimer = null;

function setAssigneePicker(identity, label) {
  el("task-assignee-input").value = identity || "";
  el("task-assignee-display").value = label || identity || "";
  hideAssigneeSuggest();
}

async function hydrateAssigneePicker(identity) {
  const id = (identity || "").trim();
  if (!id) { setAssigneePicker("", ""); return; }
  try {
    const res = await fetch(`/api/users/search?q=${encodeURIComponent(id)}&limit=20`);
    if (res.ok) {
      const users = await res.json();
      const match = users.find(u => (u.identity || u.email || u.phone) === id);
      if (match && match.name) {
        setAssigneePicker(id, `${match.name} · ${id}`);
        return;
      }
    }
  } catch { /* ignore */ }
  setAssigneePicker(id, id);
}

function openAssigneeSuggest() {
  searchUsersForAssign(el("task-assignee-display").value || "");
}

function hideAssigneeSuggest() {
  el("assignee-suggest").classList.add("hidden");
  assigneeSuggestIndex = -1;
}

function hideAssigneeSuggestSoon() {
  if (assigneeBlurTimer) clearTimeout(assigneeBlurTimer);
  assigneeBlurTimer = setTimeout(hideAssigneeSuggest, 180);
}

function renderAssigneeSuggest(users) {
  const box = el("assignee-suggest");
  assigneeSuggestItems = users || [];
  assigneeSuggestIndex = -1;
  if (!assigneeSuggestItems.length) {
    box.innerHTML = `<div class="assignee-suggest-empty">کاربری با نام پیدا نشد</div>`;
    box.classList.remove("hidden");
    return;
  }
  box.innerHTML = assigneeSuggestItems.map((u, i) => {
    const identity = u.identity || u.email || u.phone || "";
    const name = u.name || "بدون نام";
    return `<button type="button" class="assignee-suggest-item" data-idx="${i}"
      data-mousedown="pick-assignee">
      <span class="assignee-suggest-name">${escHtml(name)}</span>
      <span class="assignee-suggest-meta">${escHtml(identity)}${u.username ? " · @" + escHtml(u.username) : ""}</span>
    </button>`;
  }).join("");
  box.classList.remove("hidden");
}

function pickAssignee(idx) {
  const u = assigneeSuggestItems[idx];
  if (!u) return;
  const identity = u.identity || u.email || u.phone || "";
  const name = (u.name || "").trim();
  if (!name) {
    toast("این کاربر نام ندارد؛ اول برایش نام تعریف کنید", "error");
    return;
  }
  setAssigneePicker(identity, `${name} · ${identity}`);
}

function assigneeKeydown(e) {
  const box = el("assignee-suggest");
  if (box.classList.contains("hidden") || !assigneeSuggestItems.length) return;
  if (e.key === "ArrowDown") {
    e.preventDefault();
    assigneeSuggestIndex = Math.min(assigneeSuggestItems.length - 1, assigneeSuggestIndex + 1);
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    assigneeSuggestIndex = Math.max(0, assigneeSuggestIndex - 1);
  } else if (e.key === "Enter") {
    if (assigneeSuggestIndex >= 0) {
      e.preventDefault();
      pickAssignee(assigneeSuggestIndex);
    }
    return;
  } else if (e.key === "Escape") {
    hideAssigneeSuggest();
    return;
  } else {
    return;
  }
  [...box.querySelectorAll(".assignee-suggest-item")].forEach((node, i) => {
    node.classList.toggle("active", i === assigneeSuggestIndex);
  });
}

async function searchUsersForAssign(query) {
  if (userSuggestTimer) clearTimeout(userSuggestTimer);
  // typing clears previously selected identity until a suggestion is picked
  const display = (query || "").trim();
  const currentId = el("task-assignee-input").value;
  if (!display) {
    el("task-assignee-input").value = "";
  } else if (currentId && !display.includes(currentId) && display !== currentId) {
    el("task-assignee-input").value = "";
  }
  userSuggestTimer = setTimeout(async () => {
    const q = display;
    const res = await fetch(`/api/users/search?q=${encodeURIComponent(q)}&limit=20`);
    if (!res.ok) return;
    const users = await res.json();
    renderAssigneeSuggest(users);
  }, 180);
}

async function saveTask() {
  const title = el("task-title-input").value.trim();
  if (!title) { toast("عنوان تسک نمی‌تواند خالی باشد", "error"); return; }
  const assigneeIdentity = el("task-assignee-input").value.trim();
  const assigneeDisplay = el("task-assignee-display").value.trim();
  if (assigneeDisplay && !assigneeIdentity) {
    toast("مسئول را از لیست پیشنهادها انتخاب کنید (باید نام داشته باشد)", "error");
    openAssigneeSuggest();
    return;
  }
  const payload = {
    title,
    body: el("task-body-input").value,
    status: el("task-status-input").value,
    priority: el("task-priority-input").value,
    due_at: el("task-due-input").value || null,
    tags: el("task-tags-input").value.split(",").map(t => t.trim()).filter(Boolean),
    assignee_email: assigneeIdentity || null,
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
        data-change="toggle-subtask" data-id="${escHtml(s.id)}" />
      <span>${escHtml(s.title)}</span>
      <button class="btn-icon" data-click="delete-subtask" data-id="${escHtml(s.id)}">🗑️</button>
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
      <span>📎 <a href="/api/attachments/${escHtml(toId(a.id))}/download" download="${escHtml(a.filename)}" title="دانلود">${escHtml(a.filename)}</a></span>
      <button class="btn-icon" data-click="delete-att" data-id="${escHtml(a.id)}">🗑️</button>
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
      <span class="comment-author">${escHtml(c.author_email)}</span>
      <span class="comment-body">${escHtml(c.body)}</span>
      <span class="comment-date">${escHtml((c.created_at || "").slice(0, 16))}</span>
      <button class="btn-icon" data-click="delete-comment" data-id="${escHtml(c.id)}">🗑️</button>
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
  const actionFa = { created: "ایجاد شد", updated: "ویرایش شد", status: "تغییر وضعیت", commented: "گفتگو", logged_time: "ثبت زمان" };
  el("activity-list").innerHTML = acts.map(a => `
    <div class="activity-item">
      <span class="activity-action">${escHtml(actionFa[a.action] || a.action)}</span>
      <span class="activity-detail">${escHtml(String(a.detail || "").replaceAll("doing", "در حال انجام").replaceAll("todo", "باید انجام شود").replaceAll("done", "انجام شده"))}</span>
      <span class="activity-date">${escHtml((a.created_at || "").slice(0, 16).replace("T", " "))}</span>
    </div>`).join("") || '<p class="empty-state">هیچ فعالیتی ثبت نشده.</p>';
}

// ── Time logs ────────────────────────────────────────────────────────────────
function fmtMinutes(total) {
  const mins = Number(total || 0);
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  if (!h) return `${m} دقیقه`;
  if (!m) return `${h} ساعت`;
  return `${h} ساعت و ${m} دقیقه`;
}

async function loadTimeLogs(taskId) {
  const res = await fetch(`/api/task-boards/${editingBoardId}/tasks/${taskId}/time-logs`);
  if (!res.ok) {
    el("timelog-summary").innerHTML = '<p class="empty-state">خطا در بارگذاری زمان‌ها.</p>';
    el("timelog-list").innerHTML = "";
    return;
  }
  const data = await res.json();
  const sum = data.summary || { total_minutes: 0, by_user: [] };
  const byUser = (sum.by_user || []).map(
    u => `<span class="chip">${escHtml(u.actor_email || "anonymous")}: ${fmtMinutes(u.total_minutes)}</span>`,
  ).join(" ");
  el("timelog-summary").innerHTML = `
    <div class="activity-item">
      <span class="activity-action">مجموع</span>
      <span class="activity-detail">${escHtml(fmtMinutes(sum.total_minutes))}</span>
    </div>
    ${byUser ? `<div style="margin-top:6px">${byUser}</div>` : ""}
  `;

  const items = data.items || [];
  el("timelog-list").innerHTML = items.map(i => `
    <div class="comment-item">
      <span class="comment-author">${escHtml(i.actor_email || "anonymous")}</span>
      <span class="comment-body">${escHtml(fmtMinutes(i.minutes_spent))}${i.note ? ` — ${escHtml(i.note)}` : ""}</span>
      <span class="comment-date">${escHtml((i.created_at || "").slice(0, 16))}</span>
    </div>`).join("") || '<p class="empty-state">هنوز زمانی ثبت نشده.</p>';
}

async function addTimeLog() {
  if (!editingTaskId) return;
  const mins = parseInt(el("timelog-minutes-input").value, 10);
  if (!Number.isFinite(mins) || mins <= 0) {
    toast("دقیقه معتبر وارد کنید", "error");
    return;
  }
  const note = el("timelog-note-input").value.trim();
  const res = await apiFetch(
    `/api/task-boards/${editingBoardId}/tasks/${editingTaskId}/time-logs`,
    "POST",
    { minutes_spent: mins, note: note || null },
  );
  if (!res.ok) {
    toast("ثبت زمان انجام نشد", "error");
    return;
  }
  el("timelog-minutes-input").value = "";
  el("timelog-note-input").value = "";
  toast("زمان ثبت شد");
  loadTimeLogs(editingTaskId);
  loadActivity(editingTaskId);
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
  const tbtn = el("agent-toggle-btn");
  if (tbtn) tbtn.textContent = agentVisible ? "✕" : "🤖";
  document.querySelectorAll('.bnav-btn[data-view="agent"]').forEach(b => {
    b.classList.toggle("active", agentVisible);
  });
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
      body: JSON.stringify({
        message: msg,
        board_id: currentBoardId,
        ai_provider: userAiProvider,
      }),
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
      if (!res.ok) {
        let detail = "server error";
        try {
          const err = await res.json();
          detail = err.detail || detail;
        } catch { /* ignore */ }
        throw new Error(detail);
      }
      const data = await res.json();
      if (data.text) {
        el("agent-input").value = data.text;
        el("agent-input").focus();
        toast("صدا به متن تبدیل شد — در حال ارسال به Agent...");
        // Auto-send so voice → task creation is one gesture
        await sendAgentMessage();
      } else {
        toast("متنی از صدا تشخیص داده نشد", "error");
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
/** Escape any value for HTML text AND quoted attribute contexts. */
function escHtml(s) {
  if (s === null || s === undefined) return "";
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/** Only allow plain hex colours (#rgb … #rrggbbaa) into style attributes. */
function safeColor(c, fallback = "#6366f1") {
  const v = String(c || "").trim();
  return /^#[0-9a-fA-F]{3,8}$/.test(v) ? v : fallback;
}

/** Positive integer id or null (for ids read back from data-* attributes). */
function toId(v) {
  const n = Number(v);
  return Number.isInteger(n) && n > 0 ? n : null;
}

// ── Delegated UI actions (no user data inside inline on* handlers) ───────────
// Rendered HTML carries data-click / data-mousedown / data-change="<action>"
// plus escaped data-* arguments; these handlers read them back as plain values.
const UI_ACTIONS = {
  click: {
    "open-task": (n) => {
      const id = toId(n.dataset.taskId);
      if (id) openTask(id, toId(n.dataset.boardId));
      if (n.dataset.closeInbox) toggleInboxDropdown();
    },
    "att-pick-ymd": (n) => attPickYmd(n.dataset.ymd || ""),
    "att-leave-pick": (n) => attLeavePick(n.dataset.ymd || ""),
    "att-delete-deduct": (n) => { const id = toId(n.dataset.id); if (id) attendanceDeleteDeduct(id); },
    "att-manual": (n) => attendanceManual(n.dataset.kind === "out" ? "out" : "in", n.dataset.workDate || undefined),
    "att-leave-status": (n) => { const id = toId(n.dataset.id); if (id) attendanceLeaveStatus(id, n.dataset.status === "approved" ? "approved" : "rejected"); },
    "att-correction-status": (n) => { const id = toId(n.dataset.id); if (id) attendanceCorrectionStatus(id, n.dataset.status === "approved" ? "approved" : "rejected"); },
    "att-admin-date": (n) => openAttAdminDate(n.dataset.date || ""),
    "cp-exec": (n) => executeCpItem(Number(n.dataset.idx)),
    "pick-mobile-board": (n) => { const id = toId(n.dataset.boardId); if (id) pickMobileBoard(id); },
    "unshare-user": (n) => unshareBoardUser(n.dataset.user || ""),
    "clear-filter": (n) => {
      const k = n.dataset.key || "";
      if (Object.prototype.hasOwnProperty.call(currentFilters, k)) clearFilter(k);
    },
    "delete-subtask": (n) => { const id = toId(n.dataset.id); if (id) deleteSubtask(id); },
    "delete-att": (n) => { const id = toId(n.dataset.id); if (id) deleteAtt(id); },
    "delete-comment": (n) => { const id = toId(n.dataset.id); if (id) deleteCommentItem(id); },
  },
  mousedown: {
    "pick-share-user": (n, e) => { e.preventDefault(); pickShareUser(Number(n.dataset.idx)); },
    "pick-assignee": (n, e) => { e.preventDefault(); pickAssignee(Number(n.dataset.idx)); },
  },
  change: {
    "toggle-subtask": (n) => { const id = toId(n.dataset.id); if (id) toggleSubtask(id, Boolean(n.checked)); },
  },
};

for (const type of Object.keys(UI_ACTIONS)) {
  document.addEventListener(type, (e) => {
    const target = e.target instanceof Element ? e.target : null;
    const node = target?.closest(`[data-${type}]`);
    if (!node) return;
    const fn = UI_ACTIONS[type][node.getAttribute(`data-${type}`)];
    if (fn) fn(node, e);
  });
}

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
