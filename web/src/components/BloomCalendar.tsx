import { useT } from '../i18n';
import type { Key } from '../i18n';
import type { PlantSpecies, PlantsFile } from '../lib/types';

interface Props {
  plants: PlantsFile;
  ids: string[];
}

/** Календарь цветения: строка на вид, клетка на месяц; внизу — «цветёт хоть что-то». */
export function BloomCalendar({ plants, ids }: Props) {
  const { t, lang } = useT();
  const byId = new Map(plants.species.map((s) => [s.id, s]));
  const list = ids.map((id) => byId.get(id)).filter((s): s is PlantSpecies => !!s);
  const months = plants.months;
  const covered = new Set(list.flatMap((s) => s.bloom));
  const usedSources = [...new Set(list.flatMap((s) => s.sources))].filter((k) => plants.sources[k]);
  return (
    <div className="bloom">
      <table className="bloom__table">
        <thead>
          <tr>
            <th scope="col" />
            {months.map((m) => (
              <th key={m} scope="col">
                {t(`month.${m}` as Key)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {list.map((s) => (
            <tr key={s.id}>
              <th scope="row">
                <span className="bloom__name">{(lang === 'kk' && s.kk) || s.ru}</span>
                <span className="bloom__latin">{s.latin}</span>
                {s.native && <span className="bloom__tag">{t('card.native')}</span>}
              </th>
              {months.map((m) => (
                <td key={m} className={s.bloom.includes(m) ? 'on' : ''} />
              ))}
            </tr>
          ))}
          <tr className="bloom__total">
            <th scope="row">{t('card.coverage')}</th>
            {months.map((m) => (
              <td key={m} className={covered.has(m) ? 'on' : 'gap'} />
            ))}
          </tr>
        </tbody>
      </table>
      {usedSources.length > 0 && (
        <p className="fineprint">
          {usedSources.map((k, i) => (
            <span key={k}>
              {i > 0 && ' · '}
              <a href={plants.sources[k].url} target="_blank" rel="noreferrer">
                {plants.sources[k].title}
              </a>
            </span>
          ))}
        </p>
      )}
    </div>
  );
}
