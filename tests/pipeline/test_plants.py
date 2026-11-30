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
    rec = plants.recommend(pool, "lawn", "sun", need=1)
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
    # с запасом — каждый месяц на солнце закрыт двумя видами, если в справочнике есть хотя бы
    # два вида с подтверждённым для Алматы цветением в этот месяц
    sun = [s for s in data["species"] if "солнце" in s["light"]]
    for m, v in data["coverage_need2"]["sun"]["per_month"].items():
        assert v >= min(2, sum(int(m) in s["bloom"] for s in sun)), m
    herbs = {s["id"] for s in data["species"] if s["type"] in plants.HERBS}
    for kind in ("school", "default", "lawn"):
        assert set(data["site_sets"][kind]["sun"]["ids"]) <= herbs
    assert data["avoid"] and all(a["sources"] == ["S07"] for a in data["avoid"])


def test_evaluate_agrees_with_brute_force(real):
    species, _ = real
    assert "во всех 30" in plants.evaluate(species, runs=30)


# ---------- сроки цветения для Алматы ----------

def test_phenology_rule():
    # справочник: 5–9; iNat: 5 (3 набл.), 6 (1 набл.), 9 (2 набл.); фото из региона: 7
    st = plants.phenology([5, 6, 7, 8, 9], [7], {5: 3, 6: 1, 9: 2})
    assert st == {5: "inat", 6: "between", 7: "local", 8: "between", 9: "inat"}
    # одно наблюдение не подтверждает, вне подтверждённого интервала месяц не заполняется
    st = plants.phenology([5, 6, 7], [], {5: 2, 7: 1})
    assert st == {5: "inat", 6: "unconfirmed", 7: "unconfirmed"}
    # iNat подтверждает месяц сверх справочника — он тоже идёт в покрытие
    assert plants.phenology([5], [], {5: 2, 9: 4}) == {5: "inat", 9: "inat"}
    # без заполнения промежутков
    assert plants.phenology([5, 6, 7], [], {5: 2, 7: 2}, fill_between=False)[6] == "unconfirmed"


def test_apply_phenology_moves_cover_to_confirmed_months():
    s = sp("x", [5, 6, 7, 8])
    s2 = plants.apply_phenology([s], {"x": {6: 2, 8: 5}})[0]
    assert s.cover == (5, 6, 7, 8)          # без фенологии — сроки по источникам
    assert s2.cover == (6, 7, 8)            # 5 не подтверждён, 7 — между 6 и 8
    assert s2.src["bloom_almaty"] == (plants.INAT_SOURCE,)
    assert plants.exact_cover([s2], [5, 6]).missing == (5,)


def test_inat_snapshot_matches_observation_lists():
    data = json.loads(plants.INAT_JSON.read_text(encoding="utf-8"))
    region = data["main_region"]
    assert region == plants.INAT_REGION
    for latin, rec in data["species"].items():
        if not rec.get("taxon"):
            continue
        by_month: dict[int, int] = {}
        for o in rec["observations"]:
            by_month[o["month"]] = by_month.get(o["month"], 0) + 1
        hist = {int(m): c for m, c in rec["flowering"][region].items() if c}
        assert by_month == hist, latin


def test_diverse_cover_budget_and_groups():
    cands = [
        sp("a_bee", M, pollinators=("шмели",)),
        sp("b_bee", M, pollinators=("шмели",)),
        sp("c_fly", M, pollinators=("журчалки",)),
        sp("d_moth", M, pollinators=("бабочки",)),
        sp("e_all", [3, 4], pollinators=plants.GROUPS),
        sp("f_x", [9], pollinators=("одиночные пчёлы",)),
        sp("g_y", [10], pollinators=("медоносная пчела",)),
    ]
    ds = plants.diverse_cover(cands, need=2, min_size=3, max_size=5)
    assert ds.cover.missing == ()
    assert 3 <= len(ds.cover.ids) <= 5
    assert ds.groups == 5
    # разнообразие выше, чем у минимального набора из двух «шмелиных»
    assert ds.month_groups > plants.month_groups([cands[0], cands[1]])
    assert ds.month_groups <= ds.month_groups_max


