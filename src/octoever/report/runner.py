"""报告的**共享执行管线**（B1d）：取数 → 组装 → 证据链 → 导出 → 归档。

## 为什么单独一个文件

定期报告（后台、无请求作用域）与对话里点「生成报告」走的是**同一条**取数路径。
两条实现会漂的正是最贵的那几处：指标请求体（`time_range == "default"` 不带、
`dimensions` / `filters` 的形状）、空数据的文案、证据链与文件的先后顺序。
⇒ 这里放**唯一实现**，`agent/tools.py::_report_generate` 也调这里的
`fetch_metric` / `render_chart_png`。

## 🔴 后台没有 `ToolCtx.query_results`

定期报告只能吃**指标槽位**（`bindings` 落库在计划行里）。结果槽位（`sources`）
指向的是"这次对话里查过的结果"，而计划跨天跨会话 ⇒ 后台永远拿不到那份登记簿。
调用方要组合"刚才查到的数"必须走**对话那条路**（或 B1e 的带上 `inline_results` 的接口）。

## 🔴 身份：`username` 必须是真实用户

回环令牌 `create_task_token(username, tenant_id)` 空用户名直接 `ValueError`。
⇒ 创建者被删 / 被移出空间时**不降级成系统身份**，而是由调用方（scheduler）
把计划停用并通知收件人。理由与 `agent/loopback.py` 纪律 1 同源：
身份一旦能被"绕过"，列级权限、行级规则、脱敏就全部静默失效。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: 定期报告的产物落在这条会话里（每个创建者一条）。
#: ⚠️ **不是"空间级系统会话"**：`AgentAttachmentStore` 要求 username 非空
#: （空 = fail-closed），而 `list_for_user` 也是按用户过滤的
#: ⇒ 设计稿 §6 那句"空间级会话 ⇒ 附件桶天然成立"**不成立**，这里刻意偏离。
#: 后果如实写在 `docs/report-definition-design.md` §9.4：产物只在**创建者的**
#: 「文件」屏可见，其他收件人靠站内通知 + 邮件知道"该去看哪份报告"。
SYSTEM_CONVERSATION_TITLE = "定期报告"

#: 自定义出具单位的长度上限（进公文落款那一行，太长会把它撑成两行）。
MAX_SIGN_UNIT_CHARS = 40


def _sign_off(tenant_id: str, unit_override: str = "") -> dict:
    """公文落款：`{"unit": 单位名, "date": "YYYY年M月D日"}`。

    🆕 批 5：`unit_override` 是**这一次**要用的出具单位（导出配置弹窗里可改）。
    空 = 仍取空间名（历史逐字节一致）。🔴 只接受调用方显式给的那一份 ——
    ⛔ 不在这里做"猜一个更好听的名字"这类事，报告上的落款是**对外具名的**。

    🔴 日期**由这里按运行时刻生成**：`docs/report-wizard-design.md` §3.6 坑 3 ——
    交给模型写它会给一个编的日期，而报告上的日期就是假的。
    单位名取空间名（取不到 ⇒ 空串，渲染层只写日期，⛔ 不编一个单位）。
    """
    from datetime import datetime

    now = datetime.now()
    unit = str(unit_override or "").strip()[:MAX_SIGN_UNIT_CHARS]
    if not unit:
        try:
            from ..utils.tenant_store import tenant_ids_with_names

            unit = str((tenant_ids_with_names([tenant_id])[0].get("name") or "")).strip()
        except Exception as e:      # noqa: BLE001 —— 落款缺个单位名⛔ 不该拖垮整份报告
            logger.warning("[report] 落款单位名取不到（%s）：%s", tenant_id, e)
    return {"unit": unit, "date": f"{now.year}年{now.month}月{now.day}日"}


def cover_payload(spec, title: str, sign: dict | None) -> dict | None:
    """装帧入参（`doc_export.export(..., cover=...)`）。`None` = 不加封面。

    🔴 `sign` 必须是**同一份**落款数据（`_sign_off` 的结果），⛔ 不在这里另取一次：
    跨零点生成时，封面上一个日期、落款另一个日期，而两边都"没错"。
    """
    if not (getattr(spec, "cover", False) and spec.format in ("docx", "pdf")):
        return None
    return {
        "title": title,
        # 副标题用模板名：说明"这是哪一类报告"；与正标题相同就不写（⛔ 重复一遍）。
        "subtitle": "" if spec.name == title else spec.name,
        "unit": (sign or {}).get("unit", ""),
        "date": (sign or {}).get("date", ""),
    }


def metric_request_body(metric: str, slot) -> dict:
    """指标执行器的请求体。**唯一实现**（对话路径与定期路径共用）。

    🔴 `time_range == "default"` **不带上**：执行器那边的默认值不在请求体里表达，
    传 `"default"` 会变成一个字面上的时间范围 —— 指标口径就这样被悄悄改掉，
    而报告上看不出来（数字仍然"对得上"它自己的口径）。
    """
    body: dict = {"metric": metric}
    if slot.dimensions:
        body["dimensions"] = list(slot.dimensions)
    if slot.filters:
        body["filters"] = {k: list(v) for k, v in slot.filters.items()}
    if slot.time_range and slot.time_range != "default":
        body["time_range"] = slot.time_range
    return body


def metric_memo_key(metric: str, slot) -> str:
    """🆕 S2 ①：同一次 `build_report` 内的去重键 —— **就是请求体本身**。

    🔴 ⛔ 不能用指标名当键。同一个指标绑在两个槽位上时，`dimensions` / `filters` /
    `time_range` 会让执行器跑出**不同的数**（甚至不同的 SQL）：按名字去重等于把
    「本月立案数（合计）」塞给「近 30 天（按辖区）」那个槽位，而两份数**都自洽**，
    报告上看不出来谁错了。请求体相同才叫"同一次取数"。

    ⚠️ 键由 `metric_request_body` 派生 —— 那里加字段，这里自动跟上；
    两处各写一份清单，漂掉的正是这些看起来一模一样的地方。
    """
    import json

    return json.dumps(metric_request_body(metric, slot), sort_keys=True,
                      ensure_ascii=False, default=str)


async def fetch_metric(ctx, metric: str, slot, *, tool: str = "report_generate") -> dict:
    """走**指标执行器**取一个槽位的数（回环 ⇒ 模块门/角色/脱敏全都照跑）。

    返回 `build_report` 约定的形状：`ok` / `reason` / `sql` / `columns` / `rows` /
    `row_count` / `rls_applied` / `masked_columns`。
    """
    from ..agent.loopback import fetch_json

    ok, data = await fetch_json(ctx, "POST", "/api/v1/metrics/query",
                               tool=tool, json_body=metric_request_body(metric, slot))
    if not ok:
        return {"ok": False, "reason": str(data)}
    if not isinstance(data, dict):
        return {"ok": False, "reason": "指标服务返回了无法识别的格式"}
    if not data.get("executed"):
        return {"ok": False, "reason": str(data.get("error") or "指标未执行")}
    return {
        "ok": True,
        "sql": data.get("sql") or "",
        "columns": data.get("columns") or [],
        "rows": data.get("rows") or [],
        "row_count": data.get("row_count"),
        "rls_applied": bool(data.get("rls_applied")),
        "masked_columns": data.get("masked_columns") or [],
    }


async def render_chart_png(chart: dict, dataset: dict, *,
                           palette: tuple[str, ...] | None = None,
                           axis_color: str = "", labels: bool = False):
    """把一个槽位**自己的**结果集画成 PNG（`build_report` 的注入口）。

    🔴 数据只来自传入的 `dataset`（J4）；空结果的文案要在**这里**写——
    `build_option` 那句是写给模型的（"先 `sql_query` 再画图"），进文档就是错话。

    🆕 B1c：`chart` 带 `{"auto": True}` 时，轴由 `chart_spec.derive_spec`
    从**这个槽位的列**推导（模板声明期不知道列名，见 `report/spec.py` 模块头末段）。
    推导不出来就**如实说**，⛔ 不猜一个轴 —— 猜出来的图看着挺对，横轴却是另一列。
    """
    from ..utils.chart_render import render_option
    from ..utils.chart_spec import build_option, derive_spec, pick_kind

    if not dataset.get("rows"):
        return None, "这个槽位没有数据，画不了图"
    spec = dict(chart or {})
    if spec.get("auto"):
        kind = str(spec.get("type") or "").strip().lower()
        if not kind or kind == "auto":
            # 🆕 自由生成：没有写死图型时按数据形状挑（时间轴 → 折线 / 可加总构成 → 饼图 /
            # 其余 → 柱状）。模板显式写了 `type` ⇒ 这里一个字节都不变。
            kind = pick_kind(dataset.get("columns") or [], dataset.get("rows") or [],
                             time_axis=bool(spec.get("time_axis")),
                             additive=bool(spec.get("additive")))
        # 🔴 地图包键随图表配置一起下来（模板结构 / 计划覆盖里选的）。
        # 少了它，地图槽位在报告里会退化成"没有数值列"或一张空白地图。
        map_key = str(spec.get("map") or "")
        spec, why = derive_spec(dataset.get("columns") or [], dataset.get("rows") or [],
                                kind=kind,
                                title=str(spec.get("title") or ""),
                                unit=str(spec.get("unit") or ""),
                                map_key=map_key)
        if spec is None:
            return None, why
    option, why = build_option(spec, dataset, palette=palette,
                               axis_color=axis_color, labels=labels)
    if option is None:
        return None, why
    return await render_option(option)


def ensure_system_conversation(tenant_id: str, username: str,
                               title: str = SYSTEM_CONVERSATION_TITLE) -> str:
    """找到（没有就新建）创建者名下的「定期报告」会话，返回 id；失败返回 `""`。

    ⚠️ 零轮次的会话**不会出现在对话列表里**（`list_threads` 内连 `agent_turns`），
    这是刻意的：用户不该在对话列表里看到一条没有问答的「定期报告」。
    产物仍然出现在「文件」屏（那一屏按附件表查，不经过会话列表）。
    """
    if not tenant_id or not username:
        return ""
    try:
        from ..agent.conversation_store import AgentConversationStore
        from ..models.agent import AgentConversation as ConvModel
        from ..models.base import get_meta_session

        session = get_meta_session()
        try:
            row = (session.query(ConvModel)
                   .filter(ConvModel.tenant_id == tenant_id,
                           ConvModel.username == username,
                           ConvModel.title == title)
                   .order_by(ConvModel.created_at.asc())
                   .first())
            if row is not None:
                return row.id
        finally:
            session.close()
        return AgentConversationStore(tenant_id, username).create(title=title)
    except Exception as e:  # noqa: BLE001 —— 归档失败要如实回报，⛔ 别让计划 tick 崩
        logger.warning(f"[report] 「{title}」会话准备失败（tenant={tenant_id}）: {e}")
        return ""


async def generate_report(spec, *, tenant_id: str, username: str,
                          bindings: dict | None = None, period: str = "",
                          trigger: str = "schedule",
                          results: list | None = None,
                          sources: dict | None = None,
                          conversation_id: str = "",
                          conversation_title: str = SYSTEM_CONVERSATION_TITLE,
                          narrative_timeout: float | None = None,
                          custom: bool = False,
                          tone: str = "",
                          metric_snapshot: dict | None = None,
                          plan_id: str = "",
                          source_note: str = "",
                          sign_off_unit: str = "",
                          include_data_range: bool = True,
                          warnings_in_doc: bool = True,
                          range_window: tuple[str, str] | None = None,
                          pdf_copy: bool = False) -> dict:
    """生成一份报告并归档到创建者的「定期报告」会话。

    返回结构（调用方据此做通知/邮件，⛔ 不要去解析模型-facing 的文本）::

        {"ok", "status", "title", "report_id", "report_version",
         "gaps": [...], "chart_failures": [...],
         "filename", "attachment_id", "conversation_id", "bytes", "run_id", "error"}

    `results` / `sources` 与 `build_report` 同形（B1b 结果槽位）。后台定期路径
    **不传**（那里没有会话登记簿）；门户/接口那条路可以传"已经查到的结果"。

    `narrative_timeout`（🆕 B1c）：叙述那**一次**模型调用的时限，`None` = 默认 45s。
    后台定期路径没有外门 ⇒ 用默认值；**HTTP 那条路要传更小的值**
    （它是在等一个请求，反向代理通常 60s 就断了 —— 报告已经生成但用户看到 504，
    比少一段叙述糟得多）。

    `ok=True` 只表示"文件已经落到附件里"；槽位缺口（`gaps`）是**正常结果**，
    由调用方如实转述，⛔ 不要当成失败。

    `custom`（🆕 B2）只影响**运行记录上的版本标记**（`1.1.0+custom`）：结构本身
    已经逐章快照在 `report_runs.sections` 里，这里补的是"这份不是出厂结构"这个
    **一眼可见**的信号 —— 否则历史里两行同版本号的报告，一章一样、一章不一样，
    看的人只能猜。

    `tone`（🆕 ③ 层）：口味，也是**唯一**那层用户措辞。2026-10-31 起「叙述文风
    提示词」整层下线（用户：「这个口味就是文风」）⇒ 不再有 `prompt_id`/`prompt_version`。
    可以是**三档的键**（`简明`/`详实`）也可以是自由措辞
    —— `narrative.compose_system` 用 `resolve_tone` 统一翻（键存不存库是**调用方**的
    事：计划存键、向导那句话只随这一次）。

    `range_window`（🆕 批 3d）：计划上存死的统计区间 `(start, end)`。给了就按
    **每个指标自己的 `time_column`** 下发 `time_range`（没声明时间列的指标保持默认，
    建计划时已如实回给用户）。🔴 它只管**取数窗口**；标题/正文那行期次由 `period`
    决定 —— 两条调用路径（定时/手工）必须**同进同出**，否则「标题写一段、数取另一段」。

    `metric_snapshot`（🆕 批 7）：计划**保存时**的口径快照。每个槽位用的指标定义被改过
    ⇒ 在正文第一屏写「口径变更」（`report/bindings.py`）。🔴 这不是"哪个数错了"，
    而是"这一期和上一期不是同一把尺子"，所以必须让读者在**读到数之前**知道。
    空/`None` = 没有基线（本批之前保存的计划）⇒ 不报，⛔ 也不写"本期无变更"。

    `pdf_copy`（🆕 F-4③）：**定时发送那条路**额外再存一份 PDF。收件人多数在手机 /
    微信里读邮件，docx 在那边排版全乱 —— PDF 才是"看得见的样子"。
    ⛔ 只在 `format=docx` 时做（本来就产出 PDF/xlsx 的计划不必再来一份）；
    失败**不影响**报告成败（原件已经归档好了），原因进 `pdf_error`，
    由邮件正文如实交代 —— ⛔ 不假装"PDF 也附上了"。
    """
    from ..agent.registry import ToolCtx
    from .builder import build_report
    # 🔴 这个 import **必须改名**：本函数的形参也叫 `narrative_timeout`（None = 走默认），
    # 同名 import 会在函数作用域里**遮蔽形参** ⇒ `narrative_timeout is None` 恒 False，
    # 下一行 `float(narrative_timeout)` 把**函数对象**往 float 里塞 ⇒
    # `TypeError: float() argument must be ... not 'function'`，所有带叙述章的模板
    # 叙述**全挂**（`ok` 照样 true、报告照样出，只在回执里写一行「叙述生成出错」）。
    # ⚠️ 这个遮蔽是静默的：判断语句本身写得很自然，一眼看不出 `narrative_timeout` 已不是形参。
    from .narrative import narrative_timeout as _default_narrative_timeout
    from .narrative import write_narrative
    from .store import record_run

    # 🆕 视觉层：模板声明 `visual="business"` ⇒ 表格/标题/图表统一上色。
    # `""` / 不认识 ⇒ `None` ⇒ 与加视觉层之前**逐字节一致**（同 `layout=plain` 的纪律）。
    from ..utils.doc_theme import get_theme

    theme = get_theme(getattr(spec, "visual", ""))
    version = f"{spec.version}+custom" if custom else spec.version
    out: dict = {
        "ok": False, "status": "failed", "title": "", "report_id": spec.id,
        "report_version": version, "gaps": [], "chart_failures": [],
        "filename": "", "attachment_id": "", "conversation_id": "",
        "bytes": 0, "run_id": "", "error": "",
        # 🆕 B1c：叙述**没写成**的原因（空 = 没出问题）。后台没有调用方，
        # 所以只能进日志与这里；定时计划的 `last_error` 不该被它污染
        # （报告本身是成功的，叙述是可选面）。
        "narrative_error": "",
        # 🆕 F-4③：邮件另附的 PDF（只有 `pdf_copy=True` 且原件是 docx 才有）。
        # ⚠️ 三个键**恒存在**（空串 = 没有/没做）：调用方按"键在不在"分支会
        # 把"没做"与"做了但失败"混成一件事。
        "pdf_filename": "", "pdf_attachment_id": "", "pdf_error": "",
    }

    conv_id = conversation_id or ensure_system_conversation(
        tenant_id, username, conversation_title)
    # ⚠️ 会话建不出来**不阻止生成**：文件存不进附件时 `store()` 会返回 None，
    #    那一步会单独如实回报（"生成了但没归档"），而不是整份报告消失。
    ctx = ToolCtx(tenant_id=tenant_id, username=username, conversation_id=conv_id)

    out["conversation_id"] = conv_id

    # 🆕 S1：期次对象（`str | Period` 都收）。⛔ 这里**不再**回落「本期」：
    # 推不出来就写「未识别时间区间」，那是一个读者能据此追问的说法。
    from .period import as_period

    per = as_period(period)
    out["period"] = per.to_dict()

    # 🆕 BR-6 上期对比：**同绑定签名**（模板 id + 版本 + 绑定哈希）的上一次运行。
    # 🔴 签名由这一处算、并由这一处落库 —— 两处各算一份时，键不同 ⇒ 永远配不上，
    # 而屏幕上只会看到"没有上期"，没人会去查签名。
    from .bindings import binding_signature
    from .store import previous_run_for_sig

    binding_sig = binding_signature(spec.id, version, bindings)
    previous = previous_run_for_sig(tenant_id, spec.id, binding_sig)

    # 🆕 批 3d：区间要落到"每个指标自己的时间列" ⇒ 运行前取一次 id → time_column。
    # 只在真要过滤时才取（没配区间的计划路径**一个字节都不变**）。
    _time_cols: dict = {}
    if range_window:
        from .bindings import metric_time_columns

        _time_cols = metric_time_columns(tenant_id)

    built = await build_report(
        spec, bindings=bindings or {},
        # 🆕 BR-6：上一次（签名相同）的逐槽位快照；`None` = 没有可比的上一次。
        previous=previous,
        # 🆕 批 3d：计划里的统计区间（取数窗口）。`None` = 按指标自己的默认口径。
        range_window=range_window,
        metric_time_cols=_time_cols,
        fetch_metric=lambda metric, slot: fetch_metric(ctx, metric, slot),
        period=per,
        # 🆕 批 5：每章那行「数据区间」可以在导出配置里关掉（默认 **开** ⇒ 逐字节不变）。
        data_range=include_data_range,
        # 🆕 批 5：告警输出策略「仅页面」⇒ 核对告警不进文档（但照样回传，见 `builder`）。
        warnings_in_doc=warnings_in_doc,
        results=list(results or []),
        sources=dict(sources or {}),
        # 🔴 色板只在**这一处**注入：图表与文档同源，才不会出现"文档深蓝、图表默认绿"。
        render_chart=((lambda chart, dataset: render_chart_png(
            chart, dataset,
            palette=theme.chart.colors if theme else None,
            axis_color=theme.chart.axis_color if theme else "",
            labels=bool(theme and theme.chart.labels)))
            if spec.format in ("docx", "pdf", "pptx", "html", "png") else None),
        # 🆕 B1c：写叙述。挂起/失败只记录，⛔ 不改变报告本身的成败。
        # ⚠️ 调用次数由模板决定（S3 ①）：单遍式**一次**；`enable_two_pass_narrative`
        # 的模板是「数据章 N 次 + 综合章 1 次」，每次各自受同一条 `timeout` 约束
        # （⇒ 定期链路最坏是 N+1 个时限叠加，这是开关的代价，不是 bug）。
        narrative=lambda payload: write_narrative(
            payload, tenant_id=tenant_id, username=username,
            timeout=(_default_narrative_timeout() if narrative_timeout is None
                     else float(narrative_timeout)),
            # 🔴 文风与口味都只在这**一次**调用里生效（`compose_system` 再拼 ① 红线）。
            tone=tone),
    )
    out.update(status=built.status, title=built.title,
               gaps=list(built.gaps), chart_failures=list(built.chart_failures),
               narrative_error=built.narrative_error,
               # 🆕 S3 ②：叙述数值核对的告警（只提示，不影响 `status`/导出）。
               narrative_warnings=list(built.narrative_warnings))

    # 🆕 批 7：口径漂移 —— 保存计划时那份快照 vs **现在**的指标定义。
    # ⚠️ 取数已经完成，这里改不了数，只能**如实标注**（⛔ 不许静默重算也不许隐瞒）。
    # ⛔ 比对失败不拖垮报告：一份没有提示的报告仍比一份出不来的报告有用。
    drift: list[str] = []
    if metric_snapshot:
        try:
            from .bindings import detect_drift

            drift = detect_drift(tenant_id, metric_snapshot)
        except Exception as e:  # noqa: BLE001 —— 漂移比对是"额外提示"，不是主产物
            logger.warning(f"[report] 口径漂移比对失败（报告照常出，仅缺提示）: {e}")
    out["metric_drift"] = drift

    # 🔴 证据链**在导出之前**（同 `_report_generate`）：正文脚注里的
    # `report_runs#<id>` 必须是真的。
    run_id = record_run(
        tenant_id=tenant_id, report_id=spec.id, report_version=version,
        trigger=trigger, status=built.status, title=built.title,
        username=username, sections=list(built.sections), period=per,
        # 🆕 批 A：审计三块（「审计详情」弹窗的数据源）。
        gaps=list(built.gaps), warnings=list(built.narrative_warnings),
        llm_calls=list(built.llm_calls), spec_snapshot=built.spec_snapshot,
        # 🆕 BR-5：这一份是哪个计划跑出来的（下载授权要认计划收件人）。
        plan_id=plan_id,
        # 🆕 BR-6：**同一个**签名落库（与上面查上期用的是同一份）。
        binding_sig=binding_sig,
    )
    out["run_id"] = run_id or ""

    footnote = (f"\n---\n\n数据来源：指标口径 {built.ok_count} 项"
                + (f"，缺口 {built.gap_count} 项" if built.gap_count else ""))
    footnote += f"（详见 report_runs#{run_id}）\n" if run_id else "。\n"
    # 🆕 BR-3：需要把"这份数是从哪来的"写进文档时（看板卡 → 正式报告），
    # 由调用方给一句；⛔ 别为它加列（`report_runs` 两腿迁移，收益不值）。
    if source_note:
        footnote = footnote.rstrip("\n") + f"\n{source_note}\n"
    body = built.markdown
    if drift:
        # 🔴 插在**标题之后、第一章之前**：口径变了要先知道，再读数（见 `insert_drift`）。
        from .bindings import insert_drift

        body = insert_drift(body, drift)
    content = body + footnote

    from ..utils.doc_export import ExportError, export_async, suggested_name

    # 🆕 2026-11-04：叙述里的示意图（Mermaid）→ PNG。
    # 🔴 与 `_report_generate` 的工具路径**必须同一份实现**（`utils/mermaid_render`），
    # ⛔ 别在这里另写一套 playwright；两处漂了就会"定时发的报告有图、对话里生成的是源码"。
    # ⚠️ `md` 是原样落正文 ⇒ 围栏本来就该留着（也画不了），跳过。
    images = dict(built.images or {})
    diagram_note = ""
    if spec.format != "md":
        from ..utils.mermaid_render import extract_sources, render_all, scale_for

        sources = extract_sources(content)
        if sources:
            # pdf / html 出矢量（栅格图进 PDF 会被放大摆上纸面 ⇒ 一放大就糊）；
            # docx / pptx 要 4 倍位图（图被拉到纸面宽摆，见 `scale_for`）。
            rendered = await render_all(content, vector=spec.format in ("pdf", "html"),
                                        scale=scale_for(spec.format))
            images.update(rendered)
            missing = len(sources) - len(rendered)
            if missing:
                # 如实说：那几张图会以源码块留在文档里（⛔ 不谎报"已画好"）。
                diagram_note = (f"{missing} 张示意图没有渲染出来，"
                                "文档里按源码块保留")
                logger.warning("[report] %s：%s", spec.id, diagram_note)

    filename = suggested_name(built.title, spec.format)
    # 🆕 批 2：公文版式的落款。🔴 **日期取运行时刻**（⛔ 模型不写，它会编一个日期）；
    # 单位名取空间名，取不到就留空 —— 渲染层只写日期，⛔ 不编一个单位。
    # 🆕 批 C：装帧。封面要的"单位/日期"与公文落款**同一份** `_sign_off`
    # （⛔ 两处各取一次：那会出现封面上一个日期、落款另一个日期）。
    _decorated = bool(getattr(spec, "cover", False)) and spec.format in ("docx", "pdf")
    _sign = (_sign_off(tenant_id, sign_off_unit)
             if (spec.layout == "official" or _decorated) else None)
    sign_off = _sign if spec.layout == "official" else None
    cover = cover_payload(spec, built.title, _sign)
    try:
        data = await export_async(content, spec.format, title=built.title,
                                  images=images, layout=spec.layout,
                                  sign_off=sign_off, theme=theme, cover=cover)
    except ExportError as e:
        out["error"] = f"导出失败：{e}"
        return out
    out.update(filename=filename, bytes=len(data))
    if diagram_note:
        out["diagram_note"] = diagram_note

    try:
        from ..agent.attachments import (KIND_CHUNKED, KIND_FULL,
                                         SMALL_TEXT_CHARS, AgentAttachmentStore)

        att_id = AgentAttachmentStore(tenant_id, username, conv_id).store(
            data=data, filename=filename, ext=spec.format,
            # 🔴 分档沿用上传侧**唯一**的判据（解析后字符数），⛔ 别另立阈值。
            kind=KIND_FULL if len(content) <= SMALL_TEXT_CHARS else KIND_CHUNKED,
            text_chars=len(content), text=content,
        )
    except Exception as e:  # noqa: BLE001 —— 归档失败要如实回报（见下）
        logger.warning(f"[report] 报告归档出错（{filename}）: {e}")
        att_id = None

    if att_id is None:
        # 🔴 文件字节已经生成了，但**用户拿不到**（附件是全平台唯一入口：
        # 对话顶部那条 + 「文件」屏）。⛔ 不许回报成功 —— 收件人点开只会空等。
        out["error"] = ("报告已生成，但**没能归档**（附件存储不可用）"
                        "⇒ 用户拿不到这份文件")
        return out

    # 🆕 BR-5：把产物位置回填到证据链上（下载端点靠它找到这份文件）。
    # 🔴 回填失败**不是**报告失败：文件已经在附件里（「文件」屏看得到），
    # 只是这条运行记录不知道它在哪 —— 界面会少一个下载按钮，报告本身完好。
    if run_id:
        from .store import update_run_file

        update_run_file(tenant_id=tenant_id, run_id=run_id,
                        attachment_id=att_id, conversation_id=conv_id)

    out.update(ok=True, attachment_id=att_id)

    # 🆕 F-4③：定时邮件另附一份 PDF —— 收件人多在手机 / 微信里读，docx 在那边
    # 排版会散。🔴 只在原件是 docx 时做：本来就产出 PDF/xlsx/md/png 的计划再来
    # 一份是重复。🔴 失败**不改** `ok`：原件已经归档好了，收件人至少拿得到它；
    # 原因进 `pdf_error`，由邮件正文如实交代（⛔ 不假装"PDF 也附上了"）。
    if pdf_copy and spec.format == "docx":
        try:
            from ..agent.attachments import (KIND_CHUNKED, KIND_FULL,
                                             SMALL_TEXT_CHARS, AgentAttachmentStore)
            # 🔴 那份 PDF 副本**不能直接用 docx 的 PNG**：`images` 里是位图，
            # 进了 PDF 会被放大摆上纸面（120 dpi，一放大就糊）。docx 原件必须位图、
            # PDF 副本必须矢量 ⇒ 同一个键再渲一遍 SVG 覆盖掉（键是源码哈希，不会串）。
            pdf_images = dict(images)
            if sources:
                pdf_images.update(await render_all(content, vector=True))
            pdf_data = await export_async(content, "pdf", title=built.title,
                                          images=pdf_images, theme=theme)
            pdf_name = suggested_name(built.title, "pdf")
            pdf_id = AgentAttachmentStore(tenant_id, username, conv_id).store(
                data=pdf_data, filename=pdf_name, ext="pdf",
                # 🔴 分档判据与原件**同一份**（解析后字符数），⛔ 别另立阈值。
                kind=KIND_FULL if len(content) <= SMALL_TEXT_CHARS else KIND_CHUNKED,
                text_chars=len(content), text=content)
            if pdf_id:
                out.update(pdf_filename=pdf_name, pdf_attachment_id=pdf_id)
            else:
                out["pdf_error"] = "PDF 版没能归档（附件存储不可用）"
        except Exception as e:  # noqa: BLE001 —— 原件那份已经好了，PDF 只是加件
            logger.warning("[report] %s：PDF 副本生成失败: %s", spec.id, e)
            out["pdf_error"] = f"{type(e).__name__}: {e}"[:200]

    return out
