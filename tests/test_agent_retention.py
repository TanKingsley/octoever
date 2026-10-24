"""智能调度落库保留 / TTL（**批 16**，`agent/retention.py`）。

设计稿：`docs/archive/agent-retention-ttl-design.md` §5.4（权威动作表）/ §5.4.1（① 的范围只两档）/
§5.4.2（① 是一条批量 CAS）/ §5.6（实现纪律）。

🔴 本文件守的是**一条会静默删数据的规则**：删错了没有红灯，症状是几天后才出现的
「任务报快照损坏」或「左栏还有会话、点进去是空的」。所以每条判据都配一条变异，
**没红的用例是空用例**（本仓铁律）。

⚠️ 设计稿 §7 点名要覆盖的「排序键含 `id`」**在本实现里没有对应用例** ——
理由是它**不适用**：`(created_at, id)` 那条纪律（`agent/prompt_history.py::_trim` 的教训）
是为了给「取最旧的 N 条」定一个**确定的全序**；本模块从不取"最旧的 N 条"，
它按 `cutoff` 一刀切（`< cutoff` 是布尔谓词，同秒的行要么都超期、要么都不超期）。
⇒ ⛔ 别为了对齐设计稿而补一条测不到东西的用例。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from octoever.agent import retention

TENANT = "default"


# ═══════════════════════════════════════════════════════════
#  播种/读取辅助 —— 直接落库（要控的是 `status` 与 `updated_at` 的任意组合）
# ═══════════════════════════════════════════════════════════

def _ago(days: float) -> datetime:
    """`days` 天前的**本地 naive** 时间 —— 与 `retention._now()` 同一个口径。

    ⚠️ ruff 的 `DTZ005` 只在这一处豁免：被测的列是 naive `DateTime`，
    传 tz-aware 会让比较在一个基准上、写入在另一个基准上（见 `retention._now`）。
    """
    return datetime.now() - timedelta(days=days)  # noqa: DTZ005 本地自然日口径


def _seed_task(status: str, *, age_days: float, tenant_id: str = TENANT,
               username: str = "u1") -> str:
    from octoever.models.agent import AgentTask
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        row = AgentTask(
            id=uuid.uuid4().hex[:12],
            tenant_id=tenant_id,
            username=username,
            conversation_id=uuid.uuid4().hex[:12],
            question="q", answer="", status=status, control_req="",
            created_at=_ago(age_days),
            updated_at=_ago(age_days),
        )
        session.add(row)
        session.commit()
        return row.id
    finally:
        session.close()


def _seed_checkpoint(task_id: str, *, age_days: float = 0.0,
                     tenant_id: str = TENANT) -> None:
    """落一条快照。⚠️ `age_days` 是**快照自己的 `created_at`** ——
    ② 的年龄基准就是它（⛔ 不是任务的 `updated_at`，理由见 `retention._purge_terminal`）。"""
    from octoever.models.agent import AgentTaskCheckpoint
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        session.add(AgentTaskCheckpoint(
            id=uuid.uuid4().hex[:12], tenant_id=tenant_id, task_id=task_id,
            payload={"messages": []},
            created_at=_ago(age_days),
        ))
        session.commit()
    finally:
        session.close()


def _seed_decision(task_id: str, *, status: str = "pending",
                   tenant_id: str = TENANT) -> str:
    from octoever.models.agent import AgentTaskDecision
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        row = AgentTaskDecision(
            id=uuid.uuid4().hex[:12], tenant_id=tenant_id, task_id=task_id,
            grant_id="g", tool="t", args={}, status=status, decided_by="",
            created_at=_ago(0),
        )
        session.add(row)
        session.commit()
        return row.id
    finally:
        session.close()


def _seed_conversation(*, age_days: float, with_turn: bool = True,
                       tenant_id: str = TENANT) -> tuple[str, str | None]:
    """落一条会话（+可选一条轮次），两者**同龄**。返回 `(conversation_id, turn_id | None)`。"""
    from octoever.models.agent import AgentConversation, AgentTurn
    from octoever.models.base import get_meta_session

    conv_id = uuid.uuid4().hex[:12]
    old = _ago(age_days)
    session = get_meta_session()
    try:
        session.add(AgentConversation(
            id=conv_id, tenant_id=tenant_id, username="u1", title="t", seq=1,
            created_at=old, updated_at=old,
        ))
        turn_id = None
        if with_turn:
            turn_id = uuid.uuid4().hex[:12]
            session.add(AgentTurn(
                id=turn_id, tenant_id=tenant_id, conversation_id=conv_id, seq=1,
                question="q", answer="a", created_at=old,
            ))
        session.commit()
        return conv_id, turn_id
    finally:
        session.close()


def _get_task(task_id: str):
    from octoever.models.agent import AgentTask
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        return session.query(AgentTask).filter(AgentTask.id == task_id).first()
    finally:
        session.close()


def _count(model_name: str, **filters) -> int:
    from octoever.models import agent as m
    from octoever.models.base import get_meta_session

    model = getattr(m, model_name)
    session = get_meta_session()
    try:
        q = session.query(model)
        for col, val in filters.items():
            q = q.filter(getattr(model, col) == val)
        return q.count()
    finally:
        session.close()


# ═══════════════════════════════════════════════════════════
# 1. `0` = 关，且**必须真的关得掉**（§5.1 · config.py 的 `or` 教训）
# ═══════════════════════════════════════════════════════════

def test_zero_disables_both_gates():
    """两个键都是 `0` ⇒ **一个字节都不动**（哪怕行已经超期到离谱）。

    变异：把 `cleanup_tenant` 的两处 `int(x or 0) > 0` 改成 `x or 30` / `x or 7`
    （也就是"用 `or` 兜底"那种写法）⇒ 本用例变红
    —— 这正是 `config.py` 里 `crawl_attach_ttl_days` 那段注释的教训：
    「我明明关了清理」与「它在删我的数据」之间**没有红灯**。
    """
    tid = _seed_task("paused", age_days=365)
    _seed_checkpoint(tid, age_days=365)
    _seed_conversation(age_days=365)

    out = retention.cleanup_tenant(TENANT, retention_days=0, paused_max_days=0)

    # 🔴 这条是**逐字全等**断言（本仓少见，这里刻意留着）：它顺手把"返回值长什么样"
    # 钉死 —— 将来往 `out` 里加键必须**显式改这一行**，不会悄悄溜过去。
    # ⚠️ `attachments` 是 A1b 加的（会话附件随 TTL 走，见 `agent/attachments.py` §6.2 第 2 条）。
    assert out == {"expired": 0, "decisions": 0, "checkpoints": 0,
                   "turns": 0, "conversations": 0, "attachments": 0}
    assert _get_task(tid).status == "paused"          # ① 没跑
    assert _count("AgentTaskCheckpoint", tenant_id=TENANT) == 1   # ② 没跑
    assert _count("AgentConversation", tenant_id=TENANT) == 1     # ③ 没跑


def test_gates_are_independent():
    """两个键**各自独立**：关掉在途收拢（0）不影响 TTL 清理，反之亦然。

    ⚠️ 两半各用一个**独立租户** —— 同一租户里先跑的那半会留下"仍是 `paused`"的行，
    后一半会顺手把它也收拢，断言就变成了在数"两半加起来的条数"。

    变异：把两处判断合成一个 `if`（例如"任一为 0 就整个跳过"）⇒ 本用例变红。
    """
    # paused_max_days=0 ⇒ ① 不动，但 ③ 照常
    tid = _seed_task("paused", age_days=365, tenant_id="t-a")
    _seed_conversation(age_days=365, tenant_id="t-a")
    out = retention.cleanup_tenant("t-a", retention_days=30, paused_max_days=0)
    assert out["expired"] == 0
    assert _get_task(tid).status == "paused"
    assert out["conversations"] == 1

    # retention_days=0 ⇒ ②③ 不动，但 ① 照常
    tid2 = _seed_task("paused", age_days=365, tenant_id="t-b")
    out2 = retention.cleanup_tenant("t-b", retention_days=0, paused_max_days=7)
    assert out2["expired"] == 1
    assert _get_task(tid2).status == "failed"
    assert out2["conversations"] == 0


# ═══════════════════════════════════════════════════════════
# 2. ① 的谓词：`status` 与 `updated_at` **两个条件缺一不可**（§5.4.2）
# ═══════════════════════════════════════════════════════════

def test_expire_requires_status_in_predicate():
    """一条**超期到离谱**的 `running` 任务**绝不**被 ① 打死。

    变异：把 `TaskModel.status.in_((PAUSED, WAITING_HUMAN))` 从谓词里去掉
    ⇒ 正在跑的任务被当场打死（"抢占"，`abandon_unclaimed` docstring 点名的那种灾难）⇒ 变红。
    """
    tid = _seed_task("running", age_days=365)
    retention.cleanup_tenant(TENANT, retention_days=0, paused_max_days=7)
    assert _get_task(tid).status == "running"


def test_expire_requires_age_in_predicate():
    """一条**刚暂停**的任务**绝不**被 ① 打死（这就是 §5.2 那句"7 天"的意义）。

    变异：把 `TaskModel.updated_at < cutoff` 从谓词里去掉 ⇒ 用户一点暂停就立刻 `failed` ⇒ 变红。
    """
    tid = _seed_task("paused", age_days=0)
    retention.cleanup_tenant(TENANT, retention_days=0, paused_max_days=7)
    assert _get_task(tid).status == "paused"


def test_waiting_event_is_not_swept():
    """🔴 `waiting_event` **不在** ① 的谓词里（§5.4.1）。

    它自带 `agent_await_deadline_s`（默认 900 秒）的过期 ⇒ 躺不满 7 天；
    写进谓词是**死代码**，而更糟的是它会变成"又一处该清 `await_*` 三列的地方"
    （那三列与 `status == 'waiting_event'` 互为充要，`task_store.py:184-185`）。

    变异：往 `status.in_(...)` 里加上 `STATUS_WAITING_EVENT` ⇒ 本用例变红。
    """
    tid = _seed_task("waiting_event", age_days=365)
    retention.cleanup_tenant(TENANT, retention_days=0, paused_max_days=7)
    assert _get_task(tid).status == "waiting_event"


def test_swept_task_keeps_await_columns_untouched():
    """① 只清 `control_req`，**⛔ 不碰 `await_kind/await_ref/await_deadline`**（§5.6）。

    `paused` 上那三列本来就该是空的；去清它等于假装覆盖了 `waiting_event` 那一档。
    变异：往 ① 的 `update({...})` 里加 `"await_kind": ""` 等三列 ⇒ 本用例变红。
    """
    from octoever.models.agent import AgentTask
    from octoever.models.base import get_meta_session

    tid = _seed_task("paused", age_days=30)
    session = get_meta_session()
    try:  # 刻意造出"不该有"的脏值，看清理**会不会**顺手抹掉它
        session.query(AgentTask).filter(AgentTask.id == tid).update(
            {"await_kind": "crawl_run", "await_ref": "r1", "control_req": "pause"},
            synchronize_session=False)
        session.commit()
    finally:
        session.close()

    retention.cleanup_tenant(TENANT, retention_days=0, paused_max_days=7)

    row = _get_task(tid)
    assert row.status == "failed"
    assert row.control_req == ""            # ✅ 控制信道归零（`request_control:194` 同款）
    assert row.await_kind == "crawl_run"    # 🔴 不动 —— 见上
    assert row.await_ref == "r1"


# ═══════════════════════════════════════════════════════════
# 3. ① 的人话文案 + 连带落定待决项（§5.2 / §5.4.1）
# ═══════════════════════════════════════════════════════════

def test_expired_task_gets_human_readable_reason():
    """转 `failed` **必须**写一句人话 —— 这是本方案对用户唯一可见的改动（§5.2）。

    7 < 30 ⇒ 第 8 天回来的用户会看到 `failed` 而记录还在；不说清他会以为"它自己坏了"。

    变异：让 `_settle_expired` 写 `unfinished=""`（或改掉 `_expired_message`）⇒ 变红。
    """
    tid = _seed_task("paused", age_days=30)
    retention.cleanup_tenant(TENANT, retention_days=30, paused_max_days=7)

    msg = _get_task(tid).unfinished
    assert "7 天未恢复" in msg
    assert "30 天" in msg          # 可查窗口也如实写出来
    assert "自动结束" in msg


def test_reason_omits_retention_when_ttl_off():
    """TTL 关掉时那句"记录保留至 N 天"**必须消失** —— 否则是一句谎话。

    变异：让 `_expired_message` 无视 `retention_days` 永远带上后半句 ⇒ 变红。
    """
    tid = _seed_task("paused", age_days=30)
    retention.cleanup_tenant(TENANT, retention_days=0, paused_max_days=7)
    msg = _get_task(tid).unfinished
    assert "7 天未恢复" in msg
    assert "保留" not in msg


def test_pending_decision_settled_to_rejected_by_system():
    """`waiting_human` 被收拢时，它名下 **pending 的决定同批落成 `rejected`**（§5.4.1）。

    🔴 `decided_by` 必须是 `"system"`，**⛔ 不是空串** —— 空串正是"还没人决"的形状
    （列默认值），填空串等于把已决项伪装成未决 ⇒ 用户点「批准」会拿到 `resumed:false`
    而不是那句清楚的 409「该待决项已经决过了」。

    变异：① 去掉落定那段 ⇒ `status` 仍是 `pending`；② 把 `decided_by` 改成 `""` ⇒ 变红。
    """
    from octoever.models.agent import AgentTaskDecision
    from octoever.models.base import get_meta_session

    tid = _seed_task("waiting_human", age_days=30)
    did = _seed_decision(tid)
    # 另一条**已决**的决定：不该被改写
    did_done = _seed_decision(tid, status="approved")

    out = retention.cleanup_tenant(TENANT, retention_days=0, paused_max_days=7)
    assert out["expired"] == 1
    assert out["decisions"] == 1

    session = get_meta_session()
    try:
        settled = session.query(AgentTaskDecision).filter(AgentTaskDecision.id == did).first()
        untouched = session.query(AgentTaskDecision).filter(
            AgentTaskDecision.id == did_done).first()
    finally:
        session.close()
    assert settled.status == "rejected"
    assert settled.decided_by == "system"
    assert settled.decided_at is not None
    assert untouched.status == "approved"      # 已决项原样不动


def test_settle_skips_task_that_was_resumed_meanwhile():
    """🔴 落定待决项的谓词**不含"刚恢复了的那条任务"**（§5.4.2 那个破窗）。

    构造：一个**没有超期**的 `waiting_human` 任务（`updated_at` 是刚才）挂着一条 pending 决定。
    ⇒ ① 一行都没收拢（`expired == 0`），那条决定**必须原样是 `pending`** ——
    否则就是"把用户刚接回去的任务的待决项废掉"。

    变异：把落定那段的谓词从"任务已 `failed`"改成"先 select 出候选 id 再 in_"
    （那会连**还在等**的任务一起匹配）⇒ 变红。
    """
    from octoever.models.agent import AgentTaskDecision
    from octoever.models.base import get_meta_session

    tid = _seed_task("waiting_human", age_days=0)   # 没超期
    did = _seed_decision(tid)

    out = retention.cleanup_tenant(TENANT, retention_days=0, paused_max_days=7)
    assert out["expired"] == 0
    assert out["decisions"] == 0
    session = get_meta_session()
    try:
        assert session.query(AgentTaskDecision).filter(
            AgentTaskDecision.id == did).first().status == "pending"
    finally:
        session.close()


def test_stale_pending_decision_of_already_failed_task_is_settled():
    """早先几轮就已经 `failed` 的任务（用户点过终止 / 启动对账收敛过的）名下的
    **残留 pending 决定**，同样被落定 —— §5.4.1 的理由与"本轮刚收拢的"完全一样：
    **别让 trace 替一个矛盾作证**（一个 `failed` 的任务下面挂着"待你批准"）。

    变异：把落定谓词收窄成"只认本轮 `UPDATE` 到的那批"（例如把 `n` 对应的 id 集合
    塞进 `in_`，或退回 `unfinished == msg` 那种只认本轮文案的写法）⇒ 本用例变红。
    """
    from octoever.models.agent import AgentTaskDecision
    from octoever.models.base import get_meta_session

    # 一条 60 天前就被终止的任务（`failed`），挂一条从未落定的 pending 决定
    tid = _seed_task("failed", age_days=60)
    did = _seed_decision(tid)

    out = retention.cleanup_tenant(TENANT, retention_days=0, paused_max_days=7)
    assert out["expired"] == 0          # 本轮没有任何在途任务被收拢
    assert out["decisions"] == 1        # 但那条残留仍被落定

    session = get_meta_session()
    try:
        assert session.query(AgentTaskDecision).filter(
            AgentTaskDecision.id == did).first().status == "rejected"
    finally:
        session.close()


def test_expire_is_a_bulk_cas_not_read_then_write():
    """🔴 ① 必须是一条**批量 `UPDATE`**，⛔ 不是"先 `select()` 出来、逐条判、再写"（§5.4.2）。

    为什么押在源码上而不是行为上：那是个**并发**纪律（`claim_resume` 的 docstring
    点名不许抄的那种写法，在并发下清理与恢复会**两边都通过**），而本仓的用例在
    单进程内存库上跑，**并发窗口观测不到** —— 写一条"看起来在测并发"的用例只会是假绿。
    ⇒ 押源码：这条判据**能**被"改成先查再写"打红（那一定要 `.all()` / `.first()`）。

    变异：把 ① 改成 `rows = session.query(TaskModel).filter(...).all()` 再 `for r in rows: r.status = ...`
    ⇒ 变红。（这是本仓取证纪律的常规做法，先例：`test_agent_stats.py` 扫 `loop.py` 源码。）
    """
    import inspect

    src = inspect.getsource(retention._settle_expired)
    body = src.split('"""', 2)[-1]           # 去掉 docstring，只留代码
    assert ".update(" in body, "① 必须是一条批量 UPDATE（CAS）"
    assert ".all()" not in body and ".first()" not in body, (
        "① 不许把行先 select 出来 —— 判据必须全在 WHERE 里（§5.4.2）")


