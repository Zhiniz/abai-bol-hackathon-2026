"""Модель пригодности клеток города для опылителей.

Идея для жюри одной фразой: берём клетки 250 м, где люди видели пчёл, журчалок или бабочек,
и клетки, где те же люди видели другие растения и насекомых, но не опылителей; учим
логистическую регрессию отличать первые от вторых по признакам из OpenStreetMap и честно
проверяем её на районах города, которых она не видела (пространственная блочная проверка).

Запуск:  python -m pipeline.model [--refresh]
  --refresh  заново скачать GBIF и здания/дороги из OSM (иначе — снимки из data/snapshot)
Выход:   web/public/data/suitability.json, docs/media/model-suitability.png
План и результаты: docs/evals/model.md
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Mapping, Sequence

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from pipeline import features as feat
from pipeline import gbif
from pipeline.config import BBOX, ROOT, SEED, WEB_DATA_DIR, base

BLOCK_M = 2000.0
N_FOLDS = 5
SUITABILITY_PATH = WEB_DATA_DIR / "suitability.json"
FIGURE_PATH = ROOT / "docs" / "media" / "model-suitability.png"
# Признаки основной модели. y_km (север–юг) сюда не входит: он может выучить «где ходят
# натуралисты», а не «какое место». Его пробуем только в отдельном варианте.
MODEL_FEATURES = (
    "green_share", "grass_share", "dist_green_m", "dist_large_park_m", "green_ha_500m",
    "buildings_per_km2", "roads_km_per_km2",
)
# Эти признаки сильно скошены (много нулей и длинный хвост) — для логрега берём log(1 + x).
LOG_FEATURES = ("dist_green_m", "dist_large_park_m", "green_ha_500m", "buildings_per_km2", "roads_km_per_km2")
# Наибольшая возможная green_ha_500m: все 13 соседних клеток целиком зелёные (13 × 6,25 га).
CIRCLE_500_HA = len(feat.neighbour_offsets()) * feat.CELL_M**2 / base.M2_PER_HA
EXPERT_WEIGHTS = {"green_share": 0.4, "green_500_share": 0.3, "near_large_park": 0.3}
EXPERT_DIST_SCALE_M = 300.0


# ---------- Метки и блоки ----------

def cell_counts(grid: feat.Grid, records: Sequence[Mapping], bbox: base.Bbox = BBOX) -> np.ndarray:
    """Сколько записей GBIF попало в каждую клетку."""
    if not records:
        return np.zeros(len(grid))
    x, y = feat.project_points([r["lon"] for r in records], [r["lat"] for r in records], bbox)
    return feat.count_points(grid, x, y)


def make_labels(presence_counts: np.ndarray, background_counts: np.ndarray) -> np.ndarray:
    """1 — есть опылители; 0 — есть только фоновые записи; −1 — записей нет (в обучение не идёт)."""
    labels = np.full(len(presence_counts), -1)
    labels[(background_counts > 0) & (presence_counts == 0)] = 0
    labels[presence_counts > 0] = 1
    return labels


def block_ids(grid: feat.Grid, block_m: float = BLOCK_M) -> np.ndarray:
    """Номер блока 2×2 км для каждой клетки (блоки — квадраты от юго-западного угла)."""
    bx = np.floor((grid.x - grid.x0) / block_m).astype(int)
    by = np.floor((grid.y - grid.y0) / block_m).astype(int)
    return by * (bx.max() + 1) + bx


def assign_folds(blocks: np.ndarray, n_folds: int = N_FOLDS, seed: int = SEED) -> np.ndarray:
    """Случайно раскладываем блоки по фолдам: все клетки одного блока — в одном фолде."""
    unique = np.unique(blocks)
    order = np.random.default_rng(seed).permutation(len(unique))
    fold_of_block = dict(zip(unique[order], np.arange(len(unique)) % n_folds))
    return np.array([fold_of_block[b] for b in blocks])


# ---------- Модели и базы ----------

def design_matrix(table: Mapping[str, np.ndarray], names: Sequence[str]) -> np.ndarray:
    """Столбцы признаков; скошенные — через log(1 + x)."""
    cols = [np.log1p(table[n]) if n in LOG_FEATURES else table[n] for n in names]
    return np.column_stack(cols).astype(float)


def make_logreg():
    """Стандартизация + логистическая регрессия: коэффициент = вклад признака на 1 станд. отклонение."""
    return make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000))


def make_boosting():
    return HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, random_state=SEED)


def expert_score(table: Mapping[str, np.ndarray]) -> np.ndarray:
    """Экспертная формула без обучения: зелень в клетке, зелень вокруг и близость крупного парка."""
    green_500_share = np.clip(table["green_ha_500m"] / CIRCLE_500_HA, 0, 1)
    near_large = np.exp(-table["dist_large_park_m"] / EXPERT_DIST_SCALE_M)
    w = EXPERT_WEIGHTS
    return w["green_share"] * table["green_share"] + w["green_500_share"] * green_500_share + w["near_large_park"] * near_large


BASELINES: Mapping[str, Callable[[Mapping[str, np.ndarray]], np.ndarray]] = {
    "base: ближе к парку ≥5 га": lambda t: -t["dist_large_park_m"],
    "base: доля зелени": lambda t: t["green_share"],
    "expert: формула": expert_score,
}


@dataclass
class CvResult:
    name: str
    folds: list[float]

    @property
    def mean(self) -> float:
        return float(np.mean(self.folds))

    @property
    def sd(self) -> float:
        return float(np.std(self.folds, ddof=1))


def _fold_auc(y: np.ndarray, score: np.ndarray) -> float:
    return float(roc_auc_score(y, score)) if len(np.unique(y)) == 2 else float("nan")


def cv_model(name: str, make, X: np.ndarray, y: np.ndarray, folds: np.ndarray) -> CvResult:
    """Блочная кросс-валидация: учим на 4 фолдах, AUC — на пятом."""
    aucs = []
    for k in range(folds.max() + 1):
        train, test = folds != k, folds == k
        model = make().fit(X[train], y[train])
        aucs.append(_fold_auc(y[test], model.predict_proba(X[test])[:, 1]))
    return CvResult(name, aucs)


def cv_score(name: str, score: np.ndarray, y: np.ndarray, folds: np.ndarray) -> CvResult:
    """База без обучения: AUC её оценки на тех же тестовых фолдах."""
    return CvResult(name, [_fold_auc(y[folds == k], score[folds == k]) for k in range(folds.max() + 1)])


def rank01(values: np.ndarray) -> np.ndarray:
    """Ранговая нормировка в 0..1: 1 — лучшая клетка, 0 — худшая (одинаковые значения — один ранг)."""
    order = values.argsort(kind="stable")
    ranks = np.empty(len(values))
    ranks[order] = np.arange(len(values))
    _, inverse = np.unique(values, return_inverse=True)
    mean_rank = np.bincount(inverse, weights=ranks) / np.bincount(inverse)
    ranks = mean_rank[inverse]
    return ranks / max(len(values) - 1, 1)


def choose(model: CvResult, best_base: CvResult, min_wins: int = 4) -> bool:
    """Правило из плана: средний AUC выше лучшей базы и победа хотя бы в 4 из 5 фолдов."""
    wins = sum(m > b for m, b in zip(model.folds, best_base.folds))
    return model.mean > best_base.mean and wins >= min_wins


# ---------- Выход ----------

def suitability_payload(
    grid: feat.Grid, score: np.ndarray, model_name: str, chosen: CvResult, best_base: CvResult,
    coefficients: Mapping[str, float], extra: Mapping, bbox: base.Bbox = BBOX,
) -> dict:
    """Формат docs/DATA-CONTRACT.md + поля сверх контракта (веб их игнорирует)."""
    lon, lat = zip(*(base.unproject(x, y, bbox) for x, y in zip(grid.x, grid.y)))
    cells = [[round(lo, 5), round(la, 5), round(float(s), 3)] for lo, la, s in zip(lon, lat, score)]
    return {
        "cell_m": int(grid.cell_m),
        "cells": cells,
        "model": model_name,
        "auc_cv": round(chosen.mean, 3),
        "auc_baseline": round(best_base.mean, 3),
        "run_at": datetime.now(gbif.TZ_ALMATY).isoformat(timespec="seconds"),
        # --- сверх контракта ---
        "auc_cv_sd": round(chosen.sd, 3),
        "baseline": best_base.name,
        "coefficients": {k: round(v, 3) for k, v in coefficients.items()},
        **extra,
    }


def plot(grid: feat.Grid, score: np.ndarray, presence_xy, background_xy, title: str, path: Path = FIGURE_PATH) -> None:
    """Тепловая карта оценки + точки наблюдений."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    nrows, ncols = int(grid.row.max()) + 1, int(grid.col.max()) + 1
    image = np.full((nrows, ncols), np.nan)
    image[grid.row, grid.col] = score
    extent = [grid.x0 / 1000, (grid.x0 + ncols * grid.cell_m) / 1000, grid.y0 / 1000, (grid.y0 + nrows * grid.cell_m) / 1000]
    fig, ax = plt.subplots(figsize=(10, 8), dpi=130)
    im = ax.imshow(image, origin="lower", extent=extent, cmap="YlGn", vmin=0, vmax=1)
    ax.scatter(background_xy[0] / 1000, background_xy[1] / 1000, s=1, c="#9e9e9e", alpha=0.25, label="фон: другие наблюдения")
    ax.scatter(presence_xy[0] / 1000, presence_xy[1] / 1000, s=4, c="#c2185b", alpha=0.7, label="опылители (GBIF)")
    ax.set_xlabel("км на восток от центра рамки")
    ax.set_ylabel("км на север от центра рамки")
    ax.set_title(title)
    ax.legend(loc="upper right", markerscale=4, fontsize=8)
    fig.colorbar(im, ax=ax, shrink=0.8, label="пригодность (ранг 0..1)")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)


