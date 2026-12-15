import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react(), {
    name: 'planner-offline-shell',
    apply: 'build',
    generateBundle(_options, bundle) {
      const assets = Object.keys(bundle).filter(name => name.startsWith('assets/')).sort().map(name => `/${name}`);
      const version = assets.join('|');
      this.emitFile({ type: 'asset', fileName: 'offline-worker.js', source: `
const prefix = 'planner-shell-';
const version = ${JSON.stringify(version)};
const cacheName = prefix + version;
const shell = '/index.html';
const assets = ${JSON.stringify(assets)};

self.addEventListener('install', event => {
  event.waitUntil(caches.open(cacheName)
    .then(cache => cache.addAll([shell, ...assets].map(path => new Request(path, { cache: 'reload' }))))
    .then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
    .filter(key => key.startsWith(prefix) && key !== cacheName).map(key => caches.delete(key))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin ||
      /^\\/(api|docs|redoc|openapi\\.json)(\\/|$)/.test(url.pathname)) return;
  const cached = path => caches.open(cacheName).then(cache => cache.match(path, { ignoreVary: true }));
  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).then(response => {
      if (response.status < 500) return response;
      return cached(shell).then(saved => saved || response);
    }).catch(() => cached(shell).then(saved => saved || Response.error())));
  } else if (assets.includes(url.pathname)) {
    event.respondWith(cached(url.pathname).then(saved => saved || fetch(request)));
  }
});
` });
    },
  }],
  server: {
    port: 5173,
    // запросы к /api/... уходят на FastAPI (см. docs/contracts.md)
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
});
