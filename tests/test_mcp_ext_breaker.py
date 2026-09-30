"""外部工具的熔断（P1）—— 阈值 / 半开 / 复位，以及**什么算失败**。

## 🔴 本文件的两组断言，各自钉一个容易写错的地方

**A. 只有「暂时性故障」计入。** 确定性失败（业务错误 / 401 / 响应过大 / 配置错）
计进去 = 让一个**凭据过期**伪装成**服务挂了** —— 管理员会去查第三方的日志，
而真相在他自己的配置里。所以 `is_transient` 的每一档都要有一条独立用例。

**B. `CancelledError` 必须计入。** `agent/loop.py` 用 `asyncio.wait_for` 包着外部调用，
30s 一到**被调方内部收到的是 `CancelledError`**（`TimeoutError` 只抛给 `wait_for` 的调用方）。
用 `except Exception` 的实现在这里会漏记 —— 而超时正是最主要的故障形态。
"""

from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager

import pytest

from octoever.config import settings
from octoever.mcp_ext import breaker, errors


@pytest.fixture(autouse=True)
def _clean_breaker():
    """熔断态是进程内单例 ⇒ 用例之间必须隔离，否则「连续 5 次」会被前面的用例污染。"""
    breaker.reset()
    yield
    breaker.reset()


# ══ A. 什么算失败（`errors.is_transient`） ══════════════════════════════

def test_timeout_is_transient():
    assert errors.is_transient(TimeoutError("read timed out")) is True


def test_cancelled_error_is_transient():
    """🔴 见模块 docstring B：`wait_for` 超时在被调方内部就是 `CancelledError`。

    变异：把 `is_transient` 里的 `CancelledError` 分支删掉（或让 `_handler` 用
    `except Exception`）⇒ 本用例变红，且超时永远不会跳闸。
    """
    assert errors.is_transient(asyncio.CancelledError()) is True


def test_response_too_large_is_not_transient():
    """🔴 **我们自己的闸门**触发的 —— 参数不变则永远复现，重试没有意义。

    变异：去掉 `is_transient` 里 `ResponseTooLarge` 那一支 ⇒ 变红，
    表现为"某个第三方一返回大响应就被熔断"（而那只是它数据多）。
    """
    assert errors.is_transient(errors.ResponseTooLarge(1024)) is False


def test_auth_reject_is_not_transient():
    """401/403 = 凭据过期 / 被停 / IP 未放行 —— 确定性，重试一万次也一样。

    变异：把状态码判断删掉 ⇒ 变红。
    """
    class _Resp:
        status_code = 401

    class _Err(Exception):
        response = _Resp()

    assert errors.is_transient(_Err()) is False


def test_client_error_status_is_not_transient():
    class _Resp:
        status_code = 404

    class _Err(Exception):
        response = _Resp()

    assert errors.is_transient(_Err()) is False


def test_server_error_status_is_transient():
    """5xx = 对方内部故障，通常自愈 ⇒ 计入。"""
    class _Resp:
        status_code = 503

    class _Err(Exception):
        response = _Resp()

    assert errors.is_transient(_Err()) is True


def test_connect_error_is_transient():
    class ConnectError(Exception):
        pass

    assert errors.is_transient(ConnectError("connection refused")) is True


def test_unknown_error_is_not_transient():
    """兜底**不归因**：原因可能来自我们自己 ⇒ 保守方向是**不计**。

    变异：把 `is_transient` 末尾的 `return False` 改成 `True` ⇒ 变红，
    表现为"我们自己的配置 bug 被算成第三方的锅"。
    """
    assert errors.is_transient(ValueError("坏配置")) is False


def test_business_error_is_not_an_exception_at_all():
    """🔴 钉住"两处都要判"这条：`is_error: true` 不是异常，是正常返回。

    ⇒ 它**进不了** `is_transient` 的射程，调用点必须自己判（`loader._handler` 里
    `_format_result` 之后那个分支）。本用例只固定这个事实，防止有人
    把业务错误的判定"顺手"塞进 `is_transient` 然后以为覆盖了。
    """
    # `is_transient` 只看异常对象；业务错误没有异常对象 ⇒ 这条路根本不通。
    # 真正的断言在 `test_mcp_ext_quota.py`（业务错误照常计配额、不跳闸）。
    assert errors.is_transient(RuntimeError("远端返回了业务错误")) is False


