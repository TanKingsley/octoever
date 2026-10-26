"""O-6 · 未知 ≠ 不存在：schema 内省失败的表不得被判「不存在」。

**问题形状**：`get_all_tables_info` 早就收集了失败表清单，但只打日志就丢掉。
校验器只拿到「成功内省的表」⇒ 失败表里的**真表**被判「不存在于 schema 中」，
还会被 `repair_tables` 用相似度改名成**另一张真表** ⇒ 查询指向错误的数据。
后者比报错更糟：不报错、结果还是「有数」的。

**修法**：内省失败的表单独带出来（`DatabaseConnector.schema_failures()`），作为
`unknown_tables` 传给校验器 —— 它们是「未知」，从「必须存在」的判据域里排除、
其上的字段不判幻觉、也不参与确定性改名；同时把降级态发给前端（琥珀提示）。

判据（各配必红变异，见文件末 `MUTATIONS`）：
① 部分失败：失败表不报「不存在」；其字段不报幻觉；真正的幻觉照旧报；
② 确定性改名不碰未知表（宁可不改，也不改错）；
③ 正常路径：响应与 `validation` 事件里**没有** `degraded` 键（逐字节不变）；
④ 整体失败：带 `schema_unavailable` 降级，SQL 照旧产出、不报「不存在」。
"""

from __future__ import annotations

import pytest

from tests.test_pipeline_record_flag import TENANT  # noqa: F401


# ═══════════════════════════════════════════════════════════
# 1. 校验器：未知表从「必须存在」的判据域里排除
# ═══════════════════════════════════════════════════════════

def _v():
    from octoever.validator.sql_validator import SQLValidator
    return SQLValidator()


def test_unknown_table_not_reported_missing():
    """判据①：失败表不报「不存在」，同一条 SQL 里的真幻觉照旧报。"""
    v = _v()
    cols = {"users": {"id", "name"}}
    assert v.validate("SELECT * FROM orders", {"users"}, cols,
                      unknown_tables=["orders"]).is_valid
    # 对照组：没有 unknown 时它**必须**报不存在（否则上面的断言是空的）
    assert not v.validate("SELECT * FROM orders", {"users"}, cols).is_valid
    # 同一语句里另一张表是幻觉 ⇒ 仍要报
    errs = v.validate("SELECT * FROM orders JOIN nope_tbl ON 1=1", {"users"}, cols,
                      unknown_tables=["orders"]).errors
    assert any("nope_tbl" in e for e in errs), errs


def test_unknown_table_columns_not_flagged():
    """判据①：未知表上的限定列不判幻觉；已知表上的幻觉列照旧判。"""
    v = _v()
    cols = {"users": {"id", "name"}}
    assert v.validate("SELECT orders.total FROM orders", {"users"}, cols,
                      unknown_tables=["orders"]).is_valid
    errs = v.validate("SELECT users.nope FROM users", {"users"}, cols,
                      unknown_tables=["orders"]).errors
    assert any("nope" in e for e in errs), errs


def test_unknown_table_unqualified_columns_not_flagged():
    """判据①：语句涉及未知表时，无限定列的归属判不了 ⇒ 不报（宁漏不误）。"""
    v = _v()
    cols = {"users": {"id", "name"}}
    assert v.validate("SELECT total FROM orders", {"users"}, cols,
                      unknown_tables=["orders"]).is_valid
    # 对照组：不涉及未知表的同形幻觉必须报
    assert not v.validate("SELECT total FROM users", {"users"}, cols).is_valid


def test_unknown_cte_output_not_flagged():
    """判据①：CTE 体内读的是未知表 ⇒ 它的输出列集不完整，别拿它判幻觉。"""
    v = _v()
    cols = {"users": {"id"}}
    assert v.validate("WITH o AS (SELECT * FROM orders) SELECT o.x FROM o",
                      {"users"}, cols, unknown_tables=["orders"]).is_valid
    assert not v.validate("WITH o AS (SELECT id FROM users) SELECT o.x FROM o",
                          {"users"}, cols).is_valid


def test_whole_db_unknown_marks_all_tables_unknown():
    """整库没列出来（`db.*`）⇒ 该库下任何表都是未知。"""
    v = _v()
    cols = {"users": {"id"}}
    assert v.validate("SELECT * FROM sales.orders", {"users"}, cols,
                      unknown_tables=["sales.*"]).is_valid


def test_repair_tables_skips_unknown():
    """判据②：未知表不进缺失集 ⇒ 不做确定性改名（改错表比报错更糟）。"""
    v = _v()
    assert v.repair_tables("SELECT * FROM ordres", {"orders"},
                           unknown_tables=["ordres"]) is None
    # 对照组：同一个错拼、没有 unknown 时会改成真表（否则这条断言没意义）
    repaired = v.repair_tables("SELECT * FROM ordres", {"orders"})
    assert repaired and "orders" in repaired


