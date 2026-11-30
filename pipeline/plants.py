"""Справочник растений для опылителей и подбор набора видов, который цветёт с марта по октябрь.

Вход:   data/plants.csv (виды) и data/plants_sources.csv (источники).
Выход:  web/public/data/plants.json — формат в docs/DATA-CONTRACT.md, раздел plants.json.

Задача подбора — покрытие множества. Месяцы 3–10 — элементы, вид — подмножество месяцев,
в которые он цветёт. Ищем наименьший набор видов, у которого в каждый месяц цветёт хотя бы
один вид (или `need` видов). Решаем двумя способами и сравниваем:
- жадно: на каждом шаге берём вид, который закрывает больше всего непокрытых месяцев;
- точно: перебор с возвратом по первому непокрытому месяцу с растущим размером набора.
При равном размере набора предпочитаем больше местных видов, затем больше групп опылителей,
затем больший запас (сумму лишних месяцев цветения), затем алфавит id — так результат
воспроизводим.

Запуск:  python -m pipeline.plants [--out web/public/data/plants.json]
"""
from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass, field
from datetime import timedelta, timezone
from itertools import combinations
from pathlib import Path
from typing import Iterable, Sequence

ROOT = Path(__file__).resolve().parents[1]
PLANTS_CSV = ROOT / "data" / "plants.csv"
SOURCES_CSV = ROOT / "data" / "plants_sources.csv"
OUT_JSON = ROOT / "web" / "public" / "data" / "plants.json"

MONTHS: tuple[int, ...] = (3, 4, 5, 6, 7, 8, 9, 10)
UTC5 = timezone(timedelta(hours=5))

TYPES = {"однолетник", "двулетник", "многолетник", "луковичное", "кустарник", "дерево"}
LIGHTS = ("солнце", "полутень", "тень")
WATERS = ("низкий", "средний", "высокий")
GROUPS = ("шмели", "медоносная пчела", "одиночные пчёлы", "журчалки", "бабочки")
# Условия площадки из контракта → значение поля light у вида.
CONDITIONS = {"sun": "солнце", "partial": "полутень", "shade": "тень"}
# Обязательные факты: у каждого должен быть источник (колонка src_<поле>).
FACT_FIELDS = ("ru", "bloom", "light", "water", "native", "pollinators")
# Необязательные факты: могут быть пустыми, но если заполнены — нужен источник.
OPTIONAL_FIELDS = ("height_cm", "ile_alatau", "toxic", "notes")


@dataclass(frozen=True)
class Species:
    """Одна строка справочника. Списки уже разобраны из CSV."""

    id: str
    ru: str
    kk: str
    latin: str
    family: str
    type: str
    bloom: tuple[int, ...]
    bloom_region: str
    light: tuple[str, ...]
    water: str
    native: bool
    ile_alatau: bool
    pollinators: tuple[str, ...]
    height_cm: tuple[int, int] | None
    toxic: str
    notes: str
    src: dict = field(default_factory=dict, hash=False, compare=False)

    @property
    def sources(self) -> list[str]:
        """Все источники вида без повторов, в порядке полей."""
        seen: list[str] = []
        for ids in self.src.values():
            for s in ids:
                if s not in seen:
                    seen.append(s)
        return seen


