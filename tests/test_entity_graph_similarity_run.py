"""全库串并挖掘：取数降级、三态、（不采样的）案件上限。"""
from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import ClassVar

import pytest

from octoever.db.executor import ExecuteResult
from octoever.entity_graph import similarity_run as S
from octoever.entity_graph.domain_pack import DomainPack, SimilaritySpec
from octoever.entity_graph.gates import GateContext, SchemaSnapshot
from octoever.validator.sql_validator import SQLValidator


class FakeExecutor:
    def __init__(self, *, columns, rows, success=True, error=None, truncated=False):
        for row in rows:
            assert len(row) == len(columns)
        self.result = ExecuteResult(
            success=success, sql="", columns=list(columns),
            rows=[tuple(r) for r in rows], row_count=len(rows),
            error=error, truncated=truncated, cost_guard={},
        )
        self.calls: list[dict] = []

    def validate(self, sql, allow_dml=False):
        return True, None

    def execute(self, sql, allow_dml=False, max_rows=None, tenant_id=None, guard_sql=None):
        self.calls.append({"sql": sql, "max_rows": max_rows})
        return self.result


class FakeCtx:
    def __init__(self, schema: SchemaSnapshot, gate: GateContext):
        self.schema = schema
        self.tenant_id = "t1"
        self._gate = gate

    def gate_context(self):
        return self._gate


def _spec(**over) -> SimilaritySpec:
    base = SimilaritySpec(
        case_table="case_info",
        case_columns={
            "case_id": "case_id", "case_type": "case_type",
            "crime_address": "crime_address", "happen_time": "happen_time",
            "amount": "total_loss_money", "text": "case_summary",
        },
    )
    for k, v in over.items():
        object.__setattr__(base, k, v)
    return base


def _pack(spec: SimilaritySpec | None) -> DomainPack:
    return DomainPack(pack_id="p", label="P", version="v1", nodes=(), edges=(),
                      similarity=spec)


ALL_COLS = {"case_id", "case_type", "crime_address", "happen_time",
            "total_loss_money", "case_summary", "delete_mark",
            "longitude", "latitude"}


def _schema(*, tables=("case_info",), cols=None) -> SchemaSnapshot:
    return SchemaSnapshot(table_names=set(tables),
                          columns={t: set(cols or ALL_COLS) for t in tables})


def _gate(executor) -> GateContext:
    return GateContext(tenant_id="t1", dialect="mysql", schema=SchemaSnapshot(),
                       validator=SQLValidator(dialect="mysql"), executor=executor,
                       audit_enabled=False, breaker_enabled=False)


def _rows(n=2):
    base = datetime(2026, 5, 1, 10, 0)  # noqa: DTZ001
    out = []
    for i in range(n):
        out.append([100 + i, 1, "杭州市西湖区文三路", base,
                    1000.0, "刷单 返利 垫付", 0, None, None])
    return out


COLS = ["case_id", "case_type", "crime_address", "happen_time",
        "total_loss_money", "text", "delete_mark", "longitude", "latitude"]


@pytest.fixture(autouse=True)
def _no_rls(monkeypatch):
    class _R:
        blocked = None
        applied = False
        sql = ""
        code = ""
        bypassed = False
        rule_ids: ClassVar[list] = []

    monkeypatch.setattr("octoever.utils.rls_policy.apply_rls",
                        lambda **kw: _R())


@pytest.fixture(autouse=True)
def _bigram(monkeypatch):
    async def _attach(cases):
        return "bigram", None

    monkeypatch.setattr(S, "_attach_vectors", _attach)


@pytest.fixture(autouse=True)
def _implicit_off(monkeypatch):
    """默认开关已改为开；这些用例只测接线，⛔ 真调模型。"""
    from octoever.entity_graph import implicit_features as IM

    monkeypatch.setattr(IM, "switch", lambda _tenant: False)