def _row(r: CvResult) -> str:
    folds = " · ".join(f"{a:.3f}" for a in r.folds)
    return f"| {r.name} | {r.mean:.3f} ± {r.sd:.3f} | {folds} |"


def robustness(grid: feat.Grid, table: Mapping[str, np.ndarray], labels: np.ndarray, tag: str) -> list[CvResult]:
    """Та же проверка на другом определении presence: логрег против баз."""
    used = labels >= 0
    folds = assign_folds(block_ids(grid))[used]
    sub = {k: v[used] for k, v in table.items()}
    y = labels[used]
    return [
        cv_model(f"logreg ({tag}; клеток {int(y.sum())}/{int((y == 0).sum())})", make_logreg,
                 design_matrix(sub, MODEL_FEATURES), y, folds),
        *(cv_score(f"{name} ({tag})", fn(sub), y, folds) for name, fn in BASELINES.items()),
    ]


def run(refresh: bool = False) -> dict:
    """Весь прогон: данные → признаки → проверка → финальная модель → файлы."""
    pol_snap, bg_snap = gbif.load_all(refresh)
    pollinators, background = gbif.records_of(pol_snap), gbif.records_of(bg_snap)
    grid, table, meta = feat.build(refresh)

    pres = cell_counts(grid, pollinators)
    bees = cell_counts(grid, [r for r in pollinators if r["taxon"] in gbif.BEES_AND_HOVERFLIES])
    bg = cell_counts(grid, background)
    labels = make_labels(pres, bg)
    used = labels >= 0
    y = labels[used]
    folds = assign_folds(block_ids(grid))[used]
    sub = {k: v[used] for k, v in table.items()}

    X = design_matrix(sub, MODEL_FEATURES)
    X_lat = design_matrix(sub, (*MODEL_FEATURES, "y_km"))
    results = [
        cv_model("logreg", make_logreg, X, y, folds),
        cv_model("logreg + y_km (утечка?)", make_logreg, X_lat, y, folds),
        cv_model("boosting (HGB)", make_boosting, X, y, folds),
        *(cv_score(name, fn(sub), y, folds) for name, fn in BASELINES.items()),
    ]
    by_name = {r.name: r for r in results}
    bases = [r for r in results if r.name.startswith("base:")]
    best_base = max(bases, key=lambda r: r.mean)
    logreg_ok = choose(by_name["logreg"], best_base)

    # Устойчивость 1: только пчёлы и журчалки (без бабочек и молей).
    # Клетки только с бабочками — тоже «наблюдали, а пчёл нет», поэтому идут в фон.
    labels_b = make_labels(bees, bg + (pres - bees))
    # Устойчивость 2: только наблюдения людей — у фона почти все записи такие, а музейные
    # экземпляры часто привязаны к «центру Алма-Аты», а не к месту сбора.
    human = [r for r in pollinators if r["basisOfRecord"] == "HUMAN_OBSERVATION"]
    labels_h = make_labels(cell_counts(grid, human), bg)
    sensitivity = [
        *robustness(grid, table, labels_b, "пчёлы+журчалки"),
        *robustness(grid, table, labels_h, "только HUMAN_OBSERVATION"),
    ]

    final = make_logreg().fit(X, y)
    coefs = dict(zip(MODEL_FEATURES, final[-1].coef_[0].tolist()))
    if logreg_ok:
        raw_score = final.predict_proba(design_matrix(table, MODEL_FEATURES))[:, 1]
        model_name, chosen = "logreg", by_name["logreg"]
    else:
        raw_score = expert_score(table)
        model_name, chosen = "expert", by_name["expert: формула"]
    score = rank01(raw_score)

    extra = {
        "features": list(MODEL_FEATURES),
        "log_features": list(LOG_FEATURES),
        "coefficients_note": (
            "логрег на всех размеченных клетках, стандартизованные признаки (скошенные — log1p); "
            "знак + значит «больше признак — чаще опылители, чем фон». "
            + ("Оценка в cells — НЕ логрег, а экспертная формула: логрег не прошёл правило выбора."
               if model_name == "expert" else "Оценка в cells — этот логрег.")
        ),
        "expert_formula": (
            f"{EXPERT_WEIGHTS['green_share']}·green_share + {EXPERT_WEIGHTS['green_500_share']}·(green_ha_500m/"
            f"{CIRCLE_500_HA:g}) + {EXPERT_WEIGHTS['near_large_park']}·exp(−dist_large_park_m/{EXPERT_DIST_SCALE_M:g})"
        ),
        "auc_mean": {r.name: round(r.mean, 3) for r in results},
        "auc_folds": {r.name: [round(a, 3) for a in r.folds] for r in results},
        "cv": {"block_m": int(BLOCK_M), "folds": N_FOLDS, "seed": SEED},
        "n_cells": {"presence": int((labels == 1).sum()), "background": int((labels == 0).sum()), "all": len(grid)},
        "gbif_records": {"pollinators": len(pollinators), "background": len(background)},
        "score": "ранг 0..1 среди всех клеток рамки",
    }
    payload = suitability_payload(grid, score, model_name, chosen, best_base, coefs, extra)
    SUITABILITY_PATH.parent.mkdir(parents=True, exist_ok=True)
    SUITABILITY_PATH.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    pxy = feat.project_points([r["lon"] for r in pollinators], [r["lat"] for r in pollinators])
    bxy = feat.project_points([r["lon"] for r in background], [r["lat"] for r in background])
    plot(grid, score, pxy, bxy, f"Пригодность для опылителей ({model_name}), клетки 250 м")

    report = [
        f"Прогон {payload['run_at']}: `python -m pipeline.model{' --refresh' if refresh else ''}`",
        f"OSM: {meta}",
        f"GBIF опылители: {len(pollinators)} записей; {dict(Counter(r['taxon'] for r in pollinators).most_common())}",
        f"GBIF фон: {len(background)} записей; {dict(Counter(r['taxon'] for r in background).most_common())}",
        f"Клеток: presence {extra['n_cells']['presence']}, background {extra['n_cells']['background']}, всего {len(grid)}",
        "",
        "| Модель / база | AUC, среднее ± sd | По фолдам 1–5 |",
        "|---|---|---|",
        *(_row(r) for r in results),
        *(_row(r) for r in sensitivity),
        "",
        f"Лучшая база: {best_base.name}. Логрег проходит правило: {logreg_ok}. В файл: {model_name}.",
        "Коэффициенты логрега: " + ", ".join(f"{k} {v:+.3f}" for k, v in coefs.items()),
        f"Размер {SUITABILITY_PATH.relative_to(ROOT)}: {SUITABILITY_PATH.stat().st_size} байт",
    ]
    print("\n".join(report))
    return payload


