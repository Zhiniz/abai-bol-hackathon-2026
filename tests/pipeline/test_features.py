"""Признаки клеток на синтетике: квадратные «парки» в известных местах."""
import numpy as np
import pytest
from shapely.geometry import LineString, box

from pipeline import features as feat
from pipeline import geo

SMALL = geo.Bbox(south=43.25, west=76.925, north=43.2545, east=76.9312)  # ~500 × 500 м


def test_grid_covers_bbox_with_250m_cells():
    grid = feat.make_grid(SMALL, 250)
    x1, y1 = geo.project(SMALL.east, SMALL.north, SMALL)
    assert grid.x.min() == pytest.approx(grid.x0 + 125)
    assert grid.x.max() + 125 >= x1 and grid.y.max() + 125 >= y1
    assert len(grid) == (grid.row.max() + 1) * (grid.col.max() + 1)


def test_index_of_returns_cell_or_minus_one():
    grid = feat.make_grid(SMALL, 250)
    idx = grid.index_of(np.array([grid.x[0], grid.x0 - 10]), np.array([grid.y[0], grid.y0]))
    assert idx[0] == 0 and idx[1] == -1


def test_area_share_counts_exact_overlap():
    grid = feat.make_grid(SMALL, 250)
    # Левая половина первой клетки (юго-западный угол) — зелёная.
    park = box(grid.x0, grid.y0, grid.x0 + 125, grid.y0 + 250)
    share = feat.area_share(grid, [park])
    assert share[0] == pytest.approx(0.5)
    assert share[1:].sum() == pytest.approx(0.0)


def test_nearest_distance_zero_inside_and_metric_outside():
    grid = feat.make_grid(SMALL, 250)
    park = box(grid.x0, grid.y0, grid.x0 + 250, grid.y0 + 250)
    dist = feat.nearest_distance(grid, [park])
    assert dist[0] == 0
    assert dist[1] == pytest.approx(125)  # центр соседней клетки в 125 м от края парка
    assert np.isinf(feat.nearest_distance(grid, [])).all()


def test_neighbour_sum_uses_radius():
    grid = feat.make_grid(geo.Bbox(43.24, 76.91, 43.26, 76.94), 250)
    ncols = grid.col.max() + 1
    centre = int((grid.row.max() // 2) * ncols + ncols // 2)
    values = np.zeros(len(grid))
    values[centre] = 1.0
    total = feat.neighbour_sum(grid, values, 500)
    # Клетку «видят» все клетки, чьи центры не дальше 500 м: 13 штук (круг радиусом 2 клетки).
    assert total.sum() == pytest.approx(13)
    assert total[centre] == 1
    assert total[centre + 2] == 1 and total[centre + 3] == 0


def test_count_points_and_line_length():
    grid = feat.make_grid(SMALL, 250)
    counts = feat.count_points(grid, np.array([grid.x[0], grid.x[0], grid.x[1]]), np.array([grid.y[0]] * 3))
    assert counts[0] == 2 and counts[1] == 1
    road = LineString([(grid.x0, grid.y[0]), (grid.x0 + 500, grid.y[0])])
    length = feat.line_length(grid, [road])
    assert length[0] == pytest.approx(250) and length[1] == pytest.approx(250)


def test_compute_features_excludes_national_park_from_large_parks():
    grid = feat.make_grid(SMALL, 250)
    np_patch = box(grid.x0 - 5000, grid.y0 - 5000, grid.x0 - 4000, grid.y0 - 4000)  # самое большое — «нацпарк»
    small = box(grid.x0, grid.y0, grid.x0 + 200, grid.y0 + 200)  # накрывает центр первой клетки
    table = feat.compute_features(grid, [np_patch, small], [], None, SMALL)
    assert set(table) == set(feat.FEATURES)
    assert np.isinf(table["dist_large_park_m"]).all()  # кроме нацпарка пятен ≥ 5 га нет
    assert table["dist_green_m"][0] == 0
    assert table["buildings_per_km2"].sum() == 0


def test_connectivity_features_size_of_nearest_component_and_distance_to_main():
    grid = feat.make_grid(SMALL, 250)
    x0, y0 = grid.x0, grid.y0
    park = box(x0 - 9000, y0 - 9000, x0 - 6000, y0 - 6000)  # нацпарк — не учитываем
    # главная компонента: 3 пятна по 100 м через 50 м, первое накрывает центр клетки (375, 375)
    main = [box(x0 + 300 + 150 * i, y0 + 300, x0 + 400 + 150 * i, y0 + 400) for i in range(3)]
    lone = box(x0 - 700, y0, x0 - 680, y0 + 20)  # одиночное пятно в 680 м левее
    table = feat.connectivity_features(grid, [park, *main, lone])
    inner = int(np.flatnonzero((grid.x - x0 == 375) & (grid.y - y0 == 375))[0])
    assert table["comp_patches_300m"][inner] == 3 and table["dist_main_network_m"][inner] == 0
    assert table["dist_main_network_m"][0] == pytest.approx(175 * 2**0.5)  # от (125, 125) до угла (300, 300)
    # одиночное пятно в 165 м от центра (125, 125) и дальше 300 м от главной компоненты — размер 1
    lone_near = box(x0 - 60, y0 + 100, x0 - 40, y0 + 120)
    table = feat.connectivity_features(grid, [park, *main, lone_near])
    assert table["comp_patches_300m"][0] == 1


def test_compact_urban_keeps_centres_and_lines():
    payload = {
        "osm3s": {"timestamp_osm_base": "t"},
        "elements": [
            {"type": "way", "tags": {"building": "yes"}, "center": {"lat": 43.2, "lon": 76.9}},
            {"type": "way", "tags": {"highway": "primary"},
             "geometry": [{"lat": 43.2, "lon": 76.9}, {"lat": 43.21, "lon": 76.91}]},
        ],
    }
    urban = feat.compact_urban(payload)
    assert urban["buildings"] == [[76.9, 43.2]]
    assert urban["roads"] == [[[76.9, 43.2], [76.91, 43.21]]]
