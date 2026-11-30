"""Оптимизатор: какие площадки засадить, чтобы сильнее всего поднять индекс связности.

Модель (docs/DATA-CONTRACT.md):
- узлы — пятна «Среды» (вес 1 или площадь) и площадки (вес 0: площадка только соединяет);
- при пороге d выбранная площадка соединяет все пятна и выбранные площадки в пределах d;
- индекс = Σ wᶜ² / (Σ w)² по компонентам; нацпарк по умолчанию не учитываем.

Жадный выбор: на каждом шаге берём ход с наибольшим приростом индекса НА ОДНУ площадку.
Ход — одна площадка или цепочка из 2–3 площадок, связанных друг с другом (ss ≤ d).
Цепочка закрывает разрыв, который одна площадка не перекрывает: каждая её часть по отдельности
ничего не соединяет. Прирост цепочки делим на её длину, чтобы честно сравнить с одиночными.

Ничья (одинаковый прирост на площадку): меньше площадок → больше суммарная площадь → меньшие id.
"""
from __future__ import annotations

import random
import statistics
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from typing import Iterable, Mapping, Sequence

from pipeline.graph import Edge, UnionFind, index_of, patch_weights

MAX_CHAIN = 3
N_MAX = 20


@dataclass(frozen=True)
class Network:
    """Всё, что нужно оптимизатору: площади и рёбра (те же, что в edges.json).

    «Площадка» s здесь — точка посадки из sites.geojson (pipeline/sites.py: planting_points),
    site_area — площадь куска участка, который она представляет (для ничьих).
    """
    patch_area: Sequence[int]
    site_area: Sequence[int]
    pp: Sequence[Edge]
    sp: Sequence[Edge]
    ss: Sequence[Edge]
    np_id: int | None = 0
    skip: tuple[int, ...] | None = None  # что исключать вместо нацпарка (например, все его части)

    def excluded(self) -> set[int]:
        """Пятна, которые не учитываем при exclude_np=True: по умолчанию только главное пятно нацпарка."""
        if self.skip is not None:
            return set(self.skip)
        return set() if self.np_id is None else {self.np_id}


@dataclass(frozen=True)
class Move:
    sites: tuple[int, ...]  # одна площадка или цепочка по порядку
    gain: float  # прирост Σ wᶜ² (до деления на квадрат общего веса)


@dataclass(frozen=True)
class StepResult:
    step: int
    sites: tuple[int, ...]
    index: float
    joined: int  # сколько пятен получили связь с более крупной группой
    groups: tuple[int, ...]  # размеры (в пятнах) слитых групп, по убыванию
    chain: bool
    n_sites: int = 0  # сколько площадок потрачено к концу шага (всего)
    alone_gain: float = 0.0  # лучший прирост одной площадки из цепочки, если поставить её одну


