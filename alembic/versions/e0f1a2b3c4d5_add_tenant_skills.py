"""技能：tenants 加 skills 列（触发式提示词片段）—— ⚠️ 该功能已于同日撤下

🔴🔴 **先读这段：本迁移对应的功能已经不存在了，但这个文件必须保留。**

「技能」（触发式提示词片段，界面名「技能」）在 2026-09-22 上线当天就被整包撤下
（理由：与语义层职责重叠，且两个相邻概念抬高了管理员的理解成本）。代码在
git 历史 `65738c2` / `v0.108.0`，将来若要复活可以捡回来。

**保留本文件（而不是删掉它）是刻意的**：生产库的 `alembic_version` 字面就是
`e0f1a2b3c4d5`（这条真跑过，而且它就是当时的 head）。删掉这个文件 ⇒ head 退回
`d9e0f1a2b3c4`，而生产库的版本指针仍指着 `e0f1a2b3c4d5` ⇒ **该库上任何 alembic
命令都会报 `Can't locate revision identified by 'e0f1a2b3c4d5'`**（含部署流程里的
`upgrade head`），只能手工 UPDATE `alembic_version` 才能救回来。
⇒ **撤功能时删代码、不删迁移。**

**同样刻意的是：没有新写一条 drop 列的迁移。** `tenants.skills` 现在是个**惰性孤儿列**
（模型里已无对应字段，没有任何代码读它）。为删一个不占查询路径的可空 JSON 列，
在生产库跑一次不可逆的破坏性 DDL —— 收益为零、风险非零。留着它，复活时还能直接用。

下面的原始说明仅为历史记录：

一条技能 = 一组**触发词** + 一段**指令正文**。用户提问命中触发词 ⇒ 这段指令被拼进
SQL 生成的提示词，AI 因此改变做法（输出格式 / 业务口径 / 列名风格）。
记录 `{skill_id: {name, instruction, triggers, match_mode, priority, enabled,
builtin_id, version, created_at, updated_by}}`。缺键 = 无技能生效（空集），方向与同表
的 `skill_packs` 相同、与 `features` 相反。

列可空、绝不写 NOT NULL 默认值（同 ① 的 f5a6b7c8d9e0 与 ④ 的 d9e0f1a2b3c4 的论证：
回滚只需回代码，不必 down 迁移）。不做任何数据迁移。

DDL 全部用自省守卫包住：运行期 `create_all` / `ensure_tenant_feature_columns`
可能已经补过列（「重启了新代码但没跑迁移」是常态）。

MySQL / SQLite 均可跑（都支持 ADD COLUMN 加可空列）。

Revision ID: e0f1a2b3c4d5
Revises: d9e0f1a2b3c4
Create Date: 2026-09-22 12:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e0f1a2b3c4d5'
down_revision: Union[str, Sequence[str], None] = 'd9e0f1a2b3c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_TABLE = "tenants"
_TENANT_COLUMN = "skills"


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    """加列（幂等：已存在则跳过，不报错、不覆盖已有取值）。"""
    if _TENANT_COLUMN not in _columns(_TENANT_TABLE):
        op.add_column(_TENANT_TABLE, sa.Column(_TENANT_COLUMN, sa.JSON(), nullable=True))


def downgrade() -> None:
    """⚠️ 删列 = **丢掉全部技能配置**（包括租户手写的那几条）。

    与 ① f5a6b7c8d9e0 / ④ d9e0f1a2b3c4 同款：要回退版本时**只回代码**，列留着不碍事。
    真跑这个 downgrade 只应在确认要彻底放弃该功能时。
    """
    if _TENANT_COLUMN in _columns(_TENANT_TABLE):
        op.drop_column(_TENANT_TABLE, _TENANT_COLUMN)
