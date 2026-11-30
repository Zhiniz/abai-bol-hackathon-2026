"""Справочник растений для опылителей и подбор набора видов, который цветёт с марта по октябрь.

Вход:   data/plants.csv (виды), data/plants_sources.csv (источники),
        data/snapshot/inat_flowering.json (наблюдения цветения в Алматы, scripts/plants_inat.py).
Выход:  web/public/data/plants.json — формат в docs/DATA-CONTRACT.md, раздел plants.json.

Сроки цветения. В CSV сроки взяты из справочников (в основном Сент-Луис и Великобритания) и
из датированных фото Плантариума из Алматинской обл. Для подбора считаем только месяцы,
подтверждённые для Алматы (`apply_phenology`):
- iNaturalist: ≥ 2 наблюдений research grade с аннотацией «цветёт» в рамке Алматы и предгорий;
- или региональный источник (фото Плантариума из Алматинской обл., колонка bloom_local);
- или месяц из срока по справочнику, который лежит между двумя подтверждёнными месяцами
  того же вида (цветение идёт подряд, пропуск — это пробел в наблюдениях, а не в цветении).
Остальные месяцы из справочников — «не подтверждены для Алматы»: их показываем, но в покрытие
не берём.

Задача подбора — покрытие множества. Месяцы 3–10 — элементы, вид — подмножество месяцев,
в которые он цветёт. Ищем наименьший набор видов, у которого в каждый месяц цветёт хотя бы
один вид (или `need` видов). Решаем двумя способами и сравниваем:
- жадно: на каждом шаге берём вид, который закрывает больше всего непокрытых месяцев;
- точно: перебор с возвратом по первому непокрытому месяцу с растущим размером набора.
Набор «по умолчанию» для карточки (`diverse_cover`) — ≥ 2 видов в месяц и как можно больше
групп опылителей по месяцам при бюджете 5–7 видов.

Запуск:  python -m pipeline.plants [--out web/public/data/plants.json] [--eval]
"""
from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass, field, replace
from itertools import combinations
from pathlib import Path
from typing import Callable, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[1]
PLANTS_CSV = ROOT / "data" / "plants.csv"
SOURCES_CSV = ROOT / "data" / "plants_sources.csv"
INAT_JSON = ROOT / "data" / "snapshot" / "inat_flowering.json"
OUT_JSON = ROOT / "web" / "public" / "data" / "plants.json"

MONTHS: tuple[int, ...] = (3, 4, 5, 6, 7, 8, 9, 10)

TYPES = {"однолетник", "двулетник", "многолетник", "луковичное", "кустарник", "дерево"}
LIGHTS = ("солнце", "полутень", "тень")
WATERS = ("низкий", "средний", "высокий")
GROUPS = ("шмели", "медоносная пчела", "одиночные пчёлы", "журчалки", "бабочки")
# Условия площадки из контракта → значение поля light у вида.
CONDITIONS = {"sun": "солнце", "partial": "полутень", "shade": "тень"}
CONDITION_RU = {"sun": "солнца", "partial": "полутени", "shade": "тени"}
# Обязательные факты: у каждого должен быть источник (колонка src_<поле>).
FACT_FIELDS = ("ru", "bloom", "light", "water", "native", "pollinators")
# Необязательные факты: могут быть пустыми, но если заполнены — нужен источник.
OPTIONAL_FIELDS = ("kk", "bloom_local", "height_cm", "ile_alatau", "toxic", "caution", "notes")

# Правило фенологии (docs/sources/plants.md, раздел «Сроки цветения для Алматы»).
INAT_REGION = "almaty"   # рамка 43.0–43.5° с. ш., 76.5–77.5° в. д.
INAT_MIN = 2             # столько наблюдений цветения в месяц нужно для подтверждения
INAT_SOURCE = "S13"      # id источника iNaturalist в plants_sources.csv
FILL_BETWEEN = True      # месяц справочника между двумя подтверждёнными считаем подтверждённым

# Набор по умолчанию для карточки.
DIVERSE_NEED = 2
DIVERSE_MIN, DIVERSE_MAX = 5, 7


