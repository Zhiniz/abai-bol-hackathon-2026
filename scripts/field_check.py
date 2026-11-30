"""Полевая проверка по спутнику: точки посадки оптимизатора и разрывы сети зелени.

Скрипт только ГОТОВИТ материал: выбирает точки и разрывы, скачивает тайлы Esri World Imagery,
рисует на них разметку и сохраняет JPG в docs/media/field/. Вердикт (ok/bad/unclear,
real/osm_gap/unclear) ставит ЧЕЛОВЕК (или ассистент), глядя на картинку, — вручную, в
data/field_check.json. Скрипт эти вердикты не трогает: с --update-json он только добавляет
новые ключи (verdict "todo") и обновляет пути к картинкам.

Что проверяем (docs/evals/field-check.md):
- точки: все точки жадного выбора при d=300 (20 точек) и первые шаги при d=200 и 500, пока
  не набрано 10 точек (цепочку не рвём, поэтому при 200 м их 11); без дублей;
- следующие раунды: если в data/field_check.json уже есть bad-точки, жадный при d=300
  пересчитывается без них, и его новые точки (метка d300-clean) тоже идут на проверку;
- разрывы: первые 10 шагов жадного выбора при d=300. Для шага берём две крупнейшие из
  соединяемых групп, среди их пятен в пределах d от точек шага — ближайшую пару, и середину
  кратчайшего отрезка между ними.

Запуск (из корня репозитория):
    python scripts/field_check.py                 # скачать тайлы (с кешем) и нарисовать картинки
    python scripts/field_check.py --update-json   # плюс добавить новые ключи в data/field_check.json
    python scripts/field_check.py --list          # только список точек и разрывов, без сети
    python scripts/field_check.py --recompute     # индекс жадного без bad-точек, без сети
    python scripts/field_check.py --zoom-dir DIR  # плюс крупные планы z19 точек в DIR (не коммитим)

Тайлы: https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}
Кеш тайлов — data/raw/esri_tiles/ (в .gitignore). Пауза между запросами — 0,5 с.
Атрибуция на каждой картинке: «Imagery © Esri, Maxar, Earthstar Geographics».
"""
from __future__ import annotations

import argparse
import io
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import shapely  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from shapely.geometry import Point, shape  # noqa: E402
from shapely.ops import nearest_points  # noqa: E402

from pipeline.optimizer import Network, Placement  # noqa: E402

DATA = ROOT / "web" / "public" / "data"
OUT_DIR = ROOT / "docs" / "media" / "field"
CACHE_DIR = ROOT / "data" / "raw" / "esri_tiles"
JSON_PATH = ROOT / "data" / "field_check.json"

TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
USER_AGENT = "aracity-hackathon-fieldcheck/0.1"
PAUSE_S = 0.5
ATTRIBUTION = "Imagery © Esri, Maxar, Earthstar Geographics"
MAX_BYTES = 150 * 1024

POINT_ZOOM, GAP_ZOOM = 18, 17
CROP_PX = 640
CIRCLE_M = 10
MAIN_D, MAIN_N = 300, 20
OTHER_D, OTHER_N = (200, 500), 10
N_GAPS = 10

R = 6_371_008.8
LAT0, LON0 = 43.25, 76.925
KX = R * math.cos(math.radians(LAT0)) * math.pi / 180
KY = R * math.pi / 180


def to_m(lon: float, lat: float) -> tuple[float, float]:
    """Локальная проекция из docs/DATA-CONTRACT.md: метры от центра рамки."""
    return (lon - LON0) * KX, (lat - LAT0) * KY


def to_ll(x: float, y: float) -> tuple[float, float]:
    return LON0 + x / KX, LAT0 + y / KY


def key(lat: float, lon: float) -> str:
    return f"{lat:.5f},{lon:.5f}"


# ---------- выбор точек и разрывов ----------

def load():
    sites = json.loads((DATA / "sites.geojson").read_text())["features"]
    patches = json.loads((DATA / "patches.geojson").read_text())["features"]
    results = json.loads((DATA / "results.json").read_text())
    edges = json.loads((DATA / "edges.json").read_text())
    meta = json.loads((DATA / "meta.json").read_text())
    return sites, patches, results, edges, meta


