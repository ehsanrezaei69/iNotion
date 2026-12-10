#!/usr/bin/env bash
# استقرار آینوشن روی سرور: بک‌آپ ← گیت ← فرانت ← ری‌استارت ← health.
#
# اجرا روی سرور (کاربر عضو گروه docker):
#   /opt/inotion/deploy/deploy.sh            # شاخهٔ main از origin
#   /opt/inotion/deploy/deploy.sh my-branch
#
# فرانت (web-glass) روی سرور Node ندارد: اگر npm نبود، پوشهٔ web-glass/dist
# باید از قبل (مثلاً با scp از سیستم توسعه) روی سرور باشد.
set -euo pipefail

BRANCH="${1:-main}"
cd /opt/inotion

# کد روی کانتینر mount است؛ تغییر کامیت‌نشده یعنی کدی که در گیت نیست روی پروداکشن اجرا می‌شود.
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "تغییر کامیت‌نشده روی سرور هست؛ اول کامیت/push کنید:" >&2
  git status --short >&2
  exit 1
fi

INOTION_BACKUP_TAG=pre-deploy ./deploy/backup.sh

git fetch origin "$BRANCH"
git checkout "$BRANCH"
git merge --ff-only "origin/$BRANCH"

if command -v npm >/dev/null 2>&1; then
  (cd web-glass && npm ci --no-audit --no-fund && npm run build)
fi
if [ -f web-glass/dist/index.html ]; then
  mkdir -p web-next/dist-new
  # داخل همان پوشه کپی می‌شود (bind mount با rm/mv پوشه می‌شکند)؛ assetهای قدیمی برای تب‌های باز می‌مانند.
  cp -a web-glass/dist/. web-next/dist-new/
fi

docker compose up -d
docker compose restart inotion

for i in $(seq 1 30); do
  if curl -fsS -m 3 http://127.0.0.1:8765/api/health >/dev/null 2>&1; then
    echo "deploy ok: $(git log --oneline -1)"
    exit 0
  fi
  sleep 2
done
echo "health check ناموفق؛ لاگ:" >&2
docker compose logs --tail 80 inotion >&2
exit 1
