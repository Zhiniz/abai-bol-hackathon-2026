"""Тесты справочника растений: покрытие месяцев (жадный и точный подбор), формат CSV и plants.json."""
import csv
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from pipeline import plants  # noqa: E402

M = plants.MONTHS


def sp(sid, bloom, native=False, light=("солнце",), water="средний", pollinators=("шмели",),
       type_="многолетник", toxic=""):
    """Вид для тестов: обязательные поля заполнены, источники фиктивные."""
    return plants.Species(
        id=sid, ru=sid, kk="", latin=sid, family="", type=type_, bloom=tuple(bloom), bloom_region="",
        light=tuple(light), water=water, native=native, ile_alatau=False, pollinators=tuple(pollinators),
        height_cm=(10, 20), toxic=toxic, notes="", src={"bloom": ("X",)},
    )


# ---------- разбор полей ----------

def test_parse_months_ranges_and_lists():
    assert plants.parse_months("3-5,9") == (3, 4, 5, 9)
    assert plants.parse_months("7") == (7,)
    with pytest.raises(ValueError):
        plants.parse_months("5-3")
    with pytest.raises(ValueError):
        plants.parse_months("13")


def test_parse_height():
    assert plants.parse_height("30-60") == (30, 60)
    assert plants.parse_height("15") == (15, 15)
    with pytest.raises(ValueError):
        plants.parse_height("60-30")


# ---------- подбор ----------

def test_exact_beats_greedy_on_classic_trap():
    """Классический случай, где жадный берёт лишний вид: широкий «приманка» + два половинных."""
    cands = [
        sp("bait", [4, 5, 6, 7, 8, 9]),
        sp("early", [3, 4, 5, 6]),
        sp("late", [7, 8, 9, 10]),
    ]
    greedy = plants.greedy_cover(cands)
    exact = plants.exact_cover(cands)
    assert set(exact.ids) == {"early", "late"}
    assert len(greedy.ids) == 3
    assert exact.missing == () and greedy.missing == ()


def test_exact_size_matches_brute_force():
    cands = [sp(f"s{i}", b) for i, b in enumerate([[3, 4], [4, 5, 6], [6, 7], [7, 8, 9], [9, 10], [3, 10], [5, 8]])]
    exact = plants.exact_cover(cands)
    assert len(exact.ids) == plants.brute_force_size(cands)


def test_prefers_native_when_sizes_tie():
    cands = [sp("a_foreign", M), sp("b_native", M, native=True)]
    assert plants.exact_cover(cands).ids == ("b_native",)
    assert plants.greedy_cover(cands).ids == ("b_native",)


def test_prefers_more_pollinator_groups_when_native_ties():
    cands = [
        sp("one", M, pollinators=("шмели",)),
        sp("two", M, pollinators=("шмели", "бабочки")),
    ]
    assert plants.exact_cover(cands).ids == ("two",)


def test_reports_missing_months_when_impossible():
    cands = [sp("spring", [3, 4, 5]), sp("summer", [6, 7])]
    for cover in (plants.exact_cover(cands), plants.greedy_cover(cands)):
        assert cover.missing == (8, 9, 10)
        assert cover.covered == (3, 4, 5, 6, 7)
        assert cover.share == pytest.approx(5 / 8)


def test_need_two_species_per_month():
    cands = [sp("a", M), sp("b", M), sp("c", [3, 4])]
    cover = plants.exact_cover(cands, need=2)
    assert len(cover.ids) == 2 and cover.missing == ()


def test_empty_candidates():
    cover = plants.exact_cover([])
    assert cover.ids == () and cover.missing == M


def test_candidates_filters():
    pool = [
        sp("sun", M),
        sp("shade", M, light=("полутень", "тень")),
        sp("thirsty", M, water="высокий"),
        sp("toxic", M, toxic="RHS C"),
        sp("shrub", M, type_="кустарник", native=True),
    ]
    assert {s.id for s in plants.candidates(pool, "shade")} == {"shade"}
    assert "thirsty" not in {s.id for s in plants.candidates(pool, "sun", max_water="средний")}
    assert "toxic" not in {s.id for s in plants.candidates(pool, "sun", no_toxic=True)}
    assert {s.id for s in plants.candidates(pool, "sun", native_only=True)} == {"shrub"}