# ═══════════════════════════════════════════════════════════
# 4. ② 只清**已终局**任务的快照；① 必须跑在 ② 之前
# ═══════════════════════════════════════════════════════════

def test_paused_checkpoint_survives_when_expiry_is_off():
    """在途任务的快照**绝不**被 ② 清掉（那是它唯一还能恢复的理由）。

    变异：把 ② 里的 `TaskModel.status.in_(TERMINAL_STATUSES)` 去掉（改成"所有超期任务"）
    ⇒ 本用例变红。
    """
    tid = _seed_task("paused", age_days=365)
    _seed_checkpoint(tid, age_days=365)
    out = retention.cleanup_tenant(TENANT, retention_days=30, paused_max_days=0)
    assert out["checkpoints"] == 0
    assert _count("AgentTaskCheckpoint", tenant_id=TENANT) == 1


def test_expire_runs_before_purge_in_same_tick():
    """🔴 **同一次 tick 内 ① 必须先于 ②**（§5.4）。

    一条既超期（>7 天）又老（>30 天）的 `paused` 任务：跑完这一轮之后，
    它既是 `failed`、快照也**已经**被清掉。倘若 ② 先跑，任务那时仍是 `paused`
    ⇒ 不在 `terminal_ids` 里 ⇒ **静默跳过**（§5.4 说的那种「不响」）⇒ 快照留到下一轮。

    🔴 本用例是「① 在 ② 之前」这条纪律**唯一**的观测点：它成立的前提是
    ② 的年龄基准取**快照自己的 `created_at`**（⛔ 不是任务的 `updated_at` ——
    ① 会把那一列写成"此刻"，那么两条次序都得不到同一个结果，纪律就不可测了）。

    变异：把 `cleanup_tenant` 里 `_purge_terminal` 提到 `_settle_expired` 之前 ⇒ 变红。
    """
    tid = _seed_task("paused", age_days=40)
    _seed_checkpoint(tid, age_days=40)

    out = retention.cleanup_tenant(TENANT, retention_days=30, paused_max_days=7)

    assert _get_task(tid).status == "failed"
    assert out["expired"] == 1
    assert out["checkpoints"] == 1
    assert _count("AgentTaskCheckpoint", task_id=tid) == 0


