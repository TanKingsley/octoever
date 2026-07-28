"""告警通知 —— 数据模型与 JSON 持久化。"""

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
class AlertChannel:
    """通知渠道配置。"""

    type: str = ""             # wecom | email | webhook | sms
    name: str = ""
    enabled: bool = False
    config: dict = field(default_factory=dict)
    # wecom:   {"webhook_url": "...", "chat_ids": ["..."], "token": "..."}
    # email:   {"smtp_host": "...", "smtp_port": 587, "username": "...", "password": "...", "from_addr": "..."}
    # webhook: {"url": "...", "secret": "", "headers": {}}
    # sms:     {"provider": "...", "access_key": "...", "secret_key": "...", "sign_name": "...", "template_code": "..."}

    connected: bool = False     # 是否已连通
    status_msg: str = ""        # 连接状态描述
    created_at: str = ""
    updated_at: str = ""


@dataclass
class AlertRule:
    """告警规则。"""

    id: str = ""
    name: str = ""              # 规则名称，2-50字，唯一
    enabled: bool = True

    # ── 触发条件 ──
    trigger_type: str = "task_status"   # task_status | metric | quality | resource
    trigger_config: dict = field(default_factory=dict)
    # task_status: {"status": ["failed", "completed", "partial"]}
    # metric:      {"metric": "response_time", "operator": ">", "threshold": 10, "unit": "s"}
    # quality:     {"metric": "confidence", "operator": "<", "threshold": 80, "unit": "%"}
    # resource:    {"metric": "token_usage", "operator": ">", "threshold": 1000000}

    # ── 通知配置 ──
    channels: list[str] = field(default_factory=list)  # ["wecom", "email"]
    recipients: dict = field(default_factory=dict)     # {"wecom": ["@群ID"], "email": ["a@b.com"]}
    notification_template: str = "任务【{{taskName}}】{{status}}\n时间: {{time}}\n详情: {{detailUrl}}"

    # ── 多条件（新版）──
    conditions: list = field(default_factory=list)
    condition_groups: list = field(default_factory=list)

    # ── 生效范围 ──
    scope_type: str = "all"       # all | config | tag
    scope_config: dict = field(default_factory=dict)  # {"config_ids": [...], "tags": [...]}

    # ── 抑制与升级 ──
    suppress_interval: int = 30     # 同一任务 N 分钟内最多通知次数
    max_notifications: int = 1      # 周期内最多通知次数
    escalate_threshold: int = 0     # 连续失败 N 次后升级，0=不升级
    escalate_to: str = ""           # 升级目标（管理员组/角色名）

    sort_order: int = 0
    created_at: str = ""
    updated_at: str = ""


@dataclass
class AlertHistory:
    """告警历史记录。"""

    id: str = ""
    rule_id: str = ""
    rule_name: str = ""
    task_id: str = ""
    task_name: str = ""
    triggered_at: str = ""
    channel: str = ""              # 使用的通知渠道
    status: str = "success"        # success | failed | suppressed
    message: str = ""              # 通知内容摘要
    error: str = ""                # 失败原因
    created_at: str = ""


# ═══════════════════════════════════════════════════════════
# 存储层
# ═══════════════════════════════════════════════════════════

