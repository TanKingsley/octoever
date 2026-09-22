"""成本管理 —— 数据模型与持久化。

存储后端为 meta 库 cost_models / cost_records 表（SQLAlchemy ORM，表已由
alembic 初始迁移 29c7527092c6 创建）。历史 JSON（data/{tenant}/cost_models.json、
cost_records.json、cost_records_nl2sql.json）在首次加载时一次性回填进 DB
（逐行跳过脏数据，复用 ④-3a 的按行容错），此后 DB 为唯一事实源；
add_record 即时 INSERT（零丢失，无需批量刷盘）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time as _time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from ..config import settings
from ..models.base import get_meta_session
from ..models.cost import CostModel as CostModelORM
from ..models.cost import CostRecord as CostRecordORM

logger = logging.getLogger(__name__)


def _hash_id(text: str) -> str:
    return hashlib.md5(text.strip().encode()).hexdigest()[:12]


def _now() -> str:
    return _time.strftime("%Y-%m-%d %H:%M:%S")


# ── dataclass ↔ ORM 行转换 ──────────────────────────────────────────
# dataclass（CostModel/CostRecord）对外是字符串时间戳，ORM 列是 DateTime，
# 转换在存储边界收口，调用方无感知。

_MODEL_DT_FIELDS = frozenset({"created_at", "updated_at", "blocked_at"})
_RECORD_DT_FIELDS = frozenset({"created_at"})


def _dt_to_str(dt) -> str:
    """DateTime → 'YYYY-MM-DD HH:MM:SS' 字符串（与旧 JSON 格式一致）。"""
    if not dt:
        return ""
    if isinstance(dt, str):
        return dt
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _str_to_dt(s) -> datetime | None:
    """'YYYY-MM-DD HH:MM:SS' 字符串 → DateTime（ORM 列需要）。"""
    if not s:
        return None
    if isinstance(s, datetime):
        return s
    try:
        return datetime.strptime(str(s)[:19], "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return None


def _model_to_row(m: CostModel, tenant_id: str) -> dict:
    """成本模型 dataclass → ORM 行数据（DateTime 字段转 datetime）。"""
    data = {"tenant_id": tenant_id}
    for f in CostModel.__dataclass_fields__:
        val = getattr(m, f)
        if f in _MODEL_DT_FIELDS:
            val = _str_to_dt(val)
        data[f] = val
    return data


def _model_from_row(row: CostModelORM) -> CostModel:
    """ORM 行 → 成本模型 dataclass（DateTime 字段转字符串）。"""
    m = CostModel()
    for f in CostModel.__dataclass_fields__:
        val = getattr(row, f, None)
        if f in _MODEL_DT_FIELDS:
            val = _dt_to_str(val)
        setattr(m, f, val)
    return m


def _record_to_row(r: CostRecord, tenant_id: str, record_type: str) -> dict:
    """成本记录 dataclass → ORM 行数据（带 tenant_id + record_type）。

    🔴 `record_type` **以入参为准**（它来自 store 的身份），不是记录自带的那个 ——
    所以必须放在循环**之后**赋值：`record_type` 现在是 `CostRecord` 的字段，
    循环会把它一起抄进 data，写在循环前会被 `r.record_type`（默认空串）覆盖掉，
    结果就是每条记录都落成 `record_type=''`、预算池里凭空多出一个空模块。
    """
    data: dict = {"tenant_id": tenant_id}
    for f in CostRecord.__dataclass_fields__:
        val = getattr(r, f)
        if f in _RECORD_DT_FIELDS:
            val = _str_to_dt(val)
        data[f] = val
    data["record_type"] = record_type
    return data


def _record_from_row(row: CostRecordORM) -> CostRecord:
    """ORM 行 → 成本记录 dataclass。"""
    r = CostRecord()
    for f in CostRecord.__dataclass_fields__:
        val = getattr(row, f, None)
        if f in _RECORD_DT_FIELDS:
            val = _dt_to_str(val)
        setattr(r, f, val)
    return r


# ═══════════════════════════════════════════════════════════
# 数据模型
# ═══════════════════════════════════════════════════════════


@dataclass
class CostModel:
    """模型计费配置。

    支持 5 种计费模式：
    - token:       Token 计量
    - token_media: Token + 多媒体混合计量
    - request:     按请求计量
    - duration:    按推理时长计量
    - periodic:    周期定额计费
    """

    id: str = ""
    name: str = ""              # 模型名称，1-64字
    identifier: str = ""        # 模型标识，全局唯一，小写字母/数字/_/-
    provider: str = ""          # deepseek | anthropic | openai | internal | other
    pricing_mode: str = "token" # token | token_media | request | duration | periodic
    enabled: bool = True

    # ── 价格配置 ──
    currency: str = "CNY"           # CNY | USD
    input_price: float = 0.0        # 输入 Token 单价 (元/千tokens)
    output_price: float = 0.0       # 输出 Token 单价 (元/千tokens)
    image_price: float = 0.0        # 图片单价 (元/张)，仅 token_media 模式
    request_price: float = 0.0      # 单次请求单价 (元/次)，仅 request 模式
    duration_price: float = 0.0     # 推理单价 (元/秒)，仅 duration 模式
    periodic_cost: float = 0.0      # 周期固定成本 (元)，仅 periodic 模式
    price_unit: str = "1M"          # 价格单位 (1M tokens)

    # ── 高级选项 ──
    context_limit: int = 4096      # 从模型配置读取，默认 4096
    max_output_tokens: int = 8192
    timeout: int = 60               # 从模型配置读取，默认 60s
    max_retries: int = 3
    remark: str = ""

    # ── 预算配置 ──
    budget_period: str = "monthly"      # monthly | daily | weekly
    budget_limit: float = 0.0           # 预算上限
    # 预警阈值
    warn_enabled: bool = True
    warn_type: str = "percent"          # percent | fixed
    warn_value: float = 80.0            # 百分比(1-100) 或 固定金额
    warn_channels: list[str] = field(default_factory=list)   # 通知渠道
    warn_template: str = ""             # 通知模板，空则用默认
    # 限额阈值
    limit_enabled: bool = False
    limit_type: str = "percent"         # percent | fixed
    limit_value: float = 100.0
    limit_action: str = "alert"         # alert | throttle | block | fallback
    limit_channels: list[str] = field(default_factory=list)   # 通知渠道
    limit_template: str = ""            # 通知模板，空则用默认
    # 受众闸门（预警与限额共用）：'tenant' = 只发租户级渠道；'user' = 租户级 + 订阅者个人渠道。
    # 默认 'user' —— 零订阅时与 'tenant' 等价（见 docs/notification-channels-plan.md §3.2）。
    audience: str = "user"
    throttle_rps: float = 1.0           # 限流 QPS（仅 throttle 模式有效）
    blocked_reason: str = ""            # 自动暂停原因（budget_exceeded 为空则正常）
    blocked_at: str = ""                # 自动暂停时间

    # ── 兼容旧字段（读取旧数据时自动迁移）─
    monthly_budget: float = 0.0         # → budget_limit
    alert_threshold_80: bool = True     # → warn_enabled + warn_value=80
    alert_threshold_100: bool = True    # → limit_enabled + limit_value=100
    overrun_action: str = "alert"       # → limit_action

    # ── 统计（运行时计算，不持久化到 JSON）─
    month_cost: float = 0.0
    budget_usage_pct: float = 0.0
    total_calls: int = 0
    today_calls: int = 0

    sort_order: int = 0
    created_at: str = ""
    updated_at: str = ""


@dataclass
class CostRecord:
    """单条调用成本记录。"""

    id: str = ""
    model_id: str = ""
    model_name: str = ""
    task_id: str = ""
    task_name: str = ""
    username: str = ""            # 调用方（任务创建者）
    input_tokens: int = 0
    output_tokens: int = 0
    image_count: int = 0          # 图片数量
    duration_ms: float = 0.0      # 调用耗时
    cost: float = 0.0             # 本次调用成本
    currency: str = "CNY"
    status: str = ""              # success | failed
    created_at: str = ""
    # 这笔花销来自哪个模块（extraction | nl2sql | crawl …，见 RECORD_TYPES）。
    # 读侧（成本页明细 / 我的消耗 / 预算）要按模块分栏，所以它是记录的一部分；
    # ⚠️ 写侧以 **store 的 record_type 为准**，见 `_record_to_row`。
    record_type: str = ""


# ── record_type：成本的「模块」维度 ──────────────────────────────────
# cost_records 用 record_type 区分这笔花销来自哪个模块，同表不同值天然隔离。
# 列是 String(16)（models/cost.py:75）→ **新增取值不需要迁移**。
#
# v0.97 之前 record_type 是散在 10 处查询里的字面量、两个 store 是复制粘贴的兄弟；
# 现在提到这里成为一等维度。加一个模块 = RECORD_TYPES 加一项 + 一个 `_RecordStore`
# 子类（通常直接复用 `_GenericRecordStore`），不必再抄一遍整个 store。
RECORD_TYPE_EXTRACTION = "extraction"
RECORD_TYPE_NL2SQL = "nl2sql"
# v0.97 登记：爬虫目前不调 LLM（零 token 消耗），这里先把取值与读写通道铺好 ——
# 将来爬虫接模型时只需 `wrap_llm(..., record_type=RECORD_TYPE_CRAWL)`。
RECORD_TYPE_CRAWL = "crawl"
# v0.112 登记：智能调度（agent 模块，第 4 个模块）。它**自己调模型**（编排 + 合成答案），
# 所以本项从一开始就有真实花销，与 crawl 的占位性质不同。
# ⚠️ 口径：agent 编排的花销记这里；而它调用的工具内部产生的 SQL 花销记 `nl2sql`
#    （真实归属 —— 钱确实花在 NL2SQL 能力上），见 agent/tools.py。
RECORD_TYPE_AGENT = "agent"

RECORD_TYPES: tuple[str, ...] = (
    RECORD_TYPE_EXTRACTION, RECORD_TYPE_NL2SQL, RECORD_TYPE_CRAWL, RECORD_TYPE_AGENT,
)

# 展示用中文名 —— 成本页与用户中心「我的消耗」共用，前端不再各抄一份映射。
RECORD_TYPE_LABELS: dict[str, str] = {
    RECORD_TYPE_EXTRACTION: "智能提取",
    RECORD_TYPE_NL2SQL: "数据问答",
    RECORD_TYPE_CRAWL: "爬虫采集",
    RECORD_TYPE_AGENT: "智能调度",
}


# ═══════════════════════════════════════════════════════════
# MODULE_ROUTES：HTTP 端点 → 模块归属（能力开关第 2 层闸门）
# ═══════════════════════════════════════════════════════════
# ⚠️ 这里只是**归属声明**，本身不拦任何请求。真正生效的是逐端点的
#    `dependencies=[Depends(require_module(...))]`（utils/module_gate.py）。
#    两者必须一致，由 tests/test_module_routes_coverage.py 双向校验：
#      · 声明了却没挂闸 → 静默漏门（半年后没人记得）
#      · 挂了闸却没声明 → 归属漂移，测试当场红
#
# 🔴 匹配是「精确 or 段边界」，**不许裸 startswith**：已实测 /api/v1/export（数据问答）
#    与 /api/v1/export-report（平台）会撞车 —— 裸前缀会变成「关掉数据问答 ⇒ 一个平台
#    功能静默失效」，且没有任何测试会红。实现见下方 matches_module。
MODULE_ROUTES: dict[str, tuple[str, ...]] = {
    # 爬虫两个 router（routes.py + data_source_routes.py）都挂在 /crawl 前缀下。
    "crawl": ("/api/v1/crawl",),
    # 提取：config/model/result 三个子 router 整片挂闸；task 子 router 逐端点挂，
    # 因为其中两个是 D2 的续跑入口（见 GATE_EXEMPT_PATHS）。
    "extraction": ("/api/v1/extraction",),
    # 数据问答**没有统一前缀** ⇒ 只能显式枚举。范围 = routes_query.py 的全部端点
    # 减掉 /health 与 /system 两个平台端点（见 NON_MODULE_ROUTES）。
    "nl2sql": (
        "/api/v1/schema",       # 段边界：含 /schema/index、/schema/profile、/schema/preview/{table}
        "/api/v1/query",
        "/api/v1/query/stream",
        "/api/v1/export",       # 段边界：**不会**命中平台的 /api/v1/export-report
        "/api/v1/format-sql",
        "/api/v1/execute",
        "/api/v1/execute-curated",
        "/api/v1/polish-text",
        "/api/v1/generate-report",
        "/api/v1/analyze",
    ),
    # 智能调度（v0.112）：**独立前缀**，刻意不复用 /api/v1/query。
    #
    # 🔴 为什么不能挂在 nl2sql 名下：本表的模块集合必须**两两无交集**
    #    （tests/test_module_routes_coverage.py 断言）。若 agent 复用 /api/v1/query/stream，
    #    那条路径只能归一个模块 ⇒ agent 要么抢走 nl2sql 的路径（关数据问答时把问答也关了），
    #    要么自己**一个端点都没有** ⇒ 「关掉 agent」在 HTTP 层什么都关不掉，
    #    正是那个测试专门防的「静默漏门」。独立前缀让闸门第一次有地方挂。
    #
    # ⚠️ agent 的工具内部会调 run_pipeline（那是 nl2sql 的执行层闸门，照常生效），
    #    所以「开了 agent 但关了 nl2sql」时工具集为空 —— 由 agent/tools.build_tools
    #    按已开通模块动态装配处理，不是靠这里。
    "agent": ("/api/v1/agent",),
}

# D2「已进入系统的工作要走完」的 HTTP 续跑入口 —— 必须放行。
# 提取：三个端点都落在 /api/v1/extraction 前缀内，整片挂闸会把它们一起 403 ⇒ 正面违反 D2。
#   · /progress 是 SSE，打开 pending/paused 行时会 run_task(origin="resume")（api/_shared.py）
#     —— 设计稿 §6.4 的例外清单只写了 retry/resume 两个，**漏了这条**（勘误已记入设计稿）。
# 爬虫：无 HTTP 续跑端点（继续抓取走 POST /sources/{id}/run，那**是**新工作，照拦）。
GATE_EXEMPT_PATHS: frozenset[str] = frozenset({
    "/api/v1/extraction/tasks/{task_id}/retry",
    "/api/v1/extraction/tasks/{task_id}/resume",
    "/api/v1/extraction/tasks/{task_id}/progress",
})

# 不属于任何模块的 `/api/v1` 前缀 —— 平台层与共享面。
#
# 🔴 归到这里 **≠** 这些端点属于「平台」。它只表示**本轮不随模块开关一并关闭**。
#    分类口径：端点是否**只**为某一个可售卖模块的工作流服务。
#    语义层、问答历史、会话、问题库、示例、看板等是模块周边的**共享面**，
#    本轮按平台层处理（设计稿 §6.4 的 nl2sql 清单也只到 routes_query.py 这一层）。
#    ⇒ 已知边界，不是遗漏：关掉数据问答后，这些读写面仍然可用。
#    要收紧时改这张表 + 对应端点挂闸 + 跑 tests/test_module_routes_coverage.py。
NON_MODULE_ROUTES: tuple[str, ...] = (
    "/api/v1/admin",
    "/api/v1/alerts",
    "/api/v1/annotations",
    "/api/v1/audit-log",
    "/api/v1/auth",
    "/api/v1/boards",
    "/api/v1/cache",
    "/api/v1/chains",
    "/api/v1/conversations",
    "/api/v1/cost",
    "/api/v1/dml",
    "/api/v1/docs",
    "/api/v1/email-schedule",
    "/api/v1/examples",
    "/api/v1/export-report",     # ⚠️ 与数据问答的 /api/v1/export 同族不同物，靠段边界区分
    "/api/v1/favorites",
    "/api/v1/health",            # 🔴 永不挂闸：判 unhealthy 会让容器被反复重启
    "/api/v1/history",
    "/api/v1/insight-feedback",
    "/api/v1/insight-templates",
    "/api/v1/kb",
    "/api/v1/masking",
    "/api/v1/prompts",
    "/api/v1/review",
    "/api/v1/schedule",
    "/api/v1/semantic",
    "/api/v1/shares",
    # ④ 技能包：内容面，与 /api/v1/semantic 同族 ⇒ 同属平台层（关掉业务模块不锁术语库，D6）。
    # 段边界匹配 ⇒ /api/v1/skill-packs/{id}/install 自动覆盖，无需逐条登记。
    "/api/v1/skill-packs",
    "/api/v1/stats",
    "/api/v1/system",            # 🔴 永不挂闸：排障入口
)


def matches_module(path: str, prefixes: tuple[str, ...]) -> bool:
    """精确匹配，或**段边界**匹配（前缀不是以 / 收尾时按 + "/" 判）。

    /api/v1/export        → 命中 "/api/v1/export"      ✓
    /api/v1/export-report → 不命中（下一段是 "-report" 而非 "/"）✓
    /api/v1/schema/index  → 命中 "/api/v1/schema"      ✓
    /api/v1/schemas       → 不命中                     ✓
    """
    for p in prefixes:
        if path == p or path.startswith(p if p.endswith("/") else p + "/"):
            return True
    return False


# ═══════════════════════════════════════════════════════════
# 存储层
# ═══════════════════════════════════════════════════════════

class _RecordStore:
    """成本记录存储基类：一个租户 × 一种 record_type。

    v0.97 抽出。子类只声明两个类属性（`record_type` / `legacy_json_name`），
    历史 JSON 一次性回填、即时 INSERT、按类型隔离的查询都在这里，不再复制粘贴。
    """

    record_type: str = ""        # 子类必须声明
    legacy_json_name: str = ""   # 子类必须声明（历史 JSON 文件名，回填用）

    def _init_records(self, tenant_id: str) -> None:
        """由子类 __init__ 调用，初始化记录侧状态（模型侧状态由 CostStore 自己管）。"""
        self._tenant_id = tenant_id
        self._records_path = Path(settings.project_root) / "data" / tenant_id / self.legacy_json_name
        self._lock = threading.Lock()
        self._loaded = False

    # ── 载入 / 一次性 JSON → DB 回填 ──

    def _has_records(self, session) -> bool:
        return (
            session.query(CostRecordORM)
            .filter(
                CostRecordORM.tenant_id == self._tenant_id,
                CostRecordORM.record_type == self.record_type,
            )
            .count() > 0
        )

    def _ensure_loaded(self) -> None:
        """确保历史 JSON 已回填进 DB（一次性；此后所有读写直接走 DB）。"""
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            session = get_meta_session()
            try:
                self._backfill(session)
            finally:
                session.close()
            self._loaded = True

    def _backfill(self, session) -> None:
        """子类可覆写（CostStore 还要回填模型文件）。默认只回填本类型的记录。"""
        if not self._has_records(session):
            self._backfill_records(session)

    def _backfill_records(self, session) -> None:
        """历史 JSON → DB（逐行跳过脏数据）。"""
        if not self._records_path.exists():
            return  # 没有历史文件是常态（新类型从第一天就走 DB），不告警
        try:
            data = json.loads(self._records_path.read_text())
        except Exception as e:  # noqa: BLE001  文件损坏属外部数据，告警后跳过
            logger.warning(f"[cost] {self._records_path.name} JSON 解析失败，跳过回填: {e}")
            return
        if not isinstance(data, list):
            logger.warning(f"[cost] {self._records_path.name} 顶层不是数组，跳过回填")
            return
        n = 0
        for e in data:
            try:
                rec = CostRecord(**e)
            except Exception as e:  # noqa: BLE001  单条坏数据仅跳行
                logger.warning(f"[cost] 回填 {self._records_path.name} 脏行跳过: {e}")
                continue
            if not rec.id:
                rec.id = _hash_id(rec.model_id + rec.task_id + _now())
            rec.created_at = rec.created_at or _now()
            session.add(CostRecordORM(**_record_to_row(rec, self._tenant_id, self.record_type)))
            n += 1
        if n:
            session.commit()
            logger.info(f"[cost] 历史成本记录回填 DB: {n} 条（type={self.record_type} tenant={self._tenant_id}）")

    # ── 写 ──

    def _insert_record(self, r: CostRecord) -> CostRecord:
        """即时 INSERT 提交（零丢失，不攒内存）。"""
        self._ensure_loaded()
        if not r.id:
            r.id = _hash_id(r.model_id + r.task_id + _now())
        r.created_at = _now()
        session = get_meta_session()
        try:
            session.add(CostRecordORM(**_record_to_row(r, self._tenant_id, self.record_type)))
            session.commit()
        finally:
            session.close()
        return r

    # ── 读：唯一查询原语（tenant_id + record_type 恒为必过滤项）──

    def _query_records(self, *, types=None, model_id: str = "", days: int | None = None,
                       username: str = "", offset: int = 0, limit: int = 50) -> list[CostRecord]:
        """types=None → 只本类型；传元组 → 这些类型（预算巡检要全部类型，见 get_all_records）。"""
        self._ensure_loaded()
        session = get_meta_session()
        try:
            q = session.query(CostRecordORM).filter(
                CostRecordORM.tenant_id == self._tenant_id,
                CostRecordORM.record_type.in_(types or (self.record_type,)),
            )
            if days is not None:
                q = q.filter(CostRecordORM.created_at >= datetime.now() - timedelta(days=days))
            if model_id:
                q = q.filter(CostRecordORM.model_id == model_id)
            if username:
                q = q.filter(CostRecordORM.username == username)
            rows = (
                q.order_by(CostRecordORM.created_at.desc())
                .offset(offset).limit(limit).all()
            )
            return [_record_from_row(r) for r in rows]
        finally:
            session.close()


class CostStore(_RecordStore):
    """成本数据持久化存储（meta 库 cost_models / cost_records 表，record_type='extraction'）。

    历史 JSON（data/{tenant}/cost_models.json + cost_records.json）在首次加载时
    一次性回填进 DB（逐行跳过脏数据），此后 DB 为唯一事实源；add_record 即时
    INSERT 提交（零丢失，flush_records 仅为 API 兼容占位）。
    """

    record_type = RECORD_TYPE_EXTRACTION
    # 提取侧的历史文件名没有类型后缀（其它类型是 cost_records_{type}.json）
    legacy_json_name = "cost_records.json"

    def __init__(self, tenant_id: str = "default"):
        self._init_records(tenant_id)
        self._models_path = Path(settings.project_root) / "data" / tenant_id / "cost_models.json"

    # ── 载入 / 一次性 JSON → DB 回填 ──

    def _backfill(self, session) -> None:
        """模型与记录两个文件各自独立判断：DB 中该租户已有对应数据则跳过（已迁移）。"""
        has_models = (
            session.query(CostModelORM)
            .filter(CostModelORM.tenant_id == self._tenant_id)
            .count() > 0
        )
        if not has_models and self._models_path.exists():
            self._backfill_models(session)
        super()._backfill(session)  # 本类型的记录（exists + has_records 两道判断在基类里）

    def _backfill_models(self, session) -> None:
        try:
            data = json.loads(self._models_path.read_text())
        except Exception as e:  # noqa: BLE001  文件损坏属外部数据，告警后跳过
            logger.warning(f"[cost] {self._models_path.name} JSON 解析失败，跳过回填: {e}")
            return
        if not isinstance(data, list):
            logger.warning(f"[cost] {self._models_path.name} 顶层不是数组，跳过回填")
            return
        n = 0
        for e in data:
            try:
                m = CostModel(**e)
            except Exception as e:  # noqa: BLE001  单条坏数据仅跳行
                logger.warning(f"[cost] 回填 {self._models_path.name} 脏行跳过: {e}")
                continue
            if not m.id:
                m.id = _hash_id(m.identifier + _now())
            m.updated_at = m.updated_at or _now()
            session.add(CostModelORM(**_model_to_row(m, self._tenant_id)))
            n += 1
        if n:
            session.commit()
            logger.info(f"[cost] 历史模型回填 DB: {n} 条（tenant={self._tenant_id}）")

    # ── 模型 CRUD ──

    def list_models(self) -> list[CostModel]:
        self._ensure_loaded()
        session = get_meta_session()
        try:
            rows = (
                session.query(CostModelORM)
                .filter(CostModelORM.tenant_id == self._tenant_id)
                .order_by(CostModelORM.sort_order)
                .all()
            )
            return [_model_from_row(r) for r in rows]
        finally:
            session.close()

    def get_model(self, identifier: str) -> CostModel | None:
        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = (
                session.query(CostModelORM)
                .filter(
                    CostModelORM.tenant_id == self._tenant_id,
                    CostModelORM.identifier == identifier,
                )
                .first()
            )
            return _model_from_row(row) if row else None
        finally:
            session.close()

    def create_model(self, m: CostModel) -> CostModel:
        self._ensure_loaded()
        if not m.id:
            m.id = _hash_id(m.identifier + _now())
        m.created_at = m.created_at or _now()
        m.updated_at = _now()
        row_data = _model_to_row(m, self._tenant_id)
        session = get_meta_session()
        try:
            existing = (
                session.query(CostModelORM)
                .filter(
                    CostModelORM.tenant_id == self._tenant_id,
                    CostModelORM.identifier == m.identifier,
                )
                .first()
            )
            if existing:  # 同 identifier 幂等：转更新（对应旧 dict 覆写语义）
                for col, val in row_data.items():
                    setattr(existing, col, val)
            else:
                session.add(CostModelORM(**row_data))
            session.commit()
        finally:
            session.close()
            invalidate_models_cache(self._tenant_id)
        return m

    def update_model(self, identifier: str, data: dict) -> CostModel | None:
        self._ensure_loaded()
        allowed = {"name", "provider", "pricing_mode", "enabled", "currency",
                   "input_price", "output_price", "image_price", "request_price",
                   "duration_price", "periodic_cost", "price_unit",
                   "context_limit", "max_output_tokens", "timeout", "max_retries", "remark",
                   "budget_period", "budget_limit",
                   "warn_enabled", "warn_type", "warn_value", "warn_channels", "warn_template",
                   "limit_enabled", "limit_type", "limit_value", "limit_action", "limit_channels", "limit_template", "throttle_rps",
                   "audience",
                   "blocked_reason", "blocked_at",
                   "monthly_budget", "alert_threshold_80", "alert_threshold_100", "overrun_action",
                   "sort_order", "identifier"}
        session = get_meta_session()
        try:
            row = (
                session.query(CostModelORM)
                .filter(
                    CostModelORM.tenant_id == self._tenant_id,
                    CostModelORM.identifier == identifier,
                )
                .first()
            )
            if not row:
                return None
            m = _model_from_row(row)
            # 运行期统计字段由巡检/统计计算，路由更新不应覆盖
            old_cost = m.month_cost
            old_pct = m.budget_usage_pct
            for k, v in data.items():
                if k in allowed and k != "id":
                    setattr(m, k, v)
            m.month_cost = old_cost
            m.budget_usage_pct = old_pct
            m.updated_at = _now()
            for col, val in _model_to_row(m, self._tenant_id).items():
                setattr(row, col, val)
            session.commit()
            return m
        finally:
            session.close()
            invalidate_models_cache(self._tenant_id)

    def update_runtime_stats(self, identifier: str, *, month_cost: float, budget_usage_pct: float) -> bool:
        """持久化预算运行统计（巡检计算出的周期成本/使用率）。"""
        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = (
                session.query(CostModelORM)
                .filter(
                    CostModelORM.tenant_id == self._tenant_id,
                    CostModelORM.identifier == identifier,
                )
                .first()
            )
            if not row:
                return False
            row.month_cost = month_cost
            row.budget_usage_pct = budget_usage_pct
            session.commit()
            return True
        finally:
            session.close()

    def delete_model(self, identifier: str) -> bool:
        self._ensure_loaded()
        session = get_meta_session()
        try:
            n = (
                session.query(CostModelORM)
                .filter(
                    CostModelORM.tenant_id == self._tenant_id,
                    CostModelORM.identifier == identifier,
                )
                .delete(synchronize_session=False)
            )
            session.commit()
            return n > 0
        finally:
            session.close()
            invalidate_models_cache(self._tenant_id)

    def identifier_exists(self, identifier: str, exclude_id: str = "") -> bool:
        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = (
                session.query(CostModelORM)
                .filter(
                    CostModelORM.tenant_id == self._tenant_id,
                    CostModelORM.identifier == identifier,
                )
                .first()
            )
            if not row:
                return False
            if exclude_id and row.id == exclude_id:
                return False
            return True
        finally:
            session.close()

    # ── 成本记录 ──

    def add_record(self, r: CostRecord) -> CostRecord:
        """写入一条提取成本记录（即时 INSERT）。"""
        return self._insert_record(r)

    def flush_records(self):
        """兼容占位：add_record 已即时写库，无需批量刷盘。"""

    def get_all_records(self, limit: int = 200000) -> list[CostRecord]:
        """返回该租户**全部模块**的成本记录（不限日期窗）。

        🔴 v0.97：这里**刻意不再按 record_type 过滤**。它是预算巡检
        （`background.py run_cost_patrol`）的唯一数据源，而口径已拍板为
        「一个模型一个预算池」—— 提取 / 数据问答 / 将来爬虫的花费都算进
        同一个模型的预算。过滤掉任何一类，那类的花费就永远不计入预算。
        """
        return self._query_records(types=RECORD_TYPES, limit=limit)

    def get_records(self, model_id: str = "", days: int = 30, offset: int = 0,
                    limit: int = 50, record_type: str = "") -> list[CostRecord]:
        """按模型取成本明细。record_type 留空 = **全部模块**（与预算池口径一致）。"""
        types = (record_type,) if record_type else RECORD_TYPES
        return self._query_records(types=types, model_id=model_id, days=days,
                                   offset=offset, limit=limit)

    def get_stats(self, days: int = 30) -> dict:
        """获取整体成本统计（**全部模块**，`per_module` 给按模块分栏）。

        🔴 v0.97：这里同样不再按 record_type 过滤。改前只聚合 `extraction`，
        而 `_Nl2sqlCostStore` **没有任何 API 读方** —— 数据问答的成本一直写库、
        却从没在任何页面上显示过（生产库实测 173 行 / ¥7.26 被静默漏掉）。
        `total_cost` / `total_calls` / `per_model` 现在是全模块合计，
        `per_module` 给前端做「各模块消耗」分栏。原有键**一个不少**（成本页直读）。
        """
        self._ensure_loaded()
        cutoff = datetime.now() - timedelta(days=days)
        session = get_meta_session()
        try:
            rows = (
                session.query(CostRecordORM)
                .filter(
                    CostRecordORM.tenant_id == self._tenant_id,
                    CostRecordORM.created_at >= cutoff,
                )
                .all()
            )
            models = (
                session.query(CostModelORM)
                .filter(CostModelORM.tenant_id == self._tenant_id)
                .all()
            )
        finally:
            session.close()
        total_cost = 0.0
        total_calls = 0
        today_calls = 0
        today = _time.strftime("%Y-%m-%d")
        per_model: dict[str, dict] = {}
        # 三个模块都预置成零桶：前端不必判 undefined，爬虫接了模型也不用改前端。
        per_module: dict[str, dict] = {
            t: {"cost": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0}
            for t in RECORD_TYPES
        }

        for row in rows:
            r = _record_from_row(row)
            total_cost += r.cost
            total_calls += 1
            if r.created_at.startswith(today):
                today_calls += 1
            if r.model_id not in per_model:
                per_model[r.model_id] = {"cost": 0.0, "calls": 0, "name": r.model_name}
            per_model[r.model_id]["cost"] += r.cost
            per_model[r.model_id]["calls"] += 1
            # 库里可能有 RECORD_TYPES 之外的存量取值 → setdefault 兜住，别丢账
            bucket = per_module.setdefault(
                row.record_type, {"cost": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0})
            bucket["cost"] += r.cost
            bucket["calls"] += 1
            bucket["input_tokens"] += r.input_tokens
            bucket["output_tokens"] += r.output_tokens

        # 计算预算使用率（兼容新旧字段）
        alert_count = 0
        for row in models:
            m = _model_from_row(row)
            budget = m.budget_limit or m.monthly_budget
            warn_val = m.warn_value if m.warn_enabled else (80 if m.alert_threshold_80 else 0)
            if budget > 0:
                m_data = per_model.get(m.identifier, {})
                pct = round(m_data.get("cost", 0) / budget * 100, 1)
                if pct >= warn_val:
                    alert_count += 1
            m.total_calls = per_model.get(m.identifier, {}).get("calls", 0)
            m.today_calls = 0

        for t, b in per_module.items():
            b["cost"] = round(b["cost"], 2)

        return {
            "total_cost": round(total_cost, 2),
            "total_calls": total_calls,
            "today_calls": today_calls,
            "alert_count": alert_count,
            "per_model": per_model,
            "per_module": per_module,
            "record_type_labels": RECORD_TYPE_LABELS,
        }

    # ── 个人消耗（用户中心「我的消耗」）──

    def get_user_usage(self, username: str, days: int = 30, limit: int = 100) -> dict:
        """某用户本人的成本消耗，按 record_type × 模型 聚合 + 最近明细。

        🔴 `username` 由调用方从 `request.scope["username"]` 取（服务端身份），
        **绝不从 query / body 读** —— 否则等于把别人的账本开放成可越权查询。

        归属只认 `cost_records.username`：命中不了就是「未归属」，**不猜、不回落**。
        未归属条数一并返回，前端如实说明而不是静默吞掉。
        """
        self._ensure_loaded()
        cutoff = datetime.now() - timedelta(days=days)
        session = get_meta_session()
        try:
            rows = (
                session.query(CostRecordORM)
                .filter(
                    CostRecordORM.tenant_id == self._tenant_id,
                    CostRecordORM.created_at >= cutoff,
                )
                .order_by(CostRecordORM.created_at.desc())
                .all()
            )
        finally:
            session.close()

        mine: list = []
        unattributed = 0
        for row in rows:
            if not (row.username or "").strip():
                unattributed += 1
                continue
            if row.username == username:
                mine.append(_record_from_row(row))

        total_cost = 0.0
        per_module: dict[str, dict] = {
            t: {"cost": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0}
            for t in RECORD_TYPES
        }
        per_model: dict[str, dict] = {}
        for r in mine:
            total_cost += r.cost
            # 按模块分桶（用记录自身的 record_type；RECORD_TYPES 之外的存量值 setdefault 兜住，别丢账）
            tbucket = per_module.setdefault(
                r.record_type, {"cost": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0})
            tbucket["cost"] += r.cost
            tbucket["calls"] += 1
            tbucket["input_tokens"] += r.input_tokens
            tbucket["output_tokens"] += r.output_tokens
            key = r.model_id or r.model_name or "未知模型"
            if key not in per_model:
                per_model[key] = {"cost": 0.0, "calls": 0, "name": r.model_name or key}
            per_model[key]["cost"] += r.cost
            per_model[key]["calls"] += 1

        for t, b in per_module.items():
            b["cost"] = round(b["cost"], 2)
        for b in per_model.values():
            b["cost"] = round(b["cost"], 2)

        return {
            "username": username,
            "days": days,
            "total_cost": round(total_cost, 2),
            "total_calls": len(mine),
            "per_module": per_module,
            "per_model": per_model,
            "record_type_labels": RECORD_TYPE_LABELS,
            "unattributed_calls": unattributed,
            "records": [
                {"id": r.id, "record_type": r.record_type, "task_id": r.task_id,
                 "task_name": r.task_name, "model_id": r.model_id, "model_name": r.model_name,
                 "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
                 "cost": r.cost, "currency": r.currency, "status": r.status,
                 "created_at": r.created_at}
                for r in mine[: max(0, int(limit))]
            ],
        }


# ── 通用 LLM 成本追踪 ──

class CostTrackingLLM:
    """LLM 代理 —— 自动记录每次 ainvoke 的 Token 消耗成本。

    用法:
        from ..cost.store import wrap_llm
        llm = wrap_llm(original_llm, label="nl2sql")

    无需改动任何调用点，所有通过此实例的 ainvoke 调用自动记账。
    """

    def __init__(self, llm, label: str = "", username: str = "",
                 use_main_store: bool = False, tenant_id: str = "default",
                 record_type: str = ""):
        object.__setattr__(self, "_llm", llm)
        object.__setattr__(self, "_label", label)
        object.__setattr__(self, "_username", username)
        # v0.97：`use_main_store` 这个布尔其实是「记到哪个 record_type」的替身。
        # 保留它做向后兼容（存量调用点不改），但真正的判据收敛成 record_type ——
        # 爬虫将来接模型时传 `record_type=RECORD_TYPE_CRAWL` 即可，不必再加一个布尔。
        object.__setattr__(self, "_use_main_store", use_main_store)
        object.__setattr__(self, "_record_type", record_type or (
            RECORD_TYPE_EXTRACTION if use_main_store else RECORD_TYPE_NL2SQL))
        object.__setattr__(self, "_tenant_id", tenant_id)

    def set_context(self, label: str = "", username: str = "", tenant_id: str | None = None):
        """更新调用上下文（每次请求前调用）。"""
        if label:
            object.__setattr__(self, "_label", label)
        if username:
            object.__setattr__(self, "_username", username)
        if tenant_id:
            object.__setattr__(self, "_tenant_id", tenant_id)

    def __getattr__(self, name):
        return getattr(self._llm, name)

    def __setattr__(self, name, value):
        try:
            object.__setattr__(self, name, value)
        except Exception:
            setattr(self._llm, name, value)

    async def ainvoke(self, *args, **kwargs):
        import time, asyncio
        t0 = time.time()
        response = await self._llm.ainvoke(*args, **kwargs)
        elapsed = time.time() - t0
        try:
            response._cost_t0 = t0
        except Exception:
            pass
        # 每次 LLM 往返计时 + 输入/输出 token + 输出字符数 → 定位耗时卡点：
        # 排队/重试 vs 输出生成长度（耗时长但 out_t 小 = 服务端慢；out_t 大 = 生成耗时主导）
        if elapsed >= 0.5:
            try:
                content = getattr(response, "content", None)
                if isinstance(content, str):
                    out_len = len(content)
                elif isinstance(content, list):
                    out_len = sum(len(str(c.get("text", ""))) for c in content if isinstance(c, dict))
                else:
                    out_len = len(str(content))
            except Exception:
                out_len = -1
            try:
                usage = (getattr(response, "response_metadata", {}) or {}).get("token_usage", {}) or {}
                in_t = usage.get("input_tokens") or usage.get("prompt_tokens") or 0
                out_t = usage.get("output_tokens") or usage.get("completion_tokens") or 0
            except Exception:
                in_t = out_t = 0
            logger.info(
                f"[cost] LLM ainvoke [{self._label}] "
                f"[{getattr(self._llm, 'model', None) or getattr(self._llm, 'model_name', None) or '-'}] "
                f"耗时 {elapsed:.2f}s | "
                f"input={in_t}tok output={out_t}tok | 输出 {out_len} 字符"
            )
        # 两条定价路径的既有逻辑**刻意不合并**（提取侧与数据问答侧的计费分支略有差异，
        # 合并=改变存量账面）。这里只把「记到哪个 record_type」这一个维度抽出来。
        # 判据是 `record_type == extraction`（不是旧的 `use_main_store`）：存量两侧取值完全一致
        # （提取 = True = extraction；数据问答 = False = nl2sql），行为零变化；
        # 将来 crawl 走 `_do_record`（通用路径：按响应 model_name 匹配 + 含图片计价）。
        if self._record_type == RECORD_TYPE_EXTRACTION:
            asyncio.ensure_future(record_extraction_cost(
                response, self._label, self._username,
                tenant_id=self._tenant_id, record_type=self._record_type))
        else:
            asyncio.ensure_future(_do_record(
                response, self._label, self._username,
                tenant_id=self._tenant_id, record_type=self._record_type))
        return response


_models_cache: dict[str, dict] = {}  # {tenant_id: {model_id: model}}
_models_cache_lock = threading.Lock()


def _get_models_cached(tenant_id: str = "default"):
    if tenant_id not in _models_cache:
        with _models_cache_lock:
            if tenant_id not in _models_cache:
                store = get_cost_store(tenant_id)
                _models_cache[tenant_id] = {m.identifier: m for m in store.list_models()}
    return _models_cache[tenant_id]


def invalidate_models_cache(tenant_id: str | None = None):
    """清除模型缓存。tenant_id=None 清除全部租户缓存。"""
    global _models_cache
    with _models_cache_lock:
        if tenant_id is None:
            _models_cache = {}
        else:
            _models_cache.pop(tenant_id, None)


async def record_extraction_cost(response, label: str = "extraction", username: str = "",
                                 tenant_id: str = "default",
                                 record_type: str = RECORD_TYPE_EXTRACTION):
    """记录提取引擎 LLM 调用成本（写入主 cost_records 表，非 NL2SQL 文件）。"""
    try:
        store = _get_record_store(record_type, tenant_id)
        # 🔴 模型表是**租户级**的，与 record_type 无关 —— 一律从 CostStore 取。
        # 别改成 `store.list_models()`：`_GenericRecordStore`（crawl 等通用类型）**没有**这个方法，
        # 而下面那个裸 `except: pass` 会把 AttributeError 吞掉，表现为「成本静默不记账」。
        models = {m.identifier: m for m in get_cost_store(tenant_id).list_models()}
        if not models:
            return
        import time
        t0 = getattr(response, "_cost_t0", None) or time.time()
        duration_ms = (time.time() - t0) * 1000
        meta = getattr(response, "response_metadata", {}) or {}
        usage = meta.get("token_usage", {}) or {}
        input_t = usage.get("input_tokens") or usage.get("prompt_tokens") or usage.get("total_tokens", 0)
        output_t = usage.get("output_tokens") or usage.get("completion_tokens", 0)
        resp_model = (meta.get("model_name", "") or "").strip().lower()
        for identifier, model in models.items():
            if not model.enabled:
                continue
            if resp_model and identifier != resp_model:
                continue
            if model.pricing_mode == "request":
                cost_val = model.request_price
            elif model.pricing_mode == "duration":
                cost_val = (duration_ms / 1000) * model.duration_price
            else:
                cost_val = (input_t / 1_000_000) * model.input_price + (output_t / 1_000_000) * model.output_price
            if cost_val <= 0:
                continue
            store.add_record(CostRecord(
                model_id=identifier, model_name=model.name,
                task_id=label, task_name=label, username=username,
                input_tokens=input_t, output_tokens=output_t,
                duration_ms=round(duration_ms, 1),
                cost=round(cost_val, 6), currency=model.currency, status="success"))
            import logging
            logging.getLogger(__name__).info(
                f"[成本] {label} user={username} model={identifier} input={input_t} output={output_t}"
                f" duration={duration_ms:.0f}ms cost={round(cost_val,6)} {model.currency}")
    except Exception:
        pass


async def _do_record(response, label: str, username: str = "", tenant_id: str = "default",
                     record_type: str = RECORD_TYPE_NL2SQL):
    """内部：写入非提取模块的成本记录（同表不同 record_type，与提取天然隔离）。"""
    import logging
    logger = logging.getLogger(__name__)
    try:
        models = _get_models_cached(tenant_id)
        enabled_models = {k: v for k, v in models.items() if v.enabled}
        if not enabled_models:
            logger.debug(f"[成本] {label}: 无启用的成本模型，跳过")
            return

        import time
        t0 = getattr(response, "_cost_t0", None) or time.time()
        duration_ms = (time.time() - t0) * 1000

        meta = getattr(response, "response_metadata", {}) or {}
        usage = meta.get("token_usage", {}) or {}
        input_t = usage.get("input_tokens") or usage.get("prompt_tokens", 0)
        output_t = usage.get("output_tokens") or usage.get("completion_tokens", 0)
        # v0.112 兼容读取：LangChain 的 `AIMessage` / `AIMessageChunk` 把用量放在**顶层**
        # `usage_metadata`，而 OpenAI 兼容的原始响应放在 `response_metadata["token_usage"]`。
        # 智能调度的**流式**轮只有前者可用（见 record_llm_usage 的调用方 agent/loop.py）。
        # 🔴 仅在上面两个键都为 0 时才回落 ⇒ **既有路径的结果一字不变**。
        if input_t + output_t <= 0:
            _um = getattr(response, "usage_metadata", None) or {}
            input_t = int(_um.get("input_tokens", 0) or 0)
            output_t = int(_um.get("output_tokens", 0) or 0)

        if input_t + output_t <= 0:
            logger.debug(f"[成本] {label}: token 为 0 (keys={list(usage.keys())})，跳过")
            return

        rec_store = _get_record_store(record_type, tenant_id)
        # 优先匹配 response 中的 model_name，避免向所有模型重复记账
        resp_model = (meta.get("model_name", "") or "").strip().lower()
        recorded = 0
        for identifier, model in enabled_models.items():
            if resp_model and identifier != resp_model:
                continue  # 只记录实际使用的模型，不向其他模型多记账
            if model.pricing_mode == "token":
                cost_val = (input_t / 1_000_000) * model.input_price + (output_t / 1_000_000) * model.output_price
            elif model.pricing_mode == "token_media":
                cost_val = (input_t / 1_000_000) * model.input_price + (output_t / 1_000_000) * model.output_price
            elif model.pricing_mode == "request":
                cost_val = model.request_price
            elif model.pricing_mode == "duration":
                cost_val = (duration_ms / 1000) * model.duration_price
            else:
                continue
            if cost_val <= 0:
                continue
            record = CostRecord(
                model_id=identifier, model_name=model.name,
                task_id=label, task_name=label, username=username,
                input_tokens=input_t, output_tokens=output_t,
                duration_ms=round(duration_ms, 1),
                cost=round(cost_val, 6),
                currency=model.currency, status="success",
            )
            rec_store.add(record)
            recorded += 1
            logger.info(
                f"[成本] {label} user={username} model={identifier} input={input_t} output={output_t}"
                f" duration={duration_ms:.0f}ms cost={round(cost_val,6)} {model.currency}")
        if recorded == 0:
            logger.debug(f"[成本] {label}: input={input_t} output={output_t} 但无可匹配定价模型")
    except Exception as e:
        logger.warning(f"[成本] {label}: 记录异常 {e}")


async def record_llm_usage(response, *, label: str, record_type: str,
                           username: str = "", tenant_id: str = "default") -> None:
    """公开的**手动记账**入口 —— 给够不着 `CostTrackingLLM.ainvoke` 的调用方用。

    🔴 为什么需要它（两条已实测确认的缺口，施工记录见 docs/agent-design.md）：

    1. `CostTrackingLLM.__getattr__` 把 `bind_tools` **转发给内层裸 llm**，
       而全类**唯一**的记账点在 `CostTrackingLLM.ainvoke` 里 ⇒ 一旦走
       `wrap_llm(...).bind_tools(tools)`，**绑工具的调用全程不记账**。
       解法是**先绑再包**：`wrap_llm(raw.bind_tools(tools), ...)`。
    2. 但**流式**那条路连代理都绕开：`astream_completion` 直接打
       `llm.async_client.create()`（`llm/langchain_agent.py`），一路上没有任何记账点 ——
       它**已经拿到了 `usage`，只是没人记**。智能调度的最终答案轮走的正是这条路。

    🔴 **`label` 与 `record_type` 是必填、刻意不给默认值。** 默认值会把
    「忘了传」变成「静默记到别的模块名下」（R7 成本错账），而错账比丢账更难查 ——
    丢账至少金额对不上会有人问，错账是**看着一切正常**。宁可当场 TypeError。

    Args:
        response: 带 `usage_metadata` / `response_metadata` 的 LLM 响应对象
        label: 调用点（排障用），如 `"agent"` / `"agent_tool"`
        record_type: 归哪个模块的预算（见 `RECORD_TYPES`）——**按真实归属**，
            不由调用方所在模块决定：agent 工具内部的 SQL 花销记 `nl2sql`
        username / tenant_id: 归属；tenant_id 漏传会落 default 空间
    """
    await _do_record(response, label, username=username, tenant_id=tenant_id,
                     record_type=record_type)


def wrap_llm(llm, label: str = "", username: str = "", use_main_store: bool = False,
             tenant_id: str = "default", record_type: str = ""):
    """给 LLM 实例包一层成本追踪代理。

    `record_type` 决定这笔花销记到哪个模块（见 RECORD_TYPES）。存量调用点继续用
    `use_main_store=True` 表示提取侧；**爬虫接入时传 `record_type=RECORD_TYPE_CRAWL`**。
    """
    return CostTrackingLLM(llm, label, username, use_main_store, tenant_id, record_type) if llm else llm


# ── 通用记录 store（数据问答 / 爬虫 / 将来任何新模块）──

class _GenericRecordStore(_RecordStore):
    """按 record_type 参数化的成本记录 store —— 没有专属模型/统计需求的模块用它。

    历史 JSON 文件名按类型推导：`cost_records_{record_type}.json`
    （`nl2sql` → `cost_records_nl2sql.json`，与 v0.97 之前的文件名一致）。
    """

    def __init__(self, tenant_id: str = "default", record_type: str = RECORD_TYPE_NL2SQL):
        self.record_type = record_type
        self.legacy_json_name = f"cost_records_{record_type}.json"
        self._init_records(tenant_id)

    # 基类里叫 `_ensure_loaded`，这里保留旧名 `_load` 给存量调用点/测试
    def _load(self):
        self._ensure_loaded()

    def add(self, r: CostRecord) -> CostRecord:
        return self._insert_record(r)

    # `_do_record` 走 `add`，但统一走 `add_record` 更省心（两个名字都能用）
    def add_record(self, r: CostRecord) -> CostRecord:
        return self._insert_record(r)

    def flush(self):
        """兼容占位：add 已即时写库，无需批量刷盘。"""

    def flush_records(self):
        """兼容占位（与 CostStore 同名，供 flush_all_cost_stores 统一调用）。"""

    def get_records(self, days: int = 30, offset: int = 0, limit: int = 50) -> list[CostRecord]:
        return self._query_records(days=days, offset=offset, limit=limit)


class _Nl2sqlCostStore(_GenericRecordStore):
    """NL2SQL 查询 + 洞察/追问成本记录（meta 库 cost_records，record_type='nl2sql'）。

    与提取成本（CostStore）同表不同 record_type，天然隔离；add 即时 INSERT。
    """

    def __init__(self, tenant_id: str = "default"):
        super().__init__(tenant_id, RECORD_TYPE_NL2SQL)


_nl2sql_stores: dict[str, _Nl2sqlCostStore] = {}
_nl2sql_store_lock = threading.Lock()


def _get_nl2sql_store(tenant_id: str = "default") -> _Nl2sqlCostStore:
    with _nl2sql_store_lock:
        if tenant_id not in _nl2sql_stores:
            _nl2sql_stores[tenant_id] = _Nl2sqlCostStore(tenant_id=tenant_id)
        return _nl2sql_stores[tenant_id]


# 通用 store 注册表：key = (tenant_id, record_type)（nl2sql 走它自己的单例，见上）
_record_stores: dict[tuple[str, str], _GenericRecordStore] = {}
_record_store_lock = threading.Lock()


def _get_record_store(record_type: str, tenant_id: str = "default"):
    """按 record_type 取写入用的 store。

    `extraction` 有专属的 `CostStore`（模型 CRUD + 统计），其余类型用通用 store。
    🔴 这是「加一个模块」的唯一入口 —— 新模块只需要在 `RECORD_TYPES` 里登记，
    不用再抄一份 store，也不用改这里的任何分支（nl2sql 命中上面的专属单例）。
    """
    if record_type == RECORD_TYPE_EXTRACTION:
        return get_cost_store(tenant_id)
    if record_type == RECORD_TYPE_NL2SQL:
        return _get_nl2sql_store(tenant_id)
    with _record_store_lock:
        key = (tenant_id, record_type)
        if key not in _record_stores:
            _record_stores[key] = _GenericRecordStore(tenant_id, record_type)
        return _record_stores[key]


# ── 单例 ──

_stores: dict[str, CostStore] = {}
_store_lock = threading.Lock()


def get_cost_store(tenant_id: str = "default") -> CostStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = CostStore(tenant_id)
        return _stores[tenant_id]


def flush_all_cost_stores() -> None:
    """优雅关闭时一次性刷盘所有已实例化租户的成本记录。

    刷盘窗口（默认 5s）内 add_record 攒在内存里，进程退出前必须刷掉，
    否则最近几秒的成本数据丢在内存里。单租户刷盘失败不阻断关闭流程。
    """
    for tenant_id in list(_stores):
        try:
            _stores[tenant_id].flush_records()
        except Exception as e:  # noqa: BLE001  刷盘失败不阻断关闭
            logger.warning(f"[cost] 租户 {tenant_id} 成本刷盘失败: {e}")
    for tenant_id in list(_nl2sql_stores):
        try:
            _nl2sql_stores[tenant_id].flush()
        except Exception as e:  # noqa: BLE001  刷盘失败不阻断关闭
            logger.warning(f"[cost] 租户 {tenant_id} NL2SQL 成本刷盘失败: {e}")