# Не сажать: инвазионные виды из «Чёрной книги Алматинской области» (источник S07). Здесь — те,
# что сажают ради цветения, мёда или живой изгороди, и самые агрессивные. Полный список
# из 71 вида — в оглавлении книги. Русские и казахские названия — как в книге.
AVOID: tuple[tuple[str, str, str, str], ...] = (
    # латынь, ru, kk, почему соблазнительно
    ("Acer negundo", "Клён американский (клён ясенелистный)", "Американдық үйеңкі", "быстро растёт, часто сажают в городе"),
    ("Robinia pseudoacacia", "Робиния лжеакация", "Ақ робиния", "медонос"),
    ("Tilia cordata", "Липа сердцевидная (липа мелколистная)", "Өзекті жөкеағашы", "медонос"),
    ("Amorpha fruticosa", "Аморфа кустарниковая", "Бұталы аморфа", "медонос, живая изгородь"),
    ("Caragana arborescens", "Карагана древовидная (жёлтая акация)", "Ағаштүсті қараған", "живая изгородь, цветёт весной"),
    ("Asclepias syriaca", "Ваточник сирийский", "Сириялық ваточник", "привлекает бабочек"),
    ("Impatiens glandulifera", "Недотрога железконосная", "", "привлекает шмелей"),
    ("Oenothera biennis", "Энотера двулетняя", "Екіжылдық есекшөп", "декоративное"),
    ("Leucanthemum vulgare", "Нивяник обыкновенный", "Кәдімгі нивяник", "луговая «ромашка» в семенных смесях"),
    ("Saponaria officinalis", "Мыльнянка лекарственная", "Дәрілік сабыншөп", "декоративное"),
    ("Trifolium incarnatum", "Клевер мясо-красный", "Қызыл беде", "сидерат и медонос"),
    ("Rosa canina", "Шиповник собачий", "Итмұрын раушаны", "живая изгородь"),
    ("Syringa vulgaris", "Сирень обыкновенная", "Кәдімгі сирень", "декоративное"),
    ("Ribes aureum", "Смородина золотистая", "Сарғылт қарақат", "живая изгородь, цветёт весной"),
    ("Prunus cerasifera", "Слива вишненосная (алыча)", "Қараөрік", "цветёт рано"),
    ("Sambucus nigra", "Бузина чёрная", "Қара бузина", "декоративное"),
    ("Campanula latifolia", "Колокольчик широколистный", "", "декоративное"),
    ("Symphytum caucasicum", "Окопник кавказский", "Кавказ майтамыры", "привлекает шмелей"),
    ("Ambrosia artemisiifolia", "Амброзия полыннолистная", "Жусанжапырақ ойраншөп", "сорняк-аллерген"),
)

# ---------- чтение и проверка CSV ----------

def parse_months(text: str) -> tuple[int, ...]:
    """'3-5,9' → (3, 4, 5, 9). Пусто → ()."""
    out: set[int] = set()
    for part in filter(None, (p.strip() for p in text.split(","))):
        if "-" in part:
            a, b = (int(x) for x in part.split("-"))
            if a > b:
                raise ValueError(f"обратный диапазон месяцев: {part}")
            out.update(range(a, b + 1))
        else:
            out.add(int(part))
    if any(m < 1 or m > 12 for m in out):
        raise ValueError(f"месяц вне 1..12: {text}")
    return tuple(sorted(out))


def split_list(text: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in text.split(";") if x.strip())


def parse_height(text: str) -> tuple[int, int]:
    lo, _, hi = text.partition("-")
    lo_i = int(lo)
    hi_i = int(hi) if hi else lo_i
    if lo_i <= 0 or hi_i < lo_i:
        raise ValueError(f"плохая высота: {text}")
    return lo_i, hi_i


def load_sources(path: Path = SOURCES_CSV) -> dict[str, dict]:
    """Источники: id → {title, url, publisher, accessed, what}."""
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    out: dict[str, dict] = {}
    for r in rows:
        sid = r["id"].strip()
        if sid in out:
            raise ValueError(f"повтор id источника: {sid}")
        out[sid] = {k: r[k].strip() for k in ("title", "url", "publisher", "accessed", "what")}
    return out


