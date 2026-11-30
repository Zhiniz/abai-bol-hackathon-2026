import { useState } from 'react';
import { useT } from '../i18n';
import type { Key } from '../i18n';
import { BloomCalendar, linkable } from './BloomCalendar';
import { lightsFor, plantChoice } from '../data/plants';
import type { LightCondition, PlantsFile } from '../lib/types';

interface Props {
  plants: PlantsFile | null;
  kind: string | null;
  isDemo: boolean;
}

const AVOID_SHOWN = 4;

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
  const profileNote = choice ? plants.site_profiles?.[choice.profile] : undefined;
  const avoid = (plants.avoid ?? []).slice(0, AVOID_SHOWN);
  const monthNames = (ms: number[]) => ms.map((m) => t(`month.${m}` as Key)).join(', ');
  return (
    <>
      <section className="card__plants">
        <h3 className="section-title">{t('card.plants')}</h3>
        {profileNote && <p className="card__line">{profileNote}</p>}
        {choice ? (
          <>
            <div className="seg" role="tablist">
              {lights.map((l) => (
                <button key={l} type="button" role="tab" aria-selected={current === l} className={current === l ? 'is-on' : ''} onClick={() => setLight(l)}>
                  {t(`card.light.${l}` as Key)}
                </button>
              ))}
            </div>
            <p className="fineprint">{t('card.light.note')}</p>
            <BloomCalendar plants={plants} ids={choice.ids} need={choice.need} />
            {choice.need > 1 && <p className="fineprint">{t('card.coverageNeed', { need: choice.need })}</p>}
            {choice.missing.length > 0 && <p className="fineprint warn">{t('card.missing', { months: monthNames(choice.missing) })}</p>}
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
          <ul className="avoid">
            {avoid.map((a) => (
              <li key={a.latin}>
                <strong>{(lang === 'kk' && a.kk) || a.ru}</strong> <i>{a.latin}</i>
                {a.why_tempting && (
                  <span className="muted">
                    {' '}
                    — {t('card.avoid.why')}: {a.why_tempting}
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
