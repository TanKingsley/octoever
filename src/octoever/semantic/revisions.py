"""语义层变更记录：草稿 / 审核 / 版本快照 / 回滚（O-7 后半 + O-8）。

设计：`docs/semantic-change-review-design.md`。一张追加式表 `semantic_revisions`
统管四件事 —— 编辑、导入、回滚**都写成 revision**，待审的改动**只活在表里**，
不进正式三表 ⇒ 提示词天然看不到草稿，⛔ 不需要额外过滤。

## 三条最容易做错的口径

1. 🔴 **审核开关缺键 = 关**（`Tenant.config["semantic_review"]`）。默认开会把所有人的
   保存变成「待审核」= 破坏性变更。与 [[agent-scenario-design]] 同口径，与租户能力门控
   （缺键=开）**相反**。
2. 🔴 **回滚 = 追加一条新 revision**，⛔ 不是删历史、也不是把旧行改回 pending。
   与「模板回滚 = 新版本 + 自留档」同一口径：回滚本身也留痕、也可再回滚。
3. 🔴 **审核通过前必须 CAS**：`before`（提交时正式表的值）与当前正式表不一致 ⇒ 拒绝落地。
   否则甲改了 A、乙改了 B 都点了保存，后审的那个会把先审的那个**静默覆盖**。

## 谁不用审

`actor_level >= 100`（admin / super_admin）自己提交的改动**直接 approved**，但**照样记
revision** —— 同一个人既是提交者又是审核者时，审核流名存实亡。提交门槛仍是 `semantic`（60）。
"""
from __future__ import annotations

import copy
import logging
import uuid
from datetime import datetime

from ..models.base import get_meta_session
from ..models.core import Tenant
from ..models.semantic import (
    SemanticExclusion as _ExclusionModel,
    SemanticMetric as _MetricModel,
    SemanticRelation as _RelationModel,
    SemanticRevision,
    SemanticTerm as _TermModel,
)

logger = logging.getLogger(__name__)

KINDS = ("term", "metric", "relation")
ACTIONS = ("create", "update", "delete")
PENDING = "pending"
APPROVED = "approved"
REJECTED = "rejected"
SUPERSEDED = "superseded"

_MODELS = {"term": _TermModel, "metric": _MetricModel, "relation": _RelationModel}

#: payload / before 认的字段 = 用户**能编辑**的字段。⛔ `id` / `tenant_id` / `created_at`
#: 不在内（身份不是内容）；⛔ `pack_id` / `pack_version` 也不在内 —— 来源列只由 installer
#: 写，放进 payload 等于让一次编辑把手工行变成包行（卸载时会连带删掉）。
_FIELDS = {
    "term": ("name", "aliases", "definition", "sql_fragment", "tags", "category",
             # 层级（③）：草稿/快照/回滚的总白名单，漏加 ⇒ 编辑上级**静默丢失**
             # （`_same()` 也判不出变化 —— 界面显示"保存成功"但层级没动）。
             "parent_id"),
    "metric": (
        "name", "aliases", "expr", "default_table", "default_filter", "time_column",
        "group_columns", "format", "target", "category", "definition", "published",
        "visible_roles", "owner", "version",
        # 口径类型（SQL 型指标）。🔴 这一份是创建/更新/**审核草稿**/快照/回滚的总白名单：
        # 漏加 ⇒ 全链路静默丢字段，且 `_same()` 判不出变化（"保存成功但没改"）。
        "source_kind", "sql_text",
    ),
    "relation": ("from_col", "to_col", "join_type", "description"),
}

_LIST_FIELDS = {"group_columns", "visible_roles"}
#: 与 `store.py::_EMPTY_AS_NULL` 同一口径：这两列空串与 NULL 同义（「没填」）
_EMPTY_AS_NULL = {"owner", "version", "parent_id"}   # parent_id：NULL 与 "" 同义（= 顶层）


class RevisionError(Exception):
    """业务性拒绝。路由层按 `code` 映射 HTTP 状态（batch B）。"""
    code = "revision_error"


class RevisionNotFound(RevisionError):
    code = "not_found"


class RevisionNotPending(RevisionError):
    code = "not_pending"


