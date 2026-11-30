#!/usr/bin/env python3
"""生成 B0-V0 用的「细分类型」离线 fixture（不碰演示库主表）。

## 为什么

演示库只有 10 个粗 case_type，没有“电商物流客服 / 抖音客服 / 平台客服”这种子类，
无法验证语义类型组是否真能提升跨子类召回。本脚本生成一份**合成 fixture**：

- 15 个 raw_code（含客服 / 投资 / 交易 / 赌博 / 单列大类）；
- 每个码 2 起案件 → `cases.json` 的 `case_id → raw_code`；
- `governance.csv` 已填 canonical_label / status=approved；
- `truth.json`：
  - 正样本 = **同一期望类型组内跨子类**的码对；
  - 硬负例 = 跨组但表面词相近（如「冒充客服」vs「冒充公检法」）。

只产 CSV/JSON，供 `type_governance_csv.py import/group` 使用。

## 期望类型组

| 组 | raw_code |
|---|---|
| 客服 | 101 电商物流客服 / 102 抖音客服 / 103 平台客服 / 104 电商客服 |
| 投资 | 301 股票 / 302 虚拟币 / 303 交友诱导投资 |
| 交易 | 501 虚假购物 / 502 二手交易 / 503 游戏交易 |
| 赌博 | 701 网络赌博 / 702 跑分洗钱 |
| 单列 | 201 冒充公检法 / 401 刷单返利 / 601 网络贷款 |

⚠️ 这是**合成 fixture**，只验证装置与分组逻辑；⛔ 不能当真实客户码表结论。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "scripts" / "type_fixture"
CASE_BASE = 1000
CASES_PER_CODE = 2

#: `(raw_code, raw_name, canonical_label, group_hint, expected_group)`
CODES = (
    ("101", "冒充电商物流客服", "冒充客服", "客服", "客服"),
    ("102", "冒充抖音客服", "冒充客服", "客服", "客服"),
    ("103", "冒充平台客服", "冒充平台客服", "客服", "客服"),
    ("104", "冒充电商客服", "电商客服", "客服", "客服"),
    ("201", "冒充公检法诈骗", "冒充公检法", "冒充公检法", "单列:公检法"),
    ("301", "虚假股票投资", "投资理财", "投资", "投资"),
    ("302", "虚假虚拟币投资", "虚拟币投资", "投资", "投资"),
    ("303", "交友诱导投资", "交友诱导投资", "投资", "投资"),
    ("401", "刷单返利", "刷单返利", "刷单", "单列:刷单"),
    ("501", "虚假购物", "交易诈骗", "交易", "交易"),
    ("502", "二手交易私下转账", "二手交易", "交易", "交易"),
    ("503", "游戏账号交易", "游戏交易", "交易", "交易"),
    ("601", "网络贷款", "贷款诈骗", "贷款", "单列:贷款"),
    ("701", "网络赌博", "赌博洗钱", "赌博", "赌博"),
    ("702", "跑分洗钱", "赌博洗钱", "赌博", "赌博"),
)

#: 期望类型组 → 允许跨子类比较的 raw_code
GROUPS = {
    "客服": ("101", "102", "103", "104"),
    "投资": ("301", "302", "303"),
    "交易": ("501", "502", "503"),
    "赌博": ("701", "702"),
}

#: 硬负例：不同期望组、但表面词容易混
HARD_NEG_CODE_PAIRS = (
    ("101", "201"),  # 冒充客服 vs 冒充公检法
    ("102", "401"),  # 冒充客服 vs 刷单返利
    ("103", "301"),  # 平台客服 vs 投资理财
    ("301", "601"),  # 投资 vs 贷款
    ("501", "601"),  # 交易 vs 贷款
    ("502", "701"),  # 二手交易 vs 赌博
    ("201", "401"),  # 公检法 vs 刷单
)

SAMPLES = {
    "101": ("报案人称接到自称电商平台客服电话，对方称商品在运输中损坏可理赔，"
            "引导其开启屏幕共享并转账。",
            "对方冒充物流客服，称包裹丢失可双倍赔付，要求先验证银行卡额度。"),
    "102": ("报案人称接到自称抖音客服电话，称其开通了直播会员，不取消会扣费，"
            "引导其下载会议软件共享屏幕。",
            "对方冒充短视频平台客服，称误操作开通了带货权限，需要转账验证。"),
    "103": ("报案人称接到自称平台官方客服电话，称账户存在异常，"
            "要求其将资金转入安全账户核查。",
            "对方冒充平台客服，以订单异常退款为由，引导其点击链接填写银行卡。"),
    "104": ("报案人称接到自称电商客服电话，称购买的商品质量有问题可理赔，"
            "对方要求其先交保证金。",
            "对方冒充网店客服，称系统故障需要重新支付，诱导其扫码转账。"),
    "201": ("报案人称接到自称公安机关电话，称其银行卡涉嫌洗钱，"
            "要求将资金转入安全账户自证清白。",
            "对方冒充检察官，发送伪造通缉令，恐吓受害人转账接受审查。"),
    "301": ("报案人称被拉入股票荐股群，群内导师推荐虚假交易平台，"
            "前期小额盈利后大额充值无法提现。",
            "对方以内部消息为名，诱导其在虚假股票平台充值。"),
    "302": ("报案人称在社交软件认识网友，对方推荐虚拟币投资平台，"
            "充值后平台关闭。",
            "对方以炒币高收益为名，诱导其在虚假交易所充值。"),
    "303": ("报案人称在婚恋APP认识自称成功人士的网友，确立恋爱关系后"
            "被诱导在投资平台充值，无法提现。",
            "对方以结婚共同规划未来为由，诱导受害人在虚假平台投资。"),
    "401": ("报案人称在短视频平台看到刷单返利广告，小额返利后要求连单转账，"
            "最终无法提现。",
            "对方以兼职刷单为名，诱导受害人垫付本金后失联。"),
    "501": ("报案人称在二手平台购买低价商品，对方诱导脱离平台私下转账后拉黑。",
            "对方以低价出售商品为名，收款后不发货并失联。"),
    "502": ("报案人称在闲鱼出售手机，买家称订单冻结，冒充平台客服要求缴纳保证金。",
            "对方在二手交易中要求私下转账定金，收款后删除联系方式。"),
    "503": ("报案人称在游戏交易群购买账号，对方收款后找回账号并将其拉黑。",
            "对方以低价出售游戏装备为名，诱导私下转账后失联。"),
    "601": ("报案人称收到低息贷款短信，下载贷款APP后被要求交解冻费、保证金。",
            "对方以无抵押贷款为名，收取会员费、验资款后不放款。"),
    "701": ("报案人称被网友拉入网络赌博平台，充值后无法提现，平台以流水不足拒绝。",
            "对方以掌握漏洞可稳赚为名，诱导受害人在博彩平台下注。"),
    "702": ("报案人称团伙收购银行卡，为境外赌博平台代收赌资并跑分洗钱。",
            "对方招募卡农提供银行卡，按流水比例收取佣金。"),
}


def _case_ids(code: str) -> list[int]:
    index = [c[0] for c in CODES].index(code)
    start = CASE_BASE + index * CASES_PER_CODE
    return list(range(start, start + CASES_PER_CODE))


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    # 1) governance.csv（已填 approved，供 import 直接用）
    rows = []
    for code, raw_name, canonical, hint, _expected in CODES:
        samples = list(SAMPLES.get(code, ()))
        row = {
            "raw_code": code, "raw_name": raw_name,
            "case_count": CASES_PER_CODE, "canonical_label": canonical,
            "group_hint": hint, "status": "approved", "notes": "synthetic fixture",
        }
        for i in range(3):
            row[f"sample_{i + 1}"] = samples[i] if i < len(samples) else ""
        rows.append(row)
    fields = [
        "raw_code", "raw_name", "case_count", "canonical_label",
        "group_hint", "status", "notes", "sample_1", "sample_2", "sample_3"]

    def _write_csv(path: Path, data: list[dict]) -> None:
        with path.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields)
            writer.writeheader()
            writer.writerows(data)

    _write_csv(OUT / "governance.csv", rows)
    # 对照组：把 group_hint 全清空，强制 B1 走 embedding（验证语义分组本身）
    no_hints = [dict(row, group_hint="") for row in rows]
    _write_csv(OUT / "governance_no_hints.csv", no_hints)

    # 2) cases.json：case_id → raw_code
    cases = []
    for code, *_rest in CODES:
        for cid in _case_ids(code):
            cases.append({"case_id": cid, "raw_code": code})
    (OUT / "cases.json").write_text(json.dumps(
        {"version": "type_fixture_v1", "cases": cases},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 3) truth.json：正样本 = 同期望组跨子类；硬负例 = 跨组表面词相近
    positive: list[list[int]] = []
    for members in GROUPS.values():
        firsts = [(_case_ids(code)[0], code) for code in members]
        for i in range(len(firsts)):
            for j in range(i + 1, len(firsts)):
                positive.append(sorted([firsts[i][0], firsts[j][0]]))
    hard: list[list[int]] = []
    for left, right in HARD_NEG_CODE_PAIRS:
        hard.append(sorted([_case_ids(left)[0], _case_ids(right)[0]]))
    truth = {
        "version": "type_fixture_v1",
        "description": "合成类型 fixture：正样本为同组跨子类码对，硬负例为跨组表面词相近码对。",
        "case_ids": [c["case_id"] for c in cases],
        "positive_pairs": positive,
        "hard_negative_pairs": hard,
        "expected_groups": {g: list(codes) for g, codes in GROUPS.items()},
        "single_groups": {
            "单列:公检法": ["201"], "单列:刷单": ["401"], "单列:贷款": ["601"],
        },
        "note": "只验证类型门放行，不量相似度分数；合成数据不能对外报效果。",
    }
    (OUT / "truth.json").write_text(json.dumps(
        truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 4) README
    (OUT / "README.md").write_text(
        "# 类型 fixture（B0-V0）\n\n"
        "合成数据，只用于验证语义类型组与类型门。\n\n"
        "```bash\n"
        ".venv/bin/python scripts/make_type_fixture.py\n\n"
        "# A. 有 group_hint（B0 治理路径）\n"
        ".venv/bin/python scripts/type_governance_csv.py import \\\n"
        "  --csv scripts/type_fixture/governance.csv \\\n"
        "  --out scripts/type_fixture/governance.json\n"
        ".venv/bin/python scripts/type_governance_csv.py group \\\n"
        "  --map scripts/type_fixture/governance.json \\\n"
        "  --truth scripts/type_fixture/truth.json \\\n"
        "  --cases-json scripts/type_fixture/cases.json \\\n"
        "  --high 0.90 --low 0.75 --json-out /tmp/fixture_hint.json\n\n"
        "# B. 无 group_hint（B1 embedding 路径）\n"
        ".venv/bin/python scripts/type_governance_csv.py import \\\n"
        "  --csv scripts/type_fixture/governance_no_hints.csv \\\n"
        "  --out scripts/type_fixture/governance_no_hints.json\n"
        ".venv/bin/python scripts/type_governance_csv.py group \\\n"
        "  --map scripts/type_fixture/governance_no_hints.json \\\n"
        "  --truth scripts/type_fixture/truth.json \\\n"
        "  --cases-json scripts/type_fixture/cases.json \\\n"
        "  --high 0.90 --low 0.75 --json-out /tmp/fixture_semantic.json\n"
        "```\n\n"
        "A 组验证 B0 `group_hint` 路径；B 组把 hint 清空，验证 B1 embedding 兜底。\n\n"
        "- `hint_groups`：B0 已批 group_hint 的码，直接按大类分组（优先）；\n"
        "- `semantic_groups`：只给无 group_hint 的码做 embedding 分组（兜底）；\n"
        "- `positive_gate_recall`：同组跨子类码对有多少被类型门放行；\n"
        "- `hard_negative_gate_pass_rate`：表面词相近但不同组的码对有多少被误放行；\n"
        "- `grey_pairs`：余弦落在 low~high 的对，需人工/小模型仲裁。\n",
        encoding="utf-8")

    print(f"✅ 生成 {OUT}")
    print(f"   码 {len(CODES)} 个 / 案件 {len(cases)} 起 / "
          f"正样本 {len(positive)} 对 / 硬负例 {len(hard)} 对")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
