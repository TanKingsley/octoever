"""智能调度（agent）落库保留 —— 时间 TTL + 在途任务收拢（**批 16**）。

设计稿：`docs/archive/agent-retention-ttl-design.md`（**§5.4 是权威动作表**，§5.4.1 / §5.4.2 是两处
补丁，§6 D1~D6 是拍板记录）。本文件是那三节的实现，口径**不在**这里重新论证。

后台由 `background.py::run_agent_retention` 的**进程级**循环按日触发，
一次 tick 逐租户跑 `cleanup_tenant()`。
🔴 **⛔ 不要挂到 `crawl/scheduler.py` 或 `extraction/scheduler.py` 上** ——
那两个调度器是**逐租户**由 `tenant.py::ensure_active` 拉起的（且名字里写着各自的模块），
挂上去之后「**没开采集的租户永远不会清理 agent 数据**」，
而表现是「保留策略有时生效有时不生效」，**没有任何红灯**（设计稿 §5.3）。

## 三个动作（🔴 顺序不可换，同一次 tick 内、同一事务）

```
① 超期在途任务扫成 failed：
   🔴 只扫 paused / waiting_human（⛔ 不含 waiting_event，理由见 §5.4.1）
   且 updated_at 早于 agent_paused_max_days ⇒ failed + 人话 unfinished
   └ 连带把该任务仍 pending 的 agent_task_decisions 落成 rejected
② 按 agent_retention_days 清「**已终局**任务」的 agent_task_checkpoints
③ 按**同一** TTL 清 agent_turns + agent_conversations（先 turns 再 conversation）
```

- 🔴 **① 必须最先**：否则 ② 会看到「仍在途、但快照已超期」的行 ——
  那时要么误删、要么沉默跳过，**两条都不响**。
- 🔴 **年龄一律取 `updated_at`，⛔ 不是 `heartbeat_at`**：`paused` / `waiting_human` 下
  **没有执行体**，心跳列根本不会动（这也正是 `running_tasks()` 的判据在这里用不了的原因）。
- 🔴 **③ 里 conversations 与 turns 必须同批**（设计稿 §8.4）：
  `conversation_store.current()` 挑「当前会话」只看 `updated_at`、**与它还有没有轮次无关**
  ⇒ 只删 turns 会得到**「左栏还有一个会话，点进去是空的」** ——
  ⛔ 不是崩溃、不是报错，是**静默的数据残缺**，且看起来像「平台把我的记录弄丢了」。

## ⛔ 本批**不**碰的三样（如实写明，别当成漏了）

- **`agent_tasks` 行不入 TTL**：§5.4 的三步动作表里没有它，§8.4 也把 TTL 管的表
  枚举成 turns / conversations / checkpoints **三张** ⇒ 任务行只被 ① 改**状态**，不删行。
  ⚠️ 这与 §5.2 那句「任务行与快照第 30 天才消失」**对不上**（已如实登记，见文件末），
  以 §5.4 / §8.4 的枚举为准 —— ⛔ 别照 §5.2 那句话顺手把任务行也删了。
- **`agent_task_decisions` 不删行**：只在 ① 里被「落定」（`pending` → `rejected`）。
- **`cost_records` 也没有保留策略**，但它不是本模块的表，§8.1 已单独登记。
- 🆕 **效果评估四张表（`agent_eval_*`）同样不入 TTL**（批 12，
  `docs/archive/agent-effect-evaluation-design.md` §3.1）：**评估集是长期资产**，
  被 30 天口径清掉 = 整个评估体系归零（而 `agent_turns` 恰恰在 TTL 内，
  这正是"回放结果必须另立表"的第二条理由）。
  ⛔ **别顺手把它们挂进上面 ③ 那条清理** —— 真要清理必须**单独定口径**
  （问题：一次回放的样本是"过期就该丢"还是"要留着跟以后比"？本批没答）。

## 两条护栏（D2 拍的是「30 天**默认开**」⇒ 升级后第一次 tick 就会真的动手）

1. **首次真的动手时额外记一条 `WARNING`**（§5.5）——audit 是给人查的，
   `WARNING` 是**当天就能在日志里看见**的。⚠️ 「首次」按**进程**记（重启会重报一次），
   这是刻意的：进程重启后运维**又**该看见一次「它在删数据」。
2. **转 `failed` 与删数据分成两条独立日志** —— 一个是改状态、一个是删数据，
   混在一条里出事时说不清是哪一步。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

#: 审计里的动作名（`utils/audit_log.py` 的 `action` 列，按 `category_for_action` 分组）。
AUDIT_ACTION = "agent.retention"

#: 已记过「首次动手」WARNING 的 (租户, 种类)。进程级 —— 见模块 docstring 护栏 1。
_warned: set[tuple[str, str]] = set()


def _now() -> datetime:
    """本地 naive 时间。口径与 `task_store._now()` / `extraction/retention.py` 一致。

    ⚠️ ruff 的 `DTZ005` 在这一处豁免：列是 naive `DateTime`，写 tz-aware 会让
    MySQL 按会话时区解释同一个列 ⇒ 新旧行**不可比**（`task_store._now` docstring 详述）。
    """
    return datetime.now()  # noqa: DTZ005 本地自然日口径


def _expired_message(max_days: int, retention_days: int) -> str:
    """转 `failed` 时写进 `unfinished` 的**人话**。

    🔴 这句话**不是可选项**（设计稿 §5.2）：7 < 30 ⇒ 第 8 天回来的用户会看到一个
    `failed` 的任务，而**记录还在**。不说清他会以为「它自己坏了」。
    这是本方案对用户**唯一可见**的改动。
    """
    base = f"任务已超过 {max_days} 天未恢复，已自动结束。"
    if retention_days > 0:
        return base + f"记录保留至 {retention_days} 天。"
    return base


def _log_once(tenant_id: str, kind: str, msg: str, *args) -> None:
    """每个 `(租户, 种类)` 在本进程内**只报一次** `WARNING`（§5.5 护栏 1）。"""
    key = (tenant_id, kind)
    if key in _warned:
        return
    _warned.add(key)
    logger.warning(msg, *args)


def _settle_expired(session, tenant_id: str, max_days: int, retention_days: int) -> tuple[int, int]:
    """① 一条**批量 CAS** 收拢超期在途任务 + 连带落定待决项。返回 `(转 failed 数, 落定数)`。

    🔴 **判据必须全在 `WHERE` 里**（设计稿 §5.4.2）：⛔ 不许「先 `select()` 出来再逐条判再写」
    —— 那是 `claim_resume` 的 docstring（`task_store.py:219-222`）**点名不许抄**的形状，
    并发下清理与恢复会**两边都通过**。单条 `UPDATE` 本身就是一次覆盖整批的 CAS
    （SQL 语句原子）：一行要么「仍是那个状态、仍超期」⇒ 被翻；要么已变 ⇒ 原样不动。

    🔴 **两个条件都必须在谓词里**：`status` 去掉 ⇒ 连 `running` 都被打死；
    `updated_at` 去掉 ⇒ **刚暂停**的任务被当场打死。两条都有变异用例钉着。

    ⚠️ **代价（刻意接受）**：整批共用**同一句** `unfinished` 文案，写不进各自的天数 ——
    清理**不该**为每一行定制文案，那会把一条 `UPDATE` 变成 N 条。

    ⚠️ **⛔ 不要顺手清 `await_kind/await_ref/await_deadline`**（§5.6）：
    那三列与 `status == 'waiting_event'` **互为充要**（`task_store.py:184-185`），
    在 `paused` / `waiting_human` 上它们**本来就该是空**；去清它等于假装覆盖了那一档，
    反而掩盖了「① 的范围为什么不含 `waiting_event`」这条设计。
    """
    from ..models.agent import AgentTask as TaskModel
    from ..models.agent import AgentTaskDecision as DecisionModel
    from .task_store import CONTROL_NONE, STATUS_FAILED, STATUS_PAUSED, STATUS_WAITING_HUMAN

    cutoff = _now() - timedelta(days=max_days)
    now = _now()
    msg = _expired_message(max_days, retention_days)

    n = (
        session.query(TaskModel)
        .filter(TaskModel.tenant_id == tenant_id,
                # 🔴 只扫这两档。`waiting_event` **不在**（§5.4.1）：
                # 它自带 `agent_await_deadline_s`（默认 900 秒）的过期，躺不满 7 天 ⇒
                # 写进谓词是**死代码**，而更糟的是它会被误当成"又一处清 await 三列的地方"。
                TaskModel.status.in_((STATUS_PAUSED, STATUS_WAITING_HUMAN)),
                TaskModel.updated_at < cutoff)
        .update({"status": STATUS_FAILED,
                 "unfinished": msg,
                 "control_req": CONTROL_NONE,
                 "updated_at": now},
                synchronize_session=False)
    )
    # 待决项连带落定（§5.4.1）：谓词同样**全在 WHERE 里**。
    # 🔴 判据是「**任务已 `failed`**」而**不是"先 select 出的候选 id 集合"** ——
    # 后者有一个真实的破窗：候选行在 UPDATE 前一刻被用户恢复 ⇒ 这次 CAS 一行没改到它，
    # 我们却仍然把它的待决项 `rejected` 掉 ⇒ **把用户刚接回去的任务废掉**。
    # 而 `status == FAILED` 这个判据在 CAS 下**天然安全**：被恢复的任务是 `running`、
    # 还在等的任务还是 `waiting_human` ⇒ 两者都不在这个集合里。
    # 🔴 因此它也顺带收拢了**早先几轮** `failed` 掉的同类残留（用户点过终止、启动对账
    # 收敛过的）—— 那些同样是 §5.4.1 点名要避免的"让 trace 替一个矛盾作证"的形状，
    # ⛔ 不是误伤：一个 `failed` 的任务下面挂着"待你批准"，任何时刻都是自相矛盾的。
    # 🔴 `decided_by` 填 `"system"` **⛔ 不是空串** —— 空串正是"还没人决"的形状
    # （`models/agent.py` 的列默认值），填空串等于把已决项伪装成未决。
    settled = (
        session.query(DecisionModel)
        .filter(DecisionModel.tenant_id == tenant_id,
                DecisionModel.status == "pending",
                DecisionModel.task_id.in_(
                    session.query(TaskModel.id).filter(
                        TaskModel.tenant_id == tenant_id,
                        TaskModel.status == STATUS_FAILED)))
        .update({"status": "rejected", "decided_by": "system", "decided_at": now},
                synchronize_session=False)
    )
    return int(n), int(settled or 0)


def _purge_terminal(session, tenant_id: str, retention_days: int) -> dict:
    """②③ 清已终局任务的快照 + 超期轮次与会话。返回三张表的删除数（均取 `rowcount`）。

    🔴 **② 的年龄基准是快照自己的 `created_at`，⛔ 不是任务的 `updated_at`** ——
    这一条是实现时**必须**定的，因为①会把被收拢那行的 `updated_at` 写成"此刻"（§5.4.2 的 CAS 形状）：

    - 若 ② 也按 `任务.updated_at < cutoff` 过滤 ⇒ ①刚转出来的行**当场就不满足年龄**，
      于是「① 必须在 ② 之前」这条被点名的次序在本实现里**永远不会被观察到**
      ⇒ 那条纪律变成一句不可测的空话，将来谁把它调换也没人发现。
    - 快照的 `created_at` 是它**最后一次被写入**的时刻，①不碰它 ⇒ 次序立刻有了实际效果：
      **先 ①**：任务已是 `failed` ⇒ 落进 `terminal_ids` ⇒ 超期快照被清；
      **先 ②**：任务仍是 `paused` ⇒ 不在 `terminal_ids` 里 ⇒ 静默跳过（§5.4 说的那种「不响」）。

    ⚠️ 代价（接受）：一条**躺了 60 天**才被 ① 收拢的任务，其快照在本轮就会被清
    （`created_at` 早就超期）。这是对的 —— 任务已经 `failed`、再也恢复不了，
    那份"永不过期的全文副本"正是 §1.3 描述的问题本身。

    🔴 **③ 的两条基准则天然自洽**：轮次取 `created_at`、会话取 `updated_at`，
    而会话的 `updated_at` 不早于它最后一条轮次的 `created_at`
    ⇒ 「会话超期」蕴含「它的轮次全都超期」，不会留下**空壳会话**（§8.4 那条）。
    """
    from ..models.agent import AgentConversation as ConvModel
    from ..models.agent import AgentTask as TaskModel
    from ..models.agent import AgentTaskCheckpoint as CpModel
    from ..models.agent import AgentTurn as TurnModel
    from .task_store import TERMINAL_STATUSES

    cutoff = _now() - timedelta(days=retention_days)

    # ② 已终局任务**且快照自身超期**（🔴 `status` 在谓词里 ⇒ 在途任务的快照**绝不**被删到）
    terminal_ids = session.query(TaskModel.id).filter(
        TaskModel.tenant_id == tenant_id,
        TaskModel.status.in_(tuple(TERMINAL_STATUSES)),
    )
    cps = session.query(CpModel).filter(
        CpModel.tenant_id == tenant_id,
        CpModel.task_id.in_(terminal_ids),
        CpModel.created_at < cutoff,
    ).delete(synchronize_session=False)

    # ③ 先 turns 再 conversation，**同一事务**（§8.4 那条静默残缺）
    turns = session.query(TurnModel).filter(
        TurnModel.tenant_id == tenant_id,
        TurnModel.created_at < cutoff,
    ).delete(synchronize_session=False)

    # 🔴 **会话 id 必须在删行之前取出来**（附件设计稿 §6.2 第 2 条）：附件是**另一张表**，
    # 删完会话就再也问不出"刚才删的是哪几条"了。谓词与下面那条 `DELETE` **必须逐字相同**
    # —— 差一个字就会漏掉几条会话的附件（留在磁盘 + 留在表里），而**没有任何红灯**。
    gone_convs = [
        str(r[0]) for r in session.query(ConvModel.id).filter(
            ConvModel.tenant_id == tenant_id,
            ConvModel.updated_at < cutoff,
        ).all()
    ]
    convs = session.query(ConvModel).filter(
        ConvModel.tenant_id == tenant_id,
        ConvModel.updated_at < cutoff,
    ).delete(synchronize_session=False)

    return {"checkpoints": int(cps or 0), "turns": int(turns or 0),
            "conversations": int(convs or 0),
            # ⚠️ 带下划线 = **本函数内部用**，`cleanup_tenant` 会在写日志/审计前 pop 掉
            # （它是一个 id 列表，混进 `any(out.values())` 与审计文案里都是噪音）。
            "_gone_conversations": gone_convs}


def _purge_attachments(tenant_id: str, conversation_ids: list) -> int:
    """把 TTL 刚删掉的那批会话名下的附件也清掉（行 + 目录）。返回删掉的行数。绝不外抛。

    🔴 **这是附件设计稿 §6.2 第 2 条在 TTL 这条腿上的落点**，⛔ 不是"顺手多删一样"
    —— 不接这一句，附件就是**唯一一张不入 TTL 的 agent 表**：会话 30 天后没了，
    它的附件行与**磁盘字节**永远留着（`conversation_store.delete()` 覆盖不到这条腿）。

    ⚠️ 被调方（`attachments.purge_for_conversations`）自己**绝不外抛**、且**先表后文件**
    ⇒ 这里不判异常、不重试、不记 warning（它自己记）。失败时的残留是"表在文件在、
    会话没了"的孤儿行，属**已登记的已知残留**（见 `agent/attachments.py` 顶部）。
    """
    from .attachments import purge_for_conversations

    return purge_for_conversations(tenant_id, conversation_ids)


def cleanup_tenant(tenant_id: str, *, retention_days: int, paused_max_days: int) -> dict:
    """对一个租户跑一次完整清理。**测试直调入口**（`background` 只负责遍历租户）。

    返回 `{"expired", "decisions", "checkpoints", "turns", "conversations", "attachments"}`。

    🔴 **两个键各自独立地「关」**（§5.1）：`0` 是合法值，**必须真的关得掉** ⇒
    判据是 `int(x) > 0`，⛔ **绝不写 `days or 30`**（`config.py` 里 `crawl_attach_ttl_days`
    那段的教训：`or` 兜底会让「我明明关了清理」与「它在删我的数据」之间**没有红灯**）。
    """
    do_expire = int(paused_max_days or 0) > 0
    do_purge = int(retention_days or 0) > 0
    out = {"expired": 0, "decisions": 0, "checkpoints": 0, "turns": 0,
           "conversations": 0, "attachments": 0}
    # ⚠️ 在 `try` **之前**声明：只开 `do_expire` 不开 `do_purge` 时（§5.1 两个键各自
    # 独立地关）下面那条 `gone = ...` 根本不会跑到，⛔ 别把声明写在里面。
    gone: list = []
    if not do_expire and not do_purge:
        return out

    from ..models.base import get_meta_session

    session = get_meta_session()
    try:
        # 🔴 ① 在 ②③ **之前**，同一事务（同一个 session 看得见 ① 的未提交改动）
        if do_expire:
            out["expired"], out["decisions"] = _settle_expired(
                session, tenant_id, int(paused_max_days),
                int(retention_days) if do_purge else 0)
        if do_purge:
            part = _purge_terminal(session, tenant_id, int(retention_days))
            gone = part.pop("_gone_conversations", [])
            out.update(part)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    # 🔴 **附件在事务之外清**（附件设计稿 §6.2 第 2 条），与 `conversation_store.delete()`
    # 那条级联**同一条纪律、另一个调用点**：TTL 这条腿**绕过 store** 直接 `DELETE FROM
    # agent_conversations` ⇒ 光在 store 里挂一次必然漏掉这里（而漏掉的表现是
    # "左栏那条会话早没了、文件板块里它还挂着几份文件"——没有红灯）。
    # ⚠️ 挪到 `session.close()` 之后是**刻意的**：被调方删的是**表和文件两样**，
    # 文件那半截本来就不在事务里；混进事务只会让它看起来能回滚，而它不能。
    # ⚠️ 被调方绝不外抛（同记忆摘来源），所以这一段不需要 try。
    if gone:
        out["attachments"] = _purge_attachments(tenant_id, gone)

    # ── 两条**独立**的日志（§5.5 护栏 2）：改状态与删数据绝不混进同一条 ──
    if out["expired"]:
        logger.info("[agent-retention] 收拢超期在途任务：tenant=%s days=%s tasks=%s decisions=%s",
                    tenant_id, int(paused_max_days), out["expired"], out["decisions"])
        _log_once(tenant_id, "expire",
                  "[agent-retention] 🔴 首次把超期在途任务扫成 failed：tenant=%s"
                  "（阈值 %s 天；本次 %s 条，连带落定待决项 %s 条）",
                  tenant_id, int(paused_max_days), out["expired"], out["decisions"])
    if (out["checkpoints"] or out["turns"] or out["conversations"]
            or out["attachments"]):
        logger.info("[agent-retention] 删除已终局任务数据：tenant=%s days=%s %s",
                    tenant_id, int(retention_days),
                    {k: out[k] for k in ("checkpoints", "turns", "conversations",
                                         "attachments")})
        _log_once(tenant_id, "purge",
                  "[agent-retention] 🔴 首次删除超期落库数据：tenant=%s（TTL %s 天；"
                  "快照 %s / 轮次 %s / 会话 %s / 附件 %s）",
                  tenant_id, int(retention_days), out["checkpoints"],
                  out["turns"], out["conversations"], out["attachments"])

    if any(out.values()):
        _write_audit(tenant_id, retention_days, paused_max_days, out)
    return out


def _write_audit(tenant_id: str, retention_days: int, paused_max_days: int, out: dict) -> None:
    """每次**真的动了手**记一行 audit（§5.6）。

    ⇒ 否则「上周还有的记录今天没了」没有任何查证途径。
    ⚠️ 连带面：① 的条数取 `UPDATE` 的 `rowcount`，⛔ 不是「选出来几行」——
    这两者在 CAS 下**必须不同**（有行在语句执行前一刻被用户改掉了），
    记成后者会让 audit 比事实多，而那正是排障时唯一的对照物。

    🔴 审计是**租户级**的（`log()` 读 `_current_tenant` contextvar，缺上下文**静默回退
    `default`**）⇒ 后台循环里必须显式设上下文，否则所有租户的清理记录都会落进 `default`
    的审计里 —— 静默、且看起来「就是没记」。
    """
    from ..utils.audit_log import audit, set_tenant_context

    try:
        set_tenant_context(tenant_id)
        audit(
            user="system",
            action=AUDIT_ACTION,
            detail=(f"落库保留清理：TTL={retention_days} 天 / 在途阈值={paused_max_days} 天；"
                    f"转 failed {out['expired']} · 落定待决 {out['decisions']} · "
                    f"删快照 {out['checkpoints']} · 删轮次 {out['turns']} · "
                    f"删会话 {out['conversations']} · 删附件 {out.get('attachments', 0)}"),
        )
    except Exception as e:  # noqa: BLE001 审计写失败不该让清理回滚（清理已经提交了）
        logger.warning("[agent-retention] 审计写入失败：tenant=%s err=%s", tenant_id, e)
    finally:
        set_tenant_context(None)
