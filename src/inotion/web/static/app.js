/* global Sortable */

function esc(s) {
  const d = document.createElement("div");
  d.textContent = s == null ? "" : String(s);
  return d.innerHTML;
}

function shortDue(due) {
  if (!due) return "—";
  const t = String(due);
  if (t.includes("T")) return t.split("T")[0];
  return t.slice(0, 10);
}

const STATUS_LABEL = {
  todo: "در انتظار",
  doing: "در حال انجام",
  done: "انجام‌شده",
};

let boardTimer = null;
let currentEditId = null;
let tasksCache = [];
/** @type {number | null} */
let currentBoardId = null;
/** @type {any[]} */
let sortableInstances = [];
/** @type {any[]} */
let dashboardBoards = [];
let boardFilterActiveOnly = false;
let boardTaskFilter = "";

async function api(path, opts = {}) {
  const r = await fetch(path, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  if (r.status === 401) {
    await refreshAuthUi();
  }
  const text = await r.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!r.ok) {
    const msg = (data && data.detail) || text || r.statusText;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

function parseBoardIdFromPath() {
  const m = window.location.pathname.match(/^\/b\/(\d+)\/?$/);
  return m ? +m[1] : null;
}

function boardTasksPath() {
  if (currentBoardId == null) throw new Error("no board");
  return `/api/task-boards/${currentBoardId}/tasks`;
}

function boardLayoutPath() {
  if (currentBoardId == null) throw new Error("no board");
  return `/api/task-boards/${currentBoardId}/layout`;
}

function cardHtml(t) {
  const tags = t.tags || "";
  const due = shortDue(t.due_at);
  const st = (t.status || "todo").toLowerCase();
  const key = ["todo", "doing", "done"].includes(st) ? st : "todo";
  const badge = STATUS_LABEL[key];
  return `
    <article class="card" data-id="${t.id}">
      <div class="card-head">
        <p class="card-title">${esc(t.title)}</p>
        <span class="card-badge card-badge--${key}">${esc(badge)}</span>
      </div>
      <div class="card-meta">
        <div class="card-meta-row">📅 <span>${esc(due)}</span></div>
        <div class="card-meta-row card-tags">${esc(tags || "—")}</div>
      </div>
      <div class="card-actions">
        <button type="button" class="btn-edit" data-id="${t.id}">ویرایش</button>
      </div>
    </article>`;
}

function renderBoard(rows) {
  tasksCache = rows;
  const q = boardTaskFilter.trim().toLowerCase();
  const list = q
    ? rows.filter(
        (t) =>
          String(t.title || "")
            .toLowerCase()
            .includes(q) ||
          String(t.tags || "")
            .toLowerCase()
            .includes(q)
      )
    : rows;
  const cols = { todo: [], doing: [], done: [] };
  for (const t of list) {
    const st = (t.status || "todo").toLowerCase();
    const key = ["todo", "doing", "done"].includes(st) ? st : "todo";
    cols[key].push(t);
  }
  const fullCols = { todo: [], doing: [], done: [] };
  for (const t of rows) {
    const st = (t.status || "todo").toLowerCase();
    const key = ["todo", "doing", "done"].includes(st) ? st : "todo";
    fullCols[key].push(t);
  }
  for (const k of Object.keys(cols)) {
    const el = document.getElementById(`col-${k}`);
    el.innerHTML = cols[k].map(cardHtml).join("");
    const n = fullCols[k].length;
    document.querySelector(`[data-col-count="${k}"]`).textContent = String(n);
  }
  document.querySelectorAll(".btn-edit").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openModal(+btn.dataset.id);
    });
  });
}

function collectBoard() {
  return {
    todo: [...document.querySelectorAll("#col-todo .card")].map((c) => +c.dataset.id),
    doing: [...document.querySelectorAll("#col-doing .card")].map((c) => +c.dataset.id),
    done: [...document.querySelectorAll("#col-done .card")].map((c) => +c.dataset.id),
  };
}

function scheduleSyncBoard() {
  if (currentBoardId == null) return;
  if (boardTimer) clearTimeout(boardTimer);
  boardTimer = setTimeout(syncBoard, 220);
}

async function syncBoard() {
  boardTimer = null;
  const body = collectBoard();
  try {
    await api(boardLayoutPath(), { method: "PUT", body: JSON.stringify(body) });
  } catch (e) {
    console.error(e);
    alert("ذخیرهٔ برد ناموفق: " + e.message);
    await loadBoard();
  }
}

