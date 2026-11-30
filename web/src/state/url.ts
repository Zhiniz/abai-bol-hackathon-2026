// Состояние сцены в адресе: #d=300&n=10&opt=1&p=s17,c76.93012_43.24511&lang=kk
// opt=1 — показать выбор оптимизатора для текущих d и n; p — свои клумбы; #demo — автопоказ.

import type { Lang } from '../i18n';
import type { Placement } from '../data/model';
import { placementKey } from '../data/model';

export interface UrlState {
  d?: number;
  n?: 5 | 10 | 20;
  opt?: boolean;
  user: Placement[];
  lang?: Lang;
  /** Вес пятна в индексе: count (по умолчанию) или area. */
  w?: 'count' | 'area';
  demo: boolean;
}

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
  return {
    d: Number.isFinite(d) && d >= 100 && d <= 1000 ? d : undefined,
    n: n === 5 || n === 10 || n === 20 ? n : undefined,
    opt: q.get('opt') === '1',
    user,
    lang: lang === 'kk' || lang === 'ru' ? lang : undefined,
    w: q.get('w') === 'area' ? 'area' : undefined,
    demo: q.has('demo'),
  };
}

export function buildHash(s: { d: number; n: number; opt: boolean; user: Placement[]; lang: Lang; w?: 'count' | 'area' }): string {
  const q = new URLSearchParams();
  q.set('d', String(s.d));
  q.set('n', String(s.n));
  if (s.opt) q.set('opt', '1');
  if (s.user.length) q.set('p', s.user.map(placementKey).join(','));
  if (s.w === 'area') q.set('w', 'area');
  if (s.lang !== 'ru') q.set('lang', s.lang);
  // URLSearchParams кодирует запятые — возвращаем их для читаемости ссылки.
  return '#' + q.toString().replaceAll('%2C', ',');
}
