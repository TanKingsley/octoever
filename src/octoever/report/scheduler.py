"""定期报告调度器（B1d）—— per-tenant，每 60s 一 tick。

范式照 `extraction/scheduler.py`，三处**刻意不同**：

1. **没有 catch-up**。启动/重启时**不**补跑"上一次该跑而没跑的那一份"：
   补出来的是一份**日期对不上**的报告（标题写着上周、内容是今天的数据），
   收件人分不清它是补的还是当期的。少发一期是可解释的，发错一期是误导。
2. **去重不用历史数组**，用计划行上的 `last_fired_key`（见 `plan_store.mark_fired`）。
   后台/多副本的失败形态是"同分钟两份"，而 `distributed_lock` 只串行化**重叠** tick。
3. **执行用 `asyncio.create_task` 脱离当前 tick**：一份多槽位报告要几分钟，
   留在 tick 里会让同一分钟后面的计划顺延到下一个整分（cron 匹配的是"分钟"，
   顺延就永远不触发）。代价是 tick 返回后计划仍在跑 —— 本分钟的重叠由 `last_fired_key`
   挡住（同一分钟不会二次触发），跨分钟的重叠不挡（长报告下小时的计划照常跑）。
"""

from __future__ import annotations

import dataclasses

import asyncio
import logging
import time as _time

from ..crawl.locks import distributed_lock
from ..utils.cron import cron_match
from .plan_store import get_plan_store
from .runner import generate_report
from .template_store import resolve_for_tenant

logger = logging.getLogger(__name__)

#: tick 间隔（秒）。与抽取/爬虫调度器同档：cron 的最小粒度是分钟。
INTERVAL = 60


def _fired_key(now: _time.struct_time) -> str:
    return _time.strftime("%Y%m%d%H%M", now)


def _plan_range(plan):
    """计划上存死的统计区间 `(start, end)`；没配 ⇒ `None`。🆕 批 3d。

    🔴 两列**同进同出**：半截区间一律当"没配"（路由层已 400，这里是读侧兜底）。
    """
    start = str(getattr(plan, "range_start", "") or "").strip()
    end = str(getattr(plan, "range_end", "") or "").strip()
    return (start, end) if start and end else None


def _period_for(plan, now=None):
    """这一期覆盖的时间段（🆕 S1）。

    🔴 由 **cron 推**上一完整周期，不是从数据里读的（指标执行器不回传时间窗口）
    ⇒ `source="plan"`，正文带「（按计划周期推导）」。判不了的形状返回空 `Period()`
    ⇒「未识别时间区间」：**不阻断报告**，⛔ 也绝不回落「本期」。

    🆕 批 3d：计划上配了统计区间 ⇒ **直接用那一段**（`source="manual"`，不带推导标注）。
    它是用户明写的，不是推的。
    """
    from .period import Period, derive_from_cron

    window = _plan_range(plan)
    if window:
        return Period(start=window[0], end=window[1], source="manual")
    return derive_from_cron(getattr(plan, "cron", ""), now)


def resolve_plan_spec(tenant_id: str, plan):
    """把计划解析成"这一次要跑的那份结构"：`(spec, err)`。

    🔴 **只此一份**：定时那条（`_run`）与手工「立即跑一次」（`run_plan_once`）都走它。
    各自写一遍的漂移形态是"手工试跑带着计划选的配色、定时跑却不带"——
    两份报告长得不一样，而两边**都不报错**。
    """
    # ⚠️ 用**模块级**这个名字（文件顶端 import 的那个）：用例替身挂在 `sch.resolve_for_tenant`
    #    上，函数内再 `from .template_store import …` 会绕开替身、直接打到真库。
    spec, err = resolve_for_tenant(
        tenant_id, plan.report_id, plan.spec_override or None)
    if spec is None:
        return None, err
    # 🆕 视觉档：计划选了风格就覆盖模板默认；`""` = 跟随模板。
    if getattr(plan, "visual", ""):
        spec = dataclasses.replace(spec, visual=plan.visual)
    # 🆕 装帧：三态 —— `None` = 跟随模板（⛔ 不是"关掉"）。
    if getattr(plan, "cover", None) is not None:
        spec = dataclasses.replace(spec, cover=bool(plan.cover))
    # 🆕 轴 C：文件格式。`""` = 跟随模板。
    from .spec import REPORT_FORMATS

    fmt = str(getattr(plan, "format", "") or "").strip().lower()
    if fmt:
        if fmt not in REPORT_FORMATS:
            return None, (f"计划里的导出格式「{fmt}」不支持"
                          f"（可用：{' / '.join(REPORT_FORMATS)}）")
        # 🔴 在这里拦、⛔ 不等到导出层抛：版式/装帧是**模板**声明的，用户在计划上
        # 只看到"格式"，看不出这两条会冲突；到导出时才炸等于"每期都失败"。
        if spec.layout != "plain" and fmt != "docx":
            return None, (f"模板版式是 {spec.layout}，而 {fmt} 只支持通用版式"
                          f"（plain）⇒ 请把计划格式改回 docx，或把模板版式改回 plain。")
        if spec.cover and fmt not in ("docx", "pdf"):
            return None, (f"模板开了封面（装帧），而 {fmt} 没有装帧层 ⇒ "
                          f"请把计划格式改成 docx / pdf，或在计划里显式关掉封面。")
        spec = dataclasses.replace(spec, format=fmt)
    return spec, ""


