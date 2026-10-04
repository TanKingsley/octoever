"""阶段 2 的控制面：暂停信号 + 任务 store 的 CAS + 两个旗标的贯通。

这个文件守三件事，**彼此不重叠**：

1. **信号是引用共享的可变对象**（`agent/control.py`）—— 这是本批唯一一个
   「写错了完全没声音」的地方：`wait_for` 内部 `create_task` 会**拷贝 context**，
   所以「cancel 之后再 `set(True)`」是看不见的。改用例钉死。
2. **状态迁移一律 CAS**（`agent/task_store.py`）—— 「先读再判再写」允许两个并发
   恢复请求都通过 ⇒ 任务跑两遍、外部工具被调两次。
3. **两个旗标从配置面贯通到 `ToolSpec`**（`mcp_ext/config_store.py` → `loader.py`），
   且**默认值方向正确**（缺键 = False = 不重放 / 不额外拦）。

🔴 每条标了「变异」的用例都做过变异验证 —— 本仓铁律：**没红的用例是空用例**。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.agent import control
from octoever.agent.task_store import (
    CONTROL_PAUSE,
    CONTROL_STOP,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_PAUSED,
    STATUS_RUNNING,
    STATUS_WAITING_HUMAN,
    AgentTaskStore,
)

TENANT = "default"


def _store(user: str = "alice", tenant: str = TENANT) -> AgentTaskStore:
    return AgentTaskStore(tenant, user)


def _task(user: str = "alice", *, conversation: str = "c00000000001",
          owner: str = "inst-1") -> tuple[AgentTaskStore, str]:
    st = _store(user)
    return st, st.create(conversation, "问句", owner=owner)


# ═══════════════════════════════════════════════════════════
# 1. 暂停信号：🔴 必须是引用共享的对象，不是 contextvar 里的布尔值
# ═══════════════════════════════════════════════════════════

async def _read_in_child_after_late_flip(
        sig: control.PauseSignal, *, via_cancel: bool = False,
        flip: bool = True) -> bool:
    """复刻 `asyncio.wait_for` 的内部形状：**先 create_task，子任务跑起来了，再翻信号**。

    真实路径里 `wait_for`（`loop.py:367`）会 `create_task` 包住 handler，
    而 task 拿到的是 context 的**拷贝**；执行体是在 `cancel()` **之后**才翻信号的
    ⇒ 子上下文必须仍能看见这次翻动。

    ⚠️ **子任务必须被阻塞在「翻信号之前」**（`release` 就是干这个的）：
    子任务若在翻之前就读完返回，那它读到的当然是 `False`，用例就成了空用例
    —— 第一次写这条时正是这么错的。

    `via_cancel=True` 再复刻一层：`mcp_ext/loader.py` 的暂停旁路是在
    **`except CancelledError` 之内**调 `pause_hit()` 的 ⇒ 取消投递本身
    不能影响这次读取（它不会，但这条值得钉住，因为旁路的全部价值就在那一次读）。

    `flip=False` 是**对照组**：有它才能证明「读到 True」是这次翻动带来的，
    而不是子任务恒读 True（少了对照组的用例对本条要防的东西没有判别力）。
    """

    started, release = asyncio.Event(), asyncio.Event()

    async def _child() -> bool:
        started.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            if not via_cancel:
                raise
            return control.pause_hit()   # ← loader.py 旁路的形状：在 except 之内读
        return control.pause_hit()

    task = asyncio.create_task(_child())
    await started.wait()            # 子任务已起跑，context 已拷贝
    if flip:
        sig.hit = True              # ⚠️ 关键：晚于 create_task
    if via_cancel:
        task.cancel()
    release.set()
    return await task


@pytest.mark.asyncio
async def test_signal_flip_is_visible_to_a_context_copying_child():
    """🔴🔴 **本文件最重要的一条**：晚翻的 `hit` 必须能被**已创建的子任务**看见。

    变异：把载体换成 `ContextVar[bool]`（`create_task` 之后再 `set(True)`）⇒
    子任务读到的是拷贝时的 `False` ⇒ **变红**（本条已实测：先红后绿）。
    这条红的形态就是线上那个静默 bug 的形态：暂停**能停住**，
    但每次都误记一次熔断 + 一次配额（`mcp_ext/errors.py` 的 `CancelledError ⇒ True`）。
    """
    sig = control.new_signal()
    token = control.bind(sig)
    try:
        assert control.pause_hit() is False, "初始必须是 False（否则等于全程误报暂停）"
        assert await _read_in_child_after_late_flip(sig) is True, (
            "子任务看不见晚翻的暂停信号 —— 载体不是引用共享的对象"
        )
        # 再复刻一层：loader 旁路是在 `except CancelledError` **之内**读的
        assert await _read_in_child_after_late_flip(sig, via_cancel=True) is True, (
            "取消投递之后读不到暂停标记 —— 旁路会退化成「记一次熔断失败」"
        )
    finally:
        control.unbind(token)


@pytest.mark.asyncio
async def test_no_signal_bound_means_never_paused():
    """没有装信号（老路径：`POST /agent/run` 不带 task_id）⇒ 恒 False。

    变异：`pause_hit()` 改成 `current() is None` 的取反之类 ⇒ 老路径会被当成「一直在暂停」。
    """
    assert control.current() is None
    assert control.pause_hit() is False
    # 装了一个**没被翻过**的信号 ⇒ 也必须是 False（对照组：证明上面那条 True 是翻动带来的）
    assert await _read_in_child_after_late_flip(control.new_signal(), flip=False) is False


@pytest.mark.asyncio
async def test_bound_but_unflipped_signal_in_child_is_false():
    """信号装好了、但**没有被翻过** ⇒ 子任务必须读到 False。

    这条与上一条合起来才构成「读到 True 是翻动带来的」的判据：
    只有 `flip=True` 那条绿、这条红，才说明实现是**读属性**，而不是恒返回 True。
    """
    sig = control.new_signal()
    token = control.bind(sig)
    try:
        assert await _read_in_child_after_late_flip(sig, flip=False) is False
    finally:
        control.unbind(token)


def test_unbind_restores_the_previous_value():
    """`unbind` 之后必须回到「没有信号」，否则同一进程里下一个任务会继承上一个的暂停态。"""
    sig = control.new_signal()
    sig.hit = True
    token = control.bind(sig)
    assert control.pause_hit() is True
    control.unbind(token)
    assert control.current() is None
    assert control.pause_hit() is False


# ── 轮询与单次读 ────────────────────────────────────────────

class _FakeStore:
    """最小假 store：`control_of` 由队列喂，可选「读就抛」。"""

    def __init__(self, values=(), *, boom: bool = False):
        self.values = list(values)
        self.boom = boom
        self.reads = 0

    def control_of(self, task_id: str) -> str:
        self.reads += 1
        if self.boom:
            raise RuntimeError("DB 抖了")
        return self.values.pop(0) if self.values else ""


def test_check_control_fails_open_when_the_read_raises():
    """🔴 读失败 ⇒ 当作「没有请求」（fail-open）。

    变异：改成读失败就抛 / 就当 `pause` ⇒ 一次 DB 抖动把所有在跑任务集体停住。
    """
    assert control.check_control(_FakeStore(boom=True), "t1") == ""
    # 空 task_id 连查都不查（老路径零额外查询）
    assert control.check_control(_FakeStore(["pause"]), "") == ""


def test_raise_if_requested_only_raises_on_a_real_signal():
    control.raise_if_requested(_FakeStore([""]), "t1")      # 不抛
    with pytest.raises(control._Paused) as ei:
        control.raise_if_requested(_FakeStore([CONTROL_STOP]), "t1")
    assert ei.value.kind == CONTROL_STOP
    # 🔴 `_Paused` 必须是**普通 Exception**：真取消（`CancelledError` = BaseException）
    # 要原样穿透到 task 层，两者混在一起就会互相冒充。
    assert not isinstance(ei.value, asyncio.CancelledError)
    assert isinstance(ei.value, Exception)


@pytest.mark.asyncio
async def test_await_control_returns_the_first_signal_without_waiting(monkeypatch):
    """信号已经在了 ⇒ **不睡**就返回（首查在 sleep 之前，所以「点暂停后才发出的调用」
    不会再白跑一个间隔）。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_task_poll_ms", 5000)   # 睡一次就超时，能证明没睡
    store = _FakeStore([CONTROL_PAUSE])
    assert await asyncio.wait_for(control.await_control(store, "t1"), timeout=1.0) == CONTROL_PAUSE


