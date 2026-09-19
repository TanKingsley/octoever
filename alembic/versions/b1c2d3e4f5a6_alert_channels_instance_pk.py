"""alert_channels 换实例主键：type 单列 → id(+owner_user_id)

通知渠道分层 P0。原表 `PRIMARY KEY (type)` 意味着**全库每种渠道只能存在一行**：
第二个租户调 GET /alerts/channels → store 发现本租户 0 行 → INSERT 同 type 行
→ 主键冲突 IntegrityError（生产已有 default / huggingbe 两个租户，是活的故障）。

本迁移把主键换成 `id`，并加 `owner_user_id`（'' = 租户级；非空 = 该用户的个人渠道），
唯一约束落到 `(tenant_id, owner_user_id, type)`。存量行原样保留为**租户级**。
id 由 `MD5(tenant_id || '|' || type || '|' || owner_user_id)` 前 12 位生成
（与 `alerts/store._channel_id` 同口径）。

迁移幂等（自省守卫），兼容三种存量：已被运行期 create_all 建过的库 / 已跑过本迁移的库 /
本迁移尚未跑过的库。

MySQL 专有：换主键须 `DROP PRIMARY KEY, ADD PRIMARY KEY`，SQLite 不支持 DDL 换主键。
meta 库为 MySQL；测试库由 `Base.metadata.create_all` 从模型建表、不走迁移链，
故本迁移只在真实 MySQL 上执行（与链中既有 MySQL 专有迁移同例）。

Revision ID: b1c2d3e4f5a6
Revises: f4a5b6c7d8e9
Create Date: 2026-09-19 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b1c2d3e4f5a6'
down_revision: Union[str, Sequence[str], None] = 'f4a5b6c7d8e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "alert_channels"
_UQ = "uq_alert_channels_scope"


def _columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(_TABLE)}


def _pk_cols() -> list[str]:
    return list(sa.inspect(op.get_bind()).get_pk_constraint(_TABLE).get("constrained_columns") or [])


def _unique_names() -> set[str]:
    insp = sa.inspect(op.get_bind())
    names = {c["name"] for c in insp.get_unique_constraints(_TABLE) or []}
    # MySQL 把 UNIQUE 实现为唯一索引，get_unique_constraints 可能漏报 → 并上索引名
    names |= {ix["name"] for ix in insp.get_indexes(_TABLE) or [] if ix.get("unique")}
    return names


def upgrade() -> None:
    """alert_channels 主键 type → id，加 owner_user_id 与 (tenant,owner,type) 唯一约束。"""
    if not sa.inspect(op.get_bind()).has_table(_TABLE):
        return

    cols = _columns()
    if "id" not in cols:
        op.add_column(_TABLE, sa.Column("id", sa.String(length=16), nullable=False, server_default=""))
    if "owner_user_id" not in cols:
        op.add_column(_TABLE, sa.Column("owner_user_id", sa.String(length=64), nullable=False, server_default=""))

    # 回填 id（幂等：只填空串/NULL 行）。旧主键是 type 单列 → (tenant_id, type) 必唯一，不会撞。
    # 三段拼接与 store._channel_id 逐字一致（owner_user_id 此时已由 server_default 填成 ''）。
    op.execute(
        f"UPDATE {_TABLE} SET id = SUBSTRING(MD5(CONCAT(tenant_id, '|', type, '|', owner_user_id)), 1, 12) "
        "WHERE id IS NULL OR id = ''"
    )

    if _pk_cols() != ["id"]:
        op.execute(f"ALTER TABLE {_TABLE} DROP PRIMARY KEY, ADD PRIMARY KEY (id)")

    if _UQ not in _unique_names():
        op.create_unique_constraint(_UQ, _TABLE, ["tenant_id", "owner_user_id", "type"])

    # server_default 只在回填期需要；去掉以与模型（Python 侧 default）对齐
    op.alter_column(_TABLE, "id", server_default=None)
    op.alter_column(_TABLE, "owner_user_id", server_default=None)


def downgrade() -> None:
    """回退：删唯一约束 + owner_user_id + id，主键还原为 type。

    ⚠️ 若已存在「同一 type 的多租户行」（正是本迁移要支持的场景），
    还原 PK(type) 会主键冲突而失败 —— 这是本迁移的**有意单向性**。
    """
    if not sa.inspect(op.get_bind()).has_table(_TABLE):
        return

    if _pk_cols() != ["type"]:
        op.execute(f"ALTER TABLE {_TABLE} DROP PRIMARY KEY, ADD PRIMARY KEY (type)")

    if _UQ in _unique_names():
        op.drop_constraint(_UQ, _TABLE, type_="unique")

    cols = _columns()
    if "owner_user_id" in cols:
        op.drop_column(_TABLE, "owner_user_id")
    if "id" in cols:
        op.drop_column(_TABLE, "id")
