#!/usr/bin/env python3
"""口岸演示库 `demo_port`（批 P1）：单证 / 货物 / 企业 / 船舶 / 航线 / 布控。

## 为什么单独一个库

一个行业 = 一个演示空间 = 一个库（已拍板）。公安在 `anti_fraud_case`、
金融在 `demo_finance`，港口落在同一台 MySQL 的 `demo_port`。

## 表名口径

一律 `port_` 前缀：与 `entity_graph/port_pack.py::PORT_PACK.primary_tables`
**逐字对应**（体检按它判缺）；也给前端 live.js 的「只碰本行业表」判据一个可扫的锚。

## 三条硬纪律（`docs/port-pack-wiring.md` §1.2）

1. 每表显式 `COLLATE=utf8mb4_unicode_ci` —— 否则跨表 JOIN 报 1267；
2. 每张业务表都有时间列（趋势 / 态势 / 试跑区间靠它）；
3. 库放 `data/` 之外、不提交；空间必须写 `Tenant.database_url`（否则静默读公安库）。

## 幂等

`CREATE DATABASE / TABLE IF NOT EXISTS`；每表**只在空表时**灌数。
要重灌就 `DROP DATABASE demo_port` 再跑（脚本不会替你删库）。

用法（仓库根目录）：

    .venv/bin/python scripts/seed_demo_port_db.py --dry-run
    .venv/bin/python scripts/seed_demo_port_db.py                  # 真写
    .venv/bin/python scripts/seed_demo_port_db.py --db other_port

🔴 只连「空间已有数据源」的同一台库，不读也不写 `.env` 明文。
"""

from __future__ import annotations

import argparse
import random
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

# 用哪个空间的哪个数据源去拿「同一台服务器」的连接参数。港口库还没自己的数据源时，
# 借公安演示库那条（同机）连过去建库即可。
TENANT = "default"
DATASOURCE_ID = "ds_4708fa373345"
SCHEMA = "demo_port"

N_ROUTE = 6
N_COMPANY = 80
N_GOODS = 120
N_VESSEL = 60
N_DECLARATION = 3000
N_RULE = 12

RNG = random.Random(20261128)

#: 演示数据的日期锚：2026-07-01 起 150 天（最后一天 2026-11-28）。
#: 与金融库同理 —— 前端「最近 7 日」必须锚 `MAX(declared_at)`，⛔ 不能假设 CURDATE()。
BASE_DAY = datetime(2026, 7, 1)  # noqa: DTZ001
SPAN_DAYS = 150

ROUTES = [
    (1, "日韩近洋线", "近洋", "宁波舟山港", "釜山港"),
    (2, "东南亚线", "近洋", "宁波舟山港", "新加坡港"),
    (3, "欧洲远洋线", "远洋", "宁波舟山港", "鹿特丹港"),
    (4, "美西远洋线", "远洋", "宁波舟山港", "洛杉矶港"),
    (5, "沿海内贸线", "内贸", "宁波舟山港", "广州南沙港"),
    (6, "长江内贸线", "内贸", "宁波舟山港", "太仓港"),
]

#: (品名, HS 前 6 位, 是否危险品, 基准单价元, 单位)
GOODS_CATALOG = [
    ("纺织面料", "520811", 0, 28.0, "米"),
    ("机电配件", "848390", 0, 156.0, "件"),
    ("塑料粒子", "390110", 0, 9200.0, "吨"),
    ("钢材型材", "721049", 0, 4600.0, "吨"),
    ("化工原料", "291521", 1, 3800.0, "吨"),
    ("锂电池组", "850760", 1, 420.0, "组"),
    ("工业涂料", "320810", 1, 62.0, "桶"),
    ("汽车配件", "870829", 0, 310.0, "件"),
    ("电子元件", "854231", 0, 48.0, "个"),
    ("冷冻水产", "030617", 0, 76.0, "箱"),
    ("鲜果", "080510", 0, 120.0, "箱"),
    ("家具", "940360", 0, 1450.0, "套"),
]

