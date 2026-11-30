import { fmt, plural, useT } from '../i18n';
import type { Key, Lang } from '../i18n';
import { useAnimatedNumber } from '../hooks/useAnimatedNumber';
import type { Weighting } from '../lib/graph';

interface Props {
  index: number;
  base: number;
  /** Прирост из округлённых значений — тот же, что сумма по местам в карточках и CSV. */
  delta: number;
  groups: number;
  isolated: number;
  patches: number;
  weighting: Weighting;
  weightings: Weighting[];
  onWeighting: (w: Weighting) => void;
}

const W_KEY: Record<Weighting, Key> = { count: 'index.byCount', area: 'index.byArea', quality: 'index.byQuality' };
const HINT_KEY: Record<Weighting, Key> = { count: 'index.hint', area: 'index.hintArea', quality: 'index.hintQuality' };

/** Подпись под числом в согласовании с ним (по-казахски не склоняется). */
function word(lang: Lang, n: number, ru: [string, string, string], kk: string) {
  return lang === 'kk' ? kk : plural(n, ...ru);
}

/** Большой счётчик индекса связности (CCP); при посадках показывает прирост от исходного значения. */
export function IndexCounter({ index, base, delta, groups, isolated, patches, weighting, weightings, onWeighting }: Props) {
  const { t, lang } = useT();
  const shown = useAnimatedNumber(index);
  const g = Math.round(useAnimatedNumber(groups, 500));
  const iso = Math.round(useAnimatedNumber(isolated, 500));
  return (
    <section className="counter" aria-live="polite">
      <div className="counter__top">
        <div className="counter__label">
          <abbr title={t('index.ccp')}>{t('index.title')}</abbr> <span className="muted">· {t('index.noNp')}</span>
        </div>
        {weightings.length > 1 && (
          <div className="seg seg--tiny" role="radiogroup" aria-label={t('index.weight')}>
            {weightings.map((w) => (
              <button key={w} type="button" role="radio" aria-checked={weighting === w} className={weighting === w ? 'is-on' : ''} onClick={() => onWeighting(w)}>
                {t(W_KEY[w])}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="counter__row">
        <div className="counter__value">{fmt(shown, 3)}</div>
        {delta >= 0.001 && (
          <div className="counter__delta" key={delta.toFixed(3)}>
            +{fmt(delta, 3)}
          </div>
        )}
      </div>
      <div className="counter__bar" aria-hidden="true">
        <div className="counter__bar-base" style={{ width: `${base * 100}%` }} />
        <div className="counter__bar-gain" style={{ left: `${base * 100}%`, width: `${Math.max(0, shown - base) * 100}%` }} />
      </div>
      <p className="counter__hint">
        {t(HINT_KEY[weighting])} <cite>{t('index.cite')}</cite>
      </p>
      <dl className="counter__stats">
        <div>
          <dt>{word(lang, patches, ['пятно', 'пятна', 'пятен'], 'дақ')} {t('index.inCalc')}</dt>
          <dd>{fmt(patches)}</dd>
        </div>
        <div>
          <dt>{word(lang, g, ['группа', 'группы', 'групп'], 'топ')}</dt>
          <dd>{fmt(g)}</dd>
        </div>
        <div className="is-iso">
          <dt>{word(lang, iso, ['пятно-одиночка', 'пятна-одиночки', 'пятен-одиночек'], 'жалғыз дақ')}</dt>
          <dd>{fmt(iso)}</dd>
        </div>
      </dl>
    </section>
  );
}
