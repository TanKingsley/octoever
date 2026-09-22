"""阶段 1：`run_pipeline(record=...)` 开关 —— 智能调度的工具传 `record=False`。

`record=False` 的含义是「**这次运行不代表一次用户请求**」。它只抑制
「按请求留痕」的四样东西，**不抑制**「真实发生过的内部活动」：

| 抑制（`record=False` 时跳过） | 不抑制 |
|---|---|
| 查询历史 | 🔴 **能力闸门**（跳过 = agent 绕过模块开关） |
| 对话轮 + 建对话 | 语义缓存写入 |
| 审计 | few-shot 自动入库 |
| `_bm_request_duration` | 其余 `_bm_*`（stage / cache / validation / repair / **llm_tokens**） |

🔴 **最后一行是刻意的，与计划初稿不同**：计划初稿写「B6 指标一律关」，读
`metrics_business.py` 后发现 `nl2sql_llm_tokens_total` 记的是**真烧掉的 token** ——
屏蔽它等于让运维看板**少报模型开销**，与「监控成本」的目的正好相反。只有
`request_finished` 的语义是「单次请求总墙钟」，才该按请求抑制。

🔴 **每条用例都配反向对照组**（`record=True` 同路径必须留痕）。没有对照组的话，
「把留痕整个删掉」也能让实验组断言全绿 —— 那是空用例。
"""

from __future__ import annotations

import tempfile
import types

import pytest
from fastapi import HTTPException

from tests.test_api import MockEngine, _create_test_engine

TENANT = "t_record"


class _FakeCache:
    """语义缓存替身：`lookup` 恒 miss，但 **`store()` 被调用会记下来**（用例 5）。

    不能直接 `get_cache -> None` —— 那样「缓存写入没被 record 关掉」这条
    会因为缓存根本不存在而假过。
    """

    def __init__(self):
        self.stored: list[tuple[str, str]] = []

    async def lookup(self, question):
        return types.SimpleNamespace(source="miss")

    async def store(self, question, sql):
        self.stored.append((question, sql))


# ═══════════════════════════════════════════════════════════
# 脚手架
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def env(monkeypatch, mock_embedding_provider):
    """把 `run_pipeline` 的全部外部依赖换成可观测替身，返回可直接调用的 `run`。

    🔴 打桩一律打在 **`octoever.api.pipeline` 的命名空间**上：该模块是
    `from .deps import get_engine, ...` 直接绑名字的，打在 `deps` 上不生效
    （test_api.py 的注释踩过这坑，它为此额外补了 `pipeline.get_engine`）。
    """
    import octoever.utils.audit_log as audit_mod
    import octoever.utils.tenant_features as tf
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest
    from octoever.conversation.store import ConversationStore
    from octoever.db.connector import DatabaseConnector
    from octoever.db.executor import SQLExecutor
    from octoever.history.store import QueryHistoryStore
    from octoever.schema.retriever import SchemaRetriever

    _, db_url = _create_test_engine()
    chroma_dir = tempfile.mkdtemp(prefix="record_flag_chroma_")

    executor = SQLExecutor(DatabaseConnector(db_url).engine)
    connector = DatabaseConnector(db_url)
    schema_retriever = SchemaRetriever(
        provider=mock_embedding_provider, tenant_id=TENANT, persist_dir=chroma_dir)
    history = QueryHistoryStore(tenant_id=TENANT)
    conv = ConversationStore(tenant_id=TENANT)
    cache = _FakeCache()

    engine = MockEngine()
    monkeypatch.setattr(P, "get_engine", lambda *a, **k: engine)
    monkeypatch.setattr(P, "get_executor", lambda *a, **k: executor)
    # 🔴 `get_connector` 必须给**真的**（连到测试 sqlite）：Step 6 的表名/字段白名单
    # （`schema_table_names` / `schema_columns`）就是从它来的。给 None 或不打桩都会让
    # 白名单为空 ⇒ 校验报「表不存在」⇒ `validation_errors` 非空 ⇒ **缓存写入的前置条件
    # 不成立**（用例 5 的对照组因此假红过一次）。
    monkeypatch.setattr(P, "get_connector", lambda *a, **k: connector)
    monkeypatch.setattr(P, "get_schema_retriever", lambda *a, **k: schema_retriever)
    monkeypatch.setattr(P, "get_history_store", lambda *a, **k: history)
    monkeypatch.setattr(P, "get_conversation_store", lambda *a, **k: conv)
    monkeypatch.setattr(P, "get_cache", lambda *a, **k: cache)
    # ⚠️ `get_validator` **不打桩**：流水线在 Step 6 同步调 `validator.validate(...)`，
    # 返回 None 会 AttributeError（我第一版就这么写的）。真 validator 对纯 SQL 零依赖，
    # 用真的即可 —— test_api.py 同样只重置 `deps._validator` 而不是替换它。

    async def _no_db_profile(tenant_id="default", *, persist_dir=None):
        return ""

    monkeypatch.setattr(P, "get_db_profile", _no_db_profile)

    # `ensure_schema_indexed` 返回一个 `retrieve_prompt` 恒空的替身 —— 让流水线走
    # **降级分支**（直接取全表 DDL），那条分支用的正是上面那个真 `get_connector`，
    # 于是 schema_prompt 与白名单都非空。第一版把它写成返回 None，
    # `await None.retrieve_prompt(...)` 直接进 except ⇒ schema 为空。
    class _SchemaStub:
        async def retrieve_prompt(self, *_a, **_k):
            return ""

    async def _ensure_indexed(*_a, **_k):
        return _SchemaStub()

    monkeypatch.setattr(P, "ensure_schema_indexed", _ensure_indexed)

    # 意图分类会走 LLM 兜底（短问题必然命中）—— 换成纯规则短路，测试不发网络请求
    async def _intent(_q):
        return "query"

    monkeypatch.setattr(P, "_classify_intent", _intent)

    # 审计：计数而不落盘
    audits: list[tuple] = []
    monkeypatch.setattr(audit_mod, "audit", lambda *a, **k: audits.append(a))

    # B6 指标：逐个计数
    metrics: dict[str, list] = {}
    for short in ("_bm_request_duration", "_bm_llm_tokens", "_bm_stage_duration",
                  "_bm_cache", "_bm_validation", "_bm_repair", "_bm_execution"):
        def _mk(name):
            def _rec(*a, **k):
                metrics.setdefault(name, []).append(a)
            return _rec
        monkeypatch.setattr(P, short, _mk(short))

    tf._features_cache.clear()

    async def run(record: bool, question: str = "查询所有用户"):
        return await P.run_pipeline(
            NLQueryRequest(question=question), f"rid-{record}", tenant_id=TENANT,
            username="alice", record=record,
        )

    return types.SimpleNamespace(
        run=run, history=history, conv=conv, cache=cache,
        audits=audits, metrics=metrics,
    )


