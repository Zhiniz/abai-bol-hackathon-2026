/** URL источника годится для ссылки, только если это не шаблон API вида {key}. */
export const linkable = (url: string) => /^https?:\/\//.test(url) && !url.includes('{');

/** Ссылки для справки. */
export const LINKS = {
  repo: 'https://github.com/Zhiniz/abai-bol-hackathon-2026',
  gbif: 'https://www.gbif.org',
  osm: 'https://www.openstreetmap.org/copyright',
  odbl: 'https://opendatacommons.org/licenses/odbl/',
  openfreemap: 'https://openfreemap.org',
};
