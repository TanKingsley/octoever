"""阶段 2 任务的持久化 —— 读写的**唯一入口**。

## 这里是「多副本」这件事的落点，不是风格问题

控制信号（暂停 / 终止）**只能**通过 `agent_tasks.control_req` 这一列传递，执行体在
循环的四个边界轮询它。本仓已有一处反例：`crawl/runner.py::request_signal` 用**进程内**
`asyncio.Event`，拿不到就 409「多副本部署暂不支持跨进程收手」
（`crawl/routes.py:1931-1948`）——`docs/deploy.md` 也因此写着「请勿扩多副本」。
agent 任务明确要求支持多副本 ⇒ ⛔ **绝不要在这里加进程内的加速通道**
（`asyncio.Event` / 内存标志 / 全局字典）：那会让另一半副本永远看不到这条请求，
而失败形态是**静默的** —— 用户点了暂停，任务照跑，界面显示「已暂停」。

## 🔴 作用域内置在这个类里，不在调用方

构造时收 `tenant_id` + `username`，**每个查询自带这两个条件**（照
`conversation_store.py::AgentConversationStore` 那一套）。`task_id` 从**客户端**来，
若「先按 id 取出来、再比对归属」，别人的行已经被读进进程了。

取不到返回 `None` / 空列表，由调用方翻译成 **404**（不是 403 —— 沿用
`api/routes_alerts.py:_require_rule_in_scope` 的成文教义：**「不存在」与「不归你」
在调用方看来必须是同一件事**，403 等于承认这条 id 存在）。

## 🔴 状态迁移一律用 `WHERE` 里的 CAS，不用「先读再判再写」

`UPDATE … WHERE id=:id AND status='paused'` 的 `rowcount` 才是判据。
「先 `get()` 再判 `status` 再写」的形状（`utils/approval_store.py:150-171` +
`routes_approval.py:237` 就是那样写的）**允许两个并发请求都通过** ——
在本批里这直接表现为「连点两次恢复，任务跑两遍、外部工具被调两次」。
本仓惯例：这种形状要用例钉死 —— 本批的 `claim_resume` 那条钉在
`tests/test_agent_resume.py::test_begin_resume_conflicts_while_the_task_is_running`
（⚠️ 没有单独的 `test_agent_task_store.py`，别去找）。
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from ..config import settings

logger = logging.getLogger(__name__)


def _now() -> datetime:
    """全仓口径的**秒级朴素**时间戳 —— 本模块所有时间列的唯一写入口。

    🔴 **不加 `tz`，这不是疏忽**：`models/*` 里所有时间列都是 naive `DateTime`
    （`created_at` / `updated_at` / `heartbeat_at`），存量行也是这么写的。
    写 tz-aware 会让 MySQL 按会话时区解释同一个列 —— 新旧行**不可比**，
    而 `heartbeat_is_stale` 正是靠两行相减判残留，算出来直接是错的。

    所以 ruff 的 `DTZ005` 在**这一个函数**上豁免，而不是在 12 处调用点上各写一遍
    ——后者会让「到底该不该带 tz」重新变成每行都要重新判一次的问题。
    """
    return datetime.now()  # noqa: DTZ005


# ── 状态机 ────────────────────────────────────────────────────
STATUS_RUNNING = "running"
STATUS_WAITING_HUMAN = "waiting_human"
#: 🆕 在等一个**外部事件**（今天只有：那条采集 run 跑完）。
#: 🔴 13 字符，落在 `String(16)` 里 ⇒ **无 DDL**（列宽是唯一约束，没有 CHECK）。
STATUS_WAITING_EVENT = "waiting_event"
STATUS_PAUSED = "paused"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"

#: 终态：到了这里就没有执行体了，任何控制请求都只能得到 409
#: ⚠️ `waiting_event` **不在**这里：它是非终态（有断点、可唤醒），
#: 混进去会让 `active()` 把它从「我的活跃任务」里滤掉、让端点的 409 判定把它当成
#: 「没有执行体了」——而它只是**暂时**没有执行体。
TERMINAL_STATUSES = frozenset({STATUS_COMPLETED, STATUS_FAILED})

# ── 控制信号 ──────────────────────────────────────────────────
CONTROL_NONE = ""
CONTROL_PAUSE = "pause"
CONTROL_STOP = "stop"

# ── 🆕 等待的外部事件种类（`agent_tasks.await_kind` 的取值）──────────
#: 等一轮采集跑完。⚠️ 这是**事件种类名**，不是任务的 id（那个在 `await_ref`）。
#: 收敛器据此决定拿什么去问 `probe`（见 `agent/awaiter.py`）。
AWAIT_KIND_CRAWL_RUN = "crawl_run"

# ── 人工决定的三种落点 ────────────────────────────────────────
DECISION_PENDING = "pending"
DECISION_APPROVED = "approved"
DECISION_REJECTED = "rejected"

#: 单条任务列表 / 单条回吐的最大条数（防长列表整表回吐 JSON 快照）
MAX_LIST_TASKS = 100

#: 冻结的入参 JSON 的最大字符数（`args` 是给审批人看的，不需要无限长）
_ARGS_MAX = 2000

#: 🆕 批 11：待决行那两列的上限 —— 🔴 **必须与模型的列宽逐字相同**
#: （`AgentTaskDecision.reason_code` 48 / `reason` 512）。
#: ⚠️ 不是"顺手也截一下"：MySQL 严格模式下超长 INSERT 是**报错**不是截断 ⇒
#: 不截的话，一句写长了的拒绝文案会让**落待决行整个失败**，而那条路的失败形态是
#: `ApprovalUnavailable`（fail-closed 中止调用）—— 一个文案长度问题变成一次功能失效。
_REASON_CODE_MAX = 48
_REASON_MAX = 512


def _clip(value: str, limit: int, task_id: str, field: str) -> str:
    """超长就截断并**记一条 warning**（⛔ 不静默）。

    🔴 静默截断在这里是**真的会骗人**：`reason` 是审批人判"批不批"的依据，
    一句被砍掉结尾的理由看着仍然像一句完整的话（拒绝文案的结论通常在后半句）。
    ⇒ 每次截断都必须留下一行日志，让"文案写太长了"变成一件看得见的事。
    """
    s = str(value or "")
    if len(s) <= limit:
        return s
    logger.warning(f"[agent] 任务 {task_id} 的待决行 {field} 超长（{len(s)} > {limit}）"
                   f"⇒ 已截断；请检查产它的那句文案")
    return s[:limit]


class AgentTaskStore:
    """一个 (租户, 用户) 桶内的任务读写。"""

    def __init__(self, tenant_id: str, username: str):
        self._tenant_id = tenant_id
        self._username = username

    # ── 内部：带作用域的基础查询 ────────────────────────────────
    def _scoped(self, session):
        """**所有**任务查询都从这里出发 —— 作用域只在这一处定义。"""
        from ..models.agent import AgentTask as TaskModel

        return session.query(TaskModel).filter(
            TaskModel.tenant_id == self._tenant_id,
            TaskModel.username == self._username,
        )

    # ══ 写 ══════════════════════════════════════════════════════
    def create(self, conversation_id: str, question: str, *, owner: str = "") -> str:
        """新建一个任务行（`status=running`），返回 id。

        ⚠️ `owner` 是**抢到执行权的副本标识**。所有终态写入都 CAS 在它上面 ——
        租约可能因 DBA 改 `wait_timeout` / 中间代理而**静默丢失**，
        所以必须在写入时再确认一次「这行仍然是我的」（见 `finish`）。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        task_id = uuid.uuid4().hex[:12]
        now = _now()
        session = get_meta_session()
        try:
            session.add(TaskModel(
                id=task_id,
                tenant_id=self._tenant_id,
                username=self._username,
                conversation_id=conversation_id,
                question=question or "",
                status=STATUS_RUNNING,
                control_req=CONTROL_NONE,
                owner_instance=owner or "",
                answer="",
                unfinished="",
                iters=0,
                resume_count=0,
                # 建行即心跳一次：否则「刚建就被对账扫到」那一瞬间它看起来是「从未心跳」
                # = 老得不能再老 ⇒ 只有锁探针那一层拦着它。
                heartbeat_at=now,
                created_at=now,
                updated_at=now,
            ))
            session.commit()
        finally:
            session.close()
        return task_id

    def request_control(self, task_id: str, kind: str) -> str:
        """请求暂停/终止。返回 `'signalled'` / `'stopped'` / `'terminal'` / `'not_found'`。

        🔴 **`paused` / `waiting_human` / `waiting_event` 上的 `stop` 直接落终态，
        不写信号列**：那三个状态下**没有执行体在读**这一列，写进去就是一条永远
        没人消费的请求 —— 用户会看到「点了终止，状态还是暂停/等待中」。
        这是「无执行体也能控制」的落点。

        ⚠️ 返回 `'signalled'` **只表示信号已写进 DB**，不代表执行体已经处理完。
        端点据此立刻回 202（绝不阻塞等执行体 —— 不可重放的工具在途时最坏要等
        它的工具超时上限）。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        if kind not in (CONTROL_PAUSE, CONTROL_STOP):
            raise ValueError(f"未知的控制信号：{kind!r}")

        session = get_meta_session()
        try:
            row = self._scoped(session).filter(TaskModel.id == task_id).first()
            if row is None:
                return "not_found"
            if row.status in TERMINAL_STATUSES:
                return "terminal"
            now = _now()
            if kind == CONTROL_STOP and row.status in (
                    STATUS_PAUSED, STATUS_WAITING_HUMAN, STATUS_WAITING_EVENT):
                # CAS：只有仍是那个状态才落终态（并发下另一个请求可能已经改过）
                # ⚠️ `waiting_event` 也在这三档里：等待期**没有执行体**在轮询信号列，
                # 写进去就是一条永远没人消费的请求（症状「点了终止，状态还是等待中」）
                # ⇒ 只能当场落终态。这一条**同时**是 `await_*` 三列的清理点之一
                # （不变式：`await_kind != ''` ⟺ `status == 'waiting_event'`）。
                n = (
                    session.query(TaskModel)
                    .filter(TaskModel.id == task_id,
                            TaskModel.tenant_id == self._tenant_id,
                            TaskModel.username == self._username,
                            TaskModel.status == row.status)
                    .update({"status": STATUS_FAILED,
                             "unfinished": "任务已被终止。",
                             "control_req": CONTROL_NONE,
                             "await_kind": "",
                             "await_ref": "",
                             "await_deadline": None,
                             "updated_at": now},
                            synchronize_session=False)
                )
                session.commit()
                return "stopped" if n == 1 else "terminal"
            # 🔴 `stop` 覆盖 `pause`（终止是更强的意图）：执行体只认最后一个信号，
            # 而「先点暂停、再点终止」是自然操作顺序 —— 保留 pause 会让终止**静默失效**。
            row.control_req = kind
            row.updated_at = now
            session.commit()
            return "signalled"
        except Exception as e:
            session.rollback()
            logger.warning(f"[agent] 写控制信号失败（任务 {task_id}）：{e}")
            raise
        finally:
            session.close()

    def claim_resume(self, task_id: str, *, owner: str) -> bool:
        """`paused` → `running` 的 **CAS**。返回是否赢得这次恢复。

        🔴 **判据必须在 `WHERE` 里**。换成「先 `get()` 再判 `status` 再写」的话，
        两个并发的恢复请求会**都**通过检查 —— 结果是任务被执行两遍、
        有副作用的外部工具被调两次。这不是理论：那正是
        `utils/approval_store.py:150-171` 现有的形状，本批**不抄它**。

        🔴 谓词**写死 `paused`**，绝不放宽成 `IN ('paused','running')` 之类的「兼容」写法：
        放宽之后「任务正在跑时再点恢复」会返回 202 并**再起一个执行体**，
        幂等就被打穿了。`tests/test_agent_resume.py::test_begin_resume_conflicts_while_the_task_is_running`
        钉死这一条；`tests/test_agent_approval.py` 另钉一条同族的
        （`claim_resume` 谓词不得含 `waiting_human`）。

        ⚠️ 同时**清空 `control_req`**：上一次的暂停/终止请求已经消费掉了，
        留着会让恢复后的执行体在第一个边界立刻又停下。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            n = (
                session.query(TaskModel)
                .filter(TaskModel.id == task_id,
                        TaskModel.tenant_id == self._tenant_id,
                        TaskModel.username == self._username,
                        TaskModel.status == STATUS_PAUSED)
                .update({"status": STATUS_RUNNING,
                         "control_req": CONTROL_NONE,
                         "owner_instance": owner,
                         "resume_count": TaskModel.resume_count + 1,
                         "updated_at": _now()},
                        synchronize_session=False)
            )
            session.commit()
            return n == 1
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logger.warning(f"[agent] 恢复任务的 CAS 失败（任务 {task_id}）：{e}")
            return False
        finally:
            session.close()

    def claim_after_decision(self, task_id: str, *, owner: str) -> bool:
        """人工决定之后**重新认领**任务行：`running` + **无主** → `running` + 本副本。

        ## 🔴 为什么需要第二把 CAS（`claim_resume` 不够）

        `claim_resume` 的谓词写死 `status='paused'`，而人工确认那条路上任务是
        `waiting_human → running`（由 `decide` 在**它自己的事务里**改的）。
        两个入口、同一段执行体 ⇒ 各要一把自己的 CAS。⛔ 别为了「少一个方法」
        把两个谓词合成一个：合出来的那个必然放宽（要么允许 `waiting_human`，
        要么允许「已认领的 running」），而放宽的后果是把正在跑的任务再跑一遍。

        ## 🔴 谓词里的 `owner_instance = ''` 才是安全性的那一半

        `decide` 把 owner 清空（见那边的注释）⇒ **「无主的 running 行」恰好等于
        「已经决定、但还没有执行体接手」**。少了这个条件，一个晚到的批准请求会把
        **另一个副本正在执行**的任务抢过来 —— 结果是同一轮工具调用跑两遍，
        有副作用的外部工具被调两次。

        ⚠️ 与 `claim_resume` 一样**同时清空 `control_req`**：等待人工确认期间用户
        可能点过暂停/终止（那是写进信号列的），不清的话恢复后的执行体在第一个边界
        立刻又停下 —— 表现是「批准了，但任务一秒后又回到暂停」。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            n = (
                session.query(TaskModel)
                .filter(TaskModel.id == task_id,
                        TaskModel.tenant_id == self._tenant_id,
                        TaskModel.username == self._username,
                        TaskModel.status == STATUS_RUNNING,
                        TaskModel.owner_instance == "")
                .update({"control_req": CONTROL_NONE,
                         "owner_instance": owner,
                         "resume_count": TaskModel.resume_count + 1,
                         "updated_at": _now()},
                        synchronize_session=False)
            )
            session.commit()
            return n == 1
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logger.warning(f"[agent] 认领人工确认后的任务失败（任务 {task_id}）：{e}")
            return False
        finally:
            session.close()

    def set_awaited(self, task_id: str, *, kind: str, ref: str,
                    deadline: datetime | None) -> bool:
        """落「在等什么」三列。**必须在 `control.raise_for_await()` 之前调**。

        🔴 顺序是契约，理由与 `add_decision` 那条一模一样：`_Paused` 一抛，
        `run_agent` 立刻落快照并返回 —— 之后再补就来不及了。**缺这三列的后果**
        是收敛器永远扫不到这条任务（它按 `await_ref` 去问 `probe`），而任务就
        永久停在 `waiting_event` 上（界面永远转圈、用户除了终止什么也做不了）。

        ⚠️ 状态列**不在本函数里改**：它由 `_emit_terminal` 落 `waiting_event`
        （那边是终局/中断状态的**唯一**写入者）。本函数只写「在等什么」。

        ⚠️ **不做 CAS、不检查状态**：调用点在 K3（工具结果刚拿到、还没有任何人
        能并发地动这一行）。加判定只会多一个分支，而它拦不住任何真实的竞态。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            session.query(TaskModel).filter(
                TaskModel.id == task_id,
                TaskModel.tenant_id == self._tenant_id,
                TaskModel.username == self._username,
            ).update({"await_kind": kind or "",
                      "await_ref": ref or "",
                      "await_deadline": deadline,
                      "updated_at": _now()},
                     synchronize_session=False)
            session.commit()
            return True
        except Exception as e:  # noqa: BLE001 —— 写失败不该让执行体崩掉
            session.rollback()
            logger.warning(f"[agent] 落等待事件信息失败（任务 {task_id}）：{e}")
            return False
        finally:
            session.close()

    def claim_awaited(self, task_id: str, *, owner: str) -> bool:
        """`waiting_event` → `running` 的 **CAS**（第三把窄谓词）。返回是否赢得唤醒。

        ## 🔴 为什么必须有自己的一把，而不是复用 `claim_resume`

        `claim_resume` 的谓词**写死** `status='paused'`，而且那一条被两个测试文件钉着
        （⛔ 绝不放宽成 `IN (...)`）。这里是第三个出口：任务醒来的**原因**不是
        「用户点了恢复」，而是「它等的那件事结束了」。三个原因、三条路、三把钥匙。

        ## 🔴 谓词为什么**不带** `owner_instance`

        与 `claim_after_decision` 的不同之处（那个必须带 `owner_instance = ''`）：
        等待期间 `owner_instance` 列**仍然留着上一任执行体的名字**（挂起时不清理它
        是有意的 —— 挂起不是「交还」，`finish` 的 CAS 还指着它）。
        唤醒方是**任意一个副本的收敛器**，它没有理由要求自己是那一任
        ⇒ 只 CAS 状态，抢到就把 owner 换成自己。

        ⚠️ **同时清空 `await_*` 三列**（不变式：`await_kind != ''` ⟺
        `status == 'waiting_event'`）：不清的话任务跑起来之后，界面与收敛器都还会
        看到「它在等 X」这个**已经不成立**的事实。

        ⚠️ 也清 `control_req`（同 `claim_resume`）：等待期间用户可能点过暂停
        （那是写进信号列的），不清的话唤醒后的执行体在第一个边界立刻又停下
        —— 表现是「任务醒了，一秒后又回到暂停」。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            n = (
                session.query(TaskModel)
                .filter(TaskModel.id == task_id,
                        TaskModel.tenant_id == self._tenant_id,
                        TaskModel.username == self._username,
                        TaskModel.status == STATUS_WAITING_EVENT)
                .update({"status": STATUS_RUNNING,
                         "control_req": CONTROL_NONE,
                         "owner_instance": owner,
                         "await_kind": "",
                         "await_ref": "",
                         "await_deadline": None,
                         "resume_count": TaskModel.resume_count + 1,
                         "updated_at": _now()},
                        synchronize_session=False)
            )
            session.commit()
            return n == 1
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logger.warning(f"[agent] 唤醒等待中的任务失败（任务 {task_id}）：{e}")
            return False
        finally:
            session.close()

    def touch_viewed(self, task_id: str) -> bool:
        """记一次「有人看着这条任务」（前端对话屏的心跳，`POST /tasks/{id}/viewed`）。

        🔴 **这是「用户还在不在场」这件事在全平台的唯一载体**。uvicorn 的 `send()`
        遇到断连是**静默丢弃**、连接断了也**不取消**任务 ⇒ 服务端从 SSE 那侧
        **永远查不到**「连接还在不在」。所以必须由客户端主动落库（见
        `models/agent.py::AgentTask.last_viewed_at` 那段）。

        ⚠️ **不 CAS、不检查状态**（照 `touch_heartbeat`）：调用方可能在任何状态下
        打心跳，而「用户在看着一条已完成的任务」是无害的 —— 它只让这一列更新一点点。
        加状态判定反而会在「任务刚转终态、心跳还在路上」那个窗口里丢掉最后一次在场。

        ⚠️ 与 `touch_heartbeat` 一样只按 `tenant_id` 收窄（**不含 `username`**）：
        调用方手里的 `task_id` 已经过作用域校验，这里再收一次没有增量。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            session.query(TaskModel).filter(
                TaskModel.id == task_id,
                TaskModel.tenant_id == self._tenant_id,
            ).update({"last_viewed_at": _now()}, synchronize_session=False)
            session.commit()
            return True
        except Exception as e:  # noqa: BLE001 —— 心跳失败只是让这一条更容易被推通知
            session.rollback()
            logger.warning(f"[agent] 写在场心跳失败（任务 {task_id}）：{e}")
            return False
        finally:
            session.close()

    def notice_row(self, task_id: str) -> dict | None:
        """**窄投影**：终局通知那一刻需要的**八个**字段（`runner._emit_terminal` 用）。

        🔴 为什么要单独一个方法，而不是复用 `get()`（它回的 `_task_dict` 是前端契约）：

        - `_task_dict` **没有** `tenant_id` / `username`（它们由 store 的作用域隐含），
          而通知的收件人恰恰就是 `username`、投递要往 `tenant_id` 里找渠道。
          想在 runner 里拿到它们，只能去戳 `store._tenant_id` 这种私有属性；
        - `_task_dict` 把时间列压成了 **ISO 串**（`_iso`），而通知策略要拿它减
          `now` 判「还在不在场」—— 让 `alerts/` 去认 agent 的时间串约定，
          等于把一份内部格式变成跨包契约；
        - 反过来把这两个字段塞进 `_task_dict`，是**为通知改前端契约**，
          而前端今天一个都不用它。

        ⇒ 收在这里：返回的 dict 只有通知要的那八项，时间列给**原样的 naive datetime**
        （与 `_now()` 同一把尺子），⛔ 不回 `control_req` / `iters` / `await_*` 那些
        与通知无关的东西。

        🆕 **`unfinished` 为什么在"通知要的"里面**（2026-09-28 加的第八项）：投递侧
        原先只看 `status`，而 `status='completed'` 的唯一含义是「模型把话说完了」——
        模型如实回答「我没等到那件事，状态未知」时它**照样为真**，于是站内/站外
        都被渲染成「✅ 任务已完成」，与**同一个信封的正文**自相矛盾（用户报障）。
        `unfinished` 正是能反驳 `status` 的那一列 ⇒ 它现在是通知文案的**必要输入**，
        ⛔ 别按"与通知无关"把它删掉。

        ⚠️ **查询仍从 `_scoped` 出发**（⛔ 别为了"只取八列"在这里再手写一遍
        `tenant_id == … AND username == …`）：作用域只许有一个定义处，这是本文件
        开头就写死的纪律，而多取四五个标量列换来的收益是零。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            r = self._scoped(session).filter(TaskModel.id == task_id).first()
            if r is None:
                return None
            return {"id": r.id, "tenant_id": r.tenant_id, "username": r.username,
                    "status": r.status or "", "question": r.question or "",
                    "answer": r.answer or "", "last_viewed_at": r.last_viewed_at,
                    # 🆕 见 docstring：`status='completed'` 只说"模型把话说完了"，
                    # 这一列才是「这一轮是不是残缺的」。老旧行是 NULL ⇒ 归空串。
                    "unfinished": r.unfinished or ""}
        except Exception as e:  # noqa: BLE001 —— 读不到只是「不通知」，绝不该带崩终局
            logger.warning(f"[agent] 读通知用任务行失败（任务 {task_id}）：{e}")
            return None
        finally:
            session.close()

    def abandon_unclaimed(self, task_id: str, *, reason: str) -> bool:
        """把一条**已决定但接不回去**的任务行落成 `failed`（CAS `owner_instance=''`）。

        🔴 只在一种情形下调：人工决定已经落了，但**断点快照不在了**
        （`loop._save_checkpoint` 写失败——它刻意不抛，或快照被人工删过）。
        此时这一行是 `running` + 无主 + 无执行体：

        - 界面上它显示「运行中」，而**没有任何人在跑它** —— 一个纯粹的谎；
        - 用户也**控制不了**它：`stop` 只会往没人读的信号列里写一个请求，
          端点照回 202（那条请求永远不会有消费者）；
        - 启动对账**能**收敛它，但那要等到**下次重启**。

        ⇒ 当场落 `failed` 并留下原因，才是诚实的收敛。

        ⚠️ `owner_instance=''` 是**安全条件**，不是顺手写的：若另一个副本已经
        （在我们读断点与这次 UPDATE 之间）认领了它，这次写入必须**什么都没改到**
        —— 否则就是把一个正在跑的任务抢先打死，而且打死它的理由是错的
        （接手方会因为同样的快照缺失很快自己落 `failed`，但状态与文案都对不上）。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            n = (
                session.query(TaskModel)
                .filter(TaskModel.id == task_id,
                        TaskModel.tenant_id == self._tenant_id,
                        TaskModel.username == self._username,
                        TaskModel.status == STATUS_RUNNING,
                        TaskModel.owner_instance == "")
                .update({"status": STATUS_FAILED,
                         "control_req": CONTROL_NONE,
                         "unfinished": reason or "",
                         "heartbeat_at": _now(),
                         "updated_at": _now()},
                        synchronize_session=False)
            )
            session.commit()
            return n == 1
        except Exception as e:  # noqa: BLE001 —— 收敛失败不该让调用方崩掉
            session.rollback()
            logger.warning(f"[agent] 收敛无人接手的人工确认任务失败（任务 {task_id}）：{e}")
            return False
        finally:
            session.close()

    def finish(self, task_id: str, *, status: str, owner: str, answer: str = "",
               unfinished: str = "", iters: int = 0) -> bool:
        """落终态（或 `paused`），**CAS on `owner_instance`**。

        🔴 **`rowcount == 0` 必须大声记日志，而不是盲写**：租约可能已经静默易主
        （另一个副本接管了这个任务），此时这次写入是**陈旧副本的**，
        盲写会把接管方刚写的状态覆盖掉。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            n = (
                session.query(TaskModel)
                .filter(TaskModel.id == task_id,
                        TaskModel.tenant_id == self._tenant_id,
                        TaskModel.username == self._username,
                        TaskModel.owner_instance == (owner or ""))
                .update({"status": status,
                         "control_req": CONTROL_NONE,
                         "answer": answer or "",
                         "unfinished": unfinished or "",
                         "iters": int(iters or 0),
                         # 终态**同时推进心跳**：对账的判据是「锁探针说没人持 + 心跳很老」，
                         # 而刚落终态的行若心跳很老、锁刚巧那一刻空着，就会被再判一次残留
                         # （幂等上无害，但会在日志里留下一条假的「收敛了别人的任务」）。
                         "heartbeat_at": _now(),
                         "updated_at": _now()},
                        synchronize_session=False)
            )
            session.commit()
            if n == 0:
                logger.warning(
                    f"[agent] 任务 {task_id} 的终态写入被拒（owner 不再是本副本 "
                    f"{owner or '(空)'}）—— 说明租约已易主，本次写入是陈旧副本的，已丢弃")
            return n == 1
        except Exception as e:  # noqa: BLE001 —— 落终态失败不该让执行体崩掉
            session.rollback()
            logger.warning(f"[agent] 落任务终态失败（任务 {task_id}）：{e}")
            return False
        finally:
            session.close()

    def touch_heartbeat(self, task_id: str) -> bool:
        """推进一次心跳。**不 CAS、不检查任何状态**。

        🔴 **故意不判状态**：这个写入要么发生在执行体还活着的时候（那时状态必然是
        `running`），要么是它在被收敛之后又挣着写了一次 —— 后者无害
        （对账已经落了终态，这一列只影响「还能不能再被判残留」，而终态行不再进对账）。
        加上状态判定反而多一个分支、多一处可能与对账打架的地方。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            session.query(TaskModel).filter(
                TaskModel.id == task_id,
                TaskModel.tenant_id == self._tenant_id,
            ).update({"heartbeat_at": _now()}, synchronize_session=False)
            session.commit()
            return True
        except Exception as e:  # noqa: BLE001 —— 心跳失败只是让本任务更容易被判残留
            session.rollback()
            logger.warning(f"[agent] 写心跳失败（任务 {task_id}）：{e}")
            return False
        finally:
            session.close()

    def save_checkpoint(self, task_id: str, payload: dict) -> bool:
        """写断点快照（每任务至多一条，存在则覆盖）。"""
        from ..models.agent import AgentTaskCheckpoint as CkptModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            existing = (
                session.query(CkptModel)
                .filter(CkptModel.task_id == task_id,
                        CkptModel.tenant_id == self._tenant_id)
                .first()
            )
            if existing is not None:
                existing.payload = payload
                existing.created_at = _now()
            else:
                session.add(CkptModel(
                    id=uuid.uuid4().hex[:12],
                    tenant_id=self._tenant_id,
                    task_id=task_id,
                    payload=payload,
                    created_at=_now(),
                ))
            session.commit()
            return True
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logger.warning(f"[agent] 写断点快照失败（任务 {task_id}）：{e}")
            return False
        finally:
            session.close()

    def clear_checkpoint(self, task_id: str) -> None:
        """删掉断点快照（任务走到终态时调 —— 断点只在非终态有意义）。"""
        from ..models.agent import AgentTaskCheckpoint as CkptModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            session.query(CkptModel).filter(
                CkptModel.task_id == task_id,
                CkptModel.tenant_id == self._tenant_id,
            ).delete(synchronize_session=False)
            session.commit()
        except Exception as e:  # noqa: BLE001 —— 删不掉只是留一条垃圾行
            session.rollback()
            logger.warning(f"[agent] 清理断点快照失败（任务 {task_id}）：{e}")
        finally:
            session.close()

    # ── 人工决定（HITL） ───────────────────────────────────────
    def add_decision(self, task_id: str, *, tool: str, args: dict,
                     reason_code: str = "", reason: str = "") -> dict | None:
        """落一条待决行，返回 `{"id", "grant_id", "tool", "args"}`（取不到任务返 `None`）。

        🔴 `grant_id` **由服务端签发**，是这次授权的一次性凭证。它**只在响应里出现**，
        客户端**绝不可能**用它之外的东西自称「我已确认」——那等于把高危工具的门
        交给客户端。

        🆕 **`reason_code` / `reason`：这次为什么轮到人来批**（批 11 · V3）。
        ⚠️ **默认空串 = 「不是政策升级出来的」**，那是 `needs_approval` 那条路
        （工具本身高危）与批 11 之前全部存量行的真实语义 ⇒ 那两个调用点**一字不改**。
        🔴 只有**政策升级**那一支才传值，而它**两件都要传**：
        `reason` 给人看（闸门里那句原文）、`reason_code` 给机器判（有限枚举）。
        ⛔ 别只传一个 —— 理由写在 `models.AgentTaskDecision` 那段 docstring 里。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.agent import AgentTaskDecision as DecModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            row = self._scoped(session).filter(TaskModel.id == task_id).first()
            if row is None:
                return None
            did = uuid.uuid4().hex[:12]
            grant = uuid.uuid4().hex
            # 入参是给**审批人**看的，原样存不下就截断成一句可读的说明（不静默丢字段）
            try:
                frozen = {k: str(v)[:200] for k, v in dict(args or {}).items()}
            except Exception:  # noqa: BLE001 —— args 形状不可控（模型给的）
                frozen = {"_raw": str(args)[:_ARGS_MAX]}
            session.add(DecModel(
                id=did,
                tenant_id=self._tenant_id,
                task_id=task_id,
                grant_id=grant,
                tool=tool or "",
                args=frozen,
                status=DECISION_PENDING,
                decided_by="",
                decided_at=None,
                created_at=_now(),
                # ⚠️ 只剥长度、⛔ 不做任何"清洗"：这两串一个是人写的拒绝原文、一个是
                # 有限枚举值。`reason` 超长说明闸门文案写太长了 ⇒ 截断并**记一条 warning**
                # （静默截断会让审批人看到一句被砍掉半截的理由，而他不知道被砍了）。
                reason_code=_clip(reason_code, _REASON_CODE_MAX, task_id, "reason_code"),
                reason=_clip(reason, _REASON_MAX, task_id, "reason"),
            ))
            session.commit()
            return {"id": did, "grant_id": grant, "tool": tool or "", "args": frozen}
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logger.warning(f"[agent] 落待决行失败（任务 {task_id}）：{e}")
            return None
        finally:
            session.close()

    def bump_policy_hit(self, task_id: str, code: str) -> int:
        """🆕 批 11：把「本任务 × 本码」的命中次数 +1，返回**新的**次数。

        ## 🔴 返回值 `0` 的含义是「数不出来」，⛔ 不是「第 0 次」

        ⇒ 调用方（`loop._apply_policy_deny`）拿它当"这次没数"处理，**并如实记一条
        warning**。⚠️ 这条失败路径的形态很难看：计数写不下去时，如果**静默**当成 0，
        那么"重复试探 ⇒ 升级人审"这条政策会**从不生效**，而且**全仓没有一个红灯**
        —— 它不会报错、不会拒绝得更松、只是再也没人被告知过。⇒ 吞异常可以
        （策略判定**绝不能**因为记账失败而打死一次调用），静默不行。

        ## 为什么是"先查后写"而不是 `UPDATE ... SET hits = hits + 1`

        同一个任务内的工具调用是**串行**的（租约保证一个任务只有一个执行体，
        `_run_one_tool` 一次也只跑一个），而模型的每次命中都要拿到**新的次数**
        才能当场判分档 ⇒ 自增之后还得再读一次，两次往返换不来任何东西。
        🔴 **不做"并发安全"的额外保证，靠的是 `(task_id, code)` 上的唯一索引**：
        真出现并发的意外路径时，落两行会被数据库拒绝（`IntegrityError`）
        ⇒ 走下面那条 warning 分支，⛔ 而不是悄悄多算一次。

        ⚠️ **范围外（越权）的任务返回 0**，与 `add_decision` 的 `not_found` 同口径：
        任务不在当前作用域 ⇒ 不写、如实返回"数不出来"。
        """
        from ..models.agent import AgentPolicyHit as HitModel
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            row = self._scoped(session).filter(TaskModel.id == task_id).first()
            if row is None:
                logger.warning(f"[agent] 政策命中计数找不到任务 {task_id}（越权或已删）")
                return 0
            now = _now()
            # ⚠️ 这里**没有**走 `_scoped`（那是任务表的查询），但租户这一维照旧钉死：
            # `task_id` 唯一就够了，多这一维是防"任务 id 万一撞了 ⇒ 跨租户读到别人的计数"。
            # ⛔ 别再按 `username` 收窄：计数是**任务**的属性，与"谁在看"无关。
            hit = (session.query(HitModel)
                   .filter(HitModel.tenant_id == self._tenant_id,
                           HitModel.task_id == task_id, HitModel.code == code)
                   .first())
            if hit is None:
                hit = HitModel(id=uuid.uuid4().hex[:12], tenant_id=self._tenant_id,
                               task_id=task_id, code=code, hits=1,
                               first_seen_at=now, last_seen_at=now)
                session.add(hit)
                n = 1
            else:
                hit.hits = int(hit.hits or 0) + 1
                hit.last_seen_at = now
                n = hit.hits
            session.commit()
            return n
        except Exception as e:  # noqa: BLE001
            session.rollback()
            # 🔴 这条 warning 是**本策略的兜底可见性**（见 docstring 那段）：没有它，
            # "计数表缺了 / 撞了唯一索引"的形态就是"升级政策从未生效且无人知道"。
            logger.warning(f"[agent] 政策命中计数写不下去（任务 {task_id} / 码 {code}）：{e}")
            return 0
        finally:
            session.close()

    def decide(self, task_id: str, decision_id: str, *, approve: bool,
               username: str) -> str:
        """批准/拒绝。返回 `'ok'` / `'conflict'` / `'not_found'`。

        🔴 **第一句 CAS 就是闸门**（`status='pending'` 谓词），它与下面那句改
        `agent_tasks` 在**同一事务**里 ⇒ 没有窗口。两次并发批准只有一次能过。

        `'not_found'` / `'conflict'` 的分工（端点据此回 404 / 409）：
        **任务不在作用域**或**这条决定不属于本任务** ⇒ `not_found`（404）；
        存在但**已经不是 `pending`** ⇒ `conflict`（409）。分界线是
        「这个 (task_id, decision_id) 组合有没有存在过」，不是「谁先到」。

        ⛔ 不接受任何客户端携带的「我已确认」标记；`decision_id` 必须与 `task_id`
        同时匹配（`grant` 绑 `(task_id, decision_id)`，**不绑工具** —— 绑工具的话
        用户确认一次就能对别的任务复用同一把钥匙）。

        🔴 **它只负责「决定落了」，不负责「接着跑」**：任务行被放回 `running` 且
        **owner 置空**（见下面 update 里的注释），执行体由**端点**在返回之前
        `runner.begin_after_decision` 起（那边用 `claim_after_decision` 重新认领）。
        把「起执行体」塞进这个事务是做不到的 —— 它是另一个协程、另一条调用栈，
        而 SQL 事务里等不了它。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.agent import AgentTaskDecision as DecModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            # 任务必须在当前作用域内（越权 ⇒ not_found ⇒ 404）
            task = self._scoped(session).filter(TaskModel.id == task_id).first()
            if task is None:
                return "not_found"
            target = DECISION_APPROVED if approve else DECISION_REJECTED
            now = _now()
            n = (
                session.query(DecModel)
                .filter(DecModel.id == decision_id,
                        DecModel.task_id == task_id,
                        DecModel.tenant_id == self._tenant_id,
                        DecModel.status == DECISION_PENDING)
                .update({"status": target,
                         "decided_by": username,
                         "decided_at": now},
                        synchronize_session=False)
            )
            if n != 1:
                session.rollback()
                # 🔴 CAS 的 `rowcount == 0` **自己分不出**两种原因，而它们对调用方的
                # 含义完全相反：「这条待决项已经决过了」（并发/重复提交，重试没用）
                # 与「这个 id 根本不是本任务的」（调用方搞错了，重试也没用，但
                # 那是另一个 bug）。所以失败路径上补一次**只读**探测 ——
                # 它没有 TOCTOU 后果：两种结果都只是换一句话，状态早就不动了。
                # ⚠️ 探测**必须带 `task_id`**：只按 `decision_id` 探的话，
                # 「别人任务上的决定」会被报成「已决」，等于承认那个 id 存在。
                exists = (
                    session.query(DecModel.id)
                    .filter(DecModel.id == decision_id,
                            DecModel.task_id == task_id,
                            DecModel.tenant_id == self._tenant_id)
                    .first()
                )
                return "conflict" if exists else "not_found"
            # 同事务内把任务放回 running（由执行体在那个边界接管并继续）
            if task.status == STATUS_WAITING_HUMAN:
                session.query(TaskModel).filter(
                    TaskModel.id == task_id,
                    TaskModel.tenant_id == self._tenant_id,
                    TaskModel.username == self._username,
                    TaskModel.status == STATUS_WAITING_HUMAN,
                ).update({"status": STATUS_RUNNING,
                          "control_req": CONTROL_NONE,
                          # 🔴 **同时解除认领**（`owner_instance` 置空）：决定落了之后，
                          # 执行体要**重新认领**这一行才能接着跑（`claim_after_decision`），
                          # 而它的谓词是 `owner_instance = ''`。不清空的话，上一任副本的
                          # 名字还留在列上 ⇒ 新执行体认领失败 ⇒ 任务停在 `running`
                          # 而**没有任何人在跑它**（界面显示「运行中」，`stop` 也只能往
                          # 没人读的信号列里写请求）。
                          # ⚠️ 顺带这也让**崩溃窗口**可收敛：`decide` 与「执行体认领」
                          # 之间进程若死掉，留下的是 `running` + owner 空 + 租约空，
                          # 启动对账按「没有活执行体」把它收敛成 `paused`（有断点）。
                          "owner_instance": "",
                          "updated_at": now},
                         synchronize_session=False)
            session.commit()
            return "ok"
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logger.warning(f"[agent] 落人工决定失败（任务 {task_id}）：{e}")
            return "conflict"
        finally:
            session.close()

    # ══ 读 ══════════════════════════════════════════════════════
    def get(self, task_id: str) -> dict | None:
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            row = self._scoped(session).filter(TaskModel.id == task_id).first()
            return _task_dict(row) if row is not None else None
        finally:
            session.close()

    def active(self, limit: int = MAX_LIST_TASKS) -> list[dict]:
        """**非终态**的任务，最近在前（前端刷新靠它找回自己的任务）。

        ⚠️ 排序 `created_at DESC, id DESC` —— `created_at` 是秒级，同一秒建两个任务时
        必须靠 `id` 兜底，否则「刚建的那个」可能不在第一条（与
        `AgentConversationStore.current` 同一条理由）。
        """
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (
                self._scoped(session)
                .filter(~TaskModel.status.in_(tuple(TERMINAL_STATUSES)))
                .order_by(TaskModel.created_at.desc(), TaskModel.id.desc())
                .limit(max(1, int(limit)))
                .all()
            )
            return [_task_dict(r) for r in rows]
        finally:
            session.close()

    def control_of(self, task_id: str) -> str:
        """读一次控制信号（执行体的轮询点走它）。取不到返回 `''`。"""
        from ..models.agent import AgentTask as TaskModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            row = (
                session.query(TaskModel.control_req, TaskModel.status)
                .filter(TaskModel.id == task_id,
                        TaskModel.tenant_id == self._tenant_id,
                        TaskModel.username == self._username)
                .first()
            )
            return (row[0] or "") if row is not None else ""
        finally:
            session.close()

    def load_checkpoint(self, task_id: str) -> dict | None:
        from ..models.agent import AgentTaskCheckpoint as CkptModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            row = (
                session.query(CkptModel)
                .filter(CkptModel.task_id == task_id,
                        CkptModel.tenant_id == self._tenant_id)
                .first()
            )
            if row is None:
                return None
            payload = row.payload
            return payload if isinstance(payload, dict) else None
        finally:
            session.close()

    def pending_decisions(self, task_id: str) -> list[dict]:
        from ..models.agent import AgentTaskDecision as DecModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (
                session.query(DecModel)
                .filter(DecModel.task_id == task_id,
                        DecModel.tenant_id == self._tenant_id,
                        DecModel.status == DECISION_PENDING)
                .order_by(DecModel.created_at.asc(), DecModel.id.asc())
                .all()
            )
            # 🆕 批 11：`reason_code` / `reason` 一并回吐（审批界面靠它答「为什么是我」）。
            # ⚠️ 空串原样回吐，⛔ 别在这里归一成 `None` —— 空串 = **确定没有政策原因**
            # （`needs_approval` 那条路），而 `None` 会被读成"不知道"，两者语义不同。
            return [{"id": r.id, "grant_id": r.grant_id, "tool": r.tool,
                     "args": r.args or {}, "created_at": _iso(r.created_at),
                     "reason_code": r.reason_code or "", "reason": r.reason or ""}
                    for r in rows]
        finally:
            session.close()

    def approved_tool_counts(self, task_id: str) -> dict[str, int]:
        """本任务里**已经被批准**的调用按工具名计数：`{tool: n}`。

        🆕 2026-11-06：审批卡要答「这是本轮第几份」。用户报障「问一次出两份」——
        实测是模型先导一版、发现数字/图表问题后又导一版，而两次审批卡的标题都只写
        `file_export`，**看不出第二次会再产生一份新文件**（平台刻意不覆盖）。

        ⚠️ 只数 `approved`：`rejected` 的那次没有产生文件，算进去就会把第 2 份说成第 3 份。
        ⚠️ 读失败**不抛**，返回空 dict —— 它只决定卡片上的一句话，不能把一次 DB 抖动
        升级成审批面打不开。方向取"少数"（退回首次导出的文案），⛔ 不编一个更大的数。
        """
        from sqlalchemy import func

        from ..models.agent import AgentTaskDecision as DecModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (
                session.query(DecModel.tool, func.count(DecModel.id))
                .filter(DecModel.task_id == task_id,
                        DecModel.tenant_id == self._tenant_id,
                        DecModel.status == DECISION_APPROVED)
                .group_by(DecModel.tool)
                .all()
            )
            return {str(t or ""): int(n) for t, n in rows}
        except Exception:  # noqa: BLE001 —— 派生位，失败按"没有历史"处理
            return {}
        finally:
            session.close()

    def decision_statuses(self, task_id: str) -> dict[str, str]:
        """本任务**所有**人工决定的状态：`{decision_id: 'approved'|'rejected'|'pending'}`。

        🔴 恢复路径靠它把快照里的 `awaiting` 行翻成动作（真的执行 / 喂一句「被拒绝」）。
        没有它就只能拿 `(tool, args)` 去猜是哪一条 —— 而模型对同一个工具给出**相同入参**
        是常态（失败后重试），猜错等于放行一次**用户没批准过**的调用。

        ⚠️ 只按 `tenant_id` 收窄、**不含 `username`**，与 `load_checkpoint` 逐字同形：
        调用方（`loop.run_agent`）手里的 `task_id` 已经过作用域校验，这里再收一次
        没有增量；少一个条件还顺带让「决定是谁做的」不影响恢复（跨用户 HITL 本批
        不做，真做的时候这里也不用动）。

        ⚠️ 读失败**不抛**，返回空 dict —— 由调用方 fail-closed（拿不到决定 ⇒
        `awaiting` 那一行**不执行**，见 `loop._prepare_resume`）。这里抛会把一次
        DB 抖动升级成执行体崩溃，而两者的正确处置是同一件事。
        """
        from ..models.agent import AgentTaskDecision as DecModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            rows = (
                session.query(DecModel.id, DecModel.status)
                .filter(DecModel.task_id == task_id,
                        DecModel.tenant_id == self._tenant_id)
                .all()
            )
            return {r[0]: (r[1] or "") for r in rows}
        except Exception as e:  # noqa: BLE001 —— 见 docstring
            logger.warning(f"[agent] 读人工决定失败（任务 {task_id}）：{e}")
            return {}
        finally:
            session.close()

    def has_checkpoint(self, task_id: str) -> bool:
        return self.load_checkpoint(task_id) is not None

    def checkpoint_for_trace(self, task_id: str) -> dict | None:
        """断点快照的**窄投影**，供「按任务维度回放轨迹」的端点。

        🔴 **⛔ 不复用 `load_checkpoint`**：那个方法回吐的是**完整** payload，而它里面
        最重的三块 —— `messages`（整段 langchain 上下文）· `ctx`（服务端口径）·
        `tool_names` —— 是**恢复用**的内部形状，不该进一个面向界面的读面。
        ⛔ 也别去改 `load_checkpoint` 的形状：它是恢复路径（`loop._prepare_resume`）
        正在消费的契约，而 `_snapshot_payload` 的 docstring 明写「快照格式的唯一定义处」
        ⇒ 往里塞一个行级时间戳，等于让那个格式有了两处定义。

        🔴 **`created_at` 只在这里拿得到**（它是**行**的列，不在 payload 里）
        —— 这正是需要单独一个方法、而不是在端点里从 payload 里挑字段的原因。

        🔴 **`steps` 也要逐行收窄**（`_step_for_trace`），⛔ 不是 `list(payload["steps"])`：
        上面那条「不回 `messages`」的教义若只做到**顶层**，就会被步级的两列从下面绕开 ——
        `steps[].args` 是**模型的原始入参 dict**（未截断、未脱敏，`loop.py` 登记过
        「args 从不脱敏」），`steps[].out_final` 是**完整结果**。两者对**这个读面**都不是载荷：
        界面上只画 `tool` / `state` / `ok` / 耗时，回放不需要入参与结果原文
        （要原文有 `turns[].trace`，那条路是按 160/120 截过的）。
        ⚠️ 代价如实登记：将来若要在此处直接看完整入参，得改**这一段**，
        ⛔ 不是去改端点或前端 —— 那正是把它收在这里的理由。

        取不到 / payload 不是 dict ⇒ `None`（沿用 `load_checkpoint` 的 fail-quiet：
        读面少一段比整个端点 500 好）。
        """
        from ..models.agent import AgentTaskCheckpoint as CkptModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            row = (
                session.query(CkptModel)
                .filter(CkptModel.task_id == task_id,
                        CkptModel.tenant_id == self._tenant_id)
                .first()
            )
            if row is None or not isinstance(row.payload, dict):
                return None
            payload = row.payload
            return {
                "steps": [_step_for_trace(s) for s in (payload.get("steps") or [])
                          if isinstance(s, dict)],
                "iters": int(payload.get("iters") or 0),
                "created_at": _iso(row.created_at),
            }
        finally:
            session.close()


