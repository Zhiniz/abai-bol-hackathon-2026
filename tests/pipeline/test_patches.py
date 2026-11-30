"""Тесты пятен «Среды»: слияние, тип, имя, нацпарк, газоны не входят."""
import math

import pytest

from pipeline import patches as P
from pipeline.config import base


def lonlat(x_m, y_m, bbox=base.BBOX):
    """Метры от центра рамки -> точка в формате Overpass."""
    lon, lat = base.unproject(x_m, y_m, bbox)
    return {"lat": lat, "lon": lon}


def rect_way(x, y, w, h, tags, osm_id=1):
    """Прямоугольник w×h метров с левым нижним углом в (x, y) — как way из ответа Overpass."""
    corners = [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]
    return {"type": "way", "id": osm_id, "tags": tags, "geometry": [lonlat(cx, cy) for cx, cy in corners]}


PARK = {"leisure": "park"}
WOOD = {"natural": "wood"}
GRASS = {"landuse": "grass"}


def test_habitat_kind_follows_tag_priority_and_skips_grass():
    assert P.habitat_kind({"leisure": "park", "natural": "wood"}) == "park"
    assert P.habitat_kind({"natural": "scrub"}) == "scrub"
    assert P.habitat_kind(GRASS) is None
    assert P.habitat_kind({"leisure": "pitch"}) is None


def test_touching_polygons_merge_and_get_the_dominant_kind_and_name():
    elements = [
        rect_way(0, 0, 100, 100, {**PARK, "name": "Сквер"}, 1),  # 1 га парка
        rect_way(100, 0, 300, 100, WOOD, 2),  # 3 га леса вплотную — одно пятно с парком
        rect_way(2000, 0, 50, 50, PARK, 3),  # отдельное маленькое пятно
    ]
    patches = P.build_patches(elements)
    assert len(patches) == 2
    big, small = patches
    assert big.area_m2 == pytest.approx(40_000, rel=1e-3)
    assert big.kind == "wood"  # леса больше по площади
    assert big.name == "Сквер"  # имя — у крупнейшего именованного полигона
    assert small.kind == "park" and small.name is None


def test_largest_patch_gets_id_zero_and_np_flag():
    elements = [rect_way(0, 0, 50, 50, PARK, 1), rect_way(1000, 0, 500, 500, WOOD, 2)]
    patches = P.build_patches(elements)
    assert [p.id for p in patches] == [0, 1]
    assert patches[0].np and not patches[1].np
    assert patches[0].area_m2 > patches[1].area_m2


def test_lawns_are_not_habitat_patches():
    elements = [rect_way(0, 0, 100, 100, PARK, 1), rect_way(500, 0, 100, 100, GRASS, 2)]
    assert len(P.build_patches(elements)) == 1


def test_patch_count_matches_the_probe_on_the_snapshot():
    """На снимке пятен столько же, сколько в пробе 8.2 (4464): мы переиспользуем её слияние."""
    from pathlib import Path

    from pipeline import osm
    snapshot = Path(__file__).resolve().parents[2] / "data" / "snapshot"
    payload = osm.load_green(snapshot)
    expected = base.collect_patches(payload["elements"], (base.HABITAT_TAGS,), base.BBOX)
    patches = P.build_patches(payload["elements"])
    assert len(patches) == len(expected) == 4464
    assert patches[0].np and math.isclose(patches[0].geom.area, max(p.area for p in expected))


def test_pieces_with_the_national_park_name_are_marked_as_its_parts():
    name = {"name": "Иле-Алатауский национальный парк"}
    elements = [rect_way(0, 0, 1000, 1000, {**WOOD, **name}, 1),
                rect_way(3000, 0, 300, 300, {**WOOD, **name}, 2),
                rect_way(6000, 0, 100, 100, PARK, 3)]
    patches = P.build_patches(elements)
    assert [p.np for p in patches] == [True, False, False]
    assert [p.np_part for p in patches] == [True, True, False]
    assert P.np_part_ids(patches) == [0, 1]