class RevisionStale(RevisionError):
    """并发冲突：提交后正式表已经被别人改过（含「行被删了」与「行已存在」）。"""
    code = "stale"


class RevisionNoteRequired(RevisionError):
    code = "note_required"


# ---- 读配置 / 判是否需要审 ----


def review_enabled(tenant_id: str) -> bool:
    """本空间是否开启语义层审核。**缺键 = 关**（⛔ 别改成默认开，见模块头）。

    只认 JSON 布尔 `True`：配置被手改成字符串 `"false"` 时**不该**被当成开 —— 与
    「一次误写不该让功能永久卡死」同一条纪律（宁可退化成关，也不能把所有人锁在待审核）。
    """
    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == tenant_id).first()
        cfg = (row.config if row else None) or {}
    finally:
        session.close()
    return cfg.get("semantic_review") is True


def set_review_enabled(tenant_id: str, enabled: bool) -> bool:
    """写审核开关（界面入口：语义层配置里那颗开关，门 = `semantic_review`）。

    🔴 **读-改-写整包**，⛔ 别 `row.config = {"semantic_review": x}` 整块替换 ——
    `tenants.config` 是多个功能共用的一个大 JSON，整块写会把别人的子键全抹掉
    （`utils/tenant_config_store.py` 的注释就是为这条存在的）。
    🔴 锁也照那边的口径：**按租户共享的进程锁 + `with_for_update()` 行锁**，
    否则与爬虫/数据源/智能调度任何一处的保存并发时，必有一个 key 被静默丢弃。
    """
    from ..utils.tenant_config_store import _get_tenant_lock

    with _get_tenant_lock(tenant_id):
        session = get_meta_session()
        try:
            row = (session.query(Tenant)
                   .filter(Tenant.tenant_id == tenant_id)
                   .with_for_update()
                   .first())
            if row is None:
                raise RevisionNotFound("空间不存在")
            cfg = copy.deepcopy(row.config or {})
            if not isinstance(cfg, dict):
                cfg = {}
            cfg["semantic_review"] = bool(enabled)
            row.config = cfg
            row.updated_at = datetime.now()
            session.commit()
        finally:
            session.close()
    # 复读一遍：回给界面的是**落库后的真值**，⛔ 别把入参原样当结果（写失败的假象最贵）
    return review_enabled(tenant_id)


def needs_review(tenant_id: str, actor_level: int) -> bool:
    """要不要走待审。管理者（`>=100`）自己提交的直接落地，但仍记 revision。"""
    return review_enabled(tenant_id) and actor_level < 100


def new_entity_id() -> str:
    """新建条目**提交时**就占好 id（8 位 hex，与 store 现有生成方式一致）。

    🔴 必须提交时固定：否则「同一条待审改动」无法与将来的正式行对上（判据⑩），
    版本列表也会断（设计稿 §6.2）。
    """
    return uuid.uuid4().hex[:8]


def new_batch_id() -> str:
    return uuid.uuid4().hex


# ---- 快照 ----


def _norm(kind: str, key: str, value):
    """把值归一成可比较/可回放的形式。

    - 列表列：`None` 与 `[]` 同义（模型默认是 `list`，但历史行可能是 NULL）；
    - `owner` / `version`：空串与 NULL 同义（`store._EMPTY_AS_NULL`）；
    - 文本列：`None` 读成空串（模型默认也是空串）。
    """
    if key in _LIST_FIELDS:
        return list(value or [])
    if key in _EMPTY_AS_NULL:
        return value or None
    if value is None:
        return ""
    return value


def _snapshot_row(kind: str, row) -> dict | None:
    if row is None:
        return None
    return {k: _norm(kind, k, getattr(row, k, None)) for k in _FIELDS[kind]}


def snapshot(kind: str, row) -> dict | None:
    """对外暴露的快照函数（测试与审计用）。`row=None` ⇒ `None`（条目不存在）。"""
    return _snapshot_row(kind, row)


def _find_row(session, kind: str, entity_id: str, tenant_id: str):
    model = _MODELS[kind]
    return session.query(model).filter(
        model.id == entity_id, model.tenant_id == tenant_id,
    ).first()


