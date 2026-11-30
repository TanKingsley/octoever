"""成本管理 —— 数据模型与持久化。

存储后端为 meta 库 cost_models / cost_records 表（SQLAlchemy ORM，表已由
alembic 初始迁移 29c7527092c6 创建）。历史 JSON（data/{tenant}/cost_models.json、
cost_records.json、cost_records_nl2sql.json）在首次加载时一次性回填进 DB
（逐行跳过脏数据，复用 ④-3a 的按行容错），此后 DB 为唯一事实源；
add_record 即时 INSERT（零丢失，无需批量刷盘）。
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import json
import logging
import threading
import time as _time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from ..config import settings
from ..models.base import get_meta_session
from ..models.cost import CostModel as CostModelORM
from ..models.cost import CostRecord as CostRecordORM
from ..utils.audit_log import current_tenant
from ..utils.cost_context import current_cost_user

logger = logging.getLogger(__name__)


def _hash_id(text: str) -> str:
    return hashlib.md5(text.strip().encode()).hexdigest()[:12]


def _now() -> str:
    return _time.strftime("%Y-%m-%d %H:%M:%S")


# ── 成本记录主键：唯一生成点 ────────────────────────────────────────
# 🔴 旧写法 `_hash_id(model_id + task_id + _now())` 的 `_now()` 只到**秒** ⇒
# 同一秒内同 model_id + 同 task_id 的两笔生成**相同 id** ⇒ 裸 INSERT 撞主键 ⇒
# 被记账函数的 except 吞成一条 warning ⇒ **静默丢账**。
#
# 「同秒同模型同 label」不是理论情形，是本仓的常态：
#   · `api/pipeline.py` 的 3 路候选温度并行（同一个 cost_label="nl2sql"）；
#   · `llm/langchain_agent.py` 的「空输出 → 关思考重试」是**同一轮的第二次调用**，
#     两笔都是真钱，且由同一个 asyncio.gather 驱动 ⇒ 大概率落同一秒。
#
# 补「进程标识 + 进程内自增序号」：同进程内绝不重复，跨进程也不会撞。
# `_insert_record` 另有撞车主键重试兜底（md5 前 12 位仍有理论碰撞可能）。
_PROC_TAG = uuid4().hex[:8]
_id_seq = itertools.count(1)


def _new_record_id(model_id: str, task_id: str) -> str:
    """成本记录 id —— **唯一**生成点（即时写入与历史回填共用）。"""
    return _hash_id(f"{model_id}|{task_id}|{_now()}|{_PROC_TAG}|{next(_id_seq)}")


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
    # 默认 'user' —— 零订阅时与 'tenant' 等价（见 docs/archive/notification-channels-plan.md §3.2）。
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
    # 输入 token 里**其中**有多少是 prompt 前缀缓存命中（成本口径 ①，**只做展示**）。
    # 🔴 三态：`None` = 不知道（历史行 / 该 provider 不上报），`0` = 确实没命中。
    #    ⛔ 绝不 `or 0` / `default=0` —— 那就把「没这数据」说成「一次都没命中」。
    # ⛔ 绝不进计价：`input_tokens` 本身**已含**这部分（provider 的 `prompt_tokens` 是
    #    「命中 + 未命中」的总数），再乘一次价就是双算。
    # ⚠️ 加在**最后**（`record_type` 之后）：它是位置参数构造的尾部，插在中间会让
    #    既有的位置传参静默错位。`_record_to_row` 反射 `__dataclass_fields__`，
    #    所以这一个字段同时接好了 ORM 那侧，只需 `models/cost.py` 有对应的列。
    cached_tokens: int | None = None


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
# v0.161 登记：智能调度内部的**长期记忆抽取**（`agent/memory_extract.py`）。
# 🔴 **独立取值是用户 2026-10-05 拍的板**（设计稿 §6.2 / §12），理由是这一笔的性质
# 与 `agent` 不同：它**不产生任何用户可见的产物**，纯粹是后台为了下一轮少问几句
# 而花的钱。混进 `agent` 里 ⇒ 「智能调度花了多少」这个数字里有一块用户看不见的
# 开销，且**没人能把它们分开**（明细列只有 task_id/label，事后无法按语义筛）。
# ⇒ 上了成本页（`RECORD_TYPES`）才能回答「记忆这东西一个月花了我多少钱」，
#   而这个问题正是决定「要不要继续开」的唯一依据。
# ⚠️ 它**不是** `agent_tool` 那种「工具内部产生的、真实归属在别处」的花销
#    （对比 `RECORD_TYPE_AGENT` 注释里那条 nl2sql 口径）—— 这一笔就是记忆自己的钱。
RECORD_TYPE_AGENT_MEMORY = "agent_memory"
# 🆕 2026-11-30：研判产品（Investigation）自己的模型花销。它与 agent 的运行时
# 共用代码，但**产品归属是研判**：单卖/只开研判时必须能单独算这笔钱。
RECORD_TYPE_INVESTIGATION = "investigation"

RECORD_TYPES: tuple[str, ...] = (
    RECORD_TYPE_EXTRACTION, RECORD_TYPE_NL2SQL, RECORD_TYPE_CRAWL, RECORD_TYPE_AGENT,
    RECORD_TYPE_AGENT_MEMORY, RECORD_TYPE_INVESTIGATION,
)

# 🆕 2026-10-06（方向 B）：**业务模块** —— 计费口径里"用户看得见、能整块开通/关掉"的那几个。
#
# 🔴 它与 `RECORD_TYPES` **不是一回事**，⛔ 别合并回去。两者差的就是 `agent_memory`：
#   · `RECORD_TYPES` 是**计费口径** —— 一笔花销算在谁头上；`agent_memory` 必须在这里，
#     否则答不了「记忆这东西一个月花了我多少钱」（见上面那条注释）。
#   · `MODULE_TYPES` 是**能力口径** —— 有没有自己的屏、有没有独立的用户动作、
#     关掉它是不是"这个模块不给你用了"。长期记忆三条都不满足：
#     它零操作（抽取与召回全自动），设计稿 §8 也明写「**不做记忆开关**」。
#
# ⚠️ **合并的后果当场实测过**（2026-10-06）：`tenant_features.DEFAULT_FEATURES` 是
# `{k: True for k in RECORD_TYPES}` 派生的 ⇒ 加了一项计费口径，能力开关**也跟着多一个**。
# 于是超管在空间配置里能关掉一个**没有任何消费点**的开关（抽取/召回都不判它），
# 而 `describe_capabilities` 会对模型逐项播报「长期记忆：未开通」——
# 关掉了记忆照跑，模型却在跟用户说没开。**那道开关是假的。**
# ⇒ 派生关系从「能力口径 = 计费口径」收窄成「能力口径 = 业务模块」。
#
# ✅ 这不推翻 ① 那条不变式（「计费口径 / 能力口径 / 前端 tab 永远是同一组字符串」）——
#    它对**业务模块**仍然逐字成立：这四项就是成本页的那四张模块卡、
#    也是 `user.html` 里那四个开关（那一屏本来就只画了四个）。
#    变的只是：**辅助性花销**可以只进计费口径，不进能力口径。
MODULE_TYPES: tuple[str, ...] = (
    RECORD_TYPE_EXTRACTION, RECORD_TYPE_NL2SQL, RECORD_TYPE_CRAWL, RECORD_TYPE_AGENT,
    RECORD_TYPE_INVESTIGATION,
)

# 展示用中文名 —— 成本页与用户中心「我的消耗」共用，前端不再各抄一份映射。
# ⚠️ 名字里**点明"记忆"**而不是写成「智能调度·辅助」一类的从属描述：这一项跟
# `agent_tool` 一样会出现在用户的账单明细里，而用户能理解的只有「记忆」这个词。
RECORD_TYPE_LABELS: dict[str, str] = {
    RECORD_TYPE_EXTRACTION: "智能提取",
    RECORD_TYPE_NL2SQL: "数据问答",
    RECORD_TYPE_CRAWL: "爬虫采集",
    RECORD_TYPE_AGENT: "智能调度",
    RECORD_TYPE_AGENT_MEMORY: "长期记忆",
    RECORD_TYPE_INVESTIGATION: "智能研判",
}


# ── 前缀缓存（成本口径 ①）：按模块分桶 ────────────────────────────────
# ⚠️ 别叫「缓存命中」——本仓**已经在用**那个词指 NL2SQL 结果缓存
#   （`metrics_business.nl2sql_cache_hit_rate`、`dashboard.html`、`api/pipeline.py`
#   的 `cache_hit` 指的是**整个 LLM 调用被跳过**）。两个仪表盘上两个意思 = 客诉生成器。
#   文案一律写「前缀缓存 / prompt 缓存」，需要编码「子集」时用「其中」。


def _new_module_bucket() -> dict:
    """按模块聚合的桶初值 —— **三处**（`get_stats` / `get_user_usage` / setdefault 兜底）
    必须共用这一个工厂，⛔ 别各自手写字面量：漏一个键就是那条路径永远不显示缓存。"""
    return {
        "cost": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0,
        # 🔴 缓存三个数**只统计「已知行」**：
        #   `cached_tokens`          —— 已知行的命中数之和
        #   `cache_known_calls`      —— 有**可信**缓存数的条数
        #   `cache_unknown_calls`    —— 没有该数据 / 数值不可信的条数（如实返回，别藏）
        #   `cache_known_input_tokens` —— 命中率的**分母**，只算已知行的输入量
        # ⛔ 分母绝不能是全体 `input_tokens`：那会把历史行的输入量当成「没命中」，
        #    系统性拉低命中率（与「成本被高估」同一类的不准）。
        # `cache_hit_rate` = `None` 表示**数据不足**（⛔ 不是 0% —— 0% 是在说「一次都没命中」）。
        "cached_tokens": 0,
        "cache_known_calls": 0,
        "cache_unknown_calls": 0,
        "cache_known_input_tokens": 0,
        "cache_hit_rate": None,
    }


def _cache_is_known(r: CostRecord) -> bool:
    """这一行的缓存数**可信**吗 —— ⚠️ 不是「非空」就算。

    `None` = 不知道（历史行 / 该 provider 不上报）⇒ 不可信（**不当作 0**）。
    此外 `cached > input` 是脏值（`record_extraction_cost` 那个 `total_tokens` 兜底
    会让两者不同源），计进命中率会把比率抬到 100% 以上 ⇒ 一并按不可信处理。
    ⚠️ 这只影响**聚合**，不改行内那个值本身（明细照原样显示，前端只在不越界时渲染百分比）。
    """
    c = r.cached_tokens
    return c is not None and 0 <= c <= (r.input_tokens or 0)


def _cache_accumulate(bucket: dict, r: CostRecord) -> None:
    """把一条记录的缓存数并进桶，并就地刷新命中率。

    每次累加都刷新（而不是只在循环后算一次）：调用方忘了收尾也不会得到一个陈旧的比率。
    """
    if _cache_is_known(r):
        bucket["cached_tokens"] += r.cached_tokens
        bucket["cache_known_calls"] += 1
        bucket["cache_known_input_tokens"] += r.input_tokens or 0
    else:
        bucket["cache_unknown_calls"] += 1
    bucket["cache_hit_rate"] = _cache_rate(bucket)


def _cache_rate(bucket: dict) -> float | None:
    """命中率 = 已知行命中数 / **已知行输入量**；分母为 0 ⇒ `None`（= 数据不足）。

    🔴 **全仓唯一**的比率实现（后端算好给前端）—— 前端自己重算必然有人拿全体
    `input_tokens` 当分母，那就是那个系统性拉低的坑。
    """
    denom = bucket["cache_known_input_tokens"]
    if denom <= 0:
        return None
    return round(bucket["cached_tokens"] / denom, 4)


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
# 🆕 共享前缀：一个前缀同时属于多个模块（任一个开通即可用）。
# 智能调度与研判壳共用图谱/报告/地图；⛔ 不要为了满足「两两无交集」把它们
# 硬塞回 agent —— 那样只开 investigation 的空间会被 403。
SHARED_MODULE_ROUTES: dict[str, tuple[str, ...]] = {
    "/api/v1/entity-graph": ("agent", "investigation"),
    "/api/v1/reports": ("agent", "investigation"),
    "/api/v1/maps": ("agent", "investigation"),
}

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
        # 🆕 指标服务 API（平台能力批 1-4）：取数口径来自语义层、执行走同一条管线
        # ⇒ 归数据问答。⛔ 独立前缀是为了 API Key 按作用域收窄，不是因为它是新模块。
        "/api/v1/metrics",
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
    # 🆕 报告定义（B1d）：独立前缀 `/api/v1/reports`，但**归 agent 模块**。
    #    报告是 agent 的能力（工具 `report_generate` + 智能调度里的「报告」屏），
    #    ⇒ 关掉智能调度时它必须一起消失。⚠️ 复用的是同一个闸门
    #    `require_module("agent")`，所以 `MODULE_GATE_FLOOR["agent"]` 同步抬高。
    # 🆕 离线地图包（图表 `type:"map"`）：只给智能调度/报告的图提供边界，
    #    与报告同一道门 —— 关掉 agent 时图表整片消失，地图也没有存在意义。
    # 🆕 研判图谱（实体关系检索）：独立前缀 `/api/v1/entity-graph`，归 agent ——
    #    它是智能调度里的一个屏（「研判图谱」导航项），关掉智能调度时必须一起消失。
    #    ⚠️ 同前缀下的端点**全部**挂 `require_module("agent")`（routes_entity_graph.py）。
    # 🆕 研判产品壳（`/api/v1/investigation`）：**独立前缀是给将来的模块拆分留缝**，
    #    今天仍归 agent —— 它跑的是 agent 的运行时、读的是 agent 的运行时数据。
    #    单卖那天把这一项拆成新模块即可；端点实现与前端不用动
    #    （见 `api/routes_investigation.py` 抬头）。
    "agent": ("/api/v1/agent",),
    # 2026-11-30：研判壳独立成模块。`/api/v1/investigation` 只归它；
    # 与 agent 共用的图谱/报告/地图见上面的 SHARED_MODULE_ROUTES。
    "investigation": ("/api/v1/investigation",),
}

#: 路径 → 模块集合（含共享归属）。⛔ 别在调用方手写两份。
def modules_for(path: str) -> set[str]:
    out = {name for name, prefixes in MODULE_ROUTES.items()
           if matches_module(path, prefixes)}
    for prefix, names in SHARED_MODULE_ROUTES.items():
        if matches_module(path, (prefix,)):
            out.update(names)
    return out

# D2「已进入系统的工作要走完」的 HTTP 续跑入口 —— 必须放行。
# 提取：三个端点都落在 /api/v1/extraction 前缀内，整片挂闸会把它们一起 403 ⇒ 正面违反 D2。
#   · /resume 是**唯一的续跑入口**（/progress 已改纯只读，不再替调用方 run_task）。
#   · /progress 仍留在豁免集里，理由换成了「观察窗」：用户刚 /resume 放行的任务立刻
#     进入 running，闸门若拦掉这条 GET，用户看不见自己刚放行的任务。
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
    # 🆕 语音输入（2026-10-25）。**平台设施**：门户的数据问答 / RAG 与智能调度
    # 共用同一个 ASR 侧车。调度那条仍挂 `/api/v1/agent/asr`（随 agent 模块关），
    # 这条**不随任何模块** —— 否则只开通数据问答的空间点麦克风会吃到
    # 「模块未开通：智能调度」，而麦克风与那个模块毫无关系。
    # 实现共用 `api/asr_proxy.py`（⛔ 两条各写一份 ⇒ "格式不对就 400" 会变成有时候管用）。
    "/api/v1/asr",
    # 🆕 资源目录对外读面（2026-10-25）。**平台设施**：资产台账 / 血缘是治理元数据，
    # 不隶属任何一个业务模块 —— 绑到 nl2sql 上会让"只买了采集"的空间读不到自己的目录。
    # 它与 `/api/v1/admin/catalog/*` 共用同一份实现，差别只在门（这条只认 API Key）。
    "/api/v1/assets",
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
    # 🆕 2026-11-07 文件分享：链接一旦发出去就**不在模块开关的管辖范围**里 ——
    # 关掉智能调度之后，别人手里的链接还应当能打开（他本来就没有账号）。
    # 创建 / 撤销仍在 `/api/v1/agent/attachments/...`（随 agent 模块关，那是"本空间还能不能分享"）。
    "/api/v1/file-shares",
    "/api/v1/health",            # 🔴 永不挂闸：判 unhealthy 会让容器被反复重启
    "/api/v1/history",
    "/api/v1/insight-feedback",
    "/api/v1/insight-templates",
    "/api/v1/kb",
    "/api/v1/masking",
    # 数据治理配置面（与 /masking 同类）：字段标注与行级权限。⚠️ 这两条在 HEAD 上
    # 就漏了 —— RLS / 字段标注两批落地时没同步这张表，test_module_routes_coverage
    # 一直是红的（10-25 补登，不是本批引入）。
    "/api/v1/column-annotations",
    "/api/v1/rls",
    # 列级权限（批 1-6 批 B，10-25）。与上面两条同一类：数据治理的**配置面**，
    # 关掉数据问答模块后仍要可达（否则模块一关，管理员连「为什么查不到列」都改不了）。
    "/api/v1/column-acl",
    # 🆕 站内通知中心（收件箱）。**平台设施**，与它的同胞 /api/v1/alerts（外发告警）
    # 同层：一个管发出去了、一个管收到了什么。归 agent 模块的话，关掉智能调度会
    # 顺手 403 掉一条与它无关的读路径 —— 用户已经收到的那条通知会突然看不见。
    # ⚠️ 段边界匹配 ⇒ /unread-count、/read、/read-all 三个子端点自动覆盖，无需逐条登记。
    # ⚠️ 代价：模块关掉后老行仍可读 ⇒ 前端在 features.agent 关掉时隐藏铃铛做到事实收敛。
    "/api/v1/notifications",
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
                rec.id = _new_record_id(rec.model_id, rec.task_id)
            rec.created_at = rec.created_at or _now()
            session.add(CostRecordORM(**_record_to_row(rec, self._tenant_id, self.record_type)))
            n += 1
        if n:
            session.commit()
            logger.info(f"[cost] 历史成本记录回填 DB: {n} 条（type={self.record_type} tenant={self._tenant_id}）")

    # ── 写 ──

    def _insert_record(self, r: CostRecord) -> CostRecord:
        """即时 INSERT 提交（零丢失，不攒内存）。

        🔴 主键冲突 ⇒ **换一个新 id 重试**，而不是丢弃。冲突在「同秒同模型同 label」
        下是常态（理由见 `_new_record_id`），而丢账是**静默**的 —— 只有这个重试循环
        能把它从「没记上」变成「记上了」。
        ⚠️ **只捕 `IntegrityError`**：其余异常原样上抛，不拿重试掩盖真错误。
        🔴 `cost_records` **缺列**（`ensure_cost_record_cache_columns` 没生效）时这里会直接抛
        `OperationalError`，本函数**刻意不做**「去掉那个字段再写一次」的降级 —— 实测该降级
        **不可能生效**：`session.add(CostRecordORM(**data))` 是 ORM 对象，映射过的列**无论
        kwargs 里有没有**都会进 SQL ⇒ 弹出字典键只是白做（连 `_ensure_loaded()` 里那句
        `count(*)` 探针都带这一列）。缺列 = 整个成本模块（读 + 写 + 预算巡检）一起停摆，
        正确做法是让补列成功，不是在写侧做半截兜底（详见 docs/archive/cost-cache-token-design.md §7）。
        """
        self._ensure_loaded()
        r.created_at = _now()
        last_err: Exception | None = None
        for _ in range(3):
            if not r.id:
                r.id = _new_record_id(r.model_id, r.task_id)
            session = get_meta_session()
            try:
                data = _record_to_row(r, self._tenant_id, self.record_type)
                session.add(CostRecordORM(**data))
                session.commit()
                return r
            except IntegrityError as e:
                last_err = e
                session.rollback()
                r.id = ""  # 下一轮重新生成
            finally:
                session.close()
        logger.error(
            f"[cost] 记录落库连续 3 次主键冲突，放弃 model={r.model_id} "
            f"task={r.task_id} cost={r.cost}: {last_err}"
        )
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
        per_module: dict[str, dict] = {t: _new_module_bucket() for t in RECORD_TYPES}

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
            bucket = per_module.setdefault(row.record_type, _new_module_bucket())
            bucket["cost"] += r.cost
            bucket["calls"] += 1
            bucket["input_tokens"] += r.input_tokens
            bucket["output_tokens"] += r.output_tokens
            _cache_accumulate(bucket, r)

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
        per_module: dict[str, dict] = {t: _new_module_bucket() for t in RECORD_TYPES}
        per_model: dict[str, dict] = {}
        for r in mine:
            total_cost += r.cost
            # 按模块分桶（用记录自身的 record_type；RECORD_TYPES 之外的存量值 setdefault 兜住，别丢账）
            tbucket = per_module.setdefault(r.record_type, _new_module_bucket())
            tbucket["cost"] += r.cost
            tbucket["calls"] += 1
            tbucket["input_tokens"] += r.input_tokens
            tbucket["output_tokens"] += r.output_tokens
            _cache_accumulate(tbucket, r)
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
                 # 🔴 `None` 与 `0` 必须原样传出去（前者=不知道、后者=确实没命中）：
                 # 这里 `or 0` 一下，前端那两种状态就再也分不开了。
                 "cached_tokens": r.cached_tokens,
                 "cost": r.cost, "currency": r.currency, "status": r.status,
                 "created_at": r.created_at}
                for r in mine[: max(0, int(limit))]
            ],
        }


# ── 通用 LLM 成本追踪 ──

# ── 归属解析：全仓唯一的「这笔账算谁的」 ──

_warned_keys: set[str] = set()
_warned_lock = threading.Lock()


def _warn_once(key: str, message: str) -> bool:
    """同一 key 每进程只告警一次（返回 True 表示这次真打了）。

    只用于「这件事本身要可见、但每次调用都打会淹掉日志」的两处：
      1. 未归属记账（每笔都可能命中）；
      2. 未支持的 `pricing_mode`。
    ⚠️ **不是**用来把调试信息降噪的。
    """
    with _warned_lock:
        if key in _warned_keys:
            return False
        _warned_keys.add(key)
    logger.warning(message)
    return True


def _resolve_owner(explicit_username: str = "", explicit_tenant: str = "") -> tuple[str, str]:
    """定「这笔账算谁的」—— **全仓唯一**的归属解析点（两套计价共用）。

    🔴 **优先级：请求级 contextvar > 显式入参 > 兜底。**

    这个顺序是刻意的，反直觉但必须这样：13 个轻量角色
    （`precheck`/`context`/`dbprofile`/`semantic`/`chat`/`meta`/… ）的
    `_tenant_id`/`_username` 停在**构造期默认值** `"default"`/`""` —— 那不是
    「有人指定了 default 空间」，而是**没人指定**。若优先显式入参，这批账会继续
    被钉死在 default 空间且无归属（生产日志实证 `[成本] dbprofile user=`）。

    反过来，请求级身份是中间件从**真实请求**注入的，严格更具体；而后台任务
    （抽取/爬虫调度、成本巡检）根本不经过中间件 ⇒ contextvar 为 `None`
    ⇒ 自然回落到各自入口 `set_context` 传进来的显式值。

    ⚠️ **空间只有这一个真值**（`utils/audit_log.py::current_tenant`），
    不要在成本侧另起一个租户 contextvar。
    """
    tenant = current_tenant() or explicit_tenant or "default"
    username = current_cost_user() or explicit_username or ""
    if not username:
        _warn_once(
            f"unowned:{tenant}",
            f"[成本] 记账没有调用者归属（tenant={tenant}）—— 这笔钱算不到任何用户名下。"
            f"检查该入口是否经过 TenantMiddleware，或是否漏了 set_context/set_cost_user",
        )
    return username, tenant


# ── 前缀缓存命中数：**唯一**取值实现（全函数，⛔ 别在别处再写第二份）──────────
# 三家 provider 各发各的形状，这里一次收口：
#   DeepSeek  → 顶层扁平键 `prompt_cache_hit_tokens`
#   OpenAI 系 → `prompt_tokens_details.cached_tokens`
#               （openai SDK 里它是 `Optional[...] = None`，而 **DeepSeek 根本不发**）
#   LangChain → `usage_metadata.input_token_details.cache_read`
# ⛔ 不放进 `llm/langchain_agent.py`：`cost/store.py` 刻意**不 import langchain**，
#    反向依赖会造出「成本层 → LLM 层」的真 import 边；而且 `_usage_pair` 已经是
#    dict/pydantic 宽容取值的那唯一原语，分两处必然漂移。
_CACHE_FLAT_KEYS = ("prompt_cache_hit_tokens",)
# ⚠️ 列名 `cached_tokens` 这个字面量在**本模块之外还有三处**，必须逐字一致：
#    `models/cost.py` 的 ORM 列 · `models/utilities.py::_COST_RECORD_CACHE_DDL` ·
#    同名那条 alembic 迁移。改一处就必须三处同改（两条腿产出的 schema 必须同构）。
_CACHE_NESTED_KEYS = (
    ("prompt_tokens_details", "cached_tokens"),
    ("input_token_details", "cache_read"),
)


def _get_any(u, key):
    """dict / pydantic 双形状取键 —— 取不到一律 `None`。**绝不抛**。"""
    if u is None:
        return None
    try:
        if isinstance(u, dict):
            return u.get(key)
        return getattr(u, key, None)
    except Exception:  # noqa: BLE001 —— 取值器必须全函数，任何形状怪病都不许冒泡
        return None


def _as_count(v) -> int | None:
    """非负整数，否则 `None`。⛔ **不回落 0** —— 0 的意思是「确实没命中」。"""
    if v is None or isinstance(v, bool):
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def _cached_of(usage) -> int | None:
    """从 usage 里取「prompt 前缀缓存**命中**的输入 token 数」。取不到 = `None`。

    🔴 **必须是全函数**（任何缺失 / 形状不符 / 非数字一律 `None`，绝不抛）：它在异步
    生成器的 `finally` 里被调（`_AsyncCompletionsShim` / `CostTrackingLLM.astream`），
    **不在 `_record` 的保护性 try 之内**（那里只护 `ensure_future`，实参早已求值）
    ⇒ 抛出去会一路冒到调用方：shim 路径被 `langchain_agent` 捕成「降级」并**截断用户
    已收到的答案**，agent 路径被 `loop.py` 报成「**模型调用失败**」——
    而这一切只为了一列展示字段。

    🔴 **必须与 `input_tokens` 同源取**（调用方在「读 input 的同一个对象」上读它），
    否则可能产出 `cached > input`，界面开始说谎。
    ⚠️ 这个子集关系**只在规范化对象上**成立：Anthropic 原始 `usage.input_tokens`
    **不含**缓存 token，是 langchain 把它加回去的 ⇒ 将来若有人把取值器指向原始
    Anthropic 对象，子集关系会**静默反转**。

    语义（三态，读侧与前端都要区分）：`None` = 不知道（历史行 / 该 provider 不上报）；
    `0` = 确实没命中；`> 0` = 命中这么多。
    """
    for key in _CACHE_FLAT_KEYS:
        n = _as_count(_get_any(usage, key))
        if n is not None:
            return n
    for outer, inner in _CACHE_NESTED_KEYS:
        n = _as_count(_get_any(_get_any(usage, outer), inner))
        if n is not None:
            return n
    return None


def _usage_pair(usage) -> tuple[int, int, int | None]:
    """从各种 usage 形状里取 `(输入, 输出, 缓存命中)` token 数。

    兼容三种来源：openai SDK 的 `CompletionUsage` 对象（`prompt_tokens`/
    `completion_tokens`）、langchain 的 `usage_metadata` dict
    （`input_tokens`/`output_tokens`）、以及手工构造的 dict。

    🔴 第三个元素**同源取自同一个 `usage`**（见 `_cached_of`），不是另找一处取值。
    """
    if not usage:
        return 0, 0, None
    if isinstance(usage, dict):
        return (
            int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0),
            int(usage.get("output_tokens") or usage.get("completion_tokens") or 0),
            _cached_of(usage),
        )
    return (
        int(getattr(usage, "prompt_tokens", 0) or 0),
        int(getattr(usage, "completion_tokens", 0) or 0),
        _cached_of(usage),
    )


class _Recordable:
    """流式出口交给记账函数的**最小响应对象**。

    两个计价函数都从 `response_metadata` 取 `token_usage` + `model_name`，
    而 `_do_record` 另有顶层 `usage_metadata` 兜底 —— 这里**两者都给**，
    因此无论落到哪条计价分支都取得到值。

    ⚠️ `model_name` **必须给**：`_do_record` 靠它筛出发起调用的那个模型
    （`identifier != resp_model` 则跳过）；留空会让它**向所有启用模型各记一笔**
    （重复记账）。流式 chunk 本身不带模型名，值取自内层 llm 的 `model_name`/`model`。

    🔴 `cached` **必须从三个出口一路传进来**（成本口径 ①）：本类只接两个 int，
    缓存信息**在到达派发点之前就被丢掉了** —— 而三个出口里**有两个是流式**，
    其中 `astream` 那条正是 **agent 路径**（花钱最多的一条）。
    漏传的表现是「非流式有值、流式恒 `NULL`」：**在审查里看着对、在非流式用例里也绿**，
    而真正重要的那条路永远是空的。
    """

    def __init__(self, in_tokens: int, out_tokens: int, model_name: str = "",
                 t0: float | None = None, cached: int | None = None):
        total = in_tokens + out_tokens
        usage = {
            "prompt_tokens": in_tokens,
            "completion_tokens": out_tokens,
            "total_tokens": total,
        }
        # ⚠️ 两个 dict 都标 `object`：下面按**知道才加**的语义塞进嵌套结构
        # （`input_token_details` 是 dict 不是 int）—— 不标的话 mypy 按字面量
        # 把 `um` 收成 `dict[str, int]`，那一行赋值就成了类型错（CI 是增量闸：
        # 新增一条就红）。
        um: dict[str, object] = {
            "input_tokens": in_tokens,
            "output_tokens": out_tokens,
            "total_tokens": total,
        }
        # 只在**知道**时才加这两个键（照 provider 各自的真实形状命名，`_cached_of` 认得）：
        # `prompt_cache_hit_tokens` 是 DeepSeek 的扁平键、`input_token_details.cache_read`
        # 是 langchain 的规范化形状。`cached=None` 时**一个键都不加** ⇒ 存量路径一字不变。
        if cached is not None:
            usage["prompt_cache_hit_tokens"] = cached
            um["input_token_details"] = {"cache_read": cached}
        self.response_metadata = {"model_name": model_name, "token_usage": usage}
        self.usage_metadata = um
        # `_do_record` / `record_extraction_cost` 用它算 duration（duration 计价模式需要）
        if t0 is not None:
            self._cost_t0 = t0


class _AsyncCompletionsShim:
    """`CostTrackingLLM.async_client` 的替身 —— 流式记账垫片（v0.114 新增）。

    **为什么需要它**：`llm/langchain_agent.py::astream_completion` 在 OpenAI 兼容通道
    里 `await llm.async_client.create(**payload)` 拿流式响应，**整条路绕开 `ainvoke`**
    ⇒ 以前 usage 明明拿到了却没人记账（生产日志实证 13 次
    `[cost] LLM stream ... input=1086tok output=6526tok`）。而这条通道覆盖的正是
    **花钱最多**的 SQL 生成 / SQL 修复 / 洞察 / RAG 生成。

    🔴 **必须完全透明**：`_run_openai` 对返回的流**只做 `async for`**，不调任何方法
    （`langchain_agent.py:220-222`）⇒ 逐块透传、**不改块**即可，不必转发 `close`/
    `aclose`。`tests/test_langchain_agent.py` 的 payload 与降级重试用例是这条的守门人。

    🔴 `create` 失败**原样上抛** —— `astream_completion` 的降级参数重试依赖它。
    """

    def __init__(self, inner, owner: "CostTrackingLLM"):
        self._inner = inner
        self._owner = owner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    async def create(self, *args, **kwargs):
        t0 = _time.time()
        resp = await self._inner.create(*args, **kwargs)
        if not hasattr(resp, "__aiter__"):
            # `stream=False` 之类的非流式用法：按 response.usage 记一笔后原样返回
            in_t, out_t, cached_t = _usage_pair(getattr(resp, "usage", None))
            self._owner._record(
                _Recordable(in_t, out_t, self._owner._model_name(), t0, cached_t))
            return resp

        async def _gen():
            in_t = out_t = 0
            cached_t: int | None = None
            try:
                async for chunk in resp:
                    u = getattr(chunk, "usage", None)
                    if u:
                        # ⚠️ 用量只在**尾部块**上（payload 里 stream_options.include_usage=True）
                        in_t, out_t, cached_t = _usage_pair(u)
                    yield chunk
            finally:
                # 🔴 只 ensure_future、不 await（见 CostTrackingLLM._record）
                self._owner._record(
                    _Recordable(in_t, out_t, self._owner._model_name(), t0, cached_t))
        return _gen()


class CostTrackingLLM:
    """LLM 代理 —— 自动记录每次调用的 Token 消耗成本。

    用法:
        from ..cost.store import wrap_llm
        llm = wrap_llm(original_llm, label="nl2sql")

    🔴 **三个记账出口，结构互斥**（v0.114 起）：

    | 出口 | 覆盖 | 说明 |
    |---|---|---|
    | `ainvoke` | 全部非流式调用 | 原样传 response，保留 provider 给的 `model_name` |
    | `astream` | langchain 原生流式（`astream_completion._run_generic` → 经 `FailoverLLM` 穿透到**每个候选**，而候选本身就是本类） | 取末块的 `usage_metadata` |
    | `async_client` | OpenAI 兼容流式的**裸打**（`astream_completion._run_openai`） | 经 `_AsyncCompletionsShim` 垫片 |

    🔴 **为什么不需要幂等/去重**：`astream_completion` 走 `_run_openai` **当且仅当**
    `getattr(llm, "async_client", None)` 非空，而 `FailoverLLM` **刻意不暴露
    `async_client`**（也不实现 `__getattr__`）⇒ 一次调用只可能命中一个出口。
    补幂等键反而有害：本仓真实存在**同秒同模型同 label 且数值相同**的两笔
    （3 路候选并行、空输出关思考重试），任何指纹去重都会把真钱合并成一笔 ⇒ 漏记。

    ⚠️ **其余未显式定义的名字仍经 `__getattr__` 转发给内层裸 llm** ⇒
    **新增出口时要同步 `__getattr__` 的说明**，否则新出口会静默裸奔。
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
        """未显式定义的名字一律转发给内层裸 llm。

        🔴 这是**默认裸奔**：只有本类显式定义的名字才记账（见类 docstring 的三个出口）。
        ⚠️ 加了新出口就更新这张表，否则新出口的行为是「转发 ⇒ 不记账」，而且**静默**。
        （历史教训：`bind_tools` 一度就是这样绕开代理的，解法是调用方**先绑再包**；
        流式的 `astream`/`async_client` 则是 v0.114 补上的。）
        """
        return getattr(self._llm, name)

    def _model_name(self) -> str:
        """内层 llm 的模型名 —— 流式记账要用它筛出「到底是哪个模型花的钱」。

        ⚠️ 留空会让 `_do_record` **向所有启用模型各记一笔**（见 `_Recordable` 的说明）。
        """
        return (
            getattr(self._llm, "model_name", None)
            or getattr(self._llm, "model", None)
            or ""
        )

    def _record(self, response) -> None:
        """三个出口共用的落账入口（fire-and-forget）。

        🔴 **绝不阻塞、绝不抛**：记账是旁路，任何失败都只记一条 warning。
        在异步生成器的 `finally` 里尤其不能 `await` —— 客户端提前断开时会让
        记账的异常反过来污染已经产出的内容。
        """
        try:
            asyncio.ensure_future(record_llm_usage(
                response, label=self._label, record_type=self._record_type,
                username=self._username, tenant_id=self._tenant_id))
        except Exception as e:
            logger.warning(f"[成本] {self._label}: 记账调度失败（不影响本次生成）: {e}")

    async def astream(self, *args, **kwargs):
        """流式出口（langchain 原生 `astream`）—— 取末块 usage 后落账。

        覆盖 `astream_completion._run_generic`：它调 `llm.astream(messages)`，而
        经 `FailoverLLM` 时最终落到**每个候选自己的 `astream`**（候选 = 本类实例）
        ⇒ 记账点自然落在「真正花的那个模型」上，无需调用方知道是哪个候选。

        也是任何未来 `llm.astream` 直连的兜底。

        ⚠️ `usage_metadata` 通常**只挂在最后一块** `AIMessageChunk` 上，所以这里保留
        「最后一个非空 usage」而不是逐块累加 —— 两者等价（`agent/loop.py` 用累加
        `acc + chunk` 拿到的是同一个值），但不构造完整消息对象，开销更小。
        """
        t0 = _time.time()
        in_t = out_t = 0
        cached_t: int | None = None
        try:
            async for chunk in self._llm.astream(*args, **kwargs):
                um = getattr(chunk, "usage_metadata", None)
                if um:
                    in_t, out_t, cached_t = _usage_pair(um)
                yield chunk
        finally:
            self._record(_Recordable(in_t, out_t, self._model_name(), t0, cached_t))

    @property
    def async_client(self):
        """记账垫片（见 `_AsyncCompletionsShim`）。

        ⚠️ 必须是**显式属性**：`__getattr__` 只在内层**没有**该属性时才被调用，
        而这里要的恰恰是**拦截**内层的 `async_client`。内层没有时抛 `AttributeError`
        —— 于是 `astream_completion` 的 `getattr(llm, "async_client", None)` 得到
        `None`，正确地走通用 `astream` 通道（两条通道结构互斥，见类 docstring）。
        """
        inner = getattr(self._llm, "async_client", None)
        if inner is None:
            raise AttributeError("async_client")
        return _AsyncCompletionsShim(inner, self)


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
        # 落账走**三个出口共用的唯一派发点**（`record_llm_usage` 按 record_type 分派到
        # 两套计价口径，归属由 `_resolve_owner` 统一解析）。
        # 🔴 以前这里是内联的两个分支。抽出来的理由不是洁癖：流式那两个出口必须走
        # **同一套**归属解析，否则「同一笔调用的归属规则」会有两份实现 —— 而两份
        # 归属规则迟早会分叉，表现为「同一个人的账出现在两个空间里」。
        self._record(response)
        return response


