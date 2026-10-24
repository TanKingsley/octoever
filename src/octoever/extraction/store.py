"""
智能提取存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time as _time
import uuid
from collections.abc import Collection
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)

# ── 常量 ──

TASK_STATUSES = [
    "pending", "running", "paused", "partial",
    "completed", "failed", "cancelled",
]

#: `PUT /api/v1/extraction/tasks/{id}` 的**外部可改面**（白名单，不是黑名单）。
#:
#: 🔴 **为什么 `status` 不在里面**：它是**状态机**，不是用户字段。放它进来 = 允许把一条
#: 已终结的任务改回 `pending`，而 `claim_task` 的乐观锁前提正是 `WHERE status IN (...)`
#: （见 `claim_task`）⇒ **已终结的任务可以被重跑**；`id` / `tenant_id` 同理能改写
#: （查询按旧租户过滤、写时改新值 = 把任务迁到别的租户）。
#: 任务的状态只该由引擎（`engine._update_status`）与三个控制端点改写。
#:
#: 取值来自**实测的外部调用面**：`frontend-extraction` 只发 `name` 与 `exec_settings`
#: （`TasksView.vue` 改名 / 切冲突策略 / 覆盖重试回写、`ReviewDeskView.vue` 右键改名）。
#: 将来要给外部开新的可改字段，**在这里加一个键并补一条用例**，⛔ 别放宽成黑名单。
#:
#: ⚠️ 白名单**只在路由层生效**（`update_task(..., allowed_fields=PUT_EDITABLE_FIELDS)`）：
#: 同一方法的内部调用者（引擎、调度器、DAG）正当需要写 status/progress/cursor 等十余个字段，
#: 把白名单写死在 store 的默认值里 = 打断内部调用；写成宽名单 = 洞没堵上。
PUT_EDITABLE_FIELDS = frozenset({"name", "exec_settings"})

#: `POST /api/v1/extraction/tasks/{id}/results/{rid}` 的**外部可改面**。
#:
#: 🔴 **`status` 在这里是正当要写的**（与 `PUT_EDITABLE_FIELDS` 相反）：这个端点的语义是
#: 「人工修正单条结果」，前端修正完就把该条标成 `success`（`TasksView.vue` / `ReviewDeskView.vue`）
#: ⇒ 它是**结果**的状态，不是任务的状态机（后者才是重跑的入口）。
#: `id` / `task_id` / `tenant_id` 照样必须在名单外 —— 它们能改写主键与归属。
#: 取值来自实测的前端调用面（那两处 + `TasksView.vue` 的单条落库）。
RESULT_EDITABLE_FIELDS = frozenset({"extracted", "raw_response", "status", "saved_to_db"})

SOURCE_TYPES = ["db_field", "file_upload", "server_dir", "existing_files"]
SCHEDULE_TYPES = ["once", "hourly", "daily", "weekly", "cron"]
CONFLICT_STRATEGIES = ["skip", "overwrite", "append"]
FIELD_TYPES = ["string", "number", "date", "enum", "boolean", "array"]

DEFAULT_SYSTEM_PROMPT = """你是一位专业的数据提取助手。请从以下内容中提取指定字段，以 JSON 格式返回。
不要添加任何解释，只返回 JSON。"""

DEFAULT_USER_PROMPT = """请从以下内容中提取信息：

{{content}}

