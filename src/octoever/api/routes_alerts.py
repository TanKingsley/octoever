"""告警通知 API —— 规则管理 + 渠道配置 + 历史查询。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Request

from ..alerts.store import get_alert_store, AlertRule, AlertChannel, AlertHistory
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

    v0.91 起**要 analyst+**。此前刻意不设门槛，理由是作用域被 owner_user_id 钉死成请求者
    自己、任何登录用户都只能看到/改到自己的行（自服务定位）—— 但渠道 config 里的地址就是
    **服务端出站请求的目标**，无门槛 = 任何 viewer 都能让服务器替自己打内网。
    作用域（`_current_user`）与角色是**两个正交的闸门**，现在两者都要过。
    未配置的类型也返回（与租户级同一套 5 张卡）。

    与 `/channels` 的差别：**config 原样返回、不摘敏感键** —— 那是本人自己填的值，
    摘掉会让「打开编辑器→保存」这一轮把凭据静默抹掉（`/channels` 现在就吃这个亏）。
    """
    _require_role(request, "analyst")
    store = get_alert_store(get_tenant(request))
    return {"channels": [_channel_payload(c) for c in store.list_channels(_current_user(request))]}


@router.get("/my-channels/{channel_type}")
async def get_my_channel(channel_type: str, request: Request):
    """当前用户的单个渠道详情。"""
    _require_role(request, "analyst")
    ch = get_alert_store(get_tenant(request)).get_channel(channel_type, _current_user(request))
    if not ch:
        raise HTTPException(status_code=404, detail="渠道不存在")
    return _channel_payload(ch)


@router.put("/my-channels/{channel_type}")
async def update_my_channel(channel_type: str, request: Request):
    """保存当前用户的个人渠道配置。"""
    _require_role(request, "analyst")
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
    _require_role(request, "analyst")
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

@router.get("/rules")
async def list_rules(request: Request):
    """列出所有告警规则。"""
    _require_role(request, "analyst")
    store = get_alert_store(get_tenant(request))
    rules = store.list_rules()
    return {"rules": [
        {"id": r.id, "name": r.name, "enabled": r.enabled,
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
        for r in rules
    ]}


@router.post("/rules")
async def create_rule(request: Request):
    """创建告警规则。"""
    _require_role(request, "analyst")
    body = await request.json()
    name = body.get("name", "").strip()
    if not name or len(name) < 2 or len(name) > 50:
        raise HTTPException(status_code=400, detail="规则名称 2-50 字")
    r = AlertRule(
        name=name,
        enabled=body.get("enabled", True),
        trigger_type=body.get("trigger_type", "task_status"),
        trigger_config=body.get("trigger_config", {}),
        channels=body.get("channels", []),
        # 受众闸门。缺省 'user' —— 零订阅时与 'tenant' 等价，不是静默行为变更（设计 §3.2）
        audience=body.get("audience", "user"),
        notification_template=body.get("notification_template") or "📢 任务告警\n\n任务名称：{{taskName}}\n执行状态：{{status}}\n触发时间：{{time}}\n\n执行结果：成功 {{successCount}} / 失败 {{failedCount}} / 总计 {{totalCount}}\n完成进度：{{progressPct}}\n总耗时：{{duration}}（平均 {{avgDuration}}/条）\n\n详情链接：{{detailUrl}}",
        scope_type=body.get("scope_type", "all"),
        scope_config=body.get("scope_config", {}),
        suppress_interval=body.get("suppress_interval", 30),
        max_notifications=body.get("max_notifications", 1),
        escalate_threshold=body.get("escalate_threshold", 0),
        escalate_to=body.get("escalate_to", ""),
        conditions=body.get("conditions", []),
        condition_groups=body.get("condition_groups", []),
    )
    result = get_alert_store(get_tenant(request)).create_rule(r)
    _log(request, "创建告警规则", name)
    logger.info(f"告警规则创建: name={name} id={result.id}")
    return {"status": "ok", "id": result.id}


@router.put("/rules/{rule_id}")
async def update_rule(rule_id: str, request: Request):
    """更新告警规则。"""
    _require_role(request, "analyst")
    body = await request.json()
    result = get_alert_store(get_tenant(request)).update_rule(rule_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="规则不存在")
    _log(request, "更新告警规则", rule_id)
    logger.info(f"告警规则更新: id={rule_id}")
    return {"status": "ok"}


@router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: str, request: Request):
    """删除告警规则。"""
    _require_role(request, "admin")
    ok = get_alert_store(get_tenant(request)).delete_rule(rule_id)
    if not ok:
        raise HTTPException(status_code=404, detail="规则不存在")
    _log(request, "删除告警规则", rule_id)
    logger.info(f"告警规则删除: id={rule_id}")
    return {"status": "deleted"}


