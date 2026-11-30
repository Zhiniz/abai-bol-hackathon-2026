"""Тесты оптимизатора: одиночные площадки, цепочки, бюджет, случайная база, сортировка."""
import pytest

from pipeline import optimizer as O


def chain_of_patches(first, last, dist=10):
    """Рёбра pp, которые связывают пятна first..last в одну компоненту."""
    return [(i, i + 1, dist) for i in range(first, last)]


def net(n_patches, sp, ss=(), pp=(), site_area=None, np_id=None):
    n_sites = 1 + max([s for s, _, _ in sp] + [t for _, t, _ in ss] + [0])
    return O.Network(patch_area=[100] * n_patches, site_area=site_area or [500] * n_sites,
                     pp=list(pp), sp=list(sp), ss=list(ss), np_id=np_id)


def test_single_site_bridging_two_groups_is_chosen():
    # группы {0,1} и {2}; площадка 0 достаёт до обеих, площадка 1 — только до одной
    network = net(3, sp=[(0, 1, 200), (0, 2, 250), (1, 2, 100)], pp=chain_of_patches(0, 1))
    before, components = O.before_stats(network, 300)
    assert (before, components) == (pytest.approx(5 / 9), 2)
    steps = O.greedy(network, 300)
    assert [s.sites for s in steps] == [(0,)]
    assert steps[0].index == 1.0 and steps[0].groups == (2, 1) and steps[0].joined == 1
    assert not steps[0].chain


def test_threshold_matters():
    network = net(3, sp=[(0, 1, 200), (0, 2, 250)], pp=chain_of_patches(0, 1))
    assert O.greedy(network, 200) == []  # при 200 м до пятна 2 не долететь


def test_chain_of_two_closes_a_gap_no_single_site_can():
    # группы {0,1} и {2,3} далеко; площадка 0 у первой, площадка 1 у второй, между ними 280 м
    network = net(4, sp=[(0, 0, 250), (1, 3, 250)], ss=[(0, 1, 280)], pp=[(0, 1, 10), (2, 3, 10)])
    assert O.greedy(network, 300, max_chain=1) == []  # одиночные ничего не соединяют
    steps = O.greedy(network, 300)
    assert len(steps) == 1 and steps[0].chain and set(steps[0].sites) == {0, 1}
    assert steps[0].index == 1.0 and steps[0].n_sites == 2 and steps[0].alone_gain == 0


def test_chain_of_three_uses_a_stepping_stone_in_the_middle():
    # площадка 1 посередине ни до одного пятна не достаёт
    network = net(4, sp=[(0, 0, 250), (2, 3, 250)], ss=[(0, 1, 280), (1, 2, 290)], pp=[(0, 1, 10), (2, 3, 10)])
    assert O.greedy(network, 300, max_chain=2) == []
    steps = O.greedy(network, 300)
    assert steps[0].sites == (0, 1, 2) and steps[0].index == 1.0


def test_budget_forbids_a_chain_longer_than_the_sites_left():
    network = net(4, sp=[(0, 0, 250), (1, 3, 250)], ss=[(0, 1, 280)], pp=[(0, 1, 10), (2, 3, 10)])
    assert O.greedy(network, 300, n=1) == []


def two_options(group_size):
    """Главная группа 0..3; площадка 0 цепляет к ней одиночное пятно 4 (прирост 8).
    Цепочка 1–2 цепляет группу из group_size пятен, начиная с 5."""
    last = 4 + group_size
    pp = chain_of_patches(0, 3) + chain_of_patches(5, last)
    sp = [(0, 0, 100), (0, 4, 100), (1, 3, 100), (2, 5, 100)]
    return net(last + 1, sp=sp, ss=[(1, 2, 200)], pp=pp)


def test_chain_gain_is_divided_by_its_length():
    big = O.greedy(two_options(group_size=3), 300)  # цепочка: 24 / 2 = 12 > 8
    assert [s.sites for s in big] == [(1, 2), (0,)]
    small = O.greedy(two_options(group_size=1), 300)  # цепочка: 8 / 2 = 4 < 8
    assert [s.sites for s in small][0] == (0,)