CITIES = ["宁波市", "杭州市", "温州市", "台州市", "舟山市", "绍兴市"]
COMPANY_KINDS = ["进出口", "国际贸易", "供应链", "物流", "工贸"]
ORIGINS = ["日本", "韩国", "越南", "德国", "美国", "荷兰", "新加坡", "中国"]

#: (rule_id, 规则名, 类别, 条件描述, 风险分区间)
RULES = [
    (1, "申报价低于基准三成", "价格偏离", "同品类同期基准价 ×0.7 以下", 80),
    (2, "申报价低于基准一半", "价格偏离", "同品类同期基准价 ×0.5 以下", 95),
    (3, "危险品未申报", "危险品瞒报", "货物属性为危险品且单证未标注", 90),
    (4, "危险品转关", "危险品瞒报", "危险品走转关通道且未附说明", 75),
    (5, "品名与 HS 不匹配", "单证不符", "申报品名与 HS 前 6 位归属类目不符", 70),
    (6, "数量与舱单不符", "单证不符", "申报数量偏离舱单载明数量 20% 以上", 65),
    (7, "同一企业连续改单", "改单节奏", "同一企业 7 日内改单 ≥3 次", 60),
    (8, "高风险航线申报", "航线布控", "远洋线 + 危险品组合", 85),
    (9, "新企业大额申报", "企业风险", "首次申报 30 日内单票货值 >500 万", 80),
    (10, "低信用企业申报", "企业风险", "信用等级 3 的企业申报", 55),
    (11, "同一货物多企业申报", "关联异常", "同品名同 HS 由 ≥5 家企业集中申报", 60),
    (12, "转关单证缺随附单", "单证不符", "转关单未附提运单或装箱单", 70),
]