@pytest.mark.asyncio
async def test_await_control_keeps_polling_until_a_signal_appears(monkeypatch):
    """空响应必须继续轮询，不能返回空串让调用方以为「不用停」。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_task_poll_ms", 100)
    store = _FakeStore(["", "", "", CONTROL_STOP])
    assert await asyncio.wait_for(
        control.await_control(store, "t1"), timeout=3.0) == CONTROL_STOP
    assert store.reads >= 4, "读到空响应的那几次必须继续轮询"


@pytest.mark.asyncio
async def test_await_control_is_cancellable(monkeypatch):
    """竞速的另一方（工具先返回）会 cancel 它 —— 必须能干净退出，不留悬挂 task。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_task_poll_ms", 100)
    store = _FakeStore([])          # 永远空 ⇒ 永远轮询
    task = asyncio.create_task(control.await_control(store, "t1"))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def test_poll_interval_has_a_floor(monkeypatch):
    """配置能给 0/负数（手改库值），但轮询间隔必须有下限 —— 否则是忙等烧 CPU。"""
    from octoever.agent.task_store import poll_interval_seconds
    from octoever.config import settings

    monkeypatch.setattr(settings, "agent_task_poll_ms", 0)
    assert poll_interval_seconds() >= 0.1


# ═══════════════════════════════════════════════════════════
# 2. 任务 store：CAS / 隔离 / 控制
# ═══════════════════════════════════════════════════════════

