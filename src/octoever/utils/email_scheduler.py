"""
邮件定时推送 —— 看板数据定时邮件报告。
"""

from __future__ import annotations

import json
import logging
import smtplib
import threading
import time as _time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)


def _obfuscate(plain: str) -> str:
    """用 JWT secret 对字符串做 XOR 混淆（非强加密，但避免明文存储）。"""
    if not plain:
        return ""
    key = settings.jwt_secret.encode()[:32]  # 取前 32 字节
    data = plain.encode()
    result = bytes(b ^ key[i % len(key)] for i, b in enumerate(data))
    return result.hex()


def _deobfuscate(encoded: str) -> str:
    """解混淆。"""
    if not encoded:
        return ""
    key = settings.jwt_secret.encode()[:32]
    try:
        data = bytes.fromhex(encoded)
        return bytes(b ^ key[i % len(key)] for i, b in enumerate(data)).decode()
    except (ValueError, UnicodeDecodeError):
        return ""  # 解码失败，返回空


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
            except Exception as e:
                logger.warning(f"邮件配置读取失败，使用默认值: {e}")
                self._config = {"enabled": False, "to": "", "subject": "NL2SQL 数据日报",
                                "smtp_host": "", "smtp_port": 587, "smtp_user": "",
                                "smtp_pass": "", "hour": 9, "minute": 0, "board_id": "",
                                "period": "daily", "weekdays": [0,1,2,3,4], "monthday": 1}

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
            self._config["smtp_pass"] = _obfuscate(smtp_pass)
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
        password = _deobfuscate(cfg.get("smtp_pass") or "") or settings.smtp_password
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
