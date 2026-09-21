"""告警通知发送器 —— 企业微信 / 邮件 / Webhook / 短信。"""

from __future__ import annotations

import json
import logging
import time as _time
from typing import Any

import httpx

from .store import AlertChannel, AlertHistory

logger = logging.getLogger(__name__)


async def send_alert(
    channel_type: str,
    channel: AlertChannel,
    message: str,
    *,
    timeout: float = 15.0,
) -> dict:
    """统一发送入口，返回 {"success": bool, "error": ""}。"""
    senders = {
        "wecom": _send_wecom,
        "feishu": _send_feishu,
        "email": _send_email,
        "webhook": _send_webhook,
        "sms": _send_sms,
    }
    sender = senders.get(channel_type)
    if not sender:
        return {"success": False, "error": f"未知渠道: {channel_type}"}
    try:
        return await sender(channel, message, timeout=timeout)
    except Exception as e:
        logger.error(f"[告警发送] {channel_type} 异常: {e}")
        return {"success": False, "error": str(e)[:200]}


async def deliver_alert(
    store,  # AlertStore
    channels: list[str],
    message: str,
    *,
    audience: str = "user",
    initiator: str = "",
    target_type: str = "",
    target_id: str = "",
    owner_user_id: str = "",
    timeout: float = 15.0,
    retries: int = 3,
) -> list[AlertHistory]:
    """**告警发送的唯一入口** —— 解析受众 → 发送 → 连跳过/失败记录一起返回。

    6 个调用点都走这里，各自只补自己的 `audience` / `initiator` / `target_type`。
    返回值是「未落库」的 `AlertHistory` 列表：调用方负责盖 rule_id / task_id 等元数据
    再 `store.add_history()`（解析层不知道这些，见 `resolve_instances` 的说明）。

    `owner_user_id` 非空 = **个人规则**（只有 `alerts/trigger.py` 会传）：
    收件人恒为规则所有者本人，`audience` / `initiator` 一并失效。
    """
    try:
        instances, notices = store.resolve_instances(
            channels, audience=audience, initiator=initiator,
            target_type=target_type, target_id=target_id,
            owner_user_id=owner_user_id,
        )
    except Exception as e:
        # 约束 4：解析失败绝不冒泡。告警是业务收尾的旁路，炸了不能影响主流程。
        logger.error(f"[告警发送] 解析受众失败: {e}")
        return [AlertHistory(channel="", status="failed",
                             error=f"解析告警渠道失败: {str(e)[:180]}",
                             message=message[:200])]

    entries = await send_alert_to_channels(instances, message, timeout=timeout, retries=retries)
    entries.extend(skipped_entries(notices, message))
    return entries


def skipped_entries(notices: list[dict], message: str) -> list[AlertHistory]:
    """把 `resolve_instances` 的 notices 转成 `AlertHistory`。

    `status` 由解析层给（`'skipped'` = 有人订阅但个人实例没配好；`'failed'` = 该类型
    一条记录都没产生）。这是「我配了渠道怎么没收到」的唯一排查线索，不能只写 debug 日志。

    ⚠️ 这些条目**也算「产生了发送记录」** —— 调用方（drift / quality）用 `if entries:`
    决定是否闩锁，语义与引入受众之前一致：配了渠道类型但实例不可用时闩锁一次、留下这行。
    """
    return [AlertHistory(
        channel=n.get("channel", ""),
        status=n.get("status", "skipped"),
        # owner 只进 error 不进 channel：channel 列是 String(32)、username 是 String(64)，
        # 拼进去可能截断甚至撞值；error 是 Text，放全最稳。
        error=f"{n.get('reason', '')}（用户: {n.get('owner_user_id', '')}）" if n.get("owner_user_id")
              else n.get("reason", ""),
        message=message[:200],
    ) for n in notices]


