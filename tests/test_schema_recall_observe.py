"""O-11 链路观测 · Schema 阶段的**内容**埋点（召回清单 / 列数 / 降级）。

此前 `schema` 事件只带 `elapsed_ms`、直方图只有 `(tenant, stage)` 两个标签 ⇒
「召回了哪几张表、得分多少、裁掉了什么」一处都没记，召回率与 Schema 准确率**算不出来**。

四条判据（各配必红变异，见文件末 `MUTATIONS`）：
① 正常召回 ⇒ 事件 `tables` 非空、内容就是检索器交回来的那份（⛔ 调用点必须显式要来源）；
② 向量失败走降级 ⇒ `status:"degraded"` 且 `tables` 仍是清单（⛔ 不是空列表 —— 空≠0）；
③ 事件里的表条目只有 `{table, score, via}` 三个键（⛔ 列名不进事件）；
④ 指标家族不出现表名/列名标签（标签只有 `(tenant_id, status)` 与 `(tenant_id, phase)`，
   否则按「租户 × 表数」把时序库基数炸开）。
"""

from __future__ import annotations

import pytest

from octoever.config import settings
from octoever.db.connector import TableInfo
from octoever.schema.retriever import SchemaRetriever

# 复用完整流水线打桩（schema / fewshot / cache / llm / validator / executor 全套）
from tests.test_pipeline_record_flag import env  # noqa: F401  —— pytest 认模块级 fixture


def _table(name, cols, fks=None):
    return TableInfo(
        name=name,
        columns=[{"name": c, "type": "TEXT", "nullable": True,
                  "primary_key": False, "comment": None} for c in cols],
        foreign_keys=fks or [],
    )


SAMPLE = [
    _table("users", ["id", "name", "email", "department_id"]),
    _table("departments", ["id", "dept_name"]),
    _table("orders", ["id", "user_id", "total", "created_at"],
           [{"column": "user_id", "referred_table": "users", "referred_column": "id"}]),
]


class _FakeConnector:
    """FK 扩展与样例用；样例关掉（`schema_sample_rows=0`）就只剩 FK 这条路要它。"""

    def get_all_tables_info(self):
        return list(SAMPLE)

    def get_multi_db_tables_info(self, db_names):
        return list(SAMPLE)

    def get_table_sample(self, name, limit=3, **_k):
        return []

    def get_table_sample_qualified(self, db, name, limit=3, **_k):
        return []


@pytest.mark.asyncio
async def test_retrieve_prompt_with_sources(monkeypatch, mock_embedding_provider, tmp_path):
    """🔴 判据③的前半：`sources` 只带表名 / 得分 / 来源，且列数只是**数量**。"""
    ret = SchemaRetriever(provider=mock_embedding_provider, persist_dir=str(tmp_path))
    await ret.index_tables(SAMPLE)
    monkeypatch.setattr(settings, "schema_sample_rows", 0)
    monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                        lambda *a, **k: _FakeConnector())

    prompt, src = await ret.retrieve_prompt("find users", top_k=3, role="admin",
                                            with_sources=True)
    assert prompt                       # 默认返回值仍是字符串；with_sources 才多给一份来源
    assert src["tables"], "召回清单不能是空的（空≠0，看板会读成没召回）"
    for e in src["tables"]:
        assert set(e) == {"table", "score", "via"}   # ⛔ 列名不进事件
        assert e["via"] in ("vector", "fk")
    # 得分必须真的来自检索器（`trace` 没交清单时 `retrieve_prompt` 会回落成 score=None
    # 的兜底条目 —— 那条兜底存在，所以这里要**钉住得分非空**，否则判据是空的）
    assert any(e["score"] is not None for e in src["tables"]), "得分没从检索器传回来"
    assert isinstance(src["columns_before"], int) and isinstance(src["columns_after"], int)
    assert src["columns_after"] > 0
    assert src["columns_before"] >= src["columns_after"]

    # 缺省（不传 with_sources）仍是纯字符串 ⇒ 老调用点与测试替身都不用改
    assert isinstance(await ret.retrieve_prompt("find users", top_k=3, role="admin"), str)