def test_equal_gain_prefers_the_larger_site():
    network = net(2, sp=[(0, 0, 10), (0, 1, 10), (1, 0, 10), (1, 1, 10)], site_area=[300, 900])
    assert O.greedy(network, 300)[0].sites == (1,)


def test_national_park_is_left_out_by_default():
    # пятно 0 — нацпарк; площадка 0 соединяет только его с пятном 1
    network = net(3, sp=[(0, 0, 10), (0, 1, 10)], np_id=0)
    assert O.greedy(network, 300) == []
    assert O.greedy(network, 300, exclude_np=False)[0].sites == (0,)


def test_random_base_uses_only_sites_that_touch_a_patch_and_is_reproducible():
    network = net(4, sp=[(0, 0, 100), (0, 1, 100), (2, 2, 100), (3, 0, 900)], pp=[])
    assert O.touching_sites(network, 300) == [0, 2]
    first = O.random_runs(network, 300, n=2, runs=5, seed=7)
    assert first == O.random_runs(network, 300, n=2, runs=5, seed=7)
    assert all(len(curve) == 2 for curve in first)
    summary = O.summarize_random(first)
    assert summary[2]["median"] == pytest.approx(6 / 16)  # обе площадки: {0,1} и {2} — (4+1+1)/16
    assert summary[1]["p10"] <= summary[1]["median"] <= summary[1]["p90"]


def test_sort_baseline_joins_neighbours_by_size():
    # главная {0,1,2}, B = {3,4}, C = {5}; к B ведут площадки 1 (малая) и 2 (крупная), к C — 0
    pp = chain_of_patches(0, 2) + chain_of_patches(3, 4)
    sp = [(0, 0, 50), (0, 5, 50), (1, 1, 50), (1, 3, 50), (2, 2, 50), (2, 4, 50)]
    network = net(6, sp=sp, pp=pp, site_area=[500, 100, 900])
    steps, bridgeable = O.sort_baseline(network, 300)
    assert bridgeable == 2
    assert [s.sites for s in steps] == [(2,), (0,)]
    assert steps[-1].index == 1.0


def test_index_after_counts_sites_not_steps():
    steps = [O.StepResult(1, (1, 2), 0.5, 0, (), True, n_sites=2), O.StepResult(2, (3,), 0.6, 0, (), False, n_sites=3)]
    assert O.index_after(steps, 1, 0.1) == 0.1
    assert O.index_after(steps, 2, 0.1) == 0.5
    assert O.index_after(steps, 20, 0.1) == 0.6


def test_scenario_has_contract_fields():
    result = O.scenario(two_options(3), 300, n=5, runs=10, seed=1)
    assert {"before", "components", "greedy", "random", "random_runs", "seed"} <= set(result)
    assert result["greedy"][0]["chain"] is True and result["greedy"][0]["sites"] == [1, 2]
    assert set(result["random"]["1"]) == {"median", "p10", "p90"}


def test_second_point_of_the_same_site_is_not_taken_if_it_adds_nothing():
    # точки 0 и 1 — две клетки одного участка, обе достают до групп {0} и {1}; точка 2 цепляет {2}
    sp = [(0, 0, 50), (0, 1, 50), (1, 0, 60), (1, 1, 60), (2, 1, 50), (2, 2, 50)]
    network = net(3, sp=sp, site_area=[900, 900, 100])
    steps = O.greedy(network, 300)
    chosen = [s for step in steps for s in step.sites]
    assert not {0, 1} <= set(chosen)  # вторая точка того же участка прироста не даёт
    assert steps[-1].index == 1.0 and len(chosen) == 2


def test_skip_excludes_every_park_part():
    from dataclasses import replace
    # пятна 0 и 1 — части нацпарка; площадка 0 соединяет 1 и 2, площадка 1 — 2 и 3
    network = net(4, sp=[(0, 1, 10), (0, 2, 10), (1, 2, 10), (1, 3, 10)], np_id=0)
    assert O.before_stats(network, 300)[1] == 3
    parts = replace(network, skip=(0, 1))
    assert O.before_stats(parts, 300)[1] == 2
    assert O.touching_sites(parts, 300) == [0, 1]
    assert [s.sites for s in O.greedy(parts, 300)] == [(1,)]