def greedy_prefix(steps: list[dict], n: int) -> list[dict]:
    """Шаги, пока не набрано n точек (последнюю цепочку берём целиком)."""
    out = []
    for step in steps:
        out.append(step)
        if step["n_sites"] >= n:
            break
    return out


def network(sites, patches, edges, meta, drop: set[int] = frozenset()) -> Network:
    """Сеть оптимизатора из файлов карты; точки из drop исключены (убраны все их рёбра sp и ss).

    Прореживание рёбер (DATA-CONTRACT) делается по каждой точке отдельно, поэтому удаление
    точки целиком остальные рёбра не портит.
    """
    return Network(patch_area=[f["properties"]["area_m2"] for f in patches],
                   site_area=[f["properties"]["part_m2"] for f in sites],
                   pp=[tuple(e) for e in edges["pp"]],
                   sp=[tuple(e) for e in edges["sp"] if e[0] not in drop],
                   ss=[tuple(e) for e in edges["ss"] if e[0] not in drop and e[1] not in drop],
                   np_id=meta["np_patch_id"])


def checked_verdicts(sites) -> dict[int, str]:
    """Вердикты из data/field_check.json по текущим id точек (сопоставление по координатам)."""
    if not JSON_PATH.exists():
        return {}
    by_key = {key(f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0]): f["properties"]["id"]
              for f in sites}
    points = json.loads(JSON_PATH.read_text())["points"]
    return {by_key[k]: rec["verdict"] for k, rec in points.items() if k in by_key and rec["verdict"] != "todo"}


def clean_steps(sites, patches, edges, meta, d: int = MAIN_D) -> list[dict]:
    """Жадный выбор при d без точек, уже признанных bad: кого он берёт взамен (раунд 2 проверки)."""
    from pipeline.optimizer import greedy

    bad = {s for s, v in checked_verdicts(sites).items() if v == "bad"}
    if not bad:
        return []
    return [{"step": st.step, "sites": list(st.sites), "n_sites": st.n_sites}
            for st in greedy(network(sites, patches, edges, meta, bad), d)]


def select_points(sites, results, extra: list[dict] = ()) -> list[dict]:
    """Точки для проверки; extra — шаги жадного без bad-точек при MAIN_D (метка d300-clean)."""
    plan = [(f"d{MAIN_D}", results["scenarios"][str(MAIN_D)]["greedy"], MAIN_N)]
    plan += [(f"d{d}", results["scenarios"][str(d)]["greedy"], OTHER_N) for d in OTHER_D]
    plan += [(f"d{MAIN_D}-clean", list(extra), MAIN_N)]
    chosen: dict[int, dict] = {}
    for tag, steps, n in plan:
        for step in greedy_prefix(steps, n):
            for sid in step["sites"]:
                p = sites[sid]
                assert p["properties"]["id"] == sid
                lon, lat = p["geometry"]["coordinates"]
                item = chosen.setdefault(sid, {
                    "id": sid, "lat": lat, "lon": lon,
                    "kind": p["properties"]["kind"], "name": p["properties"]["name"],
                    "address": p["properties"]["address"], "osm": p["properties"]["osm"],
                    "part_m2": p["properties"]["part_m2"], "used_in": []})
                item["used_in"].append(f"{tag}#{step['step']}")
    return list(chosen.values())


