"""报告送达（通知 / 邮件）—— 调度器与「立即发送」**共用一份**。

## 🔴 两处必须共用，理由与 BR-1 的 `curated_exec` 同源

「到点自动发」和「人点一下马上发」如果各写一套，两边的正文措辞、附件带不带、
失败怎么报会慢慢分叉，而分叉的那一半**没人测**。所以送达只有这一个入口。

## 🔴 邮件**必须带附件**（2026-10-28 用户拍板）

旧正文写的是「文件在『智能调度 → 文件』里」，但附件是按**创建者**列的
（`agent_attachment.owner`）⇒ 裸邮箱收件人打开文件屏根本看不到那份 docx，
那句话对他**是假的**。现在带 docx 附件；取不到文件时才如实说明文件在谁那里。

## 🔴 失败必须**回给调用方**

`send_single` 在 SMTP 未配置时不抛异常、只返回一句原因。旧代码把它丢进
`logger.warning` 就完了 ⇒ 计划状态写着「成功」、收件人什么都没收到。这里把
每个收件人的结果收集起来返回，由调用方（计划行 / 接口响应）如实展示。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: 邮件附件上限。超了就不带附件并在正文里说明 —— ⛔ 不静默丢附件。
MAX_ATTACH_BYTES = 20 * 1024 * 1024

#: 正文里最多列几个缺数据槽位（与旧行为一致）。
_MAX_GAPS = 5


def _load_one(tenant_id: str, owner: str, conv_id: str, att_id: str,
              fallback_name: str, what: str) -> tuple[str, bytes] | None:
    """按附件 id 把字节读出来；任何一步不成立都返回 `None`（原因由正文交代）。"""
    try:
        from ..agent.attachments import AgentAttachmentStore

        store = AgentAttachmentStore(tenant_id, owner, conv_id)
        row = store.find(att_id)
        if row is None:
            logger.warning(f"[report] {what} {att_id} 查不到，本次不带")
            return None
        disk = store.path_of(att_id, row.get("ext") or "")
        if disk is None or not disk.exists():
            logger.warning(f"[report] {what}文件不在磁盘上（{att_id}），本次不带")
            return None
        size = disk.stat().st_size
        if size > MAX_ATTACH_BYTES:
            logger.warning(f"[report] {what} {size} 字节超过上限，本次不带")
            return None
        name = str(row.get("filename") or "") or fallback_name
        return name, disk.read_bytes()
    except Exception as e:  # noqa: BLE001 —— 取不到附件不该让整封邮件发不出去
        logger.warning(f"[report] 读取{what}失败（{att_id}）: {e}")
        return None


def load_attachment(tenant_id: str, owner: str, result: dict | None
                    ) -> tuple[str, bytes] | None:
    """从一次生成结果里把产物字节取出来；取不到返回 `None`（原因由正文交代）。

    ⚠️ 作用域 = `(tenant_id, owner, conversation_id)`：`owner` 是**生成这份报告的人**，
    不是收件人。⛔ 别拿收件人去开 store —— 那查的是别人的会话目录。
    """
    if not result or not result.get("ok"):
        return None
    att_id = str(result.get("attachment_id") or "")
    conv_id = str(result.get("conversation_id") or "")
    filename = str(result.get("filename") or "")
    if not (att_id and conv_id and filename and owner):
        return None
    return _load_one(tenant_id, owner, conv_id, att_id, filename, "报告附件")


def load_pdf_copy(tenant_id: str, owner: str, result: dict | None
                  ) -> tuple[str, bytes] | None:
    """🆕 F-4③：定时报告另存的 PDF 版（`generate_report(pdf_copy=True)` 产出的）。

    ⚠️ 键**恒存在**（空串 = 没做）：这里只看 `pdf_attachment_id` 有没有值，
    ⛔ 不去猜"没有 pdf 键是不是旧数据"。
    """
    if not result or not result.get("ok"):
        return None
    att_id = str(result.get("pdf_attachment_id") or "")
    conv_id = str(result.get("conversation_id") or "")
    filename = str(result.get("pdf_filename") or "")
    if not (att_id and conv_id and filename and owner):
        return None
    return _load_one(tenant_id, owner, conv_id, att_id, filename, "PDF 版")


def build_body(*, name: str, result: dict | None, error: str, owner: str,
               has_attachment: bool, has_pdf: bool = False,
               pdf_error: str = "") -> tuple[str, str]:
    """`(标题, 正文)`。成功与失败两种形状，⛔ 失败也照样发（收件人要知道没生成）。"""
    if result is not None and result.get("ok"):
        filename = str(result.get("filename") or "")
        title = f"定期报告：{name}"
        body = f"《{result.get('title') or name}》已生成（{filename}）。"
        if has_attachment:
            body += "\n完整文件见本邮件附件。"
        else:
            body += (f"\n报告文件归档在「{owner}」的『智能调度 → 文件』里"
                     f"（其他人的文件屏看不到这份文件）。")
        # 🆕 F-4③：PDF 版有没有、没成是什么原因 —— 都要如实写进正文。
        # ⛔ 不写"另附 PDF"当它其实没附上：收件人翻遍附件找不到只会以为漏发。
        if has_pdf:
            body += "\n另附 PDF 版（手机 / 微信里直接可看，不必装 Word）。"
        elif pdf_error:
            body += f"\nPDF 版没生成：{pdf_error}"
        gaps = list(result.get("gaps") or [])
        if gaps:
            body += (f"\n⚠️ 有 {len(gaps)} 个槽位缺数据："
                     f"{'；'.join(str(g) for g in gaps[:_MAX_GAPS])}")
        return title, body
    title = f"定期报告失败：{name}"
    return title, f"本次没有生成：{error or '原因未知'}"


def deliver(tenant_id: str, *, name: str, result: dict | None, error: str,
            recipients: list[str], owner: str, dedupe_key: str) -> list[dict]:
    """把一份报告发给所有收件人，返回**逐人结果** `[{who, ok, reason, channel}]`。

    - 含 `@` ⇒ 当裸邮箱，只发信（`channel="email"`）；
    - 否则当空间内用户名 ⇒ 站内通知 + （有邮箱就）发信
      （`channel="inbox"` / `"inbox+email"`）；
    - 单个收件人失败**不拖累**后面的（逐个 try）。

    ## 🔴 `channel` 是用来**拆开"已发送"**的，不是装饰

    2026-10-28 用户看着「已发送 1 位」却一封邮件没收到。`ok` 只回答"这个收件人
    有没有送达"，回答不了"走的是哪条腿"：用户名收件人没填邮箱时 `ok=True`
    其实只写了站内铃铛。前端必须能分档展示（`邮件已交寄 / 仅站内通知 / 没发出去`），
    ⛔ 别让它去正则匹配 `reason` 里的中文。
    `channel` 的取值：`email`（只发信）/ `inbox`（只站内）/ `inbox+email`（两条腿）
    / `none`（一条都没走成）。
    """
    from ..utils.email_scheduler import get_email_scheduler

    attachment = load_attachment(tenant_id, owner, result)
    pdf_copy = load_pdf_copy(tenant_id, owner, result)
    # 顺序 = 邮件里的顺序：原件在前、PDF 在后。空列表 ⇒ 不带附件（`send_single` 认）。
    attachments = [a for a in (attachment, pdf_copy) if a]
    title, body = build_body(name=name, result=result, error=error, owner=owner,
                             has_attachment=attachment is not None,
                             has_pdf=pdf_copy is not None,
                             pdf_error=str((result or {}).get("pdf_error") or ""))
    scheduler = get_email_scheduler(tenant_id)
    out: list[dict] = []

    for recipient in recipients or []:
        who = str(recipient or "").strip()
        if not who:
            continue
        try:
            if "@" in who:
                status = scheduler.send_single(who, title, body,
                                               attachments=attachments)
                out.append({"who": who, "ok": status == "ok", "channel": "email",
                            "reason": "" if status == "ok" else str(status)})
                continue
            _write_inbox(tenant_id, who, name, title, body, result, dedupe_key)
            email = _user_email(who)
            if not email:
                # 站内通知已经送到，这个人没有邮箱 ⇒ 不算失败，但也不假装发过信。
                out.append({"who": who, "ok": True, "channel": "inbox",
                            "reason": "站内通知（该用户没填邮箱）"})
                continue
            status = scheduler.send_single(email, title, body,
                                           attachments=attachments)
            out.append({"who": who, "ok": status == "ok",
                        "channel": "inbox+email" if status == "ok" else "inbox",
                        "reason": "" if status == "ok" else f"{email}：{status}"})
        except Exception as e:  # noqa: BLE001 —— 一个收件人失败不拖累别人
            logger.warning(f"[report] 报告送达失败（收件人={who}）: {e}")
            out.append({"who": who, "ok": False, "channel": "none", "reason": str(e)})
    return out


def _write_inbox(tenant_id: str, owner: str, name: str, title: str, body: str,
                 result: dict | None, dedupe_key: str) -> None:
    from ..alerts.inbox import InboxItem, NotificationInbox

    NotificationInbox(tenant_id, owner).add(InboxItem(
        tenant_id=tenant_id, owner=owner, kind="report",
        task_id=str((result or {}).get("run_id") or dedupe_key),
        title=title, body=body,
        ref_id=(result or {}).get("attachment_id") or "",
        # 同一次触发同一收件人只写一行（重试 / 重复投递都不该在铃铛里加戏）
        dedupe_key=dedupe_key,
    ))


def _user_email(username: str) -> str:
    try:
        from ..auth.user_store import UserStore

        user = UserStore().get(username)
        return (getattr(user, "email", "") or "") if user else ""
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[report] 读取收件人邮箱失败（{username}）: {e}")
        return ""
