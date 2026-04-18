from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Optional

import typer
from rich.markdown import Markdown

from inotion import __version__
from inotion.calendar_google import connect_calendar, create_event, get_calendar_service, revoke_local_token
from inotion.paths import client_secret_path, config_dir, db_path, default_timezone, google_token_path
from inotion.repository import Repository
from inotion.ui import console, hint_line, success, task_detail_panel, tasks_table, welcome_panel
from inotion.util_dt import parse_local_datetime

app = typer.Typer(
    rich_markup_mode="rich",
    help="[bold]iNotion[/bold] — workspace لوکال برای تسک، تگ، خروجی و تقویم.",
)


def _repo() -> Repository:
    return Repository()


@app.callback(invoke_without_command=True)
def _default(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        c = console()
        c.print(welcome_panel())
        c.print()
        c.print(
            hint_line(
                [
                    ("inotion add", '"عنوان" --tag کار'),
                    ("inotion list", "--tag کار --status todo"),
                    ("inotion cal connect", "اتصال تقویم"),
                ]
            )
        )


@app.command("init")
def cmd_init() -> None:
    """ایجاد/آماده‌سازی پایگاه دادهٔ محلی."""
    r = _repo()
    r.close()
    c = console()
    c.print(success(f"پایگاه داده آماده است:\n[bold]{db_path()}[/bold]"))


@app.command("paths")
def cmd_paths() -> None:
    """نمایش مسیرهای داده، تنظیمات و OAuth."""
    c = console()
    c.print(
        Markdown(
            "\n".join(
                [
                    f"- **Database:** `{db_path()}`",
                    f"- **Config directory:** `{config_dir()}`",
                    f"- **OAuth client JSON:** `{client_secret_path()}`",
                    f"- **Saved Google token:** `{google_token_path()}`",
                ]
            )
        )
    )


@app.command("add")
def cmd_add(
    title: str = typer.Argument(..., help="عنوان تسک"),
    tag: list[str] = typer.Option(None, "--tag", "-t", help="تگ (چندبار قابل تکرار)"),
    body: Optional[str] = typer.Option(None, "--body", "-b", help="توضیح چندخطی"),
    due: Optional[str] = typer.Option(None, "--due", "-d", help="سررسید، مثال 2026-04-22 یا 2026-04-22 18:00"),
    status: str = typer.Option("todo", "--status", "-s", help="todo | doing | done"),
) -> None:
    """افزودن تسک جدید."""
    r = _repo()
    due_norm = None
    if due:
        due_norm = parse_local_datetime(due, default_timezone()).isoformat()
    tid = r.add_task(title, body=body, due_at=due_norm, tags=tag or [], status=status)
    r.close()
    c = console()
    c.print(success(f"تسک [bold]#{tid}[/bold] ساخته شد."))


@app.command("list")
def cmd_list(
    tag: list[str] = typer.Option(None, "--tag", "-t"),
    status: Optional[str] = typer.Option(None, "--status", "-s"),
    q: Optional[str] = typer.Option(None, "--q", help="جستجو در عنوان/توضیح"),
) -> None:
    """لیست تسک‌ها با فیلتر."""
    r = _repo()
    rows = r.list_tasks(status=status, tag_names=list(tag) if tag else None, q=q)
    r.close()
    c = console()
    if not rows:
        c.print("[muted]چیزی برای نمایش نیست.[/muted]")
        return
    c.print(tasks_table(rows, title="Board"))


@app.command("show")
def cmd_show(task_id: int = typer.Argument(..., metavar="ID")) -> None:
    """جزئیات یک تسک."""
    r = _repo()
    t = r.get_task(task_id)
    r.close()
    c = console()
    if not t:
        raise typer.BadParameter(f"تسک #{task_id} پیدا نشد.")
    c.print(task_detail_panel(t))


@app.command("edit")
def cmd_edit(
    task_id: int = typer.Argument(..., metavar="ID"),
    title: Optional[str] = typer.Option(None, "--title"),
    body: Optional[str] = typer.Option(None, "--body"),
    due: Optional[str] = typer.Option(None, "--due"),
    status: Optional[str] = typer.Option(None, "--status"),
) -> None:
    """ویرایش تسک."""
    r = _repo()
    due_norm = None
    if due is not None:
        due_norm = parse_local_datetime(due, default_timezone()).isoformat()
    ok = r.update_task(task_id, title=title, body=body, due_at=due_norm, status=status)
    r.close()
    if not ok:
        raise typer.BadParameter("تغییری اعمال نشد یا تسک وجود ندارد.")
    console().print(success("ذخیره شد."))


@app.command("done")
def cmd_done(task_id: int = typer.Argument(..., metavar="ID")) -> None:
    """علامت انجام‌شده."""
    r = _repo()
    ok = r.update_task(task_id, status="done")
    r.close()
    if not ok:
        raise typer.BadParameter("تسک پیدا نشد.")
    console().print(success("آفرین — انجام شد."))


@app.command("rm")
def cmd_rm(
    task_id: int = typer.Argument(..., metavar="ID"),
    yes: bool = typer.Option(False, "--yes", "-y", help="بدون تأیید"),
) -> None:
    """حذف تسک."""
    if not yes:
        typer.confirm(f"حذف #{task_id}؟", abort=True)
    r = _repo()
    ok = r.delete_task(task_id)
    r.close()
    if not ok:
        raise typer.BadParameter("تسک پیدا نشد.")
    console().print(success("حذف شد."))


@app.command("tags")
def cmd_tags() -> None:
    """همهٔ تگ‌ها و تعداد تسک."""
    r = _repo()
    rows = r.list_tags()
    r.close()
    c = console()
    from rich.table import Table

    t = Table(box=None, show_header=True, header_style="bold #E5E7EB")
    t.add_column("Tag", style="tag")
    t.add_column("Tasks", justify="right", style="muted")
    for row in rows:
        t.add_row(row["name"], str(row["task_count"]))
    c.print(t)


@app.command("tag-add")
def cmd_tag_add(
    task_id: int = typer.Argument(..., metavar="ID"),
    names: list[str] = typer.Argument(..., help="نام تگ‌ها"),
) -> None:
    """افزودن تگ به تسک."""
    r = _repo()
    r.add_tags(task_id, names)
    r.close()
    console().print(success("تگ‌ها اضافه شدند."))


@app.command("tag-rm")
def cmd_tag_rm(
    task_id: int = typer.Argument(..., metavar="ID"),
    name: str = typer.Argument(..., help="نام تگ"),
) -> None:
    """حذف تگ از تسک."""
    r = _repo()
    ok = r.remove_tag(task_id, name)
    r.close()
    if not ok:
        raise typer.BadParameter("تگ روی این تسک نبود یا وجود ندارد.")
    console().print(success("تگ برداشته شد."))


@app.command("export")
def cmd_export(
    path: Path = typer.Argument(..., help="مسیر فایل خروجی"),
    fmt: str = typer.Option("json", "--format", "-f", help="json | csv"),
    tag: list[str] = typer.Option(None, "--tag", "-t"),
    status: Optional[str] = typer.Option(None, "--status", "-s"),
    q: Optional[str] = typer.Option(None, "--q"),
) -> None:
    """خروجی گرفتن از تسک‌ها (با همان فیلتر list)."""
    fmt = fmt.lower().strip()
    if fmt not in {"json", "csv"}:
        raise typer.BadParameter("فقط json یا csv")
    r = _repo()
    rows = r.list_tasks(status=status, tag_names=list(tag) if tag else None, q=q)
    content = r.export_json(rows) if fmt == "json" else r.export_csv(rows)
    r.close()
    path.write_text(content, encoding="utf-8")
    console().print(success(f"نوشته شد: [bold]{path}[/bold] ({len(rows)} ردیف)"))


cal_app = typer.Typer(help="Google Calendar — اتصال و رویداد")
app.add_typer(cal_app, name="cal")


@cal_app.command("connect")
def cal_connect(
    client_secret: Optional[Path] = typer.Option(None, "--client-secret", help="مسیر JSON OAuth"),
) -> None:
    """اجرای OAuth و ذخیرهٔ توکن محلی."""
    c = console()
    secret = client_secret or client_secret_path()
    c.print(Markdown(f"استفاده از `[cyan]{secret}[/cyan]`"))
    connect_calendar(client_secret=secret)
    c.print(success("اتصال برقرار شد. توکن در مسیر امن محلی ذخیره شد."))


@cal_app.command("disconnect")
def cal_disconnect() -> None:
    """پاک کردن توکن محلی."""
    if revoke_local_token():
        console().print(success("توکن پاک شد."))
    else:
        console().print("[muted]توکنی نبود.[/muted]")


@cal_app.command("event")
def cal_event(
    title: str = typer.Option(..., "--title", "-T", help="عنوان جلسه"),
    start: str = typer.Option(..., "--start", "-s", help="شروع محلی، مثال 2026-04-20 14:00"),
    end: Optional[str] = typer.Option(None, "--end", "-e", help="پایان محلی"),
    minutes: Optional[int] = typer.Option(None, "--minutes", "-m", help="مدت به دقیقه اگر --end ندهی"),
    tz: str = typer.Option(None, "--tz", help="timezone IANA (پیش‌فرض از INOTION_TZ)"),
    description: Optional[str] = typer.Option(None, "--desc"),
    task_id: Optional[int] = typer.Option(None, "--link-task", help="ذخیرهٔ event id روی تسک"),
) -> None:
    """ساخت رویداد در تقویم اصلی (primary)."""
    zone = tz or default_timezone()
    st = parse_local_datetime(start, zone)
    if end:
        en = parse_local_datetime(end, zone)
    elif minutes is not None:
        en = st + timedelta(minutes=minutes)
    else:
        en = st + timedelta(minutes=45)

    creds = connect_calendar()
    service = get_calendar_service(creds)
    ev = create_event(service, summary=title, start=st, end=en, description=description, timezone=zone)
    c = console()
    c.print(success(f"رویداد ساخته شد: [link={ev.get('htmlLink')}]{ev.get('htmlLink')}[/link]"))
    eid = ev.get("id")
    if task_id is not None and eid:
        r = _repo()
        r.update_task(task_id, calendar_event_id=str(eid))
        r.close()
        c.print(success(f"به تسک #{task_id} لینک شد."))


@app.command("version")
def cmd_version() -> None:
    """نسخهٔ نصب‌شده."""
    console().print(f"[bold]iNotion[/bold] [accent]{__version__}[/accent]")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
