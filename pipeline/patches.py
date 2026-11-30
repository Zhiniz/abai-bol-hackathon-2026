"""Пятна зелёных зон (набор «Среда»): полигоны OSM, слитые в пятна, с типом и именем.

Сами пятна строит проверенная функция пробы geo.collect_patches. Здесь мы только
подписываем каждое пятно: какой тег в нём преобладает по площади и как оно называется.
Газоны (landuse=grass) в «Среду» не входят — это площадки, см. pipeline/sites.py.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from shapely import STRtree, unary_union
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from pipeline import geo
from pipeline.config import BBOX

TAG_KEYS = ("leisure", "landuse", "natural")  # порядок: какой ключ главный, если в элементе их несколько


@dataclass(frozen=True)
class Patch:
    id: int
    geom: Polygon
    area_m2: int
    kind: str
    name: str | None
    np: bool  # это нацпарк (крупнейшее пятно)
    np_part: bool = False  # часть нацпарка: крупнейшее пятно или пятно с тем же именем


@dataclass(frozen=True)
class Source:
    """Один полигон OSM из набора «Среда» с его тегом и именем."""
    geom: BaseGeometry
    kind: str
    name: str | None


def habitat_kind(tags: Mapping[str, str]) -> str | None:
    """Тег «Среды» элемента: park, forest, wood… или None, если элемент не из набора."""
    for key in TAG_KEYS:
        value = tags.get(key)
        if value in geo.HABITAT_TAGS.get(key, ()):
            return value
    return None


def habitat_sources(elements: Iterable[Mapping], bbox: geo.Bbox = BBOX) -> list[Source]:
    """Все полигоны «Среды» с тегами — до слияния в пятна."""
    sources = []
    for element in elements:
        tags = element.get("tags") or {}
        kind = habitat_kind(tags)
        if kind is None:
            continue
        polygons = geo.element_polygons(element, bbox)
        if polygons:
            sources.append(Source(geom=unary_union(polygons), kind=kind, name=tags.get("name")))
    return sources


def label_patches(patches: Sequence[Polygon], sources: Sequence[Source]) -> list[tuple[str, str | None]]:
    """Для каждого пятна: преобладающий по площади тег и имя самого крупного именованного полигона."""
    tree = STRtree(patches)
    kind_area: list[dict] = [defaultdict(float) for _ in patches]
    best_name: list[tuple[float, str] | None] = [None] * len(patches)
    for source in sources:
        hits = [int(index) for index in tree.query(source.geom, predicate="intersects")]
        for index in hits:
            # Полигон почти всегда целиком внутри одного пятна; режет его только край рамки.
            area = source.geom.area if len(hits) == 1 else source.geom.intersection(patches[index]).area
            kind_area[index][source.kind] += area
            if source.name and (best_name[index] is None or area > best_name[index][0]):
                best_name[index] = (area, source.name)
    labels = []
    for areas, named in zip(kind_area, best_name):
        kind = max(sorted(areas), key=areas.__getitem__) if areas else "other"
        labels.append((kind, named[1] if named else None))
    return labels


def build_patches(elements: Sequence[Mapping], bbox: geo.Bbox = BBOX) -> list[Patch]:
    """Пятна «Среды», отсортированные по убыванию площади: id 0 — нацпарк (крупнейшее пятно)."""
    polygons = geo.collect_patches(elements, (geo.HABITAT_TAGS,), bbox)
    polygons = sorted(polygons, key=lambda polygon: (-polygon.area, polygon.bounds))
    labels = label_patches(polygons, habitat_sources(elements, bbox))
    park_name = labels[0][1] if labels else None
    return [
        Patch(id=index, geom=polygon, area_m2=int(round(polygon.area)), kind=kind, name=name, np=index == 0,
              np_part=index == 0 or (park_name is not None and name == park_name))
        for index, (polygon, (kind, name)) in enumerate(zip(polygons, labels))
    ]


def np_part_ids(patches: Sequence[Patch]) -> list[int]:
    """Все части нацпарка. Рамка и мультиполигон OSM режут его на несколько пятен с одним именем."""
    return [patch.id for patch in patches if patch.np_part]