class Placement:
    """Состояние сети при пороге d: компоненты пятен плюс уже выбранные площадки."""

    def __init__(self, net: Network, d: float, weight: str = "count", exclude_np: bool = True):
        self.net, self.d = net, d
        self.n_patches = len(net.patch_area)
        skip = net.excluded() if exclude_np else set()
        weights = patch_weights(net.patch_area, weight, skip) + [0.0] * len(net.site_area)
        sizes = [0 if i in skip else 1 for i in range(self.n_patches)] + [0] * len(net.site_area)
        self.uf = UnionFind(weights, sizes)
        for i, j, dist in net.pp:
            if dist <= d and i not in skip and j not in skip:
                self.uf.union(i, j)
        self.reach: list[list[int]] = [[] for _ in net.site_area]  # пятна в пределах d от площадки
        for s, i, dist in net.sp:
            if dist <= d and i not in skip:
                self.reach[s].append(i)
        self.near: list[list[int]] = [[] for _ in net.site_area]  # площадки в пределах d
        for s, t, dist in net.ss:
            if dist <= d:
                self.near[s].append(t)
                self.near[t].append(s)
        self.counted = [i for i in range(self.n_patches) if i not in skip]  # учтённые пятна
        self.chosen: list[int] = []
        self._chosen_set: set[int] = set()
        self.total = sum(weights)
        self.sumsq = sum(self.uf.weight[r] ** 2 for r in self.patch_roots())

    def patch_roots(self) -> set[int]:
        """Корни компонент, в которых есть учтённые пятна."""
        return {self.uf.find(i) for i in self.counted}

    def index(self) -> float:
        return self.sumsq / (self.total * self.total)

    def components(self) -> int:
        """Число компонент среди учтённых пятен."""
        return len(self.patch_roots())

    def site_node(self, s: int) -> int:
        return self.n_patches + s

    def roots(self, sites: Iterable[int]) -> frozenset[int]:
        """Группы, до которых достают площадки: пятна в пределах d и уже выбранные площадки рядом."""
        found = set()
        for s in sites:
            found.update(self.uf.find(i) for i in self.reach[s])
            found.update(self.uf.find(self.site_node(t)) for t in self.near[s] if t in self._chosen_set)
        return frozenset(found)

    def gain(self, roots: Iterable[int]) -> float:
        """На сколько вырастет Σ wᶜ², если слить группы roots в одну."""
        weights = [self.uf.weight[r] for r in roots]
        return sum(weights) ** 2 - sum(w * w for w in weights)

    def group_sizes(self, roots: Iterable[int]) -> tuple[int, ...]:
        return tuple(sorted((self.uf.size[r] for r in roots), reverse=True))

    def add(self, sites: Sequence[int]) -> frozenset[int]:
        """Ставит площадки (цепочка должна быть связной) и сливает группы. Возвращает слитые группы."""
        roots = self.roots(sites)
        self.sumsq += self.gain(roots)
        nodes = [*roots, *(self.site_node(s) for s in sites)]
        for node in nodes[1:]:
            self.uf.union(nodes[0], node)
        self.chosen.extend(sites)
        self._chosen_set.update(sites)
        return roots


def _key(move: Move, area: Sequence[int]):
    """Порядок ходов: прирост на площадку, потом меньше площадок, больше площадь, меньшие id."""
    k = len(move.sites)
    return Fraction(move.gain) / k, -k, sum(area[s] for s in move.sites), tuple(-s for s in sorted(move.sites))


def candidate_moves(state: Placement, max_chain: int = MAX_CHAIN) -> list[Move]:
    """Все ходы, которые стоит сравнить на этом шаге (с отсечением заведомо худших цепочек)."""
    area = state.net.site_area
    free = [s for s in range(len(area)) if s not in state._chosen_set]
    reach = {s: state.roots([s]) for s in free}
    moves = [Move((s,), state.gain(reach[s])) for s in free if len(reach[s]) >= 2]
    if max_chain < 2:
        return moves
    best = max((m.gain for m in moves), default=0.0)  # лучший прирост на площадку среди одиночных
    # Цепочка из двух: соседние площадки, каждая добавляет свою группу (иначе хватит одной).
    for s in free:
        for t in state.near[s]:
            if t <= s or t in state._chosen_set:
                continue
            a, b = reach[s], reach[t]
            if a and b and not a <= b and not b <= a:
                moves.append(Move((s, t), state.gain(a | b)))
    best = max([best, *(m.gain / len(m.sites) for m in moves)])
    if max_chain < 3:
        return moves
    # Цепочка из трёх s–m–u: m посередине. Для каждой «подписи» (набора групп) соседа берём одного
    # представителя — прирост зависит только от групп. Отсекаем m, если даже слияние всех групп
    # его соседей даёт на площадку не больше лучшего уже найденного.
    for m in free:
        reps: dict[frozenset, int] = {}
        for t in state.near[m]:
            if t in state._chosen_set or not reach[t]:
                continue
            sig = reach[t]
            if sig not in reps or (area[t], -t) > (area[reps[sig]], -reps[sig]):
                reps[sig] = t
        if len(reps) < 2:
            continue
        everything = reach[m].union(*reps)
        if state.gain(everything) / 3 <= best:
            continue
        for sig_a, sig_b in combinations(sorted(reps, key=lambda sig: reps[sig]), 2):
            s, u = reps[sig_a], reps[sig_b]
            moves.append(Move((s, m, u), state.gain(reach[m] | sig_a | sig_b)))
    return moves


