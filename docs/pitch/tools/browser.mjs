// Общий запуск Chromium для скриншотов, рендера слайдов и записи видео.
// Берём уже установленный браузер Playwright (~/Library/Caches/ms-playwright), сам Playwright MCP не нужен.

import { chromium } from 'playwright-core';
import { existsSync, readdirSync } from 'node:fs';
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
    // WebGL для MapLibre в headless: программный рендер.
    args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist', '--font-render-hinting=none'],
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

/** Убираем онбординг, если он показан. */
export async function skipOnboarding(page) {
  await page.addInitScript(() => {
    try {
      localStorage.setItem('aracity:onboarded', '1');
    } catch {}
  });
}
