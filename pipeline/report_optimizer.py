"""Отчёт об оптимизаторе для docs/evals/optimizer.md: замеры, базы для сравнения, проверки гипотез.

Запуск:  python -m pipeline.report_optimizer --cache-dir data/snapshot
Сам оптимизатор — pipeline/optimizer.py; здесь только измерения поверх него.
"""
from __future__ import annotations

from typing import Sequence

from pipeline.optimizer import (
    N_MAX,
    Network,
    Placement,
    StepResult,
    before_stats,
    greedy,
    index_after,
    random_runs,
    sort_baseline,
    summarize_random,
)

REPORT_N = (5, 10, 20)
REPORT_D = (200, 300, 500)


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


def unobstructed_network(built) -> tuple[Network, int]:
    """Прежняя модель точек: точка в куске площадки без проверки зданий и дорог (для сравнения)."""
    from pipeline import graph
    from pipeline.patches import np_part_ids
    from pipeline.sites import planting_points

    points = planting_points(built.sites, built.patches, 1000)
    pg, sg = [p.geom for p in built.patches], [pt.geom for pt in points]
    pp = built.full["pp"]
    park, parts = built.patches[0].id, np_part_ids(built.patches)
    sp = graph.sparse_sp(len(pg), pp, graph.edges_between(sg, pg, 1000), park, parts)
    ss = graph.sparse_ss(len(pg), pp, sp, graph.edges_within(sg, 1000), park, parts)
    return Network(patch_area=[p.area_m2 for p in built.patches], site_area=[pt.part_m2 for pt in points],
                   pp=built.sparse["pp"], sp=sp, ss=ss, np_id=park), len(points)


def _main_table(net: Network, weight: str, runs: int, seed: int, n: int) -> tuple[list[str], dict]:
    lines = ["| d, м | Компонент | N | До | Жадный с цепочками | Жадный без цепочек | Сортировка | "
             "Случайный: медиана [p10; p90] |", "|---|---|---|---|---|---|---|---|"]
    details = {}
    for d in REPORT_D:
        before, components = before_stats(net, d, weight)
        with_chains = greedy(net, d, n, weight)
        singles = greedy(net, d, n, weight, max_chain=1)
        sort_steps, bridgeable = sort_baseline(net, d, n, weight)
        rnd = summarize_random(random_runs(net, d, n, runs, seed, weight))
        details[d] = (before, with_chains, singles, sort_steps, bridgeable, rnd)
        for k in REPORT_N:
            r = rnd[k]
            lines.append(
                f"| {d} | {components} | {k} | {_f(before)} | {_f(index_after(with_chains, k, before))} "
                f"| {_f(index_after(singles, k, before))} | {_f(index_after(sort_steps, k, before))} "
                f"| {_f(r['median'])} [{_f(r['p10'])}; {_f(r['p90'])}] |")
    return lines, details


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