def test_completed_task_checkpoint_purged_at_ttl():
    """已终局且超期的任务，其快照按 TTL 清掉；未超期的**留着**。"""
    old = _seed_task("completed", age_days=40)
    _seed_checkpoint(old, age_days=40)
    fresh = _seed_task("completed", age_days=1)
    _seed_checkpoint(fresh, age_days=1)

    out = retention.cleanup_tenant(TENANT, retention_days=30, paused_max_days=0)

    assert out["checkpoints"] == 1
    assert _count("AgentTaskCheckpoint", task_id=old) == 0
    assert _count("AgentTaskCheckpoint", task_id=fresh) == 1


def test_task_rows_are_not_deleted():
    """🔴 **本批不删 `agent_tasks` 行** —— ① 只改状态。

    §5.4 的三步动作表里没有它，§8.4 也把 TTL 管的表枚举成 turns / conversations /
    checkpoints **三张**。⚠️ 这与 §5.2 那句「任务行与快照第 30 天才消失」**对不上**，
    已如实报给用户；此处以 §5.4/§8.4 为准。

    变异：在 `_purge_terminal` 里加一句删 `TaskModel` ⇒ 本用例变红。
    """
    tid = _seed_task("completed", age_days=365)
    retention.cleanup_tenant(TENANT, retention_days=30, paused_max_days=7)
    assert _get_task(tid) is not None


