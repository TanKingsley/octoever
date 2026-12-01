#!/usr/bin/env python
"""打印警情类型主数据的节点/层级/可串并/重复 behavior_key 统计。

用法：
    .venv/bin/python scripts/case_type_taxonomy_stats.py [path]
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from octoever.utils.case_type_taxonomy import load_file  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("path", nargs="?", default=None)
    args = parser.parse_args()
    tax = load_file(args.path)
    if not tax.nodes:
        print("未读到 taxonomy：文件不存在或结构为空")
        return 1
    levels = Counter(int(n["level"]) for n in tax.nodes.values())
    linkable = sum(1 for n in tax.nodes.values() if n["linkable"])
    behaviors = Counter(n["behavior_key"] for n in tax.nodes.values()
                        if n["behavior_key"])
    dup = {k: v for k, v in behaviors.items() if v > 1}
    print(f"version={tax.version}")
    print(f"nodes={len(tax.nodes)} linkable={linkable}")
    print("levels=" + ", ".join(f"L{k}:{levels[k]}" for k in sorted(levels)))
    print(f"behavior_keys={len(behaviors)} duplicate_keys={len(dup)}")
    for key, count in sorted(dup.items(), key=lambda kv: (-kv[1], kv[0]))[:20]:
        print(f"  {count:>3}  {key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