def modules_ok(tenant_id: str, spec) -> bool:
    """模板声明的依赖模块 + agent 模块本身。

    🔴 **缺键 = 开**（`is_enabled` 的默认）；⛔ 别把"读不到"当"没开通"。
    """
    from ..utils.tenant_features import is_enabled

    for module in ("agent", *spec.requires_modules):
        if not is_enabled(tenant_id, module):
            return False
    return True


def _spec_failure(plan, err: str) -> str:
    """模板/结构判不出来时的**人话**原因（进计划行 `last_error` + 通知）。"""
    if plan.spec_override:
        # 🔴 ⛔ 不许回落到出厂结构：那会给收件人一份"章节不对、又没人告诉他"
        #    的报告，而且下期照样这样跑 —— 比少发一期糟得多。
        return (f"{err} ⇒ 本次没有生成（也不会退回出厂结构跑）。"
                f"请到「报告」屏修正这条计划的结构，或恢复出厂结构。")
    return (f"模板「{plan.report_id}」已不存在（可能已下线或改名）"
            f"⇒ 本次没有生成。请重新选择模板。")


def _creator_available(tenant_id: str, username: str) -> bool:
    """创建者还在、且仍属于这个空间。

    ⚠️ `User` **没有**"停用"标志（`auth/user_store.py`），所以"停用"在这里
    只能表现为"查不到人 / 不在空间名单里"。⛔ 别去判 `locked_until`：
    那是登录失败后的临时锁定，几十分钟后自己解开，按它停计划会误杀。
    """
    if not username:
        return False
    try:
        from ..auth.user_store import UserStore

        user = UserStore().get(username)
        if user is None:
            return False
        tenant_ids = list(user.tenant_ids or [])
        return (not tenant_ids) or (tenant_id in tenant_ids)
    except Exception as e:  # noqa: BLE001 —— 读不到用户表 = 判不了 ⇒ 不放行
        logger.warning(f"[report] 创建者校验失败（按不可用处理，本次不跑）: {e}")
        return False


