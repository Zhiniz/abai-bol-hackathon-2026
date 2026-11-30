// При lang=kk в отрисованных компонентах нет русских строк из словаря (имена собственные и растения — из данных, им можно).

import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import type { ReactElement } from 'react';
import { DICTS, I18nContext, makeT } from './i18n';
import type { Key, Lang } from './i18n';
import { SiteCard } from './components/SiteCard';
import { IndexCounter } from './components/IndexCounter';
import { CompareChart } from './components/CompareChart';
import { Layers } from './components/Layers';
import { ThresholdSlider } from './components/ThresholdSlider';
import { Onboarding } from './components/Onboarding';
import { InfoModal } from './components/InfoModal';
import { PlantsBlock } from './components/PlantsBlock';
import { GapCard } from './components/GapCard';
import type { Meta, PlantsFile, SiteProps, SuitabilityFile } from './lib/types';
import fxPlants from './fixtures/plants.json';
import fxMeta from './fixtures/meta.json';
import { readFileSync, existsSync } from 'node:fs';

const realPlants = new URL('../public/data/plants.json', import.meta.url);
const plants = (existsSync(realPlants) ? JSON.parse(readFileSync(realPlants, 'utf8')) : fxPlants) as PlantsFile;
const realSuit = new URL('../public/data/suitability.json', import.meta.url);
const suit = existsSync(realSuit) ? (JSON.parse(readFileSync(realSuit, 'utf8')) as SuitabilityFile) : null;
const meta = fxMeta as unknown as Meta;

const site: SiteProps = {
  id: 1,
  kind: 'lawn',
  name: null,
  address: 'улица Дунаевского',
  address_src: 'nominatim',
  area_m2: 841,
  part_m2: 500,
  osm: 'way/1',
  suit: 0.62,
  check: { verdict: 'unclear', note: 'не видно', img: 'docs/media/field/site-1.jpg' },
};
const effect = { gain: 0.128, sizes: [2592, 490], areas: [1e7, 2e5], touchesMain: true, joined: 490, joinedArea: 2e5, ecGain: 7.6 };
const noop = () => {};

/** Все экраны, где есть текст из словаря. */
function screens(): ReactElement[] {
  const card = (s: SiteProps | null, placed: boolean) => (
    <SiteCard
      info={{ key: 'k', site: s, lonLat: [76.9, 43.2], placed, removable: placed, label: '3а', chain: ['3а', '3б'], effect, corridors: [120, 240], stability: 3, d: 300 }}
      plants={plants}
      isDemo
      onAdd={noop}
      onRemove={noop}
      onClose={noop}
    />
  );
  return [
    card(site, true),
    card({ ...site, kind: 'school', name: null, check: { verdict: 'bad', note: '' } }, false),
    card({ ...site, check: { verdict: 'ok', note: null, img: null } }, true),
    card(null, true),
    <SiteCard
      key="nothing"
      info={{ key: 'k', site, lonLat: [76.9, 43.2], placed: false, removable: false, effect: { ...effect, sizes: [], areas: [] }, corridors: [], d: 300 }}
      plants={null}
      isDemo={false}
      onAdd={noop}
      onRemove={noop}
      onClose={noop}
    />,
    <PlantsBlock key="p" plants={plants} kind="hospital" isDemo={false} />,
    <IndexCounter key="i" index={0.6} base={0.35} delta={0.25} groups={151} isolated={68} patches={4463} weighting="quality" weightings={['count', 'area', 'quality']} onWeighting={noop} />,
    <CompareChart
      key="c"
      data={{
        before: 0.35,
        greedy: [{ sites: 1, index: 0.48 }],
        random: [{ n: 1, median: 0.35, p10: 0.35, p90: 0.36 }],
        sort: [{ sites: 1, index: 0.4 }],
        runs: 100,
        source: 'py',
        revealedSites: 1,
        n: 1,
      }}
    />,
    <Layers key="l" layers={{ edges: true, suit: true, sites: true }} suitAvailable={false} hasPlacements hasGaps onToggle={noop} onHow={noop} />,
    <GapCard key="g" gap={{ patches: 490, area_ha: 1167.3, main_patches: 2592, gap_m: 485, pair: [1, 2], mid: [76.9, 43.2] }} d={300} onClose={noop} />,
    ...[150, 400, 800].map((d) => <ThresholdSlider key={d} d={d} thresholds={[100, 300, 1000]} onChange={noop} />),
    <Onboarding key="o" onClose={noop} />,
    <InfoModal key="h" kind="how" meta={meta} isDemo suitability={suit} nActive={4463} hasQuality onClose={noop} />,
    <InfoModal key="d" kind="data" meta={meta} isDemo suitability={suit} nActive={4463} onClose={noop} />,
  ];
}

const render = (lang: Lang) =>
  screens()
    .map((el) => renderToStaticMarkup(<I18nContext.Provider value={{ lang, t: makeT(lang) }}>{el}</I18nContext.Provider>))
    .join('\n')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;/g, "'")
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>');

/** Куски русских строк без подстановок {x}, которых нет в казахском словаре. */
function russianFragments(): { key: string; frag: string }[] {
  const out: { key: string; frag: string }[] = [];
  const kkAll = Object.values(DICTS.kk).join('\n');
  for (const [key, ru] of Object.entries(DICTS.ru)) {
    if (DICTS.kk[key as Key] === ru) continue;
    for (const frag of ru.split(/\{[a-zA-Z]+\}/)) {
      const f = frag.trim();
      // Короткие и общие куски («м», «CCP», «AUC», латиница) не проверяем.
      if (f.length < 6 || !/[а-яё]{3}/i.test(f) || kkAll.includes(f)) continue;
      out.push({ key, frag: f });
    }
  }
  return out;
}

describe('казахский интерфейс', () => {
  it('в словаре kk есть каждый ключ ru, и он не пустой', () => {
    for (const key of Object.keys(DICTS.ru)) expect(DICTS.kk[key as Key], key).toBeTruthy();
  });

  it('при lang=kk в компонентах нет русских строк из словаря ru', () => {
    const html = render('kk');
    const leaked = russianFragments().filter(({ frag }) => html.includes(frag));
    expect(leaked).toEqual([]);
  });

  it('проверка не пустая: при lang=ru те же русские строки на месте', () => {
    const html = render('ru');
    const found = russianFragments().filter(({ frag }) => html.includes(frag));
    expect(found.length).toBeGreaterThan(80);
  });
});
