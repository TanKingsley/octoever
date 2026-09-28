"""挂起唤醒（C 批）· **通知那一半**：该不该推 / 推给谁 / 推挂了会怎样。

与 `test_agent_await_event.py` 分开的理由写在那个文件的文件头：两半的失效方向
完全不同 —— 那一半错了是「任务永远挂着」或「模型拿到一个不存在的采集结果」，
这一半错了是「该推的不推（**静默失声**）/ 不该推的推了（**打扰**）」。

分四层：

1. **判定层**（`alerts/task_notice.py`）：在场窗口 —— 在场不推、`NULL` 推、
   窗口过期推。判据只有一个输入：`last_viewed_at`。
2. **投递层**：收件人**只有发起人本人**（`owner_user_id`）、渠道、历史行落库。
3. **接线层**（`agent/runner._emit_terminal`）：**三档**发 —— `completed` /
   `failed`（终局）+ `waiting_human`（要用户点头）；`paused` / `waiting_event`
   一条都不发。通知抛异常**绝不反噬**终局落库。
4. **端点层**：`GET` **不写**在场（本仓明令 GET 纯只读）、`POST /viewed` 才写；
   `POST /skip-wait` 走同一条唤醒路径、注入正文如实说「状态未知」。

⚠️ **本文件只覆盖站外推送那一半的判定**：站内收件箱是**永远写、绝不判在场**的
另一份产出（`_write_inbox`），它在 `tests/test_agent_inbox_notice.py` 里单测。
本文件之所以也要打桩 `NotificationInbox`，只是为了**隔离**（不让每条用例往真
meta 库里写行）。

🔴 本仓铁律：**没红的用例是空用例** —— 每条 docstring 里写明变异。

## 🔴 这个文件故意**不**复制 `_stale` 的实现

「在场 ⇒ 不推」这条判据的落点有两层（`deliver_task_notice` 的早返回 +
`_send` 只在后面被 `create_task`），只用例断言 `_stale(...) is True/False`
等于测一个纯函数、而把**真正的行为**（有没有真发出去）留在被测范围外。
所以下面 B1/B2/B3 全部走**真的 `deliver_task_notice`**，判据是
**假 `deliver_alert` 有没有被调到**。
"""

from __future__ import annotations

import ast
import asyncio
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import pytest

import octoever.agent.control as control
import octoever.agent.runner as runner
from octoever.agent import notifier
from octoever.api import routes_agent
from octoever.agent.notifier import TaskNotice
from octoever.alerts import task_notice
from octoever.agent.task_store import (
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_PAUSED,
    STATUS_RUNNING,
    STATUS_WAITING_EVENT,
    STATUS_WAITING_HUMAN,
    now,
)
# ⚠️ **借用**脚手架（不是复制）：通知那一半的起点是「任务真的跑到了终局」，
# 而造出那个前提的最短路径就是 A 组那套。两套各写一份的代价是它们必然漂开，
# 而漂开的表现是「这条用例测的是一个不存在的形状」。
from tests.test_agent_await_event import (  # noqa: F401  (fixture 也在这个名单里)
    TENANT,
    _FakeTaskStore,
    _Lock,
    _ScriptedLLM,
    _Tools,
    _api,
    _call,
    _ctx,
    _open_the_gate,
    _run,
    _say,
    _store,
    _waiting_task,
)
from tests.test_agent_await_event import _api_user as _api_user_fixture
from tests.test_agent_await_event import (
    _no_real_execution as _no_real_execution_fixture,
)
from tests.test_agent_await_event import _jwt_secret as _jwt_secret_fixture
from tests.test_agent_await_event import env as _env_fixture

# 🔴 别名 + 模块级别名赋值是**本仓既有写法**（`test_agent_rounds.py` 里那段注释
# 解释了为什么：`from … import env` 会让 ruff 的 F811 把「形参遮蔽同名 import」
# 判成重定义，而 `env` 必须能当形参用）。
_api_user = _api_user_fixture
_jwt_secret = _jwt_secret_fixture
env = _env_fixture
_no_real_execution = _no_real_execution_fixture


# ═══════════════════════════════════════════════════════════
#  脚手架
# ═══════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def _no_leftover_notifier():
    """用例之间互不带着对方的 notifier 跑（`set_notifier(None)` 就是为这件事加的）。

    ⚠️ 这一条**不是洁癖**：别的用例（或某个走 lifespan 的 TestClient）一旦把
    真的 `deliver_task_notice` 挂上去，本文件「零调用」的断言就会取决于
    **用例的执行顺序** —— 那种绿是假的，而它还特别难查。
    """
    notifier.set_notifier(None)
    yield
    notifier.set_notifier(None)


@dataclass
class _Entry:
    """假 `AlertHistory` 行（只要能被盖字段就行）。"""
    channel: str
    status: str = "sent"
    rule_id: str = ""
    rule_name: str = ""
    task_id: str = ""
    task_name: str = ""


@dataclass
class _FakeChannel:
    """假 `AlertChannel`（`_targets` 只读 `.enabled`）。"""
    type: str
    owner_user_id: str = ""
    enabled: bool = False


class _FakeAlertStore:
    def __init__(self, enabled: set[str] | None = None):
        self.history: list[_Entry] = []
        #: 该用户**启用了**哪几档个人渠道。默认全开 ⇒ B4/B4b 断言的渠道清单
        #: 与「谁被启用」无关地保持 5 档（它们的主题是收件人与落库，不是渠道筛选）。
        #: `enabled=set()` = 一个都没配（B4d）。
        self.enabled = {"wecom", "feishu", "email", "webhook", "sms"} \
            if enabled is None else enabled

    def add_history(self, entry) -> None:
        self.history.append(entry)

    def get_channel(self, channel_type: str, owner_user_id: str = ""):
        """🔴 **5 档全都回实例**，`enabled` 由 `self.enabled` 决定。

        ⚠️ 这里**极容易写成**「没启用的回 `None`」—— 那**看着**像真实 store，实际上把
        `_targets` 里那道 `.enabled` 过滤**替它做掉了** ⇒ 「去掉 .enabled 检查」这个变异
        永远打不红（假 store 已经替你筛过一遍）。真实 `_load` 是把**启用与未启用的行
        一起**读进 `_channels` 的（`store.py::_load`），用户但凡打开过一次
        用户中心→通知渠道，5 行就都建好了、只是 `enabled=False`。
        所以「谁在缓存里」与「谁被启用」是**两件事**，本假件必须照这个形状来。
        """
        if channel_type not in {"wecom", "feishu", "email", "webhook", "sms"}:
            return None
        return _FakeChannel(type=channel_type, owner_user_id=owner_user_id,
                            enabled=channel_type in self.enabled)