# ══ 节律配置（心跳间隔 / 判残留阈值）—— 在 `AgentTaskStore` 之外 ══
#
# 🔴 放模块级而不是类方法：它们是**平台口径**，而 `touch_heartbeat` 与启动对账
# 要读的正是「该多密地跳、多老才算死」。
# ⚠️ 这两个函数**必须落在类体之外**：插进类体中间会把其后的方法整个吞成
# `stranded_after_seconds` 的局部函数 —— 症状是 `AgentTaskStore.get` 之类
# 凭空消失、调用处报 AttributeError（缩进看起来毫无问题）。

def heartbeat_interval_seconds() -> float:
    """心跳间隔。下限 5s：更密只是白写 DB，对账要分辨的是分钟级的死活。"""
    return max(5.0, float(settings.agent_task_heartbeat_s))


def stranded_after_seconds() -> float:
    """心跳老于这个秒数才允许被判残留。

    🔴 **必须是「间隔 × 宽限」而不是一个独立的绝对秒数**：两处独立可调时，
    把心跳调密而忘了调宽限，会出现「刚心跳完就判残留」—— 对账开始**误杀活任务**，
    而误杀的形态是任务被跑两遍（有副作用的外部工具被调两次）。
    """
    return heartbeat_interval_seconds() * max(1, int(settings.agent_task_stranded_grace))


