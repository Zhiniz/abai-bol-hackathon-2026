"""Оптимизатор: какие площадки засадить, чтобы сильнее всего поднять индекс связности.

Модель (docs/DATA-CONTRACT.md):
- узлы — пятна «Среды» (вес 1, площадь или площадь × пригодность) и площадки (вес 0: площадка
  только соединяет);
- при пороге d выбранная площадка соединяет все пятна и выбранные площадки в пределах d;
- индекс = Σ wᶜ² / (Σ w)² по компонентам; нацпарк по умолчанию не учитываем.

Жадный выбор: на каждом шаге берём ход с наибольшим приростом индекса НА ОДНУ площадку.
Ход — одна площадка или цепочка из 2–3 площадок, связанных друг с другом (ss ≤ d).
Цепочка закрывает разрыв, который одна площадка не перекрывает: каждая её часть по отдельности
ничего не соединяет. Прирост цепочки делим на её длину, чтобы честно сравнить с одиночными.

Ничья (одинаковый прирост на площадку): меньше площадок → больше суммарная площадь → меньшие id.

Точки, которые полевая проверка признала негодными (data/field_check.json, verdict "bad"),
в кандидаты не входят: Network.blocked.
"""
from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from typing import Iterable, Mapping, Sequence

from pipeline.graph import Edge, UnionFind, patch_weights

MAX_CHAIN = 3
N_MAX = 20
BUDGETS = (5, 10, 20)  # бюджеты в точках, для которых results.json хранит итог отдельного прогона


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
    patch_suit: Sequence[float | None] | None = None  # пригодность пятен (для веса quality)
    site_suit: Sequence[float | None] | None = None  # пригодность клетки каждой точки (в отчёт шагов)
    blocked: frozenset[int] = frozenset()  # точки, которые нельзя выбирать (полевая проверка: bad)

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
    ec_ha: float = 0.0  # эквивалентная связная площадь после шага, га (без нацпарка)


class Placement:
    """Состояние сети при пороге d: компоненты пятен плюс уже выбранные площадки."""

    def __init__(self, net: Network, d: float, weight: str = "count", exclude_np: bool = True):
        self.net, self.d = net, d
        self.n_patches = len(net.patch_area)
        skip = net.excluded() if exclude_np else set()
        weights = patch_weights(net.patch_area, weight, skip, net.patch_suit) + [0.0] * len(net.site_area)
        sizes = [0 if i in skip else 1 for i in range(self.n_patches)] + [0] * len(net.site_area)
        self.uf = UnionFind(weights, sizes)
        for i, j, dist in net.pp:
            if dist <= d and i not in skip and j not in skip:
                self.uf.union(i, j)
        self.reach: list[list[int]] = [[] for _ in net.site_area]  # пятна в пределах d от площадки
        blocked = net.blocked  # негодные точки ни до чего не достают — их никогда не выберут
        for s, i, dist in net.sp:
            if dist <= d and i not in skip and s not in blocked:
                self.reach[s].append(i)
        self.near: list[list[int]] = [[] for _ in net.site_area]  # площадки в пределах d
        for s, t, dist in net.ss:
            if dist <= d and s not in blocked and t not in blocked:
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

    def ec_ha(self) -> float:
        """Эквивалентная связная площадь (EC), га: √(Σ площадь_компоненты²) по учтённым пятнам.

        Не зависит от веса сценария: всегда по площадям пятен (area_m2), без исключённых (нацпарка).
        Добавление зелени её не уменьшает — в отличие от индекса, который делится на (Σ w)².
        """
        area: dict[int, int] = {}
        for i in self.counted:
            root = self.uf.find(i)
            area[root] = area.get(root, 0) + int(self.net.patch_area[i])
        return math.sqrt(sum(a * a for a in area.values())) / 10_000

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
        """На сколько вырастет Σ wᶜ², если слить группы roots в одну.

        Суммируем по корням в порядке возрастания номера — так же, как браузер: с дробными весами
        (quality) порядок сложения влияет на последние биты, а одинаковые наборы групп должны давать
        побайтно одинаковый прирост.
        """
        weights = [self.uf.weight[r] for r in sorted(roots)]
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
                                n_sites=used, alone_gain=alone, ec_ha=state.ec_ha()))
    return steps


