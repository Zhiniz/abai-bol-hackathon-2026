// Типы файлов из web/public/data/ — точное отражение docs/DATA-CONTRACT.md.

export type LonLat = [number, number];
export type Ring = LonLat[];
export type PolygonCoords = Ring[];

export interface Meta {
  bbox: { south: number; west: number; north: number; east: number };
  origin: { lat0: number; lon0: number };
  osm_snapshot: string;
  /** Убрано из файлов ради побайтной воспроизводимости; оставлено необязательным для старых файлов. */
  built_at?: string;
  scenarios_m?: number[];
  field_check?: Record<string, number>;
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
  /** Пригодность клетки модели, где стоит точка, 0..1 (ранг среди клеток рамки). */
  suit?: number | null;
  /** Полевая проверка по спутниковому снимку; «bad» — точка не кандидат. */
  check?: SiteCheck | null;
}

export interface SiteCheck {
  verdict: 'ok' | 'bad' | 'unclear' | string;
  note?: string | null;
  /** Путь к снимку в репозитории: docs/media/field/site-N.jpg. */
  img?: string | null;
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
  /** EC до посадок, га. */
  ec_ha_before?: number;
  /** Итог отдельного жадного прогона с бюджетом ровно N точек (N = 5, 10, 20). */
  budget?: Record<string, BudgetJson>;
}

export interface BudgetJson {
  index: number;
  n_sites: number;
  sites: number[];
  suit?: (number | null)[];
  ec_ha?: number;
}

/** Разрыв, который клумбой не закрыть (results.json → unbridgeable[d]). */
export interface GapJson {
  patches: number;
  area_ha: number;
  main_patches: number;
  gap_m: number;
  /** [пятно главной группы, пятно этой группы] на концах разрыва. */
  pair: [number, number];
  mid: LonLat;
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
  /** Те же сценарии с весом «площадь × пригодность»; null, если модели нет. */
  scenarios_quality?: Record<string, ScenarioJson> | null;
  /** Устойчивость к порогу: stability["300"][id точки] = при скольких порогах из {250, 300, 350} м точка (или соседняя) в топ-20. */
  stability?: Record<string, Record<string, number>>;
  /** Разрывы, которые клумбой не закрыть, по порогам. */
  unbridgeable?: Record<string, GapJson[]>;
}

export interface SuitabilityFile {
  cell_m: number;
  cells: [number, number, number][];
  model: string;
  auc_cv: number;
  auc_baseline: number;
  run_at?: string;
  baseline?: string;
  auc_mean?: Record<string, number>;
  cv?: { block_m: number; folds: number; seed: number; buffer_m?: number };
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
  /** Месяцы цветения, подтверждённые для Алматы. */
  bloom: number[];
  /** Сроки по источникам (Сент-Луис, Великобритания, фото области). */
  bloom_sources?: number[];
  /** Месяцы из источников, не подтверждённые для Алматы: бледные клетки календаря. */
  bloom_unconfirmed?: number[];
  bloom_status?: Record<string, string>;
  /** Слабая токсичность или раздражение кожи — мягкое предупреждение. */
  caution?: string;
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
  /** Набор по умолчанию: ≥ 2 видов в месяц и больше групп опылителей. */
  sets_default?: Partial<Record<LightCondition, string[]>>;
  phenology?: { rule?: string; source?: string };
}

export interface SiteSet {
  profile: string;
  ids: string[];
  /** По объединению «подтверждено ∪ справочники» (для тени — строго). */
  covered: number[];
  missing: number[];
  need: number;
  per_month: Record<string, number>;
  relaxed?: boolean;
  covered_confirmed?: number;
  covered_reference?: number;
  covered_confirmed_months?: number[];
  per_month_confirmed?: Record<string, number>;
  reference_used?: boolean;
  caution_ids?: string[];
  /** Готовая честная фраза для карточки. */
  claim?: string;
  /** Что не так: месяцы только по справочникам или не закрытые вовсе. */
  note?: string;
  minimum?: { ids: string[]; covered: number[]; missing: number[]; need: number };
}

export interface AvoidPlant {
  latin: string;
  ru: string;
  kk?: string;
  why_tempting?: string;
  /** Почему нельзя: статус по «Чёрной книге» и чем вредит. */
  why_not?: string;
  /** Статус агрессивности 1–4 по книге. */
  status?: number | string;
  pages?: string;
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
