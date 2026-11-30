// Один источник правды для цифр сцены: счётчик, карточка места и CSV берут прирост отсюда.
//
// Посадки идут «ходами» по порядку: сначала шаги оптимизатора (цепочка — один ход из 2–3 мест),
// потом свои клумбы в том порядке, в каком их ставили. Прирост хода = индекс после хода минус индекс
// до него, оба округлены до 3 знаков, как на экране. Поэтому сумма приростов по ходам в точности
// равна приросту на счётчике: округлённый индекс сейчас минус округлённый индекс без посадок.

import type { Evaluation, PatchState } from '../lib/graph';
import { evaluateScene, placementKey } from './model';
import type { Model, Placement } from './model';

/** Округление как на экране (3 знака). */
export const round3 = (v: number) => Math.round(v * 1000) / 1000;

/** Что сделал ход: какие группы он слил. Размеры — в пятнах, площади — в м². */
export interface MoveEffect {
  /** Прирост индекса из округлённых значений (как на счётчике). */
  gain: number;
  /** Размеры слитых групп (в пятнах), по убыванию веса. */
  sizes: number[];
  /** Площади слитых групп, м² — в том же порядке. */
  areas: number[];
  /** Одна из слитых групп — основная сеть (крупнейшая до хода). */
  touchesMain: boolean;
  /** Сколько пятен получили связь: все слитые группы, кроме главной из них. */
  joined: number;
  /** Их площадь, м². */
  joinedArea: number;
  /** Прирост связной площади EC, га (docs/DATA-CONTRACT.md: √(Σ Aᶜ²) / 10 000, всегда по площадям). */
  ecGain: number;
}

export interface Move {
  /** Ключи посадок хода (placementKey). */
  keys: string[];
  /** Подписи на карте: «3» или «3а», «3б»; у своих клумб — пусто. */
  labels: string[];
  by: 'opt' | 'user';
  /** Номер шага оптимизатора. */
  step?: number;
  before: number;
  after: number;
  effect: MoveEffect;
}

export interface Ledger {
  moves: Move[];
  /** Индекс без посадок и после всех посадок (точные значения). */
  base: number;
  final: number;
  /** Прирост на счётчике: round3(final) − round3(base). */
  delta: number;
  /** Ключ посадки → подпись на карте. */
  labelOf: Map<string, string>;
  /** Ключ посадки → номер хода в moves. */
  moveOf: Map<string, number>;
}

const LETTERS = ['а', 'б', 'в', 'г'];

/** Площадь каждой компоненты пятен при пороге d (не зависит от веса пятна). */
const areaCache = new WeakMap<PatchState, Float64Array>();
export function componentAreas(m: Model, st: PatchState): Float64Array {
  let a = areaCache.get(st);
  if (!a) {
    a = new Float64Array(st.nComp);
    const feats = m.data.patches.features;
    for (let i = 0; i < st.label.length; i++) if (st.label[i] >= 0) a[st.label[i]] += feats[i].properties.area_m2;
    areaCache.set(st, a);
  }
  return a;
}

/** EC (equivalent connected area), га: √(Σ Aᶜ²) / 10 000 по группам сцены, без главного пятна нацпарка. */
export function ecHa(m: Model, st: PatchState, ev: Evaluation): number {
  const areas = componentAreas(m, st);
  const byGroup = new Map<number, number>();
  for (let c = 0; c < st.nComp; c++) byGroup.set(ev.groupOf[c], (byGroup.get(ev.groupOf[c]) ?? 0) + areas[c]);
  let sq = 0;
  for (const a of byGroup.values()) sq += a * a;
  return Math.sqrt(sq) / 10_000;
}

/**
 * Какие группы «до» слились в группу, где оказались посадки хода (индексы in after.placements).
 * before и after — оценки одной сцены без хода и с ним.
 */
