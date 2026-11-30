"""Тесты препятствий: что считается препятствием, ужатый снимок, свободное место для клумбы."""
import pytest
from shapely import STRtree
from shapely.geometry import LineString, box

from pipeline import obstacles as O
from pipeline import sites as S
from pipeline.config import base


def node(x, y):
    lon, lat = base.unproject(x, y, base.BBOX)
    return {"lon": lon, "lat": lat}


def way(osm_id, tags, xy):
    return {"type": "way", "id": osm_id, "tags": tags, "geometry": [node(x, y) for x, y in xy]}


def test_classify_skips_tunnels_and_non_buildings():
    assert O.classify({"building": "yes"}) == "building"
    assert O.classify({"building": "no"}) is None
    assert O.classify({"highway": "primary"}) == "primary"
    assert O.classify({"highway": "primary", "tunnel": "yes"}) is None
    assert O.classify({"railway": "tram"}) == "tram"
    assert O.classify({"highway": "footway"}) is None


def test_tiles_cover_the_frame():
    tiles = O.tile_boxes(tiles=2)
    assert len(tiles) == 4
    assert min(t[0] for t in tiles) == base.BBOX.south and max(t[3] for t in tiles) == base.BBOX.east


def test_compact_keeps_only_obstacles_near_sites_and_drops_duplicates():
    near_house = way(1, {"building": "yes"}, [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)])
    far_house = way(2, {"building": "yes"}, [(5000, 0), (5010, 0), (5010, 10), (5000, 10), (5000, 0)])
    road = way(3, {"highway": "residential"}, [(-50, 20), (50, 20)])
    tile = {"osm3s": {"timestamp_osm_base": "2026-11-30T08:00:00Z"}, "elements": [near_house, far_house, road]}
    snapshot = O.compact([tile, tile], near=[box(0, 0, 40, 40)])
    assert len(snapshot["buildings"]) == 1 and [kind for kind, _ in snapshot["lines"]] == ["residential"]
    assert O.counts(snapshot)["by_kind"] == {"residential": 1}
    tree = O.obstacle_tree(snapshot)
    blocked = tree.geometries
    # здание расширено на 3 м, улица — полоса ±4 м
    assert any(g.contains(box(-2, -2, 12, 12)) for g in blocked)
    assert any(g.contains(LineString([(-40, 23.5), (40, 23.5)])) for g in blocked)


def test_free_spot_moves_off_the_road_and_stays_3_m_from_buildings():
    yard = box(0, 0, 40, 40)
    house = box(0, 0, 40, 20).buffer(3)  # дом на южной половине двора + 3 м
    tree = STRtree([house])
    point, area = S.free_spot(yard, tree)
    assert point.y > 23 and yard.contains(point)
    assert area == pytest.approx(40 * 17, rel=0.01)


def test_free_spot_returns_none_when_nothing_fits():
    yard = box(0, 0, 20, 20)
    tree = STRtree([box(-5, -5, 25, 25)])  # всё под зданием
    assert S.free_spot(yard, tree) is None
    tight = STRtree([box(0, 0, 20, 18)])  # свободна полоса 20×2 = 40 м², но она узкая
    point, area = S.free_spot(yard, tight)
    assert area == pytest.approx(40) and point.y > 18
    assert S.free_spot(yard, STRtree([box(0, 0, 20, 19)])) is None  # 20 м² < 25 — клумба не поместится


def test_buildings_only_site_gets_no_point():
    school_building = box(0, 0, 30, 30)
    tree = STRtree([school_building.buffer(3)])
    assert S.site_parts(school_building, tree) == []