DDL: dict[str, str] = {
    "port_route": """
CREATE TABLE IF NOT EXISTS `port_route` (
  `route_id` int NOT NULL COMMENT '航线 ID',
  `route_name` varchar(64) NOT NULL DEFAULT '' COMMENT '航线名称',
  `category` varchar(16) NOT NULL DEFAULT '' COMMENT '近洋/远洋/内贸',
  `port_from` varchar(64) NOT NULL DEFAULT '' COMMENT '起运港',
  `port_to` varchar(64) NOT NULL DEFAULT '' COMMENT '目的港',
  PRIMARY KEY (`route_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='航线'""",
    "port_company": """
CREATE TABLE IF NOT EXISTS `port_company` (
  `company_id` int NOT NULL COMMENT '企业 ID',
  `credit_code` varchar(32) NOT NULL DEFAULT '' COMMENT '统一社会信用代码',
  `name` varchar(96) NOT NULL DEFAULT '' COMMENT '企业名称',
  `credit_level` tinyint NOT NULL DEFAULT 1 COMMENT '信用等级 1高 2中 3低',
  `city` varchar(32) NOT NULL DEFAULT '' COMMENT '城市',
  `first_declared_at` datetime DEFAULT NULL COMMENT '首次申报时间',
  PRIMARY KEY (`company_id`),
  KEY `idx_port_company_credit` (`credit_level`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='申报企业'""",
    "port_goods": """
CREATE TABLE IF NOT EXISTS `port_goods` (
  `goods_id` int NOT NULL COMMENT '货物 ID',
  `goods_name` varchar(64) NOT NULL DEFAULT '' COMMENT '品名',
  `hs_code` varchar(16) NOT NULL DEFAULT '' COMMENT 'HS 编码（前 6 位归一）',
  `is_dangerous` tinyint NOT NULL DEFAULT 0 COMMENT '1 危险品',
  `base_price` decimal(16,2) NOT NULL DEFAULT 0.00 COMMENT '基准单价',
  `unit` varchar(16) NOT NULL DEFAULT '' COMMENT '计量单位',
  PRIMARY KEY (`goods_id`),
  KEY `idx_port_goods_hs` (`hs_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='货物'""",
    "port_vessel": """
CREATE TABLE IF NOT EXISTS `port_vessel` (
  `vessel_id` int NOT NULL COMMENT '船舶 ID',
  `vessel_name` varchar(64) NOT NULL DEFAULT '' COMMENT '船名',
  `voyage` varchar(24) NOT NULL DEFAULT '' COMMENT '航次',
  `berth_at` datetime DEFAULT NULL COMMENT '靠泊时间',
  `route_id` int NOT NULL DEFAULT 0 COMMENT '航线 ID',
  PRIMARY KEY (`vessel_id`),
  KEY `idx_port_vessel_route` (`route_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='船舶'""",
    "port_control_rule": """
CREATE TABLE IF NOT EXISTS `port_control_rule` (
  `rule_id` int NOT NULL COMMENT '规则 ID',
  `rule_name` varchar(64) NOT NULL DEFAULT '' COMMENT '规则名称',
  `category` varchar(24) NOT NULL DEFAULT '' COMMENT '类别',
  `condition_desc` varchar(255) NOT NULL DEFAULT '' COMMENT '下发布控的条件',
  `score` int NOT NULL DEFAULT 50 COMMENT '命中后的风险分',
  `active_from` datetime DEFAULT NULL COMMENT '生效时间',
  `active_to` datetime DEFAULT NULL COMMENT '失效时间（NULL=长期）',
  `enabled` tinyint NOT NULL DEFAULT 1 COMMENT '1 启用',
  PRIMARY KEY (`rule_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='布控规则'""",
    "port_declaration": """
CREATE TABLE IF NOT EXISTS `port_declaration` (
  `decl_no` varchar(32) NOT NULL COMMENT '申报单号',
  `company_id` int NOT NULL DEFAULT 0 COMMENT '申报企业',
  `goods_id` int NOT NULL DEFAULT 0 COMMENT '货物',
  `vessel_id` int NOT NULL DEFAULT 0 COMMENT '船舶',
  `route_id` int NOT NULL DEFAULT 0 COMMENT '航线',
  `declared_at` datetime DEFAULT NULL COMMENT '申报时间',
  `qty` decimal(16,2) NOT NULL DEFAULT 0.00 COMMENT '申报数量',
  `unit_price` decimal(16,2) NOT NULL DEFAULT 0.00 COMMENT '申报单价',
  `total_value` decimal(16,2) NOT NULL DEFAULT 0.00 COMMENT '申报货值',
  `status` tinyint NOT NULL DEFAULT 1 COMMENT '1申报 2查验 3放行 4退单',
  `is_transit` tinyint NOT NULL DEFAULT 0 COMMENT '1 转关',
  `origin_country` varchar(32) NOT NULL DEFAULT '' COMMENT '原产国',
  PRIMARY KEY (`decl_no`),
  KEY `idx_port_decl_company` (`company_id`),
  KEY `idx_port_decl_goods` (`goods_id`),
  KEY `idx_port_decl_time` (`declared_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='报关单/舱单'""",
    "port_blow_hit": """
CREATE TABLE IF NOT EXISTS `port_blow_hit` (
  `hit_id` int NOT NULL COMMENT '命中 ID',
  `rule_id` int NOT NULL DEFAULT 0 COMMENT '布控规则',
  `decl_no` varchar(32) NOT NULL DEFAULT '' COMMENT '申报单号',
  `hit_at` datetime DEFAULT NULL COMMENT '命中时间',
  `hit_status` tinyint NOT NULL DEFAULT 1 COMMENT '1待处置 2查验中 3已处置 4误报',
  `score` int NOT NULL DEFAULT 0 COMMENT '风险分',
  PRIMARY KEY (`hit_id`),
  KEY `idx_port_hit_rule` (`rule_id`),
  KEY `idx_port_hit_decl` (`decl_no`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='布控命中'""",
}


def _dt() -> datetime:
    # 演示库列是 MySQL DATETIME（无时区）⇒ 刻意用 naive datetime。
    return BASE_DAY + timedelta(days=RNG.randint(0, SPAN_DAYS - 1),
                                seconds=RNG.randint(0, 86399))


def _d(v: float) -> Decimal:
    return Decimal(f"{v:.2f}")


