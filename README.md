# iNotion

ابزار **لوکال** برای مدیریت تسک با **تگ**، **فیلتر**، **خروجی JSON/CSV** و اتصال اختیاری به **Google Calendar**. رابط خط فرمان با **Rich** طراحی شده تا خوانا و تمیز باشد.

## نصب (توسعه)

```bash
cd iNotion
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
inotion --help
```

## شروع سریع

```bash
inotion init
inotion add "جمع‌آوری نیازمندی‌ها" -t کار -t فاز1 --due "2026-04-22 10:00"
inotion list
inotion list -t کار --status todo
inotion export ./tasks.json -f json
```

## مسیر داده‌ها

```bash
inotion paths
```

پایگاه SQLite معمولاً زیر پوشهٔ دادهٔ کاربر سیستم‌عامل است؛ می‌توانی با `INOTION_DB` مسیر را عوض کنی.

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

## پوش به GitHub

اگر ریپوی خالی `iNotion` را ساختی:

```bash
git remote add origin https://github.com/ehsanrezaei69/iNotion.git
git push -u origin main
```

## تست

```bash
pytest
```

## مجوز

MIT
