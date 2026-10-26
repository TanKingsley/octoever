"""O-13 失败根因归因 + O-10#4 页内治理提示 —— 判据与三态纪律。

**问题形状**：评估页只告诉人对不对，不告诉人「该去哪改」。更糟的是归因本身可能带毒：
schema 内省失败会让**真表**被判「不存在」（O-6），此时若归成「召回漏表」，
运营会去语义层加同义词，真问题没人碰。

**判据顺序就是判据本身**（与 `nl2sql_eval.classify_cause` 的 if 顺序一一对应）：
① 降级态 ⇒ **必须** `unknown`（⛔ 不许判成 recall_miss）；
② 表名不在 schema 且非降级态 ⇒ `recall_miss`；
③ 表都在、列不存在 ⇒ `hallucination`；
④ 其余说不清 ⇒ `unknown`（语法错误也走这条，⛔ 别硬塞）。

⚠️ 前两条用例**喂的是真校验器的输出**，不是手写文案：归因依赖错误文案的形状，
这条耦合是有意的 —— 改 `validator/sql_validator.py` 的措辞必须让它变红。
"""

from __future__ import annotations

import pytest

from octoever import nl2sql_eval as ev
from tests.test_pipeline_record_flag import TENANT, env  # noqa: F401


def _validator_errors(sql: str, tables=None, cols=None, unknown=None) -> list[str]:
    from octoever.validator.sql_validator import SQLValidator
    v = SQLValidator()
    res = v.validate(sql, tables or {"users"}, cols or {"users": {"id"}},
                     unknown_tables=unknown)
    assert not res.is_valid, f"这条 SQL 本该不合法（用例自身的前提错了）: {sql}"
    return list(res.errors)


# ═══════════════════════════════════════════════════════════
# 1. 分类器
# ═══════════════════════════════════════════════════════════

def test_recall_miss_from_real_validator():
    """判据②：表不在 schema 且非降级 ⇒ recall_miss（喂真校验器输出）。"""
    errs = _validator_errors("SELECT id FROM nope_tbl")
    cause, detail = ev.classify_cause(validation_errors=errs, exec_ok=False)
    assert cause == ev.CAUSE_RECALL_MISS, (cause, errs)
    assert "召回" in detail


def test_hallucination_from_real_validator():
    """判据③：表在、列不在 ⇒ hallucination。"""
    errs = _validator_errors("SELECT users.nope FROM users")
    cause, _ = ev.classify_cause(validation_errors=errs, exec_ok=False)
    assert cause == ev.CAUSE_HALLUCINATION, errs


def test_degraded_wins_over_recall_miss():
    """判据①：同一个「表不存在」错误，降级态下必须改判 unknown。

    这条是 O-6 与 O-13 之间那道闸：没有它，内省失败的表会被标成「召回漏表」。
    """
    errs = _validator_errors("SELECT id FROM orders")
    normal, _ = ev.classify_cause(validation_errors=errs, exec_ok=False)
    assert normal == ev.CAUSE_RECALL_MISS, "对照组：非降级态本来就是 recall_miss"
    degraded, detail = ev.classify_cause(
        validation_errors=errs, exec_ok=False,
        schema_degraded={"reason": "partial_introspection", "tables": ["orders"]})
    assert degraded == ev.CAUSE_UNKNOWN
    assert "降级" in detail


def test_syntax_error_is_unknown_not_hallucination():
    """判据④：语法错误归不了因 ⇒ unknown（⛔ 也别当成幻觉）。"""
    errs = _validator_errors("SELECT FROM")
    cause, _ = ev.classify_cause(validation_errors=errs, exec_ok=False)
    assert cause == ev.CAUSE_UNKNOWN, errs


def test_match_has_no_cause():
    """答对了就不归因（页面上答对的条目一个徽标都不该多）。"""
    assert ev.classify_cause(result_match=True, exec_ok=True) == ("", "")


def test_expected_side_failure_is_not_attributed():
    """只有标准侧不可用 ⇒ 这条压根没测到模型，⛔ 别记成模型的失败。"""
    assert ev.classify_cause(expected_ok=False, exec_ok=None,
                             result_match=None) == ("", "")


