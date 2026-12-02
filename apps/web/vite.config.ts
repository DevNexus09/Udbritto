import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import { VitePWA } from 'vite-plugin-pwa'

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      // A new deploy waits for the user's tap (UpdatePrompt), so no form is lost to a reload.
      registerType: 'prompt',
      manifest: {
        name: 'উদ্বৃত্ত — Udbritto',
        short_name: 'উদ্বৃত্ত',
        description: 'রেস্তোরাঁর উদ্বৃত্ত খাবার, কাছের রান্নাঘরে।',
        lang: 'bn',
        theme_color: '#1B3B1A',
        background_color: '#F3FBE6',
        display: 'standalone',
        start_url: '/',
        icons: [
          { src: '/favicon.svg', sizes: 'any', type: 'image/svg+xml', purpose: 'any' },
          { src: '/icon-192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
          { src: '/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
          {
            src: '/icon-maskable-512.png',
            sizes: '512x512',
            type: 'image/png',
            purpose: 'maskable',
          },
        ],
      },
      workbox: {
        // API responses must never be served stale from the service worker cache.
        navigateFallbackDenylist: [/^\/api\//],
        globPatterns: ['**/*.{js,css,html,svg,png,woff2}'],
        importScripts: ['/push-sw.js'], // push + notificationclick handlers
      },
    }),
  ],
  server: {
    proxy: { '/api': process.env.API_PROXY ?? 'http://127.0.0.1:8000' }, // e2e runs its own API
  },
})