@pytest.fixture(autouse=True)
def _v6_profile(monkeypatch):
    """本文件测的是取数/聚类接线，口径固定在 v6；v7 转换另有专测。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_similarity_profile", "v6")


@pytest.fixture(autouse=True)
def _no_cluster_narrative(monkeypatch):
    """簇级模型说明 / S4 兜底另测；这里不连模型。"""
    from octoever.entity_graph import cluster_narrative, edge_fallback

    monkeypatch.setattr(cluster_narrative, "switch", lambda: False)
    monkeypatch.setattr(edge_fallback, "switch", lambda: False)


# ---------------------------------------------------------------- 解耦


def test_graph_run_does_not_piggyback_full_library_similarity():
    """🔴 图谱 `done` 不许再触发 S5：一次图谱查询不该对全量案件逐案调模型。

    变异：把 `similarity_run.analyze_for_run` 加回 `session.iter_events` ⇒ 红。
    """
    src = Path("src/octoever/entity_graph/session.py").read_text(encoding="utf-8")
    assert "similarity_run" not in src
    assert 'data["similarity"]' not in src


# ---------------------------------------------------------------- 三态


def test_no_source_is_evaluated_false():
    block = asyncio.run(S.analyze(FakeCtx(_schema(), _gate(FakeExecutor(columns=[], rows=[]))),
                                  _pack(None)))
    assert block["evaluated"] is False
    assert block["degraded"]["reason"] == "no_source"
    assert "clusters" not in block


def test_table_not_visible_degrades():
    block = asyncio.run(S.analyze(
        FakeCtx(_schema(tables=("other",)), _gate(FakeExecutor(columns=[], rows=[]))),
        _pack(_spec())))
    assert block["evaluated"] is False
    assert block["degraded"]["reason"] == "table_not_visible"


def test_missing_required_column_degrades_before_sql():
    ex = FakeExecutor(columns=[], rows=[])
    block = asyncio.run(S.analyze(
        FakeCtx(_schema(cols={"case_type"}), _gate(ex)), _pack(_spec())))
    assert block["evaluated"] is False
    assert block["degraded"]["reason"] == "missing_columns"
    assert ex.calls == []


def test_too_many_cases_degrades_without_sampling(monkeypatch):
    monkeypatch.setattr(S, "max_cases", lambda: 2)
    ex = FakeExecutor(columns=COLS, rows=_rows(3))
    block = asyncio.run(S.analyze(FakeCtx(_schema(), _gate(ex)), _pack(_spec())))
    assert block["evaluated"] is False
    assert block["degraded"]["reason"] == "too_many_cases"
    assert ex.calls[0]["max_rows"] == 3  # cap+1：多取一条只为判超限


# ---------------------------------------------------------------- 正常与文本降级


def test_bbox_sql_and_bigram_cluster():
    ex = FakeExecutor(columns=COLS, rows=_rows(2))
    block = asyncio.run(S.analyze(FakeCtx(_schema(), _gate(ex)), _pack(_spec())))
    assert block["evaluated"] is True
    assert block["text_mode"] == "bigram"
    assert block["case_count"] == 2
    assert len(block["clusters"]) == 1
    assert block["clusters"][0]["members"][0]["case_id"] == 100
    sql = ex.calls[0]["sql"]
    assert "case_summary AS text" in sql
    assert "delete_mark = 0" in sql


# ---------------------------------------------------------------- 数据范围（time_from/time_to）


def _ctx_range(ex, *, time_from="", time_to=""):
    ctx = FakeCtx(_schema(), _gate(ex))
    ctx.time_from = time_from
    ctx.time_to = time_to
    return ctx


def test_请求时间范围决定取数窗口_可宽于包默认():
    """🔴 静默截回包默认 = 设置写了不生效；判据必须看**实际执行的 SQL**。"""
    ex = FakeExecutor(columns=COLS, rows=_rows(2))
    asyncio.run(S.analyze(
        _ctx_range(ex, time_from="2025-01-01", time_to="2025-02-28"), _pack(_spec())))
    sql = ex.calls[0]["sql"]
    assert "2025-01-01" in sql      # 宽于包默认 180 天也按请求
    assert "2025-02-28" in sql
    assert "<=" in sql              # 上界必须进 WHERE（只给下界 = 范围外案件照进簇）


def test_没给范围仍用包默认窗口():
    from datetime import timedelta

    ex = FakeExecutor(columns=COLS, rows=_rows(2))
    asyncio.run(S.analyze(_ctx_range(ex), _pack(_spec())))
    sql = ex.calls[0]["sql"]
    expected = (datetime.now() - timedelta(days=180)).strftime("%Y-%m-%d")  # noqa: DTZ005
    assert expected in sql
    assert "<=" not in sql          # 上界只在请求给了 time_to 时出现


def test_text_fallback_when_report_tables_invisible():
    spec = _spec(case_text_sql="(SELECT r.report_content FROM case_report r "
                              "WHERE r.case_id = c.case_id)",
                 case_text_tables=("case_report",))
    ex = FakeExecutor(columns=COLS, rows=_rows(2))
    block = asyncio.run(S.analyze(FakeCtx(_schema(), _gate(ex)), _pack(spec)))
    assert block["evaluated"] is True
    assert block["degraded"]["reason"] == "text_fallback"
    assert "case_report" not in ex.calls[0]["sql"]


# ---------------------------------------------------------------- S3 隐性特征（默认关）


def test_implicit_keys_absent_when_switch_off(monkeypatch):
    """关闭态：载荷里**没有**这两个键 ⇒ 与接线前逐字节一致。"""
    from octoever.entity_graph import implicit_features as IM

    monkeypatch.setattr(IM, "switch", lambda tenant: False)
    ex = FakeExecutor(columns=COLS, rows=_rows(2))
    block = asyncio.run(S.analyze(FakeCtx(_schema(), _gate(ex)), _pack(_spec())))
    assert block["evaluated"] is True
    assert "features_status" not in block and "implicit" not in block


def test_implicit_on_reports_status_and_merges(monkeypatch):
    from octoever.entity_graph import implicit_features as IM

    calls = []

    async def _fake_extract(cases, **kw):
        calls.append(len(cases))
        return {"status": "ok", "reason": "",
                "results": [{"case_id": c["case_id"], "status": "ok",
                             "features": [{"key": "case_l3", "value": "电信网络诈骗"}]}
                            for c in cases],
                "extracted": len(cases), "failed": 0,
                "cache_hits": 0, "llm_calls": len(cases)}

    monkeypatch.setattr(IM, "switch", lambda tenant: True)
    monkeypatch.setattr(IM, "extract_cases", _fake_extract)
    ex = FakeExecutor(columns=COLS, rows=_rows(2))
    block = asyncio.run(S.analyze(FakeCtx(_schema(), _gate(ex)), _pack(_spec())))
    assert block["evaluated"] is True
    assert block["features_status"] == "ok"
    assert block["implicit"]["used"] is True
    assert block["implicit"]["llm_calls"] == 2
    assert calls == [2]          # 只抽一次，且喂的是本次读到的全部案件
    assert block["clusters"]     # 四种维度照旧聚合


def test_implicit_crash_degrades_to_structured_only(monkeypatch):
    """增强面炸了 ⇒ 状态如实报 failed，相似度照常 `evaluated=True`。"""
    from octoever.entity_graph import implicit_features as IM

    async def _boom(cases, **kw):
        raise RuntimeError("ollama 挂了")

    monkeypatch.setattr(IM, "switch", lambda tenant: True)
    monkeypatch.setattr(IM, "extract_cases", _boom)
    ex = FakeExecutor(columns=COLS, rows=_rows(2))
    block = asyncio.run(S.analyze(FakeCtx(_schema(), _gate(ex)), _pack(_spec())))
    assert block["evaluated"] is True
    assert block["features_status"] == "failed"
    assert block["implicit"]["used"] is False
    assert block["implicit"]["reason"] == "internal_error"
    assert block["case_count"] == 2


# ── 变异装置（数据范围）─────────────────────────────────────
# ⚠️ 只跑本文件：`pytest tests/test_entity_graph_similarity_run.py --no-cov`

MUTATIONS = [
    ("S5-T1 请求的时间范围被静默丢回包默认（设置写了不生效）",
     "src/octoever/entity_graph/similarity_run.py",
     ("    since = req_from or (\n"
      "        datetime.now() - timedelta(days=max(1, int(spec.max_days))))  # noqa: DTZ005"),
     ("    since = datetime.now() - timedelta(days=max(1, int(spec.max_days)))"
      "  # noqa: DTZ005"),
     ("tests/test_entity_graph_similarity_run.py::"
      "test_请求时间范围决定取数窗口_可宽于包默认")),

    ("S5-T2 只有下界没有上界（范围外案件照进簇）",
     "src/octoever/entity_graph/similarity_run.py",
     ("    if until is not None:\n"
      "        where.append(f\"c.{spec.case_columns['happen_time']} <= :until\")"),
     ("    if False:\n"
      "        where.append(f\"c.{spec.case_columns['happen_time']} <= :until\")"),
     ("tests/test_entity_graph_similarity_run.py::"
      "test_请求时间范围决定取数窗口_可宽于包默认")),
]
