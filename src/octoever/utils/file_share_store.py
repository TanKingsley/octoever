"""文件分享 —— **匿名只读链接**（sid 即凭证）。

口径与既有卡片/看板分享（`utils/share_store.py` + `/share/{sid}`）保持一致：
- **sid 就是访问凭证**：128bit 熵的 uuid4().hex，不可枚举；列表与撤销仍要登录；
- 到期后一律按「不存在或已过期」处理（⛔ 不区分，免得拿 id 试出"这条存在过"）；
- 只能看到**这一份文件**：分享记录里存的是 `(tenant, conversation, attachment, ext)`，
  公开读路径**不经过**用户作用域（打开链接的人没有 username），路径由记录自己的四元组拼。

🔴 公开读面**只回文件本身**：不列目录、不回元数据库里的别的东西、不允许 `..` 穿越
（`shared_path` 里三道判）。字节永远按记录的 ext 拼路径 —— ⛔ 不接受调用方传路径。

🔴 **内联白名单**（`INLINE_TYPES`）刻意短：`text/html` / `image/svg+xml` **不在里面** ——
它们能在本站源里执行脚本。`.html`（网页演示稿）的预览走"取文本 + iframe srcdoc 沙箱"，
⛔ 不是让浏览器把这个响应当文档渲染。
"""

from __future__ import annotations

import logging
import mimetypes
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from ..agent.attachments import shared_path, shared_render_path, shared_text_path
from .office_render import RENDERABLE_EXTS

logger = logging.getLogger(__name__)

#: 分享页「纯文本预览」一次回吐的上限（字符数）。
#: ⚠️ 与 `attachments.PREVIEW_MAX_CHARS` **同口径但别复用**：那条是登录面右栏的，
#: 这条是匿名面 —— 两者的流量模型不同，将来一方要收紧时不该被另一方绑住。
#: 🔴 超限必须**如实说**（响应头 `X-Truncated: 1`），⛔ 不静默截断。
TEXT_MAX_CHARS = 400_000

# 同一份文件同时最多留几条链接（超出删最旧的）：链接是"临时的"，不是历史存档。
MAX_PER_ATTACHMENT = 20
# 上限一年，防一次坏请求造出"到 9999 年"的链接。
MAX_EXPIRE_HOURS = 24 * 366

# 🔴 能在分享页里**直接内联渲染**的媒体类型（其余一律 `attachment` 下载）。
# 判媒体类型而不是后缀：后缀是用户起的，浏览器按 Content-Type 决定怎么处理字节。
INLINE_TYPES = frozenset({
    "application/pdf",
    "image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp",
    "text/plain",   # 纯文本不会执行脚本；markdown / csv / json 都归到这一档
})

# 可"按文本抓下来再渲染"的后缀（分享页的 JS 自己决定怎么显示）。
_TEXT_EXTS = frozenset({"md", "markdown", "txt", "log", "csv", "tsv", "json", "yaml", "yml", "xml", "sql", "py", "js", "ts", "css", "html", "htm"})


def content_type(filename: str, ext: str) -> str:
    """给个像样的 Content-Type（认不出 ⇒ 二进制流，照样下载得下来）。"""
    media = mimetypes.guess_type(filename or f"x.{ext}")[0]
    return media or "application/octet-stream"


def preview_kind(filename: str, ext: str) -> str:
    """分享页**原字节**能怎么渲染：`pdf` / `image` / `text` / `html` / `download`。

    ⚠️ `text` 是"取文本放进 `<pre>`"，`html` 是"取文本放进 iframe srcdoc 沙箱" ——
    后者只给网页演示稿（`.html`），⛔ 不是把任意 html 当本站页面渲染。

    🔴 `download` ⛔ **不等于"不能预览"**：`docx` / `xlsx` / `pptx` 的原字节浏览器读
    不了，但它们有另外两条路（见 `public_dict` 的 `text_preview` / `render_pdf`）。
    """
    ext = (ext or "").lower()
    media = content_type(filename, ext)
    if media == "application/pdf":
        return "pdf"
    if media.startswith("image/"):
        return "image"
    if ext in ("html", "htm"):
        return "html"
    if ext in _TEXT_EXTS or media.startswith("text/"):
        return "text"
    return "download"