def load_species(path: Path = PLANTS_CSV, sources: dict[str, dict] | None = None) -> list[Species]:
    """Читает справочник и проверяет его: типы, месяцы, условия и источник у каждого факта."""
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    species: list[Species] = []
    ids: set[str] = set()
    for r in rows:
        sid = r["id"].strip()
        if sid in ids:
            raise ValueError(f"повтор id вида: {sid}")
        ids.add(sid)
        src = {k: split_list(r.get(f"src_{k}", "")) for k in FACT_FIELDS + OPTIONAL_FIELDS}
        for k in FACT_FIELDS:
            if not src[k]:
                raise ValueError(f"{sid}: нет источника для поля {k}")
        for k in OPTIONAL_FIELDS:
            filled = r[k].strip() and r[k].strip() != "нет"
            if filled and not src[k]:
                raise ValueError(f"{sid}: поле {k} заполнено, но без источника")
        if sources is not None:
            for s in (s for ids_ in src.values() for s in ids_):
                if s not in sources:
                    raise ValueError(f"{sid}: неизвестный источник {s}")
        sp = Species(
            id=sid,
            ru=r["ru"].strip(),
            kk=r["kk"].strip(),
            latin=r["latin"].strip(),
            family=r["family"].strip(),
            type=r["type"].strip(),
            bloom=parse_months(r["bloom"]),
            bloom_region=r["bloom_region"].strip(),
            light=split_list(r["light"]),
            water=r["water"].strip(),
            native=r["native"].strip().lower() == "да",
            ile_alatau=r["ile_alatau"].strip().lower() == "да",
            pollinators=split_list(r["pollinators"]),
            height_cm=parse_height(r["height_cm"].strip()) if r["height_cm"].strip() else None,
            toxic=r["toxic"].strip(),
            notes=r["notes"].strip(),
            src=src,
        )
        if sp.type not in TYPES:
            raise ValueError(f"{sid}: неизвестный тип {sp.type}")
        if not sp.light or any(x not in LIGHTS for x in sp.light):
            raise ValueError(f"{sid}: плохой свет {sp.light}")
        if sp.water not in WATERS:
            raise ValueError(f"{sid}: плохой полив {sp.water}")
        if not sp.pollinators or any(p not in GROUPS for p in sp.pollinators):
            raise ValueError(f"{sid}: плохие опылители {sp.pollinators}")
        if not sp.bloom:
            raise ValueError(f"{sid}: нет месяцев цветения")
        species.append(sp)
    return species


# ---------- покрытие месяцев ----------

@dataclass(frozen=True)
class Cover:
    """Результат подбора: виды, покрытые и непокрытые месяцы."""

    ids: tuple[str, ...]
    covered: tuple[int, ...]
    missing: tuple[int, ...]
    method: str

    @property
    def share(self) -> float:
        return len(self.covered) / (len(self.covered) + len(self.missing)) if (self.covered or self.missing) else 1.0


def month_counts(chosen: Iterable[Species], months: Sequence[int] = MONTHS) -> dict[int, int]:
    """Сколько видов из набора цветёт в каждый месяц."""
    counts = {m: 0 for m in months}
    for sp in chosen:
        for m in sp.bloom:
            if m in counts:
                counts[m] += 1
    return counts


def reachable_target(cands: Sequence[Species], months: Sequence[int], need: int) -> dict[int, int]:
    """Сколько цветущих видов в месяц вообще можно набрать из кандидатов (не больше need)."""
    counts = month_counts(cands, months)
    return {m: min(need, counts[m]) for m in months}


def tie_key(chosen: Sequence[Species], months: Sequence[int]) -> tuple:
    """Ключ сравнения наборов одного размера: меньше — лучше.

    Порядок: больше местных, меньше видов с пометкой о токсичности, больше групп опылителей,
    больший запас цветения, алфавит id.
    """
    native = sum(sp.native for sp in chosen)
    toxic = sum(bool(sp.toxic) for sp in chosen)
    groups = len({g for sp in chosen for g in sp.pollinators})
    slack = sum(sum(1 for m in sp.bloom if m in months) for sp in chosen)
    return (-native, toxic, -groups, -slack, tuple(sorted(sp.id for sp in chosen)))


def greedy_cover(cands: Sequence[Species], months: Sequence[int] = MONTHS, need: int = 1) -> Cover:
    """Жадный подбор: каждый шаг — вид с наибольшим приростом покрытия.

    Прирост — на сколько ближе к цели `need` цветущих видов в каждом месяце. При равном
    приросте — местный, затем добавляющий новые группы опылителей, затем дольше цветущий.
    """
    target = reachable_target(cands, months, need)
    counts = {m: 0 for m in months}
    chosen: list[Species] = []
    left = sorted(cands, key=lambda s: s.id)
    while any(counts[m] < target[m] for m in months):
        groups = {g for sp in chosen for g in sp.pollinators}

        def step_key(sp: Species) -> tuple:
            gain = sum(1 for m in sp.bloom if m in counts and counts[m] < target[m])
            new_groups = len(set(sp.pollinators) - groups)
            length = sum(1 for m in sp.bloom if m in counts)
            return (gain, sp.native, not sp.toxic, new_groups, length)

        best = max(left, key=step_key)  # max берёт первый из равных — порядок по id
        if step_key(best)[0] == 0:
            break
        chosen.append(best)
        left.remove(best)
        for m in best.bloom:
            if m in counts:
                counts[m] += 1
    return _finish(chosen, months, need, "greedy")


