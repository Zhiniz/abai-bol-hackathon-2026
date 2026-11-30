// Настоящие скриншоты AraCity для README и слайдов.
// Запуск: DEMO_URL=http://localhost:5173/ node shots.mjs   (по умолчанию — живое демо на GitHub Pages)
// Пишет: docs/media/demo-*.png (1440×900, для README) и docs/pitch/assets/shot-*.png (×2, для слайдов).

import { execFileSync } from 'node:child_process';
import { mkdirSync, rmSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { DEMO_URL, launch, sleep, skipOnboarding, waitMap } from './browser.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const MEDIA = resolve(here, '../../media');
const ASSETS = resolve(here, '../assets');
mkdirSync(MEDIA, { recursive: true });
mkdirSync(ASSETS, { recursive: true });

const only = process.argv.slice(2);
const want = (name) => !only.length || only.includes(name);

const browser = await launch();

async function open(hash, { mobile = false } = {}) {
  const ctx = await browser.newContext(
    mobile
      ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true }
      : { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 },
  );
  const page = await ctx.newPage();
  await skipOnboarding(page);
  await page.goto(DEMO_URL + hash, { waitUntil: 'load' });
  await waitMap(page, 8000);
  return { ctx, page };
}

/** Сохраняем ×2 для слайдов и уменьшенную копию 1440 px для README. */
async function save(page, name, { mobile = false } = {}) {
  const hi = join(ASSETS, `shot-${name}.png`);
  await page.screenshot({ path: hi });
  const lo = join(MEDIA, `demo-${name}.png`);
  execFileSync('sips', ['-Z', mobile ? '844' : '1440', hi, '--out', lo], { stdio: 'ignore' });
  // Для слайдов храним JPEG ×2: он в несколько раз легче PNG.
  execFileSync('sips', ['-s', 'format', 'jpeg', '-s', 'formatOptions', '88', hi, '--out', hi.replace(/\.png$/, '.jpg')], { stdio: 'ignore' });
  rmSync(hi);
  console.log('saved', name);
}

async function clickText(page, text) {
  await page.getByText(text, { exact: false }).first().click();
}

// 1. Исходная карта при 300 м.
if (want('01-start')) {
  const { ctx, page } = await open('#d=300&n=10');
  await save(page, '01-start');
  await ctx.close();
}

// 2. «Найти 10 лучших мест» с анимацией, затем график.
if (want('02-find10') || want('03-card')) {
  const { ctx, page } = await open('#d=300&n=10');
  await page.locator('.btn--big').click();
  await page.waitForFunction(() => !document.querySelector('.btn--big')?.hasAttribute('disabled'), null, { timeout: 60000 });
  await sleep(2500);
  // Видны и большое число индекса, и график.
  await page.evaluate(() => document.querySelector('.panel__scroll')?.scrollTo({ top: 70 }));
  await sleep(800);
  if (want('02-find10')) await save(page, '02-find10');

  // 3. Карточка места: ход 3 — цепочка «3а, 3б» (КазБСҚА + школа ЭЛКО на ул. Торайгырова).
  if (want('03-card')) {
    await page.evaluate(() => document.querySelector('.panel__scroll')?.scrollTo({ top: 0 }));
    // Маркер перекрыт обёрткой MapLibre — кликаем из страницы.
    await page.evaluate(() => document.querySelector('button.bed[aria-label="Место 3а"]')?.click());
    await sleep(3500);
    await save(page, '03-card');
    // Тот же экран, карточка прокручена к календарю цветения.
    await page.evaluate(() => {
      const c = document.querySelector('.card');
      const cal = c?.querySelector('.bloom, .calendar, table');
      if (c && cal) c.scrollTo({ top: cal.getBoundingClientRect().top - c.getBoundingClientRect().top + c.scrollTop - 90 });
    });
    await sleep(800);
    await save(page, '03b-card-plants');
  }
  await ctx.close();
}

// 4. What-if: своя клумба у школы-гимназии № 113 (точка 1337 в sites.geojson) на исходной карте, без оптимизатора.
export const WHATIF_SITE = 1337;
if (want('04-whatif')) {
  const { ctx, page } = await open(`#d=300&n=10&p=s${WHATIF_SITE}`);
  const bed = page.locator('.bed--user').first();
  const box = await bed.boundingBox();
  if (box) {
    // Приближаем карту колёсиком к клумбе.
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    for (let i = 0; i < 6; i++) {
      await page.mouse.wheel(0, -400);
      await sleep(350);
    }
    await sleep(2500);
  }
  await page.evaluate(() => document.querySelector('.bed--user')?.click());
  await sleep(800);
  await page.getByRole('switch', { name: 'Своя клумба' }).click();
  await sleep(4500);
  await save(page, '04-whatif');
  await ctx.close();
}

// 5. Ползунок 500 м: сеть срастается.
if (want('05-500m')) {
  const { ctx, page } = await open('#d=500&n=10');
  await save(page, '05-500m');
  await ctx.close();
}

// 6. Слой пригодности (экспертная формула).
if (want('07-suitability')) {
  const { ctx, page } = await open('#d=300&n=10');
  await clickText(page, 'Пригодность для опылителей');
  await sleep(3500);
  await save(page, '07-suitability');
  await ctx.close();
}

// 7. Телефон 390×844 после «Найти 10».
if (want('06-mobile')) {
  const { ctx, page } = await open('#d=300&n=10&opt=1', { mobile: true });
  await sleep(1500);
  await save(page, '06-mobile', { mobile: true });
  await ctx.close();
}

await browser.close();
