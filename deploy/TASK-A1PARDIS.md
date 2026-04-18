# استقرار روی `task.a1pardis.ir` (سرور `188.121.101.18`)

این فایل راهنمای عملیاتی است؛ اتصال SSH و DNS را باید خودت (یا تیم سرور) انجام دهید.

## ۱) DNS

در پنل دامنهٔ `a1pardis.ir` یک رکورد **A** بساز:

| نام (Host) | نوع | مقدار           |
|------------|-----|-----------------|
| `task`     | A   | `188.121.101.18` |

تا propagation کامل شود چند دقیقه تا چند ساعت ممکن است طول بکشد.

## ۲) Google Cloud — OAuth برای وب + Calendar

1. پروژه در [Google Cloud Console](https://console.cloud.google.com/).
2. **APIs & Services → Library** → فعال کردن **Google Calendar API**.
3. **Credentials → Create credentials → OAuth client ID** → نوع **Web application**.
4. **Authorized redirect URIs** دقیقاً:

   `https://task.a1pardis.ir/api/auth/callback`

5. JSON را دانلود کن و روی سرور مثلاً در `/data/client_secret.json` بگذار (با دسترسی محدود به کاربر سرویس).

**نکته:** برای CLI روی لپ‌تاپ اگر هنوز از نوع **Desktop** استفاده می‌کنی، می‌توانی دو OAuth Client جدا داشته باشی (یکی Web برای سرور، یکی Desktop برای لوکال).

## ۳) سرور (Ubuntu نمونه)

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-plugin nginx certbot python3-certbot-nginx git
sudo systemctl enable docker nginx
```

کد:

```bash
sudo mkdir -p /opt/inotion /data
sudo chown $USER:$USER /opt/inotion /data
cd /opt/inotion
git clone https://github.com/ehsanrezaei69/iNotion.git .
cp deploy/env.task.a1pardis.ir.example .env
nano .env   # پر کردن کلیدها و ایمیل‌های مجاز
cp /path/to/client_secret.json /data/client_secret.json
chmod 600 /data/client_secret.json .env

docker compose build
docker compose up -d
```

فایل Nginx:

```bash
sudo cp deploy/nginx-task.a1pardis.ir.conf /etc/nginx/sites-available/task.a1pardis.ir
sudo ln -sf /etc/nginx/sites-available/task.a1pardis.ir /etc/nginx/sites-enabled/
sudo nginx -t
```

قبل از SSL، برای تست موقت می‌توانی در بلاک `443` خطوط certificate را کامنت کنی و فقط `listen 80` را با `proxy_pass` باز کنی — برای production حتماً **HTTPS** بگیر:

```bash
sudo certbot certonly --webroot -w /var/www/certbot -d task.a1pardis.ir
sudo mkdir -p /var/www/certbot
```

بعد از صدور گواهی، مسیر `ssl_certificate` در فایل nginx را چک کن و:

```bash
sudo systemctl reload nginx
```

## ۴) متغیرهای مهم

| متغیر | توضیح |
|--------|--------|
| `INOTION_AUTH_ENABLED=1` | ورود اجباری با Google |
| `INOTION_SESSION_SECRET` | رمز امضای کوکی جلسه (طولانی و تصادفی) |
| `INOTION_COOKIE_SECURE=1` | کوکی فقط روی HTTPS |
| `INOTION_PUBLIC_BASE_URL` | `https://task.a1pardis.ir` |
| `INOTION_GOOGLE_REDIRECT_URI` | همان callback ثبت‌شده در Google |
| `INOTION_AUTH_ALLOWED_EMAILS` | لیست ایمیل مجاز با ویرگول |
| `OPENAI_API_KEY` | برای Agent روی سرور |

## ۵) Calendar و یادآوری

با ورود اولیه با Google، **توکن Calendar** همراه لاگین ذخیره می‌شود. Agent می‌تواند `create_calendar_event` با `reminder_minutes_before` (مثلاً `[60]` برای یک ساعت قبل) بسازد؛ در تقویم Google هم **popup** هم **email** برای همان دقیقه‌ها تنظیم می‌شود.

## ۶) به‌روزرسانی

```bash
cd /opt/inotion
git pull
docker compose build --no-cache && docker compose up -d
```
