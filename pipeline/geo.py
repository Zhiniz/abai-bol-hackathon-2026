"""Геометрия и загрузка OSM для пайплайна: рамка, проекция, запрос Overpass, сборка пятен.

Функции перенесены из пробы scripts/probe_green_network.py без изменения формул, чтобы пайплайн
не зависел от папки scripts/ (раньше её добавляли в sys.path). Проба остаётся самостоятельным
скриптом со своей копией; что копии совпадают, проверяет tests/pipeline/test_geo.py.
"""
from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from shapely import STRtree, box, make_valid, unary_union
from shapely.geometry import LineString, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize

TagSet = Mapping[str, frozenset]


@dataclass(frozen=True)
class Bbox:
    """Прямоугольная рамка в градусах; центр — начало локальной проекции."""

    south: float
    west: float
    north: float
    east: float

    @property
    def lat0(self) -> float:
        return (self.south + self.north) / 2

    @property
    def lon0(self) -> float:
        return (self.west + self.east) / 2


# Прямоугольник вокруг Алматы, а не граница города.
BBOX = Bbox(south=43.15, west=76.75, north=43.35, east=77.10)
EARTH_RADIUS_M = 6_371_008.8
MIN_PATCH_M2 = 10.0
M2_PER_HA = 10_000.0
HTTP_TIMEOUT_S = 180
OVERPASS_TIMEOUT_S = 150
USER_AGENT = "abai-bol-hackathon-probe/0.1"
CACHE_NAME = "osm_green.json"
OVERPASS_URLS = (
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
HABITAT_TAGS: TagSet = {
    "leisure": frozenset({"park", "garden", "nature_reserve"}),
    "landuse": frozenset(
        {"meadow", "forest", "orchard", "allotments", "cemetery", "village_green", "recreation_ground", "flowerbed"}
    ),
    "natural": frozenset({"wood", "scrub", "grassland", "heath"}),
}
GRASS_TAGS: TagSet = {"landuse": frozenset({"grass"})}


def project(lon: float, lat: float, bbox: Bbox) -> tuple[float, float]:
    """Переводит градусы в метры от центра рамки (на 30 км ошибка пренебрежима)."""
    x = EARTH_RADIUS_M * math.cos(math.radians(bbox.lat0)) * math.radians(lon - bbox.lon0)
    y = EARTH_RADIUS_M * math.radians(lat - bbox.lat0)
    return x, y


def unproject(x: float, y: float, bbox: Bbox) -> tuple[float, float]:
    """Обратно из метров в градусы: (долгота, широта)."""
    lon = bbox.lon0 + math.degrees(x / (EARTH_RADIUS_M * math.cos(math.radians(bbox.lat0))))
    lat = bbox.lat0 + math.degrees(y / EARTH_RADIUS_M)
    return lon, lat


def _tag_filter(key: str, values: Iterable[str]) -> str:
    pattern = "|".join(sorted(values))
    return f'["{key}"~"^({pattern})$"]'


def build_overpass_query(bbox: Bbox, tagsets: Iterable[TagSet]) -> str:
    """Запрос Overpass: way и relation с любым из тегов, с геометрией."""
    area = f"({bbox.south},{bbox.west},{bbox.north},{bbox.east})"
    filters = [_tag_filter(key, values) for tagset in tagsets for key, values in tagset.items()]
    clauses = "".join(f"{kind}{tag_filter}{area};" for tag_filter in filters for kind in ("way", "relation"))
    return f"[out:json][timeout:{OVERPASS_TIMEOUT_S}];({clauses});out geom;"


def _http_json(url: str, data: bytes | None = None, timeout: float = HTTP_TIMEOUT_S) -> dict:
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _ensure_complete(payload: dict) -> None:
    """Overpass при таймауте отдаёт код 200 и пометку remark: такой ответ не берём."""
    remark = str(payload.get("remark", "")).lower()
    if "error" in remark or "timed out" in remark:
        raise ValueError(f"неполный ответ: {remark}")
    if "elements" not in payload:
        raise ValueError("в ответе нет поля elements")


def fetch_overpass(query: str, cache_path: Path, refresh: bool, urls: Sequence[str] = OVERPASS_URLS) -> dict:
    """Возвращает ответ Overpass: из кеша или с первого доступного зеркала."""
    if cache_path.exists() and not refresh:
        return json.loads(cache_path.read_text(encoding="utf-8"))
    body = urllib.parse.urlencode({"data": query}).encode()
    errors: list[str] = []
    for url in urls:
        try:
            payload = _http_json(url, data=body)
            _ensure_complete(payload)
        except (OSError, ValueError) as error:
            errors.append(f"{url}: {error}")
            continue
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(payload), encoding="utf-8")
        return payload
    raise RuntimeError("Overpass недоступен: " + "; ".join(errors))


def _points(geometry: Sequence[Mapping[str, float] | None], bbox: Bbox) -> list[tuple[float, float]]:
    return [project(point["lon"], point["lat"], bbox) for point in geometry if point]


def _polygonal_parts(geometry: BaseGeometry) -> list[Polygon]:
    if geometry.is_empty:
        return []
    if geometry.geom_type == "Polygon":
        return [geometry]
    return [part for child in getattr(geometry, "geoms", ()) for part in _polygonal_parts(child)]


def _way_polygons(element: Mapping, bbox: Bbox) -> list[Polygon]:
    coords = _points(element.get("geometry") or [], bbox)
    if len(coords) < 4 or coords[0] != coords[-1]:
        return []
    return _polygonal_parts(make_valid(Polygon(coords)))


def _relation_polygons(element: Mapping, bbox: Bbox) -> list[Polygon]:
    def area_of(roles: tuple[str, ...]) -> BaseGeometry:
        lines = [
            LineString(_points(member["geometry"], bbox))
            for member in element.get("members", [])
            if member.get("role") in roles and len(member.get("geometry") or []) >= 2
        ]
        return unary_union(list(polygonize(lines)))

    return _polygonal_parts(make_valid(area_of(("outer", "")).difference(area_of(("inner",)))))


def element_polygons(element: Mapping, bbox: Bbox) -> list[Polygon]:
    """Полигоны (в метрах) одного элемента OSM: замкнутый way или мультиполигон relation."""
    builders = {"way": _way_polygons, "relation": _relation_polygons}
    builder = builders.get(element.get("type"))
    return builder(element, bbox) if builder else []


def _matches(tags: Mapping[str, str], tagsets: Iterable[TagSet]) -> bool:
    return any(tags.get(key) in values for tagset in tagsets for key, values in tagset.items())


def collect_patches(elements: Iterable[Mapping], tagsets: Sequence[TagSet], bbox: Bbox) -> list[Polygon]:
    """Отбирает полигоны по тегам, сливает пересекающиеся в пятна и обрезает по рамке."""
    frame = box(*project(bbox.west, bbox.south, bbox), *project(bbox.east, bbox.north, bbox))
    polygons = [
        polygon
        for element in elements
        if _matches(element.get("tags") or {}, tagsets)
        for polygon in element_polygons(element, bbox)
    ]
    merged = unary_union(polygons).intersection(frame)
    return [patch for patch in _polygonal_parts(merged) if patch.area >= MIN_PATCH_M2]


def pairs_within(patches: Sequence[Polygon], distance_m: float) -> list[tuple[int, int]]:
    """Пары пятен, между границами которых не больше distance_m метров."""
    if len(patches) < 2:
        return []
    left, right = STRtree(patches).query(patches, predicate="dwithin", distance=distance_m)
    return sorted((int(a), int(b)) for a, b in zip(left, right, strict=True) if a < b)
