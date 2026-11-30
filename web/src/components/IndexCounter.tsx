import { fmt, useT } from '../i18n';
import { useAnimatedNumber } from '../hooks/useAnimatedNumber';

interface Props {
  index: number;
  base: number;
  groups: number;
  isolated: number;
  patches: number;
}

/** Большой счётчик индекса связности; при посадках показывает прирост от исходного значения. */
export function IndexCounter({ index, base, groups, isolated, patches }: Props) {
  const { t } = useT();
  const shown = useAnimatedNumber(index);
  const g = useAnimatedNumber(groups, 500);
  const iso = useAnimatedNumber(isolated, 500);
  const delta = index - base;
  return (
    <section className="counter" aria-live="polite">
      <div className="counter__label">
        {t('index.title')} <span className="muted">· {t('index.noNp')}</span>
      </div>
      <div className="counter__row">
        <div className="counter__value">{fmt(shown, 3)}</div>
        {delta > 0.0005 && (
          <div className="counter__delta" key={delta.toFixed(3)}>
            +{fmt(delta, 3)}
          </div>
        )}
      </div>
      <div className="counter__bar" aria-hidden="true">
        <div className="counter__bar-base" style={{ width: `${base * 100}%` }} />
        <div className="counter__bar-gain" style={{ left: `${base * 100}%`, width: `${Math.max(0, shown - base) * 100}%` }} />
      </div>
      <p className="counter__hint">{t('index.hint')}</p>
      <dl className="counter__stats">
        <div>
          <dt>{t('index.patches')}</dt>
          <dd>{fmt(patches)}</dd>
        </div>
        <div>
          <dt>{t('index.groups')}</dt>
          <dd>{fmt(Math.round(g))}</dd>
        </div>
        <div className="is-iso">
          <dt>{t('index.isolated')}</dt>
          <dd>{fmt(Math.round(iso))}</dd>
        </div>
      </dl>
    </section>
  );
}
