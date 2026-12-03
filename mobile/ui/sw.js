// Keeps the page's own files so the app opens instantly and can be installed.
// It never touches /api/: replies and notes always come live from the PC.
const CACHE = "jarvis-shell-v1";
const FILES = ["/", "app.css", "app.js", "recorder-worklet.js", "manifest.webmanifest",
               "icon-192.png"];

self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(FILES)));
  self.skipWaiting();
});

self.addEventListener("activate", event => {
  event.waitUntil(caches.keys().then(names =>
    Promise.all(names.filter(n => n !== CACHE).map(n => caches.delete(n)))));
  self.clients.claim();
});

self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin ||
      url.pathname.startsWith("/api/")) return;
  // Network first (so updates arrive), the saved copy when the PC can't be reached.
  event.respondWith(fetch(event.request).then(response => {
    const copy = response.clone();
    if (response.ok) caches.open(CACHE).then(cache => cache.put(event.request, copy));
    return response;
  }).catch(() => caches.match(event.request)));
});
