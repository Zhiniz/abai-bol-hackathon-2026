// Подложка OpenFreeMap (без ключа). Если стиль не загрузился за несколько секунд (например, офлайн на финале),
// карта работает на однотонном фоне — все наши слои рисуются и без подложки.

import type { ExpressionSpecification, StyleSpecification } from 'maplibre-gl';

const STYLE_URL = 'https://tiles.openfreemap.org/styles/positron';
const TIMEOUT_MS = 8000;

export const PAPER = '#F3EEE2';

export const FALLBACK_STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: 'background', type: 'background', paint: { 'background-color': PAPER } }],
};

/** Тёплая перекраска серого positron: бумага, вода, кварталы. Наши зелёные зоны поверх — без серых парков. */
const WARM: Record<string, Record<string, unknown>> = {
  background: { 'background-color': PAPER },
  park: { 'fill-opacity': 0 },
  landcover_wood: { 'fill-opacity': 0 },
  water: { 'fill-color': '#C6D8D6' },
  waterway: { 'line-color': '#B4CCCA' },
  landuse_residential: { 'fill-color': '#ECE5D6' },
  building: { 'fill-color': '#E6DECD', 'fill-outline-color': '#DCD2BF' },
};

/** Подписи подложки на языке интерфейса: name:ru (или name:kk), иначе местное имя. */
export function labelField(lang: 'ru' | 'kk'): ExpressionSpecification {
  return lang === 'kk'
    ? ['coalesce', ['get', 'name:kk'], ['get', 'name:ru'], ['get', 'name']]
    : ['coalesce', ['get', 'name:ru'], ['get', 'name']];
}

/** Слои подписей с названиями (их text-field меняем при смене языка). */
export function nameLayers(style: StyleSpecification): string[] {
  return style.layers
    .filter((l) => l.type === 'symbol' && JSON.stringify(l.layout?.['text-field'] ?? '').includes('name'))
    .map((l) => l.id);
}

export async function loadBasemap(lang: 'ru' | 'kk' = 'ru'): Promise<{ style: StyleSpecification; online: boolean }> {
  try {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
    const res = await fetch(STYLE_URL, { signal: ctl.signal });
    clearTimeout(timer);
    if (!res.ok) throw new Error(String(res.status));
    const style = (await res.json()) as StyleSpecification;
    // Номера трасс в щитках: картинок для них в спрайте нет (предупреждения в консоли), городу они не нужны.
    style.layers = style.layers.filter((l) => !l.id.includes('shield'));
    for (const layer of style.layers) {
      const patch = WARM[layer.id];
      if (patch && 'paint' in layer) layer.paint = { ...(layer.paint as object), ...patch } as never;
    }
    for (const id of nameLayers(style)) {
      const layer = style.layers.find((l) => l.id === id);
      if (layer && layer.type === 'symbol') layer.layout = { ...layer.layout, 'text-field': labelField(lang) };
    }
    return { style, online: true };
  } catch {
    return { style: FALLBACK_STYLE, online: false };
  }
}

/** Наши слои вставляем под подписи подложки, чтобы названия улиц оставались читаемыми. */
export function firstSymbolLayer(style: StyleSpecification): string | undefined {
  return style.layers.find((l) => l.type === 'symbol')?.id;
}