# ══ A2. `BaseExceptionGroup` 必须剥到叶 ════════════════════════════════
# 🔴 **为什么这一节是非有不可的**：`mcp.client.streamable_http` 用
# `anyio.create_task_group()` 包着 `post_writer` ⇒ **任何**叶异常到达这里时都被裹成
# `BaseExceptionGroup("unhandled errors in a TaskGroup", [叶])`。而 `is_transient` /
# `_describe` 的判据全是**按类型**的 ⇒ 不解包的话：连不上的 HTTP 服务**永远不跳闸**
# （熔断静默失效，正确性问题），日志与 `status.last_error` 只留一句 TaskGroup（排查无门）。
# ⚠️ 这一节的每一条都对应一个真实现场：日志里 `server=fake 发现失败:
# unhandled errors in a TaskGroup (1 sub-exception)` 就是它没解包时的样子。


def _group(*inner: BaseException) -> BaseExceptionGroup:
    """SDK 那个形状的组：消息逐字照抄 `anyio` 的。"""
    return BaseExceptionGroup("unhandled errors in a TaskGroup", list(inner))


def test_exception_group_unwraps_to_the_leaf():
    """`describe_exception` 说的是**叶**的死因，不是 "TaskGroup"。"""

    class ConnectError(Exception):
        pass

    msg = errors.describe_exception(_group(ConnectError("connection refused")), "t")
    assert "连不上" in msg, msg
    assert "TaskGroup" not in msg, f"组没被剥开，死因被埋了：{msg}"


def test_connect_error_inside_a_group_is_transient():
    """🔴 **熔断计数那条**：组里裹着 ConnectError ⇒ 仍然算暂时性故障。

    变异：把 `is_transient` 里的 `exc = root_cause(exc)` 删掉 ⇒ 本用例变红
    （`type(exc).__name__ == "BaseExceptionGroup"` ⇒ 落到末尾兜底 `False`），
    真实后果是**HTTP 死站永远不跳闸**：用户每次问答都白等满 30s 超时。
    """

    class ConnectError(Exception):
        pass

    assert errors.is_transient(_group(ConnectError("connection refused"))) is True


def test_http_5xx_inside_a_group_is_transient():
    class _Resp:
        status_code = 503

    class _Err(Exception):
        response = _Resp()

    assert errors.is_transient(_group(_Err())) is True


def test_auth_reject_inside_a_group_is_not_transient():
    """🔴 解包**不许软化"确定性"那一半**：401/403 裹进组里也照样不计熔断。

    （凭据过期的配置错误若被计进熔断，会把管理员的排查方向从自己的凭据
    指向第三方的日志 —— 那正是 `_describe` 里"不归因"注释要避免的事。）
    """

    class _Resp:
        status_code = 403

    class _Err(Exception):
        response = _Resp()

    assert errors.is_transient(_group(_Err())) is False


def test_response_too_large_inside_a_group_is_not_transient():
    """自有闸门（我们自己的上限）裹进组里也不许变成"暂时性"。"""
    assert errors.is_transient(_group(errors.ResponseTooLarge(1024))) is False


def test_nested_groups_unwrap():
    """组可以套组（`anyio` 的 TaskGroup 里再起 TaskGroup）⇒ 要一直剥到叶。"""

    class ConnectError(Exception):
        pass

    deep = _group(_group(_group(ConnectError("connection refused"))))
    assert errors.is_transient(deep) is True
    assert "连不上" in errors.describe_exception(deep, "t")


def test_root_cause_is_identity_for_a_plain_exception():
    """正对照：非组是**恒等** —— 上面那几条绿的证据是"组被剥开了"，不是"全都变了"。

    ⚠️ 空组**构造不出来**（`BaseExceptionGroup(msg, [])` 直接 `ValueError`），
    所以 `root_cause` 里那半句 `not cur.exceptions` 是防御性的、不可达 —— 留着是
    因为它同时挡住"某个子类自称是组却没有 `exceptions`"。
    """
    err = ValueError("坏配置")
    assert errors.root_cause(err) is err
    t = TimeoutError("read timed out")
    assert errors.root_cause(t) is t


# ══ B. 阈值 / 半开 / 复位 ═════════════════════════════════════════════

