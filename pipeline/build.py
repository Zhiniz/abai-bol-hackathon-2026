"""Сборка статических файлов для веб-карты (форматы — docs/DATA-CONTRACT.md).

Запуск:  python -m pipeline.build [--cache-dir data/snapshot] [--refresh] [--out web/public/data]
С --cache-dir data/snapshot всё считается на закоммиченных снимках OSM и воспроизводится точно.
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

from pipeline import geocode, graph, obstacles, optimizer, osm
from pipeline.config import BBOX, DEFAULT_D_M, MAX_EDGE_M, RANDOM_RUNS, RAW_DIR, SEED, THRESHOLDS_M, WEB_DATA_DIR, base
from pipeline.patches import Patch, build_patches, np_part_ids
from pipeline.sites import PlantPoint, Site, build_sites, planting_points

SIMPLIFY_M = 2.0
COORD_DIGITS = 5
SCENARIOS_M = (200, 300, 500)
N_MAX = 20
UTC5 = timezone(timedelta(hours=5))
SUITABILITY_FILE = "suitability.json"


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

    def network(self, kind: str = "sparse", all_np_parts: bool = False) -> optimizer.Network:
        """Сеть для оптимизатора. all_np_parts=True — исключить все части нацпарка, а не только главную."""
        edges = self.sparse if kind == "sparse" else self.full
        return optimizer.Network(
            patch_area=[p.area_m2 for p in self.patches], site_area=[pt.part_m2 for pt in self.points],
            pp=edges["pp"], sp=edges["sp"], ss=edges["ss"], np_id=np_id(self.patches),
            skip=tuple(np_part_ids(self.patches)) if all_np_parts else None)


def np_id(patches: Sequence[Patch]) -> int | None:
    return next((p.id for p in patches if p.np), None)


def build_network(cache_dir: Path = RAW_DIR, refresh: bool = False, max_m: float = MAX_EDGE_M) -> Built:
    """Данные OSM → пятна, площадки и рёбра графа."""
    green = osm.load_green(cache_dir, refresh)
    site_payload = osm.load_sites(cache_dir, refresh)
    patches = build_patches(green["elements"])
    sites = build_sites(site_payload["elements"], green["elements"], patches)
    blocked_osm = obstacles.load_obstacles(cache_dir, [s.geom for s in sites], refresh)
    points = planting_points(sites, patches, max_m, obstacles.obstacle_tree(blocked_osm))
    pg, sg = [p.geom for p in patches], [pt.geom for pt in points]
    full = {"pp": graph.edges_within(pg, max_m), "sp": graph.edges_between(sg, pg, max_m),
            "ss": graph.edges_within(sg, max_m)}
    park, parts = np_id(patches), np_part_ids(patches)
    sparse_sp = graph.sparse_sp(len(patches), full["pp"], full["sp"], park, parts)
    sparse = {"pp": graph.sparse_pp(len(patches), full["pp"], park, parts), "sp": sparse_sp,
              "ss": graph.sparse_ss(len(patches), full["pp"], sparse_sp, full["ss"], park, parts)}
    return Built(patches, sites, points, full, sparse, osm.snapshot_time(green), osm.snapshot_time(site_payload),
                 blocked_osm.get("osm_snapshot", ""), obstacles.counts(blocked_osm))


def to_lonlat(geom: BaseGeometry, bbox: base.Bbox = BBOX, digits: int = COORD_DIGITS) -> BaseGeometry:
    """Метры от центра рамки → градусы (обратная к base.project), с округлением координат."""
    scale_x = base.EARTH_RADIUS_M * math.cos(math.radians(bbox.lat0))

    def back(coords: np.ndarray) -> np.ndarray:
        lon = bbox.lon0 + np.degrees(coords[:, 0] / scale_x)
        lat = bbox.lat0 + np.degrees(coords[:, 1] / base.EARTH_RADIUS_M)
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
    points = [Point(base.project(lon, lat, BBOX)) for lon, lat, _ in cells]
    return STRtree(points), [float(score) for _, _, score in cells]


def patch_suit(patches: Sequence[Patch], suitability: tuple[STRtree, list[float]] | None) -> list[float | None]:
    """suit пятна — оценка ближайшей к его центроиду клетки; None, если модели нет."""
    if suitability is None:
        return [None] * len(patches)
    tree, scores = suitability
    nearest = tree.nearest([p.geom.centroid for p in patches])
    return [round(scores[int(i)], 3) for i in nearest]


def patches_geojson(patches: Sequence[Patch], suits: Sequence[float | None]) -> dict:
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": export_geom(p.geom),
         "properties": {"id": p.id, "area_m2": p.area_m2, "kind": p.kind, "name": p.name, "np": p.np,
                        "np_part": p.np_part, "suit": suit}}
        for p, suit in zip(patches, suits)]}


def sites_geojson(points: Sequence[PlantPoint], sites: Sequence[Site],
                  geocoded: Mapping[str, str] | None = None) -> dict:
    """Точки посадки. Тип, имя, площадь участка и ссылка OSM — от исходной площадки.

    Адрес: из OSM (addr:* площадки), иначе из кеша Nominatim по координатам точки, иначе null.
    """
    geocoded = geocoded or {}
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
                                        "area_m2": s.area_m2, "part_m2": pt.part_m2, "osm": s.osm}})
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


def results_json(net: optimizer.Network, scenarios_m: Sequence[int] = SCENARIOS_M, n: int = N_MAX,
                 runs: int = RANDOM_RUNS, seed: int = SEED) -> dict:
    scenarios = {str(d): optimizer.scenario(net, d, n, runs, seed) for d in scenarios_m}
    by_area = {str(d): optimizer.scenario(net, d, n, runs, seed, weight="area") for d in scenarios_m}
    return _round_floats({"weight": "count", "exclude_np": True, "n_max": n, "scenarios": scenarios,
                          "scenarios_area": by_area})


def meta_json(built: Built, seconds: float, built_at: datetime) -> dict:
    return {
        "bbox": {"south": BBOX.south, "west": BBOX.west, "north": BBOX.north, "east": BBOX.east},
        "origin": {"lat0": BBOX.lat0, "lon0": BBOX.lon0},
        "osm_snapshot": built.green_snapshot,
        "osm_sites_snapshot": built.sites_snapshot,
        "osm_obstacles_snapshot": built.obstacles_snapshot,
        "built_at": built_at.isoformat(timespec="seconds"),
        "build_seconds": round(seconds, 1),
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
    }


def write_json(path: Path, payload: Mapping) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def build(cache_dir: Path = RAW_DIR, out_dir: Path = WEB_DATA_DIR, refresh: bool = False) -> dict[str, int]:
    """Полная сборка. Возвращает размеры записанных файлов в байтах."""
    started = time.perf_counter()
    built = build_network(cache_dir, refresh)
    suits = patch_suit(built.patches, load_suitability(out_dir / SUITABILITY_FILE))
    results = results_json(built.network())
    sizes = {
        "patches.geojson": write_json(out_dir / "patches.geojson", patches_geojson(built.patches, suits)),
        "sites.geojson": write_json(out_dir / "sites.geojson",
                                    sites_geojson(built.points, built.sites, geocode.addresses(geocode.load_cache(cache_dir)))),
        "edges.json": write_json(out_dir / "edges.json", edges_json(built.sparse)),
        "results.json": write_json(out_dir / "results.json", results),
    }
    seconds = time.perf_counter() - started
    sizes["meta.json"] = write_json(out_dir / "meta.json", meta_json(built, seconds, datetime.now(UTC5)))
    return sizes


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Сборка данных AraCity для веб-карты.")
    parser.add_argument("--cache-dir", default=str(RAW_DIR), help="папка с ответами Overpass (data/snapshot — снимки)")
    parser.add_argument("--refresh", action="store_true", help="заново скачать OSM, не читать кеш")
    parser.add_argument("--out", default=str(WEB_DATA_DIR), help="куда писать файлы")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    started = time.perf_counter()
    try:
        sizes = build(Path(args.cache_dir), Path(args.out), args.refresh)
    except (RuntimeError, ValueError, OSError, KeyError) as error:
        print(f"Сборка не выполнена: {error}", file=sys.stderr)
        return 1
    for name, size in sizes.items():
        print(f"{name}: {size / 1e6:.2f} МБ")
    print(f"Время сборки: {time.perf_counter() - started:.1f} с")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