class _DeliverProbe:
    """假 `deliver_alert`（记下**它被怎么调的**）+ 假 `get_alert_store`。"""

    def __init__(self, *, boom: bool = False):
        self.calls: list[dict] = []
        self.store = _FakeAlertStore()
        self.boom = boom

    async def __call__(self, store, channels, message, **kw):
        self.calls.append({"store": store, "channels": list(channels),
                           "message": message, **kw})
        if self.boom:
            raise RuntimeError("SMTP 连接被拒绝")
        return [_Entry(channel=c) for c in channels]


class _InboxProbe:
    """假 `NotificationInbox`（记下**谁的信箱**收了**哪一行**）。"""

    def __init__(self):
        self.rows: list[dict] = []

    def __call__(self, tenant_id: str, owner: str):
        probe = self

        class _Box:
            def add(self, item) -> bool:
                probe.rows.append({"tenant_id": tenant_id, "owner": owner,
                                   "item": item})
                return True

        return _Box()


@pytest.fixture
def alerts(monkeypatch):
    probe = _DeliverProbe()
    monkeypatch.setattr(task_notice, "deliver_alert", probe)
    monkeypatch.setattr(task_notice, "get_alert_store", lambda _t: probe.store)
    # 🔴 站内收件箱**也必须打桩**：`deliver_task_notice` 现在第一句就写一行站内通知，
    # 走真 SQLite 的话每条用例都会往 meta 库落行 ⇒ 用例之间互相污染未读计数与保留
    # 上限那类断言（在 `test_agent_inbox_notice.py` 里），而且本文件的「零调用」断言
    # 会变成**取决于执行顺序**的假绿。
    probe.inbox = _InboxProbe()
    monkeypatch.setattr(task_notice, "NotificationInbox", probe.inbox)
    return probe


def _notice(**kw) -> TaskNotice:
    base = {"task_id": "t_notice", "tenant_id": TENANT, "username": "alice",
            "status": STATUS_COMPLETED, "question": "拿到 X 源的采集数据再分析",
            "answer": "分析完了", "last_viewed_at": None, "ref": ""}
    base.update(kw)
    return TaskNotice(**base)


async def _flush() -> int:
    """把 `deliver_task_notice` `create_task` 出去的那半段跑完。

    🔴 **用它，不要 `asyncio.sleep(0)` 猜轮数**：这一半是「真投递」，里面可能有
    好几层 `await`（假 store 是同步的，但真实现要开 SMTP）。`drain_task_notices`
    是生产代码里就有的那一个「等它们发完」的口子（优雅停机用），
    它等的是 `_INFLIGHT` 里的**真任务** ⇒ 不存在「睡得不够」这种偶发红。
    """
    return await task_notice.drain_task_notices(timeout=5)


# ── 第 3 层用的假 Job / 假 store（`_emit_terminal` 的最小前提）──────

class _TerminalStore:
    """`_emit_terminal` 会碰的三件事：落终态、读通知行、**`stop` 那一支清断点**。

    ⚠️ `clear_checkpoint` 是后加的（`stop` 的孤儿快照，设计稿 §5）——
    它**只在 `stop` 那一支**被调到（`runner.py:797`）。⛔ 别因为「大多数用例不走那一支」
    就不实现它：`AttributeError` 会以「用例红」的形式出现，而**读起来像是通知的问题**。
    """

    def __init__(self, row: dict | None = None):
        self.row = row
        self.finished: list[dict] = []
        self.cleared: list[str] = []

    def finish(self, task_id: str, **kw) -> bool:
        self.finished.append({"task_id": task_id, **kw})
        return True

    def notice_row(self, task_id: str) -> dict | None:
        return dict(self.row) if self.row else None

    def clear_checkpoint(self, task_id: str) -> bool:
        self.cleared.append(task_id)
        return True


class _EmitJob:
    """`_emit_terminal` 用到的 Job 属性（`request=None` ⇒ 整段审计被跳过）。"""

    def __init__(self, store):
        self.store = store
        self.request = None
        self.conversation_id = "conv_1"
        self.question = "拿到 X 源的采集数据再分析"
        self.resumed = False
        self.request_id = "req_1"


def _out_payload(**kw) -> dict:
    base = {"answer": "分析完了", "unfinished": "", "iters": 2,
            "agent_trace": [], "tools_available": ["crawl_run"],
            "note": "", "rounds": [{"iter": 1, "text": "先看看"}]}
    base.update(kw)
    return base


async def _emit(store, *, signal: control.PauseSignal, out: dict | None = None,
                task_id: str = "t_notice") -> list[dict]:
    frames: list[dict] = []
    await runner._emit_terminal(_EmitJob(store), frames.append, task_id,
                               out or _out_payload(), 0.0, signal)
    return frames


def _done_signal() -> control.PauseSignal:
    """正常跑完的信号（`hit=False` ⇒ 走 `completed` 那一档）。"""
    return control.new_signal()


def _hit(kind: str) -> control.PauseSignal:
    sig = control.new_signal()
    sig.hit, sig.kind = True, kind
    return sig


def _viewed_at(tid: str):
    """直接读 `last_viewed_at` —— `_task_dict`（`get()` 的返回）刻意不带它。"""
    from octoever.models.agent import AgentTask as TaskModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        r = session.query(TaskModel.last_viewed_at).filter(
            TaskModel.id == tid).first()
        return r[0] if r else None
    finally:
        session.close()


# ═══════════════════════════════════════════════════════════
#  1. 判定层：在场窗口（判据只有一个输入 `last_viewed_at`）
# ═══════════════════════════════════════════════════════════

async def test_b1_a_present_user_is_not_pushed(alerts):
    """🔴 B1：**用户还在场 ⇒ 不推**。这一条是「不打扰」那一半的全部实现。

    变异：`_stale` 忽略 `last_viewed_at` 一律回 `True`（"反正推了也不会错"）
    ⇒ 红。线上形态：用户盯着屏幕等答案，任务一完成**又**收到一条邮件 ——
    而这条通知的全部价值就是「你不在的时候替你盯着」。
    """
    await task_notice.deliver_task_notice(
        _notice(last_viewed_at=now() - timedelta(seconds=3)))
    await _flush()

    assert alerts.calls == [], (
        "发起人 3 秒前还看过这条任务（窗口 60s）⇒ 不该推，却推出去了")
    assert not task_notice._INFLIGHT, "判定都过了就不该有在途任务"


