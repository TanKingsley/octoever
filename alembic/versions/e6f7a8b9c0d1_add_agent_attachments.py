"""会话附件（A1a）：建 `agent_attachments` 一张表

📐 权威稿：`docs/archive/agent-attachment-design.md`（§6 定存储与生命周期，§2/§3 定三档与单位）。

## 🔴 幂等守卫：`ensure_agent_attachment_table` 可能已经建过

运行期 `init_meta_db()` **无条件**跑那条兜底腿（「重启了新代码但没跑迁移」是常态），
那时这次 upgrade 必须**静默跳过**，否则 `op.create_table` 直接撞 "table already exists"。

⚠️ 本表的**上传端点是 fail-loud 的**（用户当场看到"解析失败"，§10.2），所以缺表
**不像记忆那样静默** —— 但兜底腿仍然不可省：缺表的表现是「上传按钮点下去报 500」，
而 500 的文案里**一个字都不会提到缺表**，排查会从"文件格式不对"一路查到"磁盘权限"。
（与 `ensure_mcp_ext_calls_table` 同一处境：**建表失败与应用层故障长得不一样，
但报出来的错都指不到真正的原因**。）

⚠️ **没有 FK / 没有 CASCADE**，理由与 `models/agent.py` 顶部**逐字相同**：
`ensure_*` 兜底是逐表 `__table__.create`，父表不存在时 MySQL 上 FK 直接报错；
且 SQLite 默认 `PRAGMA foreign_keys=OFF` ⇒ 依赖级联的用例是**空用例**。
🔴 本表还多一条自己的理由：删除是**两段式**的（§6.2 —— 先表、后文件，
失败后果不对称），靠 DB 级联就**没有"两段"可言**了。

📌 本表**入 30 天 TTL**（与 `agent_conversations` / `agent_turns` 同窗口，§6.2 第 2 条）
—— ⚠️ 与 `agent_memories` **刻意相反**（那张表不入 TTL，见它的迁移与本文件顶部）。
要挂进 `agent/retention.py` 得**单独点名**（那里的清理是逐表点名的，⛔ 不是按前缀扫），
🔴 而**这一步不在本迁移里**：迁移只建表，接线是 A1b 的活。

MySQL / SQLite 均可跑。

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-10-06 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'e6f7a8b9c0d1'
down_revision: Union[str, Sequence[str], None] = 'd5e6f7a8b9c0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ATT = "agent_attachments"

# 🔴 索引名**逐字**取自模型（列上 `index=True` 一处 + `__table_args__` 两处）：
# 兜底腿走 `__table__.create`（自动建同名索引），这条腿手工建 ⇒ 两条腿必须同构。
# ⚠️ 照**模型**数，⛔ 别照 `__table_args__` 数 —— `tenant_id` 的索引来自列上的
# `index=True`，它**不在** `__table_args__` 里，漏掉就是两条腿分叉。
_IDX = (
    ("ix_agent_attachments_tenant_id", ["tenant_id"]),
    ("ix_agent_attachments_tenant_conv", ["tenant_id", "conversation_id"]),
    ("ix_agent_attachments_tenant_user", ["tenant_id", "username"]),
)

_MYSQL_KW = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _index_names(table: str) -> set:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(table: str, name: str, cols: list) -> None:
    """幂等建索引。⚠️ 表已存在但索引缺（早期版本建的）时这条腿要能补上。"""
    if name in _index_names(table):
        return
    op.create_index(name, table, cols)


def upgrade() -> None:
    if not _has_table(_ATT):
        op.create_table(
            _ATT,
            sa.Column("id", sa.String(12), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            # 越权面（§8 S4）：空 username 一律 fail-closed。
            sa.Column("username", sa.String(64), nullable=False),
            # 作用域的第三维（§4 D3）。⛔ 不是外键，见本文件顶部。
            sa.Column("conversation_id", sa.String(12), nullable=False),
            # 原始文件名：界面展示 + `_wrap_untrusted` 的 `source=`。⛔ 绝不作为磁盘路径。
            sa.Column("filename", sa.String(255)),
            # 白名单校验的**产物**（§2.2），⛔ 不是从 filename 现切的。
            sa.Column("ext", sa.String(16)),
            sa.Column("size_bytes", sa.Integer()),
            # 🔴 解析后**字符数** —— §3 分界线的唯一单位（⛔ 不是 size_bytes）。
            sa.Column("text_chars", sa.Integer()),
            # 三档之一：image / full / chunked（§2 的**三类**输入，⛔ 不是两类）。
            sa.Column("kind", sa.String(16)),
            # ready / failed。🔴 失败必须留痕（下方 `error`），附件的失败是**用户看得见**的。
            sa.Column("status", sa.String(16)),
            sa.Column("error", sa.String(255)),
            sa.Column("created_at", sa.DateTime()),
            sa.Column("updated_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    _create_index(_ATT, "ix_agent_attachments_tenant_id", ["tenant_id"])
    _create_index(_ATT, "ix_agent_attachments_tenant_conv",
                  ["tenant_id", "conversation_id"])
    _create_index(_ATT, "ix_agent_attachments_tenant_user",
                  ["tenant_id", "username"])


def downgrade() -> None:
    if _has_table(_ATT):
        op.drop_table(_ATT)
