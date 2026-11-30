"""Фенология цветения видов справочника по iNaturalist: в какие месяцы вид цветёт в Алматы.

Для каждого вида из data/plants.csv (и видов из --extra) спрашиваем iNaturalist API:
- taxon_id по латинскому имени (/v1/taxa, ранг species, точное совпадение имени или синонима);
- гистограмму по месяцам (/v1/observations/histogram, interval=month_of_year) для наблюдений
  research grade с аннотацией «Plant Phenology = Flowering» (term_id=12, term_value_id=13);
- такую же гистограмму без фильтра по фенологии — чтобы отличить «не цветёт» от «не наблюдали»;
- список самих наблюдений цветения в регионе «almaty» (id, дата, координаты, лицензия) —
  каждое можно открыть: https://www.inaturalist.org/observations/<id>.

Регионы (см. REGIONS): город Алматы (place_id 35074), рамка «Алматы и предгорья»
43.0–43.5° с. ш., 76.5–77.5° в. д. (основная для правила) и Заилийский Алатау шире.

Запуск:   python scripts/plants_inat.py [--refresh] [--extra "Latin name" ...]
Кеш:      data/raw/inat/ (сырые ответы API, в git не попадают; повторный запуск без --refresh
          идёт без сети)
Снимок:   data/snapshot/inat_flowering.json (только счётчики и id наблюдений)
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLANTS_CSV = ROOT / "data" / "plants.csv"
CACHE_DIR = ROOT / "data" / "raw" / "inat"
OUT = ROOT / "data" / "snapshot" / "inat_flowering.json"

API = "https://api.inaturalist.org/v1"
USER_AGENT = "aracity-hackathon-pipeline/0.1"
PAUSE_S = 1.1  # iNaturalist просит не больше ~1 запроса в секунду
TZ = timezone(timedelta(hours=5))

FLOWERING = {"term_id": 12, "term_value_id": 13}  # Plant Phenology = Flowering
REGIONS: dict[str, dict] = {
    "city": {"title": "г. Алматы (iNaturalist place 35074, граница города)", "params": {"place_id": 35074}},
    "almaty": {"title": "Алматы и предгорья: 43.0–43.5° с. ш., 76.5–77.5° в. д.",
               "params": {"swlat": 43.0, "swlng": 76.5, "nelat": 43.5, "nelng": 77.5}},
    "ile_alatau": {"title": "Заилийский Алатау и предгорья шире: 42.8–43.8° с. ш., 75.5–78.5° в. д.",
                   "params": {"swlat": 42.8, "swlng": 75.5, "nelat": 43.8, "nelng": 78.5}},
}
MAIN_REGION = "almaty"
FETCHED: set[str] = set()  # даты ответов API (из кеша или свежих) — в снимок, а не время запуска


def _get(path: str, params: dict, refresh: bool) -> dict:
    """GET к API с кешем на диске: ключ — путь и отсортированные параметры."""
    query = urllib.parse.urlencode(sorted(params.items()))
    url = f"{API}{path}?{query}"
    key = hashlib.sha1(url.encode()).hexdigest()[:16]
    cache = CACHE_DIR / f"{path.strip('/').replace('/', '_')}_{key}.json"
    if cache.exists() and not refresh:
        cached = json.loads(cache.read_text(encoding="utf-8"))
        FETCHED.add(cached["fetched"][:10])
        return cached["response"]
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.load(r)
            break
        except (urllib.error.URLError, TimeoutError) as e:  # 429 и сбои сети — ждём и повторяем
            print(f"  повтор {attempt + 1}: {e}", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    else:
        raise RuntimeError(f"не удалось получить {url}")
    time.sleep(PAUSE_S)
    FETCHED.add(datetime.now(TZ).strftime("%Y-%m-%d"))
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"url": url, "fetched": datetime.now(TZ).isoformat(timespec="seconds"),
                                 "response": data}, ensure_ascii=False), encoding="utf-8")
    return data


def resolve_taxon(latin: str, refresh: bool) -> dict | None:
    """taxon_id iNaturalist для латинского имени: точное совпадение имени, иначе синонима."""
    data = _get("/taxa", {"q": latin, "rank": "species", "per_page": 30}, refresh)
    exact = [t for t in data["results"] if t["name"] == latin]
    syn = [t for t in data["results"] if t.get("matched_term") == latin]
    pick = (exact or syn or [None])[0]
    if pick is None:
        return None
    return {"id": pick["id"], "name": pick["name"], "matched_term": pick.get("matched_term"),
            "synonym": pick["name"] != latin}


def histogram(taxon_id: int, region: str, flowering: bool, refresh: bool) -> dict[str, int]:
    params = {"taxon_id": taxon_id, "quality_grade": "research", "interval": "month_of_year",
              "date_field": "observed", **REGIONS[region]["params"]}
    if flowering:
        params.update(FLOWERING)
    data = _get("/observations/histogram", params, refresh)
    return {str(m): int(data["results"]["month_of_year"][str(m)]) for m in range(1, 13)}


def flowering_observations(taxon_id: int, region: str, refresh: bool) -> list[dict]:
    """Наблюдения цветения в регионе: id, дата, месяц, координаты (3 знака), лицензия, скрыты ли."""
    out: list[dict] = []
    page = 1
    while True:
        params = {"taxon_id": taxon_id, "quality_grade": "research", "per_page": 200, "page": page,
                  "order_by": "id", "order": "asc", **FLOWERING, **REGIONS[region]["params"]}
        data = _get("/observations", params, refresh)
        for o in data["results"]:
            lat, lon = (float(x) for x in o["location"].split(",")) if o.get("location") else (None, None)
            out.append({
                "id": o["id"], "date": o.get("observed_on"),
                "month": (o.get("observed_on_details") or {}).get("month"),
                "lat": round(lat, 3) if lat is not None else None,
                "lon": round(lon, 3) if lon is not None else None,
                "license": o.get("license_code"), "obscured": bool(o.get("obscured")),
                "taxon": (o.get("taxon") or {}).get("name"),
            })
        if page * 200 >= data["total_results"]:
            return out
        page += 1


def read_latins(extra: list[str]) -> list[tuple[str, str]]:
    with PLANTS_CSV.open(encoding="utf-8", newline="") as f:
        rows = [(r["id"], r["latin"].strip()) for r in csv.DictReader(f)]
    known = {la for _, la in rows}
    rows += [("", la) for la in extra if la not in known]
    return rows


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true", help="перекачать ответы API, не брать из кеша")
    ap.add_argument("--extra", nargs="*", default=[], help="доп. латинские имена (кандидаты в справочник)")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)

    species: dict[str, dict] = {}
    licenses: Counter = Counter()
    for sid, latin in read_latins(a.extra):
        taxon = resolve_taxon(latin, a.refresh)
        rec: dict = {"id": sid or None, "taxon": taxon}
        if taxon is None:
            print(f"{latin}: нет в iNaturalist", file=sys.stderr)
            species[latin] = rec
            continue
        rec["flowering"] = {r: histogram(taxon["id"], r, True, a.refresh) for r in REGIONS}
        rec["all_research"] = {r: histogram(taxon["id"], r, False, a.refresh) for r in REGIONS}
        obs = flowering_observations(taxon["id"], MAIN_REGION, a.refresh)
        hist = Counter(str(o["month"]) for o in obs)
        if any(hist.get(m, 0) != c for m, c in rec["flowering"][MAIN_REGION].items()):
            print(f"  {latin}: гистограмма и список наблюдений расходятся", file=sys.stderr)
        licenses.update(o["license"] or "all rights reserved" for o in obs)
        rec["observations"] = obs
        species[latin] = rec
        fl = rec["flowering"][MAIN_REGION]
        print(f"{latin:28s} цветение ({MAIN_REGION}): "
              f"{ {int(m): c for m, c in fl.items() if c} }  всего RG: {sum(rec['all_research'][MAIN_REGION].values())}")

    snapshot = {
        "about": ("Счётчики наблюдений iNaturalist (research grade) по месяцам: с аннотацией «Plant Phenology = "
                  "Flowering» (flowering) и все (all_research). Собрано scripts/plants_inat.py."),
        "api": API,
        "query": {"quality_grade": "research", "interval": "month_of_year", "date_field": "observed",
                  "phenology": FLOWERING},
        "regions": {k: {"title": v["title"], **v["params"]} for k, v in REGIONS.items()},
        "main_region": MAIN_REGION,
        "fetched": sorted(FETCHED),
        "license": ("Наблюдения iNaturalist принадлежат их авторам и выложены под их лицензиями "
                    "(в основном CC BY-NC 4.0; см. license_counts). Мы храним только счётчики, id наблюдений, "
                    "даты и округлённые координаты; авторство — по ссылке https://www.inaturalist.org/observations/<id>. "
                    "Данные research grade также публикуются в GBIF: iNaturalist Research-grade Observations, "
                    "doi:10.15468/ab3s5x."),
        "license_counts": dict(licenses.most_common()),
        "species": species,
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"→ {a.out}")


if __name__ == "__main__":
    main()
