from __future__ import annotations

import os
from typing import Any, Iterable, Literal

from rich import box
from rich.align import Align
from rich.columns import Columns
from rich.console import Console, Group
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

Variant = Literal["dark", "light"]

# Calm, paper-like palette (Notion-adjacent without copying assets)
INOTION_THEME = Theme(
    {
        "brand": "bold #E8E6E3 on #2F3437",
        "muted": "dim #9B9A97",
        "accent": "italic #A78BFA",
        "ok": "#34D399",
        "warn": "#FBBF24",
        "id": "bold #60A5FA",
        "title": "bold #F5F4F1",
        "done": "strike dim #9B9A97",
        "tag": "#C4B5FD",
        "rule": "dim #3F4448",
    }
)

LIGHT_THEME = Theme(
    {
        "brand": "bold #111827 on #E8E7E4",
        "muted": "dim #6B7280",
        "accent": "italic #6D28D9",
        "ok": "#059669",
        "warn": "#D97706",
        "id": "bold #2563EB",
        "title": "bold #111827",
        "done": "strike dim #9CA3AF",
        "tag": "#5B21B6",
        "rule": "dim #D1D5DB",
    }
)


def get_ui_variant() -> Variant:
    v = os.environ.get("INOTION_THEME", "dark").lower().strip()
    return "light" if v == "light" else "dark"


def console() -> Console:
    theme = LIGHT_THEME if get_ui_variant() == "light" else INOTION_THEME
    return Console(theme=theme, soft_wrap=True)


def banner_subtitle() -> Text:
    t = Text()
    t.append("لوکال ", style="muted")
    t.append("· ", style="rule")
    t.append("تگ و فیلتر ", style="muted")
    t.append("· ", style="rule")
    t.append("خروجی CSV/JSON ", style="muted")
    t.append("· ", style="rule")
    t.append("برد HTML ", style="muted")
    t.append("· ", style="rule")
    t.append("Google Calendar", style="accent")
    return t


def welcome_panel() -> Panel:
    body = Group(
        Align.center(Text("iNotion", style="brand"), vertical="middle"),
        Align.center(Text("task workspace", style="muted")),
        Align.center(banner_subtitle()),
    )
    border = "#D1D5DB" if get_ui_variant() == "light" else "#5B5E61"
    return Panel.fit(
        body,
        border_style=border,
        subtitle="[muted]inotion --help[/muted]",
        subtitle_align="center",
        padding=(1, 4),
    )


def tasks_table(rows: list[dict[str, Any]], *, title: str | None = None) -> Table:
    v = get_ui_variant()
    border_style = "#E5E7EB" if v == "light" else "#4B5563"
    header_style = "bold #111827" if v == "light" else "bold #E5E7EB"
    table = Table(
        title=title,
        box=box.ROUNDED,
        border_style=border_style,
        header_style=header_style,
        row_styles=["none", "dim"],
        show_lines=False,
        padding=(0, 1),
    )
    table.add_column("#", style="id", no_wrap=True, max_width=4)
    table.add_column("Title", ratio=2)
    table.add_column("Tags", style="tag", ratio=1, overflow="ellipsis")
    table.add_column("Due", style="muted", max_width=12)
    table.add_column("Status", max_width=8)

    for r in rows:
        st = r.get("status") or "todo"
        title_cell = Text(r.get("title") or "", style="done" if st == "done" else "title")
        status_style = {"todo": "warn", "doing": "accent", "done": "ok"}.get(st, "muted")
        table.add_row(
            str(r["id"]),
            title_cell,
            r.get("tags") or "—",
            _short_due(r.get("due_at")),
            Text(st, style=status_style),
        )
    return table


def _short_due(due: str | None) -> str:
    if not due:
        return "—"
    if "T" in due:
        return due.split("T", 1)[0]
    return due[:10] if len(due) >= 10 else due


def task_detail_panel(task: dict[str, Any]) -> Panel:
    tags = task.get("tags") or "—"
    head = Text.assemble(
        ("#", "muted"),
        (str(task["id"]), "id"),
        ("  ", "muted"),
        (task.get("title") or "", "title" if task.get("status") != "done" else "done"),
    )
    meta = Text.assemble(
        ("status: ", "muted"),
        (task.get("status") or "todo", "accent"),
        ("   due: ", "muted"),
        (_short_due(task.get("due_at")), "muted"),
    )
    body_md = (task.get("body") or "").strip() or "_بدون توضیح_"
    md = Markdown(body_md)
    cal = task.get("calendar_event_id")
    footer = Text(f"tags: {tags}", style="tag")
    blocks: list[Any] = [head, Text(""), meta, Text(""), md, Text("")]
    if cal:
        blocks.append(Text(f"calendar event id: {cal}", style="muted"))
        blocks.append(Text(""))
    blocks.append(footer)
    content = Group(*blocks)
    border = "#CBD5E1" if get_ui_variant() == "light" else "#6B7280"
    return Panel(
        content,
        border_style=border,
        title="[bold]Task[/bold]",
        padding=(1, 2),
    )


def success(message: str) -> Panel:
    return Panel(
        Align.left(Text(message, style="ok")),
        border_style="#34D399",
        box=box.ROUNDED,
        padding=(0, 1),
    )


def hint_line(items: Iterable[tuple[str, str]]) -> Columns:
    parts: list[Text] = []
    for k, v in items:
        parts.append(Text.assemble((k, "accent"), ("  ", "muted"), (v, "muted")))
    return Columns(parts, equal=False, expand=True)


def print_kv(c: Console, data: dict[str, Any]) -> None:
    t = Table(show_header=False, box=None, padding=(0, 2))
    t.add_column("k", style="muted", justify="right")
    t.add_column("v", style="title")
    for k, v in data.items():
        t.add_row(k, str(v))
    c.print(t)


def tags_table_styles() -> tuple[str, str]:
    """(header_style, border_style) for plain Table in tags command."""
    if get_ui_variant() == "light":
        return "bold #111827", "#E5E7EB"
    return "bold #E5E7EB", "#4B5563"
