"""`semantic/ai_draft.py`：把模型产出变成**可校验**的草稿。纯函数，不连模型、不连库。

判据（每条都对应一个真实失败方式）：
- 模型爱套 ```json 围栏 / 前后加解释 ⇒ 解析必须容忍，但**解析不出 JSON 就拒收**；
- 模型会编表和列 ⇒ 表不在目录 / 列不属于该表，**整份拒收**；
- SQL 型必须过 `sql_metric.validate`（只读、无注释、表在目录里）；
- 表型 `expr` 允许用 `default_table` 的别名限定（`orders o` → `o.amount`）；
- schema 被截断必须**显式回传** `truncated`，⛔ 不能悄悄只给一部分表。
"""
from types import SimpleNamespace

import pytest

from octoever.semantic.ai_draft import (
    DraftError, parse_draft_json, schema_context, select_relevant_tables,
    validate_draft,
)


def col(name, type_="varchar(64)", pk=False, comment=""):
    return {"name": name, "type": type_, "primary_key": pk, "comment": comment}


def table(name, cols, comment="", fks=()):
    return SimpleNamespace(
        name=name, qualified_name=name, db_name="", comment=comment,
        columns=cols, foreign_keys=list(fks))


ORDERS = table("orders", [
    col("id", "int", True), col("amount", "decimal"),
    col("created_at", "datetime"), col("region", "varchar"),
], comment="订单主表")
PEOPLE = table("people", [
    col("id", "int", True), col("order_id", "int"), col("name", "varchar"),
])
TABLES = [ORDERS, PEOPLE]


# ── 解析 ──────────────────────────────────────────────────────

def test_parse_tolerates_fences_and_chatter():
    text = '好的，草稿如下：\n```json\n{"name": "GMV", "expr": "SUM(amount)"}\n```\n请核对。'
    assert parse_draft_json(text)["name"] == "GMV"


def test_parse_rejects_non_json():
    with pytest.raises(DraftError):
        parse_draft_json("抱歉，我无法完成")


def test_parse_array_of_one_object_is_tolerated():
    # 模型有时把对象包成数组；只要里面就是我们要的那个对象，就取它。
    assert parse_draft_json('[{"name": "GMV"}]')["name"] == "GMV"


def test_parse_rejects_json_that_is_not_an_object():
    with pytest.raises(DraftError):
        parse_draft_json('"GMV"')


# ── 指标：表型 ────────────────────────────────────────────────

def test_table_metric_ok():
    draft, warnings = validate_draft({
        "name": "订单总额", "definition": "已支付订单金额合计",
        "source_kind": "table", "default_table": "orders",
        "expr": "SUM(amount)",
    }, TABLES)
    assert draft["expr"] == "SUM(amount)"
    assert draft["default_table"] == "orders"
    assert warnings == []


def test_table_metric_accepts_alias_qualifier():
    draft, _ = validate_draft({
        "name": "下单人数", "definition": "去重下单人数",
        "default_table": "orders o", "expr": "COUNT(DISTINCT o.id)",
    }, TABLES)
    assert draft["default_table"] == "orders o"


def test_table_metric_rejects_unknown_column():
    with pytest.raises(DraftError, match="列/标识符"):
        validate_draft({
            "name": "X", "definition": "d", "source_kind": "table",
            "default_table": "orders", "expr": "SUM(total_price)",
        }, TABLES)


def test_table_metric_rejects_unknown_table():
    with pytest.raises(DraftError, match="不在当前数据源的可见表里"):
        validate_draft({
            "name": "X", "definition": "d", "source_kind": "table",
            "default_table": "payments", "expr": "SUM(amount)",
        }, TABLES)


def test_table_metric_rejects_bad_syntax():
    with pytest.raises(DraftError, match="语法解析失败"):
        validate_draft({
            "name": "X", "definition": "d", "source_kind": "table",
            "default_table": "orders", "expr": "SUM(amount",
        }, TABLES)


