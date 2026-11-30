"""Проверка воспроизводимости сборки в CI.

Все файлы web/public/data должны совпасть с закоммиченными побайтно, кроме edges.json:
там расстояния — целые метры после округления, и на другой платформе (Linux против macOS)
GEOS может дать на границе .5 другой метр. Для edges.json требуем те же пары и разницу ≤ 1 м.
Запуск после `python -m pipeline.build`: python scripts/check_build.py
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

DATA = Path("web/public/data")
TOLERANT = {"edges.json"}


def committed(path: Path) -> bytes:
    return subprocess.run(["git", "show", f"HEAD:{path.as_posix()}"], check=True, capture_output=True).stdout


def compare_edges(old: dict, new: dict) -> list[str]:
    problems = []
    for key in ("pp", "sp", "ss"):
        a, b = old.get(key, []), new.get(key, [])
        if [e[:2] for e in a] != [e[:2] for e in b]:
            problems.append(f"edges.{key}: другой набор пар ({len(a)} против {len(b)})")
            continue
        worst = max((abs(x[2] - y[2]) for x, y in zip(a, b)), default=0)
        if worst > 1:
            problems.append(f"edges.{key}: расстояние отличается на {worst} м")
    for key in set(old) | set(new):
        if key not in ("pp", "sp", "ss") and old.get(key) != new.get(key):
            problems.append(f"edges.{key}: поле отличается")
    return problems


def main() -> int:
    problems: list[str] = []
    for path in sorted(DATA.iterdir()):
        new = path.read_bytes()
        try:
            old = committed(path)
        except subprocess.CalledProcessError:
            problems.append(f"{path.name}: нет в git")
            continue
        if old == new:
            continue
        if path.name in TOLERANT:
            problems += compare_edges(json.loads(old), json.loads(new))
        else:
            problems.append(f"{path.name}: отличается от закоммиченного")
    for p in problems:
        print("✗", p)
    print("сборка воспроизводима" if not problems else "сборка НЕ воспроизводима")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
