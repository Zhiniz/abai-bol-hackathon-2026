# AraCity — веб-карта

Статическое приложение: Vite + React + TypeScript + MapLibre GL. Каркас создан генератором `npm create vite@latest web -- --template react-ts`.
Читает файлы из `public/data/` (их строит пайплайн, формат — `docs/DATA-CONTRACT.md`); если их нет, показывает синтетическую фикстуру с плашкой «Демо-данные».

```bash
npm ci
npm run dev      # http://localhost:5173
npm test         # vitest: ядро, сверка с results.json, скорость
npm run build    # dist/ для GitHub Pages (base /abai-bol-hackathon-2026/)
```

- `src/lib/` — ядро без интерфейса: проекция и расстояния (`geo.ts`), граф и индекс связности (`graph.ts`), жадный оптимизатор с цепочками и случайная база (`optimizer.ts`).
- `src/data/` — загрузка файлов, модель сцены (посадки, what-if), выгрузка CSV.
- `src/map/` — карта и подложка OpenFreeMap; без интернета карта работает на однотонном фоне.
- `src/components/` — панель, счётчик, ползунок, график, карточка места, календарь цветения, онбординг.
- Адрес сцены: `#d=300&n=10&opt=1&p=s17,c76.94761_43.28507&lang=kk`. `#demo` — автоматический показ сценария из `docs/SPEC.md`. `?fixture` — принудительно синтетические данные.
- Фикстура: `npm run fixture` пересобирает `src/fixtures/` (30 пятен, 15 площадок; не Алматы).
