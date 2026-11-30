import { useEffect } from 'react';
import { fmt, fmtDate, patchesWord, useT } from '../i18n';
import type { Key } from '../i18n';
import { LINKS } from '../lib/links';
import type { Meta, SuitabilityFile } from '../lib/types';

export type InfoKind = 'how' | 'data';

interface Props {
  kind: InfoKind;
  meta: Meta;
  isDemo: boolean;
  suitability: SuitabilityFile | null;
  /** Пятен в расчёте (без нацпарка). */
  nActive: number;
  /** Есть ли вес «по качеству». */
  hasQuality?: boolean;
  onClose: () => void;
}

const ext = { target: '_blank', rel: 'noreferrer' } as const;

export function InfoModal({ kind, meta, isDemo, suitability, nActive, hasQuality, onClose }: Props) {
  const { t } = useT();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <div className="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title" onClick={onClose}>
      <div className="modal__box" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="icon-btn modal__close" onClick={onClose} aria-label={t('close')}>
          ×
        </button>
        {kind === 'how' ? (
          <How suitability={suitability} hasQuality={!!hasQuality} />
        ) : (
          <Data meta={meta} isDemo={isDemo} suitability={suitability} nActive={nActive} />
        )}
      </div>
    </div>
  );
}

function Item({ n }: { n: number }) {
  const { t } = useT();
  return (
    <li>
      <strong>{t(`how.${n}.t` as Key)}</strong> {t(`how.${n}.b` as Key)}
    </li>
  );
}

function How({ suitability, hasQuality }: { suitability: SuitabilityFile | null; hasQuality: boolean }) {
  const { t } = useT();
  return (
    <div className="prose">
      <h2 id="modal-title">{t('how.title')}</h2>
      <ol className="how">
        <Item n={1} />
        <Item n={2} />
        <li>
          <strong>{t('how.3.t')}</strong> {t('how.3.b')} {hasQuality && t('how.3.q')}
        </li>
        <Item n={4} />
        <Item n={5} />
        <Item n={6} />
        <Item n={7} />
        {suitability && <SuitabilityItem s={suitability} />}
        <Item n={9} />
      </ol>
      <p className="fineprint">
        {t('how.foot')}{' '}
        <a href={LINKS.repo} {...ext}>
          {t('how.repo')}
        </a>
        .
      </p>
    </div>
  );
}

function Data({ meta, isDemo, suitability, nActive }: { meta: Meta; isDemo: boolean; suitability: SuitabilityFile | null; nActive: number }) {
  const { t, lang } = useT();
  const c = meta.counts ?? {};
  const total = c.patches ?? 0;
  return (
    <div className="prose">
      <h2 id="modal-title">{t('data.title')}</h2>
      {isDemo && <p className="warn">{t('data.demo')}</p>}
      <h3>{t('data.sources')}</h3>
      <ul>
        <li>
          <a href={LINKS.osm} {...ext}>
            <strong>OpenStreetMap</strong>
          </a>{' '}
          {t('data.osm')}{' '}
          <a href={LINKS.odbl} {...ext}>
            ODbL
          </a>
          . {t('data.osmDates', { snap: fmtDate(meta.osm_snapshot, lang) })}
        </li>
        <li>
          {t('data.counts', {
            total: patchesWord(total, lang),
            active: fmt(nActive),
            sites: fmt(c.sites ?? 0),
            s: meta.bbox.south,
            n: meta.bbox.north,
            w: meta.bbox.west,
            e: meta.bbox.east,
          })}
        </li>
        <li>
          <a href={LINKS.gbif} {...ext}>
            <strong>GBIF.org</strong>
          </a>{' '}
          {t('data.gbif')} {suitability?.run_at && suitability.model !== 'synthetic' && t('data.gbifRun', { date: fmtDate(suitability.run_at, lang) })}
        </li>
        <li>{t('data.addr')}</li>
        <li>{t('data.basemap')}</li>
        <li>{t('data.flight')}</li>
        <li>
          {t('data.code')}{' '}
          <a href={LINKS.repo} {...ext}>
            GitHub
          </a>
          .
        </li>
      </ul>
      <h3>{t('data.limits')}</h3>
      <ul>
        {([1, 2, 3, 4, 5, 6, 7] as const).map((k) => (
          <li key={k}>{t(`data.l${k}` as Key)}</li>
        ))}
      </ul>
    </div>
  );
}

/** Имя базовой модели из файла; известное — переводим. */
function baseName(raw: string | undefined, t: ReturnType<typeof useT>['t']): string {
  const name = raw?.replace(/^base:\s*/, '') ?? '';
  return name === 'доля зелени' ? t('how.8.base') : name;
}

/** Пригодность: цифры AUC — только из suitability.json, ничего не зашиваем в код. */
function SuitabilityItem({ s }: { s: SuitabilityFile }) {
  const { t } = useT();
  if (s.model === 'synthetic') return null;
  const logreg = s.auc_mean?.logreg;
  const cv = s.cv;
  return (
    <li>
      <strong>{t('how.8.t')}</strong>{' '}
      {logreg !== undefined && cv && s.model === 'expert'
        ? t('how.8.logreg', {
            folds: cv.folds,
            km: fmt(cv.block_m / 1000),
            buf: cv.buffer_m ? t('how.8.buf', { m: cv.buffer_m }) : '',
            auc: fmt(logreg, 3),
            base: fmt(s.auc_baseline, 3),
            baseName: baseName(s.baseline, t),
            expert: fmt(s.auc_cv, 3),
          })
        : t('how.8.other', { model: s.model, auc: fmt(s.auc_cv, 3), base: fmt(s.auc_baseline, 3) })}{' '}
      {t('how.8.tail')}
    </li>
  );
}