def current_snapshot(kind: str, entity_id: str, tenant_id: str) -> dict | None:
    """正式三表里这一条的当前全量值（不存在 ⇒ None）。"""
    session = get_meta_session()
    try:
        return _snapshot_row(kind, _find_row(session, kind, entity_id, tenant_id))
    finally:
        session.close()


def _same(kind: str, payload: dict | None, snapshot_now: dict | None) -> bool:
    """CAS 比较。`payload` 是**提交时**的 before，`snapshot_now` 是现在的正式值。"""
    if payload is None or snapshot_now is None:
        return payload is None and snapshot_now is None
    for k in _FIELDS[kind]:
        if _norm(kind, k, payload.get(k)) != snapshot_now.get(k):
            return False
    return True


# ---- 记录读写 ----


def _row_to_dict(row: SemanticRevision) -> dict:
    return {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "entity_kind": row.entity_kind,
        "entity_id": row.entity_id,
        "action": row.action,
        "status": row.status,
        "payload": row.payload or {},
        "before": row.before,
        "batch_id": row.batch_id,
        "source": row.source,
        "note": row.note or "",
        "submitted_by": row.submitted_by or "",
        # 直接给前端显示的字符串（⛔ 别留 datetime：FastAPI 会编成 ISO，界面里就是一串带 T 的原文）
        "submitted_at": row.submitted_at.strftime("%Y-%m-%d %H:%M") if row.submitted_at else "",
        "reviewed_by": row.reviewed_by or "",
        "reviewed_at": row.reviewed_at.strftime("%Y-%m-%d %H:%M") if row.reviewed_at else "",
        "review_note": row.review_note or "",
    }


def _insert(session, *, tenant_id, kind, entity_id, action, status, payload, before,
            source="ui", note="", batch_id=None, actor="") -> SemanticRevision:
    row = SemanticRevision(
        tenant_id=tenant_id, entity_kind=kind, entity_id=entity_id,
        action=action, status=status,
        payload=payload or {}, before=before,
        batch_id=batch_id, source=source, note=(note or "")[:256],
        submitted_by=actor or "", submitted_at=datetime.now(),
    )
    session.add(row)
    return row


#: 每条实体**最多保留**的版本条数（2026-11-15 用户拍板：只留最近 8 版，更久远的不必保存）。
#: 保留窗口是**滑动**的：再来一次编辑，最老那条被清掉、最新那条进来。
MAX_KEPT = 8


def _prune(session, tenant_id: str, kind: str, entity_id: str) -> int:
    """把该实体超出 `MAX_KEPT` 的旧版本删掉，返回删掉的条数。

    🔴 **`pending` 一律不删**：它是那条待审改动**唯一**的一份存档（正式三表里没有草稿），
    删了就等于「有人提交过、但没人再找得到」。所以实体的实际条数可能是 8 + 未审条数。

    ⚠️ 版本号 `rN` 是**当前保留窗口内的名次**（`version_of()` 数的是现存 approved 行），
    不是「累计编辑次数」—— 剪枝之后它会回落到 1..8。要累计次数只能另存一列，本批不做。
    """
    rows = session.query(SemanticRevision.id, SemanticRevision.status).filter(
        SemanticRevision.tenant_id == tenant_id,
        SemanticRevision.entity_kind == kind,
        SemanticRevision.entity_id == entity_id,
    ).order_by(SemanticRevision.id.desc()).all()
    if len(rows) <= MAX_KEPT:
        return 0
    gone = [rid for rid, st in rows[MAX_KEPT:] if st != PENDING]
    if gone:
        session.query(SemanticRevision).filter(
            SemanticRevision.id.in_(gone)
        ).delete(synchronize_session=False)
    return len(gone)


def _prune_safely(session, tenant_id: str, kind: str, entity_id: str) -> None:
    """剪枝是**附带收益**，失败不许让保存/审核失败（与历史写入同一条 fail-soft 口径）。"""
    if kind not in KINDS:
        return
    try:
        session.flush()
        _prune(session, tenant_id, kind, entity_id)
    except Exception:
        logger.warning("语义层历史剪枝失败（不影响保存）", exc_info=True)


