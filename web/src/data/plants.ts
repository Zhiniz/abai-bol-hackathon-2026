// Какой набор растений показать для места: по профилю площадки (школа, газон, остальное) и свету.

import type { LightCondition, PlantsFile } from '../lib/types';

export const LIGHTS: LightCondition[] = ['sun', 'partial', 'shade'];

export interface PlantChoice {
  profile: string;
  ids: string[];
  need: number;
  missing: number[];
}

export function profileFor(plants: PlantsFile, kind: string | null): string {
  return (kind && plants.site_kind_profile?.[kind]) || 'default';
}

/** Набор для места. У школ и детсадов ядовитые виды убираем (пайплайн их уже исключает, это страховка). */
export function plantChoice(plants: PlantsFile, kind: string | null, light: LightCondition): PlantChoice | null {
  const profile = profileFor(plants, kind);
  const set = plants.site_sets?.[profile]?.[light];
  const toxic = new Set(plants.species.filter((s) => s.toxic).map((s) => s.id));
  if (set) {
    const ids = profile === 'school' ? set.ids.filter((id) => !toxic.has(id)) : set.ids;
    return { profile, ids, need: set.need ?? 1, missing: set.missing ?? [] };
  }
  const ids = plants.sets[light];
  return ids?.length ? { profile, ids, need: 1, missing: [] } : null;
}

export function lightsFor(plants: PlantsFile, kind: string | null): LightCondition[] {
  return LIGHTS.filter((l) => (plantChoice(plants, kind, l)?.ids.length ?? 0) > 0);
}
