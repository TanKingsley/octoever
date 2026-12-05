"""
Metadata database engine and session factory (singletons).

Follows the project's existing singleton-with-lock pattern
(see get_cost_store, get_extraction_store, etc.).
"""

from __future__ import annotations

import logging
import threading

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from ..config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


# ── Engine singleton ──────────────────────────────────────────────────

_meta_engine: Engine | None = None
_engine_lock = threading.Lock()


def get_meta_engine() -> Engine:
    global _meta_engine
    if _meta_engine is None:
        with _engine_lock:
            if _meta_engine is None:
                _meta_engine = create_engine(
                    settings.meta_database_url,
                    echo=False,
                    pool_size=5,
                    max_overflow=10,
                    pool_recycle=1800,
                    pool_pre_ping=True,
                )
    return _meta_engine


# ── Session factory singleton ─────────────────────────────────────────

_MetaSessionFactory: sessionmaker | None = None
_session_lock = threading.Lock()


def _get_meta_session_factory() -> sessionmaker:
    global _MetaSessionFactory
    if _MetaSessionFactory is None:
        with _session_lock:
            if _MetaSessionFactory is None:
                _MetaSessionFactory = sessionmaker(bind=get_meta_engine())
    return _MetaSessionFactory


def get_meta_session() -> Session:
    """Return a new SQLAlchemy Session.  Caller is responsible for closing it."""
    return _get_meta_session_factory()()


# ── Convenience (dev / testing only) ──────────────────────────────────