async def test_b2_a_never_viewed_task_is_pushed(alerts):
    """🔴 B2：`last_viewed_at IS NULL` ⇒ **推**（失败方向朝「推」）。

    `NULL` = 从没看过（API 发起提问 / 没来得及打第一次心跳 / 早期存量行）。
    这一档最容易被写反成「刚看过」—— 而写反的后果正是本设计最坏的失效形态：
    **界面与通知同时沉默**（用户以为会收到提醒，于是关掉页面白等）。

    变异：`if last_viewed_at is None: return False`（把"没有记录"当成"刚看过"）
    ⇒ 红。
    """
    await task_notice.deliver_task_notice(_notice(last_viewed_at=None))
    await _flush()

    assert len(alerts.calls) == 1, (
        "从没被看过的任务完成时**必须**推一条 —— 判不出来时失败方向朝「推」")


async def test_b3_a_stale_timestamp_is_pushed(alerts):
    """B3：时间戳在窗口之外（90s > 60s）⇒ 推。

    变异：`_stale` 只判「非空」（把窗口判据整个删掉，只剩 `is None` 那一条）
    ⇒ 红。线上形态：用户**半小时前**看过一眼就被永久判成「在场」，
    这个功能从此对他完全失效（而且没有任何日志会说）。

    ⚠️ 与 B1 是**两个方向**：B1 的变异（一律推）打不红本条，
    本条的变异（只判非空）打不红 B1 —— 两条都要有。
    """
    await task_notice.deliver_task_notice(
        _notice(last_viewed_at=now() - timedelta(seconds=90)))
    await _flush()

    assert len(alerts.calls) == 1, "90 秒前那次在场早过期了（窗口 60s），却当成还在场"


# ═══════════════════════════════════════════════════════════
#  2. 投递层：推给谁、怎么推、历史行
# ═══════════════════════════════════════════════════════════

async def test_b4_the_recipient_is_the_initiator_himself(alerts):
    """🔴 B4：收件人 = **发起人本人**（`owner_user_id`），而**不是**租户群。

    用户拍板「不打扰别人 > 保证送达」。走 `owner_user_id=` 会进**个人规则**分支：
    租户级基线、订阅者 ∪ 发起人两段**整体跳过**（`alerts/store.py`）。
    ⛔ 所以这里**也不能**再传 `audience` / `initiator` 去"补一份" ——
    那两个参数在个人分支里会被整体忽略，传了只会让人以为还有第二条路。

    变异：去掉 `owner_user_id=notice.username` ⇒ 红（`**kw` 里没有它）。
    线上形态：**某人的任务完成**这条通知进了**租户群**，与本决定正相反。

    ⚠️ 用 `bob` 而不是默认的 `alice`：收件人若被写死或从别处取（比如取 store 的
    作用域用户、或取 `alerts` 的某个默认值），用同一个名字的用例**看不出来**。
    """
    await task_notice.deliver_task_notice(
        _notice(username="bob", last_viewed_at=None))
    await _flush()

    assert len(alerts.calls) == 1
    call = alerts.calls[0]
    assert call.get("owner_user_id") == "bob", (
        f"收件人不是发起人本人：owner_user_id={call.get('owner_user_id')!r}")
    assert "audience" not in call and "initiator" not in call, (
        "个人分支里那两个参数会被整体忽略 —— 传了只会让人误以为有第二条路")
    # ⚠️ 渠道清单**不是**本用例的主题（那是 B4c/B4d）；这里只顺带确认那一路没被换成常数。
    assert set(call["channels"]) == {"wecom", "feishu", "email", "webhook", "sms"}, \
        call["channels"]
    assert "分析完了" in call["message"], "通知正文没带上结果摘要"
    assert "blob" not in call["message"]


async def test_b4c_only_the_channels_the_user_enabled_are_used(alerts):
    """🔴 B4c：投递清单 = **这个用户亲手启用过的那些**，⛔ 不是写死的常数。

    来由（用户 2026-09-28 报的症状）：第一版写死 `["email","wecom"]`，注释里给的理由
    （「`webhook` 不在渠道表里」）**是错的** —— 用户中心里能启用的个人渠道有 **5 档**
    （`store.py::_ensure_default_channels` 的 `name_map`：企微/飞书/邮件/Webhook/短信）。
    于是「只启用了**飞书**」这种完全正常的配置 ⇒ **一个渠道都不走**，
    用户看到的就是「配了也收不到」（本模块最该避免的**静默失声**）。

    变异（任一条都必须红）：
    - 把 `_targets` 换回写死的 `["email","wecom"]` ⇒ 这里期望的是 `["feishu"]`；
    - 去掉 `.enabled` 那层过滤（谁在缓存里就发谁）⇒ 会多出 email/webhook/sms；
    - 直接传 `_CHANNELS` 全集 ⇒ 同上。

    ⚠️ 期望值是**写死的字面量**，⛔ 不许从 `task_notice._CHANNELS` 取 ——
    「期望值从被测那条路取」会让这条用例变成恒绿的空用例（本仓已有前科）。
    """
    alerts.store.enabled = {"feishu"}          # 他只启用了飞书
    await task_notice.deliver_task_notice(_notice(last_viewed_at=None))
    await _flush()

    assert len(alerts.calls) == 1
    assert alerts.calls[0]["channels"] == ["feishu"], (
        f"投递渠道与用户启用的对不上（他会静默收不到）：{alerts.calls[0]['channels']}")


async def test_b4d_no_enabled_channel_still_leaves_exactly_one_record(alerts):
    """B4d：**一个渠道都没启用** ⇒ 只留**一档**去走那条「没发出去」的记录。

    `resolve_instances` 的个人分支对**每一档**取不到实例都会留一条 `failed` 历史行
    （文案：「你的个人渠道「x」未配置或未启用，本条告警**没有发出去**」）。
    那是「我配了怎么没收到」的唯一线索，所以**必须有**；但**只能有一条** ——
    把 5 档全集丢进去「让 store 自己筛」的代价是每个没配过渠道的用户
    **每条任务刷 5 条红行**，把真正发出去的那条淹掉。

    变异：`return enabled or [_CHANNELS[0]]` 里的回落去掉（返回空表）⇒ 一次投递都不会发生、
    `alerts.calls` 为空 ⇒ 红；把回落写成 `_CHANNELS` ⇒ 期望的 `["wecom"]` 变成 5 档 ⇒ 红。

    ⚠️ 真实 `deliver_alert` 会把那一档渲染成**红行**（`status='failed'`）—— 那一段属于
    `store.resolve_instances` 的既有实现（那里已有自己的用例），本文件用假 `deliver_alert`
    ⇒ 这里只钉「我们交给它的是**哪一档**」。
    """
    alerts.store.enabled = set()                # 一个都没启用
    await task_notice.deliver_task_notice(_notice(last_viewed_at=None))
    await _flush()

    assert len(alerts.calls) == 1
    assert alerts.calls[0]["channels"] == ["wecom"], (
        f"没启用任何渠道时的回落实的不是一档：{alerts.calls[0]['channels']}")