def test_exec_error_vs_result_mismatch():
    """执行报错与结果不一致是两类：前者还没资格谈结果。"""
    cause, detail = ev.classify_cause(exec_ok=False, error="Unknown column 'x'",
                                      result_match=None)
    assert cause == ev.CAUSE_EXEC_ERROR
    assert "Unknown column" in detail
    cause, _ = ev.classify_cause(exec_ok=True, result_match=False,
                                 match_detail="行 3/4 · 列 1/1")
    assert cause == ev.CAUSE_RESULT_MISMATCH


def test_pipeline_exception_is_unknown_not_exec_error():
    """没走到执行就带 error = pipeline 自身异常 ⇒ unknown（⛔ 与数据库报错混为一类）。"""
    cause, _ = ev.classify_cause(exec_ok=None, error="connection reset",
                                 result_match=None)
    assert cause == ev.CAUSE_UNKNOWN


# ═══════════════════════════════════════════════════════════
# 2. pipeline 的术语命中数（O-10#4 的输入端，三态）
# ═══════════════════════════════════════════════════════════

async def _run(question="订单有多少"):
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest

    events: list[dict] = []
    data = await P.run_pipeline(
        NLQueryRequest(question=question), "rid-o13", tenant_id=TENANT,
        username="alice", record=False, on_event=events.append)
    return data


class _FakeResolver:
    """语义解析成功的替身：命中 0 个术语（不是解析失败）。"""

    def __init__(self, **_kw):
        pass

    def resolve(self, _question):
        from types import SimpleNamespace
        return SimpleNamespace(matched_terms=[], matched_metrics=[],
                               prompt_snippet="")


class _BoomResolver:
    def __init__(self, **_kw):
        pass

    def resolve(self, _question):
        raise RuntimeError("semantic store down")


@pytest.mark.asyncio
async def test_pipeline_reports_semantic_terms_tristate(env, monkeypatch):  # noqa: F811
    """0 与 None 必须分得开：解析成功没匹配到 ≠ 语义解析失败。"""
    monkeypatch.setattr("octoever.semantic.resolver.SemanticResolver", _FakeResolver)
    data = await _run()
    assert data["semantic_terms"] == 0, "解析成功但一个术语都没匹配上 ⇒ 0"

    monkeypatch.setattr("octoever.semantic.resolver.SemanticResolver", _BoomResolver)
    data = await _run()
    assert data["semantic_terms"] is None, "解析失败 ⇒ 未知，⛔ 别当 0（那是『没配』）"


# ═══════════════════════════════════════════════════════════
# 3. 回放落库：归因与术语数必须真的存下来、读得回来
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_run_eval_persists_cause_and_terms(env, monkeypatch):  # noqa: F811
    """端到端：`classify_cause` 算出来的东西必须进库并经 `_item_dict` 回到接口。"""
    from octoever.api import pipeline as P
    from octoever.api.deps import get_executor as _real_get_executor  # noqa: F401

    s = ev.create_set("归因批", TENANT, cases=[
        {"question": "订单有多少", "expected_sql": "SELECT 1"}])

    async def _fake_pipeline(_req, **_kw):
        return {
            "sql": "SELECT * FROM orders",
            "validation_errors": ["表 'orders' 不存在于 schema 中"],
            "executed": False, "row_count": 0,
            "semantic_terms": 0, "metric_hit": [], "metric_first": False,
        }

    monkeypatch.setattr(P, "run_pipeline", _fake_pipeline)
    # 标准侧执行器拿不到 ⇒ 该条不可判定，但**模型侧的失败照旧要归因**
    monkeypatch.setattr("octoever.api.deps.get_executor",
                        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("no db")))

    run = await ev.run_eval(s["id"], TENANT)
    items = ev.list_items(run["id"], TENANT)
    assert len(items) == 1
    assert items[0]["cause"] == ev.CAUSE_RECALL_MISS
    assert items[0]["cause_detail"]
    assert items[0]["semantic_terms"] == 0


