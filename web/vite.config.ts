import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import type { Plugin } from 'vite'
import { createReadStream, existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * Снимки полевой проверки лежат в docs/media/field/ (их пишет scripts/field_check.py). Карта показывает их
 * в карточке места по адресу field/<имя>.jpg: в dev отдаём прямо из docs, при сборке копируем в dist
 * только те, на которые ссылаются точки в sites.geojson (поле check.img).
 */
function fieldImages(): Plugin {
  const dir = fileURLToPath(new URL('../docs/media/field/', import.meta.url))
  const sites = fileURLToPath(new URL('./public/data/sites.geojson', import.meta.url))
  const safe = (name: string) => /^[\w.-]+\.jpe?g$/i.test(name)
  const referenced = (): string[] => {
    if (!existsSync(sites)) return []
    const fc = JSON.parse(readFileSync(sites, 'utf8')) as { features: { properties: { check?: { img?: string | null } | null } }[] }
    const names = fc.features.map((f) => f.properties.check?.img?.split('/').pop() ?? '').filter(safe)
    return [...new Set(names)].filter((n) => existsSync(join(dir, n)))
  }
  return {
    name: 'aracity-field-images',
    configureServer(server) {
      server.middlewares.use('/field', (req, res, next) => {
        const name = decodeURIComponent((req.url ?? '').replace(/^\//, '').split('?')[0])
        if (!safe(name) || !existsSync(join(dir, name))) return next()
        res.setHeader('Content-Type', 'image/jpeg')
        createReadStream(join(dir, name)).pipe(res)
      })
    },
    generateBundle() {
      for (const name of referenced()) this.emitFile({ type: 'asset', fileName: `field/${name}`, source: readFileSync(join(dir, name)) })
    },
  }
}

// GitHub Pages: https://zhiniz.github.io/abai-bol-hackathon-2026/
// Локально (npm run dev) base = '/'. Для другого адреса: VITE_BASE=/путь/ npm run build.
export default defineConfig(({ command, isPreview }) => ({
  base: process.env.VITE_BASE ?? (command === 'build' || isPreview ? '/abai-bol-hackathon-2026/' : '/'),
  plugins: [react(), fieldImages()],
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