def greedy(net: Network, d: float, n: int = N_MAX, weight: str = "count", exclude_np: bool = True,
           max_chain: int = MAX_CHAIN) -> list[StepResult]:
    """Жадный выбор, пока не потратим n площадок (цепочка тратит 2–3).

    Останавливается раньше, если ни один ход ничего не соединяет.
    """
    state = Placement(net, d, weight, exclude_np)
    steps: list[StepResult] = []
    used = 0
    while used < n:
        moves = [m for m in candidate_moves(state, min(max_chain, n - used)) if m.gain > 0]
        if not moves:
            break
        move = max(moves, key=lambda m: _key(m, net.site_area))
        roots = state.roots(move.sites)
        sizes = state.group_sizes(roots)
        alone = max(state.gain(state.roots([s])) for s in move.sites) if len(move.sites) > 1 else move.gain
        state.add(move.sites)
        used += len(move.sites)
        steps.append(StepResult(step=len(steps) + 1, sites=move.sites, index=state.index(),
                                joined=sum(sizes) - max(sizes), groups=sizes, chain=len(move.sites) > 1,
                                n_sites=used, alone_gain=alone))
    return steps


def index_after(steps: Sequence[StepResult], n_sites: int, before: float) -> float:
    """Индекс после шагов, которые вместе тратят не больше n_sites площадок."""
    done = [step.index for step in steps if step.n_sites <= n_sites]
    return done[-1] if done else before


def touching_sites(net: Network, d: float, exclude_np: bool = True) -> list[int]:
    """Площадки, у которых есть хотя бы одно пятно в пределах d: из них берёт случайная база."""
    skip = net.excluded() if exclude_np else set()
    return sorted({s for s, i, dist in net.sp if dist <= d and i not in skip})


def random_runs(net: Network, d: float, n: int = N_MAX, runs: int = 100, seed: int = 20261130,
                weight: str = "count", exclude_np: bool = True) -> list[list[float]]:
    """runs случайных размещений: индекс после 1..n площадок (первые k из случайной выборки n)."""
    pool = touching_sites(net, d, exclude_np)
    rng = random.Random(seed)
    curves = []
    for _ in range(runs):
        picked = rng.sample(pool, min(n, len(pool)))
        state = Placement(net, d, weight, exclude_np)
        curve = []
        for s in picked:
            state.add([s])
            curve.append(state.index())
        curves.append(curve)
    return curves


def summarize_random(curves: Sequence[Sequence[float]]) -> dict[int, dict[str, float]]:
    """Медиана, 10-й и 90-й процентили индекса для каждого N."""
    summary = {}
    for k in range(1, max(len(c) for c in curves) + 1):
        values = [c[k - 1] for c in curves if len(c) >= k]
        deciles = statistics.quantiles(values, n=10, method="inclusive")
        summary[k] = {"median": statistics.median(values), "p10": deciles[0], "p90": deciles[-1]}
    return summary


