"""Shared source paths and deterministic evidence helpers."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def project_imports():
    for relative in ("nodes/control/python", "nodes/data/python", "nodes/workers/public/python"):
        sys.path.insert(0, str(ROOT / relative))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save(path: Path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
