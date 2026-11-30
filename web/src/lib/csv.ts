// Выгрузка выбранных мест в CSV (Excel открывает UTF-8 с BOM и разделителем «;»).

export interface CsvRow {
  lat: number;
  lon: number;
  type: string;
  name: string;
  address: string;
  plants: string;
  osm: string;
  step: string;
  gain: string;
}

const HEADER: [keyof CsvRow, string][] = [
  ['lat', 'широта'],
  ['lon', 'долгота'],
  ['type', 'тип'],
  ['name', 'название'],
  ['address', 'адрес'],
  ['plants', 'растения (солнечный участок)'],
  ['osm', 'OpenStreetMap'],
  ['step', 'шаг оптимизатора'],
  ['gain', 'прирост индекса'],
];

const cell = (v: string | number) => {
  const s = String(v);
  return /[;"\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
};

export function toCsv(rows: CsvRow[]): string {
  const lines = [HEADER.map(([, h]) => h).join(';')];
  for (const r of rows) lines.push(HEADER.map(([k]) => cell(k === 'lat' || k === 'lon' ? (r[k] as number).toFixed(5) : r[k])).join(';'));
  return '﻿' + lines.join('\r\n') + '\r\n';
}

export function downloadText(name: string, text: string, type = 'text/csv;charset=utf-8') {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
