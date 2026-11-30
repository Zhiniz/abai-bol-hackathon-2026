import { describe, expect, it } from 'vitest';
import { toCsv } from './csv';
import { buildHash, parseHash } from '../state/url';
import { plural } from '../i18n';

describe('CSV', () => {
  it('BOM, «;» как разделитель, кавычки вокруг полей со спецсимволами', () => {
    const csv = toCsv([
      { lat: 43.25, lon: 76.9, type: 'Школа', name: 'Школа «№ 1»; корпус "А"', address: '', plants: 'a, b', osm: 'x', step: '1', gain: '0.1' },
    ]);
    expect(csv.startsWith('﻿широта;долгота;')).toBe(true);
    expect(csv).toContain('43.25000;76.90000;Школа;"Школа «№ 1»; корпус ""А""";');
  });
});

describe('адрес сцены', () => {
  it('туда и обратно: порог, N, выбор оптимизатора, свои клумбы, язык', () => {
    const hash = buildHash({
      d: 250,
      n: 20,
      opt: true,
      lang: 'kk',
      user: [
        { kind: 'site', site: 17, by: 'user' },
        { kind: 'custom', lon: 76.94761, lat: 43.28507, by: 'user' },
      ],
    });
    expect(hash).toBe('#d=250&n=20&opt=1&p=s17,c76.94761_43.28507&lang=kk');
    const s = parseHash(hash);
    expect(s).toMatchObject({ d: 250, n: 20, opt: true, lang: 'kk', demo: false });
    expect(s.user).toHaveLength(2);
  });

  it('#demo и мусор в адресе', () => {
    expect(parseHash('#demo').demo).toBe(true);
    const s = parseHash('#d=abc&n=7&p=sX,c1_');
    expect(s.d).toBeUndefined();
    expect(s.n).toBeUndefined();
    expect(s.user).toHaveLength(0);
  });
});

describe('склонение', () => {
  it('1 пятно, 2 пятна, 5 пятен, 11 пятен, 21 пятно', () => {
    expect([1, 2, 5, 11, 21].map((n) => plural(n, 'пятно', 'пятна', 'пятен'))).toEqual(['пятно', 'пятна', 'пятен', 'пятен', 'пятно']);
  });
});
