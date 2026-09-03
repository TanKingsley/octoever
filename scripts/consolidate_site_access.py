#!/usr/bin/env python3
"""B 轮一次性回填：站点台账 `access` 建档 + 已归属源 transport 剥离（三层契约 §13，v0.36）。

crawl_sources 与 data_sources 同在 `tenants.config` 一个 JSON cell 内 → 本脚本对目标租户
**单次加锁「整 cell 读 → 改 → 整包写回」**（绝不在两轮事务里各写一半，防半程崩溃丢 key）。

幂等：只改脏点（ds 无 access；已归属源 fetch 仍带 transport），第二次跑 before==after 全 0。
写回前逐项打 diff 台账；默认 dry-run，`--no-dry-run` 才真写。

逻辑（拍板口径 review §4.4 / §5，逻辑在 crawl.access.aggregate_access 单点）：
    ① ds 缺 access 块 → 聚合该 ds 下「已批准且启用」的链接源生成站点档；
       无 active 链接源 → DEFAULT_ACCESS（health 默认态随模板）；
    ② 已归属源（data_source_id 非空）fetch 仍带 transport → 剥离（只留会话凭据子键），
       顶层 user_agent / respect_robots 不动。

用法：
    .venv/bin/python scripts/consolidate_site_access.py [tenant_id] [--no-dry-run]
    默认 tenant_id=default；不带 --no-dry-run 即 dry-run（不写库）。

live 预期（2026-09-02 盘点）：default 租户 4 源 fetch 全同默认、0 active 已归属源、
sds 全无 access → ① 仅对存量 ds 建档（聚合结果=DEFAULT 档）② 无已归属源 → 无剥离。
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from octoever.models.core import Tenant as TenantModel
from octoever.models.base import get_meta_session
from octoever.crawl.access import aggregate_access
from octoever.crawl.source_store import (STATUS_APPROVED, _CONFIG_KEY as _CS_KEY,
                                         _TRANSPORT_KEYS, _strip_transport)
from octoever.crawl.data_source_store import _CONFIG_KEY as _DS_KEY, get_data_source_store


def main() -> int:
    parser = argparse.ArgumentParser(description="B 轮站点 access 一次性回填（dry-run 默认）")
    parser.add_argument("tenant_id", nargs="?", default="default")
    parser.add_argument("--no-dry-run", action="store_true",
                        help="真实写库（默认 dry-run 只打印 diff 台账）")
    args = parser.parse_args()
    dry_run = not args.no_dry_run
    tenant_id = args.tenant_id

    store = get_data_source_store()
    session = get_meta_session()
    try:
        # 与 store 写路径同一把租户锁 + MySQL FOR UPDATE 行锁（读改写整段串行化）。
        with store.tenant_write_lock(tenant_id):
            row = (session.query(TenantModel)
                   .filter(TenantModel.tenant_id == tenant_id)
                   .with_for_update().first())
            if row is None:
                print(f"[回填] 租户不存在: {tenant_id}（跳过）")
                return 1
            cfg = copy.deepcopy(row.config) if isinstance(row.config, dict) else {}
            orig = copy.deepcopy(cfg)
            cs_list = [c for c in (cfg.get(_CS_KEY) or []) if isinstance(c, dict)]
            ds_list = [d for d in (cfg.get(_DS_KEY) or []) if isinstance(d, dict)]
            cfg[_CS_KEY] = cs_list
            cfg[_DS_KEY] = ds_list

            # 预索引：ds_id → 该 ds 下 active（approved+enabled）链接源
            active_by_ds: dict[str, list[dict]] = {}
            for s in cs_list:
                dsi = (s.get("data_source_id") or "").strip()
                if not dsi:
                    continue
                if s.get("status") == STATUS_APPROVED and s.get("enabled"):
                    active_by_ds.setdefault(dsi, []).append(s)

            backfill_ds = 0  # ① ds 建档数
            strip_cs = 0     # ② 已归属源剥离数
            conflicts: list[dict] = []

            for ds in ds_list:
                ds_id = ds.get("id", "")
                if isinstance(ds.get("access"), dict):
                    continue  # 已有 access（新建已带 / 已回填过）→ 幂等跳过
                active = active_by_ds.get(ds_id, [])
                before = len(active)
                new_access = aggregate_access(active, conflicts=conflicts)
                old_access = ds.get("access")
                ds["access"] = new_access
                backfill_ds += 1
                print(f"[①建档] ds={ds_id} name={ds.get('name')!r} "
                      f"active链接源={before} → rate={new_access['rate_per_min']} "
                      f"timeout={new_access['timeout']} retry={new_access['retry']} "
                      f"proxy={'空(冲突待手择)' if new_access.get('proxy') == '' and conflicts else (new_access['proxy'] or '空')}")

            for s in cs_list:
                dsi = (s.get("data_source_id") or "").strip()
                if not dsi:
                    continue  # 无归属源保持源级 fetch（部分上收口径，零改动）
                fetch = s.get("fetch")
                if not isinstance(fetch, dict):
                    continue
                had = [k for k in _TRANSPORT_KEYS if k in fetch]
                if not had:
                    continue
                s["fetch"] = _strip_transport(fetch)
                strip_cs += 1
                print(f"[②剥离] cs={s.get('id')} name={s.get('name')!r} 链接ds={dsi} "
                      f"剥除键={','.join(had)} 余留会话键={list(s['fetch'].keys())}")

            for c in conflicts:
                print(f"[冲突] ds 代理多源互异，proxy 留空待超管手择: {sorted(c['values'])}")

            changed = cfg != orig
            print("-" * 60)
            print(f"[回填] tenant={tenant_id} dry_run={dry_run} "
                  f"ds建档={backfill_ds} cs剥离={strip_cs} 代理冲突={len(conflicts)} "
                  f"cell脏点={changed}")
            if not changed:
                print("[回填] 无脏点（已幂等收敛），跳过写回")
                return 0
            if dry_run:
                print("[回填] dry-run：未写库。确认无误后加 --no-dry-run 执行真实回填。")
                return 0
            row.config = copy.deepcopy(cfg)
            session.commit()
            print(f"[回填] 已写回 tenants.config（tenant={tenant_id}）")
            return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
