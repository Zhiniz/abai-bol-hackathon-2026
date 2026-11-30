import { fmt, useT } from '../i18n';

export interface ChartData {
  before: number;
  /** Индекс после k мест (k = 1..): по шагам жадного, шаг-цепочка тратит сразу несколько мест. */
  greedy: { sites: number; index: number }[];
  /** Случайные площадки: для каждого N медиана и 10–90-й процентили. */
  random: { n: number; median: number; p10: number; p90: number }[];
  /** База «сортировка» из results.json: соседние группы по убыванию размера. */
  sort: { sites: number; index: number }[];
  runs: number;
  source: 'py' | 'web';
  revealedSites: number;
}

const W = 320;
const H = 160;
const PAD = { l: 34, r: 10, t: 10, b: 26 };
const MAX_X = 20;

/** Ступенчатая линия «индекс от числа мест»: индекс меняется только на шаге. */
function steps(points: { sites: number; index: number }[], before: number, x: (v: number) => number, y: (v: number) => number, upTo = Infinity) {
  let d = `M${x(0)},${y(before)}`;
  let last = 0;
  for (const p of points) {
    if (p.sites > upTo) break;
    d += ` H${x(p.sites)} V${y(p.index)}`;
    last = p.sites;
  }
  const end = upTo === Infinity || upTo >= (points.at(-1)?.sites ?? 0) ? MAX_X : last;
  return d + ` H${x(end)}`;
}

/** Мини-график: наш выбор против случайных площадок (и «сортировки», если она есть в results.json). */
export function CompareChart({ data }: { data: ChartData }) {
  const { t } = useT();
  const vals = [data.before, ...data.greedy.map((g) => g.index), ...data.random.map((r) => r.p90), ...data.sort.map((s) => s.index)];
  const lo = Math.max(0, Math.floor((Math.min(...vals) - 0.02) * 20) / 20);
  const hi = Math.min(1, Math.ceil((Math.max(...vals) + 0.02) * 20) / 20);
  const x = (v: number) => PAD.l + (v / MAX_X) * (W - PAD.l - PAD.r);
  const y = (v: number) => H - PAD.b - ((v - lo) / (hi - lo || 1)) * (H - PAD.t - PAD.b);

  const rnd = [{ n: 0, median: data.before, p10: data.before, p90: data.before }, ...data.random];
  const band =
    rnd.map((r, i) => `${i ? 'L' : 'M'}${x(r.n)},${y(r.p90)}`).join(' ') +
    ' ' +
    [...rnd].reverse().map((r) => `L${x(r.n)},${y(r.p10)}`).join(' ') +
    ' Z';
  const median = rnd.map((r, i) => `${i ? 'L' : 'M'}${x(r.n)},${y(r.median)}`).join(' ');
  const at = (k: number) => {
    const g = [...data.greedy].reverse().find((p) => p.sites <= k)?.index ?? data.before;
    const r = data.random.find((p) => p.n === k)?.median;
    return { g, r };
  };
  const ten = at(10);
  const ticksY = [lo, (lo + hi) / 2, hi];
  return (
    <section className="chart">
      <h3 className="section-title">{t('chart.title')}</h3>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t('chart.title')}>
        {ticksY.map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="chart__grid" />
            <text x={PAD.l - 6} y={y(v) + 3} className="chart__tick" textAnchor="end">
              {fmt(v, 2)}
            </text>
          </g>
        ))}
        {[0, 5, 10, 15, 20].map((v) => (
          <text key={v} x={x(v)} y={H - PAD.b + 14} className="chart__tick" textAnchor="middle">
            {v}
          </text>
        ))}
        <path d={band} className="chart__band" />
        <path d={median} className="chart__rand" />
        {data.sort.length > 0 && <path d={steps(data.sort, data.before, x, y)} className="chart__sort" />}
        <path d={steps(data.greedy, data.before, x, y)} className="chart__ghost" />
        <path d={steps(data.greedy, data.before, x, y, data.revealedSites)} className="chart__line" />
        {data.greedy
          .filter((g) => g.sites <= data.revealedSites)
          .map((g) => (
            <circle key={g.sites} cx={x(g.sites)} cy={y(g.index)} r={2.6} className="chart__dot" />
          ))}
      </svg>
      <ul className="chart__legend">
        <li>
          <i className="sw sw--line" /> {t('chart.ours')}
          {ten.r !== undefined && (
            <span className="muted">
              {' '}
              · N=10: {fmt(ten.g, 3)} {t('chart.vs')} {fmt(ten.r, 3)}
            </span>
          )}
        </li>
        {data.sort.length > 0 && (
          <li>
            <i className="sw sw--sort" /> {t('chart.sort')}
          </li>
        )}
        <li>
          <i className="sw sw--rand" /> {t('chart.random')} ({t('chart.band', { runs: data.runs })})
        </li>
      </ul>
      <p className="fineprint">
        {t('chart.x')} · {data.source === 'py' ? t('chart.src.py') : t('chart.src.web')}
      </p>
    </section>
  );
}
