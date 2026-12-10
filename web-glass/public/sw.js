/* آینوشن Service Worker — نسخه گلس ۲
 *
 * قواعد:
 *  - فقط GET هم‌مبدأ رهگیری می‌شود؛ /api/ و درخواست‌های بیرونی دست‌نخورده به شبکه می‌روند.
 *  - هر مسیر respondWith حتماً با یک Response واقعی تمام می‌شود (کش، یا پاسخ آفلاین ۵۰۳)،
 *    تا خطای «Failed to fetch» در کنسول و FetchEvent network error پیش نیاید.
 *  - فقط پاسخ‌های OK هم‌مبدأ (type=basic) و داخل e.waitUntil کش می‌شوند.
 */
const CACHE_NAME = "inotion-glass-v15";
const STATIC_ASSETS = ["/manifest.json", "/static/icon-geom-192.png", "/static/icon-geom-512.png"];
const HTML_TIMEOUT_MS = 5000;

const OFFLINE_HTML = `<!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>آینوشن — اتصال برقرار نیست</title>
<style>
  body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
    font-family:Vazirmatn,Tahoma,sans-serif;background:#0f172a;color:#e2e8f0;text-align:center;padding:24px;box-sizing:border-box}
  .card{max-width:420px;line-height:1.9}
  h1{font-size:20px;margin:0 0 12px}
  p{margin:0 0 16px;color:#cbd5e1;font-size:15px}
  a{display:inline-block;padding:10px 22px;border-radius:12px;background:#3b82f6;color:#fff;text-decoration:none}
</style></head>
<body><div class="card">
<h1>اتصال به سرور برقرار نیست</h1>
<p>اگر VPN روشن است، آن را خاموش کنید یا دامنهٔ a1pardis.ir را در VPN مستقیم (Direct) کنید.</p>
<a href="/">تلاش دوباره</a>
</div></body></html>`;

self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(STATIC_ASSETS))
      .catch(() => {}),
  );
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
      .catch(() => {})
      .then(() => self.clients.claim()),
  );
});

function offlineResponse(isNavigation) {
  if (isNavigation) {
    return new Response(OFFLINE_HTML, {
      status: 503,
      statusText: "Service Unavailable",
      headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" },
    });
  }
  return new Response("", {
    status: 503,
    statusText: "Service Unavailable",
    headers: { "Cache-Control": "no-store" },
  });
}

function cacheable(resp) {
  return Boolean(resp && resp.ok && resp.status === 200 && resp.type === "basic" && !resp.redirected);
}

function matchCache(request, opts) {
  return caches.match(request, opts).catch(() => undefined);
}

/**
 * fetch از شبکه + ذخیرهٔ نسخهٔ کپی در کش.
 * e.waitUntil همزمان (در همان تیک رویداد) صدا زده می‌شود تا SW تا پایان ذخیره زنده بماند.
 * کپی (clone) پیش از تحویل پاسخ به صفحه گرفته می‌شود.
 */
function fetchAndCache(e, request) {
  let done = () => {};
  try {
    e.waitUntil(new Promise((r) => { done = r; }));
  } catch {
    /* رویداد دیگر قابل تمدید نیست؛ ذخیره بدون تمدید ادامه می‌یابد */
  }
  return fetch(request).then(
    (resp) => {
      if (cacheable(resp)) {
        const copy = resp.clone();
        caches
          .open(CACHE_NAME)
          .then((c) => c.put(request, copy))
          .catch(() => {})
          .then(done);
      } else {
        done();
      }
      return resp;
    },
    (err) => {
      done();
      throw err;
    },
  );
}

/* دارایی‌های هش‌دار بیلد: cache-first (تغییرناپذیر) */
function cacheFirst(e) {
  const request = e.request;
  return matchCache(request).then(
    (cached) => cached || fetchAndCache(e, request).catch(() => offlineResponse(false)),
  );
}

/*
 * HTML و بقیه: network-first.
 * اگر شبکه تا HTML_TIMEOUT_MS جواب نداد و نسخهٔ کش‌شده هست، همان را بده؛
 * اگر کش خالی است منتظر شبکه بمان. خطای شبکه → کش → پاسخ آفلاین.
 */
function networkFirst(e, isNavigation) {
  const request = e.request;
  const fromCache = () =>
    matchCache(request, isNavigation ? { ignoreSearch: true } : undefined).then((cached) => {
      if (cached || !isNavigation) return cached;
      /* هر مسیر SPA (/b/1، /view/x) همان index است */
      return matchCache("/");
    });
  const network = fetchAndCache(e, request);
  return new Promise((resolve) => {
    let settled = false;
    const finish = (resp) => {
      if (settled) return;
      settled = true;
      resolve(resp);
    };
    const timer = setTimeout(() => {
      fromCache().then((cached) => {
        if (cached) finish(cached);
      });
    }, HTML_TIMEOUT_MS);
    network.then(
      (resp) => {
        clearTimeout(timer);
        finish(resp);
      },
      () => {
        clearTimeout(timer);
        fromCache().then((cached) => finish(cached || offlineResponse(isNavigation)));
      },
    );
  });
}

self.addEventListener("fetch", (e) => {
  const request = e.request;
  if (request.method !== "GET") return;
  let url;
  try {
    url = new URL(request.url);
  } catch {
    return;
  }
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return;
  if (url.pathname === "/sw.js") return;
  /* نسخهٔ قدیمی و مینیمال حوزهٔ جدا دارند */
  if (url.pathname.startsWith("/old") || url.pathname.startsWith("/new2")) return;
  /* درخواست‌های Range (ویدیو/صوت) را به مرورگر بسپار */
  if (request.headers.has("range")) return;

  const isNavigation = request.mode === "navigate";
  if (url.pathname.startsWith("/static/assets/")) {
    e.respondWith(cacheFirst(e));
    return;
  }
  e.respondWith(networkFirst(e, isNavigation));
});
