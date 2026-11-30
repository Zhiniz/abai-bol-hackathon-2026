// Черновое pitch-video: запись экрана демо по сценарию + слайды + синтез голоса (say) + субтитры.
// Источник текста и таймингов — video-segments.json (тот же текст, что в docs/pitch/VIDEO-SCRIPT.md).
// Запуск: DEMO_URL=http://localhost:5173/ node video.mjs  →  docs/pitch/out/draft-video.mp4
// Нужны: macOS say с голосом Milena, ffmpeg/ffprobe, превью слайдов (node render.mjs preview).

import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { DEMO_URL, launch, sleep, skipOnboarding, startRecording } from './browser.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const PITCH = resolve(here, '..');
const OUT = join(PITCH, 'out');
const WORK = join(OUT, 'video');
const FINAL = join(OUT, 'draft-video.mp4');
const W = 1920;
const H = 1080;
const FPS = 30;
const cfg = JSON.parse(readFileSync(join(here, 'video-segments.json'), 'utf8'));
const only = process.argv.slice(2);
mkdirSync(WORK, { recursive: true });

const ff = (args) => execFileSync('ffmpeg', ['-y', '-loglevel', 'error', ...args], { stdio: 'inherit' });
const probe = (f) => Number(execFileSync('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', f]).toString());

// ——— 1. Голос и тайминги ———
const plan = cfg.segments.map((seg) => {
  let t = cfg.lead;
  const parts = seg.parts.map((p, i) => {
    const aiff = join(WORK, `${seg.id}-${i}.aiff`);
    execFileSync('say', ['-v', cfg.voice, '-r', String(cfg.rate), '-o', aiff, p.tts]);
    const d = probe(aiff);
    const part = { ...p, aiff, start: t, dur: d };
    t += d + cfg.gap;
    return part;
  });
  const voiceEnd = t - cfg.gap;
  const dur = Math.max(seg.dur, Math.ceil((voiceEnd + 0.7) * 10) / 10);
  if (dur > seg.dur) console.warn(`! ${seg.id}: голос ${voiceEnd.toFixed(1)} с, сегмент растянут до ${dur} с`);
  parts.forEach((p, i) => (p.end = i + 1 < parts.length ? parts[i + 1].start : dur));
  return { ...seg, parts, dur };
});
let acc = 0;
for (const s of plan) {
  s.at = acc;
  acc += s.dur;
}
console.log(`план: ${acc.toFixed(1)} с`);
writeFileSync(join(WORK, 'timeline.json'), JSON.stringify(plan.map(({ id, at, dur, parts }) => ({ id, at, dur, parts: parts.map(({ sub, start, dur: d }) => ({ sub, start: +(at + start).toFixed(2), dur: +d.toFixed(2) })) })), null, 1));

// ——— 2. Сцены демо ———
const browser = await launch();

async function warmPage(hash) {
  const ctx = await browser.newContext({ viewport: { width: W, height: H } });
  const page = await ctx.newPage();
  await skipOnboarding(page);
  await page.goto(DEMO_URL + hash, { waitUntil: 'load' });
  await page.waitForSelector('.panel', { timeout: 60000 });
  await page.waitForFunction(() => !document.querySelector('.splash'), null, { timeout: 60000 });
  await page.waitForLoadState('networkidle').catch(() => {});
  await sleep(2500);
  return { ctx, page };
}

async function wheelZoom(page, x, y, steps, delta = -180, pause = 260) {
  await page.mouse.move(x, y);
  for (let i = 0; i < steps; i++) {
    await page.mouse.wheel(0, delta);
    await sleep(pause);
  }
}

