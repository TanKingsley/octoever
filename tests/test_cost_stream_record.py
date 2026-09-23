"""成本记账三出口（v0.114）：流式不漏、归属不错、主键不撞。

守的是**记账完整性**的行为契约，不是「跑得通」：

· 三个出口（`ainvoke` / `astream` / `async_client` 垫片）各记**恰好一笔**；
· 同一秒、同模型、同 label 的连续两笔**都**落库（主键不撞丢）；
· 归属取自**请求级 contextvar** ⇒ 13 个轻量角色的账不再落 default 空间；
· 记账自身出问题**绝不**影响推理产出。

每条用例的变异说明写在 docstring 里 —— 本仓铁律：**没红的用例是空用例**。

⚠️ 本文件的 fixture 自己清 `invalidate_models_cache()`。既有 `test_cost_store.py::cost_env`
只清 `_stores`/`_nl2sql_stores`/`_record_stores`，**漏了模型缓存** —— 而模型缓存
（`_models_cache`）里存的是「哪些模型、什么价」，跨用例残留会让记账金额串台。
"""

from __future__ import annotations

import ast
import asyncio
import logging
import warnings
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage

import octoever.cost.store as CS
from octoever.cost.store import (
    RECORD_TYPE_AGENT,
    CostModel,
    CostRecord,
    CostTrackingLLM,
    _get_record_store,
    _new_record_id,
    get_cost_store,
    invalidate_models_cache,
    record_llm_usage,
)
from octoever.llm.langchain_agent import astream_completion
from octoever.utils.audit_log import set_tenant_context
from octoever.utils.cost_context import set_cost_user

# ═══════════════════════════════════════════════════════════
#  脚手架
# ═══════════════════════════════════════════════════════════


@pytest.fixture
def cost_env(tmp_path, monkeypatch):
    """重定向 project_root + 清空**全部**成本单例（含模型缓存与 warn 去重表）。"""
    import octoever.config as _cfg

    monkeypatch.setattr(_cfg.Settings, "project_root", property(lambda self: tmp_path))
    _reset()
    yield tmp_path
    _reset()


def _reset() -> None:
    CS._stores.clear()
    CS._nl2sql_stores.clear()
    CS._record_stores.clear()
    invalidate_models_cache()
    # `_warn_once` 的进程级去重表：不清的话「只打一条 WARN」类用例第二次跑就观察不到
    CS._warned_keys.clear()


def _seed(identifier: str = "m1", tenant_id: str = "default", **kw) -> None:
    """在租户下建一个成本模型（单价 1.0/百万 token ⇒ 1000 输入 token = 0.001 元）。"""
    get_cost_store(tenant_id).create_model(CostModel(
        identifier=identifier, name=kw.pop("name", identifier), provider="internal",
        pricing_mode=kw.pop("pricing_mode", "token"),
        input_price=kw.pop("input_price", 1.0),
        output_price=kw.pop("output_price", 1.0), **kw))
    invalidate_models_cache()  # 🔴 模型缓存是跨用例的单例，必须显式失效


def _rows(record_type: str = "nl2sql", tenant_id: str = "default") -> list[CostRecord]:
    return _get_record_store(record_type, tenant_id).get_records(days=365)


async def _drain() -> None:
    """让 `_record` 里 `ensure_future` 出去的记账任务跑完（记账不 await）。"""
    for _ in range(5):
        await asyncio.sleep(0)


class _Resp:
    """最小 LLM 响应：只要 `response_metadata` / `usage_metadata` 两个属性。"""

    def __init__(self, model_name: str = "m1", in_t: int = 0, out_t: int = 0,
                 via_usage_metadata: bool = False):
        self.response_metadata: dict = {"model_name": model_name}
        if via_usage_metadata:
            self.usage_metadata = {"input_tokens": in_t, "output_tokens": out_t,
                                   "total_tokens": in_t + out_t}
        else:
            self.response_metadata["token_usage"] = {
                "prompt_tokens": in_t, "completion_tokens": out_t,
                "total_tokens": in_t + out_t}


class _Usage:
    def __init__(self, p: int, c: int):
        self.prompt_tokens = p
        self.completion_tokens = c
        self.total_tokens = p + c


class _Chunk:
    """最小 OpenAI 兼容 chunk（`_consume` 读 `choices[0].delta`，尾部块才带 usage）。"""

    def __init__(self, content: str = "", usage=None, with_choices: bool = True):
        delta = SimpleNamespace(content=content, reasoning_content="")
        self.choices = [SimpleNamespace(delta=delta)] if with_choices else []
        self.usage = usage