def inline_ok(media: str) -> bool:
    """这个类型能不能 `Content-Disposition: inline`（见模块头）。"""
    return media in INLINE_TYPES


def content_disposition(filename: str, fallback: str,
                        disposition: str = "attachment") -> str:
    """附件的下载头。⛔ **不能照抄本仓别处的 `filename="{name}"`**。

    那条先例自己的注释就写着「若哪天把 `version` 放宽到允许中文，这一行会变成 500
    （HTTP 头是 latin-1）」（`admin/agent_skill_routes.py:269`）—— 而**附件名就是用户起的**，
    中文是最常见的情况（`报告.pdf`）⇒ 直接插值 = 用户传个中文名，下载就 500。
    ⇒ `filename*=` 走 RFC 5987 的百分号编码，另给一个纯 ASCII 的 `filename=` 兜底
    （老客户端挑它）。⚠️ 兜底用 `fallback`（服务端生成的 `{id}.{ext}`，恒 ASCII），
    ⛔ 不是把中文转拼音或删字符 —— 那会让下载下来的名字"看着像、其实不对"。

    🔴 `disposition` 只有两档，且 `inline` **只给 `INLINE_TYPES` 里的类型**：
    本仓上传件带用户内容，浏览器在我们这个源里渲染任意字节是另一件事。
    """
    return (f'{disposition}; filename="{fallback}"; '
            f"filename*=UTF-8''{quote(filename or fallback, safe='')}")


def _now() -> datetime:
    return datetime.now()


def is_expired(row) -> bool:
    """到期判定。🔴 **NULL 是永久，⛔ 不是过期**（三态里的第三态）。"""
    exp = getattr(row, "expires_at", None)
    return bool(exp is not None and exp <= _now())


def _to_dict(row) -> dict:
    return {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "owner": row.owner or "",
        "conversation_id": row.conversation_id or "",
        "attachment_id": row.attachment_id or "",
        "filename": row.filename or "",
        "ext": row.ext or "",
        "size_bytes": int(row.size_bytes or 0),
        "created_at": row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
        "expires_at": row.expires_at.strftime("%Y-%m-%d %H:%M:%S") if row.expires_at else "",
    }


def text_path_for(record: dict) -> Path | None:
    """这份文件的**解析产物**（`{id}.parsed.txt`）。⚠️ 不判存在。"""
    return shared_text_path(record.get("tenant_id", ""), record.get("conversation_id", ""),
                            record.get("attachment_id", ""))


def render_path_for(record: dict) -> Path | None:
    """这份文件的 **Office→PDF 缓存**（`{id}.render.pdf`）。⚠️ 不判存在。"""
    return shared_render_path(record.get("tenant_id", ""), record.get("conversation_id", ""),
                              record.get("attachment_id", ""))


def has_parsed_text(record: dict) -> bool:
    p = text_path_for(record)
    try:
        return bool(p and p.exists() and p.stat().st_size > 0)
    except OSError:
        return False


def can_render_pdf(record: dict) -> bool:
    """这份文件**在这里**能不能转成 PDF 预览。

    🔴 判两件、缺一不可：后缀在 `RENDERABLE_EXTS` 里（今天只有 `pptx`）**且**
    机器上真有转换引擎。只判后缀 ⇒ 页面向一条注定 503 的地址要预览，用户看到的
    是"加载中"转一会儿再回落，而不是直接给文本。
    """
    if (record.get("ext") or "").lower() not in RENDERABLE_EXTS:
        return False
    from .office_render import soffice_path
    return soffice_path() is not None