@dataclass(frozen=True)
class Species:
    """Одна строка справочника. Списки уже разобраны из CSV."""

    id: str
    ru: str
    kk: str
    latin: str
    family: str
    type: str
    bloom: tuple[int, ...]          # сроки по источникам (справочники + фото из региона)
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
    bloom_local: tuple[int, ...] = ()   # месяцы из регионального источника
    caution: str = ""                   # слабая токсичность или дерматит (не исключает из школ)
    # Заполняет apply_phenology. None — фенология не применялась, покрытие по `bloom`.
    almaty: tuple[int, ...] | None = None
    status: tuple[tuple[int, str], ...] = ()      # месяц → inat / local / between / unconfirmed
    inat: tuple[tuple[int, int], ...] = ()        # месяц → число наблюдений цветения

    @property
    def cover(self) -> tuple[int, ...]:
        """Месяцы, которые идут в покрытие: подтверждённые для Алматы (или по источникам)."""
        return self.almaty if self.almaty is not None else self.bloom

    @property
    def ref(self) -> tuple[int, ...]:
        """Подтверждённые для Алматы месяцы плюс сроки по справочникам (для наборов площадок)."""
        return tuple(sorted(set(self.cover) | set(self.bloom)))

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
# из 71 вида — в заключении книги (с. 145–146). Названия, статус и тексты — по книге; страницы —
# в `pages`. Статус агрессивности (с. 6, табл. 1): 1 — виды-трансформеры, 2 — активно
# расселяются в природных сообществах, 3 — расселяются на нарушенных землях, 4 — потенциально
# инвазивные.
STATUS_TEXT = {
    1: "вид-трансформер: образует сплошные заросли и вытесняет местную флору",
    2: "активно расселяется и дичает в нарушенных и природных сообществах",
    3: "расселяется и дичает на нарушенных землях, может проникнуть в природные сообщества",
    4: "потенциально инвазивный: возобновляется в местах заноса, в соседних регионах уже инвазивен",
}
AVOID: tuple[dict, ...] = (
    {"latin": "Acer negundo", "ru": "Клён американский (клён ясенелистный)", "kk": "Американдық үйеңкі", "status": 1,
     "harm": "в горах селится в местах обитания "
             "яблони Сиверса; аллерген",
     "why_tempting": "широко сажают в озеленении городов", "pages": "6, 11, 145"},
    {"latin": "Robinia pseudoacacia", "ru": "Робиния лжеакация", "kk": "Ақ робиния", "status": 2, "harm": "",
     "why_tempting": "медонос, декоративна и быстро растёт", "pages": "6, 68, 145"},
    {"latin": "Tilia cordata", "ru": "Липа сердцевидная (липа мелколистная)", "kk": "Өзекті жөкеағашы", "status": 4,
     "harm": "в области пока отмечена в трёх точках",
     "why_tempting": "медонос", "pages": "6, 79, 145"},
    {"latin": "Amorpha fruticosa", "ru": "Аморфа кустарниковая", "kk": "Бұталы аморфа", "status": 1,
     "harm": "связывает азот и меняет почву; в Америке и Европе — опасный инвазивный вид",
     "why_tempting": "медонос", "pages": "6, 18, 145"},
    {"latin": "Caragana arborescens", "ru": "Карагана древовидная (жёлтая акация)", "kk": "Ағаштүсті қараған", "status": 3,
     "harm": "может образовывать густые заросли, которые мешают возобновлению местных деревьев и трав",
     "why_tempting": "ценный медонос, живая изгородь", "pages": "6, 22, 145"},
    {"latin": "Asclepias syriaca", "ru": "Ваточник сирийский", "kk": "Сириялық ваточник", "status": 4,
     "harm": "разрастается корнями, семена с летучками ветер уносит далеко; в Европе запрещён к ввозу",
     "why_tempting": "медонос", "pages": "6, 97, 146"},
    {"latin": "Impatiens glandulifera", "ru": "Недотрога железконосная", "kk": "", "status": 4,
     "harm": "на берегах рек ускоряет размыв: к зиме растение отмирает и оставляет берег голым",
     "why_tempting": "декоративное, завезено как садовое растение", "pages": "6, 115, 116, 146"},
    {"latin": "Oenothera biennis", "ru": "Энотера двулетняя", "kk": "Екіжылдық есекшөп", "status": 3,
     "harm": "одно растение даёт 8–28 тыс. семян; в России — один из самых агрессивных инвазионных видов",
     "why_tempting": "декоративное, разводили в садах", "pages": "6, 124, 125, 146"},
    {"latin": "Leucanthemum vulgare", "ru": "Нивяник обыкновенный", "kk": "Кәдімгі нивяник", "status": 3,
     "harm": "засоряет луга и посевы; размножается семенами и кусками корней, отрастает после скашивания",
     "why_tempting": "декоративное, часто сажают в садах и парках", "pages": "6, 122, 123, 146"},
    {"latin": "Saponaria officinalis", "ru": "Мыльнянка лекарственная", "kk": "Дәрілік сабыншөп", "status": 3,
     "harm": "внедряется в сообщества на пустырях и полях; ядовита, скот её не ест",
     "why_tempting": "декоративное и медоносное", "pages": "6, 132, 146"},
    {"latin": "Trifolium incarnatum", "ru": "Клевер мясо-красный", "kk": "Қызыл беде", "status": 4, "harm": "",
     "why_tempting": "пастбищное растение и сидерат", "pages": "6, 138, 146"},
    {"latin": "Rosa canina", "ru": "Шиповник собачий", "kk": "Итмұрын раушаны", "status": 4, "harm": "",
     "why_tempting": "декоративное, медонос", "pages": "6, 70, 145"},
    {"latin": "Syringa vulgaris", "ru": "Сирень обыкновенная", "kk": "Кәдімгі сирень", "status": 3,
     "harm": "активно разрастается порослью, занятую площадь приходится постоянно ограничивать",
     "why_tempting": "декоративный кустарник для живых изгородей", "pages": "6, 76, 145"},
    {"latin": "Ribes aureum", "ru": "Смородина золотистая", "kk": "Сарғылт қарақат", "status": 4,
     "harm": "ягоды разносят животные, может бесконтрольно распространяться",
     "why_tempting": "декоративное, съедобные ягоды", "pages": "6, 60, 145"},
    {"latin": "Prunus cerasifera", "ru": "Слива вишненосная (алыча)", "kk": "Қараөрік", "status": 3,
     "harm": "косточки разносят птицы и звери",
     "why_tempting": "медонос и плодовое дерево", "pages": "6, 47, 145"},
    {"latin": "Sambucus nigra", "ru": "Бузина чёрная", "kk": "Қара бузина", "status": 3,
     "harm": "ягоды разносят птицы — вероятно бесконтрольное распространение; листья ядовиты",
     "why_tempting": "лекарственное: используют цветки и плоды", "pages": "6, 72, 145"},
    {"latin": "Campanula latifolia", "ru": "Колокольчик широколистный", "kk": "", "status": 4,
     "harm": "плотные корни не дают расти другим травам",
     "why_tempting": "декоративное", "pages": "6, 101, 146"},
    {"latin": "Symphytum caucasicum", "ru": "Окопник кавказский", "kk": "Кавказ майтамыры", "status": 4,
     "harm": "инвазивен в Средней России (внесён в её Чёрную книгу флоры)",
     "why_tempting": "декоративное и медоносное", "pages": "6, 136, 146"},
    {"latin": "Ambrosia artemisiifolia", "ru": "Амброзия полыннолистная", "kk": "Жусанжапырақ ойраншөп", "status": 2,
     "harm": "карантинный сорняк: иссушает почву, вытесняет местные виды, пыльца вызывает аллергию",
     "why_tempting": "", "pages": "6, 93, 146"},
)


