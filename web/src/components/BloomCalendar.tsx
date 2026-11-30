import { useT } from '../i18n';
import type { Key } from '../i18n';
import type { PlantSpecies, PlantsFile } from '../lib/types';
import { linkable } from '../lib/links';
import { perMonth } from '../data/plants';

interface Props {
  plants: PlantsFile;
  ids: string[];
  /** Сколько видов должно цвести в месяц (у site_sets — 2). */
  need?: number;
}

/**
 * Календарь цветения: строка на вид, клетка на месяц. Месяц, подтверждённый для Алматы, — обычная клетка;
 * месяц только по справочникам — бледная, с подписью «не подтверждено для Алматы».
 * Внизу — сколько видов цветёт в месяц: всего и сколько из них подтверждено.
 */
export function BloomCalendar({ plants, ids, need = 1 }: Props) {
  const { t, lang } = useT();
  const byId = new Map(plants.species.map((s) => [s.id, s]));
  const list = ids.map((id) => byId.get(id)).filter((s): s is PlantSpecies => !!s);
  const months = plants.months;
  const counts = perMonth(plants, ids);
  const anyPale = list.some((s) => s.bloom_unconfirmed?.some((m) => months.includes(m)));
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
            <tr key={s.id} title={(lang === 'ru' && s.notes) || undefined}>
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
                  {!s.toxic && s.caution && (
                    <span className="bloom__tag bloom__tag--caution" title={s.caution}>
                      {t('card.caution')}
                    </span>
                  )}
                </span>
              </th>
              {months.map((m) => {
                const on = s.bloom.includes(m);
                const pale = !on && !!s.bloom_unconfirmed?.includes(m);
                return <td key={m} className={on ? 'on' : pale ? 'pale' : ''} title={pale ? t('card.unconfirmed') : undefined} />;
              })}
            </tr>
          ))}
          <tr className="bloom__total">
            <th scope="row">{t('card.coverage')}</th>
            {months.map((m) => {
              const c = counts.get(m) ?? { all: 0, confirmed: 0 };
              const cls = c.confirmed >= need ? 'on' : c.all >= need ? 'ref' : c.all > 0 ? 'part' : 'gap';
              return (
                <td key={m} className={cls} title={t('card.coverageCell', { all: c.all, confirmed: c.confirmed })}>
                  {c.all}
                </td>
              );
            })}
          </tr>
        </tbody>
      </table>
      {anyPale && (
        <p className="bloom__legend">
          <i className="bloom__sw" /> {t('card.unconfirmed')} · <i className="bloom__sw bloom__sw--ref" /> {t('card.refOnly', { need })}
        </p>
      )}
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
