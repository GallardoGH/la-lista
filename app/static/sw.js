// SW: shell network-first (siempre fresco al haber red), cache como respaldo offline.
// Evita que cambios de app.js/index.html tarden dos aperturas en verse.
const SHELL = ['.', 'app.js', 'manifest.webmanifest'];
const CACHE = 'la-lista-v39';
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)));
  self.skipWaiting();
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (u.pathname.includes('/api/') || u.pathname.includes('/posters/')) return; // datos y posters: siempre red
  if (SHELL.includes(u.pathname.replace(/\/[^/]*$/, '/')) || u.pathname.endsWith('/index.html') || u.pathname.endsWith('/app.js') || u.pathname.endsWith('manifest.webmanifest')) {
    e.respondWith(
      fetch(e.request).then(r => {
        const cp = r.clone();
        caches.open(CACHE).then(c => c.put(e.request, cp));
        return r;
      }).catch(() => caches.match(e.request))
    );
    return;
  }
  e.respondWith(caches.match(e.request).then(r => r || fetch(e.request).then(resp => {
    const cp = resp.clone();
    caches.open(CACHE).then(c => c.put(e.request, cp));
    return resp;
  })));
});