async def send_alert_to_channels(
    channels: list[AlertChannel],
    message: str,
    *,
    timeout: float = 15.0,
    retries: int = 3,
) -> list[AlertHistory]:
    """向**已经解析好的渠道实例**逐个发送，返回每条发送记录。

    🔴 入参是 `AlertChannel` 实例列表，**不是渠道类型字符串**。旧签名收 `list[str]` + store、
    在这里现查渠道，是「受众只有一个」时代的写法：同一个 type 现在每个用户各有一份实例，
    只传类型无法表达「发给谁的哪个实例」。解析统一由 `store.resolve_instances` 负责
    （受众规则只有一份实现，见设计 §4）。
    """
    import asyncio as _asyncio
    entries = []
    for channel in channels:
        ch_type = channel.type
        last_error = ""
        for attempt in range(retries):
            result = await send_alert(ch_type, channel, message, timeout=timeout)
            if result["success"]:
                entries.append(AlertHistory(
                    channel=ch_type,
                    status="success",
                    message=message[:200],
                ))
                last_error = ""
                break
            last_error = result.get("error", "未知错误")
            if attempt < retries - 1:
                wait = 2 ** attempt  # 1s, 2s, 4s 指数退避
                logger.warning(f"[告警发送] {ch_type} 第{attempt+1}次失败，{wait}s后重试: {last_error}")
                await _asyncio.sleep(wait)
        else:
            entries.append(AlertHistory(
                channel=ch_type,
                status="failed",
                error=last_error,
                message=message[:200],
            ))
    return entries


# ── 渠道实现 ──

async def _send_wecom(channel: AlertChannel, message: str, timeout: float = 15.0) -> dict:
    """企业微信机器人 Webhook 发送。"""
    cfg = channel.config
    webhook_url = cfg.get("webhook_url", "")
    if not webhook_url:
        return {"success": False, "error": "Webhook URL 未配置"}

    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(webhook_url, json={
            "msgtype": "markdown",
            "markdown": {"content": message},
        })
        if resp.status_code == 200:
            body = resp.json()
            if body.get("errcode") == 0:
                return {"success": True}
            return {"success": False, "error": f"企业微信返回错误: {body.get('errmsg', '')}"}
        return {"success": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}"}


async def _send_feishu(channel: AlertChannel, message: str, timeout: float = 15.0) -> dict:
    """飞书机器人 Webhook 发送（支持签名校验）。"""
    import hashlib
    import hmac
    import base64

    cfg = channel.config
    webhook_url = cfg.get("webhook_url", "")
    if not webhook_url:
        return {"success": False, "error": "Webhook URL 未配置"}

    sign_key = cfg.get("sign_key", "")
    timestamp = str(int(_time.time()))
    if sign_key:
        string_to_sign = f"{timestamp}\n{sign_key}"
        hmac_code = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
        sign = base64.b64encode(hmac_code).decode("utf-8")
        sep = "&" if "?" in webhook_url else "?"
        webhook_url = f"{webhook_url}{sep}timestamp={timestamp}&sign={sign}"
        logger.info(f"[飞书签名] timestamp={timestamp} sign_len={len(sign_key)} sign_hmac={sign[:20]}...")

    body = {"msg_type": "text", "content": {"text": message}}
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(webhook_url, json=body)
        logger.info(f"[飞书推送] status={resp.status_code} body={resp.text[:300]}")
        if resp.status_code == 200:
            resp_body = resp.json()
            # 兼容 V2 (code=0) 和 V1 (StatusCode=0)
            if resp_body.get("code") == 0 or resp_body.get("StatusCode") == 0:
                return {"success": True}
            err = resp_body.get("msg") or resp_body.get("StatusMessage") or resp.text[:200]
            return {"success": False, "error": f"飞书返回: {err}"}
        return {"success": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}"}


async def _send_email(channel: AlertChannel, message: str, timeout: float = 15.0) -> dict:
    """邮件发送（SMTP）。"""
    import smtplib
    from email.mime.text import MIMEText
    from email.mime.multipart import MIMEMultipart

    cfg = channel.config
    smtp_host = cfg.get("smtp_host", "")
    if not smtp_host:
        return {"success": False, "error": "SMTP 未配置"}

    smtp_port = int(cfg.get("smtp_port", 587))
    username = cfg.get("username", "")
    password = cfg.get("password", "")
    from_addr = cfg.get("from_addr", username)
    raw_to = cfg.get("to_addrs")
    if isinstance(raw_to, str):
        to_addrs = [x.strip() for x in raw_to.split(",") if x.strip()] or [username]
    elif isinstance(raw_to, list):
        to_addrs = [str(x).strip() for x in raw_to if str(x).strip()] or [username]
    else:
        to_addrs = [username]

    if not username or not password:
        return {"success": False, "error": "SMTP 用户名或密码未配置"}
    if not to_addrs or not to_addrs[0]:
        return {"success": False, "error": "收件人未配置"}

    try:
        msg = MIMEMultipart()
        msg["From"] = from_addr
        msg["To"] = ", ".join(to_addrs)
        msg["Subject"] = "OctoEver 告警通知"
        msg.attach(MIMEText(message, "plain", "utf-8"))

        if smtp_port == 465:
            server = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=timeout)
        else:
            server = smtplib.SMTP(smtp_host, smtp_port, timeout=timeout)
            server.starttls()
        server.login(username, password)
        server.sendmail(from_addr, to_addrs, msg.as_string())
        server.quit()
        logger.info(f"[邮件] 发送成功: {from_addr} -> {to_addrs}")
        return {"success": True}
    except Exception as e:
        logger.error(f"[邮件] 发送失败: {e}")
        return {"success": False, "error": str(e)[:200]}