def test_resume_cas_only_wins_once_and_only_from_paused():
    """🔴 恢复的判据在 `WHERE` 里 ⇒ 第二次必然失败；`running` 时也必然失败。

    变异：换成「先 `get()` 再判 `status` 再写」（`utils/approval_store.py:150-171`
    现有的形状）⇒ 两次都返回 True ⇒ **任务跑两遍、外部工具被调两次** ⇒ 红。
    """
    st, tid = _task()

    # 🔴 还在跑的时候点恢复必须失败 —— 这条防的是「把谓词放宽成 IN ('paused','running')」
    # 那种「兼容」写法：那会让恢复变成「再起一个执行体」。
    assert st.claim_resume(tid, owner="inst-1") is False, "running 态不该允许恢复"

    assert st.finish(tid, status=STATUS_PAUSED, owner="inst-1") is True
    assert st.claim_resume(tid, owner="inst-2") is True, "第一次恢复应当赢"
    assert st.claim_resume(tid, owner="inst-3") is False, "第二次恢复必须输（CAS）"

    row = st.get(tid)
    assert row["status"] == STATUS_RUNNING
    assert row["resume_count"] == 1, "CAS 只该成功一次 ⇒ 计数只 +1"


def test_resume_clears_a_consumed_control_signal():
    """恢复时若留着 `control_req`，恢复后的执行体在**第一个边界**就又会停下。

    变异：`claim_resume` 的 update 里去掉 `control_req` ⇒ 本条红。

    ⚠️ **必须绕过 `finish` 造这个前置状态** —— `finish` 自己也会清 `control_req`，
    「`request_control(pause)` → `finish(paused)` → `claim_resume`」那条路
    即使 `claim_resume` 一个字都不清，断言也照样过（**空用例**）。
    本用例直接改库造出「paused 且 control_req 非空」这一行
    —— 那正是「恢复时残留信号」的形态，也是唯一能验到 `claim_resume` 自己的形状。
    """
    from octoever.models.agent import AgentTask as TaskModel
    from octoever.models.base import get_meta_session

    st, tid = _task()
    session = get_meta_session()
    try:
        session.query(TaskModel).filter(TaskModel.id == tid).update(
            {"status": STATUS_PAUSED, "control_req": CONTROL_PAUSE},
            synchronize_session=False)
        session.commit()
    finally:
        session.close()
    assert st.control_of(tid) == CONTROL_PAUSE

    assert st.claim_resume(tid, owner="inst-2") is True
    assert st.control_of(tid) == "", "已消费的暂停请求必须在恢复时清掉"



