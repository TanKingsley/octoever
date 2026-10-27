"""Confidence scoring 测试。"""
import pytest
from octoever.confidence.scorer import (
    compute_signals, _consistency_score, _syntax_score,
    _columns_score, _tables_score, _execution_score, _result_score,
    _join_warnings, _parse_schema_map, _sql_refs,
)
from octoever.llm.base import GenerationResult

# to_prompt_text 风格的真实 schema（FK + DECIMAL 类型 + 样例/可用值块）
SAMPLE_SCHEMA = """[users]: id (INTEGER) PK, name (VARCHAR), email (VARCHAR) | FK: user_id -> orders(id)
[orders]: order_id (INTEGER) PK, user_id (INTEGER), amount (DECIMAL(10,2))

-- 样例:
--  users: 1, Alice, alice@example.com

-- 可用值:
--  status: active, inactive
"""


class TestSignalScoring:
    def test_consistency_all_same(self):
        candidates = [
            GenerationResult(sql="SELECT * FROM users"),
            GenerationResult(sql="SELECT * FROM users"),
        ]
        assert _consistency_score(candidates) == 30

    def test_consistency_different(self):
        candidates = [
            GenerationResult(sql="SELECT * FROM users"),
            GenerationResult(sql="SELECT * FROM orders"),
        ]
        assert _consistency_score(candidates) == 15

    def test_consistency_one_candidate_is_zero(self):
        """🔴 单候选 = **没有可比对象**，⛔ 不是「一致」。

        旧值 30（2026-10-27 改）让单候选路径白拿满分：指标优先只产 1 个候选，
        六项信号凑满 100 ⇒ high ⇒ 跳过唯一那层语义校验。用户实测拿到
        `SELECT COUNT(*) AS metric_value FROM case_info`，置信度 100。
        """
        candidates = [GenerationResult(sql="SELECT * FROM users")]
        assert _consistency_score(candidates) == 0

    def test_syntax_first_pass(self):
        assert _syntax_score(True, False) == 20

    def test_syntax_fixed(self):
        assert _syntax_score(True, True) == 10

    def test_syntax_failed(self):
        assert _syntax_score(False, False) == 0

    def test_columns_all_found(self):
        score, warns = _columns_score(
            "SELECT id, name FROM users",
            "[users]: id (INTEGER), name (VARCHAR)",
        )
        assert score == 20
        assert len(warns) == 0

    def test_columns_missing(self):
        score, warns = _columns_score(
            "SELECT id, email FROM users",
            "[users]: id (INTEGER), name (VARCHAR)",
        )
        assert score <= 10
        assert len(warns) > 0

    def test_tables_found(self):
        score, warns = _tables_score(
            "SELECT * FROM users JOIN orders ON users.id=orders.user_id",
            "[users]: id (INTEGER)\n[orders]: order_id (INTEGER)",
        )
        assert score == 5

    def test_columns_email_only_in_users_flag_missing(self):
        # 回归：旧子串匹配把 orders 当有 email（只在 users）→ 误判不缺失
        score, warns = _columns_score("SELECT email FROM orders", SAMPLE_SCHEMA)
        assert score == 10
        assert any("email" in w for w in warns)

    def test_columns_order_is_not_stopword(self):
        # 回归：旧 stopword 表把 order 当关键字跳过 → 不报缺失
        score, warns = _columns_score("SELECT order FROM orders", SAMPLE_SCHEMA)
        assert score == 10
        assert any("order" in w for w in warns)

    def test_columns_status_missing(self):
        score, warns = _columns_score("SELECT status FROM orders", SAMPLE_SCHEMA)
        assert score == 10
        assert any("status" in w for w in warns)

    def test_columns_alias_resolved(self):
        score, warns = _columns_score(
            "SELECT u.name, o.amount FROM users u JOIN orders o ON u.id = o.user_id",
            SAMPLE_SCHEMA,
        )
        assert score == 20
        assert warns == []

    def test_columns_self_join_alias(self):
        score, warns = _columns_score(
            "SELECT a.name, b.name FROM users a JOIN users b ON a.id = b.id",
            SAMPLE_SCHEMA,
        )
        assert score == 20

    def test_columns_cte_ref_not_missing(self):
        sql = "WITH r AS (SELECT order_id FROM orders) SELECT r.order_id FROM r"
        score, warns = _columns_score(sql, SAMPLE_SCHEMA)
        assert score == 20
        # CTE 引用 r 不算缺表
        tscore, twarns = _tables_score(sql, SAMPLE_SCHEMA)
        assert tscore == 5

    def test_columns_star_no_fake_columns(self):
        for sql in ("SELECT * FROM users", "SELECT count(*) FROM users",
                    "SELECT users.* FROM users"):
            score, warns = _columns_score(sql, SAMPLE_SCHEMA)
            assert score == 20, sql

    def test_tables_schema_qualified(self):
        score, warns = _tables_score("SELECT * FROM public.users", SAMPLE_SCHEMA)
        assert score == 5

    def test_tables_missing_table(self):
        score, warns = _tables_score("SELECT * FROM accounts", SAMPLE_SCHEMA)
        assert score == 2
        assert any("accounts" in w for w in warns)

    def test_columns_missing_table_also_missing_columns(self):
        score, warns = _columns_score("SELECT email FROM accounts", SAMPLE_SCHEMA)
        assert score == 10
        assert any("email" in w for w in warns)

    def test_columns_many_missing_score_zero(self):
        score, warns = _columns_score("SELECT aaa, bbb, ccc FROM orders", SAMPLE_SCHEMA)
        assert score == 0
        assert len(warns) > 0

    def test_fallback_backtick_no_crash(self):
        # 反引号方言解析失败 → legacy 回退，返回非崩溃结果
        score, warns = _columns_score("SELECT `status` FROM users", SAMPLE_SCHEMA)
        assert score in (10, 20)
        tscore, _ = _tables_score("SELECT `status` FROM users", SAMPLE_SCHEMA)
        assert tscore in (2, 5)

    def test_join_warnings_fk_reference_without_join(self):
        score_free_schema = (
            "[users]: id (INTEGER), user_id (INTEGER) | FK: user_id -> orders(id)\n"
            "[orders]: order_id (INTEGER)"
        )
        # 用了 FK 列但没 JOIN orders → 建议 JOIN
        warns = _join_warnings("SELECT user_id FROM users", score_free_schema)
        assert any("orders" in w for w in warns)
        # JOIN 了 orders → 不再建议
        warns2 = _join_warnings(
            "SELECT user_id FROM users JOIN orders ON users.user_id = orders.order_id",
            score_free_schema,
        )
        assert warns2 == []

    def test_join_warnings_cte_does_not_masquerade_as_joined_table(self):
        # 回归：CTE 引用（WITH orders AS ... 的 orders）不算 JOIN 了真实表
        schema = (
            "[users]: id (INTEGER), user_id (INTEGER) | FK: user_id -> orders(id)\n"
            "[orders]: order_id (INTEGER)"
        )
        warns = _join_warnings(
            "WITH orders AS (SELECT order_id FROM orders) "
            "SELECT user_id FROM users WHERE user_id IN (SELECT user_id FROM orders)",
            schema,
        )
        # CTE 名 orders 被剔除后，真实 orders 未 JOIN → 仍建议
        assert any("orders" in w for w in warns)

    def test_execution_score(self):
        assert _execution_score(True) == 15
        assert _execution_score(False) == 0

    def test_result_score_normal(self):
        score, warns = _result_score(100)
        assert score == 10

    def test_result_score_empty(self):
        score, warns = _result_score(0)
        assert score == 5
        assert len(warns) > 0

    def test_compute_signals_integration(self):
        candidates = [
            GenerationResult(sql="SELECT id, name FROM users"),
            GenerationResult(sql="SELECT id, name FROM users"),
        ]
        schema = "[users]: id (INTEGER) PK, name (VARCHAR)"
        result = compute_signals(
            candidates=candidates,
            chosen_sql="SELECT id, name FROM users",
            is_valid=True,
            was_fixed=False,
            schema_text=schema,
            execution_success=True,
            row_count=42,
        )
        assert result.score >= 80
        assert result.level == "high"

    def test_single_candidate_clean_sql_caps_at_medium(self):
        """接线判据：单候选 + 其他五项全满 ⇒ **70 分、medium**。

        🔴 这不是「分数变低了」的审美问题：`api/pipeline.py` 只在 `level == "medium"`
        时才发语义校验任务 —— 70 就是「这条必须被复核」的保证。
        满分组合若 ≥80（例如单候选记 15 分 = 85），闸门又会失效，
        所以这条断言直接钉住那个上限。
        """
        schema = "[users]: id (INTEGER) PK, name (VARCHAR)"
        result = compute_signals(
            candidates=[GenerationResult(sql="SELECT COUNT(*) AS metric_value FROM users")],
            chosen_sql="SELECT COUNT(*) AS metric_value FROM users",
            is_valid=True,
            was_fixed=False,
            schema_text=schema,
            execution_success=True,
            row_count=1,
        )
        assert result.score == 70
        assert result.level == "medium"
        assert result.details["consistency"] == 0
        assert any("单候选" in w for w in result.warnings), result.warnings


