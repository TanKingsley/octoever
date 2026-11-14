"""本体增强（实验）：用语义命中的表影响 Step 1 选表。

三个口径：

1. 🔴 **关闭开关 ⇒ 一个字节都不变**：不传 `prefer_tables` 时顺序/内容原样，
   pipeline 也**不带**这个 kwarg（老替身与旧实现不必改）。
2. 🔴 **命中表提前 + 没召回的表补齐**，但 ⛔ **不删除**任何已召回表 ——
   召回面仍由向量检索决定，本体只做「加权重排 + 补漏」。
3. 🔴 **补表必须过表范围 + 列级 ACL**（补齐路径和向量召回一样会进提示词，
   漏裁等于给本体开一条绕过权限的后门）；跨库同名**无法确定就不补**（⛔ 别赌第一个）。
"""
from __future__ import annotations

import types

import pytest

from octoever.db.connector import TableInfo
from octoever.schema.retriever import (
    SchemaRetriever,
    _bare_table_name,
    apply_table_preferences,
)

TENANT = "t_record"


def _t(name: str, db_name: str = "") -> TableInfo:
    return TableInfo(name=name, columns=[], foreign_keys=[], db_name=db_name)


# ═══════════════════════════════════════════════════════════
#  1. 纯函数：顺序 / 补齐 / 歧义
# ═══════════════════════════════════════════════════════════

def test_bare_table_name_strips_db_and_quotes():
    assert _bare_table_name("db.Orders") == "orders"
    assert _bare_table_name("`orders`") == "orders"


@pytest.mark.parametrize("preferred", [None, []])
def test_no_preferred_keeps_order_and_contents(preferred):
    """关闭模式：⛔ 顺序、内容、数量都不动（逐字节不变的入口）。"""
    tables = [_t("a"), _t("b"), _t("c")]
    ordered, extra = apply_table_preferences(tables, preferred, lookup=lambda n: [])
    assert [t.name for t in ordered] == ["a", "b", "c"]
    assert extra == []


def test_preferred_tables_move_to_front_without_dropping():
    tables = [_t("a"), _t("b"), _t("c")]
    ordered, extra = apply_table_preferences(tables, ["c", "b"])
    assert [t.name for t in ordered] == ["c", "b", "a"]
    assert extra == []
    # ⛔ 不删除：召回面不因本体而收窄
    assert {t.name for t in ordered} == {"a", "b", "c"}


def test_preferred_matching_is_qualified_and_case_insensitive():
    tables = [_t("orders", db_name="sales"), _t("users")]
    ordered, _ = apply_table_preferences(tables, ["Orders", "sales.ORDERs"])
    assert ordered[0].name == "orders"


def test_missing_preferred_is_supplemented_once():
    tables = [_t("users")]
    orders = _t("orders")
    ordered, extra = apply_table_preferences(
        tables, ["orders", "orders"], lookup=lambda n: [orders])
    assert extra == [orders]
    assert [t.name for t in ordered] == ["users", "orders"]


def test_ambiguous_name_is_not_guessed():
    """跨库同名（>1 候选）⇒ 放弃补齐：补错表比不补更糟。"""
    tables = [_t("users")]
    ordered, extra = apply_table_preferences(
        tables, ["orders"],
        lookup=lambda n: [_t("orders", db_name="a"), _t("orders", db_name="b")])
    assert extra == []
    assert [t.name for t in ordered] == ["users"]


def test_lookup_failure_does_not_break_retrieval():
    def boom(_n):
        raise RuntimeError("connector down")

    ordered, extra = apply_table_preferences([_t("users")], ["orders"], lookup=boom)
    assert [t.name for t in ordered] == ["users"]
    assert extra == []


def test_supplement_is_capped():
    """术语片段带多个 JOIN 时别把整库拖进提示词。"""
    _, extra = apply_table_preferences(
        [], [f"t{i}" for i in range(10)], lookup=lambda n: [_t(n)], max_extra=5)
    assert len(extra) == 5


# ═══════════════════════════════════════════════════════════
#  2. 检索入口转发
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_retrieve_prompt_forwards_prefer_tables(monkeypatch, mock_embedding_provider,
                                                      tmp_path):
    ret = SchemaRetriever(provider=mock_embedding_provider,
                          persist_dir=str(tmp_path), enable_rerank=False)
    seen: dict = {}

    async def _fake_retrieve(question, top_k=5, expand_fk=True, role=None, *,
                             trace=None, prefer_tables=None):
        seen["prefer_tables"] = prefer_tables
        return []

    monkeypatch.setattr(ret, "retrieve", _fake_retrieve)
    # `retrieve_prompt` 会无条件建 connector（即使表为空）；不打桩会去连真库。
    monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                        lambda *a, **k: types.SimpleNamespace())

    prompt, sources = await ret.retrieve_prompt(
        "q", with_sources=True, prefer_tables=["orders"])

    assert prompt == ""
    assert sources["tables"] == []
    assert seen["prefer_tables"] == ["orders"]


