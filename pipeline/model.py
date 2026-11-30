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
from pipeline import gbif, geo
from pipeline.config import BBOX, ROOT, SEED, WEB_DATA_DIR

BLOCK_M = 2000.0
N_FOLDS = 5
# Буфер блочной проверки: клетки ближе BUFFER_M (центр к центру) к любой клетке тестового фолда
# в обучение не идут. Признак green_ha_500m суммирует зелень в 500 м — без буфера он «подсматривает»
# в тестовый блок через границу (замечание техаудитора, раунд 1).
BUFFER_M = 500.0
SUITABILITY_PATH = WEB_DATA_DIR / "suitability.json"
FIGURE_PATH = ROOT / "docs" / "media" / "model-suitability.png"
# Признаки основной модели. y_km (север–юг) сюда не входит: он может выучить «где ходят
# натуралисты», а не «какое место». Его пробуем только в отдельном варианте.
MODEL_FEATURES = (
    "green_share", "grass_share", "dist_green_m", "dist_large_park_m", "green_ha_500m",
    "buildings_per_km2", "roads_km_per_km2",
)
# Эти признаки сильно скошены (много нулей и длинный хвост) — для логрега берём log(1 + x).
LOG_FEATURES = ("dist_green_m", "dist_large_park_m", "green_ha_500m", "buildings_per_km2", "roads_km_per_km2",
                "comp_patches_300m", "dist_main_network_m")
# Наибольшая возможная green_ha_500m: все 13 соседних клеток целиком зелёные (13 × 6,25 га).
CIRCLE_500_HA = len(feat.neighbour_offsets()) * feat.CELL_M**2 / geo.M2_PER_HA
# Разведка (на карту не влияет): есть ли в данных GBIF сигнал связности сети пятен.
CONNECTIVITY_FEATURES = ("comp_patches_300m", "dist_main_network_m")
EXPERT_WEIGHTS = {"green_share": 0.4, "green_500_share": 0.3, "near_large_park": 0.3}
EXPERT_DIST_SCALE_M = 300.0


# ---------- Метки и блоки ----------

def cell_counts(grid: feat.Grid, records: Sequence[Mapping], bbox: geo.Bbox = BBOX) -> np.ndarray:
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


def buffer_exclusions(grid: feat.Grid, folds_all: np.ndarray, used: np.ndarray,
                      radius_m: float = BUFFER_M) -> list[np.ndarray]:
    """Для каждого фолда k — какие размеченные клетки нельзя брать в обучение.

    Это клетки, чей центр не дальше radius_m от центра хоть одной клетки фолда k (все клетки сетки
    тестовых блоков, а не только размеченные). Сами клетки фолда k тоже сюда входят.
    folds_all — фолд каждой клетки сетки, used — маска размеченных клеток.
    """
    return [(feat.neighbour_sum(grid, (folds_all == k).astype(float), radius_m) > 0)[used]
            for k in range(int(folds_all.max()) + 1)]


def cv_model(name: str, make, X: np.ndarray, y: np.ndarray, folds: np.ndarray,
             exclude: Sequence[np.ndarray] | None = None) -> CvResult:
    """Блочная кросс-валидация: учим на 4 фолдах (без буферной полосы exclude[k]), AUC — на пятом."""
    aucs = []
    for k in range(folds.max() + 1):
        train, test = folds != k, folds == k
        if exclude is not None:
            train = train & ~exclude[k]
        model = make().fit(X[train], y[train])
        aucs.append(_fold_auc(y[test], model.predict_proba(X[test])[:, 1]))
    return CvResult(name, aucs)


def cv_score(name: str, score: np.ndarray, y: np.ndarray, folds: np.ndarray) -> CvResult:
    """База без обучения: AUC её оценки на тех же тестовых фолдах."""
    return CvResult(name, [_fold_auc(y[folds == k], score[folds == k]) for k in range(folds.max() + 1)])


