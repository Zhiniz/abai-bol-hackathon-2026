// Типы файлов из web/public/data/ — точное отражение docs/DATA-CONTRACT.md.

export type LonLat = [number, number];
export type Ring = LonLat[];
export type PolygonCoords = Ring[];

export interface Meta {
  bbox: { south: number; west: number; north: number; east: number };
  origin: { lat0: number; lon0: number };
  osm_snapshot: string;
  built_at: string;
  thresholds_m: number[];
  default_d_m: number;
  max_edge_m: number;
  np_patch_id: number | null;
  counts: Record<string, number>;
  /** Необязательные поля, которые пайплайн может добавить позже (например, дата выгрузки GBIF). */
  [key: string]: unknown;
}

export interface PatchProps {
  id: number;
  area_m2: number;
  kind: string;
  name: string | null;
  np: boolean;
  /** Часть нацпарка (главное пятно или кусок с тем же именем OSM). */
  np_part?: boolean;
  suit: number | null;
}

export type PatchGeometry =
  | { type: 'Polygon'; coordinates: PolygonCoords }
  | { type: 'MultiPolygon'; coordinates: PolygonCoords[] };

export interface PatchFeature {
  type: 'Feature';
  id?: number;
  geometry: PatchGeometry;
  properties: PatchProps;
}

export type SiteKind =
  | 'school'
  | 'kindergarten'
  | 'university'
  | 'college'
  | 'hospital'
  | 'clinic'
  | 'lawn'
  | 'other_public';

export interface SiteProps {
  id: number;
  /** Номер исходной площадки: у точек посадки одного участка он общий. */
  site?: number;
  /** Номер точки внутри площадки. */
  part?: number;
  /** Площадь куска участка, который представляет точка. */
  part_m2?: number;
  kind: SiteKind | string;
  name: string | null;
  address: string | null;
  /** Откуда адрес (например, Nominatim), если пайплайн его указал. */
  address_src?: string | null;
  area_m2: number;
  osm: string;
  /** Пригодность места для опылителей 0..1 (ранг клетки модели), если пайплайн её добавил. */
  suit?: number | null;
  /** Устойчивость выбора к порогу 250–350 м, если пайплайн её добавил: true / доля порогов, при которых точка выбрана. */
  stability?: boolean | number | null;
  /** Проверка точки на спутниковом снимке, если была. */
  check?: SiteCheck | null;
}

export interface SiteCheck {
  verdict: 'ok' | 'bad' | 'unclear' | string;
  note?: string;
  /** Откуда снимок или когда проверено — если пайплайн указал. */
  source?: string;
  date?: string;
}

export interface SiteFeature {
  type: 'Feature';
  id?: number;
  geometry: { type: 'Point'; coordinates: LonLat };
  properties: SiteProps;
}

export interface FeatureCollection<F> {
  type: 'FeatureCollection';
  features: F[];
}

/** Ребро: [i, j, расстояние_м]. */
export type EdgeTriple = [number, number, number];

export interface EdgesFile {
  max_m: number;
  /** Рёбра прорежены, но компоненты при любом d те же (docs/DATA-CONTRACT.md). */
  sparse?: boolean;
  pp: EdgeTriple[];
  sp: EdgeTriple[];
  ss: EdgeTriple[];
}

export interface GreedyStepJson {
  step: number;
  sites: number[];
  n_sites: number;
  groups?: number[];
  index: number;
  joined: number;
  chain: boolean;
  /** Эквивалентная связная площадь после шага, га (если пайплайн её посчитал). */
  ec_ha?: number;
}

export interface RandomStat {
  median: number;
  p10: number;
  p90: number;
}

export interface ScenarioJson {
  before: number;
  components: number;
  greedy: GreedyStepJson[];
  random: Record<string, RandomStat>;
  random_runs: number;
  random_pool?: number;
  seed: number;
  sort?: GreedyStepJson[];
  sort_bridgeable?: number;
}

export interface ResultsFile {
  weight: 'count' | 'area' | 'quality';
  exclude_np: boolean;
  n_max?: number;
  /** Если true — из метрики исключены все части нацпарка (np_part), а не только главное пятно. */
  exclude_np_parts?: boolean;
  scenarios: Record<string, ScenarioJson>;
  /** Те же сценарии с весом пятна по площади. */
  scenarios_area?: Record<string, ScenarioJson>;
  /** Те же сценарии с весом «площадь × пригодность» (если пайплайн их посчитал). */
  scenarios_quality?: Record<string, ScenarioJson>;
}

export interface SuitabilityFile {
  cell_m: number;
  cells: [number, number, number][];
  model: string;
  auc_cv: number;
  auc_baseline: number;
  run_at: string;
  baseline?: string;
  auc_mean?: Record<string, number>;
  cv?: { block_m: number; folds: number; seed: number };
  expert_formula?: string;
  coefficients_note?: string;
  n_cells?: Record<string, number>;
}

export interface PlantSpecies {
  id: string;
  ru: string;
  kk?: string;
  latin: string;
  type: string;
  bloom: number[];
  sun: string;
  water: string;
  native: boolean;
  pollinators: string[];
  sources: string[];
  toxic?: boolean;
  toxic_note?: string;
  notes?: string;
}

export type LightCondition = 'sun' | 'partial' | 'shade';

export interface PlantsFile {
  months: number[];
  species: PlantSpecies[];
  sets: Partial<Record<LightCondition, string[]>>;
  sources: Record<string, { title: string; url: string; accessed: string; publisher?: string; what?: string }>;
  /** Наборы по профилю площадки (school, lawn, default) и свету; по 2 вида в месяц. */
  site_sets?: Record<string, Partial<Record<LightCondition, SiteSet>>>;
  site_profiles?: Record<string, string>;
  site_kind_profile?: Record<string, string>;
  avoid?: AvoidPlant[];
}

export interface SiteSet {
  profile: string;
  ids: string[];
  covered: number[];
  missing: number[];
  need: number;
  per_month: Record<string, number>;
  relaxed?: boolean;
}

export interface AvoidPlant {
  latin: string;
  ru: string;
  kk?: string;
  why_tempting?: string;
  /** Почему нельзя (если пайплайн указал). */
  why_not?: string;
  status?: string;
  sources: string[];
}

export interface Dataset {
  meta: Meta;
  patches: FeatureCollection<PatchFeature>;
  sites: FeatureCollection<SiteFeature>;
  edges: EdgesFile;
  results: ResultsFile | null;
  plants: PlantsFile | null;
  /** true, если реальных файлов нет и показана синтетическая фикстура. */
  isDemo: boolean;
  /** Точки посадки ещё грузятся (карта уже показана, оптимизатор ждёт). */
  sitesLoading?: boolean;
}
