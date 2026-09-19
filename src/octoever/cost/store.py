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
    """成本记录 dataclass → ORM 行数据（带 tenant_id + record_type）。"""
    data = {"tenant_id": tenant_id, "record_type": record_type}
    for f in CostRecord.__dataclass_fields__:
        val = getattr(r, f)
        if f in _RECORD_DT_FIELDS:
            val = _str_to_dt(val)
        data[f] = val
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


# ═══════════════════════════════════════════════════════════
# 存储层
# ═══════════════════════════════════════════════════════════

class CostStore:
    """成本数据持久化存储（meta 库 cost_models / cost_records 表，record_type='extraction'）。

    历史 JSON（data/{tenant}/cost_models.json + cost_records.json）在首次加载时
    一次性回填进 DB（逐行跳过脏数据），此后 DB 为唯一事实源；add_record 即时
    INSERT 提交（零丢失，flush_records 仅为 API 兼容占位）。
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        base = Path(settings.project_root) / "data" / tenant_id
        self._models_path = base / "cost_models.json"
        self._records_path = base / "cost_records.json"
        self._lock = threading.Lock()
        self._loaded = False

    # ── 载入 / 一次性 JSON → DB 回填 ──

    def _ensure_loaded(self) -> None:
        """确保历史 JSON 已回填进 DB（一次性；此后所有读写直接走 DB）。"""
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            self._backfill_json()
            self._loaded = True

    def _backfill_json(self) -> None:
        """把历史 JSON 一次性回填进 DB（逐行跳过脏数据）。

        两个文件各自独立判断：DB 中该租户已有对应数据则跳过（已迁移）。
        """
        session = get_meta_session()
        try:
            has_models = (
                session.query(CostModelORM)
                .filter(CostModelORM.tenant_id == self._tenant_id)
                .count() > 0
            )
            has_records = (
                session.query(CostRecordORM)
                .filter(
                    CostRecordORM.tenant_id == self._tenant_id,
                    CostRecordORM.record_type == "extraction",
                )
                .count() > 0
            )
            if not has_models and self._models_path.exists():
                self._backfill_models(session)
            if not has_records and self._records_path.exists():
                self._backfill_records(session)
        finally:
            session.close()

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

    def _backfill_records(self, session) -> None:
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
            session.add(CostRecordORM(**_record_to_row(rec, self._tenant_id, "extraction")))
            n += 1
        if n:
            session.commit()
            logger.info(f"[cost] 历史成本记录回填 DB: {n} 条（tenant={self._tenant_id}）")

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
        self._ensure_loaded()
        if not r.id:
            r.id = _hash_id(r.model_id + r.task_id + _now())
        r.created_at = _now()
        session = get_meta_session()
        try:
            session.add(CostRecordORM(**_record_to_row(r, self._tenant_id, "extraction")))
            session.commit()
        finally:
            session.close()
        return r

    def flush_records(self):
        """兼容占位：add_record 已即时写库，无需批量刷盘。"""

    def get_all_records(self, limit: int = 200000) -> list[CostRecord]:
        """返回该租户全部提取成本记录（巡检按周期聚合用，不限日期窗）。"""
        self._ensure_loaded()
        session = get_meta_session()
        try:
            rows = (
                session.query(CostRecordORM)
                .filter(
                    CostRecordORM.tenant_id == self._tenant_id,
                    CostRecordORM.record_type == "extraction",
                )
                .order_by(CostRecordORM.created_at.desc())
                .limit(limit)
                .all()
            )
            return [_record_from_row(r) for r in rows]
        finally:
            session.close()

    def get_records(self, model_id: str = "", days: int = 30, offset: int = 0, limit: int = 50) -> list[CostRecord]:
        self._ensure_loaded()
        cutoff = datetime.now() - timedelta(days=days)
        session = get_meta_session()
        try:
            q = session.query(CostRecordORM).filter(
                CostRecordORM.tenant_id == self._tenant_id,
                CostRecordORM.record_type == "extraction",
                CostRecordORM.created_at >= cutoff,
            )
            if model_id:
                q = q.filter(CostRecordORM.model_id == model_id)
            rows = (
                q.order_by(CostRecordORM.created_at.desc())
                .offset(offset).limit(limit).all()
            )
            return [_record_from_row(r) for r in rows]
        finally:
            session.close()

    def get_stats(self, days: int = 30) -> dict:
        """获取整体成本统计。"""
        self._ensure_loaded()
        cutoff = datetime.now() - timedelta(days=days)
        session = get_meta_session()
        try:
            rows = (
                session.query(CostRecordORM)
                .filter(
                    CostRecordORM.tenant_id == self._tenant_id,
                    CostRecordORM.record_type == "extraction",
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

        return {
            "total_cost": round(total_cost, 2),
            "total_calls": total_calls,
            "today_calls": today_calls,
            "alert_count": alert_count,
            "per_model": per_model,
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
                 use_main_store: bool = False, tenant_id: str = "default"):
        object.__setattr__(self, "_llm", llm)
        object.__setattr__(self, "_label", label)
        object.__setattr__(self, "_username", username)
        object.__setattr__(self, "_use_main_store", use_main_store)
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
        if self._use_main_store:
            asyncio.ensure_future(
                record_extraction_cost(response, self._label, self._username, tenant_id=self._tenant_id))
        else:
            asyncio.ensure_future(_do_record(response, self._label, self._username, tenant_id=self._tenant_id))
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


async def record_extraction_cost(response, label: str = "extraction", username: str = "", tenant_id: str = "default"):
    """记录提取引擎 LLM 调用成本（写入主 cost_records.json，非 NL2SQL 文件）。"""
    try:
        store = get_cost_store(tenant_id)
        models = {m.identifier: m for m in store.list_models()}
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


async def _do_record(response, label: str, username: str = "", tenant_id: str = "default"):
    """内部：写入 NL2SQL/洞察成本记录（独立文件，不和提取混在一起，按租户落盘）。"""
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

        if input_t + output_t <= 0:
            logger.debug(f"[成本] {label}: token 为 0 (keys={list(usage.keys())})，跳过")
            return

        nl2sql_store = _get_nl2sql_store(tenant_id)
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
            nl2sql_store.add(record)
            recorded += 1
            logger.info(
                f"[成本] {label} user={username} model={identifier} input={input_t} output={output_t}"
                f" duration={duration_ms:.0f}ms cost={round(cost_val,6)} {model.currency}")
        if recorded == 0:
            logger.debug(f"[成本] {label}: input={input_t} output={output_t} 但无可匹配定价模型")
    except Exception as e:
        logger.warning(f"[成本] {label}: 记录异常 {e}")


def wrap_llm(llm, label: str = "", username: str = "", use_main_store: bool = False,
             tenant_id: str = "default"):
    """给 LLM 实例包一层成本追踪代理。"""
    return CostTrackingLLM(llm, label, username, use_main_store, tenant_id) if llm else llm


# ── NL2SQL 独立成本记录 ──

class _Nl2sqlCostStore:
    """NL2SQL 查询 + 洞察/追问成本记录（meta 库 cost_records，record_type='nl2sql'）。

    与提取成本（CostStore）同表不同 record_type，天然隔离；add 即时 INSERT。
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        base = Path(settings.project_root) / "data" / tenant_id
        self._path = base / "cost_records_nl2sql.json"
        self._lock = threading.Lock()
        self._loaded = False

    def _load(self):
        """首次加载：历史 JSON 一次性回填 DB（逐行跳过脏数据，同 CostStore）。"""
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            session = get_meta_session()
            try:
                has_records = (
                    session.query(CostRecordORM)
                    .filter(
                        CostRecordORM.tenant_id == self._tenant_id,
                        CostRecordORM.record_type == "nl2sql",
                    )
                    .count() > 0
                )
                if not has_records and self._path.exists():
                    try:
                        data = json.loads(self._path.read_text())
                    except Exception as e:  # noqa: BLE001  文件损坏属外部数据，告警后跳过
                        logger.warning(f"[cost] {self._path.name} JSON 解析失败，跳过回填: {e}")
                        data = None
                    if isinstance(data, list):
                        n = 0
                        for e in data:
                            try:
                                rec = CostRecord(**e)
                            except Exception as e:  # noqa: BLE001  单条坏数据仅跳行
                                logger.warning(f"[cost] 回填 {self._path.name} 脏行跳过: {e}")
                                continue
                            if not rec.id:
                                rec.id = _hash_id(rec.model_id + rec.task_id + _now())
                            rec.created_at = rec.created_at or _now()
                            session.add(CostRecordORM(**_record_to_row(rec, self._tenant_id, "nl2sql")))
                            n += 1
                        if n:
                            session.commit()
                            logger.info(f"[cost] 历史 NL2SQL 成本回填 DB: {n} 条（tenant={self._tenant_id}）")
            finally:
                session.close()
            self._loaded = True

    def add(self, r: CostRecord):
        self._load()
        if not r.id:
            r.id = _hash_id(r.model_id + r.task_id + _now())
        r.created_at = _now()
        session = get_meta_session()
        try:
            session.add(CostRecordORM(**_record_to_row(r, self._tenant_id, "nl2sql")))
            session.commit()
        finally:
            session.close()

    def flush(self):
        """兼容占位：add 已即时写库，无需批量刷盘。"""

    def get_records(self, days: int = 30, offset: int = 0, limit: int = 50):
        self._load()
        cutoff = datetime.now() - timedelta(days=days)
        session = get_meta_session()
        try:
            rows = (
                session.query(CostRecordORM)
                .filter(
                    CostRecordORM.tenant_id == self._tenant_id,
                    CostRecordORM.record_type == "nl2sql",
                    CostRecordORM.created_at >= cutoff,
                )
                .order_by(CostRecordORM.created_at.desc())
                .offset(offset).limit(limit)
                .all()
            )
            return [_record_from_row(r) for r in rows]
        finally:
            session.close()


_nl2sql_stores: dict[str, _Nl2sqlCostStore] = {}
_nl2sql_store_lock = threading.Lock()


def _get_nl2sql_store(tenant_id: str = "default") -> _Nl2sqlCostStore:
    with _nl2sql_store_lock:
        if tenant_id not in _nl2sql_stores:
            _nl2sql_stores[tenant_id] = _Nl2sqlCostStore(tenant_id=tenant_id)
        return _nl2sql_stores[tenant_id]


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
