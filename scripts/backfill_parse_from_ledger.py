#!/usr/bin/env python3
"""v0.54 一次性回填：给存量**装配源**打 `parse_from_ledger=true`。

## 为什么需要

`parse_from_ledger`（v0.54）把「无归属 list_page 源按种子域名接管站点台账解析」从**隐式**
（域名命中即接管）改成**显式标记专属**。装配屏（SourceFormModal.runAssemble）会自动置位，
但**存量装配源**建于旧语义下、库里没有这个键 → 回填前它们运行时会掉进「手配源」分支，
`parse_rules` 被清空、站点台账不再参与 → **解析不出条目**。

本脚本按**固定 id 列表**打标（不按名字/域名匹配 —— 库里同域站点可能有多个，靠猜会误伤；
这几个 id 是 2026-09-11 实测确认的真装配源，站点 sds_80cff365e15f）。

## 口径

crawl_sources 在 `tenants.config` 一个 JSON cell 内 → 对目标租户**单次加锁「整 cell 读 → 改 →
整包写回」**（与 store 写路径同一把租户锁 + MySQL FOR UPDATE，绝不半程写）。

幂等：已是 true 的源跳过；第二次跑 before==after 全 0。默认 dry-run，`--no-dry-run` 才真写。

用法：
    .venv/bin/python scripts/backfill_parse_from_ledger.py [tenant_id] [--no-dry-run]
    默认 tenant_id=default；不带 --no-dry-run 即 dry-run（不写库）。
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from octoever.models.core import Tenant as TenantModel
from octoever.models.base import get_meta_session
from octoever.crawl.source_store import _CONFIG_KEY as _CS_KEY, get_crawl_source_store

# 待打标的装配源（**固定 id**，2026-09-11 实测）：站点 sds_80cff365e15f，三项 selector/data_path/
# pagination 全靠台账，不打标就会解析不出条目。新增装配源由装配屏自动打标，无需再来改这里。
LEDGER_SOURCES = ("cs_f67a02943d1f", "cs_a19b1094d825", "cs_a4552390a45a")


def main() -> int:
    parser = argparse.ArgumentParser(description="v0.54 装配源 parse_from_ledger 一次性回填（dry-run 默认）")
    parser.add_argument("tenant_id", nargs="?", default="default")
    parser.add_argument("--no-dry-run", action="store_true",
                        help="真实写库（默认 dry-run 只打印 diff 台账）")
    args = parser.parse_args()
    dry_run = not args.no_dry_run
    tenant_id = args.tenant_id

    store = get_crawl_source_store()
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
            cfg[_CS_KEY] = cs_list

            by_id = {s.get("id"): s for s in cs_list}
            marked = 0
            for sid in LEDGER_SOURCES:
                s = by_id.get(sid)
                if s is None:
                    print(f"[跳过] cs={sid} 不存在于租户 {tenant_id}")
                    continue
                if s.get("parse_from_ledger") is True:
                    print(f"[跳过] cs={sid} 已打标（幂等）")
                    continue
                # 复核前提：确实是无归属 list_page（有归属就走站点实时继承，标记无意义）
                dsi = (s.get("data_source_id") or "").strip()
                if dsi or (s.get("type") or "") != "list_page":
                    print(f"[跳过] cs={sid} 非「无归属 list_page」（dsi={dsi!r} type={s.get('type')!r}）"
                          f" —— 不在本脚本作用域，请人工确认")
                    continue
                before = s.get("parse_from_ledger")
                s["parse_from_ledger"] = True
                marked += 1
                print(f"[打标] cs={sid} name={s.get('name')!r} "
                      f"parse_from_ledger: {before!r} → True（parse_rules {len(s.get('parse_rules') or [])} 条）")

            changed = cfg != orig
            print("-" * 60)
            print(f"[回填] tenant={tenant_id} dry_run={dry_run} 打标={marked} "
                  f"目标={len(LEDGER_SOURCES)} cell脏点={changed}")
            if not changed:
                print("[回填] 无脏点（已幂等收敛），跳过写回")
                return 0
            if dry_run:
                print("[回填] dry-run：未写库。确认无误后加 --no-dry-run 执行真实回填。")
                return 0
            row.config = copy.deepcopy(cfg)
            session.commit()
            print(f"[回填] 已写回 tenants.config（tenant={tenant_id}）"
                  f" —— 后端无 --reload，如需生效请重启后端")
            return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
