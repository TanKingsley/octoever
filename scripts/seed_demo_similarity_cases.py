#!/usr/bin/env python3
"""给演示库追加一批「串并案」样式的案件（特征相似 + 身份隔离）。

为什么单独一批：现有 `seed_demo_case_db.py` 的 1000 起案件是随机生成的，
`case_report.report_content` 全是同一句话 ⇒ 任何文本相似度都会「看起来能用」。
要验证「行为相似能不能把同一套路的不同案件并起来」，必须先有一批**文本真的不同、
但身份完全不共享**的案件。

设计口径（详见 docs/investigation-engine-backend-design.md §S1.1）：

- 6 组行为正样本 × 4 起：同类型、同辖区、同时间段、金额相近，**作案手法/话术相同**；
- 2 组弱桥接 × 3 起：同样行为相似，但其中 1 起复用**存量嫌疑人（id=1/2）的手机号**
  ⇒ 这批案件不是孤岛，但桥只搭在身份层，不由文本决定；
- 6 组同类型负样本 × 4 起 + 2 组桥接类型负样本 × 2 起：与正样本**同类型/同辖区/
  同时间段/同金额区间**，只有手法不同 ⇒ 单看类型、时间、地区、金额都分不开，
  必须看文本。

身份隔离：
- 新受害人手机号 `199` 前缀、嫌疑人手机号 `198` 前缀、身份证 `3302` 前缀；
  存量种子只发 `130~189` 段、身份证 `3301` 段 ⇒ **按构造不可能撞号**。
- 桥接组唯一允许的共享是上述存量嫌疑人的手机号，真值表里单独标出。

幂等：`seed_meta.k = "similarity_v1"`；只追加 `950100+` 的行，不删不改存量。
真值表写 `scripts/demo_similarity_truth.json`，`--truth-only` 不连库也能生成。

用法（仓库根目录）：

    .venv/bin/python scripts/seed_demo_similarity_cases.py --truth-only  # 只写真值表
    .venv/bin/python scripts/seed_demo_similarity_cases.py --dry-run     # 只打印计划
    .venv/bin/python scripts/seed_demo_similarity_cases.py               # 真写
    .venv/bin/python scripts/seed_demo_similarity_cases.py --restore-narratives
                                                                 # 恢复存量 S1 叙述
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from seed_demo_case_db import (  # noqa: E402
    CASE_TYPE_NAMES,
    DATASOURCE_ID,
    DDL,
    GIVEN,
    SURNAMES,
    TENANT,
    UNITS,
)

TRUTH_PATH = Path(__file__).resolve().parent / "demo_similarity_truth.json"
KEY = "similarity_v1"
CASE_BASE = 950100
VICTIM_BASE = 952000
SUSPECT_BASE = 951000

# 每个类型一个固定辖区 + 一个固定起始日：正/负样本完全共用，避免「靠地区/时间蒙对」。
TYPE_DISTRICT = {
    1: "西湖区", 2: "上城区", 3: "滨江区", 4: "拱墅区",
    5: "余杭区", 6: "萧山区", 7: "临平区", 10: "钱塘区",
}
TYPE_WINDOW = {t: datetime(2026, 3, 2) + timedelta(days=(i * 11))
               for i, t in enumerate((1, 2, 3, 4, 5, 6, 7, 10))}
TYPE_AMOUNTS = {
    1: [28000, 36000, 45000, 52000, 61000, 70000, 82000, 90000],
    2: [19000, 26000, 33000, 41000, 50000, 58000, 67000, 76000],
    3: [42000, 55000, 68000, 76000, 88000, 97000, 108000, 120000],
    4: [31000, 39000, 47000, 56000, 64000, 72000, 81000, 93000],
    5: [15000, 22000, 29000, 36000, 43000, 51000, 59000, 68000],
    6: [36000, 48000, 60000, 73000, 85000, 98000, 112000, 125000],
    7: [6800, 8800, 10800, 12800],
    10: [5200, 7600, 9800, 11800],
}

# 正样本：同一套「核心话术」只换开头和 APP 名/金额。
# 🔴 核心话术必须逐字共享：S1 要的是一条能跑通的干净基线，不是同义改写大赛。
POSITIVE_PROFILES = [
    {
        "profile": "pt_task_app", "case_type": 1,
        "summary": "以兼职刷单返利为名，诱导下载任务APP并垫付资金。",
        "core_terms": ["刷单", "任务APP", "垫付", "连单", "佣金", "提现失败"],
        "apps": ["快任务", "乐兼职", "易派单", "赚点"],
        "street": "文一西路",
        "openings": [
            "受害人在QQ群看到兼职刷单广告，",
            "受害人经微信好友介绍做刷单兼职，",
            "受害人在短视频评论区看到刷单广告，",
            "受害人被拉入刷单返利群，",
        ],
        "core": "按对方指引下载“{app}”任务APP，垫付{amount}元完成连单任务，前几单佣金正常，"
                "大额连单后平台显示提现失败，对方称任务未完成需继续充值。",
    },
    {
        "profile": "pt_refund_share", "case_type": 2,
        "summary": "冒充电商客服，以理赔退款为由诱导屏幕共享并转账。",
        "core_terms": ["客服", "理赔", "屏幕共享", "会议软件", "转账", "验证账户"],
        "apps": ["云会议", "讯聊", "开会宝", "连信"],
        "street": "延安路",
        "openings": ["受害人", "受害人上午", "受害人在家中", "受害人接到电话后"],
        "core": "接到自称电商客服的电话，称购买的商品质量有问题可双倍理赔，"
                "按对方要求下载“{app}”会议软件并开启屏幕共享，"
                "随后以验证账户为由让其转账{amount}元。",
    },
    {
        "profile": "pt_stock_group", "case_type": 3,
        "summary": "以荐股群和虚假交易平台为名，诱导充值投资。",
        "core_terms": ["荐股", "导师", "交易平台", "充值", "盈利截图", "无法提现"],
        "apps": ["华泰智投", "中证优选", "东方财富通", "国泰策略"],
        "street": "江南大道",
        "openings": ["受害人", "受害人通过微信", "受害人在直播间听课后", "受害人被陌生好友"],
        "core": "被拉入股票荐股微信群，群内“导师”每日讲解并晒盈利截图，"
                "按指引下载“{app}”交易平台充值{amount}元，"
                "账户显示盈利但无法提现。",
    },
    {
        "profile": "pt_police_safe", "case_type": 4,
        "summary": "冒充公安民警，以涉案审查为由要求转入安全账户。",
        "core_terms": ["公安", "涉案", "安全账户", "视频笔录", "通缉令", "保密"],
        "apps": ["公安视频", "安全防护", "会议协查", "司法见证"],
        "street": "莫干山路",
        "openings": ["受害人", "受害人上午", "受害人在单位", "受害人接到电话后"],
        "core": "接到自称公安机关的电话，称其银行卡涉嫌洗钱、已涉案，"
                "添加微信后收到伪造通缉令，并下载“{app}”做视频笔录，"
                "随后以资金清查为由让其将{amount}元转入“安全账户”，并要求保密。",
    },
    {
        "profile": "pt_loan_freeze", "case_type": 5,
        "summary": "以低息无抵押贷款为名，骗取解冻费和保证金。",
        "core_terms": ["低息贷款", "无抵押", "解冻费", "保证金", "贷款APP", "提现失败"],
        "apps": ["闪贷", "易借", "速融", "安心贷"],
        "street": "文三路",
        "openings": ["受害人", "受害人急需资金周转，", "受害人在网上搜索贷款信息，",
                     "受害人经短信广告联系对方，"],
        "core": "收到低息贷款、无抵押的短信，点击链接下载“{app}”贷款APP，"
                "申请额度后对方以银行卡号填写错误、账户被冻结为由，"
                "要求缴纳{amount}元解冻费、保证金，缴费后仍显示提现失败。",
    },
    {
        "profile": "pt_romance_invest", "case_type": 6,
        "summary": "通过婚恋交友建立信任，诱导在虚假平台投资。",
        "core_terms": ["婚恋APP", "恋爱", "投资平台", "充值", "结婚", "无法提现"],
        "apps": ["心动缘", "遇见", "良缘", "一生"],
        "street": "市心北路",
        "openings": ["受害人", "受害人离异后", "受害人经朋友介绍", "受害人通过交友软件"],
        "core": "在婚恋APP认识自称成功人士的网友，确立恋爱关系后对方以结婚、共同规划未来为由，"
                "推荐“{app}”投资平台，受害人充值{amount}元，平台显示盈利但无法提现。",
    },
]

# 同类型负样本：类型一致、辖区/时间/金额一致，只有手法不同。
NEGATIVE_PROFILES = [
    {
        "profile": "neg_like_reward", "case_type": 1,
        "summary": "以短视频点赞返利为名，诱导充值会员。",
        "core_terms": ["点赞", "关注", "会员费", "短视频", "拉黑"],
        "apps": ["抖赞", "快关注", "点赞宝", "微视任务"],
        "street": "古墩路",
        "openings": ["受害人", "受害人刷视频时", "受害人经网友推荐", "受害人在兼职群里"],
        "core": "在短视频平台看到点赞返利广告，按对方指引给指定账号点赞、关注，"
                "被要求先缴纳{amount}元会员费，缴费后对方将其拉黑，未收到任何返利。",
    },
    {
        "profile": "neg_parcel_link", "case_type": 2,
        "summary": "以快递理赔为名发送短信链接，诱骗填写银行卡信息。",
        "core_terms": ["快递", "短信链接", "银行卡", "验证码", "盗刷"],
        "apps": ["快递理赔中心", "包裹查询", "物流赔付", "极速退款"],
        "street": "庆春路",
        "openings": ["受害人", "受害人上午", "受害人在上班时", "受害人看到手机短信后"],
        "core": "收到自称快递公司的短信，称包裹损坏可理赔，"
                "点击短信链接填写银行卡号、身份证和验证码，"
                "随后卡内{amount}元被分笔盗刷。",
    },
    {
        "profile": "neg_private_equity", "case_type": 3,
        "summary": "以线下投资讲座和原始股为名，诱骗签订认购协议。",
        "core_terms": ["线下投资讲座", "原始股", "认购协议", "现金", "失联"],
        "apps": ["上市宣讲", "股权认购", "投资说明会", "财富论坛"],
        "street": "滨盛路",
        "openings": ["受害人", "受害人经熟人介绍", "受害人退休后", "受害人跟随朋友"],
        "core": "在酒店参加线下投资讲座，讲师宣称公司即将上市，"
                "现场以{amount}元认购原始股并签订纸质认购协议，"
                "之后公司失联，现金无法追回。",
    },
    {
        "profile": "neg_gift_card", "case_type": 4,
        "summary": "冒充警察，以缴纳保释金为名诱导购买礼品卡。",
        "core_terms": ["民警", "保释金", "礼品卡", "卡密", "短信"],
        "apps": ["公安短信", "案件查询", "保释缴费", "保证金平台"],
        "street": "湖墅南路",
        "openings": ["受害人", "受害人上午", "受害人在家中", "受害人接到短信后"],
        "core": "接到自称派出所民警的短信，称家属被拘留需缴纳{amount}元保释金，"
                "对方不让转账，要求其到便利店购买超市礼品卡并提供卡密。",
    },
    {
        "profile": "neg_credit_card", "case_type": 5,
        "summary": "以代办大额信用卡为名，骗取包装费和验资款。",
        "core_terms": ["业务员", "包装费", "验资", "信用卡", "失联"],
        "apps": ["信用卡代办", "极速办卡", "额度提升", "银行渠道"],
        "street": "五常大道",
        "openings": ["受害人经朋友介绍", "受害人急需用钱，", "受害人在网上看到广告后",
                     "受害人在饭局上"],
        "core": "认识自称银行的业务员，对方称可代办大额信用卡，"
                "以包装费、验资费名义收取{amount}元，之后未提交任何申请并失联。",
    },
    {
        "profile": "neg_same_sex_gamble", "case_type": 6,
        "summary": "通过同性交友建立关系，诱导在赌博平台下注。",
        "core_terms": ["同性网友", "赌博平台", "下注", "流水", "拒绝提现"],
        "apps": ["彩虹交友", "同城缘", "博彩大厅", "幸运注"],
        "street": "金城路",
        "openings": ["受害人在同性交友软件上", "受害人通过交友群", "受害人在社交软件上",
                     "受害人被网友"],
        "core": "认识一名同性网友，对方推荐“{app}”网络赌博平台并称掌握漏洞可稳赚，"
                "受害人下注{amount}元，赢钱后平台以流水不足拒绝提现。",
    },
]

# 弱桥接组：行为相似 + 其中一起复用存量嫌疑人手机号。用未占用的 7/10 类型。
BRIDGE_PROFILES = [
    {
        "profile": "pt_game_account", "case_type": 7,
        "summary": "以低价出售游戏账号为名，收款后不发货。",
        "core_terms": ["游戏账号", "低价出售", "私下转账", "不发货", "拉黑"],
        "apps": ["游戏交易群", "账号出售", "代练平台", "装备交易"],
        "street": "南苑街",
        "base_suspect_id": 1,
        "openings": ["受害人", "受害人想购买游戏账号，", "受害人在游戏论坛联系卖家，",
                     "受害人经队友推荐，"],
        "core": "在游戏交易群看到低价出售高等级游戏账号的广告，"
                "按对方指引私下转账{amount}元，对方收款后不发货并将其拉黑。",
    },
    {
        "profile": "pt_second_hand", "case_type": 10,
        "summary": "以二手手机低价转让为名，诱导脱离平台私下付款。",
        "core_terms": ["低价手机", "二手平台", "私下转账", "不发货", "拉黑"],
        "apps": ["二手闲置", "转转", "闲鱼", "同城二手"],
        "street": "下沙路",
        "base_suspect_id": 2,
        "openings": ["受害人", "受害人想换手机，", "受害人经同城群推荐，", "受害人刷手机时，"],
        "core": "在二手平台看中一部低价手机，卖家称平台抽成高，诱导其添加微信私下转账{amount}元，"
                "付款后卖家不发货并将其拉黑。",
    },
]

BRIDGE_NEGATIVES = [
    {
        "profile": "neg_game_topup", "case_type": 7,
        "summary": "以游戏充值折扣为名，收款后未到账。",
        "core_terms": ["代充", "点券", "余额未变", "失联", "低价"],
        "apps": ["游戏代充", "充值折扣", "点券商城", "低价点券"],
        "street": "东湖南路",
        "openings": ["受害人", "受害人玩游戏时", "受害人经队友介绍", "受害人在游戏群里"],
        "core": "在游戏论坛看到低价代充广告，向对方支付{amount}元购买游戏点券，"
                "对方称已到账但游戏内余额未变，随后失联。",
    },
    {
        "profile": "neg_luxury_deposit", "case_type": 10,
        "summary": "在二手交易中冒充平台客服，骗取卖家保证金。",
        "core_terms": ["二手平台", "订单被冻结", "保证金", "解冻", "平台客服"],
        "apps": ["二手客服", "订单解冻", "平台保障", "交易安全"],
        "street": "学源街",
        "openings": ["受害人", "受害人上午", "受害人在家整理闲置时", "受害人挂出商品后"],
        "core": "在二手平台出售手机，买家称订单被冻结，"
                "冒充平台客服要求卖家缴纳{amount}元保证金解冻，转账后对方失联。",
    },
]

RNG = random.Random(20261201)
ALIASES = ["阿强", "老K", "小飞", "财神", "阿龙", "阿杰", "小马", "阿辉"]
NATIVE_PLACES = ["福建省安溪县", "广东省茂名市", "河南省周口市", "湖南省娄底市",
                 "广西宾阳县", "江西省余干县"]


def _name() -> str:
    return RNG.choice(SURNAMES) + "".join(RNG.choice(GIVEN) for _ in range(RNG.choice((1, 2))))


def _unit(district: str) -> str:
    return next(u for u in UNITS if u.startswith(district))


def _amount(case_type: int, slot: int) -> int:
    pool = TYPE_AMOUNTS[case_type]
    return pool[slot % len(pool)]


def _narrative(profile: dict, idx: int, amount: int) -> str:
    opening = profile["openings"][idx % len(profile["openings"])]
    app = profile["apps"][idx % len(profile["apps"])]
    body = opening + profile["core"].format(app=app, amount=amount)
    # 🔴 必须 ≥100 字：主种子 `_backfill_narratives` 会把 <100 字的正文整段重写
    #   （通用 `case_narrative` 模板会把正样本与硬负例抹平）。
    # ⛔ 尾部**不能**写回 summary / core_terms —— 那是组级标签，会把演示真值直接
    #   灌进文本（实测会把 baseline 抬到 P/R 1.0，失去对照意义）。只补一句与案件
    #   无关的通用侦办说明，场景差异仍由上面的 body 承载。
    tail = "接报后民警已调取相关转账记录与聊天记录，案件正在进一步侦办中。"
    if len(body) + len(tail) < 100:
        tail += "相关涉案账号与资金流向已纳入核查。"
    return body + tail


def _case(cid: int, idx: int, profile: dict, kind: str, group_id: str,
          slot: int, bridge_base_suspect_id: int | None = None) -> dict:
    ctype = profile["case_type"]
    amount = _amount(ctype, slot)
    happen = TYPE_WINDOW[ctype] + timedelta(days=slot * 2, hours=10)
    return {
        "case_id": cid, "idx": idx, "kind": kind, "group_id": group_id,
        "profile": profile["profile"], "case_type": ctype,
        "summary": profile["summary"], "core_terms": profile["core_terms"],
        "district": TYPE_DISTRICT[ctype], "street": profile["street"],
        "happen": happen, "amount": amount,
        "narrative": _narrative(profile, idx, amount),
        "bridge_base_suspect_id": bridge_base_suspect_id,
    }


def build_plan() -> dict:
    """纯函数：只按固定规则排 id / 时间 / 金额，不连库。"""
    cases: list[dict] = []
    groups: list[dict] = []
    negatives: list[dict] = []
    cid = CASE_BASE
    idx = 0

    for p in POSITIVE_PROFILES:
        gid = "pos_" + p["profile"]
        ids = []
        for i in range(4):
            cases.append(_case(cid, idx, p, "positive", gid, i))
            ids.append(cid)
            cid += 1
            idx += 1
        groups.append({"id": gid, "kind": "behavior", "profile": p["profile"],
                       "case_type": p["case_type"], "summary": p["summary"],
                       "core_terms": p["core_terms"], "case_ids": ids})

    for p in BRIDGE_PROFILES:
        gid = "bridge_" + p["profile"]
        ids = []
        first_sid = SUSPECT_BASE + idx
        for i in range(3):
            # 🔴 只让每组第一起复用存量手机号：三起都复用 ⇒ 整组变成强身份簇，
            # 「弱桥接」这个口径就没了。
            cases.append(_case(cid, idx, p, "bridge", gid, i,
                               bridge_base_suspect_id=(p["base_suspect_id"] if i == 0 else None)))
            ids.append(cid)
            cid += 1
            idx += 1
        groups.append({"id": gid, "kind": "bridge", "profile": p["profile"],
                       "case_type": p["case_type"], "summary": p["summary"],
                       "core_terms": p["core_terms"], "case_ids": ids,
                       "base_suspect_id": p["base_suspect_id"],
                       "new_suspect_id": first_sid})

    for p in NEGATIVE_PROFILES:
        gid = p["profile"]
        ids = []
        for i in range(4):
            cases.append(_case(cid, idx, p, "negative", gid, i))
            ids.append(cid)
            cid += 1
            idx += 1
        negatives.append({"id": gid, "kind": "negative", "profile": p["profile"],
                          "case_type": p["case_type"], "summary": p["summary"],
                          "core_terms": p["core_terms"], "case_ids": ids,
                          "against": "pos_" + next(
                              x["profile"] for x in POSITIVE_PROFILES
                              if x["case_type"] == p["case_type"])})

    for p in BRIDGE_NEGATIVES:
        gid = p["profile"]
        ids = []
        for i in range(2):
            cases.append(_case(cid, idx, p, "negative", gid, i))
            ids.append(cid)
            cid += 1
            idx += 1
        negatives.append({"id": gid, "kind": "negative", "profile": p["profile"],
                          "case_type": p["case_type"], "summary": p["summary"],
                          "core_terms": p["core_terms"], "case_ids": ids,
                          "against": "bridge_" + next(
                              x["profile"] for x in BRIDGE_PROFILES
                              if x["case_type"] == p["case_type"])})

    return {"cases": cases, "groups": groups, "negatives": negatives,
            "case_ids": [c["case_id"] for c in cases]}


def build_rows(plan: dict, bridge_phones: dict[int, str] | None = None) -> dict[str, list[dict]]:
    """把计划摊成四张表的行；桥接手机号由调用方从存量库读出来。"""
    bridge_phones = bridge_phones or {}
    infos, victims, suspects, reports = [], [], [], []
    for c in plan["cases"]:
        cid, idx = c["case_id"], c["idx"]
        vid, sid = VICTIM_BASE + idx, SUSPECT_BASE + idx
        district, amount = c["district"], Decimal(c["amount"])
        file_time = c["happen"] + timedelta(hours=2)
        unit = _unit(district)
        addr = f"浙江省杭州市{district}{c['street']}{idx + 1}号"
        tname = CASE_TYPE_NAMES[c["case_type"]][0]
        infos.append({
            "case_id": cid, "case_code": f"FA2026{cid:06d}",
            "case_name": tname + "案", "case_type": c["case_type"],
            "case_level": 2, "crime_address": addr,
            "happen_time": c["happen"], "file_time": file_time, "close_time": None,
            "case_status": 1, "police_unit": unit,
            "handler_police": "待分配", "handler_police_id": idx % 300 + 1,
            "total_loss_money": amount, "suspect_count": 1, "victim_count": 1,
            "case_summary": c["summary"], "create_at": file_time,
            "update_at": file_time, "delete_mark": 0,
        })
        victims.append({
            "victim_id": vid, "case_id": cid, "name": _name(),
            "id_card": f"3302{idx:02d}{1985 + idx % 10}{idx:04d}",
            "phone": f"199{idx + 1:08d}", "age": 24 + idx % 38,
            "gender": 1 if idx % 2 == 0 else 2, "address": addr,
            "loss_money": amount, "report_time": file_time,
            "report_way": idx % 4 + 1, "harm_level": 2,
            "victim_desc": c["narrative"], "create_at": file_time,
            "update_at": file_time, "delete_mark": 0,
        })
        base_sid = c["bridge_base_suspect_id"]
        phone = bridge_phones[base_sid] if base_sid else f"198{idx + 1:08d}"
        suspects.append({
            "suspect_id": sid, "case_id": cid, "name": _name(),
            "alias": ALIASES[idx % len(ALIASES)], "id_card": "",
            "phone": phone, "gender": 1,
            "birth": date(1985 + idx % 10, 1 + idx % 12, 1 + idx % 27),
            "native_place": NATIVE_PLACES[idx % len(NATIVE_PLACES)],
            "current_address": f"浙江省杭州市{district}出租房{idx + 1}号",
            "suspect_role": 1, "arrest_status": 0, "arrest_time": None,
            "involve_money": amount, "remark": c["summary"],
            "create_at": file_time, "update_at": file_time, "delete_mark": 0,
        })
        reports.append({
            "case_id": cid, "victim_id": vid, "report_time": file_time,
            "report_way": idx % 4 + 1, "report_content": c["narrative"],
            "police_unit": unit, "accept_status": 2,
            "create_at": file_time, "update_at": file_time, "delete_mark": 0,
        })
    return {"case_info": infos, "case_victim": victims,
            "case_suspect": suspects, "case_report": reports}


def build_truth(plan: dict) -> dict:
    groups = []
    positive_pairs = []
    for g in plan["groups"]:
        ids = g["case_ids"]
        positive_pairs.extend([list(p) for p in combinations(ids, 2)])
        item = dict(g)
        item["positives"] = [list(p) for p in combinations(ids, 2)]
        groups.append(item)

    hard_negative_pairs = []
    for n in plan["negatives"]:
        pos = next(g for g in plan["groups"] if g["id"] == n["against"])
        for a in n["case_ids"]:
            for b in pos["case_ids"]:
                hard_negative_pairs.append(sorted([a, b]))

    buckets = [{"kind": g["kind"], "id": g["id"], "case_ids": g["case_ids"],
                **({"base_suspect_id": g["base_suspect_id"]}
                   if g["kind"] == "bridge" else {})}
               for g in groups]
    buckets += [{"kind": n["kind"], "id": n["id"], "case_ids": n["case_ids"],
                 "against": n["against"]} for n in plan["negatives"]]

    return {
        "version": KEY,
        "description": "串并案特征相似评测真值：行为正样本身份隔离；负样本同类型/同辖区/"
                       "同时间段/同金额区间，只有手法不同。",
        "case_id_range": [min(plan["case_ids"]), max(plan["case_ids"])],
        "case_ids": plan["case_ids"],
        "controlled": ["case_type", "district", "happen_month", "amount_range"],
        "negative_policy": "case_ids 内所有未出现在 positive_pairs 的成对组合都是负样本；"
                           "hard_negative_pairs 是与某正样本组同类型的那部分。",
        "identity_isolation": {
            "victim_phone_prefix": "199",
            "suspect_phone_prefix": "198",
            "id_card_prefix": "3302",
            "note": "存量种子只发 130~189 手机号、3301 身份证；桥接组除外（真值里单独标出）。",
            "bridge_suspect_ids": [SUSPECT_BASE + c["idx"]
                                   for c in plan["cases"] if c["bridge_base_suspect_id"]],
        },
        "buckets": buckets,
        "groups": groups,
        "negative_groups": plan["negatives"],
        "positive_pairs": positive_pairs,
        "hard_negative_pairs": hard_negative_pairs,
    }


def _print_plan(plan: dict) -> None:
    print(f"案件 {len(plan['cases'])} 起：{plan['case_ids'][0]}..{plan['case_ids'][-1]}")
    for g in plan["groups"]:
        print(f"  {g['kind']:8s} {g['id']:24s} type={g['case_type']:<2d} "
              f"{len(g['case_ids'])} 起 {g['case_ids']}")
    for n in plan["negatives"]:
        print(f"  negative {n['id']:24s} type={n['case_type']:<2d} "
              f"{len(n['case_ids'])} 起 {n['case_ids']}  ← {n['against']}")


def _write_truth(plan: dict) -> None:
    truth = build_truth(plan)
    TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    print(f"真值表 → {TRUTH_PATH}")


def _restore_narratives() -> int:
    """把已存在的 58 起 S1 叙述从 `build_plan()` 写回 DB（幂等）。

    用途：主种子 `_backfill_narratives` 曾在这些行上重写过通用叙述，导致
    正样本/硬负例被抹平。新版 `_narrative` 已 ≥100 字，且 backfill 已加保护；
    这个函数负责把**存量**行恢复成场景叙述。
    """
    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    texts = {c["case_id"]: c["narrative"] for c in build_plan()["cases"]}
    short = {cid: len(body) for cid, body in texts.items() if len(body) < 100}
    if short:
        print(f"❌ 仍有叙述 <100 字，拒绝写库：{short}")
        return 1

    init_meta_db()
    ds = get_datasource_store().get(TENANT, DATASOURCE_ID)
    if not ds:
        print(f"❌ 数据源不存在: {DATASOURCE_ID}")
        return 1
    engine = create_engine(compose_db_url(ds))
    counts = {"case_report": 0, "case_victim": 0}
    try:
        with engine.begin() as conn:
            for cid, body in texts.items():
                row = conn.execute(text(
                    "UPDATE case_report SET report_content=:c "
                    "WHERE case_id=:cid AND delete_mark=0 AND report_content <> :c"),
                    {"c": body, "cid": int(cid)})
                counts["case_report"] += max(int(row.rowcount or 0), 0)
                row = conn.execute(text(
                    "UPDATE case_victim SET victim_desc=:c "
                    "WHERE case_id=:cid AND delete_mark=0 AND victim_desc <> :c"),
                    {"c": body, "cid": int(cid)})
                counts["case_victim"] += max(int(row.rowcount or 0), 0)
    finally:
        engine.dispose()
    print(f"✅ 已恢复 {len(texts)} 起 S1 叙述："
          f"case_report {counts['case_report']} 行 / "
          f"case_victim {counts['case_victim']} 行")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--truth-only", action="store_true")
    ap.add_argument("--restore-narratives", action="store_true",
                    help="把存量 58 起 S1 叙述从 build_plan 写回 DB（幂等）")
    args = ap.parse_args()

    if args.restore_narratives:
        return _restore_narratives()

    plan = build_plan()
    _print_plan(plan)
    if args.truth_only:
        _write_truth(plan)
        return 0
    if args.dry_run:
        truth = build_truth(plan)
        print(f"正样本对 {len(truth['positive_pairs'])} 对；"
              f"硬负样本对 {len(truth['hard_negative_pairs'])} 对")
        return 0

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
        for t in ("seed_meta", "case_report"):
            conn.execute(text(DDL[t]))
        for t in ("case_info", "case_victim", "case_suspect"):
            if not conn.execute(text(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema=DATABASE() AND table_name=:t"), {"t": t}).scalar():
                print(f"❌ 缺表 {t} —— 先跑 seed_demo_case_db.py")
                return 1
        if conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"), {"k": KEY}).scalar():
            print(f"⏭  {KEY} 已存在，跳过（幂等）")
            _write_truth(plan)
            return 0
        exists = conn.execute(text(
            "SELECT COUNT(*) FROM case_info WHERE case_id BETWEEN :a AND :b"),
            {"a": CASE_BASE, "b": CASE_BASE + len(plan["cases"]) - 1}).scalar()
        if exists:
            print("❌ 950100+ 已存在但没有 seed_meta 标记，先人工核对（不重复插入）")
            return 1

        # 桥接：只读存量嫌疑人 1/2 的手机号；不存在就明确失败，不静默降级。
        bridge_phones = {}
        bridge_cases = {}
        for sid in sorted({c["bridge_base_suspect_id"] for c in plan["cases"]
                           if c["bridge_base_suspect_id"]}):
            row = conn.execute(text(
                "SELECT case_id, phone FROM case_suspect WHERE suspect_id=:s"),
                {"s": sid}).first()
            if not row or not row.phone:
                print(f"❌ 存量嫌疑人 {sid} 不存在或手机号为空 —— 先跑 seed_demo_case_db.py")
                return 1
            # 存量嫌疑人的 phone 可能是「逗号分隔的多个号」；桥接只借第一个，
            # 避免新嫌疑人一次挂上整串号码，把弱桥接变成强身份簇。
            first_phone = str(row.phone).split(",")[0].strip()
            if not first_phone:
                print(f"❌ 存量嫌疑人 {sid} 的手机号为空串 —— 先核对 seed_demo_case_db.py")
                return 1
            bridge_phones[sid] = first_phone
            bridge_cases[sid] = row.case_id
        if len(set(bridge_phones.values())) != len(bridge_phones):
            print("❌ 用于桥接的两个存量嫌疑人手机号相同，换 id 再跑")
            return 1

        rows = build_rows(plan, bridge_phones)

        # 身份隔离硬判：新号码不得与任何存量的、拆分后的号码相交。
        new_phones = {r["phone"] for r in rows["case_victim"]}
        # 桥接号码是存量号码，不参与隔离断言；只查 198/199 段的新号。
        new_phones |= {r["phone"] for r in rows["case_suspect"]
                       if r["phone"].startswith(("198", "199"))}
        old = set()
        for table in ("case_victim", "case_suspect"):
            for (phones,) in conn.execute(text(f"SELECT phone FROM `{table}`")):
                for p in str(phones or "").split(","):
                    if p.strip():
                        old.add(p.strip())
        clash = new_phones & old
        if clash:
            print(f"❌ 新号码与存量撞号（应按构造不可能）：{sorted(clash)[:5]}")
            return 1

        for table in ("case_info", "case_victim", "case_suspect", "case_report"):
            batch = rows[table]
            cols = list(batch[0])
            stmt = text("INSERT INTO `%s` (%s) VALUES (%s)" % (
                table, ", ".join(f"`{c}`" for c in cols),
                ", ".join(f":{c}" for c in cols)))
            for i in range(0, len(batch), 1000):
                conn.execute(stmt, batch[i:i + 1000])

        conn.execute(text(
            "INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
            {"k": KEY, "v": f"追加 {len(plan['cases'])} 起特征相似演示案件",
             "t": datetime.now()})

    _write_truth(plan)
    print("桥接：", {sid: {"base_case_id": bridge_cases[sid], "phone": p}
                   for sid, p in bridge_phones.items()})
    print(f"✅ 完成：{len(plan['cases'])} 起案件 + 同量受害人/嫌疑人/报案记录")
    print("⚠️  这批只加 case_info/case_victim/case_suspect/case_report，不加账户/流水/通话。")
    print("   界面里请刷新一次 Schema 缓存后再试 NL2SQL。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