def init_meta_db() -> None:
    """Create all tables if they don't exist (first-run / dev bootstrap).

    If the database is already managed by Alembic (an ``alembic_version`` table
    is present), this becomes a no-op so ``create_all`` never fights migrations.
    Production should run ``alembic upgrade head``; this path only bootstraps a
    fresh dev database.
    """
    engine = get_meta_engine()
    alembic_managed = False
    try:
        from sqlalchemy import inspect
        if "alembic_version" in inspect(engine).get_table_names():
            alembic_managed = True
            logger.info("检测到 alembic_version 表，跳过 create_all（schema 由 Alembic 管理）")
    except Exception:
        # 无法自省（如空 URL / 未连接）时仍尝试 create_all，兼容旧行为
        pass
    if not alembic_managed:
        Base.metadata.create_all(bind=engine)
    # create_all 不会给已存在的表加列；boards 补 owner/visibility 等策展字段（幂等，逐列检查后 ALTER）。
    # 在 alembic 与 create_all 两种模式下都执行，防「重启新代码但迁移未升级」时看板接口缺列 502。
    try:
        from .utilities import ensure_board_columns
        ensure_board_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ boards 表补列失败（不影响启动，后续操作可能缺列）: {e}")
    # shares 补 kind/cards（单卡 / 整板合集分享）
    try:
        from .utilities import ensure_share_columns
        ensure_share_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ shares 表补列失败（不影响启动，后续操作可能缺列）: {e}")
    # 🆕 文件分享 `file_shares`（匿名只读链接，sid 即凭证）。
    # 🔴 缺表的失败形态是**点「分享」当场 500**：写路径没有 fail-soft，
    #    报错是 `(1146) Table ... doesn't exist`，文案里不指向「库没升级」。
    #    用户服务器有 `alembic_version`（停在三个月前）⇒ `create_all` 永远跳过 ⇒
    #    **只有这条腿能建出来**（2026-11-08 实测就撞在这里）。
    try:
        from .utilities import ensure_file_shares_table
        ensure_file_shares_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ file_shares 建表失败（不影响启动；但**点「分享」直接 500**，"
            f"报错里只有表名、不指向升级未跑）: {e}")
    # 🆕 实体归一留痕 `entity_graph_merges`（E7）：确认/驳回/撤消。
    # 🔴 与 `file_shares` 同形状：缺表 ⇒ 点「确认」当场 500（1146），启动全绿。
    try:
        from .utilities import ensure_entity_graph_merges_table
        ensure_entity_graph_merges_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ entity_graph_merges 建表失败（不影响启动；但点「确认同一人」会 500）: {e}")
    # 🆕 研判运行台账 `entity_graph_runs`（E8）。
    # 🔴 缺表**不报错**（写台账 fail-soft）⇒ 台账静默为空，只有日志里的 1146。
    try:
        from .utilities import ensure_entity_graph_runs_table
        ensure_entity_graph_runs_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ entity_graph_runs 建表失败（研判照跑；但运行台账会是空的）: {e}")
    # 🆕 全库串并挖掘快照 `entity_graph_similarity_snapshots`。
    # 🔴 缺表同样**静默**：挖掘 fail-soft、串并屏只说「还没挖过」⇒ 必须这条腿。
    try:
        from .utilities import ensure_entity_graph_similarity_snapshots_table
        ensure_entity_graph_similarity_snapshots_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ entity_graph_similarity_snapshots 建表失败"
            f"（研判照跑；但全库挖掘的结果无处可存）: {e}")
    # 🆕 串并案处置 `entity_graph_cluster_decisions`（专题屏）。
    # 🔴 缺表 ⇒ 点「确认并案」当场 500（1146），启动全绿 —— 与 E7 同形状。
    try:
        from .utilities import ensure_entity_graph_cluster_decisions_table
        ensure_entity_graph_cluster_decisions_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ entity_graph_cluster_decisions 建表失败（研判照跑；但串并案处置点不动）: {e}")
    # 🆕 台账补 `pack_version`（驾驶舱）：只加列，老行保持空串。
    # 🔴 缺这一腿 ⇒ 重启后读台账当场 AttributeError（总览/驾驶舱一起 500）。
    try:
        from .utilities import ensure_entity_graph_run_pack_version_column
        ensure_entity_graph_run_pack_version_column(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ entity_graph_runs.pack_version 补列失败（总览/驾驶舱读台账会报错）: {e}")
    # 🆕 A9 台账补 `trigger` / `plan_id`（定时计划的来源 + 每日上限）。
    # 🔴 缺这一腿 ⇒ 重启后 `count_since` / 总览读台账当场 AttributeError（500）。
    try:
        from .utilities import ensure_entity_graph_run_trigger_columns
        ensure_entity_graph_run_trigger_columns(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ entity_graph_runs.trigger/plan_id 补列失败（定时计划与总览分组会报错）: {e}")
    # 🆕 台账补 `labels_evaluated` / `labels_reason`（预警流三态）。
    # 🔴 缺这一腿 ⇒ 重启后预警流读面读台账当场 AttributeError（总览 500）；
    #    或者把「没判标签」读成「0 命中」⇒ 界面把未知画成平安。
    try:
        from .utilities import ensure_entity_graph_run_labels_columns
        ensure_entity_graph_run_labels_columns(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ entity_graph_runs.labels_* 补列失败（预警流三态会报错）: {e}")
    # 🆕 S5 串并相似度：台账四列 + 处置表 `members`。
    # 🔴 缺台账列 ⇒ 重启后读台账当场 AttributeError（总览/驾驶舱一起 500）；
    #    缺 `members` ⇒ S6 回测导出拿到的簇成员恒空（只能猜，静默错标）。
    try:
        from .utilities import (
            ensure_entity_graph_cluster_decision_members_column,
            ensure_entity_graph_run_similarity_columns,
        )
        ensure_entity_graph_run_similarity_columns(engine)
        ensure_entity_graph_cluster_decision_members_column(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ entity_graph_runs.similarity_* / decisions.members 补列失败"
            f"（串并台账与 S6 回测会缺数据）: {e}")
    # 🆕 B0 类型治理 `case_type_governance`。
    # 🔴 缺表 ⇒ 治理页 /scan、/propose 当场 500（1146）；启动全绿。
    try:
        from .utilities import (
            ensure_case_type_governance_table,
            ensure_case_type_governance_taxonomy_columns,
            ensure_case_type_override_table,
        )
        ensure_case_type_governance_table(engine)
        ensure_case_type_governance_taxonomy_columns(engine)
        ensure_case_type_override_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ case_type_governance 建表/补列失败（B0 类型治理不可用）: {e}")
    # 🆕 批 1：重点人员主索引（派生表）。
    # 🔴 缺表时人员页 500；启动兜底与迁移同构。
    try:
        from .personnel import (
            ensure_personnel_override_columns, ensure_personnel_tables,
            ensure_personnel_victim_age_column,
            ensure_personnel_watch_columns,
        )

        ensure_personnel_tables(engine)
        ensure_personnel_override_columns(engine)
        ensure_personnel_watch_columns(engine)
        ensure_personnel_victim_age_column(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ person_master / person_case_links / person_identifiers / "
            f"person_relations 建表失败（重点人员页不可用）: {e}")
    # 🆕 批 3：布控规则/命中（派生表）。
    try:
        from .control import ensure_control_hit_columns, ensure_control_tables

        ensure_control_tables(engine)
        ensure_control_hit_columns(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ control_rules / control_hits 建表失败（布控页不可用）: {e}")
    # 🆕 S8a 案例知识条目 `entity_graph_case_knowledge`。
    # 🔴 缺表时确认并案照常成功（草稿是旁路 fail-soft）⇒ 只有日志里的 1146，
    #    表征是「案例知识」永远空，没有任何用户可见报错。
    try:
        from .utilities import ensure_entity_graph_case_knowledge_table
        ensure_entity_graph_case_knowledge_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ entity_graph_case_knowledge 建表失败"
            f"（确认并案照常；但案例知识条目永远是空的）: {e}")
    # 🆕 研判预警流 `inv_alerts` / `inv_alert_hits`（2026-11-29）。
    # 🔴 缺表时写预警 fail-soft（研判照跑），但预警流永远是空的、只有日志里的 1146
    #    ⇒ 必须靠这两条腿（生产不跑 alembic）。
    try:
        from .utilities import ensure_inv_alerts_table, ensure_inv_alert_hits_table
        ensure_inv_alerts_table(engine)
        ensure_inv_alert_hits_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ inv_alerts / inv_alert_hits 建表失败（研判照跑；但预警流会是空的）: {e}")
    # 🆕 数据源探测流水 `inv_ds_probes`：缺表只是没有 24h 可用率（读面给 null）。
    try:
        from .utilities import ensure_inv_ds_probes_table
        ensure_inv_ds_probes_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ inv_ds_probes 建表失败（数据源卡片没有可用率，可用率显示为 null）: {e}")
    # conversation_turns / query_history 补 rag_meta（RAG 召回证据 + 片段持久化）
    try:
        from .utilities import ensure_rag_meta_columns
        ensure_rag_meta_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ rag_meta 补列失败（不影响启动，后续 RAG 证据不落库）: {e}")
    # extraction_results 补 review_reason（PIPL 敏感字段闸门标记）
    try:
        from .utilities import ensure_extraction_review_columns
        ensure_extraction_review_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ extraction_results 补列失败（不影响启动，后续敏感字段命中标记不落库）: {e}")
    # 🆕 批 3：prompt_templates 补 owner / scope / kind（报告提示词管理层的个人可建）
    try:
        from .utilities import ensure_prompt_template_scope_columns
        ensure_prompt_template_scope_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ prompt_templates 补作用域列失败（不影响启动，提示词页可能缺列）: {e}")
    # favorites 补 published（问题库发布开关，防「重启新代码但迁移未升级」时问题库接口缺列）
    try:
        from .utilities import ensure_favorite_published_column
        ensure_favorite_published_column(engine)
    except Exception as e:
        logger.warning(f"⚠️ favorites 表补列失败（不影响启动，后续问题库发布不可用）: {e}")
    # semantic_metrics 补 visible_roles（指标级 ACL，防「重启新代码但迁移未升级」时指标表单/字典缺列）
    try:
        from .semantic import ensure_semantic_metric_acl_column
        ensure_semantic_metric_acl_column(engine)
    except Exception as e:
        logger.warning(f"⚠️ semantic_metrics 表补列失败（不影响启动，后续指标 ACL 不可用）: {e}")
    # semantic_metrics 补 owner / version（P1a 口径治理；用户服务器 create_all 模式下唯一生效的加列路径）
    try:
        from .semantic import ensure_semantic_metric_standard_columns
        ensure_semantic_metric_standard_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ semantic_metrics 补口径治理列失败（不影响启动，指标字典负责人/版本不可用）: {e}")
    # semantic_metrics 补 time_column / group_columns（A3 时间维度与分组；同上，create_all 模式唯一加列路径）
    try:
        from .semantic import ensure_semantic_metric_dimension_columns
        ensure_semantic_metric_dimension_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ semantic_metrics 补时间/分组列失败（不影响启动，指标优先只走无时间无分组）：{e}")
    # semantic_metrics 补 source_kind / sql_text（SQL 型指标；同上，create_all 模式唯一加列路径）
    try:
        from .semantic import ensure_semantic_metric_source_columns
        ensure_semantic_metric_source_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ semantic_metrics 补口径类型列失败（不影响启动，SQL 型指标不可用）：{e}")
    # semantic_metrics 补 definition / published（指标字典两列）。
    # 🔴 缺列的形态是**语义库整页 500**（映射列必定进 SELECT ⇒ 1054），且文案里只有列名。
    try:
        from .semantic import ensure_semantic_metric_dict_columns
        ensure_semantic_metric_dict_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ semantic_metrics 补指标字典列失败（不影响启动，语义库首屏会 1054）：{e}")
    # semantic_revisions 建表（语义草稿 / 审核 / 快照的唯一载体）。
    # 🔴 缺表 ⇒ `GET /semantic` 里的 `pending_count()` 直接抛 ⇒ **语义库整页 500**，
    #    而报错只有 `Table ... doesn't exist`，指不到「升级没跑完」。
    try:
        from .semantic import ensure_semantic_revisions_table
        ensure_semantic_revisions_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ semantic_revisions 建表失败（不影响启动；但**语义库整页 500**："
            f"GET /semantic 会顺带查待审计数，那句 count 没有兜底）: {e}")
    # semantic_exclusions 建表（术语互斥约束 ②）。
    # 🔴 缺表 ⇒ `GET /semantic` 一起下发的互斥列表直接抛 ⇒ **语义库整页 500**。
    #    ⚠️ 也不许改成 fail-quiet 兜底：「互斥看不见」与「这两条本来就不互斥」长得一样。
    try:
        from .semantic import ensure_semantic_exclusions_table
        ensure_semantic_exclusions_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ semantic_exclusions 建表失败（不影响启动；但**语义库整页 500**："
            f"GET /semantic 会一起下发互斥列表，那句查询没有兜底）: {e}")
    # 三张语义表补 pack_id / pack_version（④ 技能包来源列；缺列会让装载/卸载两处都炸）
    try:
        from .semantic import ensure_semantic_pack_columns
        ensure_semantic_pack_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ 语义表 pack 来源列补列失败（不影响启动，技能包装卸不可用）: {e}")
    # 语义术语补 parent_id（术语层级 ③；缺列 ⇒ `GET /semantic` 一读术语就 500）
    try:
        from .semantic import ensure_semantic_term_parent_column
        ensure_semantic_term_parent_column(engine)
    except Exception as e:
        logger.warning(f"⚠️ semantic_terms.parent_id 补列失败（不影响启动，术语层级不可用）: {e}")
    # crawl_runs 补 retry_count / next_retry_at（调度失败自动重试 + 终局告警）
    try:
        from .utilities import ensure_crawl_run_retry_columns
        ensure_crawl_run_retry_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ crawl_runs 补列失败（不影响启动，后续调度重试/失败告警不可用）: {e}")
    # alert_rules 补 audience（受众闸门；缺列会让**整个告警页** 500，而生产 stamp 长期落后）
    try:
        from .utilities import ensure_alert_rule_audience_column, ensure_cost_model_audience_column
        ensure_alert_rule_audience_column(engine)
        ensure_cost_model_audience_column(engine)
    except Exception as e:
        logger.warning(f"⚠️ alert_rules / cost_models 补 audience 列失败（不影响启动，后续告警规则/成本模型接口可能缺列）: {e}")
    # alert_rules 补 owner_user_id（个人规则作用域；同样缺列就让整个告警页 500）
    try:
        from .utilities import ensure_alert_rule_owner_column
        ensure_alert_rule_owner_column(engine)
    except Exception as e:
        logger.warning(f"⚠️ alert_rules 补 owner_user_id 列失败（不影响启动，后续告警规则接口可能缺列）: {e}")
    # alert_channels 主键 type → id + owner_user_id（通知渠道多租户；仅 MySQL）。
    # 🔴 旧形状 `PRIMARY KEY (type)` = **全库每种渠道只能有一行** ⇒ 第二个租户建同类渠道
    #    直接 IntegrityError。这条腿是「迁移已经补不动」的库（前面的老迁移无幂等守卫）唯一的路。
    try:
        from .utilities import ensure_alert_channels_scope
        ensure_alert_channels_scope(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ alert_channels 主键升级失败（不影响启动；但**同一类型的渠道全库只能有一条**，"
            f"第二个租户建同类渠道会 IntegrityError）: {e}")
    # alert_history.rule_id 12 → 64（仅 MySQL）。缺这条 ⇒ 写告警历史 1406 Data too long，
    # 而那条写失败被吞 ⇒ 「站内信收到了、告警历史查不到」。
    try:
        from .utilities import ensure_alert_history_rule_id_width
        ensure_alert_history_rule_id_width(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ alert_history.rule_id 加宽失败（不影响启动；但长规则 id（如 agent_task_done）"
            f"写历史时会 1406，且失败被吞 ⇒ 告警历史静默少行）: {e}")
    # alert_subscriptions 建表（告警订阅：**读与写两侧都会炸**，缺表时规则星标静默失效）
    try:
        from .utilities import ensure_alert_subscriptions_table
        ensure_alert_subscriptions_table(engine)
    except Exception as e:
        logger.warning(f"⚠️ alert_subscriptions 建表失败（不影响启动，后续个人渠道订阅不可用）: {e}")
    # alert_rule_templates 建表（规则模板库：列表/维护/首次访问播种三处都会炸）
    try:
        from .utilities import ensure_alert_rule_templates_table
        ensure_alert_rule_templates_table(engine)
    except Exception as e:
        logger.warning(f"⚠️ alert_rule_templates 建表失败（不影响启动，后续规则模板不可用）: {e}")
    # crawl_runs 补 quality_flags（内容质量护栏：空产出/全重复标注 + 告警）
    try:
        from .utilities import ensure_crawl_run_quality_columns
        ensure_crawl_run_quality_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ crawl_runs 补 quality_flags 失败（不影响启动，后续质量护栏标注不可用）: {e}")
    # crawl_runs 补 continuous/rounds + 建 crawl_run_rounds（真·单行持续任务，2026-09-05）
    try:
        from .utilities import ensure_crawl_run_continuous_columns, ensure_crawl_run_rounds_table
        ensure_crawl_run_continuous_columns(engine)
        ensure_crawl_run_rounds_table(engine)
    except Exception as e:
        logger.warning(f"⚠️ crawl_runs 持续任务补列/建轮次账本失败（不影响启动，后续持续任务不可用）: {e}")
    # users 补 external_id / identity_provider（SSO/OIDC 单点登录，防「重启新代码但迁移未升级」时 SSO 接口缺列）
    try:
        from .utilities import ensure_user_sso_columns
        ensure_user_sso_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ users 表补列失败（不影响启动，后续 SSO 登录不可用）: {e}")
    # 🆕 用户×空间成员关系（按空间角色/部门）。缺表时登录/切换只能回落旧全局 role；
    #    回填是幂等的，只在缺行时插入，⛔ 不覆盖上线后改过的空间角色。
    try:
        from .utilities import ensure_user_space_memberships_table
        ensure_user_space_memberships_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ user_space_memberships 建表/回填失败"
            f"（登录回落旧全局 role；多空间不同角色不可用）: {e}")
    # tenants 补 features + skill_packs（① 能力开关 / ④ 技能包装载记录；缺 features 时
    # 判定函数回落「全开」，缺 skill_packs 时回落「未装」，但都补上才能持久化）
    try:
        from .utilities import ensure_tenant_feature_columns
        ensure_tenant_feature_columns(engine)
    except Exception as e:
        logger.warning(f"⚠️ tenants 表补列失败（不影响启动，能力开关退化全开、技能包记录不可用）: {e}")
    # api_keys 建表（对外集成凭据；缺表 = 鉴权路径 500，比缺业务表严重）
    try:
        from .utilities import ensure_api_keys_table
        ensure_api_keys_table(engine)
    except Exception as e:
        logger.warning(f"⚠️ api_keys 建表失败（不影响启动，后续密钥管理不可用）: {e}")
    # api_key_usage 建表（API Key 按天调用计数）。
    # 🔴 失败形态与上一条**相反**：`api_keys` 缺表是鉴权路径 500（很吵），这张缺表
    #    是**完全静默**（写侧计数 fail-quiet、读侧只是列不出东西）⇒ 界面就是「这把 key
    #    没人用过」，而「没建表」和「没被调用」长得一模一样。
    try:
        from .utilities import ensure_api_key_usage_table
        ensure_api_key_usage_table(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ api_key_usage 建表失败（不影响启动；但**管理页「近 7 天调用」恒为 0**，"
            f"与「这把 key 真没人用」分不出来）: {e}")
    # 资产台账两张表（数据地图的落点）。
    # 🔴 **必须排在下面 `ensure_lineage_ref_key` 之前**（见该函数 docstring）。
    #    缺表的失败形态是数据地图首屏 `Table ... doesn't exist`（映射列必定进 SELECT），
    #    而报错里没有任何线索指向「升级没跑完」。
    try:
        from .utilities import ensure_catalog_tables
        ensure_catalog_tables(engine)
    except Exception as e:
        logger.warning(
            f"⚠️ data_assets / data_lineage_edges 建表失败（不影响启动；但**数据地图首屏"
            f"直接报 Table doesn't exist**，看起来像功能坏了而不是库没升级）: {e}")
    # data_lineage_edges 补 ref_key + 回填 + 唯一索引（旧五列唯一索引在 MySQL 上建不出来）
    # 🔴 缺这一列 ⇒ ORM 的每条 SELECT 都带它 ⇒ 血缘接口 500，且报错文案不提缺列。
    try:
        from .utilities import ensure_lineage_ref_key
        ensure_lineage_ref_key(engine)
    except Exception as e:
        logger.warning(f"⚠️ data_lineage_edges 补 ref_key / 唯一索引失败（血缘写入会缺幂等键）: {e}")
    # audit_log 补 api_key_id（② P1；缺列时 audit() 因全吞异常表现为「审计静默少行」而非报错）
    try:
        from .utilities import ensure_audit_log_api_key_column
        ensure_audit_log_api_key_column(engine)
    except Exception as e:
        logger.warning(f"⚠️ audit_log 表补列失败（不影响启动，审计按 key 聚合不可用）: {e}")
    # agent 会话两张表（④ 智能调度多轮上下文；缺表 = /agent 首屏拉会话就报错）
    try:
        from .utilities import ensure_agent_conversation_tables
        ensure_agent_conversation_tables(engine)
    except Exception as e:
        logger.warning(f"⚠️ agent 会话表建表失败（不影响启动，智能调度回车即报错）: {e}")
    # mcp_ext_calls 建表（⑤ P1 外部工具每日硬配额；缺表**不报错**，只会让配额静默失效）
    try:
        from .utilities import ensure_mcp_ext_calls_table
        ensure_mcp_ext_calls_table(engine)
    except Exception as e:
        logger.warning(f"⚠️ mcp_ext_calls 建表失败（不影响启动，外部工具每日配额会静默失效）: {e}")
    # 🔴 agent_turns 补 task_id / max_iters（阶段 2）。**必须排在 ensure_agent_conversation_tables 之后**
    # —— 那条腿管建表、这条腿管给**已有表**加列；表还不存在时这条的自省会直接报错。
    try:
        from .utilities import ensure_agent_turn_task_columns
        ensure_agent_turn_task_columns(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(f"⚠️ agent_turns 补列失败（不影响启动，驾驶舱统计会报错）: {e}")
    # P1-8：两张既有表的时间列索引（**不加列**，所以不能指望上面那条补列腿顺手补）。
    # 缺索引不报错，只让按时间窗的查询随历史变慢；必须排在建表腿之后（表不存在时跳过）。
    try:
        from .utilities import ensure_agent_time_indexes
        ensure_agent_time_indexes(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(f"⚠️ agent 时间列索引补建失败（不影响启动，只是查询变慢）: {e}")
    # 阶段 2 任务三张表（缺 checkpoints 的失败形态**最隐晦**：暂停照常成功、恢复静默置 failed）
    try:
        from .utilities import ensure_agent_task_tables
        ensure_agent_task_tables(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(f"⚠️ agent 任务表建表失败（不影响启动，阶段 2 任务/暂停/恢复不可用）: {e}")
    # 🆕 批 11：`agent_task_decisions` 补 reason_code / reason（待决行**为什么**轮到人来批）。
    # 🔴 **必须排在 `ensure_agent_task_tables` 之后**（那条腿管建表、这条只管给已有表加列）。
    #    缺列的失败形态是**审批界面整个打不开**（映射列必定进 SELECT ⇒ 1054），
    #    而那时任务正卡在 `waiting_human` 上等人 —— 报错里一个字都不会提到缺列。
    try:
        from .utilities import ensure_agent_task_decision_columns
        ensure_agent_task_decision_columns(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(f"⚠️ agent 待决行补列失败（不影响启动，人工确认界面会报错）: {e}")
    # agent_prompt_history 建表（工作台「提示词」的快照 / 回滚）。
    # 🔴 缺表的失败形态**只在写侧发生、且可能被吞**：读当前提示词走 `prompt_templates`（照常），
    #    只有保存/回滚会炸；而留档那一步若被上层 try/except 吞掉，就是「保存成功了、
    #    但历史里没有旧值」⇒ 回滚在用户最需要它的时候是空的（理由详见该函数 docstring）。
    try:
        from .utilities import ensure_agent_prompt_history_table
        ensure_agent_prompt_history_table(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(f"⚠️ agent_prompt_history 建表失败（不影响启动，提示词快照/回滚不可用）: {e}")
    # 问数模板版本历史建表（P1-1：模板屏的版本号 / 快照 / 回滚）。
    # 🔴 缺表的失败形态同样是**只在写侧、且被 fail-quiet 吞**：读模板/编辑全照常，
    #    只有保存时的留档失败 ⇒「保存成功了但回滚点是空的」（详见该函数 docstring）。
    try:
        from .utilities import ensure_prompt_template_history_table
        ensure_prompt_template_history_table(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(f"⚠️ prompt_template_history 建表失败（不影响启动，模板版本/回滚不可用）: {e}")
    # 批 12 效果评估四张表（评估集 / 回放运行 / 回放条目）。
    # 🔴 缺表的失败形态**只在写侧、且可能被吞**：读面只是"列不出东西"（像"还没有评估集"），
    #    而录完一批用例点保存才炸；更坏的是留档那步被上层 try/except 吞掉 ⇒
    #    **保存"成功"了、回放时却读不到**（理由详见该函数 docstring）。
    try:
        from .utilities import ensure_agent_eval_tables
        ensure_agent_eval_tables(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(f"⚠️ agent 评估表建表失败（不影响启动，效果评估不可用）: {e}")
    # NL2SQL 效果评估四张表。
    # 🔴 缺表同样是"读空、写炸"的形状：`/dashboard` 只会显示「还没有跑过评估」，
    #    而录用例/跑批次时才 `no such table` ⇒ 和大盘上"这条线是空的"分不出来。
    try:
        from .utilities import ensure_nl2sql_eval_tables
        ensure_nl2sql_eval_tables(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning
        logger.warning(f"⚠️ NL2SQL 评估表建表失败（不影响启动，质量评估不可用）: {e}")
    # 🆕 批 1：长期记忆 `agent_memories`。
    # 🔴 **缺表的失败形态是全仓最静默的一档：整条功能一个字都不生效，而现象正常。**
    #    记忆的读（注入）与写（抽取）两条路都是**刻意 fail-quiet** 的
    #    （注入失败绝不能带崩作答；抽取失败不许冒泡，照 `append_turn` 的先例）
    #    ⇒ 缺表与"这个人还没攒下记忆"**长得一模一样**：界面正常、模型答得也对。
    #    ⛔ 别把 warning 文案写成「少个功能」——那是假的，它是**静默归零**。
    try:
        from .utilities import ensure_agent_memory_table
        ensure_agent_memory_table(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(
            f"⚠️ agent_memories 建表失败（不影响启动；但**长期记忆整条功能静默归零**："
            f"注入与抽取都是 fail-quiet，界面与日志都不会有任何异样）: {e}")
    # 🆕 A1a：会话附件 `agent_attachments`。
    # 🔴 **失败形态与上面那条记忆的**正相反**，但同样不能只写「建表失败」。**
    #    附件是 fail-loud 的（用户当场看到失败）⇒ 缺表表现成「点上传报 500」。
    #    ⚠️ 而那个 500 的文案里**一个字都不会提到缺表** ⇒ 排查会从"文件格式不对"
    #    一路查到"磁盘权限"，**成本比静默更高**。
    try:
        # 🆕 2026-10-07：补「卸下」那一列（`detached_at`）—— **必须在建表腿之后**，
        # `_ensure_columns` 自省一个不存在的表会抛 `NoSuchTableError`（见它自己的 docstring）。
        from .utilities import ensure_agent_attachment_columns, ensure_agent_attachment_table
        ensure_agent_attachment_table(engine)
        ensure_agent_attachment_columns(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(
            f"⚠️ agent_attachments 建表/补列失败（不影响启动；但**上传附件会报 500**、"
            f"**附件条会一直空**，而 500 与空列表都不会提到缺表/缺列 —— "
            f"现象会指向文件格式或磁盘权限）: {e}")
    # cost_records 补 cached_tokens（成本口径 ①：prompt 前缀缓存命中的输入 token，只做展示）。
    # 🔴 这条腿失败的后果**比本文件其余所有补列腿都重**，所以文案点名后果而不只是「补列失败」：
    #    ORM 声明了这一列之后它就在**每一条**语句里（含 `_ensure_loaded()` 的 `count(*)` 探针）
    #    ⇒ 缺列时**整个成本模块读写全停**：建模型、`get_all_records()`、INSERT 全部抛。
    #    而 `get_all_records()` 是 `background.run_cost_patrol` 的**唯一数据源**，巡检体整个
    #    包在 `except Exception → logger.warning` 里 ⇒ 预算预警与 `limit_action="block"`
    #    自动停用会**永久静默停摆**（每周期只留一条 warning），且**每一笔成本都记不进去**。
    #    ⛔ 写侧**没有**兜底（实测「去掉该字段再写一次」做不到，见设计稿 §7）⇒ 不能写
    #    「只丢一列展示字段」，那是假的。
    try:
        from .utilities import ensure_cost_record_cache_columns
        ensure_cost_record_cache_columns(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(
            f"⚠️ cost_records 补 cached_tokens 失败（不影响启动；但缺列时**整个成本模块"
            f"读写全停**：每一笔成本都记不进去、成本页 500、**预算告警与 limit_action=block"
            f" 自动停用会静默停摆**。写侧无兜底，见 docs/archive/cost-cache-token-design.md §7）: {e}")
    # user_notifications 建表（站内通知收件箱）。
    # 🔴 缺表的后果要写清楚：**写侧静默丢行**（`_write_inbox` 的兜底是 warning 不抛，
    #    那是**刻意的** —— 通知是支线，绝不能带崩终局落库），读侧端点 500。
    #    合起来就是「铃铛永远不亮、也不报错」—— 而站内收件箱是**唯一一条不需要用户
    #    配任何渠道**的通道（站外推送没配渠道时实际收不到，见 alerts/task_notice.py）。
    try:
        from .utilities import ensure_user_notifications_table
        ensure_user_notifications_table(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(
            f"⚠️ user_notifications 建表失败（不影响启动；但**站内通知整条通道失效**："
            f"写侧静默丢行、读侧 500 ⇒ 铃铛永远不亮且不报错。而它是唯一不需要用户"
            f"配渠道的通道）: {e}")
    # 🆕 B1a：报告运行记录 `report_runs`（证据链）。
    # 🔴 缺表的失败形态是「报告能用、但审核方查不到这些数从哪来」：
    #    报告文件照样生成（`report/store.record_run` 刻意把写失败降级成 warning），
    #    所以界面上**没有任何异常**，只有当有人要回溯"这个数当时按什么口径算的"时
    #    才发现证据链是空的 —— 而那时已经查不出原因了。
    try:
        from .report import ensure_report_runs_columns, ensure_report_runs_table
        ensure_report_runs_table(engine)
        # 🆕 S1：老库补期次三列（`create_all` 只建表、不给已存在的表加列）。
        ensure_report_runs_columns(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(
            f"⚠️ report_runs 建表失败（不影响启动；但**报告证据链整条失效**："
            f"报告照常生成、文件照常落盘，只是每个数字都追溯不回来，且没有任何界面提示）: {e}")
    # 🆕 B1d：报告计划 `report_plans`（定期报告）。
    # 🔴 缺表的失败形态是**最难发现的一种**：计划列表 fail-soft 返回空 ⇒
    #    界面上就是「你没配过计划」，调度器每分钟 tick 一次、一次都不命中。
    #    没有任何报错，用户只会觉得"我配的定期报告怎么从来没到"。
    try:
        from .report_plan import ensure_report_plans_table
        ensure_report_plans_table(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(
            f"⚠️ report_plans 建表失败（不影响启动；但**定期报告整条能力静默消失**："
            f"计划接口返回空列表、调度器永远不命中，界面上看起来就是「没配过计划」）: {e}")

    # 🆕 S4：自定义报告模板 `report_templates`。
    # 🔴 缺表的失败形态是「另存报 500、别的都正常」：出厂模板照用、计划照跑，
    #    只有自定义那几条路坏 —— 用户会把它读成"这功能没做好"，而不是"库没升级"。
    try:
        from .report_template import ensure_report_templates_table
        ensure_report_templates_table(engine)
    except Exception as e:  # noqa: BLE001 —— 非致命，已记 warning（见上）
        logger.warning(
            f"⚠️ report_templates 建表失败（不影响启动；但**「另存为自定义模板」整条能力"
            f"静默失效**：保存报 500、已经存过的自定义模板读不出来 ⇒ 引用了它的计划"
            f"每一期都会以「模板不存在」失败）: {e}")
