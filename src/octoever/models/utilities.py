"""
Utility tables — audit log, favorites, shares, boards, approvals, docs, annotations.
"""

import logging
from datetime import datetime

from sqlalchemy import (Boolean, DateTime, Float, ForeignKey, Index, Integer,
                        JSON, String, Text, UniqueConstraint)
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

logger = logging.getLogger(__name__)


class AuditLogEntry(Base):
    __tablename__ = "audit_log"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    timestamp: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    user: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(32), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    ip: Mapped[str] = mapped_column(String(45), default="")
    # ② P1：发起这次操作的 API Key id（JWT / 匿名请求为空串）。
    # 🔴 **可空 + 默认空串，不回填**：存量行的「谁在调用」这个信息本来就丢了，
    # 编一个 id 进去比空着更糟 —— 聚合时会造出一个不存在的集成方。
    # 宽度对齐 `ApiKey.id` 的 String(12)。
    api_key_id: Mapped[str] = mapped_column(String(12), default="")


class Favorite(Base):
    __tablename__ = "favorites"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    group_name: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    insight: Mapped[str] = mapped_column(Text, default="")
    followup_questions: Mapped[list] = mapped_column(JSON, default=list)
    analysis_type: Mapped[str] = mapped_column(String(64), default="")
    published: Mapped[bool] = mapped_column(Boolean, default=False)  # 问题库：发布开关（True 才进业务侧问题库）


class Share(Base):
    __tablename__ = "shares"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    insight: Mapped[str] = mapped_column(Text, default="")
    columns: Mapped[list] = mapped_column(JSON, default=list)
    rows: Mapped[list] = mapped_column(JSON, default=list)
    chart_img: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(16), default="card")  # 'card' 单卡 | 'board' 整板合集
    cards: Mapped[list] = mapped_column(JSON, default=list)        # board 合集：每张卡片的快照
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class FileShare(Base):
    """🆕 2026-11-07 文件分享 —— **匿名只读链接**（sid 即凭证）。

    与 `Share`（NL2SQL 卡片/看板）刻意**不同表**：那张表的列是"一次问答的产物"
    （sql / columns / rows / chart_img），文件分享要存的是"哪一份附件"与它的元数据；
    把附件引用塞进卡片字段会让两个功能的读路径互相污染，而下一次改卡片分享时
    没人会想到文件那条也在读同一列。

    🔴 只存**引用**（租户 / 会话 / 附件 id / 后缀），⛔ 不复制字节：分享页读到的是
    文件**此刻**的内容（用户在「文件」屏就地改过 .md / .xlsx 之后，分享出去的也是改过的）；
    代价是原文件被删 ⇒ 链接 404（`revoke_for_attachment` 会在删除路径上清掉记录，
    剩下的悬挂记录也只会 404，⛔ 不会读出别人的字节 —— 路径由记录自己的四元组拼）。
    """
    __tablename__ = "file_shares"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # 建链接的人（撤销权限只认他；管理员走后台那条另算）
    owner: Mapped[str] = mapped_column(String(64), default="")
    conversation_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    attachment_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    filename: Mapped[str] = mapped_column(String(255), default="")
    ext: Mapped[str] = mapped_column(String(16), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    # 🔴 NULL = 永久。⚠️ 三态：NULL（永久）/ 未来（还没到）/ 过去（已失效）——
    # 判"过期"只能比时间，⛔ 不能把 NULL 当"过期"（那会让永久链接全打不开）。
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class EntityGraphMerge(Base):
    """🆕 2026-11-20 实体归一（E7）—— **人工确认/驳回的留痕**。

    研判图谱只出**候选对**（同一个人被两条数据各记了一次），⛔ 不自动合并节点：
    归一错了比不做更糟。这张表记的是"人看过并做了判断"，**不改变图**。

    🔴 `candidate_id` 是对 (节点对, 规则) 的 sha1（`resolve.candidate_id`），
    跨次运行稳定 —— 同一个候选在下次研判里还能对上这次的决定。
    🔴 唯一键 `(tenant_id, candidate_id)`：同一候选只保留**最新一次**判断，
    撤消 = 删行（`undo`），⛔ 不再追加一条 "undone" 让人去猜哪条有效。
    """
    __tablename__ = "entity_graph_merges"
    __table_args__ = (
        UniqueConstraint("tenant_id", "candidate_id",
                         name="uq_entity_graph_merges_tenant_cand"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    candidate_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rule: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    node_a: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    node_b: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    #: `confirmed`（确认为同一人）| `rejected`（不是同一人）—— 只有这两档。
    decision: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    username: Mapped[str] = mapped_column(String(64), default="")
    note: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class EntityGraphRun(Base):
    """🆕 2026-11-20 研判图谱运行台账（E8）—— 统计 + 步骤摘要。

    🔴 **结果图不落库**：这里只回答运营口径问题（失败率 / 失败档 / 步数 / 耗时），
    ⛔ 不存节点载荷、边、行样本、模型原文（见 `utils/entity_graph_run_store`）。
    🔴 写台账 **fail-soft**（记 warning 继续）：旁路遥测，⛔ 不许把 SSE 流打断。
    """
    __tablename__ = "entity_graph_runs"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    #: 关联一次请求（HTTP 是 `request_id`，agent 工具为空串 ⇒ 不回填假 id）。
    run_id: Mapped[str] = mapped_column(String(64), default="")
    username: Mapped[str] = mapped_column(String(64), default="")
    question: Mapped[str] = mapped_column(String(500), default="")
    datasource_id: Mapped[str] = mapped_column(String(64), default="")
    db_name: Mapped[str] = mapped_column(String(128), default="")
    pack_id: Mapped[str] = mapped_column(String(64), default="")
    #: 写入这条台账时**生效的领域包版本**（驾驶舱按版本分组用；空串 = 老行/未解析）。
    pack_version: Mapped[str] = mapped_column(String(32), default="")
    #: 🆕 预警流三态：这次运行**有没有真的判标签**（`done.labels.evaluated`）。
    #: 🔴 **可空**：老行没有这个信息 ⇒ `NULL` = 未知，⛔ 当成 `False`
    #:    （那会把「升级前的运行」读成「没判标签」）。读面见 `inv_alert_store`。
    labels_evaluated: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, default=None)
    #: 没判标签的原因（`done.labels.skipped[].reason`，多条用「；」拼，截 200）。
    labels_reason: Mapped[str] = mapped_column(String(200), default="")
    #: 🆕 S5 串并相似度三态：**可空** —— `NULL` = 这次没跑（开关关 / 升级前的老行），
    #: ⛔ 当成 `False`（那会把「没跑」读成「跑了但一个簇都没有」）。
    similarity_evaluated: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, default=None)
    #: 本次聚出的簇数 / 读到的案件数（`evaluated=True` 时有效；0 是合法结论）。
    similarity_clusters: Mapped[int] = mapped_column(Integer, default=0)
    similarity_cases: Mapped[int] = mapped_column(Integer, default=0)
    #: 降级原因（`done.similarity.degraded.reason`；空串 = 没降级）。
    similarity_degraded: Mapped[str] = mapped_column(String(32), default="")
    #: 🆕 S5 串并候选簇的**瘦身** JSON（只留簇 id / 成员案件 id / 依据 / 参数）：
    #: 串并屏要能列出上次的真候选簇并就地处置，而结果图本来不落库。
    #: ⛔ 这是「结果图不落库」的**唯一例外**，只存相似簇、不存节点/边/行样本；
    #: 列表端点**不下发**这一列（`_row_dict` 不含它），只有 candidates 端点读。
    #: 空串 = 这次没跑成 / 没开 + 升级前的老行（NULL）。
    similarity_payload: Mapped[str] = mapped_column(
        Text().with_variant(LONGTEXT, "mysql"), default="")
    #: 🆕 A9 来源：`manual`（人点的 / 对话里调的）/ `schedule`（定时计划）。
    trigger: Mapped[str] = mapped_column(String(16), default="manual")
    #: 🆕 A9 计划 id（手工运行 = 空串）。每日上限按它数今天的台账行。
    plan_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    #: 终止分支（`complete` / `max_steps` / `budget` / `model_error` …）。
    termination: Mapped[str] = mapped_column(String(32), default="")
    termination_message: Mapped[str] = mapped_column(String(255), default="")
    #: E4 单主因；`""` = 这轮不是失败（⛔ 别补 "ok" 档）。
    primary_cause: Mapped[str] = mapped_column(String(32), default="")
    #: 归因分布 JSON（`{exec_error: 2, ...}`），供按档聚合。
    failure_counts: Mapped[str] = mapped_column(Text, default="")
    failed_steps: Mapped[int] = mapped_column(Integer, default=0)
    denied_steps: Mapped[int] = mapped_column(Integer, default=0)
    empty_steps: Mapped[int] = mapped_column(Integer, default=0)
    steps_used: Mapped[int] = mapped_column(Integer, default=0)
    steps_total: Mapped[int] = mapped_column(Integer, default=0)
    steps_dropped: Mapped[int] = mapped_column(Integer, default=0)
    nodes: Mapped[int] = mapped_column(Integer, default=0)
    edges: Mapped[int] = mapped_column(Integer, default=0)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    llm_ms: Mapped[int] = mapped_column(Integer, default=0)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    prompt_version: Mapped[str] = mapped_column(String(16), default="")
    #: 逐步骤摘要 JSON（step_id/purpose/state/row_count/elapsed_ms/llm_ms/truncated）。
    steps_summary: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=None, index=True)


class EntityGraphSimilaritySnapshot(Base):
    """🆕 2026-11-29 **全库串并挖掘**的结果快照 —— 与研判运行台账**分表**。

    ## 为什么不分到 `entity_graph_runs`

    挖掘是「没有线索、定期扫全库」的独立任务：不建图、不调模型、没有起始实体。
    把它写成台账行会让驾驶舱的**运行数 / 步数 / 失败率**三个分母一起变味
    （一条 0 步的"运行"会拉低平均步数、混进失败率统计），而那三个口径是驾驶舱
    和预警流共用的。⇒ 单独一张表，只服务串并屏。

    ## 三态，与 `done.similarity` 一一对应

    - `evaluated=True` + `payload`：真算出候选簇（`clusters=[]` 合法）；
    - `evaluated=False` + `degraded`：跑了没成（表不可见 / 超上限 / 闸门拒…）；
    - 没有行：**从没挖过**（⛔ 与「挖过、0 组」不是一回事）。

    🔴 `payload` 只存瘦身版（与台账的 `similarity_payload` 同一口径，
    `trim_similarity_payload`），⛔ 节点/边/行样本。列类型 `LONGTEXT`
    （MySQL `TEXT` 只 64KB，簇多时**静默截断**成坏 JSON）。
    """
    __tablename__ = "entity_graph_similarity_snapshots"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=None, index=True)
    #: 触发这次挖掘的身份（创建者 / 点「立即挖掘」的人）；离场后任务停用。
    run_by: Mapped[str] = mapped_column(String(64), default="")
    #: `mine`（定时）/ `manual`（立即挖掘一次）。⛔ 不复用台账的 `schedule` 字样。
    trigger: Mapped[str] = mapped_column(String(16), default="mine")
    #: **可空**：`NULL` = 升级前的老行（本表新建，正常不会出现）。
    evaluated: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, default=None)
    #: 降级原因码（`degraded.reason`）；空串 = 没降级。
    degraded: Mapped[str] = mapped_column(String(32), default="")
    case_count: Mapped[int] = mapped_column(Integer, default=0)
    #: 瘦身候选簇 JSON；只有 `evaluated=True` 才写，降级行留 `NULL`。
    payload: Mapped[str | None] = mapped_column(
        Text().with_variant(LONGTEXT, "mysql"), nullable=True)


