"""Общие настройки пайплайна: рамка, пути, пороги. Формула проекции — как в scripts/probe_green_network.py."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import probe_green_network as base  # noqa: E402  (переиспользуем проверенные функции проб)

BBOX = base.BBOX
SNAPSHOT_DIR = ROOT / "data" / "snapshot"
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
WEB_DATA_DIR = ROOT / "web" / "public" / "data"

THRESHOLDS_M = (100, 200, 300, 500, 1000)
DEFAULT_D_M = 300
MAX_EDGE_M = 1000
RANDOM_RUNS = 100
SEED = 20261130
