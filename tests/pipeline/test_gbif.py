"""GBIF: пагинация без сети и фильтры качества."""
from pipeline import gbif
from pipeline.config import BBOX


def record(**kw):
    rec = {"key": 1, "taxon": "Apidae", "lat": 43.2, "lon": 76.9, "date": "2025-05-01",
           "basisOfRecord": "HUMAN_OBSERVATION", "coordinateUncertaintyInMeters": 10, "license": "cc-by",
           "datasetKey": "d", "status": "PRESENT"}
    rec.update(kw)
    return rec


def test_fetch_taxon_walks_pages_until_end():
    pages = {0: {"results": [{"key": i} for i in range(300)], "endOfRecords": False, "count": 450},
             300: {"results": [{"key": i} for i in range(150)], "endOfRecords": True, "count": 450}}
    seen = []

    def fake(url):
        offset = int(url.split("offset=")[1].split("&")[0])
        seen.append(offset)
        return pages[offset]

    out = gbif.fetch_taxon(BBOX, 4334, fetch=fake, log=None)
    assert len(out) == 450 and seen == [0, 300]


def test_clean_drops_uncertain_duplicates_absent_and_outside():
    records = [
        record(key=1),
        record(key=2),  # та же точка и дата — дубликат
        record(key=3, coordinateUncertaintyInMeters=5000),
        record(key=4, coordinateUncertaintyInMeters=None, lat=43.21),  # погрешность не указана — оставляем
        record(key=5, lat=50.0),
        record(key=6, status="ABSENT", lat=43.22),
    ]
    kept, dropped = gbif.clean(records)
    assert [r["key"] for r in kept] == [1, 4]
    assert sum(dropped.values()) == 4
    assert set(kept[0]) == set(gbif.FIELDS)


def test_is_pollinator_by_family_or_order():
    assert gbif.is_pollinator({"family": "Apidae", "order": "Hymenoptera"})
    assert gbif.is_pollinator({"family": "Nymphalidae", "order": "Lepidoptera"})
    assert not gbif.is_pollinator({"family": "Formicidae", "order": "Hymenoptera"})


def test_download_builds_compact_snapshot_without_pollinators_in_background():
    def fake(url):
        return {"results": [
            {"key": 7, "decimalLatitude": 43.2, "decimalLongitude": 76.9, "eventDate": "2024-06-01T10:00",
             "family": "Formicidae", "order": "Hymenoptera", "license": "cc0"},
            {"key": 8, "decimalLatitude": 43.3, "decimalLongitude": 76.9, "family": "Apidae"},
        ], "endOfRecords": True}

    snap = gbif.download({"Insecta": 216}, exclude_pollinators=True, fetch=fake, log=None)
    rows = gbif.records_of(snap)
    assert [r["key"] for r in rows] == [7]  # пчела из фона вычищена
    assert rows[0]["date"] == "2024-06-01"
    assert snap["fields"] == list(gbif.FIELDS)
