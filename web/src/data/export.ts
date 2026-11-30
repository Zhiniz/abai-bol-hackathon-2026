import { downloadText, toCsv } from '../lib/csv';
import type { PatchState } from '../lib/graph';
import { kindLabel, makeT } from '../i18n';
import { placementEffect, placementKey, placementLonLat } from './model';
import type { Model, Placement } from './model';
import { plantChoice } from './plants';

/** CSV с выбранными местами: координаты, тип, адрес, набор растений для солнечного участка. */
export function exportCsv(model: Model, placements: Placement[], stepOf: Map<string, number>, state: PatchState) {
  const t = makeT('ru');
  const plants = model.data.plants;
  const names = plants ? new Map(plants.species.map((s) => [s.id, `${s.ru} (${s.latin})`])) : null;
  const rows = placements.map((p, k) => {
    const [lon, lat] = placementLonLat(model, p);
    const site = p.kind === 'site' ? model.data.sites.features[p.site].properties : null;
    const effect = placementEffect(model, state, placements, k);
    return {
      lat,
      lon,
      type: site ? kindLabel(t, site.kind) : t('card.custom'),
      name: site?.name ?? '',
      address: site?.address ?? '',
      plants: names ? (plantChoice(plants!, site?.kind ?? null, 'sun')?.ids ?? []).map((id) => names.get(id) ?? id).join(', ') : '',
      osm: site ? `https://www.openstreetmap.org/${site.osm}` : '',
      step: String(stepOf.get(placementKey(p)) ?? ''),
      gain: effect.gain.toFixed(4),
    };
  });
  const suffix = model.data.isDemo ? '-demo' : '';
  downloadText(`aracity-d${state.d}${suffix}.csv`, toCsv(rows));
}
