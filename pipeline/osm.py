"""Загрузка данных OpenStreetMap через Overpass: зелёные зоны и площадки для посадки.

Запросы и зеркала — те же, что в пробе (scripts/probe_green_network.py). Ответы кешируются:
по умолчанию берутся закоммиченные снимки data/snapshot; с refresh=True — скачиваются заново.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Mapping

from pipeline import geo
from pipeline.config import BBOX, SNAPSHOT_DIR

GREEN_CACHE = geo.CACHE_NAME  # osm_green.json — ответ на запрос «Среда + газоны»
SITES_CACHE = "osm_sites.json"
# Общественные учреждения с территорией: там можно договориться о цветнике.
SITE_TAGS: Mapping[str, frozenset] = {
    "amenity": frozenset({"school", "kindergarten", "university", "college", "hospital", "clinic"}),
}
RETRIES = 4
RETRY_WAIT_S = 60


def green_query() -> str:
    """Запрос зелёных зон и газонов — ровно как в пробе, чтобы кеш совпадал."""
    return geo.build_overpass_query(BBOX, (geo.HABITAT_TAGS, geo.GRASS_TAGS))


def sites_query() -> str:
    """Запрос школ, детсадов, вузов, колледжей, больниц и поликлиник (way и relation с геометрией)."""
    return geo.build_overpass_query(BBOX, (SITE_TAGS,))


def fetch_with_retries(query: str, cache_path: Path, refresh: bool = False,
                       retries: int = RETRIES, wait_s: float = RETRY_WAIT_S) -> dict:
    """Берёт ответ из кеша или с зеркал Overpass; если все зеркала заняты — ждёт и пробует снова."""
    for attempt in range(1, retries + 1):
        try:
            return geo.fetch_overpass(query, cache_path, refresh)
        except RuntimeError:
            if attempt == retries:
                raise
            time.sleep(wait_s)
    raise RuntimeError("недостижимо")


def load_green(cache_dir: Path = SNAPSHOT_DIR, refresh: bool = False) -> dict:
    return fetch_with_retries(green_query(), Path(cache_dir) / GREEN_CACHE, refresh)


def load_sites(cache_dir: Path = SNAPSHOT_DIR, refresh: bool = False) -> dict:
    return fetch_with_retries(sites_query(), Path(cache_dir) / SITES_CACHE, refresh)


def snapshot_time(payload: Mapping) -> str:
    """Время снимка базы OSM из ответа Overpass."""
    return str(payload.get("osm3s", {}).get("timestamp_osm_base", "неизвестно"))
