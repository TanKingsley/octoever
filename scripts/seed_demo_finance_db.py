#!/usr/bin/env python3
"""金融演示库 `demo_finance`（E1b）：客户 / 账户 / 交易 / 设备 / 风险。

## 为什么单独一个库

「一个租户 = 一个演示场景」（已拍板）：公安演示库在 `anti_fraud_case`，金融这个
落在同一台 MySQL 的 `demo_finance`。研判时用请求里的 `db_name=demo_finance` 切过去，
⛔ 不把两套表混进同一个 schema（混进去之后体检会一次报十几张「缺表」，而那全是
另一个领域的表）。

## 幂等

- `CREATE DATABASE / TABLE IF NOT EXISTS`；
- 每张表**只在空表时灌数**：重复执行不会重复插入，也不会把手工改过的行覆盖掉。
  要重灌就 `DROP DATABASE demo_finance` 再跑（脚本不会替你删库）。

## 表名口径

与 `entity_graph/finance_pack.py::FINANCE_PACK.primary_tables` **逐字对应**
（体检按它判缺）；新表必须 `COLLATE=utf8mb4_unicode_ci`，否则跨表 JOIN 会撞
`Illegal mix of collations (1267)` —— 那个错只在多表关联时出现，单表查询全绿。

用法（仓库根目录）：

    .venv/bin/python scripts/seed_demo_finance_db.py            # 真写
    .venv/bin/python scripts/seed_demo_finance_db.py --dry-run  # 只打印要做什么
    .venv/bin/python scripts/seed_demo_finance_db.py --db other_finance --tenant t1

🔴 只连「空间默认数据源」的同一台库，不读也不写 `.env` 明文。
"""

from __future__ import annotations

import argparse
import random
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

TENANT = "default"
DATASOURCE_ID = "ds_4708fa373345"
SCHEMA = "demo_finance"

N_BRANCH = 30
N_PRODUCT = 20
N_MERCHANT = 80
N_CUSTOMER = 240
N_ACCOUNT = 480
N_CARD = 360
N_DEVICE = 160
N_HOLDING = 600
N_LOGIN = 900
N_RISK = 320
N_TXN = 6000

RNG = random.Random(20261119)

SURNAMES = "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤"
GIVEN = ["伟", "芳", "娜", "敏", "静", "丽", "强", "磊", "军", "洋", "勇", "艳", "杰",
         "娟", "涛", "明", "超", "霞", "平", "刚", "文", "浩", "宇", "欣", "雪", "晨"]
CITIES = ["杭州市", "宁波市", "温州市", "嘉兴市", "绍兴市", "金华市", "台州市"]
BANKS = ["中国工商银行", "中国农业银行", "中国银行", "中国建设银行", "交通银行",
         "招商银行", "浦发银行", "中信银行", "兴业银行", "民生银行", "平安银行", "邮储银行"]
MERCHANT_CATS = ["餐饮", "商超", "电商", "游戏", "充值", "数码", "出行", "医疗"]
ACCOUNT_TYPES = [1, 1, 1, 2, 2, 3]          # 1 借记 2 信用 3 对公
RISK_LEVELS = [1, 1, 1, 2, 2, 3]
DEVICE_TYPES = [1, 1, 1, 2, 2, 3]           # 1 手机 2 平板 3 电脑
RISK_RULES = ["R01 大额分散转入", "R02 夜间高频交易", "R03 异地登录", "R04 快进快出",
              "R05 同设备多账户", "R06 涉诈名单命中"]
PRODUCT_TYPES = [1, 2, 2, 3]                # 1 存款 2 理财 3 贷款

#: 交易渠道（`fin_txn.channel_code` 的可读口径；体检/提示词靠它把码翻成人话）
CHANNELS = [
    (1, "柜面", "柜台人工办理"),
    (2, "手机银行", "客户通过手机银行 App 发起"),
    (3, "网上银行", "客户通过网银发起"),
    (4, "ATM", "自助设备存取现"),
    (5, "第三方支付", "经第三方支付机构路由"),
    (6, "快捷支付", "绑卡快捷支付"),
]

