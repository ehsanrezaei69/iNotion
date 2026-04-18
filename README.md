# iNotion

Simple and local — تسک، تگ، فیلتر، خروجی و تقویم بدون اشتراک ماهانه.

ابزار **لوکال** برای مدیریت تسک با **تگ**، **فیلتر**، **خروجی JSON/CSV** و اتصال اختیاری به **Google Calendar**. رابط خط فرمان با **Rich**؛ برد HTML با `inotion board`؛ **رابط وب** با کشیدن-و-رها (شبیه Trello) و **ورودی Agent** برای تبدیل متن آزاد به تسک/جلسه.

## نصب (توسعه)

```bash
cd iNotion
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,web]"
inotion --help
```

## شروع سریع

```bash
inotion init
inotion add "جمع‌آوری نیازمندی‌ها" -t کار -t فاز1 --due "2026-04-22 10:00"
inotion list
inotion --theme light list
inotion list -t کار --status todo
inotion board -o ./board.html --open
inotion web --port 8765
inotion export ./tasks.json -f json
```

## مسیر داده‌ها

```bash
inotion paths
```

پایگاه SQLite معمولاً زیر پوشهٔ دادهٔ کاربر سیستم‌عامل است؛ می‌توانی با `INOTION_DB` مسیر را عوض کنی.

## تم (روشن / تیره)

- `inotion --theme light list` (گزینهٔ سراسری قبل از ساب‌کامند)
- یا `export INOTION_THEME=light`

## برد HTML

```bash
inotion board --board-theme light -o ./board.html --open
```

## رابط وب (کانبان تعاملی)

نیاز به نصب اختیاری: `pip install 'inotion[web]'` (شامل FastAPI، Uvicorn، OpenAI برای Agent).

```bash
inotion web --port 8765 --open
```

مرورگر را روی `http://127.0.0.1:8765/` باز می‌کند (فقط لوکال). می‌توانی تسک بکشی بین ستون‌ها، اضافه/ویرایش/حذف کنی.

## Agent (متن → تسک / تقویم)

1. `export OPENAI_API_KEY=...` (کلید از [OpenAI](https://platform.openai.com/)).
2. اختیاری: `export INOTION_AGENT_MODEL=gpt-4.1-mini`
3. در همان صفحهٔ وب، متن خواسته‌ها را در کادر Agent بنویس (لیست تسک، درخواست جلسه با زمان، …) و **اجرای Agent** را بزن.

Agent با JSON برنامه‌ریزی می‌کند؛ اگر تقویم Google را قبلاً با `inotion cal connect` وصل کرده باشی، می‌تواند رویداد هم بسازد.

## Google Calendar

1. در [Google Cloud Console](https://console.cloud.google.com/) یک پروژه بساز.
2. Calendar API را فعال کن.
3. OAuth Client از نوع **Desktop** بساز و JSON را ذخیره کن.
4. فایل را در مسیر پیش‌فرض کپی کن (یا متغیر `INOTION_GOOGLE_CLIENT_SECRET`):

   `~/Library/Application Support/iNotion/client_secret.json` (macOS با `platformdirs`)

   دقیق‌تر: `inotion paths` را بزن تا مسیر `Config directory` را ببینی؛ فایل را `client_secret.json` نام بگذار.

5. اتصال:

```bash
inotion cal connect
```

6. ساخت رویداد:

```bash
inotion cal event -T "بازبینی معماری" --start "2026-04-21 14:00" --minutes 45 --link-task 3
```

زمان پیش‌فرض منطقه‌ای: `Asia/Tehran` (قابل تغییر با `INOTION_TZ`).

## استقرار روی دامنه (مثال `task.a1pardis.ir`)

راهنمای گام‌به‌گام DNS، Google OAuth وب، Nginx و Docker در فایل  
[deploy/TASK-A1PARDIS.md](deploy/TASK-A1PARDIS.md)  
و نمونهٔ متغیرها: [deploy/env.task.a1pardis.ir.example](deploy/env.task.a1pardis.ir.example)

ورود با **Gmail/Google** وقتی `INOTION_AUTH_ENABLED=1` باشد فعال است؛ تسک‌ها **به ازای هر ایمیل** جدا می‌شوند. Agent برای ساخت جلسه در تقویم از توکنی استفاده می‌کند که همان هنگام ورود ذخیره شده است.

## همگام‌سازی با GitHub

اگر `git push` به خاطر commit اولیهٔ GitHub رد شد:

```bash
git fetch origin
git merge origin/main --allow-unrelated-histories
# در صورت conflict در README، حل کن سپس:
git add README.md && git commit
git push -u origin main
```

## تست

```bash
pytest
```

## مجوز

MIT
