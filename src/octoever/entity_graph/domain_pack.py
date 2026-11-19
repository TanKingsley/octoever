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

logger = logging.getLogger(__name__)

__all__ = [
    "ATTR_MODES",
    "DEFAULT_PACK",
    "DOMAIN_PACKS",
    "DomainPack",
    "EdgeKind",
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


def resolve_pack_id(tenant_id: str | None) -> str:
    """生效包 id：**租户覆盖 → 平台默认 → 默认包**。

    ⚠️ 读失败一律回落平台默认（研判图谱不该因为元库抖动就换一套口径）。
    """
    from ..config import settings

    platform_id = str(getattr(settings, "entity_graph_pack", "") or "").strip()
    if not tenant_id:
        return platform_id or DEFAULT_PACK.pack_id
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
            tenant_id_ = str(block.get("pack") or "").strip()
            if tenant_id_:
                return tenant_id_
    except Exception as e:  # noqa: BLE001 —— 配置读不到按平台默认继续
        logger.warning("研判图谱：读租户领域包配置失败，回落平台默认（tenant=%s）：%s",
                       tenant_id, e)
    return platform_id or DEFAULT_PACK.pack_id


def resolve_pack(tenant_id: str | None) -> DomainPack:
    return get_pack(resolve_pack_id(tenant_id))
