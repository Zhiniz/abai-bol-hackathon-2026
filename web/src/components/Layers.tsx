import { useT } from '../i18n';
import type { Key } from '../i18n';

export interface LayerState {
  edges: boolean;
  suit: boolean;
  sites: boolean;
}

interface Props {
  layers: LayerState;
  suitAvailable: boolean | null;
  onToggle: (k: keyof LayerState) => void;
}

const LEGEND: [string, Key][] = [
  ['main', 'legend.main'],
  ['joined', 'legend.joined'],
  ['other', 'legend.other'],
  ['iso', 'legend.iso'],
  ['np', 'legend.np'],
];

export function Layers({ layers, suitAvailable, onToggle }: Props) {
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
      </ul>
      <h3 className="section-title">{t('layers.title')}</h3>
      <div className="toggles">
        <Toggle on={layers.edges} label={t('layers.edges')} onClick={() => onToggle('edges')} />
        <Toggle
          on={layers.suit}
          label={t('layers.suit')}
          note={suitAvailable === false ? t('layers.suit.none') : undefined}
          disabled={suitAvailable === false}
          onClick={() => onToggle('suit')}
        />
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
