"""
邮件定时推送 —— 看板数据定时邮件报告。
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import smtplib
import threading
import time as _time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from ..config import settings

logger = logging.getLogger(__name__)

# Fernet token 固定前缀：用于区分存量 XOR 十六进制密文（无前缀）与新 Fernet 密文
_FERNET_PREFIX = "gAAAAA"


def _encryption_key_bytes() -> bytes:
    """SMTP 密码加密密钥（Fernet 32 字节 URL-safe base64）。

    优先独立 EMAIL_ENCRYPTION_KEY（与 jwt_secret 解耦：泄漏 JWT 密钥不连带泄出邮箱口令，
    轮换 JWT 密钥也不破坏已存密码）；未配置时回退到「带域分隔盐的 jwt_secret 派生」——
    不直接用 JWT 裸字节做钥，且哈希派生与 JWT 签名材料分离，保证存量部署开箱即用。
    """
    if settings.email_encryption_key:
        material = settings.email_encryption_key.encode()
    else:
        material = b"octoever:email:v1:" + (settings.jwt_secret or "").encode()
    return base64.urlsafe_b64encode(hashlib.sha256(material).digest())


def _encrypt_secret(plain: str) -> str:
    """Fernet 对称加密存储（非明文、非弱 XOR）。"""
    if not plain:
        return ""
    return Fernet(_encryption_key_bytes()).encrypt(plain.encode()).decode()


def _decrypt_secret(encoded: str) -> str:
    """解密 Fernet 密文；密钥不匹配/非法 token → 返回空（fail-closed，不静默用错密码）。"""
    if not encoded:
        return ""
    try:
        return Fernet(_encryption_key_bytes()).decrypt(encoded.encode()).decode()
    except (InvalidToken, ValueError):
        return ""


def _legacy_xor_decode(encoded: str) -> str:
    """存量实现：JWT secret 前 32 字节 XOR + hex（仅用于一次性迁移，不再写入）。"""
    if not encoded:
        return ""
    key = settings.jwt_secret.encode()[:32]
    try:
        data = bytes.fromhex(encoded)
        return bytes(b ^ key[i % len(key)] for i, b in enumerate(data)).decode()
    except (ValueError, UnicodeDecodeError):
        return ""


# 邮件配置允许写入的键（白名单，防止任意字段注入）
_ALLOWED_EMAIL_KEYS = {
    "enabled", "to", "subject", "smtp_host", "smtp_port", "smtp_user",
    "smtp_pass", "hour", "minute", "board_id", "period", "weekdays", "monthday",
}

# SMTP 密码脱敏占位符（对外只返回此值，永不返回明文）
_PASSWORD_MASK = "********"


class EmailScheduler:
    """邮件定时推送调度器。"""

    def __init__(self, tenant_id: str = "default"):
        base = settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "email_schedule.json"
        self._lock = threading.Lock()
        self._config: dict = {}
        self._running = False
        self._thread: threading.Thread | None = None

    def _ensure_loaded(self) -> None:
        if self._config:
            return
        if self._path.exists():
            try:
                self._config = json.loads(self._path.read_text(encoding="utf-8"))
                self._migrate_legacy_password()  # 存量 XOR 密文 → Fernet（读盘即迁移）
            except Exception as e:
                logger.warning(f"邮件配置读取失败，使用默认值: {e}")
                self._config = {"enabled": False, "to": "", "subject": "NL2SQL 数据日报",
                                "smtp_host": "", "smtp_port": 587, "smtp_user": "",
                                "smtp_pass": "", "hour": 9, "minute": 0, "board_id": "",
                                "period": "daily", "weekdays": [0,1,2,3,4], "monthday": 1}

    def _migrate_legacy_password(self) -> None:
        """把存量 XOR 密文（无 Fernet 前缀）一次性升级为 Fernet 存储，迁移后落盘。"""
        stored = self._config.get("smtp_pass", "")
        if not stored or stored.startswith(_FERNET_PREFIX):
            return
        legacy = _legacy_xor_decode(stored)
        if not legacy:
            logger.warning("邮件配置 smtp_pass 无法识别（非 Fernet 且 XOR 解码失败），保留原样待人工处理")
            return
        self._config["smtp_pass"] = _encrypt_secret(legacy)
        self._save()
        logger.info("邮件 SMTP 密码已从 XOR 混淆迁移为 Fernet 对称加密存储")

    def _save(self) -> None:
        from .atomic_write import atomic_write_json
        atomic_write_json(self._path, self._config)

    def get_config(self) -> dict:
        """返回配置，SMTP 密码脱敏（不返回明文）。"""
        self._ensure_loaded()
        cfg = dict(self._config)
        stored = bool(cfg.get("smtp_pass"))
        cfg["smtp_pass"] = _PASSWORD_MASK if stored else ""
        cfg["smtp_pass_set"] = stored
        return cfg

    def set_config(self, **kwargs) -> dict:
        """保存配置（键白名单），SMTP 密码混淆存储，空/占位不覆盖已存密码。"""
        self._ensure_loaded()
        smtp_pass = kwargs.pop("smtp_pass", None)
        if smtp_pass in ("", _PASSWORD_MASK):
            smtp_pass = None  # 前端回传的脱敏占位/空值 → 保留原密码
        for k, v in kwargs.items():
            if k in _ALLOWED_EMAIL_KEYS:
                self._config[k] = v
        if smtp_pass:
            self._config["smtp_pass"] = _encrypt_secret(smtp_pass)
        self._save()
        return self.get_config()

    def send_test(self) -> str:
        """发送测试邮件。"""
        self._ensure_loaded()
        return self._send_email("<h3>NL2SQL 邮件推送测试</h3><p>配置成功！</p>")

    def _resolve_smtp(self) -> tuple[str, int, str, str, str]:
        """解析 SMTP：优先设置页 email_schedule.json，字段为空时逐项回退 .env（settings）。

        返回 (host, port, user, password, from_addr)。发件人规则：
        - 设置页配了 smtp_user → 发件人就是它
        - 否则用 .env 的 SMTP_FROM_ADDR（未配则退回 SMTP_USERNAME）
        """
        self._ensure_loaded()
        cfg = self._config
        host = cfg.get("smtp_host") or settings.smtp_host
        port = int(cfg.get("smtp_port") or settings.smtp_port or 587)
        user = cfg.get("smtp_user") or settings.smtp_username
        password = _decrypt_secret(cfg.get("smtp_pass") or "") or settings.smtp_password
        if cfg.get("smtp_user"):
            from_addr = cfg["smtp_user"]
        else:
            from_addr = settings.smtp_from_addr or settings.smtp_username
        return host, port, user, password, from_addr

    def send_single(self, to: str, subject: str, body: str) -> str:
        """发送单封邮件（用于邀请/重置密码等场景）。"""
        self._ensure_loaded()
        html = f"<div style='font-family:sans-serif;max-width:600px;margin:0 auto'><p>{body.replace(chr(10), '<br>')}</p></div>"
        smtp_host, smtp_port, smtp_user, smtp_pass, from_addr = self._resolve_smtp()
        if not smtp_host and not smtp_user:
            return "SMTP 未配置（服务器地址与账号均未填写，请到设置页或 .env 配置 SMTP_HOST / SMTP_USERNAME）"
        if not smtp_host:
            return "SMTP 未配置（缺少服务器地址 SMTP_HOST，请到设置页 SMTP 或 .env 配置）"
        if not smtp_user:
            return "SMTP 未配置（缺少账号 SMTP_USERNAME，请到设置页 SMTP 或 .env 配置）"
        msg = MIMEText(html, "html", "utf-8")
        msg["Subject"] = subject
        msg["From"] = from_addr
        msg["To"] = to
        try:
            if smtp_port == 465:
                server = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10)
            else:
                server = smtplib.SMTP(smtp_host, smtp_port, timeout=10)
                server.starttls()
            server.login(smtp_user, smtp_pass)
            server.sendmail(from_addr, [to], msg.as_string())
            server.quit()
            return "ok"
        except Exception as e:
            return str(e)

    def send_daily_report(self) -> str:
        """发送日报（包含看板数据）。"""
        self._ensure_loaded()
        cfg = self._config
        bid = cfg.get("board_id", "")
        # 获取看板卡片数据
        cards_html = ""
        if bid:
            try:
                from ..utils.board_store import get_board_store
                from ..db.tenant_connector import get_executor
                store = get_board_store(self._tenant_id)
                board = store.get_board(bid)
                if board and board.cards:
                    executor = get_executor(self._tenant_id)
                    cards_html = '<h2>📊 看板数据</h2>'
                    for card in board.cards[:8]:
                        try:
                            result = executor.execute(card.sql)
                            rows_html = '<table><tr>' + ''.join(f'<th>{c}</th>' for c in (result.columns or [])[:6]) + '</tr>'
                            for row in (result.rows or [])[:10]:
                                rows_html += '<tr>' + ''.join(f'<td>{v if v is not None else ""}</td>' for v in row[:6]) + '</tr>'
                            rows_html += '</table>'
                            cards_html += f'<div style="margin:12px 0"><h4>{card.question}</h4>{rows_html}</div>'
                        except Exception as card_err:
                            logger.warning(f"邮件日报卡片查询失败 (card={card.question[:30]}): {card_err}")
            except Exception as e:
                cards_html = f"<p>看板数据加载失败: {e}</p>"

        body = f"""<html><body style="font-family:sans-serif;max-width:700px;margin:20px auto">