# ═══════════════════════════════════════════════════════════
# 1. 🔴 闸门不得被连带跳过（用例 #12）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_record_false_still_trips_capability_gate(monkeypatch):
    """🔴 模块关闭 + `record=False` ⇒ **仍然 403**。

    变异：把闸门挪进 `if record:` 分支（或把 `if not record: return` 写在闸门之前）
    ⇒ 本用例变红。这是整批最容易写错、后果最重的一条 —— agent 工具正是这样调进来的。

    这条不需要 `env`：闸门在流水线最开头，抛得出去就说明走到了。
    """
    import octoever.utils.tenant_features as tf
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest

    monkeypatch.setattr(tf, "get_features", lambda _tid: {"nl2sql": False})

    with pytest.raises(HTTPException) as ei:
        await P.run_pipeline(
            NLQueryRequest(question="查询所有用户"), "rid-gate",
            tenant_id=TENANT, record=False,
        )
    assert ei.value.status_code == 403
    assert "模块未开通" in ei.value.detail


# ═══════════════════════════════════════════════════════════
# 2. 历史 + 审计（用例 #7 / #8）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_record_false_skips_history_and_audit(env):
    """对照组先证明「真跑通了、真留痕了」，实验组再证明「留痕被抑制」。

    变异：去掉 `and record`（历史）或去掉 `if record:`（审计）⇒ 变红。
    """
    # 对照组 —— 没有这一半，下面两行 assert 在「流水线根本没跑起来」时也会绿
    r_ctrl = await env.run(record=True)
    assert r_ctrl["sql"], "对照组没产出 SQL —— 脚手架是坏的，后面的断言全部无效"
    assert len(env.history.list_all()) == 1, "对照组没写历史"
    assert len(env.audits) == 1, "对照组没写审计"

    # 实验组
    r_off = await env.run(record=False, question="换一个问题")
    assert r_off["sql"], "record=False 不该影响正常产出"
    assert len(env.history.list_all()) == 1, (
        "record=False 仍写了查询历史 —— 模型自己拟的子问题不该出现在用户的历史列表里"
    )
    assert len(env.audits) == 1, (
        "record=False 仍写了审计 —— 一次提问会写 N 条「查询」审计"
    )


# ═══════════════════════════════════════════════════════════
# 3. 对话轮（用例 #7）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_record_false_skips_conversation_turn(env):
    """🔴 这条比历史那条**更要紧**：子问题进了对话，下一轮 `contextualize`
    会把模型的子问题当成「用户上一句说的话」来补全指代。

    变异：整块不缩进进 `if record:` ⇒ 变红。
    """
    r_ctrl = await env.run(record=True)
    assert r_ctrl["conversation_id"], "对照组没建对话 —— 脚手架是坏的"
    assert env.conv.count_turns(r_ctrl["conversation_id"]) == 1, "对照组没追加对话轮"

    r_off = await env.run(record=False, question="换一个问题")
    assert r_off["conversation_id"] is None, (
        "record=False 仍建了对话 —— 工具子查询不该开一个新对话"
    )
    assert len(env.conv.list_all()) == 1, (
        "record=False 仍追加了对话轮 —— 会污染下一轮指代补全的上下文"
    )


