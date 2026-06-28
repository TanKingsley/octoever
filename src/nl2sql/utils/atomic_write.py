"""
原子文件写入 —— 先写临时文件再 rename，防止崩溃/断电损坏数据。
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def _atomic_write(path: Path, content: str) -> None:
    """原子写入：写临时文件 → fsync → rename。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_path = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, str(path))
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, data: Any, indent: int = 2) -> None:
    """原子写入 JSON 文件：写临时文件 → fsync → rename。"""
    _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=indent))


def atomic_write_text(path: Path, text: str) -> None:
    """原子写入纯文本文件（如 .env）。"""
    _atomic_write(path, text)
