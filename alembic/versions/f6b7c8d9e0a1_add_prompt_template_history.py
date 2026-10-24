"""问数模板版本历史（P1-1）：建 `prompt_template_history` 一张表

## 为什么是独立表（而不是给 `prompt_templates` 加列）

`prompt_templates` 是**多模板库**（用户能建 N 个、能选默认），一个"当前值"语义的表；
版本历史是**一对多**的时间序列。塞进去要么用 JSON 列（没法按版本排序/裁剪），
要么加 `prev_id` 自链表（等于把这张表变成两份语义混用）。独立表还有个直接好处：
**删模板时历史不必跟着走**（历史是审计物证，⛔ 别让它随被审计对象一起消失）。

## 🔴 `version` 在这一边，`prompt_templates` **不加列**

用户部署是 **create_all 模式**（无 `alembic_version`）：`create_all` 只建缺失的表，
**不会给已存在的表加列** —— 加列就得再补一条 `ensure_*_column` 兜底腿。而版本号
本来就是历史序列的属性（最大 version + 1），不需要第二个真值源。

## 🔴 幂等守卫：`ensure_prompt_template_history_table` 可能已经建过

运行期 `init_meta_db()` **无条件**跑那条兜底腿（「重启了新代码但没跑迁移」是常态），
那时这次 upgrade 必须**静默跳过**，否则 `op.create_table` 直接撞 "table already exists"。

⚠️ **没有 FK / 没有 CASCADE**：兜底腿是逐表 `__table__.create`，父表不存在时 MySQL 上
FK 直接报错；且本表刻意要在父行删除后存活（审计物证）。

MySQL / SQLite 均可跑。

Revision ID: f6b7c8d9e0a1
Revises: e3f4a5b6c7d8
Create Date: 2026-10-24 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'f6b7c8d9e0a1'
down_revision: Union[str, Sequence[str], None] = 'e3f4a5b6c7d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TBL = "prompt_template_history"

_MYSQL_KW = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

# 🔴 索引名**逐字**取自模型（两处都是列上的 `index=True`，`__table_args__` 里没有）：
# 兜底腿走 `__table__.create` 会自动建同名索引，这条腿手工建 ⇒ 两条腿必须同构。
_IDX = (
    ("ix_prompt_template_history_template_id", ["template_id"]),
    ("ix_prompt_template_history_tenant_id", ["tenant_id"]),
)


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
    if not _has_table(_TBL):
        op.create_table(
            _TBL,
            sa.Column("id", sa.String(12), primary_key=True),
            # 被留档的模板 id。⛔ 不是外键，见本文件顶部。
            sa.Column("template_id", sa.String(64), nullable=False),
            # 冗余存租户：模板 id 里**没有**租户哈希 ⇒ 没有它就答不出归属。
            sa.Column("tenant_id", sa.String(64), nullable=False),
            # 这一份快照对应的版本号（1 起）。当前版本 = 本表最大 version + 1。
            sa.Column("version", sa.Integer(), default=0),
            # 四段可编辑内容**整份**快照：只退 system_prompt 会留下"名称/User Prompt 还是新的"。
            sa.Column("name", sa.String(128)),
            sa.Column("description", sa.String(512)),
            sa.Column("system_prompt", sa.Text()),
            sa.Column("user_prompt", sa.Text()),
            sa.Column("author", sa.String(64)),
            sa.Column("created_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    for name, cols in _IDX:
        _create_index(_TBL, name, cols)


def downgrade() -> None:
    if _has_table(_TBL):
        op.drop_table(_TBL)
