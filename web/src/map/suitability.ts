// Слой пригодности как картинка: одна клетка сетки — один пиксель, карта растягивает его
// с линейной интерполяцией, поэтому квадратов сетки не видно. Низкие оценки почти прозрачны,
// у края рамки слой плавно гаснет, чтобы не было резкого прямоугольного обреза.

import { project, unproject } from '../lib/geo';
import type { Origin } from '../lib/geo';
import type { SuitabilityFile } from '../lib/types';

/** Шкала цвета: та же, что в легенде (низкая → высокая). */
export const SUIT_STOPS: [number, [number, number, number]][] = [
  [0, [251, 243, 218]],
  [0.35, [242, 207, 107]],
  [0.7, [217, 138, 43]],
  [1, [166, 82, 28]],
];

function color(v: number): [number, number, number] {
  for (let i = 1; i < SUIT_STOPS.length; i++) {
    const [b, cb] = SUIT_STOPS[i];
    const [a, ca] = SUIT_STOPS[i - 1];
    if (v <= b) {
      const k = (v - a) / (b - a || 1);
      return [0, 1, 2].map((j) => Math.round(ca[j] + (cb[j] - ca[j]) * k)) as [number, number, number];
    }
  }
  return SUIT_STOPS[SUIT_STOPS.length - 1][1];
}

/** CSS-градиент для легенды. */
export const SUIT_GRADIENT = `linear-gradient(90deg, ${SUIT_STOPS.map(([v, c]) => `rgb(${c.join(',')}) ${v * 100}%`).join(', ')})`;

export function suitabilityImage(s: SuitabilityFile, origin: Origin): { url: string; corners: [[number, number], [number, number], [number, number], [number, number]] } | null {
  if (typeof document === 'undefined' || !s.cells.length) return null;
  const cell = s.cell_m;
  const xy = s.cells.map(([lon, lat]) => project(lon, lat, origin));
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const [x, y] of xy) {
    minX = Math.min(minX, x);
    minY = Math.min(minY, y);
    maxX = Math.max(maxX, x);
    maxY = Math.max(maxY, y);
  }
  const w = Math.round((maxX - minX) / cell) + 1;
  const h = Math.round((maxY - minY) / cell) + 1;
  if (w < 2 || h < 2 || w * h > 4_000_000) return null;
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  const img = ctx.createImageData(w, h);
  const fade = 4; // клеток плавного затухания у края рамки
  s.cells.forEach(([, , score], i) => {
    const ix = Math.round((xy[i][0] - minX) / cell);
    const iy = h - 1 - Math.round((xy[i][1] - minY) / cell);
    if (ix < 0 || iy < 0 || ix >= w || iy >= h) return;
    const edge = Math.min(ix, iy, w - 1 - ix, h - 1 - iy);
    const k = Math.min(1, (edge + 0.5) / fade);
    const [r, g, b] = color(score);
    const alpha = Math.min(1, 0.15 + score * 1.1) * k;
    const o = 4 * (iy * w + ix);
    img.data[o] = r;
    img.data[o + 1] = g;
    img.data[o + 2] = b;
    img.data[o + 3] = Math.round(alpha * 255);
  });
  ctx.putImageData(img, 0, 0);
  // Углы картинки — внешние края крайних клеток.
  const half = cell / 2;
  const tl = unproject(minX - half, maxY + half, origin);
  const tr = unproject(maxX + half, maxY + half, origin);
  const br = unproject(maxX + half, minY - half, origin);
  const bl = unproject(minX - half, minY - half, origin);
  return { url: canvas.toDataURL('image/png'), corners: [tl, tr, br, bl] };
}