def _supersede_pending(session, tenant_id, kind, entity_id, keep_id=None) -> int:
    """同一实体的旧待审自动让位（判据⑦）。

    🔴 不是可选项：连改三次而三条都挂着 pending，审的人会同时看到 v2/v3，
    **点「通过」的顺序决定线上是什么** —— 本仓最恨这种不确定。
    """
    q = session.query(SemanticRevision).filter(
        SemanticRevision.tenant_id == tenant_id,
        SemanticRevision.entity_kind == kind,
        SemanticRevision.entity_id == entity_id,
        SemanticRevision.status == PENDING,
    )
    if keep_id is not None:
        q = q.filter(SemanticRevision.id != keep_id)
    n = 0
    for row in q.all():
        row.status = SUPERSEDED
        n += 1
    return n


def list_revisions(tenant_id: str, kind: str, entity_id: str) -> list[dict]:
    """某条目的版本列表（含 pending / rejected），按 id 倒序。"""
    _check_kind(kind)
    session = get_meta_session()
    try:
        rows = session.query(SemanticRevision).filter(
            SemanticRevision.tenant_id == tenant_id,
            SemanticRevision.entity_kind == kind,
            SemanticRevision.entity_id == entity_id,
        ).order_by(SemanticRevision.id.desc()).all()
        return [_row_to_dict(r) for r in rows]
    finally:
        session.close()


def pending_revisions(tenant_id: str, kind: str | None = None) -> list[dict]:
    session = get_meta_session()
    try:
        q = session.query(SemanticRevision).filter(
            SemanticRevision.tenant_id == tenant_id,
            SemanticRevision.status == PENDING,
        )
        if kind:
            _check_kind(kind)
            q = q.filter(SemanticRevision.entity_kind == kind)
        return [_row_to_dict(r) for r in q.order_by(SemanticRevision.id.asc()).all()]
    finally:
        session.close()


def pending_count(tenant_id: str) -> int:
    session = get_meta_session()
    try:
        return session.query(SemanticRevision).filter(
            SemanticRevision.tenant_id == tenant_id,
            SemanticRevision.status == PENDING,
        ).count()
    finally:
        session.close()


def version_of(tenant_id: str, kind: str, entity_id: str, revision_id: int) -> int:
    """版本号 = 该实体 `approved` 条目里 id <= 本条的条数（r1, r2, …）。

    ⚠️ 与 `Metric.version`（口径版本号，**自由文本**）不是一回事，⛔ 别合并。
    """
    session = get_meta_session()
    try:
        return session.query(SemanticRevision).filter(
            SemanticRevision.tenant_id == tenant_id,
            SemanticRevision.entity_kind == kind,
            SemanticRevision.entity_id == entity_id,
            SemanticRevision.status == APPROVED,
            SemanticRevision.id <= revision_id,
        ).count()
    finally:
        session.close()


def full_payload(kind: str, values: dict) -> dict:
    """把「用户提交的字段」补成**目标全量**（缺的键用该类型的默认值）。

    ⚠️ 路由层拿到的是 `exclude_none=True` 的**部分**字段（PUT 语义 = 没传的不改），
    而 revision 的 `payload` 必须是**全量**（判据③：落地要能表达「把某列清空」）。
    更新路径应传 `{**当前值, **本次改动}`；新建路径直接传表单值。
    """
    _check_kind(kind)
    defaults = {"published": True}
    out = {k: _norm(kind, k, defaults.get(k)) for k in _FIELDS[kind]}
    out.update({k: _norm(kind, k, v) for k, v in (values or {}).items() if k in _FIELDS[kind]})
    return out


