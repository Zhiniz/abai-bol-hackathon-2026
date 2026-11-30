import { fmt, useT } from '../i18n';
import { round3 } from '../data/ledger';

export interface ChartData {
  before: number;
  /** Индекс после k мест (k = 1..): по шагам жадного, шаг-цепочка тратит сразу несколько мест. */
  greedy: { sites: number; index: number }[];
  /** Случайные площадки: для каждого N медиана и 10–90-й процентили. */
  random: { n: number; median: number; p10: number; p90: number }[];
  /** База «простое правило» из results.json: соседние группы по убыванию размера. */
  sort: { sites: number; index: number }[];
  runs: number;
  source: 'py' | 'web';
  revealedSites: number;
  /** Сколько мест просили (правый край оси). */
  n: number;
}

const W = 320;
const H = 170;
const PAD = { l: 36, r: 12, t: 10, b: 26 };

/** Ступенчатая линия «индекс от числа мест»: индекс меняется только на шаге. */
function stepPath(points: { sites: number; index: number }[], before: number, maxX: number, x: (v: number) => number, y: (v: number) => number, upTo = Infinity) {
  let d = `M${x(0)},${y(before)}`;
  let last = 0;
  for (const p of points) {
    if (p.sites > upTo || p.sites > maxX) break;
    d += ` H${x(p.sites)} V${y(p.index)}`;
    last = p.sites;
  }
  const end = upTo === Infinity || upTo >= maxX ? maxX : last;
  return d + ` H${x(end)}`;
}

/** Ровные деления: шаг 0,05 / 0,1 / 0,2 так, чтобы вышло 3–6 подписей. */
function niceTicks(lo: number, hi: number): number[] {
  const steps = [0.02, 0.05, 0.1, 0.2, 0.25];
  const step = steps.find((s) => (hi - lo) / s <= 5) ?? 0.25;
  const a = Math.floor(lo / step + 1e-9) * step;
  const b = Math.ceil(hi / step - 1e-9) * step;
  const out: number[] = [];
  for (let v = a; v <= b + 1e-9; v += step) out.push(Math.round(v * 1000) / 1000);
  return out;
}

/** Мини-график: наш выбор против случайных мест и простого правила. */
export function CompareChart({ data }: { data: ChartData }) {
  const { t } = useT();
  const maxX = Math.max(1, data.n);
  const random = data.random.filter((r) => r.n <= maxX);
  const greedy = data.greedy.filter((g) => g.sites <= maxX);
  const sort = data.sort.filter((s) => s.sites <= maxX);
  const vals = [data.before, ...greedy.map((g) => g.index), ...random.map((r) => r.p90), ...sort.map((s) => s.index)];
  const ticks = niceTicks(Math.max(0, Math.min(...vals)), Math.min(1, Math.max(...vals)));
  const lo = ticks[0];
  const hi = ticks[ticks.length - 1];
  const x = (v: number) => PAD.l + (v / maxX) * (W - PAD.l - PAD.r);
  const y = (v: number) => H - PAD.b - ((v - lo) / (hi - lo || 1)) * (H - PAD.t - PAD.b);

  const rnd = [{ n: 0, median: data.before, p10: data.before, p90: data.before }, ...random];
  const band =
    rnd.map((r, i) => `${i ? 'L' : 'M'}${x(r.n)},${y(r.p90)}`).join(' ') +
    ' ' +
    [...rnd].reverse().map((r) => `L${x(r.n)},${y(r.p10)}`).join(' ') +
    ' Z';
  const median = rnd.map((r, i) => `${i ? 'L' : 'M'}${x(r.n)},${y(r.median)}`).join(' ');
  // Прирост при N местах — из округлённых значений, как на счётчике.
  const gAt = [...greedy].reverse().find((p) => p.sites <= maxX)?.index ?? data.before;
  const rAt = random.find((p) => p.n === maxX)?.median;
  const plus = (v: number) => `${v >= 0 ? '+' : '−'}${fmt(Math.abs(v), 3)}`;
  const gainG = round3(gAt) - round3(data.before);
  const gainR = rAt !== undefined ? round3(rAt) - round3(data.before) : undefined;
  const xStep = maxX <= 5 ? 1 : maxX <= 10 ? 2 : 5;
  const xTicks = Array.from({ length: Math.floor(maxX / xStep) + 1 }, (_, i) => i * xStep);
  return (
    <section className="chart">
      <h3 className="section-title">{t('chart.title')}</h3>
      {gainR !== undefined && (
        <p className="chart__headline">
          {t('chart.headline', { n: maxX })} <strong className="gain">{plus(gainG)}</strong> {t('chart.vs')}{' '}
          <strong className="chart__rnd-num">{plus(gainR)}</strong> {t('chart.headline.rand')}
        </p>
      )}
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t('chart.title')}>
        {ticks.map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="chart__grid" />
            <text x={PAD.l - 6} y={y(v) + 3} className="chart__tick" textAnchor="end">
              {fmt(v, 2)}
            </text>
          </g>
        ))}
        {xTicks.map((v) => (
          <text key={v} x={x(v)} y={H - PAD.b + 14} className="chart__tick" textAnchor="middle">
            {v}
          </text>
        ))}
        <path d={band} className="chart__band" />
        <path d={median} className="chart__rand" />
        {sort.length > 0 && <path d={stepPath(sort, data.before, maxX, x, y)} className="chart__sort" />}
        <path d={stepPath(greedy, data.before, maxX, x, y)} className="chart__ghost" />
        <path d={stepPath(greedy, data.before, maxX, x, y, data.revealedSites)} className="chart__line" />
        {greedy
          .filter((g) => g.sites <= data.revealedSites)
          .map((g) => (
            <circle key={g.sites} cx={x(g.sites)} cy={y(g.index)} r={2.8} className="chart__dot" />
          ))}
      </svg>
      <ul className="chart__legend">
        <li>
          <i className="sw sw--line" /> {t('chart.ours')}
        </li>
        {sort.length > 0 && (
          <li>
            <i className="sw sw--sort" /> {t('chart.sort')}
          </li>
        )}
        <li>
          <i className="sw sw--rand" /> {t('chart.random')} <span className="muted">({t('chart.band', { runs: data.runs })})</span>
        </li>
      </ul>
      <p className="fineprint">
        {t('chart.x')} · {data.source === 'py' ? t('chart.src.py') : t('chart.src.web')}
      </p>
    </section>
  );
}