# ══ 平台级（跨租户）—— 只给 `reconcile_on_startup` 用 ══════════════
#
# 🔴 这两个函数**刻意不做租户收窄**：崩溃对账要扫全平台，启动时也没有「当前租户」
# 这个概念。它们的返回值里含 `tenant_id`/`username`，调用方据此构造带作用域的
# store 继续操作 —— 除此之外**不要**用它们做任何面向用户的读。


def running_tasks() -> list[dict]:
    """全平台处于 `running` 的任务（含归属与心跳），供启动对账使用。"""
    from ..models.agent import AgentTask as TaskModel
    from ..models.base import get_meta_session

    session = get_meta_session()
    try:
        rows = (
            session.query(TaskModel)
            .filter(TaskModel.status == STATUS_RUNNING)
            .order_by(TaskModel.created_at.asc(), TaskModel.id.asc())
            .all()
        )
        return [{"id": r.id, "tenant_id": r.tenant_id, "username": r.username,
                 "owner_instance": r.owner_instance or "",
                 "heartbeat_at": r.heartbeat_at} for r in rows]
    except Exception as e:  # noqa: BLE001 —— 对账失败不该拦住启动
        logger.warning(f"[agent] 扫描残留 running 任务失败：{e}")
        return []
    finally:
        session.close()