async def test_b4b_history_rows_are_stamped_and_persisted(alerts):
    """B4b：`deliver_alert` **不落库** ⇒ 调用方必须盖元数据后 `add_history`。

    否则告警历史里那几条只有渠道名，查「我为什么收到这条」时无从下手
    （`task_id` 也没了，而这一条根本不是 `alert_rules` 表里的规则）。

    变异：去掉那一段 `for entry in entries: … add_history(entry)` ⇒ 红。
    （`deliver_alert` 的返回值没人读 = 发出去的每一条**都没有流水**。）
    """
    await task_notice.deliver_task_notice(_notice(last_viewed_at=None))
    await _flush()

    hist = alerts.store.history
    assert [e.channel for e in hist] == ["wecom", "feishu", "email", "webhook", "sms"], (
        f"发出去的那几条没有落历史：{[ (e.channel, e.status) for e in hist ]}")
    assert all(e.rule_id == "agent_task_done" for e in hist)
    assert all(e.task_id == "t_notice" for e in hist)


# ═══════════════════════════════════════════════════════════
#  3. 接线层：只有终局发、支线绝不带崩主线
# ═══════════════════════════════════════════════════════════

async def test_b5_a_broken_notifier_never_breaks_the_terminal_write(monkeypatch):
    """🔴 B5：通知抛异常 ⇒ **终局照样落地、`done` 帧照样发**。

    通知是支线，终局落库与「流的最后一个事件」是主线（漏发 `done` 的后果不是
    报错，是前端**永远转圈**）。⛔ 别为了「别丢告警」把主线搭进去。

    变异：去掉 `notifier.notify_terminal` 里那个 `try/except` ⇒ 异常从
    `_emit_terminal` 里穿出去 ⇒ 红（而且此时那一次请求会变成 500，
    用户拿不到已经生成好的答案）。

    ⚠️ 假 notifier 抛的是**真的异常**（不是返回失败）：`notify_terminal` 的
    契约是「永不抛」，它必须自己接住。
    """
    async def _boom(_notice):
        raise RuntimeError("投递炸了")

    notifier.set_notifier(_boom)
    store = _TerminalStore({"status": STATUS_COMPLETED, "tenant_id": TENANT,
                            "username": "alice", "question": "问", "answer": "答",
                            "last_viewed_at": None})

    frames = await _emit(store, signal=_done_signal())

    assert [f["task_id"] for f in store.finished] == ["t_notice"], (
        "终局没有落库 —— 通知把主线带下水了")
    assert store.finished[0]["status"] == STATUS_COMPLETED
    assert frames and frames[-1]["stage"] == "done", (
        "`done` 帧没发出去 ⇒ 前端会挂在一条永不结束的 SSE 上")


async def test_b6_waiting_states_never_notify(monkeypatch):
    """🔴 B6：`paused` / `waiting_event` 两档**一条都不发**。

    它们都不是终局（后面还有动作，而且用户马上要按按钮 —— `paused` 要按「恢复」，
    `waiting_event` 在等采集跑完）⇒ 在它们身上发「你可以去看了」，
    等于把用户叫到一条**其实还没结束**的任务上。

    ⚠️ **`waiting_human` 已从本用例里移出**（站内通知批）：它现在**要**发 ——
    不是发终局推送，而是「要你点头」这条邀请（见 `test_agent_inbox_notice.py`
    的 `test_approval_emits_with_the_decision_id`）。留在本用例里会让它断言的
    变成一个**新的事实**，而 docstring 里的变异清单会随之漂掉（本仓记过这笔账）。
    ⛔ 但也**不是**「凡落库的档都发」：档是否发由 `runner._emit_terminal` 决定，
    本用例钉的是**它只发三档**，`paused` / `waiting_event` 不在其中。

    变异：把 `_emit_terminal` 里那个 `if stopped:` 改成无条件（或在 paused 分支里
    也加一次）⇒ 红。
    """
    sent: list[TaskNotice] = []

    async def _record(notice):
        sent.append(notice)

    notifier.set_notifier(_record)
    row = {"status": "", "tenant_id": TENANT, "username": "alice",
           "question": "问", "answer": "半截", "last_viewed_at": None}
    want = [(control.CONTROL_PAUSE, STATUS_PAUSED),
            (control.KIND_AWAIT, STATUS_WAITING_EVENT)]

    for kind, expect_status in want:
        store = _TerminalStore(dict(row, status=expect_status))
        await _emit(store, signal=_hit(kind))
        assert store.finished[0]["status"] == expect_status, (
            f"{kind!r} 落成了 {store.finished[0]['status']!r}")
    await _flush()

    assert sent == [], (
        f"`paused` / `waiting_event` 发了 {len(sent)} 条通知 —— 用户会收到一条"
        "「任务已完成」，而那条任务其实还停在那里等他")


async def test_b6b_a_stopped_task_does_notify(monkeypatch):
    """B6b：`stop → failed` **要发**（与 B6 成对读）。

    它是终局（没有断点可恢复），执行体在场、载荷完整，而且「失败了」比「成功了」
    更值得说一句。⛔ 排除「只在 completed 发」那种写法 ——
    用户按了终止就走开，任务失败了他**永远不会知道**。

    变异：去掉 `if stopped: await _notify_terminal(...)` ⇒ 红；同一支里还挂着
    `clear_checkpoint`（`stop` 的孤儿快照），去掉它 ⇒ 本条末尾那句红。

    ⚠️ 用户**亲手**按的按钮那一条（`task_store.request_control` 的 stop 分支，
    等待期没有执行体 ⇒ 只能当场落终态）**刻意不发** —— 他就在界面上看着。
    那一档在 `test_agent_await_event.py::test_a7` 里，与这里不是同一个写入点。
    """
    sent: list[TaskNotice] = []

    async def _record(notice):
        sent.append(notice)

    notifier.set_notifier(_record)
    store = _TerminalStore({"status": STATUS_FAILED, "tenant_id": TENANT,
                            "username": "alice", "question": "问", "answer": "半截",
                            "last_viewed_at": None})

    await _emit(store, signal=_hit(control.CONTROL_STOP))

    assert store.finished[0]["status"] == STATUS_FAILED
    assert [n.status for n in sent] == [STATUS_FAILED], (
        "任务被终止（终局）却没告诉发起人")
    # 🔴 与「发通知」同一支里还有一件事：清掉循环层刚落的那份快照。
    #    ⛔ 别把这条读成重复覆盖 —— 端到端那条（`test_a_real_stop_leaves_no_checkpoint_…`）
    #    验的是**真的没断点**，这条验的是**它在这一支里被调到**（顺序与分支归属）。
    assert store.cleared == ["t_notice"], (
        "`stop` 那一支没有清断点 ⇒ 已终止的任务仍留着可恢复的断点，回放面会给它回吐一份快照")


