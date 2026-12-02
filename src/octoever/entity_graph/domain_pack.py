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

import hashlib
import json
import logging
from dataclasses import dataclass, field, replace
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
    "ScenarioSpec",
    "SimilaritySpec",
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


# ---------------------------------------------------------------- 相似度口径


@dataclass(frozen=True)
class ScenarioSpec:
    """子类型/场景策略：只覆盖**权重**，不新增打分函数（结构差异仍进函数库）。

    匹配顺序（taxonomy 优先，旧码表兜底）：
    `taxonomy_ids`（精确叶）→ `behavior_keys`（行为叶）→ `levels`（层级）
    → `scene_types` → `case_types`；都不命中 ⇒ 默认包权重。
    前一档命中后⛔ 再往下匹配 —— 场景包应只覆盖差异，不靠多档叠加。

    `taxonomy_*` 字段依赖 `similarity_run` 从 approved 治理行附加的
    `taxonomy_id / behavior_key / taxonomy_level`；缺失时自然落到旧码表匹配。
    `action_weight` 是 v6 场景旋钮；`weights` 留给整组覆盖。

    🆕 P2：`extends` 指向父场景 id，只覆盖差异（权重/action 缺失则向上继承）；
    最终仍回落到**行业包默认** `SimilaritySpec.weights`。环引用按已访问集截断，
    ⛔ 递归爆栈。
    """

    id: str
    label: str
    #: 父场景 id；空串 = 直接继承行业包默认参数。
    extends: str = ""
    #: 🆕 P2：按 taxonomy 精确叶节点匹配（稳定 node_id）。
    taxonomy_ids: tuple[str, ...] = ()
    #: 🆕 P2：按行为归一键匹配（跨刑事/行政同叶共享）。
    behavior_keys: tuple[str, ...] = ()
    #: 🆕 P2：按 taxonomy 层级匹配（1~4）；⛔ 不拿父节点猜 key。
    levels: tuple[int, ...] = ()
    scene_types: tuple[int, ...] = ()
    case_types: tuple[int, ...] = ()
    action_weight: float | None = None
    weights: dict[str, float] | None = None
    #: 🆕 场景级门控/阈值：None/空 = 沿用行业包默认。电诈可放宽时空或关空间门。
    max_days: int | None = None
    max_space_km: float | None = None
    space_mode: str = ""
    eps_bigram: float | None = None
    eps_embedding: float | None = None
    #: 🆕 场景级文本否决阈值；None = 用全局 `text_guard_min`。
    #: 盗窃类模板文本区分度低，可按场景放宽；⛔ 一个阈值通吃所有场景。
    text_guard_min: float | None = None


