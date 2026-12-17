import { defineConfig } from 'vite'
import { svelte } from '@sveltejs/vite-plugin-svelte'
import { fileURLToPath } from 'node:url'
import thirdPartyNotices from './scripts/third-party-notices.mjs'

// Plotly's core needs three 4x4 matrix functions from gl-mat4 (Zlib license).
// src/vendor/mat4 has them, written for this app and tested against gl-mat4
// (tests/frontend/mat4.test.mjs), so the bundle holds only MIT, BSD and
// Apache code.
const MAT4 = fileURLToPath(new URL('./src/vendor/mat4/', import.meta.url))

// https://vite.dev/config/
export default defineConfig({
  plugins: [svelte(), thirdPartyNotices()],
  // Plotly's has-hover dependency reads Node's global during dev startup.
  optimizeDeps: {
    esbuildOptions: { define: { global: 'globalThis' } },
  },
  resolve: {
    alias: [
      { find: /^gl-mat4$/, replacement: MAT4 + 'index.cjs' },
      { find: /^gl-mat4\/fromQuat$/, replacement: MAT4 + 'fromQuat.cjs' },
    ],
  },
  build: {
    // the gl-mat4 replacement is CommonJS, as Plotly requires it
    commonjsOptions: { include: [/node_modules/, /src[\\/]vendor[\\/]mat4/] },
    // ~1.4 MB, most of it Plotly's 2D core; warns if it grows back toward
    // the 4.8 MB full distribution
    chunkSizeWarningLimit: 1600,
  },
  server: {
    host: '127.0.0.1',
    proxy: {
      '/api': 'http://127.0.0.1:8000'
    }
  }
})