def test_b11_the_push_text_is_written_per_status():
    """🔴 B11：`_message` 是**三档文案**（本批把二元的 `done` 拆开的那一处）。

    前身是 `done = notice.status == "completed"` ⇒ **不在那一档的一律渲染成**
    「❌ 智能调度任务失败」。当时靠 `_PUSH_STATUSES` 的早返回挡着；本批
    （2026-09-28 拍板）把 `waiting_human` 放进了推送集合，那个写法就会给用户
    发一封**说错性质**的通知 —— 而同一时刻收件箱里那条写的是「需要你确认」。

    🔴 判据落在**性质词**上而不是「有没有文案」：`waiting_human` 的正文里
    ⛔ 不许出现「失败」（它既没失败、也不是终局），且**必须**告诉他在哪里点
    （说不清「要你点头」正是原来不做这一档的理由，做了就得把它担下来）。

    变异：删掉 `waiting_human` 那一支（回落成 `else: 失败`）⇒ 第二条断言红。
    """
    def _n(status: str) -> TaskNotice:
        return TaskNotice(task_id="t1", tenant_id=TENANT, username="alice",
                          status=status, question="抓五条再摘要", answer="",
                          last_viewed_at=None, ref="")

    done, wait, bad = (task_notice._message(_n(s)) for s in
                       (STATUS_COMPLETED, STATUS_WAITING_HUMAN, STATUS_FAILED))

    assert "已完成" in done and "失败" not in done
    assert "需要你确认" in wait, f"`waiting_human` 的抬头错了：{wait!r}"
    assert "失败" not in wait, (
        f"`waiting_human` 被渲染成了失败 —— 这是二元 `done` 那个 bug 的形状：{wait!r}")
    assert "批准" in wait, (
        "既然告诉他不确认就停着，必须同时告诉他在哪儿点（这正是原来不做这一档的理由）")
    assert "失败" in bad


async def test_b12_a_status_with_no_copy_is_never_pushed_as_a_failure(alerts, monkeypatch):
    """🔴 B12：认不出的档 ⇒ **不投递**，⛔ 不是回落成一句「任务失败」。

    这是 `_message` 返回 `""` + `deliver_task_notice` 里「空正文不发」那两行的判据。
    它守的是**下一个人给 `_PUSH_STATUSES` 加档却忘了加文案**的那一刻 —— 没有它，
    表现是「用户收到一封说他任务失败的通知」，而正确表现是「不推 + 一条 warning」。

    ⚠️ 造法：`monkeypatch` 把那个集合**撑大**一个不存在的档。这是唯一能碰到
    那两条分支的路径 —— 在真词表下它们不可达（三档都有文案），所以只能这么验。
    ⛔ 别因为「不可达」就把它删了：不可达正是它存在的意义（同族：`_has_table`
    守卫）。那条 `warning` 是现场唯一的线索，所以本用例**不**断言日志、只断言没投递。

    变异：`_message` 的 `else` 支改成返回失败文案（或 `deliver_task_notice` 里
    去掉 `if not message: return`）⇒ `alerts.calls` 非空 ⇒ 红。
    """
    monkeypatch.setattr(task_notice, "_PUSH_STATUSES",
                        frozenset({"completed", "failed", "waiting_human", "future_state"}))
    await task_notice.deliver_task_notice(
        _notice(status="future_state", last_viewed_at=None))
    await _flush()

    assert alerts.calls == [], (
        "认不出的档投递出去了 —— 它的正文只可能是「失败」（说错性质）或空字符串")


async def test_b5b_the_row_is_reread_after_the_terminal_write(monkeypatch):
    """🔴 B5b：判在场的那个 `last_viewed_at` 必须是**终局这一刻重读**到的值。

    ⛔ 不许用循环开始时那份 —— 用户完全可能就是在任务快跑完时看的它
    （最容易发生的一刻：他等了 3 分钟、点回来看看好了没有）。

    这条的判据是**顺序与来源**：`notice_row` 在 `finish` **之后**被调，
    且信封里的值等于 `notice_row` 回的那个（不是执行体手里那份）。
    做法是让假 store 在 `finish` 时把「用户刚刚看了」写进去，
    再看信封里拿到的是不是它。
    """
    seen: list[TaskNotice] = []

    async def _record(notice):
        seen.append(notice)

    notifier.set_notifier(_record)

    class _LateViewer(_TerminalStore):
        """`finish` 之后用户才看的（用 `finish` 当那个时间点）。"""

        def finish(self, task_id, **kw):
            self.row = dict(self.row, last_viewed_at=now())
            return super().finish(task_id, **kw)

    store = _LateViewer({"status": STATUS_COMPLETED, "tenant_id": TENANT,
                         "username": "alice", "question": "问", "answer": "答",
                         "last_viewed_at": None})
    await _emit(store, signal=_done_signal())
    await _flush()

    assert len(seen) == 1
    assert seen[0].last_viewed_at is not None, (
        "信封里带的是「循环开始时那份」（None），不是终局时候那份 —— "
        "于是刚看完答案的用户又会收到一条邮件")


async def test_b8_no_agent_module_imports_alerts():
    """🔴 B8：`agent/` 里**零** `alerts` import（AST，点名断言）。

    `tests/test_agent_tools.py` 那条白名单闸门已经覆盖了这件事，但它是
    「禁止 import 业务模块」的**批量**口径 —— 将来那张白名单一旦放宽
    （比如为了让 agent 记一笔成本而加进 `cost`），这条红线要**自己**还站着。
    ⇒ 所以这里点名再断言一次，判据是 AST 而不是 grep（注释里写一行
    `# 别 import octoever.alerts` 不该让这条变红）。

    变异：在 `runner.py` 里写 `from ..alerts.senders import deliver_alert`
    ⇒ 红（同时也会打红白名单闸门 —— 两道闸门指向同一件事是有意的）。
    """
    bad: list[str] = []
    for path in sorted(Path("src/octoever/agent").glob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            mods = []
            if isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module]
                if node.level:  # 相对 import：`from ..alerts.senders import ...`
                    mods = ["." * node.level + node.module]
            elif isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            for m in mods:
                if "alerts" in m.split("."):
                    bad.append(f"{path.name}:{node.lineno} {m}")

    assert bad == [], (
        "agent 侧直接 import 了 alerts —— 投递策略必须由组装根注入"
        f"（`notifier.set_notifier`）：{bad}")


