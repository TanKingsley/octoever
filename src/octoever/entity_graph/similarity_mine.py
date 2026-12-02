"""全库串并挖掘（2026-11-29）—— **不依赖任何线索**的定期扫描。

## 与「研判运行顺带算相似度」的区别

`similarity_run.analyze` 本身一直读的是**整张案件表**（与起始实体无关），但它今天
只在一次研判运行的 `done` 帧里被调用 —— 没有研判运行，就没有候选簇。用户要的是
「不用线索、定期扫全库、自己冒出可疑簇」，所以这里把**触发**拆出来：

- 无起始实体、无提问、**不建图、不调模型**（除非隐性特征开关打开，默认关）；
- cron + 数据范围可配（`Tenant.config["entity_graph_mine"]`）；
- 结果落 `entity_graph_similarity_snapshots`（与运行台账分表，见该模型注释）；
- 串并屏的 `GET /similarity/candidates` 由 `latest_similarity` 合并两个来源。

## 四条纪律

1. **执行身份 = 打开开关的人**（`created_by`）。换系统身份跑 = 用别人看不到的数据
   聚簇，而簇长得一样。人离场 ⇒ 自动停用，⛔ 回落系统。
2. **不受「研判运行相似度」开关约束**：那是"跑研判时顺带算不算"，这是独立任务；
   两个开关各自答各自的问题（前端两处都写清楚）。
3. **失败如实落快照（`evaluated=False`）**，⛔ 不写一份"0 组"冒充算过；
   `latest_with_payload` 仍会取上一次的真候选簇（与台账同一条规则）。
4. **不补跑**：重启后不追错过的时点 —— 扫描结果对时间敏感，补出来的是过期口径。
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

from ..utils.cron import is_valid_cron
from ..utils.investigation_plan_store import MAX_RECENT_DAYS
from ..utils.tenant_config_store import TenantConfigStoreMixin, _config_locked

logger = logging.getLogger(__name__)

#: `Tenant.config` 顶层键。改键 = 既有配置全部看不见且零报错。
_CONFIG_KEY = "entity_graph_mine"
#: 默认每天 02:00（业务低峰），与计划表单给的预设同一口径。
DEFAULT_CRON = "0 2 * * *"
#: 🔴 默认 **0 = 不限（全库）** —— 用户要的就是「基于全库的数据去发现」。
#:    超过 `entity_graph_similarity_max_cases` 时挖掘**整块降级并说明原因**，
#:    ⛔ 不采样冒充全量；那时再把范围调小。
DEFAULT_RECENT_DAYS = 0


def _int_or_none(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def clean_mine(raw: dict) -> dict:
    """归一可写字段；不合法抛 `ValueError`（路由翻 400）。"""
    raw = raw if isinstance(raw, dict) else {}
    cron = str(raw.get("cron") or DEFAULT_CRON).strip()[:64]
    if not is_valid_cron(cron):
        raise ValueError(
            "触发时间格式不对（要 5 字段 cron，例如每天 02:00 = 「0 2 * * *」；"
            "星期日写 7）")
    recent = _int_or_none(raw.get("recent_days"))
    recent = DEFAULT_RECENT_DAYS if recent is None else max(
        0, min(MAX_RECENT_DAYS, recent))
    return {
        "enabled": bool(raw.get("enabled", False)),
        "cron": cron,
        "recent_days": recent,
    }


def _defaults() -> dict:
    return {
        "enabled": False,
        "cron": DEFAULT_CRON,
        "recent_days": DEFAULT_RECENT_DAYS,
        "created_by": "",
        "last_fired_key": "",
        "last_status": "",
        "last_error": "",
        "last_run_at": "",
        "last_cases": 0,
        "last_clusters": 0,
    }


def _normalize(block: Any) -> dict:
    """库里的块 ⇒ 完整形状；畸形字段逐项回默认（⛔ 不让一条坏配置停住调度）。"""
    out = _defaults()
    if not isinstance(block, dict):
        return out
    cron = str(block.get("cron") or DEFAULT_CRON).strip()[:64]
    out["cron"] = cron if is_valid_cron(cron) else DEFAULT_CRON
    recent = _int_or_none(block.get("recent_days"))
    out["recent_days"] = (DEFAULT_RECENT_DAYS if recent is None
                          else max(0, min(MAX_RECENT_DAYS, recent)))
    out["enabled"] = bool(block.get("enabled", False))
    out["created_by"] = str(block.get("created_by") or "")[:64]
    out["last_fired_key"] = str(block.get("last_fired_key") or "")[:32]
    out["last_status"] = str(block.get("last_status") or "")[:16]
    out["last_error"] = str(block.get("last_error") or "")[:500]
    out["last_run_at"] = str(block.get("last_run_at") or "")[:32]
    out["last_cases"] = max(0, _int_or_none(block.get("last_cases")) or 0)
    out["last_clusters"] = max(0, _int_or_none(block.get("last_clusters")) or 0)
    return out


class SimilarityMineStore(TenantConfigStoreMixin):
    """全库挖掘配置（`Tenant.config["entity_graph_mine"]`）。"""

    _config_key = _CONFIG_KEY

    def get(self, tenant_id: str) -> dict:
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            return _normalize(self._read_config(session, tenant_id).get(_CONFIG_KEY))
        except Exception as e:  # noqa: BLE001 —— 读不到 = 用默认（关），绝不抛
            logger.warning("串并挖掘配置读取失败（tenant=%s）：%s", tenant_id, e)
            return _defaults()
        finally:
            session.close()

    @_config_locked
    def save(self, tenant_id: str, raw: dict, *, username: str = "") -> dict | None:
        """保存可写字段；**创建者与调度状态一律沿用旧值**。"""
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel

        clean = clean_mine(raw)
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            old = _normalize(cfg.get(_CONFIG_KEY))
            # 🔴 执行身份只在**第一次真正启用**时记下：先存一份「关着」的配置
            #    就把身份钉给保存者，会让后来打开开关的人用错权限跑全库扫描。
            owner = old["created_by"]
            if not owner and clean["enabled"]:
                owner = str(username or "")[:64]
            clean.update({
                "created_by": owner,
                "last_fired_key": old["last_fired_key"],
                "last_status": old["last_status"],
                "last_error": old["last_error"],
                "last_run_at": old["last_run_at"],
                "last_cases": old["last_cases"],
                "last_clusters": old["last_clusters"],
            })
            cfg[_CONFIG_KEY] = clean
            self._save_config(session, row, cfg)
            return dict(clean)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def mark_fired(self, tenant_id: str, fired_key: str) -> bool:
        """先占坑再执行：本分钟已触发过 ⇒ `False`（多实例相位错开也去重）。"""
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel

        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            block = _normalize(cfg.get(_CONFIG_KEY))
            if block["last_fired_key"] == fired_key:
                return False
            block["last_fired_key"] = str(fired_key or "")[:32]
            cfg[_CONFIG_KEY] = block
            self._save_config(session, row, cfg)
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def finish(self, tenant_id: str, *, status: str, error: str = "",
               cases: int = 0, clusters: int = 0, run_at: str = "") -> None:
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel

        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return
            cfg = self._get_config(session, tenant_id)
            block = _normalize(cfg.get(_CONFIG_KEY))
            block.update({
                "last_status": str(status or "")[:16],
                "last_error": str(error or "")[:500],
                "last_run_at": str(run_at or "")[:32],
                "last_cases": max(0, int(cases or 0)),
                "last_clusters": max(0, int(clusters or 0)),
            })
            cfg[_CONFIG_KEY] = block
            self._save_config(session, row, cfg)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def disable(self, tenant_id: str, *, reason: str = "") -> None:
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel

        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return
            cfg = self._get_config(session, tenant_id)
            block = _normalize(cfg.get(_CONFIG_KEY))
            block["enabled"] = False
            block["last_error"] = str(reason or "")[:500]
            cfg[_CONFIG_KEY] = block
            self._save_config(session, row, cfg)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


_STORES: dict[str, SimilarityMineStore] = {}


def get_mine_store(tenant_id: str = "default") -> SimilarityMineStore:
    key = str(tenant_id or "default")
    if key not in _STORES:
        _STORES[key] = SimilarityMineStore()
    return _STORES[key]


# ── 执行 ─────────────────────────────────────────────────────────


def spec_version_conflict(previous: dict | None, payload: dict | None) -> bool:
    """同 `spec_version` 但口径指纹不同 ⇒ 有人改了权重/维度/eps 却没升版本。

    `previous` 是 `latest_with_payload()` 的快照行（`payload` 在 `.payload` 下）。
    指纹缺失（旧快照）⇒ 不下结论，返回 False（⛔ 把缺数据当冲突）。
    """
    prev_params = ((previous or {}).get("payload") or {}).get("params") or {}
    cur_params = (payload or {}).get("params") or {}
    prev_version = str(prev_params.get("spec_version") or "")
    cur_version = str(cur_params.get("spec_version") or "")
    prev_fp = str(prev_params.get("spec_fingerprint") or "")
    cur_fp = str(cur_params.get("spec_fingerprint") or "")
    return bool(prev_version and cur_version and prev_version == cur_version
                and prev_fp and cur_fp and prev_fp != cur_fp)


def _time_range(recent_days: int) -> tuple[str, str]:
    """与计划同一条折算（`scheduler.plan_time_range` 的语义）：0 ⇒ 两个空串。"""
    from .scheduler import plan_time_range

    return plan_time_range({"recent_days": recent_days})


async def preview_text_sources(tenant_id: str) -> dict:
    """跑批前预检：用与挖掘**相同的执行身份/数据范围/闸门**看文本来源。"""
    from ..api.deps import get_connector, get_executor, get_validator
    from . import session as session_mod
    from .runner import RunnerContext
    from .scheduler import creator_identity
    from .similarity_run import preview_text_sources as preview

    cfg = get_mine_store(tenant_id).get(tenant_id)
    username = str(cfg.get("created_by") or "")
    ident = creator_identity(tenant_id, username)
    if ident is None:
        return {"ok": False,
                "error": f"执行身份「{username}」不存在或不在本空间，无法预检。"}
    try:
        connector = get_connector(tenant_id, "", "", None)
        executor = get_executor(tenant_id, "", "", None)
        dialect = connector._get_dialect_name()
    except Exception as e:  # noqa: BLE001
        logger.warning("[investigation] 文本来源预检数据源不可用: %s", e)
        return {"ok": False, "error": "数据源不可用，请检查连接配置"}
    time_from, time_to = _time_range(int(cfg.get("recent_days") or 0))
    schema = session_mod.snapshot(connector, tenant_id=tenant_id,
                                 role=ident["role"], datasource_id="",
                                 db_name="", db_names=[])
    ctx = RunnerContext(
        tenant_id=tenant_id, username=ident["username"], role=ident["role"],
        datasource_id="", db_name="", db_names=[], dialect=dialect, schema=schema,
        validator=get_validator(dialect=(dialect or None)), executor=executor,
        question="", seeds=[], time_from=time_from, time_to=time_to,
        relations=session_mod.relations(tenant_id),
        prompt_version=session_mod.prompt_version(),
        audit_ip="mine", request_id=uuid.uuid4().hex[:8],
        trigger="preview", plan_id="", cancel=lambda: False,
    )
    out = await preview(ctx, session_mod.pack_for(tenant_id))
    return {**out, "recent_days": int(cfg.get("recent_days") or 0),
            "checked_by": ident["username"]}


async def run_once(tenant_id: str, *, trigger: str = "manual") -> dict:
    """跑一次全库挖掘并落快照。**不抛**（除取消）；返回 `{status, error, ...}`。"""
    from ..api.deps import get_connector, get_executor, get_validator
    from ..utils.entity_graph_run_store import trim_similarity_payload
    from ..utils.similarity_snapshot_store import (
        latest_with_payload, save as save_snapshot)
    from . import session as session_mod
    from .runner import RunnerContext
    from .scheduler import creator_identity
    from .similarity_run import analyze, max_cases

    from ..utils import mine_progress

    mine_progress.start(tenant_id, trigger=trigger)
    mine_progress.update(tenant_id, phase="preparing", message="准备执行身份与数据源")
    cfg = get_mine_store(tenant_id).get(tenant_id)
    username = str(cfg.get("created_by") or "")
    ident = creator_identity(tenant_id, username)
    if ident is None:
        reason = (f"打开全库挖掘的人「{username}」已不存在或不再属于本空间，"
                  f"自动挖掘已停用（不会改用系统身份代替执行）。")
        get_mine_store(tenant_id).disable(tenant_id, reason=reason)
        logger.warning("🕸️ 全库挖掘已停用：%s", reason)
        return {"status": "failed", "error": reason, "cases": 0, "clusters": 0}

    pack = session_mod.pack_for(tenant_id)
    try:
        connector = get_connector(tenant_id, "", "", None)
        executor = get_executor(tenant_id, "", "", None)
        dialect = connector._get_dialect_name()
    except Exception as e:  # noqa: BLE001
        logger.warning("[investigation] 全库挖掘数据源不可用: %s", e)
        return {"status": "failed", "error": "数据源不可用，请检查连接配置",
                "cases": 0, "clusters": 0}

    time_from, time_to = _time_range(int(cfg.get("recent_days") or 0))
    schema = session_mod.snapshot(connector, tenant_id=tenant_id,
                                 role=ident["role"], datasource_id="",
                                 db_name="", db_names=[])
    ctx = RunnerContext(
        tenant_id=tenant_id, username=ident["username"], role=ident["role"],
        datasource_id="", db_name="", db_names=[], dialect=dialect, schema=schema,
        validator=get_validator(dialect=(dialect or None)), executor=executor,
        question="", seeds=[], time_from=time_from, time_to=time_to,
        # 图相关预算对挖掘无意义，但 `RunnerContext.gate_context` 要完整对象；
        # 取与会话同一份默认（⛔ 这里不当成"研判预算"消费）。
        relations=session_mod.relations(tenant_id),
        prompt_version=session_mod.prompt_version(),
        audit_ip="mine", request_id=uuid.uuid4().hex[:8],
        trigger=trigger, plan_id="", cancel=lambda: False,
        progress=lambda phase, message, current, total: mine_progress.update(
            tenant_id, phase=phase, message=message,
            current=current, total=total),
    )
    mine_progress.update(tenant_id, phase="analyzing", message="开始扫描全库")
    try:
        payload = await analyze(ctx, pack)
    except Exception as e:  # noqa: BLE001 —— 旁路任务不炸调度
        logger.exception("🕸️ 全库挖掘执行异常（tenant=%s）", tenant_id)
        payload = {"evaluated": False, "degraded": {
            "reason": "internal_error", "message": str(e)[:200]}}

    evaluated = payload.get("evaluated") is True
    degraded = ""
    error = ""
    if not evaluated:
        block = payload.get("degraded")
        if isinstance(block, dict):
            degraded = str(block.get("reason") or "")[:32]
            error = str(block.get("message") or "")[:500]
        else:
            degraded = "unknown"
    cases = int(payload.get("case_count") or 0)
    clusters = len(payload.get("clusters") or []) if evaluated else 0
    if evaluated:
        # 🆕 版本锁定装置：同版本指纹漂移 ⇒ 快照里如实标记 + 告警，
        #    ⛔ 阻断挖掘（旁路任务不因口径漂移停摆），但也⛔ 静默当没发生。
        try:
            previous = latest_with_payload(tenant_id)
            if spec_version_conflict(previous, payload):
                payload.setdefault("params", {})["spec_version_conflict"] = True
                logger.warning(
                    "🕸️ 串并口径漂移：spec_version=%s 的指纹与上次快照不一致"
                    "（改权重/维度/eps 必须升版本）tenant=%s",
                    (payload.get("params") or {}).get("spec_version"), tenant_id)
        except Exception as e:  # noqa: BLE001 —— 校验失败只让该标记缺席
            logger.warning("🕸️ 串并口径指纹校验失败（本次照常落快照）：%s", e)
    mine_progress.update(tenant_id, phase="saving", message="写入候选簇快照")
    trimmed = trim_similarity_payload(payload) if evaluated else None
    saved = save_snapshot(
        tenant_id, evaluated=evaluated, payload=trimmed, degraded=degraded,
        case_count=cases, run_by=username, trigger=trigger,
    )
    if not evaluated:
        logger.info("🕸️ 全库挖掘未跑成（tenant=%s）：%s %s",
                    tenant_id, degraded, error)
    elif not saved:
        error = "候选簇已算出，但快照写入失败（串并屏读不到本次结果）"
    return {
        "status": "ok" if evaluated else "failed",
        "error": error,
        "cases": cases,
        "clusters": clusters,
        "limit": max_cases(),
    }
