"""④ 技能包：tenants 加 skill_packs 列 + 三张语义表加来源列

技能包 = 本仓已有三遍的「内置内容 + 租户覆盖」模式的第四个用户。本迁移只做数据面的两件事：

1. `tenants.skill_packs` —— 已装记录 `{pack_id: {version, installed_at, installed_by}}`。
   🔴 **与 features 同表但缺省语义相反**：features 缺键 = **开**（① 商业分层），
   skill_packs 缺键 = **未安装**（空集）。两者绝不能合并成一个 dict。
   列必须可空、绝不写 NOT NULL 默认值（回滚只需回代码，见 ① 的 f5a6b7c8d9e0 同款论证）。

2. `semantic_terms` / `semantic_metrics` / `semantic_relations` 各加
   `pack_id` + `pack_version` —— 「哪一行由哪个包带来」。

   🔴 **只加列，绝不回填**（设计稿 R5）：存量行的 `pack_id IS NULL` 语义**正确** =
   手工创建的行。`pack_id = ?` 是卸载的**唯一**安全判据（设计稿 D5）——
   `NULL = 'x'` 在 SQL 里为 NULL 不为真，所以卸载永远碰不到手工行。
   写一段「数据迁移」去回填历史行，等于把手工行标成包行，卸载时被一并删掉。
   ⚠️ 因此本迁移**没有**数据迁移段，downgrade 也只 drop 列。

DDL 全部用自省守卫包住：运行期 `create_all` / `ensure_tenant_feature_columns` /
`ensure_semantic_pack_columns` 可能已经补过列（「重启了新代码但没跑迁移」是常态）。

MySQL / SQLite 均可跑（都支持 ADD COLUMN 加可空列）。

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
Create Date: 2026-09-22 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd9e0f1a2b3c4'
down_revision: Union[str, Sequence[str], None] = 'c8d9e0f1a2b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_TABLE = "tenants"
_TENANT_COLUMN = "skill_packs"

#: 三张语义业务表 —— 各加两列来源。
_SEMANTIC_TABLES = ("semantic_terms", "semantic_metrics", "semantic_relations")
_PACK_COLS = (("pack_id", sa.String(length=64)), ("pack_version", sa.String(length=16)))


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    """加列（幂等：已存在则跳过，不报错、不覆盖已有取值）。"""
    if _TENANT_COLUMN not in _columns(_TENANT_TABLE):
        op.add_column(_TENANT_TABLE, sa.Column(_TENANT_COLUMN, sa.JSON(), nullable=True))

    for table in _SEMANTIC_TABLES:
        existing = _columns(table)
        for col, coltype in _PACK_COLS:
            if col not in existing:
                # 可空、无 server_default —— `pack_id IS NULL` 就是「手工行」这个语义本身。
                op.add_column(table, sa.Column(col, coltype, nullable=True))


def downgrade() -> None:
    """⚠️ 删列 = **丢掉全部装载记录与来源标记**，卸载能力随之失效。

    与 ① 的 f5a6b7c8d9e0 同款：要回退版本时**只回代码**，列留着不碍事。
    真跑这个 downgrade 只应在确认要彻底放弃该功能时。
    """
    for table in _SEMANTIC_TABLES:
        existing = _columns(table)
        for col, _ in _PACK_COLS:
            if col in existing:
                op.drop_column(table, col)

    if _TENANT_COLUMN in _columns(_TENANT_TABLE):
        op.drop_column(_TENANT_TABLE, _TENANT_COLUMN)
