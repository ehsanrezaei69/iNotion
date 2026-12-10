# استقرار روی `task.a1pardis.ir`

راهنمای عملیاتی سرور پروداکشن.

## معماری

```
کاربر ── HTTPS ──> آروان‌کلاد (CDN) ── HTTPS ──> nginx روی سرور ──> 127.0.0.1:8765 (کانتینر inotion)
```

- دامنه پشت آروان‌کلاد است؛ رکورد DNS در پنل آروان به IP سرور اشاره می‌کند (حالت پروکسی روشن).
- nginx فقط ترافیک رنج‌های آروان را روی ۴۴۳ قبول می‌کند و IP واقعی کاربر را از `X-Forwarded-For` آروان می‌خواند
  (`deploy/update-arvan-ips.sh` فهرست رسمی را هفتگی به‌روز می‌کند).
- کد پایتون از `/opt/inotion/src` روی کانتینر mount است؛ فرانت (web-glass) از `/opt/inotion/web-next/dist-new`.
- دیتابیس و پیوست‌ها روی ولوم `inotion_inotion-data` هستند: `/data/inotion.db` و `/data/attachments`.
- کاربران پشت VPN باید دامنه‌های `.ir` را Direct کنند؛ آروان اتصال از IP خارجی را می‌بندد.

## استقرار نسخهٔ جدید

روی سرور، با کاربری که عضو گروه `docker` است:

```bash
/opt/inotion/deploy/deploy.sh            # main
/opt/inotion/deploy/deploy.sh my-branch  # شاخهٔ دیگر
```

اسکریپت به ترتیب: اگر تغییر کامیت‌نشده روی سرور باشد متوقف می‌شود، بک‌آپ می‌گیرد، گیت را fast-forward می‌کند،
فرانت را (اگر Node باشد) می‌سازد و در `web-next/dist-new` کپی می‌کند، کانتینر را ری‌استارت و health را چک می‌کند.

**هرگز کد را مستقیم روی سرور ویرایش نکنید.** چون `src` روی کانتینر mount است، ویرایش مستقیم بدون تست و بدون
گیت روی پروداکشن اجرا می‌شود.

### فرانت

سرور Node ندارد. روی سیستم توسعه:

```bash
cd web-glass && npm ci && npm run build
scp -r dist/. inotion:/opt/inotion/web-glass/dist/
```

بعد `deploy.sh` آن را در `web-next/dist-new` کپی می‌کند. پوشه را با `rm`/`mv` عوض نکنید؛ bind mount می‌شکند.

## بک‌آپ

```bash
/opt/inotion/deploy/backup.sh
```

- کپی سازگار SQLite (با integrity_check) و آرشیو پیوست‌ها در `~/inotion-backups`، ۱۴ نسخهٔ آخر نگه داشته می‌شود.
- cron روزانهٔ کاربر `ehsan` (بدون sudo):

```
30 3 * * * /opt/inotion/deploy/backup.sh >> $HOME/inotion-backups/backup.log 2>&1
```

- بازگردانی: کانتینر را متوقف کنید، فایل `.db.gz` را باز و به جای `/data/inotion.db` در ولوم بگذارید، دوباره بالا بیاورید.
- بک‌آپ روی همان دیسک است؛ گاهی یک نسخه را بیرون از سرور هم نگه دارید.

## nginx

```bash
sudo /opt/inotion/deploy/apply-nginx.sh
```

snippetهای آروان را می‌سازد، پیکربندی را با بک‌آپ جایگزین می‌کند، `nginx -t` می‌زند و در صورت خطا برمی‌گرداند،
و cron هفتگی به‌روزرسانی IPهای آروان را نصب می‌کند.

تمدید گواهی: `sudo certbot renew --dry-run`. مسیر `/.well-known/acme-challenge/` روی ۸۰ و ۴۴۳ باز است.

## متغیرهای محیطی

نمونه: `deploy/env.task.a1pardis.ir.example`. نکته‌های مهم:

- `INOTION_SESSION_SECRET`: حداقل ۳۲ کاراکتر تصادفی؛ با مقدار ضعیف یا مقدار نمونه برنامه بالا نمی‌آید.
  ساختن: `python3 -c 'import secrets; print(secrets.token_urlsafe(48))'`
- پیامک: `INOTION_PISHGAM_TOKEN`، `INOTION_PISHGAM_OTP_ID`، `INOTION_PISHGAM_SENDER_NUMBER`.
- کد مستر OTP در پروداکشن خاموش است؛ فقط برای شماره‌های `INOTION_MASTER_OTP_PHONES` و هرگز برای مدیران.
- مخزن گیت‌هاب عمومی است: هیچ مقدار واقعی را در فایل‌های نمونه یا مستندات ننویسید.

## چک نهایی

```bash
curl -sS http://127.0.0.1:8765/api/health   # روی سرور
docker ps --format '{{.Names}} {{.Status}}' | grep inotion   # باید (healthy) باشد
```