async function loadBoard() {
  if (currentBoardId == null) return;
  const rows = await api(boardTasksPath());
  renderBoard(rows);
}

function setupSortable() {
  sortableInstances.forEach((s) => s.destroy());
  sortableInstances = [];
  const filtered = Boolean(boardTaskFilter.trim());
  const opts = {
    group: "inotion-board",
    animation: 160,
    draggable: ".card",
    ghostClass: "sortable-ghost",
    disabled: filtered,
    onEnd: () => scheduleSyncBoard(),
  };
  ["todo", "doing", "done"].forEach((k) => {
    const el = document.getElementById(`col-${k}`);
    sortableInstances.push(Sortable.create(el, opts));
  });
}

function openModal(id) {
  const t = tasksCache.find((x) => x.id === id);
  if (!t) return;
  currentEditId = id;
  document.getElementById("edit-id").textContent = "#" + id;
  document.getElementById("edit-title").value = t.title || "";
  document.getElementById("edit-body").value = t.body || "";
  document.getElementById("edit-tags").value = t.tags || "";
  document.getElementById("edit-due").value = t.due_at
    ? String(t.due_at).replace("Z", "").replace("T", " ").slice(0, 16)
    : "";
  document.getElementById("edit-status").value = t.status || "todo";
  document.getElementById("modal")?.classList.add("is-open");
}

function closeModal() {
  currentEditId = null;
  document.getElementById("modal")?.classList.remove("is-open");
}