def test_stop_overrides_pause():
    """「先点暂停、再点终止」是自然操作顺序 ⇒ 终止必须覆盖暂停。

    变异：信号写入改成 `if not row.control_req:` 之类的「不覆盖已有」写法 ⇒
    终止**静默失效**（用户以为停了，任务照跑）⇒ 红。
    """
    st, tid = _task()
    st.request_control(tid, CONTROL_PAUSE)
    assert st.request_control(tid, CONTROL_STOP) == "signalled"
    assert st.control_of(tid) == CONTROL_STOP


def test_stop_on_a_paused_task_lands_terminal_without_an_executor():
    """🔴 没有执行体读信号时，`stop` 必须**直接落终态**。

    变异：无条件只写 `control_req` ⇒ 用户点了终止、状态永远停在 `paused`
    （没有任何进程会消费那条信号）⇒ 红。
    """
    st, tid = _task()
    st.finish(tid, status=STATUS_PAUSED, owner="inst-1")

    assert st.request_control(tid, CONTROL_STOP) == "stopped"
    row = st.get(tid)
    assert row["status"] == STATUS_FAILED
    assert row["control_req"] == "", "没执行体了，信号列不该留残留"
    assert row["unfinished"], "要给用户一句为什么停了"


def test_control_on_a_terminal_task_is_refused():
    """终态任务暂停/终止都只能是 409（端点据此翻译），且**状态一个字节都不许动**。"""
    st, tid = _task()
    st.finish(tid, status=STATUS_COMPLETED, owner="inst-1", answer="答")

    assert st.request_control(tid, CONTROL_PAUSE) == "terminal"
    assert st.request_control(tid, CONTROL_STOP) == "terminal"
    row = st.get(tid)
    assert row["status"] == STATUS_COMPLETED and row["answer"] == "答"


def test_finish_is_cas_on_the_owner():
    """🔴 租约可能静默易主 ⇒ 陈旧副本的终态写入必须被**拒绝**，不能盲写覆盖接管方。

    变异：`finish` 的 where 去掉 `owner_instance` ⇒ 陈旧副本把接管方刚写的状态盖掉 ⇒ 红。
    """
    st, tid = _task(owner="inst-1")
    assert st.finish(tid, status=STATUS_FAILED, owner="stale-instance") is False
    assert st.get(tid)["status"] == STATUS_RUNNING, "被拒的写入不该改变任何东西"
    assert st.finish(tid, status=STATUS_COMPLETED, owner="inst-1") is True
    assert st.get(tid)["status"] == STATUS_COMPLETED


def test_scope_isolation_for_control_and_reads():
    """🔴 `task_id` 从客户端来 ⇒ 别人的任务在当前作用域里「不存在」（端点翻 404）。

    变异：`_scoped` 去掉 `username` / `tenant_id` 任一 ⇒ 变红。
    """
    st, tid = _task(user="alice")
    for other in (_store("bob"), _store("alice", "other-tenant")):
        assert other.get(tid) is None
        assert other.request_control(tid, CONTROL_PAUSE) == "not_found"
        assert other.claim_resume(tid, owner="x") is False
        assert other.finish(tid, status=STATUS_FAILED, owner="inst-1") is False
        assert other.control_of(tid) == ""
    assert st.get(tid)["status"] == STATUS_RUNNING, "越权操作不该产生任何副作用"


