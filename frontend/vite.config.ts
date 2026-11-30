import { fileURLToPath } from 'node:url'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const frontendDir = fileURLToPath(new URL('.', import.meta.url))

export default defineConfig(({ mode }) => {
  const { FOCUSGUARD_API_ORIGIN } = loadEnv(mode, frontendDir, 'FOCUSGUARD_API_ORIGIN')
  // Preserve the browser's Host and Origin for the API's same-origin checks.
  const apiProxy = {
    target: FOCUSGUARD_API_ORIGIN || 'http://127.0.0.1:8000',
    changeOrigin: false,
    ws: true,
  }

  return {
    root: frontendDir,
    envDir: frontendDir,
    plugins: [react(), tailwindcss()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: {
        '/api': apiProxy,
        '/docs': apiProxy,
        '/openapi.json': apiProxy,
      },
    },
    build: {
      sourcemap: false,
      chunkSizeWarningLimit: 600,
    },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.ts'],
      restoreMocks: true,
      // Avoid starving lazy imports and ESLint when CI reports many CPUs.
      maxWorkers: 4,
    },
  }
})