def seed_check(n_seeds: int) -> None:
    """Проверка после прогона (в правило выбора НЕ входит): зависит ли вывод от того,
    как блоки случайно разложены по фолдам. Повторяем блочную проверку с seed 1..n."""
    pol_snap, bg_snap = gbif.load_all(False)
    grid, table, _ = feat.build(False)
    labels = make_labels(cell_counts(grid, gbif.records_of(pol_snap)), cell_counts(grid, gbif.records_of(bg_snap)))
    used = labels >= 0
    y = labels[used]
    sub = {k: v[used] for k, v in table.items()}
    X = design_matrix(sub, MODEL_FEATURES)
    blocks = block_ids(grid)
    rows = []
    for seed in range(1, n_seeds + 1):
        folds = assign_folds(blocks, N_FOLDS, seed)[used]
        lr = cv_model("logreg", make_logreg, X, y, folds)
        green = cv_score("green", sub["green_share"], y, folds)
        expert = cv_score("expert", expert_score(sub), y, folds)
        rows.append((lr.mean, green.mean, expert.mean, choose(lr, green)))
    arr = np.array([r[:3] for r in rows])
    diff = arr[:, 0] - arr[:, 1]
    print(f"seed 1..{n_seeds}: средний AUC logreg {arr[:, 0].mean():.3f}, доля зелени {arr[:, 1].mean():.3f}, "
          f"экспертная формула {arr[:, 2].mean():.3f}")
    print(f"logreg − доля зелени: от {diff.min():+.3f} до {diff.max():+.3f}; "
          f"правило выбора выполнено в {sum(r[3] for r in rows)} из {n_seeds}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Модель пригодности клеток для опылителей.")
    parser.add_argument("--refresh", action="store_true", help="скачать GBIF и OSM заново")
    parser.add_argument("--seed-check", type=int, metavar="N", help="только проверка устойчивости: N раскладок блоков")
    args = parser.parse_args(argv)
    if args.seed_check:
        seed_check(args.seed_check)
    else:
        run(args.refresh)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
