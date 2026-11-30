import { useState } from 'react';
import { useT } from '../i18n';
import type { Key } from '../i18n';
import { BloomCalendar } from './BloomCalendar';
import { linkable } from '../lib/links';
import { lightsFor, perMonth, plantChoice } from '../data/plants';
import type { AvoidPlant, LightCondition, PlantsFile } from '../lib/types';

interface Props {
  plants: PlantsFile | null;
  /** Тип площадки; null — своя клумба (набор как для школы). */
  kind: string | null;
  isDemo: boolean;
}

const AVOID_SHOWN = 4;
/** Источник «Чёрная книга Алматинской области» в plants.json. */
const BLACK_BOOK = 'S07';

/** «Что посадить»: набор по профилю площадки и свету, календарь цветения и блок «Не сажать». */
export function PlantsBlock({ plants, kind, isDemo }: Props) {
  const { t, lang } = useT();
  const [light, setLight] = useState<LightCondition>('sun');
  if (!plants) {
    return (
      <section className="card__plants">
        <h3 className="section-title">{t('card.plants')}</h3>
        <p className="card__line">{t('card.plants.none')}</p>
      </section>
    );
  }
  const lights = lightsFor(plants, kind);
  const current = lights.includes(light) ? light : lights[0];
  const choice = current ? plantChoice(plants, kind, current) : null;
  const profileNote = !choice
    ? undefined
    : kind === null
      ? t('profile.custom')
      : lang === 'kk'
        ? t(`profile.${choice.profile}` as Key)
        : plants.site_profiles?.[choice.profile];
  const avoid = (plants.avoid ?? []).slice(0, AVOID_SHOWN);
  const monthNames = (ms: number[]) => ms.map((m) => t(`month.${m}` as Key)).join(', ');

  // Текст под календарём — по тому, что реально цветёт в выбранном наборе на этой вкладке.
  let summary: { text: string; warn: boolean } | null = null;
  if (choice) {
    const counts = perMonth(plants, choice.ids);
    const gaps = [...counts].filter(([, c]) => c === 0).map(([m]) => m);
    const thin = [...counts].filter(([, c]) => c > 0 && c < choice.need).map(([m]) => m);
    if (gaps.length)
      summary = { text: current === 'shade' ? t('card.gaps.shade', { months: monthNames(gaps) }) : t('card.gaps', { months: monthNames(gaps) }), warn: true };
    else if (thin.length) summary = { text: t('card.thin', { months: monthNames(thin) }), warn: false };
    else summary = { text: t(choice.need > 1 ? 'card.coverageNeed' : 'card.coverageOne', { need: choice.need }), warn: false };
  }

  // Причина «почему нет»: своя у вида (why_not), иначе — по источнику. Общую для всех причину пишем один раз.
  const why = (a: AvoidPlant) => {
    if (lang === 'ru' && a.why_not) return a.why_not;
    return a.sources.includes(BLACK_BOOK) ? t('card.avoid.blackBook') : t('card.avoid.invasive');
  };
  const reasons = new Set(avoid.map(why));
  const common = reasons.size === 1 ? [...reasons][0] : null;

  return (
    <>
      <section className="card__plants">
        <h3 className="section-title">{t('card.plants')}</h3>
        {profileNote && <p className="card__line">{profileNote}</p>}
        {choice ? (
          <>
            <div className="seg" role="tablist" aria-label={t('card.light')}>
              {lights.map((l) => (
                <button key={l} type="button" role="tab" aria-selected={current === l} className={current === l ? 'is-on' : ''} onClick={() => setLight(l)}>
                  {t(`card.light.${l}` as Key)}
                </button>
              ))}
            </div>
            <p className="fineprint">{t('card.light.note')}</p>
            <BloomCalendar plants={plants} ids={choice.ids} need={choice.need} />
            {summary && <p className={`fineprint ${summary.warn ? 'warn' : ''}`}>{summary.text}</p>}
            {choice.profile === 'school' && <p className="fineprint">{t('card.toxicHidden')}</p>}
            {isDemo && <p className="fineprint warn">{t('demo.note')}</p>}
          </>
        ) : (
          <p className="card__line">{t('card.plants.none')}</p>
        )}
      </section>
      {avoid.length > 0 && (
        <section className="card__avoid">
          <h3 className="section-title">{t('card.avoid')}</h3>
          {common && (
            <p className="card__line">
              {t('card.avoid.whyAll')}: {common}.
            </p>
          )}
          <ul className="avoid">
            {avoid.map((a) => (
              <li key={a.latin}>
                <strong>{(lang === 'kk' && a.kk) || a.ru}</strong> <i>{a.latin}</i>
                {!common && (
                  <span className="muted">
                    {' '}
                    — {t('card.avoid.why')}: {why(a)}
                  </span>
                )}
              </li>
            ))}
          </ul>
          <p className="fineprint">
            {t('card.avoid.note')}{' '}
            {[...new Set(avoid.flatMap((a) => a.sources))]
              .map((k) => plants.sources[k])
              .filter(Boolean)
              .map((src, i) => (
                <span key={src.title}>
                  {i > 0 && '; '}
                  {linkable(src.url) ? (
                    <a href={src.url} target="_blank" rel="noreferrer">
                      {src.title}
                    </a>
                  ) : (
                    src.title
                  )}
                </span>
              ))}
          </p>
        </section>
      )}
    </>
  );
}
