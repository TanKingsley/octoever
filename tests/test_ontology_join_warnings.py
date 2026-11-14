"""本体增强（实验）：已知关联键 → SQL 校验只**提醒**，⛔ 不拒绝。

为什么是提醒而不是错误：本体记的是「推荐关联键」，SQL 完全可能刻意用其它键
（时间区间、区间连接、多键连接）。判错会误杀合法查询，并把「本体」从一个建议
变成硬约束 —— 那是产品口径的改变，超出这一步的范围。

判据三条：

1. 表都在 SQL 里、ON 用的不是本体记录的键 ⇒ 出一条提醒，但 `is_valid` **仍为真**。
2. ON 用了本体键 / 只引用了一张表 / ON 没有限定列 ⇒ 不提醒（宁可不提示也不误报）。
3. 关闭本体（`relations=None`）⇒ warnings 恒空；pipeline 也**不把** join_paths 传进校验。
"""
from __future__ import annotations

import pytest

from octoever.semantic.store import Relation
from octoever.validator.sql_validator import SQLValidator

REL = Relation(id="r1", from_col="case_info.case_id", to_col="case_fund_flow.case_id")


def _v(sql: str, relations=None):
    return SQLValidator().validate(sql, relations=relations)


# ═══════════════════════════════════════════════════════════
#  1. 提醒命中：键不对 ⇒ 有提醒、但**依然合法**
# ═══════════════════════════════════════════════════════════

def test_wrong_join_key_warns_but_stays_valid():
    v = _v("SELECT ci.name FROM case_info ci "
           "JOIN case_fund_flow f ON ci.id = f.id", [REL])
    assert v.is_valid, "关联键提醒不该把 SQL 判成非法 —— 本体只是建议"
    assert len(v.warnings) == 1
    msg = v.warnings[0]
    assert "case_info" in msg and "case_fund_flow" in msg
    assert "case_id" in msg, "提醒里必须写出本体建议的键，否则用户不知道该改什么"


def test_correct_join_key_does_not_warn():
    v = _v("SELECT ci.name FROM case_info ci "
           "JOIN case_fund_flow f ON ci.case_id = f.case_id", [REL])
    assert v.is_valid and v.warnings == []


def test_one_endpoint_key_is_enough_to_suppress_warning():
    """只要 ON 里出现了本体键的任一端，就当它在用这条关联。

    宁可漏报：另一端可能经别名/表达式包了一层（`f.case_id + 0`），
    按单端判定能避免这种形状被误报成「没用本体键」。
    """
    v = _v("SELECT 1 FROM case_info ci "
           "JOIN case_fund_flow f ON f.case_id = ci.other_id", [REL])
    assert v.warnings == []


# ═══════════════════════════════════════════════════════════
#  2. 不该提醒的形状
# ═══════════════════════════════════════════════════════════

def test_relation_table_not_referenced_does_not_warn():
    v = _v("SELECT * FROM case_info ci JOIN case_victim v ON ci.id = v.id", [REL])
    assert v.warnings == []


def test_unqualified_on_columns_do_not_warn():
    """ON 里没有限定列 ⇒ 判断不了用了哪张表的列 ⇒ 静默（不误报）。"""
    v = _v("SELECT 1 FROM case_info JOIN case_fund_flow ON id = id", [REL])
    assert v.warnings == []


def test_malformed_relation_is_skipped():
    bad = Relation(id="bad", from_col="case_id", to_col="case_id")
    v = _v("SELECT 1 FROM case_info ci JOIN case_fund_flow f ON ci.id = f.id", [bad])
    assert v.warnings == []


def test_off_mode_has_no_warnings():
    """关闭本体：不传 relations ⇒ warnings 恒空（结果对象与历史逐字节一致）。"""
    v = _v("SELECT 1 FROM case_info ci JOIN case_fund_flow f ON ci.id = f.id")
    assert v.warnings == []


# ═══════════════════════════════════════════════════════════
#  3. 流水线接线：join_paths 只在开关打开时进校验
# ═══════════════════════════════════════════════════════════

from tests.test_pipeline_record_flag import env as record_flag_env  # noqa: E402,F401

TENANT = "t_record"


@pytest.mark.asyncio
async def test_pipeline_passes_join_paths_only_when_ontology_on(record_flag_env, monkeypatch):
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest
    from octoever.semantic.ontology import OntologyContext
    from octoever.semantic.resolver import ResolveResult
    from octoever.validator.sql_validator import SQLValidator

    seen: list = []
    _orig = SQLValidator.validate

    def _spy(self, sql, *a, **kw):
        seen.append(kw.get("relations"))
        return _orig(self, sql, *a, **kw)

    monkeypatch.setattr(SQLValidator, "validate", _spy)

    def _fake_resolve(self, question):
        return ResolveResult(context=OntologyContext(join_paths=[REL]))

    monkeypatch.setattr(
        "octoever.semantic.resolver.SemanticResolver.resolve", _fake_resolve)

    await P.run_pipeline(
        NLQueryRequest(question="查询所有用户", use_ontology=True), "rid-onto-rel",
        tenant_id=TENANT, username="alice")
    assert seen, "Step 6 压根没走到 —— 前置不成立"
    assert seen[0] == [REL], "开关打开却没把 join_paths 送进校验 —— 关联提醒永远不触发"

    seen.clear()
    await P.run_pipeline(
        NLQueryRequest(question="查询所有用户"), "rid-off-rel",
        tenant_id=TENANT, username="alice")
    assert seen, "Step 6 压根没走到 —— 对照组不成立"
    assert all(r is None for r in seen), (
        "关闭开关仍把 join_paths 传进校验 ⇒ 存量校验多出提醒")


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_ontology_join_warnings.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ('J1 关联提醒被塞进 errors ⇒ 提醒变成拒答（本体成了硬约束）',
     "src/octoever/validator/sql_validator.py",
     "        warnings = self.validate_joins(sql, relations) if relations else []",
     "        errors.extend(self.validate_joins(sql, relations) if relations else [])",
     "tests/test_ontology_join_warnings.py::test_wrong_join_key_warns_but_stays_valid"),

    ('J2 键对了也提醒 ⇒ 每次都喊，提醒失去判别力',
     "src/octoever/validator/sql_validator.py",
     "                if (at, ac) in on_pairs or (bt, bc) in on_pairs:\n                    continue",
     "                if False:\n                    continue",
     "tests/test_ontology_join_warnings.py::test_correct_join_key_does_not_warn"),

    ('J3 流水线漏传 join_paths ⇒ 提醒永远不会触发（静默失效）',
     "src/octoever/api/pipeline.py",
     "                                         relations=ontology_relations or None)\n"
     "                       for r in candidate_results]",
     "                                         relations=None)\n"
     "                       for r in candidate_results]",
     "tests/test_ontology_join_warnings.py::test_pipeline_passes_join_paths_only_when_ontology_on"),

    ('J4 关闭开关也传 join_paths ⇒ 存量校验被改动',
     "src/octoever/api/pipeline.py",
     "        if use_ontology and resolve_result.context is not None:",
     "        if resolve_result.context is not None:",
     "tests/test_ontology_join_warnings.py::test_pipeline_passes_join_paths_only_when_ontology_on"),
]