export function mergeEffect(m: Model, st: PatchState, before: Evaluation, after: Evaluation, moveIdx: number[]): MoveEffect {
  const gain = round3(after.index) - round3(before.index);
  const groups = new Set<number>();
  for (const k of moveIdx) if (after.placementGroup[k] >= 0) groups.add(after.placementGroup[k]);
  const areas = componentAreas(m, st);
  const roots = new Map<number, { size: number; area: number; weight: number }>();
  for (let c = 0; c < st.nComp; c++) {
    if (!groups.has(after.groupOf[c])) continue;
    const r = before.groupOf[c];
    const cur = roots.get(r);
    if (cur) cur.area += areas[c];
    else roots.set(r, { size: before.groupSize.get(r) ?? 0, area: areas[c], weight: before.groupWeight.get(r) ?? 0 });
  }
  // Слились только группы, которые хотя бы с одной другой оказались в одной группе после хода.
  const list = [...roots.entries()].sort((a, b) => b[1].weight - a[1].weight || a[0] - b[0]);
  const touchesMain = roots.has(before.largestGroup) && list.length >= 2;
  if (list.length < 2) return { gain, sizes: [], areas: [], touchesMain: false, joined: 0, joinedArea: 0, ecGain: 0 };
  const ecGain = ecHa(m, st, after) - ecHa(m, st, before);
  const head = touchesMain ? before.largestGroup : list[0][0];
  const rest = list.filter(([r]) => r !== head);
  const ordered = [list.find(([r]) => r === head)!, ...rest];
  return {
    gain,
    sizes: ordered.map(([, v]) => v.size),
    areas: ordered.map(([, v]) => v.area),
    touchesMain,
    joined: rest.reduce((s, [, v]) => s + v.size, 0),
    joinedArea: rest.reduce((s, [, v]) => s + v.area, 0),
    ecGain,
  };
}

/** Порядок ходов: шаги оптимизатора, затем свои клумбы. placements — как в useScene (сначала opt). */
export function buildLedger(m: Model, st: PatchState, placements: Placement[]): Ledger {
  const groups: { idx: number[]; by: 'opt' | 'user'; step?: number }[] = [];
  const byStep = new Map<number, number[]>();
  placements.forEach((p, k) => {
    if (p.kind === 'site' && p.by === 'opt' && p.step !== undefined) {
      const list = byStep.get(p.step);
      if (list) list.push(k);
      else {
        const idx = [k];
        byStep.set(p.step, idx);
        groups.push({ idx, by: 'opt', step: p.step });
      }
    }
  });
  // Номер шага по порядку показа: 1..K без пропусков, даже если шаги пришли не с первого.
  groups.sort((a, b) => (a.step ?? 0) - (b.step ?? 0));
  placements.forEach((p, k) => {
    if (!(p.kind === 'site' && p.by === 'opt' && p.step !== undefined)) groups.push({ idx: [k], by: 'user' });
  });

  const order: Placement[] = [];
  const moves: Move[] = [];
  const labelOf = new Map<string, string>();
  const moveOf = new Map<string, number>();
  let prev = evaluateScene(m, st, []).evaluation;
  const base = prev.index;
  let optNo = 0;
  for (const g of groups) {
    const start = order.length;
    for (const k of g.idx) order.push(placements[k]);
    const cur = evaluateScene(m, st, order).evaluation;
    const moveIdx = g.idx.map((_, i) => start + i);
    const keys = g.idx.map((k) => placementKey(placements[k]));
    let labels: string[] = keys.map(() => '');
    if (g.by === 'opt') {
      optNo += 1;
      labels = keys.length > 1 ? keys.map((_, i) => `${optNo}${LETTERS[i] ?? i + 1}`) : [String(optNo)];
    }
    keys.forEach((key, i) => {
      labelOf.set(key, labels[i]);
      moveOf.set(key, moves.length);
    });
    moves.push({
      keys,
      labels,
      by: g.by,
      step: g.by === 'opt' ? optNo : undefined,
      before: prev.index,
      after: cur.index,
      effect: mergeEffect(m, st, prev, cur, moveIdx),
    });
    prev = cur;
  }
  return { moves, base, final: prev.index, delta: round3(prev.index) - round3(base), labelOf, moveOf };
}

/** Что даст ещё одна посадка поверх сцены (карточка площадки до того, как её поставили). */
export function previewEffect(m: Model, st: PatchState, placements: Placement[], extra: Placement): MoveEffect {
  const before = evaluateScene(m, st, placements).evaluation;
  const after = evaluateScene(m, st, [...placements, extra]).evaluation;
  return mergeEffect(m, st, before, after, [placements.length]);
}
