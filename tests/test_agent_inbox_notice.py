"""站内通知（收件箱那一条腿）· **触发层**：谁在什么时候写站内行、写的是什么。

与 `test_agent_task_notice.py` 分开的理由和那个文件的文件头同源，但方向相反：

| 文件 | 覆盖的产出 | 最坏的失效形态 |
|---|---|---|
| `test_agent_task_notice.py` | **站外推送**（判在场、选渠道） | 该推不推（静默失声）/ 不该推的推（打扰） |
| **本文件** | **站内收件箱**（落库的那一行） | 与站外**同源** ⇒ 该写不写（他走开了，回来什么也没有） |

🔴 **2026-09-28 用户拍板：两个通道同源**（原话「站内提醒的前提是**有任务在跑**，
然后用户**不在当前页面**的时候，其实说实话和站外提醒的逻辑应该是一样的啊」）
⇒ 站内行**不再「永远写」**：它与站外推送共用**同一个**「值得说吗」谓词
（`task_notice._worth_telling`）+ **同一个**在场判定（`_stale`）。
⚠️ 于是本文件此前那条中心不变式（「站内行永远写、绝不判在场」，
由 `test_completed_writes_an_inbox_row_even_when_present` 钉着）**已被推翻**，
判据**翻成了它的反面**：`test_a_present_user_gets_neither_a_row_nor_a_push`
与 `test_the_two_channels_share_one_presence_call`（后者守「判在场只有一处调用」）。
⚠️ 用户显式接受了新代价：他在屏幕前把任务跑完 ⇒ 事后想翻「刚才那条跑完了没有」
**翻不到**（记录也没留）。见 `_worth_telling` 的 docstring 与设计稿 §9.12 ④。

🔴 本仓铁律：**没红的用例是空用例** —— 每条 docstring 里写明变异。

⚠️ 站内那一半走的是**真的 `NotificationInbox`**（真 meta SQLite）：本文件要断言的
正是「库里到底有没有那一行」，打桩掉它就只剩断言我自己写的假件（本仓第 17 条陷阱）。
站外那一半照旧打桩（不能让用例去连 SMTP）。
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

import octoever.agent.control as control
import octoever.agent.loop as loop
from octoever.agent import notifier
from octoever.agent.task_store import (
    STATUS_COMPLETED,
    STATUS_PAUSED,
    STATUS_WAITING_EVENT,
    STATUS_WAITING_HUMAN,
    now,
)
from octoever.agent.notifier import ToolCallFact
from octoever.alerts import task_notice
from octoever.alerts.inbox import InboxItem, NotificationInbox

# ⚠️ **借用**脚手架（不是复制）：本文件的起点是「任务真的走到了闸门/终局」，
# 而造出那个前提的最短路径就是那一套。两套各写一份必然漂开，
# 而漂开的表现是「这条用例测的是一个不存在的形状」。
from tests.test_agent_task_notice import (  # noqa: F401
    TENANT,
    _DeliverProbe,
    _emit,
    _flush,
    _hit,
    _notice,
    _out_payload,
    _TerminalStore,
)


# ═══════════════════════════════════════════════════════════
#  夹具
# ═══════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def _real_notice_wiring():
    """把**真的** `deliver_task_notice` 挂上去（那是 `main.py` 会挂的那一个）。

    ⚠️ 与 `test_agent_task_notice.py` 里那个同名夹具的差别：那个挂的是**假记录器**
    （它测的是「推没推」）；本文件必须挂真的，否则站内那一半根本不执行。

    ⚠️ 收尾一定 `set_notifier(None)`：本仓记过账 —— 残留的 notifier 会让
    **别处**「零调用」的断言取决于用例执行顺序，那种绿是假的。
    """
    notifier.set_notifier(task_notice.deliver_task_notice)
    yield
    notifier.set_notifier(None)


@pytest.fixture
def wiring(monkeypatch):
    """打桩**站外那一半**（`deliver_alert` / `get_alert_store`）；站内那一半走真的。"""
    probe = _DeliverProbe()
    monkeypatch.setattr(task_notice, "deliver_alert", probe)
    monkeypatch.setattr(task_notice, "get_alert_store", lambda _t: probe.store)
    return probe


def _rows(owner: str = "alice") -> list[dict]:
    return NotificationInbox(TENANT, owner).list(page_size=200)["items"]


class _DecisionStore:
    """`_stop_for_approval` 只碰这一个方法（`add_decision`）。"""

    def __init__(self, ids: list[str]):
        self._ids = list(ids)
        self.seen: list[dict] = []

    def add_decision(self, task_id: str, **kw) -> dict:
        self.seen.append({"task_id": task_id, **kw})
        return {"id": self._ids.pop(0)}


async def _through_the_gate(decision_id: str, task_id: str = "t_apr"):
    """跑**真的** `loop._stop_for_approval`，返回它留下的那个信号对象。

    走真函数而不是自己造信号，是这条链上唯一能把
    `loop.py:…→ control.raise_for_approval(decision_id) → mark_hit(ref=…) → signal.ref`
    四段一起验掉的做法（自己造信号等于把中间三段留在被测范围外）。
    """
    sig = control.new_signal()
    token = control.bind(sig)
    try:
        with pytest.raises(control._Paused):
            await loop._stop_for_approval(
                _DecisionStore([decision_id]), task_id,
                {"name": "crawl_run", "args": {"source_id": "src_1"}}, {})
    finally:
        control.unbind(token)
    return sig


def _terminal_row(status: str, **kw) -> dict:
    base = {"status": status, "tenant_id": TENANT, "username": "alice",
            "question": "问", "answer": "半截", "last_viewed_at": None}
    base.update(kw)
    return base


# ═══════════════════════════════════════════════════════════
#  1. 🔴 中心决定（2026-09-28 拍板翻转）：**两个通道同源**
# ═══════════════════════════════════════════════════════════

async def test_a_present_user_gets_neither_a_row_nor_a_push(wiring):
    """🔴🔴 **本批最重要的一条（拍板翻转）**：用户**正看着屏幕** ⇒ 站内行与站外推送**都不出**。

    ⚠️ **本条的前身断言的正好是相反的事实**（「在场 ⇒ 站内行照样写」，那时站内行是
    「永远写」的）。翻转不是删一条断言，而是**换成一个新事实**：用户原话
    「站内提醒的前提是**有任务在跑**，然后用户**不在当前页面**的时候，其实说实话
    和站外提醒的逻辑应该是一样的啊」⇒ 两条通道同源。
    ⛔ 因此它今天**不是**「该写不写」那类缺口 —— 他刚亲眼看着结果出来，
    那一行才是噪声。用户显式接受了代价（事后翻不到那条记录）。

    ⚠️ `awaited=True` **必须显式给**：不给的话 `_worth_telling` 会**先**把它拦下，
    本条就再也红不了（把 `_stale` 整个变异掉它照样绿）。理由与
    `test_agent_task_notice.py::_notice` 的 docstring 逐字同源。

    变异（两条各自红）：
    - 把 `await _write_inbox(notice)` 挪到 `if not _stale(...)` **之前**
      （= 站内行又变回「永远写」）⇒ 行数断言红（N20）；
    - 把那次 `_stale` 判定整个删掉 ⇒ 行数与推送**两个**断言一起红（N1）。
    """
    await task_notice.deliver_task_notice(
        _notice(last_viewed_at=now(), awaited=True))  # ← 在场
    await _flush()

    assert _rows() == [], (
        "他在屏幕前看着任务跑完，顶栏却留了一行 —— 站内与站外同源（2026-09-28 拍板）")
    assert wiring.calls == [], "在场 ⇒ 站外**不该**推（这一半的行为一字不变）"


async def test_a_failed_task_writes_an_inbox_row_too(wiring):
    """`failed`（用户按终止）也写站内行（与 `completed` 同一条腿）。

    ⚠️ 它同时钉住另一件事：`kind` 落的是**原样的** `task_store` 状态串
    （`failed`），不是前端另造一套近义词。

    变异：`_write_inbox` 里把 `kind=notice.status` 写成固定 `"completed"`
    ⇒ 本条红（而「失败」这件事在收件箱里永远显示成成功）。
    """
    await task_notice.deliver_task_notice(
        _notice(status="failed", answer="", last_viewed_at=None))
    await _flush()

    assert [r["kind"] for r in _rows()] == ["failed"]


async def test_a_quick_round_writes_nothing_at_all(wiring):
    """🔴 2026-09-28 用户**第二句**拍板：当场答完的一轮，**铃铛里也不留行**。

    用户原话：「其实一般的消息没有必要站点提醒吧，我就发送个你好，也提醒一下你觉得合适吗？
    站内提醒的前提是……用户**不在当前页面**的时候」。
    ⇒ 站内从「**永远写**」改成「与站外**同源**」（两道闸：值得说吗 + 在不在场）。

    ⚠️ 本条与 `test_the_bell_copy_stays_honest_if_it_is_ever_written` 是**一对**：
    这一条钉「今天这一档什么都不出」（走**真** `NotificationInbox`，判据是库里有没有行）；
    那一条钉「万一哪天它被写出来，标题仍不许替模型背书」（直接调渲染函数）。
    ⛔ 别把两条合并 —— 合并之后必有一半变成**没人验的假设**。

    变异：`_worth_telling` 的第二道判据（`_is_done and not awaited`）删掉 ⇒ 库里多一行
    ⇒ 本条红（N19 打的就是它）。
    """
    await task_notice.deliver_task_notice(
        _notice(last_viewed_at=None, awaited=False,
                answer="已经帮你起好了采集，稍后回来看结果。",
                tool_calls=(ToolCallFact("sources_list", True, False),
                            ToolCallFact("crawl_quota", True, False))))
    await _flush()

    assert _rows() == [], (
        "一句「你好」-式当场答完的轮次也在顶栏留了一行 —— "
        "站内是提醒不是日志，判据与站外同源（2026-09-28 用户拍板）")
    assert wiring.calls == [], "同理：这一档站外也不该推"


def test_the_bell_copy_stays_honest_if_it_is_ever_written():
    """🔴 **渲染层的守卫**：`awaited=False` 的那一档标题只说平台**确知**的事。

    现场（2026-09-28 报障）：模型跑了一轮只读工具、在正文里说「已经帮你起好了采集」，
    采集**一次都没起**。⇒ 标题不许写「✅ 任务已完成」，正文第一句必须给出
    **平台自己观测到的**写操作事实。

    ⚠️ **这一支今天从 `deliver_task_notice` 走不到了**（`_worth_telling` 已经在更前面
    把整档拦下，见上一条）⇒ 只能**直接调** `_inbox_text`。
    ⛔ 别把它删成「不可达所以没意义」：它守的是**渲染**这件事本身 —— 万一哪天闸门被
    放宽、或有人给 `_write_inbox` 添了第二个调用点，标题也**不许**替模型的话背书。

    载体是 `.notify-item-body`（`static/css/notify.css`）：只有
    `-webkit-line-clamp: 2`、**没有** `white-space: pre-line` ⇒
    ① `\\n` 会被折成**空格**（不会换行）② 只有**两行**可见
    ⇒ 结论必须排在可能说谎的那句摘要**之前**，且措辞只能是**一句**话。

    变异：N26（标题退回「任务已完成」）· N27（结论与摘要换位 ⇒ 被两行夹子截掉）·
    N28（改用站外那份带 `\\n` 的措辞 ⇒ 折成一行）。
    """
    title, body = task_notice._inbox_text(
        _notice(last_viewed_at=None, awaited=False,
                answer="已经帮你起好了采集，稍后回来看结果。",
                tool_calls=(ToolCallFact("sources_list", True, False),
                            ToolCallFact("crawl_quota", True, False))))
    assert "任务已完成" not in title, (
        f"标题仍在替模型的话背书（采集一次都没起）：{title!r}")
    assert "本轮回答已生成" in title, title
    assert body.startswith("本次任务调用 2 次工具，未调用任何写操作。"), (
        f"正文没把平台观测到的写操作事实放在最前 —— 而它正是唯一能揭穿那句话的东西："
        f"{body!r}")
    assert "\n" not in body, (
        f"站内正文里有换行 —— 它在铃铛里会被折成空格、并被两行夹子截断：{body!r}")


async def test_a_waiting_task_writes_inbox_and_now_also_pushes(wiring):
    """🔴 `waiting_human`：**站内行写、站外推送也发**（2026-09-28 拍板翻转的那一条）。

    ⚠️ **本用例的前身断言的正好是相反的事实**（「一条都不推」，那时 `_PUSH_STATUSES`
    不含这一档）。翻转不是删掉一条断言，而是**换成一个新事实**；与它成对的还有
    `test_agent_task_notice.py::test_b11`（三档文案）—— 两件事必须一起读：
    只加 `_PUSH_STATUSES` 而不改 `_message` 的话，用户收到的是一封说他任务**失败**的
    推送，而库里那条站内行写着「需要你确认」。两份文案对不上本身就是缺陷。

    `last_viewed_at=None` = **从没看过** = 不在场 ⇒ 该推。
    ⚠️ 这条判据的来历见 `_stale` 的 docstring：「`NULL` 这一档最容易被写反成刚看过」。

    变异：把 `waiting_human` 从 `_PUSH_STATUSES` 里拿掉 ⇒ `wiring.calls == []` ⇒ 红。
    """
    await task_notice.deliver_task_notice(
        _notice(status=STATUS_WAITING_HUMAN, ref="dec1", answer="",
                last_viewed_at=None))
    await _flush()

    assert [r["kind"] for r in _rows()] == [STATUS_WAITING_HUMAN]
    assert len(wiring.calls) == 1, (
        "`waiting_human` 在 `_PUSH_STATUSES` 里 ⇒ 用户不在场时必须推出去 —— "
        "任务停在闸门上一动不动，不推就等于卡死而他永远不知道")
    msg = wiring.calls[0]["message"]
    assert "需要你确认" in msg and "失败" not in msg, (
        f"站外正文把它说成了别的东西：{msg!r}")


async def test_a_waiting_task_seen_on_screen_gets_nothing_at_all(wiring):
    """🔴 `waiting_human` + **用户在场** ⇒ 两个通道**都不出**。

    这一档是**唯一**能同时验「档在 `_PUSH_STATUSES` 里」与「在场那道闸仍然管它」的
    成对判据：它证明加档**没有**顺手把 `_stale` 短路掉 —— 短路的话「不打扰」那一半
    会对这一档静默失效，而另外两档还是对的，**极难发现**。

    变异：`deliver_task_notice` 里删掉 `if not _stale(...): return` 那一段 ⇒ 两个断言
    一起红（行 + 推送）。
    """
    await task_notice.deliver_task_notice(
        _notice(status=STATUS_WAITING_HUMAN, ref="dec1", answer="",
                last_viewed_at=now()))  # ← 在场
    await _flush()

    assert _rows() == [], (
        "他正看着那张待决卡片 ⇒ 不该再往顶栏塞一行（两个通道同源，2026-09-28 拍板）")
    assert wiring.calls == [], "用户正看着屏幕 ⇒ 站外不该推"


# ═══════════════════════════════════════════════════════════
#  2. 触发点：三档发、两档不发 + `ref` 从哪来
# ═══════════════════════════════════════════════════════════

async def test_approval_emits_with_the_decision_id(wiring):
    """🔴 人工确认的站内行：`ref_id` 必须是**那条待决行的主键**。

    判据的来历：同一任务**可以多次**撞这道闸门（`loop._stop_for_approval` 的 docstring：
    「拒绝后模型若再发起同一次调用，会再撞一次闸门生成一条新的待决行」）⇒ 幂等键必须
    含 `decision_id`，否则第二次请求会被去重掉。而 `ref` 的来源只有一条路：
    `loop.py` 把 `dec["id"]` 交给 `control.raise_for_approval(...)`。

    变异：① `loop.py` 改回 `raise_for_approval()`（或传 `task_id`）⇒ `sig.ref` 那条断言红；
         ② `runner._notify_terminal` 里不传 `ref=ref` ⇒ 落库的 `ref_id` 是 `""` ⇒ 红。
    """
    sig = await _through_the_gate("decABC")
    assert sig.ref == "decABC", (
        f"闸门没把 decision_id 交给信号（ref={sig.ref!r}）—— "
        "站内行的幂等键会退化成按 task_id 去重，第二次请求确认会被静默吃掉")

    await _emit(_TerminalStore(_terminal_row(STATUS_WAITING_HUMAN)), signal=sig,
                task_id="t_apr")
    await _flush()

    rows = _rows()
    assert [r["kind"] for r in rows] == [STATUS_WAITING_HUMAN]
    assert rows[0]["ref_id"] == "decABC"
    assert rows[0]["task_id"] == "t_apr"
    # ⚠️ 本条只管 `ref` 的来路，站外那半只做**顺带**的上限断言；权威成对判据是
    # `test_a_waiting_task_writes_inbox_and_now_also_pushes` / `…_seen_on_screen_…`
    # 那两条（一条验推、一条验不推）。这里写死 `== 1` 而不是 `== []`：
    # 后者是 2026-09-28 拍板之前的事实，留着它会变成一条**反向**保证。
    assert len(wiring.calls) == 1


@pytest.mark.parametrize("status", [STATUS_PAUSED, STATUS_WAITING_EVENT])
async def test_a_non_terminal_status_gets_nothing_at_all(wiring, status):
    """🔴 `paused` / `waiting_event` ⇒ **两个通道都不出**。

    ⚠️ **本用例的前身是两条 `…writes_no_inbox_row`，它们走 `_emit_terminal`，
    而那条路对这两档压根不通知** ⇒ 断言是一句「恒真」、**红不了**（本仓铁律：
    没红的用例是空用例）。改成**直接调** `deliver_task_notice` 之后，
    它验的是**这道闸自己**：`_worth_telling` 的第一条判据（档在不在 `_PUSH_STATUSES` 里）。

    ⚠️ `_emit_terminal` 那一半**没有被丢** —— 它在
    `test_agent_task_notice.py::test_b6_waiting_states_never_notify`（假记录器，
    断言「通知器压根没被调」）。两件事：那条管**发不发**，本条管**发得出什么**。

    ⛔ 这道闸为什么必须存在：`_inbox_text` 认不认得出这两档是**没保证**的 ——
    认不出就会落进 `failed` 那一支，凭空写一行「❌ 任务失败：…」，
    而那条任务其实还停在那里等他按按钮。

    变异：`_worth_telling` 里 `if notice.status not in _PUSH_STATUSES: return False`
    删掉 ⇒ 两档各写一行 ⇒ 本条红（N30）。
    """
    await task_notice.deliver_task_notice(
        _notice(status=status, last_viewed_at=None))
    await _flush()

    assert _rows() == [], f"{status} 不是「要告诉你」的时刻（用户就在这个界面上）"
    assert wiring.calls == [], f"{status} 也不该推"


async def test_two_approvals_of_one_task_make_two_rows(wiring):
    """同一任务**两次**请求确认 ⇒ 收件箱里**两行**（端到端版）。

    ⚠️ 与 `test_user_notifications_store.py` 里那条同题：那条钉的是仓库层的键，
    这条钉的是**整条链**（`loop` 交 id → 信号带 ref → 信封带 ref → 键带 ref）——
    环上任何一处把 ref 丢了，两个 `decision_id` 就会被折叠成一行。

    变异：链上任意一处把 ref 抹掉（见上一条的两条变异）⇒ 本条红。
    """
    for dec_id in ("decA", "decB"):
        sig = await _through_the_gate(dec_id)
        await _emit(_TerminalStore(_terminal_row(STATUS_WAITING_HUMAN)), signal=sig,
                    task_id="t_apr")
    await _flush()

    rows = _rows()
    assert len(rows) == 2, (
        "同一任务两次请求人工确认只出了 1 行 —— 用户永远看不到第二次要点头的事")
    assert {r["ref_id"] for r in rows} == {"decA", "decB"}


# ═══════════════════════════════════════════════════════════
#  3. 失败方向：站内那一半炸了 ⇒ 主线不倒，**站外那半也不该跟着倒**
# ═══════════════════════════════════════════════════════════

async def test_a_broken_inbox_does_not_break_the_terminal(monkeypatch):
    """🔴 收件箱写不进去（构造就抛）⇒ 终局照落、`done` 帧照发。

    这条是「支线绝不带崩主线」在本批的判据。主线的失效形态不是报错，是
    **前端永远转圈**（`done` 帧漏发）—— 本仓记过账，见 `_emit_terminal` 的 docstring。

    🔴 **本条的 red 不是 `_write_inbox` 那个 `try/except`**（实测过，本仓第 21 条陷阱
    的邻居）：把那个 `except Exception` 收窄成 `ZeroDivisionError`，**本条照样绿** ——
    因为 `notifier.notify_terminal` 自己还有一道网（判据是
    `test_agent_task_notice.py::test_b5_…`），异常到不了 `_emit_terminal`。
    那个 `try/except` 保的是**另一半**，判据见下一条
    （`test_a_broken_inbox_does_not_swallow_the_push`）。
    ⇒ 本条真正钉的是**主线**：这一档炸了，终局照落、`done` 帧照发。

    ⚠️🔴 `out=_out_payload(awaited=True)` **必须显式给**（2026-09-28 两个通道同源
    之后）：不给的话 `_worth_telling` 会**先**把这一档拦下（当场答完 + 没等过任何东西
    ⇒ 什么都不出）、`NotificationInbox` 根本不会被构造 ⇒ 本条会**假绿**
    （那个 `_boom` 永远不被调到）。这是本批唯一一处「改了闸门就顺手把别人变成空用例」的地方。
    """
    def _boom(_tenant_id, _owner):
        raise RuntimeError("建表没跑 / 库连不上")

    monkeypatch.setattr(task_notice, "NotificationInbox", _boom)
    store = _TerminalStore(_terminal_row(STATUS_COMPLETED))

    frames = await _emit(store, signal=control.new_signal(),
                        out=_out_payload(awaited=True))

    assert [f["task_id"] for f in store.finished] == ["t_notice"], (
        "终局没有落库 —— 站内通知把主线带下水了")
    assert frames and frames[-1]["stage"] == "done", (
        "`done` 帧没发出去 ⇒ 客户端会挂在一条永不结束的 SSE 上")


async def test_a_broken_inbox_does_not_swallow_the_push(monkeypatch, wiring):
    """🔴 收件箱写不进去 ⇒ **站外那一条照样推**（两个通道在失败上互相独立）。

    上一条钉的是**主线**（终局落库 + `done` 帧），本条钉的是**同一条支线的另一半**：
    `_write_inbox` 的异常一旦从 `deliver_task_notice` 里穿出去，
    `_message` / `_send` 就都在它后面 ⇒ **站外推送也一起没了**，
    而这个用户正是那个**走开了**的人 ⇒ 两个通道都没收到。
    这是「两个通道同源」在**成功**那一面之外的另一半：同源 ≠ 同命。

    变异：N31（`_write_inbox` 的 `except Exception` 收窄成 `except ZeroDivisionError`）
    ⇒ 本次不推 ⇒ 本条红。⚠️ 那条变异**不会**让上一条红（实测），
    所以两条都要留（同 `b2`/`b3` 那对「两个方向」的理由）。
    """
    def _boom(_tenant_id, _owner):
        raise RuntimeError("建表没跑 / 库连不上")

    monkeypatch.setattr(task_notice, "NotificationInbox", _boom)
    await task_notice.deliver_task_notice(
        _notice(last_viewed_at=None, awaited=True))   # 走开了 + 等过 ⇒ 该说
    await _flush()

    assert _rows() == [], "收件箱是坏的，本来也写不进去（这一半是前提，不是判据）"
    assert len(wiring.calls) == 1, (
        "站内收件箱炸了 ⇒ 站外那一条也一起没了 —— 用户两个通道都没收到，而他走开了")


# ═══════════════════════════════════════════════════════════
#  4. 结构性质：**两个通道共用同一个在场判据**
# ═══════════════════════════════════════════════════════════

def test_the_two_channels_share_one_presence_call():
    """🔴 「两个通道同源」是**结构**性质，不是一句评审意见。

    ⚠️ 本条是**翻转后**的版本：此前钉的是「站内行**永不**判在场」（判据是
    `_write_inbox` 里不许出现 `_stale`）。用户拍板「两个通道的逻辑应该是一样的」之后，
    前一版钉的那件事**已经不是缺陷了**；接手的是它更该防的那一面 ——
    **两个通道各判一次在场** ⇒ 迟早漂成「站内说在场、站外说不在场」，
    而那种缺口只在特定时序出现、现场无从复现。
    （⛔ 别把它读成「放宽了标准」：前一版防的是「多加一次判定」，本版防的是
    「判定在两处各写一遍」，两者是同一条主张的两端。）

    三条，逐条可查：
    ① `_stale` 在整个模块里**只有一次调用**，且它就在 `deliver_task_notice` 里；
    ② 那次调用**排在** `_write_inbox` 的调用**之前**（= 在场判定是写行的前提，
       ⛔ 不是写完之后再补一句）；
    ③ `_write_inbox` 仍然只收 `notice` 一个形参、`InboxItem` 仍然没有在场字段
       ⇒ 在场那个值**结构上**进不去那个函数（于是「判在场只有一处」不是靠约定）。
       ⚠️ ③ 与 ①② 管的是不同的事：①② 管「判几次」，③ 管「那个值能不能被带进去」。

    变异：在 `_write_inbox` 里再调一次 `_stale`（两个通道各判各的）⇒ ① 红；
    把那次 `_stale` 调用挪到 `await _write_inbox(notice)` **之后** ⇒ ② 红；
    给 `_write_inbox` 添一个 `present` 形参（或给 `InboxItem` 加在场字段）⇒ ③ 红。
    """
    tree = ast.parse(Path("src/octoever/alerts/task_notice.py").read_text())

    stale_calls = [n for n in ast.walk(tree)
                   if isinstance(n, ast.Call) and ast.unparse(n.func) == "_stale"]
    assert len(stale_calls) == 1, (
        f"`_stale` 有 {len(stale_calls)} 个调用点（行 {[c.lineno for c in stale_calls]}）"
        " —— 两个通道各判一次在场，迟早漂成「一个说在场、一个说不在场」")

    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.AsyncFunctionDef)
               and n.name == "deliver_task_notice"), None)
    assert fn is not None, "`deliver_task_notice` 不见了？"
    inside = [n for n in ast.walk(fn) if isinstance(n, ast.Call)]
    stale_at = [c.lineno for c in inside if ast.unparse(c.func) == "_stale"]
    write_at = [c.lineno for c in inside if ast.unparse(c.func) == "_write_inbox"]
    assert stale_at == [stale_calls[0].lineno], (
        "那次唯一的在场判定不在 `deliver_task_notice` 里")
    assert write_at and stale_at[0] < write_at[0], (
        f"在场判定（行 {stale_at}）没有排在写站内行（行 {write_at}）之前 —— "
        "倒过来的话，用户在屏幕前也会被写一行")

    assert "last_viewed_at" not in InboxItem.__dataclass_fields__, (
        "`InboxItem` 拿到了在场时间 ⇒ 那个值从此可以被带进站内那一半")

    params = list(inspect.signature(task_notice._write_inbox).parameters)
    assert params == ["notice"], (
        f"`_write_inbox` 的形参多出了 {params} —— 站内写入不接受任何到场输入")

    assert "_stale" not in inspect.getsource(NotificationInbox.add), (
        "仓库层出现了在场判定 —— 判据只该在投递策略那一处")


# ═══════════════════════════════════════════════════════════
#  5. 组装根：通知器**不与唤醒器共用一个 try**
# ═══════════════════════════════════════════════════════════

def _calls_named(tree, suffix: str) -> list[ast.Call]:
    return [n for n in ast.walk(tree)
            if isinstance(n, ast.Call) and ast.unparse(n.func).endswith(suffix)]


def test_notifier_install_is_not_inside_the_awaiter_try():
    """🔴 `set_notifier` 不得与 `_awaiter.configure` 共处一个 `try`。

    共用时的代价不是「少接一路」：那个 `except` 的文案只讲「等待中的任务不会被
    自动唤醒」，而这段接缝一旦没接上，**站内收件箱与站外推送会一起静默失效**。
    两半各一句 warning，出故障时点得出是哪一半。

    ⚠️ 判据是 AST 不是 grep（注释里写一句 `set_notifier` 不该让这条变红）。
    ⚠️ **必须用父指针链找「最内层的那个 try」**：一个 `Call` 永远不是 `Try.body` 的
    直接元素（它裹在 `Expr` 里），拿 `node in parent.body` 当包含判定 ⇒ 判定恒假，
    于是「凡是有 awaiter 的 try」全被点成违规（写这条时真踩了：第一次跑就误报）。
    ⚠️ 也不能用 `ast.walk(parent)` 当包含判定 —— 它会走进**并列的**兄弟子树，
    在外层 try 上把整段启动流程都算成自己的 body。

    变异：把 `_agent_notifier.set_notifier(deliver_task_notice)` 挪回
    `_awaiter.configure` 那个 `try` 里 ⇒ 红。
    """
    tree = ast.parse(Path("src/octoever/main.py").read_text())

    parent_of: dict[int, ast.AST] = {}

    def _link(node: ast.AST, parent: ast.AST | None = None) -> None:
        if parent is not None:
            parent_of[id(node)] = parent
        for child in ast.iter_child_nodes(node):
            _link(child, node)

    _link(tree)

    def _enclosing_tries(node: ast.AST) -> list[ast.Try]:
        """从最内层到最外层。"""
        out: list[ast.Try] = []
        cur = parent_of.get(id(node))
        while cur is not None:
            if isinstance(cur, ast.Try):
                out.append(cur)
            cur = parent_of.get(id(cur))
        return out

    installs = _calls_named(tree, "set_notifier")
    assert len(installs) == 1, (
        f"`set_notifier` 的安装点应恰好 1 处，实测 {[c.lineno for c in installs]}"
        "（0 处 = 整条通知通道没接线；多处 = 有两半在互相覆盖）")

    offenders = []
    for enc in _enclosing_tries(installs[0]):
        # 这个 try 的**直接 body** 里有没有 `_awaiter.configure`？
        for stmt in enc.body:
            if _calls_named(stmt, "_awaiter.configure"):
                offenders.append(enc.lineno)

    assert offenders == [], (
        f"通知器装配又回到了唤醒器那个 try 里（try 行 {offenders}）—— "
        "一次 awaiter 装配失败会连站内收件箱一起静默关掉")
