"""单案类型覆盖：`case_type_overrides` 的读写面。

🔴 与 `case_type_governance`（按 raw_code）分开：
- 治理表回答「这个码是什么」；
- 本表回答「这一起案件实际是什么」。
`similarity_run._attach_taxonomy()` 优先级：单案覆盖 → approved 码映射 → 不贴。

读面必须 fail-soft：表未建 / 元库暂时不可用 ⇒ 返回空，⛔ 阻断研判。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime

__all__ = ["delete", "for_cases", "get", "list_recent", "upsert"]

logger = logging.getLogger(__name__)

_CHUNK = 500


def _session():
    from ..models.base import get_meta_session
    return get_meta_session()


def _row(row) -> dict:
    return {
        "case_id": str(row.case_id),
        "taxonomy_id": str(row.taxonomy_id or ""),
        "taxonomy_path": str(row.taxonomy_path or ""),
        "taxonomy_level": int(row.taxonomy_level or 0),
        "behavior_key": str(row.behavior_key or ""),
        "canonical_label": str(row.canonical_label or ""),
        "linkable": bool(row.linkable),
        "source": str(row.source or "human"),
        "updated_by": str(row.updated_by or ""),
        "updated_at": (row.updated_at.isoformat(timespec="seconds")
                       if row.updated_at else ""),
    }


def for_cases(tenant_id: str, datasource_id: str,
              case_ids: list[str]) -> dict[str, dict]:
    """按 case_id 批量取覆盖；读失败 ⇒ `{}`（⛔ 阻断研判）。"""
    if not tenant_id or not str(datasource_id or "") or not case_ids:
        return {}
    from ..models.utilities import CaseTypeOverride

    wanted = [str(c) for c in case_ids if str(c).strip()]
    if not wanted:
        return {}
    out: dict[str, dict] = {}
    session = None
    try:
        session = _session()
        for start in range(0, len(wanted), _CHUNK):
            chunk = wanted[start:start + _CHUNK]
            rows = session.query(CaseTypeOverride).filter(
                CaseTypeOverride.tenant_id == tenant_id,
                CaseTypeOverride.datasource_id == str(datasource_id),
                CaseTypeOverride.case_id.in_(chunk)).all()
            for row in rows:
                out[str(row.case_id)] = _row(row)
    except Exception as e:  # noqa: BLE001 —— 覆盖是增强，缺表/读失败不阻断
        logger.warning("单案类型覆盖读取失败（按无覆盖处理）：%s", e)
        return {}
    finally:
        if session is not None:
            session.close()
    return out


def get(tenant_id: str, datasource_id: str, case_id: str) -> dict | None:
    return for_cases(tenant_id, datasource_id, [case_id]).get(str(case_id))


def list_recent(tenant_id: str, datasource_id: str, limit: int = 100) -> list[dict]:
    if not tenant_id or not str(datasource_id or ""):
        return []
    from ..models.utilities import CaseTypeOverride

    session = None
    try:
        session = _session()
        rows = (session.query(CaseTypeOverride)
                .filter(CaseTypeOverride.tenant_id == tenant_id,
                        CaseTypeOverride.datasource_id == str(datasource_id))
                .order_by(CaseTypeOverride.updated_at.desc())
                .limit(max(1, min(int(limit or 100), 500))).all())
        return [_row(row) for row in rows]
    except Exception as e:  # noqa: BLE001
        logger.warning("单案类型覆盖列表读取失败：%s", e)
        return []
    finally:
        if session is not None:
            session.close()


def upsert(tenant_id: str, datasource_id: str, case_id: str, *,
           taxonomy_id: str = "", taxonomy_path: str = "",
           taxonomy_level: int = 0, behavior_key: str = "",
           canonical_label: str = "", linkable: bool = True,
           username: str = "") -> dict:
    """新增/更新一条单案覆盖；写失败向上抛（调用方要如实回 500）。"""
    from ..models.utilities import CaseTypeOverride

    cid = str(case_id or "").strip()
    if not cid:
        raise ValueError("case_id 不能为空")
    if not tenant_id or not str(datasource_id or ""):
        raise ValueError("tenant_id / datasource_id 不能为空")
    now = datetime.now()  # noqa: DTZ005 —— 元库惯例是 naive 本地时间
    session = _session()
    try:
        row = session.query(CaseTypeOverride).filter(
            CaseTypeOverride.tenant_id == tenant_id,
            CaseTypeOverride.datasource_id == str(datasource_id),
            CaseTypeOverride.case_id == cid).first()
        if row is None:
            row = CaseTypeOverride(
                id=uuid.uuid4().hex[:32], tenant_id=tenant_id,
                datasource_id=str(datasource_id), case_id=cid,
                created_at=now)
            session.add(row)
        row.taxonomy_id = str(taxonomy_id or "")
        row.taxonomy_path = str(taxonomy_path or "")
        row.taxonomy_level = int(taxonomy_level or 0)
        row.behavior_key = str(behavior_key or "")
        row.canonical_label = str(canonical_label or "")
        row.linkable = bool(linkable)
        row.source = "human"
        row.updated_by = str(username or "")
        row.updated_at = now
        session.commit()
        return _row(row)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def delete(tenant_id: str, datasource_id: str, case_id: str) -> bool:
    from ..models.utilities import CaseTypeOverride

    session = _session()
    try:
        row = session.query(CaseTypeOverride).filter(
            CaseTypeOverride.tenant_id == tenant_id,
            CaseTypeOverride.datasource_id == str(datasource_id),
            CaseTypeOverride.case_id == str(case_id)).first()
        if row is None:
            return False
        session.delete(row)
        session.commit()
        return True
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
