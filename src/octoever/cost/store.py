"""成本管理 —— 数据模型与 JSON 持久化。"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time as _time
from dataclasses import dataclass, field
from pathlib import Path
from ..config import settings

logger = logging.getLogger(__name__)


def _hash_id(text: str) -> str:
    return hashlib.md5(text.strip().encode()).hexdigest()[:12]


def _now() -> str:
    return _time.strftime("%Y-%m-%d %H:%M:%S")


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
    """成本数据持久化存储（JSON 文件）。"""

    def __init__(self, tenant_id: str = "default"):
        base = Path(settings.project_root) / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._models_path = base / "cost_models.json"
        self._records_path = base / "cost_records.json"

        self._models: dict[str, CostModel] = {}
        self._records: list[CostRecord] = []

        self._lock = threading.Lock()
        self._loaded = False

    def _ensure_loaded(self) -> None:
        """载入磁盘 JSON。

        逐行解析：单条脏数据（缺字段/类型错）只跳过该行并告警，不整文件丢弃——
        曾整文件 `except Exception: pass`，一条坏行让全部成本数据静默消失。
        """
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            for path, container, cls in [
                (self._models_path, self._models, CostModel),
                (self._records_path, self._records, CostRecord),
            ]:
                if not path.exists():
                    continue
                try:
                    data = json.loads(path.read_text())
                except Exception as e:  # noqa: BLE001  文件损坏属外部数据，告警后跳过
                    logger.warning(f"[cost] {path.name} JSON 解析失败，整文件跳过: {e}")
                    continue
                if not isinstance(data, list):
                    logger.warning(f"[cost] {path.name} 顶层不是数组，跳过")
                    continue
                for e in data:
                    try:
                        if container is self._records:
                            container.append(cls(**e))
                        else:
                            item = cls(**e)
                            container[e.get("identifier", e.get("id", ""))] = item
                    except Exception as e:  # noqa: BLE001  单条坏数据仅跳行
                        logger.warning(f"[cost] {path.name} 脏行跳过: {e}")
            self._loaded = True

    def _save_models(self) -> None:
        data = [
            {"id": m.id, "name": m.name, "identifier": m.identifier,
             "provider": m.provider, "pricing_mode": m.pricing_mode, "enabled": m.enabled,
             "currency": m.currency,
             "input_price": m.input_price, "output_price": m.output_price,
             "image_price": m.image_price, "request_price": m.request_price,
             "duration_price": m.duration_price, "periodic_cost": m.periodic_cost,
             "price_unit": m.price_unit,
             "context_limit": m.context_limit, "max_output_tokens": m.max_output_tokens,
             "timeout": m.timeout, "max_retries": m.max_retries, "remark": m.remark,
             "budget_period": m.budget_period, "budget_limit": m.budget_limit,
             "warn_enabled": m.warn_enabled, "warn_type": m.warn_type, "warn_value": m.warn_value,
             "warn_channels": m.warn_channels, "warn_template": m.warn_template,
             "limit_enabled": m.limit_enabled, "limit_type": m.limit_type, "limit_value": m.limit_value, "limit_action": m.limit_action,
             "limit_channels": m.limit_channels, "limit_template": m.limit_template, "throttle_rps": m.throttle_rps,
             "blocked_reason": m.blocked_reason, "blocked_at": m.blocked_at,
             "month_cost": m.month_cost, "budget_usage_pct": m.budget_usage_pct,
            "sort_order": m.sort_order, "created_at": m.created_at, "updated_at": m.updated_at}
            for m in self._models.values()
        ]
        self._models_path.write_text(json.dumps(data, ensure_ascii=False, indent=2))

    def _save_records(self) -> None:
        data = [
            {"id": r.id, "model_id": r.model_id, "model_name": r.model_name,
             "task_id": r.task_id, "task_name": r.task_name, "username": r.username,
             "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
             "image_count": r.image_count, "duration_ms": r.duration_ms,
             "cost": r.cost, "currency": r.currency, "status": r.status, "created_at": r.created_at}
            for r in self._records
        ]
        self._records_path.write_text(json.dumps(data, ensure_ascii=False, indent=2))

    # ── 模型 CRUD ──

    def list_models(self) -> list[CostModel]:
        self._ensure_loaded()
        return sorted(self._models.values(), key=lambda m: m.sort_order)

    def get_model(self, identifier: str) -> CostModel | None:
        self._ensure_loaded()
        return self._models.get(identifier)

    def create_model(self, m: CostModel) -> CostModel:
        self._ensure_loaded()
        if not m.id:
            m.id = _hash_id(m.identifier + _now())
        m.created_at = m.created_at or _now()
        m.updated_at = _now()
        with self._lock:
            self._models[m.identifier] = m
            self._save_models()
        return m

    def update_model(self, identifier: str, data: dict) -> CostModel | None:
        self._ensure_loaded()
        m = self._models.get(identifier)
        if not m:
            return None
        allowed = {"name", "provider", "pricing_mode", "enabled", "currency",
                   "input_price", "output_price", "image_price", "request_price",
                   "duration_price", "periodic_cost", "price_unit",
                   "context_limit", "max_output_tokens", "timeout", "max_retries", "remark",
                   "budget_period", "budget_limit",
                   "warn_enabled", "warn_type", "warn_value", "warn_channels", "warn_template",
                   "limit_enabled", "limit_type", "limit_value", "limit_action", "limit_channels", "limit_template", "throttle_rps",
                   "blocked_reason", "blocked_at",
                   "monthly_budget", "alert_threshold_80", "alert_threshold_100", "overrun_action",
                   "sort_order", "identifier"}
        old_cost = m.month_cost
        old_pct = m.budget_usage_pct
        for k, v in data.items():
            if k in allowed:
                setattr(m, k, v)
        m.month_cost = old_cost
        m.budget_usage_pct = old_pct
        m.updated_at = _now()
        with self._lock:
            self._save_models()
        return m

    def delete_model(self, identifier: str) -> bool:
        self._ensure_loaded()
        if identifier not in self._models:
            return False
        with self._lock:
            del self._models[identifier]
            self._save_models()
        return True

    def identifier_exists(self, identifier: str, exclude_id: str = "") -> bool:
        self._ensure_loaded()
        for k, m in self._models.items():
            if k == identifier and (not exclude_id or m.id != exclude_id):
                return True
        return False

    # ── 成本记录 ──

    def add_record(self, r: CostRecord) -> CostRecord:
        self._ensure_loaded()
        if not r.id:
            r.id = _hash_id(r.model_id + r.task_id + _now())
        r.created_at = _now()
        with self._lock:
            self._records.insert(0, r)
            if len(self._records) > 10000:
                self._records = self._records[:10000]
            self._dirty = True
        return r

    def flush_records(self):
        """批量刷盘（合并多次 add_record 为一次写入）。"""
        if not getattr(self, "_dirty", False):
            return
        with self._lock:
            if not getattr(self, "_dirty", False):
                return
            self._save_records()
            self._dirty = False

    def get_records(self, model_id: str = "", days: int = 30, offset: int = 0, limit: int = 50) -> list[CostRecord]:
        self._ensure_loaded()
        cutoff = _time.time() - days * 86400
        result = []
        for r in self._records:
            if model_id and r.model_id != model_id:
                continue
            try:
                ts = _time.mktime(_time.strptime(r.created_at, "%Y-%m-%d %H:%M:%S"))
            except Exception:
                ts = 0
            if ts >= cutoff:
                result.append(r)
        result.sort(key=lambda r: r.created_at, reverse=True)
        return result[offset:offset + limit]

    def get_stats(self, days: int = 30) -> dict:
        """获取整体成本统计。"""
        self._ensure_loaded()
        cutoff = _time.time() - days * 86400
        total_cost = 0.0
        total_calls = 0
        today_calls = 0
        today = _time.strftime("%Y-%m-%d")
        per_model: dict[str, dict] = {}

        for r in self._records:
            try:
                ts = _time.mktime(_time.strptime(r.created_at, "%Y-%m-%d %H:%M:%S"))
            except Exception:
                ts = 0
            if ts < cutoff:
                continue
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
        for m in self._models.values():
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
    """NL2SQL 查询 + 洞察/追问成本记录（独立文件，不和提取混在一起）。"""

    def __init__(self, tenant_id: str = "default"):
        base = Path(settings.project_root) / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "cost_records_nl2sql.json"
        self._lock = threading.Lock()
        self._records: list[CostRecord] = []
        self._loaded = False
        self._dirty = False

    def _load(self):
        """载入 NL2SQL 成本 JSON，逐行跳过脏数据（同 CostStore._ensure_loaded）。"""
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            if self._path.exists():
                try:
                    data = json.loads(self._path.read_text())
                except Exception as e:  # noqa: BLE001  文件损坏属外部数据，告警后跳过
                    logger.warning(f"[cost] {self._path.name} JSON 解析失败，整文件跳过: {e}")
                    data = None
                if isinstance(data, list):
                    for e in data:
                        try:
                            self._records.append(CostRecord(**e))
                        except Exception as e:  # noqa: BLE001  单条坏数据仅跳行
                            logger.warning(f"[cost] {self._path.name} 脏行跳过: {e}")
            self._loaded = True

    def add(self, r: CostRecord):
        self._load()
        if not r.id:
            r.id = _hash_id(r.model_id + r.task_id + _now())
        r.created_at = _now()
        with self._lock:
            self._records.insert(0, r)
            if len(self._records) > 10000:
                self._records = self._records[:10000]
            self._dirty = True

    def flush(self):
        """批量刷盘：合并多次 add 为一次写入。"""
        if not self._dirty:
            return
        with self._lock:
            if not self._dirty:
                return
            data = [
                {"id": x.id, "model_id": x.model_id, "model_name": x.model_name,
                 "task_id": x.task_id, "task_name": x.task_name, "username": x.username,
                 "input_tokens": x.input_tokens, "output_tokens": x.output_tokens,
                 "image_count": x.image_count, "duration_ms": x.duration_ms,
                 "cost": x.cost, "currency": x.currency, "status": x.status, "created_at": x.created_at}
                for x in self._records
            ]
            self._path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
            self._dirty = False

    def get_records(self, days: int = 30, offset: int = 0, limit: int = 50):
        self._load()
        import time as _t
        cutoff = _t.time() - days * 86400
        result = []
        for r in self._records:
            try:
                ts = _t.mktime(_t.strptime(r.created_at, "%Y-%m-%d %H:%M:%S"))
            except Exception:
                ts = 0
            if ts >= cutoff:
                result.append(r)
        result.sort(key=lambda r: r.created_at, reverse=True)
        return result[offset:offset + limit]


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
