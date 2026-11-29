"""S8a · 案例知识条目（**摄取 + 审核 + 失效**）。

## 它不是什么

不做检索（S8b）、不做评估（S8c）。KB 的上传/解析/切分/向量/检索/租户隔离今天
全有（`utils/doc_store.py`、`api/routes_kb.py`）；本模块只补三件 KB 里没有的：

1. **绑定**：条目 → 哪次处置 / 哪几起案件 / 谁审的；
2. **审核态**：`draft → active → retired`（未审结论入检索库 = 知识污染）；
3. **失效**：改判/转待核时同步把条目撤出检索面。

## 三条红线（写进代码的形态）

- 🔴 **正文真值在 KB 文档里**：`active` 后条目 = 专用 KB 里那份 Markdown
  （`doc_id`）；元数据表只存索引与**入库前草稿**，⛔ 两处正文同时当真相。
- 🔴 **`source_refs` 只进元数据，⛔ 进可检索文本**：检索不该能按案件号/身份证号
  把条目召回（R5）。
- 🔴 **去重键 = `sha256(排序后的成员案件 id)`，⛔ 用 `cluster_id`**：簇 id 只在
  成员完全一样时稳定（`entity_graph/cluster.py::_cluster_id`），用它去重会重复入库。

## 失败形态

- 确认并案触发的草稿生成 **fail-soft**：失败只记日志，⛔ 影响处置（旁路增强）；
- 用户点「确认入库」/「失效」**不 fail-soft**：没落库/没删文档必须报出来，
  否则界面说「已入库」而检索永远查不到（或已撤下却还能召回）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from datetime import datetime

from ..utils.tenant_config_store import TenantConfigStoreMixin, _config_locked
from .implicit_features import IMPLICIT_SCHEMA

__all__ = [
    "KB_NAME",
    "MAX_PLAYBOOK",
    "MAX_SUMMARY",
    "STATUSES",
    "approve_entry",
    "clean_members",
    "clean_tags",
    "dedupe_key",
    "discard_entry",
    "draft_from_cluster",
    "ensure_kb",
    "find_kb",
    "get_entry",
    "list_entries",
    "on_cluster_confirmed",
    "on_cluster_retired",
    "render_markdown",
    "retire_entry",
    "search",
    "switch",
    "update_entry",
]

logger = logging.getLogger(__name__)

STATUSES = ("draft", "active", "retired")

#: 专用 KB 的名字（租户内唯一）。🔴 条目 ⛔ 混进用户自己的知识库：
#: 删知识库会把条目一起带走，检索 scope 也无法收窄到「只查案例知识」。
KB_NAME = "案例知识（研判）"

MAX_SUMMARY = 500
MAX_PLAYBOOK = 1000
MAX_MEMBERS = 500
_MAX_TITLE = 200

_DIM_LABEL = {key: label for key, (label, _values) in IMPLICIT_SCHEMA.items()}

#: Markdown 文件名里不能出现的字符（保留中文/空格以外的一切交给 re 清）。
_BAD_FILENAME = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def _session():
    from ..models.base import get_meta_session

    return get_meta_session()


def _settings():
    from ..config import settings

    return settings


class _ConfigStore(TenantConfigStoreMixin):
    """只为了借用 `Tenant.config` 的跨 store 写锁；`_config_key` 不参与读写。"""

    _config_key = "entity_graph"

    @_config_locked
    def set_kb_id(self, tenant_id: str, kb_id: str) -> None:
        from ..models.core import Tenant as TenantModel

        s = _session()
        try:
            row = (s.query(TenantModel)
                   .filter(TenantModel.tenant_id == tenant_id)
                   .with_for_update()
                   .first())
            if row is None:  # 空间行不存在 ⇒ 跳过缓存（KB 行本身仍可查到）
                return
            cfg = self._config_of(row)
            block = cfg.get("entity_graph")
            if not isinstance(block, dict):
                block = {}
            block["case_knowledge_kb"] = kb_id
            cfg["entity_graph"] = block
            self._save_config(s, row, cfg)
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()


_cfg = _ConfigStore()


def _tenant_override(tenant_id: str) -> bool | None:
    """`Tenant.config["entity_graph"]["case_knowledge"]` 是布尔才认。"""
    if not tenant_id:
        return None
    try:
        from ..models.core import Tenant as TenantModel

        s = _session()
        try:
            row = s.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            cfg = (row.config or {}) if row is not None else {}
        finally:
            s.close()
        block = cfg.get("entity_graph")
        if isinstance(block, dict) and isinstance(block.get("case_knowledge"), bool):
            return bool(block["case_knowledge"])
    except Exception as e:  # noqa: BLE001 —— 读不到 = 没有覆盖
        logger.warning("案例知识：读租户开关失败（tenant=%s）：%s", tenant_id, e)
    return None


def switch(tenant_id: str) -> bool:
    """租户覆盖优先，缺键 ⇒ 平台开关（默认关）。每次现读。"""
    override = _tenant_override(tenant_id)
    if override is not None:
        return override
    return bool(getattr(_settings(), "entity_graph_case_knowledge", False))


def clean_members(members) -> list[str]:
    """成员案件 id → 去重、保序、截断上限的字符串列表。"""
    out: list[str] = []
    seen: set[str] = set()
    for m in members or []:
        if isinstance(m, bool):
            continue
        value = str(m).strip()
        if value and value not in seen:
            seen.add(value)
            out.append(value)
    return out[:MAX_MEMBERS]


def dedupe_key(case_ids) -> str:
    """🔴 成员集合哈希 —— ⛔ cluster_id（成员一变簇 id 就变，会重复入库）。"""
    joined = ",".join(sorted({str(c) for c in (case_ids or [])}))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def clean_tags(tags) -> dict[str, str]:
    """七维枚举校验：未知维度/枚举外值 ⇒ `ValueError`（⛔ 静默吞掉用户输入）。"""
    if tags is None:
        return {}
    if not isinstance(tags, dict):
        # 端点把 ValueError 映射成 400（⛔ 改成 TypeError 会掉进 500）
        raise ValueError("tags 必须是对象（维度 → 值）")  # noqa: TRY004
    out: dict[str, str] = {}
    for key, value in tags.items():
        k = str(key or "").strip()
        v = str(value or "").strip()
        spec = IMPLICIT_SCHEMA.get(k)
        if spec is None:
            raise ValueError(f"未知标签维度：{k}")
        if v and v not in spec[1]:
            raise ValueError(f"{spec[0]}（{k}）没有这个值：{v}")
        if v:
            out[k] = v
    return out


def _row_dict(row) -> dict:
    """ORM 行 → 前端形状。坏 JSON 一律当空（读路径不必炸）。"""
    def _obj(text: str) -> dict:
        try:
            value = json.loads(text or "{}")
            return value if isinstance(value, dict) else {}
        except (TypeError, ValueError):
            return {}

    refs = _obj(row.source_refs)
    case_ids = refs.get("case_ids") if isinstance(refs.get("case_ids"), list) else []
    return {
        "id": row.id,
        "source_kind": row.source_kind or "",
        "source_refs": refs,
        "case_count": len(case_ids),
        "title": row.title or "",
        "tags": _obj(row.tags),
        "summary": row.summary or "",
        "playbook": row.playbook or "",
        "doc_id": row.doc_id or "",
        "kb_id": row.kb_id or "",
        "status": row.status or "draft",
        "dedupe_key": row.dedupe_key or "",
        "created_by": row.created_by or "",
        "reviewed_by": row.reviewed_by or "",
        "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else "",
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def _truncate(text: str, limit: int, field: str) -> str:
    value = str(text or "").strip()
    if len(value) > limit:
        raise ValueError(f"{field}超过 {limit} 字（当前 {len(value)} 字）")
    return value


def render_markdown(entry: dict) -> str:
    """条目 → 进 KB 的 Markdown。🔴 只拼标题/标签/摘要/要点，⛔ 案件 id / 原文。"""
    tags = entry.get("tags") or {}
    tag_lines = [
        f"- {_DIM_LABEL.get(k, k)}：{v}" for k, v in tags.items() if v
    ]
    source = (
        f"人工确认的串并案（{entry.get('case_count', 0)} 起）"
        if entry.get("source_kind") == "cluster" else "人工录入"
    )
    parts = [
        f"# {entry.get('title') or '案例知识条目'}",
        "",
        f"> 来源：{source}",
        "",
        "## 标签",
        "\n".join(tag_lines) if tag_lines else "（无）",
        "",
        "## 摘要",
        entry.get("summary") or "（无）",
        "",
        "## 处置要点",
        entry.get("playbook") or "（无）",
        "",
    ]
    return "\n".join(parts)


def find_kb(tenant_id: str) -> str | None:
    """只读：本空间的专用 KB id（不存在 ⇒ `None`）。**⛔ 为检索建库**。"""
    from ..models.kb import KnowledgeBase

    tenant_id = str(tenant_id or "").strip()
    if not tenant_id:
        return None
    s = _session()
    try:
        row = (s.query(KnowledgeBase)
               .filter(KnowledgeBase.tenant_id == tenant_id,
                       KnowledgeBase.name == KB_NAME)
               .order_by(KnowledgeBase.created_at.asc())
               .first())
        return row.id if row is not None else None
    finally:
        s.close()


def ensure_kb(tenant_id: str) -> str:
    """专用 KB 惰性创建（按名字查 ⇒ 幂等）。返回 `kb_id`。

    名字是唯一真值来源，`Tenant.config["entity_graph"]["case_knowledge_kb"]`
    只是缓存 —— 缓存丢了/写失败也不会建出第二个库。
    """
    from ..models.kb import KnowledgeBase

    tenant_id = str(tenant_id or "").strip()
    if not tenant_id:
        raise ValueError("缺 tenant_id")
    existing = find_kb(tenant_id)
    if existing:
        return existing
    s = _session()
    try:
        kb_id = uuid.uuid4().hex[:12]
        s.add(KnowledgeBase(
            id=kb_id, tenant_id=tenant_id, name=KB_NAME,
            description="研判确认并案后人工审核入库的案例知识（自动维护，⛔ 手工删改）",
            created_at=datetime.now()))  # noqa: DTZ005
        s.commit()
        logger.info("📚 案例知识专用 KB 已创建（tenant=%s, kb=%s）", tenant_id, kb_id)
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
    try:
        _cfg.set_kb_id(tenant_id, kb_id)
    except Exception as e:  # noqa: BLE001 —— 缓存写失败不影响 KB 行
        logger.warning("案例知识：回写 tenant.config 的 kb_id 失败：%s", e)
    return kb_id


def _doc_store(tenant_id: str):
    """测试缝：审核/失效要的 DocStore（真实实现按租户单例）。"""
    from ..utils.doc_store import get_doc_store

    return get_doc_store(tenant_id)


def _filename(entry: dict) -> str:
    """`<标题>-<条目 id 前 8 位>.md` —— 同名条目不互相覆盖（KB 同库同名会覆盖）。"""
    title = _BAD_FILENAME.sub(" ", entry.get("title") or "案例知识").strip()
    title = title[:60].strip() or "案例知识"
    return f"{title}-{str(entry.get('id') or '')[:8]}.md"


def draft_from_cluster(tenant_id: str, cluster_id: str, members,
                       *, username: str = "") -> dict | None:
    """确认并案 → 草稿（**纯模板、零模型**）。返回 `{entry, created, reason}`。

    开关关 ⇒ `None`（关闭态**零写入**，与 S5 同：关掉的模块不新增表行）。
    同成员集合已存在 ⇒ `created=False`（不覆盖历史；`retired` 也保留原样）。
    """
    from ..models.utilities import EntityGraphCaseKnowledge

    if not switch(tenant_id):
        return None
    tenant_id = str(tenant_id or "").strip()
    cid = str(cluster_id or "").strip()
    case_ids = clean_members(members)
    if not tenant_id or not cid or len(case_ids) < 2:
        return {"entry": None, "created": False, "reason": "no_members"}
    key = dedupe_key(case_ids)
    now = datetime.now()  # noqa: DTZ005
    s = _session()
    try:
        existing = (s.query(EntityGraphCaseKnowledge)
                    .filter(EntityGraphCaseKnowledge.tenant_id == tenant_id,
                            EntityGraphCaseKnowledge.dedupe_key == key)
                    .first())
        if existing is not None:
            reason = "retired" if existing.status == "retired" else "exists"
            return {"entry": _row_dict(existing), "created": False, "reason": reason}
        n = len(case_ids)
        row = EntityGraphCaseKnowledge(
            id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
            source_kind="cluster",
            source_refs=json.dumps(
                {"cluster_id": cid, "case_ids": case_ids}, ensure_ascii=False),
            title=f"串并案件组（{n} 起）",
            tags="{}",
            summary=(f"本组 {n} 起案件经人工确认为同一串并案。"
                     "摘要与处置要点需审核补充后才能入库。"),
            playbook=("① 核对成员案件的报案时间、地点与涉案账号是否连续；"
                      "② 复核证据链，确认并非仅凭相似度并案；"
                      "③ 按并案后的口径统一侦查方向。"),
            status="draft", dedupe_key=key,
            created_by=str(username or "")[:64],
            created_at=now, updated_at=now)
        s.add(row)
        s.commit()
        return {"entry": _row_dict(row), "created": True, "reason": "created"}
    except Exception:
        s.rollback()
        # 并发确认的竞态：唯一键撞了 ⇒ 以先写入的那条为准（⛔ 报给用户一个假失败）
        try:
            s2 = _session()
            try:
                existing = (s2.query(EntityGraphCaseKnowledge)
                            .filter(EntityGraphCaseKnowledge.tenant_id == tenant_id,
                                    EntityGraphCaseKnowledge.dedupe_key == key)
                            .first())
                if existing is not None:
                    return {"entry": _row_dict(existing), "created": False,
                            "reason": "exists"}
            finally:
                s2.close()
        except Exception:  # noqa: BLE001,S110 —— 回查失败就照原样抛，调用方 fail-soft
            pass
        raise
    finally:
        s.close()


def on_cluster_confirmed(tenant_id: str, cluster_id: str, members,
                         *, username: str = "") -> None:
    """处置路由的旁路钩子：**永不抛**（草稿失败⛔ 影响确认并案）。"""
    try:
        result = draft_from_cluster(tenant_id, cluster_id, members,
                                    username=username)
        if result is not None and result.get("created"):
            logger.info("📚 案例知识草稿已生成（tenant=%s, cluster=%s）",
                        tenant_id, cluster_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("案例知识：确认并案后生成草稿失败（不影响处置）：%s", e)


def _parse_refs(row) -> dict:
    try:
        value = json.loads(row.source_refs or "{}")
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def _retire_row(row, username: str) -> dict:
    """把一行置为 retired 并删 KB 文档（删失败只记日志，⛔ 让状态与文档分叉）。"""
    removed = False
    if row.doc_id:
        try:
            removed = bool(_doc_store(row.tenant_id).remove(row.doc_id))
        except Exception as e:  # noqa: BLE001
            logger.warning("案例知识：删除 KB 文档失败（doc=%s）：%s", row.doc_id, e)
    row.status = "retired"
    row.reviewed_by = str(username or row.reviewed_by or "")[:64]
    row.updated_at = datetime.now()  # noqa: DTZ005
    return {"doc_removed": removed}


def on_cluster_retired(tenant_id: str, cluster_id: str, *, username: str = "") -> int:
    """改判/转待核 → 对应条目 retired + 删文档。**幂等**：找不到 = 0，⛔ 报错。"""
    from ..models.utilities import EntityGraphCaseKnowledge

    if not switch(tenant_id):
        return 0
    tenant_id = str(tenant_id or "").strip()
    cid = str(cluster_id or "").strip()
    if not tenant_id or not cid:
        return 0
    s = _session()
    try:
        rows = (s.query(EntityGraphCaseKnowledge)
                .filter(EntityGraphCaseKnowledge.tenant_id == tenant_id,
                        EntityGraphCaseKnowledge.status != "retired")
                .all())
        hit = [r for r in rows if _parse_refs(r).get("cluster_id") == cid]
        for row in hit:
            _retire_row(row, username)
        if hit:
            s.commit()
        return len(hit)
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def get_entry(tenant_id: str, entry_id: str) -> dict | None:
    from ..models.utilities import EntityGraphCaseKnowledge

    tenant_id = str(tenant_id or "").strip()
    if not tenant_id or not entry_id:
        return None
    s = _session()
    try:
        row = (s.query(EntityGraphCaseKnowledge)
               .filter(EntityGraphCaseKnowledge.tenant_id == tenant_id,
                       EntityGraphCaseKnowledge.id == entry_id)
               .first())
        return _row_dict(row) if row is not None else None
    finally:
        s.close()


def list_entries(tenant_id: str, *, status: str = "",
                 limit: int = 200) -> list[dict]:
    """本空间条目（默认全部状态）。`doc_missing` 只对 `active` 有值（三态）。"""
    from ..models.utilities import DocEntry, EntityGraphCaseKnowledge

    tenant_id = str(tenant_id or "").strip()
    if not tenant_id:
        return []
    status = str(status or "").strip()
    if status and status not in STATUSES:
        raise ValueError("status 只有 draft / active / retired")
    s = _session()
    try:
        q = s.query(EntityGraphCaseKnowledge).filter(
            EntityGraphCaseKnowledge.tenant_id == tenant_id)
        if status:
            q = q.filter(EntityGraphCaseKnowledge.status == status)
        rows = (q.order_by(EntityGraphCaseKnowledge.updated_at.desc())
                .limit(max(1, min(int(limit), 500))).all())
        items = [_row_dict(r) for r in rows]
        doc_ids = [it["doc_id"] for it in items
                   if it["status"] == "active" and it["doc_id"]]
        present: set[str] = set()
        if doc_ids:
            present = {did for (did,) in s.query(DocEntry.id).filter(
                DocEntry.tenant_id == tenant_id,
                DocEntry.id.in_(doc_ids)).all()}
        for it in items:
            if it["status"] != "active":
                it["doc_missing"] = None       # 不适用（草稿/已失效）
            elif not it["doc_id"]:
                it["doc_missing"] = True       # 状态说已入库，却没有文档
            else:
                it["doc_missing"] = it["doc_id"] not in present
        return items
    finally:
        s.close()


async def search(tenant_id: str, *, query: str = "", tags=None, top_k: int = 5,
                 username: str = "") -> dict:
    """检索**已入库**案例（S8b）。返回三态：`ok:true, items` / `ok:false, degraded`。

    🔴 **scope 服务端固定**：只查本空间专用 KB（`find_kb`），⛔ 接受调用方传 `kb_id`
    —— 传别家/别的库就是越权。KB 没配 ⇒ `kb_not_configured`，**⛔ 为检索建库**。
    🔴 **只回 `active`**：即使向量库里残留了 `draft`/`retired` 的文档 id，也按元数据
    表的状态挡掉（R4 的第二道闸）。
    🔴 检索不参与打分、不改簇（R1）；结果只展示。
    """
    from ..models.utilities import EntityGraphCaseKnowledge

    if not switch(tenant_id):
        return {"ok": False, "items": [], "degraded": {
            "reason": "disabled", "message": "案例知识未启用"}}
    tag_map = clean_tags(tags)
    question = " ".join(
        [str(query or "").strip()]
        + [f"{_DIM_LABEL.get(k, k)}：{v}" for k, v in tag_map.items()]
    ).strip()
    if not question:
        raise ValueError("请输入关键词或选择标签")
    top_k = max(1, min(int(top_k or 5), 20))
    kb = find_kb(tenant_id)
    if not kb:
        return {"ok": False, "items": [], "degraded": {
            "reason": "kb_not_configured",
            "message": "本空间还没有已入库的案例知识（审核入库一次后自动创建专用知识库）"}}

    try:
        rows = await _doc_store(tenant_id).test_retrieve(
            question, kb_id=kb, top_k=top_k)
    except Exception as e:  # noqa: BLE001 —— 检索面异常要如实降级，⛔ 画成 0 条
        logger.warning("案例知识：检索失败（tenant=%s）：%s", tenant_id, e)
        rows = [{"error": str(e)}]
    error = next((str(r.get("error") or "") for r in rows or []
                  if isinstance(r, dict) and r.get("error")), "")
    if error:
        return {"ok": False, "items": [], "degraded": {
            "reason": "retrieve_failed", "message": error}}

    # 每个文档取**最高分那一条**（结果已按分数排序）；info 行不是结果。
    by_doc: dict[str, dict] = {}
    for r in rows or []:
        if not isinstance(r, dict) or r.get("source") == "info":
            continue
        did = str(r.get("doc_id") or "")
        if did and did not in by_doc:
            by_doc[did] = r
    items: list[dict] = []
    if by_doc:
        s = _session()
        try:
            entries = (s.query(EntityGraphCaseKnowledge)
                       .filter(EntityGraphCaseKnowledge.tenant_id == tenant_id,
                               EntityGraphCaseKnowledge.status == "active",
                               EntityGraphCaseKnowledge.doc_id.in_(list(by_doc)))
                       .all())
            by_doc_id = {r.doc_id: _row_dict(r) for r in entries}
        finally:
            s.close()
        for did, hit in by_doc.items():
            entry = by_doc_id.get(did)
            if entry is None:      # 🔴 非 active / 别家的文档 ⇒ 丢弃
                continue
            items.append({
                "entry_id": entry["id"],
                "title": entry["title"],
                "snippet": str(hit.get("text") or "")[:240],
                "source_kind": entry["source_kind"],
                "tags": entry["tags"],
                "doc_id": entry["doc_id"],
                "source_case_count": entry["case_count"],
                "score": round(float(hit.get("score") or 0), 4),
            })
            if len(items) >= top_k:
                break

    try:
        from ..utils.audit_log import audit

        audit(username or "anonymous", "entity_graph.case_knowledge_search",
              f"标签 {len(tag_map)} 项 · 关键词 {len(str(query or '').strip())} 字"
              f" · 命中 {len(items)} 条")
    except Exception as e:  # noqa: BLE001
        logger.warning("案例知识：检索审计写入失败：%s", e)
    return {"ok": True, "items": items, "degraded": None}


def update_entry(tenant_id: str, entry_id: str, *, title=None, summary=None,
                 playbook=None, tags=None) -> dict | None:
    """改草稿。`active` 拒绝（改正文请直接在 KB 里改，避免两处正文）。"""
    from ..models.utilities import EntityGraphCaseKnowledge

    now = datetime.now()  # noqa: DTZ005
    clean_tags_value = clean_tags(tags) if tags is not None else None
    s = _session()
    try:
        row = (s.query(EntityGraphCaseKnowledge)
               .filter(EntityGraphCaseKnowledge.tenant_id == str(tenant_id or ""),
                       EntityGraphCaseKnowledge.id == entry_id)
               .first())
        if row is None:
            return None
        if row.status != "draft":
            raise ValueError("只有草稿能改；已入库条目请在知识库里直接编辑")
        if title is not None:
            value = str(title or "").strip()
            if not value:
                raise ValueError("标题不能为空")
            row.title = _truncate(value, _MAX_TITLE, "标题")
        if summary is not None:
            row.summary = _truncate(summary, MAX_SUMMARY, "摘要")
        if playbook is not None:
            row.playbook = _truncate(playbook, MAX_PLAYBOOK, "处置要点")
        if clean_tags_value is not None:
            row.tags = json.dumps(clean_tags_value, ensure_ascii=False)
        row.updated_at = now
        s.commit()
        return _row_dict(row)
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


async def approve_entry(tenant_id: str, entry_id: str, *, username: str = "") -> dict | None:
    """审核入库：写 KB 文档（真值）→ `active`。已 active ⇒ 幂等返回。"""
    from ..models.utilities import EntityGraphCaseKnowledge

    tenant_id = str(tenant_id or "").strip()
    s = _session()
    try:
        row = (s.query(EntityGraphCaseKnowledge)
               .filter(EntityGraphCaseKnowledge.tenant_id == tenant_id,
                       EntityGraphCaseKnowledge.id == entry_id)
               .first())
        if row is None:
            return None
        if row.status == "active":
            return _row_dict(row)
        if row.status == "retired":
            raise ValueError("已失效的条目不能直接入库（重新确认会生成新草稿）")
        entry = _row_dict(row)
    finally:
        s.close()

    kb_id = ensure_kb(tenant_id)
    doc = await _doc_store(tenant_id).add(
        filename=_filename(entry), content=render_markdown(entry), kb_id=kb_id)
    now = datetime.now()  # noqa: DTZ005
    s = _session()
    try:
        row = (s.query(EntityGraphCaseKnowledge)
               .filter(EntityGraphCaseKnowledge.tenant_id == tenant_id,
                       EntityGraphCaseKnowledge.id == entry_id)
               .first())
        if row is None:
            raise ValueError("条目在入库过程中被删除")
        row.status = "active"
        row.doc_id = doc.id
        row.kb_id = kb_id
        row.reviewed_by = str(username or "")[:64]
        row.reviewed_at = now
        row.updated_at = now
        s.commit()
        return _row_dict(row)
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def retire_entry(tenant_id: str, entry_id: str, *, username: str = "") -> dict | None:
    """显式失效。已 retired ⇒ 幂等返回；不存在 ⇒ `None`。"""
    from ..models.utilities import EntityGraphCaseKnowledge

    s = _session()
    try:
        row = (s.query(EntityGraphCaseKnowledge)
               .filter(EntityGraphCaseKnowledge.tenant_id == str(tenant_id or ""),
                       EntityGraphCaseKnowledge.id == entry_id)
               .first())
        if row is None:
            return None
        if row.status == "retired":
            return {**_row_dict(row), "doc_removed": False}
        result = _retire_row(row, username)
        s.commit()
        return {**_row_dict(row), **result}
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def discard_entry(tenant_id: str, entry_id: str) -> bool:
    """丢弃草稿（物理删行）。`active` 必须先失效，⛔ 直接删。"""
    from ..models.utilities import EntityGraphCaseKnowledge

    s = _session()
    try:
        row = (s.query(EntityGraphCaseKnowledge)
               .filter(EntityGraphCaseKnowledge.tenant_id == str(tenant_id or ""),
                       EntityGraphCaseKnowledge.id == entry_id)
               .first())
        if row is None:
            return False
        if row.status != "draft":
            raise ValueError("只有草稿能丢弃；已入库条目请先失效")
        s.delete(row)
        s.commit()
        return True
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
