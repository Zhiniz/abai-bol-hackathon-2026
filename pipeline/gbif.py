"""Выгрузка наблюдений из GBIF: опылители (presence) и фон с тем же перекосом наблюдателей.

Зачем фон. В GBIF есть только записи «здесь видели пчелу», а записей «здесь пчелы точно нет»
нет. Если сравнивать места с пчёлами со случайными клетками, модель выучит не «где живут
пчёлы», а «где ходят люди с телефонами». Поэтому фон берём из записей других живых существ
(растения, другие насекомые, пауки, грибы), которые наблюдают те же люди тем же способом.
Это приём target-group background: Phillips et al. 2009, Ecological Applications 19(1):181–197,
doi:10.1890/07-2153.1.

Запуск отдельно:  python -m pipeline.gbif [--refresh]
Снимки:           data/snapshot/gbif_pollinators.json, data/snapshot/gbif_background.json
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

from pipeline import geo
from pipeline.config import BBOX, SNAPSHOT_DIR

GBIF_SEARCH_URL = "https://api.gbif.org/v1/occurrence/search"
GBIF_DATASET_URL = "https://api.gbif.org/v1/dataset/"
PAGE_LIMIT = 300  # максимум, который отдаёт API за один запрос
MAX_UNCERTAINTY_M = 1000.0  # записи с погрешностью координат больше 1 км отбрасываем
RETRIES = 5
RETRY_PAUSE_S = 5.0
REQUEST_TIMEOUT_S = 30  # если сервер молчит 30 с — обрываем и повторяем
PARALLEL_PAGES = 4
USER_AGENT = "aracity-pipeline/0.1"
TZ_ALMATY = timezone(timedelta(hours=5))

# taxonKey из GBIF Backbone. Colletidae и Melittidae проверены через /v1/species/match 2026-11-30.
POLLINATOR_TAXA: Mapping[str, int] = {
    "Apidae": 4334,
    "Megachilidae": 7911,
    "Andrenidae": 7901,
    "Halictidae": 7908,
    "Colletidae": 7905,
    "Melittidae": 4345,
    "Syrphidae": 6920,
    "Lepidoptera": 797,
}
# Пчёлы и журчалки — «узкая» группа для проверки устойчивости (без бабочек и ночных молей).
BEES_AND_HOVERFLIES = ("Apidae", "Megachilidae", "Andrenidae", "Halictidae", "Colletidae", "Melittidae", "Syrphidae")

# Фон: группы, которые наблюдают так же (в основном iNaturalist). Птиц не берём: их
# записи чаще идут из чек-листов на «точках» (eBird), это другой перекос.
BACKGROUND_TAXA: Mapping[str, int] = {
    "Plantae": 6,
    "Insecta": 216,  # опылителей из этой выгрузки убираем по полю family/order
    "Arachnida": 367,
    "Fungi": 5,
}

POLLINATOR_SNAPSHOT = SNAPSHOT_DIR / "gbif_pollinators.json"
BACKGROUND_SNAPSHOT = SNAPSHOT_DIR / "gbif_background.json"
FIELDS = (
    "key", "taxon", "lat", "lon", "date", "basisOfRecord",
    "coordinateUncertaintyInMeters", "license", "datasetKey",
)

Fetch = Callable[[str], dict]


def _http_get_json(url: str) -> dict:
    """GET с повторами: GBIF иногда отвечает медленно или 5xx."""
    last_error: Exception | None = None
    for attempt in range(RETRIES):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
            last_error = error
            time.sleep(RETRY_PAUSE_S * (attempt + 1))
    raise RuntimeError(f"GBIF не ответил после {RETRIES} попыток: {url}: {last_error}")


def search_params(bbox: geo.Bbox, taxon_key: int) -> list[tuple[str, object]]:
    """Фильтры запроса: рамка, только с координатами, без геопроблем."""
    return [
        ("decimalLatitude", f"{bbox.south},{bbox.north}"),
        ("decimalLongitude", f"{bbox.west},{bbox.east}"),
        ("hasCoordinate", "true"),
        ("hasGeospatialIssue", "false"),
        ("taxonKey", taxon_key),
    ]


def fetch_taxon(bbox: geo.Bbox, taxon_key: int, fetch: Fetch = _http_get_json, log=print) -> list[dict]:
    """Все записи таксона в рамке страницами по 300 (limit + offset).

    Первая страница говорит, сколько всего записей; остальные страницы качаем
    в 4 потока (GBIF отвечает 2–4 с на страницу) и склеиваем по порядку offset.
    """
    params = search_params(bbox, taxon_key)

    def page_at(offset: int) -> dict:
        query = urllib.parse.urlencode([*params, ("limit", PAGE_LIMIT), ("offset", offset)])
        return fetch(f"{GBIF_SEARCH_URL}?{query}")

    first = page_at(0)
    results: list[dict] = list(first.get("results", []))
    if first.get("endOfRecords", True) or not results:
        return results
    total = int(first.get("count") or 0)
    offsets = list(range(PAGE_LIMIT, max(total, PAGE_LIMIT + 1), PAGE_LIMIT))
    with ThreadPoolExecutor(max_workers=PARALLEL_PAGES) as pool:
        for done, page in enumerate(pool.map(page_at, offsets), start=1):
            results.extend(page.get("results", []))
            if log and done % 10 == 0:
                log(f"  taxonKey {taxon_key}: {len(results)} из {total}")
    return results


def compact(record: Mapping, taxon: str) -> dict:
    """Оставляем только нужные поля (так снимок маленький и читается глазами)."""
    return {
        "key": record.get("key"),
        "taxon": taxon,
        "lat": record.get("decimalLatitude"),
        "lon": record.get("decimalLongitude"),
        "date": (record.get("eventDate") or "")[:10] or None,
        "basisOfRecord": record.get("basisOfRecord"),
        "coordinateUncertaintyInMeters": record.get("coordinateUncertaintyInMeters"),
        "license": record.get("license"),
        "datasetKey": record.get("datasetKey"),
        "family": record.get("family"),
        "order": record.get("order"),
        "status": record.get("occurrenceStatus"),
    }


def is_pollinator(record: Mapping) -> bool:
    """Опылитель ли это по семейству/отряду (нужно, чтобы вычистить их из фона Insecta)."""
    return record.get("family") in POLLINATOR_TAXA or record.get("order") in POLLINATOR_TAXA


def clean(records: Iterable[Mapping], bbox: geo.Bbox = BBOX) -> tuple[list[dict], Counter]:
    """Фильтры качества. Возвращает чистые записи и счётчик причин отбраковки.

    1. нет координат или точка вне рамки;
    2. запись «отсутствует» (ABSENT / NOT_DETECTED);
    3. погрешность координат больше 1000 м (пусто — оставляем: в iNaturalist она часто не указана);
    4. дубликат «та же точка + та же дата» (один и тот же выход наблюдателя).
    """
    dropped: Counter = Counter()
    seen: set[tuple] = set()
    kept: list[dict] = []
    for record in records:
        lat, lon = record.get("lat"), record.get("lon")
        if lat is None or lon is None or not (bbox.south <= lat <= bbox.north and bbox.west <= lon <= bbox.east):
            dropped["вне рамки или без координат"] += 1
            continue
        if record.get("status") in ("ABSENT", "NOT_DETECTED"):
            dropped["запись об отсутствии"] += 1
            continue
        uncertainty = record.get("coordinateUncertaintyInMeters")
        if uncertainty is not None and uncertainty > MAX_UNCERTAINTY_M:
            dropped["погрешность > 1000 м"] += 1
            continue
        signature = (round(lat, 5), round(lon, 5), record.get("date"))
        if signature in seen:
            dropped["дубликат точка+дата"] += 1
            continue
        seen.add(signature)
        kept.append({field: record.get(field) for field in FIELDS})
    return kept, dropped


def dataset_titles(keys: Iterable[str], fetch: Fetch = _http_get_json) -> dict[str, str]:
    """Названия наборов данных — для цитирования в data/snapshot/README.md."""
    titles = {}
    for key in keys:
        try:
            titles[key] = fetch(GBIF_DATASET_URL + key).get("title", "")
        except RuntimeError:
            titles[key] = ""
    return titles


def _summary(records: Sequence[Mapping]) -> dict:
    datasets = Counter(r["datasetKey"] for r in records)
    return {
        "by_taxon": dict(Counter(r["taxon"] for r in records).most_common()),
        "by_basis": dict(Counter(r["basisOfRecord"] for r in records).most_common()),
        "by_license": dict(Counter(r["license"] for r in records).most_common()),
        "by_dataset": dict(datasets.most_common()),
    }


def download(
    taxa: Mapping[str, int],
    bbox: geo.Bbox = BBOX,
    exclude_pollinators: bool = False,
    fetch: Fetch = _http_get_json,
    log=print,
) -> dict:
    """Скачивает таксоны, чистит и возвращает снимок (словарь, готовый к json.dump)."""
    raw: list[dict] = []
    raw_counts: dict[str, int] = {}
    for name, key in taxa.items():
        items = [compact(record, name) for record in fetch_taxon(bbox, key, fetch, log)]
        if exclude_pollinators:
            items = [item for item in items if not is_pollinator(item)]
        raw_counts[name] = len(items)
        if log:
            log(f"{name} ({key}): {len(items)} записей")
        raw.extend(items)
    records, dropped = clean(raw, bbox)
    return {
        "source": "GBIF.org occurrence search API",
        "query": {
            "url": GBIF_SEARCH_URL,
            "params": {k: v for k, v in search_params(bbox, 0) if k != "taxonKey"},
            "taxa": dict(taxa),
            "exclude_pollinator_families": exclude_pollinators,
        },
        "downloaded_at": datetime.now(TZ_ALMATY).isoformat(timespec="seconds"),
        "raw_counts": raw_counts,
        "dropped": dict(dropped),
        "summary": _summary(records),
        "fields": list(FIELDS),
        "records": [[record[field] for field in FIELDS] for record in records],
    }


def records_of(snapshot: Mapping) -> list[dict]:
    """Снимок хранит записи строками-списками (компактно) — превращаем обратно в словари."""
    fields = snapshot["fields"]
    return [dict(zip(fields, row)) for row in snapshot["records"]]


def load_or_download(path: Path, taxa: Mapping[str, int], refresh: bool, exclude_pollinators: bool = False) -> dict:
    """Читает снимок с диска; с refresh=True или без файла — качает из GBIF и сохраняет."""
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    snapshot = download(taxa, exclude_pollinators=exclude_pollinators)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return snapshot


def load_all(refresh: bool = False) -> tuple[dict, dict]:
    """Оба снимка: опылители и фон."""
    pollinators = load_or_download(POLLINATOR_SNAPSHOT, POLLINATOR_TAXA, refresh)
    background = load_or_download(BACKGROUND_SNAPSHOT, BACKGROUND_TAXA, refresh, exclude_pollinators=True)
    return pollinators, background


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Выгрузка GBIF для модели пригодности.")
    parser.add_argument("--refresh", action="store_true", help="скачать заново, не читать снимок")
    args = parser.parse_args(argv)
    pollinators, background = load_all(args.refresh)
    for name, snap in (("опылители", pollinators), ("фон", background)):
        print(f"{name}: {len(snap['records'])} записей после очистки; отброшено {snap['dropped']}")
        print(f"  по таксонам: {snap['summary']['by_taxon']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
