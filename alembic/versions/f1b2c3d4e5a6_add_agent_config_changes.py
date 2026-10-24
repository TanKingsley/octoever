"""批 14b：建 `agent_config_changes` 一张表（配置变更记录 = 评估时间线的尾端）

📐 权威稿：`docs/archive/agent-closed-loop-design.md` §4.5。

## 这张表为什么存在

`runs_timeline`（`agent/evaluation.py`）能答"第 N 次回放跑的时候用的是哪份正文"，
但答不出"**我改了、还没跑**" —— 而那正是调优闭环里最常站的位置。
本表补的就是那一格。⛔ 别把它读成审计日志：`audit_log` 记的是"人做了什么操作"，
本表记的是**平台可观测的状态迁移**（§4.5.5 已拍板），两处记同一件事必然漂。

## 🔴🔴 正文绝不入表

`skill_body` 那一条记的是**归因值**（`版本号+内容摘要前 8 位`），
⛔ 不是正文。盘是唯一真值；把几万字抄进库里等于造出**第二份真值**，
而它一定会与盘漂开（改了盘没记、`restore` 换了盘没记）。

## 🔴 幂等守卫：`ensure_agent_eval_tables` 可能已经建过

运行期 `init_meta_db()` **无条件**跑那条兜底腿（"重启了新代码但没跑迁移"是常态），
那时这次 upgrade 必须**静默跳过**，否则 `op.create_table` 直接撞
"table already exists"。⇒ 与 `e7f8a9b0c1d2` **同款**逐表守卫 + 索引补建。

⚠️ **本表不在 `agent_eval_*` 前缀下**，但仍挂那条兜底腿（`models/utilities.py`
的 tuple）—— 判据是**读者与生命周期**（同一批读者、同样不入 TTL），⛔ 不是前缀。
⇒ 两条腿必须产出**同构** schema，索引名**逐字**取自模型。

⚠️ **没有 FK / 没有 CASCADE**，理由与 `models/agent.py` 顶部逐字相同（见上一个迁移）。

MySQL / SQLite 均可跑。

Revision ID: f1b2c3d4e5a6
Revises: e7f8a9b0c1d2
Create Date: 2026-10-04 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f1b2c3d4e5a6'
down_revision: Union[str, Sequence[str], None] = 'e7f8a9b0c1d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CHANGE = "agent_config_changes"

# 🔴 索引名**逐字**取自模型的 `__table_args__`：兜底腿走 `__table__.create`
# （自动建同名索引），这条腿手工建 ⇒ 两条腿必须同构。
# ⚠️ 只有**一个**索引：查询形状恒为「本空间最近 N 条」，⛔ 不给 `tenant_id` 单开一个
# （那会被上面那个复合索引的最左前缀完全覆盖）。
_IDX = {
    _CHANGE: ["ix_agent_config_changes_tenant_created"],
}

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
    if not _has_table(_CHANGE):
        op.create_table(
            _CHANGE,
            sa.Column("id", sa.String(12), primary_key=True),
            sa.Column("tenant_id", sa.String(64), nullable=False),
            # 只有两种：`skill_body` / `skills_enabled`（见模型 docstring）。
            # ⛔ 别扩成"任意配置键" —— 那会让这张表的意义变成"什么都记"，
            # 而它的读者只问两件事：正文变没变、勾选变没变。
            sa.Column("kind", sa.String(32), nullable=False),
            # `skill_body` ⇒ 技能 id；`skills_enabled` ⇒ 空串（**已知的"没有目标"**，
            # ⛔ 不是 NULL —— NULL 的语义是"不知道"）。
            # ⚠️ **不给 `server_default`**：模型那边写的是 Python 侧 `default=""`
            # （⛔ 不是 `server_default`）⇒ 加了服务端默认值，两条腿产出的 DDL 就不同构了。
            sa.Column("target", sa.String(64), nullable=False),
            # 三态：NULL = 之前观测不到（没装过 / 读不出）；有值 = 观测到的那份。
            # ⚠️ 两列都是 JSON 且**按 `kind` 装两种形状**（str / list[str]）——
            # 刻意不套一层 `{"v": ...}`，理由见模型那段。
            sa.Column("before", sa.JSON()),
            # ⚠️ `after` 也可空：卸载是另一种终局，那里没有"新状态"。
            sa.Column("after", sa.JSON()),
            # ⚠️ 秒级、同秒并列顺序**不保证** ⇒ 界面不许对同秒的变更做先后解读
            # （见模型 docstring）。⛔ 别加 `seq` 来"修"它。
            sa.Column("created_at", sa.DateTime()),
            **_MYSQL_KW,
        )
    _create_index(_CHANGE, "ix_agent_config_changes_tenant_created",
                  ["tenant_id", "created_at"])


def downgrade() -> None:
    if _has_table(_CHANGE):
        op.drop_table(_CHANGE)