# ═══════════════════════════════════════════════════════════
# 2. 连接器：失败清单与缓存同寿命
# ═══════════════════════════════════════════════════════════

def test_connector_retains_introspection_failures(monkeypatch):
    from octoever.db.connector import DatabaseConnector
    from tests.test_api import _create_test_engine

    _, db_url = _create_test_engine()
    conn = DatabaseConnector(db_url)
    orig = conn.get_table_info

    def _boom(name, is_view=False):
        if name == "orders":
            raise RuntimeError("permission denied")
        return orig(name, is_view=is_view)

    monkeypatch.setattr(conn, "get_table_info", _boom)

    tables = conn.get_all_tables_info()
    assert {t.name for t in tables} == {"users"}
    assert conn.schema_failures() == ["orders"]
    # 缓存命中路径也带着同一份失败清单（TTL 内不重算）
    conn.get_all_tables_info()
    assert conn.schema_failures() == ["orders"]

    conn.invalidate_schema_cache()
    assert conn.schema_failures() == [], "缓存失效时失败清单必须一起清掉（否则会无限期放宽）"


# ═══════════════════════════════════════════════════════════
# 3. 管线接缝（复用 `test_pipeline_record_flag.env` 的全套替身）
# ═══════════════════════════════════════════════════════════

from tests.test_pipeline_record_flag import env  # noqa: E402,F401


class _OrdersEngine:
    """生成 `SELECT * FROM orders`；用于「orders 内省失败」的场景。"""

    mode = "direct"
    model = "orders-model"

    async def generate_sql(self, **_kw):
        from octoever.llm.base import GenerationResult
        return GenerationResult(sql="SELECT * FROM orders", explanation="",
                                raw_response="SELECT * FROM orders", tokens_used=1,
                                model="orders-model")

    async def explain_sql(self, sql, schema_prompt):  # pragma: no cover - 不触发
        return ""

    async def fix_sql(self, sql, error_message, schema_prompt, on_chunk=None):
        from octoever.llm.base import GenerationResult
        return GenerationResult(sql=sql, tokens_used=1, model="orders-model")


async def _run(question="订单有多少", execute=False):
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest

    events: list[dict] = []
    data = await P.run_pipeline(
        NLQueryRequest(question=question, execute=execute), "rid-o6",
        tenant_id=TENANT, username="alice", record=False,
        on_event=events.append)
    return data, events


@pytest.mark.asyncio
async def test_pipeline_partial_introspection_degrades(env, monkeypatch):  # noqa: F811
    """判据①③：部分失败 ⇒ 不报「不存在」、响应与事件带降级原因。"""
    from octoever.api import pipeline as P

    conn = P.get_connector()
    orig = conn.get_table_info

    def _boom(name, is_view=False):
        if name == "orders":
            raise RuntimeError("permission denied")
        return orig(name, is_view=is_view)

    monkeypatch.setattr(conn, "get_table_info", _boom)
    monkeypatch.setattr(P, "get_engine", lambda *a, **k: _OrdersEngine())
    degraded_metric: list[str] = []
    monkeypatch.setattr(P, "_bm_validation_degraded", lambda r: degraded_metric.append(r))

    data, events = await _run()
    assert data["sql"].strip(), "降级不该让查询整体失败"
    assert not any("不存在" in e for e in data["validation_errors"]), data["validation_errors"]
    assert data.get("schema_degraded") == {
        "reason": "partial_introspection", "tables": ["orders"]}

    val = [e for e in events if e.get("stage") == "validation"]
    assert val and val[-1].get("degraded", {}).get("reason") == "partial_introspection"
    assert degraded_metric == ["partial_introspection"]


@pytest.mark.asyncio
async def test_pipeline_normal_path_has_no_degraded(env, monkeypatch):  # noqa: F811
    """判据③：全部内省成功 ⇒ 响应里**没有**这个键，事件里也没有。"""
    from octoever.api import pipeline as P

    degraded_metric: list[str] = []
    monkeypatch.setattr(P, "_bm_validation_degraded", lambda r: degraded_metric.append(r))

    data, events = await _run()
    assert data["sql"].strip()
    assert "schema_degraded" not in data, "正常路径不许凭空多一个键（前端/契约按缺键判断）"
    val = [e for e in events if e.get("stage") == "validation"]
    assert val and "degraded" not in val[-1]
    assert degraded_metric == []