class ReportScheduler:
    def __init__(self, tenant_id: str):
        self._tenant_id = tenant_id
        self._task: asyncio.Task | None = None
        self._stopping = False
        #: 正在执行的报告任务。🔴 **必须**留强引用：事件循环只持弱引用，
        #: 一份报告要跑几分钟，任务一旦被 GC 掉就是"计划状态写着已触发、
        #: 却没有任何产物、也没有任何报错"—— 本仓最怕的那种静默失败。
        self._live: set[asyncio.Task] = set()

    # ── 生命周期 ──────────────────────────────────────────────

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stopping = False
        self._task = asyncio.create_task(self._loop())
        logger.info(f"📊 报告调度器已启动（tenant={self._tenant_id}）")

    async def stop(self) -> None:
        self._stopping = True
        task, self._task = self._task, None
        for live in list(self._live):
            live.cancel()
        self._live.clear()
        if task is None:
            return
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001 —— 停不下来也不能抛
            pass
        logger.info(f"📊 报告调度器已停止（tenant={self._tenant_id}）")

    async def _loop(self) -> None:
        while not self._stopping:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 —— 单轮失败不许拖死调度循环
                logger.warning(f"📊 报告调度 tick 异常: {e}")
            try:
                await asyncio.sleep(INTERVAL)
            except asyncio.CancelledError:
                raise

    # ── 单次 tick ─────────────────────────────────────────────

    async def _tick(self) -> None:
        async with distributed_lock(f"report:scheduler:{self._tenant_id}",
                                    timeout=0) as acquired:
            if not acquired:
                return  # 其他实例本轮已 tick（60s 后本实例再试）

            now = _time.localtime()
            key = _fired_key(now)
            for plan in get_plan_store(self._tenant_id).list(enabled_only=True):
                if not plan.cron:
                    continue
                if not cron_match(plan.cron, now):
                    continue
                # 本分钟已经触发过（本实例上一轮 / 另一实例相位漂移后那一轮）
                if plan.last_fired_key == key:
                    continue
                # 🆕 S4：模板可能是本空间的自定义模板 ⇒ 走**唯一**解析入口。
                # 解析失败（模板没了 / 结构坏了）⇒ `spec is None` ⇒ 不在这一关跳过，
                # 让 `_run` 把原因如实写进 `last_error` 并发通知（⛔ 静默不跑最难查）。
                spec, _err = resolve_for_tenant(
                    self._tenant_id, plan.report_id, plan.spec_override or None)
                if spec is not None and not modules_ok(self._tenant_id, spec):
                    continue  # 模块没开通 ⇒ 本轮不触发（下一轮再看，⛔ 不停用计划）
                # 🔴 **先占坑再执行**：拿不到坑（别的实例占了 / 写失败）⇒ 本次不跑。
                # 宁可少一份，也不能同分钟两份 —— 收件人分不清哪份是准的。
                if not get_plan_store(self._tenant_id).mark_fired(plan.id, key):
                    continue
                live = asyncio.create_task(self._run(plan, key))
                self._live.add(live)
                live.add_done_callback(self._live.discard)

    # ── 执行 + 送达 ───────────────────────────────────────────

    async def _run(self, plan, fired_key: str) -> None:
        store = get_plan_store(self._tenant_id)
        spec, spec_err = resolve_plan_spec(self._tenant_id, plan)
        if spec is None:
            reason = _spec_failure(plan, spec_err)
            store.finish(plan.id, status="failed", error=reason)
            await self._notify_creator(plan, status="failed", error=reason,
                                       result=None, fired_key=fired_key)
            await self._deliver(plan, spec, None, reason, fired_key)
            return

        if not _creator_available(self._tenant_id, plan.created_by):
            # 🔴 **不停用计划时不许改用别的身份跑**：那等于用系统身份绕过列级权限 /
            # 行级规则 / 脱敏 —— 报告里的数会变成创建者本来看不到的那些。
            reason = (f"创建者「{plan.created_by}」已不存在或不再属于本空间，"
                      f"计划已自动停用（不会改用系统身份代替执行）。")
            store.disable(plan.id, reason=reason)
            logger.warning(f"📊 定期报告计划 {plan.id} 已停用：{reason}")
            # ⚠️ 这里**不**调 `_notify_creator`：要通知的那个人（创建者）已经
            # 不存在了，写进他的铃铛等于写进一个没人登录的桶。
            await self._deliver(plan, spec, None, reason, fired_key)
            return

        result = await generate_report(
            spec, tenant_id=self._tenant_id, username=plan.created_by,
            bindings=plan.bindings, trigger="schedule",
            # 🆕 S1：期次 —— 不传时标题恒落「本期」，三份周报并排看不出是哪一周。
            period=_period_for(plan),
            # 🆕 批 3d：计划存了统计区间 ⇒ 它同时是**取数窗口**（⛔ 只改标题不改取数）。
            range_window=_plan_range(plan),
            custom=bool(plan.spec_override),
            # 🆕 批 C③：叙述口味三档（键；`compose_system` 里才翻成话术）。
            tone=getattr(plan, "tone", ""),
            # 🆕 批 7：保存计划时的口径快照 —— 指标定义被改过就在报告第一屏写明。
            metric_snapshot=plan.metric_snapshot,
            # 🆕 BR-5：把计划 id 钉到运行记录上 —— 下载端点据此认「计划收件人」。
            # ⚠️ 只在**这条**路径传：人点和对话里那两条没有计划，传空串即可。
            plan_id=plan.id,
            # 🆕 F-4③：这条计划**有收件人**才多出一份 PDF —— 没有收件人就没有
            # 邮件，多渲一次纯粹是白花时间（手工「立即跑一次」也不送信，故不传）。
            pdf_copy=bool(plan.recipients),
        )
        status = result["status"] if result["ok"] else "failed"
        store.finish(plan.id, status=status, error=result["error"])
        await self._notify_creator(plan, status=status, error=result["error"],
                                   result=result, fired_key=fired_key)
        await self._deliver(plan, spec, result, result["error"], fired_key)

    async def _notify_creator(self, plan, *, status: str, error: str,
                              result: dict | None, fired_key: str) -> None:
        """🆕 批 C②：这次没跑成（失败 / 有槽位缺数据）⇒ 给**创建者**发一条站内提醒。

        ## 三条边界，每条都有代价

        1. **只在定时这条路上调。**「立即跑一次」⛔ 不通知任何人：按钮是人自己点的，
           结果就在他眼前，再写一条铃铛只是加噪声（那条路本来就"不送任何信"）。
        2. **创建者已经在收件人里 ⇒ 不重复。** `deliver` 已经给他写过一条，标题里
           就带着失败原因；再写一条是同一个事实在铃铛里出现两次。
        3. **只在 `failed` / `partial` 时写。** `ok` 说明文件已经生成且槽位齐全，
           失败的通知就是"狼来了"。

        🔴 通知**写不进去不许影响计划状态**（状态在上面已经落库了）：这里只记日志。
        """
        if status not in ("failed", "partial"):
            return
        if not bool(getattr(plan, "notify_on_failure", True)):
            return
        creator = str(getattr(plan, "created_by", "") or "").strip()
        if not creator:
            return
        if any(str(w or "").strip() == creator for w in (plan.recipients or [])):
            return
        name = plan.name or plan.report_id
        gaps = list((result or {}).get("gaps") or [])
        if status == "partial":
            title = f"定期报告「{name}」有槽位缺数据"
        else:
            title = f"定期报告「{name}」这次没跑成"
        lines: list[str] = []
        if error:
            lines.append(str(error))
        if gaps:
            lines.append(f"缺数据的槽位 {len(gaps)} 个。")
        # 🔴 给"下一步"而不是"建议联系管理员"：这一屏就能重跑。
        lines.append("详情见「报告 › 运行记录」；也可以在计划上点「立即跑一次」重试。")
        try:
            from .delivery import _write_inbox

            await asyncio.to_thread(
                _write_inbox, self._tenant_id, creator, name, title,
                "\n".join(lines), result,
                # ⛔ 别用 `report:{plan}:{fired}`：那是发给**收件人**的键，
                # 同一个键会让创建者那条被当成重复投递吞掉。
                f"report-fail:{plan.id}:{fired_key}")
        except Exception as e:  # noqa: BLE001 —— 铃铛写不进去不拖垮计划
            logger.warning(f"📊 失败通知没写进去（plan={plan.id}）: {e}")

    async def _deliver(self, plan, spec, result: dict | None,
                       error: str, fired_key: str) -> None:
        """站内通知（逐用户）+ 邮件（带 docx 附件）—— 逻辑在 `delivery.deliver`。

        🔴 **送达失败不许影响计划状态**（状态在上面已经写完了），但**必须留下来**：
        写审计 + 追加进计划行的 `last_error`。旧实现在这里只打一行日志 ⇒
        计划状态写着「成功」、收件人一封没收到，用户完全无从发现。
        """
        from .delivery import deliver

        name = plan.name or (spec.name if spec else plan.report_id)
        # `send_single` 是 smtplib 同步阻塞（最长 10s）⇒ 必须离开事件循环，
        # 否则一个连不上的 SMTP 会让整个 tick 停摆。
        results = await asyncio.to_thread(
            deliver, self._tenant_id, name=name, result=result, error=error,
            recipients=list(plan.recipients or []), owner=plan.created_by,
            dedupe_key=f"report:{plan.id}:{fired_key}")
        failed = [r for r in results if not r.get("ok")]
        if not failed:
            return
        detail = "；".join(f"{r['who']}：{r['reason']}" for r in failed)
        logger.warning(f"📊 报告送达失败（plan={plan.id}）: {detail}")
        try:
            from ..utils.audit_log import audit

            audit(plan.created_by, "定期报告送达失败",
                  f"plan={plan.id} 收件人={detail}"[:2000])
        except Exception as e:  # noqa: BLE001 —— 审计写不进去也不该把报告判失败
            logger.warning(f"📊 送达失败写审计出错: {e}")
        try:
            get_plan_store(self._tenant_id).note_delivery(
                plan.id, error=f"送达失败：{detail}")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"📊 送达失败写计划行出错: {e}")


