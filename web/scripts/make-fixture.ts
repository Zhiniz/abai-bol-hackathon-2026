// Генератор синтетической фикстуры по docs/DATA-CONTRACT.md: 30 пятен, 15 площадок.
// Это НЕ данные Алматы — схема, на которой видны все случаи оптимизатора:
// одиночная площадка-мост, пара-цепочка, тройка-цепочка, бесполезные площадки, нацпарк.
// Запуск: node scripts/make-fixture.ts  (из web/)

import { writeFileSync, mkdirSync } from 'node:fs';
import { project, projectGeometry, shapeShapeDistance, unproject } from '../src/lib/geo.ts';
import type { PatchGeometry } from '../src/lib/types.ts';

const OUT = new URL('../src/fixtures/', import.meta.url);
mkdirSync(OUT, { recursive: true });
// Центр схемы — примерно центр Алматы, чтобы подложка была узнаваемой.
const [CX, CY] = project(76.93, 43.245);
const MAX_M = 1000;

type Rect = { x: number; y: number; w: number; h: number };
const rectGeom = (r: Rect): PatchGeometry => {
  const pts = [
    [r.x - r.w / 2, r.y - r.h / 2],
    [r.x + r.w / 2, r.y - r.h / 2],
    [r.x + r.w / 2, r.y + r.h / 2],
    [r.x - r.w / 2, r.y + r.h / 2],
    [r.x - r.w / 2, r.y - r.h / 2],
  ].map(([x, y]) => unproject(x + CX, y + CY).map((v) => Math.round(v * 1e5) / 1e5) as [number, number]);
  return { type: 'Polygon', coordinates: [pts] };
};

const kinds = ['park', 'garden', 'meadow', 'forest', 'orchard', 'allotments', 'cemetery', 'scrub', 'grassland'];
const patches: { rect: Rect; kind: string; name: string | null; np: boolean }[] = [];
// 0 — «нацпарк» на юге.
patches.push({ rect: { x: 0, y: -3000, w: 6000, h: 1000 }, kind: 'nature_reserve', name: 'Демо-нацпарк', np: true });
// A — основная группа 3×4, разрывы 130 м.
for (let r = 0; r < 3; r++) for (let c = 0; c < 4; c++) {
  patches.push({ rect: { x: c * 250, y: r * 250, w: 120, h: 120 }, kind: kinds[(r * 4 + c) % kinds.length], name: r === 1 && c === 1 ? 'Демо-парк Центральный' : null, np: false });
}
// B — восточнее, разрыв 500 м: закрывает одна площадка.
for (let r = 0; r < 3; r++) for (let c = 0; c < 2; c++) {
  patches.push({ rect: { x: 1370 + c * 250, y: r * 250, w: 120, h: 120 }, kind: 'park', name: r === 0 && c === 0 ? 'Демо-сквер Восточный' : null, np: false });
}
// C — севернее, разрыв 900 м: нужна цепочка из трёх площадок.
for (let c = 0; c < 4; c++) patches.push({ rect: { x: 100 + c * 200, y: 1520, w: 120, h: 120 }, kind: 'meadow', name: null, np: false });
// D — западнее, разрыв 700 м: нужна пара площадок.
for (let r = 0; r < 3; r++) patches.push({ rect: { x: -820, y: r * 250, w: 120, h: 120 }, kind: 'garden', name: null, np: false });
// Одиночки.
patches.push({ rect: { x: 1495, y: -560, w: 120, h: 120 }, kind: 'scrub', name: null, np: false });
patches.push({ rect: { x: -2000, y: 1800, w: 150, h: 100 }, kind: 'grassland', name: null, np: false });
patches.push({ rect: { x: 2400, y: 2000, w: 100, h: 100 }, kind: 'orchard', name: null, np: false });
patches.push({ rect: { x: -1600, y: -1700, w: 130, h: 130 }, kind: 'cemetery', name: 'Демо-кладбище', np: false });

type SiteSpec = { x: number; y: number; kind: string; name: string | null; address: string | null };
const sites: SiteSpec[] = [
  { x: 1060, y: 250, kind: 'school', name: 'Демо-школа № 1', address: 'ул. Примерная, 1' }, // мост A–B
  { x: 1060, y: 500, kind: 'university', name: 'Демо-университет', address: null }, // тот же мост, дубль
  { x: 375, y: 800, kind: 'lawn', name: null, address: null }, // тройка A–C: низ
  { x: 375, y: 1010, kind: 'school', name: 'Демо-школа № 2', address: 'пр. Тестовый, 15' }, // середина
  { x: 375, y: 1220, kind: 'lawn', name: null, address: null }, // верх
  { x: -300, y: 250, kind: 'kindergarten', name: 'Демо-детсад «Ромашка»', address: 'ул. Садовая, 7' }, // пара A–D
  { x: -540, y: 250, kind: 'lawn', name: null, address: null },
  { x: 375, y: 125, kind: 'kindergarten', name: 'Демо-детсад «Солнышко»', address: null }, // внутри A
  { x: 0, y: -2300, kind: 'hospital', name: 'Демо-больница', address: 'ул. Горная, 3' }, // у нацпарка
  { x: 1495, y: -280, kind: 'college', name: 'Демо-колледж', address: null }, // одиночка ↔ B
  { x: -1600, y: -1450, kind: 'clinic', name: 'Демо-поликлиника', address: null }, // у одиночки, без моста
  { x: -2000, y: 1550, kind: 'lawn', name: null, address: null },
  { x: 2400, y: 1700, kind: 'other_public', name: 'Демо-дом культуры', address: null },
  { x: 2000, y: 1000, kind: 'lawn', name: null, address: null }, // ни к чему не близко
  { x: -300, y: 900, kind: 'school', name: 'Демо-школа № 3', address: 'ул. Новая, 21' },
];