<h1>{cfg.get('subject', 'NL2SQL 数据日报')}</h1>
<p>{_time.strftime('%Y-%m-%d %H:%M')} 自动生成</p>
{cards_html or '<p>暂未绑定看板，请在邮件配置中设置 board_id</p>'}
<hr><p style="color:#999;font-size:11px">NL2SQL 自动推送</p>
</body></html>"""
        return self._send_email(body)

    def _send_email(self, html_body: str) -> str:
        """实际发送邮件（日报/测试）。"""
        self._ensure_loaded()
        cfg = self._config
        smtp_host, smtp_port, smtp_user, smtp_pass, from_addr = self._resolve_smtp()
        if not cfg.get("to") or not smtp_host or not smtp_user:
            return "请先配置收件人和 SMTP"
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = cfg.get("subject", "NL2SQL")
            msg["From"] = from_addr
            msg["To"] = cfg["to"]
            msg.attach(MIMEText(html_body, "html", "utf-8"))
            if smtp_port == 465:
                server = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=30)
            else:
                server = smtplib.SMTP(smtp_host, smtp_port, timeout=30)
                server.starttls()
            server.login(smtp_user, smtp_pass)
            server.sendmail(from_addr, [cfg["to"]], msg.as_string())
            server.quit()
            return "邮件发送成功"
        except Exception as e:
            return f"发送失败: {e}"


# 全局单例（per-tenant：邮件配置按租户落盘 data/{tenant_id}/email_schedule.json）
_schedulers: dict[str, EmailScheduler] = {}
_schedulers_lock = threading.Lock()


def get_email_scheduler(tenant_id: str = "default") -> EmailScheduler:
    with _schedulers_lock:
        if tenant_id not in _schedulers:
            _schedulers[tenant_id] = EmailScheduler(tenant_id=tenant_id)
        return _schedulers[tenant_id]
