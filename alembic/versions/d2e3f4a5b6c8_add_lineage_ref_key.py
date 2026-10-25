"""批 1-2 修：`data_lineage_edges` 唯一索引从五列搬到 `ref_key`（sha256）

📐 权威稿：`docs/archive/platform-capability-batch1-design.md` §2。

## 为什么改

`e7c8d9f0a1b2` 把唯一索引直接建在
`tenant_id + edge_kind + from_ref(512) + to_ref(512) + task_id` 上。MySQL/utf8mb4
下这是 **4736 字节**，超过 InnoDB 的 3072 上限 ⇒ `ERROR 1071 Specified key was too
long`，**索引在 MySQL 上根本建不出来**。SQLite 不限制 ⇒ 测试全绿，问题被掩盖。

`ref_key` = 那五列的 sha256（64 字符定长）。唯一键改成 `(tenant_id, ref_key)`：
语义不变、两种库都能建。写入口见 `admin/lineage.py::lineage_ref_key`。

## 三件事，顺序不能换

1. 补列（`NOT NULL DEFAULT ''`，存量行才有落脚点）；
2. 回填空 `ref_key`（⛔ 不改写已有非空值 —— 那可能是更早一版算法算的，覆盖会造出重复）；
3. 建唯一索引。**建之前先查重复**：旧库上索引从未真正存在过 ⇒ 可能已有同一身份的多行，
   直接建会失败。重复时不建、只告警，⛔ 迁移不许替人删数据。

⚠️ 回填用的是本文件里**冻结的**一份算法副本。改了 `admin/lineage.py` 那份而不动这里，
存量行与新写入行就会算成两种身份 ⇒ `test_live_algorithm_matches_frozen_copy` 会红。

Revision ID: d2e3f4a5b6c8
Revises: c1d2e3f4a5b8
Create Date: 2026-10-25 02:00:00.000000

"""
from typing import Sequence, Union

import hashlib

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd2e3f4a5b6c8'
down_revision: Union[str, Sequence[str], None] = 'c1d2e3f4a5b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_EDGES = "data_lineage_edges"
_UX_NAME = "ux_data_lineage_identity"
_UX_COLS = ["tenant_id", "ref_key"]
_KEY_SEP = "\x1f"


def _ref_key(tenant_id: str, edge_kind: str, from_ref: str,
             to_ref: str, task_id: str) -> str:
    """🔴 冻结副本 —— 与 `admin/lineage.py::lineage_ref_key` 必须逐字节一致。"""
    raw = _KEY_SEP.join([
        (tenant_id or "").strip(), (edge_kind or "").strip(),
        (from_ref or "").strip(), (to_ref or "").strip(), (task_id or "").strip(),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _inspect():
    return sa.inspect(op.get_bind())


def _indexes(table: str) -> dict:
    return {i["name"]: list(i["column_names"] or [])
            for i in _inspect().get_indexes(table)}


def upgrade() -> None:
    # 表还没有 ⇒ create_all 那条腿会建成完整形状（含 ref_key 与唯一索引），无需补
    if not _inspect().has_table(_EDGES):
        return

    cols = {c["name"] for c in _inspect().get_columns(_EDGES)}
    if "ref_key" not in cols:
        op.add_column(_EDGES, sa.Column(
            "ref_key", sa.String(64), nullable=False, server_default=""))

    bind = op.get_bind()
    rows = bind.execute(sa.text(
        f"SELECT id, tenant_id, edge_kind, from_ref, to_ref, task_id "
        f"FROM {_EDGES} WHERE ref_key IS NULL OR ref_key = ''")).fetchall()
    for r in rows:
        bind.execute(
            sa.text(f"UPDATE {_EDGES} SET ref_key = :k WHERE id = :id"),
            {"k": _ref_key(r.tenant_id, r.edge_kind, r.from_ref, r.to_ref,
                           r.task_id), "id": r.id},
        )

    idx = _indexes(_EDGES)
    if _UX_NAME in idx and idx[_UX_NAME] != _UX_COLS:
        # 旧形状（五列）：MySQL 上从来没建出来，SQLite 上会挡住同名新索引
        op.drop_index(_UX_NAME, table_name=_EDGES)
        idx.pop(_UX_NAME)
    if _UX_NAME not in idx:
        dup = int(bind.execute(sa.text(
            f"SELECT COUNT(*) FROM (SELECT tenant_id, ref_key FROM {_EDGES} "
            f"GROUP BY tenant_id, ref_key HAVING COUNT(*) > 1) d")).scalar() or 0)
        if dup:
            # 旧库上索引从未真正建出来过 ⇒ 重复是真实存在的。⛔ 交给人工，不删数据。
            print(f"⚠️ {_EDGES}: {dup} 组重复身份，跳过建 {_UX_NAME}")
        else:
            op.create_index(_UX_NAME, _EDGES, _UX_COLS, unique=True)


def downgrade() -> None:
    # 只拆索引，⛔ 不删列：列里是回填出来的身份，删了不省事（SQLite 上还要靠
    # batch 重建整表）；旧代码不认识这一列也不碍事。
    if not _inspect().has_table(_EDGES):
        return
    if _UX_NAME in _indexes(_EDGES):
        op.drop_index(_UX_NAME, table_name=_EDGES)