# ═══════════════════════════════════════════════════════════
# 4. 🔴 只抑制「请求级」指标，不抑制「真实活动」指标（用例 #11 + 本批的修正）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_record_false_suppresses_only_request_level_metric(env):
    """`_bm_request_duration` 按请求抑制；**其余 B6 指标照记**。

    两半都有判别力：
    · 前半红 ⇐ 请求级耗时指标没被抑制（一次提问采样 N 次，看板被系统性拉偏）；
    · 后半红 ⇐ 有人把抑制写成了「所有 `_bm_*` 一起关」。

    🔴 后半是本批**刻意偏离计划初稿**的地方。`nl2sql_llm_tokens_total` 记的是
    真烧掉的 token —— 屏蔽它等于让运维看板**少报模型开销**，与监控成本的目的相反。
    拿掉后半这条断言，那次偏离就没有任何东西守着了。
    """
    await env.run(record=True)
    assert len(env.metrics["_bm_request_duration"]) == 1, "对照组没记请求级耗时"
    assert env.metrics["_bm_llm_tokens"], "对照组没记 token"

    before_tokens = len(env.metrics["_bm_llm_tokens"])
    before_stage = len(env.metrics["_bm_stage_duration"])
    await env.run(record=False, question="换一个问题")

    assert len(env.metrics["_bm_request_duration"]) == 1, (
        "record=False 仍上报了请求级耗时 —— 它的语义是「单次请求总墙钟」，"
        "工具子查询不是用户请求"
    )
    assert len(env.metrics["_bm_llm_tokens"]) > before_tokens, (
        "record=False 把 token 计数一起关了 —— 运维看板会**少报模型开销**，"
        "正好和监控成本相反。只该抑制 request_duration 这一个"
    )
    assert len(env.metrics["_bm_stage_duration"]) > before_stage, (
        "record=False 把阶段耗时一起关了 —— 阶段是真实发生过的内部活动"
    )


# ═══════════════════════════════════════════════════════════
# 5. 不该关的一样都不能关（用例 #9）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_record_false_keeps_semantic_cache_write(env):
    """🔴 `record=False` **不得**连带关掉语义缓存写入 —— 关掉 agent 流量永不暖缓存。

    变异：把 `if record:` 的范围扩到覆盖缓存写入那段 ⇒ 变红。

    顺带钉住一个正面的行为：工具子查询产出的 SQL **是真跑出来的**，值得沉淀。
    """
    await env.run(record=True)
    assert len(env.cache.stored) == 1, "对照组没写缓存 —— 脚手架是坏的（或缓存写条件变了）"

    await env.run(record=False, question="换一个问题")
    assert len(env.cache.stored) == 2, (
        "record=False 把语义缓存写入一起关了 —— agent 的流量永远暖不了缓存"
    )


# ═══════════════════════════════════════════════════════════
# 6. `cost_label` 接线（用例 #21 的下半段）
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_cost_label_reaches_engine(env, monkeypatch):
    """🔴 `cost_label` 必须真的透到 `engine.set_context`，且**默认仍是 `nl2sql`**。

    变异：把 `engine.set_context(label=cost_label, ...)` 改回硬编码
    `label="nl2sql"` ⇒ 本用例前半段变红。

    `label` 与 `record_type` 是两个维度：`record_type` 决定**预算归属**（agent 工具的
    SQL 花销记 `nl2sql`，因为钱确实花在 NL2SQL 能力上），`label` 只做**排障区分**。
    没有这条，「agent 自己拟的子问题」与「用户问的查询」在成本记录里就混成一片。
    调用侧那半段在 tests/test_agent_tools.py（断言工具传了 `cost_label="agent_tool"`）。
    """
    from octoever.api import pipeline as P
    from octoever.api.schemas import NLQueryRequest

    seen: list[str] = []

    class _E(MockEngine):
        def set_context(self, label=None, username="", tenant_id=None):
            seen.append(label)

    monkeypatch.setattr(P, "get_engine", lambda *a, **k: _E())

    await P.run_pipeline(NLQueryRequest(question="agent 的子问题"), "rid-label",
                         tenant_id=TENANT, username="alice", cost_label="agent_tool")
    assert seen == ["agent_tool"], f"cost_label 没透到 engine.set_context：{seen}"

    # 对照组：不传 ⇒ 默认值，存量调用点行为不变
    seen.clear()
    await P.run_pipeline(NLQueryRequest(question="用户的直接提问"), "rid-label2",
                         tenant_id=TENANT, username="alice")
    assert seen == ["nl2sql"], f"默认 label 变了，存量账目被改写：{seen}"
