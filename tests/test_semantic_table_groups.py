"""表→业务分组（`semantic/groups.py`）：确定性、不猜。

判据口径：**只有语义配置里真的提到过的表**才出现在结果里；同表多分类**票多者胜**，
并列取字典序（同一份配置永远得到同一张映射）；空分类/坏 SQL 一律跳过，⛔ 不兜成「其他」。
"""
from types import SimpleNamespace

from octoever.semantic.groups import table_categories


def term(category: str, fragment: str) -> SimpleNamespace:
    return SimpleNamespace(category=category, sql_fragment=fragment)


def metric(category: str, table: str = "", sql: str | None = "") -> SimpleNamespace:
    return SimpleNamespace(category=category, default_table=table, sql_text=sql)


def test_metric_default_table():
    assert table_categories([], [metric("资金流向", table="case_fund_flow")]) == {
        "case_fund_flow": "资金流向"
    }


def test_sql_metric_takes_every_joined_table_and_strips_db_prefix():
    got = table_categories([], [metric(
        "分析研判",
        sql="SELECT * FROM db1.case_device d JOIN case_call_record c ON d.id = c.id",
    )])
    assert got == {"case_device": "分析研判", "case_call_record": "分析研判"}


def test_term_fragment_table_column_reference():
    got = table_categories([term("人员维度", "case_suspect.status = '在逃'")], [])
    assert got == {"case_suspect": "人员维度"}


def test_majority_wins():
    terms = [term("A", "t1.x"), term("A", "t2.x"), term("B", "t1.y")]
    assert table_categories(terms, [])["t1"] == "A"


def test_tie_is_alphabetical_not_insertion_order():
    # 先 B 后 A，票数相同 ⇒ 结果仍是 A（否则同一份配置换顺序就换分类）
    tie = table_categories([term("B", "t.x"), term("A", "t.y")], [])
    assert tie["t"] == "A"


def test_empty_category_is_skipped_not_grouped():
    assert table_categories([term("", "t.x")], [metric("", table="t")]) == {}


def test_unparseable_sql_is_skipped():
    assert table_categories([], [metric("X", sql="not ( a real query ((( ")]) == {}


def test_backticked_table_name_is_normalized():
    assert table_categories([], [metric("Y", table="`db`.`Case_Info`")]) == {
        "case_info": "Y"
    }