const SCENES = {
  // Хук: карта при 300 м, медленно приближаемся к краю сети, где много красных одиночек.
  async hook(page, rec, dur) {
    await sleep(2500);
    await wheelZoom(page, 1080, 430, 10, -120, 450);
    while (rec.now() < dur) await sleep(200);
  },
  // «Найти 10 лучших мест»: анимация шагов, потом график.
  async find(page, rec, dur) {
    await sleep(1600);
    await page.locator('.btn--big').click();
    await page.waitForFunction(() => !document.querySelector('.btn--big')?.hasAttribute('disabled'), null, { timeout: 60000 });
    await sleep(800);
    await page.evaluate(() => document.querySelector('.panel__scroll')?.scrollTo({ top: 70, behavior: 'smooth' }));
    while (rec.now() < dur) await sleep(200);
  },
  // Карточка места 3а: цепочка КазБСҚА + школа ЭЛКО, затем календарь цветения.
  async card(page, rec, dur) {
    await sleep(1000);
    await page.evaluate(() => document.querySelector('button.bed[aria-label="Место 3а"]')?.click());
    await sleep(Math.max(0, (dur * 0.42 - rec.now()) * 1000));
    await page.evaluate(() => {
      const c = document.querySelector('.card');
      const cal = c?.querySelector('.bloom, .calendar, table');
      if (c && cal) c.scrollTo({ top: cal.getBoundingClientRect().top - c.getBoundingClientRect().top + c.scrollTop - 120, behavior: 'smooth' });
    });
    while (rec.now() < dur) await sleep(200);
  },
  // Своя клумба у школы-гимназии № 113: включаем режим, приближаемся, ставим клумбу кликом.
  async whatif(page, rec, dur, ctx) {
    const { x, y } = ctx.target;
    await sleep(600);
    await page.getByRole('switch', { name: 'Своя клумба' }).click();
    await sleep(900);
    await wheelZoom(page, x, y, 7, -160, 230);
    await sleep(700);
    await page.mouse.click(x, y);
    while (rec.now() < dur) await sleep(200);
  },
  // Ползунок 300 → 500 м.
  async slider(page, rec, dur) {
    const box = await page.locator('#d-range').boundingBox();
    const at = (m) => box.x + ((m - 100) / 900) * box.width;
    const yy = box.y + box.height / 2;
    await sleep(900);
    await page.mouse.move(at(300), yy);
    await page.mouse.down();
    for (let m = 300; m <= 500; m += 5) {
      await page.mouse.move(at(m), yy);
      await sleep(45);
    }
    await page.mouse.up();
    while (rec.now() < dur) await sleep(200);
  },
};

const HASH = { hook: '#d=300&n=10', find: '#d=300&n=10', card: '#d=300&n=10&opt=1', whatif: '#d=300&n=10', slider: '#d=300&n=10' };

for (const seg of plan.filter((s) => s.kind === 'screen')) {
  const raw = join(WORK, `${seg.id}-screen.mp4`);
  if (only.length && !only.includes(seg.id) && existsSync(raw)) continue;
  let extra = {};
  let pg;
  if (seg.scene === 'whatif') {
    // Узнаём, где на экране точка 1337 (школа-гимназия № 113): ставим её через адрес, запоминаем, убираем.
    pg = await warmPage('#d=300&n=10&p=s1337');
    const b = await pg.page.locator('.bed--user').first().boundingBox();
    extra.target = { x: b.x + b.width / 2, y: b.y + b.height / 2 };
    await pg.ctx.close();
  }
  pg = await warmPage(HASH[seg.scene]);
  const frames = join(WORK, `${seg.id}-frames`);
  rmSync(frames, { recursive: true, force: true });
  const rec = await startRecording(pg.page, frames, { width: W, height: H });
  await SCENES[seg.scene](pg.page, rec, seg.dur, extra);
  await rec.stop(raw, { fps: FPS });
  await pg.ctx.close();
  console.log('сцена', seg.id);
}

// ——— 3. Субтитры: PNG на прозрачном фоне ———
{
  const ctx = await browser.newContext({ viewport: { width: W, height: H } });
  const page = await ctx.newPage();
  for (const seg of plan) {
    for (const [i, p] of seg.parts.entries()) {
      p.png = join(WORK, `${seg.id}-${i}-sub.png`);
      const html = `<!doctype html><meta charset="utf-8">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@500;600&display=block">
<style>html,body{margin:0;background:transparent}
.b{position:absolute;left:50%;bottom:64px;transform:translateX(-50%);max-width:1480px;padding:16px 30px;border-radius:18px;
background:rgba(42,42,32,.86);color:#fffcf5;font:500 40px/1.3 Inter,system-ui,sans-serif;text-align:center}</style>
<div class="b">${p.sub.replace(/&/g, '&amp;').replace(/</g, '&lt;')}</div>`;
      await page.setContent(html, { waitUntil: 'networkidle' });
      await page.evaluate(() => document.fonts.ready);
      await page.screenshot({ path: p.png, omitBackground: true });
    }
  }
  await ctx.close();
}
await browser.close();

