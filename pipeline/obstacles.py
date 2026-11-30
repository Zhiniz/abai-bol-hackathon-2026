"""Препятствия для клумбы: здания, дороги и железная дорога из OSM.

Клумбу нельзя ставить на здание или проезжую часть. Поэтому точку посадки сдвигаем внутри
её клетки так, чтобы она была не ближе 3 м к зданию и вне полосы дороги (pipeline/sites.py).

В data/snapshot/osm_urban.json (снимок модели пригодности) у зданий только центры, а у дорог нет типа,
поэтому здесь свой запрос: контуры зданий, дороги с тегом highway и пути railway. Город режем на
плитки, чтобы ответ Overpass не был слишком большим. Сырые ответы — в data/raw/ (в git не попадают),
в снимок data/snapshot/osm_obstacles.json кладём только то, что лежит ближе 30 м к площадкам.

После полевой проверки по спутнику (docs/evals/field-check.md) добавлены «блокеры» — второй снимок
data/snapshot/osm_blockers.json: спортплощадки с покрытием, стоянки, гаражи и кольцевые развязки.
Спортплощадки, стоянки и гаражи вычитаются из свободного места, как здания. Газоны-островки
(у магистралей, внутри колец, среди дорог) выбрасываются целиком: island_lawns.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Mapping, Sequence

from shapely import STRtree, unary_union
from shapely.geometry import LineString, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize

from pipeline import geo
from pipeline.config import BBOX, RAW_DIR
from pipeline.osm import fetch_with_retries

OBSTACLES_CACHE = "osm_obstacles.json"
TILES = 4  # рамка режется на TILES × TILES плиток
NEAR_SITES_M = 30.0  # в снимок берём препятствия ближе этого к площадкам
BUILDING_CLEARANCE_M = 3.0
# Половина ширины полосы, которую занимает путь, от оси, м. Это НАША оценка типичной ширины проезжей
# части с обочиной по классу дороги, а не измерение: в OSM ширина почти нигде не указана.
# Магистрали (motorway, trunk, primary) — 15 м: клумба у проспекта — ловушка для насекомых (машины, пыль),
# полевая проверка нашла точки на придорожных полосах уже 10 м (было 12 и 10 м).
HALF_WIDTH_M: Mapping[str, float] = {
    "motorway": 15.0, "trunk": 15.0, "primary": 15.0, "secondary": 8.0, "tertiary": 6.0,
    "motorway_link": 5.0, "trunk_link": 5.0, "primary_link": 5.0, "secondary_link": 5.0, "tertiary_link": 5.0,
    "unclassified": 4.0, "residential": 4.0, "living_street": 3.0, "service": 3.0,
    "rail": 5.0, "light_rail": 4.0, "narrow_gauge": 4.0, "tram": 3.5,
}
HIGHWAYS = tuple(key for key in HALF_WIDTH_M if key not in ("rail", "light_rail", "narrow_gauge", "tram"))
RAILWAYS = ("rail", "light_rail", "narrow_gauge", "tram")
# Ширины до полевой проверки (коммит 8de0368) — только для сравнения в отчёте оптимизатора.
HALF_WIDTH_BEFORE_FIELD_CHECK_M: Mapping[str, float] = {**HALF_WIDTH_M, "motorway": 12.0, "trunk": 12.0,
                                                        "primary": 10.0}
UNDERGROUND = frozenset({"yes", "building_passage", "culvert"})

# ---------- Блокеры: спортплощадки, стоянки, гаражи, кольца ----------
BLOCKERS_CACHE = "osm_blockers.json"
BLOCKERS_RAW = "osm_blockers_raw.json"
SPORT_LEISURE = ("pitch", "track", "stadium", "sports_centre")
# parking=* у площадных стоянок; подземные (underground) и уличные (lane, street_side) не вычитаем:
# над подземной стоянкой может быть двор, а уличная — это полоса дороги.
PARKING_SURFACE = ("surface", "multi-storey", "rooftop", "garage_boxes", "carports")
TRACK_HALF_WIDTH_M = 4.0  # беговая дорожка, нарисованная линией
# Газон-островок: доля площади в полосе ARTERIAL_BAND_M от оси магистрали больше ARTERIAL_SHARE.
ARTERIAL = ("motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link", "primary_link",
            "secondary_link")
ARTERIAL_BAND_M = 25.0
ARTERIAL_SHARE = 0.7
# «Окружён дорогами»: газон занимает не меньше ISLAND_SHARE площади ячейки, которую замыкают оси дорог
# (за вычетом полос самих дорог), в ячейке нет зданий, а сама ячейка не больше ISLAND_FACE_MAX_M2.
ISLAND_ROADS = ARTERIAL + ("tertiary", "tertiary_link", "unclassified", "residential")
ISLAND_SHARE = 0.5
ISLAND_FACE_MAX_M2 = 20_000.0
ISLAND_SEARCH_M = 200.0


def tile_boxes(bbox: geo.Bbox = BBOX, tiles: int = TILES) -> list[tuple[float, float, float, float]]:
    """Плитки рамки (юг, запад, север, восток)."""
    dlat, dlon = (bbox.north - bbox.south) / tiles, (bbox.east - bbox.west) / tiles
    return [(round(bbox.south + i * dlat, 6), round(bbox.west + j * dlon, 6),
             round(bbox.south + (i + 1) * dlat, 6), round(bbox.west + (j + 1) * dlon, 6))
            for i in range(tiles) for j in range(tiles)]


def tile_query(tile: tuple[float, float, float, float]) -> str:
    area = "({},{},{},{})".format(*tile)
    highway = "|".join(HIGHWAYS)
    railway = "|".join(RAILWAYS)
    return (f"[out:json][timeout:{geo.OVERPASS_TIMEOUT_S}];("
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
            bbox: geo.Bbox = BBOX) -> dict:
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


def _geom(kind: str, coords: Sequence[Sequence[float]], bbox: geo.Bbox) -> BaseGeometry | None:
    xy = [geo.project(lon, lat, bbox) for lon, lat in coords]
    if kind == "building":
        if len(xy) < 4 or xy[0] != xy[-1]:
            return None
        polygon = Polygon(xy)
        return polygon if polygon.is_valid else polygon.buffer(0)
    return LineString(xy)


def blockers_query(bbox: geo.Bbox = BBOX) -> str:
    """Запрос Overpass: спортплощадки, стоянки, гаражи (way и relation) и кольцевые развязки."""
    area = f"({bbox.south},{bbox.west},{bbox.north},{bbox.east})"
    sport = "|".join(SPORT_LEISURE)
    parking = "|".join(PARKING_SURFACE)
    return (f"[out:json][timeout:{geo.OVERPASS_TIMEOUT_S}];("
            f'way["leisure"~"^({sport})$"]{area};relation["leisure"~"^({sport})$"]{area};'
            f'way["amenity"="parking"]{area};relation["amenity"="parking"]{area};'
            f'way["parking"~"^({parking})$"]{area};'
            f'way["landuse"="garages"]{area};relation["landuse"="garages"]{area};'
            f'way["junction"="roundabout"]{area};'
            f");out geom qt;")


def blocker_kind(tags: Mapping[str, str]) -> str | None:
    """'sport', 'parking', 'garages', 'roundabout' или None (подземная стоянка, не наш тег)."""
    if tags.get("leisure") in SPORT_LEISURE:
        return "sport"
    if tags.get("amenity") == "parking" or tags.get("parking") in PARKING_SURFACE:
        if tags.get("parking") in ("underground", "lane", "street_side", "on_kerb", "half_on_kerb") \
                or tags.get("location") == "underground":
            return None
        return "parking"
    if tags.get("landuse") == "garages":
        return "garages"
    if tags.get("junction") == "roundabout":
        return "roundabout"
    return None


def _back_lonlat(geom: BaseGeometry, bbox: geo.Bbox) -> list[list[float]]:
    return [[round(v, 6) for v in geo.unproject(x, y, bbox)] for x, y in geom.coords]


def compact_blockers(payload: Mapping, near: Sequence[BaseGeometry], near_m: float = NEAR_SITES_M,
                     bbox: geo.Bbox = BBOX) -> dict:
    """Ужатый снимок блокеров ближе near_m к площадкам: полигоны (внешний контур) и линии (беговые дорожки, кольца).

    Кольцо храним линией; замкнутое кольцо в island_lawns превращаем в полигон.
    """
    tree = STRtree(list(near)) if near else None
    items = []
    for element in payload.get("elements", []):
        kind = blocker_kind(element.get("tags") or {})
        if kind is None:
            continue
        polygons = geo.element_polygons(element, bbox) if kind != "roundabout" else []
        shapes: list[tuple[str, BaseGeometry]] = [("polygon", poly.exterior) for poly in polygons]
        if not shapes and element.get("type") == "way":
            xy = [geo.project(n["lon"], n["lat"], bbox) for n in element.get("geometry") or [] if n]
            if len(xy) >= 2:
                shapes = [("line", LineString(xy))]
        for shape, geom in shapes:
            test = Polygon(geom) if shape == "polygon" else geom
            if tree is None or not len(tree.query(test, predicate="dwithin", distance=near_m)):
                continue
            items.append({"kind": kind, "shape": shape, "osm": f"{element['type']}/{element['id']}",
                          "coords": _back_lonlat(geom, bbox)})
    items.sort(key=lambda item: (item["kind"], item["osm"], item["shape"], item["coords"][0]))
    return {"source": "OpenStreetMap via Overpass API, © OpenStreetMap contributors, ODbL 1.0",
            "osm_snapshot": str(payload.get("osm3s", {}).get("timestamp_osm_base", "")),
            "query": blockers_query(), "near_sites_m": near_m, "items": items}


def load_blockers(cache_dir: Path, near: Sequence[BaseGeometry], refresh: bool = False,
                  raw_dir: Path = RAW_DIR) -> dict | None:
    """Снимок блокеров из cache_dir. Без снимка и без refresh — None (сборка в сеть не ходит)."""
    path = Path(cache_dir) / BLOCKERS_CACHE
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    if not refresh:
        print(f"Нет снимка {path}: спортплощадки и стоянки не вычитаются (скачать: --refresh)", file=sys.stderr)
        return None
    payload = fetch_with_retries(blockers_query(), Path(raw_dir) / BLOCKERS_RAW, refresh)
    snapshot = compact_blockers(payload, near)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return snapshot


def blocker_geoms(blockers: Mapping | None, bbox: geo.Bbox = BBOX) -> dict[str, list[BaseGeometry]]:
    """Блокеры в метрах по видам: полигоны и линии (беговая дорожка — полоса ±4 м)."""
    out: dict[str, list[BaseGeometry]] = {"sport": [], "parking": [], "garages": [], "roundabout": []}
    for item in (blockers or {}).get("items", []):
        xy = [geo.project(lon, lat, bbox) for lon, lat in item["coords"]]
        if item["shape"] == "polygon":
            if len(xy) < 4:
                continue
            geom = Polygon(xy)
            geom = geom if geom.is_valid else geom.buffer(0)
        else:
            geom = LineString(xy)
            if item["kind"] == "roundabout":
                if xy[0] == xy[-1] and len(xy) >= 4:
                    geom = Polygon(xy).buffer(0)
                else:
                    continue  # незамкнутый кусок кольца островок не задаёт
            else:
                geom = geom.buffer(TRACK_HALF_WIDTH_M, quad_segs=4)
        if not geom.is_empty:
            out[item["kind"]].append(geom)
    return out


def blocker_counts(blockers: Mapping | None) -> dict:
    by_kind: dict[str, int] = {}
    for item in (blockers or {}).get("items", []):
        by_kind[item["kind"]] = by_kind.get(item["kind"], 0) + 1
    return by_kind


def island_lawns(lawns: Sequence[BaseGeometry], snapshot: Mapping | None, blockers: Mapping | None = None,
                 bbox: geo.Bbox = BBOX) -> list[str | None]:
    """Для каждого газона — почему это островок дороги (и клумбу туда нельзя), иначе None.

    - «у магистрали»: больше ARTERIAL_SHARE площади газона ближе ARTERIAL_BAND_M к оси магистрали;
    - «в кольце»: центр газона внутри кольцевой развязки;
    - «среди дорог»: оси дорог замыкают вокруг газона небольшую ячейку без зданий, и газон занимает
      не меньше ISLAND_SHARE её площади (за вычетом полос дорог) — разделительная полоса, островок.
    """
    if not lawns:
        return []
    lines = [(kind, _geom(kind, coords, bbox)) for kind, coords in (snapshot or {}).get("lines", [])]
    arterial = [g for kind, g in lines if kind in ARTERIAL]
    island_roads = [(kind, g) for kind, g in lines if kind in ISLAND_ROADS]
    arterial_tree = STRtree(arterial) if arterial else None
    road_tree = STRtree([g for _, g in island_roads]) if island_roads else None
    buildings = [_geom("building", c, bbox) for c in (snapshot or {}).get("buildings", [])]
    buildings = [b for b in buildings if b is not None and not b.is_empty]
    building_tree = STRtree(buildings) if buildings else None
    rings = blocker_geoms(blockers, bbox)["roundabout"]
    ring_tree = STRtree(rings) if rings else None
    reasons: list[str | None] = []
    for lawn in lawns:
        inside = lawn.representative_point()
        reason = None
        if arterial_tree is not None:
            hits = arterial_tree.query(lawn, predicate="dwithin", distance=ARTERIAL_BAND_M)
            if len(hits):
                band = unary_union([arterial[int(i)].buffer(ARTERIAL_BAND_M, quad_segs=4) for i in hits])
                if lawn.intersection(band).area > ARTERIAL_SHARE * lawn.area:
                    reason = "у магистрали"
        if reason is None and ring_tree is not None:
            if len(ring_tree.query(inside, predicate="within")):
                reason = "в кольце"
        if reason is None and road_tree is not None:
            hits = road_tree.query(lawn, predicate="dwithin", distance=ISLAND_SEARCH_M)
            if len(hits) >= 2:
                near = [island_roads[int(i)] for i in hits]
                faces = [f for f in polygonize(unary_union([g for _, g in near])) if f.contains(inside)]
                if faces:
                    face = faces[0]
                    roads = unary_union([g.buffer(HALF_WIDTH_M[kind], quad_segs=4) for kind, g in near])
                    open_area = face.difference(roads).area
                    no_buildings = building_tree is None or not len(building_tree.query(face, predicate="intersects"))
                    if (face.area <= ISLAND_FACE_MAX_M2 and no_buildings and open_area > 0
                            and lawn.intersection(face).difference(roads).area >= ISLAND_SHARE * open_area):
                        reason = "среди дорог"
        reasons.append(reason)
    return reasons


def load_snapshot(cache_dir: Path) -> dict | None:
    path = Path(cache_dir) / OBSTACLES_CACHE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def obstacle_tree(snapshot: Mapping | None, bbox: geo.Bbox = BBOX,
                  clearance_m: float = BUILDING_CLEARANCE_M, blockers: Mapping | None = None,
                  half_width: Mapping[str, float] | None = None) -> STRtree | None:
    """Где клумбу ставить нельзя: здания + 3 м, полосы дорог и путей, спортплощадки, стоянки и гаражи
    (из снимка блокеров, без запаса), в дереве для быстрого поиска (метры).

    half_width — ширины полос дорог (по умолчанию HALF_WIDTH_M; другие — только для сравнения в отчёте)."""
    half_width = HALF_WIDTH_M if half_width is None else half_width
    if not snapshot and not blockers:
        return None
    parts = []
    found = blocker_geoms(blockers, bbox)
    for kind in ("sport", "parking", "garages"):
        parts.extend(found[kind])
    if not snapshot:
        return STRtree(parts) if parts else None
    for coords in snapshot["buildings"]:
        geom = _geom("building", coords, bbox)
        if geom is not None and not geom.is_empty:
            parts.append(geom.buffer(clearance_m, quad_segs=4))
    for kind, coords in snapshot["lines"]:
        parts.append(_geom(kind, coords, bbox).buffer(half_width[kind], quad_segs=4))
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


def main(argv: Sequence[str] | None = None) -> int:
    """Скачать (или перекачать) только снимок блокеров: python -m pipeline.obstacles --blockers."""
    import argparse

    from pipeline import osm
    from pipeline.config import SNAPSHOT_DIR
    from pipeline.patches import build_patches
    from pipeline.sites import build_sites

    parser = argparse.ArgumentParser(description="Снимки препятствий для точек посадки.")
    parser.add_argument("--blockers", action="store_true", help="скачать спортплощадки, стоянки, гаражи и кольца")
    parser.add_argument("--cache-dir", default=str(SNAPSHOT_DIR))
    args = parser.parse_args(argv)
    if not args.blockers:
        parser.print_help()
        return 0
    cache_dir = Path(args.cache_dir)
    green = osm.load_green(cache_dir)
    sites = build_sites(osm.load_sites(cache_dir)["elements"], green["elements"], build_patches(green["elements"]))
    snapshot = load_blockers(cache_dir, [s.geom for s in sites], refresh=True)
    print(f"Блокеров у площадок: {blocker_counts(snapshot)}, снимок OSM {snapshot['osm_snapshot']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