# ═══════════════════════════════════════════════════════════
#  4. 端点层：在场心跳（GET 只读）+「不等了」
# ═══════════════════════════════════════════════════════════

def test_b7_get_never_writes_presence(_api_user, monkeypatch):
    """🔴 B7：`GET /agent/tasks/{id}` **不写**在场；只有 `POST /viewed` 写。

    本仓明令 GET 纯只读（`GET /progress` 的前科）。让读顺手写时间戳 =
    用一个**不可控的频率**伪造在场事实（轮询 / 预取 / 缓存重放都会触发），
    而这一列的整个价值就在于它反映「真人还在看」。
    ⇒ 写副作用一旦混进去，判据从「用户在场」变成「有个客户端在轮询」，
    而这个功能会**静默地**永远不推通知。

    变异：在 `get_task` 里顺手调一次 `touch_viewed` ⇒ 红。

    ⚠️ 判据是**列本身**（`last_viewed_at`），不是返回体 —— 顺手写也可以
    什么都不返回。
    """
    _open_the_gate(monkeypatch)
    st = _store("await_user")
    tid = st.create("c00000000002", "问题", owner="await_user")
    assert _viewed_at(tid) is None, "播种失败：新任务不该有在场时间戳"

    assert _api().get(f"/api/v1/agent/tasks/{tid}").status_code == 200
    assert _viewed_at(tid) is None, (
        "`GET /agent/tasks/{id}` 写了在场时间戳 —— 一个纯读接口被轮询时"
        "会把这条任务永久判成「有人看着」")

    assert _api().post(f"/api/v1/agent/tasks/{tid}/viewed").status_code == 200
    assert _viewed_at(tid) is not None, (
        "`POST /viewed` 没写在场 —— 判据的唯一输入从此恒为 NULL ⇒ 人人都会收到提醒")


def test_b9_skip_wait_wakes_the_task_for_real(_api_user, monkeypatch,
                                             _no_real_execution):
    """🔴 B9：「不等了，现在就继续」⇒ 任务**真的**离开 `waiting_event`。

    这条走的是**全真的那一段**（路由 → 真 `begin_awaited` → 真 `claim_awaited`），
    只把「起执行体」换成了桩（`_no_real_execution`）。理由：用户按下去最关心的是
    「它动没动」，而「路由把什么交给了谁」是 B9b 的事 —— 把两件事塞进一条用例，
    失败时读不出是哪一段坏了。

    变异：路由里把 `begin_awaited` 换成 `begin_resume`（= 走 `claim_resume`）
    ⇒ CAS 谓词取不到 `waiting_event` ⇒ 409、状态一字不改 ⇒ 红。
    线上形态：用户点了「不等了」，界面提示「任务当前状态不允许继续」，
    而任务还停在「等待采集完成」——**两个出口互相推诿**。

    ⚠️ 与 `test_agent_await_event.py::test_a9b` 的分工：那条的调用方是**收敛器**
    （扫到采集终局），这条的调用方是**用户点的按钮**。两条走同一个入口，
    但入口前面那一段完全不同（一个要探 `crawl_runs`，一个只读行里的 `await_*`）。
    """
    _open_the_gate(monkeypatch)
    st, tid = _waiting_task(user="await_user", ref="88")
    monkeypatch.setattr(routes_agent, "distributed_lock", _Lock().factory)

    r = _api().post(f"/api/v1/agent/tasks/{tid}/skip-wait")

    assert r.status_code == 202, f"「不等了」回的是 {r.status_code}：{r.text}"
    row = st.get(tid)
    assert row["status"] == STATUS_RUNNING, (
        f"任务还停在 {row['status']!r} —— 用户点了「不等了」但它没动")
    assert row["resume_count"] == 1, "唤醒次数没记 —— 用户看不出发生过一次恢复"
    assert row["await_ref"] == "", "唤醒后必须清空 await 三列"
    assert _no_real_execution == [tid], "执行体没有被接回去"


def test_b9b_the_skip_payload_is_unknown_user_skip(_api_user, monkeypatch):
    """🔴 B9b：路由交给 `begin_awaited` 的 `outcome` 是 `unknown` + `reason=user_skip`。

    ## 🔴 这条判据是**跨仓耦合**的

    路由里的 `"user_skip"` 字面量与 `loop._note_awaited` 里那个
    `reason == "user_skip"` 是**配对**的 —— 改一处而漏另一处，
    用户明明自己点的按钮，模型收到的却是「已超过等待时限」（B9c 钉后半句）。

    ⚠️ 另外两项也各有理由，不能省：
    - `outcome == "unknown"`：⛔ 不许是 `success`（那会让模型拿一份不存在的采集结果）；
    - `kind` / `ref` 取自**行里**：客户端不提供任何输入（这不是一次新提问）。

    变异：把 `"reason": "user_skip"` 改成 `"deadline"` ⇒ 红（B9c 也一起红）。
    """
    _open_the_gate(monkeypatch)
    _st, tid = _waiting_task(user="await_user", ref="88")

    captured: dict = {}

    async def _fake_begin_awaited(job, task_id, emit, *, outcome, lock):
        captured.update(outcome)
        return "started"

    monkeypatch.setattr(runner, "begin_awaited", _fake_begin_awaited)

    assert _api().post(
        f"/api/v1/agent/tasks/{tid}/skip-wait").status_code == 202

    assert captured["outcome"] == "unknown", captured
    assert captured["reason"] == "user_skip", (
        f"reason={captured['reason']!r} —— 它与 `loop._note_awaited` 里那个字面量配对")
    assert captured["kind"] == "crawl_run" and captured["ref"] == "88", (
        "注入正文要告诉模型它等的是哪条 run，取值必须来自**行里**（不是客户端）")


