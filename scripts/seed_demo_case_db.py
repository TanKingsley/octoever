#!/usr/bin/env python3
"""给演示/联调业务库 `anti_fraud_case` 扩容：补数据 + 新建 10 张案件域表。

为什么要有这个脚本：现有 5 张表各 100 行，NL2SQL / 本体关联 / 报表 / 大屏
在这么小的库上测不出东西（选表命中、JOIN 路径、聚合口径都太容易碰巧对）。

幂等：已有表**只补到目标行数**（按主键最大值续号），新表 `CREATE TABLE IF NOT EXISTS`
且**只在空表时灌数**；重复执行不会重复插入。

用法（仓库根目录）：

    .venv/bin/python scripts/seed_demo_case_db.py            # 真写
    .venv/bin/python scripts/seed_demo_case_db.py --dry-run  # 只打印要做什么

🔴 只针对**演示库**：连的是「空间默认数据源」，不读也不写 `.env` 明文。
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
SCHEMA = "anti_fraud_case"

# 目标行数（含原有 100 行）
N_CASE = 1000
N_VICTIM = 2000
N_SUSPECT = 1200
N_ACCOUNT = 3000
N_FLOW = 50000
N_EVIDENCE = 4000
N_CALL = 30000
N_CARD = 3000
N_FREEZE = 2500
N_REPORT = 2000
N_RELATION = 1500
N_DEVICE = 3500
N_CHAIN = 8000
N_POLICE = 300

RNG = random.Random(20261114)

SURNAMES = "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤"
GIVEN = ["伟", "芳", "娜", "秀英", "敏", "静", "丽", "强", "磊", "军", "洋", "勇", "艳",
         "杰", "娟", "涛", "明", "超", "秀兰", "霞", "平", "刚", "桂英", "建国", "文",
         "浩", "宇", "欣", "雪", "晨", "鹏", "辉", "斌", "琳", "鑫", "婷", "磊", "凯"]

DISTRICTS = ["西湖区", "上城区", "拱墅区", "滨江区", "萧山区", "余杭区", "临平区",
             "钱塘区", "富阳区", "临安区", "桐庐县", "淳安县", "建德市"]
UNITS = [f"{d}{s}派出所" for d in DISTRICTS for s in ("城东", "城西", "中心", "新城")]
BANKS = ["中国工商银行", "中国农业银行", "中国银行", "中国建设银行", "交通银行",
         "招商银行", "浦发银行", "中信银行", "兴业银行", "民生银行", "平安银行",
         "邮储银行", "浙江农商银行", "微众银行", "网商银行"]
PAY = ["微信支付", "支付宝", "抖音支付", "云闪付", "USDT钱包"]
ACCOUNT_TYPES = [1, 1, 1, 1, 2, 2, 3, 3, 4, 5]
RISK = [1, 1, 2, 2, 3]
FREEZE = [0, 0, 0, 0, 0, 1, 2]
ROLES = [1, 2, 3, 4, 5, 6]
CASE_TYPES = [1, 1, 2, 2, 3, 4, 5, 6, 6, 7, 7, 8, 9, 10]
#: 案件类型字典（`case_info.case_type` 的**唯一可读口径**）。原先 case_type 只是 1~7 的裸整数、
#: 与 case_name 各自随机 ⇒ 「杭州案件特征」这类分析读不出可读类别。字典表见 DDL['case_type_dict']。
CASE_TYPE_NAMES: dict[int, tuple[str, str, str]] = {
    1: ("刷单返利诈骗", "利诱型", "以兼职刷单/点赞返利为名诱导垫付资金"),
    2: ("冒充客服退款诈骗", "冒充型", "冒充电商/快递客服以理赔退款为由诱导转账"),
    3: ("虚假投资理财诈骗", "利诱型", "以高回报理财/荐股平台为名诱导充值"),
    4: ("冒充公检法诈骗", "冒充型", "冒充公安/检察院以涉案审查为由要求转账验资"),
    5: ("网络贷款诈骗", "利诱型", "以低息无抵押放款为名骗取保证金/解冻费"),
    6: ("交友诱导投资诈骗", "情感型", "婚恋交友建立信任后诱导投资/赌博（杀猪盘）"),
    7: ("虚假购物游戏交易诈骗", "交易型", "低价商品/游戏账号装备交易后不发货或骗取解冻费"),
    8: ("网络赌博跑分洗钱", "资金型", "搭建赌博平台/招募卡农跑分，为电诈资金提供转移通道"),
    9: ("裸聊敲诈勒索", "情感型", "诱骗下载 APP 裸聊并录制视频，以此要挟转账消视频"),
    10: ("二手交易私下转账", "交易型", "二手/私下交易诱导脱离平台付款后不发货或拉黑"),
}
CASE_LEVELS = [1, 1, 1, 2, 2, 3]
CASE_STATUS = [0, 1, 1, 1, 2, 3, 4]
CALL_TYPES = [1, 1, 1, 2, 3, 4]
EVIDENCE_TYPES = [1, 2, 3, 4, 5, 6, 7]
REL_TYPES = [1, 2, 3, 3, 4, 5, 6]
DEVICE_TYPES = [1, 1, 1, 2, 3, 4, 5]


def _name() -> str:
    return RNG.choice(SURNAMES) + "".join(RNG.choice(GIVEN) for _ in range(RNG.choice((1, 2))))


def _id_card() -> str:
    return "3301%02d%s%04d" % (RNG.randint(1, 13), RNG.choice(["1985", "1990", "1993",
                                                              "1997", "2000"]),
                              RNG.randint(1, 9999))


def _phone() -> str:
    return "1" + RNG.choice(["30", "31", "32", "35", "36", "37", "38", "39", "50", "58",
                             "59", "70", "86", "88", "89"]) + "%08d" % RNG.randint(0, 99999999)


def _card_no() -> str:
    return "62" + "".join(str(RNG.randint(0, 9)) for _ in range(14))


def _dt(days_back: int = 320) -> datetime:
    base = datetime(2026, 1, 1) + timedelta(days=RNG.randint(0, days_back),
                                            seconds=RNG.randint(0, 86399))
    return base


def _d(v: float) -> Decimal:
    return Decimal(f"{v:.2f}")


DDL: dict[str, str] = {
    "case_type_dict": """
