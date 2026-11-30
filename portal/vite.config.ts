import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const portalDir = fileURLToPath(new URL('.', import.meta.url))

export default defineConfig({
  root: portalDir,
  envDir: portalDir,
  // amazon-cognito-identity-js reads the Node global `global`; without this the browser build throws on load.
  define: { global: 'globalThis' },
  plugins: [react(), tailwindcss()],
  server: { host: '127.0.0.1', port: 5174, strictPort: true },
  preview: { host: '127.0.0.1', port: 4174, strictPort: true },
  build: { sourcemap: false, chunkSizeWarningLimit: 700 },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    restoreMocks: true,
    maxWorkers: 4,
  },
})