def test_trips_after_consecutive_failures(monkeypatch):
    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", 5)
    monkeypatch.setattr(settings, "mcp_ext_breaker_cooldown", 60.0)

    for _ in range(4):
        breaker.mark_failure("s1")
    assert breaker.is_open("s1") is False, "第 4 次就跳了（阈值是 5）"

    breaker.mark_failure("s1")
    assert breaker.is_open("s1") is True


def test_success_resets_the_consecutive_counter(monkeypatch):
    """「**连续**」的语义：中途成功一次，计数归零。

    变异：`mark_success` 里不清 `_fails` ⇒ 变红（偶发失败会攒起来把服务停掉）。
    """
    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", 3)

    breaker.mark_failure("s1")
    breaker.mark_failure("s1")
    breaker.mark_success("s1")      # 中途通了一次
    breaker.mark_failure("s1")
    breaker.mark_failure("s1")
    assert breaker.is_open("s1") is False, "成功没有复位计数"


def test_half_open_success_recovers(monkeypatch):
    """冷却到期 ⇒ 半开；试探成功 ⇒ 彻底恢复（计数与冷却一并清零）。"""
    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", 2)
    monkeypatch.setattr(settings, "mcp_ext_breaker_cooldown", 0.05)

    breaker.mark_failure("s1")
    breaker.mark_failure("s1")
    assert breaker.is_open("s1") is True

    time.sleep(0.06)
    assert breaker.is_open("s1") is False, "冷却到期后没半开（惰性判定失效）"

    breaker.mark_success("s1")
    # 恢复之后要能重新攒满阈值，而不是一次就跳
    breaker.mark_failure("s1")
    assert breaker.is_open("s1") is False


def test_half_open_failure_trips_immediately(monkeypatch):
    """🔴 **半开试探失败 ⇒ 立刻回到跳闸**，而不是重新攒满 N 次。

    变异：删掉 `_half_open` 那一支（回到"重新攒计数"）⇒ 变红。
    真实代价：每次冷却到期都要用户再白等 N × 30 秒才再次跳闸。
    """
    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", 5)
    monkeypatch.setattr(settings, "mcp_ext_breaker_cooldown", 0.05)

    for _ in range(5):
        breaker.mark_failure("s1")
    assert breaker.is_open("s1") is True

    time.sleep(0.06)
    assert breaker.is_open("s1") is False        # 半开

    breaker.mark_failure("s1")                   # 试探失败
    assert breaker.is_open("s1") is True, "半开试探失败后没有立刻回到跳闸"


def test_servers_are_isolated(monkeypatch):
    """一个 server 跳闸不影响别的（装配层按 server 逐个判）。"""
    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", 2)

    breaker.mark_failure("bad")
    breaker.mark_failure("bad")
    assert breaker.is_open("bad") is True
    assert breaker.is_open("good") is False


def test_threshold_one_trips_on_first_failure(monkeypatch):
    """边界：`mcp_ext_breaker_failures = 1` 合法（`_cfg` 只把 0/负数夹到 1）。"""
    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", 1)
    breaker.mark_failure("s1")
    assert breaker.is_open("s1") is True


def test_snapshot_lists_open_servers(monkeypatch):
    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", 1)
    monkeypatch.setattr(settings, "mcp_ext_breaker_cooldown", 60.0)

    breaker.mark_failure("s1")
    snap = breaker.snapshot()
    assert snap["breaker_open_servers"] == ["s1"]


def test_is_open_on_unknown_server_is_false():
    assert breaker.is_open("never-seen") is False


def test_never_raises(monkeypatch):
    """承重墙：熔断自己坏了绝不能让整轮问答挂掉。"""
    class _Boom:
        def __getattr__(self, name):
            raise RuntimeError("boom")

    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", _Boom(), raising=False)

    breaker.mark_failure("s1")      # 不许抛
    breaker.mark_success("s1")      # 不许抛
    assert isinstance(breaker.is_open("s1"), bool)
    assert isinstance(breaker.snapshot(), dict)


# ══ C. 与装配层的接缝：跳闸 ⇒ 不挂该 server ════════════════════════════

@asynccontextmanager
async def _noop_cm(value=None):
    yield value


