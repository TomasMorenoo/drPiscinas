const CACHE_STATIC = 'drp-static-v11';
const CACHE_PAGES  = 'drp-pages-v11';
const CACHE_FOTOS  = 'drp-fotos';
const FOTOS_MS  = 30 * 864e5;
const FOTOS_MAX = 300;

// Las fotos de visitas duran lo mismo que en el servidor: 30 días desde que se subieron
const fotoVigente = r => Date.now() - Date.parse(r.headers.get('Last-Modified')) < FOTOS_MS;

async function limpiarFotos() {
  const c = await caches.open(CACHE_FOTOS);
  const quedan = [];
  for (const k of await c.keys()) {
    const r = await c.match(k);
    if (r && fotoVigente(r)) quedan.push(k); else await c.delete(k);
  }
  await Promise.all(quedan.slice(0, -FOTOS_MAX).map(k => c.delete(k)));
}

async function verFoto(e) {
  const c = await caches.open(CACHE_FOTOS);
  const guardada = await c.match(e.request);
  if (guardada && fotoVigente(guardada)) return guardada;
  const r = await fetch(e.request);
  if (r.status === 200 && fotoVigente(r)) {
    const clone = r.clone();
    e.waitUntil(c.put(e.request, clone).catch(() => {}));
  }
  return r;
}

const STATIC_ASSETS = [
  '/static/offline-visits.js',
  '/static/recorrido-cola.js',
  '/static/arrastre.js',
  '/static/DRPiscinas2.png',
  '/static/manifest.json',
  '/static/drpiscina-192.png',
  '/static/drpiscina-512.png',
  '/static/drpiscina-local-192.png',
  '/static/drpiscina-local-512.png',
  'https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css',
  'https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.0/font/bootstrap-icons.css',
  'https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/js/bootstrap.bundle.min.js',
];

// ── Install ───────────────────────────────────────────────────────────────────
self.addEventListener('install', e => {
  e.waitUntil((async () => {
    const staticCache = await caches.open(CACHE_STATIC);
    await staticCache.addAll(STATIC_ASSETS).catch(() => {});
    self.skipWaiting();
  })());
});

