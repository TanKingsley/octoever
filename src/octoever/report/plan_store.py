"""`report_plans` 的读写入口（B1d）。

## 为什么不做进程级缓存

计划是**跨进程**共享的状态：调度器在 A 实例读、A 实例写 `last_fired_key`，
B 实例下一分钟必须看见它。任何"载入内存再写回"的 store 都会让两个实例各持
一份旧快照 ⇒ 同分钟双跑。⇒ 每次 tick 直接查库（计划行个位数，成本可忽略）。
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime

logger = logging.getLogger(__name__)


@dataclass
class ReportPlan:
    id: str = ""
    tenant_id: str = ""
    report_id: str = ""
    name: str = ""
    cron: str = ""
    bindings: dict = field(default_factory=dict)
    recipients: list = field(default_factory=list)
    created_by: str = ""
    enabled: bool = True
    last_fired_key: str = ""
    last_run_at: str = ""
    last_status: str = ""
    last_error: str = ""
    created_at: str = ""
    updated_at: str = ""
    #: 🆕 B2：本条计划的自定义结构（空 = 按内置模板原样跑）。
    spec_override: dict = field(default_factory=dict)
    #: ⚠️ 已下线（2026-10-31）：叙述文风提示词整层下线。字段**保留**只为读旧行时
    #: 不炸；⛔ 别再用它们跑任何东西（运行时只走「红线 + 口味」）。
    prompt_id: str = ""
    prompt_version: int = 0
    #: 🆕 批 C③：叙述口味三档的**键**（`""`=标准 / `简明` / `详实`）。
    tone: str = ""
    #: 🆕 批 C②：失败 / 有缺口时给创建者发站内提醒（默认开）。
    notify_on_failure: bool = True
    #: 🆕 批 7：保存时的**口径快照** `{槽位: {id,name,expr,default_table}}`。
    #: 空 = 本批之前保存的计划（没有基线 ⇒ 不报漂移，⛔ 也不写"无漂移"）。
    metric_snapshot: dict = field(default_factory=dict)
    #: 🆕 视觉档：`""` = 跟随模板（`spec.visual`）。
    visual: str = ""
    #: 🆕 装帧：`None` = 跟随模板；`True`/`False` = 本条计划显式要/不要。
    cover: bool | None = None
    #: 🆕 轴 C：文件格式。`""` = 跟随模板（`spec.format`）。
    format: str = ""
    #: 🆕 批 3d：统计区间（写进计划，**每次都用**）。都空 = 按 cron 推（历史行为）。
    #: 🔴 它同时是**取数窗口**，不只是标题：运行时按每个指标的 `time_column` 下发。
    range_start: str = ""
    range_end: str = ""


def _load_json(text, fallback):
    try:
        value = json.loads(text or "")
    except (TypeError, ValueError):
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


def _row_to_plan(row) -> ReportPlan:
    return ReportPlan(
        id=row.id,
        tenant_id=row.tenant_id or "",
        report_id=row.report_id or "",
        name=row.name or "",
        cron=row.cron or "",
        bindings=_load_json(row.bindings_json, {}),
        recipients=_load_json(row.recipients_json, []),
        created_by=row.created_by or "",
        enabled=bool(row.enabled),
        last_fired_key=row.last_fired_key or "",
        last_run_at=(row.last_run_at.strftime("%Y-%m-%d %H:%M:%S")
                     if row.last_run_at else ""),
        last_status=row.last_status or "",
        last_error=row.last_error or "",
        # ⚠️ `getattr` 兜底：老库上那一列可能是启动兜底（`ensure_report_plans_table`）
        # 还没来得及补上的 —— 读不到就当"没有自定义结构"，⛔ 别让整表读不出来。
        spec_override=_load_json(getattr(row, "spec_override_json", None), {}),
        # 同上一条 `getattr` 纪律：老库还没补列时当"没有文风"，⛔ 别让列表 500。
        prompt_id=getattr(row, "prompt_id", "") or "",
        prompt_version=int(getattr(row, "prompt_version", 0) or 0),
        # 同一条 `getattr` 纪律：缺列 ⇒ 当"标准"（只走红线），⛔ 别让列表 500。
        tone=str(getattr(row, "tone", "") or ""),
        # 同一条纪律：缺列 ⇒ 当**开**（与这一列的默认值一致；⛔ 别回落成 False：
        # 那会让老库在读不出这一列时变成"永不通知"，而且屏上还显示开着）。
        notify_on_failure=bool(getattr(row, "notify_on_failure", True)),
        # 同一条 `getattr` 纪律：缺列 ⇒ 当"没有基线"（不报漂移），⛔ 别让列表 500。
        metric_snapshot=_load_json(getattr(row, "metric_snapshot_json", None), {}),
        # 同一条 `getattr` 纪律：缺列 ⇒ 当"跟随模板"（⛔ 别让列表 500）。
        visual=str(getattr(row, "visual", "") or ""),
        # 同一条纪律：缺列/NULL ⇒ `None` = 跟随模板（⛔ 别当成 `False`：那会把
        # "没表态"读成"明确不要封面"，模板以后一改就静默不生效）。
        cover=getattr(row, "cover", None),
        # 同一条纪律：缺列 ⇒ 当"跟随模板"（⛔ 别让列表 500）。
        format=str(getattr(row, "format", "") or ""),
        # 同一条纪律：缺列 ⇒ 当"按周期推"（⛔ 别让列表 500）。
        range_start=str(getattr(row, "range_start", "") or ""),
        range_end=str(getattr(row, "range_end", "") or ""),
        created_at=(row.created_at.strftime("%Y-%m-%d %H:%M:%S")
                    if row.created_at else ""),
        updated_at=(row.updated_at.strftime("%Y-%m-%d %H:%M:%S")
                    if row.updated_at else ""),
    )


class ReportPlanStore:
    def __init__(self, tenant_id: str):
        self._tenant_id = tenant_id or ""

    # ── 读 ────────────────────────────────────────────────────

    def list(self, *, enabled_only: bool = False) -> list[ReportPlan]:
        from ..models.base import get_meta_session
        from ..models.report_plan import ReportPlan as Model

        session = get_meta_session()
        try:
            q = session.query(Model).filter(Model.tenant_id == self._tenant_id)
            if enabled_only:
                q = q.filter(Model.enabled.is_(True))
            rows = q.order_by(Model.created_at.asc(), Model.id.asc()).all()
            return [_row_to_plan(r) for r in rows]
        except Exception as e:  # noqa: BLE001 —— 读面失败 = 没有计划，不抛
            logger.warning(f"[report] 计划读取失败: {e}")
            return []
        finally:
            session.close()

    def get(self, plan_id: str) -> ReportPlan | None:
        from ..models.base import get_meta_session
        from ..models.report_plan import ReportPlan as Model

        session = get_meta_session()
        try:
            row = (session.query(Model)
                   .filter(Model.id == plan_id, Model.tenant_id == self._tenant_id)
                   .first())
            return _row_to_plan(row) if row else None
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[report] 计划读取失败（id={plan_id}）: {e}")
            return None
        finally:
            session.close()

    # ── 写 ────────────────────────────────────────────────────

    def create(self, *, report_id: str, cron: str, created_by: str,
               name: str = "", bindings: dict | None = None,
               recipients: list | None = None, enabled: bool = True,
               spec_override: dict | None = None,
               metric_snapshot: dict | None = None,
               visual: str = "", cover: bool | None = None,
               format: str = "",
               range_start: str = "", range_end: str = "",
               tone: str = "", notify_on_failure: bool = True) -> ReportPlan | None:
        from ..models.base import get_meta_session
        from ..models.report_plan import ReportPlan as Model

        now = datetime.now()
        plan_id = uuid.uuid4().hex[:12]
        session = get_meta_session()
        try:
            session.add(Model(
                id=plan_id, tenant_id=self._tenant_id, report_id=report_id or "",
                name=(name or "")[:128], cron=(cron or "")[:64],
                bindings_json=json.dumps(bindings or {}, ensure_ascii=False),
                recipients_json=json.dumps(recipients or [], ensure_ascii=False),
                # 🔴 空结构存 NULL 而不是 `{}`：`{}` 与"没有自定义结构"在语义上等价，
                # 但只有 NULL 能让人一眼看出"这条计划没改过结构"。
                spec_override_json=(json.dumps(spec_override, ensure_ascii=False)
                                    if spec_override else None),
                created_by=created_by or "", enabled=bool(enabled),
                # 🔴 空快照存 NULL（与 `spec_override` 同一条纪律）：只有 NULL 能让人
                # 一眼看出"这条计划没有基线"，`{}` 看起来像"比对过、一个槽位都没有"。
                metric_snapshot_json=(json.dumps(metric_snapshot, ensure_ascii=False)
                                      if metric_snapshot else None),
                visual=(visual or "")[:32],
                cover=(None if cover is None else bool(cover)),
                format=(format or "")[:16],
                # 🔴 区间两列**同进同出**：只有一端时一律当"没填"（路由层已 400，
                # 这里兜底成"按周期推"——半截区间取不出数，静默生效更糟）。
                range_start=((range_start or "")[:10] if range_start and range_end else ""),
                range_end=((range_end or "")[:10] if range_start and range_end else ""),
                tone=(tone or "")[:16],
                notify_on_failure=bool(notify_on_failure),
                created_at=now, updated_at=now,
            ))
            session.commit()
        except Exception as e:  # noqa: BLE001 —— 交给调用方如实报错
            session.rollback()
            logger.warning(f"[report] 计划创建失败: {e}")
            return None
        finally:
            session.close()
        return self.get(plan_id)

    # ⚠️ 2026-10-31：`prompt_id` / `prompt_version` 已从可改字段里摘掉
    # （文风层下线）；库里那两列保留不动。
    _UPDATABLE = ("report_id", "name", "cron", "created_by", "enabled",
                  "format", "tone", "notify_on_failure",
                  "range_start", "range_end")

    def update(self, plan_id: str, data: dict) -> bool:
        from ..models.base import get_meta_session
        from ..models.report_plan import ReportPlan as Model

        session = get_meta_session()
        try:
            row = (session.query(Model)
                   .filter(Model.id == plan_id, Model.tenant_id == self._tenant_id)
                   .first())
            if row is None:
                return False
            for key in self._UPDATABLE:
                if key in data and data[key] is not None:
                    value = data[key]
                    if key == "enabled":
                        value = bool(value)
                    elif key == "cron":
                        value = (str(value) or "")[:64]
                    elif key == "name":
                        value = (str(value) or "")[:128]
                    elif key == "notify_on_failure":
                        # 🔴 `False` 是**有效值** —— 上游用 `is not None` 判"带没带"，
                        # 走到这里就说明是明确要设的（⛔ 别写成"truthy 才写"）。
                        value = bool(value)
                    elif key == "format":
                        # `""` = 跟随模板，是**标准**（≠"没改"）：PATCH 判"发没发"
                        # 由路由层用 `model_fields_set` 管。
                        value = (str(value) or "")[:16].lower()
                    elif key == "tone":
                        # `""` 是**标准**（≠"没改"）：PATCH 判"发没发"由路由层
                        # 用 `model_fields_set` 管，能走到这里就说明是明确要设的。
                        value = (str(value) or "")[:16]
                    elif key in ("range_start", "range_end"):
                        # `""` 是"改回按周期推"，也是标准值 ⇒ 走到这里就写。
                        value = (str(value) or "")[:10]
                    setattr(row, key, value)
            if "bindings" in data and isinstance(data["bindings"], dict):
                row.bindings_json = json.dumps(data["bindings"], ensure_ascii=False)
            if "metric_snapshot" in data:
                # 🔴 `in` 而不是 `is not None`：绑定被清空时快照必须**一起清空**，
                # 否则下一次运行会拿旧快照去比新绑定 —— 比对的全是不相干的槽位。
                snap = data["metric_snapshot"]
                row.metric_snapshot_json = (json.dumps(snap, ensure_ascii=False)
                                            if snap else None)
            if "recipients" in data and isinstance(data["recipients"], list):
                row.recipients_json = json.dumps(data["recipients"], ensure_ascii=False)
            if "visual" in data:
                # `""` = 跟随模板（与 `spec_override` 的"null 恢复出厂"同一个思路，
                # 只是这一列的"出厂"不是空值而是模板自己的声明）。
                row.visual = str(data["visual"] or "")[:32]
            if "cover" in data:
                # 🔴 `None` 是**跟随模板**，⛔ 不是"不改"：PATCH 判"发没发"由路由层
                # 用 `model_fields_set` 管，能走到这里就说明用户明确发了这个字段。
                row.cover = None if data["cover"] is None else bool(data["cover"])
            if "spec_override" in data:
                # 🔴 判据是 `in`，⛔ 不是 `is not None`：`None`/`{}` 是**恢复出厂结构**
                # 的唯一表达方式（PATCH 里删掉结构就是发 `null`）。
                ov = data["spec_override"]
                row.spec_override_json = (json.dumps(ov, ensure_ascii=False) if ov else None)
            row.updated_at = datetime.now()
            session.commit()
            return True
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logger.warning(f"[report] 计划更新失败（id={plan_id}）: {e}")
            return False
        finally:
            session.close()

    def delete(self, plan_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.report_plan import ReportPlan as Model

        session = get_meta_session()
        try:
            n = (session.query(Model)
                 .filter(Model.id == plan_id, Model.tenant_id == self._tenant_id)
                 .delete(synchronize_session=False))
            session.commit()
            return bool(n)
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logger.warning(f"[report] 计划删除失败（id={plan_id}）: {e}")
            return False
        finally:
            session.close()

    def mark_fired(self, plan_id: str, fired_key: str) -> bool:
        """🔴 **先占坑再执行**：本分钟已触发 ⇒ 其他实例（含相位漂移）这一分钟不再跑。

        返回 `False` 有两种可能：写失败，或别的实例已经把这一分钟占了。
        调用方只在拿到 `True` 时才执行 —— 宁可这一次不跑（下一分钟/下一周期还会来），
        也不能同分钟出两份周报。
        """
        from ..models.base import get_meta_session
        from ..models.report_plan import ReportPlan as Model

        session = get_meta_session()
        try:
            n = (session.query(Model)
                 .filter(Model.id == plan_id, Model.tenant_id == self._tenant_id,
                         Model.last_fired_key != fired_key)
                 .update({"last_fired_key": fired_key, "updated_at": datetime.now()},
                         synchronize_session=False))
            session.commit()
            return bool(n)
        except Exception as e:  # noqa: BLE001 —— fail-closed：拿不到坑就不跑
            session.rollback()
            logger.warning(f"[report] 占触发标记失败（本次不跑，id={plan_id}）: {e}")
            return False
        finally:
            session.close()

    def finish(self, plan_id: str, *, status: str, error: str = "") -> None:
        from ..models.base import get_meta_session
        from ..models.report_plan import ReportPlan as Model

        session = get_meta_session()
        try:
            (session.query(Model)
             .filter(Model.id == plan_id, Model.tenant_id == self._tenant_id)
             .update({"last_run_at": datetime.now(), "last_status": status or "",
                      "last_error": (error or "")[:4000], "updated_at": datetime.now()},
                     synchronize_session=False))
            session.commit()
        except Exception as e:  # noqa: BLE001 —— 状态写不进去不影响已产出的报告
            session.rollback()
            logger.warning(f"[report] 计划状态写入失败（id={plan_id}）: {e}")
        finally:
            session.close()

    def note_delivery(self, plan_id: str, *, error: str) -> None:
        """把**送达**失败追加到 `last_error`。

        🔴 ⛔ 不改 `last_status`：报告本身生成成功了，改状态会把"生成失败"和
        "生成成功但没发出去"混成一档 —— 这两种事的处置完全不同（重跑 vs 配 SMTP）。
        """
        from ..models.base import get_meta_session
        from ..models.report_plan import ReportPlan as Model

        session = get_meta_session()
        try:
            row = (session.query(Model)
                   .filter(Model.id == plan_id, Model.tenant_id == self._tenant_id)
                   .first())
            if row is None:
                return
            merged = f"{row.last_error or ''}\n{error or ''}".strip()
            row.last_error = merged[:4000]
            session.commit()
        except Exception as e:  # noqa: BLE001 —— 状态写不进去不影响已产出的报告
            session.rollback()
            logger.warning(f"[report] 计划送达状态写入失败（id={plan_id}）: {e}")
        finally:
            session.close()

    def disable(self, plan_id: str, *, reason: str) -> None:
        """创建者不可用 ⇒ 计划自动停用（设计稿 P1）：⛔ 不许"用系统身份绕过权限"。"""
        from ..models.base import get_meta_session
        from ..models.report_plan import ReportPlan as Model

        session = get_meta_session()
        try:
            (session.query(Model)
             .filter(Model.id == plan_id, Model.tenant_id == self._tenant_id)
             .update({"enabled": False, "last_status": "disabled",
                      "last_error": (reason or "")[:4000],
                      "last_run_at": datetime.now(), "updated_at": datetime.now()},
                     synchronize_session=False))
            session.commit()
        except Exception as e:  # noqa: BLE001
            session.rollback()
            logger.warning(f"[report] 计划停用失败（id={plan_id}）: {e}")
        finally:
            session.close()


def get_plan_store(tenant_id: str) -> ReportPlanStore:
    return ReportPlanStore(tenant_id)
