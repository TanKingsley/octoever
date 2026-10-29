"""`report_runs` 补产物位置三列（BR-5：`GET /reports/runs/{run_id}/file`）

📐 背景：报告生成完会把文件归档进创建者的「定期报告」会话（`AgentAttachmentStore`），
但**运行记录上没有记它在哪** ⇒ 「生成完怎么拿回来」只能去「文件」屏里翻，
而那条路按**创建者**列 —— 收件人、管理员都看不到。

## 三列各解决一件事

- `attachment_id` / `conversation_id`：文件在哪（附件 store 按 `(租户, 用户, 会话)` 作用域）。
- `plan_id`：这条是**哪个计划**跑出来的。下载授权要认「计划收件人」，
  而本表只有模板 id（`report_id`），拿模板 + 时间去猜计划是错的。

## 为什么是 `NOT NULL DEFAULT ''`（不是可空）

这三列只有两种状态：`''` = 没有（归档失败 / 这一版之前跑的 / 不是计划跑的）·
非空 = 有。归档是**成功才写**的一次性动作，不存在「采了但空」这一档
⇒ 不照抄审计三列的 NULL 三态（那三列要区分"当初没采"与"采了、空"）。

## 两条腿（与本目录其它报告表迁移同一条纪律）

- 本地元库 **alembic 托管** ⇒ 这条迁移加列；
- 服务器是 **create_all 模式**（不会给**已存在**的表加列）⇒
  `models/report.py::ensure_report_runs_columns()` 同批补这三列。

## 幂等

启动兜底可能先于迁移把列加好 ⇒ 加列前先自省列名。

Revision ID: b5d9e2f7a1c3
Revises: f4b7c9d1e3a5
Create Date: 2026-10-29 23:55:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b5d9e2f7a1c3'
down_revision: str | Sequence[str] | None = 'f4b7c9d1e3a5'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "report_runs"

_COLUMNS = (
    ("attachment_id", sa.String(32)),
    ("conversation_id", sa.String(64)),
    ("plan_id", sa.String(32)),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _TABLE not in set(inspector.get_table_names()):
        return
    existing = {c["name"] for c in inspector.get_columns(_TABLE)}
    for name, type_ in _COLUMNS:
        if name not in existing:
            op.add_column(
                _TABLE, sa.Column(name, type_, nullable=False, server_default=""))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _TABLE not in set(inspector.get_table_names()):
        return
    existing = {c["name"] for c in inspector.get_columns(_TABLE)}
    for name, _type in reversed(_COLUMNS):
        if name in existing:
            op.drop_column(_TABLE, name)
