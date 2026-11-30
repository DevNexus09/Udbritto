import { defineConfig, devices } from '@playwright/test'

// Its own API + web ports and database, so a local dev server can keep running.
const API_PORT = 8010
const WEB_PORT = 5179
export const API_LOG = 'e2e/.api.log' // console emails (verify links) are read from here

export default defineConfig({
  testDir: 'e2e',
  timeout: 180_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    ...devices['Pixel 7'], // the pilot runs on Android phones
    baseURL: `http://localhost:${WEB_PORT}`,
    geolocation: { latitude: 23.7806, longitude: 90.4074 }, // Dhaka, for "use my location"
    permissions: ['geolocation'],
    timezoneId: 'Asia/Dhaka',
    trace: 'retain-on-failure',
    actionTimeout: 15_000,
  },
  webServer: [
    {
      command: `cd ../api && uv run alembic upgrade head && uv run uvicorn app.main:app --port ${API_PORT} > ../web/${API_LOG} 2>&1`,
      url: `http://127.0.0.1:${API_PORT}/api/health`,
      timeout: 120_000,
      env: {
        ENV: 'test', // no per-IP rate limit; console SMS + email
        PYTHONUNBUFFERED: '1', // the test reads the log while the server runs
        EMAIL_BACKEND: 'console',
        DATABASE_URL:
          process.env.E2E_DATABASE_URL ?? 'postgresql+asyncpg://localhost/udbritto_e2e',
        WEB_URL: `http://localhost:${WEB_PORT}`,
      },
    },
    {
      // The production build, service worker included, as users get it.
      command: `npm run build && npx vite preview --port ${WEB_PORT} --strictPort`,
      timeout: 120_000,
      url: `http://localhost:${WEB_PORT}`,
      env: { API_PROXY: `http://127.0.0.1:${API_PORT}` },
    },
  ],
})