def test_table_metric_requires_expr():
    with pytest.raises(DraftError, match="表达式"):
        validate_draft({
            "name": "X", "definition": "d", "source_kind": "table",
            "default_table": "orders", "expr": "",
        }, TABLES)


def test_metric_requires_name():
    with pytest.raises(DraftError, match="名称"):
        validate_draft({"expr": "SUM(amount)", "default_table": "orders"}, TABLES)


def test_no_tables_rejected():
    with pytest.raises(DraftError, match="没有可用表"):
        validate_draft({
            "name": "X", "source_kind": "table",
            "default_table": "orders", "expr": "SUM(amount)",
        }, [])


# ── 指标：SQL 型 ─────────────────────────────────────────────

def test_sql_metric_ok_and_normalized():
    sql = ("SELECT o.region, SUM(o.amount) AS total FROM orders o "
           "JOIN people p ON p.order_id = o.id GROUP BY o.region")
    draft, _ = validate_draft({
        "name": "分区成交额", "definition": "按地区汇总",
        "source_kind": "sql", "sql_text": sql,
        "default_table": "ignored", "expr": "ignored",
    }, TABLES)
    assert draft["source_kind"] == "sql"
    assert "SELECT" in draft["sql_text"]
    assert "default_table" not in draft and "expr" not in draft


def test_source_kind_inferred_from_sql_text():
    draft, _ = validate_draft({
        "name": "X", "definition": "d",
        "sql_text": "SELECT SUM(amount) FROM orders",
    }, TABLES)
    assert draft["source_kind"] == "sql"


def test_sql_metric_rejects_write():
    with pytest.raises(DraftError, match="不合规"):
        validate_draft({
            "name": "X", "definition": "d", "source_kind": "sql",
            "sql_text": "DELETE FROM orders",
        }, TABLES)


def test_sql_metric_rejects_unknown_table():
    with pytest.raises(DraftError, match="不合规"):
        validate_draft({
            "name": "X", "definition": "d", "source_kind": "sql",
            "sql_text": "SELECT * FROM payments",
        }, TABLES)


def test_sql_metric_requires_sql_text():
    with pytest.raises(DraftError, match="SQL 语句"):
        validate_draft({
            "name": "X", "definition": "d", "source_kind": "sql", "sql_text": "",
        }, TABLES)


# ── 术语 ─────────────────────────────────────────────────────

def test_term_ok():
    draft, warnings = validate_draft({
        "name": "大额订单", "definition": "金额超过 1 万元的订单",
        "aliases": ["大单"], "sql_fragment": "orders.amount > 10000",
    }, TABLES, kind="term")
    assert draft["definition"].startswith("金额")
    assert warnings == []


def test_term_requires_definition():
    with pytest.raises(DraftError, match="定义"):
        validate_draft({"name": "大额订单", "definition": ""}, TABLES, kind="term")


def test_term_fragment_drops_fullwidth_parenthetical_prose():
    draft, warnings = validate_draft({
        "name": "大额订单", "definition": "d",
        "sql_fragment": "orders.amount > 10000（大额订单）",
    }, TABLES, kind="term")
    assert draft["sql_fragment"] == "orders.amount > 10000"
    assert any("全角括号" in w for w in warnings)


def test_term_fragment_with_chinese_sentence_is_rejected():
    with pytest.raises(DraftError, match="中文说明文字"):
        validate_draft({
            "name": "大额订单", "definition": "d",
            "sql_fragment": "orders.amount > 10000，即大额订单",
        }, TABLES, kind="term")


def test_term_fragment_keeps_chinese_string_literal():
    draft, warnings = validate_draft({
        "name": "在逃人员", "definition": "d",
        "sql_fragment": "people.name = '在逃'",
    }, TABLES, kind="term")
    assert draft["sql_fragment"] == "people.name = '在逃'"
    assert warnings == []


