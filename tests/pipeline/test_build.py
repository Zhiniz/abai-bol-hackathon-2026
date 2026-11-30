"""Тесты сборки: файлы и поля по docs/DATA-CONTRACT.md на маленьком синтетическом городе."""
import json

import pytest
from shapely.geometry import box

from pipeline import build as B
from pipeline.config import base
from test_patches import GRASS, PARK, WOOD, rect_way

SNAPSHOT = {"timestamp_osm_base": "2026-11-29T19:37:51Z"}


def write_cache(folder):
    """Нацпарк, две группы пятен в 700 м друг от друга; школа и газон в разрыве — цепочка из двух."""
    green = [
        rect_way(-5000, -5000, 2000, 2000, WOOD, 1),  # крупнейшее — «нацпарк»
        rect_way(0, 0, 100, 100, {**PARK, "name": "Сквер"}, 2),
        rect_way(150, 0, 100, 100, PARK, 3),
        rect_way(950, 0, 100, 100, PARK, 4),
        rect_way(650, 40, 20, 20, GRASS, 5),  # газон 400 м², центр в 270 м от школы и в 290 м от дальнего парка
    ]
    sites = [rect_way(380, 40, 20, 20, {"amenity": "school", "name": "Школа", "addr:street": "Абая",
                                         "addr:housenumber": "1"}, 6)]
    (folder / "osm_green.json").write_text(json.dumps({"osm3s": SNAPSHOT, "elements": green}), encoding="utf-8")
    (folder / "osm_sites.json").write_text(json.dumps({"osm3s": SNAPSHOT, "elements": sites}), encoding="utf-8")
    # Улица (residential, полоса ±4 м) по школьному двору на высоте y = 45: клумба должна уйти севернее.
    street = [[round(c["lon"], 6), round(c["lat"], 6)] for c in (lonlat_of(300, 45), lonlat_of(500, 45))]
    obstacles = {"osm_snapshot": "2026-11-30T00:00:00Z", "buildings": [], "lines": [["residential", street]]}
    (folder / "osm_obstacles.json").write_text(json.dumps(obstacles), encoding="utf-8")


def lonlat_of(x, y):
    lon, lat = base.unproject(x, y, base.BBOX)
    return {"lon": lon, "lat": lat}


@pytest.fixture()
def built(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    write_cache(cache)
    sizes = B.build(cache, out)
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
            assert base.BBOX.west <= lon <= base.BBOX.east and base.BBOX.south <= lat <= base.BBOX.north


def test_sites_are_points_with_address_and_osm_link(built):
    out, _ = built
    features = read(out, "sites.geojson")["features"]
    assert [f["geometry"]["type"] for f in features] == ["Point", "Point"]
    school, lawn = (f["properties"] for f in features)
    assert (school["kind"], school["address"], school["osm"]) == ("school", "Абая, 1", "way/6")
    assert (school["site"], school["part"], lawn["site"], lawn["part"]) == (0, 0, 1, 0)
    assert school["area_m2"] == 400 and school["part_m2"] == pytest.approx(220, abs=2)  # 20 × 11 м к северу от улицы
    assert (lawn["kind"], lawn["osm"]) == ("lawn", "way/5")
    assert school["address_src"] == "osm" and lawn["address"] is None and lawn["address_src"] is None
    _, y = base.project(*features[0]["geometry"]["coordinates"], base.BBOX)
    assert y > 49  # точка вне полосы улицы


def test_address_comes_from_the_nominatim_cache_when_osm_has_none(tmp_path):
    from pipeline import geocode

    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    write_cache(cache)
    B.build(cache, out)
    lon, lat = read(out, "sites.geojson")["features"][1]["geometry"]["coordinates"]
    response = {"address": {"road": "улица Жандосова", "house_number": "5"}}
    entry = {"fetched_at": "2026-11-30T14:00:00+05:00", "response": response}
    geocode.save_cache(cache, {**geocode.load_cache(cache), "entries": {geocode.key_of(lon, lat): entry}})
    B.build(cache, out)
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


def test_suitability_hook_fills_suit_from_the_nearest_cell(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    out.mkdir()
    write_cache(cache)
    lon, lat = base.unproject(50, 50, base.BBOX)
    far_lon, far_lat = base.unproject(-4000, -4000, base.BBOX)
    (out / "suitability.json").write_text(json.dumps({"cell_m": 250, "cells": [[lon, lat, 0.8], [far_lon, far_lat, 0.1]]}))
    B.build(cache, out)
    suits = {f["properties"]["name"]: f["properties"]["suit"] for f in read(out, "patches.geojson")["features"]}
    assert suits["Сквер"] == 0.8


def test_to_lonlat_reverses_project():
    geom = B.to_lonlat(box(100, 200, 300, 400))
    lon, lat = geom.exterior.coords[0]
    x, y = base.project(lon, lat, base.BBOX)
    assert x == pytest.approx(300, abs=1) and y == pytest.approx(200, abs=1)
