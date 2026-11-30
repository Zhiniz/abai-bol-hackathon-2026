"""Общие настройки пайплайна: рамка, пути, пороги. Проекция и рамка — pipeline/geo.py."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from pipeline import geo

ROOT = Path(__file__).resolve().parents[1]
BBOX = geo.BBOX
SNAPSHOT_DIR = ROOT / "data" / "snapshot"
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
WEB_DATA_DIR = ROOT / "web" / "public" / "data"

THRESHOLDS_M = (100, 200, 300, 500, 1000)
DEFAULT_D_M = 300
MAX_EDGE_M = 1000
RANDOM_RUNS = 100
SEED = 20261130


def load_script(name: str) -> ModuleType:
    """Импорт скрипта пробы из scripts/ по пути к файлу, без правки sys.path.

    Нужен только отчёту оптимизатора (сравнение с пробой 8.3) и тестам, которые сверяют
    pipeline/geo.py с пробой. Модуль кладём в sys.modules под его именем: тогда
    `import probe_green_network` внутри probe_bridges найдёт уже загруженную пробу.
    """
    if name in sys.modules:
        return sys.modules[name]
    if name != "probe_green_network":
        load_script("probe_green_network")
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(f"нет скрипта scripts/{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
