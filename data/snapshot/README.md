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

# Здания и дороги OpenStreetMap

`osm_urban.json` — ужатый ответ Overpass на запрос `urban_query()` из `pipeline/features.py`: центры всех полигонов `building` (214 329) и линии автодорог `highway` = motorway … service (42 744) в той же рамке. Снимок базы OSM — 2026-11-30T08:22:19Z. Координаты округлены до 5 знаков. Полный ответ (92 МБ) кешируется в `data/raw/` и в git не попадает. Лицензия та же — ODbL 1.0, © участники OpenStreetMap.

## Препятствия для клумб: `osm_obstacles.json`

В `osm_urban.json` у зданий есть только центры, а у дорог нет типа и нет железной дороги. Точкам посадки нужны контуры, поэтому сделан отдельный запрос `tile_query()` из `pipeline/obstacles.py`:
- way `building` с геометрией;
- way `highway` = motorway … service с тегами;
- way `railway` = rail, light_rail, narrow_gauge, tram.

Рамка разрезана на 4 × 4 плитки, всего 259 586 элементов. Скачано 2026-11-30 13:54–14:00 UTC+5, снимки базы OSM по плиткам — от 2026-11-30T08:53:51Z до 09:00:00Z, в файле указан самый ранний. Сырые ответы (152 МБ) лежат в `data/raw/osm_obstacles_NN.json`, в git они не попадают.

В снимок попало только то, что лежит ближе 30 м к какой-нибудь площадке, без тоннелей и без `building=no`: 10 087 контуров зданий и 11 330 линий. Среди линий 6559 `service`, 1662 `residential`, 1018 `secondary`, 917 `tertiary`, 586 `primary`, 18 `rail` и др. Трамвайных путей рядом с площадками нет. Координаты — 6 знаков. Лицензия — ODbL 1.0, © участники OpenStreetMap.

## Спортплощадки, стоянки, гаражи и кольца: `osm_blockers.json`

После полевой проверки по спутнику (`docs/evals/field-check.md`) оказалось, что точки посадки попадают на спортплощадки, стоянки и островки развязок: их нет в `osm_obstacles.json`. Отдельный запрос `blockers_query()` из `pipeline/obstacles.py` по всей рамке: way и relation с `leisure` = pitch, track, stadium, sports_centre; `amenity=parking` и `parking` = surface, multi-storey, rooftop, garage_boxes, carports; `landuse=garages`; way с `junction=roundabout`. Один запрос, 3759 элементов, скачан 2026-11-30 14:56 UTC+5 (`python -m pipeline.obstacles --blockers`), снимок базы OSM — 2026-11-30T09:54:58Z. Сырой ответ лежит в `data/raw/osm_blockers_raw.json`, в git не попадает.

В снимок попало только то, что ближе 30 м к площадкам, без подземных и уличных стоянок: 621 спортивный объект, 1020 стоянок, 14 гаражей, 40 кусков кольцевых развязок. Полигон хранится внешним контуром, линия (беговая дорожка, кольцо) — линией. Координаты — 6 знаков. Лицензия — ODbL 1.0, © участники OpenStreetMap.

## Адреса точек посадки: `nominatim.json`

Это кеш обратного геокодирования Nominatim (`https://nominatim.openstreetmap.org/reverse`, `format=jsonv2`, `accept-language=ru`, `zoom=18`). Его пишет `python -m pipeline.geocode --cache-dir data/snapshot`.

Запрашивали только точки, которые попали в жадный выбор или сортировку хоть в одном сценарии `results.json`: 75 точек, из них у 73 нет адреса в OSM. Запросов было 73, по одному не чаще раза в 1,1 с, User-Agent `aracity-hackathon-pipeline/0.1`. Время запросов — 2026-11-30 14:04–14:06 UTC+5. Адрес нашёлся у 72 точек, номер дома — у 20.

Ключ записи — координаты точки с 5 знаками (`"широта,долгота"`). Из ответа храним только `address`, `display_name`, `osm_type`, `osm_id` и `licence`. Сборка карты читает адреса только из этого файла и в сеть не ходит. Данные — © участники OpenStreetMap, ODbL 1.0.

