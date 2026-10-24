"""挂起唤醒（C 批）· **通知那一半**：该不该推 / 推给谁 / 推挂了会怎样。

与 `test_agent_await_event.py` 分开的理由写在那个文件的文件头：两半的失效方向
完全不同 —— 那一半错了是「任务永远挂着」或「模型拿到一个不存在的采集结果」，
这一半错了是「该推的不推（**静默失声**）/ 不该推的推了（**打扰**）」。

分四层：

1. **判定层**（`alerts/task_notice.py`）：两道闸 —— `_worth_telling`（值不值得说）
   + 在场窗口（在场不说、`NULL` 说、窗口过期说，判据的唯一输入是 `last_viewed_at`）。
2. **投递层**：收件人**只有发起人本人**（`owner_user_id`）、渠道、历史行落库。
3. **接线层**（`agent/runner._emit_terminal`）：**三档**发 —— `completed` /
   `failed`（终局）+ `waiting_human`（要用户点头）；`paused` / `waiting_event`
   一条都不发。通知抛异常**绝不反噬**终局落库。
4. **端点层**：`GET` **不写**在场（本仓明令 GET 纯只读）、`POST /viewed` 才写；
   `POST /skip-wait` 走同一条唤醒路径、注入正文如实说「状态未知」。

⚠️ **本文件覆盖站外推送那一半**（判在场、选渠道、正文措辞）；站内收件箱那一半在
`tests/test_agent_inbox_notice.py`。🔴 **2026-09-28 用户拍板之后两者同源**
（同一道 `_worth_telling` + 同一个 `_stale`）⇒ 一条「不出」的判据往往**两个文件各有一条**，
别以为重复：一边断言「假 `deliver_alert` 没被调到」，另一边断言「真库里没有那一行」。
本文件之所以也要打桩 `NotificationInbox`，是为了**隔离**（不让每条用例往真 meta 库里写行）。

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
from octoever.agent.conversation_store import AgentConversationStore
from octoever.agent.task_store import AgentTaskStore
from octoever.api import routes_agent
from octoever.agent.notifier import TaskNotice, ToolCallFact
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
    """信封工厂。⚠️ 这里的默认值与 `TaskNotice` 的默认值**逐字一致**（`awaited=False`）
    —— ⛔ 别为了少写几个字把 `awaited=True` 塞进 `base`。

    🔴 **凡是要断言「推出去了」的用例都必须显式给 `awaited=True`**（2026-09-28 起）：
    `completed` 且没等过任何后台作业的那一档**什么都不出**（见 `_worth_telling`）。
    用默认值写「推出去了」的用例会拿到一条**假绿** —— 它断言的那条路根本没被走到；
    更坏的是 `b1`（在场⇒不出）那种**反向**断言：那道闸在 `_stale` 之前返回，
    于是把 `_stale` 整个变异掉它也照样绿。**变异装置 N1 打的就是这条**。
    """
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
    """`run_agent` 那个 `out` 的**逐字同形**替身（缺键 ⇒ `.get()` 静默兜默认值 ⇒ 假绿）。

    ⚠️ 加键时**必须**同步加在这里：本文件好几条用例是拿它走 `_emit_terminal` 的，
    少了哪个键，那条路读到的就是默认值 —— 用例绿，而生产里那个键是有的
    （反过来的缺口也同理，见 `_append_trace` 的 docstring：同一纪律）。
    🆕 `awaited` / `tool_calls` = 2026-09-28 报障批加的两个事实（见 §9.12）。
    """
    base = {"answer": "分析完了", "unfinished": "", "iters": 2,
            "agent_trace": [], "tools_available": ["crawl_run"],
            "note": "", "rounds": [{"iter": 1, "text": "先看看"}],
            "awaited": False, "tool_calls": ()}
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
    # ⚠️ `awaited=True` **必须显式给**：这条用例断言的是**没推**，而新闸门
    # （`_is_done and not awaited`）也会让它没推 ⇒ 不给的话本条在 N1 变异下照样绿
    # （见 `_notice` 的 docstring）。给了之后，唯一能拦住推送的就只剩 `_stale`。
    await task_notice.deliver_task_notice(
        _notice(last_viewed_at=now() - timedelta(seconds=3), awaited=True))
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
    # `awaited=True` = 这一轮是**被某个后台作业的终局唤醒**的（推送存在的理由，见 `_notice`）。
    await task_notice.deliver_task_notice(_notice(last_viewed_at=None, awaited=True))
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
        _notice(last_viewed_at=now() - timedelta(seconds=90), awaited=True))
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
        _notice(username="bob", last_viewed_at=None, awaited=True))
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
    await task_notice.deliver_task_notice(_notice(last_viewed_at=None, awaited=True))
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
    await task_notice.deliver_task_notice(_notice(last_viewed_at=None, awaited=True))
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
    await task_notice.deliver_task_notice(_notice(last_viewed_at=None, awaited=True))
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


#: 「等了个没结果的等待」那一轮的 `unfinished` 原文（`loop._AWAIT_UNFINISHED` 逐字）。
AWAIT_TEXT = "等待的采集没有结果（你选择了不等）。以下是基于未知情况给出的回答。"


def test_b11b_a_completed_round_with_an_unfinished_note_is_never_called_done():
    """🔴 B11b：`completed` 上面**还要**盖一层 `unfinished` —— 三处同一条判据。

    起因是 2026-09-28 用户报障的原句：「你问「cs_3c92b6b5fc5d」的那条任务已完成」。
    `status='completed'` 的唯一含义是「**模型把话说完了**」—— 模型如实回答
    「我等的采集在时限内没有结束，状态未知」时**照样为真** ⇒ 只看 `status`
    就会在**同一封信里**写出「✅ 已完成」的抬头和「状态未知」的正文，
    而站外那一路发出去**收不回来**（用户已经看见了）。

    🔴 判据落在「『已完成』三个字**不出现**」上，而不是落在「出现了别的新词」上：
    那三个字就是那句错话本身，任何新措辞都不许把它带回来
    （⛔ 也**别**用同义词替换 —— 用户读到的、以及被截图引用的是这三个字）。

    ⚠️ 两个**反向**断言（`unfinished=""` 时三处照旧说「已完成」）是必须的：
    没有它们，「把 `✅` 那一支整个删掉」也能让上面全绿 —— 那会把**正常答完**的任务
    也说成「结果不完整」。正反两面合起来才叫这条判据。

    变异（每条各自红）：
    - `_message` 的 `done = status == "completed" and not notice.unfinished`
      退回 `status == "completed"`（用户的报障原样复现）；
    - `_inbox_text` 的 `if notice.unfinished:` 那一支删掉；
    - `_message` 里 `结果摘要` 那行的守卫从 `if done and …` 退回 `if …` ⇒ 红
      （半截答案被当成结论推出去）；
    - 反向：两处把 `completed` 一律渲染成「结果不完整」（`done` 恒 False）⇒ 反面断言红。
    """
    def _n(**kw) -> TaskNotice:
        base = {"task_id": "t1", "tenant_id": TENANT, "username": "alice",
                "status": STATUS_COMPLETED, "question": "抓五条再摘要",
                "answer": "我等的采集在时限内没有结束，状态未知。",
                "last_viewed_at": None, "ref": "", "unfinished": AWAIT_TEXT}
        base.update(kw)
        return TaskNotice(**base)

    bad = _n()
    push, (title, body) = task_notice._message(bad), task_notice._inbox_text(bad)

    assert "已完成" not in push, (
        f"站外推送把这个残缺轮次说成了「已完成」：{push!r} —— 用户报障的就是这句，"
        "而推送发出去收不回来")
    assert "结果不完整" in push and "未完成原因" in push, (
        f"推送既没说它不完整、也没给原因（原因就是那一列的原文）：{push!r}")
    # 🔴 这一条钉的是**刻意不印**：残缺轮次的 `answer` 是半截的（或干脆是
    # 「我不知道」），把它标成「结果摘要」等于换一句错话 —— 收信人会把那半截当结论读。
    # 用户点开 App 就能看见原文，推送里那一行说清楚"为什么没答完"更有用。
    assert "结果摘要" not in push, (
        f"把自己的残缺答案当「结果摘要」推了出去：{push!r}")

    assert "已完成" not in title, f"站内标题把这个残缺轮次说成了「已完成」：{title!r}"
    assert "结果不完整" in title and AWAIT_TEXT[:20] in body, (
        f"站内行要么没说清不完整、要么没给出原因：{title!r} / {body!r}")

    # ── 反向：没有 `unfinished` 的那一轮**照旧**是「已完成」──
    # ⚠️ `awaited=True` 是**另一条判据**的输入，这里显式给上，好让本条只谈
    # `unfinished` 这一维：没等过任何东西的那一轮标题是「本轮回答已生成」（`b13b` 管那条）。
    good = _n(unfinished="", answer="分析完了", awaited=True)
    ok_push, (ok_title, _) = task_notice._message(good), task_notice._inbox_text(good)
    assert "已完成" in ok_push and "已完成" in ok_title, (
        "正常答完的一轮被说成了「结果不完整」—— 修这一档不该把另一档弄坏"
        f"：{ok_push!r} / {ok_title!r}")
    assert "结果不完整" not in ok_push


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


# ═══════════════════════════════════════════════════════════
#  2b. 2026-09-28 报障批：触发收窄（A）+ 附工具轨迹（C）
#      「为啥我说爬一批数据，也能收到提醒，还没开始跑呢」
#      权威稿：`docs/archive/agent-await-event-design.md` §9.12
# ═══════════════════════════════════════════════════════════

async def test_b13_a_quick_round_that_waited_for_nothing_notifies_nothing(alerts):
    """🔴 B13（用户的 A 方案 ＋ 第二句拍板）：**当场答完、没等过任何东西 ⇒ 两个通道都不出**。

    报障现场（`data/logs/octoever.log` 17:26）：

        17:26:59  [agent] 完成 iters=3 tools=2 elapsed=5359ms unfinished=False
        17:27:08  企微：「✅ 智能调度任务已完成：爬一批新浪新闻」

    而采集**一次都没起**（三个写工具全带 `needs_approval=True`，真调过就会停在
    `waiting_human`、日志里不会有那行「完成」）—— 模型在正文里说它起了，推送替它背了书。

    🔴 判据为什么是 `awaited`：提醒存在的理由是「用户走开 ⇒ 结果好了叫他回来」，
    而**只有真的等过某件事**才会发生「他走开了」。当场答完的那一轮他就在屏幕前。

    ⚠️ **本用例的第二半是 2026-09-28 用户第二句报障的产物**：起初这一档只收窄**站外**
    （站内行照写），用户随即说「我就发送个你好，也提醒一下你觉得合适吗？站内提醒的前提是
    ……用户不在当前页面的时候」⇒ 站内行**一起**被这道闸吃掉。
    ⛔ 于是**那个「站内行还在」的断言被换成了它的反面**（不是删掉）：本条的站位是
    「这一档一件产出都不留」，与 `test_agent_inbox_notice.py::test_a_quick_round_writes_nothing_at_all`
    是两个通道各一条。

    变异：N19（第二道判据整个删掉）⇒ 两个断言一起红。
    """
    await task_notice.deliver_task_notice(
        _notice(last_viewed_at=None, awaited=False, tool_calls=(
            ToolCallFact("sources_list", True, False),
            ToolCallFact("crawl_quota", True, False))))
    await _flush()

    assert alerts.calls == [], (
        "没等过任何后台作业的一轮也推了 —— 用户收到的会是"
        "「✅ 任务已完成：爬一批新浪新闻」，而采集一次都没起")
    assert not task_notice._INFLIGHT, "闸门拦下的那些不该留下任何在途任务"
    # 🔴 站内行**也不该有**：两个通道同源（2026-09-28 用户拍板，见模块 docstring）。
    assert alerts.inbox.rows == [], (
        "触发收窄只管站外、站内还留着一行「✅ 本轮回答已生成」—— 而用户就坐在屏幕前，"
        "他刚亲眼看见那句回答（这正是用户第二句报障要去的噪声）")


async def test_b13b_a_round_woken_by_a_wait_is_pushed(alerts):
    """🔴 B13b（B13 的反面）：**被某个后台作业的终局唤醒**的那一轮 ⇒ 照推，
    标题也照旧是「任务已完成」。

    没有这一条，「把 `completed` 一律不推」也能让 B13 全绿 —— 那等于把
    「等了 3 分钟的采集跑完了」这条**最该推**的通知静默掉，本功能就废了。

    变异：把闸门写成 `if _is_done(notice): return`（丢掉 `not notice.awaited`）
    ⇒ `alerts.calls` 为空 ⇒ 红（N21b 打的就是它）。
    """
    await task_notice.deliver_task_notice(
        _notice(last_viewed_at=None, awaited=True))
    await _flush()

    assert len(alerts.calls) == 1, (
        "被等待事件的终局唤醒的那一轮**必须**推 —— 用户就是等它才走开的")
    assert "已完成" in alerts.calls[0]["message"]
    assert "任务已完成" in alerts.inbox.rows[0]["item"].title, (
        "站内那一条的档位串了：`awaited=True` 的一轮标题**照旧**是「任务已完成」"
        "（降级的只有没等过任何东西的那一档，见 `b13`）")


async def test_b13c_an_unfinished_round_is_pushed_even_without_an_await(alerts):
    """🔴 B13c：**残缺**的 `completed`（`unfinished` 非空）即使没等过东西 ⇒ **照推**。

    收窄触发的边界**必须**停在这三档之外。它们都是坏消息：
    · 残缺 ⇒ 「模型没答完」（正是本批上一半在修的「已完成」自相矛盾）；
    · 失败 ⇒ 见 B13d；
    · 待确认 ⇒ 时效性最强（用户不在场时不推 = 任务卡死而他永远不知道）。
    把它们一起吞掉 = 把**静默失声**换了回来，而那是本模块 docstring 里点名最坏的形态。

    变异：闸门写成 `if not notice.awaited: return`（丢掉 `_is_done` 守卫）⇒ 红。
    """
    await task_notice.deliver_task_notice(
        _notice(last_viewed_at=None, awaited=False, unfinished=AWAIT_TEXT))
    await _flush()

    assert len(alerts.calls) == 1, (
        "残缺的一轮被闸门吞了 —— 用户以为一切正常，而模型其实没答完")
    assert "结果不完整" in alerts.calls[0]["message"]


async def test_b13d_a_failed_round_is_pushed_even_without_an_await(alerts):
    """🔴 B13d：`failed` 即使没等过东西 ⇒ **照推**。

    ⚠️ 与 B13c 是**两条**不同的用例：闸门若写成 `if not notice.awaited: return`
    （漏掉 `_is_done`）两条会一起红，但闸门若写成
    `if status == "completed" and not notice.awaited: return`——等等，
    那种写法**恰好**是对的；这两种变异各自只能被其中一条抓到，
    ⇒ 两条都要留（同 `b2`/`b3` 那对「两个方向」的理由）。
    """
    await task_notice.deliver_task_notice(
        _notice(last_viewed_at=None, awaited=False, status=STATUS_FAILED))
    await _flush()

    assert len(alerts.calls) == 1, (
        "失败的一轮被闸门吞了 —— 「任务没跑完」正是最该告诉他的那一类")


def test_b14_the_push_names_the_tools_and_the_write_fact():
    """🔴 B14（用户的 C 方案）：站外正文里给出**平台自己观测到的**工具事实。

    它**不能**判出「谎报」（机器判不了意图），作用是**让用户自己一眼看出矛盾**：
    正文里那句「已经帮你起好了采集」旁边写着「未调用任何写操作」。

    ⚠️ 第二行（写操作结论）才是用户看得懂的那一行 —— 工具名他多半不认识。
    所以它**恒出现**，且三档措辞的第一句就点明结论。
    """
    def _m(**kw) -> str:
        return task_notice._message(_notice(last_viewed_at=None, awaited=True, **kw))

    # ① 一个写操作都没调（**报障现场的形状**：跑的全是只读工具）
    msg = _m(tool_calls=(ToolCallFact("sources_list", True, False),
                         ToolCallFact("crawl_quota", True, False)))
    assert "本次任务调用：sources_list（成功）、crawl_quota（成功）" in msg, msg
    assert "未调用任何写操作" in msg, (
        f"报了工具名却没报「有没有动手」—— 这一行才是揭穿谎报的那一行：{msg!r}")

    # ② 写操作成功
    msg = _m(tool_calls=(ToolCallFact("crawl_run", True, True),))
    assert "已执行写操作：crawl_run" in msg, msg
    assert "未调用任何写操作" not in msg

    # ③ 写操作**没成功** —— 与 ② 是**方向相反**的两句话，⛔ 不许合并成一档
    msg = _m(tool_calls=(ToolCallFact("crawl_run", False, True),))
    assert "写操作未成功：crawl_run" in msg, (
        f"写操作失败了却还说「已执行」—— 那比不写更坏（他会以为采集在跑）：{msg!r}")

    # ④ 一个工具都没调（纯问答）
    assert "本次任务没有调用任何工具" in _m()

    # ⑤ 截断**自报**
    many = tuple(ToolCallFact(f"t{i}", True, False) for i in range(8))
    msg = _m(tool_calls=many)
    assert "…（共 8 次）" in msg, f"截断了却没自报条数：{msg!r}"

    # ⑥ `failed` **也要**给（终止那一档尤其值钱：「我按了终止，采集到底起没起？」）
    msg = _m(status=STATUS_FAILED, tool_calls=(ToolCallFact("crawl_run", True, True),))
    assert "已执行写操作：crawl_run" in msg, (
        f"失败/终止那一档没给工具事实 —— 而「终止前那次写到底落没落」只能从这里看出来：{msg!r}")

    # ⑦ ⛔ `waiting_human` 那一档**一个字都不给**（设计稿 §7.5：不许提工具名与入参）
    msg = _m(status=STATUS_WAITING_HUMAN, tool_calls=(ToolCallFact("crawl_run", True, True),))
    assert "crawl_run" not in msg and "写操作" not in msg, (
        f"待确认那一档把工具名/入参一类的东西带出去了（§7.5 明禁）：{msg!r}")


def test_b14b_the_inbox_line_is_shorter_than_the_push():
    """🔴 B14b：**站内**那一份刻意比站外短，且结论排在被引用的摘要**之前**。

    载体是 `.notify-item-body`（`static/css/notify.css`）：只有
    `-webkit-line-clamp: 2`、**没有** `white-space: pre-line` ⇒
    ① `\\n` 会被折成**空格**（不会换行）② 只有两行可见。
    ⇒ 站内用**一句**话；且若把结论排在可能说谎的那句摘要**后面**，
    `-webkit-line-clamp` 会先把结论截掉 —— 这一行就白加了。

    ⚠️ 判据是**位置**（结论在摘要之前）+ **长度**（不出现 `\\n`），
    ⛔ 不是逐字比对措辞（措辞会改，结构不能改）。
    """
    _, body = task_notice._inbox_text(
        _notice(last_viewed_at=None, awaited=False,
                tool_calls=(ToolCallFact("crawl_run", True, True),)))
    assert "\n" not in body, (
        f"站内正文里有换行 —— 它在铃铛里会被折成空格、并被两行夹子截断：{body!r}")
    assert body.index("写操作") < body.index("分析完了"), (
        f"结论行排在了摘要后面 —— 两行夹子会先把它截掉：{body!r}")
    assert "已执行写操作：crawl_run。" in body, body
    # ⛔ 待确认那一档同样不给（与站外同口径）
    _, wbody = task_notice._inbox_text(
        _notice(status=STATUS_WAITING_HUMAN,
                tool_calls=(ToolCallFact("crawl_run", True, True),)))
    assert "crawl_run" not in wbody, wbody


async def test_b15_the_awaited_and_tool_facts_reach_the_envelope():
    """🔴 B15：两个新事实要**从 `out` 走到信封里** —— 走真 store / 真 `_emit_terminal`。

    与 `b5c` 同一个理由：这条守的是**两处名字对齐**
    （`loop._tool_call_facts` 的裸元组位置 ↔ `runner._tool_facts` 的 `ToolCallFact(...)`），
    而位置**调换了也不报错**（`bool(t[1])` 与 `bool(t[2])` 都是 bool）⇒
    静态检查一个字都不会说，用户那边只是**那一行反过来**。
    ⇒ 必须端到端走一遍，⛔ 不用假替身（假替身的字典是手搓的，永远对得上）。

    变异：`runner` 里把 `awaited=bool(...)` 删掉（N25）⇒ `awaited` 那个断言红；
    把 `_tool_facts` 的三元组位置换一下 ⇒ `is_write` 那个断言红。
    """
    seen: list[TaskNotice] = []

    async def _record(notice):
        seen.append(notice)

    notifier.set_notifier(_record)

    store = AgentTaskStore(TENANT, "alice")
    # ⚠️ `owner` 必须是 `runner.INSTANCE_ID`（理由逐字同 `b5c`：CAS 输了只记 warning）
    cid = AgentConversationStore(TENANT, "alice").create()
    tid = store.create(cid, "爬一批新浪新闻", owner=runner.INSTANCE_ID)

    await _emit(store, signal=_done_signal(), task_id=tid,
                out=_out_payload(awaited=True, tool_calls=(
                    ("sources_list", True, False), ("crawl_run", False, True))))

    assert len(seen) == 1, "终局没有递出信封"
    assert seen[0].awaited is True, (
        "`awaited` 没走到信封 ⇒ 投递侧恒判「没等过」⇒ 等过的那一轮也收不到推送")
    assert [(c.name, c.ok, c.is_write) for c in seen[0].tool_calls] == [
        ("sources_list", True, False), ("crawl_run", False, True)], (
        f"工具事实在传的过程中串了/丢了：{seen[0].tool_calls!r} —— "
        "三元组位置调换**不会报错**，只会让正文那两行反过来")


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


async def test_b5c_the_unfinished_mark_reaches_the_envelope():
    """🔴 B5c：残缺标记要**从库里**走到信封里 —— 走真 store，⛔ 不用假替身。

    这条守的是**两处名字对齐**：`task_store.notice_row` 回的键
    与 `runner._notify_terminal` 里 `row.get(…)` 取的键。
    两边错一个字的表现**不是报错**，而是 `.get()` 静默给 `None` ⇒ 兜成 `""`
    ⇒ 残缺那一档又被说成「✅ 已完成」——**用户报障的原样复现**。
    ⇒ 所以必须走真 store：假 store 的 `notice_row` 是手搓的字典，它永远对得上，
    而"永远对得上"正是这条用例要排除的那种绿。

    ⚠️ `owner` 必须是 `runner.INSTANCE_ID`：`finish` 的 CAS 是
    `owner_instance == owner`，对不上时它**只记 warning 并返回 False**（不抛）
    ⇒ 列不会被写、信封拿到空串，而现场看起来像"投影漏了字段"（会查错方向）。

    变异：把 `runner` 里 `unfinished=str(row.get("unfinished") or "")` 那一行删掉，
    或把 `notice_row` 返回里的 `"unfinished": r.unfinished or ""` 删掉 ⇒ 红。
    """
    seen: list[TaskNotice] = []

    async def _record(notice):
        seen.append(notice)

    notifier.set_notifier(_record)

    store = AgentTaskStore(TENANT, "alice")
    cid = AgentConversationStore(TENANT, "alice").create()
    tid = store.create(cid, "抓五条再摘要", owner=runner.INSTANCE_ID)

    await _emit(store, signal=_done_signal(), task_id=tid,
                out=_out_payload(answer="我不知道", unfinished=AWAIT_TEXT))

    assert store.notice_row(tid)["unfinished"] == AWAIT_TEXT, (
        "`notice_row` 的窄投影没带上 `unfinished`（或 `finish` 那一列没写进去）—— "
        "投递侧于是只能看 `status`")
    assert len(seen) == 1, "终局没有递出信封"
    assert seen[0].unfinished == AWAIT_TEXT, (
        "信封里没有这一轮的残缺标记 ⇒ 三处渲染都会把它说成「已完成」；"
        "而这一列的**唯一**作用就是让它们能不说错")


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
#  4. 端点层：在场心跳（GET 只读）+「跳过等待，继续」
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
    """🔴 B9：「跳过等待，继续」⇒ 任务**真的**离开 `waiting_event`。

    这条走的是**全真的那一段**（路由 → 真 `begin_awaited` → 真 `claim_awaited`），
    只把「起执行体」换成了桩（`_no_real_execution`）。理由：用户按下去最关心的是
    「它动没动」，而「路由把什么交给了谁」是 B9b 的事 —— 把两件事塞进一条用例，
    失败时读不出是哪一段坏了。

    变异：路由里把 `begin_awaited` 换成 `begin_resume`（= 走 `claim_resume`）
    ⇒ CAS 谓词取不到 `waiting_event` ⇒ 409、状态一字不改 ⇒ 红。
    线上形态：用户点了「跳过等待，继续」，界面提示「任务当前状态不允许继续」，
    而任务还停在「等待采集完成」——**两个出口互相推诿**。

    ⚠️ 与 `test_agent_await_event.py::test_a9b` 的分工：那条的调用方是**收敛器**
    （扫到采集终局），这条的调用方是**用户点的按钮**。两条走同一个入口，
    但入口前面那一段完全不同（一个要探 `crawl_runs`，一个只读行里的 `await_*`）。
    """
    _open_the_gate(monkeypatch)
    st, tid = _waiting_task(user="await_user", ref="88")
    monkeypatch.setattr(routes_agent, "distributed_lock", _Lock().factory)

    r = _api().post(f"/api/v1/agent/tasks/{tid}/skip-wait")

    assert r.status_code == 202, f"「跳过等待，继续」回的是 {r.status_code}：{r.text}"
    row = st.get(tid)
    assert row["status"] == STATUS_RUNNING, (
        f"任务还停在 {row['status']!r} —— 用户点了「跳过等待，继续」但它没动")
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
        "「跳过等待，继续」注入的正文没有说状态未知 —— 模型会当成采集已完成")
    assert "用户选择了不再等待" in sys0, (
        f"正文说的是「{sys0[-200:]!r}」—— 用户明明是自己点的按钮，"
        "却被说成等到超时（两档的沟通过程不一样）")
    assert "已经跑完" not in sys0, "不许把「不知道」说成「已完成」"
    assert t.n == {"crawl_run": 1}, (
        f"端点被调了 {t.n} 次 —— 「跳过等待，继续」把那条不可撤销的采集又发了一遍")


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
    # ⚠️ red 里两条都要红（2026-09-28 两个通道同源之后）：一个是站外「没推」，
    #    另一个是站内「库里没有那一行」—— 判据落在两个不同的载体上
    #    （假 `deliver_alert` / 真 `NotificationInbox`），各会独立出错。
    ("N1 忽略在场判定（一律说）", "src/octoever/alerts/task_notice.py", [
        ("    if not _stale(notice.last_viewed_at):",
         "    if False:"),
    ], ["tests/test_agent_task_notice.py::test_b1_a_present_user_is_not_pushed",
        "tests/test_agent_inbox_notice.py::test_a_present_user_gets_neither_a_row_nor_a_push"]),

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

    # ⚠️ 2026-09-28 第二批在这处调用点上加了两个实参（`awaited` / `tool_calls`）
    #    ⇒ 旧锚点里那句 `_notify_terminal(job, task_id, STATUS_COMPLETED)` 不再逐字存在。
    #    **重锚**：把**整条三行调用**搬进变异串，顺序对调才真的是「先通知再落终态」。
    #    ⛔ 别只搬第一行 —— 那样后半截实参留在原地，整份文件是**语法错误**，
    #    表现是「红了」，但那红是收集失败、与这条判据**无关**（本仓第 21 条陷阱的变体）。
    ("N8 先通知再落终态（读到的是终局之前那份行）", "src/octoever/agent/runner.py", [
        ("        await asyncio.to_thread(\n"
         "            job.store.finish, task_id, status=STATUS_COMPLETED, owner=INSTANCE_ID,\n"
         '            answer=out["answer"], unfinished=out["unfinished"], iters=out["iters"])\n'
         "        # 🆕 「任务已完成，可登录查看」—— 本批要的就是这一条。\n"
         "        # 🔴 两个事实都**必须**带（2026-09-28 用户报障）：\n"
         "        # `awaited` 决定这一档还推不推 —— 没等过任何东西的当场答完**只出站内行**\n"
         "        # （判据在 `alerts/task_notice.py`，这里只递事实）；`tool_calls` 让推送能\n"
         "        # 说出「本次任务调用：… / 未调用任何写操作」，也就是**不替模型的话背书**。\n"
         "        await _notify_terminal(job, task_id, STATUS_COMPLETED,\n"
         '                               awaited=bool(out.get("awaited")),\n'
         "                               tool_calls=_tool_facts(out))\n",
         "        await _notify_terminal(job, task_id, STATUS_COMPLETED,\n"
         '                               awaited=bool(out.get("awaited")),\n'
         "                               tool_calls=_tool_facts(out))\n"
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

    # ── 🆕 2026-09-28（用户报障「已完成」）：`unfinished` 这一列的**三个**环节 ─────
    # 一条链路三处会断，各自一条变异：**落库**（M22 在 await 那个文件里）/ **投影** /
    # **投递**（渲染）。⛔ 别只留渲染那两条 —— 渲染改对了、投影漏了字段，
    # 表现与没修一模一样（`.get()` 静默兜成空串），而用例会全绿。
    ("N15 窄投影漏掉 unfinished（信封里永远空串）", "src/octoever/agent/task_store.py", [
        ('                    "unfinished": r.unfinished or ""}',
         '                    }'),
    ], "tests/test_agent_task_notice.py::test_b5c_the_unfinished_mark_reaches_the_envelope"),

    ("N16 投递侧不把 unfinished 递给信封（只递 status）", "src/octoever/agent/runner.py", [
        ('        unfinished=str(row.get("unfinished") or ""),\n', ''),
    ], "tests/test_agent_task_notice.py::test_b5c_the_unfinished_mark_reaches_the_envelope"),

    # 🔴 2026-09-28 第二批把这条判据**抽成了 `_is_done`**（三处渲染面共用一份），
    #    锚点因此从 `_message` 里那行 `done = …` 挪到了判据函数自己身上 ——
    #    ⚠️ 抽函数时**没**跟着改锚点的后果是「装置报『找不到』」，而那条信息读起来
    #    像是变异本身有问题。同族先例：N6/N7 的重锚注释。
    ("N17 判据退回只看 status（用户报障的原样复现，三处渲染面同时中招）",
     "src/octoever/alerts/task_notice.py", [
        ('    return notice.status == "completed" and not notice.unfinished',
         '    return notice.status == "completed"'),
    ], "tests/test_agent_task_notice.py::test_b11b_a_completed_round_with_an_unfinished_note_is_never_called_done"),

    ("N17b 站外：把残缺的半截答案当「结果摘要」推出去", "src/octoever/alerts/task_notice.py", [
        ('    if done and (notice.answer or "").strip():',
         '    if (notice.answer or "").strip():'),
    ], "tests/test_agent_task_notice.py::test_b11b_a_completed_round_with_an_unfinished_note_is_never_called_done"),

    # ⚠️ 这两个跨行字符串**各自加了括号**：不加会被 ISC004 记一条新错，
    #    而 CI 的 lint 闸是**增量对比**（见 `scripts/lint-diff.sh`）⇒ 本文件原有的
    #    那十条 ISC004 是历史债、可以不动，新加的这两条不行。
    ("N18 站内：起手第一句就把 incomplete 那一支整个跳过", "src/octoever/alerts/task_notice.py", [
        ("        if not _is_done(notice):\n",
         "        if False:\n"),
    ], "tests/test_agent_task_notice.py::test_b11b_a_completed_round_with_an_unfinished_note_is_never_called_done"),

    # ── 🆕 2026-09-28 报障批（推了一批数据却收到「已完成」）：触发收窄（A）──────────
    # ⚠️ 第二条判据今天住在 `_worth_telling` 里，但**锚点一字未变**（搬函数时把那一行
    #    原样搬了过去）⇒ 三条闸门变异（N19/N21/N21b）都不必重锚。
    ("N19 收窄触发整个删掉（退回「一律说」）", "src/octoever/alerts/task_notice.py", [
        ("    if _is_done(notice) and not notice.awaited:\n",
         "    if False:\n"),
    ], "tests/test_agent_task_notice.py::test_b13_a_quick_round_that_waited_for_nothing_notifies_nothing"),

    # 🔴 这条表达的是**模块 docstring 里那条新硬不变式**被违反：站内行跑到了在场判定**之前**。
    #    ⚠️ 它是 2026-09-28 拍板翻转**之后**的版本：此前那条同编号的变异表达的是
    #    「站内行被闸门吃掉」（那时站内行是「永远写」的）—— 那个方向今天已经**不是缺陷**，
    #    所以这条改成了相反的方向：**在场的用户也会收到铃铛行**。
    ("N20 站内行挪到在场判定之前（在场的用户也收到铃铛行）",
     "src/octoever/alerts/task_notice.py", [
        ("    if not _stale(notice.last_viewed_at):\n        # 🆕 用户还在看",
         ("    await _write_inbox(notice)\n"
          "    if not _stale(notice.last_viewed_at):\n        # 🆕 用户还在看")),
    ], "tests/test_agent_inbox_notice.py::test_a_present_user_gets_neither_a_row_nor_a_push"),

    # 🔴 反方向：**不在场时干脆不写站内行** —— 那是本模块最坏的失效形态（静默失声）：
    #    用户走开了、结果出来了，回来什么也没有（站内行是唯一不依赖他配过渠道的通道）。
    ("N20b 不在场时干脆不写站内行（铃铛静默失声）",
     "src/octoever/alerts/task_notice.py", [
        ("    await _write_inbox(notice)\n", "    pass\n"),
    ], "tests/test_agent_inbox_notice.py::test_a_failed_task_writes_an_inbox_row_too"),

    ("N21 闸门扩到全部档（残缺/失败也不再说）", "src/octoever/alerts/task_notice.py", [
        ("    if _is_done(notice) and not notice.awaited:\n",
         "    if not notice.awaited:\n"),
    ], "tests/test_agent_task_notice.py::test_b13c_an_unfinished_round_is_pushed_even_without_an_await"),

    ("N21b 闸门丢掉 awaited（等过的那一轮也不说了）", "src/octoever/alerts/task_notice.py", [
        ("    if _is_done(notice) and not notice.awaited:\n",
         "    if _is_done(notice):\n"),
    ], "tests/test_agent_task_notice.py::test_b13b_a_round_woken_by_a_wait_is_pushed"),

    ("N22 `runner` 不把 awaited 递进信封（恒判「没等过」）", "src/octoever/agent/runner.py", [
        ('                               awaited=bool(out.get("awaited")),\n', ""),
    ], "tests/test_agent_task_notice.py::test_b15_the_awaited_and_tool_facts_reach_the_envelope"),

    # ── 🆕 同批：附工具轨迹（C）──────────────────────────────────────────────────
    ("N23 站外正文不带工具轨迹（退回报障前的形状）", "src/octoever/alerts/task_notice.py", [
        ('    if status in ("completed", "failed"):\n        lines.extend(_tool_lines(notice))\n',
         '    if False:\n        lines.extend(_tool_lines(notice))\n'),
    ], "tests/test_agent_task_notice.py::test_b14_the_push_names_the_tools_and_the_write_fact"),

    # 🔴 这条是**方向写反**：写操作明明没成功，却说「已执行」——
    #    比不写更坏（用户会以为采集正在跑）。b14 的第 ③ 段钉的就是它。
    ("N24 写操作成败判反（失败说成「已执行」）", "src/octoever/alerts/task_notice.py", [
        ('    return ("failed" if any(not c.ok for c in writes) else "ok",',
         '    return ("ok" if any(not c.ok for c in writes) else "failed",'),
    ], "tests/test_agent_task_notice.py::test_b14_the_push_names_the_tools_and_the_write_fact"),

    # 🔴 三元组位置调换：`ok` 与 `is_write` 都是 bool ⇒ **静态检查一个字都不会说**，
    #    只有端到端那条能抓到（这也是 b15 存在的全部理由）。
    ("N25 三元组位置调换（ok / is_write 互换）", "src/octoever/agent/runner.py", [
        ("ToolCallFact(str(t[0]), bool(t[1]), bool(t[2]))",
         "ToolCallFact(str(t[0]), bool(t[2]), bool(t[1]))"),
    ], "tests/test_agent_task_notice.py::test_b15_the_awaited_and_tool_facts_reach_the_envelope"),

    # ⚠️ red 只剩**渲染层**那一条（2026-09-28 拍板翻转后）：`b13` 与「快答轮」那两条
    #    今天**再也写不出那一行**了（`_worth_telling` 在最前面就拦下），所以它们红不了 ——
    #    留着它们当 red 会让装置报「红了，但红的不是这条」。
    #    ⛔ 这一支**不是**死代码：它是渲染层的守卫（万一闸门被放宽、或多一个调用点），
    #    判据只能是**直接调** `_inbox_text` 的那条（走 `deliver_task_notice` 到不了）。
    ("N26 站内标题退回「任务已完成」（继续替模型的话背书）",
     "src/octoever/alerts/task_notice.py", [
        ('                 else f"✅ 本轮回答已生成：{q}")',
         '                 else f"✅ 任务已完成：{q}")'),
    ], "tests/test_agent_inbox_notice.py::test_the_bell_copy_stays_honest_if_it_is_ever_written"),

    # 🔴 站内把结论排到摘要**后面**：`-webkit-line-clamp: 2` 会先把结论截掉 ——
    #    这一行就白加了（而且看不出来：正文照样有内容）。
    ("N27 站内把结论排在摘要之后（会被两行夹子截掉）",
     "src/octoever/alerts/task_notice.py", [
        ('        return (title, f"{fact} {summary}")',
         '        return (title, f"{summary} {fact}")'),
    ], ["tests/test_agent_task_notice.py::test_b14b_the_inbox_line_is_shorter_than_the_push",
        "tests/test_agent_inbox_notice.py::test_the_bell_copy_stays_honest_if_it_is_ever_written"]),

    # ⚠️ 这条表达的是「下一个人图省事把 `_tool_lines`（`\n` 版）搬到站内」——
    #    `.notify-item-body` **没有** `white-space: pre-line` ⇒ `\n` 折成空格。
    ("N28 站内改用站外那份（带换行）的措辞",
     "src/octoever/alerts/task_notice.py", [
        ('        return (title, f"{fact} {summary}")',
         '        return (title, "\\n".join(_tool_lines(notice)))'),
    ], ["tests/test_agent_task_notice.py::test_b14b_the_inbox_line_is_shorter_than_the_push",
        "tests/test_agent_inbox_notice.py::test_the_bell_copy_stays_honest_if_it_is_ever_written"]),

    ("N29 失败/终止那一档不给工具轨迹", "src/octoever/alerts/task_notice.py", [
        ('    if status in ("completed", "failed"):\n',
         '    if status == "completed":\n'),
    ], "tests/test_agent_task_notice.py::test_b14_the_push_names_the_tools_and_the_write_fact"),

    # ── 🆕 同批第二句拍板（两个通道同源）：`_worth_telling` 的两道判据各一条 ─────────
    # 🔴 这一道管的是**站内行**：非 `_PUSH_STATUSES` 的档（`paused` / `waiting_event`）
    #    在 `_inbox_text` 里会落进 `failed` 那一支 ⇒ 凭空写一行「❌ 任务失败：…」，
    #    而那条任务其实还停在那里等他按按钮。
    # ⚠️ 这条判据今天住在 `_worth_telling` 的**收尾那行**（`return notice.status in …`，
    #    见那个函数的 docstring 末尾：顺序是为了绕开 SIM103）⇒ 把它改成 `return True`
    #    就等价于「档判据整个删掉」。
    ("N30 档判据删掉（非终局档也写一行「任务失败」）",
     "src/octoever/alerts/task_notice.py", [
        ("    return notice.status in _PUSH_STATUSES\n",
         "    return True\n"),
    ], "tests/test_agent_inbox_notice.py::test_a_non_terminal_status_gets_nothing_at_all"),

    # 🔴 站内那一半的 `try/except` 保的**不是主线**（实测：这条变异下
    #    `test_a_broken_inbox_does_not_break_the_terminal` 照样绿 —— 主线另有
    #    `notifier.notify_terminal` 那道网）⇒ 它保的是**同一条路上的另一半**：
    #    异常穿出去的话 `_message` / `_send` 都在它后面，站外那条**也一起没了**。
    #    收窄成 `ZeroDivisionError` 等价于「让它穿出去」（那个异常不可能发生）。
    #    ⚠️ 收尾那句 warning 必须一起搬（这条锚点靠它才是唯一）。
    ("N31 `_write_inbox` 的 try/except 收窄（站内炸了把站外那半也带走）",
     "src/octoever/alerts/task_notice.py", [
        # ⚠️ 两条各加一层括号：跨行字符串不加会被 ISC004 记新错，
        #    而 CI 的 lint 闸是**增量对比**（`scripts/lint-diff.sh`），本文件原有的
        #    那些 ISC004 是历史债、可以不动，新加的这两条不行。
        (('    except Exception as e:  # noqa: BLE001 —— 支线绝不带崩主线（见模块 docstring）\n'
          '        logger.warning(f"[通知] 写站内收件箱失败（任务 {notice.task_id}）：{e}")\n'),
         ('    except ZeroDivisionError as e:\n'
          '        logger.warning(f"[通知] 写站内收件箱失败（任务 {notice.task_id}）：{e}")\n')),
    ], "tests/test_agent_inbox_notice.py::test_a_broken_inbox_does_not_swallow_the_push"),
]
