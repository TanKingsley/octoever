"""智能调度的会话持久化 —— 读写的**唯一入口**。

## 🔴 作用域内置在这个类里，不在调用方

构造时就收 `tenant_id` + `username`，**每个查询自带这两个条件**（照
`conversation/store.py` 的 `ConversationStore._tenant_id` 那套）。
这一点是安全边界，不是风格问题：`conversation_id` 从**客户端**来，
若「先按 id 取出来、再比对归属」，别人的行已经被读进进程了，多一层泄漏面。
所以所有方法都只在「这个租户 + 这个用户」的桶里查，取不到返回 `None` /
空列表，由调用方翻译成 **404**。

🔴 **404 而不是 403**：沿用 `api/routes_alerts.py:_require_rule_in_scope` 的成文教义 ——
**「不存在」与「不归你」在调用方看来必须是同一件事**。403 等于承认「这条 id 存在，
只是不归你」，拿 id 试一遍就能枚举出别人建了哪些线程。

## 与 `conversation/store.py` 的关系

**不复用它，也不复用它的 `build_history_digest`。**

- `ConversationStore` 面向 NL2SQL 的轮次（sql / rows / columns），agent 轮次用不上；
- `build_history_digest`（`conversation/contextualizer.py`）名字很像就是干这个的，
  但它的 `_turn_summary` 只认 `key_insight` / `columns_summary` / `row_count` ——
  agent 轮次**这三个一个都没有** ⇒ 每轮回灌成 `R1: [0 rows]`，**模型答案根本没进上下文**，
  而用例会「看起来通过」。🔴 **别复用它**，也别把答案塞进 `key_insight` 假冒。

复用的是**姿势**：`get_meta_session()` + `try/finally close`（不用上下文管理器）、
`uuid4().hex[:12]` 主键、`datetime.now()` 秒级时间戳。
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from ..config import settings

logger = logging.getLogger(__name__)

#: `GET /agent/conversation` 单次最多回吐多少轮（防长线程整表回吐 answer + trace JSON）。
MAX_RESTORE_TURNS = 200

#: `GET /agent/conversations` 一次最多列出多少条线程（硬上限、超出截断，**无 `offset`**）。
#: 照 `task_store.MAX_LIST_TASKS = 100` 的先例。100 条 × 30 天 TTL 够不着需要翻页的规模。
MAX_LIST_CONVERSATIONS = 100

#: 线程标题的列宽（`models/agent.py` 的 `title` 是 `String(200)`）。
#: 自动标题只写 40 字，**改名**可以用满这一列 ⇒ 行内显示靠 CSS 截断，⛔ 不值得为它改列。
MAX_CONVERSATION_TITLE = 200


class AgentConversationStore:
    """一个 (租户, 用户) 桶内的 agent 会话读写。"""

    def __init__(self, tenant_id: str, username: str):
        self._tenant_id = tenant_id
        self._username = username

    # ── 内部：带作用域的基础查询 ────────────────────────────────
    def _conv_query(self, session):
        """**所有**线程查询都从这里出发 —— 作用域只在这一处定义，别在调用方再写一遍。"""
        from ..models.agent import AgentConversation as ConvModel

        return session.query(ConvModel).filter(
            ConvModel.tenant_id == self._tenant_id,
            ConvModel.username == self._username,
        )

    # ── 写 ────────────────────────────────────────────────────
    def create(self, title: str = "") -> str:
        """新建一条**空**线程，返回 id。

        两个调用点：`POST /agent/conversation`（用户点「新对话」）与
        `POST /agent/run` 收到 `conversation_id=null` 时的**懒建**。

        ⚠️ 刻意**不**在 `(tenant_id, username)` 上加唯一约束：那是「每人恒定一条线程」
        的语义（=清空当前线程），与 D1 拍板的**轮转**（新对话 = 另起一条）直接冲突 ——
        加了就建不出第二条，用户点「新对话」会撞唯一键。
        """
        from ..models.base import get_meta_session
        from ..models.agent import AgentConversation as ConvModel

        conv_id = uuid.uuid4().hex[:12]
        now = datetime.now()
        session = get_meta_session()
        try:
            last_seq = (
                self._conv_query(session)
                .order_by(ConvModel.seq.desc())
                .with_entities(ConvModel.seq)
                .first()
            )
            row = ConvModel(
                id=conv_id, tenant_id=self._tenant_id, username=self._username,
                title=title or "新对话",
                seq=int(last_seq[0] or 0) + 1 if last_seq else 1,
                created_at=now, updated_at=now,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
        return conv_id

    def append_turn(
        self,
        conv_id: str,
        *,
        question: str,
        answer: str,
        trace: list | None = None,
        unfinished: str = "",
        iters: int = 0,
        elapsed_ms: int = 0,
        task_id: str = "",
        max_iters: int = 0,
        total_timeout_ms: int = 0,
        rounds: list | None = None,
        scenario_ids: list | None = None,
        skill_versions: dict | None = None,
        charts: list | None = None,
        graphs: list | None = None,
    ) -> bool:
        """落一轮问答，并推进线程的 `title`（首轮）与 `updated_at`。

        🔴 返回 `bool` 而不是抛异常：调用方在 SSE 流里，**DB 抖动不该连累
        一个已经生成好的答案**（见 `api/routes_agent.py` 的落库位置说明）。
        `False` = 没落上（线程不属于你 / 线程没了 / 写库失败）。

        🔴 `seq` 是线程内自增，**排序的唯一真实依据**：`created_at` 是秒级，
        同一秒落两轮时 `ORDER BY created_at` 顺序不确定。

        🆕 阶段 2 的两个新参数（都**只追加**，既有调用方不传 ⇒ 与之前逐字同行为）：

        - `task_id` —— 这一轮属于哪个 `agent_tasks` 行（**子链接**，可空；降级路径
          下没有任务行 ⇒ 空串）。⛔ **不是外键**：任务行会被清理而轮次不该被连带删。
        - `max_iters` —— 本轮**实际**用的轮次上限。🔴 `0` = **未知**，且**刻意不回填**
          存量行：那些行生成时的配置今天已不可知，按当前配置编一个会让复盘拿到
          「看起来精确的错数」，而这一列存在的全部意义就是消灭这种错数
          （见 `models/agent.py::AgentTurn.max_iters`）。
        - 🆕 `rounds` —— 每个「要了工具的轮」里模型自己说的话 `[{iter, text}]`，
          Trace 面板靠它回答「为什么又开了一轮」。
          🔴 **不传 ⇒ 存 `NULL`，不存 `[]`**（下面 INSERT 那行因此是 `None if … else …`
          而不是习惯性的 `list(rounds or [])`）：`NULL` = **没有这个信息**（存量行、
          以及不追踪轮次正文的调用方），`[]` = **有这个信息、但每轮都没说话**。
          这两个在库里**存得住**（列可空），所以别在第一道口子上把前者压成后者
          —— 那正是这一列刻意不用 `DEFAULT '[]'` 要躲的错结论
          （见 `models/agent.py::AgentTurn.rounds`）。
          ⚠️ 但 REST 载荷把两者都收敛成 `[]`（`_turn_dict` 的 `or []`）：
          前端只需要一个数组，多给一个"未知"三态就会多一条没人处理的 `null` 分支。
          这是**有意的不对称**，不是漏了。
        - 🆕 `scenario_ids` —— 本轮**模型实际看见**的方案 id（归因列，见
          `models/agent.py::AgentTurn.scenario_ids`）。
          🔴 与 `rounds` **同一套三态语义**：不传 ⇒ 存 `NULL` = **未知**
          （加这一列之前的存量行；以及 `run_agent` 读配置失败、或从**旧快照**恢复的那些轮），
          `[]` = 知道、且这一轮一条方案都没挂上。⛔ 别把前者压成后者。
          ⚠️ 与 `rounds` 的另一处不同：**它暂时不上 REST**（`_turn_dict` 里没有它）——
          这一批只做**采集**，读面（按方案分组的评估）是批 8 的事，
          而"没有生产消费者就不付前端契约成本"是本仓的明确纪律。
        """
        from sqlalchemy import func as sa_func

        from ..models.base import get_meta_session
        from ..models.agent import AgentConversation as ConvModel
        from ..models.agent import AgentTurn as TurnModel

        session = get_meta_session()
        try:
            # 先确认线程在当前作用域内 —— 越权/不存在的 id 一律不落库
            conv = self._conv_query(session).filter(ConvModel.id == conv_id).first()
            if conv is None:
                return False

            last = (
                session.query(sa_func.max(TurnModel.seq))
                .filter(TurnModel.conversation_id == conv_id,
                        TurnModel.tenant_id == self._tenant_id)
                .scalar()
            )
            now = datetime.now()
            session.add(TurnModel(
                id=uuid.uuid4().hex[:12],
                tenant_id=self._tenant_id,
                conversation_id=conv_id,
                seq=int(last or 0) + 1,
                question=question,
                answer=answer,
                trace=list(trace or []),
                unfinished=unfinished or "",
                iters=int(iters or 0),
                elapsed_ms=int(elapsed_ms or 0),
                task_id=task_id or "",
                max_iters=int(max_iters or 0),
                # 🔴 毫秒（列名带单位）。调用方传的已经是毫秒（`loop.py` 乘过 1000）。
                total_timeout_ms=int(total_timeout_ms or 0),
                # 🆕 `None` 保持 `None`（⇒ 库里是 NULL = **没有这个信息**）；
                # 给了列表才落 JSON。**别写成 `list(rounds or [])`** —— 那会把
                # 「不知道」写成「知道，且空」，见形参说明里那条分界。
                rounds=None if rounds is None else list(rounds),
                # 🆕 `None` 保持 `None`（= 未知，见形参说明）。⛔ 别写成 `list(... or [])`。
                scenario_ids=None if scenario_ids is None else list(scenario_ids),
                # 🆕 版本 map（`{技能 id: "1.0.0"}`）。**与上一列逐字同款**：
                # `None` 保持 `None`（= 版本未知），⛔ 别写成 `dict(... or {})` ——
                # `{}` 是"知道、且一条都没挂"，两者在读侧进**不同**的分组。
                skill_versions=None if skill_versions is None else dict(skill_versions),
                # 🆕 S10b-B2：答案里的图（`[{"src", "option"}]`）。**同款三态**：
                # `None` 保持 `None`（= 没有这个信息，存量行 / 手搓 out 的调用方），
                # ⛔ 别写成 `list(charts or [])`。
                charts=None if charts is None else list(charts),
                # 🆕 P2-①：研判图（`[{idx, question, seeds, graph, legend, stats,
                # steps, truncated, brief, termination}]`）。**与上一列逐字同款**：
                # `None` 保持 `None`（= 没有这个信息），⛔ 别写成 `list(graphs or [])`。
                graphs=None if graphs is None else list(graphs),
                created_at=now,
            ))
            # 首轮问句当前 40 字当标题（口径同 `ConversationStore.create` 的「新对话」）
            if not conv.title or conv.title == "新对话":
                conv.title = (question or "").strip()[:40] or "新对话"
            conv.updated_at = now
            session.commit()
            return True
        except Exception as e:  # noqa: BLE001 —— 落库失败不该冒泡进 SSE 流
            session.rollback()
            logger.warning(f"[agent] 落库失败（会话 {conv_id}）：{e}")
            return False
        finally:
            session.close()

    def rename(self, conv_id: str, title: str) -> bool:
        """改线程标题。`False` = 线程不归你 / 不存在（调用方翻 **404**）。

        🔴 **为什么不额外做"拒绝空串"**：那一条在**端点层**（空 / 全空白 ⇒ 400），
        这里不再判一次。理由与 `turns_by_task` 的 `!= ""` 同源 ——
        同一道判断写在两处，就有两份可以**各自漂移**的真值；
        而这里的职责只有一句：**在作用域内找到这一行、把 title 换成给的值**。
        ⚠️ 但要是调用方真传了空串，下游 `append_turn:202` 的
        `if not conv.title or conv.title == "新对话"` 会把它当"没标题"重新覆盖
        ⇒ 用户会看到「我改的名字自己变回去了」。⇒ **那道理必须在端点层焊死**。

        🔴🔴 **刻意不碰 `updated_at`**：它是列表的**排序键**
        （`current()` 的 `updated_at DESC, seq DESC, id DESC`），bump 的话用户改完名字，
        那一行会**当着他的面跳到最上面**。
        ⚠️ 代价如实记着：**改名不延长 TTL**（`retention.py` 按 `updated_at` 判超期）。
        这是对的 —— 改名不是"又聊了一次"；但只要之后又提了一个问题，
        `append_turn` 照常 bump，那条线程就正常续命。
        """
        from ..models.base import get_meta_session
        from ..models.agent import AgentConversation as ConvModel

        session = get_meta_session()
        try:
            row = self._conv_query(session).filter(ConvModel.id == conv_id).first()
            if row is None:
                return False
            row.title = title
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete(self, conv_id: str) -> int | None:
        """删掉一条线程**连同它所有的轮次**，返回删掉的轮次数。

        `None` = 线程不归你 / 不存在（调用方翻 **404**）。

        🔴 **两件事必须在同一个事务里**（照 `retention.py:28-31` 那条既有不变式）：
        「conversations 与 turns 必须同批删」，理由正是它写的
        「左栏还有一个会话，**点进去是空的**」。删一半（先删线程再删轮次、中间失败）
        会正好造出那个状态。

        🔴 **`conversation_id` 是普通列、没有外键也没有 CASCADE**
        （`models/agent.py:18` 写明了理由）⇒ **没有"数据库帮我删轮次"这回事**，
        轮次必须显式删。⛔ 别以为 DB 会级联。

        🔴 **返回值就是审计要的「轮次数」**（`routes_agent.py` 那条删除端点的 detail
        「删会话 1 条 / 轮次 N」）。一次 `COUNT` 是顺手的，⛔ 别让调用方再查一遍 ——
        删完之后再数就只会数到 0。

        🔴🆕 **连带撤掉这条对话贡献的长期记忆**（设计稿 §8.3）。挂在这里而不是
        路由里，理由是**入口不止一个**（今天有 HTTP，将来还会有租户注销的级联）；
        放路由 ⇒ 第二个入口必然漏掉，而漏掉的表现是「记忆还在，来源对话已经没了」
        ——一条再也说不清出处的记忆。

        ⚠️ **摘来源不在上面那个事务里**（记忆是另一张表、走自己的 session，
        硬塞进来要跨 store 共享 session，代价远大于收益）。**这是刻意的**：
        它失败后的残留态正是设计稿 §3.1 第 3 条已经预期的「来源已过期」态
        ——记忆仍读得到、也仍能被「清空我的记忆」删掉。`detach_sources` 自己
        吞异常并记 warning（本仓后台动作的通用纪律），⛔ 别在这里改成外抛：
        对话**已经删成功**了，为它回滚等于「点删除没反应」。

        🔴🆕 **连带删掉这条对话挂着的附件**（附件设计稿 §6.2 第 1 条），**同一处、
        同一理由**：入口不止一个。挂在这里而 TTL 那条是**另一个**调用点
        （`agent/retention.py::cleanup_tenant` 自己 `DELETE FROM agent_conversations`，
        **绕过本方法**）⇒ ⛔ 别以为补了这一处就覆盖全了。
        ⚠️ 附件是**真删**（行 + 文件），不像记忆那样"摘来源、空了才删"——
        附件的来源就是它自己那条会话，会话没了它就没有存在的意义。
        ⚠️ 同样在**事务之外**、同样吞异常：那一刻对话已经删成功了。
        """
        from ..models.base import get_meta_session
        from ..models.agent import AgentConversation as ConvModel
        from ..models.agent import AgentTurn as TurnModel

        session = get_meta_session()
        try:
            row = self._conv_query(session).filter(ConvModel.id == conv_id).first()
            if row is None:
                return None
            n = (
                session.query(TurnModel)
                .filter(TurnModel.conversation_id == conv_id,
                        TurnModel.tenant_id == self._tenant_id)
                .delete(synchronize_session=False)
            )
            session.delete(row)
            session.commit()
            turns = int(n or 0)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        # 事务**已经提交**之后才动记忆与附件 —— 见上面那段说明。
        self._detach_memories(conv_id)
        self._purge_attachments(conv_id)
        return turns

    def _detach_memories(self, conv_id: str) -> None:
        """把 `conv_id` 从长期记忆的来源列表里摘掉，列表空掉的条目真删（§8.3）。

        ⚠️ `conv_id` 是**空串**时**什么都不做**：`detach_sources` 把空串定义成
        **无效输入**（≠ `None`，`None` 才是「清空全部」）⇒ 这里递一个空串过去
        只会换回一条 warning，语义上没有意义；但**更要紧的是**将来若有人
        「顺手」把空串归一成 `None`，删一条对话就会**静默清空这个人的全部记忆**
        （`memory_store.detach_sources` 的 docstring 详述了这条红线）。
        所以这里**显式挡一道**，让那条红线在调用点也看得见。
        """
        if not conv_id:
            return
        try:
            from .memory_store import AgentMemoryStore

            detached, deleted = AgentMemoryStore(self._tenant_id, self._username).detach_sources(conv_id)
        except Exception as e:  # noqa: BLE001 —— 见 delete() 的说明：绝不外抛
            logger.warning("🧠 删会话时记忆来源未摘掉（连接 %s）: %s", conv_id, e)
            return
        if detached or deleted:
            logger.info("🧠 删会话 %s 连带：摘掉 %d 个来源、真删 %d 条记忆",
                        conv_id, detached, deleted)

    def _purge_attachments(self, conv_id: str) -> None:
        """把 `conv_id` 名下的附件**真删**（行 + 目录），附件设计稿 §6.2 第 1 条。

        ⚠️ 与 `_detach_memories` 是**两条不同的纪律**，⛔ 别照着那条改这条：

        - 记忆：**摘来源**，"列表空了才真删" —— 一条记忆可以同时来自好几条会话，
          直接删会把别人贡献的那部分一起抹掉；
        - 附件：**直接删** —— 一份附件的来源就是它自己那次上传、那条会话，
         会话没了它就没有意义，没有"另一个来源"这回事。

        🔴 `conv_id` 空串时**什么都不做**（同 `_detach_memories`）：空串在
        `purge_for_conversations` 里会拼出 `data/{tenant}/agent_attach/` 那个
        **共用目录**（所有会话都挂在它下面）⇒ 删它是一次**跨会话误伤**。
        那一边已经有显式挡板，这里再挡一道，让红线在调用点也看得见。
        """
        if not conv_id:
            return
        try:
            from .attachments import purge_for_conversations

            rows = purge_for_conversations(self._tenant_id, [conv_id])
        except Exception as e:  # noqa: BLE001 —— 见 delete() 的说明：绝不外抛
            logger.warning("📎 删会话时附件未清掉（连接 %s）: %s", conv_id, e)
            return
        if rows:
            logger.info("📎 删会话 %s 连带：删掉附件 %d 条", conv_id, rows)

    # ── 读 ────────────────────────────────────────────────────
    def current(self) -> tuple[str, list[dict]]:
        """当前线程（`updated_at` 最新）+ 它的轮次，供前端**刷新恢复**。

        无线程 ⇒ `("", [])`。**不是异常**：新用户首屏就是这个状态。

        排序 `updated_at DESC, seq DESC, id DESC` —— 后两个是秒级并列时的兜底：
        用户点完「新对话」若在同一秒内刷新，只按 `updated_at` 会**随机**拿回旧线程。
        """
        from ..models.base import get_meta_session
        from ..models.agent import AgentConversation as ConvModel

        session = get_meta_session()
        try:
            row = (
                self._conv_query(session)
                .order_by(ConvModel.updated_at.desc(), ConvModel.seq.desc(),
                          ConvModel.id.desc())
                .first()
            )
            conv_id = row.id if row else ""
        finally:
            session.close()

        if not conv_id:
            return "", []
        return conv_id, self.turns(conv_id, limit=MAX_RESTORE_TURNS)

    def list_threads(self, limit: int = MAX_LIST_CONVERSATIONS) -> list[dict]:
        """本用户可见的线程列表，`updated_at DESC, seq DESC, id DESC`。

        🔴🔴 **空线程必须筛掉，而且筛选发生在 `.limit()` **之前**。**
        这不是性能偏好，是**正确性**：`.limit(100)` 拿回 100 条之后再在 Python 里
        筛掉空线程，那么库里明明有 300 条非空线程，也可能返回 **0 条**
        —— 用户看到空列表，以为记录没了，**且不报错**。

        ✅ **这里的"筛"就是那个 `JOIN` 本身**：`JOIN` 是 **INNER**，
        零轮次的线程根本进不了结果集 ⇒ 它在 SQL 里、在 `GROUP BY` 与 `LIMIT` 之前，
        不需要第二条 `HAVING`。

        ⚠️⚠️ **这道筛有两道护栏，实测过（2026-10-05）**：
        · 护栏 ① 是 `JOIN` 的 INNER 语义；
        · 护栏 ② 是 `WHERE` 里的 `TurnModel.tenant_id == self._tenant_id`
          —— 它压在**右侧表**的列上，SQL 语义等价于把外连接**又拽回内连接**
          （NULL 行上的 `=` 结果是 NULL ⇒ 整行被 `WHERE` 刷掉）。
        ⇒ **只把 `join()` 改成 `outerjoin()`，列表行为一个字节都不变**（当场跑过，用例仍绿）。
        真要弄坏它，得**同时**把租户条件从 `WHERE` 挪进 `ON` —— 而那正是做外连接时的
        **自然写法**，所以这个坏法**很现实**。
        ⇒ 变异装置里对应的那条**是两处改动**，不是"改个 join"；
        ⛔ 别写成"join 改 outerjoin ⇒ 变红"（跑不红，会让人误以为用例没覆盖）。
        守它的用例：`test_list_threads_excludes_empty_threads`（store 侧）
        ＋ `test_list_conversations_excludes_empty_threads`（端点侧）。

        ⚠️ 为什么非要筛：`create()` **立刻建行**（用户点一次「新对话」就多一条零轮次、
        标题 `"新对话"` 的行）。⛔ **不能靠"把 `create()` 改懒建"来消灭它们** ——
        那正是 **P1-E1**（点完「新对话」不提问就刷新 ⇒ 被 `current()` 拉回旧线程）
        修掉的可复现 bug，见 `models/agent.py` 与 `agent-design.md:610`。

        🔴 **`turns` 是一个 SQL `COUNT`，⛔ 不是 `len(self.turns(id))`**：
        `turns()` 有 `limit=MAX_RESTORE_TURNS`（200）⇒ 长线程会**算少**；
        被 TTL 删过早期轮次的更会算少 —— 而"算少"正好把**轮次跳号**这个事实藏起来
        （前端要靠它提示「更早的记录已按留存策略清理」）。
        顺带：它和上面那个 `JOIN` 共用同一次聚合，**不多一次查询**。

        ⚠️ 返回的 `turns` 是**轮次数**（整数），与 `turns()` 那个返回轮次数组的方法
        **不是一个东西** —— 名字撞得很近，读的时候留意。
        """
        from sqlalchemy import func as sa_func

        from ..models.base import get_meta_session
        from ..models.agent import AgentConversation as ConvModel
        from ..models.agent import AgentTurn as TurnModel

        session = get_meta_session()
        try:
            rows = (
                session.query(ConvModel, sa_func.count(TurnModel.id))
                .join(TurnModel, TurnModel.conversation_id == ConvModel.id)
                .filter(ConvModel.tenant_id == self._tenant_id,
                        ConvModel.username == self._username,
                        TurnModel.tenant_id == self._tenant_id)
                .group_by(ConvModel.id)
                # 排序三键照抄 `current()`：`updated_at` 是秒级，同秒并列时
                # 只按它会**随机**排序（`seq` 的列注释详述了同一个理由）。
                .order_by(ConvModel.updated_at.desc(), ConvModel.seq.desc(),
                          ConvModel.id.desc())
                .limit(max(1, int(limit)))
                .all()
            )
            return [
                {
                    "conversation_id": c.id,
                    "title": c.title or "",
                    "turns": int(n or 0),
                    "updated_at": c.updated_at.isoformat() if c.updated_at else "",
                    "created_at": c.created_at.isoformat() if c.created_at else "",
                }
                for c, n in rows
            ]
        finally:
            session.close()

    def turns(self, conv_id: str, limit: int = MAX_RESTORE_TURNS) -> list[dict]:
        """线程内的轮次，**按 `seq` 正序**（时间顺序，供整段还原）。

        🔴 **`JOIN` 到线程表做作用域校验，不是只按 `conversation_id` 取。**
        只按 `conversation_id` + `tenant_id` 过滤是不够的：同租户的**另一个用户**
        拿同一个 id 就能读到 —— 而 `tenant_id` 相同恰恰是最常见的情况。
        （这是写完首版后被 `test_another_user_cannot_read_turns` 抓出来的真漏洞。）
        放在这一处而不是每个调用方各写一遍，是为了让**所有**读路径天然安全。

        🔴 `ORDER BY seq` 而不是 `created_at` —— 见模块抬头与 `AgentTurn.seq` 的说明。
        按 `seq DESC` 取前 N 条再反转 = 「最近 N 轮」且保持时间序。
        """
        from ..models.base import get_meta_session
        from ..models.agent import AgentConversation as ConvModel
        from ..models.agent import AgentTurn as TurnModel

        session = get_meta_session()
        try:
            rows = (
                session.query(TurnModel)
                .join(ConvModel, ConvModel.id == TurnModel.conversation_id)
                .filter(TurnModel.conversation_id == conv_id,
                        TurnModel.tenant_id == self._tenant_id,
                        ConvModel.tenant_id == self._tenant_id,
                        ConvModel.username == self._username)
                .order_by(TurnModel.seq.desc(), TurnModel.id.desc())
                .limit(limit)
                .all()
            )
            return [self._turn_dict(r) for r in reversed(rows)]
        finally:
            session.close()

    def turns_by_task(self, task_id: str, limit: int = MAX_RESTORE_TURNS) -> list[dict]:
        """某个**任务**产生的轮次，按时间正序 —— 供「按任务维度回放轨迹」。

        🔴 **与 `turns()` 同一条所有权纪律**：`JOIN agent_conversations` 且
        `ConvModel.username == self._username`。⛔ 只按 `task_id + tenant_id` 过滤是不够的
        —— 同租户的另一个用户拿同一个 `task_id` 就能读到（`turns()` 的 docstring 记着
        这条是被 `test_another_user_cannot_read_turns` 抓出来的真漏洞）。
        调用方那层还有 `_require_task` 钉任务归属，但**这里仍要加**：两道判据同源时是冗余，
        不同源时是唯一的护栏，而代价只是一次本来就在同一事务里的 JOIN。

        🔴 **`task_id` 为空串的行必须排除**（`models/agent.py` 的 `TaskId` 列注释：
        阶段 1 的存量行与不产生 task 的老路径都留空）。少了 `!= ""` 那一句，
        一次 `turns_by_task("")` 会把**所有历史无任务轮次**都捞回来 ——
        与上面那条越权是同一个形状。⇒ 所以**没有**「开头 `if not task_id: return []`」的早返回：
        那道判断写在 SQL 里才是唯一载荷，写在 Python 里会让这个过滤条件变成永不生效的装饰。

        🔴 **`ORDER BY created_at, seq`（双键）而不是只按 `seq`**：`seq` 是**线程内**自增
        （`models/agent.py` 的 `Seq` 注释），跨会话不单调。一个任务的轮次**理论上**只落在一个
        会话里（`runner.py` 传的 `task_id` 唯一对应一次建行），但这一点不值得用排序去赌
        —— 双键的代价为零。⛔ 别把它简化成单键。

        返回形状与 `turns()` **逐字相同**（共用 `_turn_dict`）：前端拿它按轮渲染，
        两种来源的字段若不同，就会出现「刷新恢复的样子」和「回放的样子」不一样。
        """
        from ..models.base import get_meta_session
        from ..models.agent import AgentConversation as ConvModel
        from ..models.agent import AgentTurn as TurnModel

        session = get_meta_session()
        try:
            rows = (
                session.query(TurnModel)
                .join(ConvModel, ConvModel.id == TurnModel.conversation_id)
                .filter(TurnModel.task_id == task_id,
                        TurnModel.task_id != "",
                        TurnModel.tenant_id == self._tenant_id,
                        ConvModel.tenant_id == self._tenant_id,
                        ConvModel.username == self._username)
                .order_by(TurnModel.created_at.asc(), TurnModel.seq.asc())
                .limit(limit)
                .all()
            )
            return [self._turn_dict(r) for r in rows]
        finally:
            session.close()

    def owns(self, conv_id: str) -> bool:
        """这个 id 在**当前作用域**内存在吗 —— 端点层据此把越权翻译成 404。"""
        from ..models.base import get_meta_session
        from ..models.agent import AgentConversation as ConvModel

        session = get_meta_session()
        try:
            return self._conv_query(session).filter(ConvModel.id == conv_id).count() > 0
        finally:
            session.close()

    def _context_turns(self) -> int:
        """本空间配置的记忆轮数；**未配置 / 读失败 ⇒ 回落 `settings.agent_context_turns`**。

        🔴 **读配置失败必须回落，不能冒泡**：这条路径在每次 `POST /agent/run` 都要走
        （拼上下文），而"多带/少带几轮历史"是**质量**问题，让它变成"提问直接 500"
        是拿一个必需功能去赌一个可选配置的可读性。
        `AgentConfigStore.context_turns` 自己也是 fail-open 的（畸形 ⇒ `None`），
        这里再兜一层是因为**那个 store 本身也可能抛**（缺列 / 库抖动 / 空间被删）。

        ⚠️ **一次提问一次 DB 读**（`Tenant.config` 没有进程内缓存），
        而这一层是每轮**迭代**调不到的（`history()` 在流开始前调一次）——
        如实记着这个代价，⛔ 别为此在 `agent/` 里自建一份租户配置缓存
        （第二份真值 + 失效时机没人管）。
        """
        try:
            from ..utils.agent_config_store import get_agent_config_store

            configured = get_agent_config_store().context_turns(self._tenant_id)
        except Exception as e:  # noqa: BLE001 —— 见 docstring：读不到就该回落，不该挡问答
            logger.warning(f"[agent] 读记忆轮数配置失败，回落进程默认值：{e}")
            return int(settings.agent_context_turns)
        # 🔴 `None` 才回落，⛔ **别写成 `configured or int(settings...)`** —— `0` 是
        # 合法取值（"这一轮不带上历史"），`or` 会把它静默换成默认轮数。
        return int(settings.agent_context_turns) if configured is None else configured


    def history(self, conv_id: str, limit: int | None = None) -> list[tuple[str, str]]:
        """拼模型上下文用的历史 —— 最近 N 轮的 `(问句, 答案)`，时间顺序。

        🔴 三条护栏都在这里，别在调用方重做：

        1. **`unfinished` 非空的轮次整条跳过**。它是超时/迭代耗尽的**截断**答案，
           当完整答案回灌会让模型把半截结论当事实继续推 —— 这比注入更常见。
        2. **答案按 `agent_context_answer_max` 截断并标注**。不标注的话模型以为说完了。
        3. **只回吐「问句 + 最终答案」**，不含任何工具轮次（本表根本没存，见 `AgentTurn`）。

        ⚠️ 历史里的问句是**用户的合法指令**，不是不可信内容 —— 所以这里**不做**
        `untrusted_document` 之类的包裹（那是 KB 文档的待遇）。护栏在 `loop.py` 里
        由 `_HISTORY_FRAME` 那条固定说明承担。

        ## 🆕 `limit is None` ⇒ 取**本空间配置**的轮数（工作台「记忆轮数」）

        优先级：**显式 `limit` 形参 > 空间配置 > 平台默认**。形参最高优先是刻意的
        （既有调用方/用例靠它精确控制取几轮，⛔ 别让它被配置盖掉）。
        """
        cap = int(settings.agent_context_answer_max)
        n = self._context_turns() if limit is None else int(limit)
        if n <= 0:
            return []

        out: list[tuple[str, str]] = []
        # 多取一些再筛：`unfinished` 的轮次会被丢掉，只取 n 条可能凑不满。
        for t in self.turns(conv_id, limit=max(n * 3, n)):
            if t["unfinished"]:
                continue
            ans = t["answer"] or ""
            if cap > 0 and len(ans) > cap:
                ans = ans[:cap] + "…（答案过长已截断）"
            out.append((t["question"] or "", ans))
        return out[-n:] if n else []

    # ── 序列化 ────────────────────────────────────────────────
    @staticmethod
    def _turn_dict(row) -> dict:
        """🔴 `trace` 与 SSE `tool_result` 事件**共有的键**必须逐字一致
        （`tool` / `ok` / `elapsed_ms` / `summary`）—— 前端拿它重绘过程卡，
        不一致就会出现「实时渲染的样子」和「刷新后恢复的样子」不一样。

        ⚠️ `trace` **不止那四个**：还有 `args`（截断 160）与 `iter`（0 基轮次号）。
        后两个**只在库里**（SSE 那边用 `idx="轮.slot"`）⇒ 本函数**原样透传**，
        不做任何裁剪（调试面板正是靠 `iter` 还原"第 N 轮调了哪几个工具"）。
        🆕 批 10 又多了 `attempts`（实际尝试次数，1 = 没重试）—— 它**两边都有**
        （SSE 与 `trace` 都发），且是唯一一个**可能缺席**的键（本行上线前的 `trace` 行没有）
        ⇒ 读方按「**不知道**」渲染，⛔ 不许 `or 1` 兜底。
        字段表的另一份副本在 `models/agent.py::AgentTurn.trace` 的注释里，**两处要同步**。
        """
        return {
            "id": row.id,
            "seq": int(row.seq or 0),
            "question": row.question or "",
            "answer": row.answer or "",
            "trace": list(row.trace or []),
            # 🆕 每轮模型正文 `[{iter, text}]`，前端把它按 `iter` 并进 `trace` 的轮分组
            # —— 「实时那一遍」（SSE `done` 帧）与「刷新那一遍」（这里）**形状必须一致**，
            # 理由与上面 `trace` 那条逐字相同。
            # 🔴 `or []` **是必须的**（不是习惯性防御）：列可空、且**存量行就是 NULL**
            # （当时"模型说了什么"根本不存在）⇒ 少了它，一次刷新就在前端炸
            # `null.length`（模型那列的 `Mapped[list | None]` 就是为这条留的口子）。
            "rounds": list(row.rounds or []),
            # 🆕 S10b-B2：这一轮答案里的图（`[{"src", "option"}]`）。
            # 🔴 与 SSE `done` 帧的 `charts` **形状一致**（同为 `or []`）——
            # 「实时那一遍」与「刷新那一遍」画出来必须是同一张图，理由同 `rounds`。
            # ⚠️ `or []` 在这里把「未知（NULL）」与「没有图（[]）」收敛成一档：
            # 前端对两者的行为**完全相同**（保留围栏源码），所以不需要三态。
            "charts": list(row.charts or []),
            # 🆕 P2-①：这一轮的研判图。与 SSE `entity_graph` 的 `done` 帧**同形**
            # （前端 `restore()` 用同一份画法重画，见 `ChatView.restore()`）。
            # ⚠️ `or []` 与上面 `charts` 同一条口径：未知（NULL）与"没有图（[]）"
            # 在前端走**同一条**分支（不画图），不需要三态。
            "graphs": list(row.graphs or []),
            "unfinished": row.unfinished or "",
            "iters": int(row.iters or 0),
            "elapsed_ms": int(row.elapsed_ms or 0),
            "created_at": row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
        }
