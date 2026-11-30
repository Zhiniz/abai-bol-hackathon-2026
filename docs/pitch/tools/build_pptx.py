"""Собирает docs/pitch/AraCity.pptx из того, что сделал render.mjs pptx.

Фон каждого слайда — картинка ×2 без текста (скриншоты и схемы остаются картинками),
текст — редактируемые надписи на тех же местах, теми же шрифтами и с теми же переносами строк.

Запуск: python build_pptx.py   (нужен python-pptx: pip install -r requirements.txt)
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

HERE = Path(__file__).resolve().parent
PITCH = HERE.parent
DATA = PITCH / "out" / "pptx"
OUT = PITCH / "AraCity.pptx"
PX = 6350  # EMU в одном пикселе слайда 1920×1080 (16:9, 13,333 дюйма)

# PANOSE подсказывает PowerPoint, чем заменить шрифт, если его нет в системе.
PANOSE = {"Inter": "020B0502030000000004", "Fraunces": "02040502050405020303"}
ALIGN = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}


def px(v: float) -> Emu:
    return Emu(int(round(v * PX)))


def set_font(run, family: str) -> None:
    run.font.name = family
    rpr = run._r.get_or_add_rPr()
    for tag in ("a:latin", "a:cs"):
        el = rpr.find(qn(tag))
        if el is None:
            el = rpr.makeelement(qn(tag), {})
            rpr.append(el)
        el.set("typeface", family)
        if family in PANOSE:
            el.set("panose", PANOSE[family])


def add_box(slide, box: dict) -> None:
    lh = box["lineHeight"]
    lines = box["lines"]
    first = lines[0]
    char_h = first["bottom"] - first["top"]
    top = first["top"] - max(0.0, (lh - char_h) / 2)
    width = (box["right"] - box["left"]) * 1.08 + 12
    left = box["left"]
    if box["align"] == "center":
        left -= (width - (box["right"] - box["left"])) / 2
    elif box["align"] == "right":
        left -= width - (box["right"] - box["left"])
    height = lh * len(lines)
    shape = slide.shapes.add_textbox(px(left), px(top), px(width), px(height))
    tf = shape.text_frame
    tf.word_wrap = False
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.vertical_anchor = MSO_ANCHOR.TOP
    for side in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, side, 0)
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = ALIGN[box["align"]]
        p.line_spacing = Pt(lh * 0.5)
        p.space_before = Pt(0)
        p.space_after = Pt(0)
        for r in line["runs"]:
            run = p.add_run()
            run.text = r["text"]
            set_font(run, r["family"] if r["family"] in PANOSE else "Inter")
            run.font.size = Pt(r["size"] * 0.5)
            run.font.bold = r["bold"]
            run.font.italic = r["italic"]
            run.font.color.rgb = RGBColor.from_string(r["color"].upper())
            if r.get("spacing"):
                # Межбуквенный интервал в сотых пункта.
                run._r.get_or_add_rPr().set("spc", str(int(round(r["spacing"] * 0.5 * 100))))


def main() -> None:
    prs = Presentation()
    prs.slide_width = px(1920)
    prs.slide_height = px(1080)
    blank = prs.slide_layouts[6]
    slides = sorted(DATA.glob("[0-9][0-9].json"))
    if not slides:
        raise SystemExit("нет данных: сначала node render.mjs pptx")
    for js in slides:
        nn = js.stem
        slide = prs.slides.add_slide(blank)
        # JPEG вместо PNG: файл в несколько раз легче, на глаз разницы нет.
        from PIL import Image

        bg = DATA / f"{nn}-bg.jpg"
        Image.open(DATA / f"{nn}-bg.png").convert("RGB").save(bg, quality=90)
        slide.shapes.add_picture(str(bg), 0, 0, prs.slide_width, prs.slide_height)
        for box in json.loads(js.read_text())["boxes"]:
            add_box(slide, box)
    prs.save(OUT)

    # Превью файла в Finder и мессенджерах — первый слайд, а не пустой шаблон.
    thumb = PITCH / "preview" / "01.png"
    if thumb.exists():
        from PIL import Image

        tmp = OUT.with_suffix(".tmp")
        jpg = DATA / "thumb.jpeg"
        Image.open(thumb).convert("RGB").resize((256, 144)).save(jpg, quality=85)
        with zipfile.ZipFile(OUT) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = jpg.read_bytes() if item.filename == "docProps/thumbnail.jpeg" else zin.read(item.filename)
                zout.writestr(item, data)
        shutil.move(tmp, OUT)
    print(f"{OUT.relative_to(PITCH.parent.parent)}: {len(slides)} слайдов, {OUT.stat().st_size / 1e6:.1f} МБ")


if __name__ == "__main__":
    main()
