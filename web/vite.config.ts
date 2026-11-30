import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// GitHub Pages: https://zhiniz.github.io/abai-bol-hackathon-2026/
// Локально (npm run dev) base = '/'. Для другого адреса: VITE_BASE=/путь/ npm run build.
export default defineConfig(({ command, isPreview }) => ({
  base: process.env.VITE_BASE ?? (command === 'build' || isPreview ? '/abai-bol-hackathon-2026/' : '/'),
  plugins: [react()],
  worker: { format: 'es' },
  build: {
    // MapLibre — около 1 МБ сам по себе; держим его отдельным файлом, чтобы он кешировался между версиями.
    chunkSizeWarningLimit: 1100,
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: 'maplibre', test: /node_modules[\\/]maplibre-gl/ },
            { name: 'react', test: /node_modules[\\/](react|react-dom|scheduler)[\\/]/ },
          ],
        },
      },
    },
  },
}))
