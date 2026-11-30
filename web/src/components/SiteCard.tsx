import { useEffect } from 'react';
import { fmt, ha, kindLabel, patchesWord, useT } from '../i18n';
import { PlantsBlock } from './PlantsBlock';
import { isStable, siteAddress, siteTitle } from '../data/describe';
import type { MoveEffect } from '../data/ledger';
import type { LonLat, PlantsFile, SiteProps } from '../lib/types';

export interface CardInfo {
  key: string;
  site: SiteProps | null; // null — своя клумба
  lonLat: LonLat;
  placed: boolean;
  /** Можно убрать: своя клумба (выбор оптимизатора убирается кнопкой «Очистить»). */
  removable: boolean;
  /** Подпись места на карте: «3» или «3а». */
  label?: string;
  /** Подписи всех мест цепочки, если место — часть цепочки. */
  chain?: string[];
  effect: MoveEffect;
  /** Расстояния до ближайших краёв групп, которые место соединяет (коридоры), м. */
  corridors: number[];
  /** Эквивалентная связная площадь после шага, га — из пайплайна, если есть. */
  ecHa?: number;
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
  const title = siteTitle(t, site);
  const addr = site ? siteAddress(t, site) : null;
  const osmUrl = site
    ? `https://www.openstreetmap.org/${site.osm}`
    : `https://www.openstreetmap.org/?mlat=${info.lonLat[1].toFixed(5)}&mlon=${info.lonLat[0].toFixed(5)}#map=18/${info.lonLat[1].toFixed(5)}/${info.lonLat[0].toFixed(5)}`;
  const joins = effect.sizes.length >= 2;
  const check = site?.check;

  // Esc закрывает карточку.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <article className="card" aria-labelledby="card-title">
      <header className="card__head">
        <div>
          <div className="card__kind">
            {info.label ? <span className="card__step">{t('card.place', { k: info.label })}</span> : null}
            {site ? kindLabel(t, site.kind) : t('card.customKind')}
          </div>
          <h2 className="card__title" id="card-title">
            {title}
          </h2>
          <div className="card__meta">
            {addr?.text && <span>{addr.text}</span>}
            {site && site.area_m2 > 0 && (
              <span>
                {site.part_m2 && site.part_m2 < site.area_m2
                  ? t('card.part', { part: fmt(site.part_m2), area: fmt(site.area_m2) })
                  : t('card.area', { area: fmt(site.area_m2) })}
              </span>
            )}
            {!site && <span>{`${info.lonLat[1].toFixed(5)}, ${info.lonLat[0].toFixed(5)}`}</span>}
          </div>
          {addr?.note && <div className="card__src">{addr.note}</div>}
          {(isStable(site) || check) && (
            <div className="card__badges">
              {isStable(site) && (
                <span className="badge badge--leaf" title={t('card.stable.note')}>
                  {t('card.stable')}
                </span>
              )}
              {check?.verdict === 'ok' && (
                <span className="badge badge--leaf" title={check.note || undefined}>
                  ✓ {t('card.check.ok')}
                </span>
              )}
              {check && check.verdict !== 'ok' && (
                <span className={`badge ${check.verdict === 'bad' ? 'badge--warn' : 'badge--muted'}`}>
                  {check.verdict === 'bad' ? t('card.check.bad') : t('card.check.unclear')}
                  {check.note ? `: ${check.note}` : ''}
                </span>
              )}
            </div>
          )}
        </div>
        <button type="button" className="icon-btn" onClick={onClose} aria-label={t('card.close')}>
          ×
        </button>
      </header>

      <section className="card__why">
        <h3 className="section-title">{info.placed ? t('card.why') : t('card.whyIf')}</h3>
        {joins ? (
          <>
            <p className="card__big">
              {effect.touchesMain
                ? t('card.joinsMain', { n: patchesWord(effect.joined, lang), ha: ha(effect.joinedArea) })
                : t('card.joinsGroups', { sizes: effect.sizes.map((s) => patchesWord(s, lang)).join(t('card.and')), ha: ha(effect.areas.reduce((a, b) => a + b, 0)) })}
            </p>
            <p className="card__line">
              {info.chain && info.chain.length > 1 ? t('card.gainChain', { list: info.chain.join('–') }) : t('card.gain')}{' '}
              <strong className="gain">+{fmt(effect.gain, 3)}</strong>
              {info.ecHa !== undefined && <span className="muted"> · {t('card.ec', { ha: fmt(info.ecHa, 1) })}</span>}
            </p>
          </>
        ) : (
          <p className="card__line">{t('card.joinsNothing', { d: info.d })}</p>
        )}
        {info.chain && info.chain.length > 1 ? <p className="card__chain">{t('card.chainOf', { list: info.chain.join(', ') })}</p> : null}
        {info.corridors.length > 0 && (
          <p className="card__corr">
            <i className="sw sw--corr" aria-hidden="true" /> {t('card.corridors', { list: info.corridors.map((m) => fmt(Math.round(m))).join(', ') })}
          </p>
        )}
        {site?.suit != null && <p className="card__line">{t('card.suit', { p: fmt(Math.round(site.suit * 100)) })}</p>}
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