def test_chinese_identifier_warns_but_is_kept():
    cn = table("案件信息", [col("涉案金额", "decimal")])
    draft, warnings = validate_draft({
        "name": "涉案金额", "definition": "d",
        "sql_fragment": "案件信息.涉案金额 > 10000",
    }, [cn], kind="term")
    assert "涉案金额" in draft["sql_fragment"]
    assert any("含中文" in w for w in warnings)


def test_fragment_rejects_unknown_column():
    with pytest.raises(DraftError, match="没有列"):
        validate_draft({
            "name": "X", "definition": "d",
            "sql_fragment": "orders.total_price > 1",
        }, TABLES, kind="term")


def test_fragment_rejects_unqualified_unknown_column():
    # 正则只看 `表.列`；裸列名是"编字段"最容易漏的形态 ⇒ 必须走 AST 检查。
    with pytest.raises(DraftError, match="没有列"):
        validate_draft({
            "name": "X", "definition": "d", "sql_fragment": "total_price > 1",
        }, TABLES, kind="term")


def test_fragment_allows_unqualified_known_column():
    draft, _ = validate_draft({
        "name": "X", "definition": "d", "sql_fragment": "amount > 1",
    }, TABLES, kind="term")
    assert draft["sql_fragment"] == "amount > 1"


def test_unqualified_column_checked_against_union_of_tables():
    # order_id 只在 people 里，但本次 schema 有多张表 ⇒ 并集里有它，放行
    draft, _ = validate_draft({
        "name": "X", "definition": "d", "sql_fragment": "order_id > 0",
    }, TABLES, kind="term")
    assert "order_id" in draft["sql_fragment"]


def test_full_select_rejects_unknown_column():
    with pytest.raises(DraftError, match="没有列"):
        validate_draft({
            "name": "X", "definition": "d",
            "sql_fragment": "SELECT total_price FROM orders",
        }, TABLES, kind="term")


def test_full_select_allows_select_alias_and_cte():
    draft, _ = validate_draft({
        "name": "X", "definition": "d",
        "sql_fragment": "SELECT SUM(amount) AS total FROM orders ORDER BY total",
    }, TABLES, kind="term")
    assert "total" in draft["sql_fragment"]

    draft2, _ = validate_draft({
        "name": "X", "definition": "d",
        "sql_fragment": "WITH x AS (SELECT amount AS amt FROM orders) SELECT amt FROM x",
    }, TABLES, kind="term")
    assert draft2["sql_fragment"].upper().startswith("WITH")


def test_full_select_allows_derived_table_alias():
    draft, _ = validate_draft({
        "name": "X", "definition": "d",
        "sql_fragment": "SELECT * FROM (SELECT amount FROM orders) t WHERE t.amount > 0",
    }, TABLES, kind="term")
    assert "t.amount" in draft["sql_fragment"]


def test_sql_metric_rejects_unknown_column():
    with pytest.raises(DraftError, match="没有列"):
        validate_draft({
            "name": "X", "definition": "d", "source_kind": "sql",
            "sql_text": "SELECT total_price FROM orders",
        }, TABLES)


def test_fragment_rejects_unknown_table_in_subquery():
    # 条件片段里的子查询也得验表：`_PAIR_RE` 看不到裸表名，必须单独检查 FROM/JOIN。
    with pytest.raises(DraftError, match="schema 之外的表"):
        validate_draft({
            "name": "X", "definition": "d",
            "sql_fragment": "id IN (SELECT order_id FROM payments)",
        }, TABLES, kind="term")


def test_fragment_allows_known_table_in_subquery():
    draft, _ = validate_draft({
        "name": "X", "definition": "d",
        "sql_fragment": "id IN (SELECT order_id FROM people)",
    }, TABLES, kind="term")
    assert "people" in draft["sql_fragment"]