def nested_best_base(scores: Mapping[str, np.ndarray], y: np.ndarray, folds: np.ndarray) -> tuple[CvResult, list[str]]:
    """Лучшая база, выбранная без тестового фолда: для фолда k берём базу с лучшим AUC на остальных
    фолдах и записываем её AUC на фолде k. Возвращает результат и какую базу выбрали в каждом фолде."""
    aucs, picked = [], []
    for k in range(folds.max() + 1):
        train, test = folds != k, folds == k
        name = max(scores, key=lambda n: (_fold_auc(y[train], scores[n][train]), n))
        picked.append(name)
        aucs.append(_fold_auc(y[test], scores[name][test]))
    return CvResult("база, выбранная на обучающих фолдах", aucs), picked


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
    coefficients: Mapping[str, float], extra: Mapping, bbox: geo.Bbox = BBOX,
) -> dict:
    """Формат docs/DATA-CONTRACT.md + поля сверх контракта (веб их игнорирует).

    Времени прогона в файле нет (печатаем его в stdout): повторный запуск даёт тот же файл.
    """
    lon, lat = zip(*(geo.unproject(x, y, bbox) for x, y in zip(grid.x, grid.y)))
    cells = [[round(lo, 5), round(la, 5), round(float(s), 3)] for lo, la, s in zip(lon, lat, score)]
    return {
        "cell_m": int(grid.cell_m),
        "cells": cells,
        "model": model_name,
        "auc_cv": round(chosen.mean, 3),
        "auc_baseline": round(best_base.mean, 3),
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
    """Та же проверка (с буфером) на другом определении presence: логрег против баз."""
    used = labels >= 0
    folds_all = assign_folds(block_ids(grid))
    folds = folds_all[used]
    sub = {k: v[used] for k, v in table.items()}
    y = labels[used]
    return [
        cv_model(f"logreg ({tag}; клеток {int(y.sum())}/{int((y == 0).sum())})", make_logreg,
                 design_matrix(sub, MODEL_FEATURES), y, folds, buffer_exclusions(grid, folds_all, used)),
        *(cv_score(f"{name} ({tag})", fn(sub), y, folds) for name, fn in BASELINES.items()),
    ]


def connectivity_signal(table: Mapping[str, np.ndarray], y: np.ndarray, folds: np.ndarray,
                        exclude: Sequence[np.ndarray]) -> dict:
    """Разведка: добавляет к логрегу признаки связности и сравнивает AUC на тех же фолдах с буфером.

    Коэффициенты — логрег на всех размеченных клетках (стандартизованные, log1p), как у основной модели.
    """
    names = (*MODEL_FEATURES, *CONNECTIVITY_FEATURES)
    plain = cv_model("logreg", make_logreg, design_matrix(table, MODEL_FEATURES), y, folds, exclude)
    with_conn = cv_model("logreg + связность", make_logreg, design_matrix(table, names), y, folds, exclude)
    alone = cv_model("логрег только на связности", make_logreg, design_matrix(table, CONNECTIVITY_FEATURES),
                     y, folds, exclude)
    singles = [cv_score(f"одна: {n}", sign * np.log1p(table[n]), y, folds)
               for n, sign in (("comp_patches_300m", 1.0), ("dist_main_network_m", -1.0))]
    full = make_logreg().fit(design_matrix(table, names), y)
    only = make_logreg().fit(design_matrix(table, CONNECTIVITY_FEATURES), y)
    return {
        "results": [plain, with_conn, alone, *singles],
        "wins": sum(a > b for a, b in zip(with_conn.folds, plain.folds, strict=True)),
        "coefficients": dict(zip(names, full[-1].coef_[0].tolist(), strict=True)),
        "coefficients_alone": dict(zip(CONNECTIVITY_FEATURES, only[-1].coef_[0].tolist(), strict=True)),
    }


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
    folds_all = assign_folds(block_ids(grid))
    folds = folds_all[used]
    exclude = buffer_exclusions(grid, folds_all, used)
    sub = {k: v[used] for k, v in table.items()}

    X = design_matrix(sub, MODEL_FEATURES)
    X_lat = design_matrix(sub, (*MODEL_FEATURES, "y_km"))
    results = [
        cv_model("logreg", make_logreg, X, y, folds, exclude),
        cv_model("logreg + y_km (утечка?)", make_logreg, X_lat, y, folds, exclude),
        cv_model("boosting (HGB)", make_boosting, X, y, folds, exclude),
        *(cv_score(name, fn(sub), y, folds) for name, fn in BASELINES.items()),
    ]
    # Как в первом прогоне (без буфера) — для сравнения, на решение не влияет.
    no_buffer = [
        cv_model("logreg", make_logreg, X, y, folds),
        cv_model("logreg + y_km (утечка?)", make_logreg, X_lat, y, folds),
        cv_model("boosting (HGB)", make_boosting, X, y, folds),
    ]
    by_name = {r.name: r for r in results}
    bases = [r for r in results if r.name.startswith("base:")]
    # Правило из плана: лучшая база — по среднему AUC на тех же тестовых фолдах. Такой выбор завышает
    # базу (берём максимум из двух на проверочных данных), то есть правило строже к логрегу.
    best_base = max(bases, key=lambda r: r.mean)
    logreg_ok = choose(by_name["logreg"], best_base)
    # Проверка: база, выбранная без тестового фолда (вложенно).
    base_scores = {name: fn(sub) for name, fn in BASELINES.items() if name.startswith("base:")}
    nested, nested_picked = nested_best_base(base_scores, y, folds)
    nested_ok = choose(by_name["logreg"], nested)
    excluded_share = [float(e[folds != k].mean()) for k, e in enumerate(exclude)]
    connect = connectivity_signal(sub, y, folds, exclude)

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
        "auc_mean_no_buffer": {r.name: round(r.mean, 3) for r in no_buffer},
        "auc_folds_no_buffer": {r.name: [round(a, 3) for a in r.folds] for r in no_buffer},
        "best_base_rule": "лучшая база — по среднему AUC на тех же тестовых фолдах (как в плане; завышает базу)",
        "nested_base": {"auc_mean": round(nested.mean, 3), "auc_folds": [round(a, 3) for a in nested.folds],
                        "picked": nested_picked, "logreg_passes": nested_ok},
        "cv": {"block_m": int(BLOCK_M), "folds": N_FOLDS, "seed": SEED, "buffer_m": int(BUFFER_M),
               "train_cells_dropped_by_buffer": [round(x, 3) for x in excluded_share]},
        "exploratory_connectivity": {
            "features": list(CONNECTIVITY_FEATURES),
            "auc_mean": {r.name: round(r.mean, 3) for r in connect["results"]},
            "auc_folds": {r.name: [round(a, 3) for a in r.folds] for r in connect["results"]},
            "wins_over_logreg": connect["wins"],
            "coefficients": {k: round(v, 3) for k, v in connect["coefficients"].items()},
            "coefficients_alone": {k: round(v, 3) for k, v in connect["coefficients_alone"].items()},
            "note": "разведка: на карту и выбор мест не влияет",
        },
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
        f"Прогон {datetime.now(gbif.TZ_ALMATY).isoformat(timespec='seconds')}: "
        f"`python -m pipeline.model{' --refresh' if refresh else ''}`",
        f"OSM: {meta}",
        f"GBIF опылители: {len(pollinators)} записей; {dict(Counter(r['taxon'] for r in pollinators).most_common())}",
        f"GBIF фон: {len(background)} записей; {dict(Counter(r['taxon'] for r in background).most_common())}",
        f"Клеток: presence {extra['n_cells']['presence']}, background {extra['n_cells']['background']}, всего {len(grid)}",
        "",
        f"Буфер {BUFFER_M:g} м: доля клеток обучающих фолдов, выкинутых из обучения, по фолдам: "
        + " · ".join(f"{x:.3f}" for x in excluded_share),
        "",
        "| Модель / база (с буфером) | AUC, среднее ± sd | По фолдам 1–5 |",
        "|---|---|---|",
        *(_row(r) for r in results),
        *(_row(r) for r in sensitivity),
        _row(nested),
        "",
        "| Без буфера (как в первом прогоне) | AUC, среднее ± sd | По фолдам 1–5 |",
        "|---|---|---|",
        *(_row(r) for r in no_buffer),
        "",
        "| Разведка: связность (с буфером) | AUC, среднее ± sd | По фолдам 1–5 |",
        "|---|---|---|",
        *(_row(r) for r in connect["results"]),
        f"logreg + связность лучше logreg в {connect['wins']} фолдах из {N_FOLDS}.",
        "Коэффициенты (логрег + связность): " + ", ".join(f"{k} {v:+.3f}" for k, v in connect["coefficients"].items()),
        "Коэффициенты (только связность): "
        + ", ".join(f"{k} {v:+.3f}" for k, v in connect["coefficients_alone"].items()),
        "",
        f"Лучшая база (правило): {best_base.name}. Логрег проходит правило: {logreg_ok}. В файл: {model_name}.",
        f"Вложенный выбор базы по фолдам: {nested_picked}; логрег прошёл бы правило против неё: {nested_ok}.",
        "Коэффициенты логрега: " + ", ".join(f"{k} {v:+.3f}" for k, v in coefs.items()),
        f"Размер {SUITABILITY_PATH.relative_to(ROOT)}: {SUITABILITY_PATH.stat().st_size} байт",
    ]
    print("\n".join(report))
    return payload


