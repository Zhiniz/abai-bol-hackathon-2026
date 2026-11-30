// Рендер слайдов docs/pitch/slides/NN.html:
//   preview  → docs/pitch/preview/NN.png (1920×1080)
//   pdf      → docs/pitch/AraCity.pdf (вектор, текст выделяется)
//   pptx     → docs/pitch/out/pptx/NN-bg.png (фон ×2 без текста) + NN.json (текст с координатами) для build_pptx.py
// Запуск: node render.mjs [preview] [pdf] [pptx] [--only 03]

import { mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { launch } from './browser.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const PITCH = resolve(here, '..');
const SLIDES = join(PITCH, 'slides');
const DATA = resolve(PITCH, '../../web/public/data');
const args = process.argv.slice(2);
const onlyIdx = args.indexOf('--only');
const only = onlyIdx >= 0 ? args[onlyIdx + 1].split(',') : null;
const modes = args.filter((a, i) => !a.startsWith('--') && (onlyIdx < 0 || i !== onlyIdx + 1));
const want = (m) => !modes.length || modes.includes(m);

const files = readdirSync(SLIDES).filter((f) => /^\d\d\.html$/.test(f)).sort().filter((f) => !only || only.includes(f.slice(0, 2)));

// Данные продукта для графиков и календаря — те же файлы, что читает карта.
const DATASET = {
  results: JSON.parse(readFileSync(join(DATA, 'results.json'), 'utf8')),
  plants: JSON.parse(readFileSync(join(DATA, 'plants.json'), 'utf8')),
  meta: JSON.parse(readFileSync(join(DATA, 'meta.json'), 'utf8')),
};
const initData = `window.DATASET = ${JSON.stringify(DATASET)};`;

const browser = await launch();

async function openSlide(url, scale = 1) {
  const ctx = await browser.newContext({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: scale });
  const page = await ctx.newPage();
  await page.addInitScript(initData);
  await page.goto(url, { waitUntil: 'networkidle' });
  await page.evaluate(async () => {
    await document.fonts.ready;
    await Promise.all([...document.images].map((i) => (i.complete ? null : new Promise((r) => (i.onload = i.onerror = r)))));
  });
  await page.waitForTimeout(300);
  return { ctx, page };
}

/** Текст из [data-t]: строки как их разбил браузер, со стилями кусков. */
function extractText() {
  const toHex = (c) => {
    const m = c.match(/\d+(\.\d+)?/g)?.map(Number) ?? [0, 0, 0];
    return m.slice(0, 3).map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');
  };
  const boxes = [];
  document.querySelectorAll('[data-t]').forEach((el) => {
    const cs = getComputedStyle(el);
    const items = [];
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      const p = node.parentElement;
      const s = getComputedStyle(p);
      if (s.display === 'none' || s.visibility === 'hidden') continue;
      const style = {
        family: s.fontFamily.split(',')[0].replace(/['"]/g, '').trim(),
        size: parseFloat(s.fontSize),
        bold: Number(s.fontWeight) >= 600,
        italic: s.fontStyle === 'italic',
        color: toHex(s.color),
        upper: s.textTransform === 'uppercase',
        spacing: s.letterSpacing === 'normal' ? 0 : parseFloat(s.letterSpacing),
      };
      const text = node.textContent;
      for (let i = 0; i < text.length; i++) {
        const r = document.createRange();
        r.setStart(node, i);
        r.setEnd(node, i + 1);
        const rect = [...r.getClientRects()].find((q) => q.width > 0 || q.height > 0);
        if (!rect) continue;
        items.push({ ch: text[i], top: rect.top, bottom: rect.bottom, left: rect.left, right: rect.right, style });
      }
    }
    if (!items.length) return;
    // Строки: новая, когда символ заметно ниже предыдущего.
    const lines = [];
    for (const it of items) {
      const last = lines.at(-1);
      const mid = (it.top + it.bottom) / 2;
      if (!last || mid > last.bottom + 2 || (mid > last.mid + it.style.size * 0.6)) lines.push({ top: it.top, bottom: it.bottom, mid, items: [it] });
      else {
        last.items.push(it);
        last.top = Math.min(last.top, it.top);
        last.bottom = Math.max(last.bottom, it.bottom);
      }
    }
    const out = lines.map((ln) => {
      const runs = [];
      for (const it of ln.items) {
        const key = JSON.stringify(it.style);
        const ch = it.style.upper ? it.ch.toUpperCase() : it.ch;
        if (runs.length && runs.at(-1).key === key) runs.at(-1).text += ch;
        else runs.push({ key, text: ch, ...it.style });
      }
      runs.forEach((r) => delete r.key);
      // Пробелы по краям строки браузер не рисует.
      if (runs.length) {
        runs[0].text = runs[0].text.replace(/^\s+/, '');
        runs.at(-1).text = runs.at(-1).text.replace(/\s+$/, '');
      }
      const left = Math.min(...ln.items.map((i) => i.left));
      const right = Math.max(...ln.items.map((i) => i.right));
      return { top: ln.top, bottom: ln.bottom, left, right, runs: runs.filter((r) => r.text) };
    });
    const r = el.getBoundingClientRect();
    const align = cs.textAlign === 'center' ? 'center' : cs.textAlign === 'right' || cs.textAlign === 'end' ? 'right' : 'left';
    // Слева — по самим строкам (отступ под маркер списка остаётся на фоне), по центру и справа — по блоку.
    boxes.push({
      left: align === 'left' ? Math.min(...out.map((l) => l.left)) : Math.min(r.left, ...out.map((l) => l.left)),
      right: align === 'left' ? Math.max(...out.map((l) => l.right)) : Math.max(r.right, ...out.map((l) => l.right)),
      top: out[0].top,
      align,
      lineHeight: cs.lineHeight === 'normal' ? parseFloat(cs.fontSize) * 1.2 : parseFloat(cs.lineHeight),
      lines: out,
    });
  });
  return boxes;
}

const PREVIEW = join(PITCH, 'preview');
const PPTX = join(PITCH, 'out/pptx');
mkdirSync(PREVIEW, { recursive: true });
mkdirSync(PPTX, { recursive: true });

for (const f of files) {
  const nn = f.slice(0, 2);
  const url = pathToFileURL(join(SLIDES, f)).href;
  if (want('preview')) {
    const { ctx, page } = await openSlide(url, 1);
    await page.screenshot({ path: join(PREVIEW, `${nn}.png`) });
    await ctx.close();
    console.log('preview', nn);
  }
  if (want('pptx')) {
    const { ctx, page } = await openSlide(url, 2);
    const boxes = await page.evaluate(extractText);
    writeFileSync(join(PPTX, `${nn}.json`), JSON.stringify({ boxes }, null, 1));
    await page.addStyleTag({ content: '[data-t], [data-t] * { color: transparent !important; -webkit-text-fill-color: transparent !important; text-shadow: none !important; }' });
    await page.waitForTimeout(150);
    await page.screenshot({ path: join(PPTX, `${nn}-bg.png`) });
    await ctx.close();
    console.log('pptx data', nn, boxes.length, 'текстовых блоков');
  }
}

if (want('pdf') && !only) {
  // Один документ из всех слайдов: стили каждого слайда уникальны (.s1, .s2…), поэтому их можно сложить.
  const styles = [];
  const sections = [];
  for (const f of files) {
    const html = readFileSync(join(SLIDES, f), 'utf8');
    styles.push(...[...html.matchAll(/<style>([\s\S]*?)<\/style>/g)].map((m) => m[1]));
    sections.push(html.match(/<section[\s\S]*<\/section>/)[0]);
    // Скрипты слайдов (графики) тоже переносим.
    sections.push(...[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => `<script>${m[1]}</script>`));
  }
  const deck = `<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>AraCity</title>
<link rel="stylesheet" href="deck.css"><script src="deck.js"></script><style>${styles.join('\n')}
body{background:var(--paper)}</style></head><body>${sections.join('\n')}</body></html>`;
  const deckPath = join(SLIDES, '_deck.html');
  writeFileSync(deckPath, deck);
  const { ctx, page } = await openSlide(pathToFileURL(deckPath).href, 1);
  await page.pdf({ path: join(PITCH, 'AraCity.pdf'), width: '1920px', height: '1080px', printBackground: true, preferCSSPageSize: true });
  await ctx.close();
  console.log('pdf готов');
}

await browser.close();
