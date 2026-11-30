"""Площадки — реальные места посадки цветника на общественной земле.

Два источника OSM:
- территории школ, детсадов, вузов, колледжей, больниц и поликлиник (osm_sites.json);
- газоны landuse=grass (из osm_green.json): их можно засеять цветущим лугом.
Газон мельче 200 м² отбрасываем (там не поместится цветник), а газон, который
заходит внутрь пятна «Среды», — тоже: он уже часть зелёной зоны.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from shapely import STRtree, box, unary_union
from shapely.geometry.base import BaseGeometry

from pipeline.config import BBOX, base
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


def _frame(bbox: base.Bbox) -> BaseGeometry:
    return box(*base.project(bbox.west, bbox.south, bbox), *base.project(bbox.east, bbox.north, bbox))


def _element_geom(element: Mapping, frame: BaseGeometry, bbox: base.Bbox) -> BaseGeometry | None:
    """Полигон(ы) элемента OSM, обрезанные по рамке; None, если полигона нет."""
    polygons = base.element_polygons(element, bbox)
    if not polygons:
        return None
    geom = unary_union(polygons).intersection(frame)
    return None if geom.is_empty or geom.area <= 0 else geom


def amenity_sites(elements: Iterable[Mapping], bbox: base.Bbox = BBOX) -> list[dict]:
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


def lawn_sites(elements: Iterable[Mapping], patches: Sequence[Patch], bbox: base.Bbox = BBOX,
               min_m2: float = MIN_LAWN_M2) -> list[dict]:
    """Газоны не меньше min_m2, которые не заходят внутрь пятен «Среды» (касание границей допустимо)."""
    frame = _frame(bbox)
    tree = STRtree([patch.geom for patch in patches]) if patches else None
    found = []
    for element in elements:
        tags = element.get("tags") or {}
        if tags.get("landuse") not in base.GRASS_TAGS["landuse"]:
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
                bbox: base.Bbox = BBOX) -> list[Site]:
    """Все площадки: сначала учреждения, потом газоны; внутри — по ссылке OSM. id = порядковый номер."""
    def osm_key(item: dict) -> tuple:
        kind, number = item["osm"].split("/")
        return kind, int(number)

    items = sorted(amenity_sites(site_elements, bbox), key=osm_key)
    items += sorted(lawn_sites(green_elements, patches, bbox), key=osm_key)
    return [Site(id=index, area_m2=int(round(item["geom"].area)), **item) for index, item in enumerate(items)]
