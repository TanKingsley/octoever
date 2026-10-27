"""业务说法 → 表：按库里注释确定性认表（2026-10-27）。

报障原话：「我想看下受害人里面主要有什么字段」答成了**嫌疑人**的表；
补一句「我说的是受害人那张表」又跑到查询去了。
业务说法不是表名，Python 认不出只能交给模型 —— 这个模块把"认得出"的部分拿回来。

判据全部用**真实库里的注释原文**（data/default 那五张表），
不是为通过而编的字段名：换成编的注释，这套打分就失去意义了。
"""

from __future__ import annotations

import pytest

from octoever.db.connector import TableInfo
from octoever.db.table_hint import resolve_table_by_comment


def _tables() -> list[TableInfo]:
    """五张表的精简真实注释（含互相"撞词"的那些字段）。"""
    return [
        TableInfo("case_info", [
            {"name": "case_id", "type": "BIGINT", "comment": "案件唯一主键ID"},
            {"name": "happen_time", "type": "DATETIME", "comment": "受害人被骗案发时间"},
            {"name": "victim_count", "type": "INT", "comment": "受害群众总人数"},
            {"name": "suspect_count", "type": "INT", "comment": "涉案嫌疑人总人数"},
        ], [], comment="案件主信息表"),
        TableInfo("case_suspect", [
            {"name": "suspect_id", "type": "BIGINT", "comment": "嫌疑人主键ID"},
            {"name": "name", "type": "VARCHAR", "comment": "嫌疑人真实姓名/网名"},
            {"name": "remark", "type": "TEXT", "comment": "嫌疑人外貌、线索、特征备注"},
        ], [], comment="案件涉案嫌疑人表"),
        TableInfo("case_victim", [
            {"name": "victim_id", "type": "BIGINT", "comment": "受害人自增主键"},
            {"name": "name", "type": "VARCHAR", "comment": "受害人姓名"},
            {"name": "victim_desc", "type": "TEXT", "comment": "受害人被骗完整过程描述"},
        ], [], comment="案件受害人信息表"),
        TableInfo("case_account", [
            {"name": "suspect_id", "type": "BIGINT", "comment": "归属嫌疑人ID"},
            {"name": "account_no", "type": "VARCHAR", "comment": "卡号/账号"},
        ], [], comment="涉案银行卡/支付账户表"),
        TableInfo("case_fund_flow", [
            {"name": "victim_id", "type": "BIGINT", "comment": "付款受害人ID，对公/现金场景可为空"},
            {"name": "suspect_id", "type": "BIGINT", "comment": "收款账户归属嫌疑人ID"},
        ], [], comment="涉案资金流水明细表"),
    ]


def test_business_phrasings_resolve_to_the_right_table():
    """用户的原话怎么问，就必须认成哪张表。"""
    cases = [
        # 🔴 这两条是第一版的死角：「嫌疑人」出现在 4 张表、「受害人」出现在 3 张表，
        # 按「泛词丢弃」实现会正好把它们丢掉，而且失效时不报错。
        ("我想看下嫌疑人的表有哪些字段呢", "case_suspect"),
        ("我想看下受害人里面主要有什么字段", "case_victim"),
        ("我说的是受害人那张表", "case_victim"),
        ("涉案银行卡那张表有哪些字段", "case_account"),
        ("资金流水表有哪些字段", "case_fund_flow"),
        ("嫌疑人表里都有哪些列", "case_suspect"),
    ]
    for q, want in cases:
        got, basis = resolve_table_by_comment(q, _tables())
        assert got == want, f"{q} 认成了 {got}（依据 {basis}）"
        assert basis, "定了表却没给依据 —— 出了错没人查得下去"


def test_never_guesses_when_evidence_is_ambiguous():
    """判据方向：**判不出就返回空**，⛔ 不许矮子里拔将军。

    错一张表（端出别人的字段卡）比回一屏清单糟得多 —— 用户会以为自己问对了。
    """
    cases = [
        "受害人和嫌疑人有什么关系",   # 两张表分都高、领先为 0
        "案件有多少",                 # 全是泛词，随便定一张就是错的
        "有哪几张表啊",
        "数据库里有哪些表",
        "这系统里都有啥表",
        "这些表都是干嘛的",
        "它们有哪些字段",
        "所有列返回给我看看",
        "介绍下 case_info 表",        # 裸表名不归这里管（`_pick_named_table`）
    ]
    for q in cases:
        got, basis = resolve_table_by_comment(q, _tables())
        assert got == "", f"{q} 被猜成了 {got}（依据 {basis}）"


def test_no_comments_means_no_guessing():
    """注释是这套方法的**唯一**证据来源：库没写注释 ⇒ 一个字都不猜。

    ⚠️ 这是领域相关的增强，不是通用能力 —— 换到没有 COMMENT 的客户库，
    应当安静地退回模型，而不是"回退到第一张表"。
    """
    bare = [TableInfo("t1", [{"name": "a"}], []), TableInfo("t2", [{"name": "b"}], [])]
    assert resolve_table_by_comment("嫌疑人的表有哪些字段", bare) == ("", "")


def test_acl_filtered_tables_can_never_be_picked():
    """只在这批（已过列级权限的）表里认：被裁掉的表既不会被选中，也不会出现在依据里。"""
    visible = [t for t in _tables() if t.name != "case_victim"]
    got, basis = resolve_table_by_comment("我想看下受害人里面主要有什么字段", visible)
    assert "case_victim" not in got + basis


# ═══════════════════════════════════════════════════════════
# 变异装置（`python scripts/mutate.py tests/test_table_hint.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    # 退回第一版的「泛词丢弃」⇒ 正好丢掉「嫌疑人」「受害人」这两个最需要的词
    ("H1 泛词直接丢弃（丢掉嫌疑人/受害人）", "src/octoever/db/table_hint.py",
     "def _weight(df: int) -> float:\n    if df <= _RARE_MAX:\n",
     "def _weight(df: int) -> float:\n    if df > _RARE_MAX:\n        return 0.0\n    if df <= _RARE_MAX:\n",
     "tests/test_table_hint.py::test_business_phrasings_resolve_to_the_right_table"),

    # 只看最高分、不看领先幅度 ⇒「受害人和嫌疑人有什么关系」被硬选一张
    ("H2 不看领先幅度（模糊场景也定表）", "src/octoever/db/table_hint.py",
     "    if top_score < _MIN_SCORE or top_score - second < _MIN_MARGIN:\n",
     "    if top_score < _MIN_SCORE:\n",
     "tests/test_table_hint.py::test_never_guesses_when_evidence_is_ambiguous"),

    # 注释为空时不许猜 ⇒ 变异成"随便给第一张表"
    ("H3 无注释时瞎猜一张", "src/octoever/db/table_hint.py",
     '        return "", ""      # 这个库没写注释 ⇒ 什么都不猜（⛔ 不是"回退到第一张表"）\n',
     '        return tables[0].name, "无注释瞎猜"\n',
     "tests/test_table_hint.py::test_no_comments_means_no_guessing"),
]