def awaited_tasks() -> list[dict]:
    """全平台**等待外部事件**的任务，供收敛器（`agent/awaiter.py`）扫描。

    🔴 **投影刻意是窄的**：只回「唤醒所需的四样」（谁 / 等什么 / 等到什么时候 / 谁建的），
    ⛔ **不回 `question` 与 `answer`**。这一条读面跨租户（见上面那段注释），
    把用户的问题与答案捞进一个跨租户的列表里，是「为了省一次查询」而放大的暴露面。

    ⚠️ 与 `running_tasks` 一样**读失败返回空列表不抛**：收敛器是后台常驻循环，
    它抛出去只会变成一条没人看的 traceback，而下一轮（15s 后）自己会好。
    """
    from ..models.agent import AgentTask as TaskModel
    from ..models.base import get_meta_session

    session = get_meta_session()
    try:
        rows = (
            session.query(TaskModel.id, TaskModel.tenant_id, TaskModel.username,
                          TaskModel.await_kind, TaskModel.await_ref,
                          TaskModel.await_deadline)
            .filter(TaskModel.status == STATUS_WAITING_EVENT)
            .order_by(TaskModel.created_at.asc(), TaskModel.id.asc())
            .all()
        )
        return [{"id": r[0], "tenant_id": r[1], "username": r[2],
                 "await_kind": r[3] or "", "await_ref": r[4] or "",
                 "await_deadline": r[5]} for r in rows]
    except Exception as e:  # noqa: BLE001 —— 见 docstring
        logger.warning(f"[agent] 扫描等待中的任务失败：{e}")
        return []
    finally:
        session.close()


