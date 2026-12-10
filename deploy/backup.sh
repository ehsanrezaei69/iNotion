#!/usr/bin/env bash
# بک‌آپ دیتابیس SQLite و فایل‌های پیوست آینوشن از داخل کانتینر.
#
# اجرا روی سرور (کاربری که به docker دسترسی دارد):
#   /opt/inotion/deploy/backup.sh
# cron روزانه (ساعت ۳:۳۰ بامداد تهران):
#   30 3 * * * /opt/inotion/deploy/backup.sh >> /var/log/inotion-backup.log 2>&1
#
# متغیرها:
#   INOTION_DIR          مسیر پروژه (پیش‌فرض /opt/inotion)
#   INOTION_BACKUP_DIR   مقصد بک‌آپ‌ها (پیش‌فرض ~/inotion-backups)
#   INOTION_BACKUP_KEEP  تعداد نسخه‌هایی که نگه داشته می‌شود (پیش‌فرض ۱۴)
#   INOTION_BACKUP_TAG   برچسب اختیاری در نام فایل (مثلاً pre-deploy)
set -euo pipefail

INOTION_DIR="${INOTION_DIR:-/opt/inotion}"
BACKUP_DIR="${INOTION_BACKUP_DIR:-$HOME/inotion-backups}"
KEEP="${INOTION_BACKUP_KEEP:-14}"
TAG="${INOTION_BACKUP_TAG:-}"
DB_IN_CONTAINER="/data/inotion.db"

cd "$INOTION_DIR"
cid="$(docker compose ps -q inotion)"
if [ -z "$cid" ]; then
  echo "container 'inotion' is not running" >&2
  exit 1
fi

ts="$(date +%Y%m%d-%H%M%S)"
name="inotion-${ts}${TAG:+-$TAG}"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

# ۱) کپی سازگار دیتابیس با API بک‌آپ SQLite (حتی وقتی برنامه در حال نوشتن است)
docker exec -i "$cid" python - "$DB_IN_CONTAINER" "/data/.${name}.db" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
dst.close(); src.close()
if ok != "ok":
    sys.exit(f"integrity_check failed: {ok}")
PY
docker cp "$cid:/data/.${name}.db" "$BACKUP_DIR/${name}.db"
docker exec "$cid" rm -f "/data/.${name}.db"
gzip -9 "$BACKUP_DIR/${name}.db"

# ۲) فایل‌های پیوست (مسیر جدید روی ولوم و مسیر قدیمی داخل کانتینر)
for dir in /data/attachments /root/.local/share/iNotion/attachments; do
  if docker exec "$cid" test -d "$dir"; then
    label="$(echo "$dir" | tr '/' '_' | sed 's/^_//')"
    docker exec "$cid" tar -C "$(dirname "$dir")" -czf - "$(basename "$dir")" \
      > "$BACKUP_DIR/${name}-${label}.tgz"
  fi
done

chmod 600 "$BACKUP_DIR"/"${name}"* 2>/dev/null || true

# ۳) پاک کردن نسخه‌های قدیمی (فقط بک‌آپ‌های روزانهٔ بدون برچسب شمرده می‌شوند)
if [ -z "$TAG" ]; then
  ls -1t "$BACKUP_DIR"/inotion-????????-??????.db.gz 2>/dev/null | tail -n +"$((KEEP + 1))" | while read -r old; do
    base="${old%.db.gz}"
    rm -f "$old" "$base"-*.tgz
  done
fi

echo "$(date -Is) backup ok: $BACKUP_DIR/${name}.db.gz"