@router.post("/rules/reorder")
async def reorder_rules(request: Request):
    """重排告警规则顺序。"""
    _require_role(request, "analyst")
    body = await request.json()
    rule_ids = body.get("rule_ids", [])
    get_alert_store(get_tenant(request)).reorder_rules(rule_ids)
    logger.info(f"告警规则排序: count={len(rule_ids)}")
    return {"status": "ok"}


# ═══════════════════════════════════════════════════════════
# 告警订阅（受众的唯一显式来源）
# ═══════════════════════════════════════════════════════════
#
# 订阅是**纯个人行为**：写入一律用 `_current_user(request)` 钉死作用域，
# **user_id 绝不从 body 读** —— 否则任何人都能给别人的名字插订阅行。
# 但「作用域钉死」≠「不需要角色」：v0.91 起 POST/DELETE 也要 analyst（与 /my-channels 同口径），
# 于是整个 /alerts 读侧统一在 analyst+ 一条线上，不再有「任何登录用户都能调」的端点。

@router.get("/subscriptions/mine")
async def list_my_subscriptions(request: Request):
    """我订阅了哪些告警目标（rule / source / cost_model）。"""
    _require_role(request, "analyst")
    store = get_alert_store(get_tenant(request))
    return {"subscriptions": store.list_subscriptions(_current_user(request))}


@router.post("/subscriptions")
async def add_subscription(request: Request):
    """订阅一个告警目标。**幂等** —— 重复订阅返回 ok 而不是报错。"""
    _require_role(request, "analyst")
    body = await request.json()
    store = get_alert_store(get_tenant(request))
    ok = store.add_subscription(_current_user(request),
                                str(body.get("target_type") or ""),
                                str(body.get("target_id") or ""))
    if not ok:
        raise HTTPException(status_code=400,
                            detail="target_type 必须是 rule / source / cost_model 之一，且 target_id 不能为空")
    return {"status": "ok"}


@router.delete("/subscriptions")
async def remove_subscription(request: Request, target_type: str = Query(""),
                              target_id: str = Query("")):
    """取消订阅（只能取消自己的）。"""
    _require_role(request, "analyst")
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
# 告警历史
# ═══════════════════════════════════════════════════════════

@router.get("/history")
async def list_history(request: Request, days: int = Query(30), limit: int = Query(200),
                       rule_id: str = Query(""), status: str = Query(""),
                       channel: str = Query(""), search: str = Query("")):
    """查询告警历史（支持筛选）。"""
    _require_role(request, "analyst")
    entries = get_alert_store(get_tenant(request)).list_history(days=days, limit=9999)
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
    """查询指定规则的告警历史。"""
    _require_role(request, "analyst")
    entries = get_alert_store(get_tenant(request)).get_rule_history(rule_id, days=days, limit=limit)
    return {"history": [
        {"id": h.id, "rule_id": h.rule_id, "rule_name": h.rule_name,
         "task_id": h.task_id, "task_name": h.task_name,
         "triggered_at": h.triggered_at, "channel": h.channel,
         "status": h.status, "message": h.message, "error": h.error,
         "created_at": h.created_at}
        for h in entries
    ]}


@router.post("/history/{history_id}/resend")
async def resend_history(history_id: str, request: Request):
    """重新推送失败的告警历史记录。"""
    _require_role(request, "analyst")
    from ..alerts.senders import send_alert
    store = get_alert_store(get_tenant(request))
    entry = store.get_history(history_id)
    if not entry:
        raise HTTPException(status_code=404, detail="告警记录不存在")
    if entry.status == "success":
        return {"status": "skipped", "message": "该记录已推送成功，无需重发"}
    channel = store.get_channel(entry.channel)
    if not channel:
        raise HTTPException(status_code=404, detail="渠道不存在")
    result = await send_alert(entry.channel, channel, entry.message, timeout=15.0)
    if result["success"]:
        store.update_history(history_id, {"status": "success", "error": ""})
        logger.info(f"告警重发成功: history_id={history_id[:12]}")
        return {"status": "ok", "message": "重新推送成功"}
    logger.warning(f"告警重发失败: history_id={history_id[:12]} error={result.get('error', '')[:100]}")
    return {"status": "failed", "error": result.get("error", "未知错误")}
