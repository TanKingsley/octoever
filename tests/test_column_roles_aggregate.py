"""O-9 · 列的角色（度量 / 维度 / 时间 / 标识）+ 聚合合法性闸门。

**问题形状**：校验器过去只判「列存不存在」。`SUM(case_id)`、`AVG(delete_mark)` 这类写法
**列是真的** ⇒ 一路放行、SQL 跑得通，返回一个看起来正常的数字。这比幻觉列名更危险：
幻觉会报错、会被修复；语义错的聚合**不会**。

**两层来路**（人工只在第二层）：
1. 自动推断 —— `TableInfo.columns` 本来就有 `type` / `primary_key`，`foreign_keys` 也在：
   主键、外键 ⇒ `key`；数值类型 ⇒ `measure`；日期时间 ⇒ `time`；其余 ⇒ `dimension`。
2. 人工覆盖 —— 字段标注里的 `role`，只用来纠正自动层看不出的（`delete_mark`(int) 这类）。

判据（各配必红变异，见文件末 `MUTATIONS`）：
① 自动推断的四分类正确；
② SUM/AVG 打在 `key` / `dimension` / `time` 上 ⇒ 报错；打在 `measure` 上 ⇒ 放行；
   `MAX` / `MIN` / `COUNT` 对任何类型都**不拦**；
③ 判不准的一律放行（无角色表 / 未知表 / 非裸列参数 / 多表未限定）；
④ 人工标注的 role 覆盖自动推断；
⑤ 提示词：**没标 role 的列逐字节不变**，标了才多一句；
⑥ CSV 往返带上 role，老文件（没有 role 列）照旧能导入；
⑦ 管线端到端：`SELECT SUM(id) FROM users`（id 是主键）⇒ validation 报错。
"""

from __future__ import annotations

import pytest

from tests.test_pipeline_record_flag import TENANT, env  # noqa: F401


# ═══════════════════════════════════════════════════════════
# ① 自动推断
# ═══════════════════════════════════════════════════════════

def test_classify_by_type_and_key():
    from octoever.validator.column_roles import classify
    assert classify({"name": "x", "type": "VARCHAR(64)"}) == "dimension"
    assert classify({"name": "x", "type": "decimal(10,2)"}) == "measure"
    assert classify({"name": "x", "type": "BIGINT"}) == "measure"
    assert classify({"name": "x", "type": "datetime"}) == "time"
    assert classify({"name": "x", "type": "int", "primary_key": True}) == "key"
    assert classify({"name": "x", "type": "int"}, is_fk=True) == "key"


class _T:
    def __init__(self, name, columns, fks=(), db=""):
        self.name = name
        self.db_name = db
        self.columns = columns
        self.foreign_keys = list(fks)

    @property
    def qualified_name(self):
        return f"{self.db_name}.{self.name}" if self.db_name else self.name


def _tables():
    return [_T("orders", [
        {"name": "id", "type": "int", "primary_key": True},
        {"name": "user_id", "type": "int"},
        {"name": "total", "type": "decimal(10,2)"},
        {"name": "status", "type": "varchar(16)"},
        {"name": "created_at", "type": "datetime"},
        {"name": "delete_mark", "type": "int"},
    ], fks=[{"column": "user_id", "referred_table": "users", "referred_column": "id"}])]


def _roles(overrides=None):
    from octoever.validator.column_roles import build_role_map
    return build_role_map(_tables(), overrides)


# ═══════════════════════════════════════════════════════════
# ② ③ 聚合闸门
# ═══════════════════════════════════════════════════════════

def _agg(sql, roles=None):
    from octoever.validator.sql_validator import SQLValidator
    return SQLValidator().validate_aggregates(sql, _roles() if roles is None else roles)


def test_sum_on_key_is_blocked():
    errs = _agg("SELECT SUM(id) FROM orders")
    assert errs and "不能做 SUM" in errs[0]
    errs = _agg("SELECT SUM(o.user_id) FROM orders o")   # 外键
    assert errs and "标识列" in errs[0]