@pytest.mark.asyncio
async def test_run_eval_degraded_item_is_unknown(env, monkeypatch):  # noqa: F811
    """降级态从 pipeline 响应一路带到落库（判据①的接线）。"""
    from octoever.api import pipeline as P

    s = ev.create_set("降级批", TENANT, cases=[
        {"question": "订单有多少", "expected_sql": "SELECT 1"}])

    async def _fake_pipeline(_req, **_kw):
        return {
            "sql": "SELECT * FROM orders",
            "validation_errors": ["表 'orders' 不存在于 schema 中"],
            "executed": False, "row_count": 0,
            "schema_degraded": {"reason": "partial_introspection", "tables": ["orders"]},
            "semantic_terms": None,
        }

    monkeypatch.setattr(P, "run_pipeline", _fake_pipeline)
    monkeypatch.setattr("octoever.api.deps.get_executor",
                        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("no db")))

    run = await ev.run_eval(s["id"], TENANT)
    items = ev.list_items(run["id"], TENANT)
    assert items[0]["cause"] == ev.CAUSE_UNKNOWN, "降级态 ⛔ 不许判成 recall_miss"


# ═══════════════════════════════════════════════════════════
# 变异清单
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("V1 降级态照常归因（真表被标成召回漏表）",
     "src/octoever/nl2sql_eval.py",
     "    if schema_degraded:\n        reason = str((schema_degraded or {}).get(\"reason\") or \"degraded\")\n",
     "    if False:  # 变异：降级态也照常归因\n        reason = str((schema_degraded or {}).get(\"reason\") or \"degraded\")\n",
     "tests/test_nl2sql_eval_cause.py::test_degraded_wins_over_recall_miss"),

    ("V2 表名缺失不判召回（全落进 unknown）",
     "src/octoever/nl2sql_eval.py",
     "    if any(_is_table_missing_error(e) for e in errs):\n",
     "    if False:  # 变异：表名缺失不归因\n",
     "tests/test_nl2sql_eval_cause.py::test_recall_miss_from_real_validator"),

    ("V3 列名缺失不判幻觉（全落进 unknown）",
     "src/octoever/nl2sql_eval.py",
     "    if errs and any(_is_column_missing_error(e) for e in errs):\n",
     "    if False:  # 变异：列名缺失不归因\n",
     "tests/test_nl2sql_eval_cause.py::test_hallucination_from_real_validator"),

    ("V4 归不了的硬塞成幻觉",
     "src/octoever/nl2sql_eval.py",
     "        return CAUSE_UNKNOWN, \"校验失败但既非表名也非列名问题 ⇒ 归不了因\"\n",
     "        return CAUSE_HALLUCINATION, \"变异：什么都当幻觉\"\n",
     "tests/test_nl2sql_eval_cause.py::test_syntax_error_is_unknown_not_hallucination"),

    ("V5 降级态不进回放（读不到 schema 也报『召回漏表』）",
     "src/octoever/nl2sql_eval.py",
     "            schema_degraded_out = out.get(\"schema_degraded\") or None\n",
     "            schema_degraded_out = None  # 变异：拿不到降级态\n",
     "tests/test_nl2sql_eval_cause.py::test_run_eval_degraded_item_is_unknown"),

    ("V6 归因存了但接口不给（页面永远没有徽标）",
     "src/octoever/nl2sql_eval.py",
     "        \"cause\": row.cause or \"\", \"cause_detail\": row.cause_detail or \"\",\n",
     "        \"cause\": \"\", \"cause_detail\": \"\",\n",
     "tests/test_nl2sql_eval_cause.py::test_run_eval_persists_cause_and_terms"),

    ("V7 术语数永远未知（『无匹配术语』永不出现）",
     "src/octoever/api/pipeline.py",
     "        semantic_terms = len(resolve_result.matched_terms)\n",
     "        semantic_terms = None  # 变异：不记命中数\n",
     "tests/test_nl2sql_eval_cause.py::test_pipeline_reports_semantic_terms_tristate"),

    ("V8 create_all 兜底不补归因列（服务器上开跑就 Unknown column）",
     "src/octoever/models/utilities.py",
     "            (\"cause\", \"VARCHAR(32)\"),\n",
     "",
     "tests/test_nl2sql_eval.py::test_ensure_adds_metric_columns_to_an_existing_table"),
]
