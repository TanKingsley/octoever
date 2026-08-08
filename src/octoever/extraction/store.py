"""
智能提取存储 —— JSON 文件持久化，多租户隔离。

存储结构:
  data/{tenant_id}/
    extraction_configs.json    # 提取配置
    extraction_models.json     # 模型配置
    extraction_tasks.json      # 任务元数据（轻量）
    extraction_results/        # 任务结果（按 task_id 分文件）
      {task_id}.json
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time as _time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from ..config import settings
from ..utils.atomic_write import atomic_write_json

logger = logging.getLogger(__name__)

# ── 常量 ──

TASK_STATUSES = [
    "pending",     # 待执行
    "running",     # 执行中
    "paused",      # 已暂停
    "partial",     # 部分成功
    "completed",   # 全部成功
    "failed",      # 全部失败
    "cancelled",   # 已取消
]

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
    name: str = ""            # 字段名（英文 key）
    label: str = ""           # 标签（中文显示名）
    type: str = "string"      # string | number | date | enum | boolean | array
    required: bool = False
    validation: str = ""      # 校验规则（正则 / 枚举值逗号分隔）
    description: str = ""     # 字段说明


@dataclass
class ExtractionConfig:
    """提取配置。"""
    id: str = ""
    name: str = ""
    mode: str = "public"      # public | poweragent
    fields: list[dict] = field(default_factory=list)       # FieldDef dicts
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    user_prompt: str = DEFAULT_USER_PROMPT
    output_example: str = ""  # JSON 示例
    rule_type: str = "direct"  # direct | jsonpath | regex | code
    rule_mappings: list[dict] = field(default_factory=list)  # [{source, target, transform}]
    block_on_required: bool = False  # 必填缺失即失败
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
    mode: str = "public"      # public | poweragent | anthropic | fastgpt

    # 公网模型
    base_url: str = ""
    api_key: str = ""
    model_name: str = ""
    temperature: float = 0.1
    max_tokens: int = 4096

    # PowerAgent
    agent_id: str = ""
    task_id: str = ""         # PowerAgent Task ID
    chat_id: str = ""
    access_key: str = ""
    secret_key: str = ""
    sign_method: str = "HMAC-SHA256"  # HMAC-SHA256 | MD5
    callback_url: str = ""

    # FastGPT
    app_id: str = ""
    authorization: str = ""

    # Dify
    dify_inputs: str = ""          # JSON 字符串，如 {"input_content": "{{content}}"}

    timeout: int = 60
    # 测试状态（持久化）
    last_test_ok: bool | None = None   # None=未测试, True=成功, False=失败
    last_test_msg: str = ""
    # 当日调用计数
    today_call_count: int = 0
    call_count_date: str = ""  # YYYY-MM-DD
    created_at: str = ""
    updated_at: str = ""


@dataclass
class DataSource:
    """任务数据源配置。"""
    type: str = ""            # db_field | file_upload | server_dir | existing_files
    # 数据库字段
    table_name: str = ""
    field_name: str = ""
    where_clause: str = ""
    batch_size: int = 100
    pk_field: str = ""
    # 文件上传
    file_ids: list[str] = field(default_factory=list)
    # 服务器目录
    dir_path: str = ""
    file_pattern: str = "*"
    recursive: bool = False
    # 已有文件集
    file_set_id: str = ""


@dataclass
class ExecutionSettings:
    """任务执行参数。"""
    call_mode: str = "async"           # sync | async
    concurrency: int = 5
    timeout: int = 60
    max_retries: int = 3
    retry_interval: int = 5
    save_to_db: bool = True
    target_table: str = ""             # 空=自动命名
    conflict_strategy: str = "skip"    # skip | overwrite | append
    schedule_type: str = "once"        # once | hourly | daily | weekly | cron
    schedule_cron: str = ""            # cron 表达式
    schedule_next: str = ""            # 下次执行时间


@dataclass
class ExtractionTask:
    """提取任务。"""
    id: str = ""
    name: str = ""
    config_id: str = ""         # 提取配置 ID
    model_id: str = ""          # 模型配置 ID
    source: dict = field(default_factory=dict)       # DataSource dict
    exec_settings: dict = field(default_factory=dict) # ExecutionSettings dict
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
    logs: list[dict] = field(default_factory=list)     # 最近 500 条日志
    failure_items: list[dict] = field(default_factory=list)  # 失败项
    cursor: dict = field(default_factory=dict)          # 断点续传游标
    schedule_history: list[dict] = field(default_factory=list) # 定时任务历史
    actual_concurrency: int = 0                          # 运行时实际并发数（降级时为 1）
    created_at: str = ""
    created_by: str = ""


@dataclass
class ExtractionResult:
    """单条提取结果。"""
    id: str = ""
    task_id: str = ""
    index: int = 0             # 序号
    source_ref: str = ""       # 数据源引用（主键值/文件名）
    source_content: str = ""   # 原始内容
    extracted: dict = field(default_factory=dict)   # 提取的结构化数据
    confidence: dict = field(default_factory=dict)  # 字段级置信度 {field: score}
    raw_response: str = ""     # 模型原始输出
    status: str = "success"    # success | failed | pending_review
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


class ExtractionStore:
    """智能提取存储：JSON 文件 + 租户隔离。"""

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._base = Path(settings.project_root) / "data" / tenant_id
        self._results_dir = self._base / "extraction_results"
        self._results_dir.mkdir(parents=True, exist_ok=True)

        self._configs_path = self._base / "extraction_configs.json"
        self._models_path = self._base / "extraction_models.json"
        self._tasks_path = self._base / "extraction_tasks.json"

        self._lock = threading.Lock()
        self._configs: dict[str, ExtractionConfig] = {}
        self._models: dict[str, ModelConfig] = {}
        self._tasks: dict[str, ExtractionTask] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            for path, container, cls in [
                (self._configs_path, self._configs, ExtractionConfig),
                (self._models_path, self._models, ModelConfig),
                (self._tasks_path, self._tasks, ExtractionTask),
            ]:
                if path.exists():
                    try:
                        data = json.loads(path.read_text())
                        container.update({e["id"]: cls(**e) for e in data})
                    except Exception:
                        pass
            self._loaded = True

    # ── 通用 JSON 读写 ──

    def _save_json(self, path: Path, data: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path, data)

    # ═══════════════════════════════════════════════════════════
    # 提取配置 CRUD
    # ═══════════════════════════════════════════════════════════

    def list_configs(self) -> list[ExtractionConfig]:
        self._ensure_loaded()
        configs = list(self._configs.values())
        configs.sort(key=lambda c: c.created_at, reverse=True)
        return configs

    def get_config(self, config_id: str) -> ExtractionConfig | None:
        self._ensure_loaded()
        return self._configs.get(config_id)

    def create_config(self, cfg: ExtractionConfig) -> ExtractionConfig:
        self._ensure_loaded()
        if not cfg.id:
            cfg.id = _hash_id(cfg.name + _now())
        cfg.updated_at = _now()
        cfg.created_at = cfg.created_at or _now()
        with self._lock:
            self._configs[cfg.id] = cfg
            self._save_json(self._configs_path,
                [{"id": c.id, "name": c.name, "mode": c.mode, "fields": c.fields,
                  "system_prompt": c.system_prompt, "user_prompt": c.user_prompt,
                  "output_example": c.output_example, "rule_type": c.rule_type,
                  "rule_mappings": c.rule_mappings, "block_on_required": c.block_on_required,
                  "usage_count": c.usage_count, "enabled": c.enabled, "last_called_at": c.last_called_at,
                  "created_at": c.created_at, "updated_at": c.updated_at}
                 for c in self._configs.values()])
        return cfg

    def update_config(self, config_id: str, data: dict) -> ExtractionConfig | None:
        self._ensure_loaded()
        cfg = self._configs.get(config_id)
        if not cfg:
            return None
        allowed = {"name", "mode", "fields", "system_prompt", "user_prompt",
                   "output_example", "rule_type", "rule_mappings", "block_on_required",
                   "enabled", "last_called_at"}
        for k, v in data.items():
            if k in allowed:
                setattr(cfg, k, v)
        cfg.updated_at = _now()
        with self._lock:
            self._save_json(self._configs_path,
                [{"id": c.id, "name": c.name, "mode": c.mode, "fields": c.fields,
                  "system_prompt": c.system_prompt, "user_prompt": c.user_prompt,
                  "output_example": c.output_example, "rule_type": c.rule_type,
                  "rule_mappings": c.rule_mappings, "block_on_required": c.block_on_required,
                  "usage_count": c.usage_count, "enabled": c.enabled, "last_called_at": c.last_called_at,
                  "created_at": c.created_at, "updated_at": c.updated_at}
                 for c in self._configs.values()])
        return cfg

    def delete_config(self, config_id: str) -> bool:
        self._ensure_loaded()
        if config_id not in self._configs:
            return False
        with self._lock:
            del self._configs[config_id]
            self._save_json(self._configs_path,
                [{"id": c.id, "name": c.name, "mode": c.mode, "fields": c.fields,
                  "system_prompt": c.system_prompt, "user_prompt": c.user_prompt,
                  "output_example": c.output_example, "rule_type": c.rule_type,
                  "rule_mappings": c.rule_mappings, "usage_count": c.usage_count,
                  "enabled": c.enabled, "last_called_at": c.last_called_at,
                  "created_at": c.created_at, "updated_at": c.updated_at}
                 for c in self._configs.values()])
        return True

    # ═══════════════════════════════════════════════════════════
    # 模型配置 CRUD
    # ═══════════════════════════════════════════════════════════

    def list_models(self) -> list[ModelConfig]:
        self._ensure_loaded()
        return list(self._models.values())

    def get_model(self, model_id: str) -> ModelConfig | None:
        self._ensure_loaded()
        return self._models.get(model_id)

    def create_model(self, m: ModelConfig) -> ModelConfig:
        self._ensure_loaded()
        if not m.id:
            m.id = _hash_id(m.name + _now())
        m.updated_at = _now()
        m.created_at = m.created_at or _now()
        with self._lock:
            self._models[m.id] = m
            self._save_json(self._models_path,
                [{"id": x.id, "name": x.name, "mode": x.mode,
                  "base_url": x.base_url, "api_key": x.api_key,
                  "model_name": x.model_name, "temperature": x.temperature,
                  "max_tokens": x.max_tokens, "agent_id": x.agent_id,
                  "task_id": x.task_id, "chat_id": x.chat_id,
                  "access_key": x.access_key, "secret_key": x.secret_key,
                  "sign_method": x.sign_method, "callback_url": x.callback_url, "app_id": x.app_id, "authorization": x.authorization, "dify_inputs": x.dify_inputs,
                  "timeout": x.timeout, "last_test_ok": x.last_test_ok,
                  "last_test_msg": x.last_test_msg,
                  "today_call_count": x.today_call_count,
                  "call_count_date": x.call_count_date,
                  "created_at": x.created_at, "updated_at": x.updated_at}
                 for x in self._models.values()])
        return m

    def update_model(self, model_id: str, data: dict) -> ModelConfig | None:
        self._ensure_loaded()
        m = self._models.get(model_id)
        if not m:
            return None
        allowed = {"name", "base_url", "api_key", "model_name", "temperature",
                   "max_tokens", "agent_id", "task_id", "chat_id", "access_key",
                   "secret_key", "sign_method", "callback_url", "timeout", "mode",
                   "app_id", "authorization", "dify_inputs",
                   "last_test_ok", "last_test_msg"}
        for k, v in data.items():
            if k in allowed:
                setattr(m, k, v)
        m.updated_at = _now()
        with self._lock:
            self._save_json(self._models_path,
                [{"id": x.id, "name": x.name, "mode": x.mode,
                  "base_url": x.base_url, "api_key": x.api_key,
                  "model_name": x.model_name, "temperature": x.temperature,
                  "max_tokens": x.max_tokens, "agent_id": x.agent_id,
                  "task_id": x.task_id, "chat_id": x.chat_id,
                  "access_key": x.access_key, "secret_key": x.secret_key,
                  "sign_method": x.sign_method, "callback_url": x.callback_url, "app_id": x.app_id, "authorization": x.authorization, "dify_inputs": x.dify_inputs,
                  "timeout": x.timeout, "last_test_ok": x.last_test_ok,
                  "last_test_msg": x.last_test_msg,
                  "today_call_count": x.today_call_count,
                  "call_count_date": x.call_count_date,
                  "created_at": x.created_at, "updated_at": x.updated_at}
                 for x in self._models.values()])
        return m

    def delete_model(self, model_id: str) -> bool:
        self._ensure_loaded()
        if model_id not in self._models:
            return False
        with self._lock:
            del self._models[model_id]
            self._save_json(self._models_path,
                [{"id": x.id, "name": x.name, "mode": x.mode,
                  "base_url": x.base_url, "api_key": x.api_key,
                  "model_name": x.model_name, "temperature": x.temperature,
                  "max_tokens": x.max_tokens, "agent_id": x.agent_id,
                  "task_id": x.task_id, "chat_id": x.chat_id,
                  "access_key": x.access_key, "secret_key": x.secret_key,
                  "sign_method": x.sign_method, "callback_url": x.callback_url, "app_id": x.app_id, "authorization": x.authorization, "dify_inputs": x.dify_inputs,
                  "timeout": x.timeout, "last_test_ok": x.last_test_ok,
                  "last_test_msg": x.last_test_msg,
                  "today_call_count": x.today_call_count,
                  "call_count_date": x.call_count_date,
                  "created_at": x.created_at, "updated_at": x.updated_at}
                 for x in self._models.values()])
        return True

    def increment_model_call_count(self, model_id: str) -> int:
        """递增模型当日调用次数，返回当前计数。跨天自动归零。"""
        self._ensure_loaded()
        m = self._models.get(model_id)
        if not m:
            return 0
        today = _now()[:10]  # YYYY-MM-DD
        with self._lock:
            if m.call_count_date != today:
                m.today_call_count = 1
                m.call_count_date = today
            else:
                m.today_call_count += 1
            self._save_json(self._models_path,
                [{"id": x.id, "name": x.name, "mode": x.mode,
                  "base_url": x.base_url, "api_key": x.api_key,
                  "model_name": x.model_name, "temperature": x.temperature,
                  "max_tokens": x.max_tokens, "agent_id": x.agent_id,
                  "task_id": x.task_id, "chat_id": x.chat_id,
                  "access_key": x.access_key, "secret_key": x.secret_key,
                  "sign_method": x.sign_method, "callback_url": x.callback_url, "app_id": x.app_id, "authorization": x.authorization, "dify_inputs": x.dify_inputs,
                  "timeout": x.timeout, "last_test_ok": x.last_test_ok,
                  "last_test_msg": x.last_test_msg,
                  "today_call_count": x.today_call_count,
                  "call_count_date": x.call_count_date,
                  "created_at": x.created_at, "updated_at": x.updated_at}
                 for x in self._models.values()])
        return m.today_call_count

    # ═══════════════════════════════════════════════════════════
    # 任务管理
    # ═══════════════════════════════════════════════════════════

    def list_tasks(self, status: str = "", task_type: str = "",
                   search: str = "", config_id: str = "", days: int = 7,
                   offset: int = 0, limit: int = 50) -> list[ExtractionTask]:
        self._ensure_loaded()
        tasks = list(self._tasks.values())
        now_ts = _time.time()
        cutoff = now_ts - days * 86400

        if status:
            tasks = [t for t in tasks if t.status == status]
        if config_id:
            tasks = [t for t in tasks if t.config_id == config_id]
        if task_type and task_type != "chain":
            schedule = task_type
            tasks = [t for t in tasks if t.exec_settings.get("schedule_type", "once") == schedule]
        if search:
            q = search.lower()
            tasks = [t for t in tasks if q in t.name.lower()]

        # 时间过滤
        filtered = []
        for t in tasks:
            try:
                ts = _time.mktime(_time.strptime(t.created_at, "%Y-%m-%d %H:%M"))
                if ts >= cutoff:
                    filtered.append(t)
            except Exception:
                filtered.append(t)
        tasks = filtered

        tasks.sort(key=lambda t: t.created_at, reverse=True)
        if limit == 0:
            return tasks
        return tasks[offset:offset + limit]

    def get_task(self, task_id: str) -> ExtractionTask | None:
        self._ensure_loaded()
        return self._tasks.get(task_id)

    def create_task(self, task: ExtractionTask) -> ExtractionTask:
        self._ensure_loaded()
        if not task.id:
            task.id = _hash_id(task.name + _now())
        task.created_at = task.created_at or _now()
        with self._lock:
            self._tasks[task.id] = task
            self._persist_tasks()
        return task

    def update_task(self, task_id: str, data: dict) -> ExtractionTask | None:
        self._ensure_loaded()
        t = self._tasks.get(task_id)
        if not t:
            return None
        with self._lock:
            for k, v in data.items():
                if hasattr(t, k) and not k.startswith("_"):
                    setattr(t, k, v)
            self._persist_tasks()
        return t

    def delete_task(self, task_id: str) -> bool:
        self._ensure_loaded()
        if task_id not in self._tasks:
            return False
        with self._lock:
            del self._tasks[task_id]
            self._persist_tasks()
        # 清理结果文件
        result_path = self._results_dir / f"{task_id}.json"
        if result_path.exists():
            try:
                result_path.unlink()
            except Exception:
                pass
        # 级联删除审核记录
        try:
            from ..review.store import get_review_store
            rs = get_review_store(self._tenant_id)
            n = rs.delete_records_by_task(task_id)
            if n > 0:
                logger.info(f"[级联] 删除任务 {task_id[:8]} 的审核记录 {n} 条")
        except Exception as e:
            logger.warning(f"[级联] 清理审核记录失败: {e}")
        return True

    def _persist_tasks(self) -> None:
        """持久化所有任务元数据。"""
        data = []
        for t in self._tasks.values():
            data.append({
                "id": t.id, "name": t.name,
                "config_id": t.config_id, "model_id": t.model_id,
                "source": t.source, "exec_settings": t.exec_settings,
                "status": t.status,
                "total_count": t.total_count,
                "success_count": t.success_count,
                "failed_count": t.failed_count,
                "pending_count": t.pending_count,
                "progress_pct": t.progress_pct,
                "started_at": t.started_at,
                "finished_at": t.finished_at,
                "total_duration_ms": t.total_duration_ms,
                "avg_duration_ms": t.avg_duration_ms,
                "model_avg_ms": t.model_avg_ms,
                "error": t.error,
                "logs": t.logs[-500:],
                "failure_items": t.failure_items[-100:],
                "cursor": t.cursor,
                "schedule_history": t.schedule_history[-50:],
                "created_at": t.created_at,
                "created_by": t.created_by,
                "actual_concurrency": t.actual_concurrency,
            })
        self._save_json(self._tasks_path, data)

    # ═══════════════════════════════════════════════════════════
    # 结果管理
    # ═══════════════════════════════════════════════════════════

    def get_results(self, task_id: str, status: str = "",
                    offset: int = 0, limit: int = 50) -> list[dict]:
        """获取任务结果列表（分页）。"""
        path = self._results_dir / f"{task_id}.json"
        if not path.exists():
            return []
        try:
            results = json.loads(path.read_text())
            if status:
                results = [r for r in results if r.get("status") == status]
            results.sort(key=lambda r: r.get("index", 0))
            return results[offset:offset + limit]
        except Exception:
            return []

    def get_result(self, task_id: str, result_id: str) -> dict | None:
        path = self._results_dir / f"{task_id}.json"
        if not path.exists():
            return None
        try:
            results = json.loads(path.read_text())
            for r in results:
                if r.get("id") == result_id:
                    return r
        except Exception:
            pass
        return None

    def save_results(self, task_id: str, results: list[dict]) -> None:
        """全量保存任务结果。"""
        path = self._results_dir / f"{task_id}.json"
        self._save_json(path, results)

    def append_result(self, task_id: str, result: dict) -> None:
        """追加一条结果（流式写入，减少锁竞争）。"""
        path = self._results_dir / f"{task_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            try:
                existing = json.loads(path.read_text()) if path.exists() else []
            except Exception:
                existing = []
            existing.append(result)
            atomic_write_json(path, existing)

    def update_result(self, task_id: str, result_id: str, data: dict) -> bool:
        """更新单条结果。"""
        path = self._results_dir / f"{task_id}.json"
        if not path.exists():
            return False
        with self._lock:
            try:
                results = json.loads(path.read_text())
            except Exception:
                return False
            for r in results:
                if r.get("id") == result_id:
                    r.update(data)
                    atomic_write_json(path, results)
                    return True
        return False

    def get_result_stats(self, task_id: str) -> dict:
        """结果统计。"""
        path = self._results_dir / f"{task_id}.json"
        if not path.exists():
            return {"total": 0, "success": 0, "failed": 0, "pending_review": 0}
        try:
            results = json.loads(path.read_text())
        except Exception:
            return {"total": 0, "success": 0, "failed": 0, "pending_review": 0}
        return {
            "total": len(results),
            "success": sum(1 for r in results if r.get("status") == "success"),
            "failed": sum(1 for r in results if r.get("status") == "failed"),
            "pending_review": sum(1 for r in results if r.get("status") == "pending_review"),
        }


# ── 全局单例 ──

_store: ExtractionStore | None = None
_lock = threading.Lock()


def get_extraction_store(tenant_id: str = "default") -> ExtractionStore:
    global _store
    if _store is None:
        with _lock:
            if _store is None:
                _store = ExtractionStore(tenant_id=tenant_id)
    return _store