# Снимок данных GBIF

Выгрузка через GBIF occurrence search API (`https://api.gbif.org/v1/occurrence/search`, страницы по 300 записей) кодом `pipeline/gbif.py`. Фильтры: рамка 43.15–43.35° с. ш., 76.75–77.10° в. д., `hasCoordinate=true`, `hasGeospatialIssue=false`. После выгрузки отброшены записи с погрешностью координат больше 1000 м и дубликаты «та же точка + та же дата». Записи хранятся строками в порядке поля `fields`: `key, taxon, lat, lon, date, basisOfRecord, coordinateUncertaintyInMeters, license, datasetKey`. `key` — номер записи GBIF: запись открывается по адресу `https://www.gbif.org/occurrence/<key>`.

- `gbif_pollinators.json` — опылители: Apidae 4334, Megachilidae 7911, Andrenidae 7901, Halictidae 7908, Colletidae 7905, Melittidae 4345, Syrphidae 6920, Lepidoptera 797 (taxonKey из GBIF Backbone, Colletidae и Melittidae найдены через `/v1/species/match`). Выгружено 2026-11-30 13:22 UTC+5. До очистки 2255 записей, после — 1401 (отброшено 632 дубликата и 222 записи с погрешностью > 1000 м). Colletidae и Melittidae в рамке — 0 записей.
- `gbif_background.json` — фон с тем же перекосом наблюдателей (target-group background, Phillips et al. 2009, doi:10.1890/07-2153.1): Plantae 6, Insecta 216 без семейств и отрядов опылителей, Arachnida 367, Fungi 5. Выгружено 2026-11-30 13:48 UTC+5. До очистки 21 390 записей (Plantae 16 856, Insecta без опылителей 2290, Arachnida 1439, Fungi 805), после — 15 578 (отброшено 4171 дубликат и 1641 запись с погрешностью > 1000 м). После очистки: Plantae 12 681, Insecta 1771, Fungi 629, Arachnida 497; из них наблюдения людей (`HUMAN_OBSERVATION`) — 15 167.

**Источники записей.** Опылители: iNaturalist Research-grade Observations — 1261 запись из 1401 (doi:10.15468/ab3s5x); остальные 140 — из 11 наборов, в основном музейные коллекции и штрихкодирование: Estonian University of Life Sciences Entomological Collection — 60 (doi:10.15468/qn6223), iBOL — 19 (doi:10.15468/inygc6), University of Tartu Natural History Museum — 17 (doi:10.15468/6hfnux), Observation.org — 11 (doi:10.15468/5nilie) и др. Фон: iNaturalist — 14 664 из 15 578, Pl@ntNet automatically identified occurrences — 392 (doi:10.15468/mma2ec), Spider fauna of the Balkhash-Alakol basin, IZRK collection — 113 (doi:10.15468/5wwewh), Pl@ntNet observations — 66 (doi:10.15468/gtebaa); всего 64 набора. Полные счётчики по `datasetKey` — в поле `summary.by_dataset` каждого файла.

**Лицензии записей.** Опылители: CC BY-NC 4.0 — 1101, CC BY 4.0 — 249, CC0 — 51. Фон: CC BY-NC 4.0 — 11 975, CC BY 4.0 — 3481, CC0 — 122. Записи CC BY-NC нельзя использовать в коммерческих целях; для некоммерческого школьного проекта это допустимо с указанием авторства.

**Цитирование.** Выгрузка сделана через search API, а не через download API, поэтому единого DOI на выгрузку нет (download API требует учётной записи GBIF — не делали). Ссылка: GBIF.org (30 November 2026) GBIF Occurrence Search, https://api.gbif.org/v1/occurrence/search, фильтры выше; плюс DOI наборов данных из списка выше.

Воспроизведение модели на этих снимках без сети: `python -m pipeline.model`. Перевыгрузка GBIF и зданий с дорогами из OSM (перезаписывает снимки): `python -m pipeline.model --refresh`.
