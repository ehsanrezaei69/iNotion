/* آینوشن Service Worker — نسخه گلس ۲ */
const CACHE_NAME = "inotion-glass-v12";
const STATIC_ASSETS = ["/manifest.json", "/static/icon-geom-192.png", "/static/icon-geom-512.png"];

self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS).catch(() => {}))
  );
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (url.pathname.startsWith("/api/")) return;
  // Hashed build assets: cache-first (immutable)
  if (url.pathname.startsWith("/static/assets/")) {
    e.respondWith(
      caches.match(e.request).then(
        (cached) =>
          cached ||
          fetch(e.request).then((resp) => {
            if (resp.ok && e.request.method === "GET") {
              const clone = resp.clone();
              caches.open(CACHE_NAME).then((c) => c.put(e.request, clone));
            }
            return resp;
          })
      )
    );
    return;
  }
  // HTML and everything else: network-first, fall back to cache
  e.respondWith(
    fetch(e.request)
      .then((resp) => {
        if (resp.ok && e.request.method === "GET") {
          const clone = resp.clone();
          caches.open(CACHE_NAME).then((c) => c.put(e.request, clone));
        }
        return resp;
      })
      .catch(() => caches.match(e.request))
  );
});