class _FakeInnerOpenAI:
    """假 ChatOpenAI：**有** `async_client` ⇒ `astream_completion` 走 `_run_openai` 通道。"""

    def __init__(self, model_name: str = "m1", in_t: int = 1000, out_t: int = 500,
                 chunks: int = 3, streaming: bool = True):
        self.model_name = model_name
        self.model = model_name
        self.tokens = (in_t, out_t)
        self.chunks = chunks
        self.streaming = streaming
        self.async_client = self  # 垫片与 `astream_completion` 都直接调 `.create`

    async def create(self, *a, **kw):
        if not self.streaming:
            # `stream=False`：返回**不可异步迭代**的响应 ⇒ 垫片走「立即记一笔」分支
            return SimpleNamespace(usage=_Usage(*self.tokens))
        return self._gen()

    async def _gen(self):
        for i in range(self.chunks):
            last = i == self.chunks - 1
            yield _Chunk("片段", usage=_Usage(*self.tokens) if last else None)


class _FakeInnerGeneric:
    """假本地模型（ChatOllama 之流）：**无** `async_client` ⇒ 走通用 `astream` 通道。"""

    def __init__(self, model_name: str = "m1", in_t: int = 1000, out_t: int = 500):
        self.model_name = model_name
        self.model = model_name
        self.tokens = (in_t, out_t)

    async def astream(self, messages, **kw):
        in_t, out_t = self.tokens
        yield AIMessageChunk(content="前半")
        # 🔴 真实流只在**末块**带 usage（langchain-openai 就是这么挂的）
        yield AIMessageChunk(content="后半", usage_metadata={
            "input_tokens": in_t, "output_tokens": out_t, "total_tokens": in_t + out_t})


class _NoUsageGeneric:
    """既不暴露 `async_client`，`astream` 也不给 usage —— 模拟「端点不回传用量」。"""

    model_name = "m1"
    model = "m1"

    async def astream(self, messages, **kw):
        yield AIMessageChunk(content="没有用量的一段")


class _PoolStub:
    def mark_success(self, entry):
        pass

    def mark_failure(self, entry):
        pass


# ═══════════════════════════════════════════════════════════
#  1 / 1b. OpenAI 兼容通道（async_client 垫片）
# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_openai_stream_records_exactly_one(cost_env):
    """🔴 走 `_run_openai`（裸打 `async_client.create`）的流式 ⇒ **恰好 1 笔**，token 正确。

    变异：去掉 `CostTrackingLLM.async_client` 属性（`__getattr__` 转发回内层裸 llm）
    ⇒ 0 笔 ⇒ 变红。这正是生产日志里 13 次
    `[cost] LLM stream ... input=1086tok output=6526tok` 的成因：usage 拿到了、没人记账。
    """
    _seed()
    inner = _FakeInnerOpenAI(in_t=1086, out_t=6526)
    llm = CostTrackingLLM(inner, label="nl2sql", record_type="nl2sql")

    text, _reasoning, usage = await astream_completion(llm, [HumanMessage("hi")])

    assert text == "片段片段片段", "垫片改动了流的内容"
    # OpenAI 通道的 usage 是 SDK 对象（`_run_generic` 那条才是 dict），两者都要认
    assert (usage.prompt_tokens, usage.completion_tokens) == (1086, 6526)
    await _drain()
    rows = _rows()
    assert len(rows) == 1, f"应恰好记 1 笔，实得 {len(rows)}"
    assert rows[0].input_tokens == 1086 and rows[0].output_tokens == 6526
    assert rows[0].username == ""  # 没上下文、没显式入参 ⇒ 未归属（另有一条 WARN 守着）


@pytest.mark.asyncio
async def test_openai_nonstream_shim_records_once(cost_env):
    """`stream=False` ⇒ 响应不可 `__aiter__` ⇒ 垫片按 `response.usage` **立即记一笔**。

    变异：垫片只处理可迭代分支（不可迭代时直接 `return resp`）⇒ 0 笔 ⇒ 变红。
    """
    _seed()
    llm = CostTrackingLLM(_FakeInnerOpenAI(in_t=10, out_t=20, streaming=False),
                          label="nl2sql", record_type="nl2sql")

    resp = await llm.async_client.create(model="m1")

    assert resp.usage.prompt_tokens == 10
    await _drain()
    rows = _rows()
    assert len(rows) == 1 and rows[0].input_tokens == 10 and rows[0].output_tokens == 20


