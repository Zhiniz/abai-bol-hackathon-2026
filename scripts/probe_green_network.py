"""Проба данных к разбору кейсов: насколько разорвана сеть зелёных зон Алматы.

Метод зафиксирован в docs/CASE-BREAKDOWN.md (раздел 8.2) до первого запуска.

Запуск:  python scripts/probe_green_network.py [--refresh] [--cache-dir DIR]
Данные:  OpenStreetMap через Overpass API (лицензия ODbL) и GBIF API.
Ответ Overpass кешируется в data/raw/ и в git не попадает.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import networkx as nx
from shapely import STRtree, box, make_valid, unary_union
from shapely.geometry import LineString, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize

TagSet = Mapping[str, frozenset]


@dataclass(frozen=True)
class Bbox:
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


@dataclass(frozen=True)
class NetworkStats:
    components: int
    isolated: int
    largest_share: float
    connectivity: float


@dataclass(frozen=True)
class SweepRow:
    threshold_m: int
    all_patches: NetworkStats
    without_largest: NetworkStats


@dataclass(frozen=True)
class PatchSummary:
    count: int
    total_ha: float
    median_m2: float
    small_share: float
    largest_ha: float
    largest_share: float


@dataclass(frozen=True)
class GbifSummary:
    counts: Mapping[str, int]
    group_total: int
    months: Mapping[str, int]
    basis: Mapping[str, int]


# Прямоугольник вокруг Алматы, а не граница города.
BBOX = Bbox(south=43.15, west=76.75, north=43.35, east=77.10)
THRESHOLDS_M = (50, 100, 200, 300, 500, 1000)
EARTH_RADIUS_M = 6_371_008.8
MIN_PATCH_M2 = 10.0
SMALL_PATCH_M2 = 1000.0
M2_PER_HA = 10_000.0
HTTP_TIMEOUT_S = 180
OVERPASS_TIMEOUT_S = 150
USER_AGENT = "abai-bol-hackathon-probe/0.1"
CACHE_NAME = "osm_green.json"
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"
OVERPASS_URLS = (
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
GBIF_URL = "https://api.gbif.org/v1/occurrence/search"
HABITAT_TAGS: TagSet = {
    "leisure": frozenset({"park", "garden", "nature_reserve"}),
    "landuse": frozenset(
        {"meadow", "forest", "orchard", "allotments", "cemetery", "village_green", "recreation_ground", "flowerbed"}
    ),
    "natural": frozenset({"wood", "scrub", "grassland", "heath"}),
}
GRASS_TAGS: TagSet = {"landuse": frozenset({"grass"})}
TAGSETS: Mapping[str, Sequence[TagSet]] = {
    "Среда": (HABITAT_TAGS,),
    "Среда + газоны": (HABITAT_TAGS, GRASS_TAGS),
}
GBIF_TAXA: Mapping[str, int] = {
    "Apidae": 4334,
    "Megachilidae": 7911,
    "Andrenidae": 7901,
    "Halictidae": 7908,
    "Syrphidae": 6920,
    "Lepidoptera": 797,
}
# Пчёлы и журчалки: по ним смотрим сезон и тип записей.
GBIF_FACET_GROUP = ("Apidae", "Megachilidae", "Andrenidae", "Halictidae", "Syrphidae")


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
    return sorted((int(a), int(b)) for a, b in zip(left, right) if a < b)


def connectivity(areas: Sequence[float], pairs: Iterable[tuple[int, int]]) -> NetworkStats:
    """Связность: шанс, что две случайные точки зелёной площади лежат в одной компоненте."""
    total = float(sum(areas))
    if total <= 0:
        raise ValueError("нет зелёной площади: список пятен пуст")
    graph = nx.Graph()
    graph.add_nodes_from(range(len(areas)))
    graph.add_edges_from(pairs)
    components = [list(component) for component in nx.connected_components(graph)]
    component_areas = [sum(areas[index] for index in component) for component in components]
    return NetworkStats(
        components=len(components),
        isolated=sum(1 for component in components if len(component) == 1),
        largest_share=max(component_areas) / total,
        connectivity=sum(area * area for area in component_areas) / (total * total),
    )


def sweep(patches: Sequence[Polygon], thresholds: Iterable[int]) -> list[SweepRow]:
    """Считает связность для каждого порога: со всеми пятнами и без самого крупного."""
    if len(patches) < 2:
        raise ValueError("для расчёта связности нужно хотя бы два пятна")
    areas = [patch.area for patch in patches]
    largest = max(range(len(areas)), key=areas.__getitem__)
    rest = [patch for index, patch in enumerate(patches) if index != largest]
    rest_areas = [patch.area for patch in rest]
    return [
        SweepRow(
            threshold_m=threshold,
            all_patches=connectivity(areas, pairs_within(patches, threshold)),
            without_largest=connectivity(rest_areas, pairs_within(rest, threshold)),
        )
        for threshold in thresholds
    ]


def summarize(patches: Sequence[Polygon]) -> PatchSummary:
    areas = [patch.area for patch in patches]
    if not areas:
        raise ValueError("нет пятен для сводки")
    total = sum(areas)
    return PatchSummary(
        count=len(areas),
        total_ha=total / M2_PER_HA,
        median_m2=statistics.median(areas),
        small_share=sum(1 for area in areas if area < SMALL_PATCH_M2) / len(areas),
        largest_ha=max(areas) / M2_PER_HA,
        largest_share=max(areas) / total,
    )


def fetch_gbif(
    bbox: Bbox, taxa: Mapping[str, int] = GBIF_TAXA, facet_group: Sequence[str] = GBIF_FACET_GROUP
) -> GbifSummary:
    """Число записей GBIF с координатами в рамке, плюс сезон и тип записей для группы."""
    base = [
        ("decimalLatitude", f"{bbox.south},{bbox.north}"),
        ("decimalLongitude", f"{bbox.west},{bbox.east}"),
        ("hasCoordinate", "true"),
        ("limit", "0"),
    ]

    def search(extra: Sequence[tuple[str, object]]) -> dict:
        return _http_json(f"{GBIF_URL}?{urllib.parse.urlencode([*base, *extra])}")

    counts = {name: int(search([("taxonKey", key)])["count"]) for name, key in taxa.items()}
    group_keys = [("taxonKey", taxa[name]) for name in facet_group]
    group = search([*group_keys, ("facet", "month"), ("facet", "basisOfRecord"), ("facetLimit", "20")])
    facets = {
        facet["field"]: {item["name"]: int(item["count"]) for item in facet["counts"]}
        for facet in group.get("facets", [])
    }
    return GbifSummary(
        counts=counts,
        group_total=int(group["count"]),
        months=facets.get("MONTH", {}),
        basis=facets.get("BASIS_OF_RECORD", {}),
    )


def _num(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _patch_rows(summaries: Mapping[str, PatchSummary]) -> list[str]:
    return [
        f"| {name} | {s.count} | {_num(s.total_ha, 0)} | {_num(s.median_m2, 0)} | {_num(s.small_share)} "
        f"| {_num(s.largest_ha, 0)} | {_num(s.largest_share)} |"
        for name, s in summaries.items()
    ]


def _sweep_rows(sweeps: Mapping[str, Sequence[SweepRow]]) -> list[str]:
    return [
        f"| {name} | {row.threshold_m} | {row.all_patches.components} | {row.all_patches.isolated} "
        f"| {_num(row.all_patches.largest_share)} | {_num(row.all_patches.connectivity)} "
        f"| {_num(row.without_largest.connectivity)} |"
        for name, rows in sweeps.items()
        for row in rows
    ]


def _facet_line(title: str, values: Mapping[str, int], numeric_keys: bool) -> str:
    keys = sorted(values, key=int) if numeric_keys else sorted(values)
    return f"{title}: " + ", ".join(f"{key} — {values[key]}" for key in keys) + "."


def render_report(
    payload: Mapping,
    summaries: Mapping[str, PatchSummary],
    sweeps: Mapping[str, Sequence[SweepRow]],
    gbif: GbifSummary,
    bbox: Bbox,
) -> str:
    snapshot = payload.get("osm3s", {}).get("timestamp_osm_base", "неизвестно")
    lines = [
        "# Проба данных: сеть зелёных зон и наблюдения опылителей",
        "",
        f"- Рамка: {bbox.south}–{bbox.north}° с. ш., {bbox.west}–{bbox.east}° в. д. (прямоугольник, не граница города).",
        f"- Снимок базы OSM: {snapshot}; элементов в ответе: {len(payload['elements'])}.",
        f"- Запуск: {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC.",
        "",
        "## Пятна зелёных зон",
        "| Набор | Пятен | Площадь, га | Медиана, м² | Доля пятен меньше 0,1 га | Крупнейшее пятно, га | Его доля в площади |",
        "|---|---|---|---|---|---|---|",
        *_patch_rows(summaries),
        "",
        "## Связность по порогам",
        "| Набор | Порог, м | Компонент | Изолированных пятен | Доля крупнейшей компоненты | Связность | Связность без крупнейшего пятна |",
        "|---|---|---|---|---|---|---|",
        *_sweep_rows(sweeps),
        "",
        "## GBIF в той же рамке",
        "| Таксон | Записей |",
        "|---|---|",
        *(f"| {name} | {count} |" for name, count in gbif.counts.items()),
        "",
        f"Пчёлы и журчалки вместе: {gbif.group_total} записей.",
        _facet_line("По месяцам", gbif.months, numeric_keys=True),
        _facet_line("По типу записи", gbif.basis, numeric_keys=False),
    ]
    return "\n".join(lines)


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Проба: разорвана ли сеть зелёных зон Алматы.")
    parser.add_argument("--refresh", action="store_true", help="заново скачать данные OSM, не читать кеш")
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR), help="папка для кеша ответа Overpass")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    query = build_overpass_query(BBOX, (HABITAT_TAGS, GRASS_TAGS))
    try:
        payload = fetch_overpass(query, Path(args.cache_dir) / CACHE_NAME, args.refresh)
        patches = {name: collect_patches(payload["elements"], tagsets, BBOX) for name, tagsets in TAGSETS.items()}
        summaries = {name: summarize(items) for name, items in patches.items()}
        sweeps = {name: sweep(items, THRESHOLDS_M) for name, items in patches.items()}
        gbif = fetch_gbif(BBOX)
    except (RuntimeError, ValueError, OSError, KeyError) as error:
        print(f"Проба не выполнена: {error}", file=sys.stderr)
        return 1
    print(render_report(payload, summaries, sweeps, gbif, BBOX))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
