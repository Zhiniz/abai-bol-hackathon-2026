"""Тесты пробы данных: геометрия, связность, кеш и вывод."""
import json
import math
import sys
import urllib.error
from pathlib import Path

import pytest
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import probe_green_network as probe  # noqa: E402

PARK = {"leisure": "park"}
GRASS = {"landuse": "grass"}
HABITAT = (probe.HABITAT_TAGS,)
HABITAT_AND_GRASS = (probe.HABITAT_TAGS, probe.GRASS_TAGS)


def lonlat(x_m, y_m, bbox=probe.BBOX):
    """Обратная проекция: метры от центра рамки -> точка в формате Overpass."""
    lat = bbox.lat0 + math.degrees(y_m / probe.EARTH_RADIUS_M)
    lon = bbox.lon0 + math.degrees(x_m / (probe.EARTH_RADIUS_M * math.cos(math.radians(bbox.lat0))))
    return {"lat": lat, "lon": lon}


def ring(x, y, size):
    corners = [(x, y), (x + size, y), (x + size, y + size), (x, y + size), (x, y)]
    return [lonlat(cx, cy) for cx, cy in corners]


def square_way(x, y, size, tags):
    return {"type": "way", "id": 1, "tags": tags, "geometry": ring(x, y, size)}


def test_project_scales_degrees_to_metres():
    bbox = probe.BBOX
    x, y = probe.project(bbox.lon0 + 0.01, bbox.lat0 + 0.01, bbox)
    assert y == pytest.approx(1111.95, rel=1e-3)
    assert x == pytest.approx(1111.95 * math.cos(math.radians(bbox.lat0)), rel=1e-3)


def test_connectivity_two_equal_patches_without_links():
    stats = probe.connectivity([1.0, 1.0], [])
    assert (stats.components, stats.isolated) == (2, 2)
    assert stats.largest_share == pytest.approx(0.5)
    assert stats.connectivity == pytest.approx(0.5)


def test_connectivity_linked_patches_form_one_component():
    stats = probe.connectivity([1.0, 1.0], [(0, 1)])
    assert (stats.components, stats.isolated) == (1, 0)
    assert stats.connectivity == pytest.approx(1.0)


def test_connectivity_is_weighted_by_area():
    stats = probe.connectivity([3.0, 1.0], [])
    assert stats.largest_share == pytest.approx(0.75)
    assert stats.connectivity == pytest.approx(10 / 16)


def test_connectivity_rejects_empty_input():
    with pytest.raises(ValueError):
        probe.connectivity([], [])


def test_pairs_within_respects_threshold():
    patches = [box(0, 0, 100, 100), box(200, 0, 300, 100)]
    assert probe.pairs_within(patches, 50) == []
    assert probe.pairs_within(patches, 150) == [(0, 1)]


def test_collect_patches_merges_overlaps_and_filters_tags():
    elements = [
        square_way(0, 0, 100, PARK),
        square_way(50, 0, 100, PARK),
        square_way(1000, 0, 50, GRASS),
        square_way(2000, 0, 50, {"building": "yes"}),
    ]
    habitat = probe.collect_patches(elements, HABITAT, probe.BBOX)
    with_grass = probe.collect_patches(elements, HABITAT_AND_GRASS, probe.BBOX)
    assert [round(p.area) for p in habitat] == [15000]
    assert sorted(round(p.area) for p in with_grass) == [2500, 15000]


def test_collect_patches_clips_to_bbox():
    half_width, _ = probe.project(probe.BBOX.east, probe.BBOX.lat0, probe.BBOX)
    patches = probe.collect_patches([square_way(half_width - 50, 0, 100, PARK)], HABITAT, probe.BBOX)
    assert [round(p.area) for p in patches] == [5000]


def test_collect_patches_skips_open_ways():
    open_way = {"type": "way", "id": 2, "tags": PARK, "geometry": ring(0, 0, 100)[:-1]}
    assert probe.collect_patches([open_way], HABITAT, probe.BBOX) == []


def test_relation_with_hole_subtracts_inner_ring():
    relation = {
        "type": "relation",
        "id": 3,
        "tags": {"type": "multipolygon", **PARK},
        "members": [
            {"type": "way", "role": "outer", "geometry": ring(0, 0, 100)},
            {"type": "way", "role": "inner", "geometry": ring(40, 40, 20)},
        ],
    }
    patches = probe.collect_patches([relation], HABITAT, probe.BBOX)
    assert [round(p.area) for p in patches] == [9600]


