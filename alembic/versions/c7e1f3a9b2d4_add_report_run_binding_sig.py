"""`report_runs` 补绑定签名 `binding_sig`（BR-6「上期对比」）

📐 背景：「这一期比上一期涨了多少」看起来只要按模板 id 找上一份报告即可，
实际上**不是**同一把尺子：

- 有人把某个槽位从「起数」改绑成「死亡数」⇒ 两列数都在、都算得出百分比，
  而它们根本不是一件事；
- 模板版本升级后槽位含义可能已经变了。

⇒ 存一个 `sha1(模板 id | 版本 | 排序后的绑定)`（`report/bindings.py::
binding_signature`），**签名相同才允许对比**。

## 为什么 `NOT NULL DEFAULT ''`

只有两种状态：`''` = 这一版之前跑的（当初没有这一列）⇒ 不参与对比；
非空 = 签名。⛔ 不照抄审计三列的 NULL 三态 —— 这里不存在"采了但空"，
而空签名**必须**能与真签名区分开（拿空签名去查会把任意旧报告配成上期）。

## 两条腿

- 本地元库 **alembic 托管** ⇒ 这条迁移加列；
- 服务器 **create_all 模式** ⇒ `models/report.py::ensure_report_runs_columns()` 同批补。

## 幂等

启动兜底可能先于迁移把列加好 ⇒ 加列前先自省列名。

Revision ID: c7e1f3a9b2d4
Revises: b5d9e2f7a1c3
Create Date: 2026-10-29 23:59:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c7e1f3a9b2d4'
down_revision: str | Sequence[str] | None = 'b5d9e2f7a1c3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "report_runs"

_COLUMNS = (
    ("binding_sig", sa.String(40)),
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
