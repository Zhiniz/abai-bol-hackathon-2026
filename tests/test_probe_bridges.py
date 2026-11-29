"""Тесты пробы рычага: кандидаты в разрывах, жадный выбор, случайная база."""
import sys
from pathlib import Path

import pytest
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import probe_bridges as bridges  # noqa: E402
import probe_green_network as base  # noqa: E402
from test_probe_green_network import PARK, square_way  # noqa: E402


def state_of(weights):
    """Каждая компонента — одно пятно с заданным весом."""
    return bridges.initial_state(weights, list(range(len(weights))))


def test_unproject_reverses_project():
    lon, lat = 76.93, 43.21
    assert base.unproject(*base.project(lon, lat, base.BBOX), base.BBOX) == pytest.approx((lon, lat))


def test_label_components_orders_by_smallest_member():
    assert bridges.label_components(5, [(3, 4), (0, 2)]) == [0, 1, 0, 2, 2]


def test_initial_state_sums_weights_and_patch_counts():
    state = bridges.initial_state([5.0, 3.0, 1.0], [0, 0, 1])
    assert state.weights == {0: 8.0, 1: 1.0}
    assert state.sizes == {0: 2, 1: 1}
    assert bridges.index_of(state) == pytest.approx(65 / 81)


def test_apply_links_merges_groups_without_touching_the_old_state():
    state = state_of([5.0, 3.0, 1.0, 1.0])
    assert bridges.index_of(state) == pytest.approx(0.36)
    assert bridges.gain_of(state, (0, 1)) == pytest.approx(30.0)
    merged = bridges.apply_links(state, (0, 1))
    assert bridges.index_of(merged) == pytest.approx(0.66)
    assert bridges.gain_of(merged, (0, 1)) == 0.0
    assert state.weights == {0: 5.0, 1: 3.0, 2: 1.0, 3: 1.0}


def test_links_touching_three_components_merge_all():
    state = state_of([3.0, 1.0, 1.0])
    assert bridges.gain_of(state, (0, 1, 2)) == pytest.approx(25 - 11)
    assert bridges.joined_of(state, (0, 1, 2)) == 2
    assert bridges.index_of(bridges.apply_links(state, (0, 1, 2))) == pytest.approx(1.0)


def test_greedy_takes_the_largest_gain_first():
    steps = bridges.greedy(state_of([5.0, 3.0, 1.0, 1.0]), [(2, 3), (1, 2), (0, 1)], 2)
    assert [step.candidate for step in steps] == [2, 1]
    assert [step.index_after for step in steps] == pytest.approx([0.66, 0.82])
    assert [step.group_sizes for step in steps] == [(1, 1), (2, 1)]
    assert [step.joined for step in steps] == [1, 1]


def test_greedy_stops_when_nothing_is_left_to_link():
    assert len(bridges.greedy(state_of([2.0, 1.0]), [(0, 1), (0, 1)], 5)) == 1


def test_greedy_breaks_ties_by_lowest_index():
    steps = bridges.greedy(state_of([1.0, 1.0, 1.0, 1.0]), [(2, 3), (0, 1)], 1)
    assert steps[0].candidate == 0


def test_random_median_is_reproducible_and_not_above_greedy():
    state = state_of([5.0, 3.0, 1.0, 1.0, 1.0, 1.0])
    links = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)]
    first = bridges.random_median(state, links, 2, repeats=50, seed=7)
    assert first == bridges.random_median(state, links, 2, repeats=50, seed=7)
    assert first <= bridges.greedy(state, links, 2)[-1].index_after + 1e-12


def test_random_median_handles_fewer_candidates_than_n():
    state = state_of([2.0, 1.0])
    assert bridges.random_median(state, [(0, 1)], 5, repeats=3, seed=1) == pytest.approx(1.0)
    assert bridges.random_median(state, [], 5) == pytest.approx(bridges.index_of(state))


def test_leverage_rows_report_before_greedy_and_joined():
    rows = bridges.leverage_rows(state_of([5.0, 3.0, 1.0, 1.0]), [(2, 3), (1, 2), (0, 1)], (1, 2, 5))
    assert [row.n for row in rows] == [1, 2, 5]
    assert [row.before for row in rows] == pytest.approx([0.36, 0.36, 0.36])
    assert [row.greedy for row in rows] == pytest.approx([0.66, 0.82, 1.0])
    assert [row.joined for row in rows] == [1, 2, 3]
    assert all(row.random_median <= row.greedy + 1e-12 for row in rows)


def test_leverage_rows_without_candidates_keep_the_index():
    rows = bridges.leverage_rows(state_of([2.0, 1.0]), [], (5,))
    assert (rows[0].greedy, rows[0].random_median, rows[0].joined) == (rows[0].before, rows[0].before, 0)


def test_find_candidates_bridges_gaps_between_one_and_two_flights():
    patches = [box(0, 0, 100, 100), box(500, 0, 600, 100), box(1300, 0, 1400, 100)]
    labels = bridges.label_components(3, base.pairs_within(patches, 300))
    candidates = bridges.find_candidates(patches, labels, 300)
    assert labels == [0, 1, 2]
    assert len(candidates) == 1
    assert candidates[0].x == pytest.approx(300)
    assert candidates[0].gap_m == pytest.approx(400)
    assert candidates[0].links == (0, 1)


def test_candidate_links_every_component_within_reach():
    patches = [box(0, 0, 100, 10), box(500, 0, 600, 10), box(290, 250, 310, 260)]
    labels = bridges.label_components(3, base.pairs_within(patches, 300))
    candidates = bridges.find_candidates(patches, labels, 300)
    assert labels == [0, 1, 2]
    assert [candidate.links for candidate in candidates] == [(0, 2), (0, 1, 2), (1, 2)]


def test_find_candidates_returns_nothing_for_one_component():
    patches = [box(0, 0, 100, 100), box(150, 0, 250, 100)]
    labels = bridges.label_components(2, base.pairs_within(patches, 300))
    assert bridges.find_candidates(patches, labels, 300) == []


def test_edge_km_is_distance_to_the_nearest_side_of_the_box():
    assert bridges.edge_km(0.0, 0.0, base.BBOX) == pytest.approx(11.12, rel=1e-2)
    west_x, _ = base.project(base.BBOX.west, base.BBOX.lat0, base.BBOX)
    assert bridges.edge_km(west_x + 500, 0.0, base.BBOX) == pytest.approx(0.5)


def bridge_payload():
    chain = [square_way(offset, 0, 100, PARK) for offset in (0, 500, 1000, 1500)]
    park = square_way(-6000, -6000, 2000, PARK)
    return {"osm3s": {"timestamp_osm_base": "2026-01-01T00:00:00Z"}, "elements": [*chain, park]}


def test_main_prints_scenarios_and_top_points(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(base, "fetch_overpass", lambda *a, **k: bridge_payload())
    assert bridges.main(["--cache-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "2026-01-01T00:00:00Z" in out
    assert "| Среда | без нацпарка | по числу пятен | 4 | 3 | 10 |" in out
    assert "| Среда + газоны | со всеми пятнами | по площади |" in out
    assert "openstreetmap.org/?mlat=" in out


def test_main_returns_error_code_when_data_unavailable(tmp_path, monkeypatch, capsys):
    def unavailable(*args, **kwargs):
        raise RuntimeError("Overpass недоступен")

    monkeypatch.setattr(base, "fetch_overpass", unavailable)
    assert bridges.main(["--cache-dir", str(tmp_path)]) == 1
    assert "Overpass недоступен" in capsys.readouterr().err