@pytest.mark.asyncio
async def test_pipeline_whole_schema_failure_degrades(env, monkeypatch):  # noqa: F811
    """判据④：整段读不到 schema ⇒ 只做语法校验，并如实说「没校验全」。"""
    from octoever.api import pipeline as P

    conn = P.get_connector()

    def _boom(*_a, **_k):
        raise RuntimeError("metadata unavailable")

    monkeypatch.setattr(conn, "get_all_tables_info", _boom)

    class _PromptStub:
        async def retrieve_prompt(self, *_a, **_k):
            return ("TABLE users (id, name)", {})

    async def _ensure(*_a, **_k):
        return _PromptStub()

    monkeypatch.setattr(P, "ensure_schema_indexed", _ensure)
    monkeypatch.setattr(P, "get_engine", lambda *a, **k: _OrdersEngine())
    degraded_metric: list[str] = []
    monkeypatch.setattr(P, "_bm_validation_degraded", lambda r: degraded_metric.append(r))

    data, events = await _run(execute=True)
    assert data["sql"].strip(), "读不到 schema 也不该拒绝生成/返回 SQL"
    assert data["executed"] is True, "降级只放宽校验，⛔ 不阻断执行"
    assert data.get("schema_degraded") == {
        "reason": "schema_unavailable", "tables": []}
    assert not any("不存在" in e for e in data["validation_errors"]), data["validation_errors"]
    val = [e for e in events if e.get("stage") == "validation"]
    assert val and val[-1].get("degraded", {}).get("reason") == "schema_unavailable"
    assert degraded_metric == ["schema_unavailable"]


# ═══════════════════════════════════════════════════════════
# 变异清单（`scripts/mutate.py` 只跑「判据自带 MUTATIONS」的文件）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("V1 表名校验不排除未知表（真表被判『不存在』）",
     "src/octoever/validator/sql_validator.py",
     "                if lower not in known and not self._is_unknown(name, unknown):\n",
     "                if lower not in known:  # 变异：未知表也判不存在\n",
     "tests/test_schema_unknown_not_missing.py::test_unknown_table_not_reported_missing"),

    ("V2 限定列不排除未知表（真列被判幻觉）",
     "src/octoever/validator/sql_validator.py",
     "                    if self._is_unknown(real, unknown_scope):\n"
     "                        continue  # 内省失败 ⇒ 列为未知，⛔ 不判幻觉\n",
     "                    if False:  # 变异：未知表的列也判幻觉\n"
     "                        continue  # 内省失败 ⇒ 列为未知，⛔ 不判幻觉\n",
     "tests/test_schema_unknown_not_missing.py::test_unknown_table_columns_not_flagged"),

    ("V3 无限定列不排除未知表（漏出来的列被误报）",
     "src/octoever/validator/sql_validator.py",
     "                    if touches_unknown:\n",
     "                    if False:  # 变异：无限定列也照报\n",
     "tests/test_schema_unknown_not_missing.py::"
     "test_unknown_table_unqualified_columns_not_flagged"),

    ("V4 CTE 输出列不排除未知表（CTE 里一读失败表就全报）",
     "src/octoever/validator/sql_validator.py",
     "                        if qual_full in unknown_derived:\n",
     "                        if False:  # 变异：CTE 输出也照判\n",
     "tests/test_schema_unknown_not_missing.py::test_unknown_cte_output_not_flagged"),

    ("V5 确定性改名不看未知表（把读不到的表改成另一张真表）",
     "src/octoever/validator/sql_validator.py",
     "                if (n and n.lower() not in ctes and n.lower() not in known\n"
     "                        and not self._is_unknown(n, unknown)):\n",
     "                if (n and n.lower() not in ctes and n.lower() not in known):\n",
     "tests/test_schema_unknown_not_missing.py::test_repair_tables_skips_unknown"),

    ("V6 连接器不保留失败清单（校验器永远拿不到 unknown）",
     "src/octoever/db/connector.py",
     "        self._schema_failed = list(failed)\n",
     "        self._schema_failed = []  # 变异：丢掉失败清单\n",
     "tests/test_schema_unknown_not_missing.py::test_connector_retains_introspection_failures"),

    ("V7 管线不把失败清单交给校验器（收集了但没接线）",
     "src/octoever/api/pipeline.py",
     "        schema_unknown_tables = _schema_failures()\n",
     "        schema_unknown_tables = []  # 变异：收集了但没接上\n",
     "tests/test_schema_unknown_not_missing.py::"
     "test_pipeline_partial_introspection_degrades"),

    ("V8 整体失败不报降级（用户以为校验是全的）",
     "src/octoever/api/pipeline.py",
     "        schema_degraded = {\"reason\": \"schema_unavailable\", \"tables\": []}\n",
     "        schema_degraded = None  # 变异：整体失败也装没事\n",
     "tests/test_schema_unknown_not_missing.py::"
     "test_pipeline_whole_schema_failure_degrades"),
]