# ── 手工「立即跑一次」─────────────────────────────────────────

async def run_plan_once(tenant_id: str, plan,
                        narrative_timeout: float | None = None) -> dict:
    """按这条计划跑**一次**，产出一份报告 —— 手工「立即跑一次」的唯一入口。

    🔴 与定时那条（`ReportScheduler._run`）有三处**刻意不同**，每处都是"多跑一次会伤人"：

    1. **不送任何信**（站内通知与邮件都不发，送达那一步整个不参与）。
       定时跑的意义就是送达；人点一下只想看看这份长什么样，
       顺手给全体收件人发一封 —— 而且正文是**创建者**的口径 —— 是纯损失。
    2. **不写计划行**（`last_fired_key` / `last_status` / `last_error` 一个都不动，
       也不 `finish()`）。那两个状态字段答的是"**定时**那一次怎么样"：
       被一次手工试跑覆盖之后，"上周它到底跑没跑"就再也查不出来了。
       ⚠️ 这一次的结果落在**运行记录**里（`trigger="manual"`，`plan_id` 指回本条计划），
       前端据此给回执 —— ⛔ 别拿它去写计划行。
    3. **执行身份仍是 `created_by`**（⛔ 不是点按钮的那个管理员）：改用点击人的身份，
       报告里的数会变成另一个人能看到的那批，而两份报告长得一模一样、看不出区别。

    期次与定时那条**同一套**（`_period_for`）：都是按 cron 推的、都带「按计划周期推导」。
    ⛔ 别因为"手工跑的、看着像现在"就回落「本期」—— 那是用户明令排除的说法。

    失败**不抛**，返回带 `error` 的同一形状（`generate_report` 的 dict），
    调用方要原样把原因转给用户。
    """
    spec, spec_err = resolve_plan_spec(tenant_id, plan)
    if spec is None:
        return {"ok": False, "status": "failed", "run_id": "", "gaps": [],
                "error": _spec_failure(plan, spec_err)}
    if not modules_ok(tenant_id, spec):
        return {"ok": False, "status": "failed", "run_id": "", "gaps": [],
                "error": ("这份模板依赖的模块在本空间没有开通 ⇒ 本次没有生成"
                          "（⛔ 不生成半份）")}
    if not _creator_available(tenant_id, plan.created_by):
        return {"ok": False, "status": "failed", "run_id": "", "gaps": [],
                "error": (f"创建者「{plan.created_by}」已不存在或不再属于本空间 ⇒ 本次没有生成。"
                          f"这条计划也不会再自动执行，请删除后以当前用户重建。")}

    return await generate_report(
        spec, tenant_id=tenant_id, username=plan.created_by,
        bindings=plan.bindings, trigger="manual",
        period=_period_for(plan),
        # 🆕 批 3d：与定时那条**同一个**窗口（手工试跑必须与存下来那份取同一段）。
        range_window=_plan_range(plan),
        custom=bool(plan.spec_override),
        # 🆕 批 C③：与定时那条**同一条**口味（「先试一次」试出来的腔调
        # 必须就是存下来那份会用的腔调）。
        tone=getattr(plan, "tone", ""),
        metric_snapshot=plan.metric_snapshot,
        plan_id=plan.id,
        # ⚠️ HTTP 那条路会传 20s（没有工具门兜着，反代 60s 就断）；
        # 后台那条不传 = 默认值。传 None 与不传同义。
        narrative_timeout=narrative_timeout,
    )


# ── 单例 ─────────────────────────────────────────────────────

_schedulers: dict[str, ReportScheduler] = {}


def get_report_scheduler(tenant_id: str) -> ReportScheduler:
    if tenant_id not in _schedulers:
        _schedulers[tenant_id] = ReportScheduler(tenant_id)
    return _schedulers[tenant_id]
