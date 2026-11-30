// Общий запуск Chromium для скриншотов, рендера слайдов и записи видео.
// Берём уже установленный браузер Playwright (~/Library/Caches/ms-playwright), сам Playwright MCP не нужен.

import { chromium } from 'playwright-core';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readdirSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';

export const DEMO_URL = process.env.DEMO_URL ?? 'https://zhiniz.github.io/abai-bol-hackathon-2026/';

function findChromium() {
  if (process.env.CHROMIUM_PATH) return process.env.CHROMIUM_PATH;
  const root = join(homedir(), 'Library/Caches/ms-playwright');
  if (!existsSync(root)) return undefined;
  const dirs = readdirSync(root).filter((d) => d.startsWith('chromium-')).sort().reverse();
  for (const d of dirs) {
    for (const rel of [
      'chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing',
      'chrome-mac/Chromium.app/Contents/MacOS/Chromium',
      'chrome-linux/chrome',
    ]) {
      const p = join(root, d, rel);
      if (existsSync(p)) return p;
    }
  }
  return undefined;
}

export async function launch() {
  return chromium.launch({
    executablePath: findChromium(),
    headless: true,
    // WebGL для MapLibre в headless. На Mac видеокарта (Metal) даёт ~60 fps, SwiftShader — ~10 fps.
    // SOFTWARE_GL=1 — программный рендер, если GPU недоступен (например, в CI).
    args: process.env.SOFTWARE_GL
      ? ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--font-render-hinting=none']
      : ['--enable-gpu', '--ignore-gpu-blocklist', '--font-render-hinting=none'],
  });
}

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Ждём, пока карта загрузится: панель видна и сплэш пропал. */
export async function waitMap(page, extra = 2500) {
  await page.waitForSelector('.panel', { timeout: 60000 });
  await page.waitForFunction(() => !document.querySelector('.splash'), null, { timeout: 60000 });
  // Подложка и тайлы догружаются после сплэша.
  await page.waitForLoadState('networkidle', { timeout: 30000 }).catch(() => {});
  await sleep(extra);
}

/**
 * Запись экрана через CDP screencast: JPEG-кадры с метками времени → ffconcat → MP4 30 fps.
 * Качество выше, чем у recordVideo, и не нужен ffmpeg из комплекта Playwright.
 */
export async function startRecording(page, dir, { width, height, quality = 88 } = {}) {
  mkdirSync(dir, { recursive: true });
  const cdp = await page.context().newCDPSession(page);
  const frames = [];
  let n = 0;
  cdp.on('Page.screencastFrame', async ({ data, metadata, sessionId }) => {
    const file = join(dir, `f${String(n++).padStart(6, '0')}.jpg`);
    writeFileSync(file, Buffer.from(data, 'base64'));
    frames.push({ file, t: metadata.timestamp });
    cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
  });
  await cdp.send('Page.startScreencast', { format: 'jpeg', quality, maxWidth: width, maxHeight: height, everyNthFrame: 1 });
  const wall0 = Date.now() / 1000;
  return {
    /** Секунды от начала записи (по часам Node; кадры — по часам браузера, они близки). */
    now: () => Date.now() / 1000 - wall0,
    async stop(mp4, { fps = 30 } = {}) {
      await cdp.send('Page.stopScreencast').catch(() => {});
      await sleep(300);
      if (!frames.length) throw new Error('screencast: нет кадров');
      const t0 = wall0;
      // Кадр показывается, пока не придёт следующий; первый растягиваем от начала записи.
      const lines = ['ffconcat version 1.0'];
      frames.forEach((f, i) => {
        const start = i === 0 ? t0 : f.t;
        const next = i + 1 < frames.length ? frames[i + 1].t : f.t + 0.5;
        lines.push(`file '${f.file}'`, `duration ${Math.max(0.001, next - start).toFixed(4)}`);
      });
      lines.push(`file '${frames.at(-1).file}'`);
      const list = join(dir, 'frames.ffconcat');
      writeFileSync(list, lines.join('\n'));
      execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', list,
        '-vf', `fps=${fps},scale=${width}:${height}:flags=lanczos,format=yuv420p`, '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', mp4], { stdio: 'inherit' });
      return { frames: frames.length, firstFrameOffset: frames[0].t - t0 };
    },
  };
}

/** Убираем онбординг, если он показан. */
export async function skipOnboarding(page) {
  await page.addInitScript(() => {
    try {
      localStorage.setItem('aracity:onboarded', '1');
    } catch {}
  });
}
