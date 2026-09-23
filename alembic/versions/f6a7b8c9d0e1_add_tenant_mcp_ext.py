"""⑤ 外部工具：tenants 加 mcp_ext 列（按租户开通第三方 MCP 工具）

`tenants.mcp_ext` —— 形状 `{"enabled": bool}`，**缺键 = 未开通**。

🔴 **本列是 tenants 三个授权面列里唯一「默认给全就会变成安全事故」的一个。**
`features` 缺键 = 开（多给几个模块，用户立刻看得见）；`skill_packs` 缺键 = 未安装；
而本列的语义是「**允不允许把本租户的数据发给平台外的第三方**」——
缺键按「开」处理等于给所有存量空间静默开通一个外部工具面，**没有任何人点过同意**
（设计稿 R4）。所以列可空 + 判定侧 fail-closed，两道都留。

列必须可空、绝不写 NOT NULL / server_default（与 ① f5a6b7c8d9e0、④ d9e0f1a2b3c4 同款论证：
回滚只需回代码，列留着不碍事）。⚠️ 本迁移**没有数据迁移段** —— 不存在需要回填的存量语义。

DDL 用自省守卫包住：运行期 `ensure_tenant_feature_columns` 可能已经补过列
（「重启了新代码但没跑迁移」是常态，那条路径同样会补这一列）。

Revision ID: f6a7b8c9d0e1
Revises: aa11bb22cc33
Create Date: 2026-09-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f6a7b8c9d0e1'
down_revision: Union[str, Sequence[str], None] = 'aa11bb22cc33'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_TABLE = "tenants"
_TENANT_COLUMN = "mcp_ext"


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    """加列（幂等：已存在则跳过，不报错、不覆盖已有取值）。"""
    if _TENANT_COLUMN not in _columns(_TENANT_TABLE):
        op.add_column(_TENANT_TABLE, sa.Column(_TENANT_COLUMN, sa.JSON(), nullable=True))


def downgrade() -> None:
    """⚠️ 删列 = 丢掉所有租户的「已开通外部工具」标记。

    与 ① / ④ 同款：要回退版本时**只回代码**（判定函数读不到就按「关」处理，
    行为等价于"全都没开通"），列留着不碍事。
    """
    if _TENANT_COLUMN in _columns(_TENANT_TABLE):
        op.drop_column(_TENANT_TABLE, _TENANT_COLUMN)
