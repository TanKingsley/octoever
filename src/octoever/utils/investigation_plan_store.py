"""研判自动计划（A9）—— 存 `Tenant.config["investigation_plans"]`。

## 为什么不用新表

计划是**低频写、低频读**（一天几次 tick，人改更少），而且天然属于"本空间配置"；
用 `TenantConfigStoreMixin` 的「按租户共享锁 + `FOR UPDATE`」读写，与
`agent_config` / 采集源同一条串行化路径 —— 新开一张表要迁移 + `ensure_*` 腿 +
字段三处同步，换来的只是索引，这一批不值得。

## 三条纪律

1. 🔴 **读路径走 `_read_config`**（⛔ 不回 `_get_config`）：读一眼不该占租户那一行。
2. 🔴 **写路径一律 `@_config_locked` 且只改 `investigation_plans` 这个键**
   （`_items_ref` 返回的列表必须显式赋回 `cfg[_config_key]`，否则追加静默丢失）。
3. 🔴 **畸形计划丢弃、不抛**：手改过库 / 早期版本写坏的条目不该让整份列表读不出来
   —— 与 `_merge_block` 的"畸形块当空块"同一条纪律。
"""

from __future__ import annotations

import copy
import logging
import uuid

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from .cron import is_valid_cron
from .tenant_config_store import TenantConfigStoreMixin, _config_locked

logger = logging.getLogger(__name__)

#: Tenant.config 顶层键。**只此一处**（改键 = 既有计划全部看不见，且零报错）。
_PLANS_KEY = "investigation_plans"

#: 一个空间最多几条计划（成本闸：每条计划每天最多 `max_runs_per_day` 次模型调用）。
MAX_PLANS = 20
MAX_RUNS_PER_DAY = 24
DEFAULT_RUNS_PER_DAY = 1
#: 数据范围上限（天）。10 年够表达「不限」的绝大多数真实用法，又挡住误填的大数。
MAX_RECENT_DAYS = 3650


