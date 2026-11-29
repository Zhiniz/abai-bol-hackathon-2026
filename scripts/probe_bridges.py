"""Проба рычага: насколько растёт связность от небольшого числа точек-«ступенек».

Метод и правило зафиксированы в docs/CASE-BREAKDOWN.md (раздел 8.3) до первого запуска.

Запуск:  python scripts/probe_bridges.py [--refresh] [--cache-dir DIR]
Данные:  тот же кеш OSM, что у probe_green_network.py.
"""
from __future__ import annotations

import argparse
import random
import statistics
import sys
from dataclasses import dataclass
from functools import reduce
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import networkx as nx
import shapely
from shapely import STRtree
from shapely.geometry import Point, Polygon
from shapely.ops import nearest_points

import probe_green_network as base

FLIGHT_M = 300
N_VALUES = (5, 10, 20)
TOP_POINTS = 10
RANDOM_REPEATS = 100
RANDOM_SEED = 20261130
REACH_TOLERANCE_M = 1e-6
EDGE_KM = 3.0
M_PER_KM = 1000.0
VARIANT_ALL = "со всеми пятнами"
VARIANT_NO_PARK = "без нацпарка"
WEIGHT_AREA = "по площади"
WEIGHT_COUNT = "по числу пятен"
# Сценарий правила из раздела 8.3: по нему строится список точек.
RULE_SCENARIO = ("Среда", VARIANT_NO_PARK, WEIGHT_COUNT)
Links = tuple


@dataclass(frozen=True)
class Candidate:
    x: float
    y: float
    gap_m: float
    links: Links


@dataclass(frozen=True)
class State:
    owner: tuple  # компонента -> группа, в которую она сейчас входит
    weights: Mapping[int, float]
    sizes: Mapping[int, int]


@dataclass(frozen=True)
class Step:
    candidate: int
    index_after: float
    joined: int
    group_sizes: tuple


@dataclass(frozen=True)
class LeverageRow:
    n: int
    before: float
    greedy: float
    random_median: float
    joined: int


@dataclass(frozen=True)
class Scenario:
    tagset: str
    variant: str
    weight: str
    components: int
    candidates: Sequence[Candidate]
    rows: Sequence[LeverageRow]
    steps: Sequence[Step]


def label_components(count: int, pairs: Iterable[tuple[int, int]]) -> list[int]:
    """Номер компоненты для каждого пятна; компоненты упорядочены по младшему пятну."""
    graph = nx.Graph()
    graph.add_nodes_from(range(count))
    graph.add_edges_from(pairs)
    components = sorted((sorted(component) for component in nx.connected_components(graph)), key=lambda m: m[0])
    label_of = {member: label for label, members in enumerate(components) for member in members}
    return [label_of[index] for index in range(count)]


def _candidate(patches: Sequence[Polygon], labels: Sequence[int], tree: STRtree, flight_m: float, pair) -> Candidate:
    gap, first, second = pair
    near_first, near_second = nearest_points(patches[first], patches[second])
    x, y = (near_first.x + near_second.x) / 2, (near_first.y + near_second.y) / 2
    reach = tree.query(Point(x, y), predicate="dwithin", distance=flight_m + REACH_TOLERANCE_M)
    return Candidate(x=x, y=y, gap_m=gap, links=tuple(sorted({labels[int(index)] for index in reach})))


def find_candidates(patches: Sequence[Polygon], labels: Sequence[int], flight_m: float) -> list[Candidate]:
    """Середины разрывов длиной от одного до двух перелётов, по одной на пару компонент."""
    cross = [(a, b) for a, b in base.pairs_within(patches, 2 * flight_m) if labels[a] != labels[b]]
    if not cross:
        return []
    gaps = shapely.distance([patches[a] for a, _ in cross], [patches[b] for _, b in cross])
    shortest: dict = {}
    for (a, b), gap in zip(cross, gaps):
        key = tuple(sorted((labels[a], labels[b])))
        entry = (float(gap), a, b)
        if key not in shortest or entry < shortest[key]:
            shortest[key] = entry
    tree = STRtree(patches)
    candidates = [_candidate(patches, labels, tree, flight_m, pair) for pair in shortest.values()]
    return sorted(candidates, key=lambda candidate: (candidate.x, candidate.y))


def _totals(values: Iterable[float], labels: Sequence[int]) -> dict:
    totals = [0.0] * (max(labels) + 1)
    for value, label in zip(values, labels):
        totals[label] += value
    return dict(enumerate(totals))


def initial_state(weights: Sequence[float], labels: Sequence[int]) -> State:
    sizes = {group: int(total) for group, total in _totals([1.0] * len(labels), labels).items()}
    return State(owner=tuple(range(max(labels) + 1)), weights=_totals(weights, labels), sizes=sizes)


