"""数据源探测流水（`inv_ds_probes`）—— 总览「数据源接入」卡的 24h 可用率。

## 为什么不是只靠 `item["health"]`

`DatasourceStore.set_health` 只保留**最新一次**心跳（Tenant.config JSON）：
它能回答「现在通不通」，回答不了「这周稳不稳」。卡上要的是后者的一个诚实数字
（`ok_24h / total_24h`），所以落一条流水。

## 三条纪律

1. **fail-soft**：探测史是旁路，写失败 ⛔ 不许影响心跳循环（`background.py`）。
2. **⛔ 不存凭据**：只有 ok / 延迟 / 错误文案（截 200），没有 host / 账号 / 库名。
3. **没有史 ⇒ `None`**：新表刚上 / 刚加库时 `summaries()` 里没有这一项
   ⇒ 界面显示 `—`，⛔ 画成 100% 或 0%。
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

__all__ = ["purge_expired", "record", "summaries"]

logger = logging.getLogger(__name__)


def _session():
    from ..models.base import get_meta_session

    return get_meta_session()


def _settings():
    from ..config import settings

    return settings


def _tenant_of(tenant_id) -> str:
    return str(tenant_id or "").strip()


def purge_expired(tenant_id: str, *, days: int | None = None) -> int:
    """删本租户过期探测行。`days <= 0` ⇒ 不清理。返回删除条数（尽力而为）。"""
    from ..models.utilities import InvDsProbe

    tenant_id = _tenant_of(tenant_id)
    if not tenant_id:
        return 0
    if days is None:
        days = int(getattr(_settings(), "entity_graph_ds_probe_retention_days", 7) or 0)
    if int(days) <= 0:
        return 0
    cutoff = datetime.now() - timedelta(days=int(days))  # noqa: DTZ005
    session = _session()
    try:
        n = session.query(InvDsProbe).filter(
            InvDsProbe.tenant_id == tenant_id,
            InvDsProbe.checked_at < cutoff).delete(synchronize_session=False)
        session.commit()
        return int(n or 0)
    except Exception:  # noqa: BLE001 —— 清理失败下次再清
        session.rollback()
        logger.warning("数据源探测史：清理失败（不影响心跳）", exc_info=True)
        return 0
    finally:
        session.close()


def record(*, tenant_id: str, datasource_id: str, ok: bool,
           latency_ms: int = 0, error: str = "",
           checked_at: datetime | None = None) -> bool:
    """记一次心跳结果。**fail-soft**：成功 `True`，失败只记日志。"""
    from ..models.utilities import InvDsProbe

    tenant_id = _tenant_of(tenant_id)
    datasource_id = str(datasource_id or "").strip()
    if not tenant_id or not datasource_id:
        return False
    row = {
        "id": uuid.uuid4().hex[:16],
        "tenant_id": tenant_id,
        "datasource_id": datasource_id[:64],
        "checked_at": checked_at or datetime.now(),  # noqa: DTZ005
        "ok": bool(ok),
        "latency_ms": max(0, int(latency_ms or 0)),
        "error": str(error or "")[:200],
    }
    session = _session()
    try:
        session.add(InvDsProbe(**row))
        session.commit()
    except Exception:  # noqa: BLE001 —— 旁路遥测，⛔ 不许影响心跳循环
        session.rollback()
        logger.warning("数据源探测史：写入失败（不影响心跳）", exc_info=True)
        return False
    finally:
        session.close()
    purge_expired(tenant_id)
    return True


def summaries(tenant_id: str, *, hours: int = 24) -> dict[str, dict]:
    """按数据源聚合：`{ds_id: {ok_24h,total_24h,p50_ms,last_error,since}}`。

    - 窗口内 `total_24h == 0` ⇒ 该项的 `ok_24h/total_24h/p50_ms` 为 `None`（未知）；
    - `since` = 这个数据源**最早一条**探测（含窗口外，受保留期约束）= 史的真实起点；
    - `last_error` 只取窗口内**最近一次失败**的文案（成功过则不回旧错）。
    """
    from ..models.utilities import InvDsProbe

    tenant_id = _tenant_of(tenant_id)
    out: dict[str, dict] = {}
    if not tenant_id:
        return out
    cutoff = datetime.now() - timedelta(hours=max(1, int(hours or 24)))  # noqa: DTZ005
    session = _session()
    try:
        rows = (session.query(InvDsProbe)
                .filter(InvDsProbe.tenant_id == tenant_id)
                .order_by(InvDsProbe.checked_at.asc()).all())
    except Exception:  # noqa: BLE001 —— 读失败 = 没有史（界面显示 —），⛔ 500
        logger.warning("数据源探测史：读取失败（按没有史处理）", exc_info=True)
        return out
    finally:
        session.close()

    for r in rows:
        ds = r.datasource_id or ""
        if not ds:
            continue
        item = out.setdefault(ds, {
            "ok_24h": 0, "total_24h": 0, "p50_ms": None, "last_error": "",
            "since": "", "_lat": [],
        })
        at = r.checked_at
        if at and (not item["since"] or at.isoformat() < item["since"]):
            item["since"] = at.isoformat(timespec="seconds")
        if at is None or at < cutoff:
            continue
        item["total_24h"] += 1
        if r.ok:
            item["ok_24h"] += 1
            # 只收**最近一次失败之后**的成功：先失败后成功 ⇒ 不再回旧错误。
            item["last_error"] = ""
            item["_lat"].append(int(r.latency_ms or 0))
        else:
            item["last_error"] = str(r.error or "")[:200]

    for item in out.values():
        total = int(item["total_24h"] or 0)
        if total <= 0:
            # 窗口内一条都没有 ⇒ 未知（⛔ 0/0 或 100%）。
            item["ok_24h"] = None
            item["total_24h"] = None
            item["p50_ms"] = None
        else:
            lat = sorted(item.pop("_lat", []))
            # 偶数样本取下中位数（两笔 10/30 ⇒ 10）：这是「典型延迟」，
            # 比插值更不容易被一次尖刺抬高；口径写在这里，⛔ 两处各算一套。
            item["p50_ms"] = lat[(len(lat) - 1) // 2] if lat else None
        item.pop("_lat", None)
        item.pop("_last_ok", None)
    return out
