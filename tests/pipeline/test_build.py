"""Тесты сборки: файлы и поля по docs/DATA-CONTRACT.md на маленьком синтетическом городе."""
import json

import pytest
from shapely.geometry import box
from test_patches import GRASS, PARK, WOOD, rect_way

from pipeline import build as B
from pipeline import geo

SNAPSHOT = {"timestamp_osm_base": "2026-11-29T19:37:51Z"}


def write_cache(folder):
    """Нацпарк, две группы пятен в 700 м друг от друга; школа и газон в разрыве — цепочка из двух."""
    green = [
        rect_way(-5000, -5000, 2000, 2000, WOOD, 1),  # крупнейшее — «нацпарк»
        rect_way(0, 0, 100, 100, {**PARK, "name": "Сквер"}, 2),
        rect_way(150, 0, 100, 100, PARK, 3),
        rect_way(950, 0, 100, 100, PARK, 4),
        rect_way(650, 40, 20, 20, GRASS, 5),  # газон 400 м², в 275 м от точки школы и в 290 м от дальнего парка
    ]
    sites = [rect_way(370, 40, 30, 40, {"amenity": "school", "name": "Школа", "addr:street": "Абая",
                                         "addr:housenumber": "1"}, 6)]
    (folder / "osm_green.json").write_text(json.dumps({"osm3s": SNAPSHOT, "elements": green}), encoding="utf-8")
    (folder / "osm_sites.json").write_text(json.dumps({"osm3s": SNAPSHOT, "elements": sites}), encoding="utf-8")
    # Улица (residential, полоса ±4 м) по школьному двору на высоте y = 45: клумба должна уйти севернее.
    street = [[round(c["lon"], 6), round(c["lat"], 6)] for c in (lonlat_of(300, 45), lonlat_of(500, 45))]
    obstacles = {"osm_snapshot": "2026-11-30T00:00:00Z", "buildings": [], "lines": [["residential", street]]}
    (folder / "osm_obstacles.json").write_text(json.dumps(obstacles), encoding="utf-8")


def lonlat_of(x, y):
    lon, lat = geo.unproject(x, y, geo.BBOX)
    return {"lon": lon, "lat": lat}