def test_fragment_alias_columns_are_checked():
    draft, _ = validate_draft({
        "name": "X", "definition": "d",
        "sql_fragment": "FROM orders o WHERE o.amount > 0",
    }, TABLES, kind="term")
    assert "o.amount" in draft["sql_fragment"]

    with pytest.raises(DraftError, match="没有列"):
        validate_draft({
            "name": "X", "definition": "d",
            "sql_fragment": "FROM orders o WHERE o.nope > 0",
        }, TABLES, kind="term")


def test_metric_expr_strips_comment_and_trailing_chinese():
    draft, warnings = validate_draft({
        "name": "金额", "definition": "d", "source_kind": "table",
        "default_table": "orders", "expr": "SUM(amount) -- 总金额",
    }, TABLES)
    assert draft["expr"] == "SUM(amount)"
    assert any("注释" in w for w in warnings)

    draft2, warnings2 = validate_draft({
        "name": "金额", "definition": "d", "source_kind": "table",
        "default_table": "orders", "expr": "SUM(amount) 总金额",
    }, TABLES)
    assert draft2["expr"] == "SUM(amount)"
    assert any("末尾" in w for w in warnings2)


def test_metric_expr_with_chinese_sentence_is_rejected():
    with pytest.raises(DraftError, match="中文说明文字"):
        validate_draft({
            "name": "金额", "definition": "d", "source_kind": "table",
            "default_table": "orders", "expr": "SUM(amount)；即总金额",
        }, TABLES)


def test_term_fragment_from_clause_is_rejected():
    with pytest.raises(DraftError, match="从句"):
        validate_draft({
            "name": "银行卡", "definition": "d",
            "sql_fragment": "FROM case_bank_card",
        }, TABLES, kind="term")


def test_term_fragment_from_style_with_where_is_allowed():
    # 出厂语义包的主流写法（semantic/presets.py）：FROM 表 WHERE ...
    draft, _ = validate_draft({
        "name": "一级卡", "definition": "d",
        "sql_fragment": "FROM orders WHERE amount > 0",
    }, TABLES, kind="term")
    assert draft["sql_fragment"].startswith("FROM")


def test_term_fragment_from_db_table_without_where_is_rejected():
    with pytest.raises(DraftError, match="从句"):
        validate_draft({
            "name": "订单", "definition": "d", "sql_fragment": "FROM db.orders",
        }, TABLES, kind="term")


def test_term_fragment_bare_table_name_is_rejected():
    with pytest.raises(DraftError, match="只有表名"):
        validate_draft({
            "name": "订单", "definition": "d", "sql_fragment": "orders",
        }, TABLES, kind="term")


def test_term_fragment_full_select_is_validated():
    draft, warnings = validate_draft({
        "name": "订单", "definition": "d",
        "sql_fragment": "SELECT * FROM orders WHERE amount > 0",
    }, TABLES, kind="term")
    assert draft["sql_fragment"].upper().startswith("SELECT")
    assert any("整条查询" in w for w in warnings)


def test_term_fragment_column_reference_is_allowed():
    draft, _ = validate_draft({
        "name": "订单金额", "definition": "d", "sql_fragment": "orders.amount",
    }, TABLES, kind="term")
    assert draft["sql_fragment"] == "orders.amount"


def test_term_unknown_table_in_fragment_is_rejected():
    # 用户要求「只输出相关表里面的字段」⇒ 表不在可见 schema 里必须整份拒收，
    # 而不是像早期版本那样只给个警告（警告会被忽略，错口径就存进去了）。
    with pytest.raises(DraftError, match="schema"):
        validate_draft({
            "name": "X", "definition": "d", "sql_fragment": "payments.amount > 1",
        }, TABLES, kind="term")


# ── schema 上下文 ────────────────────────────────────────────

def test_schema_context_contains_comment_and_pk():
    text, used, truncated = schema_context([ORDERS])
    assert "orders — 订单主表" in text
    assert "id int PK" in text
    assert used == ["orders"] and truncated is False


