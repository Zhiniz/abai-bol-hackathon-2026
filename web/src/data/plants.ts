// Какой набор растений показать для места: по профилю площадки (школа, газон, остальное) и свету.

import type { LightCondition, PlantsFile } from '../lib/types';

export const LIGHTS: LightCondition[] = ['sun', 'partial', 'shade'];

export interface PlantChoice {
  profile: string;
  ids: string[];
  need: number;
  missing: number[];
}

/** Профиль набора для типа площадки. Своя клумба (kind = null) — как у школы: её чаще всего ставят у школы,
 *  а в школьном наборе нет ядовитых видов. */
export function profileFor(plants: PlantsFile, kind: string | null): string {
  if (kind === null) return plants.site_sets?.school ? 'school' : 'default';
  return plants.site_kind_profile?.[kind] || 'default';
}

/** Набор для места. У школ и детсадов ядовитые виды убираем (пайплайн их уже исключает, это страховка). */
export function plantChoice(plants: PlantsFile, kind: string | null, light: LightCondition): PlantChoice | null {
  const profile = profileFor(plants, kind);
  const set = plants.site_sets?.[profile]?.[light];
  const toxic = new Set(plants.species.filter((s) => s.toxic).map((s) => s.id));
  const safe = (ids: string[]) => (profile === 'school' ? ids.filter((id) => !toxic.has(id)) : ids);
  if (set) return { profile, ids: safe(set.ids), need: set.need ?? 1, missing: set.missing ?? [] };
  const ids = plants.sets[light] && safe(plants.sets[light]);
  return ids?.length ? { profile, ids, need: 1, missing: [] } : null;
}

export function lightsFor(plants: PlantsFile, kind: string | null): LightCondition[] {
  return LIGHTS.filter((l) => (plantChoice(plants, kind, l)?.ids.length ?? 0) > 0);
}

/** Сколько видов набора цветёт в каждый месяц сезона. */
export function perMonth(plants: PlantsFile, ids: string[]): Map<number, number> {
  const byId = new Map(plants.species.map((s) => [s.id, s]));
  const out = new Map<number, number>();
  for (const m of plants.months) out.set(m, ids.filter((id) => byId.get(id)?.bloom.includes(m)).length);
  return out;
}