def public_dict(row) -> dict:
    """公开读面能看到的字段 —— ⛔ 不带 tenant / owner / 会话 id / 附件 id。

    打开链接的人只需要"这是哪份文件、多大、什么时候失效、怎么预览"。

    🆕 2026-11-07 用户问「分享出去的文件都支持预览吗」—— 答案分三层，这里是页面
    选路要的两个**事实**（都在服务端判，⛔ 不让前端猜）：
    - `text_preview`：有解析产物 ⇒ 页面可以拿纯文本预览（docx/xlsx/pptx/doc 都靠它，
      **版式不保留**是如实要写出来的代价）；
    - `render_pdf`：这台机器能把它转成 PDF（今天只有 pptx + 装了 soffice）—— 有它就先试
      PDF（最保真），转不出来再回落文本。
    """
    # ⚠️ 两种入参都是合法调用点：自己（`get()`）给的是 dict，别的读路径可能给 ORM 行。
    d = row if isinstance(row, dict) else _to_dict(row)
    media = content_type(d["filename"], d["ext"])
    return {
        "id": d["id"],
        "filename": d["filename"],
        "ext": d["ext"],
        "size_bytes": d["size_bytes"],
        "content_type": media,
        "preview": preview_kind(d["filename"], d["ext"]),
        "inline": inline_ok(media),
        "text_preview": has_parsed_text(d),
        "render_pdf": can_render_pdf(d),
        "expires_at": d["expires_at"],
    }


def parsed_text(record: dict) -> tuple[str, bool]:
    """读解析产物 → `(文本, 是否截断)`。没有 / 读不出来 ⇒ `("", False)`。

    🔴 截断**如实回**（页面要写"只显示前 N 字，完整请下载"）；`TEXT_MAX_CHARS` 是
    字符口径，⛔ 别按字节切（中文按字节切会切出半个字）。
    """
    p = text_path_for(record)
    if p is None:
        return "", False
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        logger.warning("📄 分享页解析产物读不出来（%s）: %s", p.name, e)
        return "", False
    if len(text) > TEXT_MAX_CHARS:
        return text[:TEXT_MAX_CHARS], True
    return text, False


def create(tenant_id: str, owner: str, conversation_id: str, attachment_id: str,
           filename: str, ext: str, size_bytes: int,
           expire_hours: int = 24) -> dict:
    """建一条分享。`expire_hours=0` ⇒ **永久**（NULL）。

    ⚠️ 调用方**必须先**用过作用域校验（`AgentAttachmentStore.find`）—— 这里只落记录。
    """
    from ..models.base import get_meta_session
    from ..models.utilities import FileShare as FileShareModel

    hours = max(0, min(int(expire_hours or 0), MAX_EXPIRE_HOURS))
    now = _now()
    sid = uuid.uuid4().hex
    session = get_meta_session()
    try:
        row = FileShareModel(
            id=sid, tenant_id=tenant_id, owner=owner,
            conversation_id=conversation_id, attachment_id=attachment_id,
            filename=filename or "", ext=(ext or "").lower(),
            size_bytes=int(size_bytes or 0), created_at=now,
            expires_at=(now + timedelta(hours=hours)) if hours > 0 else None,
        )
        session.add(row)
        session.flush()
        # 同一份文件只留最近 MAX_PER_ATTACHMENT 条（删最旧的）
        with session.no_autoflush:
            ids = [r[0] for r in session.query(FileShareModel.id).filter(
                FileShareModel.tenant_id == tenant_id,
                FileShareModel.conversation_id == conversation_id,
                FileShareModel.attachment_id == attachment_id,
            ).order_by(FileShareModel.created_at.asc()).all()]
        if len(ids) > MAX_PER_ATTACHMENT:
            for old_id in ids[:len(ids) - MAX_PER_ATTACHMENT]:
                session.query(FileShareModel).filter(FileShareModel.id == old_id).delete()
        session.commit()
        logger.info("🔗 文件分享创建: id=%s, attachment=%s, expire_hours=%s",
                    sid, attachment_id, hours)
        return _to_dict(row)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get(sid: str) -> dict | None:
    """按 sid 取（**公开面**）。不存在 / 已过期 ⇒ None（调用方一律 404）。"""
    from ..models.base import get_meta_session
    from ..models.utilities import FileShare as FileShareModel

    session = get_meta_session()
    try:
        row = session.query(FileShareModel).filter(FileShareModel.id == sid).first()
        if not row or is_expired(row):
            return None
        return _to_dict(row)
    finally:
        session.close()


def list_for_tenant(tenant_id: str) -> list[dict]:
    """这个空间**全部**文件分享（含已过期 —— 分享管理要能看见并清理它们）。

    ⚠️ 与公开读面不同：这里**要** `tenant_id`，它是登录面的管理列表。
    """
    from ..models.base import get_meta_session
    from ..models.utilities import FileShare as FileShareModel

    session = get_meta_session()
    try:
        rows = session.query(FileShareModel).filter(
            FileShareModel.tenant_id == tenant_id,
        ).order_by(FileShareModel.created_at.desc()).all()
        return [_to_dict(r) for r in rows]
    finally:
        session.close()