class EntityGraphClusterDecision(Base):
    """🆕 2026-11-22 串并案处置（专题屏）—— 人工「确认并案 / 排除」的留痕。

    🔴 **不落图**：这里只记「哪个簇、谁、判了什么」；簇本身每次运行由 E6 重算。
    🔴 簇 id = `sha1(成员节点 id 排序)`（`entity_graph/cluster.py::_cluster_id`）⇒
       成员集合不变时跨次运行 id 稳定，上一轮的处置下一轮还能对上。
    🔴 唯一键 `(tenant_id, cluster_id)`：同簇覆盖；「转待核」= 删行（⛔ 不写 pending）。
    """

    __tablename__ = "entity_graph_cluster_decisions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "cluster_id",
                         name="uq_eg_cluster_dec_tenant_cluster"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    cluster_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    #: `confirmed`（确认并案）| `excluded`（排除）—— 只有这两档。
    decision: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    username: Mapped[str] = mapped_column(String(64), default="")
    note: Mapped[str] = mapped_column(String(255), default="")
    #: 🆕 S5/S6 簇成员（JSON 数组，**案件 id**）：S6 离线回测靠它把决策还原成标注对。
    #: 🔴 服务端手里没有图 ⇒ **验不了真伪**，只做形状/上限校验（见 `cluster_store`）。
    members: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class EntityGraphCaseKnowledge(Base):
    """🆕 S8a 案例知识条目 —— **元数据索引**，正文真值在 KB 文档里。

    🔴 **不存正文副本**：`summary` / `playbook` 是**入库前**的草稿字段；`active`
    之后真值 = 专用 KB 里那份 Markdown（`doc_id`）。两处都存正文 = 迟早不一致。
    🔴 `source_refs`（簇 id / 案件 id）**只进元数据，⛔ 进可检索文本** ——
    检索不该能按身份证号/案件号把条目召回。
    🔴 去重键 = `sha256(排序后的 case_ids)`，⛔ 用 `cluster_id`：簇 id 只在成员
    完全一样时稳定，用它会重复入库（`case_knowledge.dedupe_key`）。
    🔴 `draft` / `retired` **零召回**：检索面只认 `active`（R4）。
    """

    __tablename__ = "entity_graph_case_knowledge"
    __table_args__ = (
        UniqueConstraint("tenant_id", "dedupe_key",
                         name="uq_eg_case_knowledge_tenant_dedupe"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    #: `cluster` | `case` | `doc` | `manual`（v1 实际只产生 `cluster`）。
    source_kind: Mapped[str] = mapped_column(String(16), default="cluster")
    #: 来源 JSON：`{"cluster_id": "...", "case_ids": [...]}`。⛔ 进检索文本。
    source_refs: Mapped[str] = mapped_column(Text, default="")
    title: Mapped[str] = mapped_column(String(200), default="")
    #: 七维隐性特征键值 JSON（枚举复用 `implicit_features.IMPLICIT_SCHEMA`）。
    tags: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    playbook: Mapped[str] = mapped_column(Text, default="")
    #: 指向专用 KB 里的 Markdown（`active` 后才有；草稿为空串）。
    doc_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    kb_id: Mapped[str] = mapped_column(String(12), default="")
    #: `draft` | `active` | `retired`（只有 `active` 可召回）。
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                        default="draft", index=True)
    dedupe_key: Mapped[str] = mapped_column(String(64), default="", index=True)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    reviewed_by: Mapped[str] = mapped_column(String(64), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class CaseTypeOverride(Base):
    """🆕 单案类型覆盖：raw_code 内部混了不同案件时，按 case_id 纠正。

    🔴 与 `case_type_governance`（按 raw_code）分开：治理表表达“这个码是什么”，
    本表表达“这一起案件实际是什么”。`_attach_taxonomy()` 优先读本表，再回退
    按码映射。
    """
    __tablename__ = "case_type_overrides"
    __table_args__ = (
        UniqueConstraint("tenant_id", "datasource_id", "case_id",
                         name="uq_ct_override_tenant_ds_case"),
        Index("ix_ct_override_list", "tenant_id", "datasource_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    case_id: Mapped[str] = mapped_column(String(64), nullable=False)
    taxonomy_id: Mapped[str] = mapped_column(String(32), default="")
    taxonomy_path: Mapped[str] = mapped_column(String(255), default="")
    taxonomy_level: Mapped[int] = mapped_column(Integer, default=0)
    behavior_key: Mapped[str] = mapped_column(String(128), default="")
    canonical_label: Mapped[str] = mapped_column(String(64), default="")
    linkable: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(16), default="human")
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class CaseTypeGovernance(Base):
    """🆕 B0 类型治理：客户的 raw case_type → 人工/模型提议的 canonical_label。

    🔴 **不是业务表**：只做治理与审计；审计/研判仍读客户原表。
    🔴 唯一键 `(tenant_id, datasource_id, raw_code)`：同一码在不同库可能含义不同。
    🔴 `canonical_label` 非空不代表已生效；**只有 `status=approved` 才参与语义类型组**。
    🔴 `sample_case_ids` 只存 id；⛔ 存正文/PII（样例文本在 scan/propose 时现取现掩码）。
    """
    __tablename__ = "case_type_governance"
    __table_args__ = (
        UniqueConstraint("tenant_id", "datasource_id", "raw_code",
                         name="uq_ct_gov_tenant_ds_code"),
        Index("ix_ct_gov_list", "tenant_id", "datasource_id", "status"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    raw_code: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_name: Mapped[str] = mapped_column(String(128), default="")
    canonical_label: Mapped[str] = mapped_column(String(64), default="")
    group_hint: Mapped[str] = mapped_column(String(64), default="")
    # 🆕 2026-12-01 taxonomy 映射：只有 approved 且 taxonomy_id 非空才参与分层硬门。
    taxonomy_id: Mapped[str] = mapped_column(String(32), default="")
    taxonomy_path: Mapped[str] = mapped_column(String(255), default="")
    taxonomy_level: Mapped[int] = mapped_column(Integer, default=0)
    behavior_key: Mapped[str] = mapped_column(String(128), default="")
    taxonomy_version: Mapped[str] = mapped_column(String(32), default="")
    #: `pending` | `approved` | `ignored` | `merged` | `unknown`
    status: Mapped[str] = mapped_column(String(16), nullable=False,
                                        default="pending", index=True)
    #: `scan` | `llm` | `human` | `import` | `pack`
    source: Mapped[str] = mapped_column(String(16), default="scan")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    case_count: Mapped[int] = mapped_column(Integer, default=0)
    #: JSON 数组（案件 id）；⛔ 正文/PII。
    sample_case_ids: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(String(255), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    updated_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class InvAlert(Base):
    """🆕 2026-11-29 研判**业务预警**（总览「实时预警流」的一行）。

    🔴 **不是**平台告警（`models/alerts.py` 那套是通知投递流水：规则/渠道/历史）。
    这里一行 = 一个「仍被命中」的业务对象（号码 / 账户 / 并案簇），按
    `(tenant_id, dedupe_key)` 去重：重复命中只加 `hits` 与 `last_seen_at`，⛔ 不新建行。

    🔴 **没有等级列**：标签规则是单档（`entity_graph/labels.py`：`value >= threshold`
    才命中，⛔ 不分高/中/低）。界面上 ⛔ 编红/黄/绿三档 —— 那是假的严重度。

    🔴 关闭只由三件事触发：用户 ack、保留期清理、人工把簇排除后**写入跳过**
    （已有行不自动改状态：系统不替人下结论）。**⛔ 不因「本次图里没有这个节点」而关闭**。
    """

    __tablename__ = "inv_alerts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "dedupe_key", name="uq_inv_alerts_dedupe"),
        Index("ix_inv_alerts_feed", "tenant_id", "status", "last_seen_at"),
        Index("ix_inv_alerts_entity", "tenant_id", "entity_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    #: `label`（标签命中）| `cluster`（串并簇）。⛔ 不放失败归因（那是运维口径）。
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    #: 规则 key（`high_freq_call` …）或 `cluster`。
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    #: 写入时的中文名（规则改名后老行不漂）。
    category_label: Mapped[str] = mapped_column(String(64), default="")
    title: Mapped[str] = mapped_column(String(200), default="")
    entity_type: Mapped[str] = mapped_column(String(32), default="")
    #: 号码 / 卡号（簇为空串）。载荷含业务值 ⇒ 读面闸门 ≥ analyst。
    entity_value: Mapped[str] = mapped_column(String(128), default="")
    #: 节点 id（`account:6220…`；簇为 `cluster:<sha1>`）—— 可回跳图谱。
    entity_id: Mapped[str] = mapped_column(String(192), default="")
    #: 簇成员 JSON（≤16 个），label 源为 NULL。
    members: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    member_count: Mapped[int] = mapped_column(Integer, default=0)
    #: 命中值 / 阈值。簇无值 ⇒ **NULL**（⛔ 写 0：0 是一个真实的数）。
    value: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    threshold: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    unit: Mapped[str] = mapped_column(String(16), default="")
    #: sha1(tenant|source|category|entity_id) —— 实体级去重，⛔ 不含运行 id
    #: （否则每次重跑都变成新预警）。
    dedupe_key: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    hits: Mapped[int] = mapped_column(Integer, default=1)
    #: `open` | `ack`（确认后默认流里不再显示；后续命中只更新 hits/last_seen）。
    status: Mapped[str] = mapped_column(String(16), default="open")
    acked_by: Mapped[str] = mapped_column(String(64), default="")
    acked_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    run_id: Mapped[str] = mapped_column(String(32), default="")
    plan_id: Mapped[str] = mapped_column(String(32), default="")
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class InvAlertHit(Base):
    """一次触发一条 —— 回答「这条预警为什么现在弹」。

    只存哪次运行、值/阈值/时间；⛔ 不存 SQL、行样本、模型原文。
    """

    __tablename__ = "inv_alert_hits"
    __table_args__ = (
        Index("ix_inv_alert_hits_alert", "tenant_id", "alert_id", "fired_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    alert_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(String(32), default="")
    plan_id: Mapped[str] = mapped_column(String(32), default="")
    source: Mapped[str] = mapped_column(String(16), default="")
    value: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    threshold: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    fired_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class InvDsProbe(Base):
    """🆕 数据源探测流水（总览「数据源接入」卡的 24h 可用率 / p50 延迟）。

    🔴 旁路遥测：写入 fail-soft，⛔ 不许影响心跳循环。
    🔴 只存 ok/延迟/错误文案 —— ⛔ 主机、账号、库名（凭据面在超管）。
    """

    __tablename__ = "inv_ds_probes"
    __table_args__ = (
        Index("ix_inv_ds_probes_ds", "tenant_id", "datasource_id", "checked_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(String(200), default="")


class Board(Base):
    __tablename__ = "boards"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    # 策展内容属性（owner/可见范围/发布状态）——历史看板 owner 为空 = 全员可见
    owner: Mapped[str | None] = mapped_column(String(64), nullable=True)
    visibility: Mapped[str] = mapped_column(String(16), default="team")  # team | role | private
    visible_roles: Mapped[list | None] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="published")  # draft | published
    # 画廊元数据：描述 + 手动排序（sort_order 越小越靠前；新建时缺省自动取 max+1 保证唯一）
    description: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class BoardCard(Base):
    __tablename__ = "board_cards"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    board_id: Mapped[str] = mapped_column(
        String(8), ForeignKey("boards.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    chart_type: Mapped[str] = mapped_column(String(32), default="")
    x_col: Mapped[str] = mapped_column(String(128), default="")
    y_col: Mapped[str] = mapped_column(String(128), default="")
    y2_col: Mapped[str] = mapped_column(String(128), default="")
    width: Mapped[int] = mapped_column(Integer, default=1)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class BoardCardResult(Base):
    """卡片 SQL 结果缓存（看板重开不重查）。

    card_id 为主键（uuid hex[:8]，跨租户碰撞概率极低），
    但为保持与所有 meta 表一致的租户过滤模式，仍保留 tenant_id 索引列。
    卡片删除时由 DB 级 ON DELETE CASCADE 级联清理。
    """
    __tablename__ = "board_card_results"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    card_id: Mapped[str] = mapped_column(
        String(8), ForeignKey("board_cards.id", ondelete="CASCADE"), primary_key=True
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    columns: Mapped[list] = mapped_column(JSON, default=list)
    rows: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class ApprovalEntry(Base):
    __tablename__ = "approvals"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    submitter: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending")
    reviewer: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    error: Mapped[str] = mapped_column(Text, default="")


class DocEntry(Base):
    __tablename__ = "docs"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    kb_id: Mapped[str | None] = mapped_column(String(12), nullable=True, index=True)  # 归属知识库（迁移回填）
    override: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 单文档覆盖解析参数 {strategy?, chunk_size?, chunk_overlap?, delimiter?}
    filename: Mapped[str] = mapped_column(String(256), default="")
    file_type: Mapped[str] = mapped_column(String(16), default="")
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    stages: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    text_chars: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 解析出的文本字符数（0.13 新增）


class DocConfig(Base):
    __tablename__ = "doc_config"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    strategy: Mapped[str] = mapped_column(String(32), default="")
    search_method: Mapped[str] = mapped_column(String(32), default="")
    chunk_size: Mapped[int] = mapped_column(Integer, default=0)
    chunk_overlap: Mapped[int] = mapped_column(Integer, default=0)
    top_k: Mapped[int] = mapped_column(Integer, default=0)
    delimiter: Mapped[str] = mapped_column(String(16), default="")


class Annotation(Base):
    __tablename__ = "annotations"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, default="")
    original_sql: Mapped[str] = mapped_column(Text, default="")
    corrected_sql: Mapped[str] = mapped_column(Text, default="")
    rating: Mapped[str] = mapped_column(String(16), default="")
    comment: Mapped[str] = mapped_column(Text, default="")
    reviewer: Mapped[str] = mapped_column(String(64), default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


# ── 幂等补列：boards 表加策展字段（create_all 模式不碰已有表，需手动 ALTER） ──

_BOARD_NEW_COLS = [
    ("owner", "VARCHAR(64)"),
    ("visibility", "VARCHAR(16) DEFAULT 'team'"),
    ("visible_roles", "JSON"),
    ("status", "VARCHAR(16) DEFAULT 'published'"),
    ("description", "TEXT"),
    ("sort_order", "INT DEFAULT 0"),
]


def ensure_board_columns(engine) -> list[str]:
    """给已有 boards 表补 owner/visibility/visible_roles/status 列（幂等，跨 SQLite/MySQL）。

    create_all 只建缺失的表，不会给已存在的表加列；本函数仿 kb/migrate._ensure_schema
    （MySQL 无 ADD COLUMN IF NOT EXISTS，先自省已有列再 ALTER）。方言无关：用 SQLAlchemy
    inspector.get_columns 拿现有列，SQLite / MySQL 都支持 ALTER TABLE ... ADD COLUMN。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    existing = {c["name"] for c in inspector.get_columns("boards")}
    added: list[str] = []
    with engine.connect() as conn:
        for col, ddl in _BOARD_NEW_COLS:
            if col not in existing:
                conn.execute(sa_text(f"ALTER TABLE boards ADD COLUMN {col} {ddl}"))
                added.append(col)
        conn.commit()
    if added:
        logger.info(f"📋 boards 表补列: {', '.join(added)}")
    return added


# ── 幂等补列：tenants 表加能力开关（商业分层） ──

_TENANT_NEW_COLS = [
    # 🔴 必须可空、绝不加 NOT NULL 默认值。
    # ① 存量租户读出来是 NULL/{}，判定函数按「缺键 = 开」处理（见 utils/tenant_features.py）
    # ② 可空还有个附带好处：回滚时只需回代码、不必 down 迁移（设计稿 §15.2）
    ("features", "JSON"),
    # ④ 技能包：已装记录 {pack_id: {version, ...}}。**与 features 同表同批列**，但
    # 🔴 **缺省语义相反**（features 缺键 = 开；skill_packs 缺键 = 未安装）——
    # 见 utils/tenant_packs.py::packs_of 与 models/core.py 里 Tenant.skill_packs 的注释。
    ("skill_packs", "JSON"),
    # ⑤ 外部工具开关；⑥ 起多一个子键，🔴 **两个子键的缺省方向相反**：
    #   · `enabled` ∶ bool —— **缺键 = 关**（授权：允不允许把本租户数据发给平台外的第三方）。
    #     这是三者里唯一「默认给全 = 安全事故」的一个（与 skill_packs **同向**）。
    #   · `disabled_skills` ∶ ["<服务id>/<能力包id>"] —— **缺键 = 全开**（运营裁剪：
    #     平台已决定要用的那批包，本空间不想要哪个）。授权必须先给过，裁剪才有意义。
    # ⇒ 一个"子键"而已，**不是新列** ⇒ ⑥ 零迁移。
    # 见 utils/tenant_mcp_ext.py 的对照表（那里写死了"函数名一律带 off/disabled"的纪律）。
    # ⚠️ 上一段那条历史：本批**绝不复用** 2026-09-22 撤下的「技能」留下的孤儿列
    # `tenants.skills`（`alembic/versions/e0f1a2b3c4d5`，模型里无字段、零代码读它）。
    # 复用 = 把"看到它=遗迹不是待办"那条注释变成错的，且旧功能上线过一天 ⇒
    # 列里可能有 **dict 值**，宽容解读就是**静默开闸**。
    ("mcp_ext", "JSON"),
]


def ensure_tenant_feature_columns(engine) -> list[str]:
    """给已有 tenants 表补授权面列（features + skill_packs + mcp_ext，幂等，跨 SQLite/MySQL）。

    ⚠️ 本函数同时管**三个 dict、两套相反的默认值语义**：
    `features` 缺键 = **开**（① 商业分层）；`skill_packs` 缺键 = **未安装**（④ 语义包）；
    `mcp_ext` 缺键 = **未开通**（⑤ 外部工具）。后两者同向，与第一个相反。
    名字保留 feature 是历史原因（① 先落地），改名的收益只有好看，却要动 base.py 的调用点。


    与 ensure_board_columns 同款写法：create_all 只建缺失的表、不会给已存在的表加列，
    这里先自省再 ALTER。在 alembic 与 create_all 两种模式下都执行，
    防「重启新代码但迁移未升级」时能力判定缺列。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    existing = {c["name"] for c in inspector.get_columns("tenants")}
    added: list[str] = []
    with engine.connect() as conn:
        for col, ddl in _TENANT_NEW_COLS:
            if col not in existing:
                conn.execute(sa_text(f"ALTER TABLE tenants ADD COLUMN {col} {ddl}"))
                added.append(col)
        conn.commit()
    if added:
        logger.info(f"🏢 tenants 表补列: {', '.join(added)}")
    return added


# ── 幂等补列：shares 表加分享类型（单卡 / 整板合集） ──

_SHARE_NEW_COLS = [
    ("kind", "VARCHAR(16) DEFAULT 'card'"),
    ("cards", "JSON"),
]


def ensure_share_columns(engine) -> list[str]:
    """给已有 shares 表补 kind/cards 列，并扩宽 id 主键列（幂等，跨 SQLite/MySQL）。

    与 ensure_board_columns 同一模式：create_all 不碰已有表，这里先自省再 ALTER。
    kind 区分单卡分享与整板合集分享；cards 存整板快照（每张卡片的 question/sql/
    insight/columns/rows/chart_img）。
    id 由 VARCHAR(8) 扩为 VARCHAR(32)，支撑 128bit 分享 sid 防匿名枚举爆破
    （旧 8 位 hex 仅 32bit）。SQLite 不强制 VARCHAR 长度且不支持 MODIFY，跳过扩宽。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    columns = {c["name"]: c for c in inspector.get_columns("shares")}
    existing = set(columns)
    added: list[str] = []
    with engine.connect() as conn:
        for col, ddl in _SHARE_NEW_COLS:
            if col not in existing:
                conn.execute(sa_text(f"ALTER TABLE shares ADD COLUMN {col} {ddl}"))
                added.append(col)
        # 扩宽 id 主键列：仅非 SQLite 方言（MySQL MODIFY 保留主键约束；SQLite 长度不生效）
        if engine.dialect.name != "sqlite":
            id_len = getattr(columns.get("id", {}).get("type"), "length", None)
            if id_len is None or id_len < 32:
                conn.execute(sa_text("ALTER TABLE shares MODIFY COLUMN id VARCHAR(32) NOT NULL"))
                added.append("id")
        conn.commit()
    if added:
        logger.info(f"📋 shares 表补列: {', '.join(added)}")
    return added


# ── 幂等建表：文件分享（匿名只读链接） ──

def ensure_file_shares_table(engine) -> bool:
    """缺 `file_shares` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    🔴 防的是**用户服务器的真实形状**：元库里有 `alembic_version` ⇒
    `init_meta_db()` 跳过 `create_all`，而迁移没人跑 ⇒ 新表一张都不会建。
    2026-11-08 实测：点「分享」当场
    `(1146, "Table 'octoever_meta.file_shares' doesn't exist")` ⇒ 界面 500，
    而文案里只有表名，没有任何线索指向「库没升级」，看着像分享功能坏了。

    与迁移 `b8f2d4e6c1a3` 同一形状（那边也有 `_has_table` 守卫）⇒ 两条腿谁先跑都幂等。
    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "file_shares" in inspector.get_table_names():
        return False
    FileShare.__table__.create(engine)
    logger.info("🔗 file_shares 表已创建（幂等兜底：匿名文件分享链接）")
    return True


# ── 幂等建表：实体归一留痕（E7） ──

def ensure_entity_graph_merges_table(engine) -> bool:
    """缺 `entity_graph_merges` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    🔴 与 `file_shares` 同一条教训：元库有 `alembic_version` ⇒ `create_all` 跳过，
    迁移没跑 ⇒ 点「确认」当场 1146，而启动全绿。迁移 `c3e5a7b9d1f2` 是另一条腿。
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "entity_graph_merges" in inspector.get_table_names():
        return False
    EntityGraphMerge.__table__.create(engine)
    logger.info("🔗 entity_graph_merges 表已创建（幂等兜底：实体归一留痕）")
    return True


def ensure_entity_graph_similarity_snapshots_table(engine) -> bool:
    """缺 `entity_graph_similarity_snapshots` 表时按模型建表（幂等，跨 SQLite/MySQL）。

    🔴 缺表的失败形态是**静默**的：挖掘本身 fail-soft（只记 warning），串并屏读
    `latest_similarity` 也只当"没有快照"——用户看到的是「还没挖过」，而真实原因
    是表不存在（日志里只有 1146）。⇒ 必须和 `entity_graph_runs` 一样有这条腿。
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "entity_graph_similarity_snapshots" in inspector.get_table_names():
        return False
    EntityGraphSimilaritySnapshot.__table__.create(engine)
    logger.info("🧾 entity_graph_similarity_snapshots 表已创建"
                "（幂等兜底：全库串并挖掘快照）")
    return True


def ensure_entity_graph_runs_table(engine) -> bool:
    """缺 `entity_graph_runs` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    🔴 同 `entity_graph_merges`：元库有 `alembic_version` ⇒ `create_all` 跳过。
    缺表时**不会**当场 500（写台账是 fail-soft），但台账会一直是空的、
    只能靠日志里的 `1146` 发现 —— 比报错更难查。迁移 `d4f6a8b0c2e3` 是另一条腿。
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "entity_graph_runs" in inspector.get_table_names():
        return False
    EntityGraphRun.__table__.create(engine)
    logger.info("🧾 entity_graph_runs 表已创建（幂等兜底：研判运行台账）")
    return True


def ensure_entity_graph_run_pack_version_column(engine) -> bool:
    """给已有 `entity_graph_runs` 补 `pack_version` 列（幂等，跨 SQLite/MySQL）。

    🔴 只加列的兜底腿：`create_all` 不碰已有表，线上元库又常常停在旧 alembic 版本
    ⇒ 不加这一腿，重启后读 `pack_version` 会当场 500（总览与驾驶舱一起挂）。
    迁移 `a4c8e2f6b9d1` 是另一条腿；老行的值保持空串（前端显示「—」，⛔ 不编一个版本）。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    if "entity_graph_runs" not in inspector.get_table_names():
        return False
    existing = {c["name"] for c in inspector.get_columns("entity_graph_runs")}
    if "pack_version" in existing:
        return False
    with engine.connect() as conn:
        conn.execute(sa_text(
            "ALTER TABLE entity_graph_runs "
            "ADD COLUMN pack_version VARCHAR(32) NOT NULL DEFAULT ''"))
    logger.info("🧾 entity_graph_runs.pack_version 列已补（幂等兜底：驾驶舱按版本分组）")
    return True


def ensure_entity_graph_run_trigger_columns(engine) -> bool:
    """给已有 `entity_graph_runs` 补 `trigger` / `plan_id` 列（幂等，跨 SQLite/MySQL）。

    🔴 **两列同进同出**：`count_since` 只查 `plan_id`、驾驶舱分组只读 `trigger`，
    少一列 ⇒ 定时计划的每日上限永远数到 0（计划可以无限跑）或总览分组当场 500。
    迁移 `b7d9e1c3a5f2` 是另一条腿；老行按默认值算「手工」，语义上是对的
    （A9 之前不存在自动运行）。

    ⚠️ `trigger` 是 MySQL 保留字 ⇒ 裸 SQL 里必须反引号（ORM 路径会自动转义）。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    if "entity_graph_runs" not in inspector.get_table_names():
        return False
    existing = {c["name"] for c in inspector.get_columns("entity_graph_runs")}
    pending = [name for name in ("trigger", "plan_id") if name not in existing]
    if not pending:
        return False
    with engine.connect() as conn:
        if "trigger" in pending:
            conn.execute(sa_text(
                "ALTER TABLE entity_graph_runs "
                "ADD COLUMN `trigger` VARCHAR(16) NOT NULL DEFAULT 'manual'"))
        if "plan_id" in pending:
            conn.execute(sa_text(
                "ALTER TABLE entity_graph_runs "
                "ADD COLUMN plan_id VARCHAR(32) NOT NULL DEFAULT ''"))
            conn.execute(sa_text(
                "CREATE INDEX ix_entity_graph_runs_plan_id "
                "ON entity_graph_runs (plan_id)"))
    logger.info("🧾 entity_graph_runs.trigger / plan_id 列已补（幂等兜底：定时计划）")
    return True


def ensure_entity_graph_run_labels_columns(engine) -> bool:
    """给已有 `entity_graph_runs` 补 `labels_evaluated` / `labels_reason`（幂等）。

    🔴 预警流读面靠它回答「最近一次运行到底判没判标签」：
    缺列 ⇒ 重启后总览读台账当场 `AttributeError`（500），
    或把「没判」与「0 命中」混成同一档（界面读成「没有预警 = 平安」）。
    老行两列留 `NULL` / 空串 = 未知，⛔ 回填成 `False`。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    if "entity_graph_runs" not in inspector.get_table_names():
        return False
    existing = {c["name"] for c in inspector.get_columns("entity_graph_runs")}
    pending = [n for n in ("labels_evaluated", "labels_reason") if n not in existing]
    if not pending:
        return False
    with engine.connect() as conn:
        if "labels_evaluated" in pending:
            conn.execute(sa_text(
                "ALTER TABLE entity_graph_runs ADD COLUMN labels_evaluated BOOLEAN"))
        if "labels_reason" in pending:
            conn.execute(sa_text(
                "ALTER TABLE entity_graph_runs "
                "ADD COLUMN labels_reason VARCHAR(200) NOT NULL DEFAULT ''"))
    logger.info("🧾 entity_graph_runs.labels_evaluated / labels_reason 列已补"
                "（幂等兜底：预警流三态）")
    return True


#: S5 台账四列：三态 + 簇数 + 案件数 + 降级原因（`evaluated` 可空，⛔ 补默认值）。
_SIMILARITY_RUN_COLS = [
    ("similarity_evaluated", "BOOLEAN"),
    ("similarity_clusters", "INTEGER NOT NULL DEFAULT 0"),
    ("similarity_cases", "INTEGER NOT NULL DEFAULT 0"),
    ("similarity_degraded", "VARCHAR(32) NOT NULL DEFAULT ''"),
]


def ensure_entity_graph_run_similarity_columns(engine) -> bool:
    """给已有 `entity_graph_runs` 补 S5 串并四列（幂等，跨 SQLite/MySQL）。

    🔴 缺这一腿 ⇒ 重启后读台账当场 `AttributeError`（总览/驾驶舱一起 500）。
    `similarity_evaluated` **刻意可空**：老行/开关关 = `NULL` = 未知，⛔ 回填 `False`。
    迁移 `c1e3f5a7b9d2`（四列）+ `d3e5f7a9c1b2`（候选簇 JSON）是另一条腿。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    if "entity_graph_runs" not in inspector.get_table_names():
        return False
    existing = {c["name"] for c in inspector.get_columns("entity_graph_runs")}
    pending = [(n, ddl) for n, ddl in _SIMILARITY_RUN_COLS if n not in existing]
    # 🆕 候选簇 JSON 列：MySQL 用 LONGTEXT（TEXT 只 64KB，20 个簇可能超），
    # SQLite 用 TEXT。⛔ 别降到 TEXT —— 超长会**静默截断**，读回来是坏 JSON。
    if "similarity_payload" not in existing:
        pending.append(("similarity_payload",
                        "LONGTEXT" if engine.dialect.name == "mysql" else "TEXT"))
    if not pending:
        return False
    with engine.connect() as conn:
        for name, ddl in pending:
            conn.execute(sa_text(
                f"ALTER TABLE entity_graph_runs ADD COLUMN {name} {ddl}"))
    logger.info("🧾 entity_graph_runs.similarity_* 列已补（幂等兜底：串并相似度）")
    return True


def ensure_inv_alerts_table(engine) -> bool:
    """缺 `inv_alerts` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    🔴 元库有 `alembic_version` ⇒ `create_all` 跳过 ⇒ 生产只有这条腿能建表。
    缺表时写预警是 fail-soft（研判照跑），但预警流**永远是空的**、只有日志里的 1146
    ⇒ 比报错更难查。迁移 `c2d4e6f8a0b1` 是另一条腿。
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "inv_alerts" in inspector.get_table_names():
        return False
    InvAlert.__table__.create(engine)
    logger.info("🚨 inv_alerts 表已创建（幂等兜底：研判预警流）")
    return True


def ensure_inv_alert_hits_table(engine) -> bool:
    """缺 `inv_alert_hits` 表时建表（幂等）—— 缺它只丢「为什么现在弹」的明细。"""
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "inv_alert_hits" in inspector.get_table_names():
        return False
    InvAlertHit.__table__.create(engine)
    logger.info("🚨 inv_alert_hits 表已创建（幂等兜底：预警触发明细）")
    return True


def ensure_inv_ds_probes_table(engine) -> bool:
    """缺 `inv_ds_probes` 表时建表（幂等）—— 缺它只是没有 24h 可用率（读面给 `null`）。"""
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "inv_ds_probes" in inspector.get_table_names():
        return False
    InvDsProbe.__table__.create(engine)
    logger.info("🩺 inv_ds_probes 表已创建（幂等兜底：数据源探测流水）")
    return True


def ensure_entity_graph_cluster_decisions_table(engine) -> bool:
    """缺 `entity_graph_cluster_decisions` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    🔴 同 `entity_graph_merges`：元库有 `alembic_version` ⇒ `create_all` 跳过。
    缺表时**不会**当场 500（读路径可降级），但点「确认并案」会 500、
    而串并案屏永远显示「未处置」—— 迁移 `e6a1c3d5f7b9` 是另一条腿。
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "entity_graph_cluster_decisions" in inspector.get_table_names():
        return False
    EntityGraphClusterDecision.__table__.create(engine)
    logger.info("🧩 entity_graph_cluster_decisions 表已创建（幂等兜底：串并案处置）")
    return True


def ensure_entity_graph_cluster_decision_members_column(engine) -> bool:
    """给已有 `entity_graph_cluster_decisions` 补 `members`（幂等，跨 SQLite/MySQL）。

    🔴 缺这一腿 ⇒ S6 回测导出拿不到簇成员（`members` 恒空），
    只能靠"再跑一遍当前图"猜 —— 而簇成员随时会变（那是静默错标，比 500 更难查）。
    老行留空串 = 没记成员（⛔ 回填假成员）。迁移 `c1e3g5i7k9m2` 是另一条腿。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    if "entity_graph_cluster_decisions" not in inspector.get_table_names():
        return False
    existing = {c["name"] for c in inspector.get_columns(
        "entity_graph_cluster_decisions")}
    if "members" in existing:
        return False
    with engine.connect() as conn:
        conn.execute(sa_text(
            "ALTER TABLE entity_graph_cluster_decisions ADD COLUMN members TEXT"))
    logger.info("🧩 entity_graph_cluster_decisions.members 列已补"
                "（幂等兜底：S6 回测的簇成员）")
    return True


def ensure_case_type_override_table(engine) -> bool:
    """缺 `case_type_overrides` 表时建表（幂等，跨 SQLite/MySQL）。"""
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "case_type_overrides" in inspector.get_table_names():
        return False
    CaseTypeOverride.__table__.create(engine)
    logger.info("🗂️ case_type_overrides 表已创建（幂等兜底：单案类型覆盖）")
    return True


def ensure_case_type_governance_table(engine) -> bool:
    """缺 `case_type_governance` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    🔴 元库有 `alembic_version` ⇒ `create_all` 跳过；缺表时 B0 治理页
    /scan、/propose 会 500。迁移 `c7d9e1f3a5b7` 是另一条腿。
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "case_type_governance" in inspector.get_table_names():
        return False
    CaseTypeGovernance.__table__.create(engine)
    logger.info("🗂️ case_type_governance 表已创建（幂等兜底：类型治理）")
    return True


_CT_GOV_TAXONOMY_COLS = [
    ("taxonomy_id", "VARCHAR(32) NOT NULL DEFAULT ''"),
    ("taxonomy_path", "VARCHAR(255) NOT NULL DEFAULT ''"),
    ("taxonomy_level", "INTEGER NOT NULL DEFAULT 0"),
    ("behavior_key", "VARCHAR(128) NOT NULL DEFAULT ''"),
    ("taxonomy_version", "VARCHAR(32) NOT NULL DEFAULT ''"),
]


def ensure_case_type_governance_taxonomy_columns(engine) -> list[str]:
    """给已有 `case_type_governance` 补 taxonomy 列（幂等，跨 SQLite/MySQL）。

    本地元库由 alembic 托管 ⇒ 新迁移没跑时 `create_all` 不会改已有表；缺列时
    `/type-governance` 读写会 1054。启动兜底与迁移 `e9b1c3d5f7a9` 同构。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    if "case_type_governance" not in inspector.get_table_names():
        return []
    existing = {c["name"] for c in inspector.get_columns("case_type_governance")}
    added: list[str] = []
    with engine.begin() as conn:
        for name, ddl in _CT_GOV_TAXONOMY_COLS:
            if name in existing:
                continue
            conn.execute(sa_text(f"ALTER TABLE case_type_governance ADD COLUMN {name} {ddl}"))
            added.append(name)
    if added:
        logger.info("🗂️ case_type_governance taxonomy 列已补：%s", ", ".join(added))
    return added


def ensure_entity_graph_case_knowledge_table(engine) -> bool:
    """缺 `entity_graph_case_knowledge` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    🔴 元库有 `alembic_version` ⇒ `create_all` 跳过；缺表时**确认并案照常成功**
    （草稿写入是旁路 fail-soft），但「案例知识」永远空、且没有任何报错指向这里。
    迁移 `e8a1c3d5f7b9` 是另一条腿。
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "entity_graph_case_knowledge" in inspector.get_table_names():
        return False
    EntityGraphCaseKnowledge.__table__.create(engine)
    logger.info("🧩 entity_graph_case_knowledge 表已创建（幂等兜底：案例知识条目）")
    return True


# ── 幂等补列：crawl_runs 加失败自动重试列（P0 生产加固） ──

_CRAWL_RUN_RETRY_COLS = [
    ("retry_count", "INTEGER NOT NULL DEFAULT 0"),
    ("next_retry_at", "DATETIME"),
]


def ensure_crawl_run_retry_columns(engine) -> list[str]:
    """给已有 crawl_runs 表补 retry_count / next_retry_at 列（幂等，跨 SQLite/MySQL）。

    与 ensure_board_columns 同一模式：create_all 不碰已有表，先自省再 ALTER。
    防「重启新代码但迁移未 upgrade」时调度重试/终局告警逻辑缺列报错。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    existing = {c["name"] for c in inspector.get_columns("crawl_runs")}
    added: list[str] = []
    with engine.connect() as conn:
        for col, ddl in _CRAWL_RUN_RETRY_COLS:
            if col not in existing:
                conn.execute(sa_text(f"ALTER TABLE crawl_runs ADD COLUMN {col} {ddl}"))
                added.append(col)
        conn.commit()
    if added:
        logger.info(f"📋 crawl_runs 表补列: {', '.join(added)}")
    return added


# ── 幂等补列：crawl_runs 加内容质量护栏列（P1 内容质量） ──


def ensure_crawl_run_quality_columns(engine) -> list[str]:
    """给已有 crawl_runs 表补 quality_flags 列（幂等，跨 SQLite/MySQL）。

    与 ensure_crawl_run_retry_columns 同一模式：防「重启新代码但迁移未 upgrade」时
    质量护栏回写缺列报错。live DB 已 `alembic upgrade` 时此函数是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    existing = {c["name"] for c in inspector.get_columns("crawl_runs")}
    added: list[str] = []
    if "quality_flags" not in existing:
        with engine.connect() as conn:
            conn.execute(sa_text("ALTER TABLE crawl_runs ADD COLUMN quality_flags TEXT"))
            conn.commit()
        added.append("quality_flags")
        logger.info("📋 crawl_runs 表补列: quality_flags")
    return added


# ── 幂等补列/建表：持续任务父行 + 轮次账本（2026-09-05） ──

_CRAWL_RUN_CONTINUOUS_COLS = [
    ("continuous", "INTEGER NOT NULL DEFAULT 0"),
    ("rounds", "INTEGER NOT NULL DEFAULT 0"),
]


def ensure_crawl_run_continuous_columns(engine) -> list[str]:
    """给已有 crawl_runs 表补 continuous / rounds 列（幂等，跨 SQLite/MySQL）。

    防「重启新代码但迁移未 upgrade」时持续任务 find-or-reuse 缺列报错。与上述
    ensure_crawl_run_quality_columns 同一模式：create_all 不碰已有表，自省再 ALTER。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    if "crawl_runs" not in inspector.get_table_names():
        return []
    existing = {c["name"] for c in inspector.get_columns("crawl_runs")}
    added: list[str] = []
    with engine.connect() as conn:
        for col, ddl in _CRAWL_RUN_CONTINUOUS_COLS:
            if col not in existing:
                conn.execute(sa_text(f"ALTER TABLE crawl_runs ADD COLUMN {col} {ddl}"))
                added.append(col)
        conn.commit()
    if added:
        logger.info(f"📋 crawl_runs 表补列: {', '.join(added)}")
    return added


def ensure_crawl_run_rounds_table(engine) -> bool:
    """已有 meta 库缺 crawl_run_rounds 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    live DB 已 `alembic upgrade` 时是 no-op；未 upgrade 仅重启新代码时兜底，
    保证持续任务每轮写账本不因缺表报错。
    """
    from sqlalchemy import inspect as sa_inspect

    from .crawl import CrawlRound

    inspector = sa_inspect(engine)
    if "crawl_run_rounds" in inspector.get_table_names():
        return False
    CrawlRound.__table__.create(engine)
    logger.info("📋 crawl_run_rounds 表已创建（幂等兜底）")
    return True


# ── 幂等补列：对话轮次 / 查询历史加 rag_meta（RAG 召回证据 + 片段持久化） ──

_RAG_META_TABLES = {
    "conversation_turns": "rag_meta",
    "query_history": "rag_meta",
}


def ensure_rag_meta_columns(engine) -> list[str]:
    """给 conversation_turns / query_history 补 rag_meta JSON 列（幂等，跨 SQLite/MySQL）。

    与 ensure_board_columns 同一模式：create_all 不碰已有表，这里先自省再 ALTER。
    rag_meta 存 RAG 轮次的召回证据：snippets(召回片段) / sources / reliability /
    self_check(依据召回+置信度+引用片段)，用于重放会话时完整还原知识库问答卡。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    added: list[str] = []
    with engine.connect() as conn:
        for table, col in _RAG_META_TABLES.items():
            existing = {c["name"] for c in inspector.get_columns(table)}
            if col not in existing:
                conn.execute(sa_text(f"ALTER TABLE {table} ADD COLUMN {col} JSON"))
                added.append(f"{table}.{col}")
        conn.commit()
    if added:
        logger.info(f"📋 rag_meta 补列: {', '.join(added)}")
    return added


def ensure_extraction_review_columns(engine) -> list[str]:
    """给 extraction_results 补 review_reason TEXT 列（幂等，跨 SQLite/MySQL）。

    PIPL 敏感字段闸门：引擎把命中敏感字段的结果标 pending_review 并写 review_reason，
    审核模块（_trigger_review）据此建审核记录。create_all 不碰已有表，这里先自省再 ALTER。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    added: list[str] = []
    with engine.connect() as conn:
        existing = {c["name"] for c in inspector.get_columns("extraction_results")}
        if "review_reason" not in existing:
            conn.execute(sa_text("ALTER TABLE extraction_results ADD COLUMN review_reason TEXT"))
            added.append("extraction_results.review_reason")
        conn.commit()
    if added:
        logger.info(f"📋 extraction_results 补列: {', '.join(added)}")
    return added


#: 🆕 批 3：`prompt_templates` 的三个作用域列（报告提示词管理层）。
#: 🔴 `kind` 不是"顺便加的"：不加它，报告文风模板会混进问数的提示词下拉里。
_PROMPT_TEMPLATE_SCOPE_COLS = [
    ("owner", "VARCHAR(128) NOT NULL DEFAULT ''"),
    ("scope", "VARCHAR(16) NOT NULL DEFAULT 'tenant'"),
    ("kind", "VARCHAR(32) NOT NULL DEFAULT 'nl2sql'"),
]


def ensure_prompt_template_scope_columns(engine) -> list[str]:
    """给已有 `prompt_templates` 表补 owner / scope / kind（幂等，跨 SQLite/MySQL）。

    与 `ensure_board_columns` 同一模式。🔴 缺列的失败形态**不报错**：
    `_load()` 直接 `r.owner` ⇒ AttributeError ⇒ 整个提示词页 500；
    而服务器是 create_all 模式，`create_all` 不给已有表加列 ⇒ 这条腿是唯一路径。
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "prompt_templates" not in set(inspector.get_table_names()):
        return []                       # 表都还没有 ⇒ `create_all` 会带着新列建
    added: list[str] = []
    with engine.connect() as conn:
        for col, ddl in _PROMPT_TEMPLATE_SCOPE_COLS:
            existing = {c["name"] for c in inspector.get_columns("prompt_templates")}
            if col in existing:
                continue
            from sqlalchemy import text as sa_text
            conn.execute(sa_text(
                f"ALTER TABLE prompt_templates ADD COLUMN {col} {ddl}"))
            added.append(f"prompt_templates.{col}")
        conn.commit()
    if added:
        logger.info(f"📋 prompt_templates 表补列: {', '.join(added)}")
    return added


def ensure_favorite_published_column(engine) -> list[str]:
    """给已有 favorites 表补 published 列（问题库发布开关，幂等，跨 SQLite/MySQL）。

    与 ensure_board_columns 同一模式：create_all 不碰已有表，先自省再 ALTER。
    published=0 表示草稿（仅数据团队收藏面板可见），1 表示已发布（进业务侧问题库）。
    默认 0 = 策展准入制：存量收藏不自动进问题库，由 editor+ 显式发布。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    added: list[str] = []
    with engine.connect() as conn:
        existing = {c["name"] for c in inspector.get_columns("favorites")}
        if "published" not in existing:
            conn.execute(sa_text("ALTER TABLE favorites ADD COLUMN published BOOLEAN NOT NULL DEFAULT 0"))
            added.append("favorites.published")
        conn.commit()
    if added:
        logger.info(f"📋 favorites 表补列: {', '.join(added)}")
    return added


# ── 幂等补列：users 加 SSO 身份列（SSO/OIDC 单点登录） ──

_USER_SSO_COLS = [
    ("external_id", "VARCHAR(128)"),
    ("identity_provider", "VARCHAR(32)"),
]


def ensure_user_sso_columns(engine) -> list[str]:
    """给已有 users 表补 external_id / identity_provider 列（幂等，跨 SQLite/MySQL）。

    与 ensure_board_columns 同一模式：create_all 不碰已有表，先自省再 ALTER。
    防「重启新代码但迁移未 upgrade」时 SSO 登录/绑定接口缺列报错。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    existing = {c["name"] for c in inspector.get_columns("users")}
    added: list[str] = []
    with engine.connect() as conn:
        for col, ddl in _USER_SSO_COLS:
            if col not in existing:
                conn.execute(sa_text(f"ALTER TABLE users ADD COLUMN {col} {ddl}"))
                added.append(col)
        conn.commit()
    if added:
        logger.info(f"📋 users 表补列: {', '.join(added)}")
    return added


def ensure_user_space_memberships_table(engine) -> int:
    """建 `user_space_memberships` + **从旧字段回填**（幂等，返回新插入行数）。

    🔴 回填只 **INSERT 缺失行**，绝不覆盖已有成员关系：
    上线后人工把某人在 A 空间的角色改成 editor，不能被下次重启按 `User.role`
    又改回 analyst。
    🔴 `User.tenant_ids` 是旧的「属于哪些空间」真值；`User.role` 是旧的全局角色。
    每个空间一条；`department` 留空。
    """
    from sqlalchemy import inspect as sa_inspect
    from sqlalchemy.orm import Session

    from .core import User as UserModel
    from .core import UserSpaceMembership

    if "user_space_memberships" not in sa_inspect(engine).get_table_names():
        UserSpaceMembership.__table__.create(engine)
        logger.info("👥 user_space_memberships 表已创建（成员关系：按空间角色/部门）")

    now = datetime.now()  # noqa: DTZ005
    inserted = 0
    with Session(engine) as session:
        existing = {
            (str(u), str(t))
            for u, t in session.query(
                UserSpaceMembership.username, UserSpaceMembership.tenant_id).all()
        }
        for user in session.query(UserModel).all():
            tids: list[str] = []
            for tid in [user.tenant_id, *(user.tenant_ids or [])]:
                tid = str(tid or "").strip()
                if tid and tid not in tids:
                    tids.append(tid)
            role = str(user.role or "viewer").strip() or "viewer"
            if role == "super_admin":
                role = "admin"  # 超管是平台级；降级后空间内不能残留 super_admin
            elif role not in ("admin", "analyst", "editor", "viewer"):
                role = "viewer"
            for tid in tids:
                if (str(user.username), tid) in existing:
                    continue
                session.add(UserSpaceMembership(
                    username=str(user.username), tenant_id=tid, role=role,
                    department="", created_at=now, updated_at=now))
                existing.add((str(user.username), tid))
                inserted += 1
        if inserted:
            session.commit()
            logger.info("👥 user_space_memberships 回填 %s 条（旧 role/tenant_ids）", inserted)
    return inserted


# ── 幂等补列：受众闸门（通知渠道分层 P2） ──


def _ensure_columns(engine, table: str, cols: list[tuple[str, str]]) -> list[str]:
    """自省 + ALTER：给已有表补缺失的列，返回真正加上去的列名（幂等，跨 SQLite/MySQL）。

    与 ensure_board_columns 同一模式：`create_all` 只建缺失的表、**从不给已有表加列**，
    所以新列必须在这里补一次。防的是「重启新代码但迁移没 upgrade」时查询缺列 ——
    生产库的 alembic stamp 长期落后实际 schema（见 docs/server-upgrade-runbook.md §4.6）。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    existing = {c["name"] for c in sa_inspect(engine).get_columns(table)}
    added: list[str] = []
    with engine.connect() as conn:
        for col, ddl in cols:
            if col not in existing:
                conn.execute(sa_text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}"))
                added.append(col)
        conn.commit()
    if added:
        logger.info(f"📋 {table} 表补列: {', '.join(added)}")
    return added


# 默认 'user' 与模型一致：存量行在「零订阅」时行为不变（见设计 §3.2 的论证）
_AUDIENCE_DDL = ("audience", "VARCHAR(16) NOT NULL DEFAULT 'user'")

# 默认 '' 与模型一致：存量行回填成「通用规则」**恰好就是它们本来的语义**（v0.99 前
# 不存在个人规则），零数据迁移、零行为变更。
_OWNER_DDL = ("owner_user_id", "VARCHAR(64) NOT NULL DEFAULT ''")


def ensure_alert_rule_audience_column(engine) -> list[str]:
    """alert_rules 补 audience —— 缺列会让**整个告警页** 500，最不能省的一处。"""
    return _ensure_columns(engine, "alert_rules", [_AUDIENCE_DDL])


def ensure_alert_rule_owner_column(engine) -> list[str]:
    """alert_rules 补 owner_user_id —— 缺列同样会让**整个告警页** 500（同 audience 那一处）。

    防的是「重启新代码但迁移没 upgrade」：`_load()` 无条件读这一列，缺了就 1054。
    生产库的 alembic stamp 长期落后实际 schema（见 docs/server-upgrade-runbook.md §4.6）。
    """
    return _ensure_columns(engine, "alert_rules", [_OWNER_DDL])


def ensure_alert_channels_scope(engine) -> list[str]:
    """`alert_channels` 主键 `type` → `id`，并补 `owner_user_id`（幂等，仅 MySQL 生效）。

    迁移 `b1c2d3e4f5a6` 的运行期同构腿。🔴 旧形状 `PRIMARY KEY (type)` 意味着
    **全库每种渠道只能存在一行**：第二个租户建同类型渠道 → `IntegrityError`（生产真发生过）。
    而"迁移没跑过"的库，靠 `alembic upgrade` 已经补不动了（它前面的老迁移没有幂等守卫，
    一跑就撞 `Duplicate column`）⇒ 这条腿是那类库**唯一**能拿到的修复路径。

    ⚠️ 仅在非 SQLite 上执行：`DROP PRIMARY KEY` 是 MySQL 语法。SQLite 的测试库由
    `create_all` 从模型建表（本来就是 `id` 主键）⇒ 跳过是安全的。

    🔴 回填口径必须与 `alerts/store._channel_id` **逐字节一致**，否则存量行与新行
    算出两种 id，同一条渠道会分裂成两条。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    table = "alert_channels"
    if engine.dialect.name == "sqlite":
        return []
    if table not in sa_inspect(engine).get_table_names():
        return []

    actions: list[str] = []
    cols = {c["name"] for c in sa_inspect(engine).get_columns(table)}
    with engine.begin() as conn:
        if "id" not in cols:
            conn.execute(sa_text(
                f"ALTER TABLE {table} ADD COLUMN id VARCHAR(16) NOT NULL DEFAULT ''"))
            actions.append("add:id")
        if "owner_user_id" not in cols:
            conn.execute(sa_text(
                f"ALTER TABLE {table} ADD COLUMN owner_user_id VARCHAR(64) NOT NULL DEFAULT ''"))
            actions.append("add:owner_user_id")
        # 只填空串行（幂等）。旧主键是 type 单列 ⇒ (tenant_id, type) 必唯一，不会撞。
        pending = conn.execute(sa_text(
            f"SELECT COUNT(*) FROM {table} WHERE id IS NULL OR id = ''")).scalar() or 0
        if pending:
            conn.execute(sa_text(
                f"UPDATE {table} SET id = SUBSTRING(MD5(CONCAT(tenant_id, '|', type, "
                f"'|', owner_user_id)), 1, 12) WHERE id IS NULL OR id = ''"))
            actions.append(f"backfill:{pending}")

    if list(sa_inspect(engine).get_pk_constraint(table).get("constrained_columns") or []) != ["id"]:
        with engine.begin() as conn:
            conn.execute(sa_text(f"ALTER TABLE {table} DROP PRIMARY KEY, ADD PRIMARY KEY (id)"))
        actions.append("pk:id")

    insp = sa_inspect(engine)
    names = {c["name"] for c in insp.get_unique_constraints(table)}
    # MySQL 把 UNIQUE 实现为唯一索引，`get_unique_constraints` 可能漏报 ⇒ 并上索引名
    names |= {ix["name"] for ix in insp.get_indexes(table) if ix.get("unique")}
    if "uq_alert_channels_scope" not in names:
        with engine.begin() as conn:
            conn.execute(sa_text(
                f"ALTER TABLE {table} ADD CONSTRAINT uq_alert_channels_scope "
                f"UNIQUE (tenant_id, owner_user_id, type)"))
        actions.append("uq:scope")

    # server_default 只在回填期需要；去掉以与模型（Python 侧 default）对齐
    defaults = {c["name"]: c.get("default")
                for c in sa_inspect(engine).get_columns(table)}
    for col in ("id", "owner_user_id"):
        if defaults.get(col) is not None:
            with engine.begin() as conn:
                conn.execute(sa_text(
                    f"ALTER TABLE {table} ALTER COLUMN {col} DROP DEFAULT"))
            actions.append(f"default:{col}")

    if actions:
        logger.info(f"📋 {table} 渠道主键升级（幂等兜底）：{', '.join(actions)}")
    return actions


def ensure_alert_history_rule_id_width(engine) -> list[str]:
    """`alert_history.rule_id` 12 → 64（幂等，仅 MySQL 生效）。

    迁移 `a7b8c9d0e1f2` 的运行期同构腿。🔴 存量库这一列还是 `VARCHAR(12)`，
    而 `alerts/task_notice.py::_NOTE_RULE_ID = "agent_task_done"` 是 **15 个字符**
    ⇒ MySQL 严格模式下写告警历史直接 1406 `Data too long`；那条写失败是被吞掉的
    （通知是支线）⇒ 表现为「站内信收到了、告警历史里查不到这一条」。

    ⚠️ SQLite 不强制 VARCHAR 长度且不支持 `MODIFY` ⇒ 跳过（同 `ensure_share_columns`）。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    if engine.dialect.name == "sqlite":
        return []
    insp = sa_inspect(engine)
    if "alert_history" not in insp.get_table_names():
        return []
    col = next((c for c in insp.get_columns("alert_history") if c["name"] == "rule_id"), None)
    if col is None:
        return []
    length = getattr(col["type"], "length", None)
    if length is None or length >= 64:
        return []
    with engine.begin() as conn:
        conn.execute(sa_text(
            "ALTER TABLE alert_history MODIFY COLUMN rule_id VARCHAR(64) NOT NULL"))
    logger.info(f"📋 alert_history.rule_id 已加宽 {length} → 64")
    return ["alert_history.rule_id:64"]


def ensure_cost_model_audience_column(engine) -> list[str]:
    """cost_models 补 audience —— 缺列会让成本模型列表/预算接口缺列报错。"""
    return _ensure_columns(engine, "cost_models", [_AUDIENCE_DDL])


def ensure_alert_subscriptions_table(engine) -> bool:
    """缺 `alert_subscriptions` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    同 `ensure_crawl_run_rounds_table` 的理由：迁移 `c2d3e4f5a6b7` 没跑、只重启了新代码时，
    订阅的**读与写两侧都会炸**（`add_subscription` 只接 `IntegrityError`、`remove_subscription`
    是 `rollback()` 后**重新抛出**、`list_subscriptions` 干脆没有 try）——
    表现为规则星标静默失效、个人渠道整条链路拿不到订阅者。
    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .alerts import AlertSubscription

    inspector = sa_inspect(engine)
    if "alert_subscriptions" in inspector.get_table_names():
        return False
    AlertSubscription.__table__.create(engine)
    logger.info("📋 alert_subscriptions 表已创建（幂等兜底）")
    return True


def ensure_alert_rule_templates_table(engine) -> bool:
    """缺 `alert_rule_templates` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    同 `ensure_alert_subscriptions_table` 的理由：迁移没跑、只重启了新代码时，
    「规则模板」那条链路（列表 + 管理员维护 + 首次访问播种）全都会炸。
    播种是**惰性**的（第一次调 `list_templates` 时才跑），所以缺表在这里补上就够，
    不必在启动时预热。
    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .alerts import AlertRuleTemplate

    inspector = sa_inspect(engine)
    if "alert_rule_templates" in inspector.get_table_names():
        return False
    AlertRuleTemplate.__table__.create(engine)
    logger.info("📋 alert_rule_templates 表已创建（幂等兜底）")
    return True


def ensure_user_notifications_table(engine) -> bool:
    """缺 `user_notifications` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    同 `ensure_alert_subscriptions_table` 的理由，但**失败形态是本仓最隐蔽的一档**：
    写侧（`alerts/task_notice.py::_write_inbox`）的兜底是「记 warning、绝不抛」
    —— 那是**刻意的**（通知是支线，绝不能带崩终局落库），于是缺表时**写侧静默丢行**；
    读侧端点 500。合起来的表现是「**铃铛永远不亮，而且不报错**」。

    而站内收件箱恰恰是**唯一一条不需要用户配任何渠道**的通道（站外推送对没配个人
    渠道的用户是收不到的，见 `alerts/task_notice.py` 的模块 docstring）⇒ 这条腿不能省。
    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .notifications import UserNotification

    inspector = sa_inspect(engine)
    if "user_notifications" in inspector.get_table_names():
        return False
    UserNotification.__table__.create(engine)
    logger.info("📋 user_notifications 表已创建（幂等兜底）")
    return True


def ensure_audit_log_api_key_column(engine) -> list[str]:
    """audit_log 补 `api_key_id`（② P1）。

    防的是「重启新代码但迁移没 upgrade」：`AuditLog.log()` 现在**无条件**写这一列，
    缺列时 `INSERT` 直接 1054 —— 而 `audit()` 把异常**全吞**（见 `utils/audit_log.py`），
    所以缺列的现场表现是**审计静默少行**，不是报错。生产库的 alembic stamp 长期
    落后实际 schema（见 docs/server-upgrade-runbook.md §4.6），这个兜底不是可选项。
    """
    return _ensure_columns(engine, "audit_log",
                           [("api_key_id", "VARCHAR(12) NOT NULL DEFAULT ''")])


def ensure_api_keys_table(engine) -> bool:
    """缺 `api_keys` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    迁移没跑、只重启了新代码时，key 那条链路（签发 / 校验 / 列表 / 吊销）全都会炸，
    而它是**鉴权路径**——炸在这里表现为全站 500，比缺一张业务表严重得多。
    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .core import ApiKey

    inspector = sa_inspect(engine)
    if "api_keys" in inspector.get_table_names():
        return False
    ApiKey.__table__.create(engine)
    logger.info("🔑 api_keys 表已创建（幂等兜底）")
    return True


def ensure_api_key_usage_table(engine) -> bool:
    """缺 `api_key_usage` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    防的是「重启新代码但迁移没 upgrade」。失败形态**只在统计侧、且完全静默**：
    `api/routes_metrics.py::_count()` 的写失败是刻意吞掉的（计数是支线，不能带崩
    指标查询）⇒ 管理页「近 7 天调用 / 失败」恒为 0，而「这把 key 真的没人用」
    长得一模一样，日志里也只有一条 warning。

    🔴 **单独一个函数，不并进 `ensure_api_keys_table`**：两张表的失败形态完全相反
    （`api_keys` 缺了是鉴权路径 500，很吵；这张缺了是静默归零），日志必须能分开读。
    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .core import ApiKeyUsage

    inspector = sa_inspect(engine)
    if "api_key_usage" in inspector.get_table_names():
        return False
    ApiKeyUsage.__table__.create(engine)  # type: ignore[attr-defined]
    logger.info("📈 api_key_usage 表已创建（幂等兜底：API Key 按天调用计数）")
    return True


def ensure_mcp_ext_calls_table(engine) -> bool:
    """缺 `mcp_ext_calls` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    防的是「重启新代码但迁移没 upgrade」：这张表**从不参与业务写入**，
    缺了不会报错、不会 500 —— 它只会让**每日硬配额**的计数恒为 0，
    也就是**配额静默失效**（读失败一律 fail-open，见 `mcp_ext/usage.py`）。

    🔴 正因为失败形态是"什么都不发生"，这个兜底**不可省**：§8.3 的口径是
    「配额丢了就是漏闸」，而"设计上 fail-open"与"因为忘了跑迁移而 fail-open"
    在日志里长得一模一样（都只有一条 WARNING）。live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .mcp_ext import McpExtCall

    inspector = sa_inspect(engine)
    if "mcp_ext_calls" in inspector.get_table_names():
        return False
    # 🔴 两条复合索引在**模型**的 `__table_args__` 里 ⇒ `__table__.create` 自动带上，
    # 与迁移那条腿产出同构 schema（有用例做集合比较，见 test_alembic_mcp_ext_calls_migration.py）。
    McpExtCall.__table__.create(engine)
    logger.info("📞 mcp_ext_calls 表已创建（幂等兜底，外部工具配额计数）")
    return True


def ensure_agent_conversation_tables(engine) -> list[str]:
    """缺 `agent_conversations` / `agent_turns` 时按其模型建表（幂等，跨 SQLite/MySQL）。

    防的是「重启新代码但迁移没 upgrade」：`GET/POST /agent/conversation` 和每次落库
    都会撞缺表，表现为**智能调度整页报错**（首屏就要拉会话），不是少个功能。

    🔴 **必须先父表、后子表**：这里的建表是**逐表** `__table__.create`，
    不像 `create_all` 会拓扑排序。`agent_turns` 现在没有 FK（见 `models/agent.py` 的说明），
    所以顺序在此只是习惯性防守 —— 但保持两条腿（迁移 / 兜底）的 schema 同构更好核对。

    🔴 `agent_turns` 的复合索引 `ix_agent_turns_conv_seq` 定义在**模型**的 `__table_args__` 里，
    所以 `__table__.create` 会自动带上它 —— 与迁移那条腿产出同构 schema。
    别把它挪到只写在迁移里（那样走兜底的库会缺索引）。
    """
    from sqlalchemy import inspect as sa_inspect

    from .agent import AgentConversation, AgentTurn

    created: list[str] = []
    existing = set(sa_inspect(engine).get_table_names())
    for model in (AgentConversation, AgentTurn):
        if model.__tablename__ in existing:
            continue
        model.__table__.create(engine)
        created.append(model.__tablename__)
    if created:
        logger.info(f"🧠 agent 会话表已创建（幂等兜底）：{', '.join(created)}")
    return created


def ensure_agent_prompt_history_table(engine) -> bool:
    """缺 `agent_prompt_history` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    防的是「重启新代码但迁移没 upgrade」。🔴 **失败形态是静默的，所以这条兜底不可省**：
    缺表时**读**当前提示词照常正常（它读的是 `prompt_templates`），界面看着一切正常；
    只有**保存**和**回滚**会炸 —— 而那时用户已经在编辑框里敲了字、点了保存才看到 500，
    且更坏的一种可能：留档那一步失败被上层 `try/except` 吞掉（本仓 SSE/落库的既有姿势），
    于是**保存成功了但历史里没有那条旧值** ⇒ 「回滚」这个功能在用户最需要它的时候是空的。
    与 `ensure_mcp_ext_calls_table` 同一理由：**"设计上 fail-quiet" 与 "忘了跑迁移" 长得一样**。

    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .nl2sql import AgentPromptHistory

    inspector = sa_inspect(engine)
    if AgentPromptHistory.__tablename__ in inspector.get_table_names():
        return False
    # 🔴 两个索引（`tpl_id` / `tenant_id`）都写在**模型**的列定义里 ⇒ `__table__.create`
    # 自动带上，与迁移那条腿产出同构 schema。⛔ 别挪到只写在迁移里（走兜底的库会缺索引）。
    # ⚠️ `type: ignore[attr-defined]`：mypy 把 `__table__` 解析成 `FromClause`
    # （没有 `.create`）—— 与本文件既有那几处同一形状（见 `ensure_agent_task_tables`
    # 里那段说明：存量那几处记在债务里，新增代码必须过 CI 的「增量闸」）。
    AgentPromptHistory.__table__.create(engine)  # type: ignore[attr-defined]
    logger.info("📝 agent_prompt_history 表已创建（幂等兜底，提示词快照/回滚）")
    return True


def ensure_prompt_template_history_table(engine) -> bool:
    """缺 `prompt_template_history` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    P1-1（问数模板的版本/历史/回滚）。与 `ensure_agent_prompt_history_table` 同一处境：
    🔴 **缺表的失败形态是静默的** —— 读当前模板、编辑、列表全照常（它们只读
    `prompt_templates`），只有**保存**那一步的留档会失败。而留档是 fail-quiet 的
    （见 `prompt/history.py::record`），真正发生的只是「保存成功了、但历史里没有这条」
    ⇒ 回滚在用户最需要它的时候是空的。**建表兜底不可省**。

    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .nl2sql import PromptTemplateHistory

    inspector = sa_inspect(engine)
    if PromptTemplateHistory.__tablename__ in inspector.get_table_names():
        return False
    # 两个索引（`template_id` / `tenant_id`）写在**模型**的列定义里 ⇒ `__table__.create`
    # 自动带上，与迁移那条腿产出同构 schema。⛔ 别只写在迁移里（走兜底的库会缺索引）。
    PromptTemplateHistory.__table__.create(engine)  # type: ignore[attr-defined]
    logger.info("📝 prompt_template_history 表已创建（幂等兜底，模板版本/回滚）")
    return True


# 与迁移 `bb22cc33dd44` 那条腿**逐字一致**（两条腿同构）
_TURN_TASK_ID_DDL = ("task_id", "VARCHAR(12) NOT NULL DEFAULT ''")
_TURN_MAX_ITERS_DDL = ("max_iters", "INT NOT NULL DEFAULT 0")
_TURN_TOTAL_TIMEOUT_DDL = ("total_timeout_ms", "INT NOT NULL DEFAULT 0")
# 🆕 每轮模型正文。与迁移 `f1a2b3c4d5e6_add_agent_turn_rounds.py` **逐字一致**（两条腿同构）。
# 🔴 **可空、无 DEFAULT**（先例 `("visible_roles", "JSON")`）：JSON 列加不上跨库一致的
# DEFAULT，而存量行「当时模型说了什么」本来就不可知 —— 编一个 `'[]'` 会让复盘读到
# 「这一轮模型什么都没说」这个**看起来是事实**的错结论。
_TURN_ROUNDS_DDL = ("rounds", "JSON")
# 🆕 归因列（本轮模型实际看见的方案 id）。与迁移
# `c1d2e3f4a5b6_add_agent_turn_scenario_ids.py` **逐字一致**（两条腿同构）。
# 🔴 与 `_TURN_ROUNDS_DDL` **同一条理由**：可空、无 DEFAULT（JSON 列加不上跨库一致的
# DEFAULT），且存量行「当时挂了哪几条方案」本来就不存在 —— 编一个 `'[]'` 会把
# 「不知道」写成「知道、且一条都没挂」，而这两者在归因上要**分开**（见列注释的三态）。
_TURN_SCENARIO_IDS_DDL = ("scenario_ids", "JSON")
# 🆕 批 13 · **版本列**（`{技能 id: "1.0.0"}`）。与迁移
# `d2e3f4a5b6c7_add_agent_turn_skill_versions.py` **逐字一致**（两条腿同构）。
# 🔴 与上面两条**同一条理由**：可空、无 DEFAULT（JSON 列加不上跨库一致的 DEFAULT），
# 且存量行「当时跑的是哪个版本」本来就不存在 —— 编一个 `'{}'` 会把
# 「不知道」写成「知道、且一条都没挂」，而这两者读侧进**不同**的分组。
_TURN_SKILL_VERSIONS_DDL = ("skill_versions", "JSON")
# 🆕 S10b-B2：答案里那些 ```chart 围栏的已建成 ECharts option。与迁移
# `e3f4a5b6c7d8_add_agent_turn_charts.py` **逐字一致**（两条腿同构）。
# 🔴 与上面三条同一条理由：可空、无 DEFAULT（JSON 列加不上跨库一致的 DEFAULT），
# 且存量行"当时有没有图"本来就不存在 —— 编一个 `'[]'` 会把「不知道」写成「知道、没有图」。
_TURN_CHARTS_DDL = ("charts", "JSON")
# 🆕 P2-①：这一轮 `entity_graph` 产出的研判图（`[{idx, question, seeds, graph,
# legend, stats, steps, truncated, brief, termination}]`）。与迁移
# `b7c8d9e0f1a2_add_agent_turn_graphs.py` **逐字一致**（两条腿同构）。
# 🔴 与上面四条同一条理由：可空、无 DEFAULT，存量行留 NULL = 「没有这个信息」，
# ⛔ 别用 `'[]'` 把「不知道」写成「知道、这一轮没有图」。
_TURN_GRAPHS_DDL = ("graphs", "JSON")

# 与 `alembic/versions/bb22cc33dd44_add_agent_tasks.py::_TASK_HEARTBEAT_DDL` **逐字一致**
# （两条腿同构）。可空 ⇒ 不需要默认值回填，存量行留 NULL = 「从未心跳过」。
_TASK_HEARTBEAT_DDL = ("heartbeat_at", "DATETIME NULL")

# ── 🆕 `waiting_event` 那三列 + 「在场」一列 ─────────────────────────────
# 前三条与迁移 `a8b9c0d1e2f3_add_agent_task_await_columns.py` 逐字一致（两条腿同构）。
# ⚠️ 三个 `await_*` 里只有 `await_deadline` 可空；两个字符串列 `NOT NULL DEFAULT ''`
# 与模型一致 —— 与非空列配套的 `DEFAULT` 是**必须**的：没有它，存量行在
# `ALTER TABLE ADD COLUMN ... NOT NULL` 上直接失败（MySQL 严格模式下报 1364）。
_TASK_AWAIT_KIND_DDL = ("await_kind", "VARCHAR(32) NOT NULL DEFAULT ''")
_TASK_AWAIT_REF_DDL = ("await_ref", "VARCHAR(64) NOT NULL DEFAULT ''")
_TASK_AWAIT_DEADLINE_DDL = ("await_deadline", "DATETIME NULL")
# 「在场」时间戳。可空 ⇒ 无需默认值回填：`NULL` **本身就是有意义的取值**
#（「从未有人看过这条任务」），而它读出来的判定结论是**推通知**（见 `alerts/task_notice.py`）。
_TASK_LAST_VIEWED_DDL = ("last_viewed_at", "DATETIME NULL")


def ensure_agent_task_tables(engine) -> list[str]:
    """缺阶段 2 的三张表（＋ 🆕 批 11 的 `agent_policy_hits`，第四张）时按其模型建表
    （幂等，跨 SQLite/MySQL）。

    防的是「重启新代码但迁移没 upgrade」：缺表的失败形态**各不相同**，且都不是「少个功能」：

    - 缺 `agent_tasks` ⇒ 每次提问都撞缺表 ⇒ **智能调度整页报错**（最响的一处）；
    - 缺 `agent_task_checkpoints` ⇒ **暂停看起来成功了**（状态改得动），但恢复时读不到断点
      ⇒ 任务被静默置 `failed`。这是**最危险的一处**：失败发生在几小时之后、另一个副本上，
      日志里只有一条「断点已失效」，现象与「用户自己删了」完全同形；
    - 缺 `agent_task_decisions` ⇒ 撞上需人工确认的工具时任务卡死在 `waiting_human`，
      而**没有任何待决行可批准** ⇒ 只能靠终止收场。

    🔴 `agent_tasks` 必须**先于**两张子表：这里是逐表 `__table__.create`，
    `create_all` 会拓扑排序而它不会。三张表都没有 FK（见 `models/agent.py`），
    所以顺序在此只是习惯性防守 —— 但保持两条腿 schema 同构更好核对。

    ⚠️ **补列也在本函数里**（`heartbeat_at` + 🆕 `await_kind` / `await_ref` /
    `await_deadline` / `last_viewed_at`）：`__table__.create` 对**已存在**的表
    一个字节都不改 ⇒ 「表是早期版本建的、还没心跳列」那个库只能靠 `_ensure_columns`。
    与 `agent_turns` 那几列的处境同款，只是那些列属于**已存在**的表、这里是
    「表已存在但列是后加的」——从运行期兜底的角度看是**同一件事**。

    🔴 **缺这四列的失败形态是「整个智能调度页 500」**，不是「少个功能」：
    它们是 ORM 映射列，而映射列**必定**进 SELECT ⇒ 缺列 = 1054，
    `AgentTaskStore` 的**每一次**查询都撞。所以这条兜底与
    `ensure_cost_record_cache_columns` 同级，属于「重启即自愈」那一档。

    🆕 **批 11 起多一张 `agent_policy_hits`**（policy 命中计数，§10 ③④）。
    🔴 **它的缺表失败形态与其他几张都不同，而且要更隐蔽**：缺表 ⇒ 计数写不下去。
    若那时按"数不出来就当 0"照走，**升级人审这条政策会静默地从不生效** ——
    而它恰恰是"模型在重复试探"时唯一会喊人的那条路。⇒ 写侧**必须**把这种失败
    记成一条 warning（见 `task_store.bump_policy_hit` 与 `loop._apply_policy_deny`），
    ⛔ 不许静默吞。它跟着 `agent_tasks` 一起建（同一个读者：`AgentTaskStore`）。
    """
    from sqlalchemy import inspect as sa_inspect

    from .agent import AgentPolicyHit, AgentTask, AgentTaskCheckpoint, AgentTaskDecision

    created: list[str] = []
    existing = set(sa_inspect(engine).get_table_names())
    for model in (AgentTask, AgentTaskCheckpoint, AgentTaskDecision, AgentPolicyHit):
        if model.__tablename__ in existing:
            continue
        # ⚠️ `type: ignore[attr-defined]`：循环变量是三个模型的联合类型，mypy 把
        # `__table__` 解析成 `FromClause`（没有 `.create`）。本文件既有的同类循环
        # （`ensure_agent_conversation_tables` 等）也是同一形状，只是那几处记在存量
        # 债务里；新增代码按 CI 的「增量闸」要求必须干净。
        model.__table__.create(engine)  # type: ignore[attr-defined]
        created.append(model.__tablename__)
    # 表若本来就在，补它缺的列（幂等；没有缺列时返回空列表）
    _ensure_columns(engine, AgentTask.__tablename__,
                    [_TASK_HEARTBEAT_DDL,
                     _TASK_AWAIT_KIND_DDL, _TASK_AWAIT_REF_DDL, _TASK_AWAIT_DEADLINE_DDL,
                     _TASK_LAST_VIEWED_DDL])
    if created:
        logger.info(f"🎛️ agent 任务表已创建（幂等兜底）：{', '.join(created)}")
    return created


def ensure_agent_turn_task_columns(engine) -> list[str]:
    """给已有的 `agent_turns` 补任务与观测那几列（`task_id` / `max_iters` /
    `total_timeout_ms` / `rounds` / 🆕 `scenario_ids`，幂等）。

    🔴 **这条兜底不是可选的，理由与建表那条不同**：`create_all` / `__table__.create`
    **只建缺失的表，从不给已有表加列**。`agent_turns` 是阶段 1 就存在的表
    ⇒ 「重启了新代码但迁移没 upgrade」时它**不会**被重建，这几列会一直缺着。

    缺列的失败形态是**静默**的：`task_id` 缺 ⇒ 任务与轮次的子链接断掉（不影响作答）；
    `max_iters` / `total_timeout_ms` 缺 ⇒ 阶段 1 的统计报 1054，**整个驾驶舱打不开**
    （⚠️ 与模型里的 ORM 映射同款理由：映射列**必定**进 SELECT，写侧想降级也做不到）。
    `rounds` 缺 ⇒ 同样是 1054（本轮新加的映射列），只是它只影响的是 Trace 面板那行说明。

    🔴 **函数名里的 `task` 是历史包袱**（它现在补五列，其中四列与 task 无关）——
    ⛔ 别因为名字而把新列加到别处：`base.py::init_meta_db` 调的就是这一个。
    改名要连带 `base.py` 与 `tests/test_meta_schema_self_heal.py`（若存在）。

    ⚠️ `max_iters` / `total_timeout_ms` 的 `DEFAULT 0` = **未知**，与模型注释一致：
    **刻意不回填**（存量行生成时的配置值已不可知，按当前配置编一个会让复盘拿到错数）。
    读侧必须把 `<= 0` 当未知处理。
    ⚠️ `rounds` 是**可空无默认**（不是 `DEFAULT 0` 那种「未知」哨兵）—— 形状天然分得开
    （`NULL` = 这一行没有这个信息，`[]` = 有信息但每轮模型都没说话）。
    """
    added = _ensure_columns(engine, "agent_turns",
                            [_TURN_TASK_ID_DDL, _TURN_MAX_ITERS_DDL,
                             _TURN_TOTAL_TIMEOUT_DDL, _TURN_ROUNDS_DDL,
                             _TURN_SCENARIO_IDS_DDL, _TURN_SKILL_VERSIONS_DDL,
                             _TURN_CHARTS_DDL, _TURN_GRAPHS_DDL])
    # 索引单独补：`_ensure_columns` 只管列（照 `ensure_board_columns` 的分工）
    if added:
        try:
            # ⚠️ 两行分开写（本文件其余同类块是合并写法）—— ruff 的 isort 要求
            # 带别名的多路导入拆行，合并写会报 I001；这里不改别处，只让新增代码干净。
            from sqlalchemy import inspect as sa_inspect
            from sqlalchemy import text as sa_text
            names = {i["name"] for i in sa_inspect(engine).get_indexes("agent_turns")}
            if "ix_agent_turns_task_id" not in names:
                with engine.connect() as conn:
                    conn.execute(sa_text(
                        "CREATE INDEX ix_agent_turns_task_id ON agent_turns (task_id)"))
                    conn.commit()
        except Exception as e:  # noqa: BLE001 —— 兜底自己绝不抛（详情见 docstring）
            logger.warning(f"agent_turns.task_id 索引补建失败（不影响读写正确性）: {e}")
    return added


# ── P1-8：两张 agent 时间列的索引（运行期幂等兜底）────────────────────────
#: (表, 索引名, 列) —— 与迁移 `c0d1e2f3a4b5` **逐字一致**（模型里 `index=True` 是第三条腿）。
_AGENT_TIME_INDEXES = (
    ("agent_turns", "ix_agent_turns_created_at", "created_at"),
    ("agent_conversations", "ix_agent_conversations_updated_at", "updated_at"),
)


def ensure_agent_time_indexes(engine) -> list[str]:
    """给**已存在**的 `agent_turns` / `agent_conversations` 补时间列索引（P1-8，幂等）。

    🔴 为什么必须单独一条：`__table__.create` 只建**缺失的表**，从不给已有表补索引
    —— 「重启了新代码但没跑迁移」是常态，那些库不会凭空长出新索引。缺索引**不报错**，
    只表现为按时间窗的查询（保留清理 / 统计的「最近 N 天」）随历史单调变慢，
    而那是最难被当成 bug 的一档。

    ⛔ 别塞进 `ensure_agent_turn_task_columns`：它只在**加了列**时才补索引（`if added:`），
    而本批不给表加列 ⇒ 塞进去等于永远不执行。
    """
    from sqlalchemy import inspect as sa_inspect
    from sqlalchemy import text as sa_text

    created: list[str] = []
    try:
        tables = set(sa_inspect(engine).get_table_names())
    except Exception as e:  # noqa: BLE001 —— 兜底自己绝不抛（同上一条的先例）
        logger.warning(f"agent 时间索引补建前自省失败（不影响读写正确性）: {e}")
        return created
    for table, idx, col in _AGENT_TIME_INDEXES:
        if table not in tables:
            continue  # 表都不存在：由建表那条腿带着索引一起建，这里不抢
        try:
            if idx in {i["name"] for i in sa_inspect(engine).get_indexes(table)}:
                continue
            with engine.connect() as conn:
                conn.execute(sa_text(f"CREATE INDEX {idx} ON {table} ({col})"))
                conn.commit()
            created.append(idx)
        except Exception as e:  # noqa: BLE001 —— 同上：补索引失败不该拖住启动
            logger.warning(f"{table}.{col} 索引补建失败（不影响读写正确性）: {e}")
    if created:
        logger.info(f"🎛️ agent 时间列索引已补建（幂等兜底）：{', '.join(created)}")
    return created


# ── 🆕 批 11：`agent_task_decisions` 补「为什么轮到人来批」那两列 ──────────
# ⚠️ 与迁移 `c3d4e5f6a7b8_add_agent_task_decision_reason.py` **逐字一致**（两条腿同构）。
# 🔴 两个字符串列都 `NOT NULL DEFAULT ''`：与非空列配套的 `DEFAULT` 是**必须**的 ——
# 没有它，存量行在 `ALTER TABLE ADD COLUMN ... NOT NULL` 上直接失败（MySQL 严格模式 1364）。
# 而回填的 `''` **恰好就是它本来的语义**（批 11 之前没有政策升级这条路）⇒
# ⛔ 别改成可空：那会凭空造出「不知道是不是政策升级」这第三个状态，而它今天**不可达**。
_DEC_REASON_CODE_DDL = ("reason_code", "VARCHAR(48) NOT NULL DEFAULT ''")
_DEC_REASON_DDL = ("reason", "VARCHAR(512) NOT NULL DEFAULT ''")


def ensure_agent_task_decision_columns(engine) -> list[str]:
    """给已有的 `agent_task_decisions` 补 `reason_code` / `reason`（批 11 · V3，幂等）。

    🔴 **这条兜底不是可选的**：`__table__.create` 只建缺失的**表**、从不给已有表加列
    ⇒「重启了新代码但没迁移」时这两列会一直缺着，而它们是**映射列** ⇒
    **必定**进每一条 SELECT。缺列的失败形态因此不是"少了个字段"，是
    `PendingDecisions` 那个查询整个报错（1054）⇒ **审批界面打不开**，
    而那时任务正卡在 `waiting_human` 上等人 —— 用户看到的是一屏报错，
    没有一个字提到"其实是缺列"。

    ⚠️ 与 `ensure_agent_turn_task_columns` 同款历史包袱：这条腿**只管加列**，
    建表是 `ensure_agent_task_tables` 的事 ⇒ `base.py` 里的调用顺序**必须**
    「先建表、后补列」（表还不存在时这条的自省会直接抛）。
    ⛔ 别把它并进 `ensure_agent_task_tables`：那条腿一次 `__table__.create` 就完了，
    加列它做不到（这正是本文件里"建表腿"与"补列腿"分成两族的原因）。

    ⚠️ 返回的是**真正加上去的列名**（幂等）：第二次调用返回 `[]`。
    """
    return _ensure_columns(engine, "agent_task_decisions",
                           [_DEC_REASON_CODE_DDL, _DEC_REASON_DDL])


# ── 幂等补列：cost_records 加「前缀缓存命中数」（成本口径 ①，2026-09-26） ──

# 🔴 与 `models/cost.py::CostRecord.cached_tokens` 和 alembic `d4e5f6a7b8c9` 那条腿**同构**。
# 「**可空、无默认值**」是这条 DDL 的全部要点，⛔ 别顺手写成 `INTEGER NOT NULL DEFAULT 0`：
#   · `NULL` = **不知道**（历史行 / 该 provider 不上报缓存）—— 前端必须显示成「—」
#   · `0`    = **确实一次都没命中**
# 写成 NOT NULL DEFAULT 0 会把前者**静默**变成后者，而对 ollama / poweragent / dify /
# fastgpt 这些自造 metadata、不上报缓存的 provider，**每一次调用**都会发生这件事。
# ⚠️ 列名还要与 `cost/store.py::_CACHE_COL_NAME` 逐字一致（那边用它做降级写入的判据）。
_COST_RECORD_CACHE_DDL = ("cached_tokens", "INTEGER NULL")


def ensure_cost_record_cache_columns(engine) -> list[str]:
    """给已有 cost_records 表补 cached_tokens 列（幂等，跨 SQLite/MySQL）。

    与 `ensure_crawl_run_*_columns` 同一模式：`create_all` 不碰已有表，先自省再 ALTER。
    防「重启新代码但迁移未 upgrade」时成本页与预算巡检缺列报错。

    🔴 **这条腿的失败形态是本文件所有 `ensure_*` 里最坏的一种**：别的腿丢掉的是一个页面，
    这条丢掉的是**整个成本模块**（读写全停 + 钱的执行）—— ORM 一旦声明了这一列，
    它就在**每一条**语句里（含 `_ensure_loaded()` 里 `_has_records()` 那句 `count(*)` 探针）：
    连建成本模型都建不了、`get_all_records()` 抛、`_insert_record()` 的 INSERT 抛。
    而 `get_all_records()` 是 `background.run_cost_patrol` 的**唯一数据源**，巡检体整个包在
    `except Exception → logger.warning` 里 ⇒ 预算预警与 `limit_action="block"`
    自动停用会**永久静默停摆**（每个周期只留一条 warning，界面上完全看不出来），
    同时**每一笔成本都记不进去**。
    🔴 **写侧没有兜底，也不该有**：实测「去掉该字段再写一次」做不到 ——
    `session.add(CostRecordORM(**data))` 是 ORM 对象，映射过的列**无论 kwargs 里有没有**
    都会进 SQL。⇒ 唯一出路是让本函数**成功** ⇒ `base.py` 那条 warning **点名了后果**，
    而且文案不能只写「补列失败」（也不能写成「只丢一列展示字段」，那是假的）。
    详见 `docs/archive/cost-cache-token-design.md` §7。

    ⚠️ 先查 `get_table_names()`：表还不存在时 `_ensure_columns` 里的 `get_columns` 会抛
    `NoSuchTableError`（照 `ensure_crawl_run_continuous_columns` 那道守卫的写法）。
    表不存在是**正常**的（`create_all` 那条腿随后会按 ORM 建出来，自带这一列），
    不该在这里报警。
    """
    from sqlalchemy import inspect as sa_inspect

    if "cost_records" not in sa_inspect(engine).get_table_names():
        return []
    return _ensure_columns(engine, "cost_records", [_COST_RECORD_CACHE_DDL])


#: `agent_eval_items` 的人工评分三列（与模型 `AgentEvalItem` 逐字同构）。
#: 🔴 **NOT NULL DEFAULT ''**：空串 = "还没评"这个**已知状态**（存量行也一样），
#: ⛔ 不是"信息不存在" ⇒ 与 `_TURN_ROUNDS_DDL` 的 `JSON`（可空）刻意相反。
_EVAL_ITEM_RATING_COLS = [
    ("rating", "VARCHAR(8) NOT NULL DEFAULT ''"),
    ("rated_by", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("rated_at", "DATETIME"),
]


def ensure_agent_eval_tables(engine) -> list[str]:
    """缺 `agent_eval_*` 四张表（＋ `agent_config_changes`，批 14b）时按其模型建表（幂等，跨 SQLite/MySQL）。批 12。

    防的是「重启新代码但迁移没 upgrade」。🔴 **失败形态是静默的**，与
    `ensure_agent_prompt_history_table` 同一处境：评估集的**读**面（列表、详情）在表缺失时
    只是**列不出东西**，界面看着像"还没有评估集"；真正会炸的是**写**面 —— 而那时用户
    已经录完 20 条用例、点了保存才看到 500。更坏的一种：留档那步被上层 `try/except`
    吞掉（本仓 SSE/落库的既有姿势）⇒ **保存"成功"了，回放时却读不到**。

    🔴 **顺序**：五张表之间**没有外键**，所以顺序不影响成败（逐表 `__table__.create`
    不拓扑排序，见本文件既有的那段说明）；仍按 sets → cases → runs → items →
    changes 建，只为日志好读。

    🆕 **批 14b 起多一张 `agent_config_changes`**（第五张）：它是评估时间线的**尾端**
    （"改了但还没跑回放"那一格），与评估集同一读者、同一生命周期、同一不入 TTL 的理由。
    ⚠️ 它**不在** `agent_eval_*` 这个前缀下 ⇒ 上面那句 `get_table_names()` 的
    逐表守卫对它**同样适用**（守卫是按 `__tablename__` 逐表判的，⛔ 不是按前缀）。
    🔴 别按"前缀对不对"去判断该不该挂进来 —— 判据是**读者与生命周期**。

    🔴 **五张表都不入 TTL**（`agent/retention.py`）—— 评估集是长期资产，
    被现有 30 天口径清理掉等于评估体系归零。若日后要清理，必须**单独定口径**。
    这里不做任何保证，只在此记一笔，⛔ 免得下一个人以为"忘了加进 TTL"。

    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .agent_eval import (
        AgentConfigChange,
        AgentEvalCase,
        AgentEvalItem,
        AgentEvalRun,
        AgentEvalSet,
    )

    created: list[str] = []
    inspector = sa_inspect(engine)
    existing = set(inspector.get_table_names())
    # 🔴 索引（含两个复合索引）全部写在**模型**的列定义 / `__table_args__` 里
    # ⇒ `__table__.create` 自动带上，与迁移 `e7f8a9b0c1d2` 那条腿产出**同构** schema
    # （`tests/test_alembic_agent_eval_migration.py` 用集合比较钉这条）。
    # ⛔ 别把索引挪到只写在迁移里：走兜底的库会缺索引。
    # ⚠️ `type: ignore[attr-defined]`：mypy 把 `__table__` 解析成 `FromClause`
    # （没有 `.create`）—— 与本文件既有那几处同一形状。
    for model in (AgentEvalSet, AgentEvalCase, AgentEvalRun, AgentEvalItem,
                  AgentConfigChange):
        if model.__tablename__ in existing:
            continue
        model.__table__.create(engine)  # type: ignore[attr-defined]
        created.append(model.__tablename__)
    # 🔴 **表已在 ≠ 列已在**：人工评分三列是后加的，而 `__table__.create` 对已存在的表
    # 一个字节都不改。它们是 ORM 映射列 ⇒ 必定进 SELECT ⇒ 缺列 = 1054，
    # **效果评估的所有读面**（列表 / 报告 / 对比）当场 500，不是"少个功能"。
    _ensure_columns(engine, AgentEvalItem.__tablename__, _EVAL_ITEM_RATING_COLS)
    if created:
        logger.info(f"📊 agent 评估表已创建（幂等兜底，批 12）：{', '.join(created)}")
    return created


def ensure_nl2sql_eval_tables(engine) -> list[str]:
    """缺 `nl2sql_eval_*` 五张表时按其模型建表（幂等，跨 SQLite/MySQL）。

    防的是「重启新代码但迁移没 upgrade」。失败形态与 `ensure_agent_eval_tables`
    同一处境，但**更静默**：评估的读面在表缺失时只是列不出东西，界面看着像
    "还没跑过评估"；真正会炸的是**写**面 —— 用户录完一批用例点保存才 500，
    或者 CLI 跑到第一条用例才 `no such table`。

    ⚠️ 五张表之间**没有外键**，逐表 `__table__.create` 不需要拓扑排序；仍按
    sets → cases → runs → items → reviews 建，只为日志好读。索引全部写在模型上
    （`__table_args__`）⇒ 走兜底的库与迁移产出同构 schema。

    🔴 五张表都**不入 TTL**（理由见 `models/nl2sql_eval.py` 抬头）。
    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .nl2sql_eval import (
        NL2SQLEvalCase,
        NL2SQLEvalItem,
        NL2SQLEvalReview,
        NL2SQLEvalRun,
        NL2SQLEvalSet,
    )

    created: list[str] = []
    inspector = sa_inspect(engine)
    existing = set(inspector.get_table_names())
    for model in (NL2SQLEvalSet, NL2SQLEvalCase, NL2SQLEvalRun, NL2SQLEvalItem,
                  NL2SQLEvalReview):
        if model.__tablename__ in existing:
            continue
        model.__table__.create(engine)  # type: ignore[attr-defined]
        created.append(model.__tablename__)
    if created:
        logger.info(f"📊 NL2SQL 评估表已创建（幂等兜底）：{', '.join(created)}")
    # 🔴 **已存在的表补列**（A2）：`create_all` 只建缺的表，**不会**给已有表加列 ⇒
    # create_all 模式的部署上，评估一开跑就是 `Unknown column metric_hit`
    # （界面只看到「批次失败」）。与 `ensure_board_columns` 同一做法：
    # MySQL 没有 `ADD COLUMN IF NOT EXISTS`，先自省再 ALTER。
    if "nl2sql_eval_items" in existing:
        from sqlalchemy import text as sa_text

        have = {c["name"] for c in inspector.get_columns("nl2sql_eval_items")}
        # (列名, DDL 类型) —— 历次加列都在这一处补：A2 的指标两列 + C 批的归因三列
        # + 宽松判据一列。
        # ⛔ 别只加列不改这里：create_all 模式（用户服务器）没有 alembic 兜底，
        # 缺一列 = ORM 映射列进 SELECT ⇒ 整批评估读面 500、写面第一条就死。
        new_cols = (
            ("metric_hit", "BOOLEAN"),
            ("metric_first", "BOOLEAN"),
            ("cause", "VARCHAR(32)"),
            ("cause_detail", "VARCHAR(255)"),
            ("semantic_terms", "INTEGER"),
            # 宽松判据（多出展示列算对）：与严格 `result_match` 并列上报。
            ("relaxed_match", "BOOLEAN"),
        )
        added = [c for c, _t in new_cols if c not in have]
        if added:
            _types = dict(new_cols)
            with engine.connect() as conn:
                for col in added:
                    conn.execute(sa_text(
                        f"ALTER TABLE nl2sql_eval_items ADD COLUMN {col} {_types[col]}"))
                conn.commit()
            logger.info(f"📊 nl2sql_eval_items 表补列：{', '.join(added)}")
    return created


def ensure_agent_memory_table(engine) -> bool:
    """缺 `agent_memories` 表时按其模型建表（幂等，跨 SQLite/MySQL）。长期记忆，批 1。

    🔴 **这条兜底比本文件大多数同款更不可省，因为它防的失败形态是"整条功能静默不存在"。**
    记忆的**读**（注入，`loop.py` 的 `_HISTORY_FRAME` 那一块）与**写**（抽取，对话终局）
    两条路都是**刻意 fail-quiet** 的 ——
    注入失败绝不能带崩作答（§5.1），抽取失败不许冒泡（§6.1，照 `append_turn` 返回 `bool`
    的先例）。两条都 fail-quiet 叠在一起 ⇒ **缺表的表现与"这个人今天还没攒下记忆"
    逐字相同**：界面正常、日志正常、模型答得也对，只是记忆功能一个字都没生效。
    与 `ensure_mcp_ext_calls_table` / `ensure_agent_prompt_history_table` 同一理由：
    **「设计上 fail-quiet」与「忘了跑迁移」长得一样** ⇒ 只能靠这条腿兜。

    ⚠️ **它不挂在 `ensure_agent_task_tables` 上**（那是任务族），也**不是**按
    `agent_*` 前缀归类的 —— 判据是**读者与生命周期**（`ensure_agent_eval_tables`
    里那段话：⛔ 别按"前缀对不对"去判断该不该挂进来）。记忆的读者是记忆自己的 store，
    生命周期是**长期资产**（⛔ 不入 TTL，见 `agent/retention.py` 顶部），
    与任务族/会话族都不同 ⇒ 单开一条腿。

    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .agent_memory import AgentMemory

    inspector = sa_inspect(engine)
    if AgentMemory.__tablename__ in inspector.get_table_names():
        return False
    # 🔴 三个索引都写在**模型**里（列上的 `index=True` + `__table_args__` 两处）
    # ⇒ `__table__.create` 自动带上，与迁移 `d5e6f7a8b9c0` 那条腿产出**同构** schema
    # （`tests/test_alembic_agent_memory_migration.py` 用集合比较钉这条）。
    # ⛔ 别把索引挪到只写在迁移里：走兜底的库会缺索引。
    # ⚠️ `type: ignore[attr-defined]`：mypy 把 `__table__` 解析成 `FromClause`
    # （没有 `.create`）—— 与本文件既有那几处同一形状。
    AgentMemory.__table__.create(engine)  # type: ignore[attr-defined]
    logger.info("🧠 agent_memories 表已创建（幂等兜底，长期记忆）")
    return True


def ensure_agent_attachment_table(engine) -> bool:
    """缺 `agent_attachments` 表时按其模型建表（幂等，跨 SQLite/MySQL）。会话附件，A1a。

    🔴 **与 `ensure_agent_memory_table` 的失败形态相反，所以它同样不可省。**
    记忆的两条路都是 fail-quiet ⇒ 缺表表现成"这个人还没攒下记忆"（**静默**）；
    附件相反 —— 上传端点是 **fail-loud** 的（用户当场看到失败，§10.2），
    缺表的表现是「点上传报 500」。⚠️ **但那个 500 的文案里一个字都不会提到缺表**
    ⇒ 排查会从"文件格式不对"一路查到"磁盘权限"，**成本比静默更高**。
    与 `ensure_mcp_ext_calls_table` 同一理由：**报出来的错指不到真正的原因**。

    ⚠️ **它不挂在 `ensure_agent_conversation_tables` 上**，也不是按 `agent_*` 前缀
    归类的 —— 判据是**读者与生命周期**（照 `ensure_agent_memory_table` 那段话：
    ⛔ 别按"前缀对不对"判断该不该挂进来）。附件的读者是附件自己的 store，
    生命周期是**随对话 + 30 天 TTL**（与记忆那张"长期资产"刻意相反），
    与任务族/会话族/记忆族都不同 ⇒ 单开一条腿。

    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .agent_attachment import AgentAttachment

    inspector = sa_inspect(engine)
    if AgentAttachment.__tablename__ in inspector.get_table_names():
        return False
    # 🔴 三个索引都写在**模型**里（列上的 `index=True` + `__table_args__` 两处）
    # ⇒ `__table__.create` 自动带上，与迁移 `e6f7a8b9c0d1` 那条腿产出**同构** schema
    # （`tests/test_alembic_agent_attachment_migration.py` 用集合比较钉这条）。
    # ⛔ 别把索引挪到只写在迁移里：走兜底的库会缺索引。
    AgentAttachment.__table__.create(engine)  # type: ignore[attr-defined]
    logger.info("📎 agent_attachments 表已创建（幂等兜底，会话附件）")
    return True


# ── 🆕 2026-10-07：`agent_attachments` 补「卸下」那一列 ────────────────────
# ⚠️ 与迁移 `e8f9a0b1c2d3_add_agent_attachment_detached.py` **逐字一致**（两条腿同构）。
# 🔴 **可空、无 `DEFAULT`**：`NULL` = 挂着 —— 那**恰好就是存量行的语义**
#   （这一列之前不存在 ⇒ 每一份都是挂着的）⇒ 零回填、零行为变更。
#   ⚠️ 也正因如此这里**不能**写成 `NOT NULL DEFAULT 0` 那种"未知"哨兵：本列没有"未知"
#   这一档，而 `DEFAULT 0` 在 `DateTime` 列上会造出一个**假的**时间点。
_ATT_DETACHED_DDL = ("detached_at", "DATETIME NULL")


def ensure_agent_attachment_columns(engine) -> list[str]:
    """给已有的 `agent_attachments` 补 `detached_at`（幂等）。

    🔴 **这条兜底与建表那条理由不同，同样不可省**：`__table__.create` **只建缺失的表，
    从不给已有表加列**。本表是 A1a 就存在的 ⇒ 「重启了新代码但迁移没 upgrade」时
    它**不会**被重建，这一列会一直缺着。

    缺列的失败形态是 **fail-loud 但指不到原因**：ORM 声明了这一列之后它就在**每一条**
    语句里（映射列必定进 `SELECT` —— 同 `cost_records.cached_tokens` 那条腿写下的理由）
    ⇒ 查询直接 1054，表现成「附件条一直空」+「点上传报 500」，而 500 的文案里
    **一个字都不会提到缺列**。与 `ensure_agent_attachment_table` 是同一个处境：
    **报出来的错指不到真正的原因**。

    ⚠️ 「重启了新代码但没跑迁移」在本仓是**常态**（现场：`alembic_version` 停在
    `e7f8a9b0c1d2`，而 head 已经到 `e6f7a8b9c0d1`，中间压着 5 条）⇒ 这条腿是升级后
    **唯一**的自动修复路径，⛔ 别因为它"看起来只是补一列"而省掉。

    ⚠️ **调用方必须先保证表在**（`_ensure_columns` 自省一个不存在的表会抛
    `NoSuchTableError`）—— `base.py::init_meta_db` 里两条腿的**先后顺序**就是这个约束。
    """
    return _ensure_columns(engine, "agent_attachments", [_ATT_DETACHED_DDL])


def ensure_catalog_tables(engine) -> list[str]:
    """缺 `data_assets` / `data_lineage_edges` 时按其模型建表（幂等，跨 SQLite/MySQL）。

    防的是「重启新代码但迁移没 upgrade」。这两张表是资产台账（数据地图）的落点，
    也是本仓**唯二没有运行期兜底**的台账表 —— 缺表的失败形态是数据地图首屏直接
    `Table ... doesn't exist`（ORM 的映射列必定进 SELECT），而那条报错里
    没有任何线索指向「升级没跑完」，用户看到的是「数据地图坏了」。

    ⚠️ 两张表之间**没有外键**，逐表 `create` 不需要拓扑排序。
    🔴 **必须排在 `ensure_lineage_ref_key` 之前**：那条腿自省这张表补 `ref_key`
    并建唯一索引；表不存在时它直接返回（`create_all` 那条腿会建成完整形状）。
    先建表 ⇒ 那条腿退化成 no-op，索引随模型一起建好。
    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    from .catalog import DataAsset, DataLineageEdge

    created: list[str] = []
    existing = set(sa_inspect(engine).get_table_names())
    for model in (DataAsset, DataLineageEdge):
        if model.__tablename__ in existing:
            continue
        model.__table__.create(engine)  # type: ignore[attr-defined]
        created.append(model.__tablename__)
    if created:
        logger.info(f"🗂 资产台账表已创建（幂等兜底）：{', '.join(created)}")
    return created


# ── 🆕 2026-10-25：`data_lineage_edges` 补 `ref_key`（唯一索引从五列搬到哈希上）──
# 🔴 为什么必须补这一列：旧模型把唯一索引直接建在
#   `tenant_id + edge_kind + from_ref(512) + to_ref(512) + task_id` 上，
#   MySQL/utf8mb4 下是 4736 字节 > InnoDB 3072 上限 ⇒ `ERROR 1071`，
#   **索引在 MySQL 上根本建不出来**；SQLite 不限制，所以测试全绿、线上静默缺索引。
#   缺了唯一索引不报错，只是同一身份会落下多行（幂等写入退化成追加）。
# ⚠️ 与迁移 `d2e3f4a5b6c8_add_lineage_ref_key.py` **逐字一致**（两条腿同构）。
_LINEAGE_REF_KEY_DDL = ("ref_key", "VARCHAR(64) NOT NULL DEFAULT ''")
_LINEAGE_UX_NAME = "ux_data_lineage_identity"
_LINEAGE_UX_COLS = ["tenant_id", "ref_key"]


def ensure_lineage_ref_key(engine) -> list[str]:
    """给已有的 `data_lineage_edges` 补 `ref_key` + 回填 + 建唯一索引（幂等）。

    返回实际做了的动作（`add_column` / `backfill` / `drop_old_index` /
    `create_unique_index`），供启动日志与用例断言。空列表 = 形状已经是对的。

    🔴 **回填出的键必须和 `admin/lineage.py::lineage_ref_key` 逐字节一致**，
    否则存量行与新写入行会算成两种身份 ⇒ 唯一索引拦不住重复。所以这里**直接调用**
    那个函数，⛔ 不在这里再抄一份哈希逻辑（迁移里那份冻结副本由用例钉住）。

    ⚠️ 表不存在 ⇒ 直接返回：`create_all` 那条腿会建成完整形状，没有可补的对象。
    ⚠️ **回填后若已有重复身份 ⇒ 不建唯一索引**（建会直接失败），只告警并列出条数。
    这种重复只可能来自"索引从未真正建出来"的历史库，要人决定保留哪一行，
    ⛔ 兜底代码不许替人删数据。
    """
    from sqlalchemy import Index, MetaData, Table
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    table = "data_lineage_edges"
    if table not in sa_inspect(engine).get_table_names():
        return []

    actions: list[str] = []
    cols = {c["name"] for c in sa_inspect(engine).get_columns(table)}
    if "ref_key" not in cols:
        _ensure_columns(engine, table, [_LINEAGE_REF_KEY_DDL])
        actions.append("add_column")

    from ..admin.lineage import lineage_ref_key

    filled = 0
    with engine.connect() as conn:
        rows = conn.execute(sa_text(
            f"SELECT id, tenant_id, edge_kind, from_ref, to_ref, task_id "
            f"FROM {table} WHERE ref_key IS NULL OR ref_key = ''")).fetchall()
        for r in rows:
            conn.execute(
                sa_text(f"UPDATE {table} SET ref_key = :k WHERE id = :id"),
                {"k": lineage_ref_key(r.tenant_id, r.edge_kind, r.from_ref,
                                      r.to_ref, r.task_id), "id": r.id},
            )
            filled += 1
        conn.commit()
    if filled:
        actions.append("backfill")
        logger.info(f"📋 {table} 回填 ref_key: {filled} 行")

    meta = MetaData()
    t = Table(table, meta, autoload_with=engine)
    ix = next((i for i in t.indexes if i.name == _LINEAGE_UX_NAME), None)
    if ix is not None and [c.name for c in ix.columns] != _LINEAGE_UX_COLS:
        # 旧形状（五列）—— 在 MySQL 上它建不出来，在 SQLite 上会挡住建新索引
        ix.drop(engine)
        actions.append("drop_old_index")
        ix = None
    if ix is None:
        with engine.connect() as conn:
            dup = int(conn.execute(sa_text(
                f"SELECT COUNT(*) FROM (SELECT tenant_id, ref_key FROM {table} "
                f"GROUP BY tenant_id, ref_key HAVING COUNT(*) > 1) d")).scalar() or 0)
        if dup:
            logger.warning(
                f"⚠️ {table} 有 {dup} 组重复身份（ref_key 相同）⇒ **跳过**唯一索引 "
                f"{_LINEAGE_UX_NAME}；需人工决定保留哪一行后再建索引")
        else:
            Index(_LINEAGE_UX_NAME, t.c.tenant_id, t.c.ref_key, unique=True).create(engine)
            actions.append("create_unique_index")
    return actions