def sort_baseline(net: Network, d: float, n: int = N_MAX, weight: str = "count",
                  exclude_np: bool = True) -> tuple[list[StepResult], int]:
    """База «сортировка»: соседние группы по убыванию веса, к каждой — одна площадка-мост до главной.

    Для каждой компоненты берём площадку, которая достаёт и до неё, и до крупнейшей (по весу) компоненты
    (из таких — самую большую по площади). Ставим их по убыванию веса компоненты
    (вес count — число пятен, area — площадь).
    Возвращает шаги и сколько компонент вообще можно так присоединить.
    """
    state = Placement(net, d, weight, exclude_np)
    roots = {s: state.roots([s]) for s in range(len(net.site_area))}
    sizes = {r: state.uf.weight[r] for sig in roots.values() for r in sig}
    main = max(state.patch_roots(), key=lambda r: (state.uf.weight[r], -r))
    bridge: dict[int, int] = {}
    for s, sig in roots.items():
        if main not in sig:
            continue
        for r in sig - {main}:
            if r not in bridge or (net.site_area[s], -s) > (net.site_area[bridge[r]], -bridge[r]):
                bridge[r] = s
    order = sorted(bridge, key=lambda r: (-sizes[r], r))
    steps = []
    for number, r in enumerate(order[:n], start=1):
        s = bridge[r]
        merged = state.roots([s])
        group = state.group_sizes(merged)
        state.add([s])
        steps.append(StepResult(step=number, sites=(s,), index=state.index(),
                                joined=sum(group) - max(group) if group else 0, groups=group, chain=False,
                                n_sites=number))
    return steps, len(bridge)


def before_stats(net: Network, d: float, weight: str = "count", exclude_np: bool = True) -> tuple[float, int]:
    state = Placement(net, d, weight, exclude_np)
    return state.index(), state.components()


def scenario(net: Network, d: float, n: int = N_MAX, runs: int = 100, seed: int = 20261130,
             weight: str = "count") -> dict:
    """Один сценарий для results.json: до, жадный, случайная база, сортировка."""
    before, components = before_stats(net, d, weight)
    steps = greedy(net, d, n, weight)
    random_summary = summarize_random(random_runs(net, d, n, runs, seed, weight))
    sort_steps, sortable = sort_baseline(net, d, n, weight)
    return {
        "before": before,
        "components": components,
        "greedy": [step_json(step) for step in steps],
        "random": {str(k): v for k, v in random_summary.items()},
        "random_runs": runs,
        "random_pool": len(touching_sites(net, d)),
        "seed": seed,
        "sort": [step_json(step) for step in sort_steps],
        "sort_bridgeable": sortable,
    }


def step_json(step: StepResult) -> Mapping:
    return {"step": step.step, "sites": list(step.sites), "n_sites": step.n_sites, "index": step.index,
            "joined": step.joined, "groups": list(step.groups), "chain": step.chain}


# ---------- Отчёт для docs/evals/optimizer.md: python -m pipeline.optimizer --cache-dir data/snapshot ----------
# Ниже — только замеры для отчёта, сам оптимизатор выше.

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
    import probe_bridges as bridges  # scripts/ уже в sys.path (pipeline/config.py)
    from pipeline import osm
    from pipeline.config import BBOX, SNAPSHOT_DIR, base

    payload = osm.load_green(SNAPSHOT_DIR)
    patches = bridges.without_largest(base.collect_patches(payload["elements"], (base.HABITAT_TAGS,), BBOX))
    labels = bridges.label_components(len(patches), base.pairs_within(patches, bridges.FLIGHT_M))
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


def _point_label(built, s: int) -> tuple:
    from pipeline.config import BBOX, base

    point = built.points[s]
    site = built.sites[point.site]
    lon, lat = base.unproject(point.geom.x, point.geom.y, BBOX)
    parts = sum(1 for p in built.points if p.site == point.site)
    return point, site, lat, lon, parts


def render_report(built, n: int = N_MAX, runs: int = 100, seed: int = 20261130) -> str:
    import time
    from datetime import datetime, timedelta, timezone

    started = time.perf_counter()
    net = built.network("sparse")
    lines = [
        "<!-- сгенерировано: python -m pipeline.optimizer --cache-dir data/snapshot -->",
        f"Прогон: {datetime.now(timezone(timedelta(hours=5))):%Y-%m-%d %H:%M} UTC+5. "
        f"Снимки OSM: зелёные зоны {built.green_snapshot}, площадки {built.sites_snapshot}. "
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
        lines.append(f"| {number} | {step_no} | {site.kind} | {site.name or '—'} | {site.address or '—'} "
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
    print(render_report(build_network(Path(args.cache_dir))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
