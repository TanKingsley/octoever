"""智能调度**长期记忆**（设计稿 `docs/archive/agent-long-term-memory-design.md` §4.2 / §4.3 定稿）。

一张表：`agent_memories`。

## 🔴 为什么另立一张表，⛔ 不塞进 `agent_turns` / `agent_conversations`

三条理由**各自独立成立**，任一条都够：

1. **生命周期相反**。`agent_conversations` / `agent_turns` 在 30 天 TTL 内
   （`agent/retention.py` 第 ③ 条），而长期记忆**恰恰是跨越那个窗口才成立的东西**
   —— 被 30 天口径清掉 = 这个功能归零。与 `agent_eval_*` 同一处境（那也是长期资产，
   见 `models/agent_eval.py` 与 `retention.py` 顶部那段"评估四张表不入 TTL"）。
2. **读者与形态不同**。`conversation_store.history()` 读 `AgentTurn` 拼的是
   **本轮的问答对**、注入形态是 `Human/AI` 交替的消息；记忆是**跨轮次、跨会话**的
   独立陈述句、注入形态是一段文本块（§5.1/§5.2）。两者不是同一个东西。
3. **写入时机不同**。轮次是每次问答**同步**落库、失败要响；记忆是**写侧**抽取的产物，
   失败必须**不冒泡**（照 `conversation_store.append_turn` 返回 `bool` 的先例，§6.1）。

## 🔴 `source_conversation_ids` 是**列表**，而且**不是外键**

删一条对话只**摘掉来源**、列表**空了**才真删条目（§4.4）。由此两条硬约束：

- 列是 `JSON` **列表**（⛔ 不是单个 id）：同一条记忆可以被**多个**会话共同贡献，
  摘掉其中一个不能带走整条记忆。
- ⛔ **不做 FK、不 JOIN `agent_conversations`**。理由有两条，都与本仓既有的坑同源：
  TTL 会把那些会话行删掉 ⇒ JOIN 会**凭空少行**（记忆跟着消失）；而 FK 在本仓
  **两次**已知的静默失效（`models/agent.py` 顶部逐字写着：`ensure_*` 兜底是逐表
  `__table__.create`，父表不存在时 MySQL 直接报错；且 SQLite 默认
  `PRAGMA foreign_keys=OFF` ⇒ 依赖级联的用例是**空用例**）。
  ⇒ 匹配一律**按值取交集**：来源行已经不在了，那个 id 只是**永远匹配不上**，不报错。

## 🔴 `superseded_by` 是 v2 的预留，v1 恒为 `NULL`

v1 的去重是**归一化哈希的等值比对**（§7）：命中就**不写**。
v2 要让模型判断"这条是新增还是替换第 K 条"，那时被替换的行**保留**、由 `superseded_by`
指向新行。⚠️ **因此 `content_hash` ⛔ 不能加唯一约束** —— v2 下新旧两行哈希必然相同，
唯一约束会当场把 v2 的路堵死。v1 靠 `(tenant_id, username, content_hash)` 这个
**普通复合索引**查"在册行"（`superseded_by IS NULL`）来判重，足够了。
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

_MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


class AgentMemory(Base):
    """一条长期记忆：**自包含的陈述句** + 它的来源。"""

    __tablename__ = "agent_memories"
    # 🔴 索引写在**模型**里（⛔ 不是只写在迁移里）——理由与 `agent_eval_*` 那几处
    # **逐字相同**：兜底腿走 `__table__.create`，它只带模型上声明的索引；
    # 只写迁移的话，「重启了新代码但没跑迁移」的库会**缺索引**，
    # 而那是**没有任何红灯**能查出来的一种不一致（两条腿的 schema 分了叉）。
    __table_args__ = (
        # 读取主路径：注入时按 `(tenant_id, username)` 取这个人的全部记忆。
        Index("ix_agent_memories_tenant_user", "tenant_id", "username"),
        # v1 去重的落点：同一 (租户, 人) 下按哈希找**在册**行（`superseded_by IS NULL`）。
        Index("ix_agent_memories_tenant_user_hash",
              "tenant_id", "username", "content_hash"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # 🔴 归属到**人**，与 `agent_conversations.username` 同一口径。
    # ⛔ **绝不回落空串**：空串在 `(tenant_id, username)` 下是一个**桶**，
    # 会让同租户所有取不到用户名的调用者共用一份记忆 —— A 的事实进 B 的提示词。
    # （会话那边由端点层 400 挡掉；记忆这边由 `memory_store` 的写入口挡。）
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    # 条目原文。注入时**原样**进提示词，⛔ 不做拼接/改写。
    # ⚠️ 包不包 `<untrusted_document>` 是**注入侧**的事（§5.2，与历史问句**刻意相反**），
    # 不在这一层 —— 这一层只保证"存的是什么、取出来就是什么"。
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 归一化哈希（`memory_store.normalize_content()` 的产物）。与 `content` 同源，
    # 但**不存在"改了内容要同步更新"的问题**：本表**没有编辑面**
    # （§13 明确不做记忆浏览/编辑）⇒ 要改就是删一行 + 写一行。
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # 🔴 **列表**，且**不是外键**（理由见模块 docstring 顶部）。
    # ⚠️ 写法与 `AgentTurn.trace` 逐字同款：`default=list`（Python 侧默认），
    # DDL 上是**可空 JSON** ⇒ 迁移那条腿必须照此声明，否则两条腿 schema 不同构。
    source_conversation_ids: Mapped[list] = mapped_column(JSON, default=list)
    # 产生这条记忆的那一轮（`agent_turns.seq`）。⚠️ **只作溯源，⛔ 不参与任何查询条件**
    # —— 轮次行会被 TTL 删掉，拿它当过滤条件就是"记忆跟着轮次一起消失"。
    source_turn_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # v2 预留：被哪一条取代。v1 **恒为 `NULL`**（v1 命中即不写，见模块 docstring）。
    superseded_by: Mapped[str | None] = mapped_column(String(12), default=None)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