def await_expired(deadline, *, now: datetime | None = None) -> bool:
    """等待是否已经超过兜底截止。

    🔴 `None`（**没有截止**）返回 `True`：本仓的落库一定会给值
    （见 `agent/awaiter.py`），所以 `NULL` 只可能来自**早期版本的行**或人工改过的行。
    那种行**没有别的唤醒路径**（它等的事件可能永远不来）⇒ 当成已超期，
    让它当场醒过来并如实说「状态未知」，比让它永久挂在界面上诚实。

    ⚠️ 与 `heartbeat_is_stale` 同一条纪律：判据只能**放宽**不能收紧 ——
    把「没超期」误判成「超期」只是提前唤醒（模型拿到「状态未知」），
    而把「超期」误判成「还在等」会让任务永久挂起。
    """
    if deadline is None:
        return True
    return (now or _now()) >= deadline


def now() -> datetime:
    """`_now()` 的**公开别名** —— 给本模块之外的调用方（收敛器 / 通知策略）用。

    🔴 存在的唯一理由是「同一把尺子」：时间列的比较必须用同一个时钟与同一种
    时区口径（秒级朴素）。⛔ 别在调用方自己写 `datetime.now()` ——
    那正是「新旧行不可比」那个坑的入口（见 `_now()` 的 docstring）。
    """
    return _now()


