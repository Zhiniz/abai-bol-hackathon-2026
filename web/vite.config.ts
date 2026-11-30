import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// GitHub Pages: https://zhiniz.github.io/abai-bol-hackathon-2026/
// Локально (npm run dev) base = '/'. Для другого адреса: VITE_BASE=/путь/ npm run build.
export default defineConfig(({ command }) => ({
  base: process.env.VITE_BASE ?? (command === 'build' ? '/abai-bol-hackathon-2026/' : '/'),
  plugins: [react()],
}))
