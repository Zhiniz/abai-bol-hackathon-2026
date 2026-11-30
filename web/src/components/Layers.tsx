import { useT } from '../i18n';
import type { Key } from '../i18n';
import { SUIT_GRADIENT } from '../map/suitability';

export interface LayerState {
  edges: boolean;
  suit: boolean;
  sites: boolean;
}

interface Props {
  layers: LayerState;
  suitAvailable: boolean | null;
  /** Есть ли на карте посадки — тогда в легенде коридоры и цепочки. */
  hasPlacements: boolean;
  /** Есть ли на карте разрывы, которые клумбой не закрыть. */
  hasGaps: boolean;
  onToggle: (k: keyof LayerState) => void;
  onHow: () => void;
}

const LEGEND: [string, Key][] = [
  ['main', 'legend.main'],
  ['joined', 'legend.joined'],
  ['other', 'legend.other'],
  ['iso', 'legend.iso'],
  ['np', 'legend.np'],
];

export function Layers({ layers, suitAvailable, hasPlacements, hasGaps, onToggle, onHow }: Props) {
  const { t } = useT();
  return (
    <section className="layers">
      <ul className="legend">
        {LEGEND.map(([k, key]) => (
          <li key={k}>
            <i className={`sw sw--${k}`} />
            {t(key)}
          </li>
        ))}
        {hasGaps && (
          <li className="legend__wide">
            <i className="sw sw--gap" />
            {t('legend.gap')}
          </li>
        )}
        {hasPlacements && (
          <>
            <li className="legend__wide">
              <i className="sw sw--corr" />
              {t('legend.corridor')}
            </li>
            <li className="legend__wide">
              <i className="sw sw--chain" />
              {t('legend.chain')}
            </li>
          </>
        )}
      </ul>
      <h3 className="section-title">{t('layers.title')}</h3>
      <div className="toggles">
        <Toggle on={layers.edges} label={t('layers.edges')} onClick={() => onToggle('edges')} />
        {layers.edges && (
          <p className="layer-note">
            <i className="sw sw--edge" /> {t('layers.edges.note')}
          </p>
        )}
        <Toggle
          on={layers.suit}
          label={t('layers.suit')}
          note={suitAvailable === false ? t('layers.suit.none') : undefined}
          disabled={suitAvailable === false}
          onClick={() => onToggle('suit')}
        />
        {layers.suit && (
          <div className="suit-legend">
            <div className="suit-legend__bar" style={{ background: SUIT_GRADIENT }} />
            <div className="suit-legend__ends">
              <span>{t('suit.low')}</span>
              <span>{t('suit.high')}</span>
            </div>
            <p className="fineprint">
              {t('suit.note')}{' '}
              <button type="button" className="link" onClick={onHow}>
                {t('how.button')}
              </button>
              . {t('suit.data')}{' '}
              <a href="https://www.gbif.org" target="_blank" rel="noreferrer">
                GBIF.org
              </a>
              .
            </p>
          </div>
        )}
        <Toggle on={layers.sites} label={t('layers.sites')} onClick={() => onToggle('sites')} />
      </div>
    </section>
  );
}

function Toggle({ on, label, note, disabled, onClick }: { on: boolean; label: string; note?: string; disabled?: boolean; onClick: () => void }) {
  return (
    <button type="button" role="switch" aria-checked={on} className={`toggle ${on ? 'is-on' : ''}`} disabled={disabled} onClick={onClick}>
      <span className="toggle__knob" aria-hidden="true" />
      <span>
        {label}
        {note && <small> — {note}</small>}
      </span>
    </button>
  );
}