def exact_cover(cands: Sequence[Species], months: Sequence[int] = MONTHS, need: int = 1,
                max_size: int = 10) -> Cover:
    """Точный минимум: перебор с возвратом, размер набора растёт с 0 до max_size.

    На каждом уровне ветвимся только по видам, которые цветут в первом недобранном месяце, —
    так любой минимальный набор будет найден. Среди всех минимальных берём лучший по tie_key.
    """
    target = reachable_target(cands, months, need)
    pool = sorted(cands, key=lambda s: s.id)
    by_month = {m: [i for i, sp in enumerate(pool) if m in sp.bloom] for m in months}

    def search(size: int) -> list[frozenset[int]]:
        found: set[frozenset[int]] = set()

        def go(chosen: frozenset[int], counts: dict[int, int]) -> None:
            short = next((m for m in months if counts[m] < target[m]), None)
            if short is None:
                found.add(chosen)
                return
            if len(chosen) == size:
                return
            for i in by_month[short]:
                if i in chosen:
                    continue
                nxt = dict(counts)
                for m in pool[i].bloom:
                    if m in nxt:
                        nxt[m] += 1
                go(chosen | {i}, nxt)

        go(frozenset(), {m: 0 for m in months})
        return list(found)

    for size in range(0, max_size + 1):
        sols = search(size)
        if sols:
            best = min(sols, key=lambda s: tie_key([pool[i] for i in s], months))
            chosen = sorted((pool[i] for i in best), key=lambda sp: (min(sp.bloom), sp.id))
            return _finish(chosen, months, need, "exact")
    raise RuntimeError(f"точный перебор не нашёл набор размера ≤ {max_size}")


def brute_force_size(cands: Sequence[Species], months: Sequence[int] = MONTHS, need: int = 1,
                     max_size: int = 6) -> int | None:
    """Контрольный полный перебор сочетаний: минимальный размер набора (для тестов и замера)."""
    target = reachable_target(cands, months, need)
    for k in range(0, max_size + 1):
        for combo in combinations(cands, k):
            counts = month_counts(combo, months)
            if all(counts[m] >= target[m] for m in months):
                return k
    return None


def _finish(chosen: Sequence[Species], months: Sequence[int], need: int, method: str) -> Cover:
    counts = month_counts(chosen, months)
    covered = tuple(m for m in months if counts[m] >= need)
    missing = tuple(m for m in months if counts[m] < need)
    return Cover(tuple(sp.id for sp in chosen), covered, missing, method)


def best_cover(cands: Sequence[Species], months: Sequence[int] = MONTHS, need: int = 1) -> Cover:
    """Точный ответ, если он находится быстро; иначе жадный."""
    try:
        return exact_cover(cands, months, need)
    except RuntimeError:
        return greedy_cover(cands, months, need)


# ---------- фильтры по условиям и типу площадки ----------

def candidates(species: Sequence[Species], condition: str, max_water: str | None = None,
               no_toxic: bool = False, types: set[str] | None = None,
               native_only: bool = False) -> list[Species]:
    """Виды, которые подходят условиям площадки."""
    light = CONDITIONS[condition]
    out = []
    for sp in species:
        if light not in sp.light:
            continue
        if max_water and WATERS.index(sp.water) > WATERS.index(max_water):
            continue
        if no_toxic and sp.toxic:
            continue
        if types and sp.type not in types:
            continue
        if native_only and not sp.native:
            continue
        out.append(sp)
    return out


# Профили площадок. Ключ — kind из sites.geojson (docs/DATA-CONTRACT.md).
HERBS = {"однолетник", "двулетник", "многолетник", "луковичное"}
PROFILES: dict[str, dict] = {
    "school": {
        "title": "Школа или детский сад: цветник без растений с пометкой о токсичности (RHS, Плантариум)",
        "no_toxic": True,
        "types": HERBS,
    },
    "lawn": {
        "title": "Газон: луговые многолетники и луковичные местной флоры, полив не выше среднего",
        "types": {"многолетник", "двулетник", "луковичное"},
        "native_only": True,
        "max_water": "средний",
    },
    "default": {"title": "Общественная территория: цветник из травянистых и луковичных видов", "types": HERBS},
}
SITE_KIND_PROFILE = {
    "school": "school", "kindergarten": "school",
    "lawn": "lawn",
    "university": "default", "college": "default", "hospital": "default", "clinic": "default",
    "other_public": "default",
}