def test_preference_lookup_respects_scope_and_acl(monkeypatch, mock_embedding_provider,
                                                  tmp_path):
    """🔴 补表路径必须和向量召回同口径：白名单外 / 整表列被裁的表**不许**被补进来。

    这条钉住的是「本体有一票补表权」的那道门 —— 少了它，语义层配置里写一张
    本空间无权访问的表，就能绕过表范围与列级 ACL 进提示词。
    """
    ret = SchemaRetriever(provider=mock_embedding_provider, persist_dir=str(tmp_path),
                          tenant_id="t1", datasource_id="ds1", db_name="main",
                          enable_rerank=False)

    class _Conn:
        def get_all_tables_info(self):
            return [_t("orders"), _t("users"), _t("secret")]

    class _Scope:
        def get_table_scope(self, tenant_id, ds_id, db_name=None):
            return {"orders", "users"}  # secret 在业务表白名单外

    monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                        lambda *a, **k: _Conn())
    monkeypatch.setattr("octoever.utils.datasource_store.get_datasource_store",
                        lambda: _Scope())
    # 列级 ACL 的真实实现会整表裁掉；这里模拟「users 对当前角色不存在」
    monkeypatch.setattr(SchemaRetriever, "_visible_tables",
                        lambda self, tables, role: [t for t in tables if t.name != "users"])

    lookup = ret._preference_lookup("viewer")

    assert [t.name for t in lookup("orders")] == ["orders"]
    assert lookup("secret") == [], "白名单外的表被本体补进了提示词"
    assert lookup("users") == [], "整表列被裁的表仍被补进来"


# ═══════════════════════════════════════════════════════════
#  3. 流水线接线：只在开关打开时把 hints 送进 Step 1
# ═══════════════════════════════════════════════════════════

# 复用既有流水线脚手架（全部外部依赖已打桩）：import 进来的 fixture 在本模块同样可见。
from tests.test_pipeline_record_flag import env as record_flag_env  # noqa: E402,F401


@pytest.mark.asyncio
async def test_pipeline_passes_hints_only_when_ontology_on(record_flag_env, monkeypatch):
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest
    from octoever.semantic.ontology import OntologyContext
    from octoever.semantic.resolver import ResolveResult

    calls: list[dict] = []

    class _Rec:
        provider = None

        async def retrieve_prompt(self, *_a, **kw):
            calls.append(dict(kw))
            return ""

    async def _ensure(*_a, **_k):
        return _Rec()

    monkeypatch.setattr(P, "ensure_schema_indexed", _ensure)

    def _fake_resolve(self, question):
        return ResolveResult(context=OntologyContext(table_hints=["orders"]))

    monkeypatch.setattr(
        "octoever.semantic.resolver.SemanticResolver.resolve", _fake_resolve)

    await P.run_pipeline(NLQueryRequest(question="订单数", use_ontology=True), "rid-onto",
                         tenant_id=TENANT, username="alice")
    assert calls and calls[0].get("prefer_tables") == ["orders"], (
        "开关打开却没把语义命中表送进 Step 1 —— 本体等于没参与检索")

    calls.clear()
    await P.run_pipeline(NLQueryRequest(question="订单数"), "rid-off",
                         tenant_id=TENANT, username="alice")
    assert calls, "Step 1 压根没走到 —— 前置不成立"
    assert "prefer_tables" not in calls[0], (
        "关闭开关仍传 prefer_tables ⇒ 存量选表被改动")


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_ontology_retrieval.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ('R1 语义命中表不参与选表 ⇒ 开关打开也只改提示词，本体没进检索',
     "src/octoever/schema/retriever.py",
     "    if not preferred:\n        return list(tables), []",
     "    if not preferred or True:\n        return list(tables), []",
     "tests/test_ontology_retrieval.py::test_preferred_tables_move_to_front_without_dropping"),

    ('R2 跨库同名时赌第一个 ⇒ 补进错误的库的表（比不补更糟）',
     "src/octoever/schema/retriever.py",
     "            if len(found) != 1:\n                continue",
     "            if not found:\n                continue",
     "tests/test_ontology_retrieval.py::test_ambiguous_name_is_not_guessed"),

    ('R3 流水线漏传 hints ⇒ 整条本体选表链路静默失效',
     "src/octoever/api/pipeline.py",
     "            **({\"prefer_tables\": ontology_hints} if ontology_hints else {}))",
     "            **({\"prefer_tables\": []} if ontology_hints else {}))",
     "tests/test_ontology_retrieval.py::test_pipeline_passes_hints_only_when_ontology_on"),

    ('R4 开关关闭也送 hints ⇒ 用户没勾却改变选表（存量行为被改）',
     "src/octoever/api/pipeline.py",
     "        if use_ontology and resolve_result.context is not None:",
     "        if resolve_result.context is not None:",
     "tests/test_ontology_retrieval.py::test_pipeline_passes_hints_only_when_ontology_on"),

    ('R5 retrieve_prompt 不转发 prefer_tables ⇒ 接线断在最后一跳',
     "src/octoever/schema/retriever.py",
     "        tables = await self.retrieve(question, top_k=top_k, role=role, trace=_trace,\n"
     "                                     prefer_tables=prefer_tables)",
     "        tables = await self.retrieve(question, top_k=top_k, role=role, trace=_trace)",
     "tests/test_ontology_retrieval.py::test_retrieve_prompt_forwards_prefer_tables"),

    ('R6 补表不看业务表白名单 ⇒ 本体能把范围外的表拖进提示词（越权面）',
     "src/octoever/schema/retriever.py",
     "                if scope is not None and t.name not in scope:\n                    continue",
     "                if False:\n                    continue",
     "tests/test_ontology_retrieval.py::test_preference_lookup_respects_scope_and_acl"),

    ('R7 补表不看列级 ACL ⇒ 整表列被裁的表仍以表名进提示词',
     "src/octoever/schema/retriever.py",
     "        if role is not None:\n            pool = self._visible_tables(pool, role)",
     "        if False:\n            pool = self._visible_tables(pool, role)",
     "tests/test_ontology_retrieval.py::test_preference_lookup_respects_scope_and_acl"),
]