def test_sum_on_dimension_and_time_is_blocked():
    assert _agg("SELECT AVG(status) FROM orders"), "维度列不许求平均"
    assert _agg("SELECT SUM(created_at) FROM orders"), "时间列不许求和"


def test_measure_and_non_summing_aggregates_pass():
    assert _agg("SELECT SUM(total) FROM orders") == []
    # MAX / MIN / COUNT 对任何类型都有意义 ⇒ ⛔ 不拦（拦了就是误伤）
    assert _agg("SELECT MAX(created_at), MIN(status), COUNT(DISTINCT id) FROM orders") == []


def test_unjudgeable_shapes_pass():
    """③ 宁漏不误：这四种形状一律放行。"""
    assert _agg("SELECT SUM(id) FROM orders", roles={}) == [], "没有角色表 ⇒ 关闸"
    assert _agg("SELECT SUM(total + 1) FROM orders") == [], "参数不是裸列"
    assert _agg("SELECT SUM(delete_mark) FROM orders") == [], "自动层判它是度量 ⇒ 放行（要拦得靠人工标注）"
    assert _agg("SELECT SUM(id) FROM orders o JOIN users u ON u.id = o.user_id") == [], \
        "单表限定写全了才判；未限定的多表判不准就不判"


def test_validate_integrates_roles():
    """`validate()` 不传角色表 ⇒ 与历史逐字节一致；传了才拦。"""
    from octoever.validator.sql_validator import SQLValidator
    v = SQLValidator()
    cols = {"orders": {"id", "total"}}
    assert v.validate("SELECT SUM(id) FROM orders", {"orders"}, cols).is_valid
    bad = v.validate("SELECT SUM(id) FROM orders", {"orders"}, cols, column_roles=_roles())
    assert not bad.is_valid and "不能做 SUM" in bad.errors[0]


# ═══════════════════════════════════════════════════════════
# ④ 人工覆盖
# ═══════════════════════════════════════════════════════════

def test_annotation_role_overrides_inference():
    overrides = {"orders": {"delete_mark": {"role": "dimension"},
                            "total": {"role": "dimension"}}}
    roles = _roles(overrides)
    assert roles["orders"]["delete_mark"] == "dimension"
    assert _agg("SELECT SUM(delete_mark) FROM orders", roles=roles), "人工标成维度就该拦"
    assert _agg("SELECT SUM(total) FROM orders", roles=roles), "人工把度量标成维度也要拦"


def test_override_never_creates_unknown_entries():
    """只覆盖已存在的表/列 —— 否则等于把被 ACL 裁掉的列名带回来。"""
    roles = _roles({"ghost_table": {"x": {"role": "key"}},
                    "orders": {"ghost_col": {"role": "key"}}})
    assert "ghost_table" not in roles
    assert "ghost_col" not in roles["orders"]


# ═══════════════════════════════════════════════════════════
# ⑤⑥ 提示词与 CSV
# ═══════════════════════════════════════════════════════════

def test_prompt_block_unchanged_without_role(tmp_path, monkeypatch):
    """⑤ 没标 role ⇒ 提示词逐字节不变（全平台改一个字 = 所有空间缓存一起失效）。"""
    import types

    from octoever.utils import column_annotations as CA

    monkeypatch.setattr(CA, "settings", types.SimpleNamespace(project_root=tmp_path))
    store = CA.ColumnAnnotationStore("t_prompt_roles")
    store.set_column("orders", "total", {"description": "订单金额"})
    before = store.prompt_block()
    assert "订单金额" in before and "可度量" not in before

    store.set_column("orders", "total", {"description": "订单金额", "role": "measure"})
    with_role = store.prompt_block()
    assert "可度量" in with_role
    assert with_role.replace("；可度量（可 SUM / AVG）", "") == before, \
        "只许多出角色提示这一句，别的一个字节都不许变"


def test_csv_roundtrip_with_role():
    from octoever.utils.column_annotations import export_csv_text, parse_import_csv

    cfg = {"orders": {"total": {"description": "金额", "role": "measure"}}}
    text = export_csv_text(cfg)
    assert "role" in text.splitlines()[0]
    rows, errors = parse_import_csv(text)
    assert not errors
    assert rows[0]["record"]["role"] == "measure"


