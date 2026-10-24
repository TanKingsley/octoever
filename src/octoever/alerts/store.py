"""
告警通知 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time as _time
from dataclasses import dataclass, field, replace as _dc_replace
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)


# 受众闸门取值 / 订阅目标类型（两处白名单，写侧与读侧共用）
_AUDIENCES = ("tenant", "user")
_SUB_TARGET_TYPES = ("rule", "source", "cost_model")

# 巡检规则行的「防改写」字段（见 `AlertStore._protect_patrol_fields`）：
# 这 6 项合起来决定一行**会不会按任务触发**，所以对巡检行一律保留原值；渠道/启停/名字照常可改。
_PATROL_PROTECTED_FIELDS = frozenset({
    "trigger_type", "trigger_config",
    "conditions", "condition_groups",
    "scope_type", "scope_config",
})

# 个人邮件实例只能覆盖的键；其余 SMTP 字段一律取租户级实例（见设计 §4 约束 5）
_PERSONAL_EMAIL_OVERRIDE_KEYS = ("to_addrs",)
_PERSONAL_EMAIL_TENANT_KEYS = ("smtp_host", "smtp_port", "username", "password", "from_addr")


def _hash_id(text: str) -> str:
    return hashlib.md5(text.strip().encode()).hexdigest()[:12]


def normalize_audience(value) -> str:
    """受众闸门归一 —— 只认 'tenant'，其余一律 'user'。

    为什么坏值朝 'user' 倒：'user' 是**更宽**的口径（租户级基线 + 订阅者个人实例），
    而零订阅时两者等价。朝宽处倒不会让告警静默消失（另一半理由见设计 §3.2）。
    """
    return "tenant" if str(value or "").strip() == "tenant" else "user"


def _personal_email_config(personal: dict, tenant_cfg: dict) -> dict:
    """个人邮件实例的**有效配置** —— 白名单式合并（设计 §4 约束 5）。

    个人实例只带 `to_addrs`；SMTP 服务器/端口/账号/密码/发件人一律取租户级 email 实例。
    **不是** `{**tenant, **personal}` —— 那样个人配置里一个半填的 `smtp_host` 就能把可用的
    租户级服务器顶掉，症状是「配了个人邮件反而发不出去」，且没有任何报错。
    """
    merged = {k: (tenant_cfg or {}).get(k) for k in _PERSONAL_EMAIL_TENANT_KEYS}
    for k in _PERSONAL_EMAIL_OVERRIDE_KEYS:
        merged[k] = list((personal or {}).get(k) or [])
    return merged


def _channel_id(tenant_id: str, ch_type: str, owner_user_id: str = "") -> str:
    """渠道实例 id —— 确定性生成，(tenant, type, owner) 唯一。

    三段拼接口径与迁移 b1c2d3e4f5a6 的回填 SQL **逐字一致**，两边算出的 id 相同。
    """
    return _hash_id(f"{tenant_id}|{ch_type}|{owner_user_id}")


def _patrol_rule_id(tenant_id: str, kind: str) -> str:
    """巡检规则行的 id —— **确定性**（照 `_ensure_default_templates` 的写法：拌 tenant +
    字面 `seed` 而非时间戳）。

    🔴 三个理由，缺一不可：
    ① `alert_rules.id` 是**全库单列主键**，不拌 tenant 两个租户就撞；
    ② 确定性 ⇒ 同一租户无论补种多少次都落到同一行（幂等，不会攒出第二、第三行）；
    ③ 别用 `_hash_id(f"{tenant}|{kind}|{_now()}")`（照 `create_rule` 的写法）：巡检是
       **逐租户循环**的，同一秒里多个租户都在补种，时间戳拌进去只会让幂等失效。
    """
    return _hash_id(f"patrol|{tenant_id}|{kind}|seed")


def _now() -> str:
    return _time.strftime("%Y-%m-%d %H:%M:%S")


def _now_dt():
    """`created_at` / `updated_at` 两列是 DateTime，写模型时得给 datetime 不是字符串。"""
    from datetime import datetime as _dt
    return _dt.now()


# ═══════════════════════════════════════════════════════════
# 内置规则模板（首次访问播种，见 `_ensure_default_templates`）
# ═══════════════════════════════════════════════════════════
#
# `payload` 的键与 `AlertRule` / `routes_alerts._rule_from_body` **逐字一致**。
# `channels` 一律留空：个人规则发的是**各人自己的**个人渠道，任何预设的渠道类型
# 都可能对某个用户根本没配 —— 让人在向导第一步自己勾，比预填一个发不出去的默认值诚实。
_DEFAULT_TEMPLATES = [
    {
        "name": "任务失败告警",
        "description": "提取任务执行失败时通知（精确匹配状态，不看失败率）",
        "payload": {
            # 无 threshold = 精确匹配 `task.status`，见 `_match_single_cond` 的同一分叉
            "condition_groups": [[{"type": "task_status", "status": "failed"}]],
            "trigger_type": "task_status", "trigger_config": {},
            "scope_type": "all", "scope_config": {},
            "channels": [], "audience": "user", "notification_template": "",
            "suppress_interval": 30, "max_notifications": 1,
        },
    },
    {
        "name": "失败率过高",
        "description": "任务失败条目占比超过 30% 时通知",
        "payload": {
            "condition_groups": [[{"type": "task_status", "status": "failed",
                                   "operator": ">", "threshold": 30}]],
            "trigger_type": "task_status", "trigger_config": {},
            "scope_type": "all", "scope_config": {},
            "channels": [], "audience": "user", "notification_template": "",
            "suppress_interval": 30, "max_notifications": 1,
        },
    },
    {
        "name": "任务部分完成",
        "description": "任务只完成了一部分（既有成功也有失败）时通知",
        "payload": {
            "condition_groups": [[{"type": "task_status", "status": "partial"}]],
            "trigger_type": "task_status", "trigger_config": {},
            "scope_type": "all", "scope_config": {},
            "channels": [], "audience": "user", "notification_template": "",
            "suppress_interval": 30, "max_notifications": 1,
        },
    },
    {
        "name": "结果置信度偏低",
        "description": "提取结果的平均置信度低于 80% 时通知",
        "payload": {
            # 🔴 quality 的默认操作符是 `<`（不是 `>`）—— 见 `_match_single_cond`
            "condition_groups": [[{"type": "quality", "operator": "<", "threshold": 80}]],
            "trigger_type": "quality", "trigger_config": {},
            "scope_type": "all", "scope_config": {},
            "channels": [], "audience": "user", "notification_template": "",
            "suppress_interval": 30, "max_notifications": 1,
        },
    },
    {
        "name": "Token 用量超限",
        "description": "单个任务的 Token 消耗超过 100 万时通知",
        "payload": {
            "condition_groups": [[{"type": "resource", "operator": ">", "threshold": 1000000}]],
            "trigger_type": "resource", "trigger_config": {},
            "scope_type": "all", "scope_config": {},
            "channels": [], "audience": "user", "notification_template": "",
            "suppress_interval": 30, "max_notifications": 1,
        },
    },
]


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
    """告警规则。

    `owner_user_id` 决定**两件事**，且它们必须同时成立（见 `resolve_instances` 的 owner 分支）：
    **谁能看见/编辑它**，以及**它把消息发给谁**。
    `''` = 通用规则（全租户可见，analyst+ 维护，走租户级基线 + 订阅/发起人两段）；
    非空 = 该用户的个人规则（只有本人可见，且**只投给他自己的个人渠道**）。
    """

    id: str = ""
    owner_user_id: str = ""     # "" = 通用规则；非空 = 该用户的个人规则
    name: str = ""              # 规则名称，2-50字
    enabled: bool = True

    # ── 触发条件 ──
    trigger_type: str = "task_status"   # task_status | metric | quality | resource
    trigger_config: dict = field(default_factory=dict)

    # ── 通知配置 ──
    channels: list[str] = field(default_factory=list)  # ["wecom", "email"]
    # 受众闸门：'tenant' = 只发租户级实例、忽略全部订阅；'user' = 租户级基线 + 订阅者/发起人的个人实例。
    # 默认 'user' —— 零订阅时两者等价（谁能收到个人渠道由**显式订阅行**决定，不由默认值决定）。
    # ⚠️ **对个人规则（owner_user_id 非空）无意义** —— 收件人恒为所有者，两段都不走。
    # 编辑器对个人规则隐藏这个下拉；后端原样存、投递时忽略。
    audience: str = "user"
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
class AlertRuleTemplate:
    """规则草稿模板（v0.99）—— 「从模板新建」时预填规则向导。

    🔴 **不参与求值**：`alerts/trigger.py` 只读 `AlertRule`。模板唯一的去向是变成
    前端草稿，由用户确认后另存成一条**自己的个人规则**。

    `payload` 的键与 `AlertRule` / `routes_alerts._rule_from_body` **逐字一致**
    （condition_groups / trigger_type / channels / audience / …），
    这样「预填 → 提交」不需要任何翻译层，也不会出现「模板里的字段名没人认」。
    """

    id: str = ""
    name: str = ""
    description: str = ""
    enabled: bool = True
    sort_order: int = 0
    payload: dict = field(default_factory=dict)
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
                    id=r.id, owner_user_id=r.owner_user_id or "",
                    name=r.name or "", enabled=bool(r.enabled),
                    trigger_type=r.trigger_type or "task_status",
                    trigger_config=r.trigger_config if r.trigger_config else {},
                    channels=r.channels if r.channels else [],
                    audience=normalize_audience(r.audience),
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

    # ── 订阅 CRUD ──
    #
    # 订阅**刻意不走缓存**（渠道/规则/历史都有进程内缓存）：它是受众的唯一显式来源，
    # 写一处读一处必须立刻一致；而告警发送不是热路径，一次带索引的查询代价可忽略。
    # 更重要的是——多实例部署下缓存没有失效通道，读旧值会让「我刚订阅了但没收到」无法解释。

    def list_subscribers(self, target_type: str, target_id: str) -> set[str]:
        """某告警目标的显式订阅者用户名集合；读失败返回空集（约束 4：不冒泡）。

        返回空集而非抛异常，是让「订阅表不可用」降级成「只有租户级基线照发」，
        而不是整条告警链路被一个数据问题打穿。
        """
        from ..models.base import get_meta_session
        from ..models.alerts import AlertSubscription as ASUB

        target_type = (target_type or "").strip()
        target_id = (target_id or "").strip()
        if not target_type or not target_id:
            return set()
        session = get_meta_session()
        try:
            rows = session.query(ASUB.user_id).filter(
                ASUB.tenant_id == self._tenant_id,
                ASUB.target_type == target_type,
                ASUB.target_id == target_id,
            ).all()
            return {r[0] for r in rows if r[0]}
        except Exception as e:
            logger.warning(f"⚠️ 读取告警订阅失败（本次按「无订阅」处理，租户级照发）: {e}")
            return set()
        finally:
            session.close()

    def list_subscriptions(self, user_id: str = "") -> list[dict]:
        """订阅列表。`user_id` 空串 = 该租户的全部订阅（管理视角）。"""
        from ..models.base import get_meta_session
        from ..models.alerts import AlertSubscription as ASUB

        session = get_meta_session()
        try:
            q = session.query(ASUB).filter(ASUB.tenant_id == self._tenant_id)
            if user_id:
                q = q.filter(ASUB.user_id == user_id)
            rows = q.order_by(ASUB.created_at.desc()).all()
            return [{
                "id": r.id, "user_id": r.user_id or "",
                "target_type": r.target_type or "", "target_id": r.target_id or "",
                "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            } for r in rows]
        finally:
            session.close()

    def add_subscription(self, user_id: str, target_type: str, target_id: str) -> bool:
        """幂等新增订阅。参数不合法 → False（不抛）；已存在 → True。

        **user_id 空串直接拒绝** —— 它在这里没有任何「租户级」含义（与渠道的 owner 不同），
        空 user 的订阅行永远不会被 `list_subscribers` 拿去解析，是个纯脏行。
        """
        from ..models.base import get_meta_session
        from ..models.alerts import AlertSubscription as ASUB
        from sqlalchemy.exc import IntegrityError

        user_id = (user_id or "").strip()
        target_type = (target_type or "").strip()
        target_id = (target_id or "").strip()
        if not user_id or target_type not in _SUB_TARGET_TYPES or not target_id:
            return False

        session = get_meta_session()
        try:
            exists = session.query(ASUB.id).filter(
                ASUB.tenant_id == self._tenant_id,
                ASUB.user_id == user_id,
                ASUB.target_type == target_type,
                ASUB.target_id == target_id,
            ).first()
            if exists:
                return True
            session.add(ASUB(
                id=_hash_id(f"{self._tenant_id}|{user_id}|{target_type}|{target_id}"),
                tenant_id=self._tenant_id, user_id=user_id,
                target_type=target_type, target_id=target_id, created_at=_now(),
            ))
            session.commit()
            return True
        except IntegrityError:
            # 并发下两个请求同时插同一行 → 唯一键挡住，但**期望状态已经达成**，算成功
            session.rollback()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def remove_subscription(self, user_id: str, target_type: str, target_id: str) -> bool:
        """取消订阅。返回「是否真的删掉了一行」。"""
        from ..models.base import get_meta_session
        from ..models.alerts import AlertSubscription as ASUB

        session = get_meta_session()
        try:
            n = session.query(ASUB).filter(
                ASUB.tenant_id == self._tenant_id,
                ASUB.user_id == (user_id or "").strip(),
                ASUB.target_type == (target_type or "").strip(),
                ASUB.target_id == (target_id or "").strip(),
            ).delete()
            session.commit()
            return bool(n)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ── 受众解析（唯一实现，6 个发送调用点都走它）──

    def resolve_instances(self, channels: list[str], *, audience: str = "user",
                          initiator: str = "", target_type: str = "",
                          target_id: str = "",
                          owner_user_id: str = "") -> tuple[list[AlertChannel], list[dict]]:
        """把「渠道类型列表」解析成「要发哪几个渠道实例」（见设计 §4）。

        🔴 **入参是基本类型，不是 `AlertRule` 对象** —— 6 个调用点里只有
        `alerts/trigger.py` 手里有规则对象，其余（成本预警、两类巡检、爬虫三条链路）
        只有类型列表 + 配置字典。收基本类型才可能做到「所有调用点共用同一份解析」，
        这正是设计里「单一实现」的前提。

        返回 `(instances, notices)` 而不是自己写 AlertHistory：
        `AlertHistory` 还有 rule_id / rule_name / task_id / task_name 四个元数据字段，
        只有调用点知道该填什么。解析层若顺手写历史，这些字段就成了空串，
        「哪条规则、哪个任务」在告警历史里直接丢失。所以这里只**报告**发生了什么，
        由调用点盖好元数据后落库。

        `owner_user_id` 非空 = **个人规则**：收件人恒为规则所有者本人，
        ① 租户级基线 与 ② 订阅者/发起人两段**同时跳过**（详见下方 owner 分支）。

        - `instances` 按**实例 id** 去重（约束 2），调用方按序发送；
        - `notices` = `[{"channel", "owner_user_id", "status", "reason"}]`。
          `status` 两个取值：`'skipped'`（有人订阅了但他的个人实例没配好 —— 约束 1/5）
          与 `'failed'`（该渠道类型**一条记录都没产生**：租户级没启用且无人订阅）。
        """
        self._ensure_loaded()

        ch_types: list[str] = []
        for t in channels or []:
            if t and t not in ch_types:
                ch_types.append(t)

        out: list[AlertChannel] = []
        notices: list[dict] = []
        seen: set[str] = set()      # 按实例 id 去重，**不按 type**（约束 2）
        reported: set[str] = set()  # 已对哪些渠道类型留下记录（实例或跳过条）

        def _take(inst: AlertChannel | None) -> None:
            if inst and inst.enabled and inst.id not in seen:
                seen.add(inst.id)
                out.append(inst)
                reported.add(inst.type)

        def _note(ch_type: str, uid: str, reason: str, status: str = "skipped") -> None:
            reported.add(ch_type)
            notices.append({"channel": ch_type, "owner_user_id": uid,
                            "status": status, "reason": reason})

        def _personal_instance(t: str, uid: str, tenant_email) -> AlertChannel | None:
            """取 `uid` 的个人实例（含 email 借租户级 SMTP），`None` = 未配置/未启用。

            🔴 **两段共用（② 受众段 与 owner 段）**，所以它必须是助手的形状：
            email 借凭据那条**约束 5** 一旦被抄成两份，就必然有一份会漏掉 `_dc_replace`，
            而漏掉它 = 把租户级 SMTP 密码写进缓存里的个人实例，
            随后 `list_channels(uid)` 把它原样吐给前端。**措辞留给调用方**（两段的
            「为什么跳过了」说得不是一回事），这里只负责取实例。
            """
            inst = self.get_channel(t, uid)
            if not inst or not inst.enabled:
                return None
            if t == "email":
                if not tenant_email or not tenant_email.enabled:
                    return None
                # 约束 5：白名单式合并。**必须复制**（_dc_replace）而不是就地改 config ——
                # inst 是 self._channels 里的活对象，就地改会把租户级 SMTP 密码写进
                # 缓存里的个人实例，随后 list_channels('alice') 就会把它原样吐给前端。
                return _dc_replace(inst, config=_personal_email_config(
                    inst.config, tenant_email.config))
            return inst

        # 个人邮件要借租户级的 SMTP 凭据，先取一次（两段都要用；只有类型里真有 email 才取）
        tenant_email = self.get_channel("email", "") if "email" in ch_types else None

        if owner_user_id:
            # ── 个人规则（v0.99）：收件人**恒为规则所有者本人** ──────────────────────
            #
            # 🔴 ① 与 ② **两段同时跳过**，这不是优化而是语义本身：
            #   · 跳过 ① —— 否则私有规则会把消息捅进**全租户群**（租户级基线是无条件发的）；
            #   · 跳过 ② —— 否则会按 `订阅者 ∪ initiator` 投给**别人**。`initiator` 是
            #     **触发那一刻的 `task.created_by`**（`alerts/trigger.py`），不是规则的静态属性：
            #     一条 `scope_type='all'` 的私有规则会被任何人发起的任务触发，漏放这条
            #     就等于「别人跑一次任务，能让我的私有规则把消息发到他的个人渠道」。
            # 现有 `audience` 的两个取值都表达不了这个口径（'tenant' 反而更宽地发基线），
            # 所以它走的是**独立参数**而不是第三个 audience 取值。
            for t in ch_types:
                inst = _personal_instance(t, owner_user_id, tenant_email)
                if inst is None:
                    # 约束 1 的同一条理由：**不回落**。个人规则没有租户级兜底可言 ——
                    # 那正是它要避开的东西。
                    #
                    # ⚠️ 这里是 `failed` 而**不是** `skipped`（② 段那种）。同是「实例没配好」，
                    # 含义却相反：② 段里租户级基线已经在 ① 发过了，少发一份只是没加成；
                    # 个人规则**一条都没发出去**，用户得去配渠道才行。
                    # 用 `skipped` 会让历史屏把它渲染成「已抑制」（`AlertsView.vue` 的
                    # alertDetail 状态映射），读起来像「我们选择不打扰你」—— 与事实相反。
                    _note(t, owner_user_id,
                          f"你的个人渠道「{t}」未配置或未启用，本条告警**没有发出去**"
                          f"（个人规则只发本人、不回落租户级）",
                          status="failed")
                    continue
                _take(inst)
        else:
            # ① 租户级基线 —— **两种 audience 都发**（叠加语义，见 §3.3）
            for t in ch_types:
                _take(self.get_channel(t, ""))

            # ② 受众 = 显式订阅 ∪ 发起人种子（audience='tenant' = 系统级闸门，跳过这一步）
            if normalize_audience(audience) != "tenant":
                users = self.list_subscribers(target_type, target_id) if target_type else set()
                if initiator:
                    users.add(initiator)

                for uid in sorted(users):
                    if not uid:
                        continue
                    for t in ch_types:
                        inst = _personal_instance(t, uid, tenant_email)
                        if inst is None:
                            # 约束 1：**不回落**。回落没有意义 —— 租户级已在 ① 无条件发过了。
                            _note(t, uid, f"个人渠道「{t}」未配置或未启用，已跳过（不回落租户级）")
                            continue
                        _take(inst)

        # ③ 兜底：某类型**一条记录都没产生** → 记一条 failed。
        #    这是「我配了渠道怎么没收到」的另一半线索 —— 引入受众之前，源里写了 channels
        #    但渠道实例未启用会留下这行 failed（且让调用方闩锁）。受众改造不能把它弄丢：
        #    没有订阅者时（= 今天所有存量配置）这里的行为与改造前**逐字一致**。
        #    ⚠️ owner 段走不到这里：它对每个类型要么 `_take` 要么 `_note(..., failed)`，
        #    两者都会把该类型记进 `reported`。
        for t in ch_types:
            if t not in reported:
                _note(t, owner_user_id, "渠道未配置或未启用", status="failed")

        return out, notices

    # ── 规则 CRUD ──

    def list_rules(self, owner_user_id: str | None = None) -> list[AlertRule]:
        """**三态**作用域过滤（照 `list_channels(owner_user_id)` 的读法）：

        - `None`（默认）= **全部** —— 发送侧 `alerts/trigger.py` 用它，
          通用规则与**同租户每个人的个人规则**一起求值；
        - `""`          = 通用规则（租户级，全租户可见）；
        - `"<用户名>"`  = 该用户的个人规则。

        🔴 三个取值都有真实调用方，别把 `None` 和 `""` 合成一个 —— 合了之后
        发送侧就再也看不到个人规则，症状是「规则建好了、一条都不发」且毫无报错。
        """
        self._ensure_loaded()
        rules = [r for r in self._rules.values()
                 if owner_user_id is None or (r.owner_user_id or "") == owner_user_id]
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
            # 🔴 owner 也要拌进 hash：不拌的话，**两个用户在同一秒建一条同名规则**会算出
            # 同一个 id，第二个人的规则会把第一个人的**顶掉**（主键相同 = UPDATE 语义）。
            # 存量 id 不回填 —— `_hash_id` 只用于新建，老规则 id 保持原样即可。
            # 🔴 **tenant_id 同样必须拌**：`alert_rules.id` 是**全库单列主键**，不拌 tenant 的话
            # 「两个租户在同一秒建同名规则」会撞主键 —— `_channel_id` 与
            # `_ensure_default_templates` 一直都是这么写的，只有这一处漏了。
            rule.id = _hash_id(f"{self._tenant_id}|{rule.owner_user_id or ''}|{rule.name}|{_now()}")
        rule.created_at = rule.created_at or _now()
        rule.updated_at = _now()
        if not rule.sort_order:
            rule.sort_order = len(self._rules) + 1

        session = get_meta_session()
        try:
            row = AR(
                id=rule.id, tenant_id=self._tenant_id,
                owner_user_id=rule.owner_user_id or "", name=rule.name,
                enabled=rule.enabled, trigger_type=rule.trigger_type,
                trigger_config=rule.trigger_config,
                channels=rule.channels, audience=normalize_audience(rule.audience),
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
        # 🔴 `owner_user_id` **刻意不在白名单里** —— 归属创建后不可改。
        # 加进来就等于「一个 PUT 就能把别人的规则过继给自己」或反过来把私有规则
        # 推给全租户（`owner=''` = 通用 = 全租户可见 + 发租户级渠道）。
        # 作用域只能由路由层的 `_current_user` 在建/删时决定。
        allowed = {"name", "enabled", "trigger_type", "trigger_config",
                   "conditions", "condition_groups",
                   "channels", "audience", "notification_template",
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
            # 🔴 过滤结果**同时**喂 DB 与下面的内存镜像 —— 只过滤一边会让「重启用例绿、
            # 真机行为照旧」：镜像里那条规则仍是坏的，而 `check_and_trigger` 读的就是镜像。
            data = self._protect_patrol_fields(row.trigger_type, data)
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

    @staticmethod
    def _protect_patrol_fields(trigger_type: str, data: dict) -> dict:
        """巡检规则行：**静默保留**那几项能让它变成「任务失败就发」的字段。

        ### 拦的是什么

        规则编辑器（`frontend-extraction/src/views/AlertsView.vue`）保存时会做两件危险的事：
        ① `body.trigger_type = c.type || 'task_status'` —— 把类型改写成**第一条条件**的类型；
        ② `_normConds` 给**没有条件**的规则凭空造一条 `{type:'task_status',status:'failed'}`。
        巡检规则正是"没有条件"的那类，于是租户**点一下「编辑」再「保存」**，它就会变成一条
        「任务失败 ⇒ 通知全租户」的活规则，且界面上看起来完全正常。

        ### 为什么是静默保留而不是 400

        改渠道是**合法且预期**的操作（决定 1 的「可改」），而前端是把**整份 body** 发上来的
        —— 它没法只发改动的键。400 会让「可改」变成假的，用户看到的是「保存失败」。
        所以这里按**字段**收口：要改渠道请便，改不动那几项。

        判据取**库里那一行**的 `trigger_type`（不是 body 里的）—— 否则把
        `trigger_type` 一起送进来就能自己把护栏拆掉。
        """
        from .patrol import PATROL_TRIGGER_TYPES

        if trigger_type not in PATROL_TRIGGER_TYPES:
            return data
        return {k: v for k, v in data.items() if k not in _PATROL_PROTECTED_FIELDS}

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

    # ── 巡检规则行（惰性补种；配额/外部工具用量这两支的渠道归属）──

    def ensure_patrol_rule(self, kind: str) -> AlertRule | None:
        """取本租户的巡检规则行；**没有就补种一条**（幂等）。失败返回 `None`（调用方 fail-closed）。

        `kind` 只接受 `patrol.TENANT_PATROL_KINDS`（`quota` / `mcp_quota` / `datasource`）—— 磁盘是平台级，
        没有规则行，别在这里给它补一条（那会让同一块盘按租户各发一遍）。

        ### 🔴 判据是「逐条存在性」，与 `_ensure_default_templates` 的「整表为空」**刻意相反**

        那边说得很清楚：逐条判的话，管理员删掉的预设下次打开就会**复活**，比没有预设更困惑。
        这里恰恰要它复活 —— 这条行不是「预设」，它是**巡检的渠道容器**：没了的直接后果不是
        「用户少了一个可选项」，而是**该租户的配额预警静默失声**（渠道无处可取）。想关掉它请用
        `enabled`（`_send_patrol_alert` 会尊重停用）。

        ### 🔴 这行为什么按任务触发不了（两道独立闸，缺一不可）

        `alerts/trigger.py::check_and_trigger` 会遍历本租户**每一条**启用的规则，给它喂
        `ExtractionTask`。所以：

        - `trigger_type` 故意取 `"patrol_quota"` / `"patrol_mcp_quota"` —— **不在**它认识的
          `task_status/metric/quality/resource` 里 ⇒ `_match_single_cond` 落到 `return False`；
        - `scope_type` 故意取 `"patrol"` —— **不在** `_match_scope` 认识的 `{all, config, tag}` 里
          ⇒ 连条件都不用看。
        - `conditions` / `condition_groups` **必须为空**：这才是真正拦住「任务失败就发」的那道闸
          —— 上面两道只要有一道被绕开，非空条件就会让规则活过来（前端向导恰好会凭空造一条，
          所以 `update_rule` 里还有一道 `_protect_patrol_fields` 护栏）。

        ### 播种的渠道取平台现值

        为的是**行为保持不变**（设计稿 §7.2 的存量口径）：改造前该租户收到的就是
        `crawl_patrol_channels` 里那批渠道。平台串为空就播种成空 —— 那条行仍**可见**
        （用户能自己去界面上配渠道），只是暂时不发。
        """
        from .patrol import (
            PATROL_KINDS,
            PATROL_SCOPE_TYPE,
            TENANT_PATROL_KINDS,
            platform_patrol_channels,
        )

        spec = PATROL_KINDS.get(kind)
        if spec is None or not spec.tenant_level:
            logger.error("ensure_patrol_rule 只认租户级 kind %s，收到 %r", TENANT_PATROL_KINDS, kind)
            return None

        self._ensure_loaded()
        rid = _patrol_rule_id(self._tenant_id, kind)
        existing = self._rules.get(rid)
        if existing is not None:
            return existing

        try:
            rule = self.create_rule(AlertRule(
                id=rid, name=spec.name, owner_user_id="", enabled=True,
                # 排除、非任务的两道闸 —— 见 docstring，别"顺手"改成 task_status / all
                trigger_type=spec.trigger_type or "", trigger_config={},
                conditions=[], condition_groups=[],
                scope_type=PATROL_SCOPE_TYPE, scope_config={},
                # 平台串是**一支**列表（它不分 kind），播种时原样抄进两条行；此后各改各的
                channels=platform_patrol_channels(),
                audience="tenant",          # 与 `_send_patrol_alert` 硬编码的那一支同值
                notification_template="",   # 消息正文由巡检自己拼（带阈值/用量），不走模板
                suppress_interval=0, max_notifications=0,     # 巡检不走抑制/静默那一套
                escalate_threshold=0, escalate_to="",
            ))
        except Exception as e:
            # 建行失败（含并发补种撞主键）**绝不冒泡**：调用方会当成"没有规则行"而跳过本次告警，
            # 且不写去重键 ⇒ 下一轮重试。照 `_ensure_default_templates` 的吞异常口径。
            logger.warning("⚠️ 巡检规则补种失败（本轮按无规则处理）: tenant=%s kind=%s: %s: %s",
                           self._tenant_id, kind, type(e).__name__, e)
            return None
        logger.info("🛠 巡检规则补种: tenant=%s kind=%s id=%s channels=%s",
                    self._tenant_id, kind, rule.id, rule.channels)
        return rule

    # ── 规则模板 CRUD（v0.99）──
    #
    # ⚠️ **刻意不进内存缓存**（`self._rules` / `self._channels` 那套不适用）：模板是
    # 「读得少、写得少、但改了必须立刻看见」的管理员配置，为它再维护一份缓存失效面
    # 不划算。每次直读 DB —— 一个租户的模板是 10 条量级。
    #
    # `payload` 的键与 `AlertRule` / `routes_alerts._rule_from_body` **逐字一致**，
    # 所以「从模板预填 → 提交」不需要任何翻译层（这是这套设计最重要的一条约束：
    # 任何一处改名都会让模板静默丢字段，而不是报错）。

    def list_templates(self, *, include_disabled: bool = False) -> list[AlertRuleTemplate]:
        """列出模板。`include_disabled=False`（默认）只出 `enabled` 的 —— 「从模板新建」用；
        管理员的维护屏传 `True`，否则停用一条就再也看不见它、也删不掉。"""
        self._ensure_default_templates()
        from ..models.base import get_meta_session
        from ..models.alerts import AlertRuleTemplate as ART

        session = get_meta_session()
        try:
            q = session.query(ART).filter(ART.tenant_id == self._tenant_id)
            if not include_disabled:
                q = q.filter(ART.enabled.is_(True))
            rows = q.all()
        finally:
            session.close()
        out = [AlertRuleTemplate(
            id=r.id, name=r.name or "", description=r.description or "",
            enabled=bool(r.enabled), sort_order=r.sort_order or 0,
            payload=r.payload if r.payload else {},
            created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            updated_at=r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
        ) for r in rows]
        out.sort(key=lambda t: (t.sort_order, t.created_at))
        return out

    def get_template(self, template_id: str) -> AlertRuleTemplate | None:
        for t in self.list_templates(include_disabled=True):
            if t.id == template_id:
                return t
        return None

    def create_template(self, tpl: AlertRuleTemplate) -> AlertRuleTemplate:
        from ..models.base import get_meta_session
        from ..models.alerts import AlertRuleTemplate as ART

        if not tpl.id:
            tpl.id = _hash_id(f"tpl|{self._tenant_id}|{tpl.name}|{_now()}")
        if not tpl.sort_order:
            # 新模板排在最后（`list_templates` 升序）—— 内置预设占着 1..5，不该被插队。
            tpl.sort_order = (max((t.sort_order for t in self.list_templates(include_disabled=True)),
                                  default=0) + 1)
        session = get_meta_session()
        try:
            session.add(ART(
                id=tpl.id, tenant_id=self._tenant_id, name=tpl.name,
                description=tpl.description, enabled=bool(tpl.enabled),
                sort_order=tpl.sort_order, payload=tpl.payload or {},
                created_at=_now_dt(), updated_at=_now_dt(),
            ))
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
        return tpl

    def update_template(self, template_id: str, data: dict) -> bool:
        from ..models.base import get_meta_session
        from ..models.alerts import AlertRuleTemplate as ART

        allowed = {"name", "description", "enabled", "sort_order", "payload"}
        session = get_meta_session()
        try:
            row = session.query(ART).filter(
                ART.id == template_id, ART.tenant_id == self._tenant_id).first()
            if not row:
                return False
            for k, v in data.items():
                if k in allowed:
                    setattr(row, k, v)
            row.updated_at = _now_dt()
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete_template(self, template_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.alerts import AlertRuleTemplate as ART

        session = get_meta_session()
        try:
            n = session.query(ART).filter(
                ART.id == template_id, ART.tenant_id == self._tenant_id).delete()
            session.commit()
            return bool(n)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _ensure_default_templates(self) -> None:
        """该租户**一张模板都没有**时播种内置预设（幂等）。

        🔴 判据是「整表为空」而**不是**逐条 INSERT-IF-MISSING（后者见
        `_ensure_default_channels`）：逐条判的话，管理员删掉一条不想要的预设，
        下次任何人打开模板屏它都会**复活** —— 那比没有预设更让人困惑。
        代价是「全删光」之后会重新播种一次，这是有意的取舍：空模板库 ≈ 尚未初始化。

        🔴 各条 `operator` 的默认值**逐个照 `alerts/trigger.py _match_single_cond` 的分支**取
        （`quality` 是 `<`，其余是 `>`；`task_status` 无 threshold = 精确匹配状态）。
        写成统一的 `>` 会得到一条「读起来通顺、方向正好相反」的模板，而且不报任何错。
        """
        from ..models.base import get_meta_session
        from ..models.alerts import AlertRuleTemplate as ART

        session = get_meta_session()
        try:
            if session.query(ART.id).filter(ART.tenant_id == self._tenant_id).first():
                return
            now = _now_dt()
            for i, tpl in enumerate(_DEFAULT_TEMPLATES, start=1):
                session.add(ART(
                    id=_hash_id(f"tpl|{self._tenant_id}|{tpl['name']}|seed"),
                    tenant_id=self._tenant_id, name=tpl["name"],
                    description=tpl["description"], enabled=True, sort_order=i,
                    payload=tpl["payload"], created_at=now, updated_at=now,
                ))
            session.commit()
            logger.info(f"📋 alert_rule_templates 播种内置预设: tenant={self._tenant_id} "
                        f"count={len(_DEFAULT_TEMPLATES)}")
        except Exception as e:
            session.rollback()
            # 播种失败不该让「打开模板屏」整屏炸掉 —— 返回空列表，用户看到的是「还没有模板」
            logger.warning(f"⚠️ 规则模板播种失败（按空模板库呈现）: {e}")
        finally:
            session.close()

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