async function saveModal() {
  if (!currentEditId || currentBoardId == null) return;
  const title = document.getElementById("edit-title").value.trim();
  if (!title) {
    alert("عنوان نباید خالی باشد.");
    return;
  }
  const tagsStr = document.getElementById("edit-tags").value.trim();
  const tags = tagsStr
    ? tagsStr
        .split(/[,،]/)
        .map((s) => s.trim())
        .filter(Boolean)
    : [];
  const dueVal = document.getElementById("edit-due").value.trim();
  const payload = {
    title,
    body: document.getElementById("edit-body").value,
    status: document.getElementById("edit-status").value,
    tags,
  };
  if (dueVal === "") {
    payload.due_at = "";
  } else {
    payload.due_at = dueVal;
  }
  await api(`${boardTasksPath()}/${currentEditId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  closeModal();
  await loadBoard();
}

async function deleteModal() {
  if (!currentEditId || currentBoardId == null || !confirm("حذف این تسک؟")) return;
  await api(`${boardTasksPath()}/${currentEditId}`, { method: "DELETE" });
  closeModal();
  await loadBoard();
}

async function addTask() {
  if (currentBoardId == null) return;
  const inp = document.getElementById("new-title");
  const title = inp.value.trim();
  if (!title) return;
  await api(boardTasksPath(), {
    method: "POST",
    body: JSON.stringify({ title, status: "todo", tags: [] }),
  });
  inp.value = "";
  await loadBoard();
}

function agentScopePayload() {
  if (currentBoardId != null) {
    return { scope: "board", board_id: currentBoardId };
  }
  return { scope: "dashboard", board_id: null };
}

async function runAgent() {
  const ta = document.getElementById("agent-input");
  const out = document.getElementById("agent-out");
  const text = ta.value.trim();
  if (!text) return;
  out.hidden = false;
  out.textContent = "در حال اجرا…";
  try {
    const withTasks = document.getElementById("agent-with-tasks").checked;
    const res = await api("/api/agent", {
      method: "POST",
      body: JSON.stringify({
        instruction: text,
        include_tasks: withTasks,
        ...agentScopePayload(),
      }),
    });
    const lines = [res.summary || "", "", ...(res.log || [])];
    out.textContent = lines.join("\n");
    if (currentBoardId != null) await loadBoard();
    else await loadDashboard();
  } catch (e) {
    out.textContent = "خطا: " + e.message;
  }
}

function setAgentDockVisible(visible) {
  const dock = document.getElementById("agent-dock");
  dock.hidden = !visible;
}

function toggleAgentSheet() {
  const sheet = document.getElementById("agent-sheet");
  sheet.hidden = !sheet.hidden;
}

function renderBoardGrid() {
  const grid = document.getElementById("board-grid");
  if (!grid) return;
  const emptyHint = document.getElementById("dash-empty-hint");
  if (emptyHint) {
    emptyHint.hidden = dashboardBoards.length > 0;
  }
  const q = (document.getElementById("dash-search")?.value || "").trim().toLowerCase();
  let boards = dashboardBoards;
  if (q) {
    boards = boards.filter((b) => String(b.title || "").toLowerCase().includes(q));
  }
  if (boardFilterActiveOnly) {
    boards = boards.filter((b) => Number(b.task_count || 0) > 0);
  }
  const tiles = boards
    .map((b, i) => {
      const g = i % 3;
      return `
      <article class="board-tile board-tile--g${g}" data-board-id="${b.id}" role="listitem">
        <button type="button" class="board-tile-menu" data-board-id="${b.id}" aria-label="حذف برد">⋯</button>
        <a class="board-tile-link" href="/b/${b.id}" data-board-id="${b.id}">
          <h3 class="board-tile-title">${esc(b.title)}</h3>
          <div class="board-tile-footer">
            <span class="board-tile-count">${b.task_count ?? 0} تسک</span>
            <div class="avatar-stack" aria-hidden="true"><span></span><span></span><span></span></div>
          </div>
        </a>
      </article>`;
    })
    .join("");
  const newTile = `
    <button type="button" class="board-tile board-tile--new" id="btn-board-create-tile" aria-label="برد جدید">+</button>`;
  grid.innerHTML = tiles + newTile;

  grid.querySelectorAll(".board-tile-link").forEach((a) => {
    a.addEventListener("click", (e) => {
      e.preventDefault();
      navigateTo(`/b/${a.dataset.boardId}`);
    });
  });
  grid.querySelectorAll(".board-tile-menu").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const id = +btn.dataset.boardId;
      const meta = dashboardBoards.find((x) => +x.id === id);
      const t = meta && meta.title ? meta.title : "";
      if (!confirm(`برد «${t}» و همهٔ تسک‌هایش حذف شود؟`)) return;
      try {
        await api(`/api/task-boards/${id}`, { method: "DELETE" });
        await loadDashboard();
      } catch (err) {
        alert(err.message || String(err));
      }
    });
  });
  const createTile = document.getElementById("btn-board-create-tile");
  if (createTile) {
    createTile.addEventListener("click", () => promptCreateBoard());
  }
}

async function promptCreateBoard() {
  const title = window.prompt("نام برد جدید را وارد کنید:", "")?.trim();
  if (!title) return;
  const created = await api("/api/task-boards", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
  navigateTo(`/b/${created.id}`);
}

async function loadDashboard() {
  dashboardBoards = await api("/api/task-boards");
  renderBoardGrid();
}

async function createBoardFromBar() {
  const inp = document.getElementById("new-board-title");
  let title = inp?.value?.trim() || "";
  if (!title) {
    await promptCreateBoard();
    return;
  }
  const created = await api("/api/task-boards", {
    method: "POST",
    body: JSON.stringify({ title }),
  });
  inp.value = "";
  navigateTo(`/b/${created.id}`);
}

function navigateTo(path) {
  history.pushState({}, "", path);
  route();
}

function showViews() {
  const dash = document.getElementById("view-dashboard");
  const brd = document.getElementById("view-board");
  const isBoard = currentBoardId != null;
  dash.hidden = isBoard;
  brd.hidden = !isBoard;
  setAgentDockVisible(true);
}

async function route() {
  closeModal();
  currentBoardId = parseBoardIdFromPath();
  showViews();
  if (currentBoardId != null) {
    const boards = await api("/api/task-boards");
    const meta = boards.find((b) => +b.id === currentBoardId);
    document.getElementById("board-title-label").textContent = meta
      ? meta.title
      : `برد #${currentBoardId}`;
    boardTaskFilter = "";
    const bs = document.getElementById("board-search-input");
    if (bs) {
      bs.value = "";
      bs.hidden = true;
    }
    await loadBoard();
    setupSortable();
  } else {
    sortableInstances.forEach((s) => s.destroy());
    sortableInstances = [];
    await loadDashboard();
  }
}

document.getElementById("btn-refresh")?.addEventListener("click", () => loadBoard());
document.getElementById("btn-add")?.addEventListener("click", () => addTask());
document.getElementById("new-title")?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") addTask();
});
document.getElementById("btn-new-board")?.addEventListener("click", () => createBoardFromBar());
document.getElementById("btn-agent")?.addEventListener("click", () => runAgent());
document.getElementById("btn-save")?.addEventListener("click", () => saveModal());
document.getElementById("btn-cancel")?.addEventListener("click", () => closeModal());

document.getElementById("modal")?.addEventListener("click", (e) => {
  if (e.target === e.currentTarget) closeModal();
});
document.querySelector("#modal .modal-card")?.addEventListener("click", (e) => e.stopPropagation());

