"""告警通知 API —— 规则管理 + 渠道配置 + 历史查询。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Request

from ..alerts.store import get_alert_store, AlertRule, AlertChannel, AlertHistory
from ..alerts.patrol import (
    PATROL_KINDS, PATROL_TRIGGER_TYPES, TENANT_PATROL_KINDS, platform_patrol_channels,
)
from ..api.routes_extraction_utils import get_tenant, _require_role, _log

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/alerts", tags=["alerts"])






# ═══════════════════════════════════════════════════════════
# 通知渠道
# ═══════════════════════════════════════════════════════════

# 读侧摘掉（不是掩码）的配置键 —— **列表接口对所有角色都摘**。
# 🔴 读侧摘、写侧照单全收 = 静默抹掉凭据：前端是「读回来 → 编辑 → 原样 PUT 回」，
# 管理员打开邮件卡片时 config 里根本没有 password，保存一次（哪怕只改「启用」）密码就没了。
# 所以写侧必须把「没带」当「不改」，见 `_preserve_hidden_credentials`。
#
# `sign_key`（飞书签名密钥）v0.93 补入：它与 webhook 地址配合可伪造群消息，是凭据不是配置。
# 此前**只有详情接口对非管理员摘它**，列表接口漏了 → 任何 analyst 都能从列表拿到。
# 摘了不会伤功能：飞书发送器读的是库里的 config（`senders.py:174`），不走 API 往返。
# 代价与 password 同款：**没法把已配的签名密钥清空**（清空与「没动」在表单上是同一个状态）。
#
# `access_key`（短信的阿里云 AK）**刻意不在**此列：短信渠道两个前端都没有表单、库里也没有
# 存量（`_ensure_default_channels` 给的 config 是 `{}`），现在加只是给将来补表单时多埋一个
# 静默坑。真要给短信补表单时，连同它一起处理（同 PRECEDENT：`routes_extraction_utils.py`
# 的 `_SENSITIVE_KEYS` 已经把 `access_key` 算作敏感）。
_HIDDEN_CONFIG_KEYS = ("password", "secret_key", "secret", "sign_key")


def _strip_config(config: dict) -> dict:
    return {k: v for k, v in config.items() if k not in _HIDDEN_CONFIG_KEYS}


def _preserve_hidden_credentials(existing, body: dict) -> dict:
    """把读侧隐藏、本次请求又没带的凭据键，从存量配置里补回来。

    「没带」= 缺失、空串、None —— 前两种就是前端往返的形态（它拿到的 config 里没有这个键，
    用户不重填就一直是缺失），第三种兜住显式传空。
    带了非空新值则照写：只兜「没带」，不拦正常改密码。
    代价：**没法把已配的密码清空**（清空与「没动」在表单上是同一个状态）。可以接受 ——
    清 SMTP 密码不是真实工作流，真要清就先删掉渠道重配。
    """
    incoming = body.get("config")
    if existing is None or not isinstance(incoming, dict):
        return body
    config = dict(incoming)
    for key in _HIDDEN_CONFIG_KEYS:
        if not config.get(key) and existing.config.get(key):
            config[key] = existing.config[key]
    return {**body, "config": config}


# 渠道 config 里指向**服务端出站请求**的键：wecom / feishu 用 `webhook_url`，通用 webhook 用 `url`。
# 刻意**不含** `smtp_host`：企业内网邮件中继（smtp.corp.local）是合法且常见的配置，
# 且 email 渠道只有 admin 能配 —— 拿它做内网拦截会误伤真实部署。
_URL_CONFIG_KEYS = ("webhook_url", "url")


def _reject_internal_channel_targets(config) -> None:
    """渠道地址指向内网 / 非 http(s) → 400。判据全部复用 `crawl/security.py`，不另写一套。

    与采集源校验（`crawl/routes.py:304` 的 `_internal_target_block`）**同源**：同一个
    `find_internal_targets` → `extract_host` + `is_internal_host`，同一个
    `CRAWL_ALLOW_INTERNAL_TARGETS` 开关，连开头那句「开关为真直接 return」都一样
    （刻意不新写一套判据 —— 两个入口对同一件事给出不同答案是更坏的结果）。

    ⚠️ 边界：这是**写侧**闸门。发送侧（`alerts/senders.py`）刻意不加拦截 ——
    升级前已存的内网 webhook 照常投递，不会被升级动作静默掐断，只是下次保存时被拦下。
    """
    from ..config import settings
    if settings.crawl_allow_internal_targets:
        return  # 自托管内网部署：与采集源共用一个开关，不另设配置面
    from ..crawl.security import find_internal_targets

    cfg = config if isinstance(config, dict) else {}
    values = [cfg.get(k) for k in _URL_CONFIG_KEYS]

    # scheme 先判：`file:///etc/passwd` 这类 extract_host 取不出主机名，会从内网判定里溜过去。
    bad_scheme = [v for v in values
                  if isinstance(v, str) and v.strip()
                  and not v.strip().lower().startswith(("http://", "https://"))]
    if bad_scheme:
        raise HTTPException(status_code=400,
                            detail="渠道地址必须是 http(s)：" + "、".join(bad_scheme[:3]))

    bad = find_internal_targets(values)
    if bad:
        raise HTTPException(status_code=400,
                            detail="渠道地址指向内网/私有网段（SSRF 防护已启用）：" + "、".join(bad[:3]))


@router.get("/channels")
async def list_channels(request: Request):
    """列出所有通知渠道配置。"""
    _require_role(request, "analyst")
    store = get_alert_store(get_tenant(request))
    channels = store.list_channels()
    return {"channels": [
        {"type": c.type, "name": c.name, "enabled": c.enabled,
         "config": _strip_config(c.config),
         "connected": c.connected, "status_msg": c.status_msg}
        for c in channels
    ]}


@router.get("/channels/{channel_type}")
async def get_channel(channel_type: str, request: Request):
    """获取单个渠道配置详情（仅 admin 可查看敏感字段）。"""
    _require_role(request, "analyst")
    ch = get_alert_store(get_tenant(request)).get_channel(channel_type)
    if not ch:
        raise HTTPException(status_code=404, detail="渠道不存在")
    role = request.scope.get("role", "")
    config = ch.config
    # 非管理员摘掉同一组键 —— **复用 `_HIDDEN_CONFIG_KEYS` 而不是再抄一份字面量**：
    # 原先这里手抄的四个键比常量多了 `sign_key`，正是那次漂移让列表接口漏了它。
    if role not in ("admin", "super_admin"):
        config = _strip_config(config)
    return {"type": ch.type, "name": ch.name, "enabled": ch.enabled,
            "config": config, "connected": ch.connected, "status_msg": ch.status_msg}


@router.put("/channels/{channel_type}")
async def update_channel(channel_type: str, request: Request):
    """更新通知渠道配置。"""
    _require_role(request, "admin")
    body = await request.json()
    store = get_alert_store(get_tenant(request))
    body = _preserve_hidden_credentials(store.get_channel(channel_type), body)
    _reject_internal_channel_targets(body.get("config"))
    result = store.update_channel(channel_type, body)
    if not result:
        raise HTTPException(status_code=404, detail="渠道不存在")
    _log(request, "告警渠道配置", f"更新 {channel_type}")
    logger.info(f"告警渠道更新: type={channel_type}")
    return {"status": "ok"}


@router.post("/channels/{channel_type}/test")
async def test_channel(channel_type: str, request: Request):
    """测试渠道连接。前端约定返回 {ok, msg}。"""
    _require_role(request, "admin")
    from ..alerts.senders import send_alert
    from ..alerts.store import get_alert_store
    store = get_alert_store(get_tenant(request))
    ch = store.get_channel(channel_type)
    if not ch:
        raise HTTPException(status_code=404, detail="渠道不存在")
    if not ch.enabled:
        return {"ok": False, "msg": "渠道未启用"}
    result = await send_alert(channel_type, ch, "OctoEver 连接测试", timeout=10.0)
    if result.get("success"):
        # 测试结果写回渠道记录，前端卡片状态灯据此变色
        store.update_channel(channel_type, {"connected": True, "status_msg": ""})
        return {"ok": True, "msg": "连接正常"}
    store.update_channel(channel_type, {"connected": False, "status_msg": result.get("error") or "连接失败"})
    return {"ok": False, "msg": result.get("error") or "连接失败"}


# ═══════════════════════════════════════════════════════════
# 我的渠道（个人作用域，P1）
# ═══════════════════════════════════════════════════════════

def _current_user(request: Request) -> str:
    """当前登录用户名 —— 个人渠道的 owner 作用域。

    🔴 取不到时**必须报错**，绝不能回落空串：空串 = 租户级，
    静默回落等于把「我的渠道」写进全租户渠道（唯一键 (tenant, owner, type) 会顶掉别人那行）。
    """
    username = (request.scope.get("username") or "").strip()
    if not username:
        raise HTTPException(status_code=400, detail="无法识别当前用户")
    return username


def _channel_payload(c: AlertChannel) -> dict:
    return {"type": c.type, "name": c.name, "enabled": c.enabled,
            "config": c.config, "connected": c.connected, "status_msg": c.status_msg}


_PERSONAL_EMAIL_TEST_MSG = "个人邮件渠道沿用租户级 SMTP 服务器，连接测试请在租户级「邮件」渠道上做"


@router.get("/my-channels")
async def list_my_channels(request: Request):
    """列出**当前用户**的个人通知渠道实例。

    v0.98 起**降到 viewer+**（此前 v0.91 起要 analyst+）—— 个人通知渠道是**自服务**功能，
    与「我的消耗」（`/cost/my-usage`）同一定位：低权限用户配置自己的通知偏好天经地义。
    v0.91 抬到 analyst+ 的理由是「渠道 config 里的地址是**服务端出站请求的目标**，
    无门槛 = 任何 viewer 都能让服务器替自己打内网」—— 但那个风险的**正解是修地址闸门**，
    而不是按角色关门：本文件写侧的 `_reject_internal_channel_targets` 才是 SSRF 判据，
    它在 v0.98 已随共享库 `crawl/security.py` 补上了十进制/十六进制/八进制/短式 IPv4
    四种绕过（见那条提交）。角色门不再充当 SSRF 的替代品。

    作用域与角色是**两个正交的闸门**：这里作用域仍被 `_current_user` 钉死成请求者自己。
    未配置的类型也返回（与租户级同一套 5 张卡）。

    与 `/channels` 的差别：**config 原样返回、不摘敏感键** —— 那是本人自己填的值，
    摘掉会让「打开编辑器→保存」这一轮把凭据静默抹掉（`/channels` 现在就吃这个亏）。
    """
    _require_role(request, "viewer")
    store = get_alert_store(get_tenant(request))
    return {"channels": [_channel_payload(c) for c in store.list_channels(_current_user(request))]}


@router.get("/my-channels/{channel_type}")
async def get_my_channel(channel_type: str, request: Request):
    """当前用户的单个渠道详情。"""
    _require_role(request, "viewer")
    ch = get_alert_store(get_tenant(request)).get_channel(channel_type, _current_user(request))
    if not ch:
        raise HTTPException(status_code=404, detail="渠道不存在")
    return _channel_payload(ch)


@router.put("/my-channels/{channel_type}")
async def update_my_channel(channel_type: str, request: Request):
    """保存当前用户的个人渠道配置。

    写侧照常过 `_reject_internal_channel_targets` —— 那才是 SSRF 的判据（见 `/my-channels` docstring）。
    """
    _require_role(request, "viewer")
    owner = _current_user(request)
    body = await request.json()
    store = get_alert_store(get_tenant(request))
    # `/my-channels` 的读侧目前不摘任何键，所以这一层眼下是空转 ——
    # 留着是为了让「读侧摘掉的键，写侧不得当删除」成为**这条写路径的固有性质**，
    # 而不是依赖「读侧恰好没摘」这个当下事实。
    body = _preserve_hidden_credentials(store.get_channel(channel_type, owner), body)
    _reject_internal_channel_targets(body.get("config"))
    result = store.update_channel(channel_type, body, owner)
    if not result:
        raise HTTPException(status_code=404, detail="渠道不存在")
    _log(request, "个人告警渠道", f"更新 {channel_type}")
    logger.info(f"个人告警渠道更新: tenant={get_tenant(request)} owner={owner} type={channel_type}")
    return {"status": "ok"}


@router.post("/my-channels/{channel_type}/test")
async def test_my_channel(channel_type: str, request: Request):
    """测试个人渠道连接。前端约定返回 {ok, msg}。"""
    _require_role(request, "viewer")
    from ..alerts.senders import send_alert

    owner = _current_user(request)
    store = get_alert_store(get_tenant(request))
    ch = store.get_channel(channel_type, owner)
    if not ch:
        raise HTTPException(status_code=404, detail="渠道不存在")
    if not ch.enabled:
        return {"ok": False, "msg": "渠道未启用"}
    if channel_type == "email":
        # 个人邮件实例只存收件人，SMTP 服务器在租户级实例上 —— 拿它直发必然失败，
        # 与其回一句费解的连接错误，不如如实说清去哪测。
        return {"ok": False, "msg": _PERSONAL_EMAIL_TEST_MSG}
    result = await send_alert(channel_type, ch, "OctoEver 连接测试", timeout=10.0)
    if result.get("success"):
        store.update_channel(channel_type, {"connected": True, "status_msg": ""}, owner)
        return {"ok": True, "msg": "连接正常"}
    store.update_channel(channel_type,
                         {"connected": False, "status_msg": result.get("error") or "连接失败"}, owner)
    return {"ok": False, "msg": result.get("error") or "连接失败"}


# ═══════════════════════════════════════════════════════════
# 告警规则
# ═══════════════════════════════════════════════════════════
#
# 规则有**两个作用域**，判据在 `owner_user_id`（v0.99 引入，此前规则只有租户级）：
#   · `''`    = **通用规则** —— 全租户可见、analyst+ 维护、发租户级渠道 + 订阅者/发起人；
#   · 非空值 = **个人规则** —— 只有本人可见、editor+ 自建、**只发本人的个人渠道**。
#
# 两组端点的分界**不是「读还是写」，而是「作用域有没有被 `_current_user` 钉死」**
# （与 `/channels` vs `/my-channels`、`/subscriptions` 同一口径）。

def _rule_payload(r) -> dict:
    """规则行 → 前端 payload。

    🆕 两个**派生键**（不加列）——巡检规则行（`alerts/patrol.py`）在列表里得说人话：

    - `is_system`：`trigger_type` 落在 `PATROL_TRIGGER_TYPES` 里。前端据此把它标成系统规则
      并**不再渲染条件编辑器**（那两行的条件由平台维护，界面上改不动、也不该让用户以为能改）。
    - `trigger_label`：中文名取自 `PATROL_KINDS`。**只在服务端定义一处** —— 前端
      `typeMap` 里再抄一份就是第二个事实源，必然漂移。

    ⚠️ 别把 `is_system` 当成权限判据：它只是显示提示。真正的护栏在
    `AlertStore._protect_patrol_fields`（写侧按库里那行的 `trigger_type` 判定）。
    """
    from ..alerts.patrol import PATROL_KINDS, PATROL_TRIGGER_TYPES

    spec = next((k for k in PATROL_KINDS.values() if k.trigger_type == r.trigger_type), None)
    return {"id": r.id, "name": r.name, "enabled": r.enabled,
            "is_system": r.trigger_type in PATROL_TRIGGER_TYPES,
            "trigger_label": (spec.name if spec else ""),
            "owner_user_id": r.owner_user_id or "",
            "trigger_type": r.trigger_type, "trigger_config": r.trigger_config,
            "channels": r.channels, "audience": r.audience,
            "notification_template": r.notification_template,
            "scope_type": r.scope_type, "scope_config": r.scope_config,
            "suppress_interval": r.suppress_interval, "max_notifications": r.max_notifications,
            "escalate_threshold": r.escalate_threshold, "escalate_to": r.escalate_to,
            "sort_order": r.sort_order,
            "conditions": r.conditions,
            "condition_groups": r.condition_groups,
            "created_at": r.created_at, "updated_at": r.updated_at}


def _require_rule_in_scope(store, rule_id: str, owner_user_id: str):
    """取出规则并**钉死作用域**，不符就 404（不是 403）。

    🔴 用 404 而不是 403 是有意的：403 等于承认「这条 id 存在，只是不归你」，
    任何人拿 id 试一遍就能枚举出别人建了哪些私有规则（连名字都能从 403/404 的差异里问出来）。
    「不存在」与「不归你」在调用方看来必须是同一件事。

    这是**唯一的**作用域判据 —— 上面 `/rules` 组传 `""`（只要通用规则），
    下面 `/my-rules` 组传 `_current_user(request)`（只要本人的）。两处都别自己再写一遍比较。
    """
    rule = store.get_rule(rule_id)
    if not rule or (rule.owner_user_id or "") != owner_user_id:
        return None
    return rule


@router.get("/rules")
async def list_rules(request: Request):
    """列出**通用规则**（`owner_user_id == ''`）。

    ⚠️ 个人规则**不在这里** —— 走 `GET /my-rules`。这不是过滤得太狠：
    通用规则是「全租户都照它发」的公共资产，个人规则是私有的，
    两者在界面上就是两个屏（见 `AlertsView.vue` 的作用域切换）。

    🆕 读之前**惰性补种**两条巡检规则（配额 / 外部工具用量）⇒ 租户一打开这个屏就看得见它们。
    🔴 补种**刻意放这里**，不放 `store.list_rules`：发送侧 `alerts/trigger.py` 用
    `list_rules()`（`None`），每次任务状态变化都会多两次存在性查询，而那个屏根本不需要它们。
    """
    _require_role(request, "analyst")
    store = get_alert_store(get_tenant(request))
    for _kind in TENANT_PATROL_KINDS:
        store.ensure_patrol_rule(_kind)
    return {"rules": [_rule_payload(r) for r in store.list_rules("")]}


_DEFAULT_RULE_TEMPLATE = (
    "📢 任务告警\n\n任务名称：{{taskName}}\n执行状态：{{status}}\n触发时间：{{time}}\n\n"
    "执行结果：成功 {{successCount}} / 失败 {{failedCount}} / 总计 {{totalCount}}\n"
    "完成进度：{{progressPct}}\n总耗时：{{duration}}（平均 {{avgDuration}}/条）\n\n"
    "详情链接：{{detailUrl}}"
)


def _rule_from_body(body: dict, owner_user_id: str = "") -> AlertRule:
    """请求体 → `AlertRule`（两个作用域的创建端点共用）。

    `owner_user_id` 由**调用方**给：通用规则传 `""`，个人规则传 `_current_user(request)`。
    🔴 **绝不从 body 读** —— 从 body 读就等于「谁都能给别人建一条以他名义发的规则」，
    与订阅那半「user_id 绝不从 body 读」（`routes_alerts.py` 订阅段的注释）是同一条铁律。
    """
    name = (body.get("name") or "").strip()
    if not name or len(name) < 2 or len(name) > 50:
        raise HTTPException(status_code=400, detail="规则名称 2-50 字")
    return AlertRule(
        owner_user_id=owner_user_id,
        name=name,
        enabled=body.get("enabled", True),
        trigger_type=body.get("trigger_type", "task_status"),
        trigger_config=body.get("trigger_config", {}),
        channels=body.get("channels", []),
        # 受众闸门。缺省 'user' —— 零订阅时与 'tenant' 等价，不是静默行为变更（设计 §3.2）。
        # ⚠️ 对个人规则（owner 非空）**无意义**，投递时被忽略（见 `resolve_instances` 的 owner 分支）。
        audience=body.get("audience", "user"),
        notification_template=body.get("notification_template") or _DEFAULT_RULE_TEMPLATE,
        scope_type=body.get("scope_type", "all"),
        scope_config=body.get("scope_config", {}),
        suppress_interval=body.get("suppress_interval", 30),
        max_notifications=body.get("max_notifications", 1),
        escalate_threshold=body.get("escalate_threshold", 0),
        escalate_to=body.get("escalate_to", ""),
        conditions=body.get("conditions", []),
        condition_groups=body.get("condition_groups", []),
    )


@router.post("/rules")
async def create_rule(request: Request):
    """创建**通用规则**（全租户可见，发租户级渠道）。个人规则见 `POST /my-rules`。"""
    _require_role(request, "analyst")
    body = await request.json()
    result = get_alert_store(get_tenant(request)).create_rule(_rule_from_body(body, ""))
    _log(request, "创建告警规则", result.name)
    logger.info(f"告警规则创建: name={result.name} id={result.id}")
    return {"status": "ok", "id": result.id}


@router.put("/rules/{rule_id}")
async def update_rule(rule_id: str, request: Request):
    """更新**通用规则**。个人规则一律 404（走 `PUT /my-rules/{rule_id}`）。"""
    _require_role(request, "analyst")
    store = get_alert_store(get_tenant(request))
    if not _require_rule_in_scope(store, rule_id, ""):
        raise HTTPException(status_code=404, detail="规则不存在")
    body = await request.json()
    body.pop("owner_user_id", None)   # 归属不可改（store 的白名单也不收，这里挡一层是明说）
    if not store.update_rule(rule_id, body):
        raise HTTPException(status_code=404, detail="规则不存在")
    _log(request, "更新告警规则", rule_id)
    logger.info(f"告警规则更新: id={rule_id}")
    return {"status": "ok"}


@router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: str, request: Request):
    """删除**通用规则**。个人规则一律 404（走 `DELETE /my-rules/{rule_id}`）。"""
    _require_role(request, "admin")
    store = get_alert_store(get_tenant(request))
    if not _require_rule_in_scope(store, rule_id, ""):
        raise HTTPException(status_code=404, detail="规则不存在")
    if not store.delete_rule(rule_id):
        raise HTTPException(status_code=404, detail="规则不存在")
    _log(request, "删除告警规则", rule_id)
    logger.info(f"告警规则删除: id={rule_id}")
    return {"status": "deleted"}


@router.post("/rules/reorder")
async def reorder_rules(request: Request):
    """重排**通用规则**顺序。个人规则的 id 直接丢掉，不报错也不生效。"""
    _require_role(request, "analyst")
    body = await request.json()
    store = get_alert_store(get_tenant(request))
    # 只放行通用规则：`reorder_rules` 只按 id+tenant 更新，不筛的话 analyst 能改到
    # 别人的个人规则的 sort_order（不算越权改内容，但没必要留这个口子）。
    tenant_ids = {r.id for r in store.list_rules("")}
    rule_ids = [rid for rid in (body.get("rule_ids") or []) if rid in tenant_ids]
    store.reorder_rules(rule_ids)
    logger.info(f"告警规则排序: count={len(rule_ids)}")
    return {"status": "ok"}


# ═══════════════════════════════════════════════════════════
# 我的规则（个人作用域，v0.99）
# ═══════════════════════════════════════════════════════════
#
# 作用域与角色是**两个正交的闸门**（同 `/my-channels`）：这里作用域被 `_current_user`
# 钉死成本人，角色门是 editor+（`alert_personal`）。
#
# 一条个人规则「只有本人可见」与「只发给本人」是**同一个 `owner_user_id` 的两面**：
#   · 可见性 —— 这些端点只列出/只放行 `owner == 我` 的行，`GET /rules` 反向排除它们，
#     `/alerts/targets` 也按归属过滤（否则私有规则的名字会泄给全租户）；
#   · 投递 —— `alerts/trigger.py` 把 `rule.owner_user_id` 透传给 `resolve_instances`，
#     那里**同时跳过**租户级基线与订阅者/发起人两段（见该函数的 owner 分支）。
# 只做前者不做后者 = 私有规则照样捅进全租户群；只做后者不做前者 = 名字先泄了。

@router.get("/my-rules")
async def list_my_rules(request: Request):
    """列出**当前用户**的个人告警规则。"""
    _require_role(request, "editor")
    store = get_alert_store(get_tenant(request))
    return {"rules": [_rule_payload(r) for r in store.list_rules(_current_user(request))]}


@router.post("/my-rules")
async def create_my_rule(request: Request):
    """创建个人规则。**归属由登录身份钉死**，body 里的 `owner_user_id` 一律忽略。"""
    _require_role(request, "editor")
    owner = _current_user(request)
    body = await request.json()
    store = get_alert_store(get_tenant(request))
    result = store.create_rule(_rule_from_body(body, owner))
    _log(request, "创建个人告警规则", result.name)
    logger.info(f"个人告警规则创建: tenant={get_tenant(request)} owner={owner} id={result.id}")
    return {"status": "ok", "id": result.id}


@router.put("/my-rules/{rule_id}")
async def update_my_rule(rule_id: str, request: Request):
    """更新**自己的**个人规则。非本人（或通用规则）→ 404。"""
    _require_role(request, "editor")
    store = get_alert_store(get_tenant(request))
    if not _require_rule_in_scope(store, rule_id, _current_user(request)):
        raise HTTPException(status_code=404, detail="规则不存在")
    body = await request.json()
    body.pop("owner_user_id", None)   # 归属不可改（同上）
    if not store.update_rule(rule_id, body):
        raise HTTPException(status_code=404, detail="规则不存在")
    _log(request, "更新个人告警规则", rule_id)
    return {"status": "ok"}


@router.delete("/my-rules/{rule_id}")
async def delete_my_rule(rule_id: str, request: Request):
    """删除**自己的**个人规则。editor+ **不需要 admin** —— 这是个人的东西。"""
    _require_role(request, "editor")
    store = get_alert_store(get_tenant(request))
    if not _require_rule_in_scope(store, rule_id, _current_user(request)):
        raise HTTPException(status_code=404, detail="规则不存在")
    if not store.delete_rule(rule_id):
        raise HTTPException(status_code=404, detail="规则不存在")
    _log(request, "删除个人告警规则", rule_id)
    return {"status": "deleted"}


@router.get("/my-history")
async def list_my_history(request: Request, days: int = Query(30), limit: int = Query(50)):
    """**我的个人规则**产生的告警历史。

    没有它，编辑者建完规则就永远看不到它有没有发出去 —— `GET /alerts/history` 是全租户
    视角、analyst+，而那正是编辑者够不到的那一档（哪怕只看自己的）。

    过滤口径：`alert_history` **没有 owner 列**（行上的身份只有 `rule_id`），
    所以这里按「我的个人规则 id 集合」反查。`alerts/trigger.py` 对所有条目
    （含 skipped / failed 的 notice）都盖了 `rule_id`，所以配了渠道却没配好那一条
    也查得到 —— 那正是最需要被看到的一条。
    """
    _require_role(request, "editor")
    store = get_alert_store(get_tenant(request))
    my_ids = {r.id for r in store.list_rules(_current_user(request))}
    hist = [h for h in store.list_history(days=days, limit=1000) if h.rule_id in my_ids]
    return {"history": [
        {"id": h.id, "rule_id": h.rule_id, "rule_name": h.rule_name,
         "task_id": h.task_id, "task_name": h.task_name,
         "triggered_at": h.triggered_at, "channel": h.channel,
         "status": h.status, "message": h.message, "error": h.error,
         "created_at": h.created_at}
        for h in hist[:limit]
    ]}


# ═══════════════════════════════════════════════════════════
# 规则模板库（v0.99）—— 纯草稿，不参与求值
# ═══════════════════════════════════════════════════════════
#
# 模板 → 规则的唯一通路是**用户在前端确认后**另存一条自己的个人规则（与既有的
# 「复制规则」同一个手法，`AlertsView.vue` 的 `copyAlertRule`）。所以这里**没有任何
# 写进 `alert_rules` 的路径** —— 模板永远变不成一条会自己发消息的规则。
#
# 角色门：读 editor+（它服务的正是「从模板新建个人规则」那个人）；维护 admin+。
# 预设由 `store._ensure_default_templates()` 在首次读取时播种，故「管理员可维护」
# 与「开箱有东西可用」不矛盾。

def _template_payload(t) -> dict:
    return {"id": t.id, "name": t.name, "description": t.description,
            "enabled": t.enabled, "sort_order": t.sort_order,
            "payload": t.payload or {},
            "created_at": t.created_at, "updated_at": t.updated_at}


@router.get("/rule-templates")
async def list_rule_templates(request: Request, include_disabled: bool = Query(False)):
    """列出规则模板。默认只出启用的；`?include_disabled=true`（管理员维护屏）连停用的一起出。

    ⚠️ `include_disabled=true` **不额外要 admin**：停用的模板内容不是机密（它只是一份规则草稿），
    而维护屏要看得见才删得掉。写侧才需要 admin。
    """
    _require_role(request, "editor")
    store = get_alert_store(get_tenant(request))
    return {"templates": [_template_payload(t)
                          for t in store.list_templates(include_disabled=include_disabled)]}


@router.post("/rule-templates")
async def create_rule_template(request: Request):
    """新增模板（admin+）。"""
    _require_role(request, "admin")
    body = await request.json()
    from ..alerts.store import AlertRuleTemplate
    name = (body.get("name") or "").strip()
    if not name or len(name) > 64:
        raise HTTPException(status_code=400, detail="模板名称 1-64 字")
    tpl = AlertRuleTemplate(name=name,
                            description=(body.get("description") or "")[:255],
                            enabled=body.get("enabled", True),
                            sort_order=int(body.get("sort_order") or 0),
                            payload=body.get("payload") or {})
    out = get_alert_store(get_tenant(request)).create_template(tpl)
    _log(request, "新增规则模板", out.name)
    return {"status": "ok", "id": out.id}


@router.put("/rule-templates/{template_id}")
async def update_rule_template(template_id: str, request: Request):
    """更新模板（admin+）。`id` / `tenant_id` 不在白名单里，改不了归属。"""
    _require_role(request, "admin")
    body = await request.json()
    if not get_alert_store(get_tenant(request)).update_template(template_id, body):
        raise HTTPException(status_code=404, detail="模板不存在")
    _log(request, "更新规则模板", template_id)
    return {"status": "ok"}


@router.delete("/rule-templates/{template_id}")
async def delete_rule_template(template_id: str, request: Request):
    """删除模板（admin+）。

    ⚠️ 删掉最后一条之后**不会**立刻重新播种（播种发生在 **`list_templates` 里**，
    即下一次*读*）。所以删光再刷新就会看到内置预设回来 —— 这是 `_ensure_default_templates`
    的有意取舍（判据是「整表为空」，空模板库 ≈ 尚未初始化），不是 bug；管理员若只想去掉
    其中一条，其余几条还在时删掉的那条**不会**复活。
    """
    _require_role(request, "admin")
    if not get_alert_store(get_tenant(request)).delete_template(template_id):
        raise HTTPException(status_code=404, detail="模板不存在")
    _log(request, "删除规则模板", template_id)
    return {"status": "deleted"}


# ═══════════════════════════════════════════════════════════
# 告警订阅（受众的唯一显式来源）
# ═══════════════════════════════════════════════════════════
#
# 订阅是**纯个人行为**：写入一律用 `_current_user(request)` 钉死作用域，
# **user_id 绝不从 body 读** —— 否则任何人都能给别人的名字插订阅行。
# 角色门的分界线是**作用域是不是被 `_current_user` 钉死**，不是「读还是写」：
#   · 个人自服务（本组 + `/my-channels` 全组 + `/targets`）→ **viewer+**
#   · 租户级（`/channels`、`/rules`、`GET /subscriptions` 全租户名单、`/history` 全组）→ **analyst+**
#   · 个人规则（`/my-rules` 全组 + `/my-history`，见 `alert_personal`）→ **editor+**
#     —— 作用域同样被 `_current_user` 钉死，只是能力更重：订个通知渠道 ≠ 定义一条
#     「什么时候算异常」的判据，所以它比上面那半高一档，而不是跟着 viewer+。
# v0.91 曾把整个 /alerts 读侧统一抬到 analyst+，代价是 viewer/editor 连自己的通知偏好都配不了；
# v0.98 把个人那一半放回来（SSRF 的风险改由写侧地址闸门承担，见 `/my-channels` docstring）；
# v0.99 在其上再加**个人规则**这一档（editor+），三档的判据始终是同一个：
# **作用域有没有被 `_current_user` 钉死**，越钉越死 → 越可以放开给低角色，能力越重 → 门槛越高。

@router.get("/subscriptions/mine")
async def list_my_subscriptions(request: Request):
    """我订阅了哪些告警目标（rule / source / cost_model）。"""
    _require_role(request, "viewer")
    store = get_alert_store(get_tenant(request))
    return {"subscriptions": store.list_subscriptions(_current_user(request))}


@router.post("/subscriptions")
async def add_subscription(request: Request):
    """订阅一个告警目标。**幂等** —— 重复订阅返回 ok 而不是报错。"""
    _require_role(request, "viewer")
    body = await request.json()
    store = get_alert_store(get_tenant(request))
    target_type = str(body.get("target_type") or "")
    target_id = str(body.get("target_id") or "")

    # 🔴 **个人规则不可订阅**（v0.99）。`store.add_subscription` 不校验目标是否存在/可见，
    # 不堵的话任何人知道 rule id 就能插一行订阅 —— 虽然个人规则恒发本人、这行订阅在投递上
    # 完全无效（`resolve_instances` 的 owner 分支跳过 ② 段），但它会污染
    # `GET /subscriptions?target_type=rule&target_id=…` 的名单，也会让人在界面上以为自己「订上了」。
    # 语义上没有意义的行为，在最靠近写入的地方拒掉。
    #
    # ⚠️ 这里**直接 `get_rule` 而不是 `_require_rule_in_scope(store, id, "")`**：后者对
    # 「不存在的 id」也返回 None，照它写会把「订阅一个不存在的规则」从**允许**（现状：留下死行）
    # 变成 400 —— 那是另一件事，别顺手改掉。只在「规则确实存在且属于某人」时拒。
    if target_type == "rule" and target_id:
        rule = store.get_rule(target_id)
        if rule and (rule.owner_user_id or ""):
            raise HTTPException(status_code=400,
                                detail="个人规则只通知规则所有者本人，无需订阅")
    ok = store.add_subscription(_current_user(request), target_type, target_id)
    if not ok:
        raise HTTPException(status_code=400,
                            detail="target_type 必须是 rule / source / cost_model 之一，且 target_id 不能为空")
    return {"status": "ok"}


@router.delete("/subscriptions")
async def remove_subscription(request: Request, target_type: str = Query(""),
                              target_id: str = Query("")):
    """取消订阅（只能取消自己的）。"""
    _require_role(request, "viewer")
    store = get_alert_store(get_tenant(request))
    ok = store.remove_subscription(_current_user(request), target_type, target_id)
    if not ok:
        raise HTTPException(status_code=404, detail="订阅不存在")
    return {"status": "deleted"}


@router.get("/subscriptions")
async def list_subscriptions(request: Request, target_type: str = Query(""),
                             target_id: str = Query("")):
    """订阅名单。带 target_* = 某个目标的订阅者；不带 = 全租户（管理视角，需 analyst）。

    过滤在 Python 层做（订阅行是「人 × 目标」量级的小表，不值得为它再加一个查询分支）。
    """
    _require_role(request, "analyst")
    subs = get_alert_store(get_tenant(request)).list_subscriptions()
    if target_type and target_id:
        subs = [s for s in subs
                if s["target_type"] == target_type and s["target_id"] == target_id]
    return {"subscriptions": subs}


# ═══════════════════════════════════════════════════════════
# 告警目标 —— 「哪些告警会通过这个渠道找到我」（个人渠道页的派生视图）
# ═══════════════════════════════════════════════════════════
#
# 这个端点**只读**，不改任何发送侧逻辑：受众解析的唯一实现仍是
# `alerts/store.py resolve_instances`，这里只是把它的输入条件**反过来呈现**。
# 判据必须与 `resolve_instances` ② 段逐条对齐（受众 != tenant、订阅者 ∪ 发起人、
# 个人实例未配则跳过且不回落），否则这张表会开始「解释」一套并不存在的规则。
#
# 🔴 全仓的告警产出只有 4 个子系统、6 个调用点（都经 `alerts/senders.py deliver_alert`）：
#    提取规则 `alerts/trigger.py` / 采集源 3 条链路 `crawl/{runner,drift,quality}.py` /
#    成本模型 `background.py _send_cost_alert` / 系统巡检 `background.py _send_patrol_alert`。
#    **没有「报告」这个子系统** —— 加新出口时记得回来补这里，否则新告警在这张表上不存在。

# 子系统标识 → 展示名。这是**「谁产生的」**的信息分类，不是规则条件的族别
# （一条规则可以同时挂 task_status 与 metric 条件，族别是多值的，这里刻意是单值）。
_MODULE_LABEL = {
    "extraction": "提取规则",
    "crawl": "采集源",
    "cost": "成本模型",
    "patrol": "系统巡检",
}
_MODULE_ORDER = ("extraction", "crawl", "cost", "patrol")
_CHANNEL_TYPES = ("wecom", "feishu", "email", "webhook", "sms")

# 采集源事件 → (展示名, 历史里的 rule_id)。前三个来自 `crawl/source_store.py _ALERT_EVENT_TYPES`；
# `drift` **不在那个白名单里**（它走 `source["drift"]` 独立配置，不经 `alerts.rules`），
# 列在这里只是为了给它一个中文名与历史 rule_id。
_SOURCE_EVENTS = (
    ("task_failed", "定时任务终局失败", "crawl_failure"),
    ("anticrawl_pause", "反爬自动暂停", "crawl_anticrawl_pause"),
    ("quality", "内容质量异常", "crawl_quality"),
    ("drift", "选择器命中率漂移", "drift"),
)
_SOURCE_EVENT_LABEL = {e: lbl for e, lbl, _ in _SOURCE_EVENTS}
_SOURCE_EVENT_RULE_ID = {e: rid for e, _, rid in _SOURCE_EVENTS}


def _hits(channels, ch: str) -> bool:
    """该目标是否发往 `ch` —— `ch` 空串 = 不筛选（全部返回）。"""
    return (not ch) or (ch in (channels or []))


def _my_subscriptions(store, me: str) -> tuple[set, bool]:
    """`(我订阅的 (target_type, target_id) 集合, 订阅表是否可用)`。

    🔴 必须兜住异常：`list_subscriptions` **没有 try/except**，而 `alert_subscriptions`
    在「迁移没跑、只重启了新代码」的库上根本不存在 → 不兜就是整屏 500，
    连带把只读的那部分（规则/采集源/成本模型清单）一起赔进去。
    库已经有 `ensure_alert_subscriptions_table` 兜底，这里是第二道 —— 返回值要让前端
    能如实说明「订阅不可用」，而不是把「读不到」伪装成「没订阅」。
    """
    try:
        subs = store.list_subscriptions(me)
    except Exception as e:
        logger.warning("⚠️ 读取告警订阅失败（本次按「未订阅」呈现，只读清单照常返回）: %s", e)
        return set(), False
    return {(s.get("target_type", ""), s.get("target_id", "")) for s in subs}, True


def _history_index(store, ch: str, days: int = 30, limit: int = 500) -> dict:
    """最近投递索引，一次查询建两个键。

    - `("r", rule_id, channel)` → 该规则最近一次投递（**跨任务**，提取规则用；
      规则行手里没有 task.id，只能到这个粒度）
    - `("s", rule_id, task_id, channel)` → 某规则在某任务/源上的最近一次（采集源用）

    🔴 **爬虫行必须同时按 rule_id 与 task_id 匹配**：rule_id 只区分事件
    （`crawl_failure` / `crawl_anticrawl_pause` / `crawl_quality` / `drift`），
    对**所有源是共用的** —— 只按 task_id 匹配会让漂移行捞到反爬行，只按 rule_id 匹配
    会让 A 源的投递记到 B 源头上。

    🔴 **`task_failed` 行的 last 恒为 null，这是数据本身的限制不是 bug**：
    `crawl/runner.py` 那里 `task_id=str(run_id)`（数字轮次 id），**不是 source id**，
    历史行没有任何字段能反查回源。别的三个事件都是 `task_id=source_id`。
    """
    out: dict = {}
    for h in store.list_history(days=days, limit=limit):
        if ch and (h.channel or "") != ch:
            continue
        rid, tid, chn = h.rule_id or "", h.task_id or "", h.channel or ""
        for key in (("r", rid, chn), ("s", rid, tid, chn)):
            cur = out.get(key)
            if cur is None:
                out[key] = h
            elif cur.status == "skipped" and h.status != "skipped":
                # created_at 只到秒，同一批 deliver_alert 的 success 与 skipped 会并列，
                # 而 list_history 在并列时顺序不定。优先非 skipped —— `skipped` 记的是
                # **某个订阅者**的个人渠道没配好，拿它当「最近投递」会让人以为整条链路坏了。
                out[key] = h
    return out


def _last_payload(entry) -> dict | None:
    if entry is None:
        return None
    return {
        "at": entry.triggered_at or entry.created_at or "",
        "status": entry.status or "",
        "error": (entry.error or "")[:200],
    }


def _target_row(*, target_type: str, target_id: str, event: str, name: str,
                module: str, enabled: bool, channels: list, audience: str,
                condition: str = "", scope: str = "", note: str = "",
                subscribable: bool = True, reach: str = "") -> dict:
    return {
        "target_type": target_type, "target_id": target_id, "event": event,
        "name": name, "module": module, "module_label": _MODULE_LABEL.get(module, module),
        "enabled": bool(enabled), "channels": list(channels or []),
        "audience": audience, "condition": condition, "scope": scope, "note": note,
        "subscribable": subscribable, "reaches_me": reach,
    }


def _verdict(*, subscribed: bool, audience: str, subscribable: bool, owner: str = "") -> str:
    """与 `resolve_instances` 同口径的「会不会发到我」。

    `owner` 非空 = **我的个人规则** —— 走的是 `resolve_instances` 的 owner 分支：
    受众恒为我自己、**跳过租户级基线与订阅/发起人两段**，所以前三类 verdict 一个都不适用。

    🔴 **`mine` 必须排在 `subscribable` 之前**：个人规则也是 `subscribable=False`
    （订阅自己恒发的规则没有意义），先判 `subscribable` 会把它 early-return 成 `"system"`
    —— 「系统级通知」与「你自己的私有规则」是完全相反的两件事。

    🔴 **刻意没有 `initiator` 这一类。** 受众的另一半是发起人种子，而它来自**触发那一刻**
    的 `task.created_by`（`alerts/trigger.py`），不是规则的静态属性 ——
    `scope_type='all'` 的规则会被任何人发起的任务触发，读侧想算它得遍历任务表。
    把不可知的东西说成可知比不显示更糟，所以规则行另给一个静态布尔 `initiator_seed`，
    由前端文案说明「你自己发起的任务触发它时也会发你一份」。
    """
    if owner:
        return "mine"
    if not subscribable:
        return "system"
    if audience == "tenant":
        return "tenant_only"
    return "subscribed" if subscribed else "not_subscribed"


def _other_private_rule_ids(store, me: str) -> set[str]:
    """**别人的**个人规则 id 集合（我的那些不在内）。

    `alert_history` 行上**没有 owner 列**，只有 `rule_id` —— 「这条历史是不是别人的私事」
    只能反查规则表。可见性这条不变式在 `GET /rules` 与 `_rule_targets` 各收口了一次，
    历史是**第三条**出口：漏掉它，「只有自己可见」就只挡住了名字列表，
    而 `rule_name` + `message`（正文里带任务名）照样全租户可读。
    """
    return {r.id for r in store.list_rules()
            if (r.owner_user_id or "") and r.owner_user_id != me}


def _rule_targets(store, ch: str, subs: set, hist: dict, me: str = "") -> list[dict]:
    # 条件摘要走服务端唯一实现（`alerts/trigger.py`）—— user.html 是手写页，拿不到 SPA 的
    # `condText`，在那里再抄一遍就是第三份会漂移的 label 表。
    from ..alerts.trigger import summarize_conditions

    rows = []
    for r in store.list_rules():
        # 🔴 **巡检规则行刻意不在这张表里**：它们的呈现（不进任务作用域 / 不可订阅 /
        # 受众恒 tenant / 渠道逐 kind 取）由 `_patrol_targets` **唯一负责**。两边都出就会在
        # 这一屏上出现两条同名的行 —— 而这条路径上它的 `module` 会硬写成 "extraction"、
        # `subscribable` 是 True、条件摘要还会渲染成 `patrol_quota` 那个英文原串。
        if r.trigger_type in PATROL_TRIGGER_TYPES:
            continue
        owner = r.owner_user_id or ""
        # 🔴 归属过滤：只出「通用规则」+「我自己的个人规则」。
        # 这张表是 viewer+（v0.98 降的），不过滤就会把**别人私有规则的名字**列给全租户 ——
        # 与 `GET /rules` 只出通用规则是同一条理由，只是这里还得放行我自己的那些
        # （否则「我的规则会通过这个渠道找到我」这个问题的答案里会缺一块）。
        if owner and owner != me:
            continue
        chans = list(r.channels or [])
        if not _hits(chans, ch):
            continue
        row = _target_row(
            target_type="rule", target_id=r.id, event="", name=r.name or "(未命名规则)",
            module="extraction", enabled=r.enabled, channels=chans,
            audience=r.audience or "user",
            condition=summarize_conditions(r), scope=_scope_text(r),
            # 个人规则**不可订阅**：它恒发本人，订阅它是空的（后端也会 400 拒掉）。
            subscribable=not owner,
        )
        # 个人规则没有「订阅者 ∪ 发起人」那一半 —— 收件人被钉死成所有者一个人，
        # 所以 `initiator_seed` 必须为 False。写 True 会让人以为「别人跑任务我也收得到」。
        row["initiator_seed"] = not owner
        row["owner_user_id"] = owner
        row["subscribed"] = ("rule", r.id) in subs
        row["reaches_me"] = _verdict(subscribed=row["subscribed"],
                                     audience=row["audience"],
                                     subscribable=not owner, owner=owner)
        row["last"] = _last_payload(hist.get(("r", r.id, ch)))
        rows.append(row)
    return rows


def _scope_text(rule) -> str:
    st = getattr(rule, "scope_type", "all") or "all"
    if st == "all":
        return "全部任务"
    cfg = getattr(rule, "scope_config", None) or {}
    if st == "config":
        n = len(cfg.get("config_ids", []) or [])
        return f"指定{n}个任务" if n else "指定任务"
    if st == "tag":
        tags = cfg.get("tags") or []
        return "标签：" + "、".join(str(t) for t in tags) if tags else "标签"
    return st


def _source_targets(tenant: str, ch: str, subs: set, hist: dict) -> list[dict]:
    """采集源。🔴 渠道/受众**逐事件走 `crawl/alerts_rules.py alert_rule_spec`** ——
    门控语义（rules 非空即权威 / 未列该 event = 关 / 存量源回退 `alerts.enabled`）
    只有那一份实现，在这里重写一遍必然漂移。"""
    from ..crawl.alerts_rules import alert_rule_spec, has_rules
    from ..crawl.source_store import get_crawl_source_store

    rows = []
    try:
        sources = get_crawl_source_store().list(tenant)
    except Exception as e:
        logger.warning("⚠️ 读取采集源失败（本次不列采集源告警目标）: %s", e)
        return rows

    for src in sources or []:
        sid = src.get("id", "") or ""
        if not sid:
            continue
        name = src.get("name") or sid
        subscribed = ("source", sid) in subs

        # 每项 = (event, rule_id, 渠道, 受众, 条件文本)
        specs: list[tuple] = []
        if has_rules(src):
            for event, label, rid in _SOURCE_EVENTS:
                if event == "drift":
                    continue          # 漂移独立配置，见下
                chans, aud = alert_rule_spec(src, event)
                if _hits(chans, ch):
                    specs.append((event, rid, chans, aud, label))
        else:
            # 存量源（`alerts.rules` 空/缺失）= 三个事件共用同一道 `alerts.enabled/channels` 闸门。
            # 逐事件展开会得到 3 行一模一样的东西 —— 折成一行并把话说清楚，不制造噪声。
            chans, aud = alert_rule_spec(src, "task_failed")
            if _hits(chans, ch):
                specs.append(("", "", chans, aud, "全部事件（旧式配置，三事件共用一条渠道）"))

        drift = src.get("drift") if isinstance(src.get("drift"), dict) else {}
        if drift.get("enabled") and _hits(drift.get("channels"), ch):
            _th, _cons = drift.get("threshold", 50), drift.get("consecutive", 3)
            specs.append(("drift", _SOURCE_EVENT_RULE_ID["drift"],
                          list(drift.get("channels") or []),
                          drift.get("audience") or "user",
                          f"{_SOURCE_EVENT_LABEL['drift']}（连续 {_cons} 次低于 {_th:g}% 触发）"))

        for event, rid, chans, aud, condition in specs:
            row = _target_row(
                target_type="source", target_id=sid, event=event, name=name,
                module="crawl", enabled=bool(src.get("enabled", True)),
                channels=chans, audience=aud, condition=condition,
            )
            row["initiator_seed"] = False
            row["subscribed"] = subscribed
            row["reaches_me"] = _verdict(subscribed=subscribed, audience=aud, subscribable=True)
            row["last"] = _last_payload(hist.get(("s", rid, sid, ch))) if rid else None
            rows.append(row)
    return rows


def _cost_targets(tenant: str, ch: str, subs: set) -> list[dict]:
    """成本模型。

    🔴 **join key 是 `m.name or m.id or ""` —— 与发送侧 `background.py:169` 逐字一致。**
    订阅行里存的就是这个串；这里写成 `m.id` 会让成本行的订阅状态**永远匹配不上且不报错**
    （`name` 可改、可不唯一、可为空，所以这个 key 天然脆弱 —— 但读写两侧必须用同一个，
    单方面「修好」反而会让所有存量订阅失配）。行里回传的就是这个串，前端原样 POST 回来。

    ⚠️ **成本告警不写 alert_history**（`background.py _send_cost_alert` 丢弃了
    `deliver_alert` 的返回值），所以这里没有 `last` 可给 —— 是既有缺口，不在这里补。
    """
    from ..cost.store import get_cost_store

    rows = []
    try:
        models = get_cost_store(tenant).list_models()
    except Exception as e:
        logger.warning("⚠️ 读取成本模型失败（本次不列成本告警目标）: %s", e)
        return rows

    for m in models or []:
        key = m.name or m.id or ""
        if not key:
            continue
        subscribed = ("cost_model", key) in subs
        aud = getattr(m, "audience", "user") or "user"
        kinds = []
        if getattr(m, "warn_enabled", False) and _hits(getattr(m, "warn_channels", None), ch):
            kinds.append(("warn", "预算预警", list(m.warn_channels or [])))
        if getattr(m, "limit_enabled", False) and _hits(getattr(m, "limit_channels", None), ch):
            kinds.append(("limit", "预算限额", list(m.limit_channels or [])))
        for event, label, chans in kinds:
            row = _target_row(
                target_type="cost_model", target_id=key, event=event,
                name=m.name or m.id or key, module="cost", enabled=True,
                channels=chans, audience=aud, condition=label,
            )
            row["initiator_seed"] = False
            row["subscribed"] = subscribed
            row["reaches_me"] = _verdict(subscribed=subscribed, audience=aud, subscribable=True)
            row["last"] = None
            rows.append(row)
    return rows


def _patrol_targets(store, ch: str) -> list[dict]:
    """系统巡检（抓取配额 / 外部工具用量 / 磁盘空间）—— 三种 kind 的静态描述见 `alerts/patrol.py`。

    🔴 **渠道来源逐 kind 不同**（2026-09-27 改造）：
    - `quota` / `mcp_quota` 是**租户级**（per-tenant 的配额）⇒ 取**本租户那条巡检规则行**的
      `channels`（`ensure_patrol_rule`，没有就现补一条）。这张表因此也跟着**逐租户**变了 ——
      `A` 空间看到的是 `A` 自己配的渠道，而不是平台串，这正是「为什么配额告警发到这里」的答案。
    - `disk` 是**平台级**（整机一块盘）⇒ 仍取 `settings.crawl_patrol_channels`。
    - 🆕 `datasource`（P1-3 数据源心跳）同属**租户级**：每个空间连的是自己的库。

    🔴 **行的集合 = `PATROL_KINDS` 本身**，⛔ 别再写死元组 —— 少写一个 kind 的后果是
    「告警照发、历史照落，但这一屏上根本没有它」，正是本文件成立的理由。

    🆕 `mcp_quota` **补进来了**：它一直是 `_send_patrol_alert` 的一支（告警照发、历史照落），
    但这张表只列了 quota/disk ⇒ 那条告警在「为什么发给我」这一屏上**根本不存在**。

    受众在 `background.py` 里**硬编码 `"tenant"`** —— 个人渠道永远收不到（闸门的落点）。
    进这张表是为了让它可见、可解释、不可订阅；`target_id`/`event` 沿用既有的口语短名
    （`"quota"`/`"disk"`，**不是** `crawl_quota_warn` 那个符号 id），别改。
    """
    platform = platform_patrol_channels()
    rows = []
    # 🔴 遍历 **kind 表本身**，⛔ 不写死元组：这张屏的职责就是「每条巡检都在这里有一行」，
    #    写死元组的后果是这个文件 docstring 里记的那次漂移（告警照发、屏上没这一行）。
    for kind in PATROL_KINDS:
        spec = PATROL_KINDS[kind]
        if spec.tenant_level:
            rule = store.ensure_patrol_rule(kind)
            chans = list((rule.channels if rule else None) or [])
            enabled = bool(rule.enabled) if rule else False
            name = (rule.name if rule and rule.name else spec.name)
        else:
            chans, enabled, name = platform, True, spec.name
        # 渠道为空的 kind **单独**隐藏（不是整组隐藏）：今天「平台串空 ⇒ 三行全没」，
        # 而分家之后租户可能只配了配额那一条 —— 那不该把磁盘那一行也一起藏掉。
        if not chans or not _hits(chans, ch):
            continue
        row = _target_row(
            target_type="patrol", target_id=kind, event=kind, name=name,
            module="patrol", enabled=enabled, channels=chans, audience="tenant",
            condition=spec.condition,
            note="系统级通知，代表平台而非某个用户，不会发到个人渠道",
            subscribable=False, reach="system",
        )
        row["initiator_seed"] = False
        row["subscribed"] = False
        row["last"] = None
        rows.append(row)
    return rows


@router.get("/targets")
async def list_alert_targets(request: Request, channel: str = Query("")):
    """「哪些告警会通过这个渠道找到我」—— 用户中心·通知渠道 点开某类渠道后那张表。

    按 `channel` 过滤（空 = 全部）。`reaches_me` 解释**为什么现在收不到**，
    是这一屏存在的主要理由：用户配完个人渠道最常见的问题就是「配了却没动静」。

    v0.98 起降到 viewer+（与 `/my-channels` 同批）：身份由 `_current_user` 钉死成请求者，
    是这张个人派生视图；不降的话「我的渠道」能开、下面这张目标表却 403，屏内会多一处无谓的报错。
    ⚠️ 已知取舍：行里的**目标名**（规则名 / 采集源名 / 成本模型名）是租户级的，降门后
    viewer 也看得到这些名字 —— 这是有意接受的，不是漏判。
    """
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    store = get_alert_store(tenant)
    me = _current_user(request)

    ch = (channel or "").strip()
    if ch and ch not in _CHANNEL_TYPES:
        raise HTTPException(status_code=400,
                            detail=f"未知渠道类型：{ch}（可选 {'/'.join(_CHANNEL_TYPES)}）")

    subs, subs_available = _my_subscriptions(store, me)
    hist = _history_index(store, ch)

    # 「我的这个渠道配好了没」—— 复用 readiness 的**唯一**实现（启用 + 配置可用），
    # 不在这里重写一遍各类型的必填键。函数内 import：避免 api → admin 的模块级依赖。
    ready = False
    if ch:
        try:
            from ..admin.readiness import _channel_usable
            ready = bool(_channel_usable(store.get_channel(ch, me)))
        except Exception as e:
            logger.warning("⚠️ 判定个人渠道可用性失败（按不可用呈现）: %s", e)

    rows = (_rule_targets(store, ch, subs, hist, me)
            + _source_targets(tenant, ch, subs, hist)
            + _cost_targets(tenant, ch, subs)
            + _patrol_targets(store, ch))
    rows.sort(key=lambda r: (_MODULE_ORDER.index(r["module"])
                             if r["module"] in _MODULE_ORDER else 99,
                             r["name"], r["event"]))
    return {"channel": ch, "channel_ready": ready,
            "subscriptions_available": subs_available, "targets": rows}


# ═══════════════════════════════════════════════════════════
# 告警历史
# ═══════════════════════════════════════════════════════════

@router.get("/history")
async def list_history(request: Request, days: int = Query(30), limit: int = Query(200),
                       rule_id: str = Query(""), status: str = Query(""),
                       channel: str = Query(""), search: str = Query("")):
    """查询告警历史（支持筛选）。

    🔴 别人的个人规则产生的历史**不在这里** —— 本端点是 analyst+，不过滤等于把私有规则的
    名字与正文列给全租户（他们自己看得到的那部分在 `GET /my-history`）。
    """
    _require_role(request, "analyst")
    store = get_alert_store(get_tenant(request))
    hidden = _other_private_rule_ids(store, _current_user(request))
    entries = [h for h in store.list_history(days=days, limit=9999) if h.rule_id not in hidden]
    if rule_id:
        entries = [h for h in entries if h.rule_id == rule_id]
    if status:
        entries = [h for h in entries if h.status == status]
    if channel:
        entries = [h for h in entries if h.channel == channel]
    if search:
        q = search.lower()
        entries = [h for h in entries if q in h.message.lower() or q in h.rule_name.lower() or q in h.task_name.lower()]
    entries = entries[:limit]
    return {"history": [
        {"id": h.id, "rule_id": h.rule_id, "rule_name": h.rule_name,
         "task_id": h.task_id, "task_name": h.task_name,
         "triggered_at": h.triggered_at, "channel": h.channel,
         "status": h.status, "message": h.message, "error": h.error,
         "created_at": h.created_at}
        for h in entries
    ]}


@router.get("/rules/{rule_id}/history")
async def get_rule_history(request: Request, rule_id: str, days: int = Query(30), limit: int = Query(50)):
    """查询指定规则的告警历史。别人的个人规则 → **404**（同 `/rules/{id}` 的口径：不泄漏存在性）。"""
    _require_role(request, "analyst")
    store = get_alert_store(get_tenant(request))
    if rule_id in _other_private_rule_ids(store, _current_user(request)):
        raise HTTPException(status_code=404, detail="规则不存在")
    entries = store.get_rule_history(rule_id, days=days, limit=limit)
    return {"history": [
        {"id": h.id, "rule_id": h.rule_id, "rule_name": h.rule_name,
         "task_id": h.task_id, "task_name": h.task_name,
         "triggered_at": h.triggered_at, "channel": h.channel,
         "status": h.status, "message": h.message, "error": h.error,
         "created_at": h.created_at}
        for h in entries
    ]}


def _history_entry_owner(store, entry) -> str:
    """这条历史属于谁的**个人规则** —— 空串 = 通用规则（或规则已被删掉）。

    规则删了之后历史行还在（级联只删快照/产物那类，见 v0.x 的删除口径），
    此时 `get_rule` 返回 None → 当通用规则处理，是这里唯一安全的默认值。
    """
    rule = store.get_rule(entry.rule_id) if entry.rule_id else None
    return (rule.owner_user_id or "") if rule else ""


async def _resend_history_entry(store, entry, owner: str) -> dict:
    """重发的**唯一实现**。`owner` 非空 = 个人规则 → 只解析所有者自己的个人实例。

    🔴 不能按 `entry.channel`（那只是个类型串）去取**租户级**渠道：那样一条私有规则的
    失败记录一点重发，消息正文就进了全租户群。这里刻意复用 `resolve_instances`
    （受众规则的唯一实现），而不是另拼一个「取某人某类型实例」的旁路 —— 旁路必然漂移。
    """
    from ..alerts.senders import send_alert

    if entry.status == "success":
        return {"status": "skipped", "message": "该记录已推送成功，无需重发"}
    if owner:
        instances, notices = store.resolve_instances([entry.channel], owner_user_id=owner)
        if not instances:
            reason = (notices[0].get("reason", "") if notices else "") or "个人渠道未配置，无法重发"
            return {"status": "failed", "error": reason}
        channel = instances[0]
    else:
        channel = store.get_channel(entry.channel)
    if not channel:
        raise HTTPException(status_code=404, detail="渠道不存在")
    result = await send_alert(entry.channel, channel, entry.message, timeout=15.0)
    if result["success"]:
        store.update_history(entry.id, {"status": "success", "error": ""})
        logger.info(f"告警重发成功: history_id={entry.id[:12]}")
        return {"status": "ok", "message": "重新推送成功"}
    logger.warning(f"告警重发失败: history_id={entry.id[:12]} error={result.get('error', '')[:100]}")
    return {"status": "failed", "error": result.get("error", "未知错误")}


@router.post("/history/{history_id}/resend")
async def resend_history(history_id: str, request: Request):
    """重新推送失败的告警历史记录。

    🔴 别人的个人规则产生的记录 → **404**；本人的走同一段（`_resend_history_entry`），
    但落到**所有者自己的个人实例**上。
    """
    _require_role(request, "analyst")
    store = get_alert_store(get_tenant(request))
    entry = store.get_history(history_id)
    if not entry:
        raise HTTPException(status_code=404, detail="告警记录不存在")
    owner = _history_entry_owner(store, entry)
    if owner and owner != _current_user(request):
        raise HTTPException(status_code=404, detail="告警记录不存在")
    return await _resend_history_entry(store, entry, owner)


@router.post("/my-history/{history_id}/resend")
async def resend_my_history(history_id: str, request: Request):
    """重发**我的个人规则**产生的失败告警（editor+）。

    单独一条端点，而不是放宽 `/history/{id}/resend` 的角色门：按本仓的分界线
    （作用域有没有被 `_current_user` 钉死 → 个人档 / 租户档），这条的作用域被钉死成请求者，
    就不该跟着租户级那条一起要 analyst+ —— 否则编辑者建完私有规则、投递失败了，
    连重发都点不动，而这一屏正是给他看的。
    """
    _require_role(request, "editor")
    me = _current_user(request)
    store = get_alert_store(get_tenant(request))
    entry = store.get_history(history_id)
    if not entry or _history_entry_owner(store, entry) != me:
        raise HTTPException(status_code=404, detail="告警记录不存在")
    return await _resend_history_entry(store, entry, me)
