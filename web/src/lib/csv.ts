// Выгрузка выбранных мест в CSV (Excel открывает UTF-8 с BOM и разделителем «;»).

export interface CsvRow {
  place: string;
  type: string;
  name: string;
  address: string;
  lat: number | null;
  lon: number | null;
  plants: string;
  osm: string;
  gain: string;
  note: string;
}

const HEADER: [keyof CsvRow, string][] = [
  ['place', 'место'],
  ['type', 'тип'],
  ['name', 'название'],
  ['address', 'адрес'],
  ['lat', 'широта'],
  ['lon', 'долгота'],
  ['plants', 'растения (солнечный участок)'],
  ['osm', 'OpenStreetMap'],
  ['gain', 'прирост индекса'],
  ['note', 'примечание'],
];

/** Ячейка: защита от формул (=, +, -, @ в начале) и кавычки вокруг полей со спецсимволами. */
export const cell = (v: string | number) => {
  let s = String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`;
  return /[;"\r\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
};

export function toCsv(rows: CsvRow[]): string {
  const lines = [HEADER.map(([, h]) => h).join(';')];
  for (const r of rows)
    lines.push(
      HEADER.map(([k]) => {
        const v = r[k];
        if (k === 'lat' || k === 'lon') return v === null ? '' : (v as number).toFixed(5);
        return cell(v as string);
      }).join(';'),
    );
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