CREATE TABLE IF NOT EXISTS `case_type_dict` (
  `type_code` tinyint NOT NULL COMMENT '案件类型码（case_info.case_type）',
  `type_name` varchar(64) NOT NULL DEFAULT '' COMMENT '类型名称（可读口径）',
  `type_group` varchar(32) NOT NULL DEFAULT '' COMMENT '类型分组：利诱型/冒充型/情感型/交易型',
  `description` varchar(255) NOT NULL DEFAULT '' COMMENT '一句话说明（进提示词的可读定义）',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`type_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='案件类型字典表（case_info.case_type 的可读口径）'""",
    # 增量补数的幂等台账（`augment_*` 只在没记过时跑一次）
    "seed_meta": """
CREATE TABLE IF NOT EXISTS `seed_meta` (
  `k` varchar(64) NOT NULL COMMENT '增量批次键',
  `v` varchar(255) NOT NULL DEFAULT '' COMMENT '备注/影响行数',
  `update_at` datetime DEFAULT NULL COMMENT '执行时间',
  PRIMARY KEY (`k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='种子数据增量批次台账'""",
    "case_region": """
CREATE TABLE IF NOT EXISTS `case_region` (
  `region_code` varchar(12) NOT NULL COMMENT '行政区划代码',
  `province` varchar(32) NOT NULL DEFAULT '' COMMENT '省/直辖市',
  `city` varchar(32) NOT NULL DEFAULT '' COMMENT '地市',
  `county` varchar(32) NOT NULL DEFAULT '' COMMENT '区县',
  `region_level` tinyint NOT NULL DEFAULT 3 COMMENT '层级：1省 2市 3区县',
  `police_unit` varchar(128) NOT NULL DEFAULT '' COMMENT '对应反诈承办单位',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  PRIMARY KEY (`region_code`),
  KEY `idx_region_county` (`county`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='区域行政区划码表（案件辖区维度）'""",
    "sys_user": """
CREATE TABLE IF NOT EXISTS `sys_user` (
  `user_id` bigint NOT NULL COMMENT '民警用户ID',
  `username` varchar(64) NOT NULL DEFAULT '' COMMENT '登录账号',
  `real_name` varchar(32) NOT NULL DEFAULT '' COMMENT '真实姓名',
  `police_no` varchar(32) NOT NULL DEFAULT '' COMMENT '警号',
  `police_unit` varchar(128) NOT NULL DEFAULT '' COMMENT '所属单位',
  `role` tinyint NOT NULL DEFAULT 1 COMMENT '角色：1民警 2中队长 3大队长 4管理员',
  `phone` varchar(20) NOT NULL DEFAULT '' COMMENT '工作手机号',
  `status` tinyint NOT NULL DEFAULT 1 COMMENT '状态：1在职 0停用',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  PRIMARY KEY (`user_id`),
  KEY `idx_user_unit` (`police_unit`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='民警/系统用户表（case_info.handler_police_id 关联）'""",
    "case_evidence": """
CREATE TABLE IF NOT EXISTS `case_evidence` (
  `evidence_id` bigint NOT NULL AUTO_INCREMENT COMMENT '证据主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `evidence_type` tinyint NOT NULL DEFAULT 1 COMMENT '证据类型：1转账凭证 2聊天记录 3通话录音 4网页截图 5视频 6电子数据 7笔录',
  `evidence_name` varchar(256) NOT NULL DEFAULT '' COMMENT '证据名称',
  `file_path` varchar(512) NOT NULL DEFAULT '' COMMENT '文件存储路径',
  `file_hash` varchar(64) NOT NULL DEFAULT '' COMMENT '文件SHA256摘要',
  `collect_time` datetime DEFAULT NULL COMMENT '取证时间',
  `collector` varchar(64) NOT NULL DEFAULT '' COMMENT '取证民警',
  `verify_status` tinyint NOT NULL DEFAULT 0 COMMENT '核验状态：0待核验 1已核验 2存疑',
  `remark` varchar(512) NOT NULL DEFAULT '' COMMENT '备注',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`evidence_id`),
  KEY `idx_evidence_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='案件证据材料表'""",
    "case_call_record": """
CREATE TABLE IF NOT EXISTS `case_call_record` (
  `call_id` bigint NOT NULL AUTO_INCREMENT COMMENT '通话记录主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `suspect_id` bigint DEFAULT NULL COMMENT '关联嫌疑人ID，可为空',
  `caller_phone` varchar(20) NOT NULL DEFAULT '' COMMENT '主叫号码',
  `callee_phone` varchar(20) NOT NULL DEFAULT '' COMMENT '被叫号码',
  `call_time` datetime DEFAULT NULL COMMENT '通话开始时间',
  `duration_sec` int NOT NULL DEFAULT 0 COMMENT '通话时长（秒）',
  `call_type` tinyint NOT NULL DEFAULT 1 COMMENT '通话类型：1电话 2短信 3VoIP 4微信语音',
  `tower_location` varchar(128) NOT NULL DEFAULT '' COMMENT '基站/归属地',
  `is_key_call` tinyint NOT NULL DEFAULT 0 COMMENT '是否关键通话：0否 1是',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`call_id`),
  KEY `idx_call_case` (`case_id`),
  KEY `idx_call_suspect` (`suspect_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='涉案通话记录表'""",
    "case_bank_card": """
CREATE TABLE IF NOT EXISTS `case_bank_card` (
  `card_id` bigint NOT NULL AUTO_INCREMENT COMMENT '卡片主键',
  `account_id` bigint NOT NULL COMMENT '关联涉案账户ID',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `suspect_id` bigint DEFAULT NULL COMMENT '账户归属嫌疑人ID',
  `card_no` varchar(32) NOT NULL DEFAULT '' COMMENT '银行卡号（脱敏）',
  `bank_name` varchar(128) NOT NULL DEFAULT '' COMMENT '发卡行',
  `open_branch` varchar(128) NOT NULL DEFAULT '' COMMENT '开户网点',
  `open_time` datetime DEFAULT NULL COMMENT '开户时间',
  `card_status` tinyint NOT NULL DEFAULT 0 COMMENT '卡状态：0正常 1止付 2冻结 3销户',
  `credit_limit` decimal(18,2) NOT NULL DEFAULT 0.00 COMMENT '单日交易限额',
  `is_first_card` tinyint NOT NULL DEFAULT 0 COMMENT '是否一级涉案卡：0否 1是',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`card_id`),
  KEY `idx_card_account` (`account_id`),
  KEY `idx_card_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='涉案银行卡信息表'""",
    "case_freeze_record": """
CREATE TABLE IF NOT EXISTS `case_freeze_record` (
  `freeze_id` bigint NOT NULL AUTO_INCREMENT COMMENT '冻结记录主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `account_id` bigint NOT NULL COMMENT '关联涉案账户ID',
  `freeze_amount` decimal(18,2) NOT NULL DEFAULT 0.00 COMMENT '冻结金额',
  `freeze_time` datetime DEFAULT NULL COMMENT '冻结时间',
  `unfreeze_time` datetime DEFAULT NULL COMMENT '解冻时间，空=仍在冻结',
  `freeze_status` tinyint NOT NULL DEFAULT 0 COMMENT '状态：0冻结中 1已解冻 2冻结失败',
  `freeze_authority` varchar(128) NOT NULL DEFAULT '' COMMENT '冻结执行机关',
  `freeze_doc_no` varchar(64) NOT NULL DEFAULT '' COMMENT '冻结文书编号',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`freeze_id`),
  KEY `idx_freeze_account` (`account_id`),
  KEY `idx_freeze_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='资金冻结记录表'""",
    "case_report": """
CREATE TABLE IF NOT EXISTS `case_report` (
  `report_id` bigint NOT NULL AUTO_INCREMENT COMMENT '报案记录主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `victim_id` bigint NOT NULL COMMENT '关联受害人ID',
  `report_time` datetime DEFAULT NULL COMMENT '报案时间',
  `report_way` tinyint NOT NULL DEFAULT 1 COMMENT '报案渠道：1线下派出所 2 110电话 3国家反诈APP 4线上举报',
  `report_content` varchar(1024) NOT NULL DEFAULT '' COMMENT '报案陈述摘要',
  `police_unit` varchar(128) NOT NULL DEFAULT '' COMMENT '受理单位',
  `accept_status` tinyint NOT NULL DEFAULT 0 COMMENT '受理状态：0待受理 1已受理 2已立案 3退回',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`report_id`),
  KEY `idx_report_victim` (`victim_id`),
  KEY `idx_report_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='报案登记表'""",
    "case_suspect_relation": """
CREATE TABLE IF NOT EXISTS `case_suspect_relation` (
  `relation_id` bigint NOT NULL AUTO_INCREMENT COMMENT '关系主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `suspect_a_id` bigint NOT NULL COMMENT '嫌疑人A',
  `suspect_b_id` bigint NOT NULL COMMENT '嫌疑人B',
  `relation_type` tinyint NOT NULL DEFAULT 3 COMMENT '关系类型：1同乡 2亲属 3同案 4上下线 5同行 6资金往来',
  `confidence` decimal(5,2) NOT NULL DEFAULT 0.50 COMMENT '关系可信度（0-1）',
  `source` varchar(64) NOT NULL DEFAULT '' COMMENT '关系来源',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`relation_id`),
  KEY `idx_rel_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='嫌疑人关系表'""",
    "case_device": """
CREATE TABLE IF NOT EXISTS `case_device` (
  `device_id` bigint NOT NULL AUTO_INCREMENT COMMENT '设备主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `suspect_id` bigint DEFAULT NULL COMMENT '关联嫌疑人ID',
  `device_type` tinyint NOT NULL DEFAULT 1 COMMENT '设备类型：1手机 2电脑 3平板 4物联网卡 5GoIP设备',
  `imei` varchar(64) NOT NULL DEFAULT '' COMMENT 'IMEI/设备标识（脱敏）',
  `mac_addr` varchar(32) NOT NULL DEFAULT '' COMMENT 'MAC地址',
  `brand_model` varchar(64) NOT NULL DEFAULT '' COMMENT '品牌型号',
  `first_seen` datetime DEFAULT NULL COMMENT '首次出现时间',
  `last_seen` datetime DEFAULT NULL COMMENT '最近出现时间',
  `is_control` tinyint NOT NULL DEFAULT 0 COMMENT '是否作案设备：0否 1是',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`device_id`),
  KEY `idx_device_suspect` (`suspect_id`),
  KEY `idx_device_case` (`case_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='涉案设备表'""",
    "case_transfer_chain": """
CREATE TABLE IF NOT EXISTS `case_transfer_chain` (
  `chain_id` bigint NOT NULL AUTO_INCREMENT COMMENT '链路主键',
  `case_id` bigint NOT NULL COMMENT '关联案件ID',
  `from_account` varchar(128) NOT NULL DEFAULT '' COMMENT '转出账号',
  `to_account` varchar(128) NOT NULL DEFAULT '' COMMENT '收款账号',
  `from_account_id` bigint DEFAULT NULL COMMENT '转出涉案账户ID',
  `to_account_id` bigint DEFAULT NULL COMMENT '收款涉案账户ID',
  `transfer_money` decimal(18,2) NOT NULL DEFAULT 0.00 COMMENT '转账金额',
  `transfer_time` datetime DEFAULT NULL COMMENT '转账时间',
  `chain_level` tinyint NOT NULL DEFAULT 1 COMMENT '链路层级：1一级卡 2二级卡 3三级卡 4取现',
  `channel` varchar(32) NOT NULL DEFAULT '' COMMENT '通道：银行/微信/支付宝/USDT',
  `create_at` datetime DEFAULT NULL COMMENT '记录创建时间',
  `update_at` datetime DEFAULT NULL COMMENT '记录更新时间',
  `delete_mark` tinyint NOT NULL DEFAULT 0 COMMENT '逻辑删除：0正常 1已删除',
  PRIMARY KEY (`chain_id`),
  KEY `idx_chain_case` (`case_id`),
  KEY `idx_chain_from` (`from_account`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='资金转移链路表'""",
}


def _regions() -> list[dict]:
    rows: list[dict] = []
    now = datetime(2026, 1, 1)
    # 省代码 → (省名, {市: [区县]})；市级代码 = 省*10000 + 序号*100（贴近真实区划码）
    plan = {
        33: ("浙江省", {"杭州市": DISTRICTS,
                        "宁波市": ["海曙区", "江北区", "鄞州区", "镇海区", "北仑区"],
                        "温州市": ["鹿城区", "龙湾区", "瓯海区", "瑞安市"],
                        "嘉兴市": ["南湖区", "秀洲区", "桐乡市"],
                        "绍兴市": ["越城区", "柯桥区", "上虞区"]}),
        32: ("江苏省", {"南京市": ["玄武区", "秦淮区", "建邺区", "江宁区"],
                        "苏州市": ["姑苏区", "吴中区", "昆山市"]}),
        44: ("广东省", {"广州市": ["天河区", "越秀区", "白云区", "番禺区"],
                        "深圳市": ["福田区", "南山区", "龙岗区", "宝安区"]}),
        41: ("河南省", {"郑州市": ["金水区", "二七区", "中原区"],
                        "洛阳市": ["涧西区", "洛龙区"]}),
        51: ("四川省", {"成都市": ["锦江区", "武侯区", "成华区", "双流区"]}),
        34: ("安徽省", {"合肥市": ["蜀山区", "包河区", "庐阳区"]}),
        36: ("江西省", {"南昌市": ["东湖区", "西湖区", "青山湖区"]}),
    }
    for pid, (prov, cities) in plan.items():
        base = pid * 10000
        rows.append({"region_code": str(base), "province": prov, "city": "", "county": "",
                     "region_level": 1, "police_unit": f"{prov}公安厅反诈中心",
                     "create_at": now})
        for ci, (city, counties) in enumerate(cities.items(), start=1):
            city_code = base + ci * 100
            rows.append({"region_code": str(city_code), "province": prov, "city": city,
                         "county": "", "region_level": 2,
                         "police_unit": f"{city}公安局反诈中心", "create_at": now})
            for i, county in enumerate(counties, start=1):
                rows.append({"region_code": str(city_code + i), "province": prov,
                             "city": city, "county": county, "region_level": 3,
                             "police_unit": f"{county}公安局反诈中队", "create_at": now})
    return rows


def _police_users() -> list[dict]:
    out = []
    for uid in range(1, N_POLICE + 1):
        out.append({
            "user_id": uid,
            "username": f"police{uid:04d}",
            "real_name": _name(),
            "police_no": f"33{uid:06d}",
            "police_unit": RNG.choice(UNITS),
            "role": RNG.choice([1, 1, 1, 1, 2, 3, 4]),
            "phone": _phone(),
            "status": 1 if RNG.random() < 0.95 else 0,
            "create_at": _dt(), "update_at": _dt(),
        })
    return out


def _new_cases(start: int, end: int) -> list[dict]:
    out = []
    for cid in range(start, end + 1):
        file_dt = _dt()
        status = RNG.choice(CASE_STATUS)
        close = file_dt + timedelta(days=RNG.randint(20, 150)) if status in (2, 3, 4) else None
        # 🔴 案名必须由**类型**推出来（原先两者各自随机 ⇒ 同一案件「案由说刷单、类型说冒充客服」，
        # 图谱/特征分析按类型聚合时和案名对不上）。类型名与说明见 CASE_TYPE_NAMES。
        ctype = RNG.choice(CASE_TYPES)
        tname, _tgroup, tdesc = CASE_TYPE_NAMES[ctype]
        out.append({
            "case_id": cid,
            "case_code": f"FA2026{cid:06d}",
            "case_name": tname + "案",
            "case_type": ctype,
            "case_level": RNG.choice(CASE_LEVELS),
            "crime_address": f"浙江省杭州市{RNG.choice(DISTRICTS)}"
                             f"{RNG.choice(['文一西路', '延安路', '江南大道', '文三路'])}"
                             f"{RNG.randint(1, 999)}号",
            "happen_time": file_dt - timedelta(days=RNG.randint(0, 20)),
            "file_time": file_dt,
            "close_time": close,
            "case_status": status,
            "police_unit": RNG.choice(UNITS),
            "handler_police": "待分配",
            "handler_police_id": RNG.randint(1, N_POLICE),
            "total_loss_money": _d(RNG.uniform(2000, 900000)),
            "suspect_count": RNG.randint(0, 12),
            "victim_count": RNG.randint(1, 8),
            "case_summary": tdesc + "；受害人多次转账后对方失联。",
            "create_at": file_dt, "update_at": file_dt, "delete_mark": 0,
        })
    return out


def _new_victims(start: int, end: int, case_ids: list[int]) -> list[dict]:
    out = []
    ordered = sorted(case_ids)
    # 🔴 每个案件至少 1 名受害人：前 len(case_ids) 条按案件顺序一对一播，其余随机
    forced = {start + i: ordered[i] for i in range(min(len(ordered), end - start + 1))}
    for vid in range(start, end + 1):
        loss = _d(RNG.uniform(500, 300000))
        out.append({
            "victim_id": vid, "case_id": forced.get(vid, RNG.choice(case_ids)),
            "name": _name(), "id_card": _id_card(), "phone": _phone(),
            "age": RNG.randint(18, 72), "gender": RNG.choice([1, 1, 2, 2]),
            "address": f"浙江省杭州市{RNG.choice(DISTRICTS)}"
                       f"{RNG.choice(['文一西路', '延安路', '江南大道'])}"
                       f"{RNG.randint(1, 999)}号",
            "loss_money": loss, "report_time": _dt(),
            "report_way": RNG.choice([1, 2, 3, 4]),
            "harm_level": RNG.choice([1, 1, 2, 2, 3]),
            "victim_desc": "对方以兼职刷单返利为由要求下载指定APP并垫付资金。",
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    return out


def _new_suspects(start: int, end: int, case_ids: list[int]) -> list[dict]:
    out = []
    ordered = sorted(case_ids)
    forced = {start + i: ordered[i] for i in range(min(len(ordered), end - start + 1))}
    for sid in range(start, end + 1):
        arrest = RNG.choice([0, 1, 1, 2, 3, 4])
        out.append({
            "suspect_id": sid, "case_id": forced.get(sid, RNG.choice(case_ids)),
            "name": _name(), "alias": RNG.choice(["阿强", "老K", "小飞", "财神", "阿龙", ""]),
            "id_card": _id_card() if RNG.random() < 0.7 else "",
            "phone": ",".join(_phone() for _ in range(RNG.randint(1, 3))),
            "gender": RNG.choice([1, 1, 1, 2]),
            "birth": datetime(RNG.randint(1970, 2004), RNG.randint(1, 12),
                              RNG.randint(1, 28)).date(),
            "native_place": RNG.choice(["福建省安溪县", "广东省茂名市", "河南省周口市",
                                        "湖南省娄底市", "广西宾阳县", "江西省余干县"]),
            "current_address": f"浙江省杭州市{RNG.choice(DISTRICTS)}出租房{RNG.randint(1, 30)}号",
            "suspect_role": RNG.choice(ROLES),
            "arrest_status": arrest,
            "arrest_time": _dt() if arrest else None,
            "involve_money": _d(RNG.uniform(10000, 2000000)),
            "remark": "作案时使用多张他人银行卡收款。",
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    return out


def _new_accounts(start: int, end: int, case_ids: list[int],
                  suspect_by_case: dict[int, list[int]],
                  all_suspects: list[int]) -> list[dict]:
    out = []
    for aid in range(start, end + 1):
        atype = RNG.choice(ACCOUNT_TYPES)
        freeze = RNG.choice(FREEZE)
        cid = RNG.choice(case_ids)
        # 🔴 线上库 `case_account.suspect_id` 是 NOT NULL：案件没有嫌疑人时兜底挂一个人
        pool = suspect_by_case.get(cid) or all_suspects
        out.append({
            "account_id": aid, "case_id": cid,
            "suspect_id": RNG.choice(pool) if pool else 1,
            "account_type": atype, "account_no": _card_no(),
            "account_name": _name(),
            "bank_name": RNG.choice(BANKS) if atype == 1 else RNG.choice(PAY),
            "register_phone": _phone(),
            "freeze_status": freeze,
            "freeze_time": _dt() if freeze else None,
            "total_in_flow": _d(RNG.uniform(0, 3000000)),
            "total_out_flow": _d(RNG.uniform(0, 3000000)),
            "risk_level": RNG.choice(RISK),
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    return out


def _rows_case_children(case_ids: list[int], suspect_by_case: dict[int, list[int]],
                        account_by_case: dict[int, list[dict]],
                        victim_by_case: dict[int, list[int]]) -> dict[str, list[dict]]:
    evidence, calls, cards, freezes, reports, rels, devices, chains = [], [], [], [], [], [], [], []
    for _ in range(N_EVIDENCE):
        cid = RNG.choice(case_ids)
        evidence.append({
            "case_id": cid, "evidence_type": RNG.choice(EVIDENCE_TYPES),
            "evidence_name": RNG.choice(["转账截图", "聊天记录导出", "通话录音", "涉诈网页截图",
                                         "监控视频", "电子数据勘验报告", "询问笔录"]),
            "file_path": f"/evidence/{cid}/{RNG.randint(1000, 9999)}.pdf",
            "file_hash": "%064x" % RNG.getrandbits(256),
            "collect_time": _dt(), "collector": _name(),
            "verify_status": RNG.choice([0, 1, 1, 2]),
            "remark": "", "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    for _ in range(N_CALL):
        cid = RNG.choice(case_ids)
        sus = suspect_by_case.get(cid) or []
        calls.append({
            "case_id": cid, "suspect_id": RNG.choice(sus) if sus and RNG.random() < 0.8 else None,
            "caller_phone": _phone(), "callee_phone": _phone(),
            "call_time": _dt(), "duration_sec": RNG.choice([0, 12, 35, 68, 120, 240, 600]),
            "call_type": RNG.choice(CALL_TYPES),
            "tower_location": RNG.choice(DISTRICTS),
            "is_key_call": 1 if RNG.random() < 0.12 else 0,
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    accts = [a for a in (x for lst in account_by_case.values() for x in lst)]
    RNG.shuffle(accts)
    for acc in accts[:N_CARD]:
        cards.append({
            "account_id": acc["account_id"], "case_id": acc["case_id"],
            "suspect_id": acc.get("suspect_id"), "card_no": acc["account_no"],
            "bank_name": acc["bank_name"],
            "open_branch": f"{acc['bank_name']}{RNG.choice(DISTRICTS)}支行",
            "open_time": _dt(), "card_status": {0: 0, 1: 1, 2: 2}.get(acc["freeze_status"], 0),
            "credit_limit": _d(RNG.uniform(5000, 500000)),
            "is_first_card": 1 if RNG.random() < 0.3 else 0,
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    frozen = [a for a in accts if a["freeze_status"] in (1, 2)]
    for acc in frozen[:N_FREEZE]:
        status = RNG.choice([0, 0, 1, 1, 2])
        fz = acc.get("freeze_time") or _dt()
        freezes.append({
            "case_id": acc["case_id"], "account_id": acc["account_id"],
            "freeze_amount": _d(RNG.uniform(0, float(acc["total_in_flow"] or 0) + 1)),
            "freeze_time": fz,
            "unfreeze_time": fz + timedelta(days=RNG.randint(30, 180)) if status == 1 else None,
            "freeze_status": status,
            "freeze_authority": RNG.choice(UNITS),
            "freeze_doc_no": f"浙公冻字〔2026〕{RNG.randint(1, 9999)}号",
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    vids = [(vid, cid) for cid, lst in victim_by_case.items() for vid in lst]
    for vid, cid in vids[:N_REPORT]:
        reports.append({
            "case_id": cid, "victim_id": vid, "report_time": _dt(),
            "report_way": RNG.choice([1, 2, 3, 4]),
            "report_content": "称在网上被诱导转账，发现被骗后到派出所报案。",
            "police_unit": RNG.choice(UNITS),
            "accept_status": RNG.choice([0, 1, 1, 2]),
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    rel_cases = [cid for cid, sus in suspect_by_case.items() if len(sus) >= 2]
    for _ in range(N_RELATION):
        if not rel_cases:
            break
        cid = RNG.choice(rel_cases)
        a, b = RNG.sample(suspect_by_case[cid], 2)
        rels.append({
            "case_id": cid, "suspect_a_id": a, "suspect_b_id": b,
            "relation_type": RNG.choice(REL_TYPES),
            "confidence": _d(RNG.uniform(0.3, 0.99)),
            "source": RNG.choice(["笔录供述", "话单分析", "资金往来", "同住登记"]),
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    for _ in range(N_DEVICE):
        cid = RNG.choice(case_ids)
        sus = suspect_by_case.get(cid) or []
        first = _dt()
        devices.append({
            "case_id": cid, "suspect_id": RNG.choice(sus) if sus else None,
            "device_type": RNG.choice(DEVICE_TYPES),
            "imei": "86" + "".join(str(RNG.randint(0, 9)) for _ in range(13)),
            "mac_addr": ":".join("%02x" % RNG.randint(0, 255) for _ in range(6)),
            "brand_model": RNG.choice(["iPhone 13", "Redmi Note 12", "华为 P50",
                                       "GoIP-16口", "Oppo A58"]),
            "first_seen": first, "last_seen": first + timedelta(days=RNG.randint(0, 90)),
            "is_control": 1 if RNG.random() < 0.2 else 0,
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    chain_cases = [cid for cid, accs in account_by_case.items() if len(accs) >= 2]
    for _ in range(N_CHAIN):
        if not chain_cases:
            break
        cid = RNG.choice(chain_cases)
        a, b = RNG.sample(account_by_case[cid], 2)
        chains.append({
            "case_id": cid, "from_account": a["account_no"], "to_account": b["account_no"],
            "from_account_id": a["account_id"], "to_account_id": b["account_id"],
            "transfer_money": _d(RNG.uniform(100, 200000)), "transfer_time": _dt(),
            "chain_level": RNG.choice([1, 1, 2, 2, 3, 4]),
            "channel": RNG.choice(["银行", "银行", "微信", "支付宝", "USDT"]),
            "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
        })
    return {
        "case_evidence": evidence, "case_call_record": calls, "case_bank_card": cards,
        "case_freeze_record": freezes, "case_report": reports,
        "case_suspect_relation": rels, "case_device": devices,
        "case_transfer_chain": chains,
    }


#: 案名关键词 → 类型码（顺序即优先级）。
#: 🔴 先查字典全名（`type_name in name`），再按这里的顺序兜底：否则「股票群带单杀猪盘」会被
#: 「交友」抢成类型 6、而它其实是投资理财型，「虚拟货币跑分洗钱」也会被「投资」抢成类型 3。
_TYPE_KEYWORDS: list[tuple[int, tuple[str, ...]]] = [
    (4, ("公检法", "纪检", "税务", "海关", "出入境", "经侦", "反诈中心", "国安")),
    (9, ("裸聊", "敲诈")),
    (8, ("赌博", "跑分", "卡农", "GOIP", "引流", "洗钱", "棋牌", "百家乐", "扑克",
         "麻将", "彩票")),
    (1, ("刷单", "点赞", "兼职")),
    (2, ("客服", "理赔", "退货")),
    (10, ("二手", "私下交易")),
    (7, ("购物", "游戏")),
    (5, ("贷款", "经营贷", "消费贷", "网贷", "解冻", "信贷")),
    # 「杀猪盘」的定义性机制是**先交友后投资** ⇒ 归 6，⛔ 别被后面的「投资」抢走
    (6, ("杀猪盘", "交友")),
    (3, ("投资", "理财", "配资", "原油", "贵金属", "黄金", "外汇", "股票",
         "虚拟币", "虚拟货币", "期货")),
    (10, ("交易",)),
]


def _type_code_for_name(name: str) -> int | None:
    """从案名反推类型码（用于修**历史行**：老数据里 case_type 与案名各自随机、对不上）。"""
    n = name or ""
    for code, (tname, _group, _desc) in CASE_TYPE_NAMES.items():
        if tname in n:
            return code
    for code, words in _TYPE_KEYWORDS:
        if any(w in n for w in words):
            return code
    return None


def _normalize_case_types(conn) -> dict[str, int]:
    """把 `case_type` 钉成案名对应的类型，形成「可读类别 ↔ 整数码」一一对应。

    - `case_id <= 100`：**老演示行**案名与摘要都是精心写的 ⇒ 只改 `case_type`，⛔ 不动案名。
    - `case_id > 100`：本脚本生成，案名来自旧名称池 ⇒ 一并改成字典名 + 字典说明。
    幂等（同样输入永远得到同样结果），无需 seed_meta 记账。
    """
    from sqlalchemy import text

    fixed = renamed = 0
    for cid, name, cur, summary in conn.execute(text(
            "SELECT case_id, case_name, case_type, CASE WHEN case_summary IS NULL THEN '' "
            "ELSE case_summary END FROM case_info WHERE delete_mark=0")).all():
        cid, cur = int(cid), int(cur or 0)
        code = _type_code_for_name(name)
        if code is None:
            continue
        if cid > 100:
            tname, _g, tdesc = CASE_TYPE_NAMES[code]
            new_name, new_sum = tname + "案", tdesc + "；受害人多次转账后对方失联。"
            if cur == code and name == new_name and summary == new_sum:
                continue          # 已归一，别再白写 900 行
            conn.execute(text(
                "UPDATE case_info SET case_type=:t, case_name=:n, case_summary=:s "
                "WHERE case_id=:c"),
                {"t": code, "n": new_name, "s": new_sum, "c": cid})
            renamed += 1
        elif cur != code:
            conn.execute(text("UPDATE case_info SET case_type=:t WHERE case_id=:c"),
                         {"t": code, "c": cid})
            fixed += 1
    return {"type_fixed": fixed, "renamed": renamed}


def _case_type_rows() -> list[dict]:
    now = datetime.now()
    return [{"type_code": code, "type_name": name, "type_group": group,
             "description": desc, "create_at": now, "update_at": now, "delete_mark": 0}
            for code, (name, group, desc) in CASE_TYPE_NAMES.items()]


def _split_phones(raw) -> list[str]:
    """`case_suspect.phone` 是**逗号拼接多值**（1~3 个），图索引按号码匹配前必须拆开。"""
    return [p.strip() for p in str(raw or "").replace(" ", "").split(",") if p.strip()]


def _augment_links(conn) -> dict[str, int]:
    """增量补「人 — 号码」链路：嫌疑人号码 ↔ 受害人号码、同案嫌疑人互打。

    🔴 为什么必须补：原先 3 万条通话的号码是**独立随机池**，与 `case_suspect.phone` /
    `case_victim.phone` 几乎零交集（实测 30000 条里只有 1 条沾嫌疑人号码）⇒ 图索引做
    「这个号关联了谁」时通话这条边永远是空的。本函数**只在原有数据上追加**，⛔ 不改不删旧行。

    幂等：`seed_meta` 里有批次键就跳过（重复执行不会重复插入）。
    """
    from sqlalchemy import text

    KEY = "augment_links_v1"
    if conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"), {"k": KEY}).scalar():
        return {}

    suspects_by_case: dict[int, list[tuple[int, list[str]]]] = {}
    for sid, cid, ph in conn.execute(text(
            "SELECT suspect_id, case_id, phone FROM case_suspect "
            "WHERE delete_mark=0 AND phone<>''")):
        suspects_by_case.setdefault(int(cid), []).append((int(sid), _split_phones(ph)))
    victims_by_case: dict[int, list[tuple[int, str]]] = {}
    for vid, cid, ph in conn.execute(text(
            "SELECT victim_id, case_id, phone FROM case_victim "
            "WHERE delete_mark=0 AND phone<>''")):
        victims_by_case.setdefault(int(cid), []).append((int(vid), str(ph).strip()))
    cases = {int(cid): (happen, filed) for cid, happen, filed in conn.execute(text(
        "SELECT case_id, happen_time, file_time FROM case_info WHERE delete_mark=0"))}

    calls: list[dict] = []
    for cid, sus in suspects_by_case.items():
        pairs = [(sid, ph) for sid, phones in sus for ph in phones]
        if not pairs:
            continue
        _happen, filed = cases.get(cid, (None, None))
        base = filed or _happen or datetime.now()

        def _call(sid, caller, callee, days):
            return {
                "case_id": cid, "suspect_id": sid,
                "caller_phone": caller, "callee_phone": callee,
                "call_time": base - timedelta(days=RNG.randint(0, days),
                                              seconds=RNG.randint(0, 86399)),
                "duration_sec": RNG.choice([0, 12, 35, 68, 120, 240, 600]),
                "call_type": RNG.choice([1, 1, 1, 3]),   # 电诈以电话 + VoIP 为主
                "tower_location": RNG.choice(DISTRICTS),
                "is_key_call": 1 if RNG.random() < 0.15 else 0,
                "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
            }

        # ① 嫌疑人打给受害人（每个案件 1~2 个嫌疑人号码 × 最多 3 名受害人 × 1~2 通）
        vics = victims_by_case.get(cid) or []
        if vics:
            for sid, sph in pairs[:2]:
                for _vid, vph in vics[:3]:
                    if vph == sph:
                        continue
                    for _ in range(RNG.randint(1, 2)):
                        calls.append(_call(sid, sph, vph, 25))
        # ② 同案嫌疑人互打（团伙内部联络）
        if len(pairs) >= 2:
            (a_id, a_ph), (_b_id, b_ph) = RNG.sample(pairs, 2)
            for _ in range(RNG.randint(1, 2)):
                calls.append(_call(a_id, a_ph, b_ph, 40))

    if calls:
        _insert(conn, "case_call_record", calls)
    conn.execute(text("INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
                 {"k": KEY, "v": f"新增通话 {len(calls)} 条", "t": datetime.now()})
    return {"calls": len(calls)}


def _augment_shared_accounts(conn) -> dict[str, int]:
    """增量补「串并案」：同一个 `account_no` 出现在**多起案件**里。

    原数据里账户号是全局随机、无复用 ⇒ 「这些案是不是一伙的」这类跨案关联永远为 0。
    做法：挑 25 个枢纽账户，各在另外 2 起案件里再出现一份（同一账户号/开户行/注册手机），
    账号主来自**目标案件自己的嫌疑人**。同样只追加、不改旧行。
    """
    from sqlalchemy import text

    KEY = "augment_shared_accounts_v1"
    if conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"), {"k": KEY}).scalar():
        return {}

    hubs = conn.execute(text(
        "SELECT account_id, case_id, account_no, account_name, bank_name, register_phone, "
        "risk_level, account_type FROM case_account "
        "WHERE delete_mark=0 AND freeze_status=0 "
        "ORDER BY account_id LIMIT 600")).all()
    case_ids = [int(r[0]) for r in conn.execute(text(
        "SELECT case_id FROM case_info WHERE delete_mark=0"))]
    suspect_of_case = {int(cid): int(sid) for cid, sid in conn.execute(text(
        "SELECT case_id, MIN(suspect_id) FROM case_suspect "
        "WHERE delete_mark=0 GROUP BY case_id"))}
    max_aid = int(conn.execute(text(
        "SELECT COALESCE(MAX(account_id),0) FROM case_account")).scalar() or 0)

    rows: list[dict] = []
    for _aid, cid, no, name, bank, regph, risk, atype in RNG.sample(
            hubs, min(25, len(hubs))):
        others = [c for c in RNG.sample(case_ids, min(8, len(case_ids))) if int(c) != int(cid)][:2]
        for oc in others:
            max_aid += 1
            rows.append({
                "account_id": max_aid, "case_id": oc,
                "suspect_id": suspect_of_case.get(oc) or 1,
                "account_type": int(atype or 1), "account_no": no, "account_name": name,
                "bank_name": bank, "register_phone": regph,
                "freeze_status": 0, "freeze_time": None,
                "total_in_flow": _d(RNG.uniform(0, 3000000)),
                "total_out_flow": _d(RNG.uniform(0, 3000000)),
                "risk_level": risk,
                "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
            })
    if rows:
        _insert(conn, "case_account", rows)
    conn.execute(text("INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
                 {"k": KEY, "v": f"新增跨案复用账户 {len(rows)} 行", "t": datetime.now()})
    return {"shared_accounts": len(rows)}


def _ensure_phone_indexes(conn) -> list[str]:
    """通话表按号码查必须有索引（图索引的手机号检索就是 `caller_phone/callee_phone = ?`）。"""
    from sqlalchemy import text

    added: list[str] = []
    for idx, col in (("idx_call_caller_phone", "caller_phone"),
                     ("idx_call_callee_phone", "callee_phone")):
        exists = conn.execute(text(
            "SELECT COUNT(*) FROM information_schema.statistics "
            "WHERE table_schema=DATABASE() AND table_name='case_call_record' "
            "AND index_name=:i"), {"i": idx}).scalar()
        if not exists:
            conn.execute(text(f"CREATE INDEX `{idx}` ON `case_call_record` (`{col}`)"))
            added.append(idx)
    return added


def _insert(conn, table: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    cols = list(rows[0])
    stmt = text_stub(table, cols)
    for i in range(0, len(rows), 2000):
        conn.execute(stmt, rows[i:i + 2000])
    return len(rows)


def text_stub(table: str, cols: list[str]):
    from sqlalchemy import text
    col_sql = ", ".join(f"`{c}`" for c in cols)
    val_sql = ", ".join(f":{c}" for c in cols)
    return text(f"INSERT INTO `{table}` ({col_sql}) VALUES ({val_sql})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(TENANT, DATASOURCE_ID)
    if not ds:
        print(f"❌ 数据源不存在: {DATASOURCE_ID}")
        return 1
    engine = create_engine(compose_db_url(ds))

    with engine.begin() as conn:
        for table, ddl in DDL.items():
            if args.dry_run:
                print(f"[dry] 建表 {table}")
            else:
                conn.execute(text(ddl))

        def count(table: str) -> int:
            return int(conn.execute(text(f"SELECT COUNT(*) FROM `{table}`")).scalar() or 0)

        if args.dry_run:
            for t, n in (("case_info", N_CASE), ("case_victim", N_VICTIM),
                         ("case_suspect", N_SUSPECT), ("case_account", N_ACCOUNT),
                         ("case_fund_flow", N_FLOW)):
                print(f"[dry] {t}: {count(t)} → {n}")
            print("[dry] 案件类型归一（case_type 按案名重钉）")
            print("[dry] 追加 嫌疑人↔受害人/嫌疑人的通话、跨案复用账户 + 通话号码索引")
            return 0

        # ---- 维度表 ----
        if count("case_region") == 0:
            _insert(conn, "case_region", _regions())
        if count("sys_user") == 0:
            _insert(conn, "sys_user", _police_users())
        # 案件类型字典（case_info.case_type 原本是裸整数 1~7，没有可读名 ⇒ 特征分析读不出类别）
        if count("case_type_dict") == 0:
            _insert(conn, "case_type_dict", _case_type_rows())

        # ---- 既有表续号 ----
        def max_id(table: str, pk: str) -> int:
            return int(conn.execute(text(f"SELECT COALESCE(MAX(`{pk}`),0) FROM `{table}`")).scalar() or 0)

        case_max = max_id("case_info", "case_id")
        case_ids = [r[0] for r in conn.execute(text("SELECT case_id FROM case_info")).all()]
        if case_max < N_CASE:
            new = _new_cases(case_max + 1, N_CASE)
            _insert(conn, "case_info", new)
            case_ids += [r["case_id"] for r in new]

        vmax = max_id("case_victim", "victim_id")
        if vmax < N_VICTIM:
            _insert(conn, "case_victim", _new_victims(vmax + 1, N_VICTIM, case_ids))

        smax = max_id("case_suspect", "suspect_id")
        if smax < N_SUSPECT:
            _insert(conn, "case_suspect", _new_suspects(smax + 1, N_SUSPECT, case_ids))

        # ---- 关联映射（读回来，保证新流水引用真实存在的行）----
        suspect_by_case: dict[int, list[int]] = {}
        for sid, cid in conn.execute(text("SELECT suspect_id, case_id FROM case_suspect")):
            suspect_by_case.setdefault(int(cid), []).append(int(sid))
        all_suspects = [sid for lst in suspect_by_case.values() for sid in lst]

        amax = max_id("case_account", "account_id")
        if amax < N_ACCOUNT:
            _insert(conn, "case_account",
                    _new_accounts(amax + 1, N_ACCOUNT, case_ids,
                                  suspect_by_case, all_suspects))

        victim_by_case: dict[int, list[int]] = {}
        for vid, cid in conn.execute(text("SELECT victim_id, case_id FROM case_victim")):
            victim_by_case.setdefault(int(cid), []).append(int(vid))
        account_by_case: dict[int, list[dict]] = {}
        for aid, cid, no, bank, fs, tin in conn.execute(text(
                "SELECT account_id, case_id, account_no, bank_name, freeze_status, total_in_flow "
                "FROM case_account")):
            account_by_case.setdefault(int(cid), []).append({
                "account_id": int(aid), "case_id": int(cid), "account_no": no,
                "bank_name": bank, "freeze_status": int(fs or 0),
                "total_in_flow": tin, "freeze_time": None})

        # 账户回填 suspect_id（同一案件里随机挂一个嫌疑人）
        conn.execute(text(
            "UPDATE case_account a JOIN (SELECT case_id, MIN(suspect_id) sid FROM case_suspect "
            "GROUP BY case_id) s ON s.case_id=a.case_id SET a.suspect_id=s.sid "
            "WHERE a.suspect_id IS NULL"))

        # 新增案件的 victim_count / suspect_count 对齐真实行数（原有 100 行不动）
        conn.execute(text(
            "UPDATE case_info c SET "
            "victim_count=(SELECT COUNT(*) FROM case_victim v WHERE v.case_id=c.case_id), "
            "suspect_count=(SELECT COUNT(*) FROM case_suspect s WHERE s.case_id=c.case_id) "
            "WHERE c.case_id > 100"))

        # 办案人姓名与 sys_user 对齐（否则文本查询与 JOIN 结果会打架）
        conn.execute(text(
            "UPDATE case_info c JOIN sys_user u ON u.user_id=c.handler_police_id "
            "SET c.handler_police=u.real_name WHERE c.case_id > 100"))

        # 案件类型与案名对齐（老数据里两者各自随机 ⇒ 按类型聚合和按案名看不是一回事）
        print("案件类型归一:", _normalize_case_types(conn))

        # ---- 资金流水 ----
        fmax = max_id("case_fund_flow", "flow_id")
        if fmax < N_FLOW:
            flows = []
            for _ in range(fmax + 1, N_FLOW + 1):
                cid = RNG.choice(case_ids)
                vids = victim_by_case.get(cid) or []
                sids = suspect_by_case.get(cid) or []
                pay = _card_no()
                recv = _card_no()
                flows.append({
                    "case_id": cid,
                    "victim_id": RNG.choice(vids) if vids else None,
                    "suspect_id": RNG.choice(sids) if sids else None,
                    "transfer_time": _dt(), "transfer_money": _d(RNG.uniform(50, 200000)),
                    "pay_account": pay, "receive_account": recv,
                    "pay_bank": RNG.choice(BANKS + PAY),
                    "receive_bank": RNG.choice(BANKS + PAY),
                    "transfer_type": RNG.choice([1, 1, 1, 2, 3, 4, 5]),
                    "flow_no": "%018d" % RNG.randint(0, 10 ** 18 - 1),
                    "fund_tag": RNG.choice([1, 1, 1, 2, 3, 4]),
                    "create_at": _dt(), "update_at": _dt(), "delete_mark": 0,
                })
            _insert(conn, "case_fund_flow", flows)

        # ---- 新表 ----
        children = _rows_case_children(case_ids, suspect_by_case, account_by_case,
                                       victim_by_case)
        for table, rows in children.items():
            if count(table) == 0:
                _insert(conn, table, rows)

        # ---- 增量补链路（只在原有数据上追加，幂等）----
        # 图检索/研判要的是「一个手机号 → 受害人/同伙/账户/案件」这样的多跳链路，
        # 而原数据里通话号码与人物号码零交集、账户号全局不复用 ⇒ 先把这两类边补出来。
        print("补通话链路:", _augment_links(conn))
        print("补跨案复用账户:", _augment_shared_accounts(conn))

    # 索引单独一个事务：MySQL 里 CREATE INDEX 会**隐式提交**，混在主事务里会让回滚失去意义
    with engine.begin() as conn:
        print("补号码索引:", _ensure_phone_indexes(conn) or "已存在")

    # ---- 汇总 ----
    with engine.connect() as conn:
        print("表".ljust(24), "行数")
        for t in ("case_info", "case_type_dict", "case_victim", "case_suspect",
                  "case_account", "case_fund_flow", "case_region", "sys_user",
                  "case_evidence", "case_call_record", "case_bank_card",
                  "case_freeze_record", "case_report", "case_suspect_relation",
                  "case_device", "case_transfer_chain", "seed_meta"):
            print(t.ljust(24), conn.execute(text(f"SELECT COUNT(*) FROM `{t}`")).scalar())
    print("\n✅ 完成。界面里请刷新一次 Schema 缓存后再试 NL2SQL。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