def _patch_mcp_call(monkeypatch, *, behaviour):
    """把 `_handler` 内部那两处 import 换成假的（它们是**函数内** import ⇒ patch 源模块）。

    ⚠️ 版本协商（`_negotiate`）也一并换成 no-op：真 SDK 的 `negotiate_auto` 会碰
    `session.send_discover` 等私有方法，而**协商不是本文件要测的东西** ——
    让它进来只会把用例变成"假 session 要仿多少个方法"的竞赛。
    """
    import mcp.client.session as _session_mod
    import mcp.client.streamable_http as _http_mod

    from octoever.mcp_ext import loader as _loader

    class _FakeSession:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def call_tool(self, name, args, read_timeout_seconds=None):
            return await behaviour()

    async def _noop_negotiate(session):
        return None

    monkeypatch.setattr(_session_mod, "ClientSession", _FakeSession)
    monkeypatch.setattr(_http_mod, "streamable_http_client",
                        lambda *a, **kw: _noop_cm((None, None)))
    monkeypatch.setattr(_loader, "_negotiate", _noop_negotiate)


def _server(sid="s1"):
    return {"id": sid, "url": "https://example.com/mcp", "headers": {}}


@pytest.mark.asyncio
async def test_handler_records_failure_and_quota_on_timeout(monkeypatch):
    """🔴 **本批最隐蔽的一处**：`wait_for` 取消（= 超时）时跑得通两条记账路径。

    变异：把 `_handler` 的 `except BaseException` 改回 `except Exception`
    ⇒ **本用例变红，且只有第一条断言红**（实测过）。
    两条路径漏的**不一样**，值得记住：

    - **熔断**漏记 —— `except Exception` 接不住 `CancelledError`，
      所以"超时"这一最主要的故障形态**永远不跳闸**。这是真正致命的那条。
    - **配额照记** —— 外层 `finally` 在取消传播时**仍然执行**（`ok=False`），
      所以调用量不漏。⚠️ 别把这条当成"两个都漏"——断言要分开写，
      否则改对了一处、另一处仍错也看不出来。
    """
    recorded: list[tuple] = []
    monkeypatch.setattr("octoever.mcp_ext.usage.record",
                        lambda *a, **kw: recorded.append((a, kw)))
    monkeypatch.setattr("octoever.mcp_ext.breaker.mark_failure",
                        lambda sid: recorded.append(("mark_failure", sid)))
    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", 1)

    async def _hang():
        raise asyncio.CancelledError()

    _patch_mcp_call(monkeypatch, behaviour=_hang)

    from octoever.mcp_ext.loader import _make_handler

    handler = _make_handler(_server(), "remote_tool", [], "t1")
    with pytest.raises(asyncio.CancelledError):
        await handler({}, None)

    assert ("mark_failure", "s1") in recorded, "超时没有记熔断失败"
    assert any(isinstance(r, tuple) and r[0] for r in recorded
               if isinstance(r, tuple) and len(r) == 2 and r[0] != "mark_failure"), \
        "超时没有记调用（配额会漏计）"


@pytest.mark.asyncio
async def test_handler_does_not_count_deterministic_failure(monkeypatch):
    """确定性失败（模拟 401 拒绝）⇒ **不**记熔断。"""
    marked: list[str] = []
    monkeypatch.setattr("octoever.mcp_ext.breaker.mark_failure",
                        lambda sid: marked.append(sid))

    class _Resp:
        status_code = 401

    class _Reject(Exception):
        response = _Resp()

    async def _reject():
        raise _Reject()

    _patch_mcp_call(monkeypatch, behaviour=_reject)

    from octoever.mcp_ext.loader import _make_handler

    handler = _make_handler(_server(), "remote_tool", [], "t1")
    with pytest.raises(RuntimeError):
        await handler({}, None)

    assert marked == [], "401 被计进了熔断（会把凭据问题伪装成服务挂了）"


# ══ D. 🆕 阶段 2：平台主动暂停**不是**外部服务的故障 ══════════════════════

