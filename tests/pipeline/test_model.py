"""Модель: метки, блоки CV, нормировка и формат suitability.json."""
import json

import numpy as np
import pytest

from pipeline import features as feat
from pipeline import geo, model
from pipeline.config import ROOT

BIG = geo.Bbox(south=43.20, west=76.85, north=43.30, east=77.00)


def test_labels_presence_background_unlabelled():
    labels = model.make_labels(np.array([1, 0, 0, 2]), np.array([0, 3, 0, 1]))
    assert labels.tolist() == [1, 0, -1, 1]


def test_cv_blocks_are_2km_and_never_split_between_folds():
    grid = feat.make_grid(BIG, 250)
    blocks = model.block_ids(grid)
    folds = model.assign_folds(blocks, 5, seed=1)
    for b in np.unique(blocks):
        assert len(np.unique(folds[blocks == b])) == 1  # блок целиком в одном фолде
    assert set(folds.tolist()) == set(range(5))
    assert np.bincount(blocks).max() == 64  # 2 × 2 км = 8 × 8 клеток по 250 м


def test_cv_train_and_test_cells_do_not_overlap():
    grid = feat.make_grid(BIG, 250)
    folds = model.assign_folds(model.block_ids(grid), 5, seed=2)
    seen = set()
    for k in range(5):
        test = set(np.flatnonzero(folds == k).tolist())
        train = set(np.flatnonzero(folds != k).tolist())
        assert not (test & train)
        assert not (test & seen)
        seen |= test
    assert len(seen) == len(grid)


def test_buffer_keeps_training_cells_farther_than_500m_from_the_test_fold():
    grid = feat.make_grid(BIG, 250)
    folds_all = model.assign_folds(model.block_ids(grid), 5, seed=3)
    used = np.ones(len(grid), dtype=bool)
    exclude = model.buffer_exclusions(grid, folds_all, used)
    for k, near in enumerate(exclude):
        test = folds_all == k
        assert near[test].all()  # тестовые клетки сами в обучение не идут
        train = ~near
        assert train.any() and (folds_all[train] != k).all()
        tx, ty = grid.x[test], grid.y[test]
        for i in np.flatnonzero(train)[:200]:
            assert np.hypot(tx - grid.x[i], ty - grid.y[i]).min() > 500
        # граница: клетка соседнего фолда ровно в 500 м (2 клетки) от тестовой выкинута
        dist = np.array([np.hypot(tx - x, ty - y).min() for x, y in zip(grid.x, grid.y, strict=True)])
        assert near[(dist > 0) & (dist <= 500)].all()


def test_nested_best_base_picks_on_training_folds_only():
    y = np.array([0, 1] * 10)
    folds = np.repeat(np.arange(5), 4)
    good = y + 0.0
    noise = np.random.default_rng(0).random(20)
    result, picked = model.nested_best_base({"good": good, "noise": noise}, y, folds)
    assert picked == ["good"] * 5 and result.mean == 1.0


def test_rank01_bounds_and_ties():
    r = model.rank01(np.array([5.0, 1.0, 1.0, 9.0]))
    assert r.min() >= 0 and r.max() == 1.0
    assert r[1] == r[2]
    assert r[3] > r[0] > r[1]


def test_choose_needs_higher_mean_and_four_wins():
    base_r = model.CvResult("base", [0.6] * 5)
    assert model.choose(model.CvResult("m", [0.7, 0.7, 0.7, 0.7, 0.5]), base_r)
    assert not model.choose(model.CvResult("m", [0.9, 0.9, 0.9, 0.5, 0.5]), base_r)


def test_cv_model_learns_separable_signal():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(400, 2))
    y = (X[:, 0] > 0).astype(int)
    folds = np.arange(400) % 5
    result = model.cv_model("logreg", model.make_logreg, X, y, folds)
    assert result.mean > 0.95 and len(result.folds) == 5


def test_expert_score_prefers_green_near_park():
    table = {"green_share": np.array([1.0, 0.0]), "green_ha_500m": np.array([50.0, 0.0]),
             "dist_large_park_m": np.array([0.0, 3000.0])}
    s = model.expert_score(table)
    assert s[0] > s[1] and 0 <= s.min() and s.max() <= 1


def test_suitability_payload_matches_contract():
    grid = feat.make_grid(geo.Bbox(43.25, 76.925, 43.2545, 76.9312), 250)
    score = model.rank01(np.arange(len(grid), dtype=float))
    r = model.CvResult("logreg", [0.7, 0.72, 0.68, 0.71, 0.69])
    b = model.CvResult("base", [0.6] * 5)
    payload = model.suitability_payload(grid, score, "logreg", r, b, {"green_share": 0.5}, {})
    assert payload["cell_m"] == 250 and payload["model"] == "logreg"
    assert len(payload["cells"]) == len(grid)
    lon, lat, s = payload["cells"][0]
    assert 76.9 < lon < 77 and 43.2 < lat < 43.3 and 0 <= s <= 1
    for key in ("auc_cv", "auc_baseline", "coefficients"):
        assert key in payload
    assert "run_at" not in payload  # время прогона — только в stdout, файл воспроизводим


SUIT = ROOT / "web" / "public" / "data" / "suitability.json"


@pytest.mark.skipif(not SUIT.exists(), reason="suitability.json ещё не построен")
def test_built_suitability_file_format():
    data = json.loads(SUIT.read_text(encoding="utf-8"))
    assert data["cell_m"] == 250
    assert data["model"] in ("logreg", "expert")
    assert 0 <= data["auc_cv"] <= 1 and 0 <= data["auc_baseline"] <= 1
    cells = np.array(data["cells"])
    assert cells.shape[1] == 3
    # центры крайних клеток могут выйти за рамку не больше чем на полклетки
    assert (cells[:, 0] >= 76.75).all() and (cells[:, 0] <= 77.105).all()
    assert (cells[:, 1] >= 43.15).all() and (cells[:, 1] <= 43.352).all()
    assert (cells[:, 2] >= 0).all() and (cells[:, 2] <= 1).all()
