"""pipeline/geo.py — копия функций пробы. Проверяем, что копия не разошлась с оригиналом."""
from pathlib import Path

import pytest

from pipeline import geo, osm
from pipeline.config import load_script

SNAPSHOT = Path(__file__).resolve().parents[2] / "data" / "snapshot"


@pytest.fixture(scope="module")
def probe():
    return load_script("probe_green_network")


def test_constants_and_tags_match_the_probe(probe):
    for name in ("EARTH_RADIUS_M", "MIN_PATCH_M2", "M2_PER_HA", "OVERPASS_TIMEOUT_S", "CACHE_NAME",
                 "OVERPASS_URLS", "HABITAT_TAGS", "GRASS_TAGS"):
        assert getattr(geo, name) == getattr(probe, name), name
    assert (geo.BBOX.south, geo.BBOX.west, geo.BBOX.north, geo.BBOX.east) == (
        probe.BBOX.south, probe.BBOX.west, probe.BBOX.north, probe.BBOX.east)


def test_projection_and_query_match_the_probe(probe):
    for lon, lat in ((76.75, 43.15), (76.925, 43.25), (77.1, 43.35)):
        assert geo.project(lon, lat, geo.BBOX) == probe.project(lon, lat, probe.BBOX)
        x, y = geo.project(lon, lat, geo.BBOX)
        assert geo.unproject(x, y, geo.BBOX) == probe.unproject(x, y, probe.BBOX)
    tags = (geo.HABITAT_TAGS, geo.GRASS_TAGS)
    assert geo.build_overpass_query(geo.BBOX, tags) == probe.build_overpass_query(probe.BBOX, tags)


def test_patches_and_pairs_match_the_probe_on_the_snapshot(probe):
    elements = osm.load_green(SNAPSHOT)["elements"]
    ours = geo.collect_patches(elements, (geo.HABITAT_TAGS,), geo.BBOX)
    theirs = probe.collect_patches(elements, (probe.HABITAT_TAGS,), probe.BBOX)
    assert len(ours) == len(theirs)
    assert all(a.equals_exact(b, 0) for a, b in zip(ours, theirs, strict=True))
    assert geo.pairs_within(ours[:400], 300) == probe.pairs_within(theirs[:400], 300)
