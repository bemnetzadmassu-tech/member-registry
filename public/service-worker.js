const CACHE_NAME = "member-registry-shell-v1";
const APP_SHELL = [
  "/",
  "/profile.html",
  "/activate.html",
  "/member-profile.html",
  "/offline.html",
  "/manifest.webmanifest",
  "/portal.css",
  "/enhancements.css",
  "/profile.js",
  "/activation.js",
  "/member-profile.js",
  "/pwa.js",
  "/css/style.css",
  "/js/app.js",
  "/assets/images/logo.jpg",
  "/assets/images/app-icon-192.png",
  "/assets/images/app-icon-512.png",
  "/assets/images/community-gathering.jpg",
  "/assets/images/hero-community.jpg",
  "/assets/images/meeting-2.jpg",
  "/assets/images/meeting-3.jpg",
  "/assets/images/memory-group.jpg",
  "/assets/images/old-memory.jpg"
];

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => cache.addAll(APP_SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(
        keys.filter(
          key => key.startsWith("member-registry-") && key !== CACHE_NAME
        ).map(key => caches.delete(key))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", event => {
  const request = event.request;
  const url = new URL(request.url);
  if (
    request.method !== "GET" ||
    url.origin !== self.location.origin ||
    url.pathname.startsWith("/api/")
  ) {
    return;
  }

  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).then(async response => {
        if (response.ok && !url.search) {
          const cachedPage = new Request(`${url.origin}${url.pathname}`);
          const cache = await caches.open(CACHE_NAME);
          await cache.put(cachedPage, response.clone());
        }
        return response;
      }).catch(async () => {
        const page = await caches.match(`${url.origin}${url.pathname}`);
        return page || caches.match("/offline.html");
      })
    );
    return;
  }

  event.respondWith(
    caches.match(request).then(cached => cached || fetch(request))
  );
});