# 模型表缓存：{tenant_id: (取到的时间, {model_id: model})}
#
# 🔴 TTL 的理由（v0.114 新增）：原先只在 `CostModel` CRUD 的 `finally` 里失效（同进程）
# ⇒ **多 worker 下永不失效**，单进程改价也要等重启。而本批之后记账金额会成为
# **预算告警与自动停用模型**（`background.run_cost_patrol` 的 `limit_action="block"`）
# 的依据 ⇒ 按老价记账＝**按错误金额停模型**。60s 是「改价一分钟内生效」与
# 「不每次调用都查库」之间的折中。
_MODELS_CACHE_TTL = 60.0
_models_cache: dict[str, tuple[float, dict]] = {}
_models_cache_lock = threading.Lock()


def _get_models_cached(tenant_id: str = "default"):
    now = _time.monotonic()
    hit = _models_cache.get(tenant_id)
    if hit is not None and now - hit[0] < _MODELS_CACHE_TTL:
        return hit[1]
    with _models_cache_lock:
        hit = _models_cache.get(tenant_id)
        if hit is None or _time.monotonic() - hit[0] >= _MODELS_CACHE_TTL:
            store = get_cost_store(tenant_id)
            hit = (_time.monotonic(), {m.identifier: m for m in store.list_models()})
            _models_cache[tenant_id] = hit
        return hit[1]


