"""cost_records 补 cached_tokens 列（成本口径 ①：把 prompt 前缀缓存命中的输入 token 记下来）。

## 为什么是一列新列，而不是复用 `image_count`

`cost_records` **没有任何 JSON / 自由文本列**（16 列全强类型）⇒ 零 DDL 无处落脚。
`image_count` 今天恒 0、且计价公式从不读它，看着可以「零迁移复用」—— 但**不做**：
那句注释的意思是「**还没**算」，真落地图片计价的那一刻，图片数已被覆盖、且被覆盖的值
**已落库**，回不去。本仓对「复用孤儿列」有成文禁令（`models/utilities.py` 讲
`tenants.skills` 那段：复用 = 把「看到它 = 遗迹不是待办」那条注释变成错的）。

## ⚠️ 这一列**只做展示**，不进计价

provider 的 `prompt_tokens` 是「命中 + 未命中」的**总数**（实测 2064 = 1920 + 144），
而 `input_tokens` 记的就是它 ⇒ 缓存那部分已经按未命中单价记过一笔，再算一次就是**双算**。
⇒ 预算巡检、告警、`limit_action="block"` 的行为**逐字不变**；本迁移只让偏差**可见**，不修偏差。

## 🔴 幂等守卫：`ensure_cost_record_cache_columns` 可能已经补过

运行期 `init_meta_db()` **无条件**跑那条 `ensure_*` 腿（「重启了新代码但没跑迁移」是常态），
那时这次 upgrade 必须静默跳过 —— 否则撞 MySQL 1060 duplicate column。
⚠️ 本仓存量的三个补列迁移（`a5b6c7d8e9f0` / `b6c7d8e9f1a2` / `f4a5b6c7d8e9`）用的是
**无保护**的 `op.add_column`，在同样场景下会失败。本文件**不重复那个写法**；
存量那三个是**已登记的待办**，⛔ 不在本迁移里顺手动它们（越界）。

🔴 **可空、无默认值**：`NULL` = 不知道（历史行 / 不上报缓存的 provider），
`0` = 确实没命中。写成 `NOT NULL DEFAULT 0` 会把前者静默变成后者，而界面
（以及聚合命中率的分母）**必须把两者分开**。

MySQL / SQLite 均可跑。

Revision ID: d4e5f6a7b8c9
Revises: bb22cc33dd44
Create Date: 2026-09-26 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4e5f6a7b8c9'
down_revision: Union[str, Sequence[str], None] = 'bb22cc33dd44'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "cost_records"
# 与 `models/cost.py::CostRecord.cached_tokens` / `models/utilities.py::_COST_RECORD_CACHE_DDL`
# **同构**（两条腿必须产出同样的 schema）。
_CACHED_DDL = ("cached_tokens", "INTEGER NULL")


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # ⚠️ 表可能不存在（裸库上只跑迁移链时）—— 那这一列由 ORM 的 `create_all` 建出来，
    # 模型自己就带着它（两条腿同构），跳过是**安全**的。照 `bb22cc33dd44` 第 4 步的写法。
    if not _has_table(_TABLE):
        return
    col, ddl = _CACHED_DDL
    if col not in _columns(_TABLE):     # ← `ensure_cost_record_cache_columns` 可能已经补过
        op.execute(f"ALTER TABLE {_TABLE} ADD COLUMN {col} {ddl}")


def downgrade() -> None:
    """回退：删列。

    ⚠️ 本仓惯例：**回退版本时只回代码、别跑 downgrade** —— 这一列没有别处备份，删了就
    永久失去「哪些调用命中了前缀缓存」的观测（历史行本来就 `NULL`，删列后更无法事后区分）。
    """
    if not _has_table(_TABLE):
        return
    if "cached_tokens" in _columns(_TABLE):
        op.execute(f"ALTER TABLE {_TABLE} DROP COLUMN cached_tokens")