def _company_name(i: int) -> str:
    return (f"{RNG.choice(CITIES)[:2]}{RNG.choice(['华', '远', '海', '东', '中', '恒', '瑞'])}"
            f"{RNG.choice(['通', '达', '盛', '丰', '源', '联'])}"
            f"{RNG.choice(COMPANY_KINDS)}有限公司{i:02d}")


def _rows() -> dict[str, list[dict]]:
    """每张表的目标行（确定性：同一个 RNG 种子每次生成同一份）。"""
    out: dict[str, list[dict]] = {}

    out["port_route"] = [
        {"route_id": rid, "route_name": name, "category": cat,
         "port_from": src, "port_to": dst}
        for rid, name, cat, src, dst in ROUTES]

    companies: list[dict] = []
    for i in range(1, N_COMPANY + 1):
        companies.append({
            "company_id": i,
            "credit_code": f"9133{RNG.randint(10, 99)}{i:06d}{RNG.randint(1000, 9999)}",
            "name": _company_name(i),
            "credit_level": RNG.choice([1, 1, 1, 2, 2, 3]),
            "city": RNG.choice(CITIES),
            "first_declared_at": _dt(),
        })
    out["port_company"] = companies

    goods: list[dict] = []
    for i in range(1, N_GOODS + 1):
        name, hs, dangerous, base, unit = GOODS_CATALOG[(i - 1) % len(GOODS_CATALOG)]
        goods.append({
            "goods_id": i,
            "goods_name": name,
            "hs_code": hs,
            "is_dangerous": dangerous,
            "base_price": _d(base * RNG.uniform(0.9, 1.1)),
            "unit": unit,
        })
    out["port_goods"] = goods

    vessels: list[dict] = []
    for i in range(1, N_VESSEL + 1):
        vessels.append({
            "vessel_id": i,
            "vessel_name": f"浙{_CN_SHIP[RNG.randrange(len(_CN_SHIP))]}{RNG.randint(1000, 9999)}",
            "voyage": f"V{260000 + i}",
            "berth_at": _dt(),
            "route_id": RNG.randint(1, N_ROUTE),
        })
    out["port_vessel"] = vessels

    rules: list[dict] = []
    for rid, name, cat, desc, score in RULES:
        rules.append({
            "rule_id": rid, "rule_name": name, "category": cat,
            "condition_desc": desc, "score": score,
            "active_from": datetime(2026, 1, 1),  # noqa: DTZ001
            "active_to": None, "enabled": 1,
        })
    out["port_control_rule"] = rules

    # 船 → 航线是固定的；申报单跟着船走，所以 route_id 与 vessel 一致。
    vessel_route = {v["vessel_id"]: v["route_id"] for v in vessels}
    goods_by_id = {g["goods_id"]: g for g in goods}

    decls: list[dict] = []
    hits: list[dict] = []
    hit_id = 0
    for i in range(1, N_DECLARATION + 1):
        gid = RNG.randint(1, N_GOODS)
        g = goods_by_id[gid]
        vid = RNG.randint(1, N_VESSEL)
        declared_at = _dt()
        # 正常 85%~125% 基准价；8% 低报（35%~58%）；2% 高价异常。
        roll = RNG.random()
        if roll < 0.08:
            factor = RNG.uniform(0.35, 0.58)
        elif roll < 0.10:
            factor = RNG.uniform(1.6, 2.2)
        else:
            factor = RNG.uniform(0.85, 1.25)
        unit_price = _d(float(g["base_price"]) * factor)
        qty = _d(RNG.uniform(1, 400) if g["unit"] in ("件", "个", "组", "套", "箱", "桶", "米") else RNG.uniform(1, 60))
        total = _d(float(unit_price) * float(qty))
        decl_no = f"P{declared_at:%y%m%d}{i:05d}"
        decls.append({
            "decl_no": decl_no, "company_id": RNG.randint(1, N_COMPANY),
            "goods_id": gid, "vessel_id": vid, "route_id": vessel_route[vid],
            "declared_at": declared_at, "qty": qty, "unit_price": unit_price,
            "total_value": total,
            "status": RNG.choice([1, 1, 2, 3, 3, 3, 4]),
            "is_transit": 1 if RNG.random() < 0.1 else 0,
            "origin_country": RNG.choice(ORIGINS),
        })

        # 命中：低报 ⇒ 价格偏离规则；危险品 ⇒ 瞒报规则（一部分）；其余随机一条。
        rule_hits: list[int] = []
        if factor < 0.58:
            rule_hits.append(1)
            if factor < 0.5:
                rule_hits.append(2)
        if g["is_dangerous"] and RNG.random() < 0.35:
            rule_hits.append(3)
            if decls[-1]["is_transit"]:
                rule_hits.append(4)
        if RNG.random() < 0.03:
            rule_hits.append(RNG.randint(5, N_RULE))
        for rid in sorted(set(rule_hits)):
            hit_id += 1
            hits.append({
                "hit_id": hit_id, "rule_id": rid, "decl_no": decl_no,
                "hit_at": declared_at + timedelta(minutes=RNG.randint(5, 720)),
                "hit_status": RNG.choice([1, 1, 2, 3, 3, 4]),
                "score": next(r[4] for r in RULES if r[0] == rid),
            })

    out["port_declaration"] = decls
    out["port_blow_hit"] = hits
    return out


