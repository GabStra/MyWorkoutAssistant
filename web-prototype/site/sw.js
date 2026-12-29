const CACHE = 'prototype-v29';
const FILES = ['./', 'index.html', 'app.js', 'data.js', 'live.js', 'motion.js', 'sensors.html', 'sensors.js', 'style.css', 'icon.png',
  'kotlin/web-prototype.mjs', 'kotlin/kotlin-kotlin-stdlib.mjs', 'kotlin/kotlin_org_jetbrains_kotlin_kotlin_dom_api_compat.mjs'];

self.addEventListener('install', event => event.waitUntil(caches.open(CACHE)
  .then(cache => cache.addAll(FILES.map(file => new Request(file, { cache: 'reload' }))))
  .then(() => self.skipWaiting())));

// Delete older versions: caches.match searches every cache, oldest first.
self.addEventListener('activate', event => event.waitUntil(caches.keys()
  .then(keys => Promise.all(keys.filter(key => key !== CACHE).map(key => caches.delete(key))))
  .then(() => self.clients.claim())));

// Network first so a rebuild shows up straight away; the cache covers being offline.
self.addEventListener('fetch', event => {
  if (event.request.method !== 'GET') return;
  // no-cache: ask the server every time, or the browser may serve an old file without checking.
  event.respondWith(fetch(event.request, { cache: 'no-cache' })
    .then(response => {
      if (response.ok) {
        const copy = response.clone();
        caches.open(CACHE).then(cache => cache.put(event.request, copy));
      }
      return response;
    })
    .catch(() => caches.match(event.request)));
});
