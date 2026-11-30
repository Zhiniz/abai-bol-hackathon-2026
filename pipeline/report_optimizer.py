"""Отчёт об оптимизаторе для docs/evals/optimizer.md: замеры, базы для сравнения, проверки гипотез.

Запуск:  python -m pipeline.report_optimizer   (по умолчанию на снимках data/snapshot)
Сам оптимизатор — pipeline/optimizer.py; здесь только измерения поверх него.
Пригодность (вес quality, suit точек) берётся из web/public/data/suitability.json, как в сборке.
В отчёте только дата прогона, без длительности: числа воспроизводятся, время — нет.
"""
from __future__ import annotations

from typing import Sequence

from pipeline.optimizer import (
    N_MAX,
    Network,
    Placement,
    StepResult,
    before_stats,
    budget_run,
    greedy,
    index_after,
    random_runs,
    sort_baseline,
    summarize_random,
)

REPORT_N = (5, 10, 20)
REPORT_D = (200, 300, 500)  # подробные разделы (цепочки, шаги) — как в первом отчёте
ALL_D = (200, 250, 300, 350, 500)  # главные таблицы, EC
WEIGHT_NAMES = {"count": "по числу пятен", "area": "по площади", "quality": "площадь × пригодность"}


def _f(value: float) -> str:
    return f"{value:.3f}".replace(".", ",")


def _sort_like(steps: Sequence[StepResult]) -> tuple[int, int]:
    """Насколько шаги похожи на сортировку: (шагов, где присоединили больше, чем на прошлом шаге;
    шагов, где слились 3+ группы)."""
    rises = sum(1 for a, b in zip(steps, steps[1:]) if b.joined > a.joined)
    multi = sum(1 for s in steps if len(s.groups) >= 3)
    return rises, multi


def _geom_key(geom) -> tuple:
    return round(geom.area, 1), tuple(round(v, 1) for v in geom.bounds)


def _probe_steps():
    """Проба 8.3 на снимке: (шаги, кандидаты, пятна без нацпарка, метки компонент, индекс до)."""
    from pipeline import geo, osm
    from pipeline.config import BBOX, SNAPSHOT_DIR, load_script

    bridges = load_script("probe_bridges")

    payload = osm.load_green(SNAPSHOT_DIR)
    patches = bridges.without_largest(geo.collect_patches(payload["elements"], (geo.HABITAT_TAGS,), BBOX))
    labels = bridges.label_components(len(patches), geo.pairs_within(patches, bridges.FLIGHT_M))
    candidates = bridges.find_candidates(patches, labels, bridges.FLIGHT_M)
    state = bridges.initial_state([1.0] * len(patches), labels)
    steps = bridges.greedy(state, [c.links for c in candidates], 20)
    return steps, candidates, patches, labels, bridges.index_of(state)


def _first_step_reaching(built, net: Network, steps: Sequence[StepResult], d: float, target: set) -> int | None:
    """Номер шага нашего жадного, на котором к главной группе присоединилась компонента target."""
    state = Placement(net, d)
    keys = [_geom_key(p.geom) for p in built.patches]
    for step in steps:
        for root in state.roots(step.sites):
            members = {keys[i] for i in state.counted if state.uf.find(i) == root}
            if members == target:
                return step.step
        state.add(step.sites)
    return None


def polygon_network(built) -> Network:
    """Прежняя модель «площадка целиком»: расстояния от всего полигона площадки (для сравнения)."""
    from pipeline import graph

    pg, sg = [p.geom for p in built.patches], [s.geom for s in built.sites]
    pp = built.full["pp"]
    sp = graph.edges_between(sg, pg, 1000)
    ss = graph.edges_within(sg, 1000)
    park = built.patches[0].id
    thin_sp = graph.sparse_sp(len(pg), pp, sp, park)
    return Network(patch_area=[p.area_m2 for p in built.patches], site_area=[s.area_m2 for s in built.sites],
                   pp=built.sparse["pp"], sp=thin_sp, ss=graph.sparse_ss(len(pg), pp, thin_sp, ss, park), np_id=park)


