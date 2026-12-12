import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import { VitePWA } from 'vite-plugin-pwa'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    // Makes the app installable and usable offline. At build time this
    // generates a service worker (sw.js, using Google's Workbox) plus the web
    // app manifest. The service worker sits between the page and the network:
    // it keeps a copy of every file of the app (HTML, JS, CSS, icons), so the
    // app opens with no connection. Trip data is NOT cached here; that's the
    // job of src/store (IndexedDB + sync queue).
    // Browsers only run service workers on HTTPS or localhost.
    VitePWA({
      // 'prompt': a new version is downloaded in the background, then the
      // user is asked before switching (UpdateBanner in components/common.jsx).
      registerType: 'prompt',
      includeAssets: ['favicon.svg', 'apple-touch-icon.png'],
      manifest: {
        name: 'Ashito',
        short_name: 'Ashito',
        description: 'Plan trips day by day, online or offline.',
        theme_color: '#0f6e6a',
        background_color: '#f6f5f1',
        display: 'standalone', // no browser bars once installed
        start_url: '/',
        icons: [
          { src: 'pwa-192.png', sizes: '192x192', type: 'image/png' },
          { src: 'pwa-512.png', sizes: '512x512', type: 'image/png' },
          // Android crops icons to its own shape; this one has safe padding.
          { src: 'pwa-maskable-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
        ],
      },
      workbox: {
        // No "always the saved index.html" for pages (the plugin's default):
        // pages go to the server first, see the first runtimeCaching rule.
        navigateFallback: null,
        // Nor for "/": Workbox would answer it with the stored index.html
        // (its "directory index"), before the rule above ever sees it.
        directoryIndex: null,
        // MapLibre is ~1 MB; the default precache limit is 2 MB per file.
        maximumFileSizeToCacheInBytes: 3 * 1024 * 1024,
        runtimeCaching: [
          {
            // Pages (/, /trips/<id>...): ask the server first, and only when
            // that fails (offline) use the last copy, else the app's own
            // index.html. Not the other way round: a sign-in proxy in front of
            // the server (Cloudflare Access) answers a page visit with a
            // redirect to its login, and a page served from the copy never
            // shows it, which left the app cut off from the server. The
            // redirect isn't stored (only 200s are), the browser follows it.
            urlPattern: ({ request, url }) => request.mode === 'navigate' && !url.pathname.startsWith('/api/'),
            handler: 'NetworkFirst',
            options: {
              cacheName: 'pages',
              // Only real pages. Workbox's default also stores "opaque"
              // answers, which a redirect is; storing one fails, and the
              // failure made it fall back to the copy instead of the login.
              cacheableResponse: { statuses: [200] },
              plugins: [
                {
                  handlerDidError: async () =>
                    (await caches.match('/index.html', { ignoreSearch: true })) ?? Response.error(),
                },
              ],
            },
          },
          {
            // Map tiles: kept as they're viewed (cache first, fall back to
            // the network), so areas you've looked at still show offline.
            // Opportunistic only, no prefetching (scope + OSM usage policy).
            urlPattern: /^https:\/\/tile\.openstreetmap\.org\//,
            handler: 'CacheFirst',
            options: {
              cacheName: 'osm-tiles',
              expiration: { maxEntries: 1000, maxAgeSeconds: 30 * 24 * 60 * 60 },
              cacheableResponse: { statuses: [0, 200] },
            },
          },
          {
            // Your own photos (signed links from the backend, stable for weeks,
            // see photos.py): once seen, they show offline too.
            urlPattern: ({ url }) => url.pathname.startsWith('/api/photos/'),
            handler: 'CacheFirst',
            options: {
              cacheName: 'your-photos',
              expiration: { maxEntries: 1000, maxAgeSeconds: 60 * 24 * 60 * 60 },
              cacheableResponse: { statuses: [200] },
            },
          },
          {
            // The vector map (OpenFreeMap): style, tiles, fonts and icons.
            // Kept as viewed, so maps you've looked at also work offline.
            urlPattern: /^https:\/\/tiles\.openfreemap\.org\//,
            handler: 'CacheFirst',
            options: {
              cacheName: 'openfreemap',
              expiration: { maxEntries: 3000, maxAgeSeconds: 30 * 24 * 60 * 60 },
              cacheableResponse: { statuses: [0, 200] },
            },
          },
          {
            // Place photos (Wikipedia / Wikimedia Commons), same idea: once
            // seen, they show offline too.
            urlPattern: /^https:\/\/(upload|thumb|commons)\.wikimedia\.org\//,
            handler: 'CacheFirst',
            options: {
              cacheName: 'place-photos',
              expiration: { maxEntries: 300, maxAgeSeconds: 60 * 24 * 60 * 60 },
              cacheableResponse: { statuses: [0, 200] },
            },
          },
        ],
      },
    }),
  ],
  build: {
    // MapLibre (the vector map, ~1 MB, ~280 kB gzipped) is the one big chunk.
    // It's only loaded on the trip page and cached by the service worker.
    chunkSizeWarningLimit: 1100,
  },
  server: {
    // `npm run dev` only: forward /api/... to Flask on port 5000 (python
    // app.py) and drop the /api prefix, the same thing the Ingress does in
    // the cluster. The browser only ever sees one origin, so no CORS.
    proxy: {
      '/api': {
        target: 'http://localhost:5000',
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
  // Vitest (npm test). Plain Node, no browser: the tests cover the logic
  // (ops, sync queue, helpers). fake-indexeddb stands in for the browser's
  // IndexedDB so the store can run.
  test: {
    environment: 'node',
    setupFiles: ['fake-indexeddb/auto'],
  },
})