def render_report(built, geocoded: dict | None = None, n: int = N_MAX, runs: int = 100, seed: int = 20261130) -> str:
    import time
    from datetime import datetime, timedelta, timezone

    started = time.perf_counter()
    net = built.network("sparse")
    lines = [
        "<!-- сгенерировано: python -m pipeline.report_optimizer --cache-dir data/snapshot -->",
        f"Прогон: {datetime.now(timezone(timedelta(hours=5))):%Y-%m-%d %H:%M} UTC+5. "
        f"Снимки OSM: зелёные зоны {built.green_snapshot}, площадки {built.sites_snapshot}, "
        f"здания и дороги {built.obstacles_snapshot}. "
        f"Пятен {len(built.patches)}, площадок {len(built.sites)}, точек посадки {len(built.points)}. "
        f"Случайная база — {runs} прогонов, зерно {seed}.",
        "", "## Индекс при N точках посадки (вес по числу пятен, без нацпарка)",
    ]
    table, details = _main_table(net, "count", runs, seed, n)
    lines += table
    lines += ["", "Сортировка: сколько компонент можно присоединить одной точкой к крупнейшей — "
              + ", ".join(f"при {d} м {details[d][4]}" for d in REPORT_D) + ".", ""]

    # Сравнение с прежней моделью «площадка целиком»
    poly = polygon_network(built)
    lines += ["## Точки посадки против модели «площадка целиком» (по числу пятен)",
              "| d, м | N | Площадка целиком | Точки посадки | Разница |", "|---|---|---|---|---|"]
    for d in REPORT_D:
        before = details[d][0]
        old = greedy(poly, d, n)
        for k in REPORT_N:
            a, b = index_after(old, k, before), index_after(details[d][1], k, before)
            lines.append(f"| {d} | {k} | {_f(a)} | {_f(b)} | {_f(b - a)} |")

    loose, loose_count = unobstructed_network(built)
    lines += ["", "## Точки на свободном месте против точек без проверки зданий и дорог (по числу пятен)",
              f"Точек без проверки: {loose_count}, на свободном месте: {len(built.points)}. "
              f"Препятствий в снимке: {built.obstacle_counts}.", "",
              "| d, м | N | Без проверки | На свободном месте | Разница |", "|---|---|---|---|---|"]
    for d in REPORT_D:
        before = details[d][0]
        old = greedy(loose, d, n)
        for k in REPORT_N:
            a, b = index_after(old, k, before), index_after(details[d][1], k, before)
            lines.append(f"| {d} | {k} | {_f(a)} | {_f(b)} | {_f(b - a)} |")

    lines += ["", "## Вес по площади (без нацпарка)"]
    area_table, area_details = _main_table(net, "area", runs, seed, n)
    lines += area_table

    parts_net = built.network("sparse", all_np_parts=True)
    part_ids = sorted(parts_net.excluded())
    part_desc = ", ".join(f"id {i} — {built.patches[i].area_m2 / 10_000:.0f} га" for i in part_ids)
    lines += ["", "## Без всех частей нацпарка (по числу пятен)",
              f"Исключены пятна с именем нацпарка: {part_desc}.", ""]
    parts_table, parts_details = _main_table(parts_net, "count", runs, seed, n)
    lines += parts_table

    lines += ["", "## Цепочки (по числу пятен, без нацпарка)",
              "| d, м | Шагов всего | Из них цепочек | Точек в цепочках | Прирост от шагов-цепочек "
              "| Цепочек, где ни одна точка одна ничего не соединяет | С цепочками − без, N=10 | N=20 |",
              "|---|---|---|---|---|---|---|---|"]
    for d in REPORT_D:
        before, with_chains, singles = details[d][:3]
        chain_steps = [s for s in with_chains if s.chain]
        prev = {s.step: (with_chains[s.step - 2].index if s.step > 1 else before) for s in with_chains}
        lines.append(
            f"| {d} | {len(with_chains)} | {len(chain_steps)} | {sum(len(s.sites) for s in chain_steps)} "
            f"| {_f(sum(s.index - prev[s.step] for s in chain_steps))} "
            f"| {sum(1 for s in chain_steps if s.alone_gain == 0)} "
            f"| {_f(index_after(with_chains, 10, before) - index_after(singles, 10, before))} "
            f"| {_f(index_after(with_chains, 20, before) - index_after(singles, 20, before))} |")

    lines += ["", "## Похоже ли на сортировку",
              "| d, м | Вариант | Шагов | Шагов, где присоединили больше, чем на прошлом | Шагов, где слились 3+ группы |",
              "|---|---|---|---|---|"]
    for d in REPORT_D:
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
              "| Участок, м² | Широта | Долгота | OSM |", "|---|---|---|---|---|---|---|---|---|---|"]
    rows = [(step.step, s) for step in details[300][1] for s in step.sites][:10]
    for number, (step_no, s) in enumerate(rows, start=1):
        point, site, lat, lon, parts = _point_label(built, s)
        address = site.address or (geocoded or {}).get(_key(lat, lon))
        source = "OSM" if site.address else ("Nominatim" if address else "")
        lines.append(f"| {number} | {step_no} | {site.kind} | {site.name or '—'} | {address or '—'} {source} "
                     f"| {point.part + 1} из {parts} | {site.area_m2} | {lat:.5f} | {lon:.5f} "
                     f"| [{site.osm}](https://www.openstreetmap.org/{site.osm}) |")

    for d in REPORT_D:
        before, with_chains = details[d][:2]
        lines += ["", f"## Шаги жадного выбора, d = {d} м",
                  "| Шаг | Точек | Точки (тип, участок м², OSM) | Слитые группы, пятен | Прирост | Индекс | Цепочка "
                  "| Лучшая одна из цепочки, прирост Σw² |", "|---|---|---|---|---|---|---|---|"]
        previous = before
        for s in with_chains:
            names = "; ".join(f"{built.sites[built.points[i].site].kind} {built.sites[built.points[i].site].area_m2} "
                              f"({built.sites[built.points[i].site].osm})" for i in s.sites)
            alone = f"{s.alone_gain:.0f}" if s.chain else "—"
            lines.append(f"| {s.step} | {s.n_sites} | {names} | {' + '.join(map(str, s.groups))} "
                         f"| {_f(s.index - previous)} | {_f(s.index)} | {'да' if s.chain else ''} | {alone} |")
            previous = s.index

    full_steps = greedy(built.network("full"), 300, n)
    lines += ["", "## Проверка: цепочки по полному списку пар ss (без прореживания), d = 300 м",
              f"Индекс при N=10: {_f(index_after(full_steps, 10, details[300][0]))}, при N=20: "
              f"{_f(index_after(full_steps, 20, details[300][0]))}; шагов-цепочек {sum(1 for s in full_steps if s.chain)}."]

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
    lines += ["", f"Время всего отчёта: {time.perf_counter() - started:.0f} с."]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    import sys
    from pathlib import Path

    from pipeline.build import build_network
    from pipeline.config import RAW_DIR

    parser = argparse.ArgumentParser(description="Отчёт об оптимизаторе для docs/evals/optimizer.md.")
    parser.add_argument("--cache-dir", default=str(RAW_DIR))
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    from pipeline import geocode

    cache_dir = Path(args.cache_dir)
    print(render_report(build_network(cache_dir), geocode.addresses(geocode.load_cache(cache_dir))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