def test_sweep_reports_all_patches_and_variant_without_largest():
    patches = [box(0, 0, 1000, 1000), box(1100, 0, 1200, 100), box(1300, 0, 1400, 100)]
    rows = {row.threshold_m: row for row in probe.sweep(patches, (50, 150))}
    assert rows[50].all_patches.components == 3
    assert rows[150].all_patches.components == 1
    assert rows[50].without_largest.components == 2
    assert rows[150].without_largest.connectivity == pytest.approx(1.0)


def test_sweep_needs_two_patches():
    with pytest.raises(ValueError):
        probe.sweep([box(0, 0, 10, 10)], (50,))


def test_summarize_reports_area_and_small_share():
    summary = probe.summarize([box(0, 0, 100, 100), box(200, 0, 220, 20)])
    assert summary.count == 2
    assert summary.total_ha == pytest.approx(1.04)
    assert summary.small_share == pytest.approx(0.5)
    assert summary.largest_share == pytest.approx(10000 / 10400)


def test_fetch_overpass_reads_cache_without_network(tmp_path, monkeypatch):
    cache = tmp_path / "osm.json"
    cache.write_text(json.dumps({"elements": []}), encoding="utf-8")
    monkeypatch.setattr(probe, "_http_json", lambda *a, **k: pytest.fail("сеть не должна вызываться"))
    assert probe.fetch_overpass("q", cache, refresh=False) == {"elements": []}


def test_fetch_overpass_writes_cache_on_success(tmp_path, monkeypatch):
    cache = tmp_path / "raw" / "osm.json"
    monkeypatch.setattr(probe, "_http_json", lambda *a, **k: {"elements": [1]})
    assert probe.fetch_overpass("q", cache, refresh=True) == {"elements": [1]}
    assert json.loads(cache.read_text(encoding="utf-8")) == {"elements": [1]}


def test_fetch_overpass_raises_when_every_endpoint_fails(tmp_path, monkeypatch):
    def down(*args, **kwargs):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(probe, "_http_json", down)
    with pytest.raises(RuntimeError) as error:
        probe.fetch_overpass("q", tmp_path / "osm.json", refresh=True)
    assert all(url in str(error.value) for url in probe.OVERPASS_URLS)


def test_fetch_overpass_treats_timeout_remark_as_failure(tmp_path, monkeypatch):
    partial = {"remark": "runtime error: Query timed out", "elements": []}
    monkeypatch.setattr(probe, "_http_json", lambda *a, **k: partial)
    with pytest.raises(RuntimeError):
        probe.fetch_overpass("q", tmp_path / "osm.json", refresh=True)
    assert not (tmp_path / "osm.json").exists()


def test_fetch_gbif_collects_counts_and_facets(monkeypatch):
    reply = {
        "count": 5,
        "facets": [
            {"field": "MONTH", "counts": [{"name": "6", "count": 3}]},
            {"field": "BASIS_OF_RECORD", "counts": [{"name": "HUMAN_OBSERVATION", "count": 4}]},
        ],
    }
    monkeypatch.setattr(probe, "_http_json", lambda *a, **k: reply)
    summary = probe.fetch_gbif(probe.BBOX)
    assert summary.counts == {name: 5 for name in probe.GBIF_TAXA}
    assert summary.group_total == 5
    assert summary.months == {"6": 3}
    assert summary.basis == {"HUMAN_OBSERVATION": 4}


def test_main_prints_tables(tmp_path, monkeypatch, capsys):
    elements = [square_way(0, 0, 100, PARK), square_way(400, 0, 100, PARK), square_way(900, 0, 50, GRASS)]
    payload = {"osm3s": {"timestamp_osm_base": "2026-01-01T00:00:00Z"}, "elements": elements}
    gbif = probe.GbifSummary(counts={"Apidae": 7}, group_total=7, months={"6": 7}, basis={"HUMAN_OBSERVATION": 7})
    monkeypatch.setattr(probe, "fetch_overpass", lambda *a, **k: payload)
    monkeypatch.setattr(probe, "fetch_gbif", lambda *a, **k: gbif)
    assert probe.main(["--cache-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "2026-01-01T00:00:00Z" in out
    assert "| Среда | 300 |" in out
    assert "| Среда + газоны | 1000 |" in out
    assert "| Apidae | 7 |" in out


def test_main_returns_error_code_when_data_unavailable(tmp_path, monkeypatch, capsys):
    def unavailable(*args, **kwargs):
        raise RuntimeError("Overpass недоступен")

    monkeypatch.setattr(probe, "fetch_overpass", unavailable)
    assert probe.main(["--cache-dir", str(tmp_path)]) == 1
    assert "Overpass недоступен" in capsys.readouterr().err