def why_not(a: dict) -> str:
    """«Почему нет» для карточки: статус по «Чёрной книге» и чем вредит."""
    text = (f"чужеродный инвазивный вид, внесён в «Чёрную книгу Алматинской обл.» (2023), "
            f"статус {a['status']} — {STATUS_TEXT[a['status']]}")
    return text + (f"; {a['harm']}" if a["harm"] else "")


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
            val = r.get(k, "").strip()
            if val and val != "нет" and not src[k]:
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
            bloom_local=parse_months(r.get("bloom_local", "")),
            caution=r.get("caution", "").strip(),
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
        if not set(sp.bloom_local) <= set(sp.bloom):
            raise ValueError(f"{sid}: месяцы bloom_local должны входить в bloom")
        species.append(sp)
    return species


# ---------- сроки цветения для Алматы ----------

def load_inat(path: Path = INAT_JSON, region: str = INAT_REGION) -> dict[str, dict[int, int]]:
    """Снимок iNaturalist: латинское имя → {месяц: число наблюдений цветения} в регионе."""
    data = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, dict[int, int]] = {}
    for latin, rec in data["species"].items():
        hist = (rec.get("flowering") or {}).get(region) or {}
        out[latin] = {int(m): int(c) for m, c in hist.items() if int(c) > 0}
    return out


def phenology(bloom: Iterable[int], local: Iterable[int], inat: dict[int, int],
              min_obs: int = INAT_MIN, fill_between: bool = FILL_BETWEEN) -> dict[int, str]:
    """Статус каждого месяца: inat, local, between (между подтверждёнными) или unconfirmed.

    В ответ попадают месяцы из источников и месяцы, подтверждённые iNaturalist сверх них.
    """
    bloom, local = set(bloom), set(local)
    by_inat = {m for m, c in inat.items() if c >= min_obs}
    confirmed = by_inat | local
    out: dict[int, str] = {}
    for m in sorted(bloom | confirmed):
        if m in by_inat:
            out[m] = "inat"
        elif m in local:
            out[m] = "local"
        elif fill_between and any(a < m for a in confirmed) and any(b > m for b in confirmed):
            out[m] = "between"
        else:
            out[m] = "unconfirmed"
    return out


def apply_phenology(species: Sequence[Species], inat: dict[str, dict[int, int]],
                    min_obs: int = INAT_MIN, fill_between: bool = FILL_BETWEEN) -> list[Species]:
    """Проставляет месяцы, подтверждённые для Алматы; покрытие дальше считается по ним."""
    out = []
    for sp in species:
        counts = inat.get(sp.latin, {})
        st = phenology(sp.bloom, sp.bloom_local, counts, min_obs, fill_between)
        almaty = tuple(m for m, s in st.items() if s != "unconfirmed")
        src = dict(sp.src)
        src["bloom_almaty"] = tuple(([INAT_SOURCE] if "inat" in st.values() else []) +
                                    (list(sp.src.get("bloom_local", ())) if "local" in st.values() else []))
        out.append(replace(sp, almaty=almaty, status=tuple(st.items()), inat=tuple(sorted(counts.items())), src=src))
    return out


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


def month_counts(chosen: Iterable[Species], months: Sequence[int] = MONTHS, attr: str = "cover") -> dict[int, int]:
    """Сколько видов из набора цветёт в каждый месяц.

    attr = "cover" — по подтверждённым для Алматы месяцам, "ref" — плюс сроки по справочникам.
    """
    counts = {m: 0 for m in months}
    for sp in chosen:
        for m in getattr(sp, attr):
            if m in counts:
                counts[m] += 1
    return counts


def month_groups(chosen: Iterable[Species], months: Sequence[int] = MONTHS) -> int:
    """Сумма по месяцам: сколько групп опылителей находят цветущий вид набора (макс. 5 × месяцев)."""
    chosen = list(chosen)
    return sum(len({g for sp in chosen if m in sp.cover for g in sp.pollinators}) for m in months)


def reachable_target(cands: Sequence[Species], months: Sequence[int], need: int,
                     attr: str = "cover") -> dict[int, int]:
    """Сколько цветущих видов в месяц вообще можно набрать из кандидатов (не больше need)."""
    counts = month_counts(cands, months, attr)
    return {m: min(need, counts[m]) for m in months}


KeyFn = Callable[[Sequence[Species], Sequence[int]], tuple]


def tie_key(chosen: Sequence[Species], months: Sequence[int]) -> tuple:
    """Ключ сравнения наборов одного размера: меньше — лучше.

    Порядок: больше местных, меньше видов с пометкой о токсичности, затем со слабой токсичностью,
    больше групп опылителей, больший запас цветения, алфавит id.
    """
    native = sum(sp.native for sp in chosen)
    toxic = sum(bool(sp.toxic) for sp in chosen)
    caution = sum(bool(sp.caution) for sp in chosen)
    groups = len({g for sp in chosen for g in sp.pollinators})
    slack = sum(sum(1 for m in sp.cover if m in months) for sp in chosen)
    return (-native, toxic, caution, -groups, -slack, tuple(sorted(sp.id for sp in chosen)))


def diverse_key(chosen: Sequence[Species], months: Sequence[int], prefer_dry: bool = False) -> tuple:
    """Ключ для набора по умолчанию: больше групп опылителей по месяцам, затем как tie_key.

    prefer_dry — для газонов: при равном разнообразии меньше полива.
    """
    groups = len({g for sp in chosen for g in sp.pollinators})
    dry = sum(WATERS.index(sp.water) for sp in chosen) if prefer_dry else 0
    return (-groups, -month_groups(chosen, months), dry) + tie_key(chosen, months)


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

        def step_key(sp: Species, groups: set[str] = groups) -> tuple:
            gain = sum(1 for m in sp.cover if m in counts and counts[m] < target[m])
            new_groups = len(set(sp.pollinators) - groups)
            length = sum(1 for m in sp.cover if m in counts)
            return (gain, sp.native, not sp.toxic, not sp.caution, new_groups, length)

        best = max(left, key=step_key)  # max берёт первый из равных — порядок по id
        if step_key(best)[0] == 0:
            break
        chosen.append(best)
        left.remove(best)
        for m in best.cover:
            if m in counts:
                counts[m] += 1
    return _finish(chosen, months, need, "greedy")


