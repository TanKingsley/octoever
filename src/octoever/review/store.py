"""
审核管理 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import hashlib
import json
import threading
import time as _time
from dataclasses import dataclass, field
from pathlib import Path
from ..config import settings


def _hash_id(text: str) -> str:
    return hashlib.md5(text.strip().encode()).hexdigest()[:12]


def _now() -> str:
    return _time.strftime("%Y-%m-%d %H:%M:%S")


# ═══════════════════════════════════════════════════════════
# 数据模型
# ═══════════════════════════════════════════════════════════


@dataclass
class ReviewRule:
    """审核规则。"""

    id: str = ""
    name: str = ""              # 规则名称
    enabled: bool = True

    # ── 适用配置 ──
    config_ids: list[str] = field(default_factory=list)  # ["all"] 或具体ID列表

    # ── 审核模式 ──
    audit_mode: str = "single"  # single | joint | any

    # ── 触发条件 ──
    trigger_mode: str = "any"   # any | all | none
    conditions: list[dict] = field(default_factory=list)

    # ── 审核人 ──
    primary_auditor: str = ""   # 主审核人 username
    backup_auditors: list[str] = field(default_factory=list)

    # ── 超时 ──
    audit_timeout: int = 24     # 审核时限（小时）
    timeout_action: str = "auto_pass"  # auto_pass | transfer | keep
    joint_timeout: int = 48     # 会签超时（小时）
    batch_limit: int = 50       # 批量审核上限

    # ── 转派 ──
    allow_transfer: bool = True
    transfer_targets: list[str] = field(default_factory=list)

    sort_order: int = 0
    created_at: str = ""
    updated_at: str = ""


@dataclass
class ReviewAuditor:
    """审核员配置。"""

    id: str = ""
    username: str = ""          # 用户 username
    config_types: list[str] = field(default_factory=list)  # 负责配置类型
    daily_limit: int = 200      # 日审核上限
    priority: str = "high"      # high | medium | low
    status: str = "online"      # online | offline
    current_pending: int = 0    # 当前待审数（运行时）
    today_reviewed: int = 0     # 今日已审（运行时）
    avg_duration_sec: float = 0.0  # 平均耗时秒（运行时）
    created_at: str = ""
    updated_at: str = ""


@dataclass
class ReviewRecord:
    """审核记录。"""

    id: str = ""
    task_id: str = ""
    result_id: str = ""
    rule_id: str = ""
    auditor_username: str = ""   # 审核人
    original_auditor: str = ""   # 原审核人（转派时记录）
    status: str = "pending"      # pending | approved | rejected | auto_passed | corrected
    action: str = ""             # approve | approve_correct | reject
    reject_reason: str = ""
    corrections: dict = field(default_factory=dict)
    need_recheck: bool = True
    locked_by: str = ""          # 锁定者 username
    locked_at: str = ""          # 锁定时间
    recheck_status: str = ""
    audit_duration_sec: float = 0.0
    created_at: str = ""
    completed_at: str = ""


@dataclass
class ReviewLog:
    """审核操作日志。"""

    id: str = ""
    username: str = ""
    action: str = ""            # create_rule / edit_rule / delete_rule / approve / reject / transfer / timeout / import
    target: str = ""            # 操作对象
    detail: str = ""            # 变更摘要
    created_at: str = ""


# ═══════════════════════════════════════════════════════════
# JSON backend
# ═══════════════════════════════════════════════════════════

class ReviewStore:
    """审核数据持久化存储（MySQL octoever_meta）。

    4 张表：review_rules / review_auditors / review_records / review_logs。
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id

        self._rules: dict[str, ReviewRule] = {}
        self._auditors: dict[str, ReviewAuditor] = {}
        self._records: list[ReviewRecord] = []
        self._logs: list[ReviewLog] = []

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
        from ..models.review import (
            ReviewRule as RR,
            ReviewAuditor as RA,
            ReviewRecord as RRec,
            ReviewLog as RL,
        )

        session = get_meta_session()
        try:
            # Load rules
            rule_rows = session.query(RR).filter(
                RR.tenant_id == self._tenant_id,
            ).all()
            self._rules = {}
            for r in rule_rows:
                self._rules[r.id] = ReviewRule(
                    id=r.id, name=r.name or "", enabled=bool(r.enabled),
                    config_ids=r.config_ids if r.config_ids else [],
                    audit_mode=r.audit_mode or "single",
                    trigger_mode=r.trigger_mode or "any",
                    conditions=r.conditions if r.conditions else [],
                    primary_auditor=r.primary_auditor or "",
                    backup_auditors=r.backup_auditors if r.backup_auditors else [],
                    audit_timeout=r.audit_timeout or 24,
                    timeout_action=r.timeout_action or "auto_pass",
                    joint_timeout=r.joint_timeout or 48,
                    batch_limit=r.batch_limit or 50,
                    allow_transfer=bool(r.allow_transfer),
                    transfer_targets=r.transfer_targets if r.transfer_targets else [],
                    sort_order=r.sort_order or 0,
                    created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    updated_at=r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
                )

            # Load auditors
            auditor_rows = session.query(RA).filter(
                RA.tenant_id == self._tenant_id,
            ).all()
            self._auditors = {}
            for r in auditor_rows:
                self._auditors[r.id] = ReviewAuditor(
                    id=r.id, username=r.username or "",
                    config_types=r.config_types if r.config_types else [],
                    daily_limit=r.daily_limit or 200,
                    priority=r.priority or "high",
                    status=r.status or "online",
                    current_pending=r.current_pending or 0,
                    today_reviewed=r.today_reviewed or 0,
                    avg_duration_sec=r.avg_duration_sec or 0.0,
                    created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    updated_at=r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
                )

            # Load records (recent 10000)
            rec_rows = session.query(RRec).filter(
                RRec.tenant_id == self._tenant_id,
            ).order_by(RRec.created_at.desc()).limit(10000).all()
            self._records = [ReviewRecord(
                id=r.id, task_id=r.task_id or "", result_id=r.result_id or "",
                rule_id=r.rule_id or "", auditor_username=r.auditor_username or "",
                original_auditor=r.original_auditor or "",
                status=r.status or "pending", action=r.action or "",
                reject_reason=r.reject_reason or "",
                corrections=r.corrections if r.corrections else {},
                need_recheck=bool(r.need_recheck),
                locked_by=r.locked_by or "",
                locked_at=r.locked_at.strftime("%Y-%m-%d %H:%M:%S") if r.locked_at else "",
                recheck_status=r.recheck_status or "",
                audit_duration_sec=r.audit_duration_sec or 0.0,
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                completed_at=r.completed_at.strftime("%Y-%m-%d %H:%M:%S") if r.completed_at else "",
            ) for r in rec_rows]

            # Load logs (recent 2000)
            log_rows = session.query(RL).filter(
                RL.tenant_id == self._tenant_id,
            ).order_by(RL.created_at.desc()).limit(2000).all()
            self._logs = [ReviewLog(
                id=r.id, username=r.username or "", action=r.action or "",
                target=r.target or "", detail=r.detail or "",
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            ) for r in log_rows]
        finally:
            session.close()

    # ── 规则 CRUD ──

    def list_rules(self) -> list[ReviewRule]:
        self._ensure_loaded()
        return sorted(self._rules.values(), key=lambda r: r.sort_order)

    def get_rule(self, rule_id: str) -> ReviewRule | None:
        self._ensure_loaded()
        return self._rules.get(rule_id)

    def create_rule(self, r: ReviewRule) -> ReviewRule:
        from ..models.base import get_meta_session
        from ..models.review import ReviewRule as RR

        self._ensure_loaded()
        if not r.id:
            r.id = _hash_id(r.name + _now())
        r.created_at = r.created_at or _now()
        r.updated_at = _now()

        session = get_meta_session()
        try:
            row = RR(
                id=r.id, tenant_id=self._tenant_id, name=r.name,
                enabled=r.enabled, config_ids=r.config_ids,
                audit_mode=r.audit_mode, trigger_mode=r.trigger_mode,
                conditions=r.conditions, primary_auditor=r.primary_auditor,
                backup_auditors=r.backup_auditors,
                audit_timeout=r.audit_timeout, timeout_action=r.timeout_action,
                joint_timeout=r.joint_timeout, batch_limit=r.batch_limit,
                allow_transfer=r.allow_transfer, transfer_targets=r.transfer_targets,
                sort_order=r.sort_order, created_at=r.created_at, updated_at=r.updated_at,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._rules[r.id] = r
        return r

    def update_rule(self, rule_id: str, data: dict) -> ReviewRule | None:
        from ..models.base import get_meta_session
        from ..models.review import ReviewRule as RR

        self._ensure_loaded()
        allowed = {"name", "enabled", "config_ids", "audit_mode", "trigger_mode", "conditions",
                   "primary_auditor", "backup_auditors", "audit_timeout", "timeout_action",
                   "joint_timeout", "batch_limit", "allow_transfer", "transfer_targets", "sort_order"}

        session = get_meta_session()
        try:
            row = session.query(RR).filter(
                RR.id == rule_id,
                RR.tenant_id == self._tenant_id,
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
            r = self._rules.get(rule_id)
            if r:
                for k, v in data.items():
                    if k in allowed:
                        setattr(r, k, v)
                r.updated_at = _now()
                return r
        return None

    def delete_record(self, record_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.review import ReviewRecord as RRec

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(RRec).filter(
                RRec.id == record_id,
                RRec.tenant_id == self._tenant_id,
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
            before = len(self._records)
            self._records = [r for r in self._records if r.id != record_id]
            return len(self._records) < before

    def delete_records_by_task(self, task_id: str) -> int:
        from ..models.base import get_meta_session
        from ..models.review import ReviewRecord as RRec

        self._ensure_loaded()
        session = get_meta_session()
        try:
            count = session.query(RRec).filter(
                RRec.task_id == task_id,
                RRec.tenant_id == self._tenant_id,
            ).delete()
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            before = len(self._records)
            self._records = [r for r in self._records if r.task_id != task_id]
            return before - len(self._records)

    def delete_rule(self, rule_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.review import ReviewRule as RR

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(RR).filter(
                RR.id == rule_id,
                RR.tenant_id == self._tenant_id,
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
            if rule_id in self._rules:
                del self._rules[rule_id]
                return True
        return False

    # ── 审核员 CRUD ──

    def list_auditors(self) -> list[ReviewAuditor]:
        self._ensure_loaded()
        return list(self._auditors.values())

    def create_auditor(self, a: ReviewAuditor) -> ReviewAuditor:
        from ..models.base import get_meta_session
        from ..models.review import ReviewAuditor as RA

        self._ensure_loaded()
        if not a.id:
            a.id = _hash_id(a.username + _now())
        a.created_at = a.created_at or _now()
        a.updated_at = _now()

        session = get_meta_session()
        try:
            row = RA(
                id=a.id, tenant_id=self._tenant_id, username=a.username,
                config_types=a.config_types, daily_limit=a.daily_limit,
                priority=a.priority, status=a.status,
                current_pending=a.current_pending, today_reviewed=a.today_reviewed,
                avg_duration_sec=a.avg_duration_sec,
                created_at=a.created_at, updated_at=a.updated_at,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._auditors[a.id] = a
        return a

    def update_auditor(self, auditor_id: str, data: dict) -> ReviewAuditor | None:
        from ..models.base import get_meta_session
        from ..models.review import ReviewAuditor as RA

        self._ensure_loaded()
        allowed = {"username", "config_types", "daily_limit", "priority", "status",
                   "current_pending", "today_reviewed", "avg_duration_sec"}

        session = get_meta_session()
        try:
            row = session.query(RA).filter(
                RA.id == auditor_id,
                RA.tenant_id == self._tenant_id,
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
            a = self._auditors.get(auditor_id)
            if a:
                for k, v in data.items():
                    if k in allowed:
                        setattr(a, k, v)
                a.updated_at = _now()
                return a
        return None

    def delete_auditor(self, auditor_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.review import ReviewAuditor as RA

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(RA).filter(
                RA.id == auditor_id,
                RA.tenant_id == self._tenant_id,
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
            if auditor_id in self._auditors:
                del self._auditors[auditor_id]
                return True
        return False

    # ── 审核记录 ──

    def add_record(self, r: ReviewRecord) -> ReviewRecord:
        from ..models.base import get_meta_session
        from ..models.review import ReviewRecord as RRec

        self._ensure_loaded()
        if not r.id:
            import secrets
            r.id = _hash_id(r.task_id + r.result_id + _now() + secrets.token_hex(4))
        r.created_at = _now()

        session = get_meta_session()
        try:
            row = RRec(
                id=r.id, tenant_id=self._tenant_id, task_id=r.task_id,
                result_id=r.result_id, rule_id=r.rule_id,
                auditor_username=r.auditor_username,
                original_auditor=r.original_auditor,
                status=r.status, action=r.action,
                reject_reason=r.reject_reason, corrections=r.corrections,
                need_recheck=r.need_recheck, locked_by=r.locked_by,
                locked_at=r.locked_at or None,
                recheck_status=r.recheck_status,
                audit_duration_sec=r.audit_duration_sec,
                created_at=r.created_at, completed_at=r.completed_at or None,
            )
            session.add(row)
            session.flush()
            # Enforce 10000 limit
            with session.no_autoflush:
                all_ids = [x[0] for x in session.query(RRec.id).filter(
                    RRec.tenant_id == self._tenant_id,
                ).order_by(RRec.created_at.desc()).all()]
            if len(all_ids) > 10000:
                for old_id in all_ids[10000:]:
                    session.query(RRec).filter(RRec.id == old_id).delete()
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._records.insert(0, r)
            if len(self._records) > 10000:
                self._records = self._records[:10000]
        return r

    def list_records(self, status: str = "", days: int = 30, offset: int = 0, limit: int = 50) -> list[ReviewRecord]:
        from ..models.base import get_meta_session
        from ..models.review import ReviewRecord as RRec

        self._ensure_loaded()
        cutoff = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(_time.time() - days * 86400))

        session = get_meta_session()
        try:
            q = session.query(RRec).filter(
                RRec.tenant_id == self._tenant_id,
                RRec.created_at >= cutoff,
            )
            if status:
                q = q.filter(RRec.status == status)
            rows = q.order_by(RRec.created_at.desc()).offset(offset).limit(limit).all()
            return [ReviewRecord(
                id=r.id, task_id=r.task_id or "", result_id=r.result_id or "",
                rule_id=r.rule_id or "", auditor_username=r.auditor_username or "",
                original_auditor=r.original_auditor or "",
                status=r.status or "pending", action=r.action or "",
                reject_reason=r.reject_reason or "",
                corrections=r.corrections if r.corrections else {},
                need_recheck=bool(r.need_recheck),
                locked_by=r.locked_by or "",
                locked_at=r.locked_at.strftime("%Y-%m-%d %H:%M:%S") if r.locked_at else "",
                recheck_status=r.recheck_status or "",
                audit_duration_sec=r.audit_duration_sec or 0.0,
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                completed_at=r.completed_at.strftime("%Y-%m-%d %H:%M:%S") if r.completed_at else "",
            ) for r in rows]
        finally:
            session.close()

    def get_pending_count(self) -> int:
        from ..models.base import get_meta_session
        from ..models.review import ReviewRecord as RRec

        self._ensure_loaded()
        session = get_meta_session()
        try:
            return session.query(RRec).filter(
                RRec.tenant_id == self._tenant_id,
                RRec.status == "pending",
            ).count()
        finally:
            session.close()

    def get_stats(self) -> dict:
        from ..models.base import get_meta_session
        from ..models.review import ReviewRecord as RRec
        from sqlalchemy import func

        self._ensure_loaded()
        session = get_meta_session()
        try:
            total = session.query(RRec).filter(
                RRec.tenant_id == self._tenant_id,
            ).count()
            if total == 0:
                return {"pending": 0, "today_reviewed": 0, "pass_rate": 0, "avg_duration": 0}

            pending = session.query(RRec).filter(
                RRec.tenant_id == self._tenant_id,
                RRec.status == "pending",
            ).count()

            approved = session.query(RRec).filter(
                RRec.tenant_id == self._tenant_id,
                RRec.status.in_(["approved", "corrected"]),
            ).count()

            today = _time.strftime("%Y-%m-%d")
            today_reviewed = session.query(RRec).filter(
                RRec.tenant_id == self._tenant_id,
                RRec.completed_at >= today,
            ).count()

            avg_dur = session.query(func.avg(RRec.audit_duration_sec)).filter(
                RRec.tenant_id == self._tenant_id,
                RRec.audit_duration_sec > 0,
            ).scalar()

            return {
                "pending": pending,
                "today_reviewed": today_reviewed,
                "pass_rate": round(approved / total * 100, 1),
                "avg_duration": round(avg_dur, 1) if avg_dur else 0,
            }
        finally:
            session.close()

    # ── 操作日志 ──

    def add_log(self, username: str, action: str, target: str, detail: str = "") -> ReviewLog:
        from ..models.base import get_meta_session
        from ..models.review import ReviewLog as RL

        self._ensure_loaded()
        entry = ReviewLog(username=username, action=action, target=target, detail=detail)
        import secrets
        entry.id = _hash_id(entry.username + entry.action + entry.target + _now() + secrets.token_hex(4))
        entry.created_at = _now()

        session = get_meta_session()
        try:
            row = RL(
                id=entry.id, tenant_id=self._tenant_id,
                username=username, action=action,
                target=target, detail=detail,
                created_at=entry.created_at,
            )
            session.add(row)
            session.flush()
            # Enforce 2000 limit
            with session.no_autoflush:
                all_ids = [x[0] for x in session.query(RL.id).filter(
                    RL.tenant_id == self._tenant_id,
                ).order_by(RL.created_at.desc()).all()]
            if len(all_ids) > 2000:
                for old_id in all_ids[2000:]:
                    session.query(RL).filter(RL.id == old_id).delete()
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._logs.insert(0, entry)
            if len(self._logs) > 2000:
                self._logs = self._logs[:2000]
        return entry

    def list_logs(self, days: int = 30, limit: int = 200) -> list[ReviewLog]:
        from ..models.base import get_meta_session
        from ..models.review import ReviewLog as RL

        self._ensure_loaded()
        cutoff = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(_time.time() - days * 86400))

        session = get_meta_session()
        try:
            rows = session.query(RL).filter(
                RL.tenant_id == self._tenant_id,
                RL.created_at >= cutoff,
            ).order_by(RL.created_at.desc()).limit(limit).all()
            return [ReviewLog(
                id=r.id, username=r.username or "", action=r.action or "",
                target=r.target or "", detail=r.detail or "",
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            ) for r in rows]
        finally:
            session.close()


# ── 单例 ──

_stores: dict[str, ReviewStore] = {}
_store_lock = threading.Lock()


def get_review_store(tenant_id: str = "default") -> ReviewStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ReviewStore(tenant_id)
        return _stores[tenant_id]