#: 字典顺序即插入顺序。批数/行数在 `_tables()` 里按上表的 N_* 生成。
DDL: dict[str, str] = {
    "fin_branch": """
CREATE TABLE IF NOT EXISTS `fin_branch` (
  `branch_id` int NOT NULL COMMENT '网点 ID',
  `branch_name` varchar(64) NOT NULL DEFAULT '' COMMENT '网点名称',
  `city` varchar(32) NOT NULL DEFAULT '' COMMENT '城市',
  PRIMARY KEY (`branch_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='网点'""",
    "fin_product": """
CREATE TABLE IF NOT EXISTS `fin_product` (
  `product_id` int NOT NULL COMMENT '产品 ID',
  `product_name` varchar(64) NOT NULL DEFAULT '' COMMENT '产品名称',
  `product_type` tinyint NOT NULL DEFAULT 1 COMMENT '1存款 2理财 3贷款',
  `risk_grade` tinyint NOT NULL DEFAULT 1 COMMENT '风险等级 1~5',
  PRIMARY KEY (`product_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='产品'""",
    "fin_channel_dict": """
CREATE TABLE IF NOT EXISTS `fin_channel_dict` (
  `channel_code` tinyint NOT NULL COMMENT '渠道码（fin_txn.channel_code）',
  `channel_name` varchar(32) NOT NULL DEFAULT '' COMMENT '渠道名称（可读口径）',
  `description` varchar(255) NOT NULL DEFAULT '' COMMENT '一句话说明',
  PRIMARY KEY (`channel_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='交易渠道字典'""",
    "fin_merchant": """
CREATE TABLE IF NOT EXISTS `fin_merchant` (
  `merchant_id` int NOT NULL COMMENT '商户 ID',
  `merchant_name` varchar(64) NOT NULL DEFAULT '' COMMENT '商户名称',
  `category` varchar(32) NOT NULL DEFAULT '' COMMENT '行业分类',
  `city` varchar(32) NOT NULL DEFAULT '' COMMENT '城市',
  PRIMARY KEY (`merchant_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='商户'""",
    "fin_customer": """
CREATE TABLE IF NOT EXISTS `fin_customer` (
  `customer_id` int NOT NULL COMMENT '客户 ID',
  `customer_no` varchar(24) NOT NULL DEFAULT '' COMMENT '客户号',
  `name` varchar(32) NOT NULL DEFAULT '' COMMENT '姓名',
  `id_card` varchar(24) NOT NULL DEFAULT '' COMMENT '证件号',
  `phone` varchar(20) NOT NULL DEFAULT '' COMMENT '手机号',
  `city` varchar(32) NOT NULL DEFAULT '' COMMENT '城市',
  `risk_level` tinyint NOT NULL DEFAULT 1 COMMENT '风险等级 1低 2中 3高',
  `open_at` datetime DEFAULT NULL COMMENT '开户时间',
  PRIMARY KEY (`customer_id`),
  KEY `idx_customer_phone` (`phone`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='客户'""",
    "fin_account": """
CREATE TABLE IF NOT EXISTS `fin_account` (
  `account_id` int NOT NULL COMMENT '账户 ID',
  `customer_id` int NOT NULL COMMENT '客户 ID',
  `account_no` varchar(32) NOT NULL DEFAULT '' COMMENT '账号',
  `bank_name` varchar(64) NOT NULL DEFAULT '' COMMENT '开户银行',
  `account_type` tinyint NOT NULL DEFAULT 1 COMMENT '1借记 2信用 3对公',
  `balance` decimal(16,2) NOT NULL DEFAULT 0.00 COMMENT '余额',
  `open_at` datetime DEFAULT NULL COMMENT '开户时间',
  `branch_id` int NOT NULL DEFAULT 0 COMMENT '开户网点',
  PRIMARY KEY (`account_id`),
  KEY `idx_account_customer` (`customer_id`),
  KEY `idx_account_no` (`account_no`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='账户'""",
    "fin_card": """
CREATE TABLE IF NOT EXISTS `fin_card` (
  `card_id` int NOT NULL COMMENT '卡 ID',
  `account_id` int NOT NULL COMMENT '账户 ID',
  `card_no` varchar(24) NOT NULL DEFAULT '' COMMENT '卡号',
  `card_type` tinyint NOT NULL DEFAULT 1 COMMENT '1借记卡 2信用卡',
  `phone` varchar(20) NOT NULL DEFAULT '' COMMENT '预留手机号',
  `status` tinyint NOT NULL DEFAULT 1 COMMENT '1正常 2冻结 3注销',
  PRIMARY KEY (`card_id`),
  KEY `idx_card_account` (`account_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='银行卡'""",
    "fin_device": """
CREATE TABLE IF NOT EXISTS `fin_device` (
  `device_id` int NOT NULL COMMENT '设备 ID',
  `device_no` varchar(64) NOT NULL DEFAULT '' COMMENT '设备指纹',
  `device_type` tinyint NOT NULL DEFAULT 1 COMMENT '1手机 2平板 3电脑',
  `first_seen` datetime DEFAULT NULL COMMENT '首次出现',
  PRIMARY KEY (`device_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='设备'""",
    "fin_device_login": """
CREATE TABLE IF NOT EXISTS `fin_device_login` (
  `login_id` int NOT NULL COMMENT '登录记录 ID',
  `customer_id` int NOT NULL COMMENT '客户 ID',
  `device_id` int NOT NULL COMMENT '设备 ID',
  `login_at` datetime DEFAULT NULL COMMENT '登录时间',
  PRIMARY KEY (`login_id`),
  KEY `idx_login_customer` (`customer_id`),
  KEY `idx_login_device` (`device_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='客户登录设备'""",
    "fin_holding": """
CREATE TABLE IF NOT EXISTS `fin_holding` (
  `holding_id` int NOT NULL COMMENT '持仓 ID',
  `customer_id` int NOT NULL COMMENT '客户 ID',
  `product_id` int NOT NULL COMMENT '产品 ID',
  `amount` decimal(16,2) NOT NULL DEFAULT 0.00 COMMENT '持有金额',
  `open_at` datetime DEFAULT NULL COMMENT '起购时间',
  PRIMARY KEY (`holding_id`),
  KEY `idx_holding_customer` (`customer_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='客户持有产品'""",
    "fin_risk_event": """
CREATE TABLE IF NOT EXISTS `fin_risk_event` (
  `event_id` int NOT NULL COMMENT '风险事件 ID',
  `customer_id` int NOT NULL COMMENT '客户 ID',
  `rule_code` varchar(64) NOT NULL DEFAULT '' COMMENT '命中的规则',
  `score` int NOT NULL DEFAULT 0 COMMENT '风险分（0~100）',
  `happened_at` datetime DEFAULT NULL COMMENT '发生时间',
  `channel_code` tinyint NOT NULL DEFAULT 0 COMMENT '渠道码',
  PRIMARY KEY (`event_id`),
  KEY `idx_risk_customer` (`customer_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='风险事件'""",
    "fin_txn": """
CREATE TABLE IF NOT EXISTS `fin_txn` (
  `txn_id` bigint NOT NULL COMMENT '交易 ID',
  `from_account_id` int NOT NULL DEFAULT 0 COMMENT '转出账户（0=外部）',
  `to_account_id` int NOT NULL DEFAULT 0 COMMENT '转入账户（0=外部）',
  `merchant_id` int NOT NULL DEFAULT 0 COMMENT '商户（0=非消费）',
  `amount` decimal(16,2) NOT NULL DEFAULT 0.00 COMMENT '金额',
  `channel_code` tinyint NOT NULL DEFAULT 1 COMMENT '渠道码（fin_channel_dict）',
  `direction` tinyint NOT NULL DEFAULT 1 COMMENT '1支出 2收入',
  `txn_at` datetime DEFAULT NULL COMMENT '交易时间',
  PRIMARY KEY (`txn_id`),
  KEY `idx_txn_from` (`from_account_id`),
  KEY `idx_txn_to` (`to_account_id`),
  KEY `idx_txn_merchant` (`merchant_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='交易流水'""",
}


