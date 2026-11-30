"""Сборка статических файлов для веб-карты (форматы — docs/DATA-CONTRACT.md).

Запуск:  python -m pipeline.build [--cache-dir data/snapshot] [--refresh] [--out web/public/data]
По умолчанию всё считается на закоммиченных снимках data/snapshot, без сети, и воспроизводится
побайтно: в файлах нет времени сборки (его печатаем в stdout). С --refresh снимки OSM
скачиваются заново и перезаписываются в --cache-dir.

Перед сборкой карты нужна модель (python -m pipeline.model пишет suitability.json): из неё
берётся suit пятен и точек и вес quality. Полевая проверка точек — data/field_check.json.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np
import shapely
from shapely import STRtree
from shapely.geometry import Point, mapping
from shapely.geometry.base import BaseGeometry

from pipeline import geo, geocode, graph, obstacles, optimizer, osm
from pipeline.config import (
    BBOX,
    DEFAULT_D_M,
    MAX_EDGE_M,
    RANDOM_RUNS,
    ROOT,
    SEED,
    SNAPSHOT_DIR,
    THRESHOLDS_M,
    WEB_DATA_DIR,
)
from pipeline.patches import Patch, build_patches, np_part_ids
from pipeline.sites import LAWN_KIND, PlantPoint, Site, build_sites, planting_points

SIMPLIFY_M = 2.0
COORD_DIGITS = 5
SCENARIOS_M = (200, 250, 300, 350, 500)
N_MAX = 20
UTC5 = timezone(timedelta(hours=5))
SUITABILITY_FILE = "suitability.json"
FIELD_CHECK_PATH = ROOT / "data" / "field_check.json"
FIELD_VERDICTS = ("ok", "bad", "unclear")
# Устойчивость к порогу: точку из топ-20 при STABILITY_CENTER_M считаем найденной при другом пороге,
# если в его топ-20 есть точка той же площадки или точка ближе STABLE_NEAR_M.
STABILITY_D = (250, 300, 350)
STABILITY_CENTER_M = 300
STABLE_NEAR_M = 150.0


@dataclass
class Built:
    """Всё, что посчитали: пятна, площадки, их точки посадки, полные и разреженные рёбра, снимки OSM.

    Рёбра sp и ss — от точек посадки (points), а не от полигонов площадок.
    """
    patches: list[Patch]
    sites: list[Site]
    points: list[PlantPoint]
    full: dict  # {"pp": [...], "sp": [...], "ss": [...]} — все пары до MAX_EDGE_M
    sparse: dict  # то же, без лишних рёбер — это уходит в edges.json и в оптимизатор
    green_snapshot: str
    sites_snapshot: str
    obstacles_snapshot: str = ""
    obstacle_counts: dict | None = None
    blockers_snapshot: str = ""
    blocker_counts: dict | None = None
    islands: dict[int, str] | None = None  # газоны-островки: id площадки → причина
    patch_suits: list[float | None] | None = None  # suit пятен (из suitability.json), None — модели нет
    point_suits: list[float | None] | None = None  # suit клетки каждой точки посадки
    checks: dict[int, dict] | None = None  # полевая проверка: id точки → {"verdict", "note", "img"}

    def blocked(self) -> frozenset[int]:
        """Точки, которые полевая проверка признала негодными (verdict "bad")."""
        return frozenset(i for i, c in (self.checks or {}).items() if c["verdict"] == "bad")

    def network(self, kind: str = "sparse", all_np_parts: bool = False) -> optimizer.Network:
        """Сеть для оптимизатора. all_np_parts=True — исключить все части нацпарка, а не только главную."""
        edges = self.sparse if kind == "sparse" else self.full
        return optimizer.Network(
            patch_area=[p.area_m2 for p in self.patches], site_area=[pt.part_m2 for pt in self.points],
            pp=edges["pp"], sp=edges["sp"], ss=edges["ss"], np_id=np_id(self.patches),
            skip=tuple(np_part_ids(self.patches)) if all_np_parts else None,
            patch_suit=self.patch_suits, site_suit=self.point_suits, blocked=self.blocked())

    def has_quality(self) -> bool:
        """Можно ли считать вес quality: у каждого пятна есть suit."""
        return bool(self.patch_suits) and all(s is not None for s in self.patch_suits)


def np_id(patches: Sequence[Patch]) -> int | None:
    return next((p.id for p in patches if p.np), None)


def build_network(cache_dir: Path = SNAPSHOT_DIR, refresh: bool = False, max_m: float = MAX_EDGE_M) -> Built:
    """Данные OSM → пятна, площадки и рёбра графа."""
    green = osm.load_green(cache_dir, refresh)
    site_payload = osm.load_sites(cache_dir, refresh)
    patches = build_patches(green["elements"])
    sites = build_sites(site_payload["elements"], green["elements"], patches)
    blocked_osm = obstacles.load_obstacles(cache_dir, [s.geom for s in sites], refresh)
    blockers = obstacles.load_blockers(cache_dir, [s.geom for s in sites], refresh)
    lawns = [s for s in sites if s.kind == LAWN_KIND]
    islands = {s.id: why for s, why in zip(lawns, obstacles.island_lawns([s.geom for s in lawns], blocked_osm, blockers),
                                          strict=True) if why}
    points = planting_points(sites, patches, max_m, obstacles.obstacle_tree(blocked_osm, blockers=blockers),
                             skip=islands)
    pg, sg = [p.geom for p in patches], [pt.geom for pt in points]
    full = {"pp": graph.edges_within(pg, max_m), "sp": graph.edges_between(sg, pg, max_m),
            "ss": graph.edges_within(sg, max_m)}
    park, parts = np_id(patches), np_part_ids(patches)
    sparse_sp = graph.sparse_sp(len(patches), full["pp"], full["sp"], park, parts)
    sparse = {"pp": graph.sparse_pp(len(patches), full["pp"], park, parts), "sp": sparse_sp,
              "ss": graph.sparse_ss(len(patches), full["pp"], sparse_sp, full["ss"], park, parts)}
    return Built(patches, sites, points, full, sparse, osm.snapshot_time(green), osm.snapshot_time(site_payload),
                 blocked_osm.get("osm_snapshot", ""), obstacles.counts(blocked_osm),
                 (blockers or {}).get("osm_snapshot", ""), obstacles.blocker_counts(blockers), islands)


def to_lonlat(geom: BaseGeometry, bbox: geo.Bbox = BBOX, digits: int = COORD_DIGITS) -> BaseGeometry:
    """Метры от центра рамки → градусы (обратная к geo.project), с округлением координат."""
    scale_x = geo.EARTH_RADIUS_M * math.cos(math.radians(bbox.lat0))

    def back(coords: np.ndarray) -> np.ndarray:
        lon = bbox.lon0 + np.degrees(coords[:, 0] / scale_x)
        lat = bbox.lat0 + np.degrees(coords[:, 1] / geo.EARTH_RADIUS_M)
        return np.round(np.column_stack([lon, lat]), digits)

    return shapely.transform(geom, back)


def export_geom(geom: BaseGeometry, simplify_m: float = SIMPLIFY_M) -> dict:
    return mapping(to_lonlat(geom.simplify(simplify_m, preserve_topology=True)))


def load_suitability(path: Path) -> tuple[STRtree, list[float]] | None:
    """Сетка пригодности от модели (если файл уже есть): дерево точек в метрах и оценки."""
    if not path.exists():
        return None
    cells = json.loads(path.read_text(encoding="utf-8")).get("cells") or []
    if not cells:
        return None
    points = [Point(geo.project(lon, lat, BBOX)) for lon, lat, _ in cells]
    return STRtree(points), [float(score) for _, _, score in cells]


def suit_at(points: Sequence[BaseGeometry], suitability: tuple[STRtree, list[float]] | None) -> list[float | None]:
    """Оценка клетки, чей центр ближе всего к точке (то есть клетки, в которой точка); None, если модели нет."""
    if suitability is None:
        return [None] * len(points)
    if not points:
        return []
    tree, scores = suitability
    nearest = tree.nearest(list(points))
    return [round(scores[int(i)], 3) for i in nearest]


def patch_suit(patches: Sequence[Patch], suitability: tuple[STRtree, list[float]] | None) -> list[float | None]:
    """suit пятна — оценка ближайшей к его центроиду клетки; None, если модели нет."""
    return suit_at([p.geom.centroid for p in patches], suitability)


def point_suit(points: Sequence[PlantPoint], suitability: tuple[STRtree, list[float]] | None) -> list[float | None]:
    """suit точки посадки — оценка клетки сетки, в которой стоит точка."""
    return suit_at([pt.geom for pt in points], suitability)


def load_field_check(path: Path | None) -> dict[str, dict]:
    """Полевая проверка точек: {"широта,долгота" (5 знаков): {"verdict", "note", "img"}}.

    Файла нет — пустой словарь. Записи с неизвестным verdict — ошибка: лучше упасть, чем молча
    оставить негодную точку в кандидатах. Допускаем обёртку {"points": {...}}.
    """
    if path is None or not Path(path).exists():
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = data.get("points", data) if isinstance(data, dict) else {}
    checks = {}
    for key, entry in entries.items():
        if not isinstance(entry, dict) or "verdict" not in entry:
            continue  # служебные поля файла (источник, дата и т. п.)
        if entry["verdict"] not in FIELD_VERDICTS:
            raise ValueError(f"field_check: неизвестный verdict {entry['verdict']!r} у {key}")
        checks[key] = {"verdict": entry["verdict"], "note": entry.get("note"), "img": entry.get("img")}
    return checks


def point_checks(points: Sequence[PlantPoint], field_check: Mapping[str, dict]) -> dict[int, dict]:
    """Проверка каждой точки по ключу её координат в sites.geojson (те же 5 знаков)."""
    found = {}
    for pt in points:
        lon, lat = to_lonlat(pt.geom).coords[0]
        check = field_check.get(geocode.key_of(lon, lat))
        if check is not None:
            found[pt.id] = check
    return found


def attach(built: Built, out_dir: Path = WEB_DATA_DIR, field_check_path: Path | None = FIELD_CHECK_PATH) -> Built:
    """Добавляет к сети пригодность (из out_dir/suitability.json) и полевую проверку точек."""
    suitability = load_suitability(Path(out_dir) / SUITABILITY_FILE)
    built.patch_suits = patch_suit(built.patches, suitability)
    built.point_suits = point_suit(built.points, suitability)
    built.checks = point_checks(built.points, load_field_check(field_check_path))
    return built


def patches_geojson(patches: Sequence[Patch], suits: Sequence[float | None]) -> dict:
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": export_geom(p.geom),
         "properties": {"id": p.id, "area_m2": p.area_m2, "kind": p.kind, "name": p.name, "np": p.np,
                        "np_part": p.np_part, "suit": suit}}
        for p, suit in zip(patches, suits)]}


def sites_geojson(points: Sequence[PlantPoint], sites: Sequence[Site],
                  geocoded: Mapping[str, str] | None = None, suits: Sequence[float | None] | None = None,
                  checks: Mapping[int, dict] | None = None) -> dict:
    """Точки посадки. Тип, имя, площадь участка и ссылка OSM — от исходной площадки.

    Адрес: из OSM (addr:* площадки), иначе из кеша Nominatim по координатам точки, иначе null.
    suit — пригодность клетки, где точка; check — полевая проверка точки или null.
    """
    geocoded = geocoded or {}
    suits = suits if suits is not None else [None] * len(points)
    checks = checks or {}
    features = []
    for pt in points:
        s = sites[pt.site]
        geometry = mapping(to_lonlat(pt.geom))
        address, source = s.address, "osm" if s.address else None
        if address is None:
            address = geocoded.get(geocode.key_of(*geometry["coordinates"]))
            source = "nominatim" if address else None
        features.append({"type": "Feature", "geometry": geometry,
                         "properties": {"id": pt.id, "site": pt.site, "part": pt.part, "kind": s.kind,
                                        "name": s.name, "address": address, "address_src": source,
                                        "area_m2": s.area_m2, "part_m2": pt.part_m2, "osm": s.osm,
                                        "suit": suits[pt.id], "check": checks.get(pt.id)}})
    return {"type": "FeatureCollection", "features": features}


def edges_json(sparse: Mapping[str, list], max_m: float = MAX_EDGE_M) -> dict:
    return {"max_m": int(max_m), "sparse": True, **{key: [list(edge) for edge in sparse[key]] for key in ("pp", "sp", "ss")}}


def _round_floats(value, digits: int = 6):
    if isinstance(value, float):
        return round(value, digits)
    if isinstance(value, dict):
        return {k: _round_floats(v, digits) for k, v in value.items()}
    if isinstance(value, list):
        return [_round_floats(v, digits) for v in value]
    return value


def stability(scenarios: Mapping[str, Mapping], points: Sequence[PlantPoint], center: int = STABILITY_CENTER_M,
              thresholds: Sequence[int] = STABILITY_D, near_m: float = STABLE_NEAR_M) -> dict[str, int]:
    """Для каждой точки топ-20 при пороге center: при скольких порогах из thresholds в топ-20
    есть точка той же площадки или точка ближе near_m (сам center тоже считается, поэтому 1..len)."""
    top = {d: [s for step in scenarios[str(d)]["greedy"] for s in step["sites"]] for d in thresholds}

    def found(s: int, chosen: Sequence[int]) -> bool:
        return any(points[t].site == points[s].site or points[t].geom.distance(points[s].geom) < near_m
                   for t in chosen)

    return {str(s): sum(found(s, top[d]) for d in thresholds) for s in top[center]}


UNBRIDGEABLE_MIN_PATCHES = 10


def unbridgeable(built: Built, net: optimizer.Network, d: float,
                 min_patches: int = UNBRIDGEABLE_MIN_PATCHES) -> list[dict]:
    """Разрывы, которые нельзя закрыть клумбой: группы пятен (не меньше min_patches), которые не
    присоединяются к главной группе, даже если засадить ВСЕ точки-кандидаты, хотя до главной группы
    не дальше 2·d (одна посадка посередине закрыла бы разрыв, будь там пригодное место).

    Главная группа — крупнейшая по числу пятен при пороге d (без нацпарка). Для каждой такой группы:
    размер, площадь, длина разрыва (кратчайшее расстояние до пятна главной группы после посадки
    всех точек, целые метры, по полным рёбрам pp), пара ближайших пятен и середина отрезка между ними.
    """
    state = optimizer.Placement(net, d)
    sizes = {r: state.uf.size[r] for r in state.patch_roots()}
    main = max(sizes, key=lambda r: (sizes[r], -r))
    members: dict[int, list[int]] = {}
    for i in state.counted:
        members.setdefault(state.uf.find(i), []).append(i)
    full = optimizer.Placement(net, d)
    for s in range(len(net.site_area)):
        if full.reach[s]:
            full.add([s])
    final_main = full.uf.find(main)
    in_main = {i for i in full.counted if full.uf.find(i) == final_main}
    skip = net.excluded()
    gaps = []
    for root, group in members.items():
        if root == main or len(group) < min_patches or full.uf.find(root) == final_main:
            continue
        group_set = set(group)
        best = None
        for i, j, dist in built.full["pp"]:
            if i in skip or j in skip:
                continue
            if (i in group_set and j in in_main) or (j in group_set and i in in_main):
                pair = (j, i) if i in group_set else (i, j)  # (пятно главной группы, пятно этой группы)
                if best is None or (dist, pair) < best:
                    best = (dist, pair)
        if best is None or best[0] > 2 * d:
            continue
        dist, (a, b) = best
        line = shapely.shortest_line(built.patches[a].geom, built.patches[b].geom)
        lon, lat = to_lonlat(line.interpolate(0.5, normalized=True)).coords[0]
        gaps.append({"patches": len(group), "area_ha": round(sum(built.patches[i].area_m2 for i in group) / 1e4, 1),
                     "main_patches": sizes[main], "gap_m": int(dist), "pair": [a, b], "mid": [lon, lat]})
    return sorted(gaps, key=lambda g: (-g["patches"], g["gap_m"], g["pair"]))


def results_json(net: optimizer.Network, points: Sequence[PlantPoint] | None = None,
                 scenarios_m: Sequence[int] = SCENARIOS_M, n: int = N_MAX, runs: int = RANDOM_RUNS,
                 seed: int = SEED) -> dict:
    """Сценарии оптимизатора для results.json: три веса × пороги, плюс устойчивость к порогу.

    scenarios_quality — null, если модели нет (у пятен нет suit).
    """
    scenarios = {str(d): optimizer.scenario(net, d, n, runs, seed) for d in scenarios_m}
    by_area = {str(d): optimizer.scenario(net, d, n, runs, seed, weight="area") for d in scenarios_m}
    has_quality = net.patch_suit is not None and all(s is not None for s in net.patch_suit)
    by_quality = ({str(d): optimizer.scenario(net, d, n, runs, seed, weight="quality") for d in scenarios_m}
                  if has_quality else None)
    payload = {"weight": "count", "exclude_np": True, "n_max": n, "scenarios": scenarios,
               "scenarios_area": by_area, "scenarios_quality": by_quality}
    if points is not None and all(str(d) in scenarios for d in STABILITY_D):
        payload["stability"] = {str(STABILITY_CENTER_M): stability(scenarios, points)}
    return _round_floats(payload)


def meta_json(built: Built) -> dict:
    """meta.json: только то, что зависит от данных (снимки, параметры, счётчики), без времени сборки."""
    checks = built.checks or {}
    return {
        "bbox": {"south": BBOX.south, "west": BBOX.west, "north": BBOX.north, "east": BBOX.east},
        "origin": {"lat0": BBOX.lat0, "lon0": BBOX.lon0},
        "osm_snapshot": built.green_snapshot,
        "osm_sites_snapshot": built.sites_snapshot,
        "osm_obstacles_snapshot": built.obstacles_snapshot,
        "osm_blockers_snapshot": built.blockers_snapshot,
        "thresholds_m": list(THRESHOLDS_M),
        "default_d_m": DEFAULT_D_M,
        "max_edge_m": MAX_EDGE_M,
        "scenarios_m": list(SCENARIOS_M),
        "np_patch_id": np_id(built.patches),
        "np_part_ids": np_part_ids(built.patches),
        "simplify_m": SIMPLIFY_M,
        "counts": {"patches": len(built.patches), "sites": len(built.points), "site_polygons": len(built.sites),
                   **{f"{key}_edges": len(built.sparse[key]) for key in ("pp", "sp", "ss")},
                   **{f"{key}_pairs_full": len(built.full[key]) for key in ("pp", "sp", "ss")}},
        "field_check": {verdict: sum(1 for c in checks.values() if c["verdict"] == verdict)
                        for verdict in FIELD_VERDICTS},
        "filters": {"island_lawns": {why: sum(1 for w in (built.islands or {}).values() if w == why)
                                     for why in ("у магистрали", "в кольце", "среди дорог")},
                    "blockers": built.blocker_counts or {}},
    }


def write_json(path: Path, payload: Mapping) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def build(cache_dir: Path = SNAPSHOT_DIR, out_dir: Path = WEB_DATA_DIR, refresh: bool = False,
          field_check_path: Path | None = FIELD_CHECK_PATH) -> dict[str, int]:
    """Полная сборка. Возвращает размеры записанных файлов в байтах."""
    out_dir = Path(out_dir)
    built = attach(build_network(cache_dir, refresh), out_dir, field_check_path)
    net = built.network()
    results = results_json(net, built.points)
    results["unbridgeable"] = {str(d): unbridgeable(built, net, d) for d in SCENARIOS_M}
    addresses = geocode.addresses(geocode.load_cache(cache_dir))
    return {
        "patches.geojson": write_json(out_dir / "patches.geojson", patches_geojson(built.patches, built.patch_suits)),
        "sites.geojson": write_json(out_dir / "sites.geojson", sites_geojson(
            built.points, built.sites, addresses, built.point_suits, built.checks)),
        "edges.json": write_json(out_dir / "edges.json", edges_json(built.sparse)),
        "results.json": write_json(out_dir / "results.json", results),
        "meta.json": write_json(out_dir / "meta.json", meta_json(built)),
    }


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Сборка данных AraCity для веб-карты.")
    parser.add_argument("--cache-dir", default=str(SNAPSHOT_DIR),
                        help="папка со снимками OSM и кешем адресов (по умолчанию data/snapshot)")
    parser.add_argument("--refresh", action="store_true",
                        help="заново скачать OSM и перезаписать снимки в --cache-dir (нужна сеть)")
    parser.add_argument("--field-check", default=str(FIELD_CHECK_PATH), help="файл полевой проверки точек")
    parser.add_argument("--out", default=str(WEB_DATA_DIR), help="куда писать файлы")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    started_at, started = datetime.now(UTC5), time.perf_counter()
    try:
        sizes = build(Path(args.cache_dir), Path(args.out), args.refresh, Path(args.field_check))
    except (RuntimeError, ValueError, OSError, KeyError) as error:
        print(f"Сборка не выполнена: {error}", file=sys.stderr)
        return 1
    for name, size in sizes.items():
        print(f"{name}: {size / 1e6:.2f} МБ")
    # Время — только в stdout: в файлах его нет, чтобы повторная сборка не давала диффа.
    print(f"Собрано {started_at.isoformat(timespec='seconds')} за {time.perf_counter() - started:.1f} с")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
