# Снимок данных OpenStreetMap

`osm_green.json` — ответ Overpass API на запрос из `build_overpass_query` в `scripts/probe_green_network.py`: зелёные зоны в рамке 43.15–43.35° с. ш., 76.75–77.10° в. д. Снимок базы OSM — 2026-11-29T19:37:51Z, 12 225 элементов.

© участники OpenStreetMap. Данные распространяются по лицензии Open Database License (ODbL) 1.0: https://opendatacommons.org/licenses/odbl/1-0/. Лицензия MIT в корне репозитория относится к коду, а не к этим данным.

Точное воспроизведение цифр из `docs/CASE-BREAKDOWN.md`:

```
python scripts/probe_green_network.py --cache-dir data/snapshot
python scripts/probe_bridges.py --cache-dir data/snapshot
python scripts/plot_green_network.py --cache-dir data/snapshot
```

## Площадки для посадки: `osm_sites.json`

Ответ Overpass API на запрос `sites_query()` из `pipeline/osm.py`: way и relation с `amenity` = school, kindergarten, university, college, hospital, clinic в той же рамке, с геометрией (`out geom`). Снимок базы OSM — 2026-11-30T08:20:21Z, 563 элемента, скачан 2026-11-30 13:21 UTC+5 с зеркала из списка `OVERPASS_URLS` пробы. Лицензия та же: © участники OpenStreetMap, ODbL 1.0.

Газоны (`landuse=grass`) для площадок берутся не отсюда, а из `osm_green.json`: запрос «Среда + газоны» их уже содержит.

Сборка файлов для веб-карты на этих снимках:

```
python -m pipeline.build --cache-dir data/snapshot
```