def index_of(state: State) -> float:
    """Шанс, что две случайные единицы веса лежат в одной группе."""
    total = sum(state.weights.values())
    return sum(weight * weight for weight in state.weights.values()) / (total * total)


def _groups(state: State, links: Links) -> list[int]:
    return sorted({state.owner[component] for component in links})


def gain_of(state: State, links: Links) -> float:
    groups = _groups(state, links)
    if len(groups) < 2:
        return 0.0
    merged = sum(state.weights[group] for group in groups)
    return merged * merged - sum(state.weights[group] ** 2 for group in groups)


def joined_of(state: State, links: Links) -> int:
    """Сколько пятен получают связь с более крупной группой."""
    sizes = [state.sizes[group] for group in _groups(state, links)]
    return sum(sizes) - max(sizes) if len(sizes) >= 2 else 0


def apply_links(state: State, links: Links) -> State:
    """Новое состояние после установки точки; исходное не меняется."""
    groups = _groups(state, links)
    if len(groups) < 2:
        return state
    target, members = groups[0], set(groups)
    return State(
        owner=tuple(target if group in members else group for group in state.owner),
        weights={
            **{group: weight for group, weight in state.weights.items() if group not in members},
            target: sum(state.weights[group] for group in groups),
        },
        sizes={
            **{group: size for group, size in state.sizes.items() if group not in members},
            target: sum(state.sizes[group] for group in groups),
        },
    )


def greedy(state: State, links_list: Sequence[Links], n: int) -> list[Step]:
    """На каждом шаге берёт точку с наибольшим приростом; при равенстве — с меньшим номером."""
    steps: list[Step] = []
    remaining = list(range(len(links_list)))
    for _ in range(n):
        scored = [(gain_of(state, links_list[index]), -index) for index in remaining]
        if not scored or max(scored)[0] <= 0:
            break
        chosen = -max(scored)[1]
        links = links_list[chosen]
        sizes = tuple(sorted((state.sizes[group] for group in _groups(state, links)), reverse=True))
        joined = joined_of(state, links)
        state = apply_links(state, links)
        steps = [*steps, Step(candidate=chosen, index_after=index_of(state), joined=joined, group_sizes=sizes)]
        remaining = [index for index in remaining if index != chosen]
    return steps


def random_median(
    state: State, links_list: Sequence[Links], n: int, repeats: int = RANDOM_REPEATS, seed: int = RANDOM_SEED
) -> float:
    """Медиана показателя после n случайных точек из того же списка кандидатов."""
    if not links_list:
        return index_of(state)
    rng = random.Random(seed)
    size = min(n, len(links_list))
    values = [
        index_of(reduce(lambda current, index: apply_links(current, links_list[index]), picked, state))
        for picked in (rng.sample(range(len(links_list)), size) for _ in range(repeats))
    ]
    return statistics.median(values)


def leverage_rows(state: State, links_list: Sequence[Links], n_values: Sequence[int]) -> list[LeverageRow]:
    before = index_of(state)
    steps = greedy(state, links_list, max(n_values))
    return [
        LeverageRow(
            n=n,
            before=before,
            greedy=steps[min(n, len(steps)) - 1].index_after if steps else before,
            random_median=random_median(state, links_list, n),
            joined=sum(step.joined for step in steps[:n]),
        )
        for n in n_values
    ]


def edge_km(x: float, y: float, bbox: base.Bbox) -> float:
    """Расстояние от точки до ближайшей стороны рамки, км."""
    west, south = base.project(bbox.west, bbox.south, bbox)
    east, north = base.project(bbox.east, bbox.north, bbox)
    return min(x - west, east - x, y - south, north - y) / M_PER_KM


def _without_largest(patches: Sequence[Polygon]) -> list[Polygon]:
    largest = max(range(len(patches)), key=lambda index: patches[index].area)
    return [patch for index, patch in enumerate(patches) if index != largest]


def _scenarios_for(tagset: str, variant: str, patches: Sequence[Polygon]) -> list[Scenario]:
    if len(patches) < 2:
        raise ValueError(f"в сценарии «{tagset}, {variant}» меньше двух пятен")
    labels = label_components(len(patches), base.pairs_within(patches, FLIGHT_M))
    candidates = find_candidates(patches, labels, FLIGHT_M)
    links_list = [candidate.links for candidate in candidates]
    weightings = ((WEIGHT_AREA, [patch.area for patch in patches]), (WEIGHT_COUNT, [1.0] * len(patches)))
    return [
        Scenario(
            tagset=tagset,
            variant=variant,
            weight=weight_name,
            components=max(labels) + 1,
            candidates=candidates,
            rows=leverage_rows(initial_state(weights, labels), links_list, N_VALUES),
            steps=greedy(initial_state(weights, labels), links_list, TOP_POINTS),
        )
        for weight_name, weights in weightings
    ]


