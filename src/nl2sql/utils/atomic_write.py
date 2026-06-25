"""
原子文件写入 —— 先写临时文件再 rename，防止崩溃/断电损坏数据。
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def atomic_write_json(path: Path, data: Any, indent: int = 2) -> None:
    """原子写入 JSON 文件：写临时文件 → fsync → rename。

    在 POSIX 系统上，os.rename 是原子操作。
    临时文件与目标文件在同一目录（同文件系统保证 rename 原子性）。
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    # 临时文件：同目录 + .tmp 后缀
    tmp_fd, tmp_path = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )

    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=indent)
            f.flush()
            os.fsync(f.fileno())  # 确保数据落盘

        # 原子替换
        os.replace(tmp_path, str(path))

    except Exception:
        # 清理临时文件
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
