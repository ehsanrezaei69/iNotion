#!/usr/bin/env bash
# نصب تنظیمات nginx آینوشن با امکان برگشت خودکار.
# اجرا: sudo /opt/inotion/deploy/apply-nginx.sh
set -euo pipefail

SRC="/opt/inotion/deploy/nginx-task.a1pardis.ir.conf"
DST="/etc/nginx/sites-available/task.a1pardis.ir"
BAK="$DST.bak-$(date +%Y%m%d-%H%M%S)"

if [ "$(id -u)" -ne 0 ]; then
  echo "با sudo اجرا کنید" >&2
  exit 1
fi

# ۱) فهرست IPهای آروان → snippetها
/opt/inotion/deploy/update-arvan-ips.sh || {
  echo "ساختن snippetهای آروان ناموفق بود؛ چیزی تغییر نکرد" >&2
  exit 1
}

# ۲) کپی پیکربندی با بک‌آپ
mkdir -p /var/www/certbot
cp "$DST" "$BAK"
cp "$SRC" "$DST"

if nginx -t; then
  systemctl reload nginx
  echo "nginx به‌روز شد (بک‌آپ: $BAK)"
else
  echo "nginx -t ناموفق؛ پیکربندی قبلی برگردانده شد" >&2
  cp "$BAK" "$DST"
  nginx -t && systemctl reload nginx
  exit 1
fi

# ۳) به‌روزرسانی هفتگی IPهای آروان
cat > /etc/cron.d/inotion-arvan-ips <<'CRON'
# به‌روزرسانی هفتگی فهرست IPهای آروان برای nginx آینوشن
15 4 * * 1 root /opt/inotion/deploy/update-arvan-ips.sh >> /var/log/inotion-arvan-ips.log 2>&1
CRON
chmod 644 /etc/cron.d/inotion-arvan-ips
echo "cron هفتگی آروان نصب شد"
