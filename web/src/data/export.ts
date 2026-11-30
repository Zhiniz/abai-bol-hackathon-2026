import { downloadText, toCsv } from '../lib/csv';
import type { CsvRow } from '../lib/csv';
import type { PatchState } from '../lib/graph';
import { fmt, kindLabel, makeT } from '../i18n';
import { placementKey, placementLonLat } from './model';
import type { Model, Placement } from './model';
import type { Ledger } from './ledger';
import { round3 } from './ledger';
import { plantChoice } from './plants';
import { siteTitle } from './describe';

/**
 * Строки CSV из того же реестра, что счётчик и карточки: прирост хода стоит в первой строке хода
 * (у цепочки — один на всю цепочку), строка «итого» = прирост на счётчике.
 */
export function csvRows(model: Model, placements: Placement[], ledger: Ledger): CsvRow[] {
  const t = makeT('ru');
  const plants = model.data.plants;
  const names = plants ? new Map(plants.species.map((s) => [s.id, `${s.ru} (${s.latin})`])) : null;
  const byKey = new Map(placements.map((p) => [placementKey(p), p]));
  const rows: CsvRow[] = [];
  for (const move of ledger.moves) {
    move.keys.forEach((key, i) => {
      const p = byKey.get(key);
      if (!p) return;
      const [lon, lat] = placementLonLat(model, p);
      const site = p.kind === 'site' ? model.data.sites.features[p.site].properties : null;
      const note: string[] = [];
      const chain = move.labels.join('–');
      if (move.keys.length > 1) note.push(i === 0 ? `цепочка ${chain}: прирост на всю цепочку` : `цепочка ${chain}: прирост в строке ${move.labels[0]}`);
      if (site?.address_src === 'nominatim') note.push('адрес — ближайший по Nominatim');
      rows.push({
        place: move.labels[i] || 'своя клумба',
        type: site ? kindLabel(t, site.kind) : t('card.customKind'),
        name: siteTitle(t, site),
        address: site?.address ?? '',
        lat,
        lon,
        plants: names && plants ? (plantChoice(plants, site?.kind ?? null, 'sun')?.ids ?? []).map((id) => names.get(id) ?? id).join(', ') : '',
        osm: site ? `https://www.openstreetmap.org/${site.osm}` : '',
        gain: i === 0 ? fmt(move.effect.gain, 3) : '',
        note: note.join('; '),
      });
    });
  }
  rows.push({
    place: 'итого',
    type: '',
    name: `индекс ${fmt(round3(ledger.base), 3)} → ${fmt(round3(ledger.final), 3)}`,
    address: '',
    lat: null,
    lon: null,
    plants: '',
    osm: '',
    gain: fmt(ledger.delta, 3),
    note: 'сумма приростов по местам = прирост на счётчике',
  });
  return rows;
}

export function exportCsv(model: Model, placements: Placement[], ledger: Ledger, state: PatchState) {
  const suffix = model.data.isDemo ? '-demo' : '';
  downloadText(`aracity-d${state.d}-${model.weighting}${suffix}.csv`, toCsv(csvRows(model, placements, ledger)));
}
