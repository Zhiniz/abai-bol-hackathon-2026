import { useT } from '../i18n';
import type { Key } from '../i18n';
import type { PlantSpecies, PlantsFile } from '../lib/types';

interface Props {
  plants: PlantsFile;
  ids: string[];
  /** Сколько видов должно цвести в месяц (у site_sets — 2). */
  need?: number;
}

/** URL источника годится для ссылки, только если это не шаблон API вида {key}. */
const linkable = (url: string) => /^https?:\/\//.test(url) && !url.includes('{');

/** Календарь цветения: строка на вид, клетка на месяц; внизу — сколько видов цветёт в каждом месяце. */
export function BloomCalendar({ plants, ids, need = 1 }: Props) {
  const { t, lang } = useT();
  const byId = new Map(plants.species.map((s) => [s.id, s]));
  const list = ids.map((id) => byId.get(id)).filter((s): s is PlantSpecies => !!s);
  const months = plants.months;
  const count = (m: number) => list.filter((s) => s.bloom.includes(m)).length;
  const used = [...new Set(list.flatMap((s) => s.sources))].filter((k) => plants.sources[k]);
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
            <tr key={s.id} title={s.notes || undefined}>
              <th scope="row">
                <span className="bloom__name">{(lang === 'kk' && s.kk) || s.ru}</span>
                <span className="bloom__latin">{s.latin}</span>
                <span className="bloom__tags">
                  {s.native && <span className="bloom__tag">{t('card.native')}</span>}
                  {s.toxic && (
                    <span className="bloom__tag bloom__tag--warn" title={s.toxic_note || undefined}>
                      {t('card.toxic')}
                    </span>
                  )}
                </span>
              </th>
              {months.map((m) => (
                <td key={m} className={s.bloom.includes(m) ? 'on' : ''} />
              ))}
            </tr>
          ))}
          <tr className="bloom__total">
            <th scope="row">{t('card.coverage')}</th>
            {months.map((m) => {
              const c = count(m);
              return (
                <td key={m} className={c >= need ? 'on' : c > 0 ? 'part' : 'gap'}>
                  {c}
                </td>
              );
            })}
          </tr>
        </tbody>
      </table>
      {used.length > 0 && (
        <details className="sources">
          <summary>
            {t('card.sources')} ({used.length})
          </summary>
          <ul>
            {used.map((k) => {
              const src = plants.sources[k];
              return <li key={k}>{linkable(src.url) ? <a href={src.url} target="_blank" rel="noreferrer">{src.title}</a> : src.title}</li>;
            })}
          </ul>
        </details>
      )}
    </div>
  );
}

export { linkable };