def delete_by_id(tenant_id: str, sid: str) -> dict | None:
    """分享管理里删一条（**含已过期**）。不属本空间 ⇒ None。"""
    from ..models.base import get_meta_session
    from ..models.utilities import FileShare as FileShareModel

    session = get_meta_session()
    try:
        row = session.query(FileShareModel).filter(
            FileShareModel.id == sid,
            FileShareModel.tenant_id == tenant_id,
        ).first()
        if row is None:
            return None
        rec = _to_dict(row)
        session.delete(row)
        session.commit()
        return rec
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def active_for(tenant_id: str, conversation_id: str, attachment_id: str) -> dict | None:
    """这份文件**当前有效**的分享（建链接 / 撤销那条面板用，返回最新一条）。"""
    from ..models.base import get_meta_session
    from ..models.utilities import FileShare as FileShareModel

    session = get_meta_session()
    try:
        rows = session.query(FileShareModel).filter(
            FileShareModel.tenant_id == tenant_id,
            FileShareModel.conversation_id == conversation_id,
            FileShareModel.attachment_id == attachment_id,
        ).order_by(FileShareModel.created_at.desc()).all()
        for row in rows:
            if not is_expired(row):
                return _to_dict(row)
        return None
    finally:
        session.close()


def revoke(tenant_id: str, conversation_id: str, attachment_id: str,
           owner: str | None = None) -> int:
    """撤销这份文件的分享。`owner` 传了 ⇒ 只删他建的（文件屏那条）；不传 ⇒ 全都删（级联）。"""
    from ..models.base import get_meta_session
    from ..models.utilities import FileShare as FileShareModel

    session = get_meta_session()
    try:
        q = session.query(FileShareModel).filter(
            FileShareModel.tenant_id == tenant_id,
            FileShareModel.conversation_id == conversation_id,
            FileShareModel.attachment_id == attachment_id,
        )
        if owner is not None:
            q = q.filter(FileShareModel.owner == owner)
        n = q.delete(synchronize_session=False)
        session.commit()
        if n:
            logger.info("🔗 文件分享撤销: attachment=%s, n=%s", attachment_id, n)
        return n
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def revoke_conversation(tenant_id: str, conversation_id: str) -> int:
    """清掉**一条会话**的全部分享（删对话 / 清空附件时的级联）。"""
    from ..models.base import get_meta_session
    from ..models.utilities import FileShare as FileShareModel

    session = get_meta_session()
    try:
        n = session.query(FileShareModel).filter(
            FileShareModel.tenant_id == tenant_id,
            FileShareModel.conversation_id == conversation_id,
        ).delete(synchronize_session=False)
        session.commit()
        return n
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def revoke_conversations(tenant_id: str, conversation_ids: list[str]) -> int:
    """批量版（TTL / 删对话的 `purge_for_conversations` 那条级联）。空列表 ⇒ 0。"""
    ids = [c for c in (conversation_ids or []) if c]
    if not ids:
        return 0
    from ..models.base import get_meta_session
    from ..models.utilities import FileShare as FileShareModel

    session = get_meta_session()
    try:
        n = session.query(FileShareModel).filter(
            FileShareModel.tenant_id == tenant_id,
            FileShareModel.conversation_id.in_(ids),
        ).delete(synchronize_session=False)
        session.commit()
        return n
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def revoke_tenant(tenant_id: str) -> int:
    """空间注销级联：这个空间名下的分享全部作废。"""
    from ..models.base import get_meta_session
    from ..models.utilities import FileShare as FileShareModel

    session = get_meta_session()
    try:
        n = session.query(FileShareModel).filter(
            FileShareModel.tenant_id == tenant_id,
        ).delete(synchronize_session=False)
        session.commit()
        return n
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def path_for(record: dict) -> Path | None:
    """分享记录对应的磁盘路径。⚠️ **不判存在**（调用方判）。"""
    return shared_path(record.get("tenant_id", ""), record.get("conversation_id", ""),
                       record.get("attachment_id", ""), record.get("ext", ""))