def exact_cover(cands: Sequence[Species], months: Sequence[int] = MONTHS, need: int = 1,
                max_size: int = 10, key: KeyFn = tie_key, attr: str = "cover",
                base: Sequence[Species] = ()) -> Cover:
    """Точный минимум: перебор с возвратом, размер набора растёт с 0 до max_size.

    На каждом уровне ветвимся только по видам, которые цветут в первом недобранном месяце, —
    так любой минимальный набор будет найден. Среди всех минимальных берём лучший по `key`.
    `base` — виды, которые уже в наборе: ищем наименьшее дополнение к ним (ответ — base + дополнение).
    `attr` — по каким месяцам считать: "cover" (подтверждённые) или "ref" (плюс справочные).
    """
    base = list(base)
    base_ids = {sp.id for sp in base}
    target = reachable_target(list(cands) + base, months, need, attr)
    pool = sorted((sp for sp in cands if sp.id not in base_ids), key=lambda s: s.id)
    by_month = {m: [i for i, sp in enumerate(pool) if m in getattr(sp, attr)] for m in months}
    start = month_counts(base, months, attr)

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
                for m in getattr(pool[i], attr):
                    if m in nxt:
                        nxt[m] += 1
                go(chosen | {i}, nxt)

        go(frozenset(), dict(start))
        return list(found)

    for size in range(0, max_size + 1):
        sols = search(size)
        if sols:
            best = min(sols, key=lambda s: key(base + [pool[i] for i in s], months))
            chosen = sorted(base + [pool[i] for i in best],
                            key=lambda sp: (min(getattr(sp, attr), default=13), sp.id))
            return _finish(chosen, months, need, "exact", attr)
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


def _finish(chosen: Sequence[Species], months: Sequence[int], need: int, method: str,
            attr: str = "cover") -> Cover:
    counts = month_counts(chosen, months, attr)
    covered = tuple(m for m in months if counts[m] >= need)
    missing = tuple(m for m in months if counts[m] < need)
    return Cover(tuple(sp.id for sp in chosen), covered, missing, method)


def best_cover(cands: Sequence[Species], months: Sequence[int] = MONTHS, need: int = 1,
               key: KeyFn = tie_key) -> Cover:
    """Точный ответ, если он находится быстро; иначе жадный."""
    try:
        return exact_cover(cands, months, need, key=key)
    except RuntimeError:
        return greedy_cover(cands, months, need)


@dataclass(frozen=True)
class DiverseSet:
    """Набор по умолчанию: покрытие с запасом и разнообразие групп опылителей."""

    cover: Cover
    groups: int            # различных групп опылителей в наборе
    month_groups: int      # сумма по месяцам числа групп, у которых есть цветущий вид
    month_groups_max: int  # то же для всех кандидатов вместе — верхняя граница
    core_size: int         # размер точного минимального набора с запасом


def diverse_cover(cands: Sequence[Species], months: Sequence[int] = MONTHS, need: int = DIVERSE_NEED,
                  min_size: int = DIVERSE_MIN, max_size: int = DIVERSE_MAX,
                  prefer_dry: bool = False) -> DiverseSet:
    """Набор по умолчанию: ≥ need видов в месяц и как можно больше групп опылителей по месяцам.

    1) Точный минимальный набор с запасом `need`; среди минимальных — лучший по diverse_key.
    2) Пока видов меньше min_size или разнообразие ниже верхней границы (все кандидаты вместе),
       а видов меньше max_size, — добавляем вид с наибольшим приростом разнообразия, затем
       укрепляющий самые слабые месяцы, затем местный, нетоксичный, засухоустойчивый (газон).
    Если разнообразие достигло верхней границы, лучше по этому показателю набора нет.
    """
    useful = sorted((sp for sp in cands if any(m in sp.cover for m in months)), key=lambda s: s.id)
    core = best_cover(useful, months, need, key=lambda ch, ms: diverse_key(ch, ms, prefer_dry))
    by_id = {sp.id: sp for sp in useful}
    chosen = [by_id[i] for i in core.ids]
    upper = month_groups(useful, months)
    left = [sp for sp in useful if sp.id not in core.ids]
    while left and len(chosen) < max_size:
        score = month_groups(chosen, months)
        if len(chosen) >= min_size and score >= upper:
            break
        counts = month_counts(chosen, months)

        def gain(sp: Species, score: int = score, counts: dict[int, int] = counts) -> tuple:
            d = month_groups(chosen + [sp], months) - score
            weak = sum(1 for m in sp.cover if m in counts and counts[m] <= need)
            water = -WATERS.index(sp.water) if prefer_dry else 0
            return (d, weak, sp.native, not sp.toxic, not sp.caution, water)

        best = max(left, key=gain)
        if len(chosen) >= min_size and gain(best)[0] == 0:
            break
        chosen.append(best)
        left.remove(best)
    chosen.sort(key=lambda sp: (min((m for m in sp.cover if m in months), default=13), sp.id))
    method = core.method + ("+greedy" if len(chosen) > len(core.ids) else "")
    return DiverseSet(_finish(chosen, months, need, method), len({g for sp in chosen for g in sp.pollinators}),
                      month_groups(chosen, months), upper, len(core.ids))


def covered_months(chosen: Sequence[Species], months: Sequence[int], need: int, attr: str = "cover") -> tuple[int, ...]:
    counts = month_counts(chosen, months, attr)
    return tuple(m for m in months if counts[m] >= need)


@dataclass(frozen=True)
class SiteSet:
    """Набор для площадки: подтверждённое покрытие и покрытие со справочными сроками."""

    diverse: DiverseSet    # подтверждённая часть (как набор по умолчанию)
    ids: tuple[str, ...]
    confirmed: Cover       # покрытие по подтверждённым для Алматы месяцам
    reference: Cover       # покрытие по объединению «подтверждено ∪ справочники»
    month_groups: int      # разнообразие по подтверждённым месяцам
    method: str