def test_csv_without_role_column_still_imports():
    """老文件没有 role 列 ⇒ 当「自动」，⛔ 不许报错，也不许写进一条空 role。"""
    from octoever.utils.column_annotations import normalize_record, parse_import_csv

    rows, errors = parse_import_csv("table,column,description\norders,total,金额\n")
    assert not errors
    assert rows[0]["table"] == "orders" and rows[0]["column"] == "total"
    rec = normalize_record(rows[0]["record"])
    assert "role" not in rec and rec["description"] == "金额"


# ═══════════════════════════════════════════════════════════
# ⑦ 管线端到端
# ═══════════════════════════════════════════════════════════

class _SumIdEngine:
    mode = "direct"
    model = "sum-id"

    async def generate_sql(self, **_kw):
        from octoever.llm.base import GenerationResult
        return GenerationResult(sql="SELECT SUM(id) FROM users", explanation="",
                                raw_response="", tokens_used=1, model="sum-id")

    async def fix_sql(self, sql, error_message, schema_prompt, on_chunk=None):
        from octoever.llm.base import GenerationResult
        return GenerationResult(sql=sql, tokens_used=1, model="sum-id")

    async def explain_sql(self, sql, schema_prompt):  # pragma: no cover
        return ""


@pytest.mark.asyncio
async def test_pipeline_blocks_sum_on_primary_key(env, monkeypatch):  # noqa: F811
    """⑦ 端到端：主键求和 ⇒ 校验失败（而不是悄悄执行出一个数字）。"""
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest

    monkeypatch.setattr(P, "get_engine", lambda *a, **k: _SumIdEngine())
    monkeypatch.setattr(P.settings, "sql_gen_candidates", 1)

    events: list[dict] = []
    data = await P.run_pipeline(
        NLQueryRequest(question="用户 id 加起来是多少", execute=False), "rid-o9",
        tenant_id=TENANT, username="alice", record=False, on_event=events.append)

    msgs = " ".join(data.get("validation_errors") or [])
    assert "不能做 SUM" in msgs, f"主键求和不该放行，实际: {msgs!r}"
    # 真的没执行（execute=False 本来就跳过执行，这里看的是「没被当成合法 SQL」）
    val = [e for e in events if e.get("stage") == "validation"]
    assert val and val[-1]["status"] == "fail"


# ═══════════════════════════════════════════════════════════
# 变异清单（`scripts/mutate.py` 只跑「判据自带 MUTATIONS」的文件）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("A1 聚合闸门不看角色（SUM(主键) 照放，语义错聚合回到静默）",
     "src/octoever/validator/sql_validator.py",
     "                if role not in (\"key\", \"dimension\", \"time\"):\n",
     "                if True:  # 变异：不看角色\n",
     "tests/test_column_roles_aggregate.py::test_sum_on_key_is_blocked"),

    ("A2 管线不把角色表交给校验器（收集了没接线，端到端仍放行）",
     "src/octoever/api/pipeline.py",
     "                                         unknown_tables=schema_unknown_tables,\n"
     "                                         column_roles=schema_column_roles)\n"
     "                       for r in candidate_results]\n",
     "                                         unknown_tables=schema_unknown_tables)\n"
     "                       for r in candidate_results]\n",
     "tests/test_column_roles_aggregate.py::test_pipeline_blocks_sum_on_primary_key"),

    ("A3 人工标注覆盖不上（自动层把 delete_mark 当度量，永远拦不住）",
     "src/octoever/validator/column_roles.py",
     "            if role in ROLE_LABELS and key in target:\n",
     "            if False:  # 变异：不覆盖\n",
     "tests/test_column_roles_aggregate.py::test_annotation_role_overrides_inference"),

    ("A4 提示词忽略角色（标了也不告诉模型）",
     "src/octoever/utils/column_annotations.py",
     "                hint = ROLE_HINTS.get(rec.get(\"role\") or \"\")\n",
     "                hint = \"\"  # 变异：不进提示词\n",
     "tests/test_column_roles_aggregate.py::test_prompt_block_unchanged_without_role"),
]
