"""成本口径 ①（v0.122）：把「prompt 前缀缓存命中的输入 token」记下来并让它可见。

### 这一批修的是什么

provider **自动开着前缀缓存**，usage 里带着 `prompt_cache_hit_tokens` /
`prompt_tokens_details.cached_tokens`，而 `prompt_tokens` 是「命中 + 未命中」的**总数**
（实测 2064 = 1920 + 144 ⇒ **93% 命中**）。本仓成本层只读 `prompt_tokens`、从不看那两个
缓存字段 ⇒ 命中那部分被按未命中单价记了一笔（**方向是高估**）。本批**只让偏差可见，不修偏差**：
`cost` 金额一分不改。

### 🔴 本文件的头条是 `test_*_records_cached_tokens`（T1）

缓存信息到成本层之间有**四道只留两个 int 的窄门**，其中**两道是流式**，而其中
`CostTrackingLLM.astream` 那条正是 **agent 路径**（花钱最多的一条）。
只改派发点 ⇒ 「非流式有值、流式恒 `NULL`」——**在审查里看着对、在非流式用例里也绿**，
而真正重要的那条路永远是空的。所以 T1 对**三个出口各来一条**，每条都断言**具体数字**
（⛔ 不是 `is not None`）：`None` 与 `0` 是**两个**意思。

### 每条用例的变异说明写在 docstring 里 —— 本仓铁律：**没红的用例是空用例**
### （14 条变异全部按预期变红，见设计稿 §10）

⚠️ 关于「—」的歧义：`_record_from_row` 用 `getattr(row, f, None)` 读侧**宽容**
⇒ ORM 缺列时每行都得 `None` ⇒ API 序列化成 `null` ⇒ 前端渲染成「—」。
**「功能完全没接上」与「正确地显示未知」长得一模一样** ⇒ 任何「断言那个键存在」的用例
在功能**全死**时照样绿。这是本文件一律断言具体值的原因。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from langchain_core.messages import AIMessageChunk, HumanMessage

import octoever.cost.store as CS
from octoever.cost.store import (
    RECORD_TYPE_EXTRACTION,
    CostModel,
    CostRecord,
    CostTrackingLLM,
    _cached_of,
    _get_record_store,
    _usage_pair,
    get_cost_store,
    invalidate_models_cache,
    record_llm_usage,
)
from octoever.llm.langchain_agent import astream_completion
from octoever.models.base import Base as MetaBase
from octoever.models.cost import CostRecord as CostRecordORM

# ═══════════════════════════════════════════════════════════
#  脚手架
# ═══════════════════════════════════════════════════════════


@pytest.fixture
def cost_env(tmp_path, monkeypatch):
    """重定向 project_root + 清空全部成本单例（含模型缓存与 warn 去重表）。"""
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
    CS._warned_keys.clear()   # 否则「只打一条 WARN」那类断言第二次跑就观察不到


def _seed(identifier: str = "m1", tenant_id: str = "default", **kw) -> None:
    """建一个成本模型：单价 1.0/百万 token ⇒ 1000 输入 token = 0.001 元。

    🔴 `cost_records.cost` 的**任何**变化都会立刻显形（T3 靠这个）。
    """
    get_cost_store(tenant_id).create_model(CostModel(
        identifier=identifier, name=kw.pop("name", identifier), provider="internal",
        pricing_mode=kw.pop("pricing_mode", "token"),
        input_price=kw.pop("input_price", 1.0),
        output_price=kw.pop("output_price", 1.0), **kw))
    invalidate_models_cache()


def _rows(record_type: str = "nl2sql", tenant_id: str = "default") -> list[CostRecord]:
    return _get_record_store(record_type, tenant_id).get_records(days=365)


async def _drain() -> None:
    """让 `_record` 里 `ensure_future` 出去的记账任务跑完（记账不 await）。"""
    import asyncio
    for _ in range(5):
        await asyncio.sleep(0)


class _Usage:
    """最小 OpenAI 兼容 usage —— 带 DeepSeek 的扁平缓存键。"""

    def __init__(self, p: int, c: int, cached: int | None = None):
        self.prompt_tokens = p
        self.completion_tokens = c
        self.total_tokens = p + c
        if cached is not None:
            self.prompt_cache_hit_tokens = cached


class _Chunk:
    def __init__(self, content: str = "", usage=None):
        delta = SimpleNamespace(content=content, reasoning_content="")
        self.choices = [SimpleNamespace(delta=delta)]
        self.usage = usage


class _FakeInnerOpenAI:
    """假 ChatOpenAI：**有** `async_client` ⇒ `astream_completion` 走 `_run_openai` 通道。"""

    def __init__(self, model_name: str = "m1", in_t: int = 1000, out_t: int = 500,
                 cached: int | None = None, streaming: bool = True, chunks: int = 3):
        self.model_name = model_name
        self.model = model_name
        self.tokens = (in_t, out_t, cached)
        self.chunks = chunks
        self.streaming = streaming
        self.async_client = self

    async def create(self, *a, **kw):
        in_t, out_t, cached = self.tokens
        if not self.streaming:
            # `stream=False`：不可异步迭代 ⇒ 垫片走「立即记一笔」分支
            return SimpleNamespace(usage=_Usage(in_t, out_t, cached))
        return self._gen()

    async def _gen(self):
        in_t, out_t, cached = self.tokens
        for i in range(self.chunks):
            last = i == self.chunks - 1
            yield _Chunk("片段", usage=_Usage(in_t, out_t, cached) if last else None)


class _FakeInnerGeneric:
    """假本地模型：**无** `async_client` ⇒ 走 `CostTrackingLLM.astream` 通道（agent 那条）。"""

    def __init__(self, model_name: str = "m1", in_t: int = 1000, out_t: int = 500,
                 cached: int | None = None):
        self.model_name = model_name
        self.model = model_name
        self.in_t, self.out_t, self.cached = in_t, out_t, cached

    async def astream(self, messages, **kw):
        yield AIMessageChunk(content="前半")
        # 🔴 真实流只在**末块**带 usage；缓存走 langchain 的规范化形状
        um = {"input_tokens": self.in_t, "output_tokens": self.out_t,
              "total_tokens": self.in_t + self.out_t}
        if self.cached is not None:
            um["input_token_details"] = {"cache_read": self.cached}
        yield AIMessageChunk(content="后半", usage_metadata=um)


# ═══════════════════════════════════════════════════════════
#  T1 —— 🔴🔴 头条：三个出口（含两条流式）都要带上缓存值
# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_openai_stream_records_cached_tokens(cost_env):
    """T1a：`_run_openai` 的**流式**（垫片）—— 手上是原始 `CompletionUsage`，缓存值必须落库。

    变异：`_AsyncCompletionsShim._gen` 退回 `in_t, out_t = _usage_pair(u)`（不解第三个元素）
    ⇒ 本用例红。
    """
    _seed()
    llm = CostTrackingLLM(_FakeInnerOpenAI(in_t=2064, out_t=144, cached=1920),
                          label="nl2sql", record_type="nl2sql")

    await astream_completion(llm, [HumanMessage("hi")])
    await _drain()

    rows = _rows()
    assert len(rows) == 1
    assert rows[0].input_tokens == 2064
    assert rows[0].cached_tokens == 1920, (
        f"流式（垫片）丢了缓存命中数：{rows[0].cached_tokens!r}（期望 1920）")


@pytest.mark.asyncio
async def test_openai_nonstream_shim_records_cached_tokens(cost_env):
    """T1b：`stream=False` 那条分支（垫片立即记一笔）也要带上。

    变异：同上，`_AsyncCompletionsShim.create` 那条分支不解第三个元素 ⇒ 红。
    """
    _seed()
    llm = CostTrackingLLM(_FakeInnerOpenAI(in_t=1000, out_t=10, cached=900, streaming=False),
                          label="nl2sql", record_type="nl2sql")

    await llm.async_client.create(model="m1")
    await _drain()

    rows = _rows()
    assert len(rows) == 1 and rows[0].cached_tokens == 900


@pytest.mark.asyncio
async def test_generic_astream_records_cached_tokens(cost_env):
    """T1c：🔴 **agent 路径**（`CostTrackingLLM.astream` ← `agent/loop.py`）—— 花钱最多的一条。

    这条通道的用量在 `usage_metadata`，缓存走 `input_token_details.cache_read`
    （langchain_openai 的规范化映射）。
    变异：`astream` 退回两元组解包 ⇒ 红。
    """
    _seed()
    llm = CostTrackingLLM(_FakeInnerGeneric(in_t=2064, out_t=144, cached=1920),
                          label="agent", record_type="agent")

    await astream_completion(llm, [HumanMessage("hi")])
    await _drain()

    rows = _rows("agent")
    assert len(rows) == 1
    assert rows[0].cached_tokens == 1920, (
        f"astream（agent 路径）丢了缓存命中数：{rows[0].cached_tokens!r}（期望 1920）")


@pytest.mark.asyncio
async def test_extraction_pricer_records_cached_tokens(cost_env):
    """T1d：`record_type='extraction'` 走的是**另一个**计价函数（`record_extraction_cost`）。

    两个计价函数各读一次缓存值，是一条腿都不许漏的地方。
    变异：只给 `_do_record` 加 `_cache_of`、漏了 `record_extraction_cost` ⇒ 红。
    """
    _seed()
    llm = CostTrackingLLM(_FakeInnerGeneric(in_t=2064, out_t=144, cached=1920),
                          label="extraction", record_type=RECORD_TYPE_EXTRACTION)

    await astream_completion(llm, [HumanMessage("hi")])
    await _drain()

    rows = _rows("extraction")
    assert len(rows) == 1 and rows[0].cached_tokens == 1920


@pytest.mark.asyncio
async def test_three_exits_agree_on_the_same_usage(cost_env):
    """T1 汇总：同一个 usage（2064/144/1920）经三个出口落库，缓存值必须**逐个相同**。

    单看某一条的「不为 None」还不够 —— 那种断言在「某条通道被写死成别的常量」时照样绿。
    """
    _seed()
    seen: list = []

    await astream_completion(                      # e1：shim 流式
        CostTrackingLLM(_FakeInnerOpenAI(in_t=2064, out_t=144, cached=1920),
                        label="e1", record_type="nl2sql"), [HumanMessage("q")])
    await astream_completion(                      # e2：astream（agent 路径）
        CostTrackingLLM(_FakeInnerGeneric(model_name="m1", in_t=2064, out_t=144, cached=1920),
                        label="e2", record_type="nl2sql"), [HumanMessage("q")])
    await CostTrackingLLM(_FakeInnerOpenAI(in_t=2064, out_t=144, cached=1920, streaming=False),
                          label="e3", record_type="nl2sql").async_client.create(model="m1")
    await _drain()

    for r in _rows():
        seen.append(r.cached_tokens)
    assert sorted(seen) == [1920, 1920, 1920], f"三个出口不一致：{seen}"


# ═══════════════════════════════════════════════════════════
#  T2 —— 🔴 三态：`None`（不知道）与 `0`（确实没命中）必须分得开
# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_unknown_cache_is_none_not_zero(cost_env):
    """T2：provider **不上报**缓存（ollama / poweragent / dify / fastgpt 自造 metadata）
    ⇒ 落 `None`。

    ⛔ 断言必须是 `is None`：写成 `in (None, 0)` 就是**空用例**（那正是本批要区分的一件事）。
    变异：`models/cost.py` 把列改成 `default=0` —— 实测 ORM 的 default 在属性**显式为
    `None` 时照样生效**，于是「不知道」被静默变成「确实没命中」⇒ 红。
    """
    _seed()
    await record_llm_usage(SimpleNamespace(
        response_metadata={"model_name": "m1", "token_usage": {
            "prompt_tokens": 1000, "completion_tokens": 5, "total_tokens": 1005}}),
        label="nl2sql", record_type="nl2sql", tenant_id="default")

    rows = _rows()
    assert len(rows) == 1
    assert rows[0].cached_tokens is None, (
        f"不上报缓存的 provider 落成了 {rows[0].cached_tokens!r} —— 「不知道」被说成了「没命中」")


@pytest.mark.asyncio
async def test_reported_zero_is_zero_not_none(cost_env):
    """T2 的另一半：provider **明确报了 0**（真的没命中）⇒ 落 `0`，且**不是** `None`。

    只测前一半的话，「一律落 None」这种实现照样全绿。
    变异：取值器把 `0` 当假值吞掉（`or None`）⇒ 红。
    """
    _seed()
    await record_llm_usage(SimpleNamespace(
        response_metadata={"model_name": "m1", "token_usage": {
            "prompt_tokens": 1000, "completion_tokens": 5, "total_tokens": 1005,
            "prompt_cache_hit_tokens": 0}}),
        label="nl2sql", record_type="nl2sql", tenant_id="default")

    rows = _rows()
    assert len(rows) == 1
    assert rows[0].cached_tokens == 0 and rows[0].cached_tokens is not None


# ═══════════════════════════════════════════════════════════
#  T3 —— 🔴 `cost` 金额**逐字不变**
# ═══════════════════════════════════════════════════════════


@pytest.mark.asyncio
async def test_cost_is_unchanged_by_cache(cost_env):
    """T3：同样的 token 数，**有没有缓存命中，金额必须完全一样**。

    `input_tokens` 本身**已含**缓存命中那部分（provider 的 `prompt_tokens` 是总数）
    ⇒ 再拿缓存数去算一次就是**双算**（同 `image_count` 那条注释的口径）。
    变异：从 `input_t` 里减掉 `cached`、或加任意缓存系数、或加一列 `cached_price` ⇒ 红。
    """
    _seed()

    async def _one(cached):
        await record_llm_usage(SimpleNamespace(
            response_metadata={"model_name": "m1", "token_usage": {
                "prompt_tokens": 1000, "completion_tokens": 0, "total_tokens": 1000,
                **({"prompt_cache_hit_tokens": cached} if cached is not None else {})}}),
            label="nl2sql", record_type="nl2sql", tenant_id="default")

    await _one(None)
    await _one(0)
    await _one(900)

    rows = _rows()
    assert len(rows) == 3
    # 手算：1000 输入 × 1.0/1e6 = 0.001，三笔都必须是这个数
    assert [r.cost for r in rows] == [pytest.approx(0.001)] * 3, [r.cost for r in rows]
    assert [r.cached_tokens for r in rows] == [None, 0, 900], "三态在落库后必须还分得开"


# ═══════════════════════════════════════════════════════════
#  T4 —— 🔴 `ensure_` 那条腿：在**旧表**（无该列）上补出来
# ═══════════════════════════════════════════════════════════


@pytest.fixture
def old_engine(tmp_path, monkeypatch):
    """一个把 `cached_tokens` 列**摘掉**的独立 SQLite 库 —— 模拟「重启了新代码但没跑迁移」。

    ⛔ 不碰 alembic：`env.py` 会**无条件覆盖**传进去的 URL（本仓已记的坑）。
    这里直接对一张真表做 ALTER，然后把整个 store 的 `get_meta_session` 指过来。
    """
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    MetaBase.metadata.create_all(eng)
    with eng.begin() as conn:
        conn.execute(sa.text("ALTER TABLE cost_records DROP COLUMN cached_tokens"))
    Session = sa.orm.sessionmaker(bind=eng)
    monkeypatch.setattr(CS, "get_meta_session", lambda: Session())
    return eng


def test_ensure_adds_column_to_an_old_table(cost_env, old_engine):
    """T4：旧表上补列 ⇒ 幂等（第一次 `['cached_tokens']`、第二次 `[]`）、可空。

    变异：
      · 从 `init_meta_db()` 里删掉那条腿 / 让本函数直接 `return []` ⇒ 补不出来 ⇒ 红；
      · DDL 写成 `INTEGER NOT NULL DEFAULT 0` ⇒ 反射出来 `nullable is False` ⇒ 红
        （那会把「不知道」静默变成「确实没命中」，对不上报缓存的 provider 每次调用都发生）。
    """
    from octoever.models.utilities import ensure_cost_record_cache_columns

    assert ensure_cost_record_cache_columns(old_engine) == ["cached_tokens"]
    assert ensure_cost_record_cache_columns(old_engine) == [], "不幂等（会撞 MySQL 1060）"

    cols = {c["name"]: c for c in sa.inspect(old_engine).get_columns("cost_records")}
    assert cols["cached_tokens"]["nullable"] is True, "必须可空 —— 否则 NULL 三态无处安放"


def test_four_readers_survive_and_write_works_after_ensure(cost_env, old_engine):
    """T4 续：补列之后**四个读方都正常**，且**写一行成功**。

    🔴 这条腿是本仓所有 `ensure_*` 里失败形态**最坏**的一个：缺列时 `get_all_records()`
    直接抛，而它是预算巡检的**唯一数据源**，巡检体整个包在 `except Exception` 里
    ⇒ 预算预警与 `limit_action="block"` 自动停用会**永久静默停摆**。
    变异：同上（删掉那条腿）⇒ 四个读方全炸 ⇒ 红。
    """
    from octoever.models.utilities import ensure_cost_record_cache_columns

    ensure_cost_record_cache_columns(old_engine)
    _seed()
    store = get_cost_store("default")
    r = store.add_record(CostRecord(model_id="m1", model_name="M", task_id="nl2sql",
                                    username="alice", input_tokens=1000, output_tokens=5,
                                    cached_tokens=800, cost=0.001))
    assert r.id, "补列之后连写都写不进去"

    got = store.get_all_records()                       # ① 预算巡检的唯一数据源
    assert len(got) == 1 and got[0].cached_tokens == 800
    assert store.get_records(days=365)                  # ② 成本页明细
    assert store.get_stats()["total_calls"] == 1        # ③ /cost/stats
    assert store.get_user_usage("alice")["total_calls"] == 1   # ④ /my-usage


# ═══════════════════════════════════════════════════════════
#  T5 —— dataclass 字段集必须被 ORM 列集**覆盖**
# ═══════════════════════════════════════════════════════════


def test_dataclass_fields_are_all_backed_by_orm_columns():
    """T5：`CostRecord` 的每个 dataclass 字段都要有对应的 ORM 列。

    `_record_to_row` **反射** `__dataclass_fields__` 后 `CostRecordORM(**data)`
    ⇒ 加了 dataclass 字段却忘了加列，就是 `TypeError: invalid keyword argument`
    ⇒ 被外层 `except` 吞成 warning ⇒ **记账静默丢失**。
    变异：只加 dataclass 字段、不加 `models/cost.py` 的列 ⇒ 红。
    ⚠️ 断言必须是 `<=` 而**不是** `==`：ORM 有 `tenant_id`（它不在 dataclass 上，
    由 `_record_to_row` 单独塞），用 `==` 今天就红。
    """
    have = {c.name for c in CostRecordORM.__table__.columns}
    missing = set(CostRecord.__dataclass_fields__) - have
    assert not missing, f"这些 dataclass 字段没有 ORM 列（落库即静默丢账）：{sorted(missing)}"


# ═══════════════════════════════════════════════════════════
#  T6 —— 遗留 JSON 回填的旧行 ⇒ `None`，⛔ 不是 0
# ═══════════════════════════════════════════════════════════


def test_legacy_json_backfill_leaves_cache_unknown(cost_env):
    """T6：历史 JSON 里的行**根本没有** `cached_tokens` 这个键（那时还没这概念）
    ⇒ 回填后必须是 `None`。

    变异：`CostRecord.cached_tokens` 的默认值写成 `0`（或回填时 `or 0`）⇒ 红。
    ⚠️ 这条同时是**产品口径**的守门人：历史行的输入量进不了命中率的分母。
    """
    import json
    (cost_env / "data" / "t_legacy").mkdir(parents=True)
    (cost_env / "data" / "t_legacy" / "cost_records.json").write_text(json.dumps([
        {"id": "a1", "model_id": "m1", "model_name": "M", "task_id": "nl2sql",
         "username": "alice", "input_tokens": 1000, "output_tokens": 5, "cost": 0.001},
        {"id": "a2", "model_id": "m1", "model_name": "M", "task_id": "nl2sql",
         "username": "alice", "input_tokens": 1000, "output_tokens": 5, "cost": 0.001,
         "cached_tokens": 640},
    ]))

    rows = {r.id: r for r in _rows("extraction", "t_legacy")}
    assert set(rows) == {"a1", "a2"}, f"回填没生效：{sorted(rows)}"
    assert rows["a1"].cached_tokens is None, "历史行被说成了「一次都没命中」"
    assert rows["a2"].cached_tokens == 640, "JSON 里已有的值不许被抹掉"


# ═══════════════════════════════════════════════════════════
#  T7 —— 🔴 取值器必须是**全函数**（会抛的取值器会截断用户的答案）
# ═══════════════════════════════════════════════════════════


def test_cached_of_is_total():
    """T7：`_cached_of` 对任何输入都不抛，取不到一律 `None`。

    🔴 为什么这条是承重的：它在异步生成器的 `finally` 里被调，**不在 `_record` 的
    try 之内**。抛出去会一路冒到调用方 —— shim 路径被 `langchain_agent` 捕成「降级」
    并**截断用户已收到的答案**，agent 路径被 `loop.py` 报成「**模型调用失败**」。
    而这一切只为了一列展示字段。
    变异：裸写 `usage.prompt_tokens_details.cached_tokens` ⇒ 下面第 2/3 条当场
    `AttributeError` ⇒ 红。
    """
    assert _cached_of(None) is None
    assert _cached_of({}) is None
    # DeepSeek **根本不发** prompt_tokens_details（openai SDK 里它是 Optional= None）
    assert _cached_of({"prompt_tokens_details": None}) is None
    assert _cached_of({"input_token_details": None}) is None
    # 非数字 / 负数 / 布尔（True 是 int 的子类，但不是「命中数」）
    assert _cached_of({"prompt_cache_hit_tokens": "abc"}) is None
    assert _cached_of({"prompt_cache_hit_tokens": -5}) is None
    assert _cached_of({"prompt_cache_hit_tokens": True}) is None
    # 形状怪病（getattr 直接抛）也要吞成 None
    assert _cached_of(_Hostile()) is None
    # 正常三形状仍然认得（别为了「全函数」把功能改没了）
    assert _cached_of({"prompt_cache_hit_tokens": 1920}) == 1920
    assert _cached_of({"prompt_tokens_details": {"cached_tokens": 7}}) == 7
    assert _cached_of({"input_token_details": {"cache_read": 9}}) == 9


def test_usage_pair_return_shape_is_a_triple():
    """T7 续：`_usage_pair` 的**契约**是三元组，第三位与第二位的来源同一个对象。

    ⚠️ 本仓有**四道**只留两个 int 的窄门（三个出口 + `_Recordable`），
    少解一个元素在运行期是 `ValueError: not enough values to unpack`，
    但那会出现在生成器的 `finally` 里 —— 正是上面说的「截断答案」那条路。
    """
    assert _usage_pair(None) == (0, 0, None)
    assert _usage_pair({"prompt_tokens": 10, "completion_tokens": 2}) == (10, 2, None)
    assert _usage_pair({"input_tokens": 10, "output_tokens": 2,
                        "input_token_details": {"cache_read": 4}}) == (10, 2, 4)


class _Hostile:
    """任何属性访问都炸 —— 模拟 provider SDK 里没预料到的形状。"""

    def __getattr__(self, name):
        raise RuntimeError(f"boom: {name}")


# ═══════════════════════════════════════════════════════════
#  T8 —— 聚合命中率：分母只含**已知行**，未知条数如实返回
# ═══════════════════════════════════════════════════════════


def _row(store, *, inp, cached, cost=0.001, username="alice"):
    store.add_record(CostRecord(model_id="m1", model_name="M", task_id="nl2sql",
                                username=username, input_tokens=inp, output_tokens=0,
                                cached_tokens=cached, cost=cost))


def test_aggregate_hit_rate_uses_known_rows_only(cost_env):
    """T8：命中率的分母只能是**有可信数据的那些行**的输入量。

    ⛔ 拿全体 `input_tokens` 当分母，会把历史行/不上报的行的输入量当成「没命中」，
    **系统性拉低**命中率 —— 与「成本被高估」同一类的不准。
    变异：分母改成全体 `input_tokens`（1000+1000+5000+100 = 7100）⇒ 比率从 0.5 变成
    0.1408 ⇒ 红。
    """
    _seed()
    store = get_cost_store("default")
    _row(store, inp=1000, cached=800)     # 已知
    _row(store, inp=1000, cached=200)     # 已知
    _row(store, inp=5000, cached=None)    # 不知道（历史行 / 不上报）
    _row(store, inp=100, cached=300)      # 脏值：cached > input，不可信

    b = store.get_stats()["per_module"]["extraction"]
    assert b["cached_tokens"] == 1000, b
    assert b["cache_known_calls"] == 2, b
    assert b["cache_unknown_calls"] == 2, f"未知条数必须如实返回，别藏：{b}"
    assert b["cache_known_input_tokens"] == 2000, b
    assert b["cache_hit_rate"] == pytest.approx(0.5), (
        f"命中率分母口径错了：{b['cache_hit_rate']!r}（拿全体输入当分母会得到 0.1408）")


def test_empty_cache_data_reports_none_not_zero(cost_env):
    """T8 续：**一条可信数据都没有** ⇒ `cache_hit_rate is None`（= 数据不足）。

    ⛔ 不是 `0.0`：前端据此显示「数据不足」而不是「0%」—— 后者是在说「一次都没命中」。
    在产品上这是头几周的常态（只有新调用 / 支持该字段的 provider 才有数据）。
    变异：桶初值把 `cache_hit_rate` 写成 `0.0`（或分母为 0 时返回 0）⇒ 红。
    """
    _seed()
    store = get_cost_store("default")
    _row(store, inp=1000, cached=None)

    b = store.get_stats()["per_module"]["extraction"]
    assert b["cache_hit_rate"] is None, f"没有数据时必须说「不知道」：{b}"
    assert b["cache_unknown_calls"] == 1

    # 🔴 **一次调用都没有**的模块同样不能报 `0%` —— 那是「一次都没命中」的意思。
    # 桶初值写成 `0.0` 时，只有这条断言能发现（有行的那些桶每行都会就地重算，
    # 把初值覆盖掉 ⇒ 初值错误在「有数据」的用例里是**不可见**的）。
    st = store.get_stats()
    idle = [t for t, b in st["per_module"].items() if b["calls"] == 0]
    assert idle, "本用例需要一个没有任何调用的模块，否则上面那条断言是空转"
    for t in idle:
        assert st["per_module"][t]["cache_hit_rate"] is None, \
            f"{t} 一次调用都没有，却报了 {st['per_module'][t]['cache_hit_rate']}"

    # 同一条口径也要在「我的消耗」那条路径上成立（两处聚合是两份代码）
    u = store.get_user_usage("alice")["per_module"]["extraction"]
    assert u["cache_hit_rate"] is None and u["cache_unknown_calls"] == 1, u


def test_user_usage_detail_keeps_the_three_states(cost_env):
    """T8 续：明细里 `cached_tokens` 必须**原样**传出去（`None` 不许被抹成 0）。

    变异：明细字典里写 `r.cached_tokens or 0` ⇒ 前端再也分不开「不知道」和「没命中」⇒ 红。
    """
    _seed()
    store = get_cost_store("default")
    _row(store, inp=1000, cached=None)
    _row(store, inp=1000, cached=0)

    recs = {r["cached_tokens"] for r in store.get_user_usage("alice")["records"]}
    assert recs == {None, 0}, f"明细里的三态被抹平了：{recs}"


# ═══════════════════════════════════════════════════════════
#  T9 —— 🔴 缺列的**真实爆炸半径**：整个成本模块一起停摆（不是「丢一列」）
# ═══════════════════════════════════════════════════════════


def test_missing_column_takes_down_the_whole_cost_module(cost_env, old_engine):
    """T9：`ensure_cost_record_cache_columns` 没跑成 ⇒ 成本模块**读写全停**。

    这是一条**登记在案的已知局限**，不是想要的行为（设计稿 §7）。写它的理由：
      · 我原先在 `_insert_record` 里加过一版「去掉该字段再写一次」的降级 ——
        **实测该降级不可能生效**，已删。因为 `session.add(CostRecordORM(**data))` 是
        **ORM 对象**：映射过的列**无论 kwargs 里有没有**都会进 SQL
        ⇒ 弹出字典键白做。更早一步，`add_record` 开头那句 `_ensure_loaded()`
        里的 `count(*)` 探针（`query(CostRecordORM).count()`）也带这一列 ⇒ 连
        `_insert_record` 的 `try` 都进不去。**钱是真的会丢**，没有半截兜底。
      · ⇒ 这条 `ensure_` 腿是**承重**的，它的失败文案（`base.py`）已按此点名后果。

    ⛔ 将来若有人真做出一个能活的降级模式，**本用例会红** —— 那是好事：请连同
    设计稿 §7 一起改，别让「已知局限」和代码悄悄脱节。
    """
    store = get_cost_store("default")

    # ① 建成本模型都建不了 —— 这条比「读写」更靠前：模型侧与记录侧共用同一张表的载入探针
    #    （`CostStore._ensure_loaded` 里那句 `_has_records()` 的 `count(*)`）
    with pytest.raises(sa.exc.OperationalError):
        _seed()
    # ② 读侧：`get_all_records()` 是 `background.run_cost_patrol` 的**唯一**数据源
    with pytest.raises(sa.exc.OperationalError):
        store.get_all_records()
    # ③ 写侧：这一笔钱是真的丢（⛔ 没有「照记」这回事）
    with pytest.raises(sa.exc.OperationalError):
        store.add_record(CostRecord(model_id="m1", model_name="M", task_id="nl2sql",
                                    username="alice", input_tokens=1000, output_tokens=5,
                                    cached_tokens=800, cost=0.001))
    with old_engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM cost_records")).scalar() == 0


def test_recordable_adds_no_keys_when_cache_is_unknown(cost_env):
    """T9 续：`_Recordable` 在**不知道**缓存时用的用量 dict，必须与改造前**逐字相同**。

    这是本批「零扰动」的守门人：只在 `cached is not None` 时才多写那两个键
    ⇒ 不上报缓存的 provider（ollama / poweragent / dify / fastgpt）走过的形状一字不变，
    下游任何按「键在不在」判定的地方语义不变。
    变异：无条件写 `usage["prompt_cache_hit_tokens"] = cached`（哪怕缓存是 `None`）⇒ 红。
    """
    from octoever.cost.store import _Recordable

    blind = _Recordable(1000, 5, "m1")
    assert set(blind.response_metadata["token_usage"]) == {
        "prompt_tokens", "completion_tokens", "total_tokens"}
    assert set(blind.usage_metadata) == {"input_tokens", "output_tokens", "total_tokens"}
    assert _usage_pair(blind.response_metadata["token_usage"]) == (1000, 5, None)
    assert _usage_pair(blind.usage_metadata) == (1000, 5, None)

    # 两个形状都按 provider 的**真实**键名给出（`_cached_of` 才认得），且两个出口一致
    seen = _Recordable(1000, 5, "m1", cached=900)
    assert _usage_pair(seen.response_metadata["token_usage"]) == (1000, 5, 900)
    assert _usage_pair(seen.usage_metadata) == (1000, 5, 900)


# ═══════════════════════════════════════════════════════════
#  T10 —— 迁移自带存在性守卫
# ═══════════════════════════════════════════════════════════


def _load_migration():
    """按路径加载那条迁移（它不在包内、无法 import）。"""
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" \
        / "d4e5f6a7b8c9_add_cost_record_cached_tokens.py"
    spec = importlib.util.spec_from_file_location("_mig_cached_tokens", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_migration_skips_when_column_already_exists(tmp_path, monkeypatch):
    """T10：列已存在时 `upgrade()` 必须**静默跳过**（MySQL 1060 duplicate column）。

    场景是常态：运行期 `init_meta_db()` **无条件**跑 `ensure_cost_record_cache_columns`
    （「先重启、后 alembic upgrade」）⇒ 没有守卫这一步就整个失败。
    ⚠️ 本仓存量那三个补列迁移用的正是**无保护**的 `op.add_column`，
    在同样场景下会失败 —— 那是**已登记的待办**，本文件只守自己这一条。
    变异：去掉 `if col not in _columns(_TABLE)` ⇒ 第二次升级抛
    `duplicate column name` ⇒ 红。
    """
    import alembic.op as aop
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    eng = sa.create_engine(f"sqlite:///{tmp_path / 'mig.db'}")
    MetaBase.metadata.create_all(eng)         # 已经带这一列（= ensure_ 补过了）
    mig = _load_migration()
    monkeypatch.setattr(aop, "_proxy", Operations(MigrationContext.configure(eng.connect())),
                        raising=False)   # `alembic.op` 平时没有这个属性，只有 alembic 自己会设

    mig.upgrade()                              # 不许抛
    mig.upgrade()                              # 再来一次也不许抛
    cols = {c["name"] for c in sa.inspect(eng).get_columns("cost_records")}
    assert "cached_tokens" in cols


def test_migration_adds_the_column_on_an_old_table(tmp_path, monkeypatch):
    """T10 的另一半：旧表上必须**真的加**（否则上面那条「不抛」用 `return` 也能满足）。

    变异：`upgrade()` 直接 `return` ⇒ 红。
    """
    import alembic.op as aop
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    eng = sa.create_engine(f"sqlite:///{tmp_path / 'mig2.db'}")
    MetaBase.metadata.create_all(eng)
    with eng.begin() as conn:
        conn.execute(sa.text("ALTER TABLE cost_records DROP COLUMN cached_tokens"))
    mig = _load_migration()
    monkeypatch.setattr(aop, "_proxy", Operations(MigrationContext.configure(eng.connect())),
                        raising=False)   # `alembic.op` 平时没有这个属性，只有 alembic 自己会设

    mig.upgrade()
    assert "cached_tokens" in {c["name"] for c in sa.inspect(eng).get_columns("cost_records")}
    # 且必须**可空**（NOT NULL DEFAULT 0 会把「不知道」静默变成「没命中」）
    cols = {c["name"]: c for c in sa.inspect(eng).get_columns("cost_records")}
    assert cols["cached_tokens"]["nullable"] is True


# ═══════════════════════════════════════════════════════════
#  T11 —— 前端契约（手写无构建页）
# ═══════════════════════════════════════════════════════════

_USER_HTML = Path(__file__).resolve().parents[1] / "src" / "octoever" / "static" / "user.html"


def test_frontend_binds_the_same_key_names():
    """T11：`user.html` 绑的字段名必须与后端返回的键**逐字一致**。

    `user.html` 是**手写无构建页**，「构建通过」证明不了选择器/键名能对上。
    拼错一个字母 = 那格永远空着，且**不报错**。
    """
    html = _USER_HTML.read_text(encoding="utf-8")
    for needed in ("cached_tokens", "cache_hit_rate", "cache_unknown_calls", "rowCacheHint"):
        assert needed in html, f"user.html 里没有 {needed} —— 前端那格永远是空的"
    # 🔴 `|| 0` 会把「不知道」显示成「0」。这一列**必须**走 rowCacheHint 的三态分支。
    assert "r.cached_tokens || 0" not in html, "用 `|| 0` 抹平了三态"
    # 🔴 有调用没上报时**必须把覆盖面说出来**，否则「3/100 次有数据」会渲染成
    #    一句像是全模块的命中率 —— 那是一个**新的**误导数字，不是「只陈述事实」。
    assert "m.cache_unknown_calls > 0" in html, "命中率没交代覆盖面"


def test_frontend_template_really_compiles(tmp_path):
    """T11 续：用 `@vue/compiler-dom` **真编**一遍 in-DOM 模板。

    🔴 为什么必须是真编而不是「字符在不在」或 `node --check`：本页是**手写无构建页**，
    **结构错**（标签没闭合、`v-for` 写歪）不会被 `node --check` 拦下 ——
    它直接**白屏**，而静态断言在这个失败面前全绿。本批动了模板（模块卡 + 两张明细表
    各加一个 `<div>` 和一个 `<template>`），所以这条是必须的。
    ⚠️ 实测边界：编译器**容忍** `v-if` 里括号不闭合这类表达式错（留到运行期才报），
    本闸门抓的是**结构**错 —— 别拿它当表达式类型检查用。
    ⚠️ 缺 node / 缺编译器即 skip（别假装跑过）。
    """
    import shutil
    import subprocess

    node = shutil.which("node")
    compiler = Path(__file__).resolve().parents[1] / "frontend-agent" / "node_modules" / "@vue" / "compiler-dom"
    if not node or not compiler.exists():
        pytest.skip("本机没有 node 或 @vue/compiler-dom，跳过模板编译闸门")

    html = _USER_HTML.read_text(encoding="utf-8")
    start = html.index('<div id="user-app"')
    end = html.index("<script", start)
    tpl = html[start:end]
    script = (
        "const { compile } = require(process.argv[1]);\n"
        "let tpl = require('fs').readFileSync(process.argv[2], 'utf8');\n"
        "compile(tpl, { onError: e => { throw e; }, onWarn: () => {} });\n"
        "console.log('compiled');\n"
    )
    tpl_file = tmp_path / "user_app_template.html"
    tpl_file.write_text(tpl, encoding="utf-8")
    out = subprocess.run([node, "-e", script, str(compiler), str(tpl_file)],
                         capture_output=True, text=True, check=False)
    assert out.returncode == 0 and "compiled" in out.stdout, (
        f"Vue 模板编译失败（页面会白屏）：\n{out.stderr[-800:]}")


def test_frontend_helper_keeps_none_distinct_from_zero():
    """T11 续：把 `rowCacheHint` 的**真身**抽出来在 node 里跑一遍三种输入。

    只断言「字符串出现在文件里」是不够的 —— 那种断言在一个恒返回 `''` 的实现上照样绿。
    """
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:                      # 没装 node 就退化成静态断言，别假装跑过
        pytest.skip("本机没有 node，跳过行为级的模板断言")

    html = (Path(__file__).resolve().parents[1] / "src" / "octoever" / "static"
            / "user.html").read_text(encoding="utf-8")
    start = html.index("rowCacheHint(r) {")
    end = html.index("\n    },", start) + len("\n    }")
    body = html[start:end]
    script = (
        "const o = { " + body + " };\n"
        "const f = o.rowCacheHint.bind(o);\n"
        "console.log(JSON.stringify([\n"
        "  f({input_tokens: 2064, cached_tokens: 1920}),\n"
        "  f({input_tokens: 1000, cached_tokens: 0}),\n"
        "  f({input_tokens: 1000, cached_tokens: null}),\n"
        "  f({input_tokens: 1000}),\n"
        "  f({input_tokens: 100, cached_tokens: 300}),\n"
        "]));\n"
    )
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
    got = json.loads(out.stdout)
    assert got[0] == "其中前缀缓存 1920（93%）", got[0]
    assert got[1] == "其中前缀缓存 0（0%）", got[1]
    assert got[2] == "", "null 被渲染成了别的东西 —— 「不知道」与「没命中」混了"
    assert got[3] == "", "缺键也要按「不知道」处理"
    # 脏值（cached > input）只显示原值，⛔ 不许渲染出「命中 300%」
    assert got[4] == "其中前缀缓存 300", got[4]
