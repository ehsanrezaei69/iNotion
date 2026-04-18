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

let boardTimer = null;
let currentEditId = null;
let tasksCache = [];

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

function cardHtml(t) {
  const tags = t.tags || "";
  const due = shortDue(t.due_at);
  return `
    <article class="card" data-id="${t.id}">
      <p class="card-title">${esc(t.title)}</p>
      <div class="card-meta">
        <span>${esc(due)}</span>
        <span class="card-tags">${esc(tags || "—")}</span>
      </div>
      <div class="card-actions">
        <button type="button" class="btn-edit" data-id="${t.id}">ویرایش</button>
      </div>
    </article>`;
}

function renderBoard(rows) {
  tasksCache = rows;
  const cols = { todo: [], doing: [], done: [] };
  for (const t of rows) {
    const st = (t.status || "todo").toLowerCase();
    const key = ["todo", "doing", "done"].includes(st) ? st : "todo";
    cols[key].push(t);
  }
  for (const k of Object.keys(cols)) {
    const el = document.getElementById(`col-${k}`);
    el.innerHTML = cols[k].map(cardHtml).join("");
    document.querySelector(`[data-col-count="${k}"]`).textContent = String(cols[k].length);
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
  if (boardTimer) clearTimeout(boardTimer);
  boardTimer = setTimeout(syncBoard, 220);
}

async function syncBoard() {
  boardTimer = null;
  const body = collectBoard();
  try {
    await api("/api/board", { method: "PUT", body: JSON.stringify(body) });
  } catch (e) {
    console.error(e);
    alert("ذخیرهٔ برد ناموفق: " + e.message);
    await loadBoard();
  }
}

async function loadBoard() {
  const rows = await api("/api/tasks");
  renderBoard(rows);
}

function setupSortable() {
  const opts = {
    group: "inotion-board",
    animation: 160,
    draggable: ".card",
    ghostClass: "sortable-ghost",
    onEnd: () => scheduleSyncBoard(),
  };
  ["todo", "doing", "done"].forEach((k) => {
    const el = document.getElementById(`col-${k}`);
    Sortable.create(el, opts);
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
  document.getElementById("modal").hidden = false;
}

function closeModal() {
  currentEditId = null;
  document.getElementById("modal").hidden = true;
}

async function saveModal() {
  if (!currentEditId) return;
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
  await api("/api/tasks/" + currentEditId, { method: "PATCH", body: JSON.stringify(payload) });
  closeModal();
  await loadBoard();
}

async function deleteModal() {
  if (!currentEditId || !confirm("حذف این تسک؟")) return;
  await api("/api/tasks/" + currentEditId, { method: "DELETE" });
  closeModal();
  await loadBoard();
}

async function addTask() {
  const inp = document.getElementById("new-title");
  const title = inp.value.trim();
  if (!title) return;
  await api("/api/tasks", {
    method: "POST",
    body: JSON.stringify({ title, status: "todo", tags: [] }),
  });
  inp.value = "";
  await loadBoard();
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
      body: JSON.stringify({ instruction: text, include_tasks: withTasks }),
    });
    const lines = [res.summary || "", "", ...(res.log || [])];
    out.textContent = lines.join("\n");
    await loadBoard();
  } catch (e) {
    out.textContent = "خطا: " + e.message;
  }
}

document.getElementById("btn-refresh").addEventListener("click", () => loadBoard());
document.getElementById("btn-add").addEventListener("click", () => addTask());
document.getElementById("new-title").addEventListener("keydown", (e) => {
  if (e.key === "Enter") addTask();
});
document.getElementById("btn-agent").addEventListener("click", () => runAgent());
document.getElementById("btn-save").addEventListener("click", () => saveModal());
document.getElementById("btn-cancel").addEventListener("click", () => closeModal());
document.getElementById("btn-delete").addEventListener("click", () => deleteModal());

async function refreshAuthUi() {
  const me = await fetch("/api/auth/me", { credentials: "include" }).then((x) => x.json());
  const gate = document.getElementById("auth-gate");
  const main = document.getElementById("app-main");
  const bar = document.getElementById("user-bar");
  const av = document.getElementById("user-avatar");
  if (!me.auth) {
    gate.hidden = true;
    main.hidden = false;
    bar.hidden = true;
    return;
  }
  if (!me.logged_in) {
    gate.hidden = false;
    main.hidden = true;
    bar.hidden = true;
    return;
  }
  gate.hidden = true;
  main.hidden = false;
  bar.hidden = false;
  document.getElementById("user-email").textContent = me.email || "";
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

async function boot() {
  await refreshAuthUi();
  if (document.getElementById("app-main").hidden) return;
  await loadBoard();
  setupSortable();
}

boot();