@pytest.fixture()
def built(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    write_cache(cache)
    sizes = B.build(cache, out, field_check_path=None)
    return out, sizes


def read(folder, name):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def test_all_contract_files_are_written(built):
    out, sizes = built
    assert set(sizes) == {"meta.json", "patches.geojson", "sites.geojson", "edges.json", "results.json"}
    meta = read(out, "meta.json")
    assert meta["np_patch_id"] == 0 and meta["default_d_m"] == 300 and meta["max_edge_m"] == 1000
    assert meta["counts"]["patches"] == 4 and meta["counts"]["sites"] == 2
    assert meta["osm_snapshot"] == "2026-11-29T19:37:51Z"


def test_patches_have_contract_properties_and_rounded_coordinates(built):
    out, _ = built
    features = read(out, "patches.geojson")["features"]
    props = [f["properties"] for f in features]
    assert [p["id"] for p in props] == [0, 1, 2, 3]
    assert props[0]["np"] is True and not any(p["np"] for p in props[1:])
    assert all(p["suit"] is None for p in props)
    assert set(props[0]) == {"id", "area_m2", "kind", "name", "np", "np_part", "suit"}
    assert "Сквер" in {p["name"] for p in props}
    for feature in features:
        for lon, lat in feature["geometry"]["coordinates"][0]:
            assert round(lon, 5) == lon and round(lat, 5) == lat
            assert geo.BBOX.west <= lon <= geo.BBOX.east and geo.BBOX.south <= lat <= geo.BBOX.north


def test_sites_are_points_with_address_and_osm_link(built):
    out, _ = built
    features = read(out, "sites.geojson")["features"]
    assert [f["geometry"]["type"] for f in features] == ["Point", "Point"]
    school, lawn = (f["properties"] for f in features)
    assert (school["kind"], school["address"], school["osm"]) == ("school", "Абая, 1", "way/6")
    assert (school["site"], school["part"], lawn["site"], lawn["part"]) == (0, 0, 1, 0)
    assert school["area_m2"] == 1200 and school["part_m2"] == pytest.approx(930, abs=3)  # 30 × 31 м к северу от улицы
    assert (lawn["kind"], lawn["osm"]) == ("lawn", "way/5")
    assert school["address_src"] == "osm" and lawn["address"] is None and lawn["address_src"] is None
    _, y = geo.project(*features[0]["geometry"]["coordinates"], geo.BBOX)
    assert y > 49  # точка вне полосы улицы


def test_address_comes_from_the_nominatim_cache_when_osm_has_none(tmp_path):
    from pipeline import geocode

    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    write_cache(cache)
    B.build(cache, out, field_check_path=None)
    lon, lat = read(out, "sites.geojson")["features"][1]["geometry"]["coordinates"]
    response = {"address": {"road": "улица Жандосова", "house_number": "5"}}
    entry = {"fetched_at": "2026-11-30T14:00:00+05:00", "response": response}
    geocode.save_cache(cache, {**geocode.load_cache(cache), "entries": {geocode.key_of(lon, lat): entry}})
    B.build(cache, out, field_check_path=None)
    lawn = read(out, "sites.geojson")["features"][1]["properties"]
    assert (lawn["address"], lawn["address_src"]) == ("улица Жандосова, 5", "nominatim")


def test_edges_are_integer_triples_within_max(built):
    out, _ = built
    edges = read(out, "edges.json")
    for key in ("pp", "sp", "ss"):
        assert all(len(e) == 3 and all(isinstance(v, int) for v in e) and e[2] <= edges["max_m"] for e in edges[key])
    assert all(i < j for i, j, _ in edges["pp"])


def test_results_show_the_gap_closed_by_the_sites(built):
    out, _ = built
    results = read(out, "results.json")
    assert results["weight"] == "count" and results["exclude_np"] is True
    s300 = results["scenarios"]["300"]
    assert s300["components"] == 2 and s300["before"] == pytest.approx(5 / 9, abs=1e-6)
    assert s300["greedy"][0]["chain"] is True and s300["greedy"][0]["sites"] == [0, 1]
    assert s300["greedy"][-1]["index"] == 1.0  # школа и газон вместе связывают группы
    assert s300["random_runs"] == 100 and s300["seed"] == 20261130
    assert set(s300["budget"]) == {"5", "10", "20"}
    assert s300["budget"]["10"]["sites"] == [0, 1] and s300["budget"]["10"]["index"] == 1.0


def test_suitability_hook_fills_suit_from_the_nearest_cell(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    out.mkdir()
    write_cache(cache)
    lon, lat = geo.unproject(50, 50, geo.BBOX)
    far_lon, far_lat = geo.unproject(-4000, -4000, geo.BBOX)
    (out / "suitability.json").write_text(json.dumps({"cell_m": 250, "cells": [[lon, lat, 0.8], [far_lon, far_lat, 0.1]]}))
    B.build(cache, out, field_check_path=None)
    suits = {f["properties"]["name"]: f["properties"]["suit"] for f in read(out, "patches.geojson")["features"]}
    assert suits["Сквер"] == 0.8


def test_to_lonlat_reverses_project():
    geom = B.to_lonlat(box(100, 200, 300, 400))
    lon, lat = geom.exterior.coords[0]
    x, y = geo.project(lon, lat, geo.BBOX)
    assert x == pytest.approx(300, abs=1) and y == pytest.approx(200, abs=1)


def write_suitability(out):
    """Сетка из двух клеток: у парков 0,8, у нацпарка 0,1."""
    out.mkdir(exist_ok=True)
    near, far = geo.unproject(50, 50, geo.BBOX), geo.unproject(-4000, -4000, geo.BBOX)
    (out / "suitability.json").write_text(json.dumps({"cell_m": 250, "cells": [[*near, 0.8], [*far, 0.1]]}))


def test_two_builds_give_byte_identical_files(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    write_cache(cache)
    outputs = []
    for name in ("first", "second"):
        out = tmp_path / name
        write_suitability(out)
        B.build(cache, out, field_check_path=None)
        outputs.append({f.name: f.read_bytes() for f in sorted(out.iterdir())})
    assert set(outputs[0]) == {"meta.json", "patches.geojson", "sites.geojson", "edges.json", "results.json",
                               "suitability.json"}
    assert outputs[0] == outputs[1]
    assert not {"built_at", "build_seconds"} & set(json.loads(outputs[0]["meta.json"]))


def test_sites_carry_suit_and_quality_scenarios_use_it(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    write_cache(cache)
    write_suitability(out)
    B.build(cache, out, field_check_path=None)
    sites = [f["properties"] for f in read(out, "sites.geojson")["features"]]
    assert [s["suit"] for s in sites] == [0.8, 0.8] and all(s["check"] is None for s in sites)
    results = read(out, "results.json")
    assert set(results["scenarios"]) == {"200", "250", "300", "350", "500"}
    quality = results["scenarios_quality"]["300"]
    assert quality["greedy"][0]["sites"] == [0, 1] and quality["greedy"][0]["suit"] == [0.8, 0.8]
    # вес quality = площадь × suit; у всех пятен вне нацпарка suit 0,8 — индекс как у веса по площади
    assert quality["before"] == pytest.approx(results["scenarios_area"]["300"]["before"], abs=1e-6)


def test_without_model_quality_scenarios_are_null_and_suit_is_null(built):
    out, _ = built
    assert read(out, "results.json")["scenarios_quality"] is None
    assert all(f["properties"]["suit"] is None for f in read(out, "sites.geojson")["features"])
    assert read(out, "results.json")["scenarios"]["300"]["greedy"][0]["suit"] == [None, None]


def test_ec_ha_grows_when_groups_join(built):
    out, _ = built
    s300 = read(out, "results.json")["scenarios"]["300"]
    # группы 2 га (два парка) и 1 га: до — √(2² + 1²) ≈ 2,24 га, после слияния — 3 га
    assert s300["ec_ha_before"] == pytest.approx(5 ** 0.5, abs=0.01)
    assert s300["greedy"][-1]["ec_ha"] == pytest.approx(3.0, abs=0.01)


def test_stability_counts_thresholds_where_the_point_is_chosen(built):
    out, _ = built
    results = read(out, "results.json")
    tops = {d: {s for step in results["scenarios"][d]["greedy"] for s in step["sites"]} for d in ("250", "300", "350")}
    assert tops["300"] == {0, 1}
    # точки 0 и 1 — разные площадки в 270 м друг от друга: «найдена» только сама точка
    expected = {str(s): sum(1 for d in tops if s in tops[d]) for s in (0, 1)}
    assert results["stability"] == {"300": expected}
    assert all(1 <= v <= 3 for v in expected.values())


def test_field_check_bad_point_is_not_a_candidate(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    write_cache(cache)
    B.build(cache, out, field_check_path=None)
    lon, lat = read(out, "sites.geojson")["features"][1]["geometry"]["coordinates"]
    check = tmp_path / "field_check.json"
    entry = {"verdict": "bad", "note": "разделительная полоса", "img": "docs/media/check-1.jpg"}
    check.write_text(json.dumps({f"{lat:.5f},{lon:.5f}": entry}), encoding="utf-8")
    B.build(cache, out, field_check_path=check)
    lawn = read(out, "sites.geojson")["features"][1]["properties"]
    assert lawn["check"] == entry
    s300 = read(out, "results.json")["scenarios"]["300"]
    assert s300["greedy"] == []  # без газона цепочки нет, а школа одна ничего не соединяет
    assert s300["random_pool"] == 1
    assert read(out, "meta.json")["field_check"] == {"ok": 0, "bad": 1, "unclear": 0}


def test_unbridgeable_gap_is_reported_when_no_usable_point_closes_it(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    write_cache(cache)
    built = B.attach(B.build_network(cache), out, None)
    net = built.network()
    # группы: два парка (0..250 м) и дальний парк (950..1050 м), разрыв 700 м; при 350 м 2·d = 700
    assert B.unbridgeable(built, net, 350, min_patches=1) == []  # школа + газон закрывают его цепочкой
    lon, lat = B.to_lonlat(built.points[1].geom).coords[0]
    check = tmp_path / "field_check.json"
    check.write_text(json.dumps({f"{lat:.5f},{lon:.5f}": {"verdict": "bad"}}), encoding="utf-8")
    built = B.attach(B.build_network(cache), out, check)
    gaps = B.unbridgeable(built, built.network(), 350, min_patches=1)
    assert len(gaps) == 1
    gap = gaps[0]
    assert (gap["patches"], gap["main_patches"], gap["gap_m"]) == (1, 2, 700)
    assert gap["area_ha"] == 1.0 and len(gap["mid"]) == 2
    x, _ = geo.project(*gap["mid"], geo.BBOX)
    assert x == pytest.approx(600, abs=1)  # середина между краями 250 и 950 м
    assert B.unbridgeable(built, built.network(), 300, min_patches=1) == []  # 700 > 2·300 — не «почти»


def test_missing_field_check_file_means_no_checks(tmp_path):
    assert B.load_field_check(tmp_path / "нет.json") == {}
    assert B.load_field_check(None) == {}
    wrapped = tmp_path / "wrapped.json"
    wrapped.write_text(json.dumps({"source": "поле", "points": {"43.25000,76.92500": {"verdict": "ok"}}}))
    assert B.load_field_check(wrapped) == {"43.25000,76.92500": {"verdict": "ok", "note": None, "img": None}}
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"43.25000,76.92500": {"verdict": "может быть"}}), encoding="utf-8")
    with pytest.raises(ValueError):
        B.load_field_check(bad)
