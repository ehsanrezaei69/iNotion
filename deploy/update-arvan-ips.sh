#!/usr/bin/env bash
# فهرست IPهای آروان‌کلاد را می‌گیرد و دو فایل برای nginx می‌سازد:
#   /etc/nginx/snippets/arvan-realip.conf  ← IP واقعی کاربر از X-Forwarded-For (فقط وقتی درخواست از آروان آمده)
#   /etc/nginx/snippets/arvan-allow.conf   ← فقط ترافیک آروان (و localhost) به ۴۴۳ برسد
#
# اجرا با sudo روی سرور؛ cron هفتگی:
#   15 4 * * 1 /opt/inotion/deploy/update-arvan-ips.sh >> /var/log/inotion-arvan-ips.log 2>&1
set -euo pipefail

URL="${ARVAN_IPS_URL:-https://www.arvancloud.ir/en/ips.txt}"
DIR=/etc/nginx/snippets
REAL="$DIR/arvan-realip.conf"
ALLOW="$DIR/arvan-allow.conf"

tmp="$(mktemp)"
trap 'rm -f "$tmp" "$tmp.clean"' EXIT

curl -fsS -m 30 "$URL" -o "$tmp"
tr -d '\r' < "$tmp" | grep -E '^[0-9a-fA-F:.]+/[0-9]{1,3}$' | sort -u > "$tmp.clean" || true
n="$(wc -l < "$tmp.clean" | tr -d ' ')"
if [ "$n" -lt 5 ]; then
  echo "$(date -Is) refusing to update: only $n ranges parsed from $URL" >&2
  exit 1
fi

mkdir -p "$DIR"
[ -f "$REAL" ] && cp "$REAL" "$REAL.bak"
[ -f "$ALLOW" ] && cp "$ALLOW" "$ALLOW.bak"

{
  echo "# generated $(date -Is) from $URL ($n ranges) — do not edit by hand"
  while read -r cidr; do echo "set_real_ip_from $cidr;"; done < "$tmp.clean"
  echo "real_ip_header X-Forwarded-For;"
  echo "real_ip_recursive on;"
} > "$REAL"

{
  echo "# generated $(date -Is) from $URL ($n ranges) — do not edit by hand"
  while read -r cidr; do echo "allow $cidr;"; done < "$tmp.clean"
  echo "allow 127.0.0.1;"
  echo "allow ::1;"
  echo "deny all;"
} > "$ALLOW"

if nginx -t 2>/dev/null; then
  systemctl reload nginx
  echo "$(date -Is) arvan ranges updated: $n"
else
  echo "$(date -Is) nginx -t failed; restoring previous files" >&2
  [ -f "$REAL.bak" ] && mv "$REAL.bak" "$REAL"
  [ -f "$ALLOW.bak" ] && mv "$ALLOW.bak" "$ALLOW"
  nginx -t
  exit 1
fi