// ── Activate ──────────────────────────────────────────────────────────────────
self.addEventListener('activate', e => {
  const keep = [CACHE_STATIC, CACHE_PAGES, CACHE_FOTOS];
  e.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => !keep.includes(k)).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

// Guarda pantallas para usarlas sin señal, de a una y cediendo el paso a lo que el usuario abre
let navegando = 0;
let precarga = null;
const esperar = ms => new Promise(ok => setTimeout(ok, ms));

async function precargar(urls) {
  const c = await caches.open(CACHE_PAGES);
  for (const url of urls) {
    for (let i = 0; navegando > 0 && i < 50; i++) await esperar(200);
    try {
      const r = await fetch(url, { credentials: 'include' });
      if (r.ok) await c.put(url, r);
    } catch (_) {}
    await esperar(300);
  }
}

// ── Fetch ─────────────────────────────────────────────────────────────────────
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);

  // Script de lógica offline → network-first con fallback a cache (permite actualizar lógica sin desinstalar PWA)
  if (/\/(offline-visits|recorrido-cola)\.js$/.test(url.pathname)) {
    e.respondWith(
      fetch(e.request)
        .then(r => {
          if (r.ok) {
            const clone = r.clone();
            caches.open(CACHE_STATIC).then(c => c.put(e.request, clone));
          }
          return r;
        })
        .catch(() => caches.match(e.request, { ignoreSearch: true }))
    );
    return;
  }

  // Videos: directo a la red, para no llenar el celular ni romper la reproducción por partes
  if (/^\/static\/uploads\/.*\.(mp4|mov|webm|avi|mkv)$/i.test(url.pathname)) return;

  if (url.pathname.startsWith('/static/uploads/visits/')) {
    e.respondWith(verFoto(e));
    return;
  }

  if (url.pathname === '/fotos/descargar') return;

  if (e.request.mode === 'navigate') e.waitUntil(limpiarFotos().catch(() => {}));

  // CDN y assets estáticos → cache-first
  if (url.hostname.includes('jsdelivr') || url.pathname.startsWith('/static/')) {
    e.respondWith(
      caches.match(e.request).then(cached => cached || fetch(e.request).then(r => {
        if (r.ok) { const clone = r.clone(); caches.open(CACHE_STATIC).then(c => c.put(e.request, clone)); }
        return r;
      }))
    );
    return;
  }

  // Íconos de Bootstrap (font CDN) → cache-first
  if (url.hostname.includes('bootstrapcdn') || url.pathname.includes('/font/')) {
    e.respondWith(
      caches.match(e.request).then(cached => cached || fetch(e.request).then(r => {
        if (r.ok) { const clone = r.clone(); caches.open(CACHE_STATIC).then(c => c.put(e.request, clone)); }
        return r;
      }))
    );
    return;
  }

  // Páginas HTML → network-first, guardar en cache, fallback inteligente a cache
  if (e.request.mode === 'navigate' || e.request.headers.get('Accept')?.includes('text/html')) {
    const abre = e.request.mode === 'navigate';
    if (abre) navegando++;
    e.respondWith(
      fetch(e.request, { credentials: 'include' }).finally(() => { if (abre) navegando--; }).then(r => {
        if (r.ok) {
          const clone = r.clone();
          caches.open(CACHE_PAGES).then(c => c.put(e.request, clone));
        }
        return r;
      }).catch(async () => {
        const pagesCache = await caches.open(CACHE_PAGES);

        // 1. Match exacto
        let cached = await pagesCache.match(e.request, { ignoreSearch: true });
        if (cached) return cached;

        // 2. Probar con o sin barra final (/visits <-> /visits/)
        const reqUrl = new URL(e.request.url);
        const altPath = reqUrl.pathname.endsWith('/')
          ? reqUrl.pathname.slice(0, -1)
          : (reqUrl.pathname + '/');
        cached = await pagesCache.match(altPath, { ignoreSearch: true });
        if (cached) return cached;

        // 3. Fallback inteligente según la sub-ruta de visitas
        if (reqUrl.pathname.includes('/create')) {
          cached = await pagesCache.match('/visits/create', { ignoreSearch: true });
          if (cached) return cached;
        } else if (reqUrl.pathname.startsWith('/visits')) {
          cached = await pagesCache.match('/visits/', { ignoreSearch: true });
          if (cached) return cached;
          cached = await pagesCache.match('/visits', { ignoreSearch: true });
          if (cached) return cached;
          cached = await pagesCache.match('/visits/create', { ignoreSearch: true });
          if (cached) return cached;
        }

        // 4. Fallback final a home o cualquier cosa en cache
        return (await pagesCache.match('/', { ignoreSearch: true })) || (await caches.match(e.request));
      })
    );
    return;
  }
});

// ── Message handler ───────────────────────────────────────────────────────────
self.addEventListener('message', e => {
  if (!e.data) return;

  if (e.data.type === 'CACHE_PAGE') {
    caches.open(CACHE_PAGES).then(c =>
      fetch(e.data.url, { credentials: 'include' })
        .then(r => { if (r.ok) c.put(e.data.url, r); })
        .catch(() => {})
    );
  }

  if (e.data.type === 'CACHE_ALL') {
    precarga = precarga || precargar(e.data.urls).finally(() => { precarga = null; });
    e.waitUntil(precarga);
  }
});

// ── Push notifications ────────────────────────────────────────────────────────
self.addEventListener('push', e => {
  let data = { title: 'Dr. Piscinas', body: 'Nueva novedad' };
  try { data = e.data.json(); } catch (_) {}
  e.waitUntil(
    self.registration.showNotification(data.title, {
      body: data.body,
      icon: '/static/icons/icon-192.png',
      badge: '/static/icons/icon-192.png',
      ...(data.tag ? { tag: data.tag } : {}),
    })
  );
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  e.waitUntil(clients.openWindow('/'));
});
