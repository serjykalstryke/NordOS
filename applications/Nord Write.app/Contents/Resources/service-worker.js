/* Only the application shell is cached. Account and document APIs always use the network. */
const SHELL = 'nord-write-shell-v1';
const ASSETS = ['/', '/style.css', '/app.js', '/icon.svg'];
self.addEventListener('install', event => event.waitUntil(caches.open(SHELL).then(cache => cache.addAll(ASSETS))));
self.addEventListener('activate', event => event.waitUntil(Promise.all([
  caches.keys().then(keys => Promise.all(keys.filter(key => key.startsWith('nord-write-shell-') && key !== SHELL).map(key => caches.delete(key)))),
  self.clients.claim()
])));
self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin || event.request.method !== 'GET' || url.pathname.startsWith('/api/')) return;
  if (!ASSETS.includes(url.pathname) && event.request.mode !== 'navigate') return;
  event.respondWith(fetch(event.request).then(response => {
    if (response.ok && ASSETS.includes(url.pathname)) {
      const copy = response.clone();
      event.waitUntil(caches.open(SHELL).then(cache => cache.put(event.request, copy)));
    }
    return response;
  }).catch(() => caches.match(event.request).then(cached => cached || (event.request.mode === 'navigate' ? caches.match('/') : Response.error()))));
});
