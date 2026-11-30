import { fmt, useT } from '../i18n';
import type { Key } from '../i18n';

const MIN = 100;
const MAX = 1000;

// Подписи — только то, что есть в источниках (docs/sources/context.md): обе статьи — про одиночных пчёл.
const BANDS: { from: number; to: number; title: Key; note: Key; cite: string }[] = [
  { from: MIN, to: 300, title: 'd.small', note: 'd.small.note', cite: 'Zurbuchen et al., 2010' },
  { from: 300, to: 600, title: 'd.mid', note: 'd.mid.note', cite: 'Gathmann & Tscharntke, 2002' },
  { from: 600, to: MAX, title: 'd.far', note: 'd.far.note', cite: 'Zurbuchen et al., 2010' },
];

const pos = (m: number) => ((m - MIN) / (MAX - MIN)) * 100;

interface Props {
  d: number;
  thresholds: number[];
  onChange: (d: number) => void;
}

export function ThresholdSlider({ d, thresholds, onChange }: Props) {
  const { t } = useT();
  const band = BANDS.find((b) => d <= b.to) ?? BANDS[BANDS.length - 1];
  return (
    <section className="slider">
      <div className="slider__head">
        <label htmlFor="d-range" className="section-title">
          {t('d.title')}
        </label>
        <output htmlFor="d-range" className="slider__value">
          {fmt(d)} <small>{t('d.unit')}</small>
        </output>
      </div>
      <div className="slider__track">
        <div className="slider__bands" aria-hidden="true">
          {BANDS.map((b) => (
            <span
              key={b.title}
              className={b === band ? 'is-active' : ''}
              style={{ left: `${pos(b.from)}%`, width: `${pos(b.to) - pos(b.from)}%` }}
            />
          ))}
        </div>
        <input
          id="d-range"
          type="range"
          min={MIN}
          max={MAX}
          step={10}
          value={d}
          onChange={(e) => onChange(Number(e.target.value))}
          style={{ ['--fill' as string]: `${pos(d)}%` }}
        />
        <div className="slider__ticks">
          {thresholds
            .filter((m) => m >= MIN && m <= MAX)
            .map((m) => (
              <button key={m} type="button" style={{ left: `${pos(m)}%` }} className={m === d ? 'is-on' : ''} onClick={() => onChange(m)}>
                {m}
              </button>
            ))}
        </div>
      </div>
      <div className="slider__band">
        <strong>{t(band.title)}</strong>
        <span>
          {t(band.note)} <cite>({band.cite})</cite>
        </span>
      </div>
    </section>
  );
}
