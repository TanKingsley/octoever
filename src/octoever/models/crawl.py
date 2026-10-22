"""Crawl models — 爬虫历史快照（P2-① 快照版本）。

crawl_sources 本体沿用 Tenant.config JSON（定长配置，避免建表），但**版本快照是
append-only 无界历史**，塞 config 会无限膨胀 → 独立建表。每次 crawl 落库记录一条
不可变快照（本次实际写入的行），支持版本列表 / 快照查看 / 超管恢复（回溯到可问）。
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class CrawlVersion(Base):
    __tablename__ = "crawl_versions"
    # 排序复合索引（MySQL 1038：filesort 带超大 JSON blob `data` 会撑爆 sort buffer）。
    # 版本列表按 (tenant, snapshot_at, id) 倒序、可带 source/target_table 过滤 → 让 ORDER BY
    # 直接走索引免 filesort；target_table 前缀也命中 as-of 的 latest_snapshot_before 最近回溯。
    __table_args__ = (
        Index("ix_crawl_versions_tenant_snapshot", "tenant_id", "snapshot_at", "id"),
        Index("ix_crawl_versions_source_snapshot", "tenant_id", "source_id", "snapshot_at", "id"),
        Index("ix_crawl_versions_table_snapshot", "tenant_id", "target_table", "snapshot_at", "id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(32), index=True)
    source_name: Mapped[str] = mapped_column(String(128), default="")  # 冗余源名，删源后仍可读
    target_table: Mapped[str] = mapped_column(String(128), default="")
    datasource_id: Mapped[str] = mapped_column(String(64), default="")  # 空 = 空间默认库
    task_id: Mapped[str] = mapped_column(String(32), default="")
    snapshot_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[list] = mapped_column(JSON, default=list)  # 本次写入的行（flattened row_data）
    config: Mapped[dict] = mapped_column(JSON, default=dict)  # 脱敏后的源配置快照（含 fetch/parse/schedule/output）


class CrawlRun(Base):
    """爬虫运行记录（任务历史）：一次「立即抓取」/定时调度 = 一条持久化任务行。

    append-only 运行历史（同 crawl_versions 理由：无界，不适合塞 Tenant.config JSON），
    独立建表。trigger 区分 manual（立即抓取）与 schedule（定时调度），
    task_id 即本表 id —— 与 crawl_versions.task_id 对齐，血缘可追踪。
    """

    __tablename__ = "crawl_runs"
    # 同 crawl_versions：任务历史按 (tenant, started_at, id) 倒序，Text 列（error/failed_urls）
    # 亦可被 filesort 撑爆 sort buffer → 复合索引让 ORDER BY 免 filesort。
    __table_args__ = (
        Index("ix_crawl_runs_tenant_started", "tenant_id", "started_at", "id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(32), index=True)
    source_name: Mapped[str] = mapped_column(String(128), default="")  # 冗余源名，删源后仍可读
    # status：running | success | partial | empty | error | cancelled | paused
    # paused = **任务暂停**（用户主动「暂停」，与 cancelled 共用收手机制），任务历史可点「继续」。
    # partial = 部分采集（有产出但不完整：漏抓详情页 / 有请求失败页）；empty = 未采集到
    # （本轮 0 产出且非增量空轮）—— 二者由 runner._resolve_status 依质量事实判定，**不进告警
    # 与自动重试谓词**（那些只认 error）。无 CHECK/枚举约束，新增取值无需迁移（String(20) 容得下）。
    status: Mapped[str] = mapped_column(String(20), default="running")
    trigger: Mapped[str] = mapped_column(String(20), default="manual")  # manual | schedule
    started_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    fetched: Mapped[int] = mapped_column(Integer, default=0)
    produced: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    target_table: Mapped[str] = mapped_column(String(128), default="")
    datasource_id: Mapped[str] = mapped_column(String(64), default="")  # 空 = 空间默认库
    failed_urls: Mapped[str] = mapped_column(Text, default="")  # JSON: [{url, reason}] 失败 URL 样本
    # 失败自动重试（P0 生产加固）：retry_count 链式累计（新重试行继承原行计数值，全局上限），
    # next_retry_at 到期由调度器重试阶段捞起（NULL=终局失败，不重试）。
    retry_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    # 内容质量护栏（P1）：JSON Text {empty, low_text, dedup_ratio, ratio, fetched, produced}。
    # status 仍按 success 记（抓取执行成功），此处仅标注「产出 0/全重复」等质量信号供 UI/告警。
    quality_flags: Mapped[str] = mapped_column(Text, default="")
    # 真·单行持续任务（2026-09-05）：continuous=1 = 有定时源的常驻父行（每轮调度在其上累加，
    # 不再逐轮新建任务行）；rounds = 已并入的轮次数（含失败自动重试轮）。manual 行恒 continuous=0。
    # 每轮的执行明细在 crawl_run_rounds 账本（供配额/日图/热力图等 occurrences 消费方）。
    continuous: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    rounds: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class CrawlRound(Base):
    """持续任务的轮次账本（2026-09-05）—— 每轮调度/重试一条，**仅供统计不作为"任务"暴露**。

    crawl_runs 单行管「任务历史 + 导出 + 单飞 + 重试布防」；本表管「时间线/配额/热力图/资源大盘
    日图/未落库累积导出」——occurrences = continuous=0 的 crawl_runs 行 ∪ 本表全部行。轮次开始
    即带配额 reserve 占坑（fetched），收尾覆盖实际。run_id = 所属连续父行 id，无外键（全仓一致）。
    """

    __tablename__ = "crawl_run_rounds"
    __table_args__ = (
        Index("ix_crawl_rounds_tenant_started", "tenant_id", "started_at", "id"),
        Index("ix_crawl_rounds_run", "run_id"),
        Index("ix_crawl_rounds_source_started", "tenant_id", "source_id", "started_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[int] = mapped_column(Integer)  # 所属连续父行 id（复合索引 ix_crawl_rounds_run 覆盖）
    source_id: Mapped[str] = mapped_column(String(32))
    source_name: Mapped[str] = mapped_column(String(128), default="")
    round_no: Mapped[int] = mapped_column(Integer, default=0)
    trigger: Mapped[str] = mapped_column(String(20), default="schedule")  # schedule | schedule_retry
    # 轮次账本状态：running | success | partial | empty | error | cancelled —— **不含 paused**：
    # 持续任务不支持暂停（父行会被下一 tick 刷回 running），故轮次永远不会落在 paused。
    # partial/empty 与 CrawlRun 同义（轮次收尾原样透传 runner 判定出的 status）。
    status: Mapped[str] = mapped_column(String(20), default="running")
    started_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    fetched: Mapped[int] = mapped_column(Integer, default=0)
    produced: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    target_table: Mapped[str] = mapped_column(String(128), default="")
    datasource_id: Mapped[str] = mapped_column(String(64), default="")
    failed_urls: Mapped[str] = mapped_column(Text, default="")
    quality_flags: Mapped[str] = mapped_column(Text, default="")


class CrawlSeen(Base):
    """持续增量抓取的「已见 URL」基线 —— 源级持久去重账本（本轮新增）。

    source.incremental=true 且类型 ∈ (list_page, sitemap) 时，engine 每轮把本表整集读进
    内存作 diff：只对未抓过的新 detail 发详情请求，新抓 URL 追加进表 → 后续轮不重复抓。

    seen 集是 **append-only 无界历史**（同 crawl_versions/crawl_runs 建表理由，见模块
    docstring）：塞 Tenant.config JSON cell 会让每次 update_runtime 深拷贝整 cell +
    FOR UPDATE 行锁，且 API 脱敏只剥凭据、整集会随每个 GET /sources 回传前端。

    url 不做跨方言 utf8mb4 唯一键（超索引长度上限），**去重放 seen_store 层**
    （读整集 set + 插前查存量）。同源并发由调度/手动单飞守卫，重复行仅属崩溃兜底、无害。
    """

    __tablename__ = "crawl_seen"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(32), index=True)
    url: Mapped[str] = mapped_column(String(2000), default="")
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class CrawlHandoff(Base):
    """爬虫 → 提取的**联动事件**（一份"数据已经可读"的回执/指针）。

    🔴 本表**不存正文**。正文只有一份真值：落地表（业务库）里的行；要按"某一趟/某一轮"
    精确取数时用 `snapshot_id` 指向的版本快照。事件只回答三件事：
    哪一趟（run）、哪一份快照（snapshot）、哪个提取任务该来处理（extraction_task_id）。

    为什么需要这张表：`_read_crawl` 是**现场重新抓取**，抓取侧落库成功这件事从来没有
    传到提取侧 ⇒ 「抓到了 → 抽一遍」只能靠"再抓一次"。本表是该缺口的唯一接线点。

    ⚠️ **`run_id` 是字符串**：`persist_crawl_results(..., task_id=str(run_id))` 传的是连续任务
    的**常驻父行 id**，同一父行下每一轮的 run_id 相同 ⇒ **它分不开轮次**。
    所以唯一键里的轮次游标是 `snapshot_id`（每轮一份），⛔ 不是 `round_id`
    （`round_id` 存在但**没有传给 persist**，拿不到）。

    ⚠️ 没有 FK/CASCADE（全仓一致）：删源/删 run 时本表按 TTL 自然过期，不参与级联。
    """

    __tablename__ = "crawl_handoffs"
    __table_args__ = (
        # 幂等键：同一趟（run + snapshot）对同一个提取任务只会有一条。
        # ⚠️ 长度核算（utf8mb4）：64+32+32+32 = 160 字符 = 640 字节 + Integer ⇒ 远低于 3072。
        Index("uq_crawl_handoff_unit", "tenant_id", "source_id", "run_id",
              "snapshot_id", "extraction_task_id", unique=True),
        Index("ix_crawl_handoff_tenant_status", "tenant_id", "status", "id"),
        Index("ix_crawl_handoff_task_status", "tenant_id", "extraction_task_id", "status", "id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_id: Mapped[str] = mapped_column(String(32))
    source_name: Mapped[str] = mapped_column(String(128), default="")  # 冗余源名，删源后仍可读
    run_id: Mapped[str] = mapped_column(String(32), default="")        # ⚠️ 连续任务=常驻父行 id
    snapshot_id: Mapped[int] = mapped_column(Integer, default=0)       # 唯一精确的取数指针
    target_table: Mapped[str] = mapped_column(String(128), default="")
    datasource_id: Mapped[str] = mapped_column(String(64), default="")  # 空 = 空间默认库
    # 写行分桶（真·新增 / 更新 / 跳过）。🔴 触发判据只认 rows_new：`saved` 把更新也算进去，
    # 拿它判会让高频全量源**每趟都触发**（见 persist.write_rows_to_table 的 stats 出参）。
    rows_new: Mapped[int] = mapped_column(Integer, default=0)
    rows_updated: Mapped[int] = mapped_column(Integer, default=0)
    rows_skipped: Mapped[int] = mapped_column(Integer, default=0)
    # pending | claimed | done | failed | cancelled
    # ⚠️ **run 的成败不在这里判**：persist 发生在 runner 定终局**之前**，所以这里只记"可读"。
    #    消费侧认领时要 join `crawl_runs.status`（只认 success / partial）。
    status: Mapped[str] = mapped_column(String(20), default="pending")
    extraction_task_id: Mapped[str] = mapped_column(String(32), default="")
    claim_token: Mapped[str] = mapped_column(String(32), default="")  # CAS 认领凭据
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    reason: Mapped[str] = mapped_column(String(255), default="")  # 未触发/跳过的原因（界面直出）
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
