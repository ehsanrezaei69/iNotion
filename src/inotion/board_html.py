from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from typing import Any, Literal

Variant = Literal["dark", "light"]


def _esc(s: str | None) -> str:
    return html.escape(s or "", quote=True)


def _short_due(due: str | None) -> str:
    if not due:
        return "—"
    if "T" in due:
        return due.split("T", 1)[0]
    return due[:10] if len(due) >= 10 else due


def render_board(rows: list[dict[str, Any]], *, variant: Variant = "dark") -> str:
    """Single-file HTML Kanban-style board (no external assets except optional font)."""
    by_status: dict[str, list[dict[str, Any]]] = {"todo": [], "doing": [], "done": []}
    for r in rows:
        st = (r.get("status") or "todo").lower()
        if st not in by_status:
            st = "todo"
        by_status[st].append(r)

    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    payload = json.dumps(rows, ensure_ascii=False)

    is_light = variant == "light"
    css_vars = (
        """
        :root {
          --bg: #0f1115;
          --surface: #171a21;
          --card: #1e232d;
          --border: #2d3340;
          --text: #f3f4f6;
          --muted: #9ca3af;
          --accent: #a78bfa;
          --accent2: #60a5fa;
          --ok: #34d399;
          --warn: #fbbf24;
          --shadow: 0 18px 50px rgba(0,0,0,.45);
        }
        """
        if not is_light
        else """
        :root {
          --bg: #f6f5f2;
          --surface: #ffffff;
          --card: #ffffff;
          --border: #e7e5e0;
          --text: #1f2937;
          --muted: #6b7280;
          --accent: #6d28d9;
          --accent2: #2563eb;
          --ok: #059669;
          --warn: #d97706;
          --shadow: 0 14px 40px rgba(15,23,42,.08);
        }
        """
    )

    def column(title: str, key: str, badge_style: str) -> str:
        cards_html: list[str] = []
        for r in by_status[key]:
            tags = _esc(r.get("tags") or "")
            title_t = _esc(r.get("title"))
            tid = int(r["id"])
            due = _esc(_short_due(r.get("due_at")))
            st_raw = (r.get("status") or "todo").lower()
            if st_raw not in ("todo", "doing", "done"):
                st_raw = "todo"
            st_label = _esc(st_raw)
            cards_html.append(
                f"""
                <article class="card" data-id="{tid}">
                  <div class="card-top">
                    <span class="id">#{tid}</span>
                    <span class="pill pill-{st_raw}">{st_label}</span>
                  </div>
                  <h3 class="card-title">{title_t}</h3>
                  <div class="card-meta">
                    <span class="due">{due}</span>
                    <span class="tags">{tags or "—"}</span>
                  </div>
                </article>
                """
            )
        inner = "\n".join(cards_html) if cards_html else '<p class="empty">هیچ تسکی نیست</p>'
        return f"""
        <section class="column" aria-label="{_esc(title)}">
          <header class="col-head">
            <h2>{_esc(title)}</h2>
            <span class="badge {badge_style}">{len(by_status[key])}</span>
          </header>
          <div class="col-body">{inner}</div>
        </section>
        """

    cols = "".join(
        [
            column("در انتظار", "todo", "b-warn"),
            column("در حال انجام", "doing", "b-accent"),
            column("انجام‌شده", "done", "b-ok"),
        ]
    )

    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>iNotion — Board</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    {css_vars}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      font-family: "Vazirmatn", ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: radial-gradient(1200px 600px at 10% -10%, rgba(167,139,250,.18), transparent 55%),
                  radial-gradient(900px 500px at 100% 0%, rgba(96,165,250,.14), transparent 50%),
                  var(--bg);
      color: var(--text);
    }}
    .wrap {{ max-width: 1200px; margin: 0 auto; padding: 28px 20px 48px; }}
    .hero {{
      display: flex; align-items: flex-end; justify-content: space-between; gap: 16px; flex-wrap: wrap;
      margin-bottom: 28px;
    }}
    .hero h1 {{
      margin: 0; font-size: clamp(1.35rem, 2.4vw, 1.85rem); font-weight: 700; letter-spacing: -0.02em;
    }}
    .hero p {{ margin: 6px 0 0; color: var(--muted); font-size: .95rem; }}
    .kbd {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .78rem;
      padding: 3px 8px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface);
      color: var(--muted);
    }}
    .board {{
      display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px;
    }}
    @media (max-width: 900px) {{ .board {{ grid-template-columns: 1fr; }} }}
    .column {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
      box-shadow: var(--shadow); overflow: hidden; min-height: 220px;
    }}
    .col-head {{
      display: flex; align-items: center; justify-content: space-between;
      padding: 14px 16px; border-bottom: 1px solid var(--border); background: linear-gradient(180deg, rgba(167,139,250,.06), transparent);
    }}
    .col-head h2 {{ margin: 0; font-size: 1rem; font-weight: 600; }}
    .badge {{
      min-width: 28px; height: 28px; padding: 0 8px; border-radius: 999px; display: inline-flex;
      align-items: center; justify-content: center; font-size: .82rem; font-weight: 600; color: #fff;
    }}
    .b-warn {{ background: linear-gradient(135deg, #f59e0b, #fbbf24); color: #111827; }}
    .b-accent {{ background: linear-gradient(135deg, #7c3aed, #a78bfa); }}
    .b-ok {{ background: linear-gradient(135deg, #059669, #34d399); color: #042f1f; }}
    .col-body {{ padding: 12px; display: flex; flex-direction: column; gap: 10px; }}
    .card {{
      background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 12px 12px 10px;
      transition: transform .15s ease, border-color .15s ease, box-shadow .15s ease;
    }}
    .card:hover {{
      transform: translateY(-1px); border-color: rgba(167,139,250,.45);
      box-shadow: 0 10px 26px rgba(0,0,0,.12);
    }}
    .card-top {{ display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }}
    .id {{ font-size: .78rem; color: var(--accent2); font-weight: 600; }}
    .pill {{
      font-size: .68rem; text-transform: uppercase; letter-spacing: .04em;
      padding: 2px 8px; border-radius: 999px; border: 1px solid var(--border); color: var(--muted);
    }}
    .pill-todo {{ color: var(--warn); border-color: rgba(251,191,36,.35); }}
    .pill-doing {{ color: var(--accent); border-color: rgba(167,139,250,.35); }}
    .pill-done {{ color: var(--ok); border-color: rgba(52,211,153,.35); }}
    .card-title {{
      margin: 0 0 8px; font-size: .98rem; font-weight: 600; line-height: 1.45;
    }}
    .card-meta {{ display: flex; flex-direction: column; gap: 4px; font-size: .82rem; color: var(--muted); }}
    .tags {{ color: var(--accent); font-weight: 500; }}
    .empty {{ margin: 0; padding: 18px 8px; text-align: center; color: var(--muted); font-size: .9rem; }}
    footer {{ margin-top: 22px; color: var(--muted); font-size: .78rem; text-align: center; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header class="hero">
      <div>
        <h1>iNotion board</h1>
        <p>تولید در {_esc(generated)} — برای به‌روزرسانی دوباره <span class="kbd">inotion board</span> را اجرا کن.</p>
      </div>
    </header>
    <div class="board">{cols}</div>
    <footer>دادهٔ خام (JSON) در صفحه برای ابزارهای بعدی ذخیره شده است.</footer>
  </div>
  <script type="application/json" id="inotion-data">{payload}</script>
</body>
</html>
"""