def find_gaps(sites, patches, results, edges, meta, d: int = MAIN_D, n: int = N_GAPS) -> list[dict]:
    """Повторяет жадные шаги при d и для первых n шагов находит разрыв, который шаг закрывает."""
    net = network(sites, patches, edges, meta)
    state = Placement(net, d)
    proj = [shapely.transform(shape(f["geometry"]), lambda a: (a - (LON0, LAT0)) * (KX, KY)) for f in patches]
    tree = shapely.STRtree(proj)
    skip = net.excluded()
    gaps = []
    for step in results["scenarios"][str(d)]["greedy"][:n]:
        pts = [Point(to_m(*sites[s]["geometry"]["coordinates"])) for s in step["sites"]]
        roots = state.roots(step["sites"])
        sizes = sorted(((state.uf.size[r], r) for r in roots), reverse=True)
        assert tuple(s for s, _ in sizes) == tuple(step["groups"]), (step, sizes)
        top = [r for _, r in sizes[:2]]
        near: dict[int, list[int]] = {r: [] for r in top}
        for pt in pts:
            for i in tree.query(pt, predicate="dwithin", distance=d):
                i = int(i)
                if i in skip:
                    continue
                r = state.uf.find(i)
                if r in near and i not in near[r]:
                    near[r].append(i)
        for r in top:  # группа, до которой точка достаёт только через выбранную раньше точку
            if not near[r]:
                members = [i for i in range(len(patches)) if i not in skip and state.uf.find(i) == r]
                near[r] = sorted(members, key=lambda i: min(proj[i].distance(p) for p in pts))[:5]
        best = None
        for a in near[top[0]]:
            for b in near[top[1]]:
                dist = proj[a].distance(proj[b])
                if best is None or dist < best[0]:
                    best = (dist, a, b)
        dist, a, b = best
        pa, pb = nearest_points(proj[a], proj[b])
        mx, my = (pa.x + pb.x) / 2, (pa.y + pb.y) / 2
        lon, lat = to_ll(mx, my)
        gaps.append({
            "step": step["step"], "sites": step["sites"], "groups": step["groups"],
            "patches": [a, b], "gap_m": int(round(dist)),
            "lat": round(lat, 5), "lon": round(lon, 5),
            "ends": [[round(v, 5) for v in to_ll(pa.x, pa.y)], [round(v, 5) for v in to_ll(pb.x, pb.y)]],
            "site_ll": [sites[s]["geometry"]["coordinates"] for s in step["sites"]],
        })
        state.add(step["sites"])
    return gaps


# ---------- тайлы и картинки ----------

def world_px(lon: float, lat: float, z: int) -> tuple[float, float]:
    scale = 256 * 2 ** z
    x = (lon + 180) / 360 * scale
    s = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * scale
    return x, y


def m_per_px(lat: float, z: int) -> float:
    return 2 * math.pi * 6_378_137 * math.cos(math.radians(lat)) / (256 * 2 ** z)


_last_request = [0.0]


def tile(z: int, x: int, y: int) -> Image.Image:
    path = CACHE_DIR / str(z) / str(x) / f"{y}.jpg"
    if not path.exists():
        wait = PAUSE_S - (time.monotonic() - _last_request[0])
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(TILE_URL.format(z=z, y=y, x=x), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
        _last_request[0] = time.monotonic()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return Image.open(path).convert("RGB")


META_URL = ("https://services.arcgisonline.com/arcgis/rest/services/World_Imagery/MapServer/{layer}/query"
            "?geometry={lon},{lat}&geometryType=esriGeometryPoint&inSR=4326&spatialRel=esriSpatialRelIntersects"
            "&outFields=SRC_DATE,SRC_RES,SRC_ACC,SRC_DESC,NICE_NAME&returnGeometry=false&f=json")
META_LAYERS = (9, 10)  # слои метаданных «30 см» и «60 см»: под ними и лежат тайлы z18–z19


def imagery_meta(lat: float, lon: float) -> dict:
    """Дата съёмки, разрешение и заявленная точность снимка в точке (метаданные Esri World Imagery)."""
    cache = CACHE_DIR / "meta.json"
    known = json.loads(cache.read_text()) if cache.exists() else {}
    k = key(lat, lon)
    if k not in known:
        attrs = None
        for layer in META_LAYERS:
            wait = PAUSE_S - (time.monotonic() - _last_request[0])
            if wait > 0:
                time.sleep(wait)
            req = urllib.request.Request(META_URL.format(layer=layer, lat=lat, lon=lon),
                                         headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=30) as resp:
                feats = json.loads(resp.read()).get("features", [])
            _last_request[0] = time.monotonic()
            if feats:
                attrs = feats[0]["attributes"]
                break
        known[k] = attrs
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(known, ensure_ascii=False, indent=1))
    a = known[k]
    if not a:
        return {}
    date = str(a["SRC_DATE"])
    return {"img_date": f"{date[:4]}-{date[4:6]}-{date[6:]}", "img_res_m": a["SRC_RES"], "img_acc_m": a["SRC_ACC"],
            "img_source": f"{a['NICE_NAME']} ({a['SRC_DESC']})"}