async def test_b9c_the_skip_outcome_reads_as_unknown_not_done(env):
    """🔴 B9c：那段 `outcome` 喂进循环 ⇒ 正文说「状态未知」+「用户选择了不再等待」。

    与 `A2b`（`reason="deadline"`）成对：两档都必须是未知，
    但措辞要说出**是哪一种未知** —— 用户主动不等 vs 等到超时，
    模型据此跟用户解释时的说法不一样。

    变异（两条，各自都会红）：
    - 把 `reason == "user_skip"` 那一支删掉（两档合成一句「已超过等待时限」）；
    - 把 `unknown` 那一档写成 `success`（照 A2b 的变异，正文变「已经跑完」）。

    ⚠️ 用**真的** `_crawl_run_ref` 标记与真的挂起-恢复两段（照 A2）：
    这里要证的正是「唤醒之后不会重新调一次端点」（采集零重放），
    手搓一个 resume 起点就把那件事挪出被测范围了。
    """
    t = _Tools(ref="run_0011")
    store = _FakeTaskStore()
    first = _ScriptedLLM([_call("crawl_run"), _say("我等着")])
    out1 = await _run(env, first, [t.spec("crawl_run")], store=store)
    assert out1["paused"] is True, "播种失败：第一段没有挂起"
    payload = store.ckpt

    # ⚠️ 这是**手抄本**：与 `/skip-wait` 路由产出的那个 dict 逐字同形。
    # 「路由真的产出了这几个字面量」由 B9b 钉（把路由的 reason 改成 deadline
    # 会打红 B9b，而**打不红本条** —— 本条只钉「这几个字面量喂进来之后正文对不对」）。
    # 两半合起来才是那条配对：字面量在哪一侧被改，都有一条会红。
    outcome = {"kind": "crawl_run", "ref": "run_0011", "outcome": "unknown",
               "reason": "user_skip", "detail": {}}

    second = _ScriptedLLM([_say("那我说清楚现在的状态")])
    await _run(env, second, [t.spec("crawl_run")], store=store,
               resume_from=payload, await_outcome=outcome)

    sys0 = str(second.seen[0][0].content)
    assert "状态未知" in sys0, (
        "「不等了」注入的正文没有说状态未知 —— 模型会当成采集已完成")
    assert "用户选择了不再等待" in sys0, (
        f"正文说的是「{sys0[-200:]!r}」—— 用户明明是自己点的按钮，"
        "却被说成等到超时（两档的沟通过程不一样）")
    assert "已经跑完" not in sys0, "不许把「不知道」说成「已完成」"
    assert t.n == {"crawl_run": 1}, (
        f"端点被调了 {t.n} 次 —— 「不等了」把那条不可撤销的采集又发了一遍")


