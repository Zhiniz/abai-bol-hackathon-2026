// Человеческие подписи места: заголовок карточки и CSV из имени, адреса и типа площадки.

import type { Key, T } from '../i18n';
import type { SiteProps } from '../lib/types';

const SHORT: Record<string, Key> = {
  school: 'kindShort.school',
  kindergarten: 'kindShort.kindergarten',
  university: 'kindShort.university',
  college: 'kindShort.college',
  hospital: 'kindShort.hospital',
  clinic: 'kindShort.clinic',
  lawn: 'kindShort.lawn',
};

export function kindShort(t: T, kind: string): string {
  return t(SHORT[kind] ?? 'kindShort.other');
}

/** «Школа-гимназия №113» — имя из OSM; без имени — «Газон: улица Дунаевского»; без адреса — «Газон без адреса». */
export function siteTitle(t: T, site: SiteProps | null): string {
  if (!site) return t('card.custom');
  if (site.name) return site.name;
  if (site.address) return `${kindShort(t, site.kind)}: ${site.address}`;
  return t('card.noAddressTitle', { kind: kindShort(t, site.kind) });
}

/** Адрес под заголовком (если заголовок — имя) и его источник. */
export function siteAddress(t: T, site: SiteProps): { text: string; note?: string } | null {
  if (!site.address) return site.name ? { text: t('card.noAddress') } : null;
  const note = site.address_src === 'nominatim' ? t('card.addrNominatim') : undefined;
  return { text: site.name ? site.address : '', note };
}

/** Устойчиво ли место к порогу перелёта (поле stability из пайплайна, если оно есть). */
export function isStable(site: SiteProps | null): boolean {
  const s = site?.stability;
  return s === true || (typeof s === 'number' && s >= 1);
}
