"""金融领域包（E1b）：客户 / 账户 / 交易。

## 它证明什么

「加一个领域 = 加一个包文件」，⛔ 不是往 `runner.py` / `step.py` / `prompt.py` 里
写第二套 `if domain == "finance"`。本文件只描述**怎么画**与**这一套口径假设哪些表**，
登记在 `entity_graph/__init__.py`（⛔ 不在本文件里注册：包模块反向 import 注册函数
会让「直接 import 本模块」那条路径在初始化顺序上炸掉）。

## 与公安包的关系

同构的部分是刻意的（`transfers` / `shares_device` 这类关系名两边一致），这样演示时
两张图的读法一样、模型也不用学第二套说法；不同的是实体与属性口径 —— 账户有余额、
交易有渠道码，案件没有。

## 表名口径

`primary_tables` / `dict_bindings` **只给体检用**（`doctor.py`）：缺表只是提示，
⛔ 不是可查范围 —— 能不能查仍然看 ACL 后的 schema 白名单。表名与
`scripts/seed_demo_finance_db.py` 逐字对应。
"""

from __future__ import annotations

from .domain_pack import DomainPack, EdgeKind, NodeType

__all__ = ["FINANCE_PACK"]


FINANCE_PACK = DomainPack(
    pack_id="finance",
    label="金融 · 客户资金研判",
    version="1.0.0",
    nodes=(
        NodeType("customer", "客户", "rose", "customer:", "raw"),
        NodeType("account", "账户", "violet", "account:", "text"),
        NodeType("card", "银行卡", "cyan", "card:", "text"),
        NodeType("merchant", "商户", "green", "merchant:", "text"),
        NodeType("device", "设备", "slate", "device:", "text"),
        NodeType("branch", "网点", "teal", "branch:", "text"),
        NodeType("product", "产品", "amber", "product:", "text"),
        NodeType("risk_event", "风险事件", "indigo", "risk_event:", "text"),
    ),
    edges=(
        EdgeKind("holds_account", "持有账户", frozenset({"customer"}),
                 frozenset({"account"}), True, {"balance": "max"}, True, "violet"),
        EdgeKind("account_card", "账户绑定卡", frozenset({"account"}),
                 frozenset({"card"}), True, {}, True, "cyan"),
        EdgeKind("transfers", "转账", frozenset({"account"}), frozenset({"account"}),
                 True, {"amt": "sum", "cnt": "sum", "first_t": "min", "last_t": "max"},
                 True, "rose", ("amt", "元")),
        EdgeKind("pays", "消费", frozenset({"account"}), frozenset({"merchant"}),
                 True, {"amt": "sum", "cnt": "sum"}, True, "green", ("amt", "元")),
        EdgeKind("refund", "退款", frozenset({"merchant"}), frozenset({"account"}),
                 True, {"amt": "sum", "cnt": "sum"}, True, "amber", ("amt", "元")),
        EdgeKind("uses_device", "登录设备", frozenset({"customer"}),
                 frozenset({"device"}), True, {"cnt": "sum"}, True, "slate"),
        # 网点是账户的**属性**（开户行）：⛔ 不消耗跳数，与公安包的 `case_of_type` 同理。
        EdgeKind("at_branch", "开户网点", frozenset({"account"}),
                 frozenset({"branch"}), True, {}, False, "teal"),
        EdgeKind("holds_product", "持有产品", frozenset({"customer"}),
                 frozenset({"product"}), True, {"amt": "sum"}, False, "amber"),
        EdgeKind("risk_hit", "命中风险", frozenset({"customer"}),
                 frozenset({"risk_event"}), True,
                 {"score": "max", "first_t": "min", "last_t": "max"}, True, "indigo",
                 ("score", "分")),
        EdgeKind("shares_device", "共用设备", frozenset({"customer"}),
                 frozenset({"customer"}), False, {"cnt": "sum"}, True, "slate"),
    ),
    primary_tables=(
        "fin_customer", "fin_account", "fin_card", "fin_txn", "fin_merchant",
        "fin_device", "fin_device_login", "fin_branch", "fin_product",
        "fin_holding", "fin_risk_event", "fin_channel_dict",
    ),
    #: 交易渠道码 → 中文口径。不 JOIN 码表就聚不出「手机银行/柜面」这类可读类别。
    dict_bindings=(
        ("fin_txn", "channel_code", "fin_channel_dict", "channel_code"),
    ),
    notes="表名为演示库（demo_finance）口径；换成客户自己的核心系统时缺表只是提示，不影响研判。",
)