def test_recommend_school_skips_toxic():
    pool = [sp("pretty_toxic", M, native=True, toxic="RHS C"), sp("safe", M)]
    rec = plants.recommend(pool, "school", "sun")
    assert rec["ids"] == ["safe"] and rec["profile"] == "school"


def test_recommend_lawn_relaxes_native_only_when_needed():
    pool = [sp("native_spring", [3, 4, 5], native=True), sp("foreign_all", M)]
    rec = plants.recommend(pool, "lawn", "sun")
    assert rec["relaxed"] is True and rec["missing"] == []


# ---------- реальные данные ----------

@pytest.fixture(scope="module")
def real():
    sources = plants.load_sources()
    species = plants.load_species(sources=sources)
    return species, sources


def test_csv_every_fact_has_known_source(real):
    species, sources = real
    assert len(species) >= 25
    for s in species:
        for k in plants.FACT_FIELDS:
            assert s.src[k], (s.id, k)
            assert all(x in sources for x in s.src[k])


def test_sources_csv_has_required_columns():
    with plants.SOURCES_CSV.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        assert r["id"] and r["title"] and r["url"].startswith("http") and r["accessed"] == "2026-11-30"


def test_real_sun_set_covers_all_months(real):
    species, _ = real
    cover = plants.exact_cover(plants.candidates(species, "sun"))
    assert cover.missing == ()
    greedy = plants.greedy_cover(plants.candidates(species, "sun"))
    assert len(cover.ids) <= len(greedy.ids)


def test_build_matches_contract(real, tmp_path):
    species, sources = real
    out = tmp_path / "plants.json"
    plants.main(["--out", str(out)])
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["months"] == list(M)
    ids = {s["id"] for s in data["species"]}
    for s in data["species"]:
        for key in ("id", "ru", "kk", "latin", "type", "bloom", "sun", "water", "native", "pollinators", "sources"):
            assert key in s
        assert s["sources"] and all(x in data["sources"] for x in s["sources"])
        assert s["sun"] in plants.LIGHTS
    assert set(data["sets"]) == {"sun", "partial", "shade"}
    for cond, set_ids in data["sets"].items():
        assert set(set_ids) <= ids
        bloom = {m for s in data["species"] if s["id"] in set_ids for m in s["bloom"]}
        assert set(data["coverage"][cond]["covered"]) <= bloom
    for src in data["sources"].values():
        assert {"title", "url", "accessed"} <= set(src)
    toxic = {s["id"] for s in data["species"] if s["toxic"]}
    for cond in ("sun", "partial", "shade"):
        assert not toxic & set(data["site_sets"]["school"][cond]["ids"])


def test_no_black_book_species_recommended(real):
    species, _ = real
    latins = {s.latin for s in species}
    assert not latins & {la for la, *_ in plants.AVOID}


def test_need_two_sets_and_site_sets(tmp_path):
    out = tmp_path / "plants.json"
    plants.main(["--out", str(out)])
    data = json.loads(out.read_text(encoding="utf-8"))
    # с запасом — каждый месяц на солнце закрыт двумя видами
    assert data["coverage_need2"]["sun"]["missing"] == []
    assert all(v >= 2 for v in data["coverage_need2"]["sun"]["per_month"].values())
    herbs = {s["id"] for s in data["species"] if s["type"] in plants.HERBS}
    for kind in ("school", "default", "lawn"):
        assert set(data["site_sets"][kind]["sun"]["ids"]) <= herbs
    assert data["avoid"] and all(a["sources"] == ["S07"] for a in data["avoid"])


def test_evaluate_agrees_with_brute_force(real):
    species, _ = real
    assert "во всех 30" in plants.evaluate(species, runs=30)