@pytest.mark.asyncio
async def test_platform_pause_does_not_harm_the_breaker_or_the_quota(monkeypatch):
    """🔴 **本批最重要的一条运维用例**：用户点一次暂停，不能误伤一个外部服务。

    场景与上面那条「超时」用例**逐字相同**（`call_tool` 里抛 `CancelledError`），
    唯一的区别是：这次取消是**平台主动暂停**发起的（`pause_hit()` 为真）。
    没有旁路的话，用户每点一次暂停都会：① 给这个外部服务记一次熔断失败
    （攒够阈值就跳闸，而熔断**波及整个空间**）；② 在 `finally` 里被扣一次调用配额。
    症状不是「停不住」，而是「暂停键在悄悄吃掉额度」—— 没有任何报错。

    变异：
    - 删掉 `_handler` 里那段暂停旁路 ⇒ 两条断言都红；
    - 把判据从 `_pause_hit()` 改成「装了信号就算」（`control.current() is not None`）⇒
      下面的 `test_a_real_cancellation_is_still_counted` 红（真故障被静默吞掉）。

    ⚠️ **两条断言必须分开写**（熔断 / 配额是两个出口）：改对一处、另一处仍错时，
    合成一条断言就看不出来了 —— 这正是上面那条超时用例留下的教训。
    """
    recorded: list[tuple] = []
    monkeypatch.setattr("octoever.mcp_ext.usage.record",
                        lambda *a, **kw: recorded.append(("usage", a, kw)))
    monkeypatch.setattr("octoever.mcp_ext.breaker.mark_failure",
                        lambda sid: recorded.append(("mark_failure", sid)))
    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", 1)

    async def _hang():
        raise asyncio.CancelledError()

    _patch_mcp_call(monkeypatch, behaviour=_hang)

    from octoever.agent import control
    from octoever.mcp_ext.loader import _make_handler

    sig = control.new_signal()
    token = control.bind(sig)
    try:
        # 模拟 K2 竞速里的顺序：**先翻标记、再取消**（`control.mark_hit`）
        sig.hit = True
        sig.kind = "pause"
        handler = _make_handler(_server(), "remote_tool", [], "t1")
        with pytest.raises(asyncio.CancelledError):
            await handler({}, None)
    finally:
        control.unbind(token)

    assert ("mark_failure", "s1") not in recorded, (
        "平台暂停被记成了外部服务的故障 —— 攒够阈值就把整个空间的外部工具一起熔断"
    )
    assert not [r for r in recorded if r[0] == "usage"], (
        f"平台暂停被计进了调用配额：{recorded} —— 「点暂停」会变成一种消耗额度的方式"
    )


@pytest.mark.asyncio
async def test_a_real_cancellation_is_still_counted(monkeypatch):
    """🔴 旁路的判据是 `.hit`，**不是**「装了信号」—— 真故障必须照记。

    变异：把旁路条件从 `isinstance(e, CancelledError) and _pause_hit()`
    放宽成 `isinstance(e, CancelledError)`（或 `control.current() is not None`）⇒
    本用例红。
    🔴 为什么值一条独立用例：超时与暂停**都**以 `CancelledError` 出现在这里
    （`wait_for` 到点时 handler 内部收到的就是它），所以旁路的判据必须是
    「这一次是不是平台发起的」。写成「有没有信号」时，**带任务行的任务**里
    每一次工具超时都会被静默吞掉 —— 熔断永不跳闸，而熔断是六道闸门之一。
    """
    recorded: list[tuple] = []
    monkeypatch.setattr("octoever.mcp_ext.usage.record",
                        lambda *a, **kw: recorded.append(("usage", a, kw)))
    monkeypatch.setattr("octoever.mcp_ext.breaker.mark_failure",
                        lambda sid: recorded.append(("mark_failure", sid)))
    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", 1)

    async def _hang():
        raise asyncio.CancelledError()

    _patch_mcp_call(monkeypatch, behaviour=_hang)

    from octoever.agent import control
    from octoever.mcp_ext.loader import _make_handler

    sig = control.new_signal()
    token = control.bind(sig)
    try:
        # ⚠️ **不翻 `.hit`** —— 装了信号，但这次取消是超时 / 关机，不是平台暂停
        assert sig.hit is False
        handler = _make_handler(_server(), "remote_tool", [], "t1")
        with pytest.raises(asyncio.CancelledError):
            await handler({}, None)
    finally:
        control.unbind(token)

    assert ("mark_failure", "s1") in recorded, (
        "真故障的取消被当成平台暂停放过了 —— 熔断在带任务行的任务里永不跳闸"
    )
    assert [r for r in recorded if r[0] == "usage"], "真故障的调用没有被计入配额"