def test_area_weight_prefers_joining_large_patches():
    # главная группа — пятно 0 (большое); площадка 0 цепляет мелкое пятно 1, площадка 1 — крупное 2
    network = O.Network(patch_area=[1000, 10, 500], site_area=[100, 100], pp=[],
                        sp=[(0, 0, 10), (0, 1, 10), (1, 0, 10), (1, 2, 10)], ss=[], np_id=None)
    assert O.greedy(network, 300, n=1, weight="area")[0].sites == (1,)
    result = O.scenario(network, 300, n=2, runs=5, seed=1, weight="area")
    assert result["before"] == pytest.approx((1000**2 + 10**2 + 500**2) / 1510**2)
    assert result["sort"][0]["sites"] == [1]  # сортировка по весу компоненты, а не по числу пятен


def test_budget_run_spends_the_last_point_unlike_a_prefix_of_the_long_run():
    network = two_options(group_size=3)  # прогон на 20: сначала цепочка (1, 2), потом точка 0
    long_run = O.greedy(network, 300)
    before = O.before_stats(network, 300)[0]
    assert O.index_after(long_run, 1, before) == before  # первый ход — цепочка, в 1 точку не влезает
    steps, index, ec = O.budget_run(network, 300, 1)
    assert [s.sites for s in steps] == [(0,)] and index > before  # с бюджетом 1 берём одиночную точку
    budget = O.budget_json(network, 300, budgets=(1, 3))
    assert budget["1"]["sites"] == [0] and budget["1"]["n_sites"] == 1
    assert budget["3"]["sites"] == [1, 2, 0] and budget["3"]["index"] == long_run[-1].index
    empty = O.budget_json(O.Network([1, 1], [1], [], [(0, 0, 900)], [], np_id=None), 300, budgets=(5,))
    assert empty["5"]["sites"] == [] and empty["5"]["index"] == 0.5


def test_quality_weight_is_area_times_suit():
    # пятна 1 и 2 одной площади; у пятна 1 пригодность выше — его и присоединяем первым
    network = O.Network(patch_area=[1000, 400, 400], site_area=[100, 100], pp=[],
                        sp=[(0, 0, 10), (0, 1, 10), (1, 0, 10), (1, 2, 10)], ss=[], np_id=None,
                        patch_suit=[0.5, 0.9, 0.2], site_suit=[0.7, 0.3])
    steps = O.greedy(network, 300, n=1, weight="quality")
    assert steps[0].sites == (0,)
    weights = [500.0, 360.0, 80.0]
    assert steps[0].index == pytest.approx(((500 + 360) ** 2 + 80**2) / sum(weights) ** 2)
    assert O.scenario(network, 300, n=1, runs=3, seed=1, weight="quality")["greedy"][0]["suit"] == [0.7]
    with pytest.raises(ValueError):
        O.greedy(O.Network([1, 1], [1], [], [(0, 0, 1), (0, 1, 1)], [], np_id=None), 300, weight="quality")


def test_blocked_point_is_never_chosen():
    from dataclasses import replace
    network = net(2, sp=[(0, 0, 10), (0, 1, 10), (1, 0, 10), (1, 1, 10)], site_area=[300, 900])
    assert O.greedy(network, 300)[0].sites == (1,)
    blocked = replace(network, blocked=frozenset({1}))
    assert O.greedy(blocked, 300)[0].sites == (0,)
    assert O.touching_sites(blocked, 300) == [0]
    assert O.greedy(replace(network, blocked=frozenset({0, 1})), 300) == []


def test_ec_ha_is_the_root_of_summed_squared_component_areas():
    # пятна по 10 000 м² (1 га): {0,1} связаны, 2 отдельно → √(2² + 1²) га; площадка 0 сливает всё → 3 га
    network = O.Network(patch_area=[10_000] * 3, site_area=[100], pp=[(0, 1, 10)],
                        sp=[(0, 1, 10), (0, 2, 10)], ss=[], np_id=None)
    assert O.ec_before(network, 300) == pytest.approx(5 ** 0.5)
    assert O.greedy(network, 300)[0].ec_ha == pytest.approx(3.0)
