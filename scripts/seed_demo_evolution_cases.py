#!/usr/bin/env python3
"""S1b：给演示库追加一批「手法演化」样式的案件（同一 actor 跨阶段换入口/APP）。

为什么单独一批：S1 的 6 组正样本是**同一阶段**的静态话术，只能验证「同一套话术
能不能并起来」；验证不了「同一伙人换了入口/工具/APP，表面文本变了，还能不能认出来」。
这批用 2 个 actor × 3 个阶段，阶段之间只换引流渠道/冒充身份/APP 名，
**保留 ≥4 个不变特征**（S1b 的核心判据）。

设计口径（docs/investigation-engine-backend-design.md §S1.2 / §4.4）：

- actor A（type 1 刷单返利）：短视频评论区 → 快递卡片 → 微信群红包；
  不变特征：小额返利 / 任务APP / 垫付 / 提现失败；
- actor B（type 2 冒充客服）：电商客服 → 快递客服 → 银行客服；
  不变特征：订单信息 / 屏幕共享 / 转账验证 / 理赔；
- 2 组同类型硬负样本：表面词（刷单/点赞/返利、快递/理赔/客服）相似，
  但缺 ≥2 个不变特征，且时间习惯/目标选择不同。

身份隔离：
- 新受害人手机号 `197` 前缀、嫌疑人 `196` 前缀、身份证 `3303` 前缀；
  S1 用 199/198/3302，存量 seed 用 130~189/3301 ⇒ 按构造不撞号。
- 本批**不做桥接**：不读存量手机号，全部新号。

幂等：`seed_meta.k = "evolution_v1"`；只追加 `960100+`，不删不改存量。
真值表写 `scripts/demo_evolution_truth.json`，`--truth-only` 不连库也能生成。

## v2：语义改写版（S1b-v2）

v1 的各阶段叙述**逐字**复用了不变特征词，传统 BGE 在 demo 上能直接把跨阶段边连上
（见 docs §9.2）⇒ 证明不了「演化识别是 LLM 的增量」。v2 用 10 起新案件
（`960200+`）表达**同一组不变特征**，但每个阶段换一种说法：

- actor A 的 4 个不变概念（早期小额回报 / 专用接单工具 / 先出本金 / 大额取不出）
  在三个阶段各有不同措辞，且**全批不出现任一手法词表词条**；
- actor B 同理（掌握下单明细 / 共享画面 / 转账证明 / 赔付借口）；
- 硬负样本改成「与目标阶段的表面入口相似、但缺 ≥2 个不变概念」，
  仍同类型/同辖区/同月，且组内共享手法词（保证它们自己仍会成簇）。

用法（仓库根目录）：

    .venv/bin/python scripts/seed_demo_evolution_cases.py --truth-only  # 只写真值表
    .venv/bin/python scripts/seed_demo_evolution_cases.py --dry-run     # 只打印计划
    .venv/bin/python scripts/seed_demo_evolution_cases.py               # 真写
    .venv/bin/python scripts/seed_demo_evolution_cases.py --variant v2 --dry-run
    .venv/bin/python scripts/seed_demo_evolution_cases.py --variant v2
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import combinations, pairwise
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from seed_demo_case_db import (
    CASE_TYPE_NAMES,
    DATASOURCE_ID,
    DDL,
    GIVEN,
    SURNAMES,
    TENANT,
    UNITS,
)

TRUTH_PATH = Path(__file__).resolve().parent / "demo_evolution_truth.json"
KEY = "evolution_v1"
CASE_BASE = 960100
VICTIM_BASE = 962000
SUSPECT_BASE = 961000
STAGE_GAP_DAYS = 35

DISTRICT = {1: "西湖区", 2: "上城区"}


def _local(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    """演示数据的警情时间 = 无时区本地时间（库里就是 naive），故意不加 tzinfo。"""
    return datetime(year, month, day, hour, minute)  # noqa: DTZ001

AMOUNTS = {
    1: [28000, 36000, 45000, 28000, 36000],
    2: [19000, 26000, 33000, 19000, 26000],
}

# 同一 actor 的三个阶段：summary 跟着入口变；narrative 只共享不变特征，不共享整段话术。
ACTORS = [
    {
        "id": "evo_a",
        "case_type": 1,
        "invariant_features": ["小额返利", "任务APP", "垫付", "提现失败"],
        "changed_features": ["引流渠道", "APP名称"],
        "start": _local(2026, 4, 5, 22, 0),
        "streets": ["文一西路", "古墩路", "文三路"],
        "stages": [
            {
                "stage": 1,
                "channel": "短视频评论区",
                "app": "快任务",
                "amount": 28000,
                "summary": "以短视频评论区刷单广告引流，诱导下载任务APP并垫付资金。",
                "narrative": "受害人在短视频评论区看到刷单广告，按对方指引下载“快任务”任务APP，"
                             "垫付{amount}元完成连单任务，前几单小额返利正常，"
                             "大额连单后平台显示提现失败，对方称任务未完成需继续充值。",
            },
            {
                "stage": 2,
                "channel": "快递包裹卡片",
                "app": "乐兼职",
                "amount": 36000,
                "summary": "以快递包裹卡片扫码领红包引流，诱导下载任务APP并垫付资金。",
                "narrative": "受害人收到陌生快递，卡片写着扫码领红包，添加对方后下载“乐兼职”任务APP，"
                             "先垫付{amount}元做连单，前几单小额返利正常，"
                             "之后平台以提现失败为由要求继续充值。",
            },
            {
                "stage": 3,
                "channel": "微信群红包",
                "app": "易派单",
                "amount": 45000,
                "summary": "以微信群红包和群友晒单引流，诱导下载任务APP并垫付资金。",
                "narrative": "受害人被拉入微信群，群主发红包并晒返利截图，按其指引安装“易派单”任务APP，"
                             "垫付{amount}元做连单，前几单小额返利正常，"
                             "大额后提现失败，对方称需继续充值。",
            },
        ],
    },
    {
        "id": "evo_b",
        "case_type": 2,
        "invariant_features": ["订单信息", "屏幕共享", "转账验证", "理赔"],
        "changed_features": ["冒充身份", "APP名称"],
        "start": _local(2026, 4, 12, 21, 0),
        "streets": ["延安路", "庆春路", "凤起路"],
        "stages": [
            {
                "stage": 1,
                "channel": "电商客服",
                "app": "云会议",
                "amount": 19000,
                "summary": "冒充电商客服，以商品质量问题理赔为由诱导屏幕共享并转账验证。",
                "narrative": "受害人接到自称电商客服的电话，对方准确报出受害人的订单信息，"
                             "称商品质量有问题可双倍理赔，按指引下载“云会议”会议软件并开启屏幕共享，"
                             "随后以验证账户为由让受害人转账验证{amount}元。",
            },
            {
                "stage": 2,
                "channel": "快递客服",
                "app": "讯聊",
                "amount": 26000,
                "summary": "冒充快递客服，以包裹丢失理赔为由诱导屏幕共享并转账验证。",
                "narrative": "对方自称快递客服，能准确报出受害人的订单信息，说包裹丢失可以理赔；"
                             "受害人按指引安装“讯聊”会议软件，打开屏幕共享，"
                             "之后对方以验证账户为由让其转账验证{amount}元。",
            },
            {
                "stage": 3,
                "channel": "银行客服",
                "app": "开会宝",
                "amount": 33000,
                "summary": "冒充银行客服，以账户异常注销理赔为由诱导屏幕共享并转账验证。",
                "narrative": "受害人接到自称银行客服的电话，对方准确报出受害人的订单信息，"
                             "称账户异常需注销并理赔；受害人下载“开会宝”会议软件并开启屏幕共享，"
                             "随后按对方要求转账验证{amount}元。",
            },
        ],
    },
]

NEGATIVES = [
    {
        "id": "neg_a",
        "case_type": 1,
        "against": "evo_a",
        "against_stage": 1,
        "start": _local(2026, 4, 6, 11, 0),
        "streets": ["文一西路", "古墩路"],
        "shared_surface": ["刷单", "返利", "点赞"],
        "missing_invariants": ["小额返利", "任务APP", "垫付", "提现失败"],
        "stages": [
            {
                "amount": 28000,
                "summary": "以短视频点赞返利为名，诱导先交会员费。",
                "narrative": "受害人在短视频平台看到点赞返利广告，按对方指引给指定账号点赞、关注，"
                             "被要求先缴纳{amount}元会员费，缴费后对方将其拉黑，未收到任何返利。",
            },
            {
                "amount": 36000,
                "summary": "以兼职群点赞关注返利为名，诱导先交会员费。",
                "narrative": "受害人在兼职群看到点赞关注返利广告，对方要求先交{amount}元会员费才能接单，"
                             "缴费后未收到返利并被拉黑。",
            },
        ],
    },
    {
        "id": "neg_b",
        "case_type": 2,
        "against": "evo_b",
        "against_stage": 2,
        "start": _local(2026, 5, 18, 14, 0),
        "streets": ["延安路", "庆春路"],
        "shared_surface": ["快递", "理赔", "客服"],
        "missing_invariants": ["订单信息", "屏幕共享", "转账验证"],
        "stages": [
            {
                "amount": 19000,
                "summary": "以快递理赔短信链接为名，诱骗填写银行卡和验证码。",
                "narrative": "受害人收到自称快递公司的短信，称包裹损坏可理赔，"
                             "点击短信链接填写银行卡号和验证码，随后卡内{amount}元被分笔盗刷。",
            },
            {
                "amount": 26000,
                "summary": "以快递丢失理赔短信为名，诱骗填写银行卡信息和验证码。",
                "narrative": "受害人接到自称快递客服的短信，称包裹丢失可理赔，"
                             "按链接填写银行卡信息、身份证和验证码，随后卡内{amount}元被转走。",
            },
        ],
    },
]

# ── v2：语义改写版 ────────────────────────────────────────────────────────────
# 同一组不变概念，每个阶段换说法；全批 actor 叙述不出现 similarity_features.METHOD_TERMS
# 里的任一手法词（测试会逐条断言），用于测「字面不重合时传统相似度能否认出演化」。
V2_ACTORS = [
    {
        "id": "evo2_a",
        "case_type": 1,
        "invariant_features": ["early_payout", "task_client", "advance_payment",
                               "withdrawal_blocked"],
        "changed_features": ["引流渠道", "APP名称"],
        "start": _local(2026, 4, 5, 22, 30),
        "streets": ["余杭塘路", "丰潭路", "文二西路"],
        "stages": [
            {
                "stage": 1,
                "channel": "短视频评论区",
                "app": "快任务",
                "amount": 32000,
                "summary": "以短视频评论区招人做单引流，诱导安装接单软件并先出本金。",
                "narrative": "受害人在短视频平台刷到招人做单的广告，装了一个叫“快任务”的接单软件，"
                             "自己先掏钱做了几笔小额单，头两笔本金和几十块好处费都顺利到账；"
                             "等做了一笔大额的，系统提示额度不足取不出来，"
                             "对方说要把剩下的单做完才能解冻。",
                "invariants": {
                    "early_payout": "头两笔本金和几十块好处费都顺利到账",
                    "task_client": "装了一个叫“快任务”的接单软件",
                    "advance_payment": "自己先掏钱做了几笔小额单",
                    "withdrawal_blocked": "系统提示额度不足取不出来",
                },
            },
            {
                "stage": 2,
                "channel": "快递包裹卡片",
                "app": "乐兼职",
                "amount": 41000,
                "summary": "以快递卡片扫码领福利引流，诱导安装派单程序并先出本金。",
                "narrative": "受害人收到一个没买过的快递，里面卡片写着扫码领福利，"
                             "加上对方后被引导安装“乐兼职”派单程序，"
                             "按指示先自垫一笔本金领任务，"
                             "最初几次的本金连同说好的酬劳都退了回来；"
                             "做大额后账户被冻结，对方说要补齐差额才给解冻。",
                "invariants": {
                    "early_payout": "最初几次的本金连同说好的酬劳都退了回来",
                    "task_client": "被引导安装“乐兼职”派单程序",
                    "advance_payment": "按指示先自垫一笔本金领任务",
                    "withdrawal_blocked": "账户被冻结，对方说要补齐差额才给解冻",
                },
            },
            {
                "stage": 3,
                "channel": "微信群红包",
                "app": "易派单",
                "amount": 50000,
                "summary": "以微信群红包和群友晒单引流，诱导安装任务客户端并先出本金。",
                "narrative": "受害人被拉进一个兼职群，管理员发了红包还晒别人到账的截图，"
                             "随后让她下载“易派单”做任务客户端，要自己先把货款转过去；"
                             "开头两三单回报很快，后面金额一大就显示通道维护无法结算，"
                             "管理员说继续转钱就能一起结。",
                "invariants": {
                    "early_payout": "开头两三单回报很快",
                    "task_client": "下载“易派单”做任务客户端",
                    "advance_payment": "要自己先把货款转过去",
                    "withdrawal_blocked": "显示通道维护无法结算",
                },
            },
        ],
    },
    {
        "id": "evo2_b",
        "case_type": 2,
        "invariant_features": ["order_details", "compensation_pretext",
                               "screen_share", "transfer_verify"],
        "changed_features": ["冒充身份", "APP名称"],
        "start": _local(2026, 4, 12, 21, 30),
        "streets": ["解放路", "中山中路", "平海路"],
        "stages": [
            {
                "stage": 1,
                "channel": "电商售后",
                "app": "云会议",
                "amount": 22000,
                "summary": "冒充店铺售后，先报出购买信息再以瑕疵赔款为由看屏转账。",
                "narrative": "受害人接到自称店铺售后的电话，"
                             "对方把她在店里买的东西、收货地址说得一清二楚，"
                             "说商品有瑕疵要双倍赔款；"
                             "随后让她装“云会议”远程协助程序并打开手机投屏，"
                             "再让她转一笔钱确认收款账户是本人的。",
                "invariants": {
                    "order_details": "把她在店里买的东西、收货地址说得一清二楚",
                    "compensation_pretext": "说商品有瑕疵要双倍赔款",
                    "screen_share": "打开手机投屏",
                    "transfer_verify": "转一笔钱确认收款账户是本人的",
                },
            },
            {
                "stage": 2,
                "channel": "快递公司",
                "app": "讯聊",
                "amount": 29000,
                "summary": "冒充快递公司人员，先报出下单信息再以丢件赔付为由看屏转账。",
                "narrative": "受害人接到自称快递公司人员的电话，"
                             "对方连她的下单明细、快递单号都能报出来，"
                             "讲包裹在路上丢了要赔；"
                             "接着让她安装“讯聊”远程看屏工具，把手机画面共享过去，"
                             "又以确认身份为由让她先转钱过去。",
                "invariants": {
                    "order_details": "连她的下单明细、快递单号都能报出来",
                    "compensation_pretext": "讲包裹在路上丢了要赔",
                    "screen_share": "把手机画面共享过去",
                    "transfer_verify": "以确认身份为由让她先转钱过去",
                },
            },
            {
                "stage": 3,
                "channel": "银行工作人员",
                "app": "开会宝",
                "amount": 38000,
                "summary": "冒充银行工作人员，先报出消费记录再以账户异常退款为由看屏转账。",
                "narrative": "受害人接到自称银行工作人员的电话，"
                             "对方准确说出她的消费记录和最近一笔付款时间，"
                             "称账户异常要先行退款；"
                             "然后让她装“开会宝”视频工具并让对方看着操作，"
                             "再引导她转钱证明卡在本人手里。",
                "invariants": {
                    "order_details": "准确说出她的消费记录和最近一笔付款时间",
                    "compensation_pretext": "称账户异常要先行退款",
                    "screen_share": "让对方看着操作",
                    "transfer_verify": "转钱证明卡在本人手里",
                },
            },
        ],
    },
]

V2_NEGATIVES = [
    {
        "id": "neg2_a",
        "case_type": 1,
        "against": "evo2_a",
        "against_stage": 1,
        "start": _local(2026, 4, 20, 11, 0),
        "streets": ["余杭塘路", "丰潭路"],
        "shared_surface": ["短视频", "做单", "保证金"],
        "missing_invariants": ["early_payout", "withdrawal_blocked"],
        "stages": [
            {
                "amount": 31000,
                "summary": "以短视频招线上做单为名，诱导先交保证金。",
                "narrative": "受害人在短视频平台看到招线上做单的广告，"
                             "对方让她先交{amount}元保证金才能接单，"
                             "交钱后就被拉黑，没有拿到任何回报。",
            },
            {
                "amount": 39000,
                "summary": "以群聊做单为名，诱导先转保证金。",
                "narrative": "受害人在群聊看到招线上做单的广告，"
                             "对方让她先交{amount}元保证金才能接单，"
                             "交钱后就被拉黑，没有拿到任何回报。",
            },
        ],
    },
    {
        "id": "neg2_b",
        "case_type": 2,
        "against": "evo2_b",
        "against_stage": 2,
        "start": _local(2026, 5, 25, 14, 0),
        "streets": ["解放路", "中山中路"],
        "shared_surface": ["快递", "短信", "银行卡"],
        "missing_invariants": ["order_details", "screen_share", "transfer_verify"],
        "stages": [
            {
                "amount": 21000,
                "summary": "以快递损坏赔付短信为名，诱骗填写身份证、银行卡和验证码。",
                "narrative": "受害人收到自称快递公司的短信，说包裹损坏可以赔，"
                             "点开链接填了身份证、银行卡号和验证码，"
                             "随后卡里{amount}元被转走。",
            },
            {
                "amount": 28000,
                "summary": "以快递丢失短信为名，诱骗填写身份证、银行卡和验证码。",
                "narrative": "受害人收到自称快递公司的短信，说包裹损坏可以赔，"
                             "点开链接填了身份证、银行卡号和验证码，"
                             "随后卡内{amount}元被转走。",
            },
        ],
    },
]

V1: dict[str, Any] = {
    "name": "v1",
    "key": KEY,
    "case_base": CASE_BASE,
    "victim_base": VICTIM_BASE,
    "suspect_base": SUSPECT_BASE,
    "phone_prefix_victim": "197",
    "phone_prefix_suspect": "196",
    "id_card_prefix": "3303",
    "truth_path": TRUTH_PATH,
    "stage_gap_days": STAGE_GAP_DAYS,
    "actors": ACTORS,
    "negatives": NEGATIVES,
    "description": "手法演化评测真值：同一 actor 跨阶段共享 ≥4 个不变特征，"
                   "只换引流渠道/冒充身份/APP 名；硬负样本同类型/同辖区/同月，"
                   "表面词相似但缺 ≥2 个不变特征。",
    "identity_note": "与 S1 的 199/198/3302 分开；本批无桥接，全部新号。",
}

V2: dict[str, Any] = {
    "name": "v2",
    "key": "evolution_v2",
    "case_base": 960200,
    "victim_base": 964000,
    "suspect_base": 963000,
    "phone_prefix_victim": "195",
    "phone_prefix_suspect": "193",
    "id_card_prefix": "3304",
    "truth_path": Path(__file__).resolve().parent / "demo_evolution_v2_truth.json",
    "stage_gap_days": STAGE_GAP_DAYS,
    "actors": V2_ACTORS,
    "negatives": V2_NEGATIVES,
    "description": "语义改写版演化真值（S1b-v2）：与 v1 同一组不变概念，"
                   "但每个阶段换一种说法，actor 叙述不共享字面手法词；"
                   "硬负样本保留字面入口词、缺 ≥2 个不变概念。",
    "identity_note": "与 S1（199/198/3302）和 v1（197/196/3303）分开；全部新号。",
    "extra_truth": {"variant": "v2", "literal_terms": "none"},
}

VARIANTS = {spec["name"]: spec for spec in (V1, V2)}

RNG = random.Random(20261202)
ALIASES = ["阿强", "老K", "小飞", "财神", "阿龙", "阿杰", "小马", "阿辉"]
NATIVE_PLACES = ["福建省安溪县", "广东省茂名市", "河南省周口市", "湖南省娄底市",
                 "广西宾阳县", "江西省余干县"]


def _name() -> str:
    return RNG.choice(SURNAMES) + "".join(RNG.choice(GIVEN) for _ in range(RNG.choice((1, 2))))


def _unit(district: str) -> str:
    return next(u for u in UNITS if u.startswith(district))


def _case(cid: int, idx: int, spec: dict, stage: dict, kind: str,
          group_id: str, stage_no: int, happen: datetime, street: str) -> dict:
    ctype = spec["case_type"]
    return {
        "case_id": cid, "idx": idx, "kind": kind, "group_id": group_id,
        "actor_id": group_id if kind == "evolution" else None,
        "stage": stage_no if kind == "evolution" else None,
        "case_type": ctype,
        "district": DISTRICT[ctype],
        "street": street,
        "happen": happen,
        "amount": stage["amount"],
        "summary": stage["summary"],
        "narrative": stage["narrative"].format(amount=stage["amount"]),
        "core_terms": list(spec.get("invariant_features", [])),
        "shared_surface": list(spec.get("shared_surface", [])),
        "missing_invariants": list(spec.get("missing_invariants", [])),
        "invariants": dict(stage.get("invariants", {})),
        "against": spec.get("against"),
        "against_stage": spec.get("against_stage"),
    }


def build_plan(variant: str = "v1") -> dict:
    """纯函数：固定 id / 时间 / 金额 / 阶段，不连库。"""
    v = VARIANTS[variant]
    cases: list[dict] = []
    actors: list[dict] = []
    negatives: list[dict] = []
    cid = v["case_base"]
    idx = 0

    for spec in v["actors"]:
        ids = []
        stages_out = []
        for i, stage in enumerate(spec["stages"]):
            happen = spec["start"] + timedelta(days=i * v["stage_gap_days"])
            cases.append(_case(cid, idx, spec, stage, "evolution", spec["id"],
                               stage["stage"], happen, spec["streets"][i]))
            ids.append(cid)
            stage_out = {"stage": stage["stage"], "case_id": cid,
                         "channel": stage["channel"], "app": stage["app"],
                         "amount": stage["amount"], "happen": happen.isoformat()}
            if stage.get("invariants"):
                stage_out["invariants"] = dict(stage["invariants"])
            stages_out.append(stage_out)
            cid += 1
            idx += 1
        actors.append({
            "id": spec["id"], "case_type": spec["case_type"],
            "invariant_features": spec["invariant_features"],
            "changed_features": spec["changed_features"],
            "case_ids": ids, "stages": stages_out,
        })

    for spec in v["negatives"]:
        ids = []
        for i, stage in enumerate(spec["stages"]):
            happen = spec["start"] + timedelta(days=i)
            cases.append(_case(cid, idx, spec, stage, "negative", spec["id"],
                               i + 1, happen, spec["streets"][i % len(spec["streets"])]))
            ids.append(cid)
            cid += 1
            idx += 1
        negatives.append({
            "id": spec["id"], "kind": "negative", "case_type": spec["case_type"],
            "against": spec["against"], "against_stage": spec["against_stage"],
            "shared_surface": spec["shared_surface"],
            "missing_invariants": spec["missing_invariants"],
            "case_ids": ids,
        })

    return {"cases": cases, "actors": actors, "negatives": negatives,
            "case_ids": [c["case_id"] for c in cases],
            "variant": v}


def build_rows(plan: dict) -> dict[str, list[dict]]:
    """摊成四张表的行；本批全为新号，不读存量。"""
    v = plan["variant"]
    infos, victims, suspects, reports = [], [], [], []
    for c in plan["cases"]:
        cid, idx = c["case_id"], c["idx"]
        vid, sid = v["victim_base"] + idx, v["suspect_base"] + idx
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
            "id_card": f"{v['id_card_prefix']}{idx:02d}{1985 + idx % 10}{idx:04d}",
            "phone": f"{v['phone_prefix_victim']}{idx + 1:08d}", "age": 24 + idx % 38,
            "gender": 1 if idx % 2 == 0 else 2, "address": addr,
            "loss_money": amount, "report_time": file_time,
            "report_way": idx % 4 + 1, "harm_level": 2,
            "victim_desc": c["narrative"], "create_at": file_time,
            "update_at": file_time, "delete_mark": 0,
        })
        suspects.append({
            "suspect_id": sid, "case_id": cid, "name": _name(),
            "alias": ALIASES[idx % len(ALIASES)], "id_card": "",
            "phone": f"{v['phone_prefix_suspect']}{idx + 1:08d}", "gender": 1,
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
    v = plan["variant"]
    actors_truth = []
    evolution_pairs: list[list[int]] = []
    expected_edges: list[list[int]] = []
    for a in plan["actors"]:
        ids = a["case_ids"]
        evolution_pairs.extend([list(p) for p in combinations(ids, 2)])
        expected_edges.extend([list(p) for p in pairwise(ids)])
        actors_truth.append(dict(a))

    hard_negative_pairs: list[list[int]] = []
    for n in plan["negatives"]:
        target = next(c for c in plan["cases"]
                      if c["actor_id"] == n["against"] and c["stage"] == n["against_stage"])
        for cid in n["case_ids"]:
            hard_negative_pairs.append(sorted([target["case_id"], cid]))

    buckets = [{"kind": "evolution", "id": a["id"], "case_ids": a["case_ids"]}
               for a in plan["actors"]]
    buckets += [{"kind": "negative", "id": n["id"], "case_ids": n["case_ids"],
                 "against": n["against"], "against_stage": n["against_stage"]}
                for n in plan["negatives"]]

    truth = {
        "version": v["key"],
        "description": v["description"],
        "case_id_range": [min(plan["case_ids"]), max(plan["case_ids"])],
        "case_ids": plan["case_ids"],
        "controlled": ["case_type", "district", "happen_month", "amount_range"],
        "stage_gap_days": v["stage_gap_days"],
        "negative_policy": "actors 内所有未出现在 evolution_pairs 的成对组合都是负样本；"
                           "evolution_hard_negative_pairs 只列同类型表面相似的跨组对。",
        "identity_isolation": {
            "victim_phone_prefix": v["phone_prefix_victim"],
            "suspect_phone_prefix": v["phone_prefix_suspect"],
            "id_card_prefix": v["id_card_prefix"],
            "note": v["identity_note"],
        },
        "actors": actors_truth,
        "evolution_pairs": evolution_pairs,
        "evolution_expected_edges": expected_edges,
        "evolution_hard_negative_pairs": hard_negative_pairs,
        "negative_groups": plan["negatives"],
        "buckets": buckets,
    }
    truth.update(v.get("extra_truth", {}))
    return truth


def _print_plan(plan: dict) -> None:
    print(f"案件 {len(plan['cases'])} 起：{plan['case_ids'][0]}..{plan['case_ids'][-1]}")
    for a in plan["actors"]:
        print(f"  evolution {a['id']:8s} type={a['case_type']} {a['case_ids']}")
        for s in a["stages"]:
            print(f"    stage {s['stage']} {s['case_id']} {s['channel']} / {s['app']}")
    for n in plan["negatives"]:
        print(f"  negative  {n['id']:8s} type={n['case_type']} {n['case_ids']} "
              f"← {n['against']} stage {n['against_stage']}")


def _write_truth(plan: dict) -> None:
    v = plan["variant"]
    truth = build_truth(plan)
    v["truth_path"].write_text(json.dumps(truth, ensure_ascii=False, indent=2),
                               encoding="utf-8")
    print(f"真值表 → {v['truth_path']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--truth-only", action="store_true")
    ap.add_argument("--variant", choices=sorted(VARIANTS), default="v1")
    args = ap.parse_args()

    plan = build_plan(args.variant)
    v = plan["variant"]
    _print_plan(plan)
    if args.truth_only:
        _write_truth(plan)
        return 0
    if args.dry_run:
        truth = build_truth(plan)
        print(f"演化对 {len(truth['evolution_pairs'])} 对；"
              f"期望边 {len(truth['evolution_expected_edges'])} 条；"
              f"硬负样本对 {len(truth['evolution_hard_negative_pairs'])} 对")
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
        if conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"), {"k": v["key"]}).scalar():
            print(f"⏭  {v['key']} 已存在，跳过（幂等）")
            _write_truth(plan)
            return 0
        exists = conn.execute(text(
            "SELECT COUNT(*) FROM case_info WHERE case_id BETWEEN :a AND :b"),
            {"a": v["case_base"], "b": v["case_base"] + len(plan["cases"]) - 1}).scalar()
        if exists:
            print(f"❌ {v['case_base']}+ 已存在但没有 seed_meta 标记，"
                  "先人工核对（不重复插入）")
            return 1

        rows = build_rows(plan)

        new_phones = {r["phone"] for r in rows["case_victim"]}
        new_phones |= {r["phone"] for r in rows["case_suspect"]}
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
            stmt = text(
                f"INSERT INTO `{table}` ({', '.join(f'`{c}`' for c in cols)}) "
                f"VALUES ({', '.join(f':{c}' for c in cols)})")
            for i in range(0, len(batch), 1000):
                conn.execute(stmt, batch[i:i + 1000])

        conn.execute(text(
            "INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
            {"k": v["key"], "v": f"追加 {len(plan['cases'])} 起手法演化演示案件",
             "t": datetime.now()})  # noqa: DTZ005 — 台账列是 naive 本地时间

    _write_truth(plan)
    print(f"✅ 完成：{len(plan['cases'])} 起案件 + 同量受害人/嫌疑人/报案记录")
    print("⚠️  这批只加 case_info/case_victim/case_suspect/case_report，不加账户/流水/通话。")
    print("   界面里请刷新一次 Schema 缓存后再试 NL2SQL。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
