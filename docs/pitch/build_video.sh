#!/usr/bin/env bash
# Черновое pitch-video AraCity (≤ 2:00): запись экрана демо по сценарию, слайды,
# озвучка синтезом `say -v Milena`, субтитры поверх кадра. Финальную озвучку делает команда.
#
#   bash docs/pitch/build_video.sh            # демо с GitHub Pages
#   DEMO_URL=http://localhost:5173/ bash docs/pitch/build_video.sh   # с локального `npm run dev`
#
# Результат: docs/pitch/out/draft-video.mp4 и draft-video.srt (папка out/ в .gitignore).
# Нужны: macOS (say, голос Milena), Node.js, ffmpeg/ffprobe, Chromium из кеша Playwright
# (~/Library/Caches/ms-playwright) или CHROMIUM_PATH.
set -euo pipefail

cd "$(dirname "$0")/tools"

say -v '?' | grep -q '^Milena' || { echo "Нет голоса Milena: Системные настройки → Универсальный доступ → Устный контент → Голоса"; exit 1; }
command -v ffmpeg >/dev/null || { echo "Нужен ffmpeg (brew install ffmpeg)"; exit 1; }

[ -d node_modules ] || npm ci --silent

# Слайды для сегментов «проблема», «цифры», «призыв» берём из превью.
node render.mjs preview

node video.mjs "$@"

ffprobe -v error -show_entries format=duration -of csv=p=0 ../out/draft-video.mp4 \
  | awk '{ printf "Длительность: %.1f с\n", $1; if ($1 > 120) { print "ДЛИННЕЕ 2:00 — сократите текст в tools/video-segments.json"; exit 1 } }'