def heartbeat_is_stale(heartbeat_at, *, now: datetime | None = None) -> bool:
    """心跳是否老到「可以认为执行体已经没了」。

    🔴 `None`（从未心跳过 —— 早期版本建的行）算**陈旧**：那种行没有执行体在跑
    （有的话第一次心跳就写了），留着它等于让界面永远转圈。
    ⚠️ 判据只能放宽、不能收紧：把「新鲜」误判成「陈旧」会**杀掉正在跑的任务**。
    """
    if heartbeat_at is None:
        return True
    return ((now or _now()) - heartbeat_at).total_seconds() > stranded_after_seconds()


def mark_stranded(task_id: str, *, has_checkpoint: bool) -> str:
    """把一条**没有活执行体**的 `running` 行收敛掉。返回落到的状态。

    有断点 ⇒ `paused`（可恢复，这是暂停的价值所在）；无断点 ⇒ `failed`
    （**没有断点就没有恢复的起点**，留着 `running` 会让界面永远转圈）。

    ⚠️ 这里**不** CAS on `owner_instance`：对账的前提就是「原 owner 已经没了」。

    🔴 调用方必须先确认「确实没有活执行体」（见 `agent/runner.py::reconcile_on_startup`），
    判据是 **`租约探针说没人持` 或 `心跳很老`** —— 是**或**不是与：两个信号各自
    足够证明「没人管这一行了」（探针准确覆盖崩溃/关机/SIGKILL；心跳覆盖半开 TCP 下
    探针**撒谎**的场景），而写成**与**会让「正常关机后快速重启」的残留行
    **永远收敛不掉**（那时租约已空、心跳还新鲜）。该文件里有完整的推导过程。

    ⚠️ CAS 落在 `status` 上（`WHERE status='running'`）：并发的两轮对账只有一个能改，
    第二个 `rowcount=0`。这不是幂等装饰 —— 两个副本同时启动时会真的并发跑到这里。
    """
    from ..models.agent import AgentTask as TaskModel
    from ..models.base import get_meta_session

    status = STATUS_PAUSED if has_checkpoint else STATUS_FAILED
    note = ("进程重启时该任务没有活着的执行体，已保留断点，可恢复。"
            if has_checkpoint else
            "进程重启时该任务没有活着的执行体，且没有留下断点，无法恢复。")
    session = get_meta_session()
    try:
        session.query(TaskModel).filter(
            TaskModel.id == task_id,
            TaskModel.status == STATUS_RUNNING,
        ).update({"status": status, "control_req": CONTROL_NONE,
                  "unfinished": note, "updated_at": _now()},
                 synchronize_session=False)
        session.commit()
    except Exception as e:  # noqa: BLE001
        session.rollback()
        logger.warning(f"[agent] 收敛残留任务失败（任务 {task_id}）：{e}")
    finally:
        session.close()
    return status


