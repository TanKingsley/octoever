"""港口领域包：报关单 / 企业 / 货物 / 船舶 / 航线 / 布控规则。

## 它是什么

第二个「加领域 = 加一个包文件」的样例（第一个是 `finance_pack.py`）。本文件只描述
**怎么画**与**这一套口径假设哪些表**；登记在 `entity_graph/__init__.py`，⛔ 不在本文件里
注册（包模块反向 import 注册函数会让「直接 import 本模块」那条路径在初始化顺序上炸掉）。

## 表名口径

与 `scripts/seed_demo_port_db.py` 逐字对应（演示库 `demo_port`，7 张 `port_*` 表）。
`primary_tables` **只给体检用**（`doctor.py`）：缺表只是提示，⛔ 不是可查范围 ——
能不能查仍然看 ACL 后的 schema 白名单。

## 阈值口径

四条标签规则的阈值都是对 `demo_port` **实测**定的（note 里写了基线），⛔ 不要照抄
公安/金融包的阈值：那边是案卷流水，这里是 3000 张随机报关单，量级完全不同。
"""

from __future__ import annotations

from .domain_pack import DomainPack, EdgeKind, NodeType
from .labels import LabelRule

__all__ = ["PORT_PACK"]


PORT_PACK = DomainPack(
    pack_id="port",
    label="港口 · 报关单研判",
    version="0.1.0",
    nodes=(
        NodeType("declaration", "报关单", "blue", "declaration:", "text"),
        NodeType("company", "申报企业", "violet", "company:", "text"),
        NodeType("goods", "货物", "green", "goods:", "text"),
        NodeType("vessel", "船舶", "cyan", "vessel:", "text"),
        NodeType("route", "航线", "teal", "route:", "raw"),
        NodeType("rule", "布控规则", "indigo", "rule:", "raw"),
    ),
    edges=(
        EdgeKind("declares", "申报", frozenset({"company"}),
                 frozenset({"declaration"}), True,
                 {"amt": "sum", "cnt": "sum", "first_t": "min", "last_t": "max"},
                 True, "violet", ("amt", "元")),
        EdgeKind("carries", "载运", frozenset({"vessel"}),
                 frozenset({"declaration"}), True,
                 {"cnt": "sum", "first_t": "min", "last_t": "max"}, True, "cyan"),
        EdgeKind("includes", "装载货物", frozenset({"declaration"}),
                 frozenset({"goods"}), True, {"qty": "sum", "amt": "sum"},
                 True, "green", ("amt", "元")),
        # 航线是报关单的**属性**（船走哪条线）：⛔ 不消耗跳数，与金融包的 `at_branch` 同理。
        EdgeKind("via_route", "经航线", frozenset({"declaration"}),
                 frozenset({"route"}), True, {"cnt": "sum"}, False, "teal"),
        # 命中布控要**消耗跳数**：同一条规则命中多张单 ⇒ 「同一个规则 → 其他报关单」
        # 正是串并案要走的路径（与公安包 `risk_hit` 不同，那边一次风险事件就到头了）。
        EdgeKind("hits_rule", "命中布控", frozenset({"declaration"}),
                 frozenset({"rule"}), True,
                 {"score": "max", "first_t": "min", "last_t": "max"}, True, "indigo",
                 ("score", "分")),
    ),
    primary_tables=(
        "port_declaration", "port_company", "port_goods", "port_vessel",
        "port_route", "port_control_rule", "port_blow_hit",
    ),
    # 演示库没有码表（布控规则本身是实表），所以这里留空 —— ⛔ 不要为了对称硬塞。
    dict_bindings=(),
    label_rules=(
        LabelRule(
            key="low_report", label="低报三成", node_type="declaration",
            threshold=30, unit="%",
            sql="""SELECT d.decl_no AS node_value,
                          ROUND((1 - d.unit_price / g.base_price) * 100) AS metric_value
                     FROM port_declaration d
                     JOIN port_goods g ON g.goods_id = d.goods_id
                    WHERE d.decl_no IN ({nodes}) AND g.base_price > 0""",
            note="申报单价低于同类基准价 30% 以上；演示库 3000 张单里 247 张（8%）落在这档",
        ),
        LabelRule(
            key="high_value", label="大额申报", node_type="declaration",
            threshold=600000, unit="元",
            sql="""SELECT decl_no AS node_value, MAX(total_value) AS metric_value
                     FROM port_declaration WHERE decl_no IN ({nodes})
                    GROUP BY decl_no""",
            note="单票货值 ≥60 万元；演示库单票上限约 70 万，命中即头部几张",
        ),
        LabelRule(
            key="multi_hit", label="多次命中布控", node_type="declaration",
            threshold=2, unit="次",
            sql="""SELECT decl_no AS node_value, COUNT(*) AS metric_value
                     FROM port_blow_hit WHERE decl_no IN ({nodes})
                    GROUP BY decl_no""",
            note="同一张报关单命中 ≥2 条布控规则；演示库 3000 张里 202 张（1 条命中 369 张）",
        ),
        LabelRule(
            key="transit", label="转关申报", node_type="declaration",
            threshold=1, unit="次",
            sql="""SELECT decl_no AS node_value, SUM(is_transit) AS metric_value
                     FROM port_declaration WHERE decl_no IN ({nodes})
                    GROUP BY decl_no""",
            note="走转关通道（演示库约 10%）；⚠️ 转关本身合法，只是需要看随附单证",
        ),
    ),
    notes=(
        "表名为演示库（demo_port）口径；换成客户自己的舱单/报关系统时缺表只是提示，不影响研判。"
        "「报关单」节点 id 用单号 `decl_no`，「货物」用 HS 前 6 位，「企业」用统一社会信用代码。"
    ),
)