# ═══════════════════════════════════════════════════════════
#  2 / 3. 通用 astream 通道（含经 FailoverLLM 穿透）
# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_generic_stream_records_once(cost_env):
    """🔴 无 `async_client` ⇒ 走 `_run_generic` → `llm.astream` ⇒ **恰好 1 笔**。

    变异：只做 `async_client` 垫片、不给 `CostTrackingLLM` 加 `astream` 出口 ⇒ 0 笔 ⇒ 变红。
    """
    _seed()
    llm = CostTrackingLLM(_FakeInnerGeneric(), label="insight", record_type="nl2sql")

    text, _r, usage = await astream_completion(llm, [HumanMessage("hi")])

    assert text == "前半后半"
    assert usage["prompt_tokens"] == 1000
    await _drain()
    assert len(_rows()) == 1


@pytest.mark.asyncio
async def test_generic_stream_through_failover_records_once(cost_env):
    """🔴 经 `FailoverLLM`（模型池）穿透后仍**恰好 1 笔**，且不重复。

    每个池候选本身就是 `CostTrackingLLM`（`_build_llm` 自动 wrap）⇒ 记账落在
    「真正花的那个候选」上。变异：候选不包代理（或代理再包一层）⇒ 0 笔 / 2 笔 ⇒ 变红。
    """
    _seed()
    from octoever.llm.model_pool import FailoverLLM

    inner = _FakeInnerGeneric()
    cand = CostTrackingLLM(inner, label="insight", record_type="nl2sql")
    pool = _PoolStub()

    def _boom():
        raise AssertionError("候选健康时不该回退单模型")

    fo = FailoverLLM(candidates_fn=lambda: [(cand, "c1", object(), pool)],
                     fallback_builder=_boom, temperature=0.3, model_name="m1")

    text, _r, usage = await astream_completion(fo, [HumanMessage("hi")])

    assert text == "前半后半"
    assert usage is not None, "usage 没传出来，本用例对记账退化成空用例"
    await _drain()
    rows = _rows()
    assert len(rows) == 1, f"应为 1 笔，实得 {len(rows)}"


# ═══════════════════════════════════════════════════════════
#  4 / 5. 主键：同秒不撞、撞了要重试
# ═══════════════════════════════════════════════════════════


def test_same_second_same_model_two_records(cost_env, monkeypatch):
    """🔴 同一秒 + 同模型 + 同 label 的**两笔**都必须落库。

    变异：把 `_new_record_id` 改回 `_hash_id(model_id + task_id + _now())` ⇒ 两条同 id
    ⇒ 第一笔落库、第二笔 IntegrityError 被外层 except 吞掉 ⇒ 库里只有 1 条 ⇒ 变红。
    ⚠️「同秒同模型同 label」不是理论情形：3 路候选并行、空输出关思考重试都是这样。
    """
    monkeypatch.setattr(CS, "_now", lambda: "2026-09-23 10:00:00")  # 钉死到秒，必然同秒
    store = get_cost_store("default")

    store.add_record(CostRecord(model_id="m1", model_name="M", task_id="nl2sql", cost=0.1))
    store.add_record(CostRecord(model_id="m1", model_name="M", task_id="nl2sql", cost=0.1))

    rows = _rows("extraction")
    assert len(rows) == 2, f"同秒两笔只剩 {len(rows)} 条 —— 主键撞掉了一笔真钱"
    assert rows[0].id != rows[1].id


def test_new_record_id_is_unique_within_second():
    """`_new_record_id` 是**唯一**生成点：同秒连续 200 次全不相同（不依赖时钟精度）。"""
    ids = {_new_record_id("m1", "nl2sql") for _ in range(200)}
    assert len(ids) == 200


def test_primary_key_collision_retries_with_new_id(cost_env):
    """🔴 主键真撞上（调用方显式给了重复 id）⇒ **换一个新 id 重试**，不丢账。

    变异：去掉 `_insert_record` 的重试循环 ⇒ IntegrityError 直接抛出 ⇒ 变红。
    """
    store = get_cost_store("default")
    store.add_record(CostRecord(id="dup", model_id="m1", model_name="M", cost=0.1))

    r = store.add_record(CostRecord(id="dup", model_id="m1", model_name="M", cost=0.2))

    assert r.id and r.id != "dup", "撞主键后没换 id"
    rows = _rows("extraction")
    assert len(rows) == 2, f"重试没成功，只剩 {len(rows)} 条"
    assert sorted(x.cost for x in rows) == [0.1, 0.2]


