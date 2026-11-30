"""Граф зелёной сети: рёбра между пятнами и площадками, компоненты, индекс связности.

Расстояние — кратчайшее между полигонами в метрах (локальная проекция из пробы).
Если полигоны пересекаются или касаются, расстояние 0. Округляем до целых метров —
ровно эти числа лежат в edges.json, и браузер сравнивает с порогом те же самые числа.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import shapely
from shapely import STRtree
from shapely.geometry.base import BaseGeometry

from pipeline import geo

Edge = tuple[int, int, int]  # (i, j, расстояние в целых метрах)


def _with_distances(left: Sequence[BaseGeometry], right: Sequence[BaseGeometry],
                    pairs: Sequence[tuple[int, int]]) -> list[Edge]:
    if not pairs:
        return []
    gaps = shapely.distance([left[i] for i, _ in pairs], [right[j] for _, j in pairs])
    return [(i, j, int(round(float(gap)))) for (i, j), gap in zip(pairs, gaps)]


def edges_within(geoms: Sequence[BaseGeometry], max_m: float) -> list[Edge]:
    """Рёбра внутри одного набора (i < j) с расстоянием не больше max_m. Пары ищет geo.pairs_within."""
    edges = _with_distances(geoms, geoms, geo.pairs_within(geoms, max_m))
    return [edge for edge in edges if edge[2] <= max_m]


def edges_between(left: Sequence[BaseGeometry], right: Sequence[BaseGeometry], max_m: float) -> list[Edge]:
    """Рёбра между двумя наборами: (индекс в left, индекс в right, расстояние)."""
    if not left or not right:
        return []
    left_idx, right_idx = STRtree(right).query(left, predicate="dwithin", distance=max_m)
    pairs = sorted((int(a), int(b)) for a, b in zip(left_idx, right_idx))
    edges = _with_distances(left, right, pairs)
    return [edge for edge in edges if edge[2] <= max_m]


class UnionFind:
    """Система непересекающихся множеств: кто с кем в одной компоненте.

    У каждого корня храним вес компоненты (число пятен или площадь) и число пятен.
    """

    def __init__(self, weights: Sequence[float], sizes: Sequence[int] | None = None):
        self.parent = list(range(len(weights)))
        self.weight = list(weights)
        # Сколько пятен в компоненте; по умолчанию узел с нулевым весом (площадка, нацпарк) — не пятно.
        self.size = list(sizes) if sizes is not None else [1 if w > 0 else 0 for w in weights]

    def find(self, node: int) -> int:
        root = node
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[node] != root:  # сжатие пути: следующий поиск будет быстрее
            self.parent[node], node = root, self.parent[node]
        return root

    def union(self, a: int, b: int) -> int:
        """Сливает компоненты a и b; корнем остаётся меньший номер (так порядок не зависит от удачи)."""
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return ra
        if rb < ra:
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.weight[ra] += self.weight[rb]
        self.size[ra] += self.size[rb]
        return ra


@dataclass(frozen=True)
class IndexStats:
    index: float
    components: int  # компонент среди учтённых пятен
    isolated: int  # пятен без соседей в пределах порога
    largest: int  # пятен в крупнейшей компоненте


WEIGHTS = ("count", "area", "quality")


def patch_weights(areas: Sequence[float], weight: str, excluded: Iterable[int] = (),
                  suits: Sequence[float | None] | None = None) -> list[float]:
    """Вес пятна: 1 (count), площадь (area) или площадь × пригодность (quality).

    Исключённое пятно (нацпарк) весит 0. Для quality нужен suit каждого пятна (из patches.geojson,
    3 знака); вес считаем как float(area) * suit — ровно так же, как в браузере (double).
    """
    if weight not in WEIGHTS:
        raise ValueError(f"неизвестный вес: {weight}")
    skip = set(excluded)
    if weight == "quality":
        if suits is None or any(s is None for s in suits):
            raise ValueError("для веса quality нужна пригодность (suit) каждого пятна")
        return [0.0 if i in skip else float(a) * float(suits[i]) for i, a in enumerate(areas)]
    return [0.0 if i in skip else (1.0 if weight == "count" else float(a)) for i, a in enumerate(areas)]


def index_of(weights: Iterable[float]) -> float:
    """Индекс связности: Σ wᶜ² / (Σ w)² по весам компонент."""
    weights = list(weights)
    total = sum(weights)
    if total <= 0:
        raise ValueError("нет веса: все пятна исключены")
    return sum(w * w for w in weights) / (total * total)


def network_index(areas: Sequence[float], pp: Iterable[Edge], d: float, weight: str = "count",
                  exclude: Iterable[int] = ()) -> IndexStats:
    """Индекс сети пятен при пороге d. Нацпарк передаём в exclude: по умолчанию считаем без него."""
    skip = set(exclude)
    weights = patch_weights(areas, weight, skip)
    uf = UnionFind(weights)
    degree = [0] * len(areas)
    for i, j, dist in pp:
        if dist <= d and i not in skip and j not in skip:
            uf.union(i, j)
            degree[i] += 1
            degree[j] += 1
    kept = [i for i in range(len(areas)) if i not in skip]
    roots = {uf.find(i) for i in kept}
    return IndexStats(
        index=index_of(uf.weight[r] for r in roots),
        components=len(roots),
        isolated=sum(1 for i in kept if degree[i] == 0),
        largest=max(uf.size[r] for r in roots),
    )


def spanning_forest(count: int, edges: Iterable[Edge], skip: Iterable[int] = ()) -> list[Edge]:
    """Минимальный остовный лес (алгоритм Краскала) без узлов из skip.

    Компоненты при любом пороге d одинаковы у полного графа и у его рёбер леса не длиннее d.
    Поэтому для подсчёта компонент лесу хватает ~N рёбер вместо сотен тысяч.
    """
    banned = set(skip)
    uf = UnionFind([1.0] * count)
    kept = []
    for i, j, dist in sorted(edges, key=lambda edge: (edge[2], edge[0], edge[1])):
        if i in banned or j in banned:
            continue
        if uf.find(i) != uf.find(j):
            uf.union(i, j)
            kept.append((i, j, dist))
    return kept


def _skip_set(np_id: int | None, np_parts: Iterable[int]) -> frozenset[int]:
    """Все части нацпарка: главное пятно и пятна с тем же именем."""
    return frozenset({*([] if np_id is None else [np_id]), *np_parts})


def sparse_pp(count: int, pp: Iterable[Edge], np_id: int | None, np_parts: Iterable[int] = ()) -> list[Edge]:
    """Рёбра пятно–пятно для экспорта: объединение трёх остовных лесов —
    со всеми пятнами, без главного пятна нацпарка np_id и без всех его частей np_parts.

    Компоненты при любом d ≤ max совпадают с полным графом во всех трёх вариантах.
    """
    pp = list(pp)
    forest = set(spanning_forest(count, pp))
    if np_id is not None:
        forest |= set(spanning_forest(count, pp, skip=[np_id]))
    skip = _skip_set(np_id, np_parts)
    if len(skip) > 1:
        forest |= set(spanning_forest(count, pp, skip=skip))
    return sorted(forest)


def sparse_sp(count: int, pp: Iterable[Edge], sp: Iterable[Edge], np_id: int | None,
              np_parts: Iterable[int] = ()) -> list[Edge]:
    """Рёбра площадка–пятно без лишних: те же компоненты при любом d ≤ max и любом наборе площадок.

    Идём по рёбрам от коротких к длинным, сливая пятна рёбрами pp. Ребро (s, i) длины δ лишнее,
    если пятно i при пороге δ уже в одной компоненте с более близким соседом s:
    при любом d ≥ δ площадка s и так достаёт до этой компоненты. Рёбра к частям нацпарка храним все,
    а слияние считаем без них — так верно, какие бы из этих частей ни исключили.
    """
    skip = _skip_set(np_id, np_parts)
    events = [(dist, 0, i, j) for i, j, dist in pp if i not in skip and j not in skip]
    events += [(dist, 1, s, i) for s, i, dist in sp]
    events.sort()  # при равной длине сначала рёбра pp: порог включительный
    uf = UnionFind([1.0] * count)
    kept_of: dict[int, list[int]] = {}
    kept = []
    for dist, kind, a, b in events:
        if kind == 0:
            uf.union(a, b)
            continue
        site, patch = a, b
        if patch not in skip:
            near = kept_of.setdefault(site, [])
            if uf.find(patch) in {uf.find(other) for other in near}:
                continue
            near.append(patch)
        kept.append((site, patch, dist))
    return sorted(kept)


def sparse_ss(count: int, pp: Iterable[Edge], sp: Iterable[Edge], ss: Iterable[Edge],
              np_id: int | None, np_parts: Iterable[int] = ()) -> list[Edge]:
    """Рёбра площадка–площадка без лишних.

    Ребро (s, t) длины δ лишнее, если при пороге δ обе площадки уже достают до одной и той же
    компоненты пятен (без частей нацпарка): при любом d ≥ δ, если выбраны обе, они и так в одной группе.
    sp можно передать уже прореженным (sparse_sp) — ответ тот же, а считается быстрее.
    """
    skip = _skip_set(np_id, np_parts)
    events = [(dist, 0, i, j) for i, j, dist in pp if i not in skip and j not in skip]
    events += [(dist, 1, s, i) for s, i, dist in sp if i not in skip]
    events += [(dist, 2, s, t) for s, t, dist in ss]
    events.sort()  # при равной длине: сначала pp, потом sp, потом ss
    uf = UnionFind([1.0] * count)
    near: dict[int, list[int]] = {}
    kept = []
    for dist, kind, a, b in events:
        if kind == 0:
            uf.union(a, b)
        elif kind == 1:
            near.setdefault(a, []).append(b)
        else:
            roots_a = {uf.find(patch) for patch in near.get(a, ())}
            if not roots_a.intersection(uf.find(patch) for patch in near.get(b, ())):
                kept.append((a, b, dist))
    return sorted(kept)
