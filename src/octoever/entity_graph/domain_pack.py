"""领域包（B2）：把「节点/关系词表 + 该领域假设的表」收成**一个可版本化的对象**。

## 它是什么，不是什么

🔴 领域包仍然只描述「怎么画 + 这一套口径假设哪些表」，⛔ **不生成 SQL、不限制模型
能查什么**（与 `vocab.py` 同一条红线）。换领域 = 注册一个新包，⛔ 不是在
`entity_graph/` 里写 `if domain == ...`。

## 为什么默认包要逐字节等价

今天的 9 个节点类型 / 15 种关系是**所有存量请求的口径**：顺序、属性合并方式、
是否 `advances_depth` 都不能变 —— 变一处，历史图例、合并规则、计数全跟着漂移，
而**不会报错**。⇒ `DEFAULT_PACK` 的构造必须与搬迁前的字面量完全一致
（`tests/test_entity_graph_domain_pack.py` 逐字段钉住）。

## 覆盖顺序

`tenant 覆盖（Tenant.config["entity_graph"]["pack"]）→ 平台默认（settings.entity_graph_pack）
→ DEFAULT_PACK`。任一层取不到 / 未知 id ⇒ **回落默认包 + warning**（⛔ 抛异常：
研判图谱不该因为一个配置拼错就整体不可用）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import Any

#: 规则类型在这里只做**声明**用：`labels.py` 顶层不 import 本模块 ⇒ 不会成环。
from .labels import LabelRule

logger = logging.getLogger(__name__)

__all__ = [
    "ATTR_MODES",
    "DEFAULT_PACK",
    "DOMAIN_PACKS",
    "DomainPack",
    "EdgeKind",
    "MergeRule",
    "MergeSource",
    "NodeType",
    "get_pack",
    "merge_pack",
    "pack_ids",
    "register_pack",
    "resolve_pack",
    "resolve_pack_id",
]


# ---------------------------------------------------------------- 词条类型
#
# 定义搬到这里（`vocab` 反向引用），是因为包本身要能脱离 `vocab` 模块独立构造 ——
# 否则 `vocab → 默认包 → vocab` 成环。`vocab` 仍照旧 re-export 这两个名字。


@dataclass(frozen=True)
class NodeType:
    key: str
    label: str
    token: str
    id_prefix: str
    #: `phone` 走号码归一；`text` 去分隔符；`raw` 只 strip
    normalizer: str


#: 属性合并方式。⛔ 未声明的属性不聚合（取首个非空，冲突记 `attr_conflicts`）。
ATTR_MODES = frozenset({"sum", "max", "min", "first"})


@dataclass(frozen=True)
class MergeSource:
    """实体归一的数据来源（E7）：从哪些表把**本次图上节点的身份字段**读回来。

    `sql` 里必须含 `{ids}`（由代码渲染成纯整数 IN 列表，⛔ 不做字符串转义游戏），
    结果列必须叫 `node_id`（与图节点 id 的后半段对齐），其余列名与 `fields` 同名。
    `fields` 是**该来源实际有的字段**：某条规则要的字段这里没有 ⇒ 该规则对这一对
    记「不适用」，⛔ 不当成不相等（不适用 ≠ 不同）。
    """

    node_type: str
    fields: tuple[str, ...]
    sql: str


@dataclass(frozen=True)
class MergeRule:
    """一条判等规则。顺序 = 优先级（先命中的那条生效）。

    所有字段必须**两侧都非空**且归一后相等；空 vs 空**永不算命中**
    （演示库里大量空证件号，算相等会把半张图连成一个人）。
    """

    key: str
    label: str
    fields: tuple[str, ...]
    note: str = ""


@dataclass(frozen=True)
class EdgeKind:
    key: str
    label: str
    sources: frozenset[str]
    targets: frozenset[str]
    directed: bool
    #: 属性名 → 合并方式。顺序即展示顺序。
    attrs: dict[str, str]
    #: 该关系是否代表「实体向前走一跳」。仅作提示词与界面的口径说明；
    #: **真正的深度预算由 step.advances_depth 决定**（见 step.py）。
    advances_depth: bool
    token: str
    #: 证据强度声明：`(attrs 里的属性名, 单位)`，如 `("amt", "元")`。
    #: 🔴 **只在同一个 kind 内比较**（同一条边的金额 vs 金额、次数 vs 次数）；
    #: 跨 kind 比大小没有意义（金额 ≠ 次数 ≠ 置信度），前端画边宽时必须按 kind 分组。
    #: 属性缺失或不是数值 ⇒ 不画强度（⛔ 画成 0：0 是"量最小"，不是"不知道"）。
    strength: tuple[str, str] | None = None

    def describe(self) -> str:
        """提示词里的一行（精简版，⛔ 不下发颜色/线型）。"""
        src = "/".join(sorted(self.sources))
        tgt = "/".join(sorted(self.targets))
        arrow = "↔" if not self.directed else "→"
        attr = ""
        if self.attrs:
            attr = "；属性 " + "、".join(f"{k}({v})" for k, v in self.attrs.items())
        return f"{self.key}（{self.label}）：{src} {arrow} {tgt}{attr}"


# ---------------------------------------------------------------- 领域包


@dataclass(frozen=True)
class DomainPack:
    """一个领域的画图口径 + 表假设。

    `primary_tables` / `dict_bindings` **只给体检用**（`doctor.py`）：
    缺失不阻断研判，只提示「这套口径假定的表在当前数据源里没看到」。
    ⛔ 它们不是可查范围 —— 判断表/列能不能查的仍然是 ACL 后的 schema 白名单。
    """

    pack_id: str
    label: str
    version: str
    nodes: tuple[NodeType, ...]
    edges: tuple[EdgeKind, ...]
    #: 该领域通常要有的主表（体检项，缺了只是提示）
    primary_tables: tuple[str, ...] = ()
    #: 码表接线：`(表, 列, 码表, 码表键列)`，缺了类型口径就聚不出来
    dict_bindings: tuple[tuple[str, str, str, str], ...] = ()
    #: 节点标签规则（E5）。阈值属于**平台口径**，租户只能整体开关，⛔ 不能改。
    #: 规则 SQL 只认本次图里出现的节点值（`IN (...)`），见 `labels.py`。
    label_rules: tuple[Any, ...] = ()
    #: 实体归一（E7）：判等规则与数据来源。顺序 = 优先级。
    #: 🔴 只出**候选**（人工确认），⛔ 不合并节点、不改图 —— 归一错了比不做更糟。
    merge_rules: tuple[MergeRule, ...] = ()
    merge_sources: tuple[MergeSource, ...] = ()
    notes: str = ""


DEFAULT_PACK = DomainPack(
    pack_id="public-security",
    label="公安 · 涉诈研判",
    version="1.0.0",
    nodes=(
        NodeType("suspect", "嫌疑人", "rose", "suspect:", "raw"),
        NodeType("victim", "受害人", "amber", "victim:", "raw"),
        NodeType("phone", "手机号", "blue", "phone:", "phone"),
        NodeType("account", "账户", "violet", "account:", "text"),
        NodeType("card", "银行卡", "cyan", "card:", "text"),
        NodeType("case", "案件", "green", "case:", "raw"),
        NodeType("case_type", "案件类型", "indigo", "case_type:", "text"),
        NodeType("device", "设备", "slate", "device:", "text"),
        NodeType("police", "民警", "teal", "police:", "raw"),
    ),
    edges=(
        EdgeKind("holds_phone", "持有号码", frozenset({"suspect", "victim"}),
                 frozenset({"phone"}), True, {}, True, "blue"),
        EdgeKind("calls", "通话", frozenset({"phone"}), frozenset({"phone"}), False,
                 {"cnt": "sum", "dur": "sum", "first_t": "min", "last_t": "max"},
                 True, "blue", ("cnt", "次")),
        EdgeKind("owns_account", "持有账户", frozenset({"suspect"}),
                 frozenset({"account"}), True, {"in_amt": "sum", "out_amt": "sum"},
                 True, "violet"),
        EdgeKind("binds_phone", "账户绑定手机", frozenset({"account"}),
                 frozenset({"phone"}), True, {}, False, "cyan"),
        EdgeKind("account_card", "账户的银行卡", frozenset({"account"}),
                 frozenset({"card"}), True, {}, True, "cyan"),
        EdgeKind("transfers", "转账", frozenset({"account"}), frozenset({"account"}),
                 True, {"amt": "sum", "cnt": "sum", "first_t": "min", "last_t": "max"},
                 True, "rose", ("amt", "元")),
        EdgeKind("involved_case", "涉案",
                 frozenset({"suspect", "victim", "account", "device"}),
                 frozenset({"case"}), True, {}, True, "green"),
        # 类型是**案件的属性**，不是一层新的实体：`advances_depth=False`，⛔ 不消耗跳数。
        EdgeKind("case_of_type", "案件类型", frozenset({"case"}),
                 frozenset({"case_type"}), True, {}, False, "indigo"),
        EdgeKind("same_case", "同案关系", frozenset({"suspect"}),
                 frozenset({"suspect"}), False, {"confidence": "max"}, True, "amber"),
        EdgeKind("reports", "报案", frozenset({"victim"}), frozenset({"case"}),
                 True, {}, True, "amber"),
        EdgeKind("frozen", "冻结", frozenset({"account", "card"}),
                 frozenset({"case"}), True, {"amt": "sum", "last_t": "max"},
                 True, "rose", ("amt", "元")),
        EdgeKind("uses_device", "使用设备", frozenset({"suspect"}),
                 frozenset({"device"}), True, {}, True, "slate"),
        EdgeKind("shares_account", "共用账户", frozenset({"suspect", "account"}),
                 frozenset({"suspect", "account"}), False,
                 {"cnt": "sum", "cases": "sum"}, True, "violet"),
        EdgeKind("shares_phone", "共用号码", frozenset({"suspect", "victim"}),
                 frozenset({"suspect", "victim"}), False, {"cnt": "sum"}, True, "blue"),
        EdgeKind("shares_device", "共用设备", frozenset({"suspect"}),
                 frozenset({"suspect"}), False, {"cnt": "sum"}, True, "slate"),
    ),
    primary_tables=(
        "case_info", "case_call_record", "case_transfer_chain", "case_bank_card",
        "case_freeze_record", "case_suspect_relation", "case_device",
        "case_report", "case_type_dict", "sys_user",
    ),
    dict_bindings=(
        ("case_info", "case_type", "case_type_dict", "type_code"),
    ),
    # 🔴 标签阈值是**平台口径**（租户只能开/关，⛔ 不能改）；口径说明随标签一起下发，
    #    免得界面上出现一个没人说得清的数字。演示库实测（`scripts/seed_demo_case_rings.py`）：
    #    「大额资金流入」存量数据本身就有命中（单笔大额转账），另外三条才是团伙专属信号。
    label_rules=(
        LabelRule(
            key="high_freq_call", label="高频通话", node_type="phone",
            threshold=50, unit="次",
            sql="""SELECT phone AS node_value, SUM(n) AS metric_value FROM (
                SELECT caller_phone AS phone, COUNT(*) AS n FROM case_call_record
                 WHERE caller_phone IN ({nodes}) GROUP BY caller_phone
                UNION ALL
                SELECT callee_phone AS phone, COUNT(*) AS n FROM case_call_record
                 WHERE callee_phone IN ({nodes}) GROUP BY callee_phone) t
                GROUP BY phone""",
            note="同一号码的主叫 + 被叫合计 ≥50 次"),
        LabelRule(
            key="big_inflow", label="大额资金流入", node_type="account",
            threshold=300000, unit="元",
            sql="""SELECT receive_account AS node_value,
                    SUM(transfer_money) AS metric_value FROM case_fund_flow
                    WHERE receive_account IN ({nodes}) GROUP BY receive_account""",
            note="累计入账 ≥30 万元（⚠️ 单笔大额转账也会命中，不专指团伙）"),
        LabelRule(
            key="night_active", label="夜间活跃", node_type="account",
            threshold=3, unit="笔",
            sql="""SELECT receive_account AS node_value, COUNT(*) AS metric_value
                    FROM case_fund_flow WHERE receive_account IN ({nodes})
                     AND ({night}) GROUP BY receive_account""",
            note="22:00–05:59 的入账 ≥3 笔"),
        LabelRule(
            key="fund_aggregation", label="资金归集", node_type="account",
            threshold=3, unit="个",
            sql="""SELECT receive_account AS node_value,
                    COUNT(DISTINCT pay_account) AS metric_value
                    FROM case_fund_flow WHERE receive_account IN ({nodes})
                    GROUP BY receive_account""",
            note="同一账户收到 ≥3 个不同付款方的转账"),
    ),
    # 🔴 实体归一（E7）：只读**本次图里出现的节点**（IN 分批），⛔ 不扫全表。
    #    受害人表没有出生日期 ⇒ `name_birth` 规则对受害人对记「不适用」
    #    （⚠️ 不适用 ≠ 不相等，不能被当成反证）。
    merge_rules=(
        MergeRule("id_card", "证件号相同", ("id_card",),
                  "两侧证件号归一后完全一致"),
        MergeRule("phone", "号码相同", ("phone",),
                  "两侧手机号有交集（号码列是逗号拼接的多值）"),
        MergeRule("name_birth", "姓名 + 出生日期相同", ("name", "birth"),
                  "两侧姓名与出生日期都一致（证件号缺失时的兜底）"),
    ),
    merge_sources=(
        MergeSource("suspect", ("name", "id_card", "phone", "birth"), """SELECT
                suspect_id AS node_id, name, id_card, phone, birth
                FROM case_suspect WHERE delete_mark = 0 AND suspect_id IN ({ids})"""),
        MergeSource("victim", ("name", "id_card", "phone"), """SELECT
                victim_id AS node_id, name, id_card, phone
                FROM case_victim WHERE delete_mark = 0 AND victim_id IN ({ids})"""),
    ),
    notes="表名为演示库口径；换成客户自己的公安库时缺表只是提示，不影响研判。",
)


#: 已注册的领域包。新增领域 = 同目录加一个 `*_pack.py` + 在包 `__init__.py` 里登记一行
#: （⛔ 别在本模块里 import 包文件：`finance_pack` 反过来要 import 本模块的类 ⇒ 成环）。
DOMAIN_PACKS: dict[str, DomainPack] = {DEFAULT_PACK.pack_id: DEFAULT_PACK}


def register_pack(pack: DomainPack) -> DomainPack:
    """登记一个新领域的包。重复 id ⇒ `ValueError`（⛔ 静默覆盖）。

    🔴 id 撞车的后果是「装了 A 领域实际用的是 B 领域的口径」，且**不会报错**。
    """
    if not pack.pack_id:
        raise ValueError("领域包必须有 pack_id")
    if pack.pack_id in DOMAIN_PACKS:
        raise ValueError(f"领域包 id 重复：{pack.pack_id}")
    if not pack.nodes or not pack.edges:
        raise ValueError(f"领域包 {pack.pack_id} 的节点/关系不能为空")
    keys = [n.key for n in pack.nodes]
    if len(keys) != len(set(keys)):
        raise ValueError(f"领域包 {pack.pack_id} 的节点类型有重复")
    keys = [e.key for e in pack.edges]
    if len(keys) != len(set(keys)):
        raise ValueError(f"领域包 {pack.pack_id} 的关系类型有重复")
    DOMAIN_PACKS[pack.pack_id] = pack
    return pack


def pack_ids() -> tuple[str, ...]:
    return tuple(DOMAIN_PACKS)


def get_pack(pack_id: str | None) -> DomainPack:
    """按 id 取包；缺省 / 未知 ⇒ **默认包**（+ 未知时 warning）。⛔ 不返回空包。"""
    pid = str(pack_id or "").strip()
    if not pid:
        return DEFAULT_PACK
    pack = DOMAIN_PACKS.get(pid)
    if pack is None:
        logger.warning("研判图谱：未知领域包 %r，回落默认包 %r", pid, DEFAULT_PACK.pack_id)
        return DEFAULT_PACK
    return pack


def merge_pack(base: DomainPack, *, nodes=(), edges=(), pack_id: str = "",
               label: str = "", version: str = "") -> DomainPack:
    """在 `base` 上按 key **逐条覆盖/追加**，返回新包（⛔ 不改 `base`）。

    覆盖按 key 全量替换（不是字段合并）：一条关系的端点/属性是整体口径，
    只改一半会得到「声明与合并规则不一致」的半截词表。
    """
    def _overlay(old, new):
        out = list(old)
        index = {item.key: i for i, item in enumerate(out)}
        for item in new:
            if item.key in index:
                out[index[item.key]] = item
            else:
                index[item.key] = len(out)
                out.append(item)
        return tuple(out)

    return replace(
        base, nodes=_overlay(base.nodes, nodes), edges=_overlay(base.edges, edges),
        pack_id=pack_id or base.pack_id, label=label or base.label,
        version=version or base.version)


def tenant_pack_override(tenant_id: str | None) -> str:
    """库里**显式**配的领域包 id；没配 / 读失败 ⇒ `""`。

    🔴 与 `resolve_pack_id` 的差别正是「**没配**」与「显式配成默认包」：后者是
    管理员创建空间时选过行业，研判入口要据此**直接进壳**；前者该看行业选择页。
    两者都返回 `public-security` 的话，boot.js 只能猜 —— 猜错的方向是把一个
    从没选过行业的空间当成公安空间，人再也找不到换行业的地方。
    """
    if not tenant_id:
        return ""
    try:
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel

        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            cfg = (row.config or {}) if row is not None else {}
        finally:
            session.close()
        block = cfg.get("entity_graph")
        if isinstance(block, dict):
            return str(block.get("pack") or "").strip()
    except Exception as e:  # noqa: BLE001 —— 配置读不到按"没配"处理
        logger.warning("研判图谱：读租户领域包配置失败（tenant=%s）：%s", tenant_id, e)
    return ""


def resolve_pack_id(tenant_id: str | None) -> str:
    """生效包 id：**租户覆盖 → 平台默认 → 默认包**。

    ⚠️ 读失败一律回落平台默认（研判图谱不该因为元库抖动就换一套口径）。
    """
    from ..config import settings

    platform_id = str(getattr(settings, "entity_graph_pack", "") or "").strip()
    if not tenant_id:
        return platform_id or DEFAULT_PACK.pack_id
    pid = tenant_pack_override(tenant_id)
    if pid:
        return pid
    return platform_id or DEFAULT_PACK.pack_id


def resolve_pack(tenant_id: str | None) -> DomainPack:
    return get_pack(resolve_pack_id(tenant_id))


def set_tenant_pack(tenant_id: str, pack_id: str) -> str:
    """写 `Tenant.config["entity_graph"]["pack"]`（**读-改-写**）。

    🔴 只动这一个子键：`config` 里还住着数据源、采集等一堆内容，整块替换
    （`row.config = {"entity_graph": ...}`）会把它们静默抹掉 —— 症状是「改了行业，
    数据源没了」，而接口照样 200。
    🔴 `""` = **删除覆盖**（回落平台默认），⛔ 不是写入空串：空串会让
    `resolve_pack_id` 与 `tenant_pack_override` 对同一个库状态给出两种解释。
    """
    pid = str(pack_id or "").strip()
    from ..models.base import get_meta_session
    from ..models.core import Tenant as TenantModel

    session = get_meta_session()
    try:
        row = session.query(TenantModel).filter(
            TenantModel.tenant_id == tenant_id).first()
        if row is None:
            raise LookupError(f"空间 {tenant_id!r} 不存在")
        cfg = dict(row.config) if row.config else {}
        block = dict(cfg.get("entity_graph") or {})
        if pid:
            block["pack"] = pid
        else:
            block.pop("pack", None)
        if block:
            cfg["entity_graph"] = block
        else:
            cfg.pop("entity_graph", None)
        # 🔴 必须整体赋值：JSON 列的原地修改不被 SQLAlchemy 跟踪（= 静默不落库）
        row.config = cfg
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    logger.info("研判图谱：租户领域包已写入 tenant=%s pack=%r", tenant_id, pid)
    return pid
