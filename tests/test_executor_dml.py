"""Executor DML 检测 + allow_dml 校验测试。

⚠️ 两件事**分开测**，因为它们用的是两个不同的集合（见 `executor.py::_DML_TYPES` 上方注释）：

- `TestDmlDetection` —— **检测**口径（`is_dml`，`_DML_TYPES`，**刻意保持宽**）
- `TestAllowDmlGate`  —— **放行**口径（`validate(allow_dml=True)`，`_WRITE_OK`，**只有增改**）

🔴 后者在本批（「闸门 B 一起收紧」）之前**一条用例都没有** —— 这正是旧的
`forbidden_set -= self._DML_TYPES` 那对"成对挪整套"能一直没人发现的原因。
"""
import pytest
from sqlalchemy import create_engine

from octoever.db.executor import (
    _FORBIDDEN_STATEMENT_TYPES,
    SQLExecutor,
)


@pytest.fixture
def executor():
    """不连接的执行器：`validate()` 是纯 AST 校验，用不到真库。"""
    return SQLExecutor(create_engine("sqlite://"))


class TestDmlDetection:
    def test_select_not_dml(self):
        assert not SQLExecutor.is_dml("SELECT * FROM users")

    def test_update_is_dml(self):
        assert SQLExecutor.is_dml("UPDATE users SET name = 'test' WHERE id = 1")

    def test_insert_is_dml(self):
        assert SQLExecutor.is_dml("INSERT INTO users (name) VALUES ('test')")

    def test_delete_is_dml(self):
        assert SQLExecutor.is_dml("DELETE FROM users WHERE id = 1")

    def test_create_is_dml(self):
        assert SQLExecutor.is_dml("CREATE TABLE test (id INT)")

    def test_alter_is_dml(self):
        assert SQLExecutor.is_dml("ALTER TABLE users ADD COLUMN email VARCHAR")

    def test_markdown_wrapped_dml(self):
        sql = "```sql\nUPDATE users SET name = 'test'\n```"
        assert SQLExecutor.is_dml(sql)

    def test_explain_not_dml(self):
        assert not SQLExecutor.is_dml("EXPLAIN SELECT * FROM users")


class TestAllowDmlGate:
    """`allow_dml=True` **只**放「增改」。删 / 改结构在任何通道下都不给（用户口径）。

    这个类是「闸门 B 一起收紧」的护栏 —— `POST /api/v1/approval/execute`、
    `/api/v1/approval/.../{id}/execute` 全都是 `allow_dml=True`，
    所以**这里就是审批通道的能力边界**。
    """

    # ── 放行的两个（收紧后必须仍然可用）──

    def test_insert_allowed_when_allow_dml(self, executor):
        ok, err = executor.validate("INSERT INTO t (a) VALUES (1)", allow_dml=True)
        assert ok, err

    def test_update_allowed_when_allow_dml(self, executor):
        ok, err = executor.validate("UPDATE t SET a = 1 WHERE id = 2", allow_dml=True)
        assert ok, err

    # ── 🔴 本批的核心不变式：以前这三个**都能过**，现在一个都不给 ──
    # ⚠️ 断言里点名 `禁止的 SQL 操作` 而不是只看 `not ok`：若哪天它们退化成
    #    「不在白名单」，行为看着一样，但报的是另一种原因 ⇒ 要红，好让人看清是哪一层挡的。

    @pytest.mark.parametrize("sql", [
        "DELETE FROM t WHERE id = 2",          # 用户口径里唯一被点名的「删」
        "ALTER TABLE t ADD COLUMN b INT",      # 改结构
        "CREATE TABLE t (id INT)",             # 建结构
    ])
    def test_beyond_insert_update_rejected_even_with_allow_dml(self, executor, sql):
        ok, err = executor.validate(sql, allow_dml=True)
        assert not ok
        assert "禁止的 SQL 操作" in (err or "")

    @pytest.mark.parametrize("sql", ["DROP TABLE t", "TRUNCATE TABLE t"])
    def test_destructive_ops_still_rejected(self, executor, sql):
        """DROP / TRUNCATE 本来就被黑名单挡。本批**没动黑名单** ⇒ 防回归。"""
        ok, _ = executor.validate(sql, allow_dml=True)
        assert not ok

    # ── 默认（未审批）口径**不许被本批放宽** ──

    @pytest.mark.parametrize("sql", [
        "INSERT INTO t (a) VALUES (1)",
        "UPDATE t SET a = 1 WHERE id = 2",
    ])
    def test_insert_update_still_rejected_without_allow_dml(self, executor, sql):
        ok, err = executor.validate(sql, allow_dml=False)
        assert not ok
        assert "禁止的 SQL 操作" in (err or "")

    # ── 两条**结构性**护栏 ──

    def test_write_ok_is_exactly_insert_update(self):
        """🔴 放行集合**恒等于**「增改」。

        ⚠️ 这条是**结构断言**（不是行为断言），唯一的作用是：谁往 `_WRITE_OK` 里加
        `Delete` / `ddl` 之类，**在改代码的那一刻就红**，而不是等某条行为用例碰巧覆盖到。
        """
        assert SQLExecutor._WRITE_OK == {"Insert", "Update"}

    def test_execution_gate_and_detection_gate_are_different_sets(self):
        """🔴 **检测 ≠ 放行** —— 两个集合耦合在一起，改动任何一边都要同时看另一边。

        具体：`Insert`/`Update` **同时**在黑名单里（所以放行时必须成对减，见 `validate` 的注释）；
        而 `Delete`/`Alter`/`Create` 只在检测集合里、**刻意不在**放行集合里
        ⇒ `is_dml` 照样认出它们（于是没走审批时能报「去走审批」），但审批通道也拒。
        """
        assert SQLExecutor._WRITE_OK < SQLExecutor._DML_TYPES          # 真子集：放行 ⊂ 检测
        assert SQLExecutor._WRITE_OK <= _FORBIDDEN_STATEMENT_TYPES     # 放行的两个也在黑名单里
        assert {"Delete", "Alter", "Create"} <= SQLExecutor._DML_TYPES  # 检测刻意保持宽

    def test_write_without_approval_points_at_approval(self, executor):
        """没走审批的写要回报 `DML_REQUIRES_APPROVAL`（前端据此引导用户去审批）。

        🔴 它**靠的是检测集合（宽）**：若把 `is_dml` 缩成只认 `_WRITE_OK`，
        `DELETE` 会退化成「不允许的 SQL 语句类型」—— 用户就找不到该走哪条路了。
        这条路在 `engine.connect()` 之前就返回 ⇒ 不需要真库。
        """
        r = executor.execute("DELETE FROM t WHERE id = 1")
        assert not r.success
        assert r.error == "DML_REQUIRES_APPROVAL"