def _int_or_none(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def clean_plan(raw: dict) -> dict:
    """把一条计划归一成落库形状；**不合法抛 `ValueError`**（路由翻 400）。

    ⚠️ `id` 缺失时生成 —— 「新建」与「更新」由**有没有 id** 区分（与能力包同一条）。
    """
    raw = raw if isinstance(raw, dict) else {}
    name = str(raw.get("name") or "").strip()[:40]
    question = str(raw.get("question") or "").strip()[:2000]
    cron = str(raw.get("cron") or "").strip()[:64]
    if not name:
        raise ValueError("计划名称不能为空")
    if not question:
        raise ValueError("研判问题不能为空")
    if not is_valid_cron(cron):
        raise ValueError(
            "触发时间格式不对（要 5 字段 cron，例如每天 07:30 = 「30 7 * * *」；"
            "星期日写 7）")

    seeds: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for item in raw.get("seeds") or []:
        if not isinstance(item, dict):
            continue
        ntype = str(item.get("type") or "").strip()[:32]
        # 前端表单叫 value，落库沿用真实模型那条路的 `id`（`normalize_seeds` 只认 `id`）。
        nid = str(item.get("id") or item.get("value") or "").strip()[:200]
        if not ntype or not nid:
            continue
        if (ntype, nid) in seen:
            continue
        seen.add((ntype, nid))
        seeds.append({"type": ntype, "id": nid,
                      "label": str(item.get("label") or nid)[:200]})

    runs = _int_or_none(raw.get("max_runs_per_day"))
    runs = DEFAULT_RUNS_PER_DAY if runs is None else max(1, min(MAX_RUNS_PER_DAY, runs))

    # 🆕 数据范围：**最近 N 天**（相对窗口，0 = 不限）。⛔ 不收绝对日期 ——
    #    定时计划配 `2026-06-01~2026-06-30`，第二天跑就成了一份过期口径。
    #    消费点：调度器折算成 `time_from/time_to` 进 `RunnerContext`（提示词时间块
    #    + 串并取数的窗口），两处共用一个来源。
    recent = _int_or_none(raw.get("recent_days"))
    recent = 0 if recent is None else max(0, min(MAX_RECENT_DAYS, recent))

    plan_id = str(raw.get("id") or "").strip()[:32] or f"p{uuid.uuid4().hex[:10]}"
    return {
        "id": plan_id,
        "name": name,
        "question": question,
        "cron": cron,
        "seeds": seeds,
        "depth": _int_or_none(raw.get("depth")),
        "steps": _int_or_none(raw.get("steps")),
        "datasource_id": str(raw.get("datasource_id") or "").strip()[:64],
        "db_name": str(raw.get("db_name") or "").strip()[:128],
        "max_runs_per_day": runs,
        "recent_days": recent,
        "enabled": bool(raw.get("enabled", True)),
        "created_by": str(raw.get("created_by") or "").strip()[:64],
        "created_at": str(raw.get("created_at") or "")[:32],
        "updated_at": str(raw.get("updated_at") or "")[:32],
        # 调度状态（写侧在 scheduler）：`""` = 还没跑过；⛔ 不写 "ok" 冒充没跑过。
        "last_fired_key": str(raw.get("last_fired_key") or "")[:32],
        "last_status": str(raw.get("last_status") or "")[:16],
        "last_error": str(raw.get("last_error") or "")[:500],
        "last_run_at": str(raw.get("last_run_at") or "")[:32],
    }


class InvestigationPlanStore(TenantConfigStoreMixin):
    """按空间读写 `Tenant.config["investigation_plans"]`。"""

    _config_key = _PLANS_KEY

    # ── 读 ────────────────────────────────────────────────────

    def list_plans(self, tenant_id: str, *, enabled_only: bool = False) -> list[dict]:
        session = get_meta_session()
        try:
            cfg = self._read_config(session, tenant_id) or {}
        finally:
            session.close()
        out: list[dict] = []
        for raw in cfg.get(_PLANS_KEY) or []:
            if not isinstance(raw, dict) or not raw.get("id"):
                continue  # 畸形条目丢弃（⛔ 不让一条坏数据挡住整份列表）
            if enabled_only and not raw.get("enabled", True):
                continue
            out.append(copy.deepcopy(raw))
        return out

    def get_plan(self, tenant_id: str, plan_id: str) -> dict | None:
        return next((p for p in self.list_plans(tenant_id)
                     if p.get("id") == plan_id), None)

    # ── 写 ────────────────────────────────────────────────────

    @_config_locked
    def upsert_plan(self, tenant_id: str, plan: dict) -> dict | None:
        """新建/更新一条计划。租户不存在 ⇒ `None`；超过 `MAX_PLANS` ⇒ `ValueError`。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            existing = self._find(items, plan["id"])
            if existing is None:
                if len(items) >= MAX_PLANS:
                    raise ValueError(f"计划数已达上限 {MAX_PLANS} 条")
                items.append(plan)
            else:
                existing.update(plan)
            # 🔴 `_items_ref` 返回的是**新列表**（deepcopy 的 cfg 里的引用）⇒
            #    必须显式赋回，否则新增的那条静默丢失。
            cfg[self._config_key] = items
            self._save_config(session, row, cfg)
            return copy.deepcopy(plan)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def delete_plan(self, tenant_id: str, plan_id: str) -> bool:
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            kept = [it for it in items if it.get("id") != plan_id]
            if len(kept) == len(items):
                return False
            cfg[self._config_key] = kept
            self._save_config(session, row, cfg)
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _patch(self, tenant_id: str, plan_id: str, patch: dict) -> bool:
        """内部写（已持锁）：精确更新一条计划的若干键；计划不存在 ⇒ `False`。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, plan_id)
            if target is None:
                return False
            target.update(patch)
            cfg[self._config_key] = items
            self._save_config(session, row, cfg)
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def mark_fired(self, tenant_id: str, plan_id: str, fired_key: str) -> bool:
        """先占坑再执行：本分钟已触发过 ⇒ `False`（多实例/相位漂移都靠它去重）。

        🔴 `distributed_lock` 只串行化**重叠** tick；两个实例相位错开时各 tick 一次，
        没有这个坑就会同分钟跑两遍（模型成本翻倍、台账两条）。
        """
        plan = self.get_plan(tenant_id, plan_id)
        if plan is None or plan.get("last_fired_key") == fired_key:
            return False
        return self._patch(tenant_id, plan_id, {"last_fired_key": fired_key})

    @_config_locked
    def finish(self, tenant_id: str, plan_id: str, *, status: str,
               error: str = "", run_at: str = "") -> None:
        self._patch(tenant_id, plan_id, {
            "last_status": str(status or "")[:16],
            "last_error": str(error or "")[:500],
            "last_run_at": str(run_at or "")[:32],
        })

    @_config_locked
    def disable(self, tenant_id: str, plan_id: str, *, reason: str = "") -> None:
        self._patch(tenant_id, plan_id, {"enabled": False,
                                         "last_error": str(reason or "")[:500]})


_STORES: dict[str, InvestigationPlanStore] = {}


def get_plan_store(tenant_id: str = "default") -> InvestigationPlanStore:
    """按空间取 store（与 `report/plan_store` 同名范式；store 无状态，实例可复用）。"""
    key = str(tenant_id or "default")
    if key not in _STORES:
        _STORES[key] = InvestigationPlanStore()
    return _STORES[key]