def _name() -> str:
    return RNG.choice(SURNAMES) + "".join(RNG.choice(GIVEN) for _ in range(RNG.choice((1, 2))))


def _phone() -> str:
    return "1" + RNG.choice(["30", "31", "35", "36", "37", "38", "39", "50", "58", "59",
                             "70", "86", "88"]) + f"{RNG.randint(0, 99999999):08d}"


def _id_card() -> str:
    return ("3301" + f"{RNG.randint(1, 13):02d}"
            + RNG.choice(["1985", "1990", "1993", "1997", "2000"])
            + f"{RNG.randint(1, 9999):04d}")


def _dt(days_back: int = 540) -> datetime:
    # 演示库列是 MySQL DATETIME（无时区）⇒ 这里刻意用 naive datetime。
    base = datetime(2025, 1, 1) + timedelta(  # noqa: DTZ001
        days=RNG.randint(0, days_back), seconds=RNG.randint(0, 86399))
    return base


def _d(v: float) -> Decimal:
    return Decimal(f"{v:.2f}")


def _rows() -> dict[str, list[dict]]:
    """每个表的目标行（确定性：同一个 RNG 种子每次生成同一份）。"""
    out: dict[str, list[dict]] = {}

    out["fin_branch"] = [
        {"branch_id": i, "branch_name": f"{RNG.choice(CITIES)}{RNG.choice(['城东', '城西', '中心', '高新'])}支行",
         "city": ""} for i in range(1, N_BRANCH + 1)]
    for r in out["fin_branch"]:
        r["city"] = r["branch_name"][:3]

    out["fin_product"] = [
        {"product_id": i, "product_name": f"{RNG.choice(['稳盈', '添利', '安心', '成长'])}{i}号",
         "product_type": RNG.choice(PRODUCT_TYPES), "risk_grade": RNG.randint(1, 5)}
        for i in range(1, N_PRODUCT + 1)]

    out["fin_channel_dict"] = [
        {"channel_code": c, "channel_name": n, "description": d} for c, n, d in CHANNELS]

    out["fin_merchant"] = [
        {"merchant_id": i, "merchant_name": f"{RNG.choice(MERCHANT_CATS)}{i}店",
         "category": "", "city": RNG.choice(CITIES)} for i in range(1, N_MERCHANT + 1)]
    for r in out["fin_merchant"]:
        r["category"] = r["merchant_name"].rstrip("0123456789店") or "其他"

    out["fin_customer"] = [
        {"customer_id": i, "customer_no": f"C{i:06d}", "name": _name(),
         "id_card": _id_card(), "phone": _phone(), "city": RNG.choice(CITIES),
         "risk_level": RNG.choice(RISK_LEVELS), "open_at": _dt()}
        for i in range(1, N_CUSTOMER + 1)]

    out["fin_account"] = [
        {"account_id": i, "customer_id": RNG.randint(1, N_CUSTOMER),
         "account_no": "62" + "".join(str(RNG.randint(0, 9)) for _ in range(14)),
         "bank_name": RNG.choice(BANKS), "account_type": RNG.choice(ACCOUNT_TYPES),
         "balance": _d(RNG.uniform(0, 500000)), "open_at": _dt(),
         "branch_id": RNG.randint(1, N_BRANCH)}
        for i in range(1, N_ACCOUNT + 1)]

    out["fin_card"] = [
        {"card_id": i, "account_id": RNG.randint(1, N_ACCOUNT),
         "card_no": "62" + "".join(str(RNG.randint(0, 9)) for _ in range(14)),
         "card_type": RNG.choice([1, 1, 2]), "phone": _phone(),
         "status": RNG.choice([1, 1, 1, 2, 3])}
        for i in range(1, N_CARD + 1)]

    out["fin_device"] = [
        {"device_id": i, "device_no": "D" + "".join(str(RNG.randint(0, 9)) for _ in range(14)),
         "device_type": RNG.choice(DEVICE_TYPES), "first_seen": _dt()}
        for i in range(1, N_DEVICE + 1)]

    out["fin_holding"] = [
        {"holding_id": i, "customer_id": RNG.randint(1, N_CUSTOMER),
         "product_id": RNG.randint(1, N_PRODUCT), "amount": _d(RNG.uniform(1000, 800000)),
         "open_at": _dt()}
        for i in range(1, N_HOLDING + 1)]

    # 🔴 设备**故意**只集中在少数客户身上（1/5 的客户反复用同一批设备）——
    # 全随机的话「共用设备」这条关系一次也出现不了，演示图就只剩转账一种边。
    heavy = list(range(1, max(2, N_CUSTOMER // 5) + 1))
    out["fin_device_login"] = [
        {"login_id": i,
         "customer_id": RNG.choice(heavy) if RNG.random() < 0.7 else RNG.randint(1, N_CUSTOMER),
         "device_id": RNG.randint(1, max(2, N_DEVICE // 5)) if RNG.random() < 0.7
                      else RNG.randint(1, N_DEVICE),
         "login_at": _dt()}
        for i in range(1, N_LOGIN + 1)]

    out["fin_risk_event"] = [
        {"event_id": i, "customer_id": RNG.randint(1, N_CUSTOMER),
         "rule_code": RNG.choice(RISK_RULES), "score": RNG.randint(30, 100),
         "happened_at": _dt(), "channel_code": RNG.randint(1, len(CHANNELS))}
        for i in range(1, N_RISK + 1)]

    txns: list[dict] = []
    for i in range(1, N_TXN + 1):
        kind = RNG.random()
        row = {"txn_id": i, "from_account_id": 0, "to_account_id": 0, "merchant_id": 0,
               "amount": _d(RNG.uniform(10, 200000)),
               "channel_code": RNG.randint(1, len(CHANNELS)),
               "direction": 1, "txn_at": _dt()}
        if kind < 0.55:            # 账户间转账
            row["from_account_id"] = RNG.randint(1, N_ACCOUNT)
            row["to_account_id"] = RNG.randint(1, N_ACCOUNT)
        elif kind < 0.90:          # 消费
            row["from_account_id"] = RNG.randint(1, N_ACCOUNT)
            row["merchant_id"] = RNG.randint(1, N_MERCHANT)
        else:                      # 外部入账（只落一头）
            row["to_account_id"] = RNG.randint(1, N_ACCOUNT)
            row["direction"] = 2
        if row["from_account_id"] == row["to_account_id"]:
            row["to_account_id"] = 0
        txns.append(row)
    out["fin_txn"] = txns

    return out


def _insert(conn, table: str, rows: list[dict]) -> None:
    from sqlalchemy import text

    if not rows:
        return
    cols = list(rows[0])
    stmt = text(f"INSERT INTO `{table}` ({', '.join(f'`{c}`' for c in cols)}) VALUES "
                f"({', '.join(':' + c for c in cols)})")
    for i in range(0, len(rows), 1000):
        conn.execute(stmt, rows[i:i + 1000])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--tenant", default=TENANT)
    ap.add_argument("--ds", default=DATASOURCE_ID)
    ap.add_argument("--db", default=SCHEMA)
    ap.add_argument("--install-pack", action="store_true",
                    help="顺带把「金融」技能包装进该空间（写入 8 条 fin_* 表关联）")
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
    # --dry-run 必须在**建立任何连接之前**返回：目标库此刻还不存在，
    # 连它会直接 1049（"Unknown database"），把一次预演变成一次报错。
    if args.dry_run:
        print(f"[dry] CREATE DATABASE IF NOT EXISTS `{args.db}`")
        for table in DDL:
            print(f"[dry] 建表 {table}")
        for table, data in rows.items():
            print(f"[dry] {table}: → {len(data)} 行（空表才灌）")
        if args.install_pack:
            print("[dry] 安装技能包 finance（8 条表关联）")
        print("[dry] 完成（没有写库）")
        return 0

    # ① 先连**服务器级**（不带库名）把库建出来；否则下面带库名的连接会 1049。
    server = dict(parts)
    server["db_name"] = ""
    eng = create_engine(compose_db_url(server))
    with eng.begin() as conn:
        conn.execute(text(
            f"CREATE DATABASE IF NOT EXISTS `{args.db}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"))
    eng.dispose()

    # ② 再连到目标库建表灌数。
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

    if args.install_pack:
        from octoever.skill_packs.installer import install

        rec = install(args.tenant, "finance")
        if rec is None:
            print("⚠️ 技能包 finance 不存在，表关联没装（研判仍可用，但码表要模型自己 JOIN）")
        else:
            print(f"  · 技能包 finance {rec['version']}：新增 "
                  f"{rec['added']['relations']} 条表关联")
    print(f"✅ 演示库 `{args.db}` 就绪。研判请求里带 db_name={args.db}。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