def mosaic(lon: float, lat: float, z: int):
    """3×3 тайла вокруг тайла с точкой; обрезка CROP_PX×CROP_PX с точкой в центре.

    Возвращает картинку и функцию (lon, lat) -> пиксель на ней.
    """
    px, py = world_px(lon, lat, z)
    tx, ty = int(px // 256), int(py // 256)
    img = Image.new("RGB", (768, 768))
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            img.paste(tile(z, tx + dx, ty + dy), ((dx + 1) * 256, (dy + 1) * 256))
    ox, oy = (tx - 1) * 256, (ty - 1) * 256
    cx, cy = px - ox, py - oy
    left = int(round(min(max(cx - CROP_PX / 2, 0), 768 - CROP_PX)))
    top = int(round(min(max(cy - CROP_PX / 2, 0), 768 - CROP_PX)))
    img = img.crop((left, top, left + CROP_PX, top + CROP_PX))

    def to_px(lo: float, la: float) -> tuple[float, float]:
        wx, wy = world_px(lo, la, z)
        return wx - ox - left, wy - oy - top

    return img, to_px


def font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # старый Pillow без FreeType
        return ImageFont.load_default()


def cross(draw: ImageDraw.ImageDraw, x: float, y: float, color, arm: int = 9, gap: int = 3):
    for w, c in ((5, "black"), (2, color)):
        draw.line([(x - arm, y), (x - gap, y)], fill=c, width=w)
        draw.line([(x + gap, y), (x + arm, y)], fill=c, width=w)
        draw.line([(x, y - arm), (x, y - gap)], fill=c, width=w)
        draw.line([(x, y + gap), (x, y + arm)], fill=c, width=w)


def frame(img: Image.Image, label: str, lat: float, z: int) -> Image.Image:
    """Подпись сверху, масштабная линейка 50 м и атрибуция снизу."""
    draw = ImageDraw.Draw(img)
    f = font(14)
    draw.rectangle([0, 0, CROP_PX, 22], fill=(0, 0, 0))
    draw.text((6, 3), label, fill="white", font=f)
    draw.rectangle([0, CROP_PX - 22, CROP_PX, CROP_PX], fill=(0, 0, 0))
    draw.text((6, CROP_PX - 19), ATTRIBUTION, fill="white", font=f)
    bar = 50 / m_per_px(lat, z)
    x0, y0 = CROP_PX - 16 - bar, CROP_PX - 34
    draw.line([(x0, y0), (x0 + bar, y0)], fill="black", width=6)
    draw.line([(x0, y0), (x0 + bar, y0)], fill="white", width=2)
    draw.text((x0 + bar / 2 - 12, y0 - 20), "50 m", fill="white", font=f, stroke_width=2, stroke_fill="black")
    return img


def save_jpg(img: Image.Image, path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    for q in (82, 75, 68, 60, 52, 45):
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, optimize=True, progressive=True)
        if buf.tell() <= MAX_BYTES:
            break
    path.write_bytes(buf.getvalue())
    return buf.tell()


def render_point(p: dict) -> Path:
    img, to_px = mosaic(p["lon"], p["lat"], POINT_ZOOM)
    draw = ImageDraw.Draw(img)
    x, y = to_px(p["lon"], p["lat"])
    r = CIRCLE_M / m_per_px(p["lat"], POINT_ZOOM)
    draw.ellipse([x - r, y - r, x + r, y + r], outline="black", width=4)
    draw.ellipse([x - r, y - r, x + r, y + r], outline=(255, 230, 0), width=2)
    cross(draw, x, y, (255, 40, 40))
    label = f"site {p['id']} · {p['kind']} · {key(p['lat'], p['lon'])} · {', '.join(p['used_in'])} · circle r=10 m"
    path = OUT_DIR / f"site-{p['id']}.jpg"
    save_jpg(frame(img, label, p["lat"], POINT_ZOOM), path)
    return path


def render_gap(g: dict, patches) -> Path:
    img, to_px = mosaic(g["lon"], g["lat"], GAP_ZOOM)
    draw = ImageDraw.Draw(img)
    view = shapely.box(g["lon"] - 0.01, g["lat"] - 0.008, g["lon"] + 0.01, g["lat"] + 0.008)
    for f in patches:  # контуры пятен «Среды» из OSM в кадре — зелёным
        geom = shape(f["geometry"])
        if not geom.intersects(view):
            continue
        polys = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
        for poly in polys:
            for ring in [poly.exterior, *poly.interiors]:
                pts = [to_px(lo, la) for lo, la in ring.coords]
                draw.line(pts, fill="black", width=4)
                draw.line(pts, fill=(60, 255, 90), width=2)
    (alon, alat), (blon, blat) = g["ends"]
    draw.line([to_px(alon, alat), to_px(blon, blat)], fill="black", width=5)
    draw.line([to_px(alon, alat), to_px(blon, blat)], fill=(255, 230, 0), width=2)
    for lo, la in g["site_ll"]:
        sx, sy = to_px(lo, la)
        draw.ellipse([sx - 6, sy - 6, sx + 6, sy + 6], fill=(255, 40, 40), outline="black", width=2)
    x, y = to_px(g["lon"], g["lat"])
    cross(draw, x, y, (0, 200, 255), arm=12)
    label = (f"gap d300 step {g['step']} · {g['gap_m']} m · mid {key(g['lat'], g['lon'])} · "
             f"green=OSM habitat, yellow=gap, red=site")
    path = OUT_DIR / f"gap-{g['step']:02d}.jpg"
    save_jpg(frame(img, label, g["lat"], GAP_ZOOM), path)
    return path


def render_zoom(p: dict, out_dir: Path, z: int = 19, size: int = 400) -> Path:
    """Крупный план z19 (~0,2 м/пиксель, кадр ~85 м) для разбора спорных точек; в репозиторий не кладём."""
    img, to_px = mosaic(p["lon"], p["lat"], z)
    x0, y0 = to_px(p["lon"], p["lat"])
    left, top = int(x0 - size / 2), int(y0 - size / 2)
    img = img.crop((left, top, left + size, top + size))
    draw = ImageDraw.Draw(img)
    r = CIRCLE_M / m_per_px(p["lat"], z)
    c = size / 2
    draw.ellipse([c - r, c - r, c + r, c + r], outline=(255, 230, 0), width=2)
    cross(draw, c, c, (255, 40, 40))
    draw.text((4, 4), f"site {p['id']} z{z} {ATTRIBUTION}", fill="white", font=font(12), stroke_width=2,
              stroke_fill="black")
    path = out_dir / f"zoom-{p['id']}.jpg"
    save_jpg(img, path)
    return path


def update_json(points: list[dict], gaps: list[dict]) -> None:
    """Добавляет новые ключи с verdict "todo"; существующие вердикты и заметки не трогает."""
    old = json.loads(JSON_PATH.read_text()) if JSON_PATH.exists() else {}
    out = {"checked": time.strftime("%Y-%m-%d"), "imagery": "Esri World Imagery",
           "method": "визуальная разметка по снимку, см. docs/evals/field-check.md",
           **old, "points": dict(old.get("points", {})), "gaps": []}
    for p in points:
        k = key(p["lat"], p["lon"])
        rec = out["points"].get(k, {"verdict": "todo", "note": ""})
        rec.update({"img": f"docs/media/field/site-{p['id']}.jpg", "site_id": p["id"], "kind": p["kind"],
                    "name": p["name"], "address": p["address"], "used_in": p["used_in"]})
        out["points"][k] = rec
    old_gaps = {key(g["lat"], g["lon"]): g for g in old.get("gaps", [])}
    for g in gaps:
        prev = old_gaps.get(key(g["lat"], g["lon"]), {"verdict": "todo", "note": ""})
        out["gaps"].append({"lat": g["lat"], "lon": g["lon"], "verdict": prev["verdict"], "note": prev["note"],
                            "img": f"docs/media/field/gap-{g['step']:02d}.jpg", "step": g["step"],
                            "sites": g["sites"], "patches": g["patches"], "gap_m": g["gap_m"],
                            **imagery_meta(g["lat"], g["lon"])})
    for k, rec in out["points"].items():
        lat, lon = map(float, k.split(","))
        rec.update(imagery_meta(lat, lon))
    JSON_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")


def recompute(sites, patches, results, edges, meta) -> None:
    """Жадный выбор без точек с verdict "bad" из data/field_check.json: индекс при N=10 и N=20.

    Новые точки, которые жадный возьмёт вместо исключённых, могут быть ещё не проверены —
    скрипт печатает, сколько их и сколько среди выбранных unclear.
    """
    from pipeline.optimizer import greedy, index_after

    verdict = checked_verdicts(sites)
    bad = {s for s, v in verdict.items() if v == "bad"}
    full, clean = network(sites, patches, edges, meta), network(sites, patches, edges, meta, bad)
    print(f"исключаем bad-точек: {len(bad)}")
    for d in (200, 300, 500):
        before = results["scenarios"][str(d)]["before"]
        a, b = greedy(full, d), greedy(clean, d)
        picked = [s for st in b for s in st.sites]
        unchecked = [s for s in picked if s not in verdict]
        unclear = [s for s in picked if verdict.get(s) == "unclear"]
        print(f"d={d}: до {before:.3f}; N=10 {index_after(a, 10, before):.3f} -> {index_after(b, 10, before):.3f}; "
              f"N=20 {index_after(a, 20, before):.3f} -> {index_after(b, 20, before):.3f}; "
              f"из {len(picked)} выбранных не проверено {len(unchecked)} {unchecked}, unclear {unclear}")
        print("   шаги без bad:", [(st.sites, st.n_sites, round(st.index, 3)) for st in b])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="только напечатать точки и разрывы")
    ap.add_argument("--recompute", action="store_true",
                    help="пересчитать жадный выбор без bad-точек и напечатать индекс (сети не нужно)")
    ap.add_argument("--zoom-dir", type=Path, help="ещё и крупные планы z19 точек в эту папку (не для репозитория)")
    ap.add_argument("--update-json", action="store_true", help="добавить новые ключи в data/field_check.json")
    args = ap.parse_args()

    sites, patches, results, edges, meta = load()
    points = select_points(sites, results, clean_steps(sites, patches, edges, meta))
    gaps = find_gaps(sites, patches, results, edges, meta)
    for p in points:
        print(f"site {p['id']:5d} {key(p['lat'], p['lon'])} {p['kind']:12s} {p['used_in']} "
              f"{p['name'] or '-'} | {p['address'] or '-'}")
    for g in gaps:
        print(f"gap step {g['step']:2d} {key(g['lat'], g['lon'])} {g['gap_m']} m patches {g['patches']} "
              f"sites {g['sites']} groups {g['groups']}")
    print(f"{len(points)} точек, {len(gaps)} разрывов")
    if args.recompute:
        recompute(sites, patches, results, edges, meta)
        return
    if args.list:
        return
    for p in points:
        render_point(p)
    for g in gaps:
        render_gap(g, patches)
    if args.zoom_dir:
        for p in points:
            render_zoom(p, args.zoom_dir)
    sizes = sorted(f.stat().st_size for f in OUT_DIR.glob("*.jpg"))
    print(f"картинок {len(sizes)}, крупнейшая {sizes[-1] // 1024} КБ")
    if args.update_json:
        update_json(points, gaps)


if __name__ == "__main__":
    main()
