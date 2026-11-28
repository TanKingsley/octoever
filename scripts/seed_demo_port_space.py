"""把一个空间接到港口演示库（`demo_port`）。

## 四样接线（缺一样就静默走错库 / 走错领域包）

1. 数据源条目（`Tenant.config["datasources"]`）—— 前端选数据源要看到它；
2. `Tenant.database_url` —— 没有它，「默认数据库」仍然是**别的空间**那个库，
   而界面上一切正常（`demo-space-per-industry` 记过这条）；
3. `Tenant.config["entity_graph"]["pack"] = "port"` —— 研判图谱的领域包；
4. `Tenant.features["agent"]` —— 问答模块开关（缺键 = 开，这里显式写一遍留痕）。

## ⛔ 本脚本**不创建登录账号**

创建账号要定密码，凭据属于部署方自己决定的事（且写进脚本/日志就等于泄漏）。
空间建好后由管理员在「空间管理」里建人，或沿用已有账号。

## 演示库不是本脚本建的

先跑 `scripts/seed_demo_port_db.py`（建库 + 灌数），再跑本脚本接线。
本脚本只**借**源数据源的连接参数，⛔ 不 echo 密码。

用法：
    .venv/bin/python scripts/seed_demo_port_space.py --dry-run
    .venv/bin/python scripts/seed_demo_port_space.py
"""

from __future__ import annotations

import argparse

TENANT = "port-demo"
NAME = "港口演示空间"
DESCRIPTION = "港口/报关单研判演示：3000 张报关单、12 条布控规则（演示数据）"
PACK = "port"
DB_NAME = "demo_port"
DS_NAME = "demo_port（港口演示库）"
#: 借连接参数的空间/数据源（演示库都建在同一台 MySQL 上）。
SOURCE_TENANT = "default"
SOURCE_DS = "ds_4708fa373345"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--tenant", default=TENANT, help="要建/复用的空间 id")
    ap.add_argument("--name", default=NAME)
    ap.add_argument("--db", default=DB_NAME)
    ap.add_argument("--source-tenant", default=SOURCE_TENANT)
    ap.add_argument("--source-ds", default=SOURCE_DS)
    args = ap.parse_args(argv)

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import get_datasource_store
    from octoever.utils.tenant_store import get_tenant_store

    init_meta_db()
    tenants = get_tenant_store()
    datasources = get_datasource_store()

    source = datasources.get(args.source_tenant, args.source_ds)
    if not source:
        print(f"❌ 源数据源不存在: {args.source_ds}（空间 {args.source_tenant}）")
        return 1

    existing = tenants.get(args.tenant)
    own = [d for d in datasources.list(args.tenant) if d.get("db_name") == args.db]
    print(f"[plan] 空间 {args.tenant}：{'已存在，复用' if existing else '新建'}"
          + (f"（{existing.name}）" if existing else f"（{args.name}）"))
    print(f"[plan] 数据源：{'已有 ' + own[0]['id'] if own else '从 ' + args.source_ds + ' 复制连接参数新建'}"
          f"，库名 {args.db}")
    print(f"[plan] Tenant.database_url：指向 {args.db}")
    print(f"[plan] config.entity_graph.pack = {PACK}")
    print("[plan] features.agent = true（缺键本就是开，显式写一遍留痕）")
    print("[plan] ⚠️ 不创建登录账号（凭据由部署方自己定）")
    if args.dry_run:
        print("[plan] dry-run：没有写库")
        return 0

    # ── 1. 空间 ──
    if not existing:
        existing = tenants.create(args.tenant, args.name, DESCRIPTION)
        if existing is None:
            print(f"❌ 空间创建失败（{args.tenant}）")
            return 1

    # ── 2. 数据源条目 ──
    item = own[0] if own else datasources.create(args.tenant, {
        "name": DS_NAME,
        "db_type": source.get("db_type") or "mysql",
        "host": source.get("host") or "",
        "port": source.get("port") or "",
        "user": source.get("user") or "",
        "pass": source.get("pass") or "",
        "db_name": args.db,
    })
    if not item:
        print("❌ 数据源创建失败")
        return 1

    # ── 3. database_url（目标库；拼接在 utils/db_url 单点）──
    from octoever.utils.datasource_store import compose_db_url

    url = compose_db_url(dict(item))
    tenants.update(args.tenant, database_url=url, features={"agent": True})

    # ── 4. entity_graph.pack（读-改-写，⛔ 别整块替换 config）──
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    session = get_meta_session()
    try:
        row = session.query(TenantModel).filter(
            TenantModel.tenant_id == args.tenant).first()
        if row is None:
            print(f"❌ 元库里找不到空间 {args.tenant}")
            return 1
        cfg = dict(row.config) if row.config else {}
        block = dict(cfg.get("entity_graph") or {})
        block["pack"] = PACK
        cfg["entity_graph"] = block
        row.config = cfg
        session.commit()
    finally:
        session.close()

    print(f"✅ 空间 {args.tenant} 已接到 {args.db}（领域包 {PACK}）")
    print("   数据源：", item.get("id"), "| database_url 已设置（密码不回显）")
    print("   ⚠️ 还没有登录账号：请管理员在「空间管理」里建人，或复用已有账号。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