def invalidate_models_cache(tenant_id: str | None = None):
    """清除模型缓存。tenant_id=None 清除全部租户缓存。"""
    global _models_cache
    with _models_cache_lock:
        if tenant_id is None:
            _models_cache = {}
        else:
            _models_cache.pop(tenant_id, None)


# ═══════════════════════════════════════════════════════════
#  计价核心 —— 「一次调用值多少钱」的唯一实现
# ═══════════════════════════════════════════════════════════

def _priced_hits(tenant_id: str, resp_model: str, input_tokens: int, output_tokens: int,
                 duration_ms: float) -> list[tuple]:
    """把一次调用按该租户**启用中的模型定价表**折算成若干条
    `(模型标识, 模型对象, 金额, 币种)`；算不出的调用**不产出条目**。

    🔴 产出是「若干条」不是一条：`resp_model` 为空（响应里没带回模型名）时，
    既有语义是向**所有**启用模型各记一笔 —— ⛔ 别顺手改成"只记第一条"，
    那是静默少记账（每条记录都真的落库了）。

    🔴 单一真值：`_do_record` 与 `price_of_call` 都走这里。⛔ 别在别处再写一份
    `pricing_mode` 分支 —— 漂移的形态是「成本页一个数、trace 里另一个数」，
    **两边都不报错**，只在有人对着两个屏幕看的时候才暴露。

    ⚠️ `record_extraction_cost` **刻意不走这里**：它的 `else` 分支把未知计价模式
    当**按 token** 算，而这里 = 拒收 + `_warn_once`（`_do_record` 的口径）。
    这条差异是既有的，本函数只把 `_do_record` 那份抽出来，**不顺手统一提取侧**
    —— 统一它等于改动提取的计费行为。
    """
    out: list[tuple] = []
    for identifier, model in _get_models_cached(tenant_id).items():
        if not model.enabled:
            continue
        if resp_model and identifier != resp_model:
            continue  # 只记录实际使用的模型，不向其他模型多记账
        if model.pricing_mode == "token":
            cost_val = (input_tokens / 1_000_000) * model.input_price + (output_tokens / 1_000_000) * model.output_price
        elif model.pricing_mode == "token_media":
            # ⚠️ 这里**不等价于 token** —— 图片计价（`image_count`/`image_price`）
            # 目前全仓从不参与计算。补之前必须先定口径：OpenAI 系的图片 token
            # **已含在 `prompt_tokens`** 里，再乘图片单价会**双算**。
            cost_val = (input_tokens / 1_000_000) * model.input_price + (output_tokens / 1_000_000) * model.output_price
        elif model.pricing_mode == "request":
            cost_val = model.request_price
        elif model.pricing_mode == "duration":
            cost_val = (duration_ms / 1000) * model.duration_price
        else:
            # 未实现的计价模式（`periodic` 包月等）—— 以前是**静默** `continue`，
            # 表现为「这个模型的调用一分钱都不产生记录」而无人察觉。改成每进程每模式
            # 一条 WARN（不改计价行为，只是让缺口可见）。
            _warn_once(
                f"pricing:{model.pricing_mode}",
                f"[成本] 计价模式 {model.pricing_mode!r} 未实现 ⇒ 模型 {identifier} 的"
                f"调用**不会产生任何记录**（periodic 包月模式尚未定义如何摊到每次调用）",
            )
            continue
        if cost_val <= 0:
            continue
        out.append((identifier, model, cost_val, model.currency))
    return out