def points_network(built, points, blocked: frozenset = frozenset()) -> Network:
    """Сеть для другого набора точек посадки (те же пятна) — для сравнения моделей точек."""
    from pipeline import graph
    from pipeline.patches import np_part_ids

    pg, sg = [p.geom for p in built.patches], [pt.geom for pt in points]
    pp = built.full["pp"]
    park, parts = built.patches[0].id, np_part_ids(built.patches)
    sp = graph.sparse_sp(len(pg), pp, graph.edges_between(sg, pg, 1000), park, parts)
    ss = graph.sparse_ss(len(pg), pp, sp, graph.edges_within(sg, 1000), park, parts)
    return Network(patch_area=[p.area_m2 for p in built.patches], site_area=[pt.part_m2 for pt in points],
                   pp=built.sparse["pp"], sp=sp, ss=ss, np_id=park, blocked=blocked)


def history_stages(built, cache_dir) -> list[tuple[str, Network, list]]:
    """Модель точек по шагам: от «площадки целиком» до фильтров после полевой проверки.

    Каждый шаг добавляет одно правило к предыдущему. Последний шаг — то, что сейчас в results.json.
    """
    from dataclasses import replace

    from pipeline import obstacles as O
    from pipeline.sites import planting_points

    snap = O.load_snapshot(cache_dir)
    blockers = O.load_blockers(cache_dir, [s.geom for s in built.sites])
    old_tree = O.obstacle_tree(snap, half_width=O.HALF_WIDTH_BEFORE_FIELD_CHECK_M)
    wide_tree = O.obstacle_tree(snap)
    full_tree = O.obstacle_tree(snap, blockers=blockers)
    pts = {
        "grid": planting_points(built.sites, built.patches, 1000, min_radius_m=0.0),
        "old": planting_points(built.sites, built.patches, 1000, old_tree, min_radius_m=0.0),
        "wide": planting_points(built.sites, built.patches, 1000, wide_tree, min_radius_m=0.0),
        "blockers": planting_points(built.sites, built.patches, 1000, full_tree, min_radius_m=0.0),
        "radius": planting_points(built.sites, built.patches, 1000, full_tree),
    }
    stages = [("площадка целиком (коммит 8aede69)", polygon_network(built), built.sites)]
    stages += [("точки по сетке 100 м, без препятствий (d4a6fad)", points_network(built, pts["grid"]), pts["grid"]),
               ("+ здания (+3 м), дороги и ж/д (8de0368)", points_network(built, pts["old"]), pts["old"]),
               ("+ магистрали шире: 15 м от оси", points_network(built, pts["wide"]), pts["wide"]),
               ("+ спортплощадки, стоянки, гаражи", points_network(built, pts["blockers"]), pts["blockers"]),
               ("+ вписанный круг ≥ 7 м (клумба 10×10)", points_network(built, pts["radius"]), pts["radius"]),
               ("+ газоны-островки дорог", replace(built.network("sparse"), blocked=frozenset()), built.points),
               ("+ bad полевой проверки (сейчас на карте)", built.network("sparse"), built.points)]
    return stages


def _history_table(built, cache_dir, n: int) -> list[str]:
    from pipeline.build import FIELD_CHECK_PATH, geocode, load_field_check, to_lonlat

    checks = load_field_check(FIELD_CHECK_PATH)
    bad = {k for k, v in checks.items() if v["verdict"] == "bad"}
    lines = ["| Шаг | Кандидатов | bad-точек полевой проверки на тех же местах | 300 м, N=10 | 300 м, N=20 "
             "| 200 м, N=10 | 500 м, N=10 |", "|---|---|---|---|---|---|---|"]
    for label, net, points in history_stages(built, cache_dir):
        if points and points[0].geom.geom_type != "Point":
            left = "—"  # площадки целиком: точек нет
        else:
            keys = {geocode.key_of(*to_lonlat(p.geom).coords[0]) for p in points}
            left = f"{0 if net.blocked else len(bad & keys)} из {len(bad)}"
        cells = [_f(budget_run(net, d, k)[1]) for d, k in ((300, 10), (300, 20), (200, 10), (500, 10))]
        lines.append(f"| {label} | {len(points)} | {left} | " + " | ".join(cells) + " |")
    return lines


