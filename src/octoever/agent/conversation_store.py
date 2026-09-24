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

    def owns(self, conv_id: str) -> bool:
        """这个 id 在**当前作用域**内存在吗 —— 端点层据此把越权翻译成 404。"""
        from ..models.base import get_meta_session
        from ..models.agent import AgentConversation as ConvModel

        session = get_meta_session()
        try:
            return self._conv_query(session).filter(ConvModel.id == conv_id).count() > 0
        finally:
            session.close()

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
        """
        cap = int(settings.agent_context_answer_max)
        n = int(settings.agent_context_turns) if limit is None else int(limit)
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
        字段表的另一份副本在 `models/agent.py::AgentTurn.trace` 的注释里，**两处要同步**。
        """
        return {
            "id": row.id,
            "seq": int(row.seq or 0),
            "question": row.question or "",
            "answer": row.answer or "",
            "trace": list(row.trace or []),
            "unfinished": row.unfinished or "",
            "iters": int(row.iters or 0),
            "elapsed_ms": int(row.elapsed_ms or 0),
            "created_at": row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
        }
