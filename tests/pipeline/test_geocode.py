"""Тесты адресов Nominatim: формат, кеш, точки из results.json. Без сети."""
from pipeline import geocode as G


def test_format_prefers_street_and_house_then_district():
    assert G.format_address({"address": {"road": "проспект Абая", "house_number": "10"}}) == "проспект Абая, 10"
    assert G.format_address({"address": {"road": "улица Сатпаева"}}) == "улица Сатпаева"
    assert G.format_address({"address": {"suburb": "Бостандыкский район"}}) == "Бостандыкский район"
    assert G.format_address({"error": "Unable to geocode"}) is None


def test_fill_asks_only_for_new_points_and_keeps_the_cache(tmp_path):
    calls = []

    def fake(lon, lat):
        calls.append((lon, lat))
        return {"address": {"road": f"улица {len(calls)}"}}

    assert G.fill(tmp_path, [(76.9, 43.2), (76.91, 43.21)], reverse=fake, interval_s=0) == 2
    assert G.fill(tmp_path, [(76.9, 43.2), (76.92, 43.22)], reverse=fake, interval_s=0) == 1
    cache = G.load_cache(tmp_path)
    assert len(cache["entries"]) == 3 and cache["user_agent"] == "aracity-hackathon-pipeline/0.1"
    assert G.addresses(cache)[G.key_of(76.9, 43.2)] == "улица 1"


def test_chosen_points_collects_greedy_and_sort_from_both_weights():
    results = {
        "scenarios": {"300": {"greedy": [{"sites": [5, 2]}], "sort": [{"sites": [7]}]}},
        "scenarios_area": {"300": {"greedy": [{"sites": [9]}], "sort": []}},
    }
    assert G.chosen_points(results) == [2, 5, 7, 9]