def test_b10_the_two_new_routes_are_sub_resource_paths(_api_user, monkeypatch):
    """B10：两个新端点是 `/tasks/{task_id}/…` 形状（⛔ 不是 `/tasks/viewed`）。

    本仓前科：`/chains/export` 因为路由形状落到 `GET /{task_id}` 上、
    把 `"export"` 当 id ⇒ 404。这里两条都是**子资源**路径，
    所以那个陷阱的形态是「把 `{task_id}` 那段丢掉」——
    `/tasks/viewed` 一旦不存在，请求就落到 `POST /tasks`（建任务）或 404，
    而前端会把它当成「心跳失败」**静默吞掉**（心跳的失败方向是 fail-open）。

    变异：把装饰器里的 `/tasks/{task_id}/viewed` 改成 `/tasks/viewed` ⇒ 红。

    ⚠️ 两条判据：路由表里**有**这两条完整路径（防重命名/搬家），
    且 `GET /tasks/{id}` 仍然正常（防被新路由吃掉）。

    🔴 路由表取的是 **`app.openapi()["paths"]`**，⛔ 不是遍历 `app.routes`：
    后者在本仓只列出顶层 Route/Mount（业务路由在 `_IncludedRouter` 里，
    迭代时看到的是两个 `path=''` 的壳）—— 按 `app.routes` 写，这条用例会
    恒红（而且红的原因看起来像"路由没注册"）。
    """
    _open_the_gate(monkeypatch)
    from octoever.main import app

    paths = set(app.openapi()["paths"])
    for want in ("/api/v1/agent/tasks/{task_id}/viewed",
                 "/api/v1/agent/tasks/{task_id}/skip-wait"):
        assert want in paths, f"路由表里没有 {want}（现有 {len(paths)} 条）"

    st = _store("await_user")
    tid = st.create("c00000000003", "问题", owner="await_user")
    c = _api()
    assert c.get(f"/api/v1/agent/tasks/{tid}").status_code == 200, (
        "`GET /tasks/{id}` 被新路由吃掉了")
    # 少了 `{task_id}` 的形状必须是「没有这条路由」，而不是悄悄落到别的路由上
    assert c.post("/api/v1/agent/tasks/viewed").status_code in (404, 405), (
        "`POST /tasks/viewed` 居然被受理了 —— 说明它落到了 `POST /tasks` 上")


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 原先散在 `/tmp/mut_notice.py`，形状 = `(标签, rel, [(原,改), …], 期望变红的用例子串)`。
# 收编时三处**必须动**，都记在这里：
#
# ① **red 展平成完整 node 串**。原稿写的是裸用例名（`test_b1_…`），而装置拿 red 当
#    **pytest 目标**跑（`_judge` 先只跑点名的那几条）⇒ 裸名字既跑不起来、也判不了
#    「红的是不是这条」。⛔ 别为了省字在这里写 f-string：`ast.literal_eval` 只认字面量。
# ② **N6 / N7 重锚**。原锚点 `if stopped:\n    await _notify_terminal(job, task_id, status)`
#    在后来那批里被拆成了 `if stopped:` / `elif signal.kind == control.KIND_APPROVAL:`
#    （两档告知，中间还插了 `clear_checkpoint`）⇒ 旧串一处都不匹配。**语义一个字没改**：
#    N6 = 非终局也发（`if True`），N7 = stop 那档不发（`if False`）。两条判据（b6 / b6b）原样。
# ③ 三条期望名与真实 node 名**不完全相同**（N4b / N5 / N13 少了尾巴）⇒ 按 `--collect-only`
#    的实测全名展平。⚠️ 这正是「展平对不对由判据自己验」的意思：展错会落进
#    「红了，但红的不是这条」，不会静默绿。
MUTATIONS = [
    ("N1 忽略在场判定（一律推）", "src/octoever/alerts/task_notice.py", [
        ("    if not _stale(notice.last_viewed_at):",
         "    if False:"),
    ], "tests/test_agent_task_notice.py::test_b1_a_present_user_is_not_pushed"),

    ("N2 把 NULL 当成「刚看过」", "src/octoever/alerts/task_notice.py", [
        ("        # 这一档最容易被写反成「刚看过」—— 那正是「静默失声」那一档。\n"
         "        return True",
         "        # 这一档最容易被写反成「刚看过」—— 那正是「静默失声」那一档。\n"
         "        return False"),
    ], "tests/test_agent_task_notice.py::test_b2_a_never_viewed_task_is_pushed"),

    ("N3 只判「非空」、不判窗口", "src/octoever/alerts/task_notice.py", [
        ("        return (task_store.now() - last_viewed_at).total_seconds() >= window",
         "        return False"),
    ], "tests/test_agent_task_notice.py::test_b3_a_stale_timestamp_is_pushed"),

    ("N4 收件人去掉 owner_user_id（会发进租户群）", "src/octoever/alerts/task_notice.py", [
        ("            owner_user_id=notice.username,\n", ""),
    ], "tests/test_agent_task_notice.py::test_b4_the_recipient_is_the_initiator_himself"),

    ("N4b deliver_alert 的返回值没人落库", "src/octoever/alerts/task_notice.py", [
        ("    for entry in entries:\n        try:",
         "    for entry in []:\n        try:"),
    ], "tests/test_agent_task_notice.py::test_b4b_history_rows_are_stamped_and_persisted"),

    ("N5 去掉 notify_terminal 的 try/except（支线带崩主线）", "src/octoever/agent/notifier.py", [
        ("    try:\n"
         "        await fn(notice)\n"
         "    except Exception as e:  # noqa: BLE001 —— 见模块 docstring：支线绝不带崩主线\n"
         '        logger.warning(f"[agent] 终局通知投递失败（任务 {notice.task_id}）：{e}")\n',
         "    await fn(notice)\n"),
    ], "tests/test_agent_task_notice.py::test_b5_a_broken_notifier_never_breaks_the_terminal_write"),

    # ⚠️ 下面两条的锚点**带上了一行注释**（`clear_checkpoint` 那句）：只用 `if stopped:`
    #    虽然当前也唯一，但这一带后来插过代码 ⇒ 带上邻行更耐改。语义与重锚前后的旧稿一字不差。
    ("N6 落终态之后一律发（含三档非终局）", "src/octoever/agent/runner.py", [
        ("            if stopped:\n                # 🔴 **终止 ⇒ 清掉循环层刚落的那份快照。**",
         "            if True:\n                # 🔴 **终止 ⇒ 清掉循环层刚落的那份快照。**"),
    ], "tests/test_agent_task_notice.py::test_b6_waiting_states_never_notify"),

    ("N7 stop 那一档不发（用户永远不知道任务失败了）", "src/octoever/agent/runner.py", [
        ("            if stopped:\n                # 🔴 **终止 ⇒ 清掉循环层刚落的那份快照。**",
         "            if False:\n                # 🔴 **终止 ⇒ 清掉循环层刚落的那份快照。**"),
    ], "tests/test_agent_task_notice.py::test_b6b_a_stopped_task_does_notify"),

    ("N8 先通知再落终态（读到的是终局之前那份行）", "src/octoever/agent/runner.py", [
        ("        await asyncio.to_thread(\n"
         "            job.store.finish, task_id, status=STATUS_COMPLETED, owner=INSTANCE_ID,\n"
         '            answer=out["answer"], unfinished=out["unfinished"], iters=out["iters"])\n'
         "        # 🆕 「任务已完成，可登录查看」—— 本批要的就是这一条。\n"
         "        await _notify_terminal(job, task_id, STATUS_COMPLETED)\n",
         "        await _notify_terminal(job, task_id, STATUS_COMPLETED)\n"
         "        await asyncio.to_thread(\n"
         "            job.store.finish, task_id, status=STATUS_COMPLETED, owner=INSTANCE_ID,\n"
         '            answer=out["answer"], unfinished=out["unfinished"], iters=out["iters"])\n'),
    ], "tests/test_agent_task_notice.py::test_b5b_the_row_is_reread_after_the_terminal_write"),

    ("N9 agent/ 里直接 import alerts", "src/octoever/agent/runner.py", [
        ("from .conversation_store import AgentConversationStore\n",
         "from .conversation_store import AgentConversationStore\n"
         "from ..alerts.senders import deliver_alert  # 变异：撞 AST 红线\n"),
    ], "tests/test_agent_task_notice.py::test_b8_no_agent_module_imports_alerts"),

    ("N10 让 GET 顺手写在场（纯读接口被轮询也写）", "src/octoever/api/routes_agent.py", [
        ('    row = _require_task(request, task_id)\n'
         "    decisions = _task_store(request).pending_decisions(task_id)",
         '    row = _require_task(request, task_id)\n'
         "    _task_store(request).touch_viewed(task_id)  # 变异：GET 写副作用\n"
         "    decisions = _task_store(request).pending_decisions(task_id)"),
    ], "tests/test_agent_task_notice.py::test_b7_get_never_writes_presence"),

    ("N11 /skip-wait 走 begin_resume（两个出口互相推诿）", "src/octoever/api/routes_agent.py", [
        ("        outcome = await runner.begin_awaited(\n"
         "            _resume_job(request, row), task_id, lambda _e: None,\n"
         "            outcome=outcome_payload, lock=distributed_lock)",
         "        outcome = await runner.begin_resume(\n"
         "            _resume_job(request, row), task_id, lambda _e: None,\n"
         "            lock=distributed_lock)"),
    ], "tests/test_agent_task_notice.py::test_b9_skip_wait_wakes_the_task_for_real"),

    ("N12 reason 写成 deadline（用户自己点的按钮被说成超时）", "src/octoever/api/routes_agent.py", [
        ('        "reason": "user_skip",', '        "reason": "deadline",'),
    ], "tests/test_agent_task_notice.py::test_b9b_the_skip_payload_is_unknown_user_skip"),

    ("N13 两档未知合成一句（丢掉「用户选择了不再等待」）", "src/octoever/agent/loop.py", [
        ('                + ("（用户选择了不再等待）" if reason == "user_skip" else "（已超过等待时限）")\n',
         '                + "（已超过等待时限）"\n'),
    ], "tests/test_agent_task_notice.py::test_b9c_the_skip_outcome_reads_as_unknown_not_done"),

    ("N14 心跳端点丢掉 {task_id}（落到别的路由上）", "src/octoever/api/routes_agent.py", [
        ('@router.post("/tasks/{task_id}/viewed", dependencies=_GATE)',
         '@router.post("/tasks/viewed", dependencies=_GATE)'),
    ], "tests/test_agent_task_notice.py::test_b10_the_two_new_routes_are_sub_resource_paths"),
]
