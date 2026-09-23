"""外部工具（第三方 MCP server）的**调用记录**。

## 为什么需要这张表（P1 硬配额的计数载体）

`mcp_ext` 的 P0 只做「接进来」，**一次调用都不留痕**。硬配额要求「今日调了多少次」，
而 crawl 那套之所以能"聚合"（`crawl/quota.py::used_today`），是因为它**本来就有**
`crawl_runs` / `crawl_run_rounds` 两张运行历史表可 `SUM` —— 外部调用**一张都没有**。
所以这里必须新建，别无选择。

顺带解掉设计稿 §8.2 一直没落点的「per-server 调用记录，便于排查第三方问题」：
`server_id` / `tool` / `ok` / `elapsed_ms` 四列就是为排障留的。

## 🔴 口径三条（写错了不会报错，只会算错）

**1. `started_at` 是**本地自然日**口径**，与 `crawl/quota.py` 一致。别一个用 UTC 一个用本地
—— 两者的「今日 00:00」差 8 小时，跨零点的那批调用会**两边都算或两边都不算**。

**2. 配额是「调用量」口径，不是「成功率」口径** ⇒ `ok=False` 的调用**照样计入**。
所以 `ok` 这一列只服务排障，**绝不参与任何配额判定**（拿它过滤 = 失败调用不花钱的错觉）。

**3. 只有**真的拨号出去**的调用才落行。被 `guard.check_url` 拦下、被 `pre_check` 拒绝的
根本没出网，记了就变成「安全闸门在吃配额」—— 管理员会发现限额被一堆从未发生的调用耗尽。
落点因此定在 `loader._handler` 的 `finally`，且**在 guard 检查之后**。
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

_MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


class McpExtCall(Base):
    """一行 = 一次真的拨号出去的外部工具调用。"""

    __tablename__ = "mcp_ext_calls"
    __table_args__ = (
        # 🔴 复合索引**定义在模型里**（不是只写在迁移里）：
        # `ensure_*`（`models/utilities.py`）走 `__table__.create`、迁移走 `op.create_index`，
        # 两条腿必须产出**同构**的 schema。只写在迁移里的话，
        # 那个「重启了新代码但没跑迁移」的库会缺索引 —— 而配额查询正好走它。
        # 形状照 `models/crawl.py:53`：尾部带 id 让同秒多行也有确定顺序。
        Index("ix_mcp_ext_calls_tenant_started", "tenant_id", "started_at", "id"),
        Index("ix_mcp_ext_calls_tenant_server_started",
              "tenant_id", "server_id", "started_at", "id"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    # 配额按它聚合（本表的**唯一**配额维度）
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # per-server 上限 + 排障（「哪个第三方在反复失败」）
    server_id: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    # 远端工具名。⚠️ 存的是**远端**给的名字（不是 `mcp__<sid>__<tool>` 那个合成名）——
    # 排障时要拿它去对第三方的文档与日志。
    tool: Mapped[str] = mapped_column(String(128), default="")
    # ⚠️ 只服务排障，**绝不参与配额判定**（见模块 docstring 第 2 条）
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    # 🔴 本地自然日口径（见模块 docstring 第 1 条）
    started_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