class TestSchemaMap:
    def test_parse_schema_map_multi_table(self):
        m = _parse_schema_map(SAMPLE_SCHEMA)
        assert m["users"] == {"id", "name", "email"}
        assert m["orders"] == {"order_id", "user_id", "amount"}
        assert len(m) == 2, "样例/可用值块不得误判成表头"

    def test_parse_schema_map_decimal_type_not_column(self):
        # DECIMAL(10,2) 的类型名不应被误抓成列
        m = _parse_schema_map("[orders]: amount (DECIMAL(10,2))")
        assert m["orders"] == {"amount"}

    def test_parse_schema_map_skips_degenerate(self):
        # 无列的表头（前缀文本）应跳过，不产生假表
        assert _parse_schema_map("[users]: ... [orders]: ...") == {}

    def test_parse_schema_map_prefix_doc_skipped(self):
        # doc/semantic 前缀行不产生假表；正常表头照常解析
        m = _parse_schema_map("-- 文档说明\n[users]: id (INTEGER)")
        assert m == {"users": {"id"}}

    def test_parse_schema_map_empty_text(self):
        assert _parse_schema_map("") == {}

    def test_parse_schema_map_new_comment_format(self):
        """新格式（带列注释）：`[表名]` 表头 + 缩进 `  col TYPE — 注释` 列行。"""
        schema = (
            "[case_suspect]\n"
            "  suspect_id BIGINT  — 嫌疑人主键ID\n"
            "  native_place VARCHAR(256)  — 户籍地\n"
            "  FK: case_id -> case_info(case_id)\n"
            "-- 样例:\n"
            "  (suspect_id=1, native_place='湖南')\n"
            "-- 可用值:\n"
            "  arrest_status: 0在逃, 1已抓获"
        )
        m = _parse_schema_map(schema)
        assert m.get("case_suspect") == {"suspect_id", "native_place"}
        assert "arrest_status" not in m["case_suspect"], "可用值块的 col: 值不得误当列"

    def test_parse_schema_map_mixed_old_new(self):
        """新旧格式混排：旧表头行内列 + 新表头缩进列同时可解析。"""
        schema = (
            "[users]: id (INTEGER) PK, name (VARCHAR)\n"
            "[orders]\n"
            "  order_id INTEGER PK\n"
            "  amount DECIMAL(18,2)  — 订单金额"
        )
        m = _parse_schema_map(schema)
        assert m["users"] == {"id", "name"}
        assert m["orders"] == {"order_id", "amount"}

    def test_sql_refs_shape(self):
        refs = _sql_refs(
            "WITH r AS (SELECT id FROM orders) "
            "SELECT r.id FROM r JOIN users u ON r.id = u.id"
        )
        assert refs is not None
        tables, ctes, alias_map, columns = refs
        assert "orders" in tables and "users" in tables
        assert "r" in tables, "CTE 引用也是 Table 节点"
        assert ctes == {"r"}
        assert alias_map.get("u") == "users"
        assert ("id", "") in columns and ("id", "r") in columns

    def test_sql_refs_empty_returns_none(self):
        # parse("") 实测返回 [None] → 返回 None 让调用方回退
        assert _sql_refs("") is None
        assert _sql_refs("   ") is None


# ═══════════════════════════════════════════════════════════
# 变异装置（`python scripts/mutate.py tests/test_confidence.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("C1 单候选一致性记回 30（语义校验闸门失效）", "src/octoever/confidence/scorer.py",
     "    if len(skeletons) < 2:\n        return 0\n",
     "    if len(skeletons) < 0:\n        return 0\n",
     "tests/test_confidence.py::TestSignalScoring::test_single_candidate_clean_sql_caps_at_medium"),

    ("C2 单候选不报原因（70 分没有任何解释）", "src/octoever/confidence/scorer.py",
     "        warnings=col_warn + tbl_warn + res_warn + join_warn + cons_warn,\n",
     "        warnings=col_warn + tbl_warn + res_warn + join_warn,\n",
     "tests/test_confidence.py::TestSignalScoring::test_single_candidate_clean_sql_caps_at_medium"),
]
