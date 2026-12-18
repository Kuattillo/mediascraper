/* Service worker de MediaScraper: red primero, caché de reserva.
   No guarda /api ni imágenes externas (evita datos viejos). */
const CACHE = "mediascraper-v1";
const ESTATICOS = ["/static/v3.css", "/static/logo-mark.svg",
                   "/static/icon-192.png", "/static/icon-512.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(ESTATICOS)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request;
  if(req.method !== "GET") return;
  const url = new URL(req.url);
  if(url.origin !== location.origin) return;
  if(url.pathname.startsWith("/api/")) return;
  e.respondWith(
    fetch(req).then(r => {
      if(r && r.status === 200 && (url.pathname === "/" || url.pathname.startsWith("/static/"))) {
        const copia = r.clone();
        caches.open(CACHE).then(c => c.put(req, copia));
      }
      return r;
    }).catch(() => caches.match(req).then(r => r || caches.match("/")))
  );
});
