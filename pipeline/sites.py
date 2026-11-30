"""Площадки — реальные места посадки цветника на общественной земле.

Два источника OSM:
- территории школ, детсадов, вузов, колледжей, больниц и поликлиник (osm_sites.json);
- газоны landuse=grass (из osm_green.json): их можно засеять цветущим лугом.
Газон мельче 200 м² отбрасываем (там не поместится цветник), а газон, который
заходит внутрь пятна «Среды», — тоже: он уже часть зелёной зоны.

Кандидаты оптимизатора — не площадки целиком, а точки посадки внутри них (planting_points):
клумба занимает угол двора, а не весь участок вуза.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from shapely import STRtree, box, unary_union
from shapely.geometry.base import BaseGeometry
from shapely.ops import polylabel

from pipeline import geo
from pipeline.config import BBOX
from pipeline.osm import SITE_TAGS
from pipeline.patches import Patch

MIN_LAWN_M2 = 200.0
LAWN_KIND = "lawn"


@dataclass(frozen=True)
class Site:
    id: int
    geom: BaseGeometry  # полигон площадки в метрах; по нему считаются расстояния
    kind: str
    name: str | None
    address: str | None
    area_m2: int
    osm: str  # "way/123" или "relation/456"


def address_of(tags: Mapping[str, str]) -> str | None:
    """Адрес из addr:street и addr:housenumber; None, если улицы нет."""
    street, number = tags.get("addr:street"), tags.get("addr:housenumber")
    if not street:
        return None
    return f"{street}, {number}" if number else street


def _frame(bbox: geo.Bbox) -> BaseGeometry:
    return box(*geo.project(bbox.west, bbox.south, bbox), *geo.project(bbox.east, bbox.north, bbox))


def _element_geom(element: Mapping, frame: BaseGeometry, bbox: geo.Bbox) -> BaseGeometry | None:
    """Полигон(ы) элемента OSM, обрезанные по рамке; None, если полигона нет."""
    polygons = geo.element_polygons(element, bbox)
    if not polygons:
        return None
    geom = unary_union(polygons).intersection(frame)
    return None if geom.is_empty or geom.area <= 0 else geom


def amenity_sites(elements: Iterable[Mapping], bbox: geo.Bbox = BBOX) -> list[dict]:
    """Территории учреждений из SITE_TAGS (без id — его ставит build_sites)."""
    frame, allowed = _frame(bbox), SITE_TAGS["amenity"]
    found = []
    for element in elements:
        tags = element.get("tags") or {}
        if tags.get("amenity") not in allowed:
            continue
        geom = _element_geom(element, frame, bbox)
        if geom is not None:
            found.append(dict(geom=geom, kind=tags["amenity"], name=tags.get("name"), address=address_of(tags),
                              osm=f"{element['type']}/{element['id']}"))
    return found


def lawn_sites(elements: Iterable[Mapping], patches: Sequence[Patch], bbox: geo.Bbox = BBOX,
               min_m2: float = MIN_LAWN_M2) -> list[dict]:
    """Газоны не меньше min_m2, которые не заходят внутрь пятен «Среды» (касание границей допустимо)."""
    frame = _frame(bbox)
    tree = STRtree([patch.geom for patch in patches]) if patches else None
    found = []
    for element in elements:
        tags = element.get("tags") or {}
        if tags.get("landuse") not in geo.GRASS_TAGS["landuse"]:
            continue
        geom = _element_geom(element, frame, bbox)
        if geom is None or geom.area < min_m2:
            continue
        if tree is not None:
            hits = tree.query(geom, predicate="intersects")
            if any(not geom.touches(patches[int(index)].geom) for index in hits):
                continue
        found.append(dict(geom=geom, kind=LAWN_KIND, name=tags.get("name"), address=address_of(tags),
                          osm=f"{element['type']}/{element['id']}"))
    return found


def build_sites(site_elements: Sequence[Mapping], green_elements: Sequence[Mapping], patches: Sequence[Patch],
                bbox: geo.Bbox = BBOX) -> list[Site]:
    """Все площадки: сначала учреждения, потом газоны; внутри — по ссылке OSM. id = порядковый номер."""
    def osm_key(item: dict) -> tuple:
        kind, number = item["osm"].split("/")
        return kind, int(number)

    items = sorted(amenity_sites(site_elements, bbox), key=osm_key)
    items += sorted(lawn_sites(green_elements, patches, bbox), key=osm_key)
    return [Site(id=index, area_m2=int(round(item["geom"].area)), **item) for index, item in enumerate(items)]


# ---------- Точки посадки ----------
# Клумба — это пятно ~10×10 м, а не весь участок. Поэтому кандидат оптимизатора — точка внутри площадки:
# у маленькой площадки одна, у крупной — по одной на каждую клетку сетки 100 м, которую площадка задевает.
# Точку ставим только на свободное место: не ближе 3 м к зданию, вне полосы дороги, не на спортплощадке,
# стоянке или гаражах (pipeline/obstacles.py), и только если там помещается круг радиусом 7 м.

SINGLE_POINT_M2 = 5000.0  # площадка меньше 0,5 га — одна точка
GRID_M = 100.0  # шаг сетки для крупных площадок; сетка общая для всего города (от центра рамки)
MIN_PART_M2 = 100.0  # кусок клетки меньше 10×10 м не рассматриваем
MIN_FREE_M2 = 25.0  # куски свободного места меньше 5×5 м даже не рассматриваем
# Клумба 10×10 м: в свободное место должен вписываться круг радиусом не меньше 7 м (полудиагональ
# квадрата 10×10 — 7,07 м; берём 7). Полевая проверка нашла точки на полосах уже 10 м — так их отсекаем.
MIN_CLEAR_RADIUS_M = 7.0
POLE_TOLERANCE_M = 0.5


@dataclass(frozen=True)
class PlantPoint:
    id: int
    site: int  # номер исходной площадки
    part: int  # номер точки внутри площадки: 0, 1, …
    geom: BaseGeometry  # точка в метрах; от неё считаются расстояния
    part_m2: int  # площадь свободного места в куске, где стоит точка


def free_spot(piece: BaseGeometry, blocked: STRtree | None = None, min_free_m2: float = MIN_FREE_M2,
              min_radius_m: float = MIN_CLEAR_RADIUS_M) -> tuple[BaseGeometry, float] | None:
    """Точка для клумбы в куске площадки и площадь свободного места вокруг неё; None — места нет.

    Свободное место = кусок минус препятствия (здания, дороги, спортплощадки, стоянки). В каждом
    свободном куске ищем «полюс недоступности» (polylabel) — точку, дальше всего от всех краёв, — и
    берём кусок, где этот полюс дальше всего от края (самый большой вписанный круг; при равенстве —
    больший кусок). Если круг меньше min_radius_m, клумба 10×10 м не помещается — None.
    """
    free = piece
    if blocked is not None:
        hits = blocked.query(piece, predicate="intersects")
        if len(hits):
            free = piece.difference(unary_union(blocked.geometries.take(hits)))
    best = None
    for part in _polygons(free):
        if part.area < min_free_m2:
            continue
        pole = polylabel(part, tolerance=POLE_TOLERANCE_M)
        radius = part.boundary.distance(pole)
        key = (round(radius, 3), part.area, part.bounds)
        if best is None or key > best[0]:
            best = (key, pole, part.area)
    if best is None or best[0][0] < min_radius_m:
        return None
    return best[1], best[2]


def _polygons(geom: BaseGeometry) -> list[BaseGeometry]:
    if geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    return [part for child in getattr(geom, "geoms", ()) for part in _polygons(child)]


def site_pieces(geom: BaseGeometry, single_m2: float = SINGLE_POINT_M2, grid_m: float = GRID_M,
                min_part_m2: float = MIN_PART_M2) -> list[BaseGeometry]:
    """Куски площадки: вся площадка, если она меньше single_m2, иначе её пересечения с клетками сетки.

    Клетки перебираем столбцами слева направо, в столбце — снизу вверх.
    """
    if geom.area < single_m2:
        return [geom]
    west, south, east, north = geom.bounds
    pieces = []
    for i in range(math.floor(west / grid_m), math.ceil(east / grid_m)):
        for j in range(math.floor(south / grid_m), math.ceil(north / grid_m)):
            piece = box(i * grid_m, j * grid_m, (i + 1) * grid_m, (j + 1) * grid_m).intersection(geom)
            if not piece.is_empty and piece.area >= min_part_m2:
                pieces.append(piece)
    return pieces or [geom]


def site_parts(geom: BaseGeometry, blocked: STRtree | None = None, min_radius_m: float = MIN_CLEAR_RADIUS_M,
               **kwargs) -> list[tuple[BaseGeometry, float]]:
    """Точки площадки: (точка на свободном месте, площадь этого места). Куски без места пропускаем."""
    spots = (free_spot(piece, blocked, min_radius_m=min_radius_m) for piece in site_pieces(geom, **kwargs))
    return [spot for spot in spots if spot is not None]


def planting_points(sites: Sequence[Site], patches: Sequence[Patch], max_m: float,
                    blocked: STRtree | None = None, skip: Iterable[int] = (),
                    min_radius_m: float = MIN_CLEAR_RADIUS_M) -> list[PlantPoint]:
    """Точки всех площадок, кроме тех, от которых ни одно пятно не ближе max_m (они ничего не свяжут).

    skip — площадки, где точек не ставим совсем (газоны-островки дорог, obstacles.island_lawns).
    min_radius_m = 0 — прежнее правило (только свободное место ≥ 25 м²), для сравнения в отчёте.
    """
    tree = STRtree([patch.geom for patch in patches]) if patches else None
    skipped = set(skip)
    points: list[PlantPoint] = []
    for site in sites:
        if site.id in skipped:
            continue
        for part, (point, area) in enumerate(site_parts(site.geom, blocked, min_radius_m)):
            if tree is not None and not len(tree.query(point, predicate="dwithin", distance=max_m)):
                continue
            points.append(PlantPoint(id=len(points), site=site.id, part=part, geom=point,
                                     part_m2=int(round(area))))
    return points