async def _send_webhook(channel: AlertChannel, message: str, timeout: float = 15.0) -> dict:
    """通用 Webhook —— 支持自定义请求方式/请求头/请求体模板。"""
    cfg = channel.config
    url = cfg.get("url", "")
    if not url:
        return {"success": False, "error": "Webhook URL 未配置"}

    method = cfg.get("method", "POST").upper()
    # 解析请求头
    headers = {}
    headers_str = cfg.get("headers_str", "")
    if headers_str:
        try:
            headers = json.loads(headers_str)
        except Exception:
            pass
    headers.setdefault("Content-Type", "application/json")

    # 渲染请求体模板
    body_template = cfg.get("body_template", "")
    if body_template:
        body_str = body_template.replace("{{message}}", message)
        body_str = body_str.replace("{{taskName}}", "OctoEver")
        body_str = body_str.replace("{{status}}", "")
        body_str = body_str.replace("{{time}}", _time.strftime("%Y-%m-%d %H:%M:%S"))
        try:
            body = json.loads(body_str)
        except Exception:
            body = {"message": message}
    else:
        body = {"message": message}

    async with httpx.AsyncClient(timeout=timeout) as client:
        if method == "GET":
            resp = await client.get(url, headers=headers)
        elif method == "PUT":
            resp = await client.put(url, json=body, headers=headers)
        else:
            resp = await client.post(url, json=body, headers=headers)
        if 200 <= resp.status_code < 300:
            return {"success": True}
        return {"success": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}"}


async def _send_sms(channel: AlertChannel, message: str, timeout: float = 15.0) -> dict:
    """短信发送（阿里云 SMS）。"""
    import hashlib
    import hmac
    import uuid
    from urllib.parse import quote, urlencode

    cfg = channel.config
    access_key = cfg.get("access_key", "")
    secret_key = cfg.get("secret_key", "")
    sign_name = cfg.get("sign_name", "")
    template_code = cfg.get("template_code", "")
    phone_numbers = cfg.get("phone_numbers", "")

    if not access_key or not secret_key:
        return {"success": False, "error": "短信 AK/SK 未配置"}
    if not phone_numbers:
        return {"success": False, "error": "手机号未配置"}
    if not sign_name or not template_code:
        return {"success": False, "error": "签名或模板未配置"}

    try:
        # 阿里云 SMS SendSms API
        params = {
            "AccessKeyId": access_key,
            "Action": "SendSms",
            "Format": "JSON",
            "PhoneNumbers": phone_numbers,
            "SignName": sign_name,
            "TemplateCode": template_code,
            "TemplateParam": '{"message":"'+message[:200].replace('"','\\"')+'"}',
            "SignatureMethod": "HMAC-SHA1",
            "SignatureNonce": str(uuid.uuid4()),
            "SignatureVersion": "1.0",
            "Timestamp": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()),
            "Version": "2017-05-25",
        }
        sorted_keys = sorted(params.keys())
        query = urlencode({k: params[k] for k in sorted_keys})
        sign_str = "POST&%2F&"+quote(query, safe="")
        signature = hmac.new((secret_key+"&").encode("utf-8"), sign_str.encode("utf-8"), hashlib.sha1).digest()
        import base64
        params["Signature"] = base64.b64encode(signature).decode("utf-8")

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post("https://dysmsapi.aliyuncs.com/", data=params)
            if resp.status_code == 200:
                body = resp.json()
                if body.get("Code") == "OK":
                    logger.info(f"[短信] 发送成功: {phone_numbers}")
                    return {"success": True}
                return {"success": False, "error": f"短信失败: {body.get('Message','')}"}
            return {"success": False, "error": f"HTTP {resp.status_code}"}
    except Exception as e:
        logger.error(f"[短信] 发送失败: {e}")
        return {"success": False, "error": str(e)[:200]}