def seed_check(n_seeds: int) -> None:
    """Проверка после прогона (в правило выбора НЕ входит): зависит ли вывод от того,
    как блоки случайно разложены по фолдам. Повторяем блочную проверку (с буфером) с seed 1..n."""
    pol_snap, bg_snap = gbif.load_all(False)
    grid, table, _ = feat.build(False)
    labels = make_labels(cell_counts(grid, gbif.records_of(pol_snap)), cell_counts(grid, gbif.records_of(bg_snap)))
    used = labels >= 0
    y = labels[used]
    sub = {k: v[used] for k, v in table.items()}
    X = design_matrix(sub, MODEL_FEATURES)
    X_conn = design_matrix(sub, (*MODEL_FEATURES, *CONNECTIVITY_FEATURES))
    blocks = block_ids(grid)
    rows = []
    for seed in range(1, n_seeds + 1):
        folds_all = assign_folds(blocks, N_FOLDS, seed)
        folds = folds_all[used]
        exclude = buffer_exclusions(grid, folds_all, used)
        lr = cv_model("logreg", make_logreg, X, y, folds, exclude)
        green = cv_score("green", sub["green_share"], y, folds)
        expert = cv_score("expert", expert_score(sub), y, folds)
        conn = cv_model("logreg + связность", make_logreg, X_conn, y, folds, exclude)
        rows.append((lr.mean, green.mean, expert.mean, conn.mean, choose(lr, green)))
    arr = np.array([r[:4] for r in rows])
    diff = arr[:, 0] - arr[:, 1]
    gain = arr[:, 3] - arr[:, 0]
    print(f"seed 1..{n_seeds} (буфер {BUFFER_M:g} м): средний AUC logreg {arr[:, 0].mean():.3f}, "
          f"доля зелени {arr[:, 1].mean():.3f}, экспертная формула {arr[:, 2].mean():.3f}")
    print(f"logreg − доля зелени: от {diff.min():+.3f} до {diff.max():+.3f}; "
          f"правило выбора выполнено в {sum(r[4] for r in rows)} из {n_seeds}")
    print(f"разведка: logreg + связность {arr[:, 3].mean():.3f}; минус logreg — от {gain.min():+.3f} до "
          f"{gain.max():+.3f}, выше logreg в {int((gain > 0).sum())} раскладках из {n_seeds}")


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
