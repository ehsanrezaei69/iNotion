# iNotion v0.8

**مدیریت وظایف هوشمند** — Kanban، نماهای متعدد، فیلترهای قدرتمند، Agent هوش مصنوعی با streaming و ورودی صوتی فارسی.

---

## ویژگی‌های اصلی

| ویژگی | توضیح |
|---|---|
| **Kanban Board** | کشیدن و رها کردن بین ستون‌های Todo / In Progress / Done |
| **۶ نما** | Inbox، امروز، آینده، لیست، تقویم، وظایف من (cross-board) |
| **فیلترهای ترکیبی** | status، priority، tag، assignee، بازه تاریخ، جستجوی متن |
| **Agent هوش مصنوعی** | GPT-4o با streaming SSE و tool calling (ایجاد، ویرایش، حذف، اولویت‌بندی) |
| **ورودی صوتی** | ضبط فارسی با میکروفون → Whisper → متن → Agent |
| **زیرتسک** | nested subtasks با checkbox |
| **یادآور** | Browser Notification API با polling |
| **نظرات** | thread نظرات روی هر تسک |
| **تاریخچه فعالیت** | activity log هر تسک |
| **پیوست** | آپلود فایل به هر تسک |
| **تسک تکراری** | daily / weekly / monthly با auto-create |
| **احراز هویت** | SMS OTP (پیشگام رایان) یا Google OAuth |
| **Google Calendar** | sync اختیاری رویدادها |

---

## نصب

```bash
cd iNotion
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,web]"
```

---

## راه‌اندازی سریع (بدون احراز هویت)

```bash
export OPENAI_API_KEY=sk-...
inotion web --port 8765
# بازکردن http://localhost:8765
```

---

## راه‌اندازی با احراز هویت SMS

```bash
cp .env.example .env
# مقادیر .env را پر کنید
export $(grep -v '^#' .env | xargs)
inotion web --port 8765
```

---

## متغیرهای محیطی مهم

| متغیر | پیش‌فرض | توضیح |
|---|---|---|
| `OPENAI_API_KEY` | — | الزامی برای Agent و Voice |
| `INOTION_DB` | platformdirs | مسیر فایل SQLite |
| `INOTION_SESSION_SECRET` | dev-only | کلید رمزنگاری session |
| `INOTION_AUTH_ENABLED` | `0` | فعال‌سازی احراز هویت |
| `INOTION_AUTH_METHOD` | `sms` | روش ورود: `sms` یا `google` |
| `INOTION_TZ` | `Asia/Tehran` | timezone برای نمایش تاریخ |

---

## CLI

```bash
inotion init
inotion add "عنوان تسک" -t برچسب --due "2026-05-01"
inotion list
inotion list -t برچسب --status todo
inotion board -o board.html --open   # HTML export
inotion web --port 8765
inotion export tasks.json -f json
```

---

## API های جدید (v0.8)

```
GET  /api/tasks/inbox                     # بدون سررسید
GET  /api/tasks/today                     # امروز + in progress
GET  /api/tasks/upcoming?days=14          # آینده
GET  /api/tasks/mine                      # cross-board assigned به من
GET  /api/tasks/filter?status=&priority=&tag=&q=&due_before=&due_after=
GET  /api/tasks/search?q=

GET  /api/task-boards/{id}/tasks/{tid}    # تک تسک
GET  /api/task-boards/{id}/tasks/{tid}/subtasks
GET/POST /api/task-boards/{id}/tasks/{tid}/comments
GET  /api/task-boards/{id}/tasks/{tid}/activity
POST /api/task-boards/{id}/tasks/{tid}/attachments
POST /api/task-boards/{id}/tasks/{tid}/reminders
GET  /api/reminders/due                   # polling یادآورهای رسیده

POST /api/agent/stream                    # SSE streaming + tool calling
GET  /api/agent/history?board_id=

POST /api/voice/transcribe                # Whisper → متن فارسی
```

---

## دیپلوی (Docker)

```bash
cp deploy/env.task.a1pardis.ir.example .env
docker compose up -d
```

---

## تست

```bash
pytest tests/ -v
```

---

## مجوز

MIT
