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
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid
from html import escape as _esc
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
    # 🆕 BR-6：日报要用的**报告模板**（日报发的是正式报告附件）。
    # 🔴 只存模板 id —— 只读、不执行：模板解析在 `report/spec.py::resolve_template`。
    "report_id",
}

# SMTP 密码脱敏占位符（对外只返回此值，永不返回明文）
_PASSWORD_MASK = "********"


def _stamp(msg) -> None:
    """补 `Date` 与 `Message-ID`。

    🔴 缺这两个头**不会报错**：`sendmail()` 照样成功、发件箱里也有，而收件方
    完全看不到 —— `Date` 是 RFC 5322 的**必需**头，缺它会被反垃圾评分扣分，
    Gmail 一类收件方**可能**判垃圾甚至直接丢弃，且**不给发件人任何回执**。
    症状正是 2026-10-28 那句「发件箱有两条，Gmail 没收到」。
    两个都按规范补上 —— 这是最便宜、也最容易被忘掉的反垃圾措施。
    """
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()


class EmailScheduler:
    """邮件定时推送调度器。"""

    def __init__(self, tenant_id: str = "default"):
        # 🔴 必须存下来：日报要按这个空间查看板、查用户、写审计与收件箱。
        #    原先 `__init__` 只用它拼路径、没留字段，而 `send_daily_report` 里
        #    `get_board_store(self._tenant_id)` 一直抛 AttributeError ——
        #    被那层 `except` 接住，于是**每一天的日报都只是「看板数据加载失败」**，
        #    界面上配的看板一次也没进过邮件，而且不报错。
        self._tenant_id = tenant_id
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
                                "period": "daily", "weekdays": [0,1,2,3,4], "monthday": 1,
                                "saved_by": ""}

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
        """保存配置（键白名单），SMTP 密码混淆存储，空/占位不覆盖已存密码。

        🔴 `saved_by`（日报的执行身份）**刻意不在** `_ALLOWED_EMAIL_KEYS` 里 ——
        本方法的入参就是客户端 JSON，身份若能从这里进来，等于**客户端可以指定
        以谁的数据权限取数**。它只能由服务端经 `set_identity()` 写入。
        """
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

    def set_identity(self, username: str) -> dict:
        """记录日报的**执行身份**（调用点 = `PUT /email-schedule`，取已认证请求的用户名）。

        ## 🔴 为什么单独一个方法、不并进 `set_config(**kwargs)`

        `set_config` 的入参就是请求体。身份走那个入口 ⇒ 任何人都能把日报改成
        「以 admin 的权限取数」。单独立一个方法、由服务端从 `request.scope` 取名字，
        客户端 JSON 里的 `saved_by` 会被白名单丢掉。

        ⚠️ 身份只影响**后台**日报（`send_daily_report`），不影响页面上任何取数。
        """
        self._ensure_loaded()
        self._config["saved_by"] = username or ""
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

    def smtp_status(self) -> str:
        """SMTP 可用性：可用回空串，否则回**给人看的原因**（与 `send_single` 同一套措辞）。

        🔴 给"保存前先问一句"用：配不出 SMTP 却存下一条计划，收件人一辈子收不到信，
        而计划状态每期都写着成功 —— 这是本仓最忌讳的那种静默。
        """
        self._ensure_loaded()
        smtp_host, _p, smtp_user, _pw, _f = self._resolve_smtp()
        if not smtp_host and not smtp_user:
            return "SMTP 未配置（服务器地址与账号均未填写，请到设置页或 .env 配置 SMTP_HOST / SMTP_USERNAME）"
        if not smtp_host:
            return "SMTP 未配置（缺少服务器地址 SMTP_HOST，请到设置页 SMTP 或 .env 配置）"
        if not smtp_user:
            return "SMTP 未配置（缺少账号 SMTP_USERNAME，请到设置页 SMTP 或 .env 配置）"
        return ""

    def send_single(self, to: str, subject: str, body: str,
                    attachment: tuple[str, bytes] | None = None,
                    *, attachments: list[tuple[str, bytes]] | None = None) -> str:
        """发送单封邮件（用于邀请/重置密码等场景）。

        `attachment=(文件名, 字节)` 时按 `multipart/mixed` 发，附件名原样保留。
        🆕 `attachments=[...]` 可一次带多份（定时报告的「原件 + PDF 版」）；
        两者给了 `attachments` 就不用 `attachment`（⛔ 别合并：调用方想表达的是替换）。
        ⚠️ 这里**不判大小**：上限由调用方（`report/delivery.py`）在取附件时判，
        因为"超限怎么办"是送达语义（不带了要在正文里说），不是 SMTP 语义。
        🔴 报告邮件**必须带附件**：正文那句"文件在文件屏里"对裸邮箱收件人是假的
        （附件按创建者列，他打开文件屏看不到那份 docx）。
        """
        self._ensure_loaded()
        html = f"<div style='font-family:sans-serif;max-width:600px;margin:0 auto'><p>{body.replace(chr(10), '<br>')}</p></div>"
        smtp_host, smtp_port, smtp_user, smtp_pass, from_addr = self._resolve_smtp()
        if not smtp_host and not smtp_user:
            return "SMTP 未配置（服务器地址与账号均未填写，请到设置页或 .env 配置 SMTP_HOST / SMTP_USERNAME）"
        if not smtp_host:
            return "SMTP 未配置（缺少服务器地址 SMTP_HOST，请到设置页 SMTP 或 .env 配置）"
        if not smtp_user:
            return "SMTP 未配置（缺少账号 SMTP_USERNAME，请到设置页 SMTP 或 .env 配置）"
        files = [p for p in (attachments if attachments is not None
                             else ([attachment] if attachment else [])) if p]
        if files:
            msg = MIMEMultipart("mixed")
            msg.attach(MIMEText(html, "html", "utf-8"))
            for name, data in files:
                part = MIMEBase("application", "octet-stream")
                part.set_payload(data)
                encoders.encode_base64(part)
                # 中文文件名必须按 RFC 2231 编码，否则部分客户端会显示成乱码/丢掉后缀
                part.add_header("Content-Disposition", "attachment",
                                filename=("utf-8", "", name))
                msg.attach(part)
        else:
            msg = MIMEText(html, "html", "utf-8")
        msg["Subject"] = subject
        msg["From"] = from_addr
        msg["To"] = to
        _stamp(msg)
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

    def _resolve_identity(self, board) -> str:
        """日报的执行身份 = 看板策展人（`owner`）→ 邮件配置保存人（`saved_by`）→ 空。

        ## 🔴 绝不回落 "default" / 系统身份

        后台没有请求作用域。一个**不存在**的身份会让行级权限、列级权限、脱敏出口、
        查询成本闸**全部静默失效** —— 这正是 BR-1 要修的那个洞。与「报告计划创建者
        停用 ⇒ 计划停用，⛔ 不降级系统身份」是同一条判例。

        候选按上面顺序取**第一个仍然有效**的（存在、且属本空间）；都无效 ⇒ 返回 `""`，
        由调用方 fail-closed。邮箱正文会写明「按 <谁> 的数据权限统计」，所以发生切换
        对收件人是可见的。
        """
        candidates: list[str] = []
        if board is not None and (board.owner or "").strip():
            candidates.append(board.owner.strip())
        saved_by = (self._config.get("saved_by") or "").strip()
        if saved_by and saved_by not in candidates:
            candidates.append(saved_by)

        from ..auth.user_store import UserStore

        store = UserStore()
        for name in candidates:
            try:
                user = store.get(name)
            except Exception as e:  # noqa: BLE001 —— 读不到用户表 = 判不了 ⇒ 换下一个
                logger.warning(f"📧 日报身份校验失败（{name}）: {e}")
                continue
            if user is None:
                logger.warning(f"📧 日报身份 {name} 查无此人，尝试下一个候选")
                continue
            tenant_ids = list(user.tenant_ids or [])
            if tenant_ids and self._tenant_id not in tenant_ids:
                logger.warning(f"📧 日报身份 {name} 不属于空间 {self._tenant_id}，尝试下一个候选")
                continue
            if name != candidates[0]:
                logger.warning(f"📧 日报执行身份回落为 {name}（首选 {candidates[0]} 不可用）")
            return name
        return ""

    async def _abort_no_identity(self, bid: str) -> str:
        """解不出执行身份 ⇒ **一条数据都不取**，写审计 + 通知本空间管理员。"""
        msg = ("定时日报未发送：无法确定执行身份（看板没有策展人，且邮件配置没有记录保存人）。"
               "请在「邮件推送」设置页重新保存一次配置（会把当前管理员记为执行身份），"
               "或给看板指定策展人。")
        return await self._abort_daily(bid, msg, "no-identity")

    # ── 日报 = 一份**正式报告** + 附件（🆕 BR-6）────────────────────────
    #
    # 🔴 原先这里拼 HTML 表格：只有前 8 张卡、没有图、没有证据链、不进报告历史，
    # 也不带行级/列级权限之外任何"这是一份正式件"的性质。整条退役。
    # 现在走 `report/from_board.py` —— 与报告屏「用看板生成」**同一份**逐卡重算，
    # 产物是 docx/pdf，**附件**发给收件人。
    # ⚠️ 正文那句"文件在文件屏里"对裸邮箱收件人是假的（附件按创建者列，他看不到）
    # ⇒ 必须真的把文件带上；发不出附件就不发这封邮件。

    async def _abort_daily(self, bid: str, msg: str, tag: str) -> str:
        """日报发不出去 ⇒ 写审计 + 通知本空间管理员，返回原因（⛔ 静默返回一句话）。

        🔴 静默的后果：收件人那边只是"今天没收到日报"，而配置页上一切正常。
        """
        logger.warning(f"📧 定时日报 [{self._tenant_id}] {msg} board={bid}")
        try:
            from .audit_log import audit
            audit("系统", "定时日报", f"未发送：{msg}"[:200], "")
        except Exception as e:  # noqa: BLE001 —— 审计失败不许挡住通知
            logger.warning(f"📧 日报审计写入失败: {e}")
        try:
            from ..alerts.inbox import InboxItem, NotificationInbox
            from ..auth.user_store import UserStore

            dedupe = f"email:{tag}:{_time.strftime('%Y%m%d', _time.localtime())}"
            for user in UserStore().list_by_tenant(self._tenant_id):
                if getattr(user, "role", "") not in ("admin", "super_admin"):
                    continue
                NotificationInbox(self._tenant_id, user.username).add(InboxItem(
                    tenant_id=self._tenant_id, owner=user.username, kind="report",
                    task_id="", title="定时日报未发送", body=msg,
                    ref_id=bid, dedupe_key=dedupe,
                ))
        except Exception as e:  # noqa: BLE001 —— 通知失败也不能让调度循环炸
            logger.warning(f"📧 日报通知写入失败: {e}")
        return msg

    def _period_for_daily(self):
        """日报这一期覆盖哪段 —— 与报告计划**同一条**推导（`report/period.py`）。

        🔴 推不出来就交**空串**（报告正文写「未识别时间区间」），⛔ 不写「本期」：
        那句看起来正常的话，会让读者以为数就是"这一期"的。
        """
        from ..report.period import derive_from_cron

        cfg = self._config
        try:
            hour = int(cfg.get("hour") or 9)
            minute = int(cfg.get("minute") or 0)
        except (TypeError, ValueError):
            return ""
        kind = str(cfg.get("period") or "daily")
        try:
            if kind == "daily":
                cron = f"{minute} {hour} * * *"
            elif kind == "weekly":
                weekdays = list(cfg.get("weekdays") or [0, 1, 2, 3, 4])
                cron = f"{minute} {hour} * * {int(weekdays[0])}"
            elif kind == "monthly":
                cron = f"{minute} {hour} {int(cfg.get('monthday') or 1)} * *"
            else:
                return ""
            return derive_from_cron(cron)
        except (TypeError, ValueError, IndexError):
            return ""

    async def send_daily_report(self) -> str:
        """发日报：**按策展人身份**生成一份正式报告，把它作为附件发出去。

        ## 四条 fail-closed（每一条都必须留痕，⛔ 不许静默不发）

        1. 没绑看板 / 看板没了 ⇒ 没有什么可填；
        2. 解不出执行身份 ⇒ **一条卡都不跑**（`_abort_no_identity`）——
           回落系统身份会让行级权限/列级权限/脱敏出口/查询成本闸全部失效；
        3. 没选报告模板 / 模板没有结果槽位 ⇒ 卡片接不进去（正式的借口写在
           `_abort_daily` 里发给管理员，而不是发一封"空日报"；模板形状由
           `report/from_board.py` 判，这里只判"选没选"）；
        4. 生成失败（文件没落盘）或发送失败 ⇒ 如实回报，不吞。

        ## 为什么必须 async

        逐卡取数走 `curated_exec.run_card`（与 `/execute-curated` 同一份实现），
        它是 async 的；写同步版会把事件循环卡死。
        """
        self._ensure_loaded()
        cfg = self._config
        bid = str(cfg.get("board_id") or "").strip()
        if not bid:
            return "邮件配置里还没有绑定看板（board_id 为空）⇒ 日报没有可填的数据"

        board = None
        try:
            from ..utils.board_store import get_board_store
            board = get_board_store(self._tenant_id).get_board(bid)
        except Exception as e:  # noqa: BLE001 —— 读不到看板就发不了，但要留痕
            return await self._abort_daily(
                bid, f"看板读取失败（{e}）⇒ 本期日报未发送", "board-read")
        if board is None:
            return await self._abort_daily(
                bid, f"看板不存在或已被删除（board={bid}）⇒ 本期日报未发送", "board-missing")

        cards = list(getattr(board, "cards", None) or [])
        if not cards:
            return await self._abort_daily(
                bid, f"看板《{board.name or bid}》还没有卡片 ⇒ 本期日报未发送", "board-empty")

        identity = self._resolve_identity(board)
        if not identity:
            return await self._abort_no_identity(bid)

        rid = str(cfg.get("report_id") or "").strip()
        if not rid:
            return await self._abort_daily(
                bid,
                "日报现在发的是**正式报告附件**，但邮件配置里还没选报告模板（report_id）"
                "⇒ 本期日报未发送。请到「邮件推送」设置里选一份带「结果槽位」的模板。",
                "no-template")

        # ⚠️「模板没有结果槽位」**不在这里判** —— `generate_from_board` 第一件事就是它
        # （同一条信息两处判，漂掉的那份不会报错，只会让一句借口消失）。
        from ..report.spec import SpecError, resolve_template
        from ..report.from_board import FromBoardError, generate_from_board

        try:
            spec = resolve_template(self._tenant_id, rid)
        except SpecError as e:
            return await self._abort_daily(
                bid, f"日报用的报告模板不可用：{e.detail} ⇒ 本期未发送", "bad-template")
        try:
            from ..utils.tenant_features import is_enabled
            missing = [m for m in spec.requires_modules if not is_enabled(self._tenant_id, m)]
        except Exception:  # noqa: BLE001 —— 判不了模块就不拦（报告那边会再判一次）
            missing = []
        if missing:
            return await self._abort_daily(
                bid,
                f"模板《{spec.name}》依赖的模块「{'、'.join(missing)}」在本空间没有开通"
                "⇒ 本期未发送", "no-module")

        role = ""
        try:
            from ..auth.user_store import UserStore
            user = UserStore().get(identity)
            role = (getattr(user, "role", "") or "") if user else ""
        except Exception:  # noqa: BLE001 —— 角色读不到 ⇒ 按最低权限（宁少不多）
            role = ""

        period = self._period_for_daily()
        try:
            out = await generate_from_board(
                spec, tenant_id=self._tenant_id, username=identity,
                # 🔴 读不到角色时按 viewer 走：宁可少取，不可多取。
                role=role or "viewer", board=board,
                card_ids=[str(c.id) for c in cards],
                period=(period.text() if period else ""),
                purpose="定时日报",
            )
        except FromBoardError as e:
            # 越权 / 卡片没了 ⇒ 整单打回（与报告屏同一条判例），正文如实写原因。
            return await self._abort_daily(
                bid, f"日报取数被拒：{e.detail} ⇒ 本期未发送", "from-board")

        if not out.get("ok") or not out.get("bytes"):
            return await self._abort_daily(
                bid,
                f"报告没生成出来：{out.get('error') or '没有产物文件'} ⇒ 本期未发送",
                "generate")

        to = str(cfg.get("to") or "").strip()
        if not to:
            return await self._abort_daily(
                bid, "邮件配置里没有收件人（to 为空）⇒ 报告已生成但没有发出", "no-to")

        subject = str(cfg.get("subject") or "NL2SQL 数据日报").strip() or "数据日报"
        gaps = list(out.get("gaps") or [])
        lines = [
            f"报告《{out.get('title') or spec.name}》已生成，见附件。",
            "",
            (f"本期有 {len(gaps)} 处缺口（附件里已逐条标注）：" if gaps
             else "本期没有缺口（全部槽位都取到了数）。"),
        ]
        lines += [f"· {g}" for g in gaps[:10]]
        if len(gaps) > 10:
            lines.append(f"· …另有 {len(gaps) - 10} 处，详见附件")
        lines += [
            "",
            f"本报告按「{identity}」的数据权限取数 —— 同一个人以外看到的行/列可能不同。",
            (f"运行记录：report_runs#{out.get('run_id')}" if out.get("run_id") else ""),
        ]
        body = "\n".join(lines).strip()
        result = self.send_single(
            to, subject, body,
            attachment=(str(out.get("filename") or "report.docx"),
                        bytes(out.get("bytes") or b"")),
        )
        if result != "ok":
            return await self._abort_daily(
                bid, f"报告已生成，但邮件没发出去：{result}", "send-failed")
        return result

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
            _stamp(msg)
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