def budget_run(net: Network, d: float, budget: int, weight: str = "count", exclude_np: bool = True,
               max_chain: int = MAX_CHAIN) -> tuple[list[StepResult], float, float]:
    """Отдельный жадный прогон с бюджетом ровно budget точек (как в браузере).

    Это не то же, что первые шаги прогона на 20: последний ход выбирается среди ходов, которые
    укладываются в остаток бюджета (например, одиночная точка вместо цепочки из двух).
    Возвращает шаги, итоговый индекс и EC (га); без шагов — индекс и EC до посадок.
    """
    steps = greedy(net, d, budget, weight, exclude_np, max_chain)
    if steps:
        return steps, steps[-1].index, steps[-1].ec_ha
    state = Placement(net, d, weight, exclude_np)
    return steps, state.index(), state.ec_ha()


def budget_json(net: Network, d: float, weight: str = "count", budgets: Sequence[int] = BUDGETS) -> dict:
    """{"N": {"index", "n_sites", "sites", "suit", "ec_ha"}} — итог отдельного прогона с бюджетом N точек."""
    out = {}
    for budget in budgets:
        steps, index, ec = budget_run(net, d, budget, weight)
        sites = [s for step in steps for s in step.sites]
        suits = net.site_suit
        out[str(budget)] = {"index": index, "n_sites": len(sites), "sites": sites,
                            "suit": [None if suits is None else suits[s] for s in sites], "ec_ha": round(ec, 2)}
    return out


def index_after(steps: Sequence[StepResult], n_sites: int, before: float) -> float:
    """Индекс после шагов, которые вместе тратят не больше n_sites площадок.

    Для жадного с цепочками это НЕ индекс при бюджете n_sites (см. budget_run): здесь последний
    ход-цепочка, не влезающий в бюджет, просто отбрасывается. Годится для сортировки и одиночных.
    """
    done = [step.index for step in steps if step.n_sites <= n_sites]
    return done[-1] if done else before


def touching_sites(net: Network, d: float, exclude_np: bool = True) -> list[int]:
    """Площадки, у которых есть хотя бы одно пятно в пределах d: из них берёт случайная база.

    Негодные по полевой проверке (net.blocked) сюда не входят.
    """
    skip = net.excluded() if exclude_np else set()
    return sorted({s for s, i, dist in net.sp if dist <= d and i not in skip and s not in net.blocked})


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
                                n_sites=number, ec_ha=state.ec_ha()))
    return steps, len(bridge)


def before_stats(net: Network, d: float, weight: str = "count", exclude_np: bool = True) -> tuple[float, int]:
    state = Placement(net, d, weight, exclude_np)
    return state.index(), state.components()


def ec_before(net: Network, d: float, exclude_np: bool = True) -> float:
    """EC до посадок, га (по площадям, без нацпарка)."""
    return Placement(net, d, "count", exclude_np).ec_ha()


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
        "ec_ha_before": round(ec_before(net, d), 2),
        "greedy": [step_json(step, net) for step in steps],
        "budget": budget_json(net, d, weight, [b for b in BUDGETS if b <= n]),
        "random": {str(k): v for k, v in random_summary.items()},
        "random_runs": runs,
        "random_pool": len(touching_sites(net, d)),
        "seed": seed,
        "sort": [step_json(step, net) for step in sort_steps],
        "sort_bridgeable": sortable,
    }


def step_json(step: StepResult, net: Network | None = None) -> Mapping:
    """Шаг для results.json. suit — пригодность клетки каждой точки шага (в том же порядке, что sites)."""
    suits = net.site_suit if net is not None else None
    return {"step": step.step, "sites": list(step.sites), "n_sites": step.n_sites, "index": step.index,
            "joined": step.joined, "groups": list(step.groups), "chain": step.chain,
            "suit": [None if suits is None else suits[s] for s in step.sites], "ec_ha": round(step.ec_ha, 2)}
