import { useEffect } from 'react';
import { fmt, ha, patchesWord, useT } from '../i18n';
import type { GapJson } from '../lib/types';

interface Props {
  gap: GapJson;
  d: number;
  onClose: () => void;
}

/** Карточка разрыва, который клумбой не закрыть: здесь нужен зелёный коридор вдоль улицы (рекомендация городу). */
export function GapCard({ gap, d, onClose }: Props) {
  const { t, lang } = useT();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  const [lon, lat] = gap.mid;
  const osm = `https://www.openstreetmap.org/?mlat=${lat.toFixed(5)}&mlon=${lon.toFixed(5)}#map=17/${lat.toFixed(5)}/${lon.toFixed(5)}`;
  return (
    <article className="card card--gap" aria-labelledby="gap-title">
      <header className="card__head">
        <div>
          <div className="card__kind">
            <span className="card__step card__step--gap">{t('gap.kicker')}</span>
          </div>
          <h2 className="card__title" id="gap-title">
            {t('gap.title', { m: fmt(gap.gap_m) })}
          </h2>
          <div className="card__meta">
            <span>{t('gap.meta', { n: patchesWord(gap.patches, lang), ha: ha(gap.area_ha * 10_000) })}</span>
          </div>
        </div>
        <button type="button" className="icon-btn" onClick={onClose} aria-label={t('card.close')}>
          ×
        </button>
      </header>
      <section>
        <p className="card__big">{t('gap.body', { m: fmt(gap.gap_m), main: patchesWord(gap.main_patches, lang), n: patchesWord(gap.patches, lang), ha: ha(gap.area_ha * 10_000) })}</p>
        <p className="card__line">{t('gap.why', { d })}</p>
      </section>
      <section>
        <h3 className="section-title">{t('gap.todo.t')}</h3>
        <p className="card__line">{t('gap.todo', { m: fmt(Math.ceil(gap.gap_m / 10) * 10) })}</p>
        <p className="fineprint">{t('gap.note')}</p>
      </section>
      <footer className="card__foot">
        <a className="link" href={osm} target="_blank" rel="noreferrer">
          {t('card.osm')} ↗
        </a>
      </footer>
    </article>
  );
}