def site_cover(cands: Sequence[Species], months: Sequence[int] = MONTHS, need: int = DIVERSE_NEED,
               min_size: int = DIVERSE_MIN, max_size: int = DIVERSE_MAX, prefer_dry: bool = False,
               reference: bool = True) -> SiteSet:
    """Набор для карточки площадки: закрыть все месяцы, подтверждённые важнее справочных.

    1) Ядро. Если reference — точный минимальный набор, при котором каждый месяц закрывают
       ≥ need видов по объединению «подтверждено для Алматы ∪ сроки по справочникам»; среди
       минимальных — больше месяцев, закрытых подтверждёнными видами, затем diverse_key.
       Без reference (тень) — точный минимум только по подтверждённым месяцам.
    2) Добор до min_size и дальше до max_size, пока растёт число подтверждённых месяцев или
       разнообразие: прирост подтверждённых месяцев, разнообразия, укрепление слабых месяцев,
       местный, нетоксичный, засухоустойчивый (газон).
    3) Замены одного вида на другой при том же размере, пока улучшается (месяцы со справочными,
       подтверждённые месяцы, разнообразие, сухость для газона, местные, без токсичности).
    """
    attr = "ref" if reference else "cover"
    by_id = {sp.id: sp for sp in cands}
    useful = sorted((sp for sp in cands if any(m in sp.cover for m in months)), key=lambda s: s.id)
    upper = month_groups(useful, months)

    def key(ch: Sequence[Species], ms: Sequence[int]) -> tuple:
        return (-len(covered_months(ch, ms, need)),) + diverse_key(ch, ms, prefer_dry)

    if reference:
        ref_pool = [sp for sp in cands if any(m in sp.ref for m in months)]
        try:
            core = exact_cover(ref_pool, months, need, key=key, attr="ref")
        except RuntimeError:
            core = greedy_cover(useful, months, need)
    else:
        core = best_cover(useful, months, need, key=lambda ch, ms: diverse_key(ch, ms, prefer_dry))
    chosen = [by_id[i] for i in core.ids]
    method = core.method + ("(ref)" if reference else "")
    left = sorted((sp for sp in cands if sp.id not in {c.id for c in chosen}
                   and any(m in getattr(sp, attr) for m in months)), key=lambda s: s.id)
    while left and len(chosen) < max_size:
        conf = len(covered_months(chosen, months, need))
        score = month_groups(chosen, months)
        counts = month_counts(chosen, months, attr)

        def gain(sp: Species, conf: int = conf, score: int = score, counts: dict[int, int] = counts) -> tuple:
            return (len(covered_months(chosen + [sp], months, need)) - conf,
                    month_groups(chosen + [sp], months) - score,
                    sum(1 for m in getattr(sp, attr) if m in counts and counts[m] <= need),
                    sp.native, not sp.toxic, not sp.caution,
                    -WATERS.index(sp.water) if prefer_dry else 0)

        best = max(left, key=gain)
        g = gain(best)
        # после min_size добавляем только то, что прибавляет подтверждённые месяцы или разнообразие
        if len(chosen) >= min_size and (g[0] <= 0 and (g[1] <= 0 or score >= upper)):
            break
        chosen.append(best)
        left.remove(best)
        method += "" if method.endswith("+greedy") else "+greedy"

    # Улучшение заменой одного вида на другой при том же размере: сначала месяцы со справочными
    # сроками, потом подтверждённые месяцы, разнообразие, сухость (газон), местные, без токсичности,
    # и в конце — меньше полива для всех профилей.
    def score_of(ch: Sequence[Species]) -> tuple:
        return (len(covered_months(ch, months, need, attr)), len(covered_months(ch, months, need)),
                month_groups(ch, months), -sum(WATERS.index(sp.water) for sp in ch) if prefer_dry else 0,
                sum(sp.native for sp in ch), -sum(bool(sp.toxic) for sp in ch), -sum(bool(sp.caution) for sp in ch),
                -sum(WATERS.index(sp.water) for sp in ch))

    pool_all = sorted((sp for sp in cands if any(m in getattr(sp, attr) for m in months)), key=lambda s: s.id)
    improved = True
    while improved:
        improved = False
        best_score = score_of(chosen)
        for i in range(len(chosen)):
            for sp in pool_all:
                if sp in chosen:
                    continue
                trial = chosen[:i] + [sp] + chosen[i + 1:]
                if score_of(trial) > best_score:
                    chosen, best_score, improved = trial, score_of(trial), True
                    method += "" if method.endswith("+swap") else "+swap"
    chosen.sort(key=lambda sp: (min((m for m in getattr(sp, attr) if m in months), default=13), sp.id))
    ds = DiverseSet(_finish(chosen, months, need, method), len({g for sp in chosen for g in sp.pollinators}),
                    month_groups(chosen, months), upper, len(core.ids))
    ids = tuple(sp.id for sp in chosen)
    return SiteSet(ds, ids, _finish(chosen, months, need, method), _finish(chosen, months, need, method, attr),
                   month_groups(chosen, months), method)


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
        "title": "Школа или детский сад: цветник без ядовитых растений (RHS, Плантариум, алкалоиды мать-и-мачехи)",
        "no_toxic": True,
        "types": HERBS,
    },
    "lawn": {
        "title": "Газон: луговые многолетники и луковичные местной флоры, полив не выше среднего, "
                 "засухоустойчивые в приоритете",
        "types": {"многолетник", "двулетник", "луковичное"},
        "native_only": True,
        "max_water": "средний",
        "prefer_dry": True,
    },
    "default": {"title": "Общественная территория: цветник из травянистых и луковичных видов", "types": HERBS},
}
SITE_KIND_PROFILE = {
    "school": "school", "kindergarten": "school",
    "lawn": "lawn",
    "university": "default", "college": "default", "hospital": "default", "clinic": "default",
    "other_public": "default",
}


def water_need(species: Sequence[Species], ids: Iterable[str]) -> str | None:
    """Полив набора — по самому требовательному виду."""
    ws = [sp.water for sp in species if sp.id in set(ids)]
    return max(ws, key=WATERS.index) if ws else None