def test_lawn_prefers_dry_species():
    pool = [sp("wet", M, native=True, water="средний"), sp("dry", M, native=True, water="низкий"),
            sp("dry2", M, native=True, water="низкий")]
    ds = plants.diverse_cover(pool, need=1, min_size=1, max_size=1, prefer_dry=True)
    assert ds.cover.ids == ("dry",)
    assert plants.water_need(pool, ds.cover.ids) == "низкий"
    assert plants.water_need(pool, ["dry", "wet"]) == "средний"
    assert plants.diverse_cover(pool, need=1, min_size=1, max_size=1).cover.ids == ("dry",)  # алфавит при равенстве
    assert plants.PROFILES["lawn"]["prefer_dry"]


# ---------- реальные данные: правило, токсичность, «не сажать» ----------

def test_real_build_phenology_and_profiles(tmp_path):
    out = tmp_path / "plants.json"
    plants.main(["--out", str(out)])
    data = json.loads(out.read_text(encoding="utf-8"))
    by_id = {s["id"]: s for s in data["species"]}
    for s in data["species"]:
        assert not set(s["bloom"]) & set(s["bloom_unconfirmed"])
        assert set(s["bloom_unconfirmed"]) <= set(s["bloom_sources"])
        for m in s["bloom"]:
            assert s["bloom_status"][str(m)] in {"inat", "local", "between"}
        if "inat" in s["bloom_status"].values():
            assert plants.INAT_SOURCE in s["sources"]
    # мать-и-мачеха: пирролизидиновые алкалоиды → токсична, не у школ
    assert by_id["tusfar"]["toxic"] and by_id["tusfar"]["sources_by_field"]["toxic"] == ["S11"]
    for cond in plants.CONDITIONS:
        rec = data["site_sets"]["school"][cond]
        assert not {i for i in rec["ids"] if by_id[i]["toxic"]}
        for kind in ("school", "lawn", "default"):
            r = data["site_sets"][kind][cond]
            assert len(r["ids"]) <= plants.DIVERSE_MAX
            assert r["water_need"] in (None, *plants.WATERS)
            if r["missing"]:
                assert r["note"]
            assert r["covered_confirmed"] <= r["covered_reference"] == len(r["covered"])
            assert set(r["covered_confirmed_months"]) <= set(r["covered"])
            if r["covered_confirmed"] < r["covered_reference"]:
                assert "по справочным срокам" in r["note"]
            assert "ids" in r["minimum"]
            if cond == "sun":
                # солнце: все 8 месяцев по справочникам, подтверждённые — сколько есть
                assert r["covered_reference"] == 8
                assert r["claim"].startswith("Набор цветёт с марта по октябрь по справочникам; ")
            if cond == "shade":
                assert r["reference_used"] is False
    for a in data["avoid"]:
        assert a["why_not"].startswith("чужеродный инвазивный вид, внесён в «Чёрную книгу Алматинской обл.» (2023)")
        assert a["sources"] == ["S07"] and a["pages"]
    assert data["phenology"]["inat_min_obs"] == plants.INAT_MIN


def test_site_cover_prefers_confirmed_months_and_closes_by_reference():
    # «a», «b» подтверждены в 5–10; «ref1», «ref2» по справочнику цветут в 3–4 (не подтверждены);
    # «conf_spring» подтверждён в 3–4 — его надо предпочесть справочному.
    a = plants.apply_phenology([sp("a", range(5, 11))], {"a": {m: 2 for m in range(5, 11)}})[0]
    b = plants.apply_phenology([sp("b", range(5, 11))], {"b": {m: 2 for m in range(5, 11)}})[0]
    r1 = plants.apply_phenology([sp("ref1", [3, 4])], {})[0]
    r2 = plants.apply_phenology([sp("ref2", [3, 4])], {})[0]
    cs = plants.apply_phenology([sp("conf_spring", [3, 4])], {"conf_spring": {3: 2, 4: 2}})[0]
    ss = plants.site_cover([a, b, r1, r2, cs], need=2, min_size=1, max_size=7)
    assert ss.reference.missing == ()
    assert "conf_spring" in ss.ids
    assert ss.confirmed.missing == (3, 4)   # во 2-й вид весной подтверждения нет
    strict = plants.site_cover([a, b, r1, r2, cs], need=2, min_size=1, max_size=7, reference=False)
    assert strict.reference.missing == (3, 4)


def test_claim_text():
    assert plants.claim(list(M), [5, 6, 7]) == ("Набор цветёт с марта по октябрь по справочникам; "
                                                "3 из 8 месяцев подтверждены наблюдениями в Алматы.")
    assert plants.claim([], []) == ""
