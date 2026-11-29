"""Картинка к разбору кейсов: группы зелёных зон при пороге 300 м и точки из пробы рычага.

Запуск:  python scripts/plot_green_network.py [--refresh] [--cache-dir DIR] [--out FILE]
Данные:  тот же кеш OSM, что у probe_green_network.py; сценарий — как в разделе 8.3 разбора.
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path
from typing import Sequence

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import patheffects  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, Rectangle  # noqa: E402
from shapely.geometry import Polygon  # noqa: E402

import probe_bridges as bridges  # noqa: E402
import probe_green_network as base  # noqa: E402

# Три первых слота категориальной палитры в фиксированном порядке; парк — нейтральный фон.
COLORS = {"main": "#2a78d6", "other": "#eb6834", "isolated": "#1baf7a"}
PARK_COLOR = "#e6e5e0"
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
TAGSET = "Среда"
FIGSIZE = (12.0, 10.4)
DPI = 150
SCALE_BAR_M = 5000
SCALE_GAP_M = 800
PATCH_FORMS = ("пятно", "пятна", "пятен")
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "docs" / "media" / "green-network-300m.png"


def classify(labels: Sequence[int]) -> list[str]:
    """Категория пятна: основная группа, другая группа или одиночное пятно."""
    sizes = Counter(labels)
    main = min(sizes, key=lambda label: (-sizes[label], label))
    return ["isolated" if sizes[label] == 1 else "main" if label == main else "other" for label in labels]


def plural(count: int, forms: Sequence[str] = PATCH_FORMS) -> str:
    """Согласование с числом: 1 пятно, 2 пятна, 5 пятен."""
    tail, teen = count % 10, count % 100
    if tail == 1 and teen != 11:
        return forms[0]
    if tail in (2, 3, 4) and teen not in (12, 13, 14):
        return forms[1]
    return forms[2]


def _rings(patches: Sequence[Polygon]) -> list[np.ndarray]:
    return [np.asarray(patch.exterior.coords) for patch in patches]


def _halo() -> list:
    return [patheffects.withStroke(linewidth=3, foreground=SURFACE)]


def _draw_patches(ax, park: Polygon, patches: Sequence[Polygon], categories: Sequence[str]) -> None:
    ax.add_collection(PolyCollection(_rings([park]), facecolors=PARK_COLOR, edgecolors="none"))
    colors = [COLORS[category] for category in categories]
    ax.add_collection(PolyCollection(_rings(patches), facecolors=colors, edgecolors=colors, linewidths=0.6))
    lonely = [patch.centroid for patch, category in zip(patches, categories) if category == "isolated"]
    ax.scatter([p.x for p in lonely], [p.y for p in lonely], s=14, color=COLORS["isolated"], linewidths=0, zorder=3)
    spot = park.representative_point()
    ax.text(spot.x, spot.y, "нацпарк\n(в расчёт не входит)", ha="center", va="center", fontsize=9, color=INK_SECONDARY)


def _draw_points(ax, points: Sequence[bridges.Candidate]) -> None:
    for number, point in enumerate(points, start=1):
        ax.plot(point.x, point.y, marker="*", markersize=17, color=INK, markeredgecolor=SURFACE, markeredgewidth=1.5, zorder=5)
        ax.annotate(
            str(number), (point.x, point.y), xytext=(7, 7), textcoords="offset points",
            fontsize=11, fontweight="bold", color=INK, path_effects=_halo(), zorder=6,
        )


def _draw_frame(ax, bbox: base.Bbox) -> None:
    west, south = base.project(bbox.west, bbox.south, bbox)
    east, north = base.project(bbox.east, bbox.north, bbox)
    ax.add_patch(Rectangle((west, south), east - west, north - south, fill=False, edgecolor=INK_SECONDARY, linewidth=0.8))
    # Линейка масштаба — над рамкой, чтобы не пересекать данные.
    bar_x, bar_y = east - SCALE_BAR_M, north + SCALE_GAP_M
    ax.plot([bar_x, east], [bar_y, bar_y], color=INK, linewidth=2, solid_capstyle="butt", clip_on=False)
    ax.text(bar_x - 350, bar_y, "5 км", ha="right", va="center", fontsize=10, color=INK)
    ax.set_xlim(west - 300, east + 300)
    ax.set_ylim(south - 300, north + 300)
    ax.set_aspect("equal")
    ax.set_axis_off()


def _legend(ax, categories: Sequence[str], labels: Sequence[int], points_count: int) -> None:
    counts = Counter(categories)
    other_groups = len({label for label, category in zip(labels, categories) if category == "other"})
    handles = [
        Patch(color=COLORS["main"], label=f"основная группа: {counts['main']} {plural(counts['main'])}"),
        Patch(color=COLORS["other"], label=f"другие группы: {other_groups}, в них {counts['other']} {plural(counts['other'])}"),
        Patch(color=COLORS["isolated"], label=f"одиночные пятна: {counts['isolated']}"),
        Line2D([], [], marker="*", color="none", markerfacecolor=INK, markeredgecolor=SURFACE, markersize=15,
               label=f"точки 1–{points_count} из пробы рычага (середины разрывов)"),
    ]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.01), ncol=2, frameon=False, fontsize=11, labelcolor=INK)


def render(elements: Sequence[dict], snapshot: str, out_path: Path) -> Path:
    """Рисует сценарий правила из раздела 8.3: «Среда», без нацпарка, вес по числу пятен."""
    everything = base.collect_patches(elements, base.TAGSETS[TAGSET], base.BBOX)
    if len(everything) < 3:
        raise ValueError("для картинки нужно хотя бы три пятна")
    park = max(everything, key=lambda patch: patch.area)
    patches = bridges.without_largest(everything)
    labels = bridges.label_components(len(patches), base.pairs_within(patches, bridges.FLIGHT_M))
    candidates = bridges.find_candidates(patches, labels, bridges.FLIGHT_M)
    state = bridges.initial_state([1.0] * len(patches), labels)
    steps = bridges.greedy(state, [candidate.links for candidate in candidates], bridges.TOP_POINTS)
    categories = classify(labels)

    figure, ax = plt.subplots(figsize=FIGSIZE, dpi=DPI, facecolor=SURFACE)
    _draw_patches(ax, park, patches, categories)
    _draw_points(ax, [candidates[step.candidate] for step in steps])
    _draw_frame(ax, base.BBOX)
    _legend(ax, categories, labels, len(steps))
    ax.text(
        0.0, 1.085, f"Зелёные зоны Алматы: что связано при дальности перелёта {bridges.FLIGHT_M} м",
        transform=ax.transAxes, ha="left", va="bottom", fontsize=16, fontweight="bold", color=INK,
    )
    ax.text(
        0.0, 1.02,
        f"Набор «{TAGSET}» из OpenStreetMap, снимок {snapshot[:10]}. Рамка — прямоугольник, не граница города.\n"
        "© участники OpenStreetMap, лицензия ODbL",
        transform=ax.transAxes, ha="left", va="bottom", fontsize=10, color=INK_SECONDARY,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(out_path, dpi=DPI, facecolor=SURFACE, bbox_inches="tight")
    plt.close(figure)
    return out_path


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Картинка: группы зелёных зон и точки из пробы рычага.")
    parser.add_argument("--refresh", action="store_true", help="заново скачать данные OSM, не читать кеш")
    parser.add_argument("--cache-dir", default=str(base.DEFAULT_CACHE_DIR), help="папка с кешем ответа Overpass")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="куда сохранить PNG")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    query = base.build_overpass_query(base.BBOX, (base.HABITAT_TAGS, base.GRASS_TAGS))
    try:
        payload = base.fetch_overpass(query, Path(args.cache_dir) / base.CACHE_NAME, args.refresh)
        snapshot = payload.get("osm3s", {}).get("timestamp_osm_base", "неизвестно")
        out_path = render(payload["elements"], snapshot, Path(args.out))
    except (RuntimeError, ValueError, OSError, KeyError) as error:
        print(f"Картинка не построена: {error}", file=sys.stderr)
        return 1
    print(f"Сохранено: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
