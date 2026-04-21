# استقرار روی `task.a1pardis.ir` (سرور `94.101.178.211`)

راهنمای عملیاتی؛ SSH و DNS را خودت یا تیم سرور انجام بده.

## ۱) DNS

در پنل دامنهٔ `a1pardis.ir` رکورد **A** برای ساب‌دامین `task`:

| نام (Host) | نوع | مقدار            |
|------------|-----|------------------|
| `task`     | A   | `94.101.178.211` |

تا propagation کامل شود چند دقیقه تا چند ساعت ممکن است طول بکشد. با `dig task.a1pardis.ir +short` یا `nslookup task.a1pardis.ir` چک کن.

## ۲) فایروال سرور

پورت‌های **۸۰** و **۴۴۳** روی `94.101.178.211` باز باشند (ufw / ابر امنیت / پنل هاست).

## ۳) احراز هویت (الان: پیامک OTP پیشگام)

در `.env` روی سرور:

- `INOTION_AUTH_ENABLED=1`
- `INOTION_AUTH_METHOD=sms`
- `INOTION_PISHGAM_OTP_URL` و `INOTION_PISHGAM_TOKEN` مطابق Swagger پنل پیشگام
- `INOTION_PUBLIC_BASE_URL=https://task.a1pardis.ir`
- `INOTION_SESSION_SECRET` طولانی و تصادفی
- `INOTION_COOKIE_SECURE=1`

**Google OAuth** فقط اگر `INOTION_AUTH_METHOD=google` بگذاری لازم است؛ در آن صورت در Google Cloud برای Web client آدرس  
`https://task.a1pardis.ir/api/auth/callback` را ثبت کن و `INOTION_GOOGLE_CLIENT_SECRET` را به مسیر `client_secret.json` روی سرور بده.

## ۴) سرور (Ubuntu نمونه)

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-plugin nginx certbot python3-certbot-nginx git
sudo systemctl enable docker nginx
```

کد پروژه:

```bash
sudo mkdir -p /opt/inotion
sudo chown $USER:$USER /opt/inotion
cd /opt/inotion
git clone https://github.com/ehsanrezaei69/iNotion.git .
cp deploy/env.task.a1pardis.ir.example .env
nano .env   # پر کردن: SESSION_SECRET، Pishgam، OPENAI، در صورت نیاز ALLOWED_PHONES
chmod 600 .env

docker compose build
docker compose up -d
```

برنامه روی **۱۲۷.۰.۰.۱:۸۷۶۵** بالا می‌آید؛ Nginx روی ۸۰/۴۴۳ به آن پروکسی می‌کند.

## ۵) Nginx

```bash
sudo mkdir -p /var/www/certbot
sudo cp deploy/nginx-task.a1pardis.ir.conf /etc/nginx/sites-available/task.a1pardis.ir
sudo ln -sf /etc/nginx/sites-available/task.a1pardis.ir /etc/nginx/sites-enabled/
```

**اولین بار:** اگر هنوز SSL نداری، موقتاً برای گرفتن گواهی می‌توان فقط روی پورت ۸۰ با `certbot standalone` یا **webroot** پیش رفت. نمونهٔ webroot (بعد از اینکه بلاک ۸۰ در nginx برای `/.well-known/acme-challenge/` فعال است):

```bash
sudo certbot certonly --webroot -w /var/www/certbot -d task.a1pardis.ir
```

اگر خطای nginx به‌خاطر نبودن فایل‌های SSL است، تا قبل از cert موقتاً بلاک `443` را در فایل nginx کامنت کن و فقط `listen 80` با `proxy_pass` به اپ بگذار؛ بعد از صدور گواهی، فایل کامل را فعال کن:

```bash
sudo nginx -t && sudo systemctl reload nginx
```

## ۶) چک نهایی

```bash
curl -sS https://task.a1pardis.ir/api/health
# انتظار: {"status":"ok"}
```

مرورگر: `https://task.a1pardis.ir` — ورود OTP، بردها، Agent.

## ۷) Git: یک‌بار توکن، بدون پرسش هر `pull`

برای HTTPS به GitHub، بعد از **یک‌بار** وارد کردن نام کاربری و **Personal Access Token** (به‌جای رمز)، گیت آن را ذخیره می‌کند:

```bash
git config --global credential.helper store
cd /opt/inotion && git pull
```

فایل `~/.git-credentials` ساخته می‌شود؛ دسترسی آن را محدود کن (`chmod 600 ~/.git-credentials`).

اگر پیام **dubious ownership** دیدی:

```bash
git config --global --add safe.directory /opt/inotion
```

**جایگزین امن‌تر:** کلید SSH روی سرور + Deploy key فقط‌خواندنی در ریپوی GitHub.

## ۸) Docker: بیلد سریع‌تر

- Dockerfile با **`# syntax=docker/dockerfile:1`** و **`--mount=type=cache,target=/root/.cache/pip`** کش pip را بین بیلدها نگه می‌دارد؛ لایهٔ نصب تا وقتی `pyproject.toml` یا `src/` عوض نشود از نو اجرا نمی‌شود.
- برای توسعهٔ روزمره **`--no-cache` نزن**؛ فقط:

```bash
cd /opt/inotion
git pull
docker compose build && docker compose up -d
```

فقط وقتی مشکل عجیب داری یا می‌خواهی همه‌چیز از صفر باشد: `docker compose build --no-cache`.

دیتابیس داخل ولوم Docker (`inotion-data`) است؛ با `docker volume inspect inotion_inotion-data` مسیر واقعی روی دیسک را ببین برای بک‌آپ.
