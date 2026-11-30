// Состояние сцены в адресе: #d=300&n=10&opt=1&p=s17,c76.93012_43.24511&sel=s17&l=suit,edges&v=12.4,76.93,43.24&lang=kk
// opt=1 — показать выбор оптимизатора для текущих d и n; p — свои клумбы; sel — открытая карточка;
// l — включённые слои; v — масштаб и центр карты; #demo — автопоказ.

import type { Lang } from '../i18n';
import type { Placement } from '../data/model';
import { placementKey } from '../data/model';
import type { Weighting } from '../lib/graph';

export type LayerKey = 'edges' | 'suit' | 'sites';
const LAYER_KEYS: LayerKey[] = ['edges', 'suit', 'sites'];

export interface MapView {
  zoom: number;
  center: [number, number];
}

export interface UrlState {
  d?: number;
  n?: 5 | 10 | 20;
  opt?: boolean;
  user: Placement[];
  lang?: Lang;
  /** Вес пятна в индексе: count (по умолчанию), area или quality. */
  w?: Weighting;
  /** Открытая карточка (ключ места). */
  sel?: string;
  layers?: LayerKey[];
  view?: MapView;
  demo: boolean;
}

const KEY_RE = /^(s\d+|g\d+|c-?\d+(?:\.\d+)?_-?\d+(?:\.\d+)?)$/;

export function parseHash(hash: string): UrlState {
  const raw = hash.replace(/^#/, '');
  if (raw === 'demo') return { user: [], demo: true };
  const q = new URLSearchParams(raw);
  const d = Number(q.get('d'));
  const n = Number(q.get('n'));
  const user: Placement[] = [];
  for (const token of (q.get('p') ?? '').split(',').filter(Boolean)) {
    if (token.startsWith('s')) {
      const site = Number(token.slice(1));
      if (Number.isInteger(site) && site >= 0) user.push({ kind: 'site', site, by: 'user' });
    } else {
      const m = /^c(-?\d+(?:\.\d+)?)_(-?\d+(?:\.\d+)?)$/.exec(token);
      const lon = m ? Number(m[1]) : NaN;
      const lat = m ? Number(m[2]) : NaN;
      if (Math.abs(lon) <= 180 && Math.abs(lat) <= 90) user.push({ kind: 'custom', lon, lat, by: 'user' });
    }
  }
  const lang = q.get('lang');
  const w = q.get('w');
  const sel = q.get('sel') ?? '';
  const layers = (q.get('l') ?? '').split(',').filter((k): k is LayerKey => (LAYER_KEYS as string[]).includes(k));
  const v = (q.get('v') ?? '').split(',').map(Number);
  const view =
    v.length === 3 && v.every(Number.isFinite) && v[0] >= 5 && v[0] <= 20 && Math.abs(v[1]) <= 180 && Math.abs(v[2]) <= 90
      ? { zoom: v[0], center: [v[1], v[2]] as [number, number] }
      : undefined;
  return {
    d: Number.isFinite(d) && d >= 100 && d <= 1000 ? d : undefined,
    n: n === 5 || n === 10 || n === 20 ? n : undefined,
    opt: q.get('opt') === '1',
    user,
    lang: lang === 'kk' || lang === 'ru' ? lang : undefined,
    w: w === 'area' || w === 'quality' ? w : undefined,
    sel: KEY_RE.test(sel) ? sel : undefined,
    layers: layers.length ? layers : undefined,
    view,
    demo: q.has('demo'),
  };
}

export function buildHash(s: {
  d: number;
  n: number;
  opt: boolean;
  user: Placement[];
  lang: Lang;
  w?: Weighting;
  sel?: string | null;
  layers?: LayerKey[];
  view?: MapView | null;
}): string {
  const q = new URLSearchParams();
  q.set('d', String(s.d));
  q.set('n', String(s.n));
  if (s.opt) q.set('opt', '1');
  if (s.user.length) q.set('p', s.user.map(placementKey).join(','));
  if (s.w && s.w !== 'count') q.set('w', s.w);
  if (s.sel) q.set('sel', s.sel);
  if (s.layers?.length) q.set('l', s.layers.join(','));
  if (s.view) q.set('v', [s.view.zoom.toFixed(2), s.view.center[0].toFixed(5), s.view.center[1].toFixed(5)].join(','));
  if (s.lang !== 'ru') q.set('lang', s.lang);
  // URLSearchParams кодирует запятые — возвращаем их для читаемости ссылки.
  return '#' + q.toString().replaceAll('%2C', ',');
}
