"""按租户能力开关：tenants 加 features 列

商业分层：某客户没买爬虫，就不该能用爬虫。`features` 是 `{模块键: bool}`，
模块键复用成本模块的 `RECORD_TYPES`（nl2sql / extraction / crawl）。

🔴 **列必须可空，且绝不写 NOT NULL 默认值** —— 两条理由：
1. 存量租户读出来是 NULL/`{}`，判定函数按「**缺键 = 开**」处理（`utils/tenant_features.py`）。
   若这里写成 `nullable=False, server_default='{}'`，语义上仍是「缺键=开」，
   但一旦哪天真按「缺键=关」去改判定，升级就会瞬间关掉所有客户的模块。
2. **可空 ⇒ 回滚只需回代码、不必 down 迁移**（设计稿 §15.2）。

DDL 用自省守卫包住：运行期 `create_all` / `ensure_tenant_feature_columns` 可能已经补过列
（「重启了新代码但没跑迁移」是常态）。

MySQL / SQLite 均可跑（SQLite 支持 ADD COLUMN 加可空列）。

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-09-22 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f5a6b7c8d9e0'
down_revision: Union[str, Sequence[str], None] = 'e4f5a6b7c8d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "tenants"
_COLUMN = "features"


def _columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(_TABLE)}


def upgrade() -> None:
    """加 features 列（幂等：已存在则跳过，不报错、不覆盖已有取值）。"""
    if _COLUMN not in _columns():
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.JSON(), nullable=True))


def downgrade() -> None:
    """⚠️ 删列 = **丢掉所有租户的能力设置**，下次判定会回到「全开」。

    这正是 §15.2 说「回滚不需要 down 迁移」的原因：要回退版本时**只回代码**，
    列留着不碍事。真跑这个 downgrade 只应在确认要彻底放弃该功能时。
    """
    if _COLUMN in _columns():
        op.drop_column(_TABLE, _COLUMN)
