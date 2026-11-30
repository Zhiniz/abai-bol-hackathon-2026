// Цвета карты. Те же значения продублированы CSS-переменными в index.css.

export const CLS = { main: 0, joined: 1, other: 2, iso: 3, np: 4 } as const;

export const COLORS = {
  main: '#2F7A4D',
  joined: '#E39B12',
  other: '#86AE9C',
  iso: '#D2553A',
  np: '#C9CFBF',
  link: '#E39B12',
  /** Коридор для пчёл: от клумбы до края группы. */
  corridor: '#C97A00',
  /** Линия цепочки между соседними местами. */
  chain: '#8A4F00',
  /** «Горячие» места для своей клумбы. */
  hot: '#D9480F',
  /** Разрыв, который клумбой не закрыть. */
  gap: '#C0392B',
  edge: '#1F4A33',
  site: '#7A6445',
  ink: '#2A2A20',
};

export const SITE_COLORS: Record<string, string> = {
  school: '#7A4FA0',
  kindergarten: '#B5568C',
  university: '#4F6FA0',
  college: '#4F8AA0',
  hospital: '#A04F4F',
  clinic: '#A0704F',
  lawn: '#6F8F3A',
  other_public: '#7A6445',
};