const SITE_SIZE = 60;
const patchShapes = patches.map((p) => projectGeometry(rectGeom(p.rect)));
const siteShapes = sites.map((s) => projectGeometry(rectGeom({ x: s.x, y: s.y, w: SITE_SIZE, h: SITE_SIZE })));
const round = (v: number) => Math.round(v);

const pp: [number, number, number][] = [];
for (let i = 0; i < patches.length; i++) for (let j = i + 1; j < patches.length; j++) {
  const d = shapeShapeDistance(patchShapes[i], patchShapes[j]);
  if (d <= MAX_M) pp.push([i, j, round(d)]);
}
const sp: [number, number, number][] = [];
for (let s = 0; s < sites.length; s++) for (let i = 0; i < patches.length; i++) {
  const d = shapeShapeDistance(siteShapes[s], patchShapes[i]);
  if (d <= MAX_M) sp.push([s, i, round(d)]);
}
const ss: [number, number, number][] = [];
for (let s = 0; s < sites.length; s++) for (let t = s + 1; t < sites.length; t++) {
  const d = shapeShapeDistance(siteShapes[s], siteShapes[t]);
  if (d <= MAX_M) ss.push([s, t, round(d)]);
}

const patchesGeo = {
  type: 'FeatureCollection',
  features: patches.map((p, id) => ({
    type: 'Feature',
    geometry: rectGeom(p.rect),
    properties: {
      id,
      area_m2: round(p.rect.w * p.rect.h),
      kind: p.kind,
      name: p.name,
      np: p.np,
      suit: p.np ? null : Math.round((0.3 + 0.6 * ((id * 37) % 10) / 10) * 100) / 100,
    },
  })),
};
const sitesGeo = {
  type: 'FeatureCollection',
  features: sites.map((s, id) => {
    const [lon, lat] = unproject(s.x + CX, s.y + CY);
    return {
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [Math.round(lon * 1e5) / 1e5, Math.round(lat * 1e5) / 1e5] },
      properties: { id, kind: s.kind, name: s.name, address: s.address, area_m2: SITE_SIZE * SITE_SIZE, osm: `way/${1000 + id}` },
    };
  }),
};

// Пригодность — гладкая синтетическая функция «ближе к зелени — выше».
const cells: [number, number, number][] = [];
for (let x = -2500; x <= 2750; x += 250) for (let y = -2250; y <= 2500; y += 250) {
  let near = Infinity;
  for (const p of patches) if (!p.np) near = Math.min(near, Math.hypot(p.rect.x - x, p.rect.y - y));
  const score = Math.max(0.02, Math.exp(-near / 600));
  const [lon, lat] = unproject(x + CX, y + CY);
  cells.push([Math.round(lon * 1e5) / 1e5, Math.round(lat * 1e5) / 1e5, Math.round(score * 100) / 100]);
}

const meta = {
  bbox: { south: 43.15, west: 76.75, north: 43.35, east: 77.1 },
  origin: { lat0: 43.25, lon0: 76.925 },
  osm_snapshot: 'синтетика',
  built_at: '2026-11-30T14:00:00+05:00',
  thresholds_m: [100, 200, 300, 500, 1000],
  default_d_m: 300,
  max_edge_m: MAX_M,
  np_patch_id: 0,
  counts: { patches: patches.length, sites: sites.length, pp_edges: pp.length, sp_edges: sp.length, ss_edges: ss.length },
  fixture: true,
};

// Растения — заглушки без настоящих видов: в демо-режиме нельзя показывать выдуманные сроки цветения.
const species = [
  { id: 'demo-a', bloom: [3, 4, 5], sun: 'солнце' },
  { id: 'demo-b', bloom: [5, 6, 7], sun: 'солнце' },
  { id: 'demo-c', bloom: [7, 8, 9], sun: 'солнце' },
  { id: 'demo-d', bloom: [9, 10], sun: 'солнце' },
  { id: 'demo-e', bloom: [3, 4, 5, 6], sun: 'полутень' },
  { id: 'demo-f', bloom: [6, 7, 8, 9, 10], sun: 'полутень' },
  { id: 'demo-g', bloom: [3, 4, 5, 6, 7], sun: 'тень' },
  { id: 'demo-h', bloom: [7, 8, 9, 10], sun: 'тень' },
].map((s, i) => ({
  ...s,
  ru: `Демо-вид ${String.fromCharCode(1040 + i)}`,
  kk: `Демо-түр ${String.fromCharCode(1040 + i)}`,
  latin: 'Demo species',
  type: 'многолетник',
  water: 'средний',
  native: i % 2 === 0,
  pollinators: ['пчёлы'],
  sources: ['DEMO'],
}));
const plants = {
  months: [3, 4, 5, 6, 7, 8, 9, 10],
  species,
  sets: { sun: ['demo-a', 'demo-b', 'demo-c', 'demo-d'], partial: ['demo-e', 'demo-f'], shade: ['demo-g', 'demo-h'] },
  sources: { DEMO: { title: 'Синтетическая фикстура для разработки, не источник', url: 'https://example.org/', accessed: '2026-11-30' } },
};

const write = (name: string, data: unknown) => writeFileSync(new URL(name, OUT), JSON.stringify(data) + '\n');
write('meta.json', meta);
write('patches.json', patchesGeo);
write('sites.json', sitesGeo);
write('edges.json', { max_m: MAX_M, pp, sp, ss });
write('suitability.json', { cell_m: 250, cells, model: 'synthetic', auc_cv: 0, auc_baseline: 0, run_at: meta.built_at });
write('plants.json', plants);
console.log(`fixture: ${patches.length} patches, ${sites.length} sites, pp=${pp.length} sp=${sp.length} ss=${ss.length}`);
