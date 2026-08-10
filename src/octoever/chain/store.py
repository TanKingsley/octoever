"""
任务链持久化存储 —— ChainStore（独立于 ExtractionStore）。

文件结构:
  data/{tenant_id}/
    chain_tasks.json         # 链任务元数据
    chain_policies.json      # DAG 策略（从 schedule_policies.json 迁出）
    chain_results/           # 链任务结果（按 task_id 分文件）
      {task_id}.json
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time as _time
from dataclasses import dataclass, field
from pathlib import Path

from ..config import settings
from ..utils.atomic_write import atomic_write_json

logger = logging.getLogger(__name__)

# ── 数据模型 ──


@dataclass
class ChainTask:
    """任务链任务（字段与 ExtractionTask 对齐，显式 task_type="chain"）。"""

    id: str = ""
    name: str = ""
    config_id: str = ""       # 默认提取配置（Start 节点无自定义时回退）
    model_id: str = ""        # 默认模型
    source: dict = field(default_factory=dict)  # 数据源
    exec_settings: dict = field(default_factory=dict)  # 含 policy_id, dag_snapshot 等

    # ── 运行时状态 ──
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

    # ── 任务链专属 ──
    policy_id: str = ""  # 绑定的 DAG 策略 ID

    # ── 调度 ──
    schedule_history: list[dict] = field(default_factory=list)

    # ── 元信息 ──
    created_at: str = ""
    created_by: str = ""
    actual_concurrency: int = 0


@dataclass
class DAGPolicy:
    """DAG 编排策略（原 SchedulePolicy 的 task_chain 类型）。"""

    id: str = ""
    name: str = ""
    enabled: bool = True

    policy_type: str = "task_chain"
    scope_type: str = "all"
    scope_ids: list[str] = field(default_factory=list)

    config: dict = field(default_factory=dict)  # 含 dag_nodes, dag_edges 等

    sort_order: int = 0
    version: int = 1
    created_at: str = ""
    updated_at: str = ""


# ── 工具函数 ──


def _hash_id(text: str) -> str:
    return hashlib.md5(text.strip().encode()).hexdigest()[:12]


def _now() -> str:
    return _time.strftime("%Y-%m-%d %H:%M:%S")


# ═══════════════════════════════════════════════════════════
# ChainStore
# ═══════════════════════════════════════════════════════════


class ChainStore:
    """任务链独立存储（JSON 文件持久化 + 线程安全）。"""

    def __init__(self, tenant_id: str = "default"):
        base = Path(settings.project_root) / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._tasks_path = base / "chain_tasks.json"
        self._policies_path = base / "chain_policies.json"
        self._results_dir = base / "chain_results"
        self._results_dir.mkdir(parents=True, exist_ok=True)

        self._tasks: dict[str, ChainTask] = {}
        self._policies: dict[str, DAGPolicy] = {}
        self._lock = threading.Lock()
        self._loaded = False

        self._tenant_id = tenant_id

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            for path, container, cls in [
                (self._tasks_path, self._tasks, ChainTask),
                (self._policies_path, self._policies, DAGPolicy),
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
    # 链任务 CRUD
    # ═══════════════════════════════════════════════════════════

    def list_tasks(self, status: str = "", search: str = "",
                   policy_id: str = "", days: int = 90,
                   offset: int = 0, limit: int = 50) -> list[ChainTask]:
        self._ensure_loaded()
        tasks = list(self._tasks.values())
        now_ts = _time.time()
        cutoff = now_ts - days * 86400

        if status:
            tasks = [t for t in tasks if t.status == status]
        if policy_id:
            tasks = [t for t in tasks if t.policy_id == policy_id]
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

    def get_task(self, task_id: str) -> ChainTask | None:
        self._ensure_loaded()
        return self._tasks.get(task_id)

    def create_task(self, task: ChainTask) -> ChainTask:
        self._ensure_loaded()
        if not task.id:
            task.id = _hash_id(task.name + _now())
        task.created_at = task.created_at or _now()
        with self._lock:
            self._tasks[task.id] = task
            self._persist_tasks()
        return task

    def update_task(self, task_id: str, data: dict) -> ChainTask | None:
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
                logger.info(f"[ChainStore] 级联删除审核记录 {n} 条 (task={task_id[:8]})")
        except Exception as e:
            logger.warning(f"[ChainStore] 级联清理审核记录失败: {e}")
        return True

    def _persist_tasks(self) -> None:
        """持久化所有链任务元数据。"""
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
                "policy_id": t.policy_id,
                "schedule_history": t.schedule_history[-50:],
                "created_at": t.created_at,
                "created_by": t.created_by,
                "actual_concurrency": t.actual_concurrency,
            })
        self._save_json(self._tasks_path, data)

    # ═══════════════════════════════════════════════════════════
    # DAG 策略 CRUD
    # ═══════════════════════════════════════════════════════════

    def list_policies(self) -> list[DAGPolicy]:
        self._ensure_loaded()
        return sorted(self._policies.values(), key=lambda p: p.sort_order)

    def get_policy(self, pid: str) -> DAGPolicy | None:
        self._ensure_loaded()
        return self._policies.get(pid)

    def create_policy(self, p: DAGPolicy) -> DAGPolicy:
        self._ensure_loaded()
        if not p.id:
            p.id = _hash_id(p.name + _now())
        p.created_at = p.created_at or _now()
        p.updated_at = _now()
        p.policy_type = "task_chain"
        with self._lock:
            self._policies[p.id] = p
            self._persist_policies()
        return p

    def update_policy(self, pid: str, data: dict) -> DAGPolicy | None:
        self._ensure_loaded()
        p = self._policies.get(pid)
        if not p:
            return None
        allowed = {"name", "enabled", "scope_type", "scope_ids", "config",
                   "sort_order", "version"}
        for k, v in data.items():
            if k in allowed:
                setattr(p, k, v)
        p.updated_at = _now()
        with self._lock:
            self._persist_policies()
        return p

    def delete_policy(self, pid: str) -> bool:
        self._ensure_loaded()
        if pid not in self._policies:
            return False
        with self._lock:
            del self._policies[pid]
            self._persist_policies()
        return True

    def _persist_policies(self) -> None:
        data = []
        for p in self._policies.values():
            data.append({
                "id": p.id, "name": p.name, "enabled": p.enabled,
                "policy_type": p.policy_type, "scope_type": p.scope_type,
                "scope_ids": p.scope_ids, "config": p.config,
                "sort_order": p.sort_order, "version": p.version,
                "created_at": p.created_at, "updated_at": p.updated_at,
            })
        self._save_json(self._policies_path, data)

    # ═══════════════════════════════════════════════════════════
    # 结果管理
    # ═══════════════════════════════════════════════════════════

    def get_results(self, task_id: str, status: str = "",
                    offset: int = 0, limit: int = 50) -> list[dict]:
        """获取链任务结果列表（分页）。"""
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
        """全量保存链任务结果。"""
        path = self._results_dir / f"{task_id}.json"
        with self._lock:
            self._save_json(path, results)

    def append_result(self, task_id: str, result: dict) -> None:
        """追加一条结果（流式写入）。"""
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

    # ═══════════════════════════════════════════════════════════
    # 统计
    # ═══════════════════════════════════════════════════════════

    def stats(self) -> dict:
        """链任务数量统计。"""
        self._ensure_loaded()
        tasks = list(self._tasks.values())
        total = len(tasks)
        success = sum(1 for t in tasks if t.status == "completed")
        failed = sum(1 for t in tasks if t.status == "failed")
        running = sum(1 for t in tasks if t.status == "running")
        partial = sum(1 for t in tasks if t.status == "partial")
        return {
            "total": total, "success": success, "failed": failed,
            "running": running, "partial": partial,
            "total_processed": sum(t.success_count + t.failed_count for t in tasks),
        }


# ── 全局单例 ──

_stores: dict[str, ChainStore] = {}
_store_lock = threading.Lock()


def get_chain_store(tenant_id: str = "default") -> ChainStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ChainStore(tenant_id)
        return _stores[tenant_id]
