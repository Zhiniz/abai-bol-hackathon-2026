"""Сбор и проверка фактов справочника растений: WCVP и GBIF, GloBI, MBG, PFAF, Плантариум.

Первую версию справочника 2026-11-30 собирали скриптами в рабочей папке агента, в репозиторий
они не попали. Этот скрипт восстанавливает те же запросы и правила разбора (docs/sources/plants.md,
таблица «Правила по полям»), чтобы любой мог повторить проверку.

Режимы:
  python scripts/plants_fetch.py --check            # сверить data/plants.csv с источниками
  python scripts/plants_fetch.py --check --only tusfar,croala
  python scripts/plants_fetch.py --species "Geum urbanum" --mbg <taxonid> --pfaf --plt <item id>
                                                     # собрать факты для нового вида

Ссылки на страницы MBG, PFAF и Плантариума для --check берутся из data/plants_sources.csv.
Все ответы кешируются в data/raw/plants_fetch/ (в git не попадают): повторный запуск идёт без
сети, --refresh перекачивает. Отчёт сверки — data/raw/plants_fetch/check.json и печать в консоль.

Что сверяем и как (правила — те же, что при сборке):
- native:      GBIF Species API /species/{key}/distributions — запись TDWG:KAZ от WCVP без INTRODUCED;
- gbif:        число находок в рамке Алматы (S02), сравниваем с числом в notes;
- pollinators: GloBI visitsFlowersOf/pollinates (+ обратный запрос), группы по пути таксона,
               плюс «Attracts: Butterflies» у MBG;
- bloom:       MBG «Bloom Time», иначе PFAF «in flower from … to …»; месяцы фото Плантариума (bloom_local);
- light:       MBG «Sun», PFAF «can grow in … shade», Плантариум «Отношение к свету» (объединение);
- water:       MBG «Water», иначе PFAF, иначе Плантариум «Отношение к влаге»;
- ru, toxic:   заголовок страницы Плантариума, пометка «Ядовитое».
Фото Плантариума из Алматинской обл. (PLF-*) проверяем по id фото из plants_sources.csv:
дата съёмки и подпись на странице каждого фото.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLANTS_CSV = ROOT / "data" / "plants.csv"
SOURCES_CSV = ROOT / "data" / "plants_sources.csv"
CACHE = ROOT / "data" / "raw" / "plants_fetch"
UA = "aracity-hackathon-pipeline/0.1"
FRAME = {"decimalLatitude": "43.15,43.35", "decimalLongitude": "76.75,77.10"}  # рамка Алматы, как S02

MONTHS_EN = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"], start=1)}
MONTHS_RU_GEN = {"января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6, "июля": 7,
                 "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12}
BEE_FAMILIES = {"Apidae", "Megachilidae", "Andrenidae", "Halictidae", "Colletidae", "Melittidae"}


# ---------- сеть с кешем ----------

def fetch(url: str, refresh: bool = False, binary_ok: bool = False) -> str:
    key = hashlib.sha1(url.encode()).hexdigest()[:20]
    path = CACHE / f"{key}.txt"
    if path.exists() and not refresh:
        return path.read_text(encoding="utf-8")
    ua = UA if "api." in url else "Mozilla/5.0 (" + UA + ")"
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raw = b""
                break
            time.sleep(3 * (attempt + 1))
        except urllib.error.URLError as e:
            # plantfinder.mobot.org отдаёт неполную цепочку сертификатов: Python её не принимает,
            # curl достраивает по системному хранилищу.
            if isinstance(e.reason, ssl.SSLCertVerificationError):
                raw = subprocess.run(["curl", "-sL", "--max-time", "60", "-A", ua, url],
                                     capture_output=True, check=True).stdout
                break
            time.sleep(3 * (attempt + 1))
        except TimeoutError:
            time.sleep(3 * (attempt + 1))
    else:
        raise RuntimeError(f"не удалось получить {url}")
    text = raw.decode("utf-8", errors="replace")
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    time.sleep(1.0)  # вежливость к сайтам
    return text


def fetch_json(url: str, refresh: bool = False) -> dict:
    return json.loads(fetch(url, refresh) or "{}")


def plain(page: str) -> str:
    """HTML → текст в одну строку."""
    page = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", page)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page)))


# ---------- GBIF / WCVP ----------

def gbif_key(latin: str, refresh: bool) -> int | None:
    q = urllib.parse.urlencode({"name": latin, "kingdom": "Plantae"})
    d = fetch_json(f"https://api.gbif.org/v1/species/match?{q}", refresh)
    return d.get("acceptedUsageKey") or d.get("usageKey")


def wcvp_native(key: int, refresh: bool) -> bool | None:
    d = fetch_json(f"https://api.gbif.org/v1/species/{key}/distributions?limit=1000", refresh)
    kaz = [r for r in d.get("results", []) if r.get("locationId") == "TDWG:KAZ" and "WCVP" in (r.get("source") or "")]
    if not kaz:
        return False
    return not any(r.get("establishmentMeans") == "INTRODUCED" for r in kaz)


def gbif_count(key: int, refresh: bool) -> int:
    q = urllib.parse.urlencode({"taxonKey": key, **FRAME, "limit": 0})
    return int(fetch_json(f"https://api.gbif.org/v1/occurrence/search?{q}", refresh).get("count", 0))


# ---------- GloBI ----------

def globi_groups(latin: str, refresh: bool) -> list[str]:
    base = "https://api.globalbioticinteractions.org/interaction?"
    q1 = urllib.parse.urlencode([("targetTaxon", latin), ("interactionType", "visitsFlowersOf"),
                                 ("interactionType", "pollinates"), ("fields", "source_taxon_path"), ("limit", 4096)])
    q2 = urllib.parse.urlencode([("sourceTaxon", latin), ("interactionType", "flowersVisitedBy"),
                                 ("interactionType", "pollinatedBy"), ("fields", "target_taxon_path"), ("limit", 4096)])
    paths = [row[0] or "" for q in (q1, q2) for row in fetch_json(base + q, refresh).get("data", [])]
    groups: set[str] = set()
    for p in paths:
        parts = [x.strip() for x in p.split("|")]
        if "Bombus" in parts:
            groups.add("шмели")
        elif "Apis" in parts:
            groups.add("медоносная пчела")
        elif BEE_FAMILIES & set(parts) or "Anthophila" in parts:
            groups.add("одиночные пчёлы")
        if "Syrphidae" in parts:
            groups.add("журчалки")
        if "Lepidoptera" in parts:
            groups.add("бабочки")
    return sorted(groups)


# ---------- MBG Plant Finder ----------

def parse_mbg(page: str) -> dict:
    t = plain(page)
    out: dict = {}
    m = re.search(r"Bloom Time:\s*(.+?)\s+(?:Bloom Description|Sun):", t)
    if m:
        out["bloom_text"] = m.group(1)
        out["bloom"] = months_from_en(m.group(1))
    m = re.search(r"Sun:\s*(.+?)\s+Water:", t)
    if m:
        s = m.group(1).lower()
        light = []
        if "full sun" in s:
            light.append("солнце")
        if "part shade" in s:
            light.append("полутень")
        if "full shade" in s:
            light.append("тень")
        out["sun_text"], out["light"] = m.group(1), light
    m = re.search(r"Water:\s*(.+?)\s+Maintenance:", t)
    if m:
        w = m.group(1).lower()
        out["water_text"] = m.group(1)
        out["water"] = ("низкий" if w.startswith("dry") else "высокий" if ("wet" in w) else "средний")
    m = re.search(r"Height:\s*([\d.]+)\s*to\s*([\d.]+)\s*feet", t)
    if m:
        out["height_cm"] = [round(float(m.group(1)) * 30.48), round(float(m.group(2)) * 30.48)]
    out["butterflies"] = bool(re.search(r"Attracts:[^:]*Butterflies", t))
    return out


def months_from_en(text: str) -> list[int]:
    """'May to June' → [5, 6]; 'June to frost' → 6..10; 'March' → [3]."""
    words = re.findall(r"[a-z]+", text.lower())
    ms = [MONTHS_EN[w] for w in words if w in MONTHS_EN]
    if not ms:
        return []
    lo, hi = ms[0], ms[-1]
    if "frost" in words:
        hi = 10
    return list(range(lo, hi + 1)) if lo <= hi else list(range(lo, 13)) + list(range(1, hi + 1))


# ---------- PFAF ----------

def parse_pfaf(page: str) -> dict:
    t = plain(page)
    out: dict = {}
    m = re.search(r"in flower from (\w+) to (\w+)", t) or re.search(r"in flower in (\w+)", t)
    if m:
        out["bloom_text"] = m.group(0)
        out["bloom"] = months_from_en(" to ".join(m.groups()))
    m = re.search(r"It (?:can grow|cannot grow)[^.]*shade[^.]*\.", t)
    if m:
        s = m.group(0)
        light = []
        if "cannot grow in the shade" in s or "no shade" in s:
            light.append("солнце")
        if "semi-shade" in s:
            light.append("полутень")
        if "full shade" in s:
            light.append("тень")
        out["shade_text"], out["light"] = s, light
    m = re.search(r"It prefers ([^.]*?) soil", t)
    if m:
        s = m.group(1)
        out["moist_text"] = s
        out["water"] = "низкий" if "dry" in s else "высокий" if "wet" in s else "средний"
    m = re.search(r"growing to ([\d.]+) m", t)
    if m:
        out["height_cm"] = [round(float(m.group(1)) * 100)] * 2
    return out


# ---------- Плантариум ----------

def parse_plantarium(page: str) -> dict:
    out: dict = {}
    m = re.search(r"<title>(.*?) - ", page)
    if m:
        out["ru"] = html.unescape(m.group(1)).strip()
    t = plain(page)
    m = re.search(r"Отношение к влаге (.+?) Отношение к", t)
    if m:
        out["moist_text"] = m.group(1)
    m = re.search(r"Отношение к свету (.+?) (?:Особенности|goTraits|Веб-ресурсы)", t)
    if m:
        s = m.group(1)
        out["light_text"] = s
        light = []
        if "Светолюбивое" in s:
            light.append("солнце")
        if "Теневыносливое" in s:
            light.append("полутень")
        if "Тенелюбивое" in s:
            light.append("тень")
        out["light"] = light
    m = re.search(r"Отношение к свету .+? Особенности (.+?) (?:goTraits|Веб-ресурсы|Карта распространения)", t)
    out["features"] = m.group(1) if m else ""
    out["toxic"] = "Ядовитое" in out["features"]
    return out


def parse_plantarium_photo(page: str, refresh: bool = False) -> dict:
    """Страница фото Плантариума: подпись, дата съёмки, место.

    Подпись стоит после ссылок навигации («…к другому фото в географической точке»). Дата —
    «6 августа 2007 г.» или «09.09.2009». Область берём со страницы географической точки
    («Административное положение: Казахстан, Алматинская область, …»), высоту — из подписи.
    """
    t = plain(page)
    i = t.find("в географической точке")
    caption = t[i + len("в географической точке"):][:400] if i >= 0 else t
    caption = caption.split("Место съёмки")[0].strip()
    m = re.search(r"(\d{1,2}) (" + "|".join(MONTHS_RU_GEN) + r") (\d{4})", caption)
    if m:
        month, date_text = MONTHS_RU_GEN[m.group(2)], m.group(0)
    else:
        m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", caption)
        month, date_text = (int(m.group(2)), m.group(0)) if m else (None, None)
    alt = re.search(r"(\d[\d ]*)\s*м н\.у\.м", caption)
    point = re.search(r"/page/landscapes/point/(\d+)\.html", page)
    admin = ""
    if point:
        pt = plain(fetch(f"https://www.plantarium.ru/page/landscapes/point/{point.group(1)}.html", refresh))
        a = re.search(r"Административное положение:\s*(.+?)\s*Физико-географическое", pt)
        admin = a.group(1) if a else ""
    return {"month": month, "date_text": date_text, "caption": caption[:200], "admin": admin,
            "altitude_m": int(alt.group(1).replace(" ", "")) if alt else None,
            "almaty": "Алматинская область" in admin,
            "flowering": bool(re.search(r"[Цц]вет|[Сс]оцвет", caption))}


# ---------- сверка со справочником ----------

def months(text: str) -> list[int]:
    out: set[int] = set()
    for part in filter(None, (p.strip() for p in text.split(","))):
        a, _, b = part.partition("-")
        out.update(range(int(a), int(b or a) + 1))
    return sorted(out)


def check(only: set[str] | None, refresh: bool) -> list[dict]:
    sources = {r["id"]: r for r in csv.DictReader(SOURCES_CSV.open(encoding="utf-8"))}
    rows = list(csv.DictReader(PLANTS_CSV.open(encoding="utf-8")))
    report = []
    for r in rows:
        sid = r["id"]
        if only and sid not in only:
            continue
        got: dict = {}
        key = gbif_key(r["latin"], refresh)
        if key:
            got["native"] = wcvp_native(key, refresh)
            got["gbif"] = gbif_count(key, refresh)
        groups = set(globi_groups(r["latin"], refresh))
        mbg = parse_mbg(fetch(sources[f"MBG-{sid}"]["url"], refresh)) if f"MBG-{sid}" in sources else {}
        pfaf = parse_pfaf(fetch(sources[f"PFAF-{sid}"]["url"], refresh)) if f"PFAF-{sid}" in sources else {}
        plt = parse_plantarium(fetch(sources[f"PLT-{sid}"]["url"], refresh)) if f"PLT-{sid}" in sources else {}
        if mbg.get("butterflies"):
            groups.add("бабочки")
        got["pollinators"] = sorted(groups)
        lit = mbg.get("bloom") or pfaf.get("bloom") or []
        got["bloom"] = sorted(set(lit) | set(months(r["bloom_local"])))
        got["light"] = sorted(set(mbg.get("light", [])) | set(pfaf.get("light", [])) | set(plt.get("light", [])))
        got["water"] = mbg.get("water") or pfaf.get("water")
        got["ru"] = plt.get("ru")
        got["plantarium_toxic"] = plt.get("toxic")
        photos = []
        if f"PLF-{sid}" in sources:  # фото цветения из Алматинской обл.: id перечислены в поле what
            ids = re.findall(r"\d+", sources[f"PLF-{sid}"]["what"].split("id фото:")[-1])
            for pid in ids:
                ph = parse_plantarium_photo(fetch(f"https://www.plantarium.ru/page/image/id/{pid}.html", refresh), refresh)
                photos.append({"id": pid, **ph})
            got["bloom_local"] = sorted({p["month"] for p in photos if p["almaty"] and p["flowering"] and p["month"]})
        exp = {
            "native": r["native"] == "да",
            "gbif": int(m.group(1)) if (m := re.search(r"находок в GBIF в рамке Алматы: (\d+)", r["notes"])) else 0,
            "pollinators": sorted(r["pollinators"].split(";")),
            "bloom": months(r["bloom"]),
            "light": sorted(r["light"].split(";")),
            "water": r["water"],
            "ru": r["ru"],
            "plantarium_toxic": "Плантариум: ядовитое" in r["toxic"],
        }
        if not got["water"]:  # нет MBG и PFAF — полив брали из Плантариума, его сверяем глазами
            exp.pop("water"), got.pop("water")
        if photos:
            exp["bloom_local"] = months(r["bloom_local"])
        diff = {k: {"csv": exp[k], "source": got.get(k)} for k in exp if got.get(k) != exp[k]}
        report.append({"id": sid, "latin": r["latin"], "diff": diff, "mbg": mbg, "pfaf": pfaf, "plantarium": plt,
                       "photos": photos})
        print(f"{sid}: {'совпадает' if not diff else diff}")
    return report


def collect(latin: str, mbg_id: str | None, pfaf: bool, plt_id: str | None, refresh: bool) -> dict:
    """Факты для нового вида (печать в консоль; в справочник переносим руками с id источников)."""
    out: dict = {"latin": latin}
    key = gbif_key(latin, refresh)
    out["gbif_key"] = key
    if key:
        out["native_wcvp"] = wcvp_native(key, refresh)
        out["gbif_almaty"] = gbif_count(key, refresh)
    out["globi"] = globi_groups(latin, refresh)
    if mbg_id:
        out["mbg"] = parse_mbg(fetch(f"https://plantfinder.mobot.org/PlantFinderDetails.aspx?taxonid={mbg_id}", refresh))
    if pfaf:
        q = urllib.parse.quote_plus(latin)
        out["pfaf"] = parse_pfaf(fetch(f"https://pfaf.org/user/Plant.aspx?LatinName={q}", refresh))
    if plt_id:
        out["plantarium"] = parse_plantarium(fetch(f"https://www.plantarium.ru/page/view/item/{plt_id}.html", refresh))
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--species")
    ap.add_argument("--mbg")
    ap.add_argument("--pfaf", action="store_true")
    ap.add_argument("--plt")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args(argv)
    if a.check:
        rep = check(set(filter(None, a.only.split(","))) or None, a.refresh)
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / "check.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        n = sum(1 for r in rep if r["diff"])
        print(f"видов: {len(rep)}, с расхождениями: {n}", file=sys.stderr)
    elif a.species:
        print(json.dumps(collect(a.species, a.mbg, a.pfaf, a.plt, a.refresh), ensure_ascii=False, indent=1))
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
