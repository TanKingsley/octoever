"""串并案 S2：把一行案件摊成**可直接比较的特征字典**。

## 边界

纯函数：不读库、不调模型、不 import embedding。输入是 `case_info`（或演示脚本
的 plan）的一行，输出是 `similarity.py` 认得的字典。这样同一套特征既能给
离线评估脚本用，也能在 S5 接进 `similarity_run.py`，中间不复制口径。

## 经纬度（S7）

`crime_address` 只是字符串，坐标来自 `case_info.longitude/latitude` 两列（可能是
`DECIMAL`/字符串）。有合法坐标时 `similarity.eligible()` 走球面半径；缺列/缺值/
坏值 ⇒ 解析为 `None`，自动降级回**区县**硬门 —— ⛔ 用区县名假装 km 衰减。

## 文本向量

`text_vector` 由调用方（S2 的 `scripts/eval_case_clusters.py`）用现有 BGE 编好塞进来；
本模块只认字段，⛔ 自己加载模型。没有向量时，`similarity.py` 会显式降级到
字符 bigram Jaccard，并在结果的 `text_mode` 里标出来 —— 不允许静默冒充 embedding。
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from .geo import parse_coord

__all__ = [
    "GENERIC_METHOD_TERMS",
    "METHOD_PHRASES",
    "METHOD_TERMS",
    "amount_bucket",
    "bigram_jaccard",
    "district_of",
    "extract_features",
    "method_tokens",
    "parse_dt",
    "street_of",
    "time_bucket",
]

#: 传统基线认的「手法词」。刻意是**小词表 + 子串命中**，不是模型：
#: S2 要的是可解释、可复现的对照组；S3 才让 LLM 抽字段装不下的隐性特征。
#: 词表覆盖 S1 的 6 组行为正样本、2 组桥接、8 组负样本与 S1b 的演化样本。
METHOD_TERMS: tuple[str, ...] = (
    # 刷单 / 返利
    "刷单", "返利", "点赞", "关注", "任务APP", "垫付", "连单", "佣金", "提现失败",
    # 冒充客服 / 公检法
    "客服", "理赔", "屏幕共享", "会议软件", "转账验证", "验证账户", "安全账户",
    "视频笔录", "通缉令", "保密", "保释金", "礼品卡", "卡密",
    # 投资 / 贷款 / 情感
    "荐股", "导师", "交易平台", "充值", "盈利截图", "无法提现", "低息贷款",
    "无抵押", "解冻费", "保证金", "贷款APP", "婚恋APP", "投资平台", "结婚",
    "同性网友", "赌博平台", "下注", "流水", "拒绝提现",
    # 交易 / 游戏 / 二手
    "游戏账号", "低价出售", "私下转账", "不发货", "拉黑", "低价手机",
    "二手平台", "订单被冻结", "平台客服", "代充", "点券", "余额未变",
    # 短信链接 / 验证码
    "短信链接", "银行卡", "验证码", "盗刷", "身份证",
    # 演化样本的不变特征（S1b）
    "订单信息", "任务APP", "会员费", "App",
)

#: 泛词：出现在太多类型里，**不能单独作为“同一手法”的证据**。
#: 典型误并：冒充熟人（598）和卖卡跑分（792/922）都只命中「银行卡」，
#: v7 丢掉文本权重后 Jaccard 直接 1.0 ⇒ 不同案件被拉过 eps。
#: 它们仍保留在 `method_tokens` 里供展示/解释，只在 v7 的手法槽里降权。
GENERIC_METHOD_TERMS: frozenset[str] = frozenset({
    "银行卡", "客服", "平台客服", "充值", "流水", "验证码", "身份证",
})

#: 🆕 短语级手法：**动词 + 对象**，比单词更接近“怎么作的案”。
#: 只给 v7 手法槽用（`method_phrases` 单独成字段），v6 的 `method_tokens` 不变。
#: ⛔ 再做单词 Jaccard 的同义词堆叠；短语命中仍是规则，但语义粒度更高。
METHOD_PHRASES: tuple[str, ...] = (
    "下载安装APP", "下载APP", "添加好友", "加入群聊", "点击链接",
    "开启屏幕共享", "共享屏幕", "验证账户", "刷流水", "垫付货款",
    "完成刷单任务", "缴纳解冻费", "缴纳保证金", "缴纳会员费",
    "缴纳保价费", "提供银行卡", "提供电话卡", "提供收款码", "提供账户",
    "配合人脸识别", "发送验证码", "转入安全账户", "转账到安全账户",
    "投资充值", "无法提现", "拒绝提现", "提现失败", "拉黑失联",
    "威胁群发视频", "下载会议软件", "视频笔录", "伪造通缉令",
    "购买礼品卡", "购买卡密", "扫码付款", "脱离平台交易", "私下转账",
    "高价收购银行卡", "跑分收款", "按流水返佣",
)

_DISTRICT_RE = re.compile(r"杭州市([一-鿿]{1,8}?区)")
_ANY_DISTRICT_RE = re.compile(r"([一-鿿]{2,8}?区)")
_CITY_RE = re.compile(r"([一-鿿]{2,8}?市)")


def parse_dt(value: Any) -> datetime | None:
    """`datetime` / `date` / 常见字符串 → `datetime`；空值 → None（⛔ 用 now 冒充）。

    🔴 警情时间在库里和报表里都是**无时区的本地时间**，这里刻意保持 naive：
    加 tzinfo 会和数据库里的 naive 列混比（`TypeError: can't compare ...`），
    且「深夜 22 点」这类时间档本来就该按当地钟点算。
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)  # noqa: DTZ001
    text = str(value).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)  # noqa: DTZ007
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def district_of(address: str | None) -> str:
    """从地址串里取区县；取不到返回空串（⛔ 猜一个默认区）。"""
    text = str(address or "").strip()
    if not text:
        return ""
    m = _DISTRICT_RE.search(text)
    if m:
        return m.group(1)
    m = _ANY_DISTRICT_RE.search(text)
    return m.group(1) if m else ""


