import { fmt, kindLabel, patchesWord, useT } from '../i18n';
import { PlantsBlock } from './PlantsBlock';
import type { LonLat, PlantsFile, SiteProps } from '../lib/types';

export interface CardInfo {
  key: string;
  site: SiteProps | null; // null — своя клумба
  lonLat: LonLat;
  placed: boolean;
  /** Можно убрать: своя клумба (выбор оптимизатора убирается кнопкой «Очистить»). */
  removable: boolean;
  step?: number;
  chainSize?: number;
  effect: { gain: number; sizes: number[]; touchesMain: boolean; joined: number };
  d: number;
}

interface Props {
  info: CardInfo;
  plants: PlantsFile | null;
  isDemo: boolean;
  onAdd: () => void;
  onRemove: () => void;
  onClose: () => void;
}

export function SiteCard({ info, plants, isDemo, onAdd, onRemove, onClose }: Props) {
  const { t, lang } = useT();
  const { site, effect } = info;
  const title = site ? site.name || t('card.noName') : t('card.custom');
  const osmUrl = site
    ? `https://www.openstreetmap.org/${site.osm}`
    : `https://www.openstreetmap.org/?mlat=${info.lonLat[1].toFixed(5)}&mlon=${info.lonLat[0].toFixed(5)}#map=18/${info.lonLat[1].toFixed(5)}/${info.lonLat[0].toFixed(5)}`;
  const others = effect.sizes.slice(1);
  const joinsSomething = effect.sizes.length >= 2;

  return (
    <article className="card" aria-label={title}>
      <header className="card__head">
        <div>
          <div className="card__kind">
            {info.step ? <span className="card__step">{t('card.step', { k: info.step })}</span> : null}
            {site ? kindLabel(t, site.kind) : t('legend.bed')}
          </div>
          <h2 className="card__title">{title}</h2>
          <div className="card__meta">
            {site ? site.address || t('card.noAddress') : `${info.lonLat[1].toFixed(5)}, ${info.lonLat[0].toFixed(5)}`}
            {site && site.area_m2 > 0 && (
              <>
                {' · '}
                {site.part_m2 && site.part_m2 < site.area_m2
                  ? t('card.part', { part: `${fmt(site.part_m2)} м²`, area: fmt(site.area_m2) })
                  : `${t('card.area')} ${fmt(site.area_m2)} м²`}
              </>
            )}
          </div>
        </div>
        <button type="button" className="icon-btn" onClick={onClose} aria-label={t('card.close')}>
          ×
        </button>
      </header>

      <section className="card__why">
        <h3 className="section-title">{t('card.why')}</h3>
        {joinsSomething ? (
          <>
            <p className="card__big">
              {effect.touchesMain
                ? t('card.joinsMain', { n: patchesWord(effect.joined, lang) })
                : t('card.joinsGroups', { sizes: effect.sizes.map((s) => patchesWord(s, lang)).join(' + ') })}
            </p>
            <p className="card__line">
              {t('card.groupsLine', { sizes: [effect.sizes[0], ...others].map((s) => fmt(s)).join(' + ') })} ·{' '}
              {t('card.gain')} <strong className="gain">+{fmt(effect.gain, 3)}</strong>
            </p>
          </>
        ) : (
          <p className="card__line">{t('card.joinsNothing', { d: info.d })}</p>
        )}
        {info.chainSize && info.chainSize > 1 ? <p className="card__chain">{t('card.chainOf', { k: info.chainSize })}</p> : null}
      </section>

      <PlantsBlock plants={plants} kind={site ? site.kind : null} isDemo={isDemo} />

      <footer className="card__foot">
        {info.removable && (
          <button type="button" className="btn btn--ghost" onClick={onRemove}>
            {t('card.remove')}
          </button>
        )}
        {!info.placed && (
          <button type="button" className="btn btn--honey" onClick={onAdd}>
            {t('card.add')}
          </button>
        )}
        <a className="link" href={osmUrl} target="_blank" rel="noreferrer">
          {t('card.osm')} ↗
        </a>
      </footer>
    </article>
  );
}
