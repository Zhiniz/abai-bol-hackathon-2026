"""Препятствия для клумбы: здания, дороги и железная дорога из OSM.

Клумбу нельзя ставить на здание или проезжую часть. Поэтому точку посадки сдвигаем внутри
её клетки так, чтобы она была не ближе 3 м к зданию и вне полосы дороги (pipeline/sites.py).

В data/snapshot/osm_urban.json (снимок модели пригодности) у зданий только центры, а у дорог нет типа,
поэтому здесь свой запрос: контуры зданий, дороги с тегом highway и пути railway. Город режем на
плитки, чтобы ответ Overpass не был слишком большим. Сырые ответы — в data/raw/ (в git не попадают),
в снимок data/snapshot/osm_obstacles.json кладём только то, что лежит ближе 30 м к площадкам.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping, Sequence

from shapely import STRtree
from shapely.geometry import LineString, Polygon
from shapely.geometry.base import BaseGeometry

from pipeline.config import BBOX, RAW_DIR, base
from pipeline.osm import fetch_with_retries

OBSTACLES_CACHE = "osm_obstacles.json"
TILES = 4  # рамка режется на TILES × TILES плиток
NEAR_SITES_M = 30.0  # в снимок берём препятствия ближе этого к площадкам
BUILDING_CLEARANCE_M = 3.0
# Половина ширины полосы, которую занимает путь, от оси, м. Это НАША оценка типичной ширины проезжей
# части с обочиной по классу дороги, а не измерение: в OSM ширина почти нигде не указана.
HALF_WIDTH_M: Mapping[str, float] = {
    "motorway": 12.0, "trunk": 12.0, "primary": 10.0, "secondary": 8.0, "tertiary": 6.0,
    "motorway_link": 5.0, "trunk_link": 5.0, "primary_link": 5.0, "secondary_link": 5.0, "tertiary_link": 5.0,
    "unclassified": 4.0, "residential": 4.0, "living_street": 3.0, "service": 3.0,
    "rail": 5.0, "light_rail": 4.0, "narrow_gauge": 4.0, "tram": 3.5,
}
HIGHWAYS = tuple(key for key in HALF_WIDTH_M if key not in ("rail", "light_rail", "narrow_gauge", "tram"))
RAILWAYS = ("rail", "light_rail", "narrow_gauge", "tram")
UNDERGROUND = frozenset({"yes", "building_passage", "culvert"})


def tile_boxes(bbox: base.Bbox = BBOX, tiles: int = TILES) -> list[tuple[float, float, float, float]]:
    """Плитки рамки (юг, запад, север, восток)."""
    dlat, dlon = (bbox.north - bbox.south) / tiles, (bbox.east - bbox.west) / tiles
    return [(round(bbox.south + i * dlat, 6), round(bbox.west + j * dlon, 6),
             round(bbox.south + (i + 1) * dlat, 6), round(bbox.west + (j + 1) * dlon, 6))
            for i in range(tiles) for j in range(tiles)]


def tile_query(tile: tuple[float, float, float, float]) -> str:
    area = "({},{},{},{})".format(*tile)
    highway = "|".join(HIGHWAYS)
    railway = "|".join(RAILWAYS)
    return (f"[out:json][timeout:{base.OVERPASS_TIMEOUT_S}];("
            f'way["building"]{area};way["highway"~"^({highway})$"]{area};way["railway"~"^({railway})$"]{area};'
            f");out geom qt;")


def fetch_tiles(raw_dir: Path = RAW_DIR, refresh: bool = False) -> list[dict]:
    """Ответы Overpass по всем плиткам (из кеша data/raw/ или с зеркал)."""
    return [fetch_with_retries(tile_query(tile), Path(raw_dir) / f"osm_obstacles_{n:02d}.json", refresh)
            for n, tile in enumerate(tile_boxes())]


def _lonlat(points: Sequence[Mapping[str, float] | None]) -> list[list[float]]:
    return [[round(p["lon"], 6), round(p["lat"], 6)] for p in points if p]


def classify(tags: Mapping[str, str]) -> str | None:
    """Что это за препятствие: 'building', тип дороги или пути; None — не препятствие (тоннель, building=no)."""
    if tags.get("tunnel") in UNDERGROUND or tags.get("location") == "underground":
        return None
    if tags.get("building") and tags["building"] != "no":
        return "building"
    if tags.get("highway") in HALF_WIDTH_M:
        return tags["highway"]
    if tags.get("railway") in HALF_WIDTH_M:
        return tags["railway"]
    return None


def compact(payloads: Sequence[Mapping], near: Sequence[BaseGeometry], near_m: float = NEAR_SITES_M,
            bbox: base.Bbox = BBOX) -> dict:
    """Ужатый снимок: здания и пути (без повторов между плитками) ближе near_m к геометриям near."""
    tree = STRtree(list(near)) if near else None
    seen: set[int] = set()
    buildings, lines = [], []
    for payload in payloads:
        for element in payload.get("elements", []):
            if element.get("type") != "way" or element["id"] in seen:
                continue
            seen.add(element["id"])
            kind = classify(element.get("tags") or {})
            coords = _lonlat(element.get("geometry") or [])
            if kind is None or len(coords) < 2:
                continue
            geom = _geom(kind, coords, bbox)
            if geom is None or tree is None or not len(tree.query(geom, predicate="dwithin", distance=near_m)):
                continue
            (buildings if kind == "building" else lines).append(coords if kind == "building" else [kind, coords])
    snapshot = min((str(p.get("osm3s", {}).get("timestamp_osm_base", "")) for p in payloads), default="")
    return {"source": "OpenStreetMap via Overpass API, © OpenStreetMap contributors, ODbL 1.0",
            "osm_snapshot": snapshot, "query": tile_query(("<юг>", "<запад>", "<север>", "<восток>")),
            "tiles": tile_boxes(), "near_sites_m": near_m, "buildings": buildings, "lines": lines}


def _geom(kind: str, coords: Sequence[Sequence[float]], bbox: base.Bbox) -> BaseGeometry | None:
    xy = [base.project(lon, lat, bbox) for lon, lat in coords]
    if kind == "building":
        if len(xy) < 4 or xy[0] != xy[-1]:
            return None
        polygon = Polygon(xy)
        return polygon if polygon.is_valid else polygon.buffer(0)
    return LineString(xy)


def load_snapshot(cache_dir: Path) -> dict | None:
    path = Path(cache_dir) / OBSTACLES_CACHE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def obstacle_tree(snapshot: Mapping | None, bbox: base.Bbox = BBOX,
                  clearance_m: float = BUILDING_CLEARANCE_M) -> STRtree | None:
    """Где клумбу ставить нельзя: здания + 3 м и полосы дорог и путей, в дереве для быстрого поиска (метры)."""
    if not snapshot:
        return None
    parts = []
    for coords in snapshot["buildings"]:
        geom = _geom("building", coords, bbox)
        if geom is not None and not geom.is_empty:
            parts.append(geom.buffer(clearance_m, quad_segs=2))
    for kind, coords in snapshot["lines"]:
        parts.append(_geom(kind, coords, bbox).buffer(HALF_WIDTH_M[kind], quad_segs=2, cap_style="flat"))
    return STRtree(parts) if parts else None


def counts(snapshot: Mapping | None) -> dict:
    if not snapshot:
        return {"buildings": 0, "lines": 0}
    by_kind: dict[str, int] = {}
    for kind, _ in snapshot["lines"]:
        by_kind[kind] = by_kind.get(kind, 0) + 1
    return {"buildings": len(snapshot["buildings"]), "lines": len(snapshot["lines"]), "by_kind": by_kind}


def load_obstacles(cache_dir: Path, near: Sequence[BaseGeometry], refresh: bool = False,
                   raw_dir: Path = RAW_DIR) -> dict:
    """Снимок препятствий: из cache_dir, а если его нет — скачать плитки и ужать до окрестностей площадок."""
    path = Path(cache_dir) / OBSTACLES_CACHE
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    snapshot = compact(fetch_tiles(raw_dir, refresh), near)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return snapshot