document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const modal = document.getElementById("modal");
  if (modal?.classList.contains("is-open")) closeModal();
});
document.getElementById("btn-delete")?.addEventListener("click", () => deleteModal());
document.getElementById("agent-fab")?.addEventListener("click", () => toggleAgentSheet());
document.getElementById("agent-close")?.addEventListener("click", () => {
  document.getElementById("agent-sheet").hidden = true;
});

document.getElementById("link-dashboard")?.addEventListener("click", (e) => {
  e.preventDefault();
  navigateTo("/");
});

document.getElementById("dash-search")?.addEventListener("input", () => renderBoardGrid());

document.getElementById("btn-toggle-board-search")?.addEventListener("click", () => {
  const el = document.getElementById("board-search-input");
  if (!el) return;
  el.hidden = !el.hidden;
  if (!el.hidden) el.focus();
});

document.getElementById("board-search-input")?.addEventListener("input", () => {
  boardTaskFilter = document.getElementById("board-search-input").value;
  renderBoard(tasksCache);
  setupSortable();
});

document.getElementById("btn-filter-board")?.addEventListener("click", () => {
  boardFilterActiveOnly = !boardFilterActiveOnly;
  const btn = document.getElementById("btn-filter-board");
  btn.classList.toggle("btn-icon-tool--on", boardFilterActiveOnly);
  renderBoardGrid();
});

document.getElementById("agent-quick-actions")?.addEventListener("click", (e) => {
  const btn = e.target.closest(".agent-suggestion");
  if (!btn || !btn.dataset.prompt) return;
  document.getElementById("agent-input").value = btn.dataset.prompt;
});

window.addEventListener("popstate", () => {
  route();
});

async function refreshAuthUi() {
  const me = await fetch("/api/auth/me", { credentials: "include" }).then((x) => x.json());
  const gate = document.getElementById("auth-gate");
  const main = document.getElementById("app-main");
  const bar = document.getElementById("user-bar");
  const av = document.getElementById("user-avatar");
  const cardSms = document.getElementById("auth-card-sms");
  const cardGoogle = document.getElementById("auth-card-google");
  if (!me.auth) {
    gate.hidden = true;
    main.hidden = false;
    bar.hidden = true;
    setAgentDockVisible(true);
    return;
  }
  if (!me.logged_in) {
    gate.hidden = false;
    main.hidden = true;
    bar.hidden = true;
    setAgentDockVisible(false);
    const useGoogle = me.method === "google";
    if (cardSms) cardSms.hidden = useGoogle;
    if (cardGoogle) cardGoogle.hidden = !useGoogle;
    const sm = document.getElementById("sms-msg");
    if (sm) sm.textContent = "";
    return;
  }
  gate.hidden = true;
  main.hidden = false;
  bar.hidden = false;
  setAgentDockVisible(true);
  document.getElementById("user-email").textContent = me.phone || me.email || "";
  if (me.picture) {
    av.src = me.picture;
    av.hidden = false;
  } else {
    av.hidden = true;
  }
}

document.getElementById("btn-logout")?.addEventListener("click", async () => {
  await fetch("/api/auth/logout", { method: "POST", credentials: "include" });
  await refreshAuthUi();
});

async function smsSendOtp() {
  const phone = document.getElementById("sms-phone").value.trim();
  const msg = document.getElementById("sms-msg");
  msg.textContent = "در حال ارسال…";
  try {
    await api("/api/auth/sms/request", { method: "POST", body: JSON.stringify({ phone }) });
    msg.textContent = "کد به شمارهٔ شما ارسال شد.";
  } catch (e) {
    msg.textContent = e.message || String(e);
  }
}

async function smsVerify() {
  const phone = document.getElementById("sms-phone").value.trim();
  const code = document.getElementById("sms-code").value.trim();
  const msg = document.getElementById("sms-msg");
  msg.textContent = "در حال بررسی…";
  try {
    await api("/api/auth/sms/verify", { method: "POST", body: JSON.stringify({ phone, code }) });
    msg.textContent = "";
    await refreshAuthUi();
    await route();
  } catch (e) {
    msg.textContent = e.message || String(e);
  }
}

document.getElementById("btn-sms-send")?.addEventListener("click", () => smsSendOtp());
document.getElementById("btn-sms-verify")?.addEventListener("click", () => smsVerify());
document.getElementById("sms-code")?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") smsVerify();
});

async function boot() {
  await refreshAuthUi();
  if (document.getElementById("app-main").hidden) return;
  await route();
}

boot();