def price_of_call(tenant_id: str, resp_model: str, input_tokens: int, output_tokens: int,
                  duration_ms: float) -> tuple[float, str] | None:
    """一次调用值多少钱 —— **展示用**（trace 每轮一行）。取不到 ⇒ `None`。

    🔴 `None` 与 `0.0` 是**两件事**：未启用模型 / 计价模式未实现 / 定价为 0 /
    匹配到多个模型（= 根本不知道用的是哪个）都返回 `None`，调用方渲染成「—」。
    把"不知道"画成「¥0.00」会让复盘时的第一个问题（"是免费还是压根没记账？"）
    变得无法回答 —— 与 TracePanel「未知 ≠ 零」是同一条口径。

    ⚠️ 只认**恰好一条**：`_priced_hits` 在 `resp_model` 为空时会产出多条，
    那是记账要的行为、不是展示能用的答案。
    """
    hits = _priced_hits(tenant_id, resp_model, input_tokens, output_tokens, duration_ms)
    if len(hits) != 1:
        return None
    return hits[0][2], hits[0][3]


def usage_of_message(msg) -> tuple[int, int, int | None]:
    """从一条 **LangChain 消息**（或 `_Recordable`）取 `(输入, 输出, 缓存命中)`。

    🔴 源的选择与 `_do_record` **逐字一致**：先看 `response_metadata["token_usage"]`
    （OpenAI 兼容的原始响应），只有两键都为 0 才回落到顶层 `usage_metadata`
    （`AIMessageChunk` 的流式形状）。⚠️ **回落时必须连缓存值一起换源** ——
    `cached <= input` 这条子集关系只在**同一个** usage 对象上成立（见 `_cached_of`）。

    给循环侧用：它要能回答「第 3 轮 8000 token」，而这条路径以前只喂记账。
    """
    meta = getattr(msg, "response_metadata", {}) or {}
    in_t, out_t, cached_t = _usage_pair(meta.get("token_usage", {}) or {})
    if in_t + out_t <= 0:
        in_t, out_t, cached_t = _usage_pair(getattr(msg, "usage_metadata", None) or {})
    return in_t, out_t, cached_t


