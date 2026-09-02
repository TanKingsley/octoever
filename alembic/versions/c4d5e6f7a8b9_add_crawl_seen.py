"""add crawl_seen table + scrub legacy orphan incremental keys

持续增量抓取（v0.34）新表 crawl_seen —— 源级「已见 URL」基线账本：
list_page/sitemap 源开增量模式后，engine 每轮只对未抓过的新 detail 发请求，新抓 URL
追加进表。seen 集是 append-only 无界历史（同 crawl_runs/crawl_versions 建表理由）——
塞 Tenant.config JSON cell 会让每次 update_runtime 深拷贝整 cell + FOR UPDATE 行锁，
且 API 脱敏只剥凭据、整集会随每个 GET /sources 回传前端。

随附数据清理：`incremental` 曾是历史死键（P2-A6/C1 曾从 _EDITABLE_KEYS 删除），本轮
复用同名作真实开关 —— 迁移内把 tenants.config 各 cell 的 crawl_sources[*] 残留孤儿
`incremental` 键全量剔除，杜绝存量源静默进增量模式。

Revision ID: c4d5e6f7a8b9
Revises: a7b8c9d0e1f2
Create Date: 2026-09-02 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4d5e6f7a8b9'
down_revision: Union[str, Sequence[str], None] = 'a7b8c9d0e1f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _scrub_orphan_incremental() -> int:
    """剔除 tenants.config.crawl_sources[*] 残留孤儿 `incremental` 键（历史死键复用同名）。

    JSON 列经 sa.JSON 类型读写（MySQL 原生 JSON / SQLite TEXT 自动序列化），跨方言安全；
    只改写确实含该键的 cell，返回改写行数。
    """
    bind = op.get_bind()
    tenants = sa.table(
        'tenants',
        sa.column('tenant_id', sa.String(length=64)),
        sa.column('config', sa.JSON()),
    )
    changed = 0
    try:
        rows = bind.execute(sa.select(tenants.c.tenant_id, tenants.c.config)).fetchall()
    except Exception:
        # tenants 表不存在（全新库先跑 create_all 场景）→ 无可清理，静默跳过
        return 0
    for tenant_id, cfg in rows:
        if not isinstance(cfg, dict):
            continue
        sources = cfg.get('crawl_sources')
        if not isinstance(sources, list):
            continue
        dirty = False
        new_sources = []
        for it in sources:
            if isinstance(it, dict) and 'incremental' in it:
                it = dict(it)
                it.pop('incremental', None)
                dirty = True
            new_sources.append(it)
        if not dirty:
            continue
        cfg['crawl_sources'] = new_sources
        bind.execute(
            tenants.update().where(tenants.c.tenant_id == tenant_id).values(config=cfg),
        )
        changed += 1
    return changed


def upgrade() -> None:
    """建 crawl_seen 表（含 tenant/source 索引）+ 清理孤儿 incremental 键。"""
    op.create_table(
        'crawl_seen',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('source_id', sa.String(length=32), nullable=True),
        sa.Column('url', sa.String(length=2000), nullable=True),
        sa.Column('first_seen_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        mysql_engine='InnoDB',
        mysql_charset='utf8mb4',
    )
    op.create_index('ix_crawl_seen_tenant_id', 'crawl_seen', ['tenant_id'])
    op.create_index('ix_crawl_seen_source_id', 'crawl_seen', ['source_id'])
    _scrub_orphan_incremental()


def downgrade() -> None:
    op.drop_index('ix_crawl_seen_source_id', table_name='crawl_seen')
    op.drop_index('ix_crawl_seen_tenant_id', table_name='crawl_seen')
    op.drop_table('crawl_seen')
