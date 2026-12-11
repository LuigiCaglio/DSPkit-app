import { defineConfig } from 'vite'
import { svelte } from '@sveltejs/vite-plugin-svelte'
import thirdPartyNotices from './scripts/third-party-notices.mjs'

// https://vite.dev/config/
export default defineConfig({
  plugins: [svelte(), thirdPartyNotices()],
  server: {
    host: '127.0.0.1',
    proxy: {
      '/api': 'http://127.0.0.1:8000'
    }
  }
})