def _main_table(net: Network, weight: str, runs: int, seed: int, n: int,
                thresholds: Sequence[int] = ALL_D) -> tuple[list[str], dict]:
    lines = ["| d, м | Компонент без нацпарка (с ним) | N | До | Жадный с цепочками | Жадный без цепочек | Сортировка | "
             "Случайный: медиана [p10; p90] |", "|---|---|---|---|---|---|---|---|"]
    details = {}
    for d in thresholds:
        before, components = before_stats(net, d, weight)
        with_park = before_stats(net, d, weight, exclude_np=False)[1]
        with_chains = greedy(net, d, n, weight)
        budget = {k: budget_run(net, d, k, weight) for k in REPORT_N}  # отдельный прогон на каждый бюджет
        singles = greedy(net, d, n, weight, max_chain=1)
        sort_steps, bridgeable = sort_baseline(net, d, n, weight)
        rnd = summarize_random(random_runs(net, d, n, runs, seed, weight))
        details[d] = (before, with_chains, singles, sort_steps, bridgeable, rnd, budget)
        for k in REPORT_N:
            r = rnd[k]
            lines.append(
                f"| {d} | {components} ({with_park}) | {k} | {_f(before)} | {_f(budget[k][1])} "
                f"| {_f(index_after(singles, k, before))} | {_f(index_after(sort_steps, k, before))} "
                f"| {_f(r['median'])} [{_f(r['p10'])}; {_f(r['p90'])}] |")
    return lines, details


def _top(steps: Sequence[StepResult]) -> list[int]:
    """Точки жадного выбора по порядку (все шаги, то есть бюджет n_max точек)."""
    return [s for step in steps for s in step.sites]


def _found(built, s: int, chosen: Sequence[int]) -> bool:
    """Есть ли среди chosen точка той же площадки или ближе STABLE_NEAR_M (правило stability)."""
    from pipeline.build import STABLE_NEAR_M

    pts = built.points
    return any(pts[t].site == pts[s].site or pts[t].geom.distance(pts[s].geom) < STABLE_NEAR_M for t in chosen)


def _ec_table(net: Network, greedy_by: dict, n: int) -> list[str]:
    from pipeline.optimizer import ec_before

    lines = ["| d, м | EC до, га | Вес | EC при бюджете 10 точек, га | EC при бюджете 20, га | Прирост при 20, га |",
             "|---|---|---|---|---|---|"]
    for d in ALL_D:
        before = ec_before(net, d)
        for weight, name in WEIGHT_NAMES.items():
            budget = greedy_by.get(("budget", weight, d))
            if budget is None:
                continue
            ec = {k: budget[k][2] for k in (10, n)}
            lines.append(f"| {d} | {before:.0f} | {name} | {ec[10]:.0f} | {ec[n]:.0f} | +{ec[n] - before:.0f} |")
    return lines