# ═══════════════════════════════════════════════════════════
# 5. ③ 轮次与会话**同批**（§8.4 那条静默残缺）
# ═══════════════════════════════════════════════════════════

def test_conversation_and_turns_deleted_together():
    """🔴 只删 turns 不删 conversation = **「左栏还有一个会话，点进去是空的」**。

    `conversation_store.current()` 挑"当前会话"只看 `updated_at`、**与它还有没有轮次无关**。

    变异：删掉 `_purge_terminal` 里删 `ConvModel` 那一段 ⇒ `conversations` 会是 0
    而 turns 已删 ⇒ 变红。（反向的变异——只删 conversation 不删 turns——同样变红。）
    """
    conv_id, turn_id = _seed_conversation(age_days=40)

    out = retention.cleanup_tenant(TENANT, retention_days=30, paused_max_days=0)

    assert out["turns"] == 1
    assert out["conversations"] == 1
    assert _count("AgentTurn", id=turn_id) == 0
    assert _count("AgentConversation", id=conv_id) == 0
    assert _count("AgentConversation") == 0     # 不留空壳


def test_recent_conversation_survives():
    """没超期的会话与轮次**一个都不动**。"""
    _seed_conversation(age_days=1)
    out = retention.cleanup_tenant(TENANT, retention_days=30, paused_max_days=7)
    assert out["turns"] == 0 and out["conversations"] == 0
    assert _count("AgentConversation") == 1
    assert _count("AgentTurn") == 1