def test_active_excludes_terminal_and_orders_newest_first():
    st = _store()
    a = st.create("c1", "第一个", owner="i")
    b = st.create("c1", "第二个", owner="i")
    st.finish(a, status=STATUS_COMPLETED, owner="i")

    ids = [t["id"] for t in st.active()]
    assert a not in ids, "终态任务不该出现在「我的进行中」列表里"
    assert ids[0] == b, "最近建的必须排第一（同一秒建的两个靠 id 兜底）"


# ── 断点快照 ────────────────────────────────────────────────

def test_checkpoint_is_a_single_row_per_task():
    """每任务至多一条：写第二次是**覆盖**，不是新增（多写一条就是「哪条有效」的歧义）。"""
    from octoever.models.agent import AgentTaskCheckpoint as CkptModel
    from octoever.models.base import get_meta_session

    st, tid = _task()
    assert st.save_checkpoint(tid, {"messages": [], "steps": [1]}) is True
    assert st.save_checkpoint(tid, {"messages": [{"x": 1}], "steps": [1, 2]}) is True

    assert st.load_checkpoint(tid)["steps"] == [1, 2], "第二次必须覆盖第一次"
    session = get_meta_session()
    try:
        n = session.query(CkptModel).filter(CkptModel.task_id == tid).count()
    finally:
        session.close()
    assert n == 1, f"每任务只该有一条断点，实际 {n} 条"
    assert st.has_checkpoint(tid) is True
    st.clear_checkpoint(tid)
    assert st.has_checkpoint(tid) is False


# ── 人工决定（HITL） ───────────────────────────────────────

def test_decision_cas_only_one_approval_wins():
    """🔴 两次并发批准只有一次能过 —— 第一句 CAS 就是闸门。

    变异：`decide` 的 where 去掉 `status == 'pending'` ⇒ 两次都返回 ok ⇒
    **同一个高危工具被放行两次** ⇒ 红。
    """
    st, tid = _task()
    st.finish(tid, status=STATUS_WAITING_HUMAN, owner="inst-1")
    dec = st.add_decision(tid, tool="mcp__srv__refund", args={"amount": 100})
    assert dec is not None and dec["grant_id"], "必须签发一次性授权令牌"

    assert st.decide(tid, dec["id"], approve=True, username="alice") == "ok"
    assert st.decide(tid, dec["id"], approve=True, username="alice") == "conflict"
    # 批准后任务回到 running（执行体在边界接管）
    assert st.get(tid)["status"] == STATUS_RUNNING
    assert st.pending_decisions(tid) == []


def test_decision_rejection_also_consumes_the_grant():
    st, tid = _task()
    st.finish(tid, status=STATUS_WAITING_HUMAN, owner="inst-1")
    dec = st.add_decision(tid, tool="t", args={})
    assert st.decide(tid, dec["id"], approve=False, username="alice") == "ok"
    # 拒绝之后同一把钥匙不能再用来批准
    assert st.decide(tid, dec["id"], approve=True, username="alice") == "conflict"


def test_decision_cannot_be_decided_from_another_scope():
    """🔴 越权的 `(task_id, decision_id)` 组合取不到 ⇒ `not_found`（端点翻 404）。

    变异：`decide` 不校验任务归属 ⇒ 猜一个 decision_id 就能放行别人的高危调用 ⇒ 红。
    """
    st, tid = _task(user="alice")
    st.finish(tid, status=STATUS_WAITING_HUMAN, owner="inst-1")
    dec = st.add_decision(tid, tool="t", args={})

    assert _store("bob").decide(tid, dec["id"], approve=True, username="bob") == "not_found"
    assert len(st.pending_decisions(tid)) == 1, "别人的拒绝/批准不该改动这条待决"


# ── 启动对账的两个原语 ──────────────────────────────────────