def build_scenarios(elements: Sequence[Mapping]) -> list[Scenario]:
    patch_sets = {name: base.collect_patches(elements, tagsets, base.BBOX) for name, tagsets in base.TAGSETS.items()}
    return [
        scenario
        for name, patches in patch_sets.items()
        for variant, subset in ((VARIANT_ALL, patches), (VARIANT_NO_PARK, _without_largest(patches)))
        for scenario in _scenarios_for(name, variant, subset)
    ]


def _num3(value: float) -> str:
    return base._num(value, 3)


def _times(row: LeverageRow) -> str:
    random_gain = row.random_median - row.before
    return base._num((row.greedy - row.before) / random_gain, 1) if random_gain > 0 else "—"


def _scenario_rows(scenarios: Sequence[Scenario]) -> list[str]:
    return [
        f"| {s.tagset} | {s.variant} | {s.weight} | {s.components} | {len(s.candidates)} | {row.n} "
        f"| {_num3(row.before)} | {_num3(row.greedy)} | {_num3(row.random_median)} "
        f"| {_num3(row.greedy - row.before)} | {_num3(row.random_median - row.before)} | {_times(row)} | {row.joined} |"
        for s in scenarios
        for row in s.rows
    ]


def _point_row(number: int, step: Step, candidate: Candidate, bbox: base.Bbox) -> str:
    lon, lat = base.unproject(candidate.x, candidate.y, bbox)
    sizes = " + ".join(str(size) for size in step.group_sizes)
    link = f"https://www.openstreetmap.org/?mlat={lat:.5f}&mlon={lon:.5f}#map=17/{lat:.5f}/{lon:.5f}"
    return (
        f"| {number} | {lat:.5f} | {lon:.5f} | {base._num(candidate.gap_m, 0)} | {sizes} "
        f"| {_num3(step.index_after)} | {base._num(edge_km(candidate.x, candidate.y, bbox), 1)} | {link} |"
    )


def render_report(payload: Mapping, scenarios: Sequence[Scenario], bbox: base.Bbox) -> str:
    rule = next(s for s in scenarios if (s.tagset, s.variant, s.weight) == RULE_SCENARIO)
    points = [(step, rule.candidates[step.candidate]) for step in rule.steps]
    near_edge = sum(1 for _, candidate in points if edge_km(candidate.x, candidate.y, bbox) < EDGE_KM)
    snapshot = payload.get("osm3s", {}).get("timestamp_osm_base", "неизвестно")
    lines = [
        f"# Проба рычага: точки-«ступеньки» при пороге {FLIGHT_M} м",
        "",
        f"- Снимок базы OSM: {snapshot}.",
        f"- Случайная база: {RANDOM_REPEATS} повторов, зерно {RANDOM_SEED}.",
        "",
        "## Сценарии",
        "| Набор | Вариант | Вес | Компонент | Кандидатов | N | До | Жадный | Случайный, медиана "
        "| Прирост жадного | Прирост случайного | Во сколько раз | Присоединено пятен |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        *_scenario_rows(scenarios),
        "",
        f"## Первые {TOP_POINTS} точек: {', '.join(RULE_SCENARIO)}",
        "Точка — середина разрыва, а не проверенное место посадки.",
        "",
        "| № | Широта | Долгота | Разрыв, м | Группы, пятен | Показатель после | До края рамки, км | Карта |",
        "|---|---|---|---|---|---|---|---|",
        *(_point_row(number, step, candidate, bbox) for number, (step, candidate) in enumerate(points, start=1)),
        "",
        f"Ближе {base._num(EDGE_KM, 0)} км к краю рамки: {near_edge} из {len(points)} точек.",
    ]
    return "\n".join(lines)


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Проба: есть ли рычаг у выбора мест посадки.")
    parser.add_argument("--refresh", action="store_true", help="заново скачать данные OSM, не читать кеш")
    parser.add_argument("--cache-dir", default=str(base.DEFAULT_CACHE_DIR), help="папка с кешем ответа Overpass")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    query = base.build_overpass_query(base.BBOX, (base.HABITAT_TAGS, base.GRASS_TAGS))
    try:
        payload = base.fetch_overpass(query, Path(args.cache_dir) / base.CACHE_NAME, args.refresh)
        scenarios = build_scenarios(payload["elements"])
    except (RuntimeError, ValueError, OSError, KeyError) as error:
        print(f"Проба не выполнена: {error}", file=sys.stderr)
        return 1
    print(render_report(payload, scenarios, base.BBOX))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
