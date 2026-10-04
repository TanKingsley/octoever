"""外部工具的**并发隔离**（bulkhead，D14 / 设计稿 §7.2）—— `mcp_ext/bulkhead.py`。

## 🔴 本文件守的三条承重性质

**A. 「同时在途」真的有上限，且是**每空间**的。**
没有上限时的症状不是报错，是「最近又慢又贵」：一次提问内部的工具调用是**串行**的
（`agent/loop.py:410` 逐个 `await`），所以并发只来自「很多人同时问」——
50 个人同时点就是 50 条连接打到同一个第三方，平台侧一个红灯都没有。

**B. 被拒的那一次，对方**从未收到请求**。**
所以它**不进记账区**：不计熔断失败（否则一个完全健康的 server 会被我们自己的
拒绝熔断掉，而熔断**波及整个空间**）、不计调用配额、`elapsed` 不含排队时间。
```
**C. 被拒的文案不能被误读成「超时」。** 这条同时牵动两个判定：
`errors.is_transient` 认 `TimeoutError` 为暂时性故障 ⇒ 记远端一次失败；
`agent/loop.py:413 except TimeoutError` 会把它渲染成「工具 X 执行超时」——
而那句**就是模型读到的东西**，它会据此判断"对方服务挂了"并做出错误的下一步。

## 手法

⛔ **不 import** `test_mcp_ext_breaker.py::_patch_mcp_call`：它的 `behaviour()` 是
「一调用就返回/抛」，**没法按需阻塞**，而"让某个调用停在半路"正是本文件的全部内容。
自带一个 `call_tool` 等 `asyncio.Event` 的假 session。

🔴 **全程 Event 握手，不用 sleep 计时**：`_until()` 等的是"进到 `call_tool` 的调用数
达到了 N"（由假 session 自增），不是"过了几毫秒"。⛔ 时间类的断言在慢机器上会随机红，
而这里要断言的本来就是**因果**不是**时长**。

⚠️ 每次等一个确定的 `BulkheadFull` 都带**超时**（`_expect_shed`）：变异成"没有信号量"
时那次调用会**正常跑下去并卡在闸门上** —— 不加超时的写法会让用例挂死，而挂死既
看不出是哪一种坏、又会拖垮 CI。
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

import octoever.agent.loop as L
from octoever.agent.registry import ToolCtx, ToolSpec
from octoever.config import settings
from octoever.mcp_ext import breaker, bulkhead, errors
from octoever.mcp_ext import loader as loader_mod


@pytest.fixture(autouse=True)
def _clean_state():
    """信号量与熔断态都是**进程内单例** ⇒ 用例之间必须隔离（同 `test_mcp_ext_breaker`）。"""
    bulkhead.reset()
    breaker.reset()
    yield
    bulkhead.reset()
    breaker.reset()


# ═══════════════════════════════════════════════════════════
# 夹具：一个"能停在半路"的假 MCP 会话
# ═══════════════════════════════════════════════════════════

class _TextBlock:
    type = "text"

    def __init__(self, text):
        self.text = text


class _Result:
    """够 `_format_result` 判成「成功的一次调用」的最小形状。"""

    is_error = False
    structured_content = None
    result_type = "tool_result"

    def __init__(self, text="远端返回的一句话"):
        self.content = [_TextBlock(text)]


class _Gate:
    """假 `ClientSession.call_tool` 的**闸门**。`n` = 已经进到 `call_tool` 的调用数。"""

    def __init__(self, mode="hold"):
        self.mode = mode
        self.n = 0
        self.release = asyncio.Event()

    async def call_tool(self, name, args, read_timeout_seconds=None):
        self.n += 1
        if self.mode == "cancel":       # 取消 / 超时（被调方内部收到的就是它）
            raise asyncio.CancelledError()
        if self.mode == "boom":         # 确定性故障（非暂态）
            raise RuntimeError("远端炸了")
        await self.release.wait()
        return _Result()


def _install(monkeypatch, *, mode="hold") -> _Gate:
    """把 `_handler` 内部那两处**函数内** import 换成假的（patch 的是源模块）。"""
    import mcp.client.session as _session_mod
    import mcp.client.streamable_http as _http_mod

    gate = _Gate(mode)

    class _FakeSession:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def call_tool(self, name, args, read_timeout_seconds=None):
            return await gate.call_tool(name, args, read_timeout_seconds)

    @asynccontextmanager
    async def _cm(value=None):
        yield value

    async def _noop_negotiate(session):
        return None

    monkeypatch.setattr(_session_mod, "ClientSession", _FakeSession)
    monkeypatch.setattr(_http_mod, "streamable_http_client", lambda *a, **kw: _cm((None, None)))
    monkeypatch.setattr(loader_mod, "_negotiate", _noop_negotiate)
    return gate


def _caps(monkeypatch, *, g, pt, wait):
    """一次设全部三个旋钮（`_limits()` 现读，所以用例中途改也立即生效）。"""
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_global", g)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_per_tenant", pt)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_wait_timeout", wait)


def _server(sid="s1"):
    return {"id": sid, "url": "https://example.com/mcp", "headers": {}}


def _handler(sid, tenant_id, *, remote="remote_tool"):
    return loader_mod._make_handler(_server(sid), remote, [], tenant_id)


def _ctx() -> ToolCtx:
    return ToolCtx(tenant_id="t_bh", username="alice")


async def _until(pred, *, timeout=3.0):
    """等到 `pred()` 为真。⚠️ 判据是**计数/状态**，不是时长（见模块 docstring）。"""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not pred():
        assert loop.time() < end, "超时：期待的那次调用始终没有发生（闸门没被进到？）"
        await asyncio.sleep(0)


def _locked(key: str, cap: int = 1) -> bool:
    """该键的信号量现在是不是**满**的（`_value == 0`）。

    ⚠️ 摸私有对象，但这是本文件唯一能"看见名额确实被谁占着"的办法 ——
    没有它，「取消发生在拿到名额之前」和「取消发生在之后」两种情况在断言上**长得一样**，
    而后者才是要测的那一种（前者是空用例）。
    """
    sem = bulkhead._sem(key, cap)
    return sem is not None and sem.locked()


async def _expect_shed(coro, *, timeout=1.0) -> bulkhead.BulkheadFull:
    """等一个确定的 `BulkheadFull`；**等不到就红，绝不挂住**（见模块 docstring ⚠️）。"""
    with pytest.raises(bulkhead.BulkheadFull) as ei:
        await asyncio.wait_for(coro, timeout)
    return ei.value


# ═══════════════════════════════════════════════════════════
# 1. 上限本身（直接打 `bulkhead` 的 API）
# ═══════════════════════════════════════════════════════════

def test_global_cap_sheds_the_next_call(monkeypatch):
    """全局上限真的生效：占满之后**另一个空间**的调用也会被拒。

    ⚠️ 必须换成**另一个租户**才用得上这条 —— 同租户的话拦住它的是空间那把，
    全局那行代码是死是活看不出来（那正是下一条用例的活）。

    变异：拿掉 `loader` 里那行 `await bulkhead.acquire(...)` ⇒ `h2` 会照常进到
    `call_tool`（于是 `_expect_shed` 等成 TimeoutError）⇒ 红。
    """
    _caps(monkeypatch, g=1, pt=0, wait=0.0)

    async def main():
        gate = _install(monkeypatch)
        holder = asyncio.create_task(_handler("s1", "ta")({}, None))
        await _until(lambda: gate.n == 1)

        exc = await _expect_shed(_handler("s2", "tb")({}, None))
        assert exc.scope == "global", f"拦住它的不是全局那把：{exc.scope}"

        gate.release.set()
        await holder

    asyncio.run(main())


def test_per_tenant_cap_sheds_before_the_global_one(monkeypatch):
    """空间上限**先于**全局上限生效（全局还有 31 个空位，第 2 个同空间调用就该被拒）。

    变异：只留全局那一把（`per_tenant` 不建信号量）⇒ 该被拒的调用会照常跑起来
    ⇒ `_expect_shed` 等成 TimeoutError ⇒ 红。
    """
    _caps(monkeypatch, g=32, pt=1, wait=0.0)

    async def main():
        gate = _install(monkeypatch)
        holder = asyncio.create_task(_handler("s1", "t1")({}, None))
        await _until(lambda: gate.n == 1)

        exc = await _expect_shed(_handler("s2", "t1")({}, None))
        assert exc.scope == "tenant"
        assert exc.cap == 1

        gate.release.set()
        await holder

    asyncio.run(main())


def test_tenant_caps_are_independent(monkeypatch):
    """🔴 空间上限**不跨空间**：一个空间占满，不该让别的空间干等。

    变异：把信号量的键写成常量（所有人共用一把）⇒ 第 2 个空间的调用会被拒
    ⇒ `_until(gate.n == 2)` 等不到 ⇒ 红。
    """
    _caps(monkeypatch, g=32, pt=1, wait=0.0)

    async def main():
        gate = _install(monkeypatch)
        t1 = asyncio.create_task(_handler("s1", "ta")({}, None))
        await _until(lambda: gate.n == 1)
        t2 = asyncio.create_task(_handler("s2", "tb")({}, None))
        # 两个空间各占一个 ⇒ 同时有 2 个在途；被拒的话这个数永远到不了 2
        await _until(lambda: gate.n == 2)

        gate.release.set()
        await asyncio.gather(t1, t2)

    asyncio.run(main())


def test_tenant_cap_is_not_per_server(monkeypatch):
    """🔴 空间上限**不是按 server 算的**：同一个空间的**两个不同** server 抢同一份额度。

    这是「按租户」与「按租户+server」两种写法的唯一判别用例 —— 后者会让一个空间
    同时打满 N 个第三方，而那正是 bulkhead 要防的事（限额被乘以 server 数）。

    变异：键改成 `(tenant_id, server_id)` ⇒ 第二次调用会被放行并卡在闸门上
    ⇒ `_expect_shed` 等成 TimeoutError ⇒ 红。
    """
    _caps(monkeypatch, g=32, pt=1, wait=0.0)

    async def main():
        gate = _install(monkeypatch)
        holder = asyncio.create_task(_handler("s1", "t1")({}, None))
        await _until(lambda: gate.n == 1)

        exc = await _expect_shed(_handler("s2", "t1")({}, None))   # 同空间、换 server
        assert exc.scope == "tenant"

        gate.release.set()
        await holder

    asyncio.run(main())


def test_wait_timeout_lets_a_queued_call_through(monkeypatch):
    """排队**真的会等**：名额释放后排队者能拿到（不是"一律立刻拒"）。

    变异：`_take` 里把 `wait_for` 改成"看一眼 `locked()` 就拒" ⇒ 排队者永远拿不到 ⇒ 红。
    """
    _caps(monkeypatch, g=1, pt=0, wait=2.0)

    async def main():
        gate = _install(monkeypatch)
        holder = asyncio.create_task(_handler("s1", "ta")({}, None))
        await _until(lambda: gate.n == 1)

        queued = asyncio.create_task(_handler("s2", "tb")({}, None))
        await asyncio.sleep(0)                 # 让它跑到"等全局槽位"
        assert not queued.done(), "排队者没等就结束了"

        gate.release.set()                     # ta 收工 ⇒ 名额回来
        await asyncio.wait_for(queued, 1.0)
        assert gate.n == 2, "排队者拿到了名额，但没真的跑起来"

    asyncio.run(main())


def test_zero_means_unlimited(monkeypatch):
    """`0 = 不限`（与 `mcp_ext_quota_*` 同惯例）—— 逃生阀，行为回到加 bulkhead 之前。

    变异：把 0 当字面上限（`Semaphore(0)`）⇒ 第 1 个就被拒 ⇒ 红。
    """
    _caps(monkeypatch, g=0, pt=0, wait=0.0)

    async def main():
        slots = [await bulkhead.acquire("t1") for _ in range(50)]
        assert all(s.sems == () for s in slots), "0 应该连信号量都不建"
        for s in slots:
            bulkhead.release(s)

    asyncio.run(main())


def test_changing_the_cap_takes_effect_without_a_restart(monkeypatch):
    """改配置**立即生效**（`_limits()` 现读、上限变了重建信号量）。

    变异：把信号量永久缓存（只在首次建）⇒ 改成 2 之后第 2 个仍被拒 ⇒ 红。

    ⚠️ **已知的代价（有意接受）**：重建时**在途**的调用还持有旧对象，它归还的是
    旧对象（`release(slot)` 还的是自己拿的那个）。于是新对象从"满额"开始 ——
    对运维是"调大上限后需要等几个在途调用结束才完全生效"，比"改完要重启"好。
    """
    _caps(monkeypatch, g=32, pt=1, wait=0.0)

    async def main():
        first = await bulkhead.acquire("t1")
        await _expect_shed(bulkhead.acquire("t1"))     # 上限 1 ⇒ 第二个被拒

        settings.mcp_ext_bulkhead_per_tenant = 2       # 不重启，只改旋钮
        second = await bulkhead.acquire("t1")
        third = await bulkhead.acquire("t1")
        await _expect_shed(bulkhead.acquire("t1"))     # 两个名额用满了

        for s in (first, second, third):
            bulkhead.release(s)

    asyncio.run(main())


def test_reset_clears_the_semaphores(monkeypatch):
    """`reset()` 清空全部信号量（用例隔离靠它）。变异：删掉函数体 ⇒ 红。"""
    _caps(monkeypatch, g=32, pt=1, wait=0.0)

    async def main():
        await bulkhead.acquire("t1")
        await _expect_shed(bulkhead.acquire("t1"))
        bulkhead.reset()
        slot = await bulkhead.acquire("t1")        # 清空后又能拿
        bulkhead.release(slot)

    asyncio.run(main())


# ═══════════════════════════════════════════════════════════
# 2. 🔴 被拒的那一次**不进记账区**（对方从未收到请求）
# ═══════════════════════════════════════════════════════════

def test_the_shed_touches_neither_breaker_nor_quota_nor_call_metrics(monkeypatch):
    """🔴 **本批最重要的一条账目用例**：本平台主动拒绝 ≠ 外部服务失败。

    四个出口**分开断言**（合成就看不出"改对一处、另一处仍错"）：
    熔断 / 调用配额 / 调用指标 三者**必须全空**，bulkhead 自己的计数**必须是 1**。

    变异（两条都红）：
    - 把 `await bulkhead.acquire(...)` 挪进下面那个记账 `try` ⇒ 走完 `finally`，
      配额与调用指标**各记一次**（`outcome="remote_error"`）⇒ 前两条红；
    - 让 `BulkheadFull` 继承 `TimeoutError`（或直接抛裸 `TimeoutError`）⇒
      `is_transient` 判真 ⇒ **熔断记一次失败** ⇒ 第一条红 —— 一个完全健康的 server
      会被我们自己的拒绝熔断掉，而熔断**波及整个空间**。
    """
    used: list[tuple] = []
    # ⚠️ 三个出口**各自带标签**。⛔ 别写成"混在一起、靠元素类型分辨"：`usage.record` 与
    #    `metrics.record_call` 记的元组**第一个元素也是字符串**（tenant_id）⇒ 那种写法
    #    在"被记进了配额"时**照样绿**。实测踩过（本用例第一版就是这么写的，
    #    变异 M10「把取名额挪进记账 try」一条都没红）。
    monkeypatch.setattr("octoever.mcp_ext.usage.record",
                        lambda *a, **kw: used.append(("usage", a, kw)))
    monkeypatch.setattr("octoever.mcp_ext.breaker.mark_failure",
                        lambda sid: used.append(("mark_failure", sid)))
    monkeypatch.setattr("octoever.mcp_ext.metrics.record_call",
                        lambda *a, **kw: used.append(("metrics", a, kw)))
    full: list[tuple] = []
    monkeypatch.setattr("octoever.mcp_ext.metrics.record_bulkhead_full",
                        lambda *a, **kw: full.append((a, kw)))

    _caps(monkeypatch, g=1, pt=0, wait=0.0)

    async def main():
        gate = _install(monkeypatch)
        holder = asyncio.create_task(_handler("s1", "ta")({}, None))
        await _until(lambda: gate.n == 1)

        # 🔴 **就在被拒那一刻切片**：holder 是一次**真实跑成**的调用，它记配额/指标
        #    **是对的**，而它的记账落在下面 `await holder` 那一刻。切口必须开在这里，
        #    否则断言红的是"记了该记的"，与被拒那一次记没记**毫无关系**（噪音）。
        n_used, n_full = len(used), len(full)
        await _expect_shed(_handler("s2", "tb")({}, None))
        shed_used = used[n_used:]          # 立即取快照（holder 的账还没进来）
        shed_full = full[n_full:]

        gate.release.set()
        await holder
        assert len(used) > n_used, "holder 这次成功的调用本该记账（对照：它在切口之后才记）"
        return shed_used, shed_full

    shed_used, shed_full = asyncio.run(main())

    assert [r for r in shed_used if r[0] == "mark_failure"] == [], (
        f"平台自己拒绝的调用被记进了熔断：{shed_used} —— 攒够阈值就把一个健康的第三方熔断掉"
    )
    assert [r for r in shed_used if r[0] == "usage"] == [], (
        f"平台自己拒绝的调用被计进了配额：{shed_used} —— 「被限流」会变成一种消耗额度的方式"
    )
    assert [r for r in shed_used if r[0] == "metrics"] == [], (
        f"平台自己拒绝的调用被计进了调用指标：{shed_used} —— mcp_ext_calls_total 会多出一堆"
        f"从未发生的「失败调用」，把排查引向第三方"
    )
    assert shed_full == [(("tb", "global"), {})], f"被拒这件事没有任何观测信号：{shed_full}"


def test_bulkhead_full_is_not_a_timeout_anywhere_it_matters(monkeypatch):
    """🔴 两条判定都只能靠"类型 + 文案"分开，所以**两边各钉一条**。

    1. `errors.is_transient(BulkheadFull) is False` —— 它决定熔断要不要记这次失败；
    2. 文案不含「超时」—— `loop.py:413` 只认类型，但**模型读的是文案**，
       而 `agent/loop.py:416` 的通用分支会把 `str(exc)` 原样回喂。

    变异：`class BulkheadFull(TimeoutError)` ⇒ 两条断言一起红。
    """
    exc = bulkhead.BulkheadFull("global", 32)
    assert isinstance(exc, Exception) is True
    assert isinstance(exc, TimeoutError) is False, "被拒的那次会被当成超时"
    assert errors.is_transient(exc) is False, "会被记成第三方的一次暂时性故障"
    assert "并发已满" in str(exc)
    assert "超时" not in str(exc)


def test_the_shed_text_the_model_reads_is_distinguishable(monkeypatch):
    """端到端：**模型真正读到的那句话**来自 `_run_one_tool`，在这里断言它。

    ⚠️ 不自己拼 `f"工具 {name} 执行出错：{e}"`（那是**镜像**，改坏了照样绿）——
    走真的 `_run_one_tool`，拿真的返回值。

    变异：让 `BulkheadFull` 继承 `TimeoutError` ⇒ 落到 `except TimeoutError` 那一支
    ⇒ 文案变成「工具 X 执行超时」、`"超时" not in out` 红。
    """
    _caps(monkeypatch, g=1, pt=0, wait=0.0)

    async def main():
        gate = _install(monkeypatch)
        holder = asyncio.create_task(_handler("s1", "t_hold")({}, None))
        await _until(lambda: gate.n == 1)

        spec = ToolSpec(name="mcp__s1__remote_tool", description="d",
                        input_schema={"type": "object"}, readonly=True,
                        handler=_handler("s1", "t_shed"), untrusted_output=True)
        # ⚠️ 显式解 4 个（批 10 加了 `attempts`），⛔ 不用切片 —— 见
        # `test_mcp_ext_ssrf.py::_run` 那段：漏跟 arity 会让整文件静默不执行。
        out, ok, _ms, _attempts = await L._run_one_tool(
            {"name": spec.name, "args": {}}, [spec], _ctx(), 1, 1, lambda _e: None)

        gate.release.set()
        await holder
        return out, ok

    out, ok = asyncio.run(main())

    assert ok is False
    assert "并发已满" in out, f"模型读到的不是我们的文案：{out!r}"
    assert "超时" not in out, f"被拒的那次被说成了超时，模型会当成对方故障：{out!r}"
    # 拒绝文案是**我们自己写的** ⇒ 不进不可信块（同超时文案那条）
    assert "<untrusted_document" not in out


# ═══════════════════════════════════════════════════════════
# 3. 🔴 名额一定要还（四条出口，逐个钉）
# ═══════════════════════════════════════════════════════════

def test_slot_is_returned_on_the_success_path(monkeypatch):
    """成功路径要还名额。变异：`bulkhead.release` 改成 no-op ⇒ 第 2 次被拒 ⇒ 红。

    🔴 这条是**第一个会在生产上炸的**：每次调用漏一个名额 ⇒ 上限次调用之后
    这个空间的 bulkhead **永久满载**，所有外部工具再也调不动，而日志里只有
    一堆「并发已满」（看起来像"有人把第三方打爆了"，方向完全错）。
    """
    _caps(monkeypatch, g=32, pt=1, wait=0.0)

    async def main():
        gate = _install(monkeypatch)
        gate.release.set()                       # 不算排队，进来就放行
        h = _handler("s1", "t1")
        assert "远端返回" in await h({}, None)    # 第 1 次跑完（名额必须已还）
        assert "远端返回" in await h({}, None)    # 第 2 次还能跑

    asyncio.run(main())


def test_slot_is_returned_on_the_pause_path(monkeypatch):
    """🔴 **平台暂停也要还名额**（本批最容易被漏掉的一条路径）。

    暂停走的是 `outcome = "paused"` 那一支：它**故意**跳过配额与指标。
    把 `bulkhead.release(slot)` 写进 `if outcome != "paused":` 里很自然
    —— 而暂停恰恰是最容易连点的操作，点几次就把上限吃光。

    变异：把 `finally` 里的 `bulkhead.release(slot)` 挪进 `if outcome != "paused":` ⇒
    这次的暂停漏还 ⇒ 下面的 acquire 被拒 ⇒ 红。
    """
    from octoever.agent import control

    _caps(monkeypatch, g=32, pt=1, wait=0.0)

    async def main():
        _install(monkeypatch, mode="cancel")
        sig = control.new_signal()
        sig.hit = True
        sig.kind = "pause"
        token = control.bind(sig)
        try:
            with pytest.raises(asyncio.CancelledError):
                await _handler("s1", "t1")({}, None)
        finally:
            control.unbind(token)
        # 名额必须已经还回来（暂停不该消耗额度，也不该消耗并发名额）
        slot = await bulkhead.acquire("t1")
        bulkhead.release(slot)

    asyncio.run(main())


def test_slot_is_returned_on_the_error_path(monkeypatch):
    """异常路径（非取消、非暂停）也要还名额。

    变异：只在"成功"那支还（把 release 写进 `outcome == "ok"` 的分支）⇒ 红。
    """
    _caps(monkeypatch, g=32, pt=1, wait=0.0)

    async def main():
        _install(monkeypatch, mode="boom")
        with pytest.raises(RuntimeError):
            await _handler("s1", "t1")({}, None)
        slot = await bulkhead.acquire("t1")
        bulkhead.release(slot)

    asyncio.run(main())


# ═══════════════════════════════════════════════════════════
# 4. 🔴 取消：CPython 只管"被取消的那一次"，没拿到/已拿到的都得自己收
# ═══════════════════════════════════════════════════════════

def test_cancel_while_waiting_for_the_global_slot_returns_the_tenant_slot(monkeypatch):
    """🔴🔴 **本批最值钱的一个坑**：已经拿到的名额，CPython **不管**。

    `.venv` 3.11 的 `asyncio/locks.py` 只保证「**被取消的那一次** `acquire` 不泄漏」
    （`except CancelledError: if not fut.cancelled(): self._value += 1; ...`）。
    而 `bulkhead.acquire` 要拿**两把**：空间那把拿到手之后、在等全局那把时被取消 ——
    没有 `except BaseException` 回滚的话，那个空间的并发名额就**永久少一个**，
    直到进程重启，且**日志里一个字都没有**。阶段 2 的「暂停」正是 `tool_task.cancel()`，
    所以这条路径不是假想：用户点几次暂停就能把一个空间的额度悄悄吃掉。

    ⚠️ `_until(lambda: _locked("tb"))` 是**防假绿的关键** —— 没有它，
    "取消发生在拿到空间名额之前"和"之后"两种情况的断言完全一样，
    而前者根本不经过要测的那段代码。

    变异（三条都红）：
    - 删掉 `acquire` 里的 `except BaseException` 回滚；
    - 把回滚收窄成 `except BulkheadFull`（"只处理我自己抛的"）⇒ 取消不走这一支；
    - 🔴 **把 `_take` 的 `asyncio.timeout()` 换回 `asyncio.wait_for()`**（本条就是这么
      **撞出来**的，实测过：那次取消被 `wait_for` 静默吞掉 ⇒ 任务继续去拿第二把 ⇒
      **5.0s 后**才抛 `BulkheadFull` 而**不是** `CancelledError`）。
      `wait_for` 的内层是 `ensure_future(...)`，**即使名额空着也多一个调度回合**
      ⇒「内层刚成功、外层还没恢复」这一拍够宽、会被撞上。见 `bulkhead._take` 的注释。
    """
    _caps(monkeypatch, g=1, pt=1, wait=5.0)

    async def main():
        gate = _install(monkeypatch)
        holder = asyncio.create_task(_handler("s1", "ta")({}, None))
        await _until(lambda: gate.n == 1)          # ta 占住「空间+全局」

        waiter = asyncio.create_task(_handler("s1", "tb")({}, None))
        await _until(lambda: _locked("tb"))        # tb 拿到自己的空间名额，堵在全局那把上
        assert _locked(bulkhead._GLOBAL), "全局那把没被占住 ⇒ 取消点是错的（空用例）"

        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter

        gate.release.set()
        await holder

        settings.mcp_ext_bulkhead_wait_timeout = 0.0
        slot = await bulkhead.acquire("tb")        # 🔴 被取消的排队者必须把空间名额还回来
        bulkhead.release(slot)

    asyncio.run(main())


def test_a_cancelled_waiter_does_not_get_credited_a_slot(monkeypatch):
    """被杀掉的排队者**不能**让名额凭空多出来（反向的错：多还）。

    "先记账后拿"是个很自然的写法（`held.append(sem)` 放在 `await _take(...)` 之前），
    它平时完全看不出问题 —— 只有在**取消**时才把"没拿到的名额"还回去，
    于是 `_value` 偏高、上限**静默失效**（这次是宽松方向，所以更危险）。

    变异：把 `held.append(sem)` 挪到 `await _take(sem, ...)` **之前** ⇒
    下面那次 acquire 会**成功**，而 holder 还占着唯一那个全局名额 ⇒ 红。
    """
    _caps(monkeypatch, g=1, pt=0, wait=5.0)

    async def main():
        gate = _install(monkeypatch)
        holder = asyncio.create_task(_handler("s1", "ta")({}, None))
        await _until(lambda: gate.n == 1)          # ta 占住唯一一个全局名额

        waiter = asyncio.create_task(_handler("s1", "tb")({}, None))
        await asyncio.sleep(0)                     # 让它跑到"等全局槽位"
        assert not waiter.done()
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter

        settings.mcp_ext_bulkhead_wait_timeout = 0.0
        # holder 还占着 ⇒ 这一把**必须**被拒（多还了名额才会成功）
        await _expect_shed(bulkhead.acquire("tc"))

        gate.release.set()
        await holder

    asyncio.run(main())


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 这批原先散在 `/tmp/bh_mutate.py`，靠 `/tmp/bh_bak` 里的一份**磁盘副本**还原。
# 收进仓的理由见 `scripts/mutate.py` 的模块 docstring：**还原责任归装置**（那条 `finally`
# 立即还原 + 收尾逐字节复校）。`/tmp` 那套一次还原失败就把变异**永久留在工作区**，
# 而且长得像「有人改过这一行」—— 本仓真的发生过，就是 M7 那次（详见下面那条注释）。
#
# 🔴 **M4 / M10 的锚点刻意带上了邻行**：`loader.py` 里 `bulkhead.acquire(tenant_id)` 在
# 生产路径（8 空格缩进，:1062）与试跑路径（12 空格，:1422）各出现一次，而 **8 空格那串是
# 12 空格那行的子串** ⇒ 只写一行会命中两处。装置对 `count != 1` 是**拒绝**（不是"改第一个
# 撞上的"）⇒ 歧义的锚点必须自己扩到唯一，⛔ 别把装置的唯一性检查放宽。
#
# 🔴 **M7 的锚点一度"失效"，根因不在锚点**：工作区里那一行**就是**变异后的文本
# （`if hit is None:` —— 泄漏，从未还原）。HEAD 是对的，所以这条变异当时报的是
# 「锚点没匹配上」，读起来像「这条变异无效」。**见到"锚点失效"先怀疑文件已被改过。**
MUTATIONS = [
    ("M1  _sem 一律返回 None（上限整体失效）", "src/octoever/mcp_ext/bulkhead.py", [
        ("    if cap <= 0:\n        return None", "    if True:\n        return None")]),
    ("M2  release 改成 no-op（名额漏还）", "src/octoever/mcp_ext/bulkhead.py", [
        ('    """归还 `acquire` 拿到的名额。🔴 绝不抛（调用点是 `_handler` 的 `finally` **第一句**）。"""\n    _give_back(slot.sems)',
         '    """MUT"""\n    pass')]),
    ("M3  只用全局那一把（不建空间信号量）", "src/octoever/mcp_ext/bulkhead.py", [
        # ⚠️ 锚点是**三行**：2026-09-30 stdio 批加了第三把（`_STDIO`）⇒ 锚点跟着长。
        # 只锚前两行的话留下 stdio 那一档，红不红就看运气了。
        (('        for key, cap, scope in ((tenant_id, tenant_cap, "tenant"),\n'
         '                                (_GLOBAL, global_cap, "global"),\n'
         '                                (_STDIO, stdio_cap, "stdio")):'),
         '        for key, cap, scope in ((_GLOBAL, global_cap, "global"),):')]),
    ("M4  loader 里空间键带上 server（按租户+server）", "src/octoever/mcp_ext/loader.py", [
        ('        slot = await bulkhead.acquire(tenant_id, stdio=stdio)\n\n        sid = server["id"]',
         '        slot = await bulkhead.acquire(f"{tenant_id}:{server[\'id\']}", stdio=stdio)\n\n        sid = server["id"]')]),
    ("M5  空间键写死成常量（所有空间共用一把）", "src/octoever/mcp_ext/bulkhead.py", [
        ('        for key, cap, scope in ((tenant_id, tenant_cap, "tenant"),',
         '        for key, cap, scope in (("ALL", tenant_cap, "tenant"),')]),
    ("M6  把 0 当字面上限（Semaphore(0) 而非不限）", "src/octoever/mcp_ext/bulkhead.py", [
        ("    if cap <= 0:\n        return None", "    if cap < 0:\n        return None")]),
    ("M7  信号量永久缓存（改配置要重启）", "src/octoever/mcp_ext/bulkhead.py", [
        ("    if hit is None or hit[1] != cap:", "    if hit is None:")]),
    ("M8  reset 空实现", "src/octoever/mcp_ext/bulkhead.py", [
        ('    """清空全部信号量。**给测试用**（进程内单例，用例之间必须隔离，同 `breaker.reset()`）。"""\n    _sems.clear()',
         '    """MUT"""\n    pass')]),
    ("M9  BulkheadFull 继承 TimeoutError", "src/octoever/mcp_ext/bulkhead.py", [
        ("class BulkheadFull(Exception):", "class BulkheadFull(TimeoutError):")]),
    ("M10 loader 把取名额挪进记账 try", "src/octoever/mcp_ext/loader.py", [
        ('        slot = await bulkhead.acquire(tenant_id, stdio=stdio)\n\n        sid = server["id"]',
         '        sid = server["id"]'),
        # ⚠️ 第二处锚点 2026-09-30 随传输接缝改过：`async with build_client(server) as client:`
        # 那一行塌成了 `async with _transport(server) as (read, write):`（唯一的装配点）。
        ("        try:\n            try:\n                async with _transport(server) as (read, write):",
         "        try:\n            slot2 = await bulkhead.acquire(tenant_id, stdio=stdio)\n            try:\n                async with _transport(server) as (read, write):"),
        ('            # ⛔ 仍然绝不加 `return`（见下面对 `paused` 的明文禁令）。\n            bulkhead.release(slot)',
         '            # ⛔ 仍然绝不加 `return`（见下面对 `paused` 的明文禁令）。\n            bulkhead.release(locals().get("slot2", bulkhead.Slot(())))')]),
    ("M11 release 从 finally 第一句挪进 paused 那条分支里", "src/octoever/mcp_ext/loader.py", [
        ('            bulkhead.release(slot)\n            # 🔴 成功失败都记',
         '            # 🔴 成功失败都记'),
        ('            if outcome != "paused":\n                elapsed',
         '            if outcome != "paused":\n                bulkhead.release(slot)\n                elapsed')]),
    ("M12 held.append 挪到 _take 之前（先记账后拿）", "src/octoever/mcp_ext/bulkhead.py", [
        ("            await _take(sem, wait, scope, cap)\n            held.append(sem)",
         "            held.append(sem)\n            await _take(sem, wait, scope, cap)")]),
    ("M13 回滚收窄成 except BulkheadFull（取消不回滚）", "src/octoever/mcp_ext/bulkhead.py", [
        ("    except BaseException as e:  # noqa: BLE001 —— 🔴 BaseException：`CancelledError` 也要回滚",
         "    except BulkheadFull as e:  # noqa: BLE001 —— MUT")]),
    ("M14 asyncio.timeout 换回 asyncio.wait_for（吞外部取消）", "src/octoever/mcp_ext/bulkhead.py", [
        ("        async with asyncio.timeout(wait):\n            await sem.acquire()",
         "        await asyncio.wait_for(sem.acquire(), wait)")]),
]
