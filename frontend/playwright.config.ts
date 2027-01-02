import { defineConfig } from '@playwright/test'
const orbita = process.env.KH_ORBITA === '1'
const flash = process.env.KH_FLASH === '1' && !orbita
const baseURL = 'http://127.0.0.1:' + (orbita ? '5188' : flash ? '5173' : '5187')
export default defineConfig({
  testDir: 'tests',
  testMatch: orbita ? 'orbita.spec.ts' : flash ? 'flash.spec.ts' : 'ui.spec.ts',
  workers: 1,
  timeout: 45000,
  use: {
    baseURL,
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
    screenshot: 'only-on-failure',
  },
  webServer:
    orbita || flash
      ? {
          command: orbita ? 'npm run orbita:local' : 'npm run orbita',
          url: baseURL,
          reuseExistingServer: !(orbita && process.env.KH_ORBITA_OWNER === '1'),
        }
      : {
          command: 'npm run dev -- --host 127.0.0.1 --port 5187 --strictPort --bypass-lock',
          url: baseURL,
          env: { API_TARGET: 'http://127.0.0.1:18082' },
        },
})
