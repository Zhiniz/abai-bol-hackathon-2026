import { describe, expect, it } from 'vitest';
import { cell, toCsv } from './csv';
import type { CsvRow } from './csv';
import { buildHash, parseHash } from '../state/url';
import { fmtDate, plural } from '../i18n';

const row = (over: Partial<CsvRow>): CsvRow => ({
  place: '1',
  type: 'Школа',
  name: '',
  address: '',
  lat: 43.25,
  lon: 76.9,
  plants: '',
  osm: '',
  gain: '0,1',
  note: '',
  ...over,
});

describe('CSV', () => {
  it('BOM, «;» как разделитель, кавычки вокруг полей со спецсимволами', () => {
    const csv = toCsv([row({ name: 'Школа «№ 1»; корпус "А"' })]);
    expect(csv.startsWith('﻿место;тип;название;')).toBe(true);
    expect(csv).toContain('1;Школа;"Школа «№ 1»; корпус ""А""";;43.25000;76.90000;');
  });

  it('формулы не исполняются: =, +, -, @ в начале ячейки получают апостроф', () => {
    expect(cell('=HYPERLINK("x")')).toBe(`"'=HYPERLINK(""x"")"`);
    expect(cell('+1')).toBe("'+1");
    expect(cell('-1')).toBe("'-1");
    expect(cell('@SUM(A1)')).toBe("'@SUM(A1)");
    expect(cell('0,128')).toBe('0,128');
    expect(cell('строка\rвторая')).toBe('"строка\rвторая"');
  });

  it('строка «итого» без координат', () => {
    const csv = toCsv([row({ place: 'итого', lat: null, lon: null })]);
    expect(csv.split('\r\n')[1]).toBe('итого;Школа;;;;;;;0,1;');
  });
});

describe('адрес сцены', () => {
  it('туда и обратно: порог, N, выбор, свои клумбы, язык, вес, карточка, слои, вид карты', () => {
    const hash = buildHash({
      d: 250,
      n: 20,
      opt: true,
      lang: 'kk',
      w: 'area',
      sel: 's17',
      layers: ['suit', 'edges'],
      view: { zoom: 12.5, center: [76.93, 43.24] },
      user: [
        { kind: 'site', site: 17, by: 'user' },
        { kind: 'custom', lon: 76.94761, lat: 43.28507, by: 'user' },
      ],
    });
    expect(hash).toBe('#d=250&n=20&opt=1&p=s17,c76.94761_43.28507&w=area&sel=s17&l=suit,edges&v=12.50,76.93000,43.24000&lang=kk');
    const s = parseHash(hash);
    expect(s).toMatchObject({ d: 250, n: 20, opt: true, lang: 'kk', w: 'area', sel: 's17', layers: ['suit', 'edges'], demo: false });
    expect(s.view).toEqual({ zoom: 12.5, center: [76.93, 43.24] });
    expect(s.user).toHaveLength(2);
  });

  it('#demo и мусор в адресе', () => {
    expect(parseHash('#demo').demo).toBe(true);
    const s = parseHash('#d=abc&n=7&p=sX,c1_&sel=<x>&l=foo&v=1,2&w=bad');
    expect(s.d).toBeUndefined();
    expect(s.n).toBeUndefined();
    expect(s.user).toHaveLength(0);
    expect(s.sel).toBeUndefined();
    expect(s.layers).toBeUndefined();
    expect(s.view).toBeUndefined();
    expect(s.w).toBeUndefined();
  });
});

describe('склонение и даты', () => {
  it('1 пятно, 2 пятна, 5 пятен, 11 пятен, 21 пятно, 4463 пятна', () => {
    expect([1, 2, 5, 11, 21, 4463].map((n) => plural(n, 'пятно', 'пятна', 'пятен'))).toEqual(['пятно', 'пятна', 'пятен', 'пятен', 'пятно', 'пятна']);
  });

  it('дата без «г.» на конце — иначе после неё выходит «г..»', () => {
    const s = fmtDate('2026-11-29T19:37:51Z', 'ru');
    expect(s).toMatch(/2026$/);
    expect(`${s}.`).not.toContain('..');
  });
});