def model_name_of_message(msg) -> str:
    """从响应里取模型标识（小写）。取不到 ⇒ `""`（= 计价时向所有启用模型记账）。"""
    meta = getattr(msg, "response_metadata", {}) or {}
    return (meta.get("model_name", "") or "").strip().lower()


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
        # 缓存命中数**与 input_t 同源取**（见 `_cached_of`）—— 非同源可能产出 cached > input
        cached_t = _cached_of(usage)
        # v0.114 对称补上 `usage_metadata` 兜底（与 `_do_record` 里那处对齐）：
        # 提取侧接上流式出口后，`AIMessageChunk` 的用量只在**顶层** `usage_metadata`，
        # 没有兜底就永远取不到 ⇒ **静默不记账**。仅在两键都为 0 时回落，
        # 所以既有路径的结果一字不变。
        if input_t + output_t <= 0:
            _um = getattr(response, "usage_metadata", None) or {}
            input_t = int(_um.get("input_tokens", 0) or 0)
            output_t = int(_um.get("output_tokens", 0) or 0)
            # 🔴 换了源就必须**跟着换**缓存值（同上：同源是 `cached <= input` 的全部依据）
            cached_t = _cached_of(_um)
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
                # ⛔ 展示字段，**不参与** 上面那行 `cost_val`
                cached_tokens=cached_t,
                duration_ms=round(duration_ms, 1),
                cost=round(cost_val, 6), currency=model.currency, status="success"))
            import logging
            logging.getLogger(__name__).info(
                f"[成本] {label} user={username} model={identifier} input={input_t} output={output_t}"
                f" duration={duration_ms:.0f}ms cost={round(cost_val,6)} {model.currency}")
    except Exception as e:
        # ⚠️ 这里以前是裸 `except: pass` —— 完全静默。流式出口接上之后，
        # 「提取侧的账为什么没记上」必须有迹可循，否则又是一个静默缺口。
        logger.warning(f"[成本] {label}: 提取侧记录异常 {e}")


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

        # 🔴 取用量与模型名的两处口径已收进 `usage_of_message` / `model_name_of_message`
        # —— 循环侧（`agent/loop.py` 批 3）要读同一对值，⛔ 别在这里再展开一份。
        input_t, output_t, cached_t = usage_of_message(response)
        if input_t + output_t <= 0:
            logger.debug(f"[成本] {label}: token 为 0，跳过")
            return

        rec_store = _get_record_store(record_type, tenant_id)
        # 优先匹配 response 中的 model_name，避免向所有模型重复记账
        resp_model = model_name_of_message(response)
        recorded = 0
        # 🔴 计价分支在 `_priced_hits` 里（唯一实现），本循环只负责落库与日志。
        for identifier, model, cost_val, currency in _priced_hits(
                tenant_id, resp_model, input_t, output_t, duration_ms):
            record = CostRecord(
                model_id=identifier, model_name=model.name,
                task_id=label, task_name=label, username=username,
                input_tokens=input_t, output_tokens=output_t,
                # ⛔ 展示字段，**不参与** `_priced_hits` 里的 `cost_val` 分支
                cached_tokens=cached_t,
                duration_ms=round(duration_ms, 1),
                cost=round(cost_val, 6),
                currency=currency, status="success",
            )
            rec_store.add(record)
            recorded += 1
            logger.info(
                f"[成本] {label} user={username} model={identifier} input={input_t} output={output_t}"
                f" duration={duration_ms:.0f}ms cost={round(cost_val,6)} {currency}")
        if recorded == 0:
            logger.debug(f"[成本] {label}: input={input_t} output={output_t} 但无可匹配定价模型")
    except Exception as e:
        logger.warning(f"[成本] {label}: 记录异常 {e}")


