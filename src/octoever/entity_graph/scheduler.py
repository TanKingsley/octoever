"""研判自动计划调度器（A9）—— per-tenant，每 60s 一 tick。

范式照 `report/scheduler.py`（同一套 `distributed_lock` + `last_fired_key` +
`asyncio.create_task`），四处**刻意不同**，每处都对应一种会伤人的失败形态：

1. **计划用 `Tenant.config` 存，不是表** ⇒ 计划是 dict，⛔ 不要按属性取值
   （`getattr(plan, "cron")` 会静默拿到 `""`，计划永远不触发且不报错）。
2. **执行身份 = 创建者**（`username` + `role`）。研判的每一步 SQL 都过列级权限 /
   行级规则 / 脱敏；换成系统身份跑，图里会多出创建者本来看不到的点 —— 而图
   长得一模一样，看不出区别。创建者不在了 ⇒ **停用计划**，⛔ 绝不替换身份。
3. **本分钟已有一个同计划的运行在跑 ⇒ 跳过**（内存闸 `_running`）。研判一次可能
   跑满 3 分钟，cron 若是 `* * * * *`，不挡就会每分钟再叠一层同样的模型成本。
4. **每日次数上限**（`max_runs_per_day`）按**台账**数，不按 tick 数：
   台账是"真跑完了"的唯一凭据（失败在 `_record_run` 里也落一行）。

## 没有的东西（v1 明确不做）

- **不补跑**：重启后不追"上一次该跑而没跑的那次"。研判的答案对时点敏感
  （"昨晚到现在新出现的关联"），补出来的是一份时间已经不对的图。
- **不推送**：跑完只写台账 + 计划行状态，⛔ 不发站内信 / 邮件。计划的产出是
  「研判运行记录」里多一条，人在界面上看。要推送是二期（需要先有"推给谁"的口径）。
- **数据水位**（"只跑有新数据的计划"）推到 v1.1：它需要领域包声明时间列，
  且要与成本闸 / RLS 走同一条路径，不是一个 tick 里顺手能加的东西。
"""

from __future__ import annotations

import asyncio
import logging
import time as _time
import uuid
from datetime import datetime, timedelta

from ..crawl.locks import distributed_lock
from ..utils.cron import cron_match
from ..utils.investigation_plan_store import get_plan_store

logger = logging.getLogger(__name__)

#: tick 间隔（秒）。与抽取 / 爬虫 / 报告调度器同档：cron 的最小粒度是分钟。
INTERVAL = 60

#: 这两个终止原因说明"这次没跑成"，其余（complete / depth / steps / nodes / time）
#: 都是**正常收口** —— 预算用完是设计行为，⛔ 别把它记成失败。
_FAILED_REASONS = frozenset({"model_error", "cancelled"})


def _fired_key(now: _time.struct_time) -> str:
    return _time.strftime("%Y%m%d%H%M", now)


def creator_identity(tenant_id: str, username: str) -> dict | None:
    """创建者此刻的身份（`{"username","role"}`）；不可用 ⇒ `None`。

    ⚠️ `User` **没有**"停用"标志（`auth/user_store.py`）⇒ 停用只能表现为
    "查不到人 / 不在空间名单里"。⛔ 别判 `locked_until`：登录失败后的临时锁定
    几十分钟自己解开，按它停计划是误杀。

    🔴 返回的 `role` 就是本次运行的角色 —— 列级权限按它裁。⛔ 失败时别回落
    空角色（空角色在 ACL 里通常意味着"最宽"，等于提权）。
    """
    if not username:
        return None
    try:
        from ..auth.user_store import UserStore

        user = UserStore().get(username)
        if user is None:
            return None
        tenant_ids = list(user.tenant_ids or [])
        if tenant_ids and tenant_id not in tenant_ids:
            return None
        return {"username": username, "role": str(getattr(user, "role", "") or "")}
    except Exception as e:  # noqa: BLE001 —— 读不到用户表 = 判不了 ⇒ 不放行
        logger.warning("[investigation] 创建者校验失败（按不可用处理，本次不跑）: %s", e)
        return None


def module_ok(tenant_id: str) -> bool:
    """研判自动计划/全库挖掘的模块门：`agent` 或 `investigation` 任一开通即可。

    调度器**绕过 HTTP 门**，这里必须自己判。缺键 = 开（`is_enabled` 的默认）；
    ⛔ 别把"读不到"当"没开通"。
    """
    try:
        from ..utils.tenant_features import is_enabled

        return bool(is_enabled(tenant_id, "agent")
                    or is_enabled(tenant_id, "investigation"))
    except Exception as e:  # noqa: BLE001
        logger.warning("[investigation] 模块门读取失败（按未开通处理）: %s", e)
        return False


def _today_start() -> datetime:
    return datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)  # noqa: DTZ005


