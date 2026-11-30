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
  // Если пайплайн дал готовые фразы (claim, note) — по-русски показываем их, по-казахски собираем из тех же чисел.
  const lines: { text: string; warn: boolean }[] = [];
  if (choice) {
    const counts = perMonth(plants, choice.ids);
    const all = [...counts];
    const gaps = all.filter(([, c]) => c.all < choice.need).map(([m]) => m);
    const refOnly = all.filter(([, c]) => c.all >= choice.need && c.confirmed < choice.need).map(([m]) => m);
    const set = choice.set;
    if (!choice.ids.length) {
      lines.push({ text: lang === 'ru' && set?.note ? set.note : t('card.emptySet'), warn: true });
    } else if (set?.claim !== undefined) {
      const covered = all.filter(([, c]) => c.all >= choice.need).map(([m]) => m);
      const confirmed = all.filter(([, c]) => c.confirmed >= choice.need).length;
      if (lang === 'ru' && set.claim) lines.push({ text: set.claim, warn: false });
      else if (covered.length)
        lines.push({
          text: t('card.claim', { from: t(`month.${covered[0]}` as Key), to: t(`month.${covered[covered.length - 1]}` as Key), n: confirmed, total: plants.months.length }),
          warn: false,
        });
      if (lang === 'ru' && set.note) lines.push({ text: set.note, warn: gaps.length > 0 });
      else {
        if (gaps.length) lines.push({ text: t(current === 'shade' ? 'card.gaps.shade' : 'card.gaps', { months: monthNames(gaps) }), warn: true });
        if (refOnly.length) lines.push({ text: t('card.refMonths', { months: monthNames(refOnly) }), warn: false });
      }
    } else {
      // Старый формат plants.json без подтверждения для Алматы.
      const thin = all.filter(([, c]) => c.all > 0 && c.all < choice.need).map(([m]) => m);
      const zero = all.filter(([, c]) => c.all === 0).map(([m]) => m);
      if (zero.length) lines.push({ text: t(current === 'shade' ? 'card.gaps.shade' : 'card.gaps', { months: monthNames(zero) }), warn: true });
      else if (thin.length) lines.push({ text: t('card.thin', { months: monthNames(thin) }), warn: false });
      else lines.push({ text: t(choice.need > 1 ? 'card.coverageNeed' : 'card.coverageOne', { need: choice.need }), warn: false });
    }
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
            {choice.ids.length > 0 && <BloomCalendar plants={plants} ids={choice.ids} need={choice.need} />}
            {lines.map((l) => (
              <p key={l.text} className={`fineprint ${l.warn ? 'warn' : ''}`}>
                {l.text}
              </p>
            ))}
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