def test_reconcile_primitives():
    """`running_tasks()` 不按租户收窄（对账要扫全平台）；`mark_stranded` 有断点转
    `paused`、无断点转 `failed`（**没有断点就没有恢复的起点**）。"""
    from octoever.agent.task_store import mark_stranded, running_tasks

    st, with_ckpt = _task(user="alice")
    _, without = _task(user="bob", conversation="c2")
    st.save_checkpoint(with_ckpt, {"messages": [], "steps": []})

    ids = {t["id"] for t in running_tasks()}
    assert {with_ckpt, without} <= ids, "对账必须看得到所有租户的 running 行"

    assert mark_stranded(with_ckpt, has_checkpoint=True) == STATUS_PAUSED
    assert mark_stranded(without, has_checkpoint=False) == STATUS_FAILED
    assert st.get(with_ckpt)["status"] == STATUS_PAUSED
    assert _store("bob").get(without)["unfinished"], "失败要留下原因"


# ═══════════════════════════════════════════════════════════
# 3. 两个旗标的贯通（config_store → loader → ToolSpec）
# ═══════════════════════════════════════════════════════════

def test_toolspec_defaults_are_fail_closed():
    """两个旗标的默认值都是 `False`（不重放 / 不额外拦）。

    变异：任一默认改成 `True` ⇒ 红。⚠️ 这不是形式问题：`replayable` 默认 True 会让
    **每一个**外部工具的调用在暂停后都被重放一次（含写操作）。
    """
    from octoever.agent.registry import ToolSpec

    spec = ToolSpec(name="x", description="", input_schema={}, readonly=True,
                    handler=lambda a, c: None)
    assert spec.replayable is False
    assert spec.needs_approval is False


def test_builtin_tools_declare_repeatability_explicitly():
    """每个内置工具都要**明写** `replayable`，且**按幂等性分档**——写工具必须挂闸门。

    ## 口径变迁（两次，都是**语义变了**，不是断言删了）

    1. 写工具批之前：三句连写（「只读 ⇒ 可重放 ⇒ 不需确认」）。那时注册表全只读，
       中间那句**恒真**，所以它从来没在测任何东西。
    2. 写工具批：注册表里出现了**幂等的**写工具（`schema_reindex`，
       `readonly=False` 但 `replayable=True`）⇒ 改成「每个成员都 `replayable is True`」。
    3. 🆕 P2：出现了**非幂等的**内置工具（`crawl_run`）⇒ 上一版那条**当场变红**。
       这正是它该有的反应，但也说明「都必须是 True」这句话本身就是过期的口径。

    ⇒ 现在是**两档**，而档的归属由**性质推导**，⛔ 不是
    `if name == "crawl_run"` 那种名字白名单（名字白名单的失效形态是本仓点名的：
    新加一个非幂等工具时**没有任何红灯**，白名单只是"没提到它"）。

    ## 三条不变式

    1. 🔴 **`write_op == "create"` ⇒ `replayable is False`**。
       这是本用例的**主判据**，也是"两档"的分界线：`create` 的语义是"弄出一个新东西"
       ⇒ 再执行一次就是**第二个**（`crawl_run` 会再烧一份当日采集配额）。
       `update`（覆盖式重建）才允许声明幂等。
       ⚠️ 这是**必要条件不是充分条件**：反过来不成立 —— `update` 也可以是**非幂等**的
       （比如"追加式重建"），那时它照样该填 `False`。所以下面还要钉住"两档都真的有人"。
    2. 非只读 ⇒ `needs_approval is True`（与
       `test_agent_tools.py::test_registry_write_tools_all_pass_the_approval_gate` 同源）。
    3. 🔴 **`replayable` 与 `needs_approval` 是两个独立的位**：写工具里**两档都有人**
       —— 否则把 `needs_approval` 写成 `replayable` 的别名不会红，
       而那会把「要不要人点头」和「被打断能不能重放」压成一个东西（见
       `registry.py::ToolSpec` 两个字段各自的 docstring）。

    🔴 `sql_query` 的 `True` 依赖 `api/pipeline.py:957-963` 的 DML 跳过
    （`is_dml` ⇒ `:968` 的 `not is_dml` 不让执行）。**改那道闸门必须回来重估这一行**
    —— 否则它变成一个静默的双写通道（见 `tools.py` 该行的注释）。
    """
    from octoever.agent.tools import TOOL_REGISTRY

    # 只留一句非空断言，否则有人把注册表清空时下面的循环会**空转成绿**。
    assert TOOL_REGISTRY, "注册表空了 ⇒ 下面的循环没在测任何东西"

    replays: set[bool] = set()
    for name, spec in TOOL_REGISTRY.items():
        assert spec.replayable in (True, False), f"{name} 的 replayable 不是布尔"
        replays.add(spec.replayable)
        if spec.write_op == "create":
            assert spec.replayable is False, (
                f"{name} 是 `create` 却标了可重放 —— 重来一次就是**第二个**，"
                "不是同一个（`crawl_run` 那一档会再烧一份当日配额）")
        if not spec.readonly:
            assert spec.needs_approval is True, f"写工具 {name} 没挂人工确认闸门"
            # 只读工具挂确认闸门是**允许**的（慢且期间结果不可用也可以问），
            # 所以这里不反向断言；但写工具**必须**挂，见上。

    assert replays == {True, False}, (
        "内置工具里只有一档 replayable ⇒ 上面那条 create 判据的右半边空转成绿："
        f"现在是 {replays}")


