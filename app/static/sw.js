// Minimaler Service Worker, damit die App installierbar ist (PWA).
// Es wird bewusst nichts gecacht: Transkripte bleiben ausschliesslich auf dem Server.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => {});