def poll_interval_seconds() -> float:
    """控制轮询间隔。下限 0.1s：更密只是白烧 DB 查询，不会更快（工具调用本身是秒级的）。"""
    return max(0.1, float(settings.agent_task_poll_ms) / 1000.0)


def _iso(dt) -> str:
    return dt.isoformat() if dt is not None else ""


def _step_for_trace(row: dict) -> dict:
    """快照里的一「步」（一个工具调用）→ 回放读面要的那几个键。

    🔴 **必须放在模块级、⛔ 不能塞进 `AgentTaskStore` 的类体**：插进类体中间会把
    其后的方法整个吞成它的局部函数（本文件 `:946-953` 那段注释记着这个形状）。

    留下的六个键，逐个都有界面上的用途（⛔ 不是"顺手留着"）：
    · `iter` / `slot` —— 定位「第 N 轮的第 M 个调用」（与 `turns[].trace` 的 `iter` 同源）；
    · `tool` —— 调了什么；
    · `state` —— **六档**（`loop.py:589-612`），这正是「快照与 `turns` 互补」的全部理由：
      它说得出一件事**没做完**（`pending` / `awaiting` / `interrupted` / `interrupted_unknown`
      / `skipped`），而 `turns[].trace` **只记成功返回的**；
    · `ok` —— 判成败。⚠️ **缺席 ≠ 失败**：`pending` / `interrupted*` 那些行**根本没有这个键**
      （`loop.py:1557-1568` 建行时只有 `state` 与 `out_final`），只有 `done` 才写上它
      ⇒ 这里如实回 `None`，由前端按 `ok === false` 判失败。⛔ 别在这里 `bool(...)` 兜底：
      那会把"还没跑完"渲染成红色失败，而红色在界面上是"需要你处理"的意思。
    · `elapsed_ms` —— 同上，缺席时回 `None`（`secs()` 对 `None` 给 `—`）。

    ⛔ **丢掉 `args` 与 `out_final`**（理由见 `checkpoint_for_trace` 的 docstring）。
    `id` 也丢掉：它只在 `messages` 里回填 `ToolMessage` 时用得上，回放不认它。
    """
    return {
        "iter": row.get("iter"),
        "slot": row.get("slot"),
        "tool": row.get("tool") or "",
        "state": row.get("state") or "",
        "ok": row.get("ok") if isinstance(row.get("ok"), bool) else None,
        "elapsed_ms": row.get("elapsed_ms") if isinstance(row.get("elapsed_ms"), int) else None,
    }