请按以下字段定义返回 JSON：
{{field_definitions}}
{% if output_example %}
输出示例：
{{output_example}}
{% endif %}"""


# ── 数据模型 ──

@dataclass
class FieldDef:
    """提取字段定义。"""
    name: str = ""
    label: str = ""
    type: str = "string"
    required: bool = False
    validation: str = ""
    description: str = ""


@dataclass
class ExtractionConfig:
    """提取配置。"""
    id: str = ""
    name: str = ""
    mode: str = "public"
    fields: list[dict] = field(default_factory=list)
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    user_prompt: str = DEFAULT_USER_PROMPT
    output_example: str = ""
    rule_type: str = "direct"
    rule_mappings: list[dict] = field(default_factory=list)
    block_on_required: bool = False
    usage_count: int = 0
    enabled: bool = True
    last_called_at: str = ""
    created_at: str = ""
    updated_at: str = ""


@dataclass
class ModelConfig:
    """模型配置。"""
    id: str = ""
    name: str = ""
    mode: str = "public"

    base_url: str = ""
    api_key: str = ""
    model_name: str = ""
    temperature: float = 0.1
    max_tokens: int = 4096

    agent_id: str = ""
    task_id: str = ""
    chat_id: str = ""
    access_key: str = ""
    secret_key: str = ""
    sign_method: str = "HMAC-SHA256"
    callback_url: str = ""

    app_id: str = ""
    authorization: str = ""
    dify_inputs: str = ""

    timeout: int = 60
    last_test_ok: bool | None = None
    last_test_msg: str = ""
    today_call_count: int = 0
    call_count_date: str = ""
    created_at: str = ""
    updated_at: str = ""


@dataclass
class DataSource:
    """任务数据源配置。"""
    type: str = ""
    table_name: str = ""
    field_name: str = ""
    where_clause: str = ""
    batch_size: int = 100
    pk_field: str = ""
    file_ids: list[str] = field(default_factory=list)
    dir_path: str = ""
    file_pattern: str = "*"
    recursive: bool = False
    file_set_id: str = ""


@dataclass
class ExecutionSettings:
    """任务执行参数。"""
    call_mode: str = "async"
    concurrency: int = 5
    timeout: int = 60
    max_retries: int = 3
    retry_interval: int = 5
    save_to_db: bool = True
    target_table: str = ""
    conflict_strategy: str = "skip"
    schedule_type: str = "once"
    schedule_cron: str = ""
    schedule_next: str = ""


@dataclass
class ExtractionTask:
    """提取任务。"""
    id: str = ""
    name: str = ""
    config_id: str = ""
    model_id: str = ""
    source: dict = field(default_factory=dict)
    exec_settings: dict = field(default_factory=dict)
    status: str = "pending"
    total_count: int = 0
    success_count: int = 0
    failed_count: int = 0
    pending_count: int = 0
    progress_pct: float = 0.0
    started_at: str = ""
    finished_at: str = ""
    total_duration_ms: float = 0.0
    avg_duration_ms: float = 0.0
    model_avg_ms: float = 0.0
    error: str = ""
    logs: list[dict] = field(default_factory=list)
    failure_items: list[dict] = field(default_factory=list)
    cursor: dict = field(default_factory=dict)
    schedule_history: list[dict] = field(default_factory=list)
    actual_concurrency: int = 0
    created_at: str = ""
    created_by: str = ""
    #: 幂等重放标记 —— **不落库**：`create_task` 是逐字段构造 ORM 行的，不反射 dataclass。
    #: 见 `create_task(dedupe_key=...)`。⚠️ 别把它加进任何 `asdict(**row)` 式的写路径。
    reused: bool = False


@dataclass
class ExtractionResult:
    """单条提取结果。"""
    id: str = ""
    task_id: str = ""
    index: int = 0
    source_ref: str = ""
    source_content: str = ""
    extracted: dict = field(default_factory=dict)
    confidence: dict = field(default_factory=dict)
    raw_response: str = ""
    status: str = "success"
    error: str = ""
    duration_ms: float = 0.0
    model_name: str = ""
    token_usage: int = 0
    saved_to_db: bool = False
    created_at: str = ""


# ── Store ──

def _hash_id(text: str) -> str:
    return hashlib.md5(text.strip().encode()).hexdigest()[:12]


def _now() -> str:
    return _time.strftime("%Y-%m-%d %H:%M:%S")


#: 🔴 **幂等重放**只在任务**还没跑完**（或停着等恢复）时成立 —— 这是 R5 的判据，不是时间窗。
#: ⚠️ 别把它扩成"永久去重"：终态后不去重是**刻意**的，理由见 `create_task` 的 docstring。
#: ⚠️ 注意状态词表是 `TASK_STATUSES`（终态叫 **`completed`**，不是 `success` ——
#:    `success` 是**结果行** `ExtractionResult` 的状态，两套词表别混）。
_DEDUPE_ACTIVE_STATUSES = ("pending", "running", "paused")


def dedupe_key_for(*, tenant_id: str, created_by: str, name: str, config_id: str,
                   model_id: str, source: dict, exec_settings: dict) -> str:
    """请求身份指纹 —— 同一次提交重发 ⇒ 同一个键 ⇒ 同一个 id ⇒ 幂等重放。

    🔴 必须**稳定序列化**（`sort_keys=True` + 固定分隔符）：否则同一份 JSON 换个键序
       就是两个指纹 ⇒ **去重静默失效**，而症状与"根本没做幂等"长得一模一样。
    ⚠️ 含 `created_by`：不同人各自的意图不该互相合并（甲的重发不能吞掉乙的新建）。
    ⚠️ 含 `tenant_id`：跨租户必须分开。
    """
    def _stable(d: dict) -> str:
        return json.dumps(d or {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    return "|".join([
        tenant_id, created_by, name, config_id, model_id,
        _stable(source), _stable(exec_settings),
    ])


def _row_to_task(r) -> ExtractionTask:
    """ORM 行 → `ExtractionTask`（`_load` 与幂等重放**共用这一份**，⛔ 别写第二份）。"""
    return ExtractionTask(
        id=r.id, name=r.name or "", config_id=r.config_id or "",
        model_id=r.model_id or "",
        source=r.source if r.source else {},
        exec_settings=r.exec_settings if r.exec_settings else {},
        status=r.status or "pending",
        total_count=r.total_count or 0,
        success_count=r.success_count or 0,
        failed_count=r.failed_count or 0,
        pending_count=r.pending_count or 0,
        progress_pct=r.progress_pct or 0.0,
        started_at=r.started_at.strftime("%Y-%m-%d %H:%M:%S") if r.started_at else "",
        finished_at=r.finished_at.strftime("%Y-%m-%d %H:%M:%S") if r.finished_at else "",
        total_duration_ms=r.total_duration_ms or 0.0,
        avg_duration_ms=r.avg_duration_ms or 0.0,
        model_avg_ms=r.model_avg_ms or 0.0,
        error=r.error or "",
        logs=r.logs if r.logs else [],
        failure_items=r.failure_items if r.failure_items else [],
        cursor=r.cursor if r.cursor else {},
        schedule_history=r.schedule_history if r.schedule_history else [],
        actual_concurrency=r.actual_concurrency or 0,
        created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
        created_by=r.created_by or "",
    )



class ExtractionStore:
    """智能提取存储（MySQL octoever_meta）。

    4 张表：extraction_configs / extraction_models / extraction_tasks / extraction_results。
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id

        self._configs: dict[str, ExtractionConfig] = {}
        self._models: dict[str, ModelConfig] = {}
        self._tasks: dict[str, ExtractionTask] = {}
        self._lock = threading.Lock()
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            self._load()
            self._loaded = True

    def _load(self) -> None:
        from ..models.base import get_meta_session
        from ..models.extraction import (
            ExtractionConfig as EC,
            ExtractionModel as EM,
            ExtractionTask as ET,
        )

        session = get_meta_session()
        try:
            cfg_rows = session.query(EC).filter(EC.tenant_id == self._tenant_id).all()
            self._configs = {}
            for r in cfg_rows:
                self._configs[r.id] = ExtractionConfig(
                    id=r.id, name=r.name or "", mode=r.mode or "public",
                    fields=r.fields if r.fields else [],
                    system_prompt=r.system_prompt or DEFAULT_SYSTEM_PROMPT,
                    user_prompt=r.user_prompt or DEFAULT_USER_PROMPT,
                    output_example=r.output_example or "",
                    rule_type=r.rule_type or "direct",
                    rule_mappings=r.rule_mappings if r.rule_mappings else [],
                    block_on_required=bool(r.block_on_required),
                    usage_count=r.usage_count or 0,
                    enabled=bool(r.enabled),
                    last_called_at=r.last_called_at.strftime("%Y-%m-%d %H:%M:%S") if r.last_called_at else "",
                    created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    updated_at=r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
                )

            mod_rows = session.query(EM).filter(EM.tenant_id == self._tenant_id).all()
            self._models = {}
            for r in mod_rows:
                self._models[r.id] = ModelConfig(
                    id=r.id, name=r.name or "", mode=r.mode or "public",
                    base_url=r.base_url or "", api_key=r.api_key or "",
                    model_name=r.model_name or "",
                    temperature=r.temperature or 0.1, max_tokens=r.max_tokens or 4096,
                    agent_id=r.agent_id or "", task_id=r.task_id or "",
                    chat_id=r.chat_id or "", access_key=r.access_key or "",
                    secret_key=r.secret_key or "", sign_method=r.sign_method or "HMAC-SHA256",
                    callback_url=r.callback_url or "",
                    app_id=r.app_id or "", authorization=r.authorization or "",
                    dify_inputs=r.dify_inputs or "",
                    timeout=r.timeout or 60,
                    last_test_ok=r.last_test_ok,
                    last_test_msg=r.last_test_msg or "",
                    today_call_count=r.today_call_count or 0,
                    call_count_date=r.call_count_date or "",
                    created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    updated_at=r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
                )

            task_rows = session.query(ET).filter(ET.tenant_id == self._tenant_id).all()
            self._tasks = {}
            for r in task_rows:
                self._tasks[r.id] = _row_to_task(r)
        finally:
            session.close()

    # ── 提取配置 CRUD ──

    def list_configs(self) -> list[ExtractionConfig]:
        self._ensure_loaded()
        configs = list(self._configs.values())
        configs.sort(key=lambda c: c.created_at, reverse=True)
        return configs

    def get_config(self, config_id: str) -> ExtractionConfig | None:
        self._ensure_loaded()
        return self._configs.get(config_id)

    def create_config(self, cfg: ExtractionConfig) -> ExtractionConfig:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionConfig as EC

        self._ensure_loaded()
        if not cfg.id:
            cfg.id = _hash_id(cfg.name + _now())
        cfg.updated_at = _now()
        cfg.created_at = cfg.created_at or _now()

        session = get_meta_session()
        try:
            row = EC(
                id=cfg.id, tenant_id=self._tenant_id, name=cfg.name,
                mode=cfg.mode, fields=cfg.fields,
                system_prompt=cfg.system_prompt, user_prompt=cfg.user_prompt,
                output_example=cfg.output_example,
                rule_type=cfg.rule_type, rule_mappings=cfg.rule_mappings,
                block_on_required=cfg.block_on_required,
                usage_count=cfg.usage_count, enabled=cfg.enabled,
                last_called_at=cfg.last_called_at or None,
                created_at=cfg.created_at, updated_at=cfg.updated_at,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._configs[cfg.id] = cfg
        return cfg

    def update_config(self, config_id: str, data: dict) -> ExtractionConfig | None:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionConfig as EC

        self._ensure_loaded()
        allowed = {"name", "mode", "fields", "system_prompt", "user_prompt",
                   "output_example", "rule_type", "rule_mappings", "block_on_required",
                   "enabled", "last_called_at"}

        session = get_meta_session()
        try:
            row = session.query(EC).filter(
                EC.id == config_id,
                EC.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in data.items():
                if k in allowed and hasattr(row, k):
                    setattr(row, k, v)
            row.updated_at = _now()
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            cfg = self._configs.get(config_id)
            if cfg:
                for k, v in data.items():
                    if k in allowed:
                        setattr(cfg, k, v)
                cfg.updated_at = _now()
                return cfg
        return None

    def delete_config(self, config_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionConfig as EC

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(EC).filter(
                EC.id == config_id,
                EC.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            session.delete(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            if config_id in self._configs:
                del self._configs[config_id]
                return True
        return False

    # ── 模型配置 CRUD ──

    def list_models(self) -> list[ModelConfig]:
        self._ensure_loaded()
        return list(self._models.values())

    def get_model(self, model_id: str) -> ModelConfig | None:
        self._ensure_loaded()
        return self._models.get(model_id)

    def create_model(self, m: ModelConfig) -> ModelConfig:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionModel as EM

        self._ensure_loaded()
        if not m.id:
            m.id = _hash_id(m.name + _now())
        m.updated_at = _now()
        m.created_at = m.created_at or _now()

        session = get_meta_session()
        try:
            row = EM(
                id=m.id, tenant_id=self._tenant_id, name=m.name, mode=m.mode,
                base_url=m.base_url, api_key=m.api_key, model_name=m.model_name,
                temperature=m.temperature, max_tokens=m.max_tokens,
                agent_id=m.agent_id, task_id=m.task_id, chat_id=m.chat_id,
                access_key=m.access_key, secret_key=m.secret_key,
                sign_method=m.sign_method, callback_url=m.callback_url,
                app_id=m.app_id, authorization=m.authorization,
                dify_inputs=m.dify_inputs,
                timeout=m.timeout,
                last_test_ok=m.last_test_ok, last_test_msg=m.last_test_msg,
                today_call_count=m.today_call_count,
                call_count_date=m.call_count_date,
                created_at=m.created_at, updated_at=m.updated_at,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._models[m.id] = m
        return m

    def update_model(self, model_id: str, data: dict) -> ModelConfig | None:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionModel as EM

        self._ensure_loaded()
        allowed = {"name", "base_url", "api_key", "model_name", "temperature",
                   "max_tokens", "agent_id", "task_id", "chat_id", "access_key",
                   "secret_key", "sign_method", "callback_url", "timeout", "mode",
                   "app_id", "authorization", "dify_inputs",
                   "last_test_ok", "last_test_msg"}

        session = get_meta_session()
        try:
            row = session.query(EM).filter(
                EM.id == model_id,
                EM.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in data.items():
                if k in allowed and hasattr(row, k):
                    setattr(row, k, v)
            row.updated_at = _now()
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            m = self._models.get(model_id)
            if m:
                for k, v in data.items():
                    if k in allowed:
                        setattr(m, k, v)
                m.updated_at = _now()
                return m
        return None

    def delete_model(self, model_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionModel as EM

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(EM).filter(
                EM.id == model_id,
                EM.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            session.delete(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            if model_id in self._models:
                del self._models[model_id]
                return True
        return False

    def increment_model_call_count(self, model_id: str) -> int:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionModel as EM

        self._ensure_loaded()
        today = _now()[:10]

        session = get_meta_session()
        try:
            row = session.query(EM).filter(
                EM.id == model_id,
                EM.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return 0
            if row.call_count_date != today:
                row.today_call_count = 1
                row.call_count_date = today
            else:
                row.today_call_count = (row.today_call_count or 0) + 1
            session.commit()
            count = row.today_call_count
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            m = self._models.get(model_id)
            if m:
                if m.call_count_date != today:
                    m.today_call_count = 1
                    m.call_count_date = today
                else:
                    m.today_call_count += 1
        return count

    # ── 任务管理 ──

    def list_tasks(self, status: str = "", task_type: str = "",
                   search: str = "", config_id: str = "", days: int = 7,
                   offset: int = 0, limit: int = 50) -> list[ExtractionTask]:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionTask as ET

        self._ensure_loaded()
        cutoff = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(_time.time() - days * 86400))

        session = get_meta_session()
        try:
            q = session.query(ET).filter(
                ET.tenant_id == self._tenant_id,
                ET.created_at >= cutoff,
            )
            if status:
                q = q.filter(ET.status == status)
            if config_id:
                q = q.filter(ET.config_id == config_id)
            if search:
                q = q.filter(ET.name.like(f"%{search}%"))
            rows = q.order_by(ET.created_at.desc()).offset(offset).limit(limit).all() if limit > 0 else q.order_by(ET.created_at.desc()).all()
            return [ExtractionTask(
                id=r.id, name=r.name or "", config_id=r.config_id or "",
                model_id=r.model_id or "",
                source=r.source if r.source else {},
                exec_settings=r.exec_settings if r.exec_settings else {},
                status=r.status or "pending",
                total_count=r.total_count or 0,
                success_count=r.success_count or 0,
                failed_count=r.failed_count or 0,
                pending_count=r.pending_count or 0,
                progress_pct=r.progress_pct or 0.0,
                started_at=r.started_at.strftime("%Y-%m-%d %H:%M:%S") if r.started_at else "",
                finished_at=r.finished_at.strftime("%Y-%m-%d %H:%M:%S") if r.finished_at else "",
                total_duration_ms=r.total_duration_ms or 0.0,
                avg_duration_ms=r.avg_duration_ms or 0.0,
                model_avg_ms=r.model_avg_ms or 0.0,
                error=r.error or "",
                logs=r.logs[-500:] if r.logs else [],
                failure_items=r.failure_items[-100:] if r.failure_items else [],
                cursor=r.cursor if r.cursor else {},
                schedule_history=r.schedule_history[-50:] if r.schedule_history else [],
                actual_concurrency=r.actual_concurrency or 0,
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                created_by=r.created_by or "",
            ) for r in rows]
        finally:
            session.close()

    def get_task(self, task_id: str) -> ExtractionTask | None:
        self._ensure_loaded()
        return self._tasks.get(task_id)

    def _find_dedupe_row(self, task_id: str):
        """按 `(id, tenant)` 取已有行 —— 幂等判据的**唯一读取点**（只读，不写）。"""
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionTask as ET

        session = get_meta_session()
        try:
            return session.query(ET).filter(
                ET.id == task_id,
                ET.tenant_id == self._tenant_id,
            ).first()
        finally:
            session.close()

    def _find_replay(self, task_id: str) -> ExtractionTask | None:
        """已有行**且非终态** ⇒ 这是同一次提交的重发，返回它；否则 `None`。

        🔴 **只读** —— 一个字段都不许写（连 `updated_at` / 计数都不许）。撞上的那一行可能是
        别人的真实任务（id 只是 48 bit 哈希），写它就是改别人的数据；而
        `skill_packs/installer.py` 的教训正是"改"会连锁到"删"（`docs/archive/skill-pack-design.md`
        §78：**撞名只跳过，绝不 UPDATE**）。⇒ 本函数**没有**任何 `session.commit()`。
        """
        existing = self._find_dedupe_row(task_id)
        if existing is None or existing.status not in _DEDUPE_ACTIVE_STATUSES:
            return None
        replayed = _row_to_task(existing)
        replayed.reused = True
        # 优先回内存那一份（比刚读的行新：引擎的进度先落内存、后落库）。
        # ⚠️ 但也**不把**刚读的行写回缓存 —— 那会把内存里的新进度盖回旧值。
        cached = self._tasks.get(replayed.id)
        if cached is not None:
            # 🔴 回**副本**，⛔ 不改缓存里那一份：缓存里那个对象就是"第一次提交"那次调用
            #    **返回给调用方的同一个实例**，就地置 `reused` 会把它**追溯性**标成重放 ——
            #    第一次调用方手里的旗标被后一次调用改掉（实测：`first.reused` 变 True）。
            return replace(cached, reused=True)
        return replayed

    def create_task(self, task: ExtractionTask, dedupe_key: str = "") -> ExtractionTask:
        """建任务行。

        Args:
            task: 任务（`id` 为空时按下方规则派生）。
            dedupe_key: **可选**幂等键（`dedupe_key_for(...)`，只有提交端点传）。
                ⛔ 空串 = 现行派生（`_hash_id(name + _now())`）—— 调度器与链任务走这条，
                **行为逐字未变**：调度器**刻意**每次新建一行（那是它记 `schedule_history`
                的方式），任何无条件改 id 派生的做法都会让它第二次触发就撞上第一次的 id，
                表现是「**定时任务静默不再运行**」。

                非空时按状态分流：
                  - 撞上已有行且**非终态**（`_DEDUPE_ACTIVE_STATUSES`）⇒ **幂等重放**：
                    返回那一行（`reused=True`），不新建、不写它一个字段。断线重发时第一次
                    八成还在跑 —— 这正是要拦的那一次（R5：N 倍 LLM token）。
                  - 撞上已有行但是**终态** ⇒ **不去重**，换一个唯一 id 建新行。
                    ⚠️ 这是**刻意**的：「同一份配置再跑一遍」是合法意图，调度器每次触发都在做；
                    永久去重会让"重跑"静默失效。且终态意味着**没在花钱**，代价本来就低。
        """
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionTask as ET

        self._ensure_loaded()
        if not task.id:
            if dedupe_key:
                task.id = _hash_id(dedupe_key)
            else:
                task.id = _hash_id(task.name + _now())

        if dedupe_key:
            replayed = self._find_replay(task.id)
            if replayed is not None:
                return replayed
            if self._find_dedupe_row(task.id) is not None:
                # 终态 ⇒ 本次是"再跑一遍"。⚠️ 换 id 时要掺随机量：只加 `_now()` 的话
                # 「同一秒内两次刻意的重跑」仍会撞主键（那正是 `_hash_id(name + _now())`
                # 今天的既有毛病，⛔ 别把它搬过来）。
                task.id = _hash_id(f"{dedupe_key}|{_now()}|{uuid.uuid4().hex[:8]}")

        task.created_at = task.created_at or _now()

        session = get_meta_session()
        try:
            row = ET(
                id=task.id, tenant_id=self._tenant_id, name=task.name,
                config_id=task.config_id, model_id=task.model_id,
                source=task.source, exec_settings=task.exec_settings,
                status=task.status,
                total_count=task.total_count, success_count=task.success_count,
                failed_count=task.failed_count, pending_count=task.pending_count,
                progress_pct=task.progress_pct,
                started_at=task.started_at or None,
                finished_at=task.finished_at or None,
                total_duration_ms=task.total_duration_ms,
                avg_duration_ms=task.avg_duration_ms,
                model_avg_ms=task.model_avg_ms,
                error=task.error, logs=task.logs,
                failure_items=task.failure_items, cursor=task.cursor,
                schedule_history=task.schedule_history,
                actual_concurrency=task.actual_concurrency,
                created_at=task.created_at, created_by=task.created_by,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            if dedupe_key:
                # 并发重发：两边都没查到 ⇒ 两边都插 ⇒ 一边撞主键（断线重发风暴 / 双击的真实形状）。
                # 🔴 **按结果判**，⛔ 不解析错误串：`Duplicate entry` / `UNIQUE constraint failed`
                #    是方言相关的，而一旦把外键 / 非空的 `IntegrityError` 误判成"重放"，
                #    症状是**静默丢一次任务**（比 500 更坏）。查得到那一行才算重放，查不到原样抛。
                replayed = self._find_replay(task.id)
                if replayed is not None:
                    return replayed
            raise
        finally:
            session.close()

        with self._lock:
            self._tasks[task.id] = task
        return task

    def update_task(self, task_id: str, data: dict,
                    allowed_fields: Collection[str] | None = None) -> ExtractionTask | None:
        """按 `data` 更新任务行 + 内存副本。

        🔴 `allowed_fields`：**外部调用方必须传** `PUT_EDITABLE_FIELDS`（见那个常量的注释）。
        `None` = 不限制 ⇒ **只有内部调用者可以用**（引擎 / 调度器 / DAG / 重放路径），
        它们正当需要写 `status` / `progress_pct` / `cursor` 等十余个字段。
        ⚠️ 这里的两处循环（ORM 行 + 内存副本）**必须用同一份判据** —— 只改一处会让
        「库里改了、界面还是旧的」（或反过来），且不报错。
        """
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionTask as ET

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(ET).filter(
                ET.id == task_id,
                ET.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in data.items():
                if allowed_fields is not None and k not in allowed_fields:
                    continue
                if hasattr(row, k) and not k.startswith("_"):
                    setattr(row, k, v)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            t = self._tasks.get(task_id)
            if t:
                for k, v in data.items():
                    if allowed_fields is not None and k not in allowed_fields:
                        continue
                    if hasattr(t, k) and not k.startswith("_"):
                        setattr(t, k, v)
                return t
        return None

    def claim_task(self, task_id: str, started_at: str = "") -> bool:
        """原子认领任务执行权（跨进程乐观锁，防多 worker 重复执行/双倍成本）。

        乐观锁核心：单条 UPDATE 把任务从「可执行态」(pending/paused/failed/partial)
        一步置为 running，MySQL 单语句原子执行，rowcount>0 才代表抢到——多 worker
        并发认领同一任务，只有一个成功。与引擎的进程内 _RUNNING_TASKS 叠加：
        进程内先拦同进程重复，DB 再拦跨进程重复。
        """
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionTask as ET

        self._ensure_loaded()
        session = get_meta_session()
        try:
            n = session.query(ET).filter(
                ET.id == task_id,
                ET.tenant_id == self._tenant_id,
                ET.status.in_(("pending", "paused", "failed", "partial")),
            ).update(
                {"status": "running", "started_at": started_at or None},
                synchronize_session=False,
            )
            session.commit()
            if n:
                # bulk update 不碰 ORM 对象 → 手动同步内存缓存，保证 get_task 一致
                with self._lock:
                    t = self._tasks.get(task_id)
                    if t:
                        t.status = "running"
                        if started_at:
                            t.started_at = started_at
            return n > 0
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete_task(self, task_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionTask as ET, ExtractionResult as ER

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(ET).filter(
                ET.id == task_id,
                ET.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            session.delete(row)
            # Delete results
            session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
            ).delete()
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._tasks.pop(task_id, None)

        try:
            from ..review.store import get_review_store
            rs = get_review_store(self._tenant_id)
            n = rs.delete_records_by_task(task_id)
            if n > 0:
                logger.info(f"[级联] 删除任务 {task_id[:8]} 的审核记录 {n} 条")
        except Exception as e:
            logger.warning(f"[级联] 清理审核记录失败: {e}")
        return True

    # ── 结果管理 ──

    def get_results(self, task_id: str, status: str = "",
                    offset: int = 0, limit: int = 50) -> list[dict]:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionResult as ER

        session = get_meta_session()
        try:
            q = session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "extraction",
            )
            if status:
                q = q.filter(ER.status == status)
            rows = q.order_by(ER.index).offset(offset).limit(limit).all()
            return [{
                "id": r.id, "task_id": r.task_id, "index": r.index,
                "source_ref": r.source_ref or "", "source_content": r.source_content or "",
                "extracted": r.extracted if r.extracted else {},
                "confidence": r.confidence if r.confidence else {},
                "raw_response": r.raw_response or "",
                "status": r.status or "success", "error": r.error or "",
                "review_reason": r.review_reason or "",
                "duration_ms": r.duration_ms or 0.0,
                "model_name": r.model_name or "",
                "token_usage": r.token_usage or 0,
                "saved_to_db": bool(r.saved_to_db),
                "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            } for r in rows]
        finally:
            session.close()

    def get_result(self, task_id: str, result_id: str) -> dict | None:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionResult as ER

        session = get_meta_session()
        try:
            r = session.query(ER).filter(
                ER.id == result_id,
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
            ).first()
            if not r:
                return None
            return {
                "id": r.id, "task_id": r.task_id, "index": r.index,
                "source_ref": r.source_ref or "", "source_content": r.source_content or "",
                "extracted": r.extracted if r.extracted else {},
                "confidence": r.confidence if r.confidence else {},
                "raw_response": r.raw_response or "",
                "status": r.status or "success", "error": r.error or "",
                "review_reason": r.review_reason or "",
                "duration_ms": r.duration_ms or 0.0,
                "model_name": r.model_name or "",
                "token_usage": r.token_usage or 0,
                "saved_to_db": bool(r.saved_to_db),
                "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            }
        finally:
            session.close()

    def save_results(self, task_id: str, results: list[dict]) -> None:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionResult as ER

        session = get_meta_session()
        try:
            session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "extraction",
            ).delete()
            for r in results:
                row = ER(
                    id=r.get("id", _hash_id(task_id + str(r.get("index", 0)) + _now())),
                    tenant_id=self._tenant_id, task_id=task_id,
                    task_type="extraction",
                    index=r.get("index", 0),
                    source_ref=r.get("source_ref", ""),
                    source_content=r.get("source_content", ""),
                    extracted=r.get("extracted", {}),
                    confidence=r.get("confidence", {}),
                    raw_response=r.get("raw_response", ""),
                    status=r.get("status", "success"),
                    error=r.get("error", ""),
                    review_reason=r.get("review_reason", ""),
                    duration_ms=r.get("duration_ms", 0.0),
                    model_name=r.get("model_name", ""),
                    token_usage=r.get("token_usage", 0),
                    saved_to_db=r.get("saved_to_db", False),
                    created_at=r.get("created_at") or _now(),
                )
                session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def append_result(self, task_id: str, result: dict) -> None:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionResult as ER

        session = get_meta_session()
        try:
            row = ER(
                id=result.get("id", _hash_id(task_id + str(result.get("index", 0)) + _now())),
                tenant_id=self._tenant_id, task_id=task_id,
                task_type="extraction",
                index=result.get("index", 0),
                source_ref=result.get("source_ref", ""),
                source_content=result.get("source_content", ""),
                extracted=result.get("extracted", {}),
                confidence=result.get("confidence", {}),
                raw_response=result.get("raw_response", ""),
                status=result.get("status", "success"),
                error=result.get("error", ""),
                review_reason=result.get("review_reason", ""),
                duration_ms=result.get("duration_ms", 0.0),
                model_name=result.get("model_name", ""),
                token_usage=result.get("token_usage", 0),
                saved_to_db=result.get("saved_to_db", False),
                created_at=result.get("created_at") or _now(),
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def update_result(self, task_id: str, result_id: str, data: dict,
                      allowed_fields: Collection[str] | None = None) -> bool:
        """按 `data` 更新单条结果。

        🔴 `allowed_fields`：**外部调用方必须传** `RESULT_EDITABLE_FIELDS`（见该常量）。
        `None` = 不限制 ⇒ 只给内部调用者（引擎重跑回写整个结果 dict、审核放行、
        覆写落库标记等 —— 它们写的键比外部面宽）。
        """
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionResult as ER

        session = get_meta_session()
        try:
            row = session.query(ER).filter(
                ER.id == result_id,
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            for k, v in data.items():
                if allowed_fields is not None and k not in allowed_fields:
                    continue
                if hasattr(row, k):
                    setattr(row, k, v)
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def get_result_stats(self, task_id: str) -> dict:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionResult as ER

        session = get_meta_session()
        try:
            total = session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "extraction",
            ).count()
            success = session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "extraction",
                ER.status == "success",
            ).count()
            failed = session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "extraction",
                ER.status == "failed",
            ).count()
            pending_review = session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "extraction",
                ER.status == "pending_review",
            ).count()
            return {"total": total, "success": success, "failed": failed, "pending_review": pending_review}
        finally:
            session.close()


# ── 全局单例 ──

_stores: dict[str, ExtractionStore] = {}
_store_lock = threading.Lock()


def get_extraction_store(tenant_id: str = "default") -> ExtractionStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ExtractionStore(tenant_id=tenant_id)
        return _stores[tenant_id]
