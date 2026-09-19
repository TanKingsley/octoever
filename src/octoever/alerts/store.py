"""
告警通知 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import hashlib
import threading
import time as _time
from dataclasses import dataclass, field
from pathlib import Path

from ..config import settings


def _hash_id(text: str) -> str:
    return hashlib.md5(text.strip().encode()).hexdigest()[:12]


def _channel_id(tenant_id: str, ch_type: str, owner_user_id: str = "") -> str:
    """渠道实例 id —— 确定性生成，(tenant, type, owner) 唯一。

    三段拼接口径与迁移 b1c2d3e4f5a6 的回填 SQL **逐字一致**，两边算出的 id 相同。
    """
    return _hash_id(f"{tenant_id}|{ch_type}|{owner_user_id}")


def _now() -> str:
    return _time.strftime("%Y-%m-%d %H:%M:%S")


# ═══════════════════════════════════════════════════════════
# 数据模型
# ═══════════════════════════════════════════════════════════


@dataclass
class AlertChannel:
    """通知渠道**实例**配置。

    `id` 是实例主键；`owner_user_id` 空串 = 租户级，非空 = 该用户的个人渠道（P1 起使用）。
    `type` 是平台常量（wecom | email | webhook | sms），一套 (tenant, owner, type) 只应有一个实例。
    """

    id: str = ""
    type: str = ""             # wecom | email | webhook | sms
    owner_user_id: str = ""    # "" = 租户级
    name: str = ""
    enabled: bool = False
    config: dict = field(default_factory=dict)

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
# JSON backend
# ═══════════════════════════════════════════════════════════

class AlertStore:
    """告警数据持久化存储（MySQL octoever_meta）。

    3 张表：alert_channels / alert_rules / alert_history。
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id

        # 键是 `(owner_user_id, type)`，不是裸 `type` —— 引入个人渠道后同一个 type
        # 在每个作用域各有一份实例，裸 type 会互相覆盖（P1）。
        self._channels: dict[tuple[str, str], AlertChannel] = {}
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
            self._load()
            self._loaded = True

    def _load(self) -> None:
        from ..models.base import get_meta_session
        from ..models.alerts import (
            AlertChannel as AC,
            AlertRule as AR,
            AlertHistory as AH,
        )

        session = get_meta_session()
        try:
            # Load channels —— **两个作用域一起载入**（租户级 owner='' + 各用户的个人渠道）。
            # 公开接口仍按 type 调用、owner 默认空串，所以 senders / readiness / 既有路由零改动。
            ch_rows = session.query(AC).filter(
                AC.tenant_id == self._tenant_id,
            ).all()
            self._channels = {}
            for r in ch_rows:
                self._channels[(r.owner_user_id or "", r.type)] = AlertChannel(
                    id=r.id, type=r.type, owner_user_id=r.owner_user_id or "",
                    name=r.name or "", enabled=bool(r.enabled),
                    config=r.config if r.config else {},
                    connected=bool(r.connected), status_msg=r.status_msg or "",
                    created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    updated_at=r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
                )

            # Load rules
            rule_rows = session.query(AR).filter(
                AR.tenant_id == self._tenant_id,
            ).all()
            self._rules = {}
            for r in rule_rows:
                self._rules[r.id] = AlertRule(
                    id=r.id, name=r.name or "", enabled=bool(r.enabled),
                    trigger_type=r.trigger_type or "task_status",
                    trigger_config=r.trigger_config if r.trigger_config else {},
                    channels=r.channels if r.channels else [],
                    recipients=r.recipients if r.recipients else {},
                    notification_template=r.notification_template or "",
                    conditions=r.conditions if r.conditions else [],
                    condition_groups=r.condition_groups if r.condition_groups else [],
                    scope_type=r.scope_type or "all",
                    scope_config=r.scope_config if r.scope_config else {},
                    suppress_interval=r.suppress_interval or 30,
                    max_notifications=r.max_notifications or 1,
                    escalate_threshold=r.escalate_threshold or 0,
                    escalate_to=r.escalate_to or "",
                    sort_order=r.sort_order or 0,
                    created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    updated_at=r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
                )

            # Load history (recent 1000)
            hist_rows = session.query(AH).filter(
                AH.tenant_id == self._tenant_id,
            ).order_by(AH.created_at.desc()).limit(1000).all()
            self._history = [AlertHistory(
                id=r.id, rule_id=r.rule_id or "", rule_name=r.rule_name or "",
                task_id=r.task_id or "", task_name=r.task_name or "",
                triggered_at=r.triggered_at.strftime("%Y-%m-%d %H:%M:%S") if r.triggered_at else "",
                channel=r.channel or "", status=r.status or "success",
                message=r.message or "", error=r.error or "",
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            ) for r in hist_rows]
        finally:
            session.close()

    # ── 渠道 CRUD ──

    def list_channels(self, owner_user_id: str = "") -> list[AlertChannel]:
        """列出指定作用域下的渠道实例。

        `owner_user_id=""`（默认）= 租户级；非空 = 该用户的个人渠道。
        **两个作用域都会补齐缺失的类型**（同一套 5 张卡），所以「我的渠道」首次打开
        会看到 5 个未配置实例 —— 与租户级同一套 UI 语言，前端不需要两套渲染。
        """
        self._ensure_loaded()
        types = ["wecom", "feishu", "email", "webhook", "sms"]
        names = ["企业微信", "飞书", "邮件", "Webhook", "短信"]
        if not owner_user_id:
            # 只有租户级才吃全局 SMTP 配置；个人邮件实例刻意不灌（见 P1 决策：只填收件人）
            self._sync_email_from_config()
        result = []
        dirty = False
        for i, t in enumerate(types):
            ch = self._channels.get((owner_user_id, t))
            if ch is not None:
                result.append(ch)
            else:
                ch = AlertChannel(id=_channel_id(self._tenant_id, t, owner_user_id),
                                  type=t, owner_user_id=owner_user_id, name=names[i])
                self._channels[(owner_user_id, t)] = ch
                result.append(ch)
                dirty = True
        if dirty:
            self._ensure_default_channels(types, owner_user_id)
        return result

    def _ensure_default_channels(self, types: list[str], owner_user_id: str = "") -> None:
        """为指定作用域缺失的类型创建默认渠道行（INSERT IGNORE 语义）。

        唯一约束是 (tenant_id, owner_user_id, type) —— 每个租户、每个用户各有自己的一套，
        不再撞「全库 type 唯一」（旧 PK(type) 下第二个租户必然 IntegrityError）。
        """
        from ..models.base import get_meta_session
        from ..models.alerts import AlertChannel as AC

        session = get_meta_session()
        try:
            existing = {r.type for r in session.query(AC.type).filter(
                AC.tenant_id == self._tenant_id,
                AC.owner_user_id == owner_user_id,
                AC.type.in_(types),
            ).all()}
            now = _now()
            for t in types:
                if t not in existing:
                    name_map = {"wecom": "企业微信", "feishu": "飞书", "email": "邮件", "webhook": "Webhook", "sms": "短信"}
                    row = AC(
                        id=_channel_id(self._tenant_id, t, owner_user_id), type=t,
                        tenant_id=self._tenant_id, owner_user_id=owner_user_id,
                        name=name_map.get(t, t),
                        created_at=now, updated_at=now,
                    )
                    session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _sync_email_from_config(self) -> None:
        """将全局 SMTP 配置同步到**租户级**邮件渠道。"""
        try:
            ch = self._channels.get(("", "email"))
            if not ch:
                ch = AlertChannel(id=_channel_id(self._tenant_id, "email"), type="email", name="邮件")
                self._channels[("", "email")] = ch
            if settings.smtp_host and not ch.config.get("_manual"):
                ch.config.update({
                    "smtp_host": settings.smtp_host,
                    "smtp_port": settings.smtp_port,
                    "username": settings.smtp_username,
                    "password": settings.smtp_password,
                    "from_addr": settings.smtp_from_addr or settings.smtp_username,
                })
                if not ch.connected:
                    ch.status_msg = f"SMTP 已配置: {settings.smtp_host} ({settings.smtp_username})"
        except Exception:
            pass

    def get_channel(self, channel_type: str, owner_user_id: str = "") -> AlertChannel | None:
        self._ensure_loaded()
        return self._channels.get((owner_user_id, channel_type))

    def update_channel(self, channel_type: str, data: dict,
                       owner_user_id: str = "") -> AlertChannel | None:
        from ..models.base import get_meta_session
        from ..models.alerts import AlertChannel as AC

        self._ensure_loaded()
        # 缓存里没有该实例 → 先按该作用域补齐默认实例再取。
        # 旧实现（只有租户级）在这里直接 return None，于是「没先 list_channels 就 update」
        # 会静默 404 —— P1 顺手消掉这个坑。**锁外调用**：list_channels 内部会取 _load 的锁。
        if (owner_user_id, channel_type) not in self._channels:
            self.list_channels(owner_user_id)
        with self._lock:
            ch = self._channels.get((owner_user_id, channel_type))
            if not ch:
                return None      # 不在 5 种平台类型内 → 调用方 404（白名单未被削弱）

            allowed = {"name", "enabled", "config", "connected", "status_msg"}
            now = _now()

            session = get_meta_session()
            try:
                row = session.query(AC).filter(
                    AC.type == channel_type,
                    AC.tenant_id == self._tenant_id,
                    AC.owner_user_id == owner_user_id,
                ).first()
                if not row:
                    # Create if not exists（id 确定性生成，重复调用不会造第二行）
                    row = AC(id=_channel_id(self._tenant_id, channel_type, owner_user_id),
                             type=channel_type, tenant_id=self._tenant_id,
                             owner_user_id=owner_user_id,
                             created_at=now if not ch.created_at else ch.created_at)
                    session.add(row)
                for k, v in data.items():
                    if k in allowed and hasattr(row, k):
                        setattr(row, k, v)
                row.updated_at = now
                if not row.created_at:
                    row.created_at = now
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

            for k, v in data.items():
                if k in allowed:
                    setattr(ch, k, v)
            ch.updated_at = now
            if not ch.created_at:
                ch.created_at = now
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
        from ..models.base import get_meta_session
        from ..models.alerts import AlertRule as AR

        self._ensure_loaded()
        if not rule.id:
            rule.id = _hash_id(rule.name + _now())
        rule.created_at = rule.created_at or _now()
        rule.updated_at = _now()
        if not rule.sort_order:
            rule.sort_order = len(self._rules) + 1

        session = get_meta_session()
        try:
            row = AR(
                id=rule.id, tenant_id=self._tenant_id, name=rule.name,
                enabled=rule.enabled, trigger_type=rule.trigger_type,
                trigger_config=rule.trigger_config,
                channels=rule.channels, recipients=rule.recipients,
                notification_template=rule.notification_template,
                conditions=rule.conditions, condition_groups=rule.condition_groups,
                scope_type=rule.scope_type, scope_config=rule.scope_config,
                suppress_interval=rule.suppress_interval,
                max_notifications=rule.max_notifications,
                escalate_threshold=rule.escalate_threshold,
                escalate_to=rule.escalate_to,
                sort_order=rule.sort_order,
                created_at=rule.created_at, updated_at=rule.updated_at,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._rules[rule.id] = rule
        return rule

    def update_rule(self, rule_id: str, data: dict) -> AlertRule | None:
        from ..models.base import get_meta_session
        from ..models.alerts import AlertRule as AR

        self._ensure_loaded()
        allowed = {"name", "enabled", "trigger_type", "trigger_config",
                   "conditions", "condition_groups",
                   "channels", "recipients", "notification_template",
                   "scope_type", "scope_config",
                   "suppress_interval", "max_notifications",
                   "escalate_threshold", "escalate_to", "sort_order"}

        session = get_meta_session()
        try:
            row = session.query(AR).filter(
                AR.id == rule_id,
                AR.tenant_id == self._tenant_id,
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
            rule = self._rules.get(rule_id)
            if rule:
                for k, v in data.items():
                    if k in allowed:
                        setattr(rule, k, v)
                rule.updated_at = _now()
                return rule
        return None

    def delete_rule(self, rule_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.alerts import AlertRule as AR

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(AR).filter(
                AR.id == rule_id,
                AR.tenant_id == self._tenant_id,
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

    def reorder_rules(self, rule_ids: list[str]) -> None:
        from ..models.base import get_meta_session
        from ..models.alerts import AlertRule as AR

        self._ensure_loaded()
        session = get_meta_session()
        try:
            for i, rid in enumerate(rule_ids):
                session.query(AR).filter(
                    AR.id == rid,
                    AR.tenant_id == self._tenant_id,
                ).update({"sort_order": i + 1})
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            for i, rid in enumerate(rule_ids):
                if rid in self._rules:
                    self._rules[rid].sort_order = i + 1

    # ── 历史记录 ──

    def get_history(self, history_id: str):
        self._ensure_loaded()
        for h in self._history:
            if h.id == history_id:
                return h
        return None

    def update_history(self, history_id: str, data: dict) -> bool:
        from ..models.base import get_meta_session
        from ..models.alerts import AlertHistory as AH

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(AH).filter(
                AH.id == history_id,
                AH.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            for k, v in data.items():
                if hasattr(row, k):
                    setattr(row, k, v)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            for h in self._history:
                if h.id == history_id:
                    for k, v in data.items():
                        setattr(h, k, v)
                    return True
        return False

    def list_history(self, days: int = 30, limit: int = 200) -> list[AlertHistory]:
        from ..models.base import get_meta_session
        from ..models.alerts import AlertHistory as AH

        self._ensure_loaded()
        cutoff = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(_time.time() - days * 86400))

        session = get_meta_session()
        try:
            rows = session.query(AH).filter(
                AH.tenant_id == self._tenant_id,
                AH.created_at >= cutoff,
            ).order_by(AH.created_at.desc()).limit(limit).all()
            return [AlertHistory(
                id=r.id, rule_id=r.rule_id or "", rule_name=r.rule_name or "",
                task_id=r.task_id or "", task_name=r.task_name or "",
                triggered_at=r.triggered_at.strftime("%Y-%m-%d %H:%M:%S") if r.triggered_at else "",
                channel=r.channel or "", status=r.status or "success",
                message=r.message or "", error=r.error or "",
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            ) for r in rows]
        finally:
            session.close()

    def add_history(self, entry: AlertHistory) -> AlertHistory:
        from ..models.base import get_meta_session
        from ..models.alerts import AlertHistory as AH

        self._ensure_loaded()
        if not entry.id:
            import secrets
            entry.id = _hash_id(entry.rule_id + entry.task_id + _now() + secrets.token_hex(4))
        entry.created_at = _now()

        session = get_meta_session()
        try:
            row = AH(
                id=entry.id, tenant_id=self._tenant_id,
                rule_id=entry.rule_id, rule_name=entry.rule_name,
                task_id=entry.task_id, task_name=entry.task_name,
                triggered_at=entry.triggered_at or entry.created_at,
                channel=entry.channel, status=entry.status,
                message=entry.message, error=entry.error,
                created_at=entry.created_at,
            )
            session.add(row)
            session.flush()
            # Enforce 1000-entry limit
            with session.no_autoflush:
                all_ids = [r[0] for r in session.query(AH.id).filter(
                    AH.tenant_id == self._tenant_id,
                ).order_by(AH.created_at.desc()).all()]
            if len(all_ids) > 1000:
                for old_id in all_ids[1000:]:
                    session.query(AH).filter(AH.id == old_id).delete()
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._history.insert(0, entry)
            if len(self._history) > 1000:
                self._history = self._history[:1000]
        return entry

    def get_rule_history(self, rule_id: str, days: int = 30, limit: int = 50) -> list[AlertHistory]:
        from ..models.base import get_meta_session
        from ..models.alerts import AlertHistory as AH

        self._ensure_loaded()
        cutoff = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(_time.time() - days * 86400))

        session = get_meta_session()
        try:
            rows = session.query(AH).filter(
                AH.tenant_id == self._tenant_id,
                AH.rule_id == rule_id,
                AH.created_at >= cutoff,
            ).order_by(AH.created_at.desc()).limit(limit).all()
            return [AlertHistory(
                id=r.id, rule_id=r.rule_id or "", rule_name=r.rule_name or "",
                task_id=r.task_id or "", task_name=r.task_name or "",
                triggered_at=r.triggered_at.strftime("%Y-%m-%d %H:%M:%S") if r.triggered_at else "",
                channel=r.channel or "", status=r.status or "success",
                message=r.message or "", error=r.error or "",
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            ) for r in rows]
        finally:
            session.close()


# ── 单例 ──

_stores: dict[str, AlertStore] = {}
_store_lock = threading.Lock()


def get_alert_store(tenant_id: str = "default") -> AlertStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = AlertStore(tenant_id)
        return _stores[tenant_id]
