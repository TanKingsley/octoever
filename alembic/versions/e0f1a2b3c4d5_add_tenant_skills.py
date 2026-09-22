"""技能：tenants 加 skills 列（触发式提示词片段）

一条技能 = 一组**触发词** + 一段**指令正文**。用户提问命中触发词 ⇒ 这段指令被拼进
SQL 生成的提示词，AI 因此改变做法（输出格式 / 业务口径 / 列名风格）。

本迁移只做一件事：`tenants.skills` —— 记录 `{skill_id: {name, instruction, triggers,
match_mode, priority, enabled, builtin_id, version, created_at, updated_by}}`。

🔴 **缺键 = 无技能生效**（空集）。方向与同表的 `skill_packs` **相同**、与 `features`
**相反**（features 缺键 = 开）。三者的对照表写在 `utils/tenant_skills.py::skills_of`
的 docstring 里。列必须可空、绝不写 NOT NULL 默认值 —— 同 ① 的 f5a6b7c8d9e0 与
④ 的 d9e0f1a2b3c4 的论证：回滚只需回代码，不必 down 迁移。

🔴 **不做任何数据迁移**：不存在「默认技能」这种东西，空列就是正确初值。
写一段回填反而会给所有存量租户凭空灌入内置技能，静默改变每一次查询的输出。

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
