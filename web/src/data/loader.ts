// Загрузка данных: сначала реальные файлы из public/data/ (их пишет пайплайн),
// если их нет — синтетическая фикстура с заметной плашкой «демо-данные».

import type {
  Dataset,
  EdgesFile,
  FeatureCollection,
  Meta,
  PatchFeature,
  PlantsFile,
  ResultsFile,
  SiteFeature,
  SuitabilityFile,
} from '../lib/types';

const BASE = `${import.meta.env.BASE_URL}data/`;

export type Progress = (stage: 'meta' | 'patches' | 'sites' | 'edges' | 'graph', share: number) => void;

/** fetch JSON с прогрессом по Content-Length (если сервер его отдаёт). */
async function fetchJson<T>(url: string, onShare?: (share: number) => void): Promise<T> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  const type = res.headers.get('content-type') ?? '';
  // Dev-сервер Vite на отсутствующий файл отдаёт index.html со статусом 200.
  if (type.includes('text/html')) throw new Error(`${url}: нет файла`);
  const total = Number(res.headers.get('content-length')) || 0;
  if (!res.body || !total || !onShare) return (await res.json()) as T;
  const reader = res.body.getReader();
  const chunks: Uint8Array[] = [];
  let got = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    got += value.length;
    onShare(Math.min(1, got / total));
  }
  const buf = new Uint8Array(got);
  let off = 0;
  for (const c of chunks) {
    buf.set(c, off);
    off += c.length;
  }
  return JSON.parse(new TextDecoder().decode(buf)) as T;
}

async function optional<T>(url: string): Promise<T | null> {
  try {
    return await fetchJson<T>(url);
  } catch {
    return null;
  }
}

async function loadFixture(): Promise<Dataset> {
  const [meta, patches, sites, edges, plants] = await Promise.all([
    import('../fixtures/meta.json'),
    import('../fixtures/patches.json'),
    import('../fixtures/sites.json'),
    import('../fixtures/edges.json'),
    import('../fixtures/plants.json'),
  ]);
  return {
    meta: meta.default as unknown as Meta,
    patches: patches.default as unknown as FeatureCollection<PatchFeature>,
    sites: sites.default as unknown as FeatureCollection<SiteFeature>,
    edges: edges.default as unknown as EdgesFile,
    results: null,
    plants: plants.default as unknown as PlantsFile,
    isDemo: true,
  };
}

/** ?fixture в адресе — принудительно показать фикстуру (для разработки и тестов). */
const forceFixture = () => new URLSearchParams(location.search).has('fixture');

const NO_SITES: FeatureCollection<SiteFeature> = { type: 'FeatureCollection', features: [] };

/**
 * Карта нужна сразу: пятна и связи. Точки посадки (самый большой файл после пятен) нужны только
 * оптимизатору и своей клумбе у площадки — их отдаём отдельным обещанием, карта показывается раньше.
 */
export async function loadDataset(progress: Progress): Promise<{ data: Dataset; sites: Promise<FeatureCollection<SiteFeature>> | null }> {
  progress('meta', 0);
  let meta: Meta | null = null;
  if (!forceFixture()) meta = await optional<Meta>(`${BASE}meta.json`);
  if (!meta) return { data: await loadFixture(), sites: null };

  const sites = fetchJson<FeatureCollection<SiteFeature>>(`${BASE}sites.geojson`).catch(() => NO_SITES);
  // Прогресс — средний по двум файлам, без которых карту не показать.
  const shares = { patches: 0, edges: 0 };
  const report = (k: keyof typeof shares) => (s: number) => {
    shares[k] = s;
    progress(shares.patches < 1 ? 'patches' : 'edges', (shares.patches + shares.edges) / 2);
  };
  const [patches, edges, results, plants] = await Promise.all([
    fetchJson<FeatureCollection<PatchFeature>>(`${BASE}patches.geojson`, report('patches')),
    fetchJson<EdgesFile>(`${BASE}edges.json`, report('edges')),
    optional<ResultsFile>(`${BASE}results.json`),
    optional<PlantsFile>(`${BASE}plants.json`),
  ]);
  return { data: { meta, patches, sites: NO_SITES, edges, results, plants, isDemo: false, sitesLoading: true }, sites };
}

/** Тепловая карта пригодности — тяжёлый слой, грузим только когда его включили. */
export async function loadSuitability(isDemo: boolean): Promise<SuitabilityFile | null> {
  if (isDemo) return (await import('../fixtures/suitability.json')).default as unknown as SuitabilityFile;
  return optional<SuitabilityFile>(`${BASE}suitability.json`);
}