def plan_time_range(plan: dict, now: datetime | None = None) -> tuple[str, str]:
    """计划的「最近 N 天」⇒ `(time_from, time_to)`（`YYYY-MM-DD`；0/缺键 = 两个空串）。

    消费端与手工请求同一条：`RunnerContext.time_from/time_to` ⇒ 提示词的
    「本次时间范围」块 + 串并取数窗口。⚠️ 计划是 **dict**（`Tenant.config` 存的），
    ⛔ 按属性取值 —— `getattr(plan, "recent_days", 0)` 对 dict 恒得 0，
    范围会静默无效且两处都不报错。
    """
    try:
        days = int(plan.get("recent_days") or 0)
    except (TypeError, ValueError):
        days = 0
    if days <= 0:
        return "", ""
    today = (now or datetime.now()).date()  # noqa: DTZ005
    return (today - timedelta(days=days)).isoformat(), today.isoformat()


class InvestigationScheduler:
    def __init__(self, tenant_id: str):
        self._tenant_id = tenant_id
        self._task: asyncio.Task | None = None
        self._stopping = False
        #: 正在执行的研判。🔴 **必须**留强引用：事件循环只持弱引用，一次研判要跑
        #: 几分钟，任务被 GC 掉就是"计划写着已触发、台账没有这一条、也没有任何报错"。
        self._live: set[asyncio.Task] = set()
        #: 哪个计划 id 正在跑（同一计划的**跨分钟**重叠也挡在这里）。
        self._running: set[str] = set()

    # ── 生命周期 ──────────────────────────────────────────────

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stopping = False
        self._task = asyncio.create_task(self._loop())
        logger.info("🕸️ 研判自动计划调度器已启动（tenant=%s）", self._tenant_id)

    async def stop(self) -> None:
        self._stopping = True
        task, self._task = self._task, None
        for live in list(self._live):
            live.cancel()
        self._live.clear()
        self._running.clear()
        if task is None:
            return
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001 —— 停不下来也不能抛
            pass
        logger.info("🕸️ 研判自动计划调度器已停止（tenant=%s）", self._tenant_id)

    async def _loop(self) -> None:
        while not self._stopping:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 —— 单轮失败不许拖死调度循环
                logger.warning("🕸️ 研判调度 tick 异常: %s", e)
            try:
                await asyncio.sleep(INTERVAL)
            except asyncio.CancelledError:
                raise

    # ── 单次 tick ─────────────────────────────────────────────

    async def _tick(self) -> None:
        async with distributed_lock(f"investigation:scheduler:{self._tenant_id}",
                                    timeout=0) as acquired:
            if not acquired:
                return  # 其他实例本轮已 tick（60s 后本实例再试）

            if not module_ok(self._tenant_id):
                return  # 模块关了 ⇒ 整个调度面一起消失（与 HTTP 门同一条语义）

            now = _time.localtime()
            key = _fired_key(now)
            store = get_plan_store(self._tenant_id)
            for plan in store.list_plans(self._tenant_id, enabled_only=True):
                plan_id = str(plan.get("id") or "")
                cron = str(plan.get("cron") or "")
                if not plan_id or not cron:
                    continue  # 畸形条目（手改过库）⇒ 跳过，⛔ 别让一条坏计划停住整份列表
                if not cron_match(cron, now):
                    continue
                # 本分钟已经触发过（本实例上一轮 / 另一实例相位漂移后那一轮）
                if plan.get("last_fired_key") == key:
                    continue
                if plan_id in self._running:
                    logger.info("🕸️ 研判计划 %s 上次还没跑完，本次跳过", plan_id)
                    continue
                if self._over_daily_cap(plan):
                    continue
                # 🔴 **先占坑再执行**：拿不到坑（别的实例占了 / 写失败）⇒ 本次不跑。
                if not store.mark_fired(self._tenant_id, plan_id, key):
                    continue
                self._running.add(plan_id)
                live = asyncio.create_task(self._run(plan))
                self._live.add(live)
                live.add_done_callback(self._live.discard)

            # 🆕 全库串并挖掘（与计划共用同一把分布式锁与 tick 相位）。
            self._tick_mine(now, key)

    #: 挖掘在 `_running` 里的哨兵（计划 id 形如 p+hex，不会撞）。
    _MINE_SLOT = "@mine"

    def _tick_mine(self, now: _time.struct_time, key: str) -> None:
        """到点就起一次「无线索、扫全库」的挖掘。⛔ 不依赖研判相似度开关。"""
        from .similarity_mine import get_mine_store

        store = get_mine_store(self._tenant_id)
        cfg = store.get(self._tenant_id)
        if not cfg.get("enabled"):
            return
        cron = str(cfg.get("cron") or "")
        if not cron or not cron_match(cron, now):
            return
        if cfg.get("last_fired_key") == key:
            return
        if self._MINE_SLOT in self._running:
            logger.info("🕸️ 上一次全库挖掘还没跑完，本次跳过")
            return
        if not store.mark_fired(self._tenant_id, key):
            return
        self._running.add(self._MINE_SLOT)
        live = asyncio.create_task(self._run_mine(trigger="mine"))
        self._live.add(live)
        live.add_done_callback(self._live.discard)

    async def _run_mine(self, *, trigger: str) -> None:
        from ..utils import mine_progress
        from .similarity_mine import get_mine_store, run_once

        try:
            result = await run_once(self._tenant_id, trigger=trigger)
        except asyncio.CancelledError:
            mine_progress.finish(self._tenant_id, status="failed",
                                 error="cancelled")
            raise
        except Exception as e:  # noqa: BLE001 —— 一次失败只落状态
            logger.exception("🕸️ 全库挖掘执行异常（tenant=%s）", self._tenant_id)
            result = {"status": "failed", "error": f"执行异常：{str(e)[:300]}",
                      "cases": 0, "clusters": 0}
        finally:
            self._running.discard(self._MINE_SLOT)
        mine_progress.finish(
            self._tenant_id, status=str(result.get("status") or "failed"),
            error=str(result.get("error") or ""),
            current=int(result.get("cases") or 0),
            total=int(result.get("cases") or 0),
        )
        if trigger != "mine":
            return  # 手工试跑不覆盖「定时那次怎么样」（与计划试跑同一条）
        try:
            get_mine_store(self._tenant_id).finish(
                self._tenant_id, status=str(result.get("status") or "failed"),
                error=str(result.get("error") or ""),
                cases=int(result.get("cases") or 0),
                clusters=int(result.get("clusters") or 0),
                run_at=datetime.now().isoformat(timespec="seconds"),  # noqa: DTZ005
            )
        except Exception as e:  # noqa: BLE001 —— 状态写不进去只记日志
            logger.warning("🕸️ 全库挖掘状态写入失败: %s", e)

    async def run_mine_now(self) -> dict:
        """「立即挖掘一次」：后台跑，⛔ 不占定时状态（结果落快照）。"""
        if self._MINE_SLOT in self._running:
            return {"started": False, "reason": "already_running"}
        self._running.add(self._MINE_SLOT)
        live = asyncio.create_task(self._run_mine(trigger="manual"))
        self._live.add(live)
        live.add_done_callback(self._live.discard)
        return {"started": True, "reason": ""}

    def _over_daily_cap(self, plan: dict) -> bool:
        """今天的台账条数是否已达计划上限。读失败 ⇒ **不拦**（宁可多跑一次）。"""
        try:
            cap = max(1, int(plan.get("max_runs_per_day") or 1))
        except (TypeError, ValueError):
            cap = 1
        try:
            from ..utils.entity_graph_run_store import count_since

            used = count_since(self._tenant_id, str(plan.get("id") or ""),
                               _today_start())
        except Exception as e:  # noqa: BLE001 —— 数不出来不该变成"永远不跑"
            logger.warning("[investigation] 每日次数读取失败（本次不拦）: %s", e)
            return False
        if used >= cap:
            logger.info("🕸️ 研判计划 %s 今日已跑 %s/%s 次，本次跳过",
                        plan.get("id"), used, cap)
            return True
        return False

    # ── 执行 ─────────────────────────────────────────────────

    async def _run(self, plan: dict) -> None:
        plan_id = str(plan.get("id") or "")
        store = get_plan_store(self._tenant_id)
        try:
            status, error = await self._execute(plan, trigger="schedule")
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 —— 一次失败只落在计划行上
            logger.exception("🕸️ 研判计划 %s 执行异常", plan_id)
            status, error = "failed", f"执行异常：{str(e)[:300]}"
        finally:
            self._running.discard(plan_id)
        try:
            store.finish(self._tenant_id, plan_id, status=status, error=error,
                         run_at=datetime.now().isoformat(timespec="seconds"))  # noqa: DTZ005
        except Exception as e:  # noqa: BLE001 —— 状态写不进去只记日志
            logger.warning("🕸️ 研判计划 %s 状态写入失败: %s", plan_id, e)

    async def run_now(self, plan: dict) -> dict:
        """「试跑一次」—— 后台跑，⛔ 不占计划状态。

        🔴 与定时那条**刻意不同**（照 `report/scheduler.py::run_plan_once` 的取舍）：
        不写 `last_status` / `last_error` —— 那两个字段答的是「**定时**那次怎么样」，
        被一次手工试跑覆盖之后，"这条计划昨天到底跑没跑"就查不出来了。
        这次的结果落在**运行台账**（`trigger="manual"`，`plan_id` 指回本条计划）。

        返回给路由的只有"起没起来"：真结果要等它跑完，在运行记录里看。
        """
        plan_id = str(plan.get("id") or "")
        if plan_id in self._running:
            return {"started": False, "reason": "already_running"}
        self._running.add(plan_id)
        live = asyncio.create_task(self._run_now(plan))
        self._live.add(live)
        live.add_done_callback(self._live.discard)
        return {"started": True, "reason": ""}

    async def _run_now(self, plan: dict) -> None:
        plan_id = str(plan.get("id") or "")
        try:
            status, error = await self._execute(plan, trigger="manual")
            if status != "ok":
                logger.warning("🕸️ 研判计划 %s 试跑没跑成：%s", plan_id, error)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 —— 试跑失败只记日志
            logger.exception("🕸️ 研判计划 %s 试跑异常", plan_id)
        finally:
            self._running.discard(plan_id)

    async def _execute(self, plan: dict, *, trigger: str = "schedule") -> tuple[str, str]:
        """真跑一次。返回 `(status, error)`；⛔ 不抛（除取消）。"""
        from ..api.deps import get_connector, get_executor, get_validator
        from . import session
        from .runner import RunnerContext

        tenant_id = self._tenant_id
        username = str(plan.get("created_by") or "")
        ident = creator_identity(tenant_id, username)
        if ident is None:
            # 🔴 切换身份 = 用别人看不到的数据画出别人的图，且两份图长得一样。
            reason = (f"创建者「{username}」已不存在或不再属于本空间，"
                      f"计划已自动停用（不会改用系统身份代替执行）。")
            get_plan_store(tenant_id).disable(tenant_id, str(plan.get("id") or ""),
                                              reason=reason)
            logger.warning("🕸️ 研判计划 %s 已停用：%s", plan.get("id"), reason)
            return "failed", reason

        pack = session.pack_for(tenant_id)
        try:
            seeds = session.normalize_seeds(list(plan.get("seeds") or []), pack)
        except ValueError as e:
            # 计划存下来之后才换了领域包 / 手改了库 ⇒ 种子类型失效。⛔ 不停用计划：
            # 用户改回种子就能恢复，停用反而要他重建。
            return "failed", f"起始实体不合法：{e}"

        depth, steps, _clamped = session.budgets(plan.get("depth"), plan.get("steps"))
        time_from, time_to = plan_time_range(plan)
        top_k, max_custom, max_parallel = session.limits()
        datasource_id = str(plan.get("datasource_id") or "")
        db_name = str(plan.get("db_name") or "")
        db_names: list[str] = []

        try:
            connector = get_connector(tenant_id, datasource_id, db_name, None)
            executor = get_executor(tenant_id, datasource_id, db_name, None)
            dialect = connector._get_dialect_name()
        except Exception as e:  # noqa: BLE001
            logger.warning("[investigation] 计划 %s 数据源不可用: %s", plan.get("id"), e)
            return "failed", "数据源不可用，请检查连接配置"

        schema = session.snapshot(connector, tenant_id=tenant_id, role=ident["role"],
                                  datasource_id=datasource_id, db_name=db_name,
                                  db_names=db_names)
        ctx = RunnerContext(
            tenant_id=tenant_id, username=ident["username"], role=ident["role"],
            datasource_id=datasource_id, db_name=db_name, db_names=db_names,
            dialect=dialect, schema=schema,
            validator=get_validator(dialect=(dialect or None)), executor=executor,
            question=str(plan.get("question") or ""), seeds=seeds,
            time_from=time_from, time_to=time_to,
            depth=depth, steps=steps, top_k=top_k, max_custom_edges=max_custom,
            max_parallel_steps=max_parallel, relations=session.relations(tenant_id),
            prompt_version=session.prompt_version(),
            audit_ip="scheduler", request_id=uuid.uuid4().hex[:8],
            # 🔴 `trigger` / `plan_id` 进台账：驾驶舱据此把"自动跑的"与人点的分开
            #    统计；缺了它，定时计划的产出会混进手工口径里且看不出来。
            trigger=trigger, plan_id=str(plan.get("id") or ""),
            cancel=lambda: False,
        )
        done: dict = {}
        async for event in session.iter_events(ctx, pack):
            if event.get("event") == "done":
                done = event.get("data") or {}
        reason = str((done.get("termination") or {}).get("reason") or "")
        message = str((done.get("termination") or {}).get("message") or "")
        if reason in _FAILED_REASONS:
            return "failed", (message or f"终止原因：{reason}")[:500]
        return "ok", ""


# ── 单例 ─────────────────────────────────────────────────────

_schedulers: dict[str, InvestigationScheduler] = {}


def get_investigation_scheduler(tenant_id: str) -> InvestigationScheduler:
    if tenant_id not in _schedulers:
        _schedulers[tenant_id] = InvestigationScheduler(tenant_id)
    return _schedulers[tenant_id]