// ——— 4. Сегменты: видео + голос + субтитры ———
const segFiles = [];
for (const seg of plan) {
  const out = join(WORK, `${seg.id}-final.mp4`);
  const inputs = [];
  if (seg.kind === 'screen') inputs.push('-i', join(WORK, `${seg.id}-screen.mp4`));
  else inputs.push('-loop', '1', '-framerate', String(FPS), '-i', join(PITCH, 'preview', `${seg.slide}.png`));
  // Тишина + реплики со сдвигом.
  inputs.push('-f', 'lavfi', '-t', String(seg.dur), '-i', 'anullsrc=r=48000:cl=mono');
  seg.parts.forEach((p) => inputs.push('-i', p.aiff));
  seg.parts.forEach((p) => inputs.push('-i', p.png));
  const n = seg.parts.length;
  // Слайд уменьшаем до 82% на фоне цвета бумаги, чтобы субтитры не закрывали его низ.
  const fit = seg.kind === 'slide'
    ? `scale=${Math.round(W * 0.82)}:${Math.round(H * 0.82)},pad=${W}:${H}:${Math.round((W * 0.18) / 2)}:10:color=0xF3EEE2`
    : `scale=${W}:${H}`;
  let f = `[0:v]${fit},fps=${FPS},tpad=stop_mode=clone:stop_duration=${seg.dur},trim=duration=${seg.dur},setpts=PTS-STARTPTS[v0];`;
  seg.parts.forEach((p, i) => {
    f += `[v${i}][${2 + n + i}:v]overlay=0:0:enable='between(t,${p.start.toFixed(2)},${(p.end - 0.05).toFixed(2)})'[v${i + 1}];`;
  });
  seg.parts.forEach((p, i) => {
    const ms = Math.round(p.start * 1000);
    f += `[${2 + i}:a]aresample=48000,aformat=channel_layouts=mono,adelay=${ms}:all=1[a${i}];`;
  });
  f += `[1:a]${seg.parts.map((_, i) => `[a${i}]`).join('')}amix=inputs=${n + 1}:normalize=0:duration=first,atrim=duration=${seg.dur}[aout]`;
  ff([...inputs, '-filter_complex', f, '-map', `[v${n}]`, '-map', '[aout]', '-t', String(seg.dur),
    '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p', '-r', String(FPS),
    '-c:a', 'aac', '-b:a', '160k', '-ar', '48000', '-ac', '1', out]);
  segFiles.push(out);
  console.log('сегмент', seg.id, seg.dur, 'с');
}

// ——— 5. Склейка ———
const list = join(WORK, 'concat.txt');
writeFileSync(list, segFiles.map((f) => `file '${f}'`).join('\n'));
ff(['-f', 'concat', '-safe', '0', '-i', list, '-c', 'copy', '-movflags', '+faststart', FINAL]);
const total = probe(FINAL);
console.log(`готово: ${FINAL} — ${total.toFixed(2)} с ${total <= 120 ? '(≤ 2:00)' : '— ДЛИННЕЕ 2:00!'}`);
// Субтитры отдельным файлом — для загрузки на YouTube и для команды.
const srt = plan.flatMap((s) => s.parts.map((p) => ({ a: s.at + p.start, b: s.at + p.end - 0.05, t: p.sub })));
const ts = (x) => {
  const ms = Math.round(x * 1000);
  const h = String(Math.floor(ms / 3600000)).padStart(2, '0');
  const m = String(Math.floor((ms % 3600000) / 60000)).padStart(2, '0');
  const s = String(Math.floor((ms % 60000) / 1000)).padStart(2, '0');
  return `${h}:${m}:${s},${String(ms % 1000).padStart(3, '0')}`;
};
writeFileSync(join(OUT, 'draft-video.srt'), srt.map((c, i) => `${i + 1}\n${ts(c.a)} --> ${ts(c.b)}\n${c.t}\n`).join('\n'));