# ═══════════════════════════════════════════════════════════
# 6. 进程级循环的形态（`background.run_agent_retention`）
# ═══════════════════════════════════════════════════════════

def test_run_agent_retention_disabled_returns_immediately():
    """总开关关掉 ⇒ **连循环都不进**（仿 `api_key_patrol_enabled`）。

    变异：把那个 `if not settings.agent_retention_enabled: return` 去掉 ⇒ 本用例
    会在 `await` 上永不返回（用例超时）⇒ 红。
    """
    import asyncio

    from octoever.background import run_agent_retention
    from octoever.config import settings

    old = settings.agent_retention_enabled
    settings.agent_retention_enabled = False
    try:
        asyncio.run(asyncio.wait_for(run_agent_retention(asyncio.Event()), timeout=5))
    finally:
        settings.agent_retention_enabled = old


def test_agent_retention_once_iterates_active_tenants(monkeypatch):
    """背景循环**逐租户**跑 —— 这是它没挂租户调度器的原因（§5.3）。

    变异：把租户遍历去掉（只跑 `default`）⇒ 本用例变红。

    ⚠️ 用 monkeypatch 换掉 `cleanup_tenant`，**不真清库**：本用例要钉的是"遍历"，
    不是"清理"（那是上面那些用例的事）。
    """
    import asyncio

    from octoever import background
    from octoever.tenant import get_tenant_registry

    seen: list[str] = []

    class _Reg:
        def iter_active(self):
            return ["t1", "t2"]

    monkeypatch.setattr(background, "_agent_retention_once", background._agent_retention_once)
    monkeypatch.setattr("octoever.agent.retention.cleanup_tenant",
                        lambda tid, **kw: seen.append(tid))
    monkeypatch.setattr(get_tenant_registry.__module__ + ".get_tenant_registry",
                        lambda: _Reg())
    asyncio.run(background._agent_retention_once())

    assert seen == ["t1", "t2"]