def test_schema_context_truncation_is_explicit():
    text, used, truncated = schema_context(TABLES, max_chars=60)
    assert truncated is True
    assert len(used) < len(TABLES)
    assert "people" not in text


# ── schema 收窄（复用 db/table_hint 的注释认表）────────────────

CARDS = table("case_bank_card", [col("card_id", "bigint", True),
                                 col("case_id", "bigint", comment="关联案件ID")],
              comment="涉案银行卡信息表")
CASES = table("case_info", [col("case_id", "bigint", True),
                            col("amount", "decimal", comment="涉案金额")],
              comment="案件主表")
FRIDGE = table("case_device", [col("device_id", "bigint", True),
                               col("case_id", "bigint")], comment="涉案设备表",
               fks=[{"column": "case_id", "referred_table": "case_info",
                     "referred_column": "case_id"}])
NARROW_TABLES = [CARDS, CASES, FRIDGE]


def test_narrow_keeps_match_and_one_hop_neighbor():
    # 「涉案银行卡」命中 case_bank_card（表注释 +3）；它没有外键、也没人指向它 ⇒
    # 只该喂它一张，其余两张不进提示词。
    picked, info = select_relevant_tables("涉案银行卡主要有哪些字段", NARROW_TABLES)
    assert info["narrowed"] is True
    assert info["matched"] == "case_bank_card"
    assert [t.name for t in picked] == ["case_bank_card"]


def test_narrow_falls_back_to_all_when_undecidable():
    # 没有中文 / 注释认不出 ⇒ 原样全喂（⛔ 不是"最高分那张"）
    picked, info = select_relevant_tables("GMV", NARROW_TABLES)
    assert info["narrowed"] is False
    assert picked == NARROW_TABLES


def test_narrow_includes_tables_from_existing_fragment():
    picked, info = select_relevant_tables(
        "GMV", NARROW_TABLES, extra_text="FROM case_device WHERE device_id > 0")
    names = [t.name for t in picked]
    assert info["narrowed"] is True
    assert "case_device" in names and "case_info" in names  # 种子 + 一跳
    assert "case_bank_card" not in names


def test_narrow_never_widens_beyond_input_tables():
    # 外键指向一张**不在传入集合里**的表（列级权限/白名单裁掉了）⇒ 不得被带回
    outsider = table("outside", [col("id", "int", True)])
    fk_table = table("case_info", [col("case_id", "bigint", True)],
                     comment="案件主表",
                     fks=[{"column": "case_id", "referred_table": "outside",
                           "referred_column": "id"}])
    picked, _ = select_relevant_tables("案件", [fk_table])
    assert [t.name for t in picked] == ["case_info"]
    assert outsider not in picked


def test_identifier_only_regex_is_not_catastrophic():
    """回归：`(?:[.\\s]*ident)+` 的嵌套重复在长串 + 非法结尾上会指数回溯。

    2026-11-14 批量刷新实测卡死：一条 30+ 字符的片段让进程 100% CPU 挂住。
    这里用 200 字符 —— 旧正则要跑到天荒地老，新正则（分隔符 `+`）是线性。
    同时确认它仍然认得合法的 `db . 表` 形态。
    """
    from octoever.semantic.ai_draft import _IDENT_ONLY_RE

    assert _IDENT_ONLY_RE.match("a" * 200 + "!") is None
    assert _IDENT_ONLY_RE.match("db . case_info")
    assert _IDENT_ONLY_RE.match("`db`.`case_info`")


def test_overlong_fragment_is_rejected_not_parsed():
    """超长产物直接拒收（正则/解析的安全边界），⛔ 不硬验。"""
    from octoever.semantic.ai_draft import _MAX_SQL_CHARS, DraftError, validate_fragment

    with pytest.raises(DraftError) as e:
        validate_fragment("SELECT " + "a" * (_MAX_SQL_CHARS + 1), TABLES)
    assert "过长" in str(e.value)