class AlertStore:
    """告警数据持久化存储（JSON 文件）。"""

    def __init__(self, tenant_id: str = "default"):
        base = Path(settings.project_root) / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._channels_path = base / "alert_channels.json"
        self._rules_path = base / "alert_rules.json"
        self._history_path = base / "alert_history.json"

        self._channels: dict[str, AlertChannel] = {}
        self._rules: dict[str, AlertRule] = {}
        self._history: list[AlertHistory] = []

        self._lock = threading.Lock()
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            for path, container, cls in [
                (self._channels_path, self._channels, AlertChannel),
                (self._rules_path, self._rules, AlertRule),
                (self._history_path, self._history, AlertHistory),
            ]:
                if path.exists():
                    try:
                        data = json.loads(path.read_text())
                        if isinstance(data, list) and container is self._history:
                            container.extend(cls(**e) for e in data)
                        elif isinstance(data, list):
                            if container is self._channels:
                                container.update({e.get("type", _hash_id(e.get("type","")+_now())): cls(**e) for e in data})
                            else:
                                container.update({e.get("id", _hash_id(e.get("type","")+_now())): cls(**e) for e in data})
                    except Exception:
                        pass
            self._loaded = True

    def _save_channels(self) -> None:
        data = [
            {"type": c.type, "name": c.name, "enabled": c.enabled,
             "config": {k: v for k, v in c.config.items() if k != "_manual"},
             "connected": c.connected, "status_msg": c.status_msg,
             "created_at": c.created_at, "updated_at": c.updated_at}
            for c in self._channels.values() if c.type
        ]
        self._channels_path.write_text(json.dumps(data, ensure_ascii=False, indent=2))

    def _save_rules(self) -> None:
        data = [
            {"id": r.id, "name": r.name, "enabled": r.enabled,
             "trigger_type": r.trigger_type, "trigger_config": r.trigger_config,
             "conditions": r.conditions,
             "condition_groups": r.condition_groups,
             "channels": r.channels, "recipients": r.recipients,
             "notification_template": r.notification_template,
             "scope_type": r.scope_type, "scope_config": r.scope_config,
             "suppress_interval": r.suppress_interval, "max_notifications": r.max_notifications,
             "escalate_threshold": r.escalate_threshold, "escalate_to": r.escalate_to,
             "sort_order": r.sort_order, "created_at": r.created_at, "updated_at": r.updated_at}
            for r in self._rules.values()
        ]
        self._rules_path.write_text(json.dumps(data, ensure_ascii=False, indent=2))

    def _save_history(self) -> None:
        data = [
            {"id": h.id, "rule_id": h.rule_id, "rule_name": h.rule_name,
             "task_id": h.task_id, "task_name": h.task_name,
             "triggered_at": h.triggered_at, "channel": h.channel,
             "status": h.status, "message": h.message, "error": h.error, "created_at": h.created_at}
            for h in self._history
        ]
        self._history_path.write_text(json.dumps(data, ensure_ascii=False, indent=2))

    # ── 渠道 CRUD ──

    def list_channels(self) -> list[AlertChannel]:
        self._ensure_loaded()
        types = ["wecom", "feishu", "email", "webhook", "sms"]
        names = ["企业微信", "飞书", "邮件", "Webhook", "短信"]
        # 从全局配置同步邮件渠道
        self._sync_email_from_config()
        result = []
        dirty = False
        for i, t in enumerate(types):
            if t in self._channels:
                result.append(self._channels[t])
            else:
                ch = AlertChannel(type=t, name=names[i])
                self._channels[t] = ch
                result.append(ch)
                dirty = True
        if dirty:
            self._save_channels()
        return result

    def _sync_email_from_config(self) -> None:
        """将全局 SMTP 配置同步到邮件渠道。"""
        try:
            from ..config import settings
            ch = self._channels.get("email")
            if not ch:
                ch = AlertChannel(type="email", name="邮件")
                self._channels["email"] = ch
            # 如果全局有 SMTP 配置且渠道未手动配置，自动填充
            if settings.smtp_host and not ch.config.get("_manual"):
                ch.config.update({
                    "smtp_host": settings.smtp_host,
                    "smtp_port": settings.smtp_port,
                    "username": settings.smtp_username,
                    "password": settings.smtp_password,
                    "from_addr": settings.smtp_from_addr or settings.smtp_username,
                })
                if not ch.connected:  # 只有测试通过才设为已连接
                    ch.status_msg = f"SMTP 已配置: {settings.smtp_host} ({settings.smtp_username})"
        except Exception:
            pass

    def get_channel(self, channel_type: str) -> AlertChannel | None:
        self._ensure_loaded()
        return self._channels.get(channel_type)

    def update_channel(self, channel_type: str, data: dict) -> AlertChannel | None:
        self._ensure_loaded()
        ch = self._channels.get(channel_type)
        if not ch:
            return None
        allowed = {"name", "enabled", "config", "connected", "status_msg"}
        for k, v in data.items():
            if k in allowed:
                setattr(ch, k, v)
        ch.updated_at = _now()
        if not ch.created_at:
            ch.created_at = _now()
        with self._lock:
            self._save_channels()
        return ch

    # ── 规则 CRUD ──

    def list_rules(self) -> list[AlertRule]:
        self._ensure_loaded()
        rules = list(self._rules.values())
        rules.sort(key=lambda r: r.created_at or "", reverse=True)
        return rules

    def get_rule(self, rule_id: str) -> AlertRule | None:
        self._ensure_loaded()
        return self._rules.get(rule_id)

    def create_rule(self, rule: AlertRule) -> AlertRule:
        self._ensure_loaded()
        if not rule.id:
            rule.id = _hash_id(rule.name + _now())
        rule.created_at = rule.created_at or _now()
        rule.updated_at = _now()
        if not rule.sort_order:
            rule.sort_order = len(self._rules) + 1
        with self._lock:
            self._rules[rule.id] = rule
            self._save_rules()
        return rule

    def update_rule(self, rule_id: str, data: dict) -> AlertRule | None:
        self._ensure_loaded()
        rule = self._rules.get(rule_id)
        if not rule:
            return None
        allowed = {"name", "enabled", "trigger_type", "trigger_config",
                   "conditions", "condition_groups",
                   "channels", "recipients", "notification_template",
                   "scope_type", "scope_config",
                   "suppress_interval", "max_notifications",
                   "escalate_threshold", "escalate_to", "sort_order"}
        for k, v in data.items():
            if k in allowed:
                setattr(rule, k, v)
        rule.updated_at = _now()
        with self._lock:
            self._save_rules()
        return rule

    def delete_rule(self, rule_id: str) -> bool:
        self._ensure_loaded()
        if rule_id not in self._rules:
            return False
        with self._lock:
            del self._rules[rule_id]
            self._save_rules()
        return True

    def reorder_rules(self, rule_ids: list[str]) -> None:
        """按提供顺序重排。"""
        self._ensure_loaded()
        with self._lock:
            for i, rid in enumerate(rule_ids):
                if rid in self._rules:
                    self._rules[rid].sort_order = i + 1
            self._save_rules()

    # ── 历史记录 ──

    def get_history(self, history_id: str):
        self._ensure_loaded()
        for h in self._history:
            if h.id == history_id:
                return h
        return None

    def update_history(self, history_id: str, data: dict) -> bool:
        self._ensure_loaded()
        for h in self._history:
            if h.id == history_id:
                for k, v in data.items():
                    setattr(h, k, v)
                with self._lock:
                    self._save_history()
                return True
        return False

    def list_history(self, days: int = 30, limit: int = 200) -> list[AlertHistory]:
        self._ensure_loaded()
        cutoff = _time.time() - days * 86400
        recent = []
        for h in self._history:
            try:
                ts = _time.mktime(_time.strptime(h.created_at, "%Y-%m-%d %H:%M:%S"))
            except Exception:
                ts = 0
            if ts >= cutoff:
                recent.append(h)
        recent.sort(key=lambda h: h.created_at, reverse=True)
        return recent[:limit]

    def add_history(self, entry: AlertHistory) -> AlertHistory:
        self._ensure_loaded()
        if not entry.id:
            entry.id = _hash_id(entry.rule_id + entry.task_id + _now())
        entry.created_at = _now()
        # 保留最近 1000 条
        with self._lock:
            self._history.insert(0, entry)
            if len(self._history) > 1000:
                self._history = self._history[:1000]
            self._save_history()
        return entry

    def get_rule_history(self, rule_id: str, days: int = 30, limit: int = 50) -> list[AlertHistory]:
        self._ensure_loaded()
        cutoff = _time.time() - days * 86400
        result = []
        for h in self._history:
            if h.rule_id != rule_id:
                continue
            try:
                ts = _time.mktime(_time.strptime(h.created_at, "%Y-%m-%d %H:%M:%S"))
            except Exception:
                ts = 0
            if ts >= cutoff:
                result.append(h)
        return result[:limit]


# ── 单例 ──

_stores: dict[str, AlertStore] = {}
_store_lock = threading.Lock()


def get_alert_store(tenant_id: str = "default") -> AlertStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = AlertStore(tenant_id)
        return _stores[tenant_id]