def test_config_store_normalizes_both_flags_and_keeps_the_key():
    """`_norm_skill` 两个键都要产出；**非 `True` 一律 False**（严格 `is True`）。

    变异：改成 `bool(raw.get(...))` ⇒ `"false"` 字符串会变成 **True** ⇒ 红。
    """
    from octoever.mcp_ext.config_store import _norm_skill

    sk = _norm_skill({"id": "a", "tool": "q", "replayable": True,
                      "needs_approval": True})
    assert sk["replayable"] is True and sk["needs_approval"] is True
    # 缺键
    sk = _norm_skill({"id": "a", "tool": "q"})
    assert sk["replayable"] is False and sk["needs_approval"] is False
    # 界面传字符串（真的有过这种 payload）⇒ 不许被当成 True
    sk = _norm_skill({"id": "a", "tool": "q", "replayable": "true"})
    assert sk["replayable"] is False, "字符串 'true' 不该被当成开启"


def test_legacy_tool_synthesis_emits_the_same_key_set():
    """🔴 老配置（只有 `tools`、没有 `skills`）合成出来的包，**键集合必须与
    `_norm_skill` 的一致**。

    变异：合成时少写这两个键 ⇒ 红。这条防的是本仓已有过同族事故的形状：
    装配侧用 `sk["replayable"]` 会 KeyError（被最外层 except 吞 ⇒ 全红），
    用 `sk.get(...)` 则**安静地全按 False 走**（更坏 —— 老配置看起来一切正常）。
    """
    from octoever.mcp_ext.config_store import _norm_skill, skills_of

    syn = skills_of({"tools": {"q": {"enabled": True, "data_egress": "none"}}})
    assert len(syn) == 1 and syn[0]["id"] == "q"
    assert set(syn[0]) == set(_norm_skill({"id": "a", "tool": "q"})), \
        "老配置合成的包与归一产出的包，键集合必须完全一致"
    assert syn[0]["replayable"] is False and syn[0]["needs_approval"] is False


def test_validate_rejects_a_non_boolean_flag():
    """写入侧拒绝非布尔（说人话的 400），不让它静默降级成 False。

    变异：去掉这段校验 ⇒ 界面传 `"yes"` 会被静默当成关，而管理员以为开了 ⇒ 红。
    """
    from octoever.mcp_ext.config_store import ConfigError, validate

    base = {"servers": [{"id": "srv", "url": "https://mcp.example.com/mcp",
                         "tools": {}, "skills": [{"id": "a", "tool": "q"}]}]}
    validate(base)      # 缺键合法

    for key in ("replayable", "needs_approval"):
        bad = {"servers": [{"id": "srv", "url": "https://mcp.example.com/mcp",
                            "tools": {},
                            "skills": [{"id": "a", "tool": "q", key: "yes"}]}]}
        with pytest.raises(ConfigError):
            validate(bad)


