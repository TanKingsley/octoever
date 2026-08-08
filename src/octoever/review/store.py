"""审核管理 —— 数据模型与 JSON 持久化。"""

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
    # [{field:"confidence", operator:"<", value:"80"},
    #  {field:"extracted_field", operator:"contains", value:"身份证"}]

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
# 存储层
# ═══════════════════════════════════════════════════════════

class ReviewStore:
    """审核数据持久化存储（JSON 文件）。"""

    def __init__(self, tenant_id: str = "default"):
        base = Path(settings.project_root) / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._rules_path = base / "review_rules.json"
        self._auditors_path = base / "review_auditors.json"
        self._records_path = base / "review_records.json"
        self._logs_path = base / "review_logs.json"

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
            for path, container, cls in [
                (self._rules_path, self._rules, ReviewRule),
                (self._auditors_path, self._auditors, ReviewAuditor),
                (self._records_path, self._records, ReviewRecord),
                (self._logs_path, self._logs, ReviewLog),
            ]:
                if path.exists():
                    try:
                        data = json.loads(path.read_text())
                        if isinstance(data, list) and container in (self._records, self._logs):
                            container.extend(cls(**e) for e in data)
                        elif isinstance(data, list):
                            container.update({e.get("id", _hash_id(e.get("name","")+_now())): cls(**e) for e in data})
                    except Exception:
                        pass
            self._loaded = True

    # ── 保存 ──

    def _save_json(self, path: Path, items, fields: list[str]) -> None:
        data = [{f: getattr(it, f) for f in fields} for it in items]
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2))

    def _save_rules(self):
        self._save_json(self._rules_path, self._rules.values(), [
            "id", "name", "enabled", "config_ids", "audit_mode", "trigger_mode", "conditions",
            "primary_auditor", "backup_auditors", "audit_timeout", "timeout_action",
            "joint_timeout", "batch_limit", "allow_transfer", "transfer_targets",
            "sort_order", "created_at", "updated_at",
        ])

    def _save_auditors(self):
        self._save_json(self._auditors_path, self._auditors.values(), [
            "id", "username", "config_types", "daily_limit", "priority", "status",
            "current_pending", "today_reviewed", "avg_duration_sec",
            "created_at", "updated_at",
        ])

    def _save_records(self):
        self._save_json(self._records_path, self._records, [
            "id", "task_id", "result_id", "rule_id", "auditor_username", "original_auditor",
            "status", "action", "reject_reason", "corrections", "need_recheck", "recheck_status",
            "audit_duration_sec", "locked_by", "locked_at", "created_at", "completed_at",
        ])

    def _save_logs(self):
        self._save_json(self._logs_path, self._logs, [
            "id", "username", "action", "target", "detail", "created_at",
        ])

    # ── 规则 CRUD ──

    def list_rules(self) -> list[ReviewRule]:
        self._ensure_loaded()
        return sorted(self._rules.values(), key=lambda r: r.sort_order)

    def get_rule(self, rule_id: str) -> ReviewRule | None:
        self._ensure_loaded()
        return self._rules.get(rule_id)

    def create_rule(self, r: ReviewRule) -> ReviewRule:
        self._ensure_loaded()
        if not r.id:
            r.id = _hash_id(r.name + _now())
        r.created_at = r.created_at or _now()
        r.updated_at = _now()
        with self._lock:
            self._rules[r.id] = r
            self._save_rules()
        return r

    def update_rule(self, rule_id: str, data: dict) -> ReviewRule | None:
        self._ensure_loaded()
        r = self._rules.get(rule_id)
        if not r:
            return None
        allowed = {"name", "enabled", "config_ids", "audit_mode", "trigger_mode", "conditions",
                   "primary_auditor", "backup_auditors", "audit_timeout", "timeout_action",
                   "joint_timeout", "batch_limit", "allow_transfer", "transfer_targets", "sort_order"}
        for k, v in data.items():
            if k in allowed:
                setattr(r, k, v)
        r.updated_at = _now()
        with self._lock:
            self._save_rules()
        return r

    def delete_record(self, record_id: str) -> bool:
        """删除单条审核记录。"""
        self._ensure_loaded()
        with self._lock:
            before = len(self._records)
            self._records = [r for r in self._records if r.id != record_id]
            if len(self._records) < before:
                self._save_records()
                return True
        return False

    def delete_records_by_task(self, task_id: str) -> int:
        """级联删除：删除指定任务的所有审核记录。返回删除条数。"""
        self._ensure_loaded()
        before = len(self._records)
        with self._lock:
            self._records = [r for r in self._records if r.task_id != task_id]
            self._save_records()
        return before - len(self._records)

    def delete_rule(self, rule_id: str) -> bool:
        self._ensure_loaded()
        if rule_id not in self._rules:
            return False
        with self._lock:
            del self._rules[rule_id]
            self._save_rules()
        return True

    # ── 审核员 CRUD ──

    def list_auditors(self) -> list[ReviewAuditor]:
        self._ensure_loaded()
        return list(self._auditors.values())

    def create_auditor(self, a: ReviewAuditor) -> ReviewAuditor:
        self._ensure_loaded()
        if not a.id:
            a.id = _hash_id(a.username + _now())
        a.created_at = a.created_at or _now()
        a.updated_at = _now()
        with self._lock:
            self._auditors[a.id] = a
            self._save_auditors()
        return a

    def update_auditor(self, auditor_id: str, data: dict) -> ReviewAuditor | None:
        self._ensure_loaded()
        a = self._auditors.get(auditor_id)
        if not a:
            return None
        allowed = {"username", "config_types", "daily_limit", "priority", "status",
                   "current_pending", "today_reviewed", "avg_duration_sec"}
        for k, v in data.items():
            if k in allowed:
                setattr(a, k, v)
        a.updated_at = _now()
        with self._lock:
            self._save_auditors()
        return a

    def delete_auditor(self, auditor_id: str) -> bool:
        self._ensure_loaded()
        if auditor_id not in self._auditors:
            return False
        with self._lock:
            del self._auditors[auditor_id]
            self._save_auditors()
        return True

    # ── 审核记录 ──

    def add_record(self, r: ReviewRecord) -> ReviewRecord:
        self._ensure_loaded()
        if not r.id:
            r.id = _hash_id(r.task_id + r.result_id + _now())
        r.created_at = _now()
        with self._lock:
            self._records.insert(0, r)
            if len(self._records) > 10000:
                self._records = self._records[:10000]
            self._save_records()
        return r

    def list_records(self, status: str = "", days: int = 30, offset: int = 0, limit: int = 50) -> list[ReviewRecord]:
        self._ensure_loaded()
        cutoff = _time.time() - days * 86400
        result = []
        for r in self._records:
            if status and r.status != status:
                continue
            try:
                ts = _time.mktime(_time.strptime(r.created_at, "%Y-%m-%d %H:%M:%S"))
            except Exception:
                ts = 0
            if ts >= cutoff:
                result.append(r)
        result.sort(key=lambda r: r.created_at, reverse=True)
        return result[offset:offset + limit]

    def get_pending_count(self) -> int:
        self._ensure_loaded()
        return sum(1 for r in self._records if r.status == "pending")

    def get_stats(self) -> dict:
        self._ensure_loaded()
        total = len(self._records)
        if total == 0:
            return {"pending": 0, "today_reviewed": 0, "pass_rate": 0, "avg_duration": 0}
        approved = sum(1 for r in self._records if r.status in ("approved", "corrected"))
        today = _time.strftime("%Y-%m-%d")
        today_reviewed = sum(1 for r in self._records if r.completed_at.startswith(today))
        durations = [r.audit_duration_sec for r in self._records if r.audit_duration_sec > 0]
        return {
            "pending": self.get_pending_count(),
            "today_reviewed": today_reviewed,
            "pass_rate": round(approved / total * 100, 1) if total > 0 else 0,
            "avg_duration": round(sum(durations) / len(durations), 1) if durations else 0,
        }

    # ── 操作日志 ──

    def add_log(self, username: str, action: str, target: str, detail: str = "") -> ReviewLog:
        self._ensure_loaded()
        entry = ReviewLog(username=username, action=action, target=target, detail=detail)
        entry.id = _hash_id(entry.username + entry.action + entry.target + _now())
        entry.created_at = _now()
        with self._lock:
            self._logs.insert(0, entry)
            if len(self._logs) > 2000:
                self._logs = self._logs[:2000]
            self._save_logs()
        return entry

    def list_logs(self, days: int = 30, limit: int = 200) -> list[ReviewLog]:
        self._ensure_loaded()
        cutoff = _time.time() - days * 86400
        result = []
        for l in self._logs:
            try:
                ts = _time.mktime(_time.strptime(l.created_at, "%Y-%m-%d %H:%M:%S"))
            except Exception:
                ts = 0
            if ts >= cutoff:
                result.append(l)
        result.sort(key=lambda l: l.created_at, reverse=True)
        return result[:limit]


# ── 单例 ──

_stores: dict[str, ReviewStore] = {}
_store_lock = threading.Lock()


def get_review_store(tenant_id: str = "default") -> ReviewStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ReviewStore(tenant_id)
        return _stores[tenant_id]