async def record_llm_usage(response, *, label: str, record_type: str,
                           username: str = "", tenant_id: str = "") -> None:
    """**全仓唯一的记账派发点** —— `CostTrackingLLM` 的三个出口（`ainvoke` /
    `astream` / `async_client` 垫片）都经它落账。

    两件事在这里收口，都只做一次：

    1. **归属解析**（`_resolve_owner`）：contextvar（请求级）> 显式入参 > 兜底。
       流式与非流式**共用同一套规则** —— 否则「同一笔调用的归属」会有两份实现，
       迟早分叉成「同一个人的账出现在两个空间里」。
    2. **按 `record_type` 分派计价口径**：`extraction` → `record_extraction_cost`，
       其余 → `_do_record`。两侧口径**刻意不合并**（见那两个函数的注释）。

    🔴 **为什么不给 `CostStore` 补一个 `add` 别名了事**：`_do_record` 用 `store.add()`，
    而提取侧的 `CostStore` 只有 `add_record()`（`_GenericRecordStore` 两个名字都有）。
    补别名会让**提取调用静默改走通用计价口径** ⇒ 存量账面被悄悄改动。
    分派则保持「每个 record_type 只有一套计价真值」。
    （历史症状：`record_llm_usage(record_type="extraction")` 曾抛 `AttributeError`，
    被外层 except 吞成一条 warning ⇒ **静默不记账**。）

    🔴 **`label` 与 `record_type` 是必填、刻意不给默认值。** 默认值会把
    「忘了传」变成「静默记到别的模块名下」，而错账比丢账更难查 —— 丢账至少金额
    对不上会有人问，错账是**看着一切正常**。宁可当场 TypeError。

    ⚠️ **仍有一个已知缺口（本批有意不做）**：`CostTrackingLLM.__getattr__` 把
    `bind_tools` **转发给内层裸 llm** ⇒ 一旦写成 `wrap_llm(...).bind_tools(tools)`，
    绑工具的调用**全程不记账**。现有调用方靠**先绑再包**
    （`wrap_llm(raw.bind_tools(tools), ...)`）规避，见 `agent/loop.py`。
    受影响的是 `sql_gen_mode="agent"`（默认 `direct`，未启用）。

    Args:
        response: 带 `usage_metadata` / `response_metadata` 的 LLM 响应对象
        label: 调用点（排障用），如 `"nl2sql"` / `"agent"` / `"agent_tool"`
        record_type: 归哪个模块的预算（见 `RECORD_TYPES`）——**按真实归属**，
            不由调用方所在模块决定：agent 工具内部的 SQL 花销记 `nl2sql`
        username / tenant_id: 归属的**兜底值**；留空 ⇒ 用请求级 contextvar，
            再留空 ⇒ `""` / `"default"`（并打一条 warning）
    """
    user, tenant = _resolve_owner(username, tenant_id)
    if record_type == RECORD_TYPE_EXTRACTION:
        await record_extraction_cost(response, label, user,
                                     tenant_id=tenant, record_type=record_type)
    else:
        await _do_record(response, label, user,
                         tenant_id=tenant, record_type=record_type)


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