@dataclass(frozen=True)
class SimilaritySpec:
    """串并案**传统基线**的维度权重与聚类阈值（S2）。

    🔴 权重是**平台口径**，不是租户可改的滑块；租户只能开/关这条能力。
    这里只声明参数，打分与聚类在 `similarity.py` / `dbscan.py`，⛔ 不反向依赖本模块。
    """

    #: 口径版本。`v1` = 传统四维基线（**历史快照逐字节兼容**）。
    #: 🔴 加维或改权重口径 ⇒ 必须升版本，否则 `latest_similarity` 会把两份不同口径的
    #: 结果当同一件事画出来（界面只看到「簇变了」，看不到「口径变了」）。
    version: str = "v1"
    #: 本 spec 参与打分的维度。缺省四维；加维时在这里声明，`weights` 必须同键集。
    #: ⚠️ 维度名必须与 `similarity.py` 的打分函数一一对应（缺 ⇒ 构造即报错）。
    dimensions: tuple[str, ...] = ("time", "space", "method", "text")
    #: 顺序即前端展示顺序（同时也是 `weights` 键集）；和必须 >0（`similarity.py` 会归一）。
    weights: dict[str, float] = field(default_factory=lambda: {
        "time": 0.25, "space": 0.15, "method": 0.25, "text": 0.35,
    })
    #: 边置信度 = α·传统相似度 + (1-α)·LLM 判定；S2 没有 LLM，暂不消费。
    alpha: float = 0.6
    #: 相似度阈值：低于它的边不进入候选图。
    #: ⚠️ 0.70 是**在合成演示集（S1 58 起 + S1b 10 起）的 bigram 上扫出来的**，
    #: 不是真实数据标定。真实辖区必须用历史已确认串并案重扫（误并比漏并贵）。
    #: 🔴 保留给旧调用方/离线脚本；线上按文本模式走 `eps_for()`。
    eps: float = 0.70
    #: 🆕 v4：按文本模式标定的阈值。embedding 与 bigram 的分数分布不同，
    #: ⛔ 一个值通吃 —— 实测 58 起 v3 七维：
    #:   embedding 正样本最低 .852、硬负例最高 .7545 ⇒ .80 两侧各留 ~.05；
    #:   .76 是最小可分开值，.85 只剩 .002 余量（分布一漂就漏正样本）。
    eps_bigram: float = 0.70
    eps_embedding: float = 0.80

    def eps_for(self, text_mode: str) -> float:
        """按实际文本模式取阈值；未知模式按 bigram（保守、不漏正样本）。"""
        return self.eps_embedding if str(text_mode) == "embedding" else self.eps_bigram
    #: DBSCAN 最小点数（**含自身**）：2 = 有一条边即可成核。
    min_pts: int = 2
    #: 时间硬门（天）：超过它不比较。演化边上限是 180 天，这里同口径。
    max_days: int = 180
    #: 空间硬门（km）：**仅当两侧都有经纬度时生效**；否则降级回「同区县」。
    #: 演示库坐标是按区县/街道确定性合成的，默认 3km ≈ 同辖区。
    max_space_km: float = 3.0
    #: 空间硬门模式：`radius`（默认，有坐标按公里、缺坐标回落同区县）/
    #: `district`（只按区县，忽略坐标）/ `off`（不做空间门）。
    #: 运行时由空间级配置覆盖（`investigation_gate`）；包默认逐字节不变。
    space_mode: str = "radius"
    #: 类型门模式：`same_raw`（默认，保持 v6 精确匹配）/ `same_leaf` /
    #: `same_subcategory` / `same_category` / `same_domain` / `any`。
    #: 需要案件带 taxonomy 字段（`taxonomy_path` / `behavior_key`），由
    #: `similarity_run` 从 approved 治理行附加；缺映射 ⇒ 回退 exact。
    type_gate_mode: str = "same_raw"
    #: `transition` 模式的有向转换表：`{from_behavior_key: (to_behavior_key, ...)}`。
    #: 运行时由空间级配置覆盖；⛔ 从 taxonomy 父子关系自动推导。
    transitions: dict[str, tuple[str, ...]] = field(default_factory=dict)
    #: 🆕 v7：参与维不足门槛时是否判为不可比（默认关 ⇒ v6 行为不变）。
    #: ⛔ 在 v6 四维/八维包上打开 —— 会静默丢掉缺数据对子。
    enforce_min_coverage: bool = False
    #: 🆕 逃生通道（默认关）：共享强标识 ⇒ 豁免时间/空间，保留类型门。
    #: 标识必须是**租户内哈希**，⛔ 原号码/卡号进特征字典。
    escape_enabled: bool = False
    #: 逃生标识 → 要归零的维度/槽位（避免同一证据算两遍）：
    #: 如 `{"phone": "actor", "card": "property"}`。键必须与案件
    #: `identifiers` 字典的键一致；空表 ⇒ 逃生关闭语义（不豁免）。
    escape_identifiers: dict[str, str] = field(default_factory=dict)
    #: 标识取数来源：`(kind, table, column)`。按 `case_id IN (...)` 分批查，
    #: 值在内存里做**租户内哈希**后才进案件特征；⛔ 原值回传/落快照。
    case_identifier_sources: tuple[tuple[str, str, str], ...] = ()
    #: 每起案件最多保留多少条候选边；⛔ None = 不裁，1k 演示库会变成稠密图。
    max_pairs_per_case: int | None = 5
    # ---- S5 取数来源（只声明形状，⛔ 不是可查范围）----
    #: 案件表名。空串 ⇒ 本领域包**不支持**案件相似度（`done.similarity` 报 `no_source`）。
    #: 能不能查仍由 ACL 后的 schema 白名单决定（`gates.run_step` 的闸），这里只声明意图。
    case_table: str = ""
    #: 逻辑字段 → 物理列。只认这里列出的列；某列被 ACL 裁掉 / 表里没有 ⇒ 该字段为
    #: 空值或整块降级，⛔ 用默认值补（`case_id` / `happen_time` 缺任一 ⇒ 不跑）。
    #: 逻辑键与 `similarity_features.extract_features` 认的名字一致
    #: （`case_id` / `case_type` / `crime_address` / `happen_time` / `amount` / `text` …）。
    case_columns: dict[str, str] = field(default_factory=dict)
    #: 文本 SQL 表达式（可含子查询）。为空 ⇒ 用 `case_columns["text"]` 指向的列。
    #: 🔴 引用的表必须列在 `case_text_tables`：任一张不在 ACL 白名单里就改用回
    #: `case_columns["text"]` 的普通列 —— ⛔ 让整块取数因为副表不可见而失败。
    case_text_sql: str = ""
    #: 文本来源三态（`report` / `victim` / `case_summary`），与 `case_text_sql` 同批取。
    #: 🔴 成员明细的「概要」只认真实原文；来源是 `case_summary`（同类型一句模板）时
    #: 摘要必须留空，⛔ 把类型模板冒充成这一起案件的概要。
    case_text_source_sql: str = ""
    case_text_tables: tuple[str, ...] = ()
    #: 🆕 v3（B1b）画像取数表达式，每项形如 `expr AS logical`（logical 与
    #: `similarity_features.extract_features` 认的名字一致：`victim_age` /
    #: `victim_gender` …）。引用的表必须列在 `case_profile_tables`：任一张不在
    #: ACL 白名单里 ⇒ **整块画像特征缺席**（`target` / `actor` 按覆盖率判 absent），
    #: ⛔ 缺一段补一段（补出来的画像相似是假的）。
    case_profile_sql: tuple[str, ...] = ()
    case_profile_tables: tuple[str, ...] = ()
    #: 🆕 v3（B1b）角色集合来源（按 `case_id IN (...)` 分批二次查询）：
    #: 表名 + 逻辑列映射。空串 / 表不可见 ⇒ `actor` 子维 absent
    #: （角色权重 0.6，覆盖不足 50% 就整维不算；⛔ 只拿人数档冒充团伙结构）。
    case_role_table: str = ""
    case_role_columns: dict[str, str] = field(default_factory=lambda: {
        "case_id": "case_id", "role": "suspect_role",
    })
    #: 🆕 v6 子类型/场景策略包（按 `scene_type` / `case_type` 选 action 权重）。
    #: 空 = 所有案件用同一套 `weights`（v5 行为）。
    scenarios: tuple[ScenarioSpec, ...] = ()

    def fingerprint(self) -> str:
        """口径指纹：`version + dimensions + weights + eps + min_pts + 场景包`。

        🔴 只覆盖**口径**，不含 `max_days/space_mode/type_gate_mode/transitions`
        这类租户运行时门控 —— 改时间窗不该被误报成「同版本口径漂移」。
        同 `version` 指纹不同 ⇒ 必须升版本（`similarity_mine` 落快照时校验）。
        """
        body = {
            "version": self.version,
            "dimensions": list(self.dimensions),
            "weights": {k: float(self.weights[k]) for k in sorted(self.weights)},
            "eps": float(self.eps),
            "eps_bigram": float(self.eps_bigram),
            "eps_embedding": float(self.eps_embedding),
            "min_pts": int(self.min_pts),
            "enforce_min_coverage": bool(self.enforce_min_coverage),
            "scenarios": [{
                "id": s.id,
                "extends": s.extends,
                "taxonomy_ids": list(s.taxonomy_ids),
                "behavior_keys": list(s.behavior_keys),
                "levels": list(s.levels),
                "scene_types": list(s.scene_types),
                "case_types": list(s.case_types),
                "action_weight": s.action_weight,
                "weights": ({k: float(v) for k, v in sorted(s.weights.items())}
                            if s.weights else None),
                "text_guard_min": s.text_guard_min,
            } for s in self.scenarios],
        }
        raw = json.dumps(body, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":"))
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def scenario_for(self, case: dict) -> ScenarioSpec | None:
        """按 taxonomy 精确叶 → 行为键 → 层级 → scene_type → case_type 匹配。

        匹配顺序按**档位**走，不按场景声明顺序混排：否则先声明的旧 `scene_type`
        包会抢在精确 taxonomy 包前面，场景权重静默用错。
        """
        tax_id = str(case.get("taxonomy_id") or "").strip()
        behavior = str(case.get("behavior_key") or "").strip()
        try:
            level = int(case.get("taxonomy_level") or 0)
        except (TypeError, ValueError):
            level = 0
        if tax_id:
            for scenario in self.scenarios:
                if tax_id in scenario.taxonomy_ids:
                    return scenario
        if behavior:
            for scenario in self.scenarios:
                if behavior in scenario.behavior_keys:
                    return scenario
        if level:
            for scenario in self.scenarios:
                if level in scenario.levels:
                    return scenario
        scene = case.get("scene_type")
        ctype = case.get("case_type")
        for scenario in self.scenarios:
            if scene is not None and int(scene) in scenario.scene_types:
                return scenario
            if ctype is not None and int(ctype) in scenario.case_types:
                return scenario
        return None

    def scenario_key(self, case: dict) -> str:
        scenario = self.scenario_for(case)
        return scenario.id if scenario else "default"

    def _scenario_chain(self, scenario: ScenarioSpec) -> list[ScenarioSpec]:
        """场景 → 父场景 → …；环引用在重复 id 处截断（⛔ 无限循环）。"""
        by_id = {item.id: item for item in self.scenarios}
        chain: list[ScenarioSpec] = []
        seen: set[str] = set()
        current: ScenarioSpec | None = scenario
        while current is not None and current.id not in seen:
            seen.add(current.id)
            chain.append(current)
            current = by_id.get(current.extends) if current.extends else None
        return chain

    def weights_for(self, case: dict) -> dict[str, float]:
        """当前案件的权重：子场景 → 父场景 → 行业包默认，逐层继承差异。

        整组 `weights` 命中即返回；否则取链上最近一个 `action_weight`，
        在**行业包默认**上做等比缩放（与 v6 行为一致）。
        """
        scenario = self.scenario_for(case)
        chain = self._scenario_chain(scenario) if scenario is not None else []
        for node in chain:
            if node.weights:
                return dict(node.weights)
        base = dict(self.weights)
        action_weight = None
        for node in chain:
            if node.action_weight is not None:
                action_weight = node.action_weight
                break
        if action_weight is not None and "action" in base:
            weight = max(0.0, min(1.0, float(action_weight)))
            others = {k: v for k, v in base.items() if k != "action"}
            total = sum(others.values())
            if total > 0:
                rest = 1.0 - weight
                base = {k: v / total * rest for k, v in others.items()}
                base["action"] = weight
        return base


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
    #: 串并案传统基线的权重/阈值（S2）。`None` ⇒ 用 `SimilaritySpec()` 默认值。
    #: 🔴 与 `label_rules` 同一条纪律：平台口径，租户只能整体开关。
    similarity: SimilaritySpec | None = None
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
    # 🔴 S5 取数来源：文本优先取报案正文（`case_report`），其次受害人描述，最后
    #    才用 `case_summary` —— 与 S2 离线评估同一条 COALESCE 口径，否则线上与
    #    评测看到的「文本相似度」不是一个东西。副表被 ACL 裁掉时自动退回 `case_summary`。
    similarity=SimilaritySpec(
        # 🆕 v3：画像拆 `target` / `actor` 两个子维（B1b）。v2 五维权重等比缩放 0.8
        #    ⇒ 旧维之间的**相对**口径不动，分数变化只归因于新增的两个子维。
        # 🔴 画像两维合计 0.20 ⇒ 其它维全 0 时画像满分也只有 0.20 < eps(0.70)：
        #    「专挑老人」是线索不是并案理由（设计稿 §B1b 硬护栏）。
        # 🔴 加维/改权重/改 eps 必须升 `version`：台账靠它区分「簇变了」与「口径变了」。
        # v4：eps 按文本模式标定（bigram .70 / embedding .80）。
        # v5：加 `action` 动作指纹维。
        # v6：action 默认 .18（通用集 1.0），`copycat` 子类型（scene_type=9）
        #     覆盖为 .20（硬集 1.0）——单一全局权重在两组不可兼得。
        version="v6.1",
        eps=0.70,
        eps_bigram=0.70,
        eps_embedding=0.80,
        dimensions=("time", "space", "method", "text", "amount",
                    "target", "actor", "action"),
        weights={
            "time": 0.1476, "space": 0.08856, "method": 0.1476,
            "text": 0.20664, "amount": 0.0656, "target": 0.0984,
            "actor": 0.0656, "action": 0.18,
        },
        scenarios=(
            ScenarioSpec(id="copycat", label="同家族 copycat",
                         scene_types=(9,), action_weight=0.20),
            # 🆕 电信网络诈骗是**远程接触**：空间距离没有判别力，硬门关闭、
            # 空间权重 0；时空让位给手法/动作/文本/人员结构。这是领域事实，
            # ⛔ 不暴露成租户可调参数。时间窗仍按包默认（180 天）。
            ScenarioSpec(
                id="telecom_fraud", label="电信网络诈骗",
                case_types=(1, 2, 3, 4, 5, 6, 7, 8, 9, 10),
                space_mode="off",
                # 真实更新后的叙述在 embedding 下大量落在 0.70~0.80；
                # 0.80 只剩 14 对，先以 0.75 保守放宽，待人工抽查后再调。
                eps_embedding=0.75,
                weights={"time": 0.08, "space": 0.0, "method": 0.20,
                         "text": 0.22, "amount": 0.06, "target": 0.10,
                         "actor": 0.14, "action": 0.20},
            ),
        ),
        case_table="case_info",
        case_columns={
            "case_id": "case_id", "case_type": "case_type",
            "crime_address": "crime_address", "happen_time": "happen_time",
            "amount": "total_loss_money", "text": "case_summary",
            # 🆕 v3 画像侧的两列（`case_info` 自有列，缺列 ⇒ 该特征不可用）
            "victim_count": "victim_count", "suspect_count": "suspect_count",
            # 🆕 v6 子类型/场景键（缺列 ⇒ None，回落默认权重）
            "scene_type": "scene_type",
        },
        case_text_sql="""COALESCE(
            (SELECT r.report_content FROM case_report r
              WHERE r.case_id = c.case_id AND r.delete_mark = 0
              ORDER BY r.report_id LIMIT 1),
            (SELECT v.victim_desc FROM case_victim v
              WHERE v.case_id = c.case_id AND v.delete_mark = 0
              ORDER BY v.victim_id LIMIT 1),
            c.case_summary)""",
        # 🔴 与上面同一套 CASE 顺序：成员概要据此判断“这段文本是不是类型模板”。
        case_text_source_sql="""CASE
            WHEN EXISTS (SELECT 1 FROM case_report r
                          WHERE r.case_id = c.case_id AND r.delete_mark = 0
                            AND r.report_content IS NOT NULL AND r.report_content <> '')
              THEN 'report'
            WHEN EXISTS (SELECT 1 FROM case_victim v
                          WHERE v.case_id = c.case_id AND v.delete_mark = 0
                            AND v.victim_desc IS NOT NULL AND v.victim_desc <> '')
              THEN 'victim'
            WHEN c.case_summary IS NOT NULL AND c.case_summary <> ''
              THEN 'case_summary'
            ELSE ''
          END""",
        case_text_tables=("case_report", "case_victim"),
        # 🆕 逃生通道标识：只取脱敏列，再在内存里做租户内哈希。
        case_identifier_sources=(
            ("phone", "case_account", "register_phone"),
            ("account", "case_account", "account_no"),
            ("card", "case_bank_card", "card_no"),
            ("device", "case_device", "imei"),
        ),
        escape_identifiers={"phone": "actor", "account": "actor",
                            "device": "actor", "card": "property"},
        # 🆕 v3：受害人年龄/性别在副表 ⇒ 子查询取出；表不可见 ⇒ 整块画像缺席。
        case_profile_sql=(
            """(SELECT MAX(v.age) FROM case_victim v
                 WHERE v.case_id = c.case_id AND v.delete_mark = 0)
                 AS victim_age""",
            """(SELECT MAX(v.gender) FROM case_victim v
                 WHERE v.case_id = c.case_id AND v.delete_mark = 0)
                 AS victim_gender""",
        ),
        case_profile_tables=("case_victim",),
        # 🆕 v3：角色集合由第二次查询（`case_id IN (...)`）补齐；表不可见 ⇒ actor absent。
        case_role_table="case_suspect",
        case_role_columns={
            "case_id": "case_id", "role": "suspect_role",
            # v7 人员槽：单案可算的个体字段。客户库缺哪列 ⇒ 该子信号缺席，
            # ⛔ 因为映射里写了就假设一定有值。
            "birth": "birth", "gender": "gender",
            "prior_record": "prior_record", "native_place": "native_place",
            "occupation": "occupation", "industry": "industry",
            "work_status": "work_status", "family_status": "family_status",
        },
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
