"""Адреса для точек посадки: обратное геокодирование Nominatim (OpenStreetMap).

У большинства площадок в OSM нет addr:street. Для точек, которые оптимизатор выбрал хоть в одном
сценарии (жадный выбор и сортировка, N до 20, все пороги и все три веса), спрашиваем Nominatim
«что по этому адресу» и кешируем ответы в data/snapshot/nominatim.json. Сборка карты берёт адреса
только из кеша и в сеть не ходит.

Запуск (с сетью, дописывает кеш):  python -m pipeline.geocode --cache-dir data/snapshot

Правила Nominatim (https://operations.osmfoundation.org/policies/nominatim/): не чаще 1 запроса
в секунду, понятный User-Agent, результаты кешировать. Данные — © участники OpenStreetMap, ODbL 1.0.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Mapping, Sequence

NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
USER_AGENT = "aracity-hackathon-pipeline/0.1"
PARAMS = {"format": "jsonv2", "accept-language": "ru", "zoom": "18"}
MIN_INTERVAL_S = 1.1  # чуть больше секунды между запросами
CACHE_NAME = "nominatim.json"
UTC5 = timezone(timedelta(hours=5))
ROAD_KEYS = ("road", "pedestrian", "footway", "path", "square")
DISTRICT_KEYS = ("suburb", "city_district", "neighbourhood", "quarter", "residential", "borough")


def key_of(lon: float, lat: float) -> str:
    """Ключ кеша — координаты точки с 5 знаками, как в sites.geojson."""
    return f"{lat:.5f},{lon:.5f}"


def format_address(response: Mapping) -> str | None:
    """«Улица, дом», просто «улица», а если улицы нет — район. None, если ничего нет."""
    address = response.get("address") or {}
    road = next((address[k] for k in ROAD_KEYS if address.get(k)), None)
    if road:
        number = address.get("house_number")
        return f"{road}, {number}" if number else road
    return next((address[k] for k in DISTRICT_KEYS if address.get(k)), None)


def load_cache(cache_dir: Path) -> dict:
    path = Path(cache_dir) / CACHE_NAME
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"source": "Nominatim reverse geocoding, data © OpenStreetMap contributors, ODbL 1.0",
            "service": NOMINATIM_URL, "params": PARAMS, "user_agent": USER_AGENT, "entries": {}}


def save_cache(cache_dir: Path, cache: Mapping) -> None:
    path = Path(cache_dir) / CACHE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = dict(sorted(cache["entries"].items()))
    path.write_text(json.dumps({**cache, "entries": entries}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def addresses(cache: Mapping) -> dict[str, str]:
    """Ключ точки → готовый адрес (только там, где Nominatim что-то нашёл)."""
    out = {}
    for key, entry in cache.get("entries", {}).items():
        text = format_address(entry.get("response") or {})
        if text:
            out[key] = text
    return out


def _reverse(lon: float, lat: float, timeout: float = 30) -> dict:
    query = urllib.parse.urlencode({**PARAMS, "lat": f"{lat:.5f}", "lon": f"{lon:.5f}"})
    request = urllib.request.Request(f"{NOMINATIM_URL}?{query}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    # Храним только нужное: адрес, подпись и ссылку на объект OSM.
    return {k: payload.get(k) for k in ("address", "display_name", "osm_type", "osm_id", "licence", "error")}


def fill(cache_dir: Path, points: Iterable[tuple[float, float]], reverse=_reverse,
         interval_s: float = MIN_INTERVAL_S) -> int:
    """Дописывает в кеш ответы для точек (lon, lat), которых там ещё нет. Возвращает число запросов."""
    cache = load_cache(cache_dir)
    asked = 0
    for lon, lat in points:
        key = key_of(lon, lat)
        if key in cache["entries"]:
            continue
        if asked:
            time.sleep(interval_s)
        response = None
        for attempt in range(3):  # сеть может моргнуть; ждём и пробуем ещё раз
            try:
                response = reverse(lon, lat)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(10 * (attempt + 1))
        cache["entries"][key] = {"fetched_at": datetime.now(UTC5).isoformat(timespec="seconds"),
                                 "response": response}
        asked += 1
        save_cache(cache_dir, cache)  # сохраняем сразу: прерванный запуск не теряет ответы
    return asked


def chosen_points(results: Mapping) -> list[int]:
    """Все точки, которые попали в жадный выбор или сортировку хоть в одном сценарии results.json."""
    found: set[int] = set()
    for section in ("scenarios", "scenarios_area", "scenarios_quality"):
        for scenario in (results.get(section) or {}).values():
            for key in ("greedy", "sort"):
                for step in scenario.get(key, []):
                    found.update(step["sites"])
    return sorted(found)


def main(argv: Sequence[str] | None = None) -> int:
    from pipeline.build import attach, build_network, results_json, to_lonlat
    from pipeline.config import SNAPSHOT_DIR

    parser = argparse.ArgumentParser(description="Обратное геокодирование выбранных точек посадки.")
    parser.add_argument("--cache-dir", default=str(SNAPSHOT_DIR))
    args = parser.parse_args(argv)
    cache_dir = Path(args.cache_dir)
    built = attach(build_network(cache_dir))
    ids = chosen_points(results_json(built.network(), built.points))
    todo = []
    for i in ids:
        point = built.points[i]
        if built.sites[point.site].address:
            continue  # адрес уже есть в OSM
        lon, lat = to_lonlat(point.geom).coords[0]
        todo.append((lon, lat))
    print(f"Выбранных точек: {len(ids)}, без адреса в OSM: {len(todo)}", file=sys.stderr)
    asked = fill(cache_dir, todo)
    print(f"Новых запросов к Nominatim: {asked}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
