"""站内通知（收件箱那一条腿）· **触发层**：谁在什么时候写站内行、写的是什么。

与 `test_agent_task_notice.py` 分开的理由和那个文件的文件头同源，但方向相反：

| 文件 | 覆盖的产出 | 最坏的失效形态 |
|---|---|---|
| `test_agent_task_notice.py` | **站外推送**（判在场、选渠道） | 该推不推（静默失声）/ 不该推的推（打扰） |
| **本文件** | **站内收件箱**（永远写） | **该写不写** —— 而它没有任何别的通道兜底 |

🔴 **本文件最贵的一条是 `test_completed_writes_an_inbox_row_even_when_present`**：
站内行是不判在场的（「用户正看着屏幕」恰恰是最该有记录的时刻）。把它挪到
`_stale` 判定之后，就是一个**只在特定时机出现**的静默缺口。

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
#  1. 🔴 中心不变式：**永远写**，绝不判在场
# ═══════════════════════════════════════════════════════════

async def test_completed_writes_an_inbox_row_even_when_present(wiring):
    """🔴🔴 **本批最贵的一条**：用户**正看着屏幕**时任务完成 ⇒ 站内行**照样写**。

    这一条是「站内行永远写、绝不判在场」这条中心不变式的全部判据。写反的形态很具体：
    把 `_write_inbox` 挪到 `_stale` 的早返回**之后** ⇒ 用户盯着屏幕等答案的那一刻
    **恰恰**是收件箱里没有这条通知的那一次 —— 而「我正在看着」正是用户唯一不需要
    被提醒的时刻吗？**不**：他可能看完就关掉页面、回头再想翻「刚才那条跑完了没有」。
    更根本的是：判在场属于**站外**（不打扰），站内是**记录**，两件事的判据不该互相借。

    变异：把 `deliver_task_notice` 里的 `await _write_inbox(notice)` 挪到
    `if not _stale(...): return` 之后 ⇒ 库里 0 行 ⇒ 本条红。
    """
    await task_notice.deliver_task_notice(_notice(last_viewed_at=now()))  # ← 在场
    await _flush()

    rows = _rows()
    assert len(rows) == 1, (
        "用户在看着屏幕 ⇒ 站内那行被在场判据吃掉了 —— "
        "而站内收件箱是唯一不依赖他配过任何渠道的通道")
    assert rows[0]["kind"] == STATUS_COMPLETED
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


async def test_a_waiting_task_seen_on_screen_writes_inbox_but_never_pushes(wiring):
    """🔴 `waiting_human` + **用户在场** ⇒ 站内行照写、站外**一条不推**。

    本批之后这一档是**唯一**能同时验「档在推送集合里」与「判在场那道闸门仍然管它」
    的成对判据。它证明加档**没有**顺手把 `_stale` 短路掉 —— 短路的话「不打扰」
    那一半会对这一档静默失效，而另外两档还是对的，**极难发现**。

    变异：`deliver_task_notice` 里删掉 `if not _stale(...): return` 那一段 ⇒ 红。
    """
    await task_notice.deliver_task_notice(
        _notice(status=STATUS_WAITING_HUMAN, ref="dec1", answer="",
                last_viewed_at=now()))  # ← 在场
    await _flush()

    assert [r["kind"] for r in _rows()] == [STATUS_WAITING_HUMAN], (
        "站内行与在不在场无关 —— 它是记录，不是打扰")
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


async def test_a_paused_task_writes_no_inbox_row(wiring):
    """`paused` ⇒ **不写**（它还能自己醒，用户马上要按「恢复」）。

    变异：`_emit_terminal` 里把 `elif signal.kind == KIND_APPROVAL` 写成 `else`
    ⇒ 本档也写一行 ⇒ 本条红。
    """
    await _emit(_TerminalStore(_terminal_row(STATUS_PAUSED)),
                signal=_hit(control.CONTROL_PAUSE))
    await _flush()

    assert _rows() == [], "`paused` 不是「要告诉你」的时刻（用户就在这个界面上）"


async def test_a_waiting_event_task_writes_no_inbox_row(wiring):
    """`waiting_event` ⇒ **不写**（在等采集跑完，界面上本来就有这条任务的实时状态）。

    变异：同上一档 —— `elif` 写成 `else` ⇒ 本条红。⚠️ 两档各一条：它们
    **各是一个信号种类**，一个 `else` 会一起放过，而只测其中一档时
    「哪一档被放过」是看不出来的。
    """
    await _emit(_TerminalStore(_terminal_row(STATUS_WAITING_EVENT)),
                signal=_hit(control.KIND_AWAIT))
    await _flush()

    assert _rows() == []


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
#  3. 失败方向：站内那一半**绝不带崩主线**
# ═══════════════════════════════════════════════════════════

async def test_a_broken_inbox_does_not_break_the_terminal(monkeypatch):
    """🔴 收件箱写不进去（构造就抛）⇒ 终局照落、`done` 帧照发。

    这条是「支线绝不带崩主线」在本批的判据。主线的失效形态不是报错，是
    **前端永远转圈**（`done` 帧漏发）—— 本仓记过账，见 `_emit_terminal` 的 docstring。

    变异：去掉 `_write_inbox` 里那个 `try/except` ⇒ 异常从 `_emit_terminal` 里穿出去
    ⇒ `store.finished` 与帧断言双双红。
    """
    def _boom(_tenant_id, _owner):
        raise RuntimeError("建表没跑 / 库连不上")

    monkeypatch.setattr(task_notice, "NotificationInbox", _boom)
    store = _TerminalStore(_terminal_row(STATUS_COMPLETED))

    frames = await _emit(store, signal=control.new_signal())

    assert [f["task_id"] for f in store.finished] == ["t_notice"], (
        "终局没有落库 —— 站内通知把主线带下水了")
    assert frames and frames[-1]["stage"] == "done", (
        "`done` 帧没发出去 ⇒ 客户端会挂在一条永不结束的 SSE 上")


# ═══════════════════════════════════════════════════════════
#  4. 结构性质：**判在场在类型上做不到**
# ═══════════════════════════════════════════════════════════

def test_the_inbox_path_cannot_reach_presence():
    """🔴 「站内行永不判在场」是**结构**性质，不是一句评审意见。

    三条，逐条可查：
    ① `InboxItem` 没有 `last_viewed_at` 字段 ⇒ 值根本进不来；
    ② `_write_inbox` 只收 `notice` 一个形参（⛔ 没有第二个「在不在场」的口子）；
    ③ `_write_inbox` 与 `NotificationInbox.add` 的源码里**一个 `_stale` 都没有**。

    变异：给 `InboxItem` 加一个 `last_viewed_at: datetime | None` 字段（或让
    `_write_inbox` 多收一个参数）⇒ ①②红；在里面写一句 `if _stale(...)` ⇒ ③红。
    """
    assert "last_viewed_at" not in InboxItem.__dataclass_fields__, (
        "`InboxItem` 拿到了在场时间 ⇒ 「判在场」从「做不到」变成了「只是一句约定」")

    params = list(inspect.signature(task_notice._write_inbox).parameters)
    assert params == ["notice"], (
        f"`_write_inbox` 的形参多出了 {params} —— 站内写入不接受任何到场输入")

    for fn in (task_notice._write_inbox, NotificationInbox.add):
        src = inspect.getsource(fn)
        assert "_stale" not in src, (
            f"{fn.__qualname__} 里出现了在场判定 —— 站内行是记录，不是提醒")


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