_CN_SHIP = ["海", "港", "远", "东", "宁", "甬", "华", "顺", "和", "瑞"]


def _insert(conn, table: str, rows: list[dict]) -> None:
    from sqlalchemy import text

    if not rows:
        return
    cols = list(rows[0])
    stmt = text(f"INSERT INTO `{table}` ({', '.join(f'`{c}`' for c in cols)}) VALUES "
                f"({', '.join(':' + c for c in cols)})")
    for i in range(0, len(rows), 1000):
        # 空值列（active_to=None）混在一批里时 SQLAlchemy 也能处理，无需拆批。
        conn.execute(stmt, rows[i:i + 1000])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--tenant", default=TENANT, help="借哪个空间的连接参数")
    ap.add_argument("--ds", default=DATASOURCE_ID, help="借哪个数据源的连接参数")
    ap.add_argument("--db", default=SCHEMA)
    args = ap.parse_args(argv)

    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(args.tenant, args.ds)
    if not ds:
        print(f"❌ 数据源不存在: {args.ds}（租户 {args.tenant}）")
        return 1
    parts = dict(ds)
    if parts.get("db_type") == "sqlite":
        print("❌ 本脚本面向 MySQL 演示库；sqlite 请直接用 create_all / 手工建表。")
        return 1

    rows = _rows()
    # --dry-run 必须在建立任何连接之前返回：目标库此刻还不存在，连它会 1049。
    if args.dry_run:
        print(f"[dry] CREATE DATABASE IF NOT EXISTS `{args.db}`")
        for table in DDL:
            print(f"[dry] 建表 {table}")
        for table, data in rows.items():
            print(f"[dry] {table}: → {len(data)} 行（空表才灌）")
        print("[dry] 完成（没有写库）")
        return 0

    server = dict(parts)
    server["db_name"] = ""
    eng = create_engine(compose_db_url(server))
    with eng.begin() as conn:
        conn.execute(text(
            f"CREATE DATABASE IF NOT EXISTS `{args.db}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"))
    eng.dispose()

    parts["db_name"] = args.db
    engine = create_engine(compose_db_url(parts))
    try:
        with engine.begin() as conn:
            for table, ddl in DDL.items():
                conn.execute(text(ddl))

            for table, data in rows.items():
                have = int(conn.execute(
                    text(f"SELECT COUNT(*) FROM `{table}`")).scalar() or 0)
                if have:
                    print(f"  · {table}: 已有 {have} 行，跳过")
                    continue
                _insert(conn, table, data)
                print(f"  + {table}: 灌入 {len(data)} 行")
    finally:
        engine.dispose()

    print(f"✅ 演示库 `{args.db}` 就绪。研判请求里带 db_name={args.db}。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