def street_of(address: str | None, district: str = "") -> str:
    """从地址串里取街道/路名；只用于同街道解释，⛔ 参与硬门。"""
    text = str(address or "").strip()
    if not text:
        return ""
    if "杭州市" in text:
        text = text.split("杭州市", 1)[1]
    if district and text.startswith(district):
        text = text[len(district):]
    text = re.sub(r"\d+号?$", "", text).strip()
    text = re.sub(r"^\d+", "", text).strip()
    return text[:32]


def time_bucket(value: datetime | None) -> str:
    """时段桶（用于证据展示与文本提示，不单独当权重）。"""
    if value is None:
        return "未知"
    hour = value.hour
    if hour < 6:
        return "凌晨"
    if hour < 9:
        return "早晨"
    if hour < 12:
        return "上午"
    if hour < 14:
        return "中午"
    if hour < 18:
        return "下午"
    if hour < 22:
        return "晚间"
    return "深夜"


def amount_bucket(value: float | None) -> str:
    """金额档：只做解释；S2 首场景不拿它当硬门（S1 同组金额本来就有跨度）。"""
    if value is None:
        return "未知"
    n = float(value)
    if n <= 0:
        return "未知"
    if n < 10_000:
        return "1万以下"
    if n < 50_000:
        return "1-5万"
    if n < 200_000:
        return "5-20万"
    return "20万以上"


def method_tokens(text: str | None) -> tuple[str, ...]:
    """词表子串命中 → 排序后的手法词集合。"""
    body = str(text or "")
    return tuple(sorted({term for term in METHOD_TERMS if term in body}))


def method_phrases(text: str | None) -> tuple[str, ...]:
    """短语级手法命中（动词+对象）；长的优先，供 v7 手法槽单独打分。"""
    body = str(text or "")
    hits = {phrase for phrase in METHOD_PHRASES if phrase in body}
    return tuple(sorted(hits, key=lambda item: (-len(item), item)))


def bigram_jaccard(a: str | None, b: str | None) -> float:
    """字符 bigram Jaccard；只在没有 embedding 时显式降级用。"""
    def grams(value: str | None) -> set[str]:
        cleaned = re.sub(r"[^一-鿿A-Za-z0-9]", "", str(value or ""))
        return {cleaned[i:i + 2] for i in range(len(cleaned) - 1)}

    ga, gb = grams(a), grams(b)
    return len(ga & gb) / len(ga | gb) if ga | gb else 0.0


def _first(row: dict, *keys: str) -> Any:
    for key in keys:
        value = row.get(key)
        if value is not None and value != "":
            return value
    return None


def _int_field(value: Any, *, low: int, high: int) -> int | None:
    """数值字段 → 合理区间内的整数；空 / 解析不了 / 越界 ⇒ `None`（⛔ 猜 0）。"""
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