#: 审计文案里的字段显示名。⚠️ 只影响**审计日志**，⛔ 不改 payload 的键（键是契约）。
_FIELD_LABELS = {
    "name": "名称", "aliases": "别名", "definition": "定义", "sql_fragment": "SQL片段",
    "tags": "标签", "category": "分组", "expr": "表达式", "default_table": "默认表",
    "default_filter": "默认过滤", "time_column": "时间列", "group_columns": "分组列",
    "format": "格式", "target": "目标值", "published": "发布", "visible_roles": "可见角色",
    "owner": "负责人", "version": "口径版本", "from_col": "起点列", "to_col": "终点列",
    "join_type": "关联方式", "description": "说明",
    # 层级（③）与 SQL 型指标：漏了只会让审计日志里出现英文键，不报错 —— 补上，
    # 前端 `revFieldLabels()` 用的是同一套中文（两处别各说各的）。
    "parent_id": "上级术语", "source_kind": "口径类型", "sql_text": "SQL 口径",
}


def _short(value, limit: int = 60) -> str:
    s = "" if value is None else str(value)
    return s if len(s) <= limit else s[:limit] + "…"


def diff_summary(kind: str, before: dict | None, payload: dict | None, *, limit: int = 600) -> str:
    """人话「改了什么」= 逐字段 旧 → 新。

    ⚠️ 只给**审计日志**用（`audit_log.detail` 是 Text，不限长）。⛔ 不塞进接口响应：
    前端已有字段级并对，后端拼的文案改一次就要回归一次（设计稿 §5 响应形状）。
    """
    before = before or {}
    payload = payload or {}
    parts = []
    for k in _FIELDS[kind]:
        old = _norm(kind, k, before.get(k))
        new = _norm(kind, k, payload.get(k))
        if old != new:
            parts.append(f"{_FIELD_LABELS.get(k, k)}: {_short(old)} → {_short(new)}")
    text = "；".join(parts)
    return text[:limit] + ("…" if len(text) > limit else "")


def _check_kind(kind: str) -> None:
    if kind not in KINDS:
        raise ValueError(f"未知实体类型: {kind}")


def _check_action(action: str) -> None:
    if action not in ACTIONS:
        raise ValueError(f"未知动作: {action}")


# ---- 落地 ----


def _guard_term_parent(session, tenant_id: str, entity_id: str, parent_id) -> None:
    """术语层级的**写入点**环检测（`_apply` 是真正落库的唯一地方，审核通过也走这里）。

    路由层已经先拦一次（给用户 409 文案），这里兜住两段窗口：
    「提交后到批准之间别人又改了层级」与「不开审核时直接落地」。
    成环**不会报错**，只会让解析器的父链永远走不完。
    """
    cur = parent_id or None
    seen: set[str] = set()
    while cur:
        if cur == entity_id:
            raise RevisionError("上级术语不能是自己或自己的下级（会成环）")
        if cur in seen:
            raise RevisionError("术语层级里已有环，无法确定父链")
        seen.add(cur)
        row = session.query(_TermModel).filter(
            _TermModel.id == cur, _TermModel.tenant_id == tenant_id).first()
        if row is None:
            raise RevisionError("上级术语不存在")
        cur = row.parent_id


def _apply(session, *, tenant_id, kind, entity_id, action, payload) -> None:
    """把目标状态写进正式表。**payload 是全量**（含空串字段），⛔ 只 `setattr` 非空字段
    —— 那会让「把负责人清空」这类编辑永远落不了地（判据③）。

    调用方负责事务与 CAS；本函数只改行。
    """
    row = _find_row(session, kind, entity_id, tenant_id)
    if action == "delete":
        if row is not None:
            if kind == "term":
                # 🔴 级联**必须挂在这里**：这是真实删除路径（含审核批准），
                #    `store.delete_term` 只覆盖批量删除/直接调用那条路。两处口径必须一致：
                #    子术语退回顶层 + 带走引用它的互斥行（⛔ 不留悬挂，lint 会报 error）。
                from sqlalchemy import or_
                session.query(_TermModel).filter(
                    _TermModel.tenant_id == tenant_id,
                    _TermModel.parent_id == entity_id,
                ).update({"parent_id": None}, synchronize_session=False)
                session.query(_ExclusionModel).filter(
                    _ExclusionModel.tenant_id == tenant_id,
                    or_(_ExclusionModel.a_term_id == entity_id,
                        _ExclusionModel.b_term_id == entity_id),
                ).delete(synchronize_session=False)
            session.delete(row)
        return
    if kind == "term":
        _guard_term_parent(session, tenant_id, entity_id, (payload or {}).get("parent_id"))
    if row is None:
        row = _MODELS[kind](id=entity_id, tenant_id=tenant_id, created_at=datetime.now())
        session.add(row)
    for k in _FIELDS[kind]:
        if k in (payload or {}):
            setattr(row, k, _norm(kind, k, payload[k]))


