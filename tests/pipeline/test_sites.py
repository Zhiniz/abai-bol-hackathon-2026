"""Тесты площадок: учреждения, газоны, фильтры, адрес."""
import pytest
from test_patches import GRASS, PARK, rect_way

from pipeline import sites as S
from pipeline.patches import build_patches


def test_address_joins_street_and_house_number():
    assert S.address_of({"addr:street": "проспект Абая", "addr:housenumber": "10"}) == "проспект Абая, 10"
    assert S.address_of({"addr:street": "Толе би"}) == "Толе би"
    assert S.address_of({"addr:housenumber": "5"}) is None


def test_school_polygon_becomes_a_site_with_name_address_and_osm_link():
    school = rect_way(0, 0, 80, 60, {"amenity": "school", "name": "Школа № 1",
                                     "addr:street": "Абая", "addr:housenumber": "10"}, 77)
    shop = rect_way(200, 0, 50, 50, {"amenity": "pharmacy"}, 78)
    sites = S.build_sites([school, shop], [], [])
    assert len(sites) == 1
    site = sites[0]
    assert (site.id, site.kind, site.name, site.address, site.osm) == (0, "school", "Школа № 1", "Абая, 10", "way/77")
    assert site.area_m2 == pytest.approx(4800, rel=1e-3)


def test_small_lawns_and_lawns_inside_green_zones_are_dropped():
    green = [
        rect_way(0, 0, 200, 200, PARK, 1),
        rect_way(50, 50, 40, 40, GRASS, 2),  # внутри парка — уже зелёная зона
        rect_way(200, 0, 30, 30, GRASS, 3),  # касается парка границей, 900 м² — оставляем
        rect_way(1000, 0, 10, 10, GRASS, 4),  # 100 м² < 200 — мало
        rect_way(2000, 0, 20, 20, GRASS, 5),  # 400 м² отдельно — оставляем
    ]
    patches = build_patches(green)
    sites = S.build_sites([], green, patches)
    assert [s.osm for s in sites] == ["way/3", "way/5"]
    assert all(s.kind == "lawn" for s in sites)


def test_institutions_come_before_lawns_and_ids_are_positions():
    green = [rect_way(3000, 0, 30, 30, GRASS, 1)]
    institutions = [rect_way(0, 0, 50, 50, {"amenity": "hospital"}, 9),
                    rect_way(500, 0, 50, 50, {"amenity": "kindergarten"}, 4)]
    sites = S.build_sites(institutions, green, [])
    assert [(s.id, s.kind) for s in sites] == [(0, "kindergarten"), (1, "hospital"), (2, "lawn")]


def test_small_site_is_one_point_inside_it():
    from shapely.geometry import Polygon
    corner = Polygon([(0, 0), (80, 0), (80, 20), (20, 20), (20, 80), (0, 80)])  # уголок: центр масс снаружи
    parts = S.site_parts(corner)
    assert len(parts) == 1
    point, area = parts[0]
    assert corner.contains(point) and area == pytest.approx(corner.area)


def test_large_site_gets_a_point_per_100_m_cell():
    from shapely.geometry import box
    field = box(0, 0, 300, 200)  # 6 га, ровно 3×2 клетки сетки
    parts = S.site_parts(field)
    assert len(parts) == 6
    assert all(field.contains(point) for point, _ in parts)
    assert sum(area for _, area in parts) == pytest.approx(field.area)


def test_slivers_smaller_than_a_flowerbed_are_skipped():
    from shapely.geometry import box
    assert len(S.site_parts(box(0, 0, 216, 100))) == 3  # кусок 16×100: вписанный круг 8 м ≥ 7 — остаётся
    assert len(S.site_parts(box(0, 0, 205, 100))) == 2  # кусок 5×100 = 500 м², но полоса 5 м — клумба 10×10 нет
    assert len(S.site_parts(box(0, 0, 200.5, 100))) == 2  # кусок 0,5×100 = 50 м² — нет


def test_planting_points_keep_parent_and_drop_points_far_from_any_patch():
    green = [rect_way(0, 0, 100, 100, PARK, 1),
             rect_way(300, 0, 30, 30, GRASS, 2),  # рядом с парком
             rect_way(5000, 5000, 30, 30, GRASS, 3)]  # дальше 1000 м от всех пятен
    patches = build_patches(green)
    sites = S.build_sites([], green, patches)
    points = S.planting_points(sites, patches, max_m=1000)
    assert [(p.id, p.site, p.part, p.part_m2) for p in points] == [(0, 0, 0, 900)]
