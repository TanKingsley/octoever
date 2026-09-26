"""
任务链持久化存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time as _time
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)

# ── 常量 ──

#: `PUT /api/v1/chains/{task_id}` 的**外部可改面**（白名单，不是黑名单）。
#:
#: 🔴 **为什么 `status` 不在里面**：它是**状态机**，不是用户字段。放它进来 = 允许把一条
#: 已终结的链改回 `pending`，而 `claim_task`（本文件）的乐观锁前提正是
#: `WHERE status IN ('pending','paused','failed','partial')`
#: ⇒ **已终结的任务链可以被重跑**（整条 DAG 重跑一遍 = N 倍 LLM token）。
#: `id` / `tenant_id` 同理能改写（查询按旧租户过滤、写时改新值 = 把链迁到别的租户），
#: 而 `cursor` 是**增量续跑位置** —— 改它 = 重抽或漏抽，且两种都不报错。
#: 链的状态只该由引擎（`engine._update_status`）与三个控制端点改写。
#:
#: 取值来自**实测的外部调用面**：本仓前端（`frontend-extraction` 的 `DagView.vue` /
#: `App.vue`）对这两个端点**零调用方** —— 只调 `GET /chains/{id}`、`DELETE /chains/{id}`、
#: `POST /chains/{id}/{action}` 与 `GET /chains/{id}/results`。⇒ 白名单按「与提取侧同构的
#: 最小集」收，而不是按前端需求收（没有需求可依据）。
#: 将来要给外部开新的可改字段，**在这里加一个键并补一条用例**，⛔ 别放宽成黑名单。
#:
#: ⚠️ 白名单**只在路由层生效**（`update_task(..., allowed_fields=CHAIN_TASK_EDITABLE_FIELDS)`）：
#: 同一方法的内部调用者（`routes_chains.py` 建任务后回写 `total_count`/`pending_count`、
#: 引擎与调度器写 `status`/`progress_pct`/`cursor`/`schedule_history` 等十余个字段）
#: **正当需要**写这些键，把白名单写死在 store 的默认值里 = 打断内部调用（且是**静默**的）；
#: 写成宽名单 = 洞没堵上。
CHAIN_TASK_EDITABLE_FIELDS = frozenset({"name", "exec_settings"})

#: `POST /api/v1/chains/{task_id}/results/{result_id}` 的**外部可改面**。
#:
#: 🔴 **`status` 在这里是正当要写的**（与 `CHAIN_TASK_EDITABLE_FIELDS` 相反）：这个端点的
#: 语义是「人工修正单条结果」—— 修正完要把该条标成 `success`，否则它在结果列表里
#: 永远显示为失败/待处理。⇒ 它是**单条结果**的状态，不是任务的状态机
#: （后者才是重跑的入口，见上一个常量）。
#: `id` / `task_id` / `tenant_id` 照样必须在名单外 —— 它们能改写主键与归属。
#:
#: ⚠️ 链结果与提取结果**是同一张表** `ExtractionResult`（`task_type` 区分）
#: ⇒ 这里的取值与 `extraction/store.py::RESULT_EDITABLE_FIELDS` 保持逐字一致是有意的。
CHAIN_RESULT_EDITABLE_FIELDS = frozenset({"extracted", "raw_response", "status", "saved_to_db"})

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
# JSON backend
# ═══════════════════════════════════════════════════════════


class ChainStore:
    """任务链存储（MySQL octoever_meta）。

    2 张主表：chain_tasks / dag_policies。
    结果写入 extraction_results 表（task_type="chain"）。
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id

        self._tasks: dict[str, ChainTask] = {}
        self._policies: dict[str, DAGPolicy] = {}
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
        from ..models.chain import ChainTask as CT, DAGPolicy as DP

        session = get_meta_session()
        try:
            task_rows = session.query(CT).filter(
                CT.tenant_id == self._tenant_id,
            ).all()
            self._tasks = {}
            for r in task_rows:
                self._tasks[r.id] = ChainTask(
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
                    policy_id=r.policy_id or "",
                    schedule_history=r.schedule_history if r.schedule_history else [],
                    created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    created_by=r.created_by or "",
                    actual_concurrency=r.actual_concurrency or 0,
                )

            pol_rows = session.query(DP).filter(
                DP.tenant_id == self._tenant_id,
            ).all()
            self._policies = {}
            for r in pol_rows:
                self._policies[r.id] = DAGPolicy(
                    id=r.id, name=r.name or "", enabled=bool(r.enabled),
                    policy_type=r.policy_type or "task_chain",
                    scope_type=r.scope_type or "all",
                    scope_ids=r.scope_ids if r.scope_ids else [],
                    config=r.config if r.config else {},
                    sort_order=r.sort_order or 0, version=r.version or 1,
                    created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    updated_at=r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
                )
        finally:
            session.close()

    # ── 链任务 CRUD ──

    def list_tasks(self, status: str = "", search: str = "",
                   policy_id: str = "", days: int = 90,
                   offset: int = 0, limit: int = 50) -> list[ChainTask]:
        from ..models.base import get_meta_session
        from ..models.chain import ChainTask as CT

        self._ensure_loaded()
        cutoff = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(_time.time() - days * 86400))

        session = get_meta_session()
        try:
            q = session.query(CT).filter(
                CT.tenant_id == self._tenant_id,
                CT.created_at >= cutoff,
            )
            if status:
                q = q.filter(CT.status == status)
            if policy_id:
                q = q.filter(CT.policy_id == policy_id)
            if search:
                q = q.filter(CT.name.like(f"%{search}%"))
            rows = q.order_by(CT.created_at.desc()).offset(offset).limit(limit).all() if limit > 0 else q.order_by(CT.created_at.desc()).all()
            return [ChainTask(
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
                policy_id=r.policy_id or "",
                schedule_history=r.schedule_history[-50:] if r.schedule_history else [],
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                created_by=r.created_by or "",
                actual_concurrency=r.actual_concurrency or 0,
            ) for r in rows]
        finally:
            session.close()

    def get_task(self, task_id: str) -> ChainTask | None:
        self._ensure_loaded()
        return self._tasks.get(task_id)

    def create_task(self, task: ChainTask) -> ChainTask:
        from ..models.base import get_meta_session
        from ..models.chain import ChainTask as CT

        self._ensure_loaded()
        if not task.id:
            task.id = _hash_id(task.name + _now())
        task.created_at = task.created_at or _now()

        session = get_meta_session()
        try:
            row = CT(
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
                policy_id=task.policy_id,
                schedule_history=task.schedule_history,
                actual_concurrency=task.actual_concurrency,
                created_at=task.created_at, created_by=task.created_by,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._tasks[task.id] = task
        return task

    def update_task(self, task_id: str, data: dict,
                    allowed_fields: Collection[str] | None = None) -> ChainTask | None:
        """按 `data` 更新任务行 + 内存副本（与 `ExtractionStore.update_task` 同构）。

        🔴 `allowed_fields`：**外部调用方必须传** `CHAIN_TASK_EDITABLE_FIELDS`（见那个常量
        的注释 —— 为什么 `status` / `tenant_id` / `cursor` 必须在名单外）。
        `None` = 不限制 ⇒ **只有内部调用者可以用**（`routes_chains.py` 建任务后回写
        计数、引擎 / 调度器写 status/progress/cursor/schedule_history 等），
        它们正当需要写十余个字段。
        ⚠️ 这里的两处循环（ORM 行 + 内存副本 `self._tasks`）**必须用同一份判据** ——
        只改一处会让「库里改了、界面还是旧的」（或反过来），且**不报错**。
        """
        from ..models.base import get_meta_session
        from ..models.chain import ChainTask as CT

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(CT).filter(
                CT.id == task_id,
                CT.tenant_id == self._tenant_id,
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
        """原子认领链任务执行权（跨进程乐观锁，同 ExtractionStore.claim_task）。"""
        from ..models.base import get_meta_session
        from ..models.chain import ChainTask as CT

        self._ensure_loaded()
        session = get_meta_session()
        try:
            n = session.query(CT).filter(
                CT.id == task_id,
                CT.tenant_id == self._tenant_id,
                CT.status.in_(("pending", "paused", "failed", "partial")),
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
        from ..models.chain import ChainTask as CT
        from ..models.extraction import ExtractionResult as ER

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(CT).filter(
                CT.id == task_id,
                CT.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            session.delete(row)
            # Delete results from extraction_results (task_type="chain")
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

    # ── DAG 策略 CRUD ──

    def list_policies(self) -> list[DAGPolicy]:
        self._ensure_loaded()
        return sorted(self._policies.values(), key=lambda p: p.sort_order)

    def get_policy(self, pid: str) -> DAGPolicy | None:
        self._ensure_loaded()
        return self._policies.get(pid)

    def create_policy(self, p: DAGPolicy) -> DAGPolicy:
        from ..models.base import get_meta_session
        from ..models.chain import DAGPolicy as DP

        self._ensure_loaded()
        if not p.id:
            p.id = _hash_id(p.name + _now())
        p.created_at = p.created_at or _now()
        p.updated_at = _now()
        p.policy_type = "task_chain"

        session = get_meta_session()
        try:
            row = DP(
                id=p.id, tenant_id=self._tenant_id, name=p.name,
                enabled=p.enabled, policy_type=p.policy_type,
                scope_type=p.scope_type, scope_ids=p.scope_ids,
                config=p.config, sort_order=p.sort_order,
                version=p.version, created_at=p.created_at, updated_at=p.updated_at,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._policies[p.id] = p
        return p

    def update_policy(self, pid: str, data: dict) -> DAGPolicy | None:
        from ..models.base import get_meta_session
        from ..models.chain import DAGPolicy as DP

        self._ensure_loaded()
        allowed = {"name", "enabled", "scope_type", "scope_ids", "config",
                   "sort_order", "version"}

        session = get_meta_session()
        try:
            row = session.query(DP).filter(
                DP.id == pid,
                DP.tenant_id == self._tenant_id,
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
            p = self._policies.get(pid)
            if p:
                for k, v in data.items():
                    if k in allowed:
                        setattr(p, k, v)
                p.updated_at = _now()
                return p
        return None

    def delete_policy(self, pid: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.chain import DAGPolicy as DP

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(DP).filter(
                DP.id == pid,
                DP.tenant_id == self._tenant_id,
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
            if pid in self._policies:
                del self._policies[pid]
                return True
        return False

    # ── 结果管理（使用 extraction_results 表，task_type="chain"）──

    def get_results(self, task_id: str, status: str = "",
                    offset: int = 0, limit: int = 50) -> list[dict]:
        from ..models.base import get_meta_session
        from ..models.extraction import ExtractionResult as ER

        session = get_meta_session()
        try:
            q = session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "chain",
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
            # Delete existing, re-insert
            session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "chain",
            ).delete()
            for r in results:
                row = ER(
                    id=r.get("id", _hash_id(task_id + str(r.get("index", 0)) + _now())),
                    tenant_id=self._tenant_id, task_id=task_id,
                    task_type="chain",
                    index=r.get("index", 0),
                    source_ref=r.get("source_ref", ""),
                    source_content=r.get("source_content", ""),
                    extracted=r.get("extracted", {}),
                    confidence=r.get("confidence", {}),
                    raw_response=r.get("raw_response", ""),
                    status=r.get("status", "success"),
                    error=r.get("error", ""),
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
                task_type="chain",
                index=result.get("index", 0),
                source_ref=result.get("source_ref", ""),
                source_content=result.get("source_content", ""),
                extracted=result.get("extracted", {}),
                confidence=result.get("confidence", {}),
                raw_response=result.get("raw_response", ""),
                status=result.get("status", "success"),
                error=result.get("error", ""),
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
        """按 `data` 更新单条结果（与 `ExtractionStore.update_result` 同构）。

        🔴 `allowed_fields`：**外部调用方必须传** `CHAIN_RESULT_EDITABLE_FIELDS`（见该常量）。
        `None` = 不限制 ⇒ 只给内部调用者（引擎重跑回写整个结果 dict、落库标记等）。
        ⚠️ 这里操作的 `ExtractionResult` 与提取共用同一张表 ⇒ 白名单必须堵住
        `id` / `task_id` / `tenant_id`（改写主键与归属）。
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
        from sqlalchemy import func

        session = get_meta_session()
        try:
            total = session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "chain",
            ).count()
            success = session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "chain",
                ER.status == "success",
            ).count()
            failed = session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "chain",
                ER.status == "failed",
            ).count()
            pending_review = session.query(ER).filter(
                ER.task_id == task_id,
                ER.tenant_id == self._tenant_id,
                ER.task_type == "chain",
                ER.status == "pending_review",
            ).count()
            return {"total": total, "success": success, "failed": failed, "pending_review": pending_review}
        finally:
            session.close()

    # ── 统计 ──

    def stats(self) -> dict:
        from ..models.base import get_meta_session
        from ..models.chain import ChainTask as CT

        self._ensure_loaded()
        session = get_meta_session()
        try:
            total = session.query(CT).filter(CT.tenant_id == self._tenant_id).count()
            success = session.query(CT).filter(CT.tenant_id == self._tenant_id, CT.status == "completed").count()
            failed = session.query(CT).filter(CT.tenant_id == self._tenant_id, CT.status == "failed").count()
            running = session.query(CT).filter(CT.tenant_id == self._tenant_id, CT.status == "running").count()
            partial = session.query(CT).filter(CT.tenant_id == self._tenant_id, CT.status == "partial").count()
            return {
                "total": total, "success": success, "failed": failed,
                "running": running, "partial": partial,
                "total_processed": 0,
            }
        finally:
            session.close()


# ── 全局单例 ──

_stores: dict[str, ChainStore] = {}
_store_lock = threading.Lock()


def get_chain_store(tenant_id: str = "default") -> ChainStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ChainStore(tenant_id)
        return _stores[tenant_id]