def _stability_section(built, greedy_by: dict) -> tuple[list[str], dict[int, int]]:
    """Устойчивость топ-20 при 300 м к порогу (то же правило, что stability в results.json)."""
    from pipeline.build import STABILITY_D, STABLE_NEAR_M

    top = {d: _top(greedy_by[("count", d)]) for d in (200, *STABILITY_D, 500)}
    stable = {s: sum(_found(built, s, top[d]) for d in STABILITY_D) for s in top[300]}
    lines = [f"Правило: точка из топ-20 при 300 м «найдена» при пороге d, если в топ-20 при d есть точка той же "
             f"площадки или точка ближе {STABLE_NEAR_M:.0f} м. stable — при скольких порогах из "
             f"{', '.join(map(str, STABILITY_D))} м она найдена (300 м считается всегда).", "",
             "| № | Точка | Широта | Долгота | Тип, участок м² | Спутник | suit | 200 м | 250 м | 350 м | 500 м "
             "| stable |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    from pipeline.build import to_lonlat

    suits = built.point_suits or [None] * len(built.points)
    checks = built.checks or {}
    for number, s in enumerate(top[300], start=1):
        site = built.sites[built.points[s].site]
        lon, lat = to_lonlat(built.points[s].geom).coords[0]
        marks = " | ".join("да" if _found(built, s, top[d]) else "—" for d in (200, 250, 350, 500))
        suit = "—" if suits[s] is None else _f(suits[s])
        verdict = checks[s]["verdict"] if s in checks else "не проверена"
        lines.append(f"| {number} | {s} | {lat:.5f} | {lon:.5f} | {site.kind} {site.area_m2} | {verdict} | {suit} "
                     f"| {marks} | {stable[s]} |")
    counts = {k: sum(1 for v in stable.values() if v == k) for k in (3, 2, 1)}
    first10 = top[300][:10]
    lines += ["", f"Из {len(top[300])} точек: stable = 3 — {counts[3]}, 2 — {counts[2]}, 1 — {counts[1]}. "
              f"Среди первых 10: stable = 3 — {sum(stable[s] == 3 for s in first10)}, "
              f"2 — {sum(stable[s] == 2 for s in first10)}, 1 — {sum(stable[s] == 1 for s in first10)}."]
    for d in (200, 500):
        lines.append(f"- Для сравнения: точек топ-20 при 300 м, найденных в топ-20 при {d} м, — "
                     f"{sum(_found(built, s, top[d]) for s in top[300])} из {len(top[300])}; "
                     f"из первых 10 в первых 10 при {d} м — {sum(_found(built, s, top[d][:10]) for s in first10)}.")
    for d in (250, 350):
        lines.append(f"- Первые 10 при 300 м, найденные в первых 10 при {d} м: "
                     f"{sum(_found(built, s, top[d][:10]) for s in first10)} из 10.")
    return lines, stable


def _weights_overlap(built, greedy_by: dict) -> list[str]:
    """Одни ли и те же точки выбирают три веса при 300 м (то же правило «площадка или ближе 150 м»)."""
    lines = ["| Вес A | Вес B | Первые 10 A, найденные в первых 10 B | Топ-20 A, найденные в топ-20 B |",
             "|---|---|---|---|"]
    names = [w for w in WEIGHT_NAMES if ("quality" != w or ("quality", 300) in greedy_by)]
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            ta, tb = _top(greedy_by[(a, 300)]), _top(greedy_by[(b, 300)])
            lines.append(f"| {WEIGHT_NAMES[a]} | {WEIGHT_NAMES[b]} | "
                         f"{sum(_found(built, s, tb[:10]) for s in ta[:10])} из {min(10, len(ta))} | "
                         f"{sum(_found(built, s, tb) for s in ta)} из {len(ta)} |")
    return lines


def _suit_section(built, greedy_by: dict) -> list[str]:
    """Пригодность клеток, где стоят выбранные точки, против всех точек-кандидатов."""
    import statistics

    suits = built.point_suits
    if not suits or any(v is None for v in suits):
        return ["Модели нет (suitability.json не найден) — раздел пропущен."]
    lines = ["| Набор точек | Точек | suit: медиана | среднее |", "|---|---|---|---|",
             f"| все точки посадки | {len(suits)} | {_f(statistics.median(suits))} | {_f(statistics.fmean(suits))} |"]
    for weight in WEIGHT_NAMES:
        steps = greedy_by.get((weight, 300))
        if steps is None:
            continue
        values = [suits[s] for s in _top(steps)]
        lines.append(f"| топ-20 при 300 м, вес {WEIGHT_NAMES[weight]} | {len(values)} | "
                     f"{_f(statistics.median(values))} | {_f(statistics.fmean(values))} |")
    return lines


def _key(lat: float, lon: float) -> str:
    from pipeline.geocode import key_of
    return key_of(lon, lat)


def _point_label(built, s: int) -> tuple:
    from pipeline.build import to_lonlat

    point = built.points[s]
    site = built.sites[point.site]
    lon, lat = to_lonlat(point.geom).coords[0]  # те же округлённые координаты, что в sites.geojson
    parts = sum(1 for p in built.points if p.site == point.site)
    return point, site, lat, lon, parts


def render_report(built, geocoded: dict | None = None, n: int = N_MAX, runs: int = 100, seed: int = 20261130,
                  cache_dir=None) -> str:
    from datetime import datetime, timedelta, timezone

    from pipeline.config import SNAPSHOT_DIR

    cache_dir = SNAPSHOT_DIR if cache_dir is None else cache_dir
    net = built.network("sparse")
    has_quality = built.has_quality()
    lines = [
        "<!-- сгенерировано: python -m pipeline.report_optimizer -->",
        f"Прогон: {datetime.now(timezone(timedelta(hours=5))):%Y-%m-%d %H:%M} UTC+5. "
        f"Снимки OSM: зелёные зоны {built.green_snapshot}, площадки {built.sites_snapshot}, "
        f"здания и дороги {built.obstacles_snapshot}. "
        f"Пятен {len(built.patches)}, площадок {len(built.sites)}, точек посадки {len(built.points)}. "
        f"Случайная база — {runs} прогонов, зерно {seed}. Отбраковано полевой проверкой: {len(built.blocked())}.",
        "", "## Индекс при бюджете N точек посадки (вес по числу пятен, без нацпарка)",
        "Компоненты считаются без главного пятна нацпарка; в скобках — сколько их с нацпарком. "
        "Жадный с цепочками — отдельный прогон с бюджетом ровно N точек (как в браузере); "
        "у остальных один ход — одна точка, поэтому их N первых шагов и есть бюджет N.",
    ]
    table, details = _main_table(net, "count", runs, seed, n)
    lines += table
    lines += ["", "Сортировка: сколько компонент можно присоединить одной точкой к крупнейшей — "
              + ", ".join(f"при {d} м {details[d][4]}" for d in ALL_D) + ".", ""]
    greedy_by = {("count", d): details[d][1] for d in ALL_D}
    greedy_by.update({("budget", "count", d): details[d][6] for d in ALL_D})

    lines += ["## Как менялась модель точек (по числу пятен, бюджет N точек)",
              "Каждая строка добавляет одно правило к предыдущей. Последняя — то, что сейчас в results.json "
              "и на карте. «bad-точек на тех же местах» — сколько точек, признанных непригодными по спутнику "
              "(data/field_check.json), всё ещё стоят ровно там же (ключ — координаты с 5 знаками) и не исключены.",
              f"Блокеры у площадок: {built.blocker_counts}; газонов-островков: "
              f"{ {w: sum(1 for v in (built.islands or {}).values() if v == w) for w in ('у магистрали', 'в кольце', 'среди дорог')} }; "
              f"препятствия: {built.obstacle_counts}.", ""]
    lines += _history_table(built, cache_dir, n)

    lines += ["", "## Вес по площади (без нацпарка)"]
    area_table, area_details = _main_table(net, "area", runs, seed, n)
    lines += area_table
    greedy_by.update({("area", d): area_details[d][1] for d in ALL_D})
    greedy_by.update({("budget", "area", d): area_details[d][6] for d in ALL_D})
    if has_quality:
        lines += ["", "## Вес «площадь × пригодность» (quality, без нацпарка)",
                  "Вес пятна = area_m2 × suit (suit — из модели, как в patches.geojson)."]
        quality_table, quality_details = _main_table(net, "quality", runs, seed, n)
        lines += quality_table
        greedy_by.update({("quality", d): quality_details[d][1] for d in ALL_D})
        greedy_by.update({("budget", "quality", d): quality_details[d][6] for d in ALL_D})

    lines += ["", "## EC — эквивалентная связная площадь (га, без нацпарка)",
              "EC = √(Σ площадь_компоненты²). Считается по площадям при любом весе выбора; точки — жадный выбор "
              "с цепочками этого веса.", ""]
    lines += _ec_table(net, greedy_by, n)

    lines += ["", "## Устойчивость к порогу: топ-20 при 300 м (по числу пятен)"]
    stability_lines, stable = _stability_section(built, greedy_by)
    lines += stability_lines

    lines += ["", "## Одни ли точки при разных весах (300 м)",
              "Правило совпадения то же: та же площадка или ближе 150 м.", ""]
    lines += _weights_overlap(built, greedy_by)

    lines += ["", "## Пригодность клеток под выбранными точками (300 м)"]
    lines += _suit_section(built, greedy_by)

    lines += ["", "## Разрывы, которые нельзя закрыть клумбой (results.json → unbridgeable)",
              "Группа не меньше 10 пятен, до главной группы не дальше 2·d, но не присоединяется, даже если засадить "
              "все точки-кандидаты: на разрыве нет пригодного места. Тут нужна не клумба, а озеленение улицы.", "",
              "| d, м | Пятен в группе | Площадь, га | Разрыв, м | Середина (широта, долгота) |", "|---|---|---|---|---|"]
    from pipeline.build import unbridgeable

    for d in ALL_D:
        for gap in unbridgeable(built, net, d):
            lines.append(f"| {d} | {gap['patches']} | {gap['area_ha']:.1f} | {gap['gap_m']} "
                         f"| {gap['mid'][1]:.5f}, {gap['mid'][0]:.5f} |")

    parts_net = built.network("sparse", all_np_parts=True)
    part_ids = sorted(parts_net.excluded())
    part_desc = ", ".join(f"id {i} — {built.patches[i].area_m2 / 10_000:.0f} га" for i in part_ids)
    lines += ["", "## Без всех частей нацпарка (по числу пятен)",
              f"Исключены пятна с именем нацпарка: {part_desc}.", ""]
    parts_table, _ = _main_table(parts_net, "count", runs, seed, n, REPORT_D)
    lines += parts_table

    lines += ["", "## Цепочки (по числу пятен, без нацпарка)",
              "| d, м | Шагов всего | Из них цепочек | Точек в цепочках | Прирост от шагов-цепочек "
              "| Цепочек, где ни одна точка одна ничего не соединяет | С цепочками − без, N=10 | N=20 |",
              "|---|---|---|---|---|---|---|---|"]
    for d in ALL_D:
        before, with_chains, singles = details[d][:3]
        chain_steps = [s for s in with_chains if s.chain]
        prev = {s.step: (with_chains[s.step - 2].index if s.step > 1 else before) for s in with_chains}
        lines.append(
            f"| {d} | {len(with_chains)} | {len(chain_steps)} | {sum(len(s.sites) for s in chain_steps)} "
            f"| {_f(sum(s.index - prev[s.step] for s in chain_steps))} "
            f"| {sum(1 for s in chain_steps if s.alone_gain == 0)} "
            f"| {_f(details[d][6][10][1] - index_after(singles, 10, before))} "
            f"| {_f(details[d][6][20][1] - index_after(singles, 20, before))} |")

    lines += ["", "## Похоже ли на сортировку",
              "| d, м | Вариант | Шагов | Шагов, где присоединили больше, чем на прошлом | Шагов, где слились 3+ группы |",
              "|---|---|---|---|---|"]
    for d in ALL_D:
        _, with_chains, singles, sort_steps = details[d][:4]
        for name, steps in (("с цепочками", with_chains), ("без цепочек", singles), ("сортировка", sort_steps)):
            rises, multi = _sort_like(steps)
            lines.append(f"| {d} | {name} | {len(steps)} | {rises} | {multi} |")

    lines += ["", "## Две точки одного участка",
              "Сколько раз жадный выбирал точку участка, где точка уже выбрана раньше (каждая такая точка "
              "дала положительный прирост, иначе её бы не взяли):"]
    for d in REPORT_D:
        seen, repeats = set(), 0
        for step in details[d][1]:
            for s in step.sites:
                repeats += built.points[s].site in seen
                seen.add(built.points[s].site)
        lines.append(f"- {d} м: {repeats} из {sum(len(s.sites) for s in details[d][1])} точек.")

    lines += ["", "## Первые 10 точек при d = 300 м", "| № | Шаг | Тип | Название | Адрес | Точка участка "
              "| Участок, м² | suit | stable | Широта | Долгота | OSM |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    rows = [(step.step, s) for step in details[300][1] for s in step.sites][:10]
    for number, (step_no, s) in enumerate(rows, start=1):
        point, site, lat, lon, parts = _point_label(built, s)
        address = site.address or (geocoded or {}).get(_key(lat, lon))
        source = "OSM" if site.address else ("Nominatim" if address else "")
        suit = "—" if not built.point_suits or built.point_suits[s] is None else _f(built.point_suits[s])
        lines.append(f"| {number} | {step_no} | {site.kind} | {site.name or '—'} | {address or '—'} {source} "
                     f"| {point.part + 1} из {parts} | {site.area_m2} | {suit} | {stable.get(s, '—')} "
                     f"| {lat:.5f} | {lon:.5f} "
                     f"| [{site.osm}](https://www.openstreetmap.org/{site.osm}) |")

    for d in REPORT_D:
        before, with_chains = details[d][:2]
        lines += ["", f"## Шаги жадного выбора, d = {d} м",
                  "| Шаг | Точек | Точки (тип, участок м², OSM) | Слитые группы, пятен | Прирост | Индекс | EC, га "
                  "| Цепочка | Лучшая одна из цепочки, прирост Σw² |", "|---|---|---|---|---|---|---|---|---|"]
        previous = before
        for s in with_chains:
            names = "; ".join(f"{built.sites[built.points[i].site].kind} {built.sites[built.points[i].site].area_m2} "
                              f"({built.sites[built.points[i].site].osm})" for i in s.sites)
            alone = f"{s.alone_gain:.0f}" if s.chain else "—"
            lines.append(f"| {s.step} | {s.n_sites} | {names} | {' + '.join(map(str, s.groups))} "
                         f"| {_f(s.index - previous)} | {_f(s.index)} | {s.ec_ha:.0f} | {'да' if s.chain else ''} "
                         f"| {alone} |")
            previous = s.index

    full_net = built.network("full")
    full_steps, full_20, _ = budget_run(full_net, 300, 20)
    lines += ["", "## Проверка: цепочки по полному списку пар ss (без прореживания), d = 300 м",
              f"Индекс при бюджете N=10: {_f(budget_run(full_net, 300, 10)[1])}, при N=20: {_f(full_20)} "
              f"(с прореживанием: {_f(details[300][6][10][1])} и {_f(details[300][6][20][1])}); "
              f"шагов-цепочек при N=20: {sum(1 for s in full_steps if s.chain)}."]

    probe_steps, candidates, probe_patches, labels, probe_before = _probe_steps()
    lines += ["", "## Гипотеза из разбора (раздел 9, п. 10): шаги пробы 8.3",
              "Проба: середины разрывов, «Среда» без нацпарка, 300 м, по числу пятен.",
              "| Шаг | Слитые группы, пятен | Компонент у кандидата | Прирост | Индекс |", "|---|---|---|---|---|"]
    previous, gains = probe_before, []
    for number, step in enumerate(probe_steps, start=1):
        gains.append(step.index_after - previous)
        lines.append(f"| {number} | {' + '.join(map(str, step.group_sizes))} | {len(candidates[step.candidate].links)} "
                     f"| {_f(step.index_after - previous)} | {_f(step.index_after)} |")
        previous = step.index_after
    jump = max(range(10, len(probe_steps)), key=lambda i: gains[i])  # самый большой шаг среди 11–20
    links = candidates[probe_steps[jump].candidate].links
    sizes = {label: labels.count(label) for label in links}
    joined_label = min(links, key=lambda label: (sizes[label] != probe_steps[jump].group_sizes[-1], label))
    target = {_geom_key(probe_patches[i]) for i, label in enumerate(labels) if label == joined_label}
    def when(steps: Sequence[StepResult]) -> str:
        step = _first_step_reaching(built, net, steps, 300, target)
        if step is None:
            return "не присоединяется за 20 точек"
        return f"на шаге {step} (потрачено точек: {steps[step - 1].n_sites})"

    lines += ["", f"Самый большой прирост среди шагов 11–20 пробы — шаг {jump + 1}: присоединена компонента "
              f"из {len(target)} пятен. Та же компонента (те же пятна) у нас: жадный с цепочками — "
              f"{when(details[300][1])}; жадный без цепочек — {when(details[300][2])}; "
              f"сортировка — {when(details[300][3])}."]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    import sys
    from pathlib import Path

    from pipeline.build import attach, build_network
    from pipeline.config import SNAPSHOT_DIR

    parser = argparse.ArgumentParser(description="Отчёт об оптимизаторе для docs/evals/optimizer.md.")
    parser.add_argument("--cache-dir", default=str(SNAPSHOT_DIR))
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    from pipeline import geocode

    cache_dir = Path(args.cache_dir)
    print(render_report(attach(build_network(cache_dir)), geocode.addresses(geocode.load_cache(cache_dir)),
                        cache_dir=cache_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
