#!/usr/bin/env python
"""B4 零硬编码闸门：演示库表名**只许**出现在领域包文件里。

## 为什么需要它

研判图谱的词表/体检是配置驱动的，但「演示库表名」一旦写回 `entity_graph/` 的代码
（比如有人在 `gates.py` 里加一条 `if table == "case_info"`），换一个客户库时那段逻辑
**不会报错，只是永远不生效**——而单测仍然全绿（演示库里那张表一直存在）。

## 判定口径

- 扫描 `src/octoever/entity_graph/` 下除领域包文件（`domain_pack.py` / `*_pack.py`）
  以外的全部 `.py`；
- 只看**会执行的字符串字面量**（AST `Constant`），**跳过 docstring**：
  文档里提到表名是给人看的，不构成运行时耦合；
- 表名清单 `DEMO_TABLES` 在本脚本里维护（⛔ 不从 `domain_pack` 反导：
  闸门若依赖被检对象，改错包文件时两边一起漂，闸门就是装饰）。

    python scripts/check_no_hardcoded_tables.py [--root DIR]

零命中 ⇒ 退出 0；否则逐条打印 `文件:行号: 表名` 并退出 1。
"""

from __future__ import annotations

import argparse
import ast
import pathlib
import re
import sys

#: 演示库 / 演示口径会出现的表名。新增演示表时同步这里（这是闸门的**定义**，
#: 不是从代码里抄来的清单 —— 抄来的清单抓不到它自己）。
DEMO_TABLES = (
    # 公安演示库（`anti_fraud_case`）
    "case_bank_card",
    "case_call_record",
    "case_device",
    "case_evidence",
    "case_freeze_record",
    "case_info",
    "case_region",
    "case_report",
    "case_suspect",
    "case_suspect_relation",
    "case_transfer_chain",
    "case_type_dict",
    "case_victim",
    "seed_meta",
    "sys_user",
    # 金融演示库（`demo_finance`，E1b）—— 加这个域时**必须**同时把 `finance_pack.py`
    # 排除掉：包文件就是表名的合法住所，加进清单却忘了排除 ⇒ 闸门变成恒红。
    "fin_account",
    "fin_branch",
    "fin_card",
    "fin_channel_dict",
    "fin_customer",
    "fin_device",
    "fin_device_login",
    "fin_holding",
    "fin_merchant",
    "fin_product",
    "fin_risk_event",
    "fin_txn",
)

#: 允许出现表名的文件：领域包本身（`primary_tables` / `dict_bindings`）。
#: 每个领域一个 `*_pack.py`（E1b 起）—— 按名字豁免，⛔ 按目录豁免（那样同一个目录里的
#: 逻辑模块也会一起被放过）。
ALLOWED_SUFFIXES = ("_pack.py",)
ALLOWED_NAMES = frozenset({"domain_pack.py"})


def _is_pack_file(name: str) -> bool:
    return name in ALLOWED_NAMES or name.endswith(ALLOWED_SUFFIXES)

SCAN_DIR = pathlib.Path("src/octoever/entity_graph")


def _table_re(name: str) -> re.Pattern[str]:
    # 两侧都不许接标识符字符：`case_info_x` / `my_case_info` 不算命中。
    return re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])")


_TABLE_RES = [(name, _table_re(name)) for name in DEMO_TABLES]


def _docstrings(tree: ast.AST) -> set[int]:
    """模块/类/函数第一条语句若是字符串，记下它的 id —— 那些不算「代码里的表名」。"""
    marks: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list) or not body:
            continue
        first = body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                and isinstance(first.value.value, str):
            marks.add(id(first.value))
    return marks


def scan_file(path: pathlib.Path) -> list[tuple[int, str, str]]:
    """返回 `[(行号, 表名, 片段)]`。语法错误 ⇒ 直接抛（闸门不许静默跳过文件）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    skip = _docstrings(tree)
    hits: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if id(node) in skip:
            continue
        for name, pattern in _TABLE_RES:
            if pattern.search(node.value):
                snippet = node.value.strip().replace("\n", " ")[:60]
                hits.append((node.lineno, name, snippet))
    return hits


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="演示库表名零硬编码闸门")
    ap.add_argument("--root", default=".", help="仓库根目录（默认当前目录）")
    args = ap.parse_args(argv)

    root = pathlib.Path(args.root).resolve()
    base = root / SCAN_DIR
    if not base.is_dir():
        print(f"❌ 找不到目录：{base}", file=sys.stderr)
        return 2

    bad = 0
    for path in sorted(base.rglob("*.py")):
        if _is_pack_file(path.name):
            continue
        try:
            hits = scan_file(path)
        except SyntaxError as e:
            print(f"❌ {path}: 解析失败（{e}）—— 闸门不许跳过一个读不懂的文件",
                  file=sys.stderr)
            return 2
        for line, name, snippet in hits:
            rel = path.relative_to(root)
            print(f"{rel}:{line}: 演示表名 `{name}` 出现在代码字符串里：{snippet}")
            bad += 1

    if bad:
        print(f"\n❌ 共 {bad} 处。表名只许写在 `{SCAN_DIR}/domain_pack.py` 或"
              " `*_pack.py` 里（代码里要用请通过 `active_pack().primary_tables` /"
              " `dict_bindings` 读）。",
              file=sys.stderr)
        return 1
    print(f"✅ 零硬编码：{base.relative_to(root)} 下除领域包文件外没有演示表名。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
