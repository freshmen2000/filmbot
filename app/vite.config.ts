import { readFileSync } from 'node:fs'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const pkg = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8'))

// VITE_BASE=/app/ — веб-версия на кинокот.рф/app/ (для APK база остаётся /)
export default defineConfig({
  base: process.env.VITE_BASE || '/',
  plugins: [react()],
  define: { __APP_VERSION__: JSON.stringify(pkg.version) },
  server: { host: true, port: 5173 },
})