def _reload_store(store) -> None:
    """落地后重建内存缓存 —— resolver / GET /semantic 都读内存 list。

    ⚠️ fail-soft：重建失败不该把「已经写进库」的保存报成失败（下次读会自己重载）。
    """
    if store is None:
        return
    try:
        store.reload()
    except Exception:
        logger.warning("语义层变更落地后重建缓存失败", exc_info=True)


def submit_change(store, *, kind: str, entity_id: str, action: str, payload: dict,
                  actor: str = "", actor_level: int = 0, source: str = "ui",
                  note: str = "", batch_id: str | None = None) -> dict:
    """提交一次变更（编辑 / 导入 / 回滚的唯一入口）。

    - **review 关（或提交者 >=100）**：先写正式三表，再追加一条 `approved` revision。
      追加 revision **失败不许**让保存失败（fail-soft：历史是附带收益，不是保存的前置
      条件）；反过来，正式表写失败时**⛔ 不会**留下 approved 记录（顺序保证）。
    - **review 开**：只写 `pending` revision，正式表一个字都不动（判据①）。

    返回 revision 的 dict（`status` 告诉调用方是落地了还是进待审）。
    """
    _check_kind(kind)
    _check_action(action)
    tenant_id = store.tenant_id
    before = current_snapshot(kind, entity_id, tenant_id)
    if action == "create" and before is not None:
        raise RevisionStale("该条目已存在，不能重复新建")
    if action in ("update", "delete") and before is None:
        raise RevisionNotFound("条目不存在（可能已被别人删除）")

    if needs_review(tenant_id, actor_level):
        session = get_meta_session()
        try:
            _supersede_pending(session, tenant_id, kind, entity_id)
            row = _insert(
                session, tenant_id=tenant_id, kind=kind, entity_id=entity_id,
                action=action, status=PENDING, payload=payload, before=before,
                source=source, note=note, batch_id=batch_id, actor=actor,
            )
            _prune_safely(session, tenant_id, kind, entity_id)
            session.commit()
            return _row_to_dict(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # review 关：与今天的行为逐字节一致，只是多留一份历史（判据④）
    session = get_meta_session()
    try:
        _apply(session, tenant_id=tenant_id, kind=kind, entity_id=entity_id,
               action=action, payload=payload)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    _reload_store(store)

    session = get_meta_session()
    try:
        row = _insert(
            session, tenant_id=tenant_id, kind=kind, entity_id=entity_id,
            action=action, status=APPROVED, payload=payload, before=before,
            source=source, note=note, batch_id=batch_id, actor=actor,
        )
        row.reviewed_by = actor or ""
        row.reviewed_at = row.submitted_at
        _prune_safely(session, tenant_id, kind, entity_id)
        session.commit()
        return _row_to_dict(row)
    except Exception:
        session.rollback()
        logger.warning("语义层变更已落地，但历史记录写入失败（不影响保存）", exc_info=True)
        return {
            "status": APPROVED, "entity_kind": kind, "entity_id": entity_id,
            "action": action, "payload": payload or {}, "before": before,
            "source": source, "note": note or "", "batch_id": batch_id,
            "submitted_by": actor or "", "id": None, "history_error": True,
        }
    finally:
        session.close()


def approve(store, revision_id: int, reviewer: str = "") -> dict:
    """审核通过：**同一事务**内做 CAS + 写正式表 + 改 status（判据③⑧）。

    CAS 的两类失败都抛 `RevisionStale`：
    - `before` 说「这行当时是这个值」，现在不是了（别人先改了）；
    - `before` 说「这行当时不存在」（create），现在存在了（有人抢先建了）。
    ⛔ 绝不静默覆盖。
    """
    tenant_id = store.tenant_id
    session = get_meta_session()
    try:
        row = session.query(SemanticRevision).filter(
            SemanticRevision.id == revision_id,
            SemanticRevision.tenant_id == tenant_id,
        ).first()
        if row is None:
            raise RevisionNotFound("待审记录不存在")
        if row.status != PENDING:
            raise RevisionNotPending(f"该记录已是「{row.status}」，不能再审")
        kind = row.entity_kind
        if kind not in KINDS:
            raise RevisionError(f"未知实体类型: {kind}")
        now_snap = _snapshot_row(kind, _find_row(session, kind, row.entity_id, tenant_id))
        if not _same(kind, row.before, now_snap):
            raise RevisionStale("这条改动提交后，正式数据已经被修改过（或已被删除）")

        _apply(session, tenant_id=tenant_id, kind=kind, entity_id=row.entity_id,
               action=row.action, payload=row.payload or {})
        row.status = APPROVED
        row.reviewed_by = reviewer or ""
        row.reviewed_at = datetime.now()
        _prune_safely(session, tenant_id, kind, row.entity_id)
        session.commit()
        result = _row_to_dict(row)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    _reload_store(store)
    return result


def reject(revision_id: int, reviewer: str = "", note: str = "", *, tenant_id: str) -> dict:
    """驳回：正式表不动、记录**永久保留**（可查、可再提交）；`note` 必填（判据⑤）。

    没有理由的驳回 = 提交者不知道该怎么改（设计稿 §6.4）。
    """
    if not (note or "").strip():
        raise RevisionNoteRequired("驳回必须填写理由")
    session = get_meta_session()
    try:
        row = session.query(SemanticRevision).filter(
            SemanticRevision.id == revision_id,
            SemanticRevision.tenant_id == tenant_id,
        ).first()
        if row is None:
            raise RevisionNotFound("待审记录不存在")
        if row.status != PENDING:
            raise RevisionNotPending(f"该记录已是「{row.status}」，不能再审")
        row.status = REJECTED
        row.reviewed_by = reviewer or ""
        row.reviewed_at = datetime.now()
        row.review_note = note.strip()[:512]
        session.commit()
        return _row_to_dict(row)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def rollback_to(store, revision_id: int, actor: str = "", actor_level: int = 0,
                note: str = "") -> dict:
    """回滚到某条 revision 所代表的版本 —— **追加一条新 revision**（判据⑥）。

    🔴 ⛔ 不是 DELETE 历史、也不是把旧行改回 pending：历史是账本，回滚是一次新的变更，
    这样回滚本身也留痕、也可再回滚（与「模板回滚 = 新版本 + 自留档」同一口径）。

    `delete` 的那条 revision 里 `payload={}` 但 `before` 有旧值 ⇒ 「回滚到它」= 恢复删除前
    的内容（追加 `create`），这是设计稿 §4.4 明写的口径。
    review 开时回滚同样进 pending（由 `submit_change` 统一决定）。
    """
    tenant_id = store.tenant_id
    session = get_meta_session()
    try:
        target = session.query(SemanticRevision).filter(
            SemanticRevision.id == revision_id,
            SemanticRevision.tenant_id == tenant_id,
        ).first()
        if target is None:
            raise RevisionNotFound("版本记录不存在")
        if target.status != APPROVED:
            raise RevisionNotPending("只能回滚到已通过的版本")
        kind = target.entity_kind
        entity_id = target.entity_id
        payload = dict(target.payload or {})
        if target.action == "delete":
            action = "create"
            payload = dict(target.before or {})
        else:
            exists = _find_row(session, kind, entity_id, tenant_id) is not None
            action = "update" if exists else "create"
        version = session.query(SemanticRevision).filter(
            SemanticRevision.tenant_id == tenant_id,
            SemanticRevision.entity_kind == kind,
            SemanticRevision.entity_id == entity_id,
            SemanticRevision.status == APPROVED,
            SemanticRevision.id <= revision_id,
        ).count()
    finally:
        session.close()

    return submit_change(
        store, kind=kind, entity_id=entity_id, action=action, payload=payload,
        actor=actor, actor_level=actor_level, source="rollback",
        note=note or f"回滚到 r{version}",
    )
