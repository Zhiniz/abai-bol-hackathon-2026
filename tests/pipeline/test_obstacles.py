"""Тесты препятствий: что считается препятствием, ужатый снимок, свободное место для клумбы."""
import pytest
from shapely import STRtree
from shapely.geometry import LineString, box

from pipeline import geo
from pipeline import obstacles as O
from pipeline import sites as S


def node(x, y):
    lon, lat = geo.unproject(x, y, geo.BBOX)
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
    assert min(t[0] for t in tiles) == geo.BBOX.south and max(t[3] for t in tiles) == geo.BBOX.east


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
    assert S.free_spot(yard, STRtree([box(0, 0, 20, 10)])) is None  # полоса 20×10: круг 5 м < 7 — клумба 10×10 нет
    point, area = S.free_spot(box(0, 0, 20, 30), STRtree([box(0, 0, 20, 14)]))  # свободно 20×16: круг 8 м
    assert area == pytest.approx(320) and point.y > 14


def test_free_spot_prefers_the_widest_free_piece_not_the_largest():
    yard = box(0, 0, 100, 40)
    wall = STRtree([box(60, 0, 62, 40)])  # слева 60×40, справа 38×40 — шире всего слева (круг 20 м)
    point, area = S.free_spot(yard, wall)
    assert point.x < 60 and area == pytest.approx(2400)
    strip = STRtree([box(0, 12, 100, 14)])  # снизу полоса 100×12 (круг 6 м), сверху 100×26 (круг 13 м)
    point, area = S.free_spot(yard, strip)
    assert point.y > 14 and area == pytest.approx(2600)


def test_sport_pitch_and_parking_are_subtracted_from_free_space():
    yard = box(0, 0, 60, 60)
    blockers = {"items": [
        {"kind": "sport", "shape": "polygon", "osm": "way/1", "coords": ring(0, 0, 60, 40)},
        {"kind": "parking", "shape": "polygon", "osm": "way/2", "coords": ring(0, 40, 30, 60)},
    ]}
    tree = O.obstacle_tree(None, blockers=blockers)
    point, area = S.free_spot(yard, tree)
    assert point.x > 30 and point.y > 40 and area == pytest.approx(30 * 20, rel=0.01)


def ring(x0, y0, x1, y1):
    return [[round(v, 7) for v in geo.unproject(x, y, geo.BBOX)] for x, y in
            ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]


def test_blocker_kind_and_compact_keep_surface_parking_but_not_underground():
    assert O.blocker_kind({"leisure": "pitch", "surface": "artificial_turf"}) == "sport"
    assert O.blocker_kind({"amenity": "parking"}) == "parking"
    assert O.blocker_kind({"amenity": "parking", "parking": "underground"}) is None
    assert O.blocker_kind({"landuse": "garages"}) == "garages"
    assert O.blocker_kind({"highway": "primary", "junction": "roundabout"}) == "roundabout"
    pitch = way(1, {"leisure": "pitch"}, [(0, 0), (30, 0), (30, 20), (0, 20), (0, 0)])
    far = way(2, {"amenity": "parking"}, [(5000, 0), (5030, 0), (5030, 20), (5000, 20), (5000, 0)])
    snap = O.compact_blockers({"osm3s": {"timestamp_osm_base": "t"}, "elements": [pitch, far]}, near=[box(0, 0, 50, 50)])
    assert [(i["kind"], i["shape"], i["osm"]) for i in snap["items"]] == [("sport", "polygon", "way/1")]
    assert O.blocker_counts(snap) == {"sport": 1}


def lines_snapshot(*lines):
    return {"buildings": [], "lines": [[kind, [[round(v, 7) for v in geo.unproject(x, y, geo.BBOX)] for x, y in xy]]
                                       for kind, xy in lines]}


def test_island_lawns_median_ring_and_ordinary_courtyard():
    # разделительная полоса: газон 10×200 м между двумя осями проспекта (primary) в 20 м друг от друга
    median = box(0, 5, 200, 15)
    avenue = lines_snapshot(("primary", [(-50, 0), (250, 0)]), ("primary", [(-50, 20), (250, 20)]))
    assert O.island_lawns([median], avenue) == ["у магистрали"]
    # газон в кольце развязки
    ring_way = {"kind": "roundabout", "shape": "line", "osm": "way/9", "coords": ring(1000, 1000, 1060, 1060)}
    assert O.island_lawns([box(1020, 1020, 1040, 1040)], None, {"items": [ring_way]}) == ["в кольце"]
    # газон, который почти целиком заполняет ячейку между улицами, без зданий
    block = lines_snapshot(("residential", [(-10, 0), (110, 0)]), ("residential", [(-10, 40), (110, 40)]),
                           ("residential", [(0, -10), (0, 50)]), ("residential", [(100, -10), (100, 50)]))
    assert O.island_lawns([box(5, 5, 95, 35)], block) == ["среди дорог"]
    # обычный двор: газон занимает малую часть квартала, в квартале есть дом
    big = lines_snapshot(("residential", [(-10, 0), (210, 0)]), ("residential", [(-10, 100), (210, 100)]),
                         ("residential", [(0, -10), (0, 110)]), ("residential", [(200, -10), (200, 110)]))
    big["buildings"] = [ring(120, 20, 180, 80)]
    assert O.island_lawns([box(20, 20, 60, 60)], big) == [None]


def test_buildings_only_site_gets_no_point():
    school_building = box(0, 0, 30, 30)
    tree = STRtree([school_building.buffer(3)])
    assert S.site_parts(school_building, tree) == []