def recommend(species: Sequence[Species], kind: str, condition: str = "sun",
              months: Sequence[int] = MONTHS, need: int = 1) -> dict:
    """Рекомендация для площадки: набор видов по профилю её типа и условиям света.

    `need` — сколько видов должно цвести в каждый месяц (2 — с запасом на случай, если один
    вид не приживётся). Если профиль требует только местные виды и они не закрывают все месяцы, требование
    снимается — и это видно в ответе (`relaxed`).
    """
    profile_name = SITE_KIND_PROFILE.get(kind, "default")
    p = PROFILES[profile_name]
    args = dict(max_water=p.get("max_water"), no_toxic=p.get("no_toxic", False), types=p.get("types"))
    pool = candidates(species, condition, native_only=p.get("native_only", False), **args)
    cover = best_cover(pool, months, need)
    relaxed = False
    if cover.missing and p.get("native_only"):
        wider = best_cover(candidates(species, condition, **args), months, need)
        if len(wider.covered) > len(cover.covered):
            cover, relaxed = wider, True
    return {"profile": profile_name, "ids": list(cover.ids), "covered": list(cover.covered),
            "missing": list(cover.missing), "method": cover.method, "relaxed": relaxed, "need": need,
            "per_month": per_month(species, cover.ids, months)}


# ---------- сборка plants.json ----------

def per_month(species: Sequence[Species], ids: Iterable[str], months: Sequence[int] = MONTHS) -> dict[str, int]:
    """Сколько видов набора цветёт в каждый месяц (ключи — строки, как в JSON)."""
    chosen = [sp for sp in species if sp.id in set(ids)]
    return {str(m): c for m, c in month_counts(chosen, months).items()}


def species_json(sp: Species) -> dict:
    """Вид в формате контракта плюс дополнительные поля (высота, токсичность, заметки)."""
    return {
        "id": sp.id, "ru": sp.ru, "kk": sp.kk, "latin": sp.latin, "type": sp.type,
        "bloom": list(sp.bloom), "sun": sp.light[0], "water": sp.water, "native": sp.native,
        "pollinators": list(sp.pollinators), "sources": sp.sources,
        # дополнительные поля (не ломают контракт)
        "light": list(sp.light), "family": sp.family, "bloom_region": sp.bloom_region,
        "ile_alatau": sp.ile_alatau, "height_cm": list(sp.height_cm) if sp.height_cm else None,
        "toxic": bool(sp.toxic), "toxic_note": sp.toxic, "notes": sp.notes,
        "sources_by_field": {k: list(v) for k, v in sp.src.items() if v},
    }


def build(species: Sequence[Species], sources: dict[str, dict], months: Sequence[int] = MONTHS) -> dict:
    """Собирает plants.json: виды, наборы по условиям, рекомендации по типам площадок, источники."""
    sets: dict[str, list[str]] = {}
    coverage: dict[str, dict] = {}
    sets_need2: dict[str, list[str]] = {}
    coverage_need2: dict[str, dict] = {}
    for cond in CONDITIONS:
        pool = candidates(species, cond)
        cover = best_cover(pool, months)
        greedy = greedy_cover(pool, months)
        sets[cond] = list(cover.ids)
        coverage[cond] = {
            "candidates": len(pool), "covered": list(cover.covered), "missing": list(cover.missing),
            "share": round(cover.share, 3), "method": cover.method, "greedy_size": len(greedy.ids),
            "greedy": list(greedy.ids), "per_month": per_month(species, cover.ids, months),
        }
        robust = best_cover(pool, months, need=2)
        sets_need2[cond] = list(robust.ids)
        coverage_need2[cond] = {"covered": list(robust.covered), "missing": list(robust.missing),
                                "share": round(robust.share, 3), "method": robust.method,
                                "per_month": per_month(species, robust.ids, months)}
    # Рекомендации для площадок — с запасом: в каждый месяц цветут хотя бы 2 вида.
    site_sets = {kind: {cond: recommend(species, kind, cond, months, need=2) for cond in CONDITIONS}
                 for kind in ("school", "lawn", "default")}
    used = {s for sp in species for s in sp.sources} | {"S07"}
    return {
        "months": list(months),
        "species": [species_json(sp) for sp in species],
        "sets": sets,
        "coverage": coverage,
        "sets_need2": sets_need2,
        "coverage_need2": coverage_need2,
        "site_sets": site_sets,
        "site_profiles": {k: v["title"] for k, v in PROFILES.items()},
        "avoid": [{"latin": la, "ru": ru, "kk": kk, "why_tempting": why, "sources": ["S07"]}
                  for la, ru, kk, why in AVOID],
        "site_kind_profile": SITE_KIND_PROFILE,
        "sources": {sid: {"title": s["title"], "url": s["url"], "accessed": s["accessed"],
                          "publisher": s["publisher"], "what": s["what"]}
                    for sid, s in sources.items() if sid in used},
        # Дата данных, а не время сборки: повторная сборка не даёт диффа.
        "data_as_of": max(s["accessed"] for sid, s in sources.items() if sid in used),
    }


