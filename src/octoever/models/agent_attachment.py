"""智能调度**会话附件**（设计稿 `docs/archive/agent-attachment-design.md` §6 定稿）。

一张表：`agent_attachments`。**只存元数据**，字节与解析产物落在
`data/{tenant_id}/agent_attach/{conversation_id}/` 下（§6.1）。

## 🔴 为什么另立一张表，⛔ 不塞进 `agent_conversations` / `agent_turns`

两条理由各自独立成立：

1. **生命周期与轮次**不同**（但**都在 30 天窗口内**）**。附件随对话删除（§6.2 第 1 条）
   也随 TTL 过期（第 2 条），与 `agent_turns` 同窗口 —— 这一点与 `agent_memories`
   **刻意相反**（记忆是长期资产、不入 TTL）。⛔ 别因为"同窗口"就把它并进
   `agent_turns`：一轮问答最多一条 `agent_turns` 行，而一次提问可以挂十个附件
   ⇒ 并进去就得开十行或塞 JSON，两种写法都会让"这一轮到底带了哪些文件"失去单一真值。
2. **读者与形态不同**。`conversation_store.history()` 读 `AgentTurn` 拼的是
   **问句/答案文本对**（`list[tuple[str, str]]`）；附件是**每轮重新注入的不可信块**
   （`loop.py::_memory_block` 的同形兄弟，§1）。⚠️ 这一点是**安全边界**，不是风格：
   附件内容一旦混进问句文本，下一轮就会以**最高信任级**从历史回灌（§8 S1）。

## 🔴 没有 FK、没有 CASCADE —— 与 `models/agent.py` 顶部**逐字相同**的理由

`ensure_*` 兜底腿是**逐表** `__table__.create`，父表不存在时 MySQL 上 FK 直接报错；
且 SQLite 默认 `PRAGMA foreign_keys=OFF` ⇒ 依赖级联的用例是**空用例**。
⇒ 删除一律**显式**做（§6.2），⛔ 别以为 DB 会帮我删。

## 🔴 三样东西必须一起想清楚：`kind` / `text_chars` / `status`

- `kind` —— 解析**当场**判定的三档之一（`image` / `full` / `chunked`，§2）。
  🔴 **存判定结果而不是每轮现算**：判定依据是**文件的属性**，不是问题的属性
  （§2 末句），而且 `chunked` 那一档要建索引 —— 那是上传时的一次性工作。
- `text_chars` —— 解析后**字符数**。🔴 **这是 §3 分界线的唯一单位，⛔ 不是
  `size_bytes`**：一个 2MB 的扫描版 PDF 可能只解析出 3000 字，而一个 200KB 的
  纯文本有 15 万字 ⇒ 拿字节做分界就是那条"单位错"的老坑（错 6.7 倍那次同族）。
- `status` —— `ready` / `failed`。🔴 **失败必须留痕**（`error` 列），
  因为附件的失败是**用户看得见**的（§10.2：解析中 / 已就绪 / 解析失败 / 不支持的类型
  四态都要显示）—— ⛔ 不许像记忆那样 fail-quiet：记忆丢了只是"锦上添花"，
  附件丢了是"这份文件白传了"，而 fail-quiet 会让它表现成"用户自己没传"。
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

_MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

#: `kind` 的三个合法取值（设计稿 §2 的**三类输入**，⛔ 不是两类）。
#: 🔴 图片是**第三类**：它既不解析成文本、也不分片检索。
KIND_IMAGE = "image"
KIND_FULL = "full"        # 小文本：解析后全量进上下文
KIND_CHUNKED = "chunked"  # 大文本：解析 → 分片 → 向量检索取相关片段

#: `status` 的两个合法取值。⚠️ 没有"解析中"这一档是**刻意的**：
#: 解析在上传请求里同步完成（第一期），落库时非 ready 即 failed
#: ⇒ 存一个中间态就必然要处理"进程崩在中间态留下永远解析中的行"。
#: 将来若改异步，那时再加第三态并同时补一条"僵尸行"清理。
STATUS_READY = "ready"
STATUS_FAILED = "failed"


class AgentAttachment(Base):
    """一份上传的附件：元数据 + 它的处理判定。"""

    __tablename__ = "agent_attachments"
    # 🔴 索引写在**模型**里（⛔ 不是只写在迁移里）——理由与 `agent_memories` / `agent_turns`
    # 那几处**逐字相同**：兜底腿走 `__table__.create`，它只带模型上声明的索引；
    # 只写迁移的话，「重启了新代码但没跑迁移」的库会**缺索引**，
    # 而那是**没有任何红灯**能查出来的一种不一致（两条腿的 schema 分了叉）。
    __table_args__ = (
        # 读取主路径：注入时按**会话**取这次对话挂着的附件（§4 D3：检索作用域=会话级）。
        Index("ix_agent_attachments_tenant_conv", "tenant_id", "conversation_id"),
        # 第二个读路径：文件板块按**用户**列自己的文件（§4 D3：可见性=用户级）。
        # 🔴 「检索作用域」与「可见性」是**两个量，⛔ 别合并**（§4 D3）——
        # 合并的表现是把一个会话的隐私文件悄悄喂进另一个会话。
        Index("ix_agent_attachments_tenant_user", "tenant_id", "username"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # 🔴 越权面（§8 S4）：**空 username 一律 fail-closed**，照 `agent_memories` 的做法。
    # 与 tenant_id 一起构成"这条附件属于谁"的完整边界 —— tenant 只管到空间，
    # 同一空间里两个用户不能互看附件。
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    # 🔴 作用域的第三维（§4 D3）。⚠️ 它**不是外键**：删对话时我们**显式**删附件
    # （§6.2，先表后文件），而不是靠 DB 级联 —— 理由见模块顶部。
    conversation_id: Mapped[str] = mapped_column(String(12), nullable=False)
    # 原始文件名。两个用途：界面展示 + `_wrap_untrusted` 的 `source=`。
    # 🔴 **绝不作为磁盘路径**（那是 `id` 的活）—— 用户上传的名字可以含 `../`
    # 或中文/空格，直接拼路径就是一次路径穿越。
    filename: Mapped[str] = mapped_column(String(255), default="")
    # 校验通过的后缀（小写、不含点）。🔴 它是**白名单校验的产物**（§2.2），
    # 不是从 `filename` 现切出来的 —— 前者是封闭集合，后者是开放集合。
    ext: Mapped[str] = mapped_column(String(16), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    # 解析后字符数。🔴 §3 分界线的**唯一单位**（⛔ 不是 size_bytes，见模块顶部）。
    text_chars: Mapped[int] = mapped_column(Integer, default=0)
    # 三档之一（`KIND_*`）。⚠️ 是**字符串**而不是枚举/整数：
    # 存量行将来新增一档时，读侧按"认不出就当未知"渲染即可，⛔ 不需要数据迁移。
    kind: Mapped[str] = mapped_column(String(16), default="")
    status: Mapped[str] = mapped_column(String(16), default="")
    # 失败原因（**给用户看的一句话**，不是栈）。非空 ⇔ `status == STATUS_FAILED`
    # 是**约定**而不是约束 —— ⛔ 别加 CHECK：本仓的建表两条腿（迁移 / 兜底）
    # 要产出同构 schema，加约束会让其中一条腿变成一个容易漏改的地方。
    error: Mapped[str] = mapped_column(String(255), default="")
    # 🆕 2026-10-07 —— **卸下**（detach）。`NULL` = 挂在这条对话上；非空 = 用户把它从
    # 输入框上方撤下来了。🔴 **⛔ 不等于删掉**：行还在、字节还在、解析产物还在、
    # 「文件」屏照样列它、照样下载得回来 —— 只是**这一条对话**不再把它喂给模型。
    #
    # 🔴 为什么必须有这一列（而不是"前端不显示就完了"）：附件注入的取数范围是
    #   `(租户, 用户, 会话)`（§4 D3），**没有**"这一轮挂哪几份"这个维度。
    #   前端自己藏起来的话，行照旧被 `load()` 取到 ⇒ 模型读着用户以为已经清掉的文件，
    #   而**界面上没有任何东西能显示出这件事** —— 那正是本仓最忌讳的"界面说假话"
    #   （同族：解析失败被渲染成"没传"、读失败被渲染成"没有文件"）。
    #   ⇒ 状态必须落在**行**上，三处读面（注入 / 附件条 / 文件屏）才有同一个真值。
    #
    # ⚠️ **可空、无 `DEFAULT`**（同 `_TURN_ROUNDS_DDL` 的理由，⛔ 不是 `DEFAULT 0`
    #   那种"未知"哨兵）：形状天然分得开 —— `NULL` = 挂着（存量行的正确语义，⛔ 不需要
    #   回填），非空 = 卸下且**记下了什么时候卸的**（"这次对话别再读它"是个**用户动作**，
    #   时间点是有信息量的；而"未知"这一档在这里**不可达**）。
    detached_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