def test_non_integrity_error_is_not_swallowed(cost_env, monkeypatch):
    """🔴 重试**只**吞 `IntegrityError` —— 别的异常必须原样上抛，不被重试掩盖。

    变异：`except Exception` ⇒ 真错误被吞成一句「连续 3 次冲突」的误导日志 ⇒ 变红。
    """
    store = get_cost_store("default")
    monkeypatch.setattr(CS, "_record_to_row",
                        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom")))

    with pytest.raises(RuntimeError, match="boom"):
        store.add_record(CostRecord(model_id="m1", cost=0.1))


# ═══════════════════════════════════════════════════════════
#  6 / 7. 两套计价口径：分派 + 对称
# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_record_type_extraction_dispatches_to_extraction_pricer(cost_env):
    """🔴 `record_llm_usage(record_type="extraction")` 必须**真落库**。

    变异：去掉 `record_llm_usage` 里按 `record_type` 的分派，一律走 `_do_record`
    ⇒ 它调 `store.add()` 而提取侧 `CostStore` 只有 `add_record()`
    ⇒ AttributeError 被 except 吞成一条 warning ⇒ 0 条 ⇒ 变红。
    """
    _seed()
    await record_llm_usage(_Resp("m1", 1000, 0), label="extraction",
                           record_type="extraction")

    rows = _rows("extraction")
    assert len(rows) == 1, "提取侧的账静默没记上"
    assert rows[0].cost == pytest.approx(0.001)


@pytest.mark.asyncio
async def test_extraction_pricer_reads_usage_metadata(cost_env):
    """🔴 提取侧也要认顶层 `usage_metadata`（流式出口只能从这里拿用量）。

    变异：去掉 `record_extraction_cost` 里的 `usage_metadata` 兜底 ⇒ token 全 0
    ⇒ `cost_val <= 0` 跳过 ⇒ 0 条 ⇒ 变红。
    """
    _seed()
    await record_llm_usage(_Resp("m1", 1000, 500, via_usage_metadata=True),
                           label="extraction", record_type="extraction")

    rows = _rows("extraction")
    assert len(rows) == 1
    assert (rows[0].input_tokens, rows[0].output_tokens) == (1000, 500)


@pytest.mark.asyncio
async def test_periodic_pricing_mode_warns_once_and_records_nothing(cost_env, caplog):
    """🔴 `periodic`（包月）未实现 ⇒ 不产生记录，但**必须留下一条 WARN**。

    变异：改回静默 `continue` ⇒ 日志里什么也没有 ⇒ 变红。
    以前的表现是「这个模型一分钱记录都不产生」而无人察觉 —— 正是本批要消灭的静默缺口。
    """
    _seed("m-periodic", pricing_mode="periodic", periodic_cost=100.0)
    resp = _Resp("m-periodic", 1000, 0)

    with caplog.at_level(logging.WARNING, logger="octoever.cost.store"):
        await CS._do_record(resp, "nl2sql", "u1")
        await CS._do_record(resp, "nl2sql", "u1")  # 第二次不该再打

    assert _rows() == []
    hits = [r for r in caplog.records if "periodic" in r.message]
    assert len(hits) == 1, f"应为 1 条 WARN，实得 {len(hits)}"


# ═══════════════════════════════════════════════════════════
#  8 / 9 / 10. 归属：请求级 contextvar
# ═══════════════════════════════════════════════════════════


#: 🔴 字面量（不是从代码里 import 出来的常量）—— 它同时是**哨兵**：
#: 新增/删除轻量角色时必须有人来看一眼这个测试（与 test_cost_store.py 的
#: `per_module` 字面量断言同一族手法）。
LIGHT_ROLES = (
    "precheck", "context", "dbprofile", "semantic", "chat", "meta", "explain",
    "analyze", "dag-summary", "emptydiag", "rag", "scorer", "timeresolve",
)


@pytest.mark.asyncio
@pytest.mark.parametrize("role", LIGHT_ROLES)
async def test_light_role_lands_on_request_tenant_not_default(cost_env, role):
    """🔴 轻量角色的账落**真实租户 + 真实用户名**，不再落 default 空间且无归属。

    这 13 个角色经 `_get_light_llm(role)` 构造，构造期 `tenant_id` 停在 `"default"`、
    `username` 停在 `""` —— 那是**没人指定**，不是「有人指定了 default」。
    变异：`_resolve_owner` 里改成「显式入参优先」（或干脆不读 contextvar）
    ⇒ tenant 落回 `"default"`，而 default 空间没有这个模型 ⇒ **0 条** ⇒ 变红。
    生产日志实证 `[成本] dbprofile user=`。

    ⚠️ 只给 t_acme 播模型（`cost_models.identifier` 是**全局** unique，两个租户
    不能有同名模型）——「落错空间」的判据因此是「t_acme 里没有」。
    """
    _seed(tenant_id="t_acme")

    set_tenant_context("t_acme")
    set_cost_user("alice")  # 构造期默认值是 "default"/""，请求级身份更具体
    await record_llm_usage(_Resp("m1", 1000, 0), label=role,
                           record_type="nl2sql", username="", tenant_id="default")

    mine = _rows("nl2sql", "t_acme")
    assert len(mine) == 1, f"{role} 的账没落到真实租户"
    assert mine[0].username == "alice"
    assert mine[0].task_id == role, "label 丢了，排障时看不出是哪个角色花的钱"


@pytest.mark.asyncio
async def test_explicit_args_used_when_no_request_context(cost_env):
    """后台任务（不经中间件）⇒ contextvar 为空 ⇒ **回落到显式入参**。

    变异：`_resolve_owner` 只读 contextvar、不留兜底 ⇒ 后台任务的账全落 default ⇒ 变红。
    """
    _seed(tenant_id="t_bg")
    set_tenant_context(None)
    set_cost_user(None)

    await record_llm_usage(_Resp("m1", 1000, 0), label="crawl-sched",
                           record_type="nl2sql", username="scheduler", tenant_id="t_bg")

    rows = _rows("nl2sql", "t_bg")
    assert len(rows) == 1 and rows[0].username == "scheduler"


@pytest.mark.asyncio
async def test_identity_follows_request_not_the_llm_object(cost_env):
    """🔴 归属随**请求**走，不随 LLM 实例走 —— 同一个代理换个身份调用，账各归各家。

    这是「13 个轻量角色共用的缓存实例」能正确归属的**全部依据**：`_get_light_llm(role)`
    是单例，请求 A 和请求 B 用的是同一个对象。

    ⚠️ **故意在同一个上下文里顺序 `await`**，不写成「两个并发请求」：anyio 会给每个
    请求一份上下文副本，那种写法**永远不可能红**（本仓已记录的假绿陷阱之一）。
    顺序调用则能真的红：变异成「归属取构造期的实例属性/`set_context`」（本批之前的
    设计）⇒ 第二笔会把第一笔的口径一起改掉 ⇒ 两条都无归属、都落 default ⇒ 变红。
    """
    _seed("m1", tenant_id="t_a")
    _seed("m2", tenant_id="t_b")
    shared = CostTrackingLLM(_FakeInnerOpenAI("m1"), label="nl2sql", record_type="nl2sql")
    other = CostTrackingLLM(_FakeInnerOpenAI("m2"), label="nl2sql", record_type="nl2sql")

    # 同一租户、同一实例，只换人
    set_tenant_context("t_a")
    set_cost_user("alice")
    await astream_completion(shared, [HumanMessage("q1")])
    set_cost_user("bob")
    await astream_completion(shared, [HumanMessage("q2")])

    # 换租户 + 换实例：t_b 的账不许串进 t_a
    set_tenant_context("t_b")
    set_cost_user("carol")
    await astream_completion(other, [HumanMessage("q3")])
    await _drain()

    a, b = _rows("nl2sql", "t_a"), _rows("nl2sql", "t_b")
    assert sorted(r.username for r in a) == ["alice", "bob"], a
    assert [r.username for r in b] == ["carol"], b


@pytest.mark.asyncio
async def test_unowned_record_warns(cost_env, caplog):
    """两个来源都空 ⇒ **WARN 而不是 debug**：未归属本身就是要被看见的信号。

    变异：把 `_warn_once` 降成 `logger.debug` ⇒ 变红。
    """
    _seed()
    with caplog.at_level(logging.WARNING, logger="octoever.cost.store"):
        await record_llm_usage(_Resp("m1", 1000, 0), label="nl2sql", record_type="nl2sql")

    assert any("没有调用者归属" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_agent_records_use_agent_record_type(cost_env):
    """`record_type=agent` 的账落 agent 模块桶，不与 nl2sql 混。

    变异：`wrap_llm(..., record_type=RECORD_TYPE_AGENT)` 退回默认 ⇒ 变红。
    """
    _seed()
    await record_llm_usage(_Resp("m1", 1000, 0), label="agent",
                           record_type=RECORD_TYPE_AGENT, username="u1", tenant_id="default")

    assert len(_rows("agent")) == 1
    assert _rows("nl2sql") == []


# ═══════════════════════════════════════════════════════════
#  11. 记账失败绝不拖垮推理
# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_accounting_failure_does_not_break_generation(cost_env, monkeypatch, caplog):
    """🔴 记账**同步**抛异常时，推理产出必须完好、异常不得外泄。

    把 `record_llm_usage` 换成同步函数（调用即抛）—— 它在 `_record` 的 `try` 里被
    求值，`_record` 若不兜住就会顺着 `astream` 的 `finally` 冒出去。
    变异：删掉 `CostTrackingLLM._record` 的 try/except ⇒ 本用例抛 RuntimeError ⇒ 变红。
    """
    _seed()

    def _boom(*a, **kw):
        raise RuntimeError("记账炸了")

    monkeypatch.setattr(CS, "record_llm_usage", _boom)
    llm = CostTrackingLLM(_FakeInnerOpenAI(), label="nl2sql", record_type="nl2sql")

    with caplog.at_level(logging.WARNING, logger="octoever.cost.store"):
        text, _r, usage = await astream_completion(llm, [HumanMessage("hi")])

    assert text == "片段片段片段", "记账失败污染了推理产出"
    assert usage.completion_tokens == 500
    assert any("记账" in r.message for r in caplog.records), "记账失败连日志都没有"


@pytest.mark.asyncio
async def test_accounting_exception_inside_db_write_does_not_break_generation(cost_env, monkeypatch):
    """存储层真抛（`add` 炸）⇒ 也只吞在 `_do_record` 里，正文照出。"""
    _seed()
    monkeypatch.setattr(CS._GenericRecordStore, "add",
                        lambda self, r: (_ for _ in ()).throw(RuntimeError("db down")))
    llm = CostTrackingLLM(_FakeInnerOpenAI(), label="nl2sql", record_type="nl2sql")

    text, _r, _u = await astream_completion(llm, [HumanMessage("hi")])
    await _drain()

    assert text == "片段片段片段", "存储层异常污染了推理产出"


# ═══════════════════════════════════════════════════════════
#  12. 「拿不到 usage」必须看得见（漏账的根因）
# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_missing_usage_warns_once_per_label_and_model(cost_env, caplog):
    """🔴 流式**拿不到 usage** ⇒ 按 (label, 模型) 打一条 WARN，**不是彻底静默**。

    以前这里是静默的，于是「漏账看不见」—— 生产日志里 13 次
    `[cost] LLM stream ... input=1086tok output=6526tok` 就是这么被忽略掉的：
    OpenAI 兼容分支硬编码了 `stream_options`，通用分支没有。
    ⚠️ 按 (label, 模型) 只告警一次：这类端点**每次调用都命中**，逐次打会淹掉日志，
    而它要传达的是「这个配置需要改」。
    变异：删掉 `_run_generic` 里的 `if usage is None:` 告警块 ⇒ 变红。
    """
    from octoever.llm import langchain_agent as LA

    LA._stream_usage_warned.clear()
    llm = CostTrackingLLM(_NoUsageGeneric(), label="insight")

    with caplog.at_level(logging.WARNING, logger="octoever.llm.langchain_agent"):
        await astream_completion(llm, [HumanMessage("a")])
        await astream_completion(llm, [HumanMessage("b")])   # 同类第二次不该再打

    hits = [r for r in caplog.records if "未拿到 usage" in r.message]
    assert len(hits) == 1, f"应为 1 条告警，实得 {len(hits)}"
    assert "insight" in hits[0].message


# ═══════════════════════════════════════════════════════════
#  13. `stream_usage` 的透传（开了才拿得到 usage）
# ═══════════════════════════════════════════════════════════


def test_model_pool_passes_stream_usage_to_builder(cost_env):
    """🔴 `ModelPool(stream_usage=True)` 必须**透传**到构建器 —— 否则池化路径永远无账。

    轻量池 / RAG 池的候选经 `FailoverLLM` 走通用 `astream` 通道，而本仓必配自定义
    `base_url` ⇒ langchain-openai **不会自动**要 usage ⇒ 不显式打开就一条都记不上。
    变异：`_ensure_llm` 里去掉 `stream_usage=self._stream_usage` ⇒ 变红。
    """
    import json

    from octoever.llm.model_pool import ModelPool

    seen: dict = {}

    def _builder(**kw):
        seen.update(kw)
        return object()

    entries = json.dumps([{"name": "e1", "provider": "openai", "model": "m1", "enabled": True}])
    pool = ModelPool(entries, cost_label="light", llm_builder=_builder, stream_usage=True)
    pool.healthy_llms()

    assert seen.get("stream_usage") is True, seen
    assert seen.get("cost_label") == "light", "标签没透传 ⇒ 账记到别的模块名下"

    seen.clear()
    pool2 = ModelPool(entries, cost_label="nl2sql", llm_builder=_builder)
    pool2.healthy_llms()
    assert seen.get("stream_usage") is False, "默认必须是关的（存量行为一字不变）"


# ═══════════════════════════════════════════════════════════
#  14. 两处顺带修的「活 bug」
# ═══════════════════════════════════════════════════════════


def test_pool_compatible_mixin_accepts_and_forwards_tenant_id():
    """🔴 定制平台适配器的 `set_context` 必须收下并透传 `tenant_id`。

    变异：签名去掉 `tenant_id`（改动前的样子）⇒ `FailoverLLM.set_context` 按
    `tenant_id=` 调用它 ⇒ **TypeError** 被 except 吞成一行 warning
    ⇒ PowerAgent / Dify / FastGPT 的账**静默落 default 空间**，用户名也一起丢。
    """
    from octoever.extraction.engine_providers import _PoolCompatibleMixin

    got: dict = {}

    class _Adapter(_PoolCompatibleMixin):
        def set_task_context(self, task_id="", task_name="", username="", tenant_id="default"):
            got.update(username=username, tenant_id=tenant_id)

    _Adapter().set_context(label="pa", username="alice", tenant_id="t_acme")

    assert got == {"username": "alice", "tenant_id": "t_acme"}, got


def test_models_cache_expires(cost_env, monkeypatch):
    """🔴 模型表缓存必须有 TTL —— 否则多 worker 下**永不失效**，按老价记账。

    金额在本批之后是**预算告警与模型自动停用**的依据，所以「按老价记账」＝
    「按错误金额停模型」。这里绕过 `create_model` 的主动失效（直接改库），
    模拟「另一个进程改了价」。
    变异：去掉 `_MODELS_CACHE_TTL` 判断（永远返回命中）⇒ 变红。
    """
    from octoever.cost.store import _get_models_cached
    from octoever.models.base import get_meta_session
    from octoever.models.cost import CostModel as CostModelORM

    _seed("m1", input_price=1.0)
    assert _get_models_cached("default")["m1"].input_price == 1.0

    session = get_meta_session()          # 绕过 create_model（＝另一个进程改的价）
    try:
        row = session.query(CostModelORM).filter(CostModelORM.identifier == "m1").one()
        row.input_price = 9.0
        session.commit()
    finally:
        session.close()

    assert _get_models_cached("default")["m1"].input_price == 1.0, "TTL 内不该重读"

    monkeypatch.setattr(CS, "_MODELS_CACHE_TTL", 0.0)   # 让缓存立刻过期
    assert _get_models_cached("default")["m1"].input_price == 9.0, "缓存永不过期 ⇒ 按老价记账"


# ═══════════════════════════════════════════════════════════
#  15. 两条通道结构互斥（不需要幂等键）
# ═══════════════════════════════════════════════════════════


def test_failover_llm_does_not_expose_async_client():
    """🔴 `FailoverLLM` 不暴露 `async_client` ⇒ 两条通道结构互斥。

    这是「三出口不需要幂等/去重」的**全部依据**：`astream_completion` 走 `_run_openai`
    当且仅当 `getattr(llm, "async_client", None)` 非空。一旦给 `FailoverLLM` 加了
    `async_client`（或 `__getattr__`），同一笔调用就可能同时命中垫片与候选的 `astream`
    ⇒ 每轮记两笔。变异：给 `FailoverLLM` 加 `__getattr__` ⇒ 变红。
    """
    from octoever.llm.model_pool import FailoverLLM

    fo = FailoverLLM(candidates_fn=lambda: [], fallback_builder=lambda: None)
    assert getattr(fo, "async_client", None) is None
    assert not hasattr(fo, "__getattr__"), "FailoverLLM 有了 __getattr__，互斥性论证失效"


# ═══════════════════════════════════════════════════════════
#  16. 静态守卫：新建 LLM 的地方必须进得了账
# ═══════════════════════════════════════════════════════════

_SRC = Path(__file__).resolve().parents[1] / "src" / "octoever"

#: 允许**裸构造** LLM 的工厂模块 —— 记账在工厂里完成，调用方拿到的已经是代理：
#:   · `llm/langchain_agent.py`：`_build_llm` 在 `cost_label` 非空时自动 `wrap_llm`；
#:   · `llm/model_pool.py`：`_default_builder` 的 label 由池条目的 `cost_label=` 经
#:     `**kwargs` 透传进来（见 `ModelPool._ensure_llm`），不是漏传。
_FACTORY_FILES = frozenset({"llm/langchain_agent.py", "llm/model_pool.py"})

_CTOR_NAMES = frozenset({"_build_llm", "ChatOpenAI", "ChatAnthropic", "ChatOllama"})


def _call_name(node: ast.Call) -> str:
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return ""


def _scan_raw_llm_sites() -> list[str]:
    """返回「构造了裸 LLM 却没进账」的位置（`文件:行`）。

    判据（每个构造函数调用点各判一次）：
      · 自己带了 `cost_label=` → 工厂会自动 `wrap_llm`；或
      · **同一个函数体内**有 `wrap_llm(...)` 调用 → 紧接着包了一层。
    两者皆无 ⇒ 这笔调用全程不记账，且**完全静默**。
    """
    bad: list[str] = []
    for py in sorted(_SRC.rglob("*.py")):
        rel = py.relative_to(_SRC).as_posix()
        if rel in _FACTORY_FILES:
            continue
        with warnings.catch_warnings():
            # `ast.parse` 会把源码里的非法转义报成 DeprecationWarning
            # （现存一处：`crawl/template_store.py:135`，与本批无关）。
            # 压掉它是为了别让这条守卫给整个测试套件添噪。
            warnings.simplefilter("ignore", DeprecationWarning)
            tree = ast.parse(py.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            # 函数体内的 wrap_llm 调用 —— 注意 `ast.parse` 会把嵌套函数的节点
            # 也放进 walk，而这里取的是**整个子树**，正好覆盖 `_fallback` 这类内层闭包
            wrapped = any(
                isinstance(n, ast.Call) and _call_name(n) == "wrap_llm"
                for n in ast.walk(fn)
            )
            for call in ast.walk(fn):
                if not isinstance(call, ast.Call) or _call_name(call) not in _CTOR_NAMES:
                    continue
                if wrapped:
                    continue
                if any(k.arg == "cost_label" for k in call.keywords):
                    continue
                bad.append(f"{rel}:{call.lineno} ({fn.name} 里 {_call_name(call)}() 无 cost_label、也没 wrap_llm)")
    return bad


def test_every_llm_construction_is_cost_tracked():
    """🔴 静态守卫：`src/octoever` 里**每一处** LLM 构造都必须进得了成本账。

    这是「新调用点自动被覆盖」这条承诺的机器保证 —— 它不靠人记得，靠这条用例红。
    变异：在任意函数里加一句 `_build_llm(model="x")` 且该函数内没有 `wrap_llm(`
    ⇒ 本用例列出该位置 ⇒ 变红。

    为什么放在**函数**粒度而不是「紧跟下一行」：真实写法里 `wrap_llm` 可能离构造点
    十几行（`admin/routes.py::_test_standard_llm` 要跨 if/elif 三个分支），
    按行距判会把合法代码判红，最后被人加进白名单 —— 白名单一长，守卫就死了。
    代价：同一函数里既有包好的、又有漏包的构造点会漏判（已知边界，可接受）。
    """
    bad = _scan_raw_llm_sites()
    assert not bad, "有 LLM 构造点进不了成本账（既没 cost_label 也没 wrap_llm）：\n" + "\n".join(bad)


def test_static_guard_actually_detects(cost_env, tmp_path):
    """🔴 自检：守卫**必须**能真的判红（否则它是个恒绿的空用例）。

    本仓铁律的正面用法 —— 把一个反例喂给 `_scan_raw_llm_sites` 的判据本身。
    """
    src = "def f():\n    llm = ChatOpenAI(model='x')\n    return llm\n"
    tree = ast.parse(src)
    fn = tree.body[0]
    calls = [n for n in ast.walk(fn)
             if isinstance(n, ast.Call) and _call_name(n) in _CTOR_NAMES]
    assert calls, "判据认不出 ChatOpenAI 构造点，守卫是空的"
    assert not any(k.arg == "cost_label" for k in calls[0].keywords)
    assert not any(isinstance(n, ast.Call) and _call_name(n) == "wrap_llm"
                   for n in ast.walk(fn))
    # 反向：加了 wrap_llm 或 cost_label 之后就不该再被判为违规
    for fixed in ("def f():\n    llm = ChatOpenAI(model='x', cost_label='x')\n    return llm\n",
                  "def f():\n    llm = wrap_llm(ChatOpenAI(model='x'), label='x')\n    return llm\n"):
        f2 = ast.parse(fixed).body[0]
        c2 = next(n for n in ast.walk(f2)
                  if isinstance(n, ast.Call) and _call_name(n) in _CTOR_NAMES)
        assert (any(k.arg == "cost_label" for k in c2.keywords)
                or any(isinstance(n, ast.Call) and _call_name(n) == "wrap_llm"
                       for n in ast.walk(f2))), fixed