def _roles_field(value: Any) -> tuple[str, ...] | None:
    """角色集合：`None` = 取不到（表被裁 / 没查）；空串 / 空集合 = 没有记录。

    🔴 「取不到」与「查到但为空」在 `actor_score` 里都按未知处理 —— 空集合不能
    和另一个非空集合比出 Jaccard 0，那会把「角色没录」说成「角色完全不同」。
    """
    if value is None:
        return None
    if isinstance(value, str):
        parts = re.split(r"[,;，；|/]", value)
    else:
        try:
            parts = list(value)
        except TypeError:
            return None
    return tuple(sorted({str(p).strip() for p in parts if str(p).strip()}))


def extract_features(row: dict, *, text: str | None = None) -> dict:
    """一行案件 → 特征字典。

    必填 `case_id`；缺 `case_type` / 地址 / 时间 / 文本时保留空值，
    由 `similarity.eligible()` 决定「能不能比」，⛔ 在这里静默补默认值。
    """
    cid = _first(row, "case_id", "id")
    if cid is None:
        raise ValueError("extract_features 需要 case_id")

    address = str(_first(row, "crime_address", "address") or "")
    district = str(_first(row, "district") or district_of(address))
    street = str(_first(row, "street") or street_of(address, district))
    body = str(text if text is not None else
               (_first(row, "text", "narrative", "report_content", "case_summary") or ""))
    happen = parse_dt(_first(row, "happen_time", "happen"))
    amount = _first(row, "amount", "total_loss_money", "loss_money")
    try:
        amount_value = float(amount) if amount is not None else None
    except (TypeError, ValueError):
        amount_value = None

    city = ""
    if "杭州市" in address:
        city = "杭州市"
    else:
        m = _CITY_RE.search(address)
        city = m.group(1) if m else ""

    vector = row.get("text_vector")
    if vector is not None:
        vector = [float(x) for x in vector]

    # 坐标列可缺失：缺列/缺值 ⇒ None，`eligible()` 自动降级回区县硬门。
    longitude = parse_coord(_first(row, "longitude", "lng", "lon"), limit=180.0)
    latitude = parse_coord(_first(row, "latitude", "lat"), limit=90.0)

    # 🆕 B1b 画像特征：受害人「被选中」侧 + 涉案人员结构侧。
    # 🔴 缺列/被 ACL 裁 ⇒ 保持 `None`，由 `target_score`/`actor_score` 判 absent，
    #    ⛔ 在取数层补默认值（补出来的「画像相似」是假的）。
    victim_age = _int_field(_first(row, "victim_age"), low=0, high=120)
    victim_gender = _int_field(_first(row, "victim_gender"), low=1, high=2)
    victim_count = _int_field(_first(row, "victim_count"), low=1, high=10_000)
    suspect_count = _int_field(_first(row, "suspect_count"), low=1, high=10_000)
    suspect_roles = _roles_field(row.get("suspect_roles"))
    # 🆕 v6：子类型/场景键（`case_info.scene_type`）；缺列 ⇒ None，回落默认权重。
    scene_type = _int_field(_first(row, "scene_type"), low=0, high=255)

    return {
        "case_id": int(cid) if str(cid).isdigit() else cid,
        "case_type": int(row["case_type"]) if row.get("case_type") is not None else None,
        "district": district,
        "street": street,
        "city": city,
        "happen_time": happen,
        "time_bucket": time_bucket(happen),
        "amount": amount_value,
        "amount_bucket": amount_bucket(amount_value),
        "method_tokens": method_tokens(body),
        # 🆕 v7 短语级手法（动词+对象）；v6 不消费。
        "method_phrases": method_phrases(body),
        "text": body,
        # 文本来源三态：report / victim / case_summary / case_column。
        # 成员概要只用真实原文；`case_summary` 是同类型模板，概要留空。
        "text_source": str(row.get("text_source") or ""),
        "text_vector": vector,
        "longitude": longitude,
        "latitude": latitude,
        # 🆕 B1b 画像维（target / actor 两个子维的原料）
        "victim_age": victim_age,
        "victim_gender": victim_gender,
        "victim_count": victim_count,
        "suspect_count": suspect_count,
        "suspect_roles": suspect_roles,
        # 🆕 v6：场景键（子类型包按它选权重；缺值 ⇒ None）
        "scene_type": scene_type,
    }