def _mcp_wired(monkeypatch, servers, *, normalize_skills: bool = True):
    """把装配路径的外部依赖换掉（最小版，同 `test_mcp_ext_skill_adapter.py::wired`）。

    `normalize_skills=False` ⇒ 直接打桩 `skills_of`，喂**未经归一**的能力包给装配层。
    ⚠️ 真实路径上 `loader` 拿到的包**总是**归一过的（它调 `config_store.skills_of`，
    而那里会 `_norm_skill`），所以「缺键」这个前提**只能**这样造出来 ——
    不这么做的话那条用例恒绿（已实测：去掉 loader 里的 `.get` 它也绿）。
    """
    import time as _t

    import octoever.mcp_ext.config_store as cs
    from octoever.mcp_ext import loader

    cfg = {"enabled": True, "internal_host_allowlist": [], "servers": servers}
    monkeypatch.setattr(cs, "load_config", lambda **kw: cfg)
    if not normalize_skills:
        monkeypatch.setattr(cs, "skills_of", lambda _s: list(servers[0].get("skills") or []))
    monkeypatch.setattr(loader, "mcp_ext_enabled", lambda _t: True)
    monkeypatch.setattr(loader, "mcp_ext_disabled_skills", lambda _t: frozenset())
    loader._CACHE["srv"] = loader._Entry(
        tools=[{"name": "q", "description": "d", "schema": {"type": "object"},
                "readonly": False}],
        expire_at=_t.monotonic() + 60)
    try:
        return {s.name: s for s in loader.external_specs("t", None)}
    finally:
        loader.invalidate()


def test_flags_reach_the_toolspec(monkeypatch):
    """🔴 配置面上的两个旗标必须**真的到得了** `ToolSpec`（不是只存在配置里）。

    变异：`loader.py:579` 那两个实参去掉 ⇒ 红。
    """
    specs = _mcp_wired(monkeypatch, [{
        "id": "srv", "url": "https://mcp.example.com/mcp", "enabled": True,
        "tools": {"q": {"enabled": True, "data_egress": "none"}},
        "skills": [{"id": "a", "tool": "q", "enabled": True,
                    "replayable": True, "needs_approval": True}],
    }])
    spec = specs["mcp__srv__a__q"]
    assert spec.replayable is True and spec.needs_approval is True


def test_flags_absent_means_false_for_an_unnormalized_skill(monkeypatch):
    """喂**未经归一**的能力包（缺这两个键）⇒ False，而且**这个工具仍要挂上**。

    变异：`loader.py` 改成 `sk["replayable"]` ⇒ `KeyError` 被逐包的 `except` 吞掉
    ⇒ 这个能力包整个消失 ⇒ `specs["mcp__srv__a__q"]` KeyError ⇒ **红**。
    （那正是线上形态：一个键的拼写问题让这个空间的外部工具**静默下线**，
    线索只有一条 warning。）
    """
    # 🔴 批 15 起包的工具名单是 **`tools: [str, ...]`**（`_norm_skill_tools` 的
    # docstring 就是形状的权威）⇒ 夹具要用新形状。⚠️ **缺的仍然是
    # `replayable` / `needs_approval` 那两个旗标** —— 那才是本条用例的主题。
    # ⛔ 别改回 `tool: str`：那条路**只在 `_norm_skill` 里**被归一，而本用例
    # `normalize_skills=False` 刻意绕过它 ⇒ 老形状在这里装配不出来，
    # 于是包被静默丢掉、`specs[...]` KeyError —— 而那个红**说的不是本条的主题**。
    specs = _mcp_wired(monkeypatch, [{
        "id": "srv", "url": "https://mcp.example.com/mcp", "enabled": True,
        "tools": {"q": {"enabled": True, "data_egress": "none"}},
        "skills": [{"id": "a", "tools": ["q"], "enabled": True}],
    }], normalize_skills=False)
    spec = specs["mcp__srv__a__q"]
    assert spec.replayable is False and spec.needs_approval is False

