// GIF для README: записываем автопоказ #demo и ускоряем его до ~14 с.
// Запуск: DEMO_URL=http://localhost:5173/ node gif.mjs  →  docs/media/demo.gif (и docs/pitch/out/demo-raw.mp4)
// Нужен ffmpeg в PATH.

import { execFileSync } from 'node:child_process';
import { mkdirSync, rmSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { DEMO_URL, launch, sleep, skipOnboarding, startRecording } from './browser.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const OUT = resolve(here, '../out');
const GIF = resolve(here, '../../media/demo.gif');
mkdirSync(OUT, { recursive: true });

const W = 1440;
const H = 900;
const browser = await launch();
const ctx = await browser.newContext({ viewport: { width: W, height: H } });
const page = await ctx.newPage();
await skipOnboarding(page);
// Загружаем заранее, чтобы данные и тайлы были в кеше, потом перезапускаем #demo уже под запись.
await page.goto(DEMO_URL + '#d=300', { waitUntil: 'load' });
await page.waitForSelector('.panel', { timeout: 60000 });
await page.waitForLoadState('networkidle').catch(() => {});
const frames = join(OUT, 'gif-frames');
rmSync(frames, { recursive: true, force: true });
await page.goto('about:blank');
const rec = await startRecording(page, frames, { width: W, height: H });
await page.goto(DEMO_URL + '#demo', { waitUntil: 'load' });
await page.waitForFunction(() => !document.querySelector('.splash') && document.querySelector('.panel'), null, { timeout: 60000 });
const start = rec.now() + 1.0;
await page.waitForSelector('.bed--user', { timeout: 120000 });
await sleep(9000);
const end = rec.now();
const raw = join(OUT, 'demo-raw.mp4');
await rec.stop(raw);
await browser.close();

const dur = end - start;
const speed = dur / 14;
console.log(`запись ${dur.toFixed(1)} с, ускорение ×${speed.toFixed(2)}`);
const filter = `trim=start=${start.toFixed(2)}:end=${end.toFixed(2)},setpts=(PTS-STARTPTS)/${speed.toFixed(3)},fps=10,scale=900:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle`;
execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', raw, '-filter_complex', filter, '-loop', '0', GIF], { stdio: 'inherit' });
console.log(`demo.gif: ${(statSync(GIF).size / 1e6).toFixed(2)} МБ`);
