"""O-16 · 修复路径的「缩表」对带围栏的原始输出永远失败（纯成本项）。

**问题形状**：`_build_fix_schema` 用 `get_referenced_tables(sql)` 决定带哪几张表的 DDL。
入参是**模型原始输出**经 `_extract_sql` 之后的结果，形状可能是
`'SELECT * FROM orders\\n```'` —— 围栏残留在**尾部**：

    `_extract_sql` 的「按行收集」分支里 `started` 是粘性的。模型输出
    「前面一句说明 + ```sql + `--` 注释开头 + SELECT …」时，代码块正则那条路因为
    `_looks_like_sql("-- 注释…")` 为假而放弃，落到按行收集：首行说明与 ```sql 被跳过，
    **尾部那条 ``` 却被一起收进来**。

`get_referenced_tables` 内部不清洗 ⇒ `sqlglot.parse` 失败 ⇒ 返回 `[]` ⇒ `relevant` 为空
⇒ 回退**完整 `schema_prompt`**。设计里「~10k → ~2-3k」的缩表**从未生效**，每次修复多烧
几倍 token。⚠️ 不影响正确性（回退是 fail-safe），所以以前只有日志里一串 warning。

判据（各配必红变异，见文件末 `MUTATIONS`）：
① `_strip_sql_fence` 四种形状：纯围栏 / 只剩尾围栏 / 干净 / 空；且**不碰内部反引号**
   （MySQL 的标识符 `` `orders` `` 必须原样留下）；
② 带尾围栏的 SQL ⇒ 缩表生效：不再是 fallback，且结果里含被引用的表；
③ 解析不了的真垃圾 ⇒ **仍然**回退 fallback（顺手改掉 fail-safe 才是更大的事故）。
"""

from __future__ import annotations

import pytest

from tests.test_pipeline_record_flag import TENANT, env  # noqa: F401

FALLBACK = "---- FALLBACK: 完整 schema_prompt（含语义/文档/样例行）----"


def _strip(sql):
    from octoever.api.pipeline import _strip_sql_fence
    return _strip_sql_fence(sql)


# ═══════════════════════════════════════════════════════════
# ① 剥围栏本身
# ═══════════════════════════════════════════════════════════

def test_strip_fence_shapes():
    assert _strip("```sql\nSELECT * FROM orders\n```") == "SELECT * FROM orders"
    assert _strip("SELECT * FROM orders\n```") == "SELECT * FROM orders", \
        "O-16 的实测形状：尾部残留围栏（开头那条在按行收集时已被跳过）"
    assert _strip("SELECT * FROM orders") == "SELECT * FROM orders"
    assert _strip("") == ""
    assert _strip(None) == ""


def test_strip_fence_keeps_internal_backticks():
    """MySQL 的表/列标识符是反引号包裹的 —— 剥围栏⛔ 不能顺手吃掉它们。"""
    assert _strip("SELECT `id` FROM `orders`") == "SELECT `id` FROM `orders`"
    assert _strip("```\nSELECT `id` FROM `orders`\n```") == "SELECT `id` FROM `orders`"


# ═══════════════════════════════════════════════════════════
# ② ③ 缩表与回退
# ═══════════════════════════════════════════════════════════

def test_fenced_sql_still_shrinks(env):  # noqa: F811
    """判据②：带尾围栏 ⇒ 只带被引用表的 DDL，而不是整份 schema_prompt。"""
    from octoever.api import pipeline as P

    out = P._build_fix_schema("SELECT * FROM orders\n```", TENANT, FALLBACK)
    assert out != FALLBACK, "尾围栏让表名提取失败 ⇒ 缩表从未生效（O-16 的原始缺陷）"
    assert "orders" in out.lower(), "被引用的表必须在精简 schema 里"


def test_clean_sql_still_shrinks(env):  # noqa: F811
    """对照组：这条本来就通 —— 保证上面那条红的是「围栏」而不是别的东西。"""
    from octoever.api import pipeline as P

    out = P._build_fix_schema("SELECT * FROM orders", TENANT, FALLBACK)
    assert out != FALLBACK
    assert "orders" in out.lower()


def test_unparseable_sql_falls_back(env):  # noqa: F811
    """判据③：真解析不了 ⇒ 仍然回退完整 schema（fail-safe 不许被顺手改掉）。"""
    from octoever.api import pipeline as P

    assert P._build_fix_schema("这不是 SQL，也不是围栏残留", TENANT, FALLBACK) == FALLBACK


# ═══════════════════════════════════════════════════════════
# 变异清单（`scripts/mutate.py` 只跑「判据自带 MUTATIONS」的文件）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("F1 调用点不剥围栏（O-16 原样：缩表永远回退整份 schema）",
     "src/octoever/api/pipeline.py",
     "        refs = set(get_validator().get_referenced_tables(_strip_sql_fence(sql)))\n",
     "        refs = set(get_validator().get_referenced_tables(sql))\n",
     "tests/test_repair_schema_fence.py::test_fenced_sql_still_shrinks"),

    ("F2 只剥开头那条围栏（O-16 的真实形状是尾围栏）",
     "src/octoever/api/pipeline.py",
     "    s = re.sub(r\"\\s*```\\s*$\", \"\", s)\n",
     "    s = s  # 变异：只剥开头\n",
     "tests/test_repair_schema_fence.py::test_fenced_sql_still_shrinks"),

    ("F3 解析不了也硬返回（fail-safe 被改掉 ⇒ 修复提示词变空）",
     "src/octoever/api/pipeline.py",
     "    if not lines:\n        return fallback\n",
     "    if not lines:\n        return \"\"  # 变异：不回退\n",
     "tests/test_repair_schema_fence.py::test_unparseable_sql_falls_back"),
]