MONTH_SHORT = ["", "янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
MONTH_FROM = ["", "января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября",
              "октября", "ноября", "декабря"]
MONTH_TO = ["", "январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь",
            "октябрь", "ноябрь", "декабрь"]

# Для тени справочными сроками провалы не закрываем: там всего 3 вида, и ни один не подтверждён
# в Алматы — честнее показать note.
REFERENCE_CONDITIONS = ("sun", "partial")


def claim(reference: Sequence[int], confirmed: Sequence[int], months: Sequence[int] = MONTHS) -> str:
    """Честная фраза для карточки и питча."""
    if not reference:
        return ""
    ref = sorted(reference)
    if ref == list(range(ref[0], ref[-1] + 1)):
        span = f"с {MONTH_FROM[ref[0]]} по {MONTH_TO[ref[-1]]}"
    else:
        span = "в месяцы " + ", ".join(MONTH_SHORT[m] for m in reference)
    return (f"Набор цветёт {span} по справочникам; {len(confirmed)} из {len(months)} месяцев "
            f"подтверждены наблюдениями в Алматы.")


def confirm_note(reference: Sequence[int], confirmed: Sequence[int]) -> str:
    """Какие месяцы закрыты только справочными сроками."""
    only_ref = [m for m in reference if m not in confirmed]
    if not only_ref:
        return ""
    return ("Месяцы " + ", ".join(MONTH_SHORT[m] for m in only_ref) +
            " закрыты по справочным срокам (Сент-Луис, Великобритания): цветение в Алматы не подтверждено.")


def gap_note(condition: str, missing: Sequence[int], need: int, reference: bool = False) -> str:
    if not missing:
        return ""
    ms = ", ".join(MONTH_SHORT[m] for m in missing)
    if reference:
        text = (f"Для {CONDITION_RU[condition]} мало видов: в месяцы {ms} даже по справочным срокам "
                f"цветёт меньше {need} видов набора.")
    else:
        text = (f"Для {CONDITION_RU[condition]} мало видов с подтверждённым цветением в Алматы: "
                f"в месяцы {ms} цветёт меньше {need} видов набора.")
    if condition == "shade":
        text += " Если можно, выберите участок посветлее — в полутени видов больше."
    return text


def recommend(species: Sequence[Species], kind: str, condition: str = "sun",
              months: Sequence[int] = MONTHS, need: int = DIVERSE_NEED) -> dict:
    """Рекомендация для площадки: набор по умолчанию (diverse_cover) и минимальный набор.

    Если профиль требует только местные виды и они не закрывают все месяцы, требование
    снимается — и это видно в ответе (`relaxed`).
    """
    profile_name = SITE_KIND_PROFILE.get(kind, "default")
    p = PROFILES[profile_name]
    args = dict(max_water=p.get("max_water"), no_toxic=p.get("no_toxic", False), types=p.get("types"))
    dry = p.get("prefer_dry", False)
    ref = condition in REFERENCE_CONDITIONS
    pool = candidates(species, condition, native_only=p.get("native_only", False), **args)
    ss = site_cover(pool, months, need, prefer_dry=dry, reference=ref)
    relaxed = False
    if ss.reference.missing and p.get("native_only"):
        wider_pool = candidates(species, condition, **args)
        wider = site_cover(wider_pool, months, need, prefer_dry=dry, reference=ref)
        if len(wider.reference.covered) > len(ss.reference.covered):
            ss, pool, relaxed = wider, wider_pool, True
    minimum = best_cover(pool, months, 1)
    by_id = {sp.id: sp for sp in species}
    chosen = [by_id[i] for i in ss.ids]
    conf, refc = ss.confirmed, ss.reference
    note = " ".join(filter(None, [gap_note(condition, refc.missing, need, ref), confirm_note(refc.covered, conf.covered)]))
    return {"profile": profile_name, "ids": list(ss.ids), "covered": list(refc.covered),
            "missing": list(refc.missing), "covered_confirmed": len(conf.covered),
            "covered_reference": len(refc.covered), "covered_confirmed_months": list(conf.covered),
            "reference_used": ref,
            "method": ss.method, "relaxed": relaxed, "need": need,
            "per_month": {str(m): c for m, c in month_counts(chosen, months, "ref" if ref else "cover").items()},
            "per_month_confirmed": per_month(species, ss.ids, months),
            "groups": len({g for sp in chosen for g in sp.pollinators}), "month_groups": ss.month_groups,
            "month_groups_max": ss.diverse.month_groups_max,
            "water_need": water_need(species, ss.ids),
            "caution_ids": [i for i in ss.ids if by_id[i].caution],
            "claim": claim(refc.covered, conf.covered, months),
            "note": note,
            "minimum": {"ids": list(minimum.ids), "covered": list(minimum.covered),
                        "missing": list(minimum.missing), "need": 1}}


# ---------- сборка plants.json ----------

def per_month(species: Sequence[Species], ids: Iterable[str], months: Sequence[int] = MONTHS) -> dict[str, int]:
    """Сколько видов набора цветёт в каждый месяц (ключи — строки, как в JSON)."""
    chosen = [sp for sp in species if sp.id in set(ids)]
    return {str(m): c for m, c in month_counts(chosen, months).items()}


def species_json(sp: Species) -> dict:
    """Вид в формате контракта плюс дополнительные поля."""
    status = dict(sp.status)
    return {
        "id": sp.id, "ru": sp.ru, "kk": sp.kk, "latin": sp.latin, "type": sp.type,
        "bloom": list(sp.cover), "sun": sp.light[0], "water": sp.water, "native": sp.native,
        "pollinators": list(sp.pollinators), "sources": sp.sources,
        # дополнительные поля (не ломают контракт)
        "bloom_sources": list(sp.bloom),
        "bloom_unconfirmed": [m for m in sp.bloom if m not in sp.cover],
        "bloom_status": {str(m): s for m, s in status.items()},
        "inat_flowering": {str(m): c for m, c in sp.inat},
        "light": list(sp.light), "family": sp.family, "bloom_region": sp.bloom_region,
        "ile_alatau": sp.ile_alatau, "height_cm": list(sp.height_cm) if sp.height_cm else None,
        "toxic": bool(sp.toxic), "toxic_note": sp.toxic, "caution": sp.caution, "notes": sp.notes,
        "sources_by_field": {k: list(v) for k, v in sp.src.items() if v},
    }


def phenology_summary(species: Sequence[Species], months: Sequence[int] = MONTHS) -> dict:
    """Сколько видов и месяцев подтверждено для Алматы и чем."""
    st = [(sp, m, s) for sp in species for m, s in sp.status]
    in_m = [x for x in st if x[1] in months]
    by = {k: sum(1 for x in in_m if x[2] == k) for k in ("inat", "local", "between", "unconfirmed")}
    return {
        "rule": (f"месяц цветения для Алматы: ≥ {INAT_MIN} наблюдений цветения iNaturalist (research grade) "
                 f"в рамке «{INAT_REGION}», или фото из Алматинской обл. (Плантариум), "
                 "или месяц по справочнику между двумя подтверждёнными; остальные месяцы не подтверждены "
                 "и в покрытие не входят"),
        "inat_region": INAT_REGION, "inat_min_obs": INAT_MIN, "source": INAT_SOURCE,
        "species_total": len(species),
        "species_confirmed": sum(1 for sp in species if any(m in months for m in sp.cover)),
        "species_inat": sum(1 for sp in species if any(s == "inat" for _, s in sp.status)),
        "months_by_status": by,
        "months_from_sources": sum(1 for sp in species for m in sp.bloom if m in months),
        "months_from_sources_confirmed": sum(1 for sp in species for m in sp.bloom if m in months and m in sp.cover),
        "months_beyond_sources": sum(1 for sp in species for m in sp.cover if m in months and m not in sp.bloom),
    }


def build(species: Sequence[Species], sources: dict[str, dict], months: Sequence[int] = MONTHS) -> dict:
    """Собирает plants.json: виды, наборы по условиям, рекомендации по типам площадок, источники."""
    sets: dict[str, list[str]] = {}
    coverage: dict[str, dict] = {}
    sets_need2: dict[str, list[str]] = {}
    coverage_need2: dict[str, dict] = {}
    sets_default: dict[str, list[str]] = {}
    coverage_default: dict[str, dict] = {}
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
        ds = diverse_cover(pool, months)
        sets_default[cond] = list(ds.cover.ids)
        coverage_default[cond] = {"covered": list(ds.cover.covered), "missing": list(ds.cover.missing),
                                  "share": round(ds.cover.share, 3), "method": ds.cover.method, "need": DIVERSE_NEED,
                                  "per_month": per_month(species, ds.cover.ids, months),
                                  "groups": ds.groups, "month_groups": ds.month_groups,
                                  "month_groups_max": ds.month_groups_max,
                                  "water_need": water_need(species, ds.cover.ids),
                                  "note": gap_note(cond, ds.cover.missing, DIVERSE_NEED)}
    # Рекомендации для площадок — набор по умолчанию: ≥ 2 видов в месяц, разнообразие опылителей.
    site_sets = {kind: {cond: recommend(species, kind, cond, months) for cond in CONDITIONS}
                 for kind in ("school", "lawn", "default")}
    used = {s for sp in species for s in sp.sources} | {"S07"}
    return {
        "months": list(months),
        "phenology": phenology_summary(species, months),
        "species": [species_json(sp) for sp in species],
        "sets": sets,
        "coverage": coverage,
        "sets_need2": sets_need2,
        "coverage_need2": coverage_need2,
        "sets_default": sets_default,
        "coverage_default": coverage_default,
        "site_sets": site_sets,
        "site_profiles": {k: v["title"] for k, v in PROFILES.items()},
        "avoid": [{"latin": a["latin"], "ru": a["ru"], "kk": a["kk"], "why_not": why_not(a),
                   "why_tempting": a["why_tempting"], "status": a["status"], "pages": a["pages"],
                   "sources": ["S07"]} for a in AVOID],
        "site_kind_profile": SITE_KIND_PROFILE,
        "sources": {sid: {"title": s["title"], "url": s["url"], "accessed": s["accessed"],
                          "publisher": s["publisher"], "what": s["what"]}
                    for sid, s in sources.items() if sid in used},
        # Дата данных, а не время сборки: повторная сборка не даёт диффа.
        "data_as_of": max(s["accessed"] for sid, s in sources.items() if sid in used),
    }


# ---------- замер для docs/evals/plants.md ----------

def _names(species: Sequence[Species], ids: Iterable[str]) -> str:
    by_id = {sp.id: sp for sp in species}
    return ", ".join(by_id[i].ru for i in ids)


def evaluate(species: Sequence[Species], months: Sequence[int] = MONTHS, runs: int = 300,
             subset: int = 10, seed: int = 20261130, by_sources: Sequence[Species] | None = None,
             regions: dict[str, Sequence[Species]] | None = None) -> str:
    """Таблицы замера в Markdown.

    1) Фенология: сколько месяцев подтверждено для Алматы и чем.
    2) Покрытие по условиям для need = 1, 2 и набора по умолчанию; `by_sources` — те же виды
       со сроками по источникам (как до правила), для сравнения.
    3) Наборы для типов площадок.
    4) Жадный против точного на случайных подвыборках «солнце» (по подтверждённым месяцам).
    5) `regions` — чувствительность к рамке iNaturalist.
    """
    import random

    lines: list[str] = []
    ph = phenology_summary(species, months)
    b = ph["months_by_status"]
    lines += ["| Показатель | Значение |", "|---|---|",
              f"| Видов в справочнике | {ph['species_total']} |",
              f"| Видов хотя бы с одним подтверждённым месяцем 3–10 | {ph['species_confirmed']} |",
              f"| Видов с подтверждением iNaturalist (≥ {INAT_MIN} набл. в месяц) | {ph['species_inat']} |",
              f"| Видо-месяцев 3–10 по источникам | {ph['months_from_sources']} |",
              f"| … из них подтверждено для Алматы | {ph['months_from_sources_confirmed']} |",
              f"| Видо-месяцев 3–10, подтверждённых iNaturalist сверх сроков источников | {ph['months_beyond_sources']} |",
              f"| Все подтверждённые видо-месяцы по способу: iNaturalist | {b['inat']} |",
              f"| … подтверждено фото из региона (Плантариум) | {b['local']} |",
              f"| … между подтверждёнными месяцами | {b['between']} |",
              f"| … не подтверждено для Алматы | {b['unconfirmed']} |", ""]

    lines += ["| Условие | Сроки | Набор | Кандидатов с подтв. месяцами | Видов | Покрыто месяцев | Не покрыто | Местных | Групп по месяцам |",
              "|---|---|---|---|---|---|---|---|---|"]
    variants = [("Алматы", species)] + ([("источники", by_sources)] if by_sources else [])
    for cond in CONDITIONS:
        for label, sp_list in variants:
            pool = candidates(sp_list, cond)
            useful = sum(1 for sp in pool if any(m in months for m in sp.cover))
            by_id = {sp.id: sp for sp in sp_list}
            rows = [("минимум (need 1)", exact_cover(pool, months, 1)), ("need 2", exact_cover(pool, months, 2))]
            rows.append(("по умолчанию", diverse_cover(pool, months).cover))
            for name, cv in rows:
                ch = [by_id[i] for i in cv.ids]
                lines.append(f"| {cond} | {label} | {name} | {useful} | {len(cv.ids)} | {len(cv.covered)}/{len(months)} | "
                             f"{', '.join(map(str, cv.missing)) or '—'} | {sum(sp.native for sp in ch)} | "
                             f"{month_groups(ch, months)}/{5 * len(months)} |")
    lines.append("")

    lines += ["| Площадка | Свет | Видов | ≥ 2 вида: подтверждено (`covered_confirmed`) | ≥ 2 вида: со справочными (`covered_reference`) | Групп по подтв. месяцам (макс.) | Полив | Состав |",
              "|---|---|---|---|---|---|---|---|"]
    claims = []
    for kind in ("school", "lawn", "default"):
        for cond in CONDITIONS:
            r = recommend(species, kind, cond, months)
            extra = " (`relaxed`)" if r["relaxed"] else ""
            lines.append(f"| {kind} | {cond} | {len(r['ids'])} | {r['covered_confirmed']}/{len(months)} | "
                         f"{r['covered_reference']}/{len(months)} | "
                         f"{r['month_groups']} ({r['month_groups_max']}) | {r['water_need'] or '—'} | "
                         f"{_names(species, r['ids'])}{extra} |")
            claims.append(f"- **{kind}, {cond}:** {r['claim'] or '—'} {r['note']}".rstrip())
    lines += [""] + claims + [""]

    if regions:
        lines += ["| Рамка iNaturalist | Видов с подтв. месяцами | Видо-месяцев iNat | солнце: по умолчанию, покрыто | полутень | тень |",
                  "|---|---|---|---|---|---|"]
        for name, sp_list in regions.items():
            ph_r = phenology_summary(sp_list, months)
            cells = []
            for cond in CONDITIONS:
                cv = diverse_cover(candidates(sp_list, cond), months).cover
                cells.append(f"{len(cv.covered)}/{len(months)}")
            lines.append(f"| {name} | {ph_r['species_confirmed']} | {ph_r['months_by_status']['inat']} | " + " | ".join(cells) + " |")
        lines.append("")

    lines += [(f"Случайные подвыборки: {runs} раз по {subset} видов из кандидатов «солнце» "
               f"(с подтверждёнными месяцами — для сроков «Алматы»), seed {seed}."), "",
              "| Сроки | Кандидатов | Жадный = точный | Жадный взял больше | Средний размер: точный / жадный | Точный = полный перебор |",
              "|---|---|---|---|---|---|"]
    for label, sp_list in variants:
        rng = random.Random(seed)
        sun = sorted((sp for sp in candidates(sp_list, "sun") if any(m in months for m in sp.cover)),
                     key=lambda sp: sp.id)
        worse = same = 0
        brute_ok = True
        g_sizes, e_sizes = [], []
        k = min(subset, len(sun))
        for _ in range(runs):
            pool = rng.sample(sun, k)
            ex, gr = exact_cover(pool, months), greedy_cover(pool, months)
            if len(ex.covered) != len(gr.covered):
                raise AssertionError("жадный и точный покрыли разное число месяцев")
            if brute_force_size(pool, months, max_size=6) != len(ex.ids):
                brute_ok = False
            g_sizes.append(len(gr.ids))
            e_sizes.append(len(ex.ids))
            worse += len(gr.ids) > len(ex.ids)
            same += len(gr.ids) == len(ex.ids)
        lines.append(f"| {label} | {len(sun)} | {same} из {runs} | {worse} из {runs} | "
                     f"{sum(e_sizes) / runs:.2f} / {sum(g_sizes) / runs:.2f} | "
                     f"{'во всех ' + str(runs) if brute_ok else 'НЕ во всех'} |")
    return "\n".join(lines)


def load_all(inat_path: Path = INAT_JSON, region: str = INAT_REGION) -> tuple[list[Species], dict[str, dict]]:
    """Справочник с применённой фенологией и источники."""
    sources = load_sources()
    species = load_species(sources=sources)
    return apply_phenology(species, load_inat(inat_path, region)), sources


def main(argv: Sequence[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=OUT_JSON)
    ap.add_argument("--eval", action="store_true", help="напечатать таблицы замера в Markdown и выйти")
    a = ap.parse_args(argv)
    species, sources = load_all()
    if a.eval:
        raw = load_species(sources=sources)
        regions = {r: apply_phenology(raw, load_inat(INAT_JSON, r)) for r in ("city", "almaty", "ile_alatau")}
        print(evaluate(species, by_sources=raw, regions=regions))
        return
    data = build(species, sources)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    ph = data["phenology"]
    print(f"{len(species)} видов, местных {sum(s.native for s in species)}, с подтверждённым цветением "
          f"{ph['species_confirmed']} → {a.out}")
    for cond, c in data["coverage_default"].items():
        print(f"  {cond:8s} по умолчанию {len(data['sets_default'][cond])} видов, покрыто {c['share']:.0%}, "
              f"нет: {c['missing']}, групп по месяцам {c['month_groups']}/{c['month_groups_max']}")


if __name__ == "__main__":
    main()