@pytest.mark.asyncio
async def test_done_schema_event_carries_recall_sources(env, monkeypatch):
    """🔴 判据①：检索器交回来的那份来源，必须原样进 `schema` 事件。

    变异：done 分支写成 `"tables": []`（或调用点漏传 `with_sources=True`）⇒ 本条红。
    """
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest

    seen_kwargs: list[dict] = []

    class _Stub:
        provider = None

        async def retrieve_prompt(self, *_a, **kw):
            seen_kwargs.append(kw)
            return ("[users]\nid INT", {
                "tables": [{"table": "users", "score": 0.91, "via": "vector"}],
                "columns_before": 8, "columns_after": 6,
            })

    async def _ensure(*_a, **_k):
        return _Stub()

    monkeypatch.setattr(P, "ensure_schema_indexed", _ensure)

    events: list[dict] = []
    await P.run_pipeline(NLQueryRequest(question="看用户"), "rid-o11-done",
                         on_event=events.append)
    assert seen_kwargs and seen_kwargs[0].get("with_sources") is True, (
        "调用点必须显式要来源，否则事件里永远没有召回清单")

    ev = [e for e in events if e.get("stage") == "schema"]
    assert len(ev) == 1
    assert ev[0]["status"] == "done"
    assert ev[0]["tables"] == [{"table": "users", "score": 0.91, "via": "vector"}]
    assert ev[0]["trimmed"] == {"before": 8, "after": 6}


@pytest.mark.asyncio
async def test_degraded_schema_event_still_lists_tables(env):
    """🔴 判据②：向量检索失败走降级时，事件里**照样**有表清单。

    `env` 的 `_SchemaStub.retrieve_prompt` 恒回空串 ⇒ 流水线走「全量 DDL」降级分支。
    变异：降级分支 `"tables": []` ⇒ 本条红（看板上会被读成「召回 0」）。
    """
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest

    events: list[dict] = []
    await P.run_pipeline(NLQueryRequest(question="看订单"), "rid-o11-deg",
                         on_event=events.append)

    ev = [e for e in events if e.get("stage") == "schema"]
    assert len(ev) == 1
    assert ev[0]["status"] == "degraded"
    assert ev[0]["tables"], "降级也必须有清单（空≠0）"
    assert len(ev[0]["tables"]) <= 15, "降级路径的 15 张上限不能破"
    for e in ev[0]["tables"]:
        assert set(e) == {"table", "score", "via"}
        assert e["via"] == "fallback"
        assert e["score"] is None, "降级没有得分 ⇒ None，⛔ 不填 0"


def test_metric_labels_never_include_table_names():
    """🔴 判据④：指标标签只有 `(tenant_id, status)` / `(tenant_id, phase)`。

    表名进 label ⇒ 基数按「租户 × 表数」爆炸。变异：给 labelnames 加一个表名维度 ⇒ 本条红。
    """
    from octoever import metrics_business as mb

    recall = mb._NL2SQL_SCHEMA_RECALL
    cols = mb._NL2SQL_SCHEMA_COLUMNS
    if recall is None or cols is None:
        pytest.skip("prometheus_client 未安装（本仓 extras 才有）")
    assert recall._labelnames == ("tenant_id", "status")
    assert cols._labelnames == ("tenant_id", "phase")


# 变异清单（`scripts/mutate.py` 只跑「判据自带 MUTATIONS」的文件）。
MUTATIONS = [
    ("V1 done 分支的事件不带召回清单（阶段仍是 done，内容丢了）",
     "src/octoever/api/pipeline.py",
     "        _emit({\"stage\": \"schema\", \"status\": \"done\",\n"
     "               \"elapsed_ms\": round((time.perf_counter()-t1)*1000),\n"
     "               \"tables\": _schema_tables_out,\n",
     "        _emit({\"stage\": \"schema\", \"status\": \"done\",\n"
     "               \"elapsed_ms\": round((time.perf_counter()-t1)*1000),\n"
     "               \"tables\": [],\n",
     "tests/test_schema_recall_observe.py::test_done_schema_event_carries_recall_sources"),

    ("V2 降级分支不带表清单（看板读成「召回 0」）",
     "src/octoever/api/pipeline.py",
     "               \"reason\": f\"fallback_ddl ({len(capped)}/{len(_visible_tables)})\",\n"
     "               \"tables\": _schema_tables_out,\n",
     "               \"reason\": f\"fallback_ddl ({len(capped)}/{len(_visible_tables)})\",\n"
     "               \"tables\": [],\n",
     "tests/test_schema_recall_observe.py::test_degraded_schema_event_still_lists_tables"),

    ("V3 检索器不填 trace（sources 恒空）",
     "src/octoever/schema/retriever.py",
     "            trace[\"tables\"] = out\n",
     "            trace[\"tables\"] = []  # 变异：不交清单\n",
     "tests/test_schema_recall_observe.py::test_retrieve_prompt_with_sources"),

    ("V4 指标标签带上表名（基数按租户×表数爆炸）",
     "src/octoever/metrics_business.py",
     "    \"NL2SQL Schema 阶段注入提示词的表数（Histogram；status ∈ done / degraded）\",\n"
     "    (\"tenant_id\", \"status\"),\n",
     "    \"NL2SQL Schema 阶段注入提示词的表数（Histogram；status ∈ done / degraded）\",\n"
     "    (\"tenant_id\", \"status\", \"table\"),\n",
     "tests/test_schema_recall_observe.py::test_metric_labels_never_include_table_names"),
]
