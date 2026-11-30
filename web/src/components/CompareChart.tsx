import { fmt, useT } from '../i18n';

export interface ChartData {
  before: number;
  /** Индекс после k мест (k = 1..): по шагам жадного, шаг-цепочка даёт сразу несколько мест. */
  greedy: { sites: number; index: number }[];
  random: { n: number; median: number; p10: number; p90: number }[];
  runs: number;
  source: 'py' | 'web';
  revealedSites: number;
}

const W = 320;
const H = 150;
const PAD = { l: 34, r: 10, t: 10, b: 26 };

/** Мини-график: индекс от числа мест — жадный выбор против медианы случайных площадок. */
export function CompareChart({ data }: { data: ChartData }) {
  const { t } = useT();
  const maxX = Math.max(20, ...data.greedy.map((g) => g.sites), ...data.random.map((r) => r.n));
  const vals = [data.before, ...data.greedy.map((g) => g.index), ...data.random.map((r) => r.p90)];
  const lo = Math.max(0, Math.floor((Math.min(...vals) - 0.02) * 20) / 20);
  const hi = Math.min(1, Math.ceil((Math.max(...vals) + 0.02) * 20) / 20);
  const x = (v: number) => PAD.l + (v / maxX) * (W - PAD.l - PAD.r);
  const y = (v: number) => H - PAD.b - ((v - lo) / (hi - lo || 1)) * (H - PAD.t - PAD.b);

  // Ступенчатая линия: индекс меняется только на шаге.
  let path = `M${x(0)},${y(data.before)}`;
  let shownPath = path;
  for (const g of data.greedy) {
    const seg = ` H${x(g.sites)} V${y(g.index)}`;
    path += seg;
    if (g.sites <= data.revealedSites) shownPath += seg;
  }
  path += ` H${x(maxX)}`;
  if (data.revealedSites >= (data.greedy.at(-1)?.sites ?? 0)) shownPath += ` H${x(maxX)}`;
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
        {[0, 5, 10, 15, 20].filter((v) => v <= maxX).map((v) => (
          <text key={v} x={x(v)} y={H - PAD.b + 14} className="chart__tick" textAnchor="middle">
            {v}
          </text>
        ))}
        {data.random.map((r) => (
          <g key={r.n}>
            <line x1={x(r.n)} x2={x(r.n)} y1={y(r.p10)} y2={y(r.p90)} className="chart__band" />
            <circle cx={x(r.n)} cy={y(r.median)} r={3.6} className="chart__rand" />
          </g>
        ))}
        <path d={path} className="chart__ghost" />
        <path d={shownPath} className="chart__line" />
        {data.greedy
          .filter((g) => g.sites <= data.revealedSites)
          .map((g) => (
            <circle key={g.sites} cx={x(g.sites)} cy={y(g.index)} r={2.6} className="chart__dot" />
          ))}
      </svg>
      <ul className="chart__legend">
        <li>
          <i className="sw sw--line" /> {t('chart.ours')}
        </li>
        <li>
          <i className="sw sw--rand" /> {t('chart.random')} ({t('chart.band', { runs: data.runs })})
        </li>
      </ul>
      <p className="fineprint">
        {t('chart.x')} → · {data.source === 'py' ? t('chart.src.py') : t('chart.src.web')}
      </p>
    </section>
  );
}
