"""Тесты графа: расстояния между границами, union-find, индекс, разреженные рёбра."""
import random

import pytest
from shapely.geometry import box

from pipeline import graph as G
from pipeline.config import load_script


def squares(*corners, size=10):
    return [box(x, y, x + size, y + size) for x, y in corners]


def test_edges_within_measures_boundary_gaps_in_whole_metres():
    geoms = squares((0, 0), (30, 0), (30.6, 40), (500, 0))
    edges = G.edges_within(geoms, 100)
    # 0–1: 20 м между краями; 1–2: 30 м по вертикали; 0–2: до угла √(20.6² + 30²) ≈ 36,4 → 36
    assert edges == [(0, 1, 20), (0, 2, 36), (1, 2, 30)]


def test_touching_polygons_are_at_zero_distance():
    assert G.edges_within(squares((0, 0), (10, 0)), 50) == [(0, 1, 0)]


def test_edges_between_keeps_left_index_first():
    sites = squares((0, 0), (1000, 0))
    patches = squares((5000, 0), (1015, 0), (-40, 0))
    assert G.edges_between(sites, patches, 100) == [(0, 2, 30), (1, 1, 5)]


def test_union_find_sums_weights_and_sizes():
    uf = G.UnionFind([1.0, 1.0, 0.0, 5.0])
    uf.union(3, 1)
    uf.union(1, 2)
    root = uf.find(2)
    assert root == 1 == uf.find(3)
    assert uf.weight[root] == 6.0
    assert uf.size[root] == 2  # узел с весом 0 — не пятно


def test_network_index_counts_components_and_matches_the_probe():
    geoms = squares((0, 0), (20, 0), (200, 0), (1000, 0), size=10)
    areas = [g.area for g in geoms]
    pp = G.edges_within(geoms, 1000)
    stats = G.network_index(areas, pp, 50, "count")
    assert (stats.components, stats.isolated, stats.largest) == (3, 2, 2)
    assert stats.index == pytest.approx((4 + 1 + 1) / 16)
    probe_script = load_script("probe_green_network")
    probe = probe_script.connectivity(areas, probe_script.pairs_within(geoms, 50))
    assert G.network_index(areas, pp, 50, "area").index == pytest.approx(probe.connectivity)


def test_network_index_without_national_park():
    geoms = squares((0, 0), (20, 0), (40, 0))
    pp = G.edges_within(geoms, 100)
    with_park = G.network_index([1, 1, 1], pp, 15, "count")
    without = G.network_index([1, 1, 1], pp, 15, "count", exclude=[1])
    assert with_park.index == 1.0
    assert (without.components, without.index) == (2, 0.5)  # без среднего пятна мост рвётся


def random_world(seed, n_patches=40, n_sites=30, span=3000):
    rng = random.Random(seed)
    patches = [box(x, y, x + rng.uniform(5, 80), y + rng.uniform(5, 80))
               for x, y in ((rng.uniform(0, span), rng.uniform(0, span)) for _ in range(n_patches))]
    sites = [box(x, y, x + 20, y + 20) for x, y in ((rng.uniform(0, span), rng.uniform(0, span)) for _ in range(n_sites))]
    pp = G.edges_within(patches, 1000)
    sp = G.edges_between(sites, patches, 1000)
    ss = G.edges_within(sites, 1000)
    return patches, pp, sp, ss


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_spanning_forest_keeps_components_at_every_threshold(seed):
    patches, pp, _, _ = random_world(seed)
    areas = [p.area for p in patches]
    sparse = G.sparse_pp(len(patches), pp, np_id=0)
    assert len(sparse) < len(pp)
    for d in (50, 100, 200, 300, 500, 1000):
        for exclude in ([], [0]):
            full = G.network_index(areas, pp, d, "count", exclude)
            thin = G.network_index(areas, sparse, d, "count", exclude)
            assert (full.index, full.components, full.isolated) == (thin.index, thin.components, thin.isolated)


@pytest.mark.parametrize("seed", [4, 5, 6])
def test_sparse_site_edges_give_the_same_groups_for_any_choice(seed):
    """С любым набором площадок и порогом группы по разреженным рёбрам те же, что по полным."""
    from pipeline.optimizer import Network, Placement

    patches, pp, sp, ss = random_world(seed)
    n_sites = 30
    areas, site_area = [int(p.area) for p in patches], [400] * n_sites
    full = Network(areas, site_area, pp, sp, ss, np_id=0)
    thin = Network(areas, site_area, G.sparse_pp(len(patches), pp, 0), G.sparse_sp(len(patches), pp, sp, 0),
                   G.sparse_ss(len(patches), pp, sp, ss, 0), np_id=0)
    assert len(thin.sp) < len(sp) and len(thin.ss) < len(ss)
    rng = random.Random(seed)
    for d in (100, 300, 500):
        for exclude_np in (True, False):
            for _ in range(5):
                chosen = rng.sample(range(n_sites), 8)
                a, b = Placement(full, d, exclude_np=exclude_np), Placement(thin, d, exclude_np=exclude_np)
                for s in chosen:
                    a.add([s])
                    b.add([s])
                assert a.index() == pytest.approx(b.index())
                assert a.components() == b.components()


@pytest.mark.parametrize("seed", [7, 8])
def test_thinning_stays_exact_when_all_park_parts_are_excluded(seed):
    """Нацпарк из нескольких частей: прореживание верно и без главной части, и без всех."""
    from dataclasses import replace

    from pipeline.optimizer import Network, Placement

    patches, pp, sp, ss = random_world(seed)
    parts = [0, 1, 2]
    areas, site_area = [int(p.area) for p in patches], [400] * 30
    full = Network(areas, site_area, pp, sp, ss, np_id=0)
    thin_sp = G.sparse_sp(len(patches), pp, sp, 0, parts)
    thin = Network(areas, site_area, G.sparse_pp(len(patches), pp, 0, parts), thin_sp,
                   G.sparse_ss(len(patches), pp, thin_sp, ss, 0, parts), np_id=0)
    rng = random.Random(seed)
    for skip in (None, tuple(parts)):
        a_net, b_net = replace(full, skip=skip), replace(thin, skip=skip)
        for d in (100, 300, 500):
            for exclude_np in (True, False):
                chosen = rng.sample(range(30), 8)
                a, b = Placement(a_net, d, exclude_np=exclude_np), Placement(b_net, d, exclude_np=exclude_np)
                for s in chosen:
                    a.add([s])
                    b.add([s])
                assert a.index() == pytest.approx(b.index())
                assert a.components() == b.components()
