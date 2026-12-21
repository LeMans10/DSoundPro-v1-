const CACHE_NAME = "dsoundpro-shell-v40";
const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/vendor/fontawesome/css/fontawesome.min.css",
  "/static/vendor/fontawesome/css/solid.min.css",
  "/static/vendor/fontawesome/css/regular.min.css",
  "/static/vendor/fontawesome/webfonts/fa-solid-900.woff2",
  "/static/vendor/fontawesome/webfonts/fa-regular-400.woff2",
  "/static/css/styles.css",
  "/static/vendor/jsqr/jsQR.js",
  "/static/js/api.js",
  "/static/js/pitch_shifter_worklet.js",
  "/static/js/audio_engine.js",
  "/static/js/modules/helpers.js",
  "/static/js/app.js",
  "/static/icons/logo.png",
  "/static/icons/icon-192.png?v=3",
  "/static/icons/icon-512.png?v=3",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  if (event.request.method !== "GET") return;
  const url = new URL(event.request.url);
  if (url.pathname.startsWith("/api/")) return;

  // Cache-First ONLY for immutable vendor fonts/libs & icons;
  // Network-First for app JS/CSS so updates to DSoundPro.exe / APK show up immediately
  if (url.pathname.startsWith("/static/vendor/") || url.pathname.startsWith("/static/icons/")) {
    event.respondWith(
      caches.match(event.request).then((cached) => {
        if (cached) return cached;
        return fetch(event.request).then((resp) => {
          if (resp && resp.ok) {
            const copy = resp.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy)).catch(() => {});
          }
          return resp;
        });
      })
    );
    return;
  }

  // Network-First with cache fallback for SPA shell, JS, CSS & manifest
  event.respondWith(
    fetch(event.request)
      .then((resp) => {
        if (resp && resp.ok && !url.searchParams.has("token")) {
          const copy = resp.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy)).catch(() => {});
        }
        return resp;
      })
      .catch(() =>
        caches
          .match(event.request, { ignoreSearch: url.pathname === "/" })
          .then((cached) => cached || (event.request.mode === "navigate" ? caches.match("/") : undefined))
      )
  );
});