# ---------- замер для docs/evals/plants.md ----------

def evaluate(species: Sequence[Species], months: Sequence[int] = MONTHS, runs: int = 300,
             subset: int = 10, seed: int = 20261130) -> str:
    """Таблицы замера в Markdown: покрытие по условиям и сравнение жадного и точного подбора.

    Второй опыт — на случайных подвыборках по `subset` видов из кандидатов «солнце»: так видно,
    как часто жадный подбор берёт лишние виды. Точный ответ сверяем с полным перебором сочетаний.
    """
    import random

    lines = ["| Условие | need | Кандидатов | Точный: видов | Жадный: видов | Покрыто месяцев | Местных в наборе | Групп опылителей |",
             "|---|---|---|---|---|---|---|---|"]
    by_id = {sp.id: sp for sp in species}
    for cond in CONDITIONS:
        pool = candidates(species, cond)
        for need in (1, 2):
            ex, gr = exact_cover(pool, months, need), greedy_cover(pool, months, need)
            chosen = [by_id[i] for i in ex.ids]
            groups = len({g for sp in chosen for g in sp.pollinators})
            lines.append(f"| {cond} | {need} | {len(pool)} | {len(ex.ids)} | {len(gr.ids)} | "
                         f"{len(ex.covered)}/{len(months)} | {sum(sp.native for sp in chosen)} | {groups} |")
    rng = random.Random(seed)
    sun = sorted(candidates(species, "sun"), key=lambda sp: sp.id)
    worse = same = 0
    brute_ok = True
    g_sizes, e_sizes = [], []
    for _ in range(runs):
        pool = rng.sample(sun, subset)
        ex, gr = exact_cover(pool, months), greedy_cover(pool, months)
        if len(ex.covered) != len(gr.covered):
            raise AssertionError("жадный и точный покрыли разное число месяцев")
        if brute_force_size(pool, months, max_size=6) != len(ex.ids):
            brute_ok = False
        g_sizes.append(len(gr.ids)); e_sizes.append(len(ex.ids))
        worse += len(gr.ids) > len(ex.ids)
        same += len(gr.ids) == len(ex.ids)
    lines += ["", f"Случайные подвыборки: {runs} раз по {subset} видов из {len(sun)} кандидатов «солнце», seed {seed}.", "",
              "| Показатель | Значение |", "|---|---|",
              f"| Жадный взял столько же видов, сколько точный | {same} из {runs} |",
              f"| Жадный взял больше видов | {worse} из {runs} |",
              f"| Средний размер набора: точный / жадный | {sum(e_sizes) / runs:.2f} / {sum(g_sizes) / runs:.2f} |",
              f"| Точный совпал с полным перебором сочетаний | {'во всех ' + str(runs) if brute_ok else 'НЕ во всех'} |"]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT_JSON)
    ap.add_argument("--eval", action="store_true", help="напечатать таблицы замера в Markdown и выйти")
    a = ap.parse_args(argv)
    sources = load_sources()
    species = load_species(sources=sources)
    if a.eval:
        print(evaluate(species))
        return
    data = build(species, sources)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(species)} видов, местных {sum(s.native for s in species)} → {a.out}")
    for cond, c in data["coverage"].items():
        print(f"  {cond:8s} кандидатов {c['candidates']:2d}, набор {len(data['sets'][cond])} "
              f"(жадный {c['greedy_size']}), покрыто {c['share']:.0%}, нет: {c['missing']}")


if __name__ == "__main__":
    main()