def _task_dict(row) -> dict:
    """任务行 → 给前端的 dict。

    ⚠️ 字段表在 `models/agent.py::AgentTask` 的 docstring 里也有一份**注释副本**，
    加字段时两处要一起改（本仓惯例：字段表的副本必须同步）。
    """
    return {
        "id": row.id,
        "conversation_id": row.conversation_id,
        "question": row.question or "",
        "status": row.status or "",
        "control_req": row.control_req or "",
        "answer": row.answer or "",
        "unfinished": row.unfinished or "",
        "iters": int(row.iters or 0),
        "resume_count": int(row.resume_count or 0),
        # 🆕 在等什么（只有 `waiting_event` 期间非空 —— 界面上就是「正在等采集
        # `await_ref` 跑完」那一行）。`await_kind` 是事件种类、`await_ref` 是它的 id。
        "await_kind": row.await_kind or "",
        "await_ref": row.await_ref or "",
        "await_deadline": _iso(row.await_deadline),
        # 🆕 「在场」时间戳。**前端不用它**（界面没有这一列），但**通知策略要**：
        # `runner` 落完终态后重读这一行、组装 `TaskNotice` 交给注入的通知器，
        # 而「用户还在不在场」是**站内行与站外推送共用**的唯一判据
        # （见 `alerts/task_notice.py::_stale`；2026-09-28 起两个通道同源，
        # ⚠️ 那一半原先是「站内永远写、不看它」）。
        "last_viewed_at": _iso(row.last_viewed_at),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }
