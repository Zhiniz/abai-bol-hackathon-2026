"""Признаки клеток сетки 250 м для модели пригодности.

Город режем на квадраты 250×250 м в локальной проекции «метры от центра рамки»
(формула project() из pipeline/geo.py). Для каждой клетки считаем:

| Признак | Что это |
|---|---|
| green_share | доля площади клетки под зеленью «Среда» (парки, сады, лес, луга, кладбища…) |
| grass_share | доля площади клетки под газонами (landuse=grass) |
| dist_green_m | расстояние от центра клетки до ближайшего пятна «Среды» (0, если центр внутри) |
| dist_large_park_m | расстояние до ближайшего пятна «Среды» от 5 га (без нацпарка) |
| green_ha_500m | площадь зелени «Среда» в клетках, чьи центры ближе 500 м к центру этой клетки, га |
| buildings_per_km2 | число зданий (центров полигонов building) на км² |
| roads_km_per_km2 | длина автодорог на км² |
| y_km | север–юг, км от центра рамки (прокси предгорий; используем только в отдельном варианте) |
| comp_patches_300m | разведка: сколько пятен «Среды» в компоненте связности (порог 300 м, без нацпарка), куда входит ближайшее к центру клетки пятно |
| dist_main_network_m | разведка: расстояние до ближайшего пятна главной компоненты (самой большой по числу пятен) при 300 м |

Данные: data/snapshot/osm_green.json (зелень) и data/snapshot/osm_urban.json (здания и дороги).
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np
import shapely
from shapely import STRtree
from shapely.geometry import LineString, Polygon

from pipeline import geo
from pipeline.config import BBOX, RAW_DIR, SNAPSHOT_DIR

CELL_M = 250.0
LARGE_PARK_M2 = 50_000.0  # 5 га
NEIGHBOUR_RADIUS_M = 500.0
URBAN_SNAPSHOT = SNAPSHOT_DIR / "osm_urban.json"
URBAN_RAW = RAW_DIR / "osm_urban_raw.json"
# Дороги для машин: тротуары, тропы и лестницы не считаем — они не «серые» для пчёл.
ROAD_TYPES = (
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
    "living_street", "service", "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link",
)
FEATURES = (
    "green_share", "grass_share", "dist_green_m", "dist_large_park_m", "green_ha_500m",
    "buildings_per_km2", "roads_km_per_km2", "y_km", "comp_patches_300m", "dist_main_network_m",
)
CONNECT_D_M = 300.0  # порог связности для разведочных признаков — порог по умолчанию на карте


@dataclass
class Grid:
    """Сетка клеток: центры в метрах и номера строки/столбца."""

    x: np.ndarray
    y: np.ndarray
    row: np.ndarray
    col: np.ndarray
    cell_m: float
    x0: float
    y0: float

    def __len__(self) -> int:
        return len(self.x)

    def cell_boxes(self) -> np.ndarray:
        half = self.cell_m / 2
        return shapely.box(self.x - half, self.y - half, self.x + half, self.y + half)

    def index_of(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Номер клетки для точек (x, y) в метрах; −1, если точка вне сетки."""
        col = np.floor((np.asarray(x) - self.x0) / self.cell_m).astype(int)
        row = np.floor((np.asarray(y) - self.y0) / self.cell_m).astype(int)
        ncols = int(self.col.max()) + 1
        nrows = int(self.row.max()) + 1
        inside = (col >= 0) & (col < ncols) & (row >= 0) & (row < nrows)
        return np.where(inside, row * ncols + col, -1)


def make_grid(bbox: geo.Bbox = BBOX, cell_m: float = CELL_M) -> Grid:
    """Покрывает рамку клетками cell_m × cell_m, начиная с юго-западного угла."""
    x0, y0 = geo.project(bbox.west, bbox.south, bbox)
    x1, y1 = geo.project(bbox.east, bbox.north, bbox)
    ncols = int(math.ceil((x1 - x0) / cell_m))
    nrows = int(math.ceil((y1 - y0) / cell_m))
    row, col = np.divmod(np.arange(nrows * ncols), ncols)
    return Grid(
        x=x0 + (col + 0.5) * cell_m,
        y=y0 + (row + 0.5) * cell_m,
        row=row,
        col=col,
        cell_m=cell_m,
        x0=x0,
        y0=y0,
    )


def area_share(grid: Grid, polygons: Sequence[Polygon]) -> np.ndarray:
    """Доля площади каждой клетки, покрытой полигонами (полигоны уже слиты, не пересекаются)."""
    share = np.zeros(len(grid))
    if not polygons:
        return share
    cells = grid.cell_boxes()
    polys = np.asarray(polygons, dtype=object)
    cell_idx, poly_idx = STRtree(polys).query(cells, predicate="intersects")
    areas = shapely.area(shapely.intersection(cells[cell_idx], polys[poly_idx]))
    np.add.at(share, cell_idx, areas)
    return np.clip(share / (grid.cell_m**2), 0.0, 1.0)


def nearest_distance(grid: Grid, polygons: Sequence[Polygon]) -> np.ndarray:
    """Расстояние от центра клетки до ближайшего полигона (0 внутри)."""
    if not polygons:
        return np.full(len(grid), np.inf)
    points = shapely.points(grid.x, grid.y)
    tree = STRtree(np.asarray(polygons, dtype=object))
    (point_idx, _), dist = tree.query_nearest(points, return_distance=True, all_matches=False)
    out = np.full(len(grid), np.inf)
    out[point_idx] = dist
    return out


def neighbour_offsets(cell_m: float = CELL_M, radius_m: float = NEIGHBOUR_RADIUS_M) -> list[tuple[int, int]]:
    """Сдвиги (строка, столбец) до клеток, чьи центры не дальше radius_m. Для 250 м и 500 м — 13 клеток."""
    reach = int(radius_m // cell_m)
    return [
        (dr, dc)
        for dr in range(-reach, reach + 1)
        for dc in range(-reach, reach + 1)
        if math.hypot(dr, dc) * cell_m <= radius_m
    ]


def neighbour_sum(grid: Grid, values: np.ndarray, radius_m: float = NEIGHBOUR_RADIUS_M) -> np.ndarray:
    """Сумма значения по клеткам, чьи центры не дальше radius_m (включая саму клетку)."""
    nrows, ncols = int(grid.row.max()) + 1, int(grid.col.max()) + 1
    image = np.zeros((nrows, ncols))
    image[grid.row, grid.col] = values
    total = np.zeros_like(image)
    for dr, dc in neighbour_offsets(grid.cell_m, radius_m):
        # total[r, c] += image[r + dr, c + dc]; за краем карты — нули
        shifted = np.zeros_like(image)
        rs, rd = (slice(dr, None), slice(None, -dr or None)) if dr >= 0 else (slice(None, dr), slice(-dr, None))
        cs, cd = (slice(dc, None), slice(None, -dc or None)) if dc >= 0 else (slice(None, dc), slice(-dc, None))
        shifted[rd, cd] = image[rs, cs]
        total += shifted
    return total[grid.row, grid.col]


def connectivity_features(grid: Grid, habitat: Sequence[Polygon], d_m: float = CONNECT_D_M) -> dict[str, np.ndarray]:
    """Разведочные признаки связности (в карту не идут): компоненты пятен «Среды» при пороге d_m.

    Нацпарк (крупнейшее пятно) исключаем, как и в индексе на карте. Возвращает:
    comp_patches_300m — размер (в пятнах) компоненты ближайшего к центру клетки пятна;
    dist_main_network_m — расстояние до главной компоненты (самой большой по числу пятен).
    """
    n = len(grid)
    if len(habitat) < 2:
        return {"comp_patches_300m": np.zeros(n), "dist_main_network_m": np.full(n, np.inf)}
    areas = [p.area for p in habitat]
    park = int(np.argmax(areas))
    rest = [p for i, p in enumerate(habitat) if i != park]
    parent = list(range(len(rest)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in geo.pairs_within(rest, d_m):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    roots = np.array([find(i) for i in range(len(rest))])
    sizes = np.bincount(roots, minlength=len(rest))
    main = int(np.argmax(sizes))
    points = shapely.points(grid.x, grid.y)
    (cell_idx, patch_idx) = STRtree(np.asarray(rest, dtype=object)).query_nearest(points, all_matches=False)
    comp = np.zeros(n)
    comp[cell_idx] = sizes[roots[patch_idx]]
    return {"comp_patches_300m": comp,
            "dist_main_network_m": nearest_distance(grid, [p for i, p in enumerate(rest) if roots[i] == main])}


def count_points(grid: Grid, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Сколько точек попало в каждую клетку."""
    idx = grid.index_of(x, y)
    idx = idx[idx >= 0]
    return np.bincount(idx, minlength=len(grid)).astype(float)


def line_length(grid: Grid, lines: Sequence[LineString]) -> np.ndarray:
    """Длина линий (м) внутри каждой клетки."""
    out = np.zeros(len(grid))
    if not lines:
        return out
    cells = grid.cell_boxes()
    arr = np.asarray(lines, dtype=object)
    cell_idx, line_idx = STRtree(arr).query(cells, predicate="intersects")
    lengths = shapely.length(shapely.intersection(cells[cell_idx], arr[line_idx]))
    np.add.at(out, cell_idx, lengths)
    return out


# ---------- OSM: здания и дороги ----------

def urban_query(bbox: geo.Bbox = BBOX) -> str:
    """Запрос Overpass: центры зданий и линии автодорог."""
    area = f"({bbox.south},{bbox.west},{bbox.north},{bbox.east})"
    roads = "|".join(ROAD_TYPES)
    return (
        f"[out:json][timeout:{geo.OVERPASS_TIMEOUT_S}];"
        f'way["building"]{area};out center qt;'
        f'way["highway"~"^({roads})$"]{area};out geom qt;'
    )


def compact_urban(payload: Mapping) -> dict:
    """Ужимаем ответ Overpass: центры зданий [lon, lat] и линии дорог [[lon, lat], ...] (5 знаков)."""
    buildings, roads = [], []
    for element in payload["elements"]:
        tags = element.get("tags") or {}
        if "building" in tags and "center" in element:
            c = element["center"]
            buildings.append([round(c["lon"], 5), round(c["lat"], 5)])
        elif "highway" in tags and element.get("geometry"):
            line = [[round(p["lon"], 5), round(p["lat"], 5)] for p in element["geometry"] if p]
            if len(line) >= 2:
                roads.append(line)
    return {
        "source": "OpenStreetMap via Overpass API, © OpenStreetMap contributors, ODbL 1.0",
        "osm_snapshot": payload.get("osm3s", {}).get("timestamp_osm_base"),
        "query": urban_query(),
        "buildings": buildings,
        "roads": roads,
    }


def load_urban(refresh: bool = False) -> dict | None:
    """Здания и дороги: из снимка, иначе из Overpass. None, если сеть недоступна."""
    if URBAN_SNAPSHOT.exists() and not refresh:
        return json.loads(URBAN_SNAPSHOT.read_text(encoding="utf-8"))
    try:
        payload = geo.fetch_overpass(urban_query(), URBAN_RAW, refresh)
    except RuntimeError as error:
        print(f"Здания и дороги не загружены ({error}); признаки застройки будут нулевыми.")
        return None
    urban = compact_urban(payload)
    URBAN_SNAPSHOT.write_text(json.dumps(urban, separators=(",", ":")), encoding="utf-8")
    return urban


def load_green(cache_dir: Path = SNAPSHOT_DIR) -> dict:
    return json.loads((cache_dir / geo.CACHE_NAME).read_text(encoding="utf-8"))


# ---------- Сборка таблицы признаков ----------

def compute_features(
    grid: Grid,
    habitat: Sequence[Polygon],
    grass: Sequence[Polygon],
    urban: Mapping | None,
    bbox: geo.Bbox = BBOX,
) -> dict[str, np.ndarray]:
    """Все признаки для всех клеток. habitat/grass — пятна в метрах (из geo.collect_patches)."""
    green_share = area_share(grid, habitat)
    areas = [p.area for p in habitat]
    np_index = int(np.argmax(areas)) if areas else -1  # нацпарк = крупнейшее пятно
    large = [p for i, p in enumerate(habitat) if p.area >= LARGE_PARK_M2 and i != np_index]
    features = {
        "green_share": green_share,
        "grass_share": area_share(grid, grass),
        "dist_green_m": nearest_distance(grid, habitat),
        "dist_large_park_m": nearest_distance(grid, large),
        "green_ha_500m": neighbour_sum(grid, green_share * grid.cell_m**2) / geo.M2_PER_HA,
        "y_km": grid.y / 1000.0,
        **connectivity_features(grid, habitat),
    }
    cell_km2 = (grid.cell_m / 1000.0) ** 2
    if urban:
        bx, by = _project_many(urban["buildings"], bbox)
        features["buildings_per_km2"] = count_points(grid, bx, by) / cell_km2
        lines = [LineString(np.column_stack(_project_many(line, bbox))) for line in urban["roads"]]
        features["roads_km_per_km2"] = line_length(grid, lines) / 1000.0 / cell_km2
    else:
        features["buildings_per_km2"] = np.zeros(len(grid))
        features["roads_km_per_km2"] = np.zeros(len(grid))
    return {name: features[name] for name in FEATURES}


def _project_many(lonlat: Sequence[Sequence[float]], bbox: geo.Bbox) -> tuple[np.ndarray, np.ndarray]:
    """Векторная версия geo.project: массив [lon, lat] → (x, y) в метрах."""
    arr = np.asarray(lonlat, dtype=float).reshape(-1, 2)
    x = geo.EARTH_RADIUS_M * math.cos(math.radians(bbox.lat0)) * np.radians(arr[:, 0] - bbox.lon0)
    y = geo.EARTH_RADIUS_M * np.radians(arr[:, 1] - bbox.lat0)
    return x, y


def project_points(lon: Sequence[float], lat: Sequence[float], bbox: geo.Bbox = BBOX) -> tuple[np.ndarray, np.ndarray]:
    return _project_many(np.column_stack([lon, lat]), bbox)


def build(refresh: bool = False, bbox: geo.Bbox = BBOX) -> tuple[Grid, dict[str, np.ndarray], dict]:
    """Сетка + признаки из снимков OSM. Возвращает и метаданные для отчёта."""
    payload = load_green()
    habitat = geo.collect_patches(payload["elements"], (geo.HABITAT_TAGS,), bbox)
    grass = geo.collect_patches(payload["elements"], (geo.GRASS_TAGS,), bbox)
    urban = load_urban(refresh)
    grid = make_grid(bbox)
    features = compute_features(grid, habitat, grass, urban, bbox)
    meta = {
        "osm_green_snapshot": payload.get("osm3s", {}).get("timestamp_osm_base"),
        "osm_urban_snapshot": urban.get("osm_snapshot") if urban else None,
        "habitat_patches": len(habitat),
        "grass_patches": len(grass),
        "buildings": len(urban["buildings"]) if urban else 0,
        "roads": len(urban["roads"]) if urban else 0,
        "cells": len(grid),
    }
    return grid, features, meta
