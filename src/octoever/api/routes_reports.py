"""报告定义（B1）的 HTTP 面 —— 模板 / 运行记录 / 即时生成 / 定期计划。

## 🔴 独立前缀 `/api/v1/reports`，共享面

报告既服务智能调度，也服务研判产品壳。端点面**不复用** `/api/v1/agent/*`：报告是
**资源族**（模板 / 运行 / 计划），两个入口都要打同一套接口。
闸门 = `require_any_module("agent", "investigation")`；归属声明在
`cost/store.py::SHARED_MODULE_ROUTES`，改前缀要同步
`tests/test_module_routes_coverage.py`。

## 🔴 三条准入（与 `/agent/config` 同一套判例）

| 动作 | 谁 | 为什么 |
|---|---|---|
| 读模板 / 读运行记录 | 任何登录用户 | 全是**只读**，且运行记录按空间隔离 |
| **即时生成**（`POST /generate`） | 任何登录用户 | 与对话里 `report_generate` 同权：它只能读**他自己**有权限的数（回环令牌 = 本人） |
| **计划增删改**（`POST/PUT/DELETE /plans`） | **`admin`+** | 计划会以**创建者身份**在后台反复取数（跨天、无人值守）⇒ 它是"替一个人长期读数据"的授权 |
| **模板新建 / 另存**（`POST /templates`） | 任何登录用户 | 🆕 2026-10-31 用户拍板「支持自建，所有用户」；🆕 2026-11-01 起 `base_id` 留空即**从零新建**（不只是派生副本）。管理员默认建**空间级**，其他人默认建**私有**（只有自己看得到、选得到）。要建空间级 ⇒ 只有管理员 |
| **改 / 删模板**（`PUT/DELETE /templates`） | **创建者本人**或 **`admin`+** | 自己的私有模板自己管；**别人**的私有模板只有管理员能动。`visibility` 只有管理员能拨（提升为空间级）。出厂模板一律只读（`_reject_builtin_template`） |

## 🔴 计划里存的 `created_by` 是**执行身份**

所以 `PUT /plans/{id}` **不允许改 `created_by`**：换执行身份 = 换权限口径，
应当删了重建（那样至少有人重新看一遍绑定与收件人）。
"""

from __future__ import annotations

import asyncio
import logging
import re
import time as _time

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from ..utils.module_gate import require_any_module
from .deps import get_tenant

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/reports", tags=["reports"])

#: 与 agent 模块同闸：关掉智能调度 ⇒ 报告接口整片消失。
_GATE = [Depends(require_any_module("agent", "investigation"))]

#: 运行记录单次最多回多少条（防止前端 `limit` 被写成 10 万）。
_MAX_RUNS = 200

#: 下载时的 Content-Type。⛔ 缺省 `application/octet-stream` 是**故意的** ——
#: 认不出的后缀宁可让浏览器存盘，也不猜成 `text/html`（那会把内容当页面渲染）。
#: ⚠️ `html` 是**显式**列在这里的已知格式（下载走 `Content-Disposition: attachment`
#: ⇒ 不会在站内被当页面渲染）；它不在"猜"的范围里。
_MEDIA_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "html": "text/html; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "png": "image/png",
}


# ═══════════════════════════════════════════════════════════
#  请求体
# ═══════════════════════════════════════════════════════════


def _range_pair(start, end):
    """请求里的统计区间 → `(start, end)`；没配/半截 ⇒ `("", "")`。🆕 批 3d。

    🔴 两列**同进同出**：只填一头一律当"没填"（路由层已 400，这里是兜底）。
    返回值同时用于两处：期次文案（`_period_with_cron`）与**取数窗口**。
    """
    a = str(start or "").strip()
    b = str(end or "").strip()
    return (a, b) if a and b else ("", "")


def _range_error(start, end) -> str:
    """统计区间的形状校验（`""` = 没问题）。🆕 批 3d。

    ⛔ 别让半截/倒置的区间走到运行期：那会取出一段空数据，而报告上看不出为什么。
    """
    from datetime import date

    a, b = str(start or "").strip(), str(end or "").strip()
    if not a and not b:
        return ""
    if not a or not b:
        return "统计区间要成对填（现在只填了一头）。"
    try:
        da = date.fromisoformat(a)
        db = date.fromisoformat(b)
    except ValueError:
        return "统计区间必须是 YYYY-MM-DD。"
    if da > db:
        return "统计区间的起始日期晚于结束日期。"
    return ""


def _period_with_cron(period: str, cron: str, range_start: str = "", range_end: str = ""):
    """统计区间优先；其次人工期次；再其次按计划 cron 推**上一完整周期**。

    🔴 只在**调用方给了 cron** 时才推：没有计划的即时生成没有周期可依，
    推出来的"上一周"只是猜测（`report/period.py` 明写"错的期次比没有期次糟"）。
    推不出来返回空串 ⇒ 正文照旧写「未识别时间区间」，⛔ 不回落「本期」。

    🆕 批 3d：计划把区间**存死**了 ⇒ 期次就是那一段（`source="manual"`，不带推导标注），
    ⛔ 不再按 cron 推 —— 否则标题写着本周、数取的是用户指定的那一段。
    """
    a, b = _range_pair(range_start, range_end)
    if a and b:
        from ..report.period import Period

        return Period(start=a, end=b, source="manual")
    text = str(period or "").strip()
    if text:
        return text
    cron = str(cron or "").strip()
    if not cron:
        return ""
    from ..report.period import derive_from_cron

    return derive_from_cron(cron)


class ReportGenerateRequest(BaseModel):
    report_id: str
    #: `{章节.槽位: 指标名或 id}`，与工具入参同形
    bindings: dict[str, str] = Field(default_factory=dict)
    #: 进标题的时段（如「2026 年第 41 周」）；空 = 未识别时间区间（⛔ 不是「本期」）
    period: str = ""
    #: 🆕 计划的跑法（5 段 cron）。`period` 为空时按它推**上一完整周期**
    #: （与定时链路 `scheduler._period_for` 同一个 `derive_from_cron`）。
    #: ⛔ 别在前端自己算：两套算法漂了，标题上那一期就会与真正取数的那一段对不上。
    cron: str = ""
    #: 🆕 批 3d：计划上存死的统计区间（ISO 日期，**含端点**）。
    #: 给了 ⇒ 它同时是期次文案与**取数窗口**（按每个指标自己的 `time_column` 下发）。
    range_start: str = ""
    range_end: str = ""
    #: 🆕 结果槽位：`{槽位: qid}`（门户/前端自己取好数时用）
    sources: dict[str, str] = Field(default_factory=dict)
    #: 🆕 结果槽位的数据源。每项 `{qid?, columns, rows, metric?, sql?}`；
    #: 不给 `qid` 就按顺序编 `r1..rn`。**只认调用方自己取到的结果**
    #: （服务端不会因为调用方说"有结果"就去猜一条）。
    results: list[dict] = Field(default_factory=list)
    #: 🆕 B2：这条请求要用的**自定义结构**（章节/标题/槽位 label）。空 = 内置模板原样。
    #: 🔴 形状与校验只有一份实现：`report/spec.py::apply_override`。
    spec_override: dict | None = None
    #: 🆕 批 3：③ 一句话口味，也是**唯一**那层用户措辞。**不落库**，只随这一次调用
    #: （长度上限见 `report/narrative.MAX_TONE_CHARS`）。2026-10-31 起「文风提示词」已下线。
    tone: str = ""
    #: 🆕 视觉档（`utils/doc_theme.THEMES`）。空 = **跟随模板**。
    visual: str = ""
    #: 🆕 装帧（封面 + 页眉页脚页码）。`None` = **跟随模板**；`True`/`False` = 显式。
    #: 🔴 只有 docx / pdf 认；模板自检已挡住其余格式的模板开封面。
    cover: bool | None = None
    #: 🆕 批 5：这次的出具单位（导出配置里可改）。空 = 取空间名（历史逐字节一致）。
    sign_off_unit: str = ""
    #: 🆕 批 5：每章末尾那行「数据区间」。`True` = 写（默认，逐字节不变）。
    include_data_range: bool = True
    #: 🆕 批 5：版式（`plain`/`brief`/`official`）。空 = **跟随模板**。
    layout: str = ""
    #: 🆕 批 5：导出格式（`docx`/`pdf`/...）。空 = **跟随模板**。
    format: str = ""
    #: 🆕 批 5：告警输出策略。「文档内追加」（默认）/「仅页面」= `False`。
    warnings_in_doc: bool = True


class ReportFromBoardRequest(BaseModel):
    """🆕 BR-3：把看板上**选中的几张卡**变成一份正式报告。

    🔴 `bindings` 在这里是 `{结果槽位: 卡片 id}`，**不是**指标绑定 ——
    它只用来拼 `sources`（`qid = card:<id>`）。⛔ 别原样转进
    `generate_report(bindings=…)`：那会让取数口去指标服务找一张叫 `<card_id>`
    的指标，然后每个槽位都变成「未绑定指标」的缺口，而**不报错**。
    """

    board_id: str
    #: 这次要带进报告的那几张卡（按看板里的卡片 id）。
    card_ids: list[str] = Field(default_factory=list)
    report_id: str
    #: `{结果槽位: 卡片 id}`。"结果槽位"= 自定义结构里 `results` 声明的那些槽位。
    bindings: dict[str, str] = Field(default_factory=dict)
    period: str = ""


class ReportDeliverRequest(BaseModel):
    """「把刚生成的这份发出去」。`conversation_id` 不是给前端自由发挥的 ——
    它和 `attachment_id` 一起把读取范围钉在**调用方自己的**会话目录上。"""

    attachment_id: str
    conversation_id: str
    filename: str = ""
    title: str = ""
    run_id: str = ""
    recipients: list[str] = Field(default_factory=list)


def _range_unapplied(bound: dict, time_cols: dict) -> list[str]:
    """配了统计区间、但**没有声明时间列**的指标（区间对它们不生效）。🆕 批 3d。

    🔴 必须回给调用方：这些指标会按自己的默认口径取数，而标题写着用户指定的那一段
    —— 不说明就是"用排版说谎"。⛔ 也绝不拿别的列去套：那是改口径。
    """
    from ..report.builder import _split_metrics

    out: list[str] = []
    for value in (bound or {}).values():
        for metric in _split_metrics(str(value or "")):
            if not str(time_cols.get(metric, "") or "").strip() and metric not in out:
                out.append(metric)
    return out


def _effective_bindings(spec, req_bind: dict) -> dict:
    """请求里的绑定 + **模板槽位自己声明的指标**（与 `build_report` 同一条回落）。

    🔴 `_range_unapplied` 判的是「这一份实际会用哪些指标」——只看请求体里那份
    绑定会漏掉模板写死的指标（如 `case_trend` 每个槽位都写着 `案件数量`），
    于是文档那一行点了名、回执却说「都生效」，两边打架。
    """
    from ..report.builder import _split_metrics

    out = dict(req_bind)
    for sec in (getattr(spec, "sections", ()) or ()):
        for slot in (getattr(sec, "metrics", ()) or ()):
            key = f"{sec.heading}.{slot.label}"
            if str(out.get(key, "") or "").strip():
                continue
            declared = (_split_metrics(getattr(slot, "metric", "") or "")
                        or tuple(str(m).strip() for m
                                 in (getattr(slot, "metrics", ()) or ()) if str(m).strip()))
            if declared:
                out[key] = ",".join(declared)
    return out


class ReportPlanRequest(BaseModel):
    report_id: str
    name: str = ""
    cron: str = ""
    bindings: dict[str, str] = Field(default_factory=dict)
    recipients: list[str] = Field(default_factory=list)
    enabled: bool = True
    #: 🆕 B2：这条计划的自定义结构（空 = 按内置模板原样跑）。
    spec_override: dict | None = None
    #: 🆕 视觉档。空 = 跟随模板（⛔ 不是"不加视觉层"）。
    visual: str = ""
    #: 🆕 装帧：`None` = 跟随模板；`True`/`False` = 显式要/不要。
    cover: bool | None = None
    #: 🆕 轴 C：文件格式（`report/spec.py::REPORT_FORMATS`）。空 = 跟随模板。
    format: str = ""
    #: 🆕 批 C③：叙述口味三档（`""`/`标准`/`简明`/`详实`）。存**键**，话术在
    #: `report/narrative.py::TONES` 里只有一份。
    tone: str = ""
    #: 🆕 批 3d：统计区间（ISO 日期，含端点）。都空 = 每次按 cron 推（历史行为）；
    #: 都填 = **每次都用这一段**（同时是取数窗口，按每个指标自己的时间列下发）。
    range_start: str = ""
    range_end: str = ""
    #: 🆕 批 C②：失败 / 有缺口时给创建者发站内提醒（默认开）。
    notify_on_failure: bool = True


class ReportPlanPatch(BaseModel):
    """只改带了字段的。⚠️ 刻意**没有** `created_by`（见模块 docstring 最后一段）。"""

    report_id: str | None = None
    name: str | None = None
    cron: str | None = None
    bindings: dict[str, str] | None = None
    recipients: list[str] | None = None
    enabled: bool | None = None
    #: 🆕 B2：`null` = **恢复出厂结构**（所以判"有没有带这个字段"必须看
    #: `model_fields_set`，⛔ 不能看 `is not None`）。
    spec_override: dict | None = None
    #: 🆕 视觉档：`""` = 恢复成"跟随模板"；`null`/没带 = 不动。
    visual: str | None = None
    #: 🆕 装帧：`null` = 恢复成"跟随模板"（**所以判"发没发"必须看
    #: `model_fields_set`**）；`true`/`false` = 显式设置；没带 = 不动。
    cover: bool | None = None
    #: 🆕 轴 C：`""` = 恢复成"跟随模板"；没带 = 不动（判据 `model_fields_set`）。
    format: str | None = None
    #: 🆕 批 C③：`""` = 标准。没带 = 不动（判据同样是 `model_fields_set`）。
    tone: str | None = None
    #: 🆕 批 3d：`""` = 改回"按 cron 推"。⚠️ 两列**同进同出**（只带一头 ⇒ 400）。
    range_start: str | None = None
    range_end: str | None = None
    #: 🆕 批 C②：`false` 是有效值 ⇒ 判据必须是 `is not None`（⛔ 不是 truthy）。
    notify_on_failure: bool | None = None


# ═══════════════════════════════════════════════════════════
#  小工具（准入 + 校验）
# ═══════════════════════════════════════════════════════════

def _current_user(request: Request) -> str:
    """当前登录用户名。**唯一实现在 `routes_agent`**（空串会变成一个共享桶）。"""
    from .routes_agent import _current_user as impl

    return impl(request)


def _require_admin(request: Request) -> str:
    """空间管理员（`admin`+）。同 `routes_agent::_require_admin`（引用复用）。"""
    from .routes_agent import _require_admin as impl

    return impl(request)


def _can_read_run_file(request: Request, tenant_id: str, row: dict,
                       username: str) -> bool:
    """这份产物能不能给当前用户 —— 创建者 / 计划收件人 / 空间管理员（见端点授权表）。

    🔴 三条都**只在空间内**判：调用方（`report.store.run_file`）已经带了 `tenant_id`
    条件 ⇒ 跨空间的 id 在上面就是 `None`。这里再按租户过滤一遍只会让人误以为有两道闸。

    ⚠️ **裸邮箱收件人不参与比对**：收件人是 `a@b.com` 时他拿到的是**邮件附件**，
    没有登录身份；把它当用户名比中就是"任何人都能用自己的邮箱注册一个同名用户"。
    """
    if not username:
        return False
    if (row.get("username") or "") == username:
        return True
    from .routes_agent import _is_admin as _is_admin_impl

    try:
        if _is_admin_impl(request):
            return True
    except Exception as e:  # noqa: BLE001 —— 判不了角色 = **不给**（fail-closed）
        logger.warning(f"[report] 下载授权：角色判不出来（按无权处理）: {e}")
        return False

    plan_id = str(row.get("plan_id") or "").strip()
    if not plan_id:
        return False
    try:
        from ..report.plan_store import get_plan_store

        plan = get_plan_store(tenant_id).get(plan_id)
    except Exception as e:  # noqa: BLE001 —— 同上，fail-closed
        logger.warning(f"[report] 下载授权：计划读取失败（按无权处理）: {e}")
        return False
    if plan is None:
        return False
    for who in (plan.recipients or []):
        w = str(who or "").strip()
        if w and "@" not in w and w == username:
            return True
    return False


def _require_spec(tenant_id: str, report_id: str):
    """模板 id → 生效模板（🔴 唯一实现在 `report/spec.py::resolve_template`）。"""
    from ..report.spec import SpecError, resolve_template

    try:
        return resolve_template(tenant_id, report_id)
    except SpecError as e:
        raise HTTPException(status_code=e.status, detail=e.detail) from None


def _with_override(spec, override: dict | None):
    """基础模板 + 自定义结构 ⇒ 生效模板。不合法 ⇒ **400**（原因原样给人看）。

    🔴 404 与 400 必须分开：模板不存在是"你选的这个东西没有"，结构不合法是
    "你给的东西坏了"。混成一档，用户会去换模板而真正要改的是结构。
    """
    if not override:
        return spec
    from ..report.spec import SpecOverrideError, apply_override

    try:
        return apply_override(spec, override)
    except SpecOverrideError as e:
        raise HTTPException(status_code=400, detail=f"自定义结构不合法：{e}") from None


def _require_modules(tenant_id: str, spec) -> None:
    """报告准入：归属入口 + 模板依赖。研判模块内置数据取数能力。

    🔴 只开 investigation 时，模板的 `nl2sql` 依赖视为已满足；否则单卖研判
    连出厂报告都跑不了 —— 这不是拆分，是把报告拆死。
    """
    from ..utils.tenant_features import is_enabled, report_modules_ok

    if report_modules_ok(tenant_id, spec.requires_modules):
        return
    if not (is_enabled(tenant_id, "agent") or is_enabled(tenant_id, "investigation")):
        raise HTTPException(
            status_code=403,
            detail="智能调度 / 智能研判都没有开通，报告不可用")
    missing = [m for m in spec.requires_modules
               if m != "nl2sql" or not is_enabled(tenant_id, "investigation")
               if not is_enabled(tenant_id, m)]
    raise HTTPException(
        status_code=403,
        detail=f"报告模板《{spec.name}》依赖的模块「{'、'.join(missing)}」在本空间没有开通")


def _cron_error(cron: str) -> str:
    """5 段 cron 的**可用性**校验（语法 + 未来 7 天至少命中一次）。

    🔴 只验语法是不够的：`0 0 31 2 *` 语法完全合法，但**永远不会触发**
    —— 用户会以为计划生效了，然后等一份永远不来的周报。
    """
    from ..utils.cron import cron_match

    text = (cron or "").strip()
    if not text:
        return "cron 不能为空（例如 `0 8 * * 1` 表示每周一 08:00）"
    parts = text.split()
    if len(parts) != 5:
        return "cron 需要 5 段：分 时 日 月 周（例如 `0 8 * * 1`）"
    for part in parts:
        if not re.fullmatch(r"[\d,\-*/]+", part):
            return f"cron 里有看不懂的字段：「{part}」"
    now = _time.time()
    # 7 天 = 10080 分钟。只在保存时跑一次，成本可忽略。
    if not any(cron_match(text, _time.localtime(now + m * 60))
               for m in range(1, 7 * 24 * 60 + 1)):
        return "这个 cron 在接下来 7 天里一次都不会触发（日期/星期组合对不上？）"
    return ""


def _recipients_error(tenant_id: str, recipients: list[str]) -> str:
    """收件人：空间内**用户名** 或 裸**邮箱串**。⚠️ 判据只看有没有 `@`（与调度器一致）。"""
    from ..auth.user_store import UserStore

    for raw in recipients or []:
        who = str(raw or "").strip()
        if not who:
            continue
        if "@" in who:
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", who):
                return f"邮箱格式不对：「{who}」"
            continue
        try:
            user = UserStore().get(who)
        except Exception as e:  # noqa: BLE001 —— 判不了就拦住（⛔ 别收下一个永远收不到的收件人）
            logger.warning(f"[report] 收件人校验失败（{who}）: {e}")
            return "暂时无法校验收件人（用户表读取失败），请稍后再试"
        tenant_ids = list(getattr(user, "tenant_ids", []) or [])
        if user is None or (tenant_ids and tenant_id not in tenant_ids):
            return f"用户名「{who}」不在本空间"
    return ""


def _smtp_error(tenant_id: str, recipients: list[str]) -> str:
    """收件人里有邮箱、但本空间 SMTP 配不出来 ⇒ 拦住保存。

    🔴 一条"永远发不出去"的计划比没有计划更糟：它每期都跑、每期状态都写成功、
    收件人一封也收不到。保存时就说不清楚，好过让人等一周。
    ⚠️ 只有**裸邮箱**收件人才拦：用户名收件人走站内通知，没邮箱也照样送到铃铛。
    """
    if not any("@" in str(r or "") for r in recipients or []):
        return ""
    from ..utils.email_scheduler import get_email_scheduler

    try:
        return get_email_scheduler(tenant_id).smtp_status()
    except Exception as e:  # noqa: BLE001 —— 判不出来就放行，发送失败会回给用户看
        logger.warning(f"[report] 读取 SMTP 状态失败（按可用放行）: {e}")
        return ""


def _clean_results(raw: list[dict]) -> tuple[list[dict], str]:
    """把请求里的结果整理成 `build_report` 认的形状，返回 `(结果, 错误)`。"""
    out: list[dict] = []
    seen: set[str] = set()
    for i, item in enumerate(raw or []):
        if not isinstance(item, dict):
            return [], f"results[{i}] 必须是对象"
        columns = item.get("columns")
        rows = item.get("rows")
        if not isinstance(columns, list) or not columns:
            return [], f"results[{i}] 缺少 columns（字符串数组）"
        if not isinstance(rows, list):
            return [], f"results[{i}] 的 rows 必须是二维数组"
        qid = str(item.get("qid") or f"r{i + 1}").strip()
        if qid in seen:
            return [], f"results 里的 qid「{qid}」重复了"
        seen.add(qid)
        out.append({
            "qid": qid,
            "columns": [str(c) for c in columns],
            "rows": [list(r) if isinstance(r, (list, tuple)) else [r] for r in rows],
            "metric": str(item.get("metric") or ""),
            "sql": str(item.get("sql") or ""),
        })
    return out, ""


def _next_fire_at(cron: str) -> str:
    """cron 的**下一个触发时间**（本地时区，`YYYY-MM-DD HH:MM`）；判不出返回 `""`。

    🔴 判不出时**必须回空串**，⛔ 不许回"现在"或随便编一个时间：界面会把
    这个字符串原样显示成「下次 YYYY-MM-DD HH:MM」，编一个比不显示糟得多
    （用户会照那个时间去等报告）。

    窗口与 `_cron_error` 对齐（7 天 / 10080 分钟）：判据同源，两处不会一个说
    "能触发"、另一个说"算不出来"。停用的计划由 `_plan_dict` 直接置空。
    """
    from ..utils.cron import cron_match

    text = (cron or "").strip()
    if not text:
        return ""
    now = _time.time()
    for m in range(1, 7 * 24 * 60 + 1):
        at = _time.localtime(now + m * 60)
        try:
            if cron_match(text, at):
                return _time.strftime("%Y-%m-%d %H:%M", at)
        except Exception:  # noqa: BLE001 —— 语法坏就判不出，⛔ 别把异常带上 HTTP 面
            return ""
    return ""


def _check_visual(visual: str | None) -> str:
    """视觉档校验：`""` = 跟随模板；不认识 ⇒ 400。

    ⛔ 不静默降价成"没风格"：用户选了深红、拿到的却是深蓝，比一句报错更糟。
    """
    v = str(visual or "").strip().lower()
    if not v:
        return ""
    from ..utils.doc_theme import THEMES

    if v not in THEMES:
        raise HTTPException(
            status_code=400,
            detail=(f"不认识的视觉风格：{visual}；可用："
                    f"{'、'.join(sorted(THEMES))}（留空 = 跟随模板）"))
    return v


def _check_plan_format(fmt: str | None) -> str:
    """计划的文件格式校验：`""` = 跟随模板；不认识 ⇒ 400。

    ⛔ 不认识的值不静默当作"跟随模板"：用户以为选了 PDF，每期到手的却是 docx。
    """
    v = str(fmt or "").strip().lower()
    if not v:
        return ""
    from ..report.spec import REPORT_FORMATS

    if v not in REPORT_FORMATS:
        raise HTTPException(
            status_code=400,
            detail=(f"不支持的导出格式：{fmt}；可用："
                    f"{' / '.join(REPORT_FORMATS)}（留空 = 跟随模板）"))
    return v


def _format_conflict(spec, fmt: str, cover: bool) -> str:
    """计划格式与模板声明的版式/装帧是否冲突。空串 = 没问题。

    🔴 与 `report/scheduler.py::resolve_plan_spec` 同一条规则、同一套话术：
    保存时先拦，是为了不让人存一条"每期都失败"的计划。
    """
    if not fmt:
        return ""
    # 🔴 版式只认 docx（pdf 也不行）；装帧认 docx / pdf —— 两条**分开**判，
    # ⛔ 别用一个 `fmt in ("docx","pdf")` 早退把 pdf 的版式冲突一起放过。
    if spec.layout != "plain" and fmt != "docx":
        return (f"模板版式是 {spec.layout}，而 {fmt} 只支持通用版式（plain）"
                f"⇒ 请把格式改回 docx，或把模板版式改回 plain。")
    if cover and fmt not in ("docx", "pdf"):
        return (f"模板开了封面（装帧），而 {fmt} 没有装帧层 ⇒ "
                f"请把格式改成 docx / pdf，或在计划里显式关掉封面。")
    return ""


def _check_tone(tone: str | None) -> str:
    """叙述口味三档校验：`""`/`标准` 都归一成 `""`；不认识 ⇒ 400。

    🔴 归一必须做（`标准`→`""`）：否则库里同时躺着 `""` 与 `"标准"` 两种
    **一模一样**的东西，日后按列分组统计会凭空多出一档。
    ⛔ 不认识的值不静默当标准 —— 用户以为设了，跑出来是另一回事。
    """
    v = str(tone or "").strip()
    from ..report.narrative import TONES

    if v not in TONES:
        raise HTTPException(
            status_code=400,
            detail=(f"不认识的叙述口味：{v}；可用：标准 / 简明 / 详实（留空 = 标准）"))
    return "" if v == "标准" else v


def _plan_dict(plan, *, tenant_id: str = "", username: str = "") -> dict:
    """计划的对外形状。🆕 批 3。

    ⚠️ 2026-10-31：「文风提示词」整层下线 ⇒ 原来的 `prompt_id`/`prompt_name`/
    `prompt_drift` 不再下发（库里那两列保留不动，只是没人读）。
    """
    from ..report.bindings import display_bindings

    data = {
        "id": plan.id,
        "report_id": plan.report_id,
        "name": plan.name,
        "cron": plan.cron,
        # 🆕 批 7：**落库存 id、界面显示名字**。不做这层，计划表单的药丸就是
        # `m_7f3a…`（用户根本认不出），而落库若存名字，改个名就静默换了数。
        "bindings": (display_bindings(tenant_id, plan.bindings) if tenant_id
                     else plan.bindings),
        "recipients": plan.recipients,
        "created_by": plan.created_by,
        "enabled": plan.enabled,
        # 停用的计划**永远不跑** ⇒ 给一个"下次时间"是谎报。空串 = 界面不显示这一行。
        "next_fire_at": _next_fire_at(plan.cron) if plan.enabled else "",
        "last_fired_key": plan.last_fired_key,
        "last_run_at": plan.last_run_at,
        "last_status": plan.last_status,
        "last_error": plan.last_error,
        # 🆕 B2：`{}` = 没改过结构（前端据此显示「出厂结构」）。
        "spec_override": plan.spec_override or {},
        # 🆕 S4：**二态**的判据。`True` = 跟随模板（模板改了，下一期就跟着变）；
        # `False` = fork（本条计划钉住了自己的结构，模板怎么改都不影响它）。
        # 🔴 界面必须把这一行**显式**写出来：两种状态下"我改了模板"的后果相反，
        # 而屏幕上本来**看不出任何区别**（`spec_override` 空与非空长得一样）。
        # 🆕 批 3b：`slot_outputs` 只是**输出形式**，不改章节 ⇒ 结构仍算跟随模板。
        # 判据必须看 `sections`，⛔ 别用"覆盖非空"：那会把只配了输出的计划
        # 显示成「自定义结构」，用户会以为模板改章节不再影响它。
        "follows_template": not bool((plan.spec_override or {}).get("sections")),
        # 🆕 视觉档：`""` = 跟随模板（前端下拉据此显示「跟随模板」）。
        "visual": getattr(plan, "visual", "") or "",
        # 🆕 装帧：`null` = 跟随模板（前端下拉据此显示「跟随模板」）。
        # ⛔ 别把 `None` 折成 `False`：那会把"没表态"显示成"明确不要封面"。
        "cover": getattr(plan, "cover", None),
        # 🆕 轴 C：`""` = 跟随模板（前端下拉据此显示「跟随模板」）。
        "format": getattr(plan, "format", "") or "",
        # 🆕 批 3d：统计区间。都空 = 每次按 cron 推（界面显示「按周期推」）。
        "range_start": getattr(plan, "range_start", "") or "",
        "range_end": getattr(plan, "range_end", "") or "",
        # 🆕 批 C③：叙述口味（`""` = 标准）。老库缺列 ⇒ 空串，⛔ 别让列表 500。
        "tone": getattr(plan, "tone", "") or "",
        # 🆕 批 C②：失败时是否通知创建者（老库缺列 ⇒ **开**，与列默认值一致）。
        "notify_on_failure": bool(getattr(plan, "notify_on_failure", True)),
        "created_at": plan.created_at,
        "updated_at": plan.updated_at,
    }
    return data


# ═══════════════════════════════════════════════════════════
#  模板 / 运行记录
# ═══════════════════════════════════════════════════════════

class ReportTemplateCreate(BaseModel):
    """另存为自定义模板（S4）。"""

    #: 🆕 2026-11-01：**留空 = 从零新建一份全新模板**（用户：「希望用户都可以去建
    #: 一份全新模板」）。非空则必须是**出厂**模板的 id（⛔ 不支持从自定义再另存，
    #: 见 `template_store.create`）。从零建时 `structure` 必须自带完整章节与槽位。
    base_id: str = ""
    name: str = ""
    #: 结构差量，与计划的 `spec_override` **同形**
    #: （`{sections, title_template, format, layout}`）—— 界面把结构编辑器里
    #: 那一份原样送来即可。
    structure: dict = Field(default_factory=dict)
    #: 🆕 2026-10-31：可见范围。`""` = 按角色取默认（管理员 → `space`，其他人 → `private`）。
    #: ⛔ 非管理员明确要 `space` ⇒ **403**，不静默降级 —— 降级了用户会以为
    #: 同事也能用，而实际上只有他自己看得见。
    visibility: str = ""


class ReportTemplatePatch(BaseModel):
    """改自定义模板：三个字段独立，`null`/没带 = 不动。"""

    name: str | None = None
    structure: dict | None = None
    #: 🆕 2026-10-31：只有管理员能改；`"space"` = 提升为空间模板。
    visibility: str | None = None


def _unconfirmed_msg(unresolved: list[str]) -> str:
    """「开定时时还有指标没确认」那句人话。

    🔴 这不是"格式不对"，是**每一期都会重复引用一个解析不到的名字**：
    到点跑的时候那些槽位只会写「缺数据」，而用户在开定时的那一刻是看不出来的。
    """
    names = "、".join(unresolved[:5])
    more = f" 等 {len(unresolved)} 项" if len(unresolved) > 5 else ""
    return (f"这些指标还没确认到语义资产库：{names}{more}。"
            "定时报告每一期都会重复引用它们，只会如实写「缺数据」；"
            "先在向导里把口径确认掉（或把这些绑定去掉），再开定时。")


def _template_item(spec, tenant_id: str, *, custom: bool = False,
                   base_id: str = "", structure: dict | None = None,
                   visibility: str = "space", owner: str = "",
                   me: str = "") -> dict:
    """一个模板的对外形状（出厂 / 自定义**同一个**形状，靠 `custom` 区分）。

    🔴 `editable` 是给界面看的**判据**，⛔ 别让前端去比对 id 前缀：前缀是内部约定，
    日后改了就变成"界面上按钮还在、点了 400"。
    """
    from ..utils.tenant_features import report_modules_ok

    return {
        "id": spec.id,
        "name": spec.name,
        "description": spec.description,
        "format": spec.format,
        # 🆕 B2：结构编辑器的初始值（标题模板 + 逐章 narrative/hint）
        "title_template": spec.title_template,
        "version": spec.version,
        # 🆕 批 2：版式档（`plain` / `brief` / `official`）。界面必须把它显示出来：
        # 用户按 pdf 存的时候，得知道自己拿不到公文版式（自检期已挡，见 spec）。
        "layout": spec.layout,
        # 🆕 视觉档（模板自带的默认值；计划里留空就继承它）。
        "visual": spec.visual,
        "cover": bool(spec.cover),
        # 🆕 2026-10-31：左栏分组键（闭集，见 `spec.DOMAINS`）。自定义模板由
        # `materialize` 继承基础模板的域；从零建的为空 ⇒ 界面归「我的模板」。
        "domain": spec.domain,
        "requires_modules": list(spec.requires_modules),
        # ⚠️ 仍**列出**依赖缺的模板（灰显），⛔ 不静默隐藏：用户看不到它就不知道
        #     "为什么没有我要的那份"，只会以为平台没有这个能力。
        "modules_ready": report_modules_ok(tenant_id, spec.requires_modules),
        "periodic_default": spec.periodic_default,
        # 🆕 批 A：两遍式开关的**当前值**。界面要能把开关拨到模板现状，
        # ⛔ 不许让前端猜"默认开还是关"（猜错就是"我什么都没改，输出却变了"）。
        "enable_two_pass_narrative": bool(spec.enable_two_pass_narrative),
        # 🆕 S4：出厂模板**只读**（改写入口根本不存在，这里只是把这句话递给界面）。
        "custom": bool(custom),
        "editable": bool(custom),
        # 🆕 2026-10-31：可见范围与归属。`mine` 由**服务端**算（⛔ 界面拿用户名比）：
        # 界面用它决定"这份该进「我的模板」组"，而用户名大小写/别名归一只有后端认。
        "visibility": visibility,
        "owner": owner,
        "mine": bool(owner) and owner == (me or ""),
        "base_id": base_id,
        # 🆕 S4：自定义模板的差量原样回传。⛔ 别让结构编辑器从上面那个 `sections`
        # 反推 —— 它只带 label，会丢掉维度 / 图 / 过滤 / 时间口径，一存回去就静默改口径。
        "structure": dict(structure or {}),
        "sections": [
            {
                "heading": sec.heading,
                "metrics": [s.label for s in sec.metrics],
                # 🆕 2026-10-31（用户：「哪些属于必选的都应该标注出来」）：
                # **与 `metrics` 同序等长**的平行数组。⛔ 别改成对象数组 —— `metrics`
                # 是字符串列表这件事被结构编辑器 / 向导 / 用例一起钉着，换形状会静默断线。
                "required": [bool(s.required) for s in sec.metrics],
                # 🆕 2026-11-01：每个槽位的分组维度（与 `metrics` 同序等长）。
                # 🔴 界面要拿它判断"这条指标能不能挂到这个槽位"（`/reports/bindings/check`）；
                # 不下发 ⇒ 选择面板只能干看着，用户绑上一条跨表/SQL 型指标后才在正文里
                # 看到「⚠️ 缺数据」。⛔ 别改成对象数组 —— `metrics` 是字符串列表这件事
                # 被结构编辑器 / 向导 / 用例一起钉着（同 `required` 那条理由）。
                "dims": [list(s.dimensions) for s in sec.metrics],
                # 🆕 批 2：每个槽位**最终生效**的图配置（与 `metrics` 同序等长，空对象 =
                # 不画图）。结构编辑器用它把「跟随模板」那一档显示成真实图型 ——
                # 光看差量 `structure` 只知道"没改过"，不知道继承下来的是柱还是饼。
                # ⛔ 别改成对象数组（同 `required` / `dims` 的理由）。
                "charts": [dict(s.chart) for s in sec.metrics],
                # 🆕 批 3：每个槽位的输出形式（同序等长；空串 = 跟随/默认「表 + 图」）。
                "outputs": [str(getattr(s, "output", "") or "") for s in sec.metrics],
                "results": [s.label for s in sec.results],
                "has_chart": any(bool(s.chart) for s in (*sec.metrics, *sec.results)),
                # 🆕 B2：编辑结构时这两项要能原样带回去，否则一改章节就把
                # 「这章要不要模型写一段」和它的要求默默清掉。
                "narrative": bool(sec.narrative),
                "narrative_hint": sec.narrative_hint,
                # 🆕 2026-11-04：结构编辑器要能原样带回去，否则一改章节就把
                # 「允许画一张示意图」默默清掉（与上面 narrative 同一条理由）。
                "diagram": bool(sec.diagram),
            }
            for sec in spec.sections
        ],
    }


@router.get("/templates", dependencies=_GATE)
async def list_report_templates(request: Request):
    """可用模板（**给配置界面选模板用**）：出厂模板在前，本空间自定义的在后。"""
    me = _current_user(request)
    is_admin = _is_admin(request)
    from ..report.spec import DOMAINS, REPORTS
    from ..report.template_store import ReportTemplateStore, TemplateError, materialize

    tenant_id = get_tenant(request)
    items = [_template_item(spec, tenant_id, me=me) for spec in REPORTS.values()]

    # 🆕 2026-10-31：普通用户只看到**空间级 + 自己建的私有**；管理员看全部。
    for tpl in ReportTemplateStore(tenant_id).list(owner=me, is_admin=is_admin):
        try:
            spec = materialize(tpl)
        except TemplateError as e:
            # ⚠️ 坏掉的自定义模板**照样列出**（灰显 + 原因），⛔ 不静默隐藏 ——
            #    同"模块没开通"那条：看不到它，用户就不知道"为什么引用了它的计划
            #    每期都失败"，只会以为计划本身坏了。
            items.append({
                "id": tpl.id, "name": tpl.name, "base_id": tpl.base_id,
                "custom": True, "editable": True, "modules_ready": False,
                "structure": tpl.structure, "sections": [],
                "description": f"结构不可用：{e}", "error": str(e),
                "format": "docx", "title_template": "", "version": "",
                "layout": "plain", "visual": "", "cover": False,
                "domain": "", "requires_modules": [], "periodic_default": "",
                "visibility": tpl.visibility, "owner": tpl.created_by,
                "mine": bool(tpl.created_by) and tpl.created_by == me,
            })
            continue
        items.append(_template_item(spec, tenant_id, custom=True,
                                    base_id=tpl.base_id, structure=tpl.structure,
                                    visibility=tpl.visibility,
                                    owner=tpl.created_by, me=me))

    # 🆕 视觉风格清单：跟着模板列表一起下发（⛔ 不新开端点 —— 用户就在这一屏选）。
    from ..utils.doc_theme import THEMES

    # 🆕 2026-10-31：`domains` 是**分组顺序**的单一真源（`spec.DOMAINS`），
    # ⛔ 别让界面按"第一次出现的顺序"排 —— 注册表里插一条模板就会悄悄换组序。
    return {"templates": items,
            "domains": list(DOMAINS),
            "themes": [{"name": t.name, "label": t.label} for t in THEMES.values()]}


class BindingCheckRange(BaseModel):
    """🆕 2026-11-28：预检时带上**试跑统计区间**的两端。

    🔴 不带它，SQL 型指标的口径编译会在占位符那一步就失败（"调用方没有给"），
    于是选择面板把**填了区间就能用**的指标一直画成禁用 —— 而用户没有任何地方能给。
    `field` 不收：SQL 型指标的时间列写在语句里（同 `/metrics/sql/preview` 的理由）。
    """

    start: str = ""
    end: str = ""


class BindingCheckItem(BaseModel):
    """一条「指标 × 槽位维度」的预检。`metric` 收 id 或名字（与 `/metrics/query` 同口径）。"""

    metric: str = ""
    dimensions: list[str] = []
    #: 🆕 试跑统计区间（可空）。只对 SQL 型指标生效：表型指标的窗口由报告那条链路
    #: 按**每个指标自己的** `time_column` 下发（`builder._fetch_one`），预检这里拿不到
    #: 那一列，硬塞一个 `field` 只会造出假的"时间列不在表里"。
    time_range: BindingCheckRange | None = None


class BindingCheckRequest(BaseModel):
    items: list[BindingCheckItem] = []


@router.post("/bindings/check", dependencies=_GATE)
async def check_bindings(req: BindingCheckRequest, request: Request):
    """预检：**这条指标能不能挂到这个槽位**（不执行 SQL，只编译口径）。

    🔴 存在的理由：槽位的分组维度是模板给的，指标是用户挑的，两边**互不相识**。
    表型指标只能查自己的 `default_table` ⇒ 维度不在那张表里、SQL 型指标还要外挂
    分组、指标没有默认表 —— 这几种到取数那一刻才 400，用户只会在正文里看到
    「⚠️ 缺数据」。这里把同一份判定提前到**选择与保存之前**。

    ⛔ 不是第二条执行路径：判定复用 `build_metric_sql`（与真取数同一份），
    且**不连库、不执行**（表目录来自连接器缓存）。

    🔴 失败原因**逐条原样回**（`reason`），界面要念给用户；⛔ 不吞成一句"不可用"。
    """
    from ..utils.permissions import require_permission

    require_permission(request, "query")
    tenant_id = get_tenant(request)
    role = request.scope.get("role", "viewer")
    if len(req.items) > 500:
        raise HTTPException(status_code=400, detail="一次最多预检 500 条绑定")

    from ..api.routes_metrics import (MetricQueryRequest, TimeRange,
                                      _metric_columns_visible, _source_kind,
                                      build_metric_sql)
    from ..db.tenant_connector import get_connector
    from ..semantic.store import SemanticStore

    store = SemanticStore(tenant_id)
    store.ensure_loaded()
    by_id = {str(getattr(m, "id", "")): m for m in store.metrics}
    by_name = {(str(getattr(m, "name", "") or "").strip().lower()): m
               for m in store.metrics if (str(getattr(m, "name", "") or "").strip())}
    connector = get_connector(tenant_id)
    tables = connector.get_all_tables_info()

    results: list[dict] = []
    for item in req.items:
        raw = str(item.metric or "").strip()
        metric = by_id.get(raw) or by_name.get(raw.lower())
        if metric is None or not metric.visible_to(role) or not _metric_columns_visible(
                metric, tenant_id=tenant_id, role=role):
            results.append({"metric": raw, "ok": False,
                            "reason": "指标不存在或当前角色不可见"})
            continue
        # 🆕 2026-11-28：试跑区间只喂给 SQL 型指标（理由见 `BindingCheckItem.time_range`）。
        # `field` 对 SQL 型指标是空概念（`_sql_metric_sql` 只用 `start`/`end`），
        # 但模型要求它非空 ⇒ 给一个固定占位名，⛔ 别让这个名字进任何 SQL。
        _rng = item.time_range
        _tr = None
        if (_rng is not None and _rng.start and _rng.end
                and _source_kind(metric) == "sql"):
            _tr = TimeRange(field="window", start=_rng.start, end=_rng.end)
        try:
            build_metric_sql(
                metric,
                MetricQueryRequest(metric=raw, dimensions=list(item.dimensions or []),
                                   limit=1, time_range=_tr),
                tables,
                # 方言只影响 SQL 型指标的解析/校验，与 `/metrics/query` 同一口径。
                dialect=(connector._get_dialect_name()
                         if _source_kind(metric) == "sql" else ""))
        except HTTPException as e:
            _res = {"metric": raw, "ok": False, "reason": str(e.detail)}
            # 🔴 「要时间窗口但没给」单独标出来：界面据此**允许选择**（填了区间就能用），
            # 并把理由换成一句人能照做的话。判据是结构性的（口径里有占位符、这次没给），
            # ⛔ 不去匹配异常文案 —— 文案改一个字，这条判据就会静默失效。
            if (_tr is None and _source_kind(metric) == "sql"
                    and "{{start}}" in str(getattr(metric, "sql_text", "") or "")):
                _res["needs_window"] = True
                _res["detail"] = str(e.detail)
                _res["reason"] = "这条口径要一对起止日期：在「本次试跑区间」里填上就能挂到这个槽位。"
            results.append(_res)
            continue
        except Exception as e:                  # noqa: BLE001 —— 预检自身不许 500
            results.append({"metric": raw, "ok": False,
                            "reason": f"这条口径预检失败：{e}"})
            continue
        results.append({"metric": raw, "ok": True, "reason": ""})
    return {"results": results}


def _template_error(e) -> HTTPException:
    """`TemplateError` → 400（原因原样给人看；⛔ 不吞成一句"保存失败"）。"""
    return HTTPException(status_code=400, detail=str(e))


def _reject_builtin_template(template_id: str) -> None:
    """🔴 出厂模板只读 —— **每一条写入口都要先过这里**。

    出厂模板是代码常量（`report/spec.py::REPORTS`）：写得进去也活不过下一次发版，
    而且同名同 id 会让"改了没生效"变成常态。这里的 400 是**唯一**的误导来源阻断点。
    """
    from ..report.spec import get_report

    rid = str(template_id or "").strip()
    if get_report(rid) is not None:
        raise HTTPException(
            status_code=400,
            detail=f"「{rid}」是出厂模板，只能读。请先「另存为自定义模板」再改")


@router.post("/templates", dependencies=_GATE)
async def create_report_template(req: ReportTemplateCreate, request: Request):
    """新建自定义模板（🆕 2026-10-31 起**所有登录用户**都能建）。

    🆕 2026-11-01：`base_id=""` ⇒ **从零新建**（空底座，槽位零继承）；
    非空 ⇒ 从该出厂模板另存一份结构差量。
    派生时 `requires_modules` / `visual` / `cover` **不复制**，每读一次从出厂模板现继承
    （出厂日后修了依赖清单，自定义模板跟着走）；从零建时它们就是默认值
    （无模块依赖 / 无视觉层 / 无封面），`domain` 为空 ⇒ 界面上归「我的模板」。

    🆕 可见范围：不带 `visibility` ⇒ 管理员建的是**空间级**（与之前一致），
    其他人建的是**私有**（只有自己看得到、选得到）。
    """
    username = _current_user(request)
    is_admin = _is_admin(request)
    tenant_id = get_tenant(request)
    from ..report.template_store import ReportTemplateStore, TemplateError

    wanted = str(req.visibility or "").strip()
    if wanted and wanted not in ("space", "private"):
        raise HTTPException(status_code=400,
                            detail="可见范围只能是 space / private")
    if wanted == "space" and not is_admin:
        # 🔴 明确要"全空间可见"却做不到 ⇒ 必须拒绝。静默降成私有，用户会以为
        # 同事也能用（而实际上只有他自己看得见），直到同事说"我这儿没有"才发现。
        raise HTTPException(status_code=403,
                            detail="只有空间管理员能建全空间可见的模板；保存为个人模板不用选范围")
    visibility = wanted or ("space" if is_admin else "private")
    try:
        tpl = ReportTemplateStore(tenant_id).create(
            base_id=req.base_id, name=req.name,
            structure=req.structure, created_by=username,
            visibility=visibility)
    except TemplateError as e:
        raise _template_error(e) from None
    from ..utils.audit_log import audit

    audit(username, "另存报告模板",
          f"template={tpl.id} base={tpl.base_id} name={tpl.name} "
          f"visibility={tpl.visibility}")
    return {"id": tpl.id, "name": tpl.name, "base_id": tpl.base_id,
            "structure": tpl.structure, "custom": True, "editable": True,
            "visibility": tpl.visibility, "owner": tpl.created_by, "mine": True}


@router.put("/templates/{template_id}", dependencies=_GATE)
async def update_report_template(template_id: str, req: ReportTemplatePatch,
                                request: Request):
    """改自定义模板。出厂模板 **400**。

    🔴 改完**跟随态**的计划下一期就用新结构（模板是活的）；fork 态的计划用自己
    存的结构，不受影响 —— 这正是不把两者混成一个开关的理由。

    🆕 2026-10-31：**创建者本人**可以改自己的私有模板；别人的私有模板只有管理员能改。
    `visibility` 只有管理员能拨（`"space"` = 提升为空间模板）。
    """
    username = _current_user(request)
    is_admin = _is_admin(request)
    tenant_id = get_tenant(request)
    from ..report.template_store import ReportTemplateStore, TemplateError

    _reject_builtin_template(template_id)
    if req.name is None and req.structure is None and req.visibility is None:
        raise HTTPException(status_code=400, detail="没有要改的内容")
    current = ReportTemplateStore(tenant_id).get(template_id)
    if current is None:
        raise HTTPException(status_code=404, detail="没有这份自定义模板")
    if not is_admin and (current.created_by or "") != username:
        raise HTTPException(status_code=403,
                            detail="这是别人建的个人模板，只有他自己或空间管理员能改")
    if req.visibility is not None and not is_admin:
        raise HTTPException(status_code=403,
                            detail="只有空间管理员能改模板的可见范围")
    try:
        tpl = ReportTemplateStore(tenant_id).update(
            template_id, name=req.name, structure=req.structure,
            visibility=req.visibility)
    except TemplateError as e:
        raise _template_error(e) from None
    if tpl is None:
        raise HTTPException(status_code=404, detail="没有这份自定义模板")
    from ..utils.audit_log import audit

    audit(username, "修改报告模板",
          f"template={tpl.id} name={tpl.name} visibility={tpl.visibility}")
    return {"id": tpl.id, "name": tpl.name, "base_id": tpl.base_id,
            "structure": tpl.structure, "custom": True, "editable": True,
            "visibility": tpl.visibility, "owner": tpl.created_by,
            "mine": bool(tpl.created_by) and tpl.created_by == username,
            "updated_at": tpl.updated_at}


@router.delete("/templates/{template_id}", dependencies=_GATE)
async def delete_report_template(template_id: str, request: Request):
    """删自定义模板。出厂模板 **400**；还被计划引用 ⇒ **400 且点名**。

    🔴 不级联删计划、也不悄悄改计划的 `report_id`：那样用户只是在"清理模板列表"，
    定期报告会从下一期开始静默失败（或换成别的模板出报告）。

    🆕 2026-10-31：创建者本人可删自己的私有模板；别人的只有管理员能删。
    """
    username = _current_user(request)
    is_admin = _is_admin(request)
    tenant_id = get_tenant(request)
    from ..report.template_store import ReportTemplateStore, plans_using

    _reject_builtin_template(template_id)
    current = ReportTemplateStore(tenant_id).get(template_id)
    if current is None:
        raise HTTPException(status_code=404, detail="没有这份自定义模板")
    if not is_admin and (current.created_by or "") != username:
        raise HTTPException(status_code=403,
                            detail="这是别人建的个人模板，只有他自己或空间管理员能删")
    users = plans_using(tenant_id, template_id)
    if users:
        raise HTTPException(
            status_code=400,
            detail=f"还有 {len(users)} 条计划在用这份模板（{'、'.join(users)}）"
                   f"，请先改掉或删掉它们")
    if not ReportTemplateStore(tenant_id).delete(template_id):
        raise HTTPException(status_code=404, detail="没有这份自定义模板")
    from ..utils.audit_log import audit

    audit(username, "删除报告模板", f"template={template_id}")
    return {"deleted": template_id}



@router.get("/runs", dependencies=_GATE)
async def list_report_runs(request: Request, report_id: str = "", limit: int = 50):
    """最近的运行记录（证据链，按空间隔离）。"""
    _current_user(request)
    from ..report.store import list_runs

    n = max(1, min(int(limit or 50), _MAX_RUNS))
    return {"runs": list_runs(get_tenant(request), report_id=report_id, limit=n)}


@router.get("/runs/{run_id}", dependencies=_GATE)
async def get_report_run(run_id: str, request: Request):
    """一条运行记录的**明细**（逐槽位证据）—— 运行记录抽屉用。

    ## 🔴 按空间隔离，且不区分"不存在"与"不是你的"

    `run_id` 会出现在文档脚注、收件人的通知里，不是秘密。所以这里**恒**带
    `tenant_id` 条件（见 `report/store.py::get_run`），两边都回同一个 404 ——
    否则这个 404/403 的差异本身就是一把"这个 id 存在吗"的探针。
    """
    _current_user(request)
    from ..report.store import get_run

    row = get_run(get_tenant(request), run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="没有这条运行记录")
    return row


@router.get("/runs/{run_id}/file", dependencies=_GATE)
async def download_report_file(run_id: str, request: Request):
    """下载这条运行记录的**产物文件**（docx / pdf / pptx / html / md / png）。

    ## 授权：创建者 / 计划收件人 / 空间管理员

    🔴 `run_id` 会进文档脚注和收件人的通知里 ⇒ **它不是权限**。所以这里**不按 id 放行**：

    | 谁 | 判据 | 为什么 |
    |---|---|---|
    | 创建者 | `run.username == 当前用户` | 这份就是他让人跑的 |
    | 计划收件人 | run 的 `plan_id` → 计划的 `recipients` 含当前用户名 | 收件人本来就收到这封信（带附件），网页上看得见同一份不算放大 |
    | 空间管理员 | `_is_admin` | 空间内的审计/复核 |

    ⚠️ **裸邮箱收件人不在此列**：他们没有登录身份，拿到的是邮件附件；网页下载入口对他们
    不存在（`recipients` 里带 `@` 的项不参与比对）。

    ⛔ **不允许"任何登录用户按 run_id 可下载"** —— 那等于把一次泄露过的 id
    变成一份跨权限的数据导出（报告里有指标口径与行数）。

    ## 🔴 拒绝与不存在是**同一句 404**

    否则 404/403 的差异本身就是一把"这个 id 存在吗"的探针。只有**已授权**的人
    才会看到"这条没有归档文件"这种更具体的原因。

    ## 下载写审计

    报告是「谁在什么时候把这份数据拿走了」要能回答的东西 ⇒ 每次成功下载记一条，
    含 `run_id` / 文件名 / 文件名。写审计失败不影响下载本身（留一行 warning）。
    """
    username = _current_user(request)
    tenant_id = get_tenant(request)
    from ..report.store import run_file

    row = run_file(tenant_id, run_id)
    if row is None or not _can_read_run_file(request, tenant_id, row, username):
        # 同一个 404：见 docstring。
        raise HTTPException(status_code=404, detail="没有这条运行记录")

    att_id = row.get("attachment_id") or ""
    if not att_id:
        raise HTTPException(
            status_code=404,
            detail="这条运行记录没有归档文件（生成时归档失败，或早于本次升级的记录）")

    # 🔴 用**创建者**的作用域打开附件 store：收件人/管理员下载的是别人的文件，
    #    但授权已经在上面判过了。⛔ 用当前用户打开 —— 那样收件人永远查不到。
    from ..agent.attachments import AgentAttachmentStore

    store = AgentAttachmentStore(tenant_id, row["username"],
                                 row.get("conversation_id") or "")
    att = store.find(att_id)
    if att is None:
        raise HTTPException(status_code=404,
                            detail="这份报告的文件已不在（可能已被清理）")
    # ⚠️ `path_of` **不判存在**（它只拼路径并做成分安全校验）⇒ 这里必须自己 `exists()`，
    #    否则文件被清理任务回收后会回一个 200 + 空响应体（前端当成"下载成功、文件坏了"）。
    path = store.path_of(att_id, str(att.get("ext") or ""))
    if path is None or not path.exists():
        raise HTTPException(status_code=404,
                            detail="这份报告的文件已不在（可能已被清理）")

    filename = str(att.get("filename") or "") or f"{row.get('title') or 'report'}"
    try:
        from ..utils.audit_log import audit

        audit(username, "报告下载",
              f"run={row['id']} 文件={filename} 归属={row['username']}",
              request.client.host if request.client else "")
    except Exception as e:  # noqa: BLE001 —— 审计写不进去不能拦着用户拿文件
        logger.warning(f"[report] 下载审计写入失败: {e}")

    from fastapi.responses import FileResponse

    return FileResponse(path, filename=filename,
                        media_type=_MEDIA_TYPES.get(
                            str(att.get("ext") or "").lower(),
                            "application/octet-stream"))


@router.post("/deliver", dependencies=_GATE)
async def deliver_report_now(req: ReportDeliverRequest, request: Request):
    """把**刚生成的这一份**直接发出去（`admin`+）。

    ## 🔴 只认调用方**自己**的附件

    `attachment_id` 是随机的，但"随机"不是权限。这里用
    `AgentAttachmentStore(tenant, 当前用户, conversation_id)` 打开 store ——
    作用域在 store 里就钉死了，别人的附件在这里**查不到**（回同一个 404，
    不做"存在但不是你的"这种可探针的区分）。

    ## 🔴 逐人回结果，⛔ 不把"失败"裹成"已发送"

    `send_single` 在 SMTP 未配置时只返回一句原因（不抛异常），所以这里必须把
    每个人的结果原样回给调用方展示。旧实现只写日志 ⇒ 用户看到"成功"却收不到信。
    """
    username = _require_admin(request)
    tenant_id = get_tenant(request)
    recipients = [str(r).strip() for r in (req.recipients or []) if str(r).strip()]
    if not recipients:
        raise HTTPException(status_code=400, detail="没有收件人（先填写收件人再发送）")
    if err := _recipients_error(tenant_id, recipients):
        raise HTTPException(status_code=400, detail=err)

    from ..agent.attachments import AgentAttachmentStore

    store = AgentAttachmentStore(tenant_id, username, req.conversation_id)
    row = store.find(req.attachment_id)
    if row is None:
        raise HTTPException(status_code=404, detail="这份报告的文件已不在（可能已被清理）")
    filename = str(row.get("filename") or req.filename or "")

    from ..report.delivery import deliver

    result = {"ok": True, "attachment_id": req.attachment_id,
              "conversation_id": req.conversation_id, "filename": filename,
              "title": req.title or filename, "gaps": [], "run_id": req.run_id}
    # `send_single` 是同步阻塞（最长 10s/人）⇒ 离开事件循环，别卡住整个接口
    results = await asyncio.to_thread(
        deliver, tenant_id, name=req.title or filename, result=result, error="",
        recipients=recipients, owner=username,
        dedupe_key=f"report:manual:{req.run_id or req.attachment_id}")
    # 🔴 **必须留痕**：没有这条审计，「这次到底发给了谁」在库和日志里都查不到
    #    （2026-10-28 排查"发件箱有两条、对方没收到"时，只能靠推）。
    #    写审计失败不许影响已经发出去的信 ⇒ 吞掉异常，但要留一行 warning。
    try:
        from ..utils.audit_log import audit

        detail = "；".join(
            f"{r.get('who')}→{'成功' if r.get('ok') else '失败'}"
            f"（{r.get('channel') or '?'}）{('：' + str(r.get('reason'))) if r.get('reason') else ''}"
            for r in results)
        audit(username, "报告邮件发送",
              f"文件={filename} 收件人={','.join(recipients)} ⇒ {detail}"[:2000],
              request.client.host if request.client else "")
    except Exception as e:  # noqa: BLE001 —— 审计写不进去也不能把已发出的信判失败
        logger.warning(f"[report] 发送审计写入失败: {e}")
    return {"results": results,
            "sent": sum(1 for r in results if r.get("ok")),
            "failed": sum(1 for r in results if not r.get("ok"))}


# ═══════════════════════════════════════════════════════════
#  即时生成
# ═══════════════════════════════════════════════════════════

class ReportPreviewRequest(BaseModel):
    """「先看看这份报告长什么样」—— **不落库、不导出、不发信**。

    🔴 与 `/generate` 的差别只在这三件事上：不写 `report_runs`、不生成文件、
    不动附件。取数与组装是**同一条**路（`build_report`），否则预览与实际
    出来的报告会漂 —— 而"预览上明明有数、发出去缺数据"是最伤信任的一种。
    """

    report_id: str
    bindings: dict[str, str] = Field(default_factory=dict)
    period: str = ""
    #: 🆕 同 `/generate`：`period` 为空时按计划 cron 推上一完整周期。
    cron: str = ""
    #: 🆕 批 3d：同 `/generate` —— 统计区间既是期次也是取数窗口。
    range_start: str = ""
    range_end: str = ""
    spec_override: dict | None = None
    #: 🆕 批 4（规格 S4-1/S4-2）：连叙述一起预览。
    #: 默认 `False` = 老行为（不调模型、不写文字）；`True` = 真写一遍叙述并做
    #: **逐章数值核对** —— 那是一次真实模型调用（20~45s），所以必须由用户点。
    narrative: bool = False
    #: 🆕 批 5：每章末尾那行「数据区间」。与导出配置里那个开关**同一件事** ——
    #: 预览⛔ 不能不看这个开关：关掉之后预览还写着，发给别人的 docx 里没有。
    include_data_range: bool = True
    #: 🆕 批 C③：预览叙述也要用**这份计划**的口味。
    #: 🔴 不带这个键时，勾了「连叙述一起预览」写出来的是标准腔调，
    #: 而正式生成用的是计划上那一档 —— 两份不一样，人却是在预览上做决定的。
    #: （2026-10-31：「文风提示词」整层下线，只剩口味。）
    tone: str = ""


@router.post("/preview", dependencies=_GATE)
async def preview_report(req: ReportPreviewRequest, request: Request):
    """屏上预览：章节 → 表格（含前 N 行）+ 图（data URL）+ 缺口。

    ⚠️ 默认**不写叙述**（`narrative=None`）：那一项是一次真实模型调用
    （默认 20~45s）。预览的用途是核对**数与图**，叙述在生成时写。
    前端必须如实写这一句，⛔ 别让"预览里没有文字"被当成"生成后也没有文字"。

    🆕 `narrative=true` 时才真写一遍（与生成走**同一个** `write_narrative`，含文风层），
    并带回 `narrative_warnings`（逐章数值核对的结果）。
    🔴 三态，⛔ 别合并：`narrative_warnings = None` **= 这项检查没做**；
    `[]` = 做了、没有可疑数字；非空 = 有告警（照原文给前端逐章显示）。
    """
    import base64

    username = _current_user(request)
    tenant_id = get_tenant(request)
    spec = _with_override(_require_spec(tenant_id, req.report_id), req.spec_override)
    _require_modules(tenant_id, spec)

    # 🆕 批 3d：统计区间（非法形状当场 400；两列同进同出）。
    if err := _range_error(req.range_start, req.range_end):
        raise HTTPException(status_code=400, detail=err)
    _rng = _range_pair(req.range_start, req.range_end)
    _rng_window = _rng if (_rng[0] and _rng[1]) else None
    _rng_cols: dict = {}
    if _rng_window:
        from ..report.bindings import metric_time_columns

        _rng_cols = metric_time_columns(tenant_id)

    from ..agent.registry import ToolCtx
    from ..report.builder import build_report
    from ..report.runner import fetch_metric, render_chart_png

    write = None
    if req.narrative:
        from ..report.narrative import narrative_timeout, write_narrative

        # 🆕 批 C③：口味用**调用方带来的这一份**（计划 / 表单上的选择）。
        def write(payload):
            return write_narrative(payload, tenant_id=tenant_id, username=username,
                                   timeout=narrative_timeout(),
                                   tone=str(req.tone or ""))

    ctx = ToolCtx(tenant_id=tenant_id, username=username, conversation_id="")
    _bind = {str(k): str(v) for k, v in (req.bindings or {}).items()
             if str(v or "").strip()}
    # 🆕 BR-6：预览也要看得到「上期对比」—— 与生成走**同一条**查询与同一个签名
    # （两处各算一份 ⇒ 预览有、导出没有，而人是在预览上做决定的）。
    from ..report.bindings import binding_signature
    from ..report.store import previous_run_for_sig

    built = await build_report(
        spec,
        bindings=_bind,
        previous=previous_run_for_sig(
            tenant_id, spec.id, binding_signature(spec.id, spec.version, _bind)),
        fetch_metric=lambda metric, slot: fetch_metric(
            ctx, metric, slot, tool="report_preview"),
        # 🆕 S1：期次对象；空串 ⇒ 「未识别时间区间」（⛔ 不再是「本期」）。
        # 🆕 2026-11-04：给了计划 cron 且没填 period ⇒ 推上一完整周期（与定时链路同源）。
        # 🆕 批 3d：计划存了区间 ⇒ 期次就是那一段（⛔ 不再按 cron 推）。
        period=_period_with_cron(req.period, req.cron,
                                 req.range_start, req.range_end),
        # 🆕 批 3d：区间同时是**取数窗口**（只改标题不改取数 = 用排版说谎）。
        range_window=_rng_window,
        metric_time_cols=_rng_cols,
        # 🔴 预览**永远画图**（哪怕模板的导出格式是 md）：画不出来才如实说。
        render_chart=render_chart_png,
        narrative=write,
        preview=True,
        data_range=bool(req.include_data_range),
    )
    return {
        "title": built.title,
        "status": built.status,
        "ok_count": built.ok_count,
        "gap_count": built.gap_count,
        "gaps": list(built.gaps),
        "chart_failures": list(built.chart_failures),
        # 🆕 2026-11-04：配了统计区间、但这些指标**没声明时间列** ⇒ 区间对它们不生效。
        # 🔴 以前只有「保存计划」才回这一条；「先试一次」不回 ⇒ 屏上什么都不说，
        #    而正文照写「数据区间：X ~ Y」，用户只能以为那句 SQL 没跑（实际是跑了、
        #    跑的却是全量）。空列表 = 都生效（或压根没配区间）。
        "range_unapplied": (_range_unapplied(_effective_bindings(spec, _bind), _rng_cols)
                            if _rng_window else []),
        "report_version": spec.version,
        "sections": [dict(s) for s in built.preview],
        "images": {
            key: "data:image/png;base64," + base64.b64encode(png).decode("ascii")
            for key, png in (built.images or {}).items()
        },
        # 🆕 批 4：三项**分开**给 —— `False` 的叙述、没写成的原因、以及"核对做没做"。
        "narrative_ran": bool(req.narrative),
        "narrative_error": built.narrative_error if req.narrative else "",
        "narrative_warnings": (list(built.narrative_warnings)
                               if req.narrative else None),
        # 叙述**这次没生成**：给前端一句可直接显示的说明（⛔ 空字符串容易被忽略）。
        "narrative_note": ("叙述已一起预览；下面的告警来自逐章数值核对（只看，不拦导出）。"
                           if req.narrative else
                           "预览只核对数与图；文字叙述在生成报告时写。"),
    }


@router.post("/generate", dependencies=_GATE)
async def generate_report_now(req: ReportGenerateRequest, request: Request):
    """按模板立刻生成一份，落进**当前用户**的「定期报告」会话。

    返回体里 **`ok=false` 也可能是 HTTP 200**：`error` 是给人看的原因
    （"导出失败" / "生成了但没能归档"）。前端⛔ 别只看状态码。
    """
    username = _current_user(request)
    tenant_id = get_tenant(request)
    spec = _with_override(_require_spec(tenant_id, req.report_id), req.spec_override)
    _require_modules(tenant_id, spec)
    # 🆕 批 3d：统计区间（非法形状当场 400；两列同进同出）。
    if err := _range_error(req.range_start, req.range_end):
        raise HTTPException(status_code=400, detail=err)
    _rng = _range_pair(req.range_start, req.range_end)
    _rng_window = _rng if (_rng[0] and _rng[1]) else None
    # 🆕 2026-11-04：与预览同一条判据 —— 哪些指标不吃这个区间，回执里要说。
    _rng_cols: dict = {}
    if _rng_window:
        from ..report.bindings import metric_time_columns

        _rng_cols = metric_time_columns(tenant_id)
    # 🆕 视觉档：请求给了就用请求的，否则**跟随模板**（模板自己声明了 business）。
    import dataclasses as _dc

    # 🆕 装帧：`None` = 跟随模板（⛔ 不是"关掉"）。
    _cover = spec.cover if req.cover is None else bool(req.cover)

    # 🆕 批 5：版式/格式（导出配置弹窗）。空 = 跟随模板；给了就当场按模板自检
    # 那两条**同样的**规则拦（⛔ 别等导出层抛，那时文件已经算了一半）。
    from ..report.spec import REPORT_FORMATS, REPORT_LAYOUTS

    _fmt = str(req.format or "").strip() or spec.format
    _lay = str(req.layout or "").strip() or spec.layout
    if _fmt not in REPORT_FORMATS:
        raise HTTPException(
            status_code=400, detail=f"导出格式不支持：{_fmt}（可用：{list(REPORT_FORMATS)}）")
    if _lay not in REPORT_LAYOUTS:
        raise HTTPException(
            status_code=400, detail=f"版式不支持：{_lay}（可用：{list(REPORT_LAYOUTS)}）")
    if _lay != "plain" and _fmt != "docx":
        raise HTTPException(
            status_code=400,
            detail=f"版式 {_lay} 只支持 docx；当前格式是 {_fmt}（PDF 只能走通用版式）")
    if _cover and _fmt not in ("docx", "pdf"):
        raise HTTPException(
            status_code=400,
            detail=f"格式 {_fmt} 没有装帧层；先关掉封面或改用 docx / pdf 再导出")

    spec = _dc.replace(spec, visual=_check_visual(req.visual) or spec.visual,
                       cover=_cover, layout=_lay, format=_fmt)

    results, err = _clean_results(req.results)
    if err:
        raise HTTPException(status_code=400, detail=err)

    # 🆕 批 3：一次口味（`report/narrative.MAX_TONE_CHARS` 是唯一上限来源）。
    from ..report.narrative import MAX_TONE_CHARS

    tone = str(req.tone or "").strip()
    if len(tone) > MAX_TONE_CHARS:
        raise HTTPException(
            status_code=400, detail=f"这一次的口味要求太长（上限 {MAX_TONE_CHARS} 字）")

    from ..report.runner import MAX_SIGN_UNIT_CHARS, generate_report

    # 🆕 批 5：出具单位是**对外具名**的，取太长会撑坏公文落款那一行 ⇒ 当场拦。
    sign_off_unit = str(req.sign_off_unit or "").strip()
    if len(sign_off_unit) > MAX_SIGN_UNIT_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"出具单位太长（上限 {MAX_SIGN_UNIT_CHARS} 字）")

    out = await generate_report(
        spec, tenant_id=tenant_id, username=username,
        bindings={str(k): str(v) for k, v in (req.bindings or {}).items() if str(v or "").strip()},
        # 🆕 2026-11-04：没填期次就按计划 cron 推（空 cron ⇒ 仍「未识别」，⛔ 不猜）。
        # 🆕 批 3d：计划存了区间 ⇒ 期次就是那一段。
        period=_period_with_cron(req.period, req.cron,
                                 req.range_start, req.range_end),
        # 🆕 批 3d：区间同时是取数窗口（与预览同一条路）。
        range_window=_rng_window,
        # 🔴 与工具那条路的 `trigger="chat"` 分开：这里没有对话，
        #    事后要能答"这份是人点的还是定时跑的"。
        trigger="manual",
        results=results,
        sources={str(k): str(v) for k, v in (req.sources or {}).items() if str(v or "").strip()},
        # 运行记录上打 `+custom`（结构本身另有 `sections` 快照，见 `runner`）。
        custom=bool(req.spec_override),
        # 🔴 叙述这次模型调用要在**请求时限**内让路：这里没有工具门兜着，
        #    反代通常 60s 就断 ⇒ 宁可少一段叙述，也不要"文件已生成但用户看到 504"。
        narrative_timeout=20.0,
        tone=tone,
        # 🆕 批 5：导出配置的两个入参（默认值与历史逐字节一致）。
        sign_off_unit=sign_off_unit,
        include_data_range=bool(req.include_data_range),
        warnings_in_doc=bool(req.warnings_in_doc),
    )
    # 🆕 2026-11-04：与 `/preview` 同形（键缺了前端就只能靠猜）。
    out["range_unapplied"] = (
        _range_unapplied(_effective_bindings(
            spec, {str(k): str(v) for k, v in (req.bindings or {}).items()
                   if str(v or "").strip()}), _rng_cols) if _rng_window else [])
    return out


class ReportFreeRequest(BaseModel):
    """自由生成的目标卡（`docs/report-free-generation-design.md` §2）。

    🔴 只收**三件事**：给谁看 / 支撑什么决策 / 时间范围（+ 一句可选偏好）。
    章节与指标由规划器现场决定 —— 界面上多一个字段，就等于把"规划"这件事
    又搬回用户头上（那还不如用模板）。
    """

    audience: str = ""
    decision: str = ""
    #: `week` / `month` / `last_quarter` / `custom`（见 `report/free_plan.py::RANGES`）
    range: str = "week"
    #: 仅 `range="custom"` 时用；`YYYY-MM-DD`（含端点）。
    date_from: str = ""
    date_to: str = ""
    #: 可选偏好（「多放两张表，结论前置」）。**不落库**，只随这一次。
    prompt: str = ""
    #: 🆕 2026-11-04 参考报告：`POST /free/reference` 解析出来的**提纲**（≤6k 字）。
    #: 🔴 只借结构；上传件的原文与数字**不落库、不入知识库**。
    reference: str = ""
    #: 参考件的文件名（只用于界面上写「参考：xxx.docx」）。
    reference_name: str = ""
    #: `True` = 只回规划（界面「先看规划」那一步）；`False` = 真出件。
    preview: bool = True
    #: 🆕 用户在界面上**删过章 / 删过槽位**的那份规划（形状 = `preview` 回来的 `plan`）。
    #: 给了就**不再调规划器**，并按同一套校验重跑一遍 —— 见下面的注释。
    plan: dict | None = None


@router.post("/free", dependencies=_GATE)
async def report_free(req: ReportFreeRequest, request: Request):
    """自由生成：**不选模板**，由模型按目标卡规划章节与取数。🆕 2026-10-31。

    两步走（与界面上的两颗按钮一一对应）：

    * `preview=true` ⇒ 只回规划树（`plan`），⛔ 不取数、⛔ 不落文件、⛔ 不记账**报告**；
      ⚠️ 但**规划那一次模型调用已经花了钱**（走 agent 模块的成本口径，与叙述同一本账）。
    * `preview=false` ⇒ 复用 `generate_report()`：数字核对、证据链、归档「文件」屏
      全走既有那条路，返回体与 `/generate` 同形，另加 `plan` / `time_range`。

    🔴 `unresolved` 是**正常输出**：模型引用了清单里没有的指标 ⇒ 那些槽位被丢掉，
    界面必须把这条念给用户（⛔ 静默少两行数据，看起来就像"这周没有"）。
    """
    username = _current_user(request)
    tenant_id = get_tenant(request)
    role = request.scope.get("role", "viewer")

    from ..report.free_plan import (
        FREE_MAX_DECISION_CHARS, FREE_MAX_PROMPT_CHARS, FREE_MAX_REFERENCE_CHARS,
        FreePlanError, build_plan, build_spec, metric_dims, period_of, plan_report,
        render_catalog, visible_metrics,
    )

    decision = str(req.decision or "").strip()
    if not decision:
        raise HTTPException(status_code=400, detail="「支撑什么决策」是必填的")
    if len(decision) > FREE_MAX_DECISION_CHARS:
        raise HTTPException(
            status_code=400, detail=f"「支撑什么决策」太长了（上限 {FREE_MAX_DECISION_CHARS} 字）")
    extra = str(req.prompt or "").strip()
    if len(extra) > FREE_MAX_PROMPT_CHARS:
        raise HTTPException(
            status_code=400, detail=f"提示词太长了（上限 {FREE_MAX_PROMPT_CHARS} 字）")
    # 🔴 参考提纲是客户端送回的服务端产物，但它与模型输出同等不可信 ⇒ 这里再截一次。
    reference = str(req.reference or "").strip()[:FREE_MAX_REFERENCE_CHARS]

    try:
        period = period_of(req.range, req.date_from, req.date_to)
    except FreePlanError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None

    metrics = visible_metrics(tenant_id, role)
    if not metrics:
        raise HTTPException(
            status_code=400,
            detail="本空间还没有你能看到的指标 —— 自由生成没有可挑的口径，"
                   "先在「指标」里建一条，或改用模板")
    catalog, picked, cut_note = render_catalog(metrics)
    metrics_by_id = {str(getattr(m, "id", "")): m for m in picked}

    names = {k: str(getattr(v, "name", "") or "") for k, v in metrics_by_id.items()}
    # 🆕 维度白名单**由服务端从指标自己算**：`group_by` 写错/编造一律丢掉并回报。
    dims_by_id = {k: metric_dims(v) for k, v in metrics_by_id.items()}

    if req.plan:
        # 🆕 用户在「先看规划」之后**删过章/删过槽位**：照他改的这份出件，
        # ⛔ 不再调一次规划（那样会把刚删掉的章又加回来，且多花一次模型钱）。
        # 🔴 但**逐条重校验照跑**：客户端送来的东西与模型输出同等不可信
        # （指标 id、长度上限、槽位上限、去重 —— 一条都不省）。
        try:
            plan = build_plan(req.plan, allowed_ids=set(metrics_by_id), names=names,
                              period=period, dims_by_id=dims_by_id)
        except FreePlanError as e:
            raise HTTPException(status_code=400, detail=f"这份规划不可用：{e}") from None
        if not plan.get("sections"):
            raise HTTPException(status_code=400, detail="这份规划里一章都不剩，没法出件")
        plan["edited"] = True
    else:
        data, err = await plan_report(
            tenant_id=tenant_id, username=username,
            audience=str(req.audience or "").strip()[:40], decision=decision,
            period=period, catalog=catalog, extra=extra, reference=reference)
        if err:
            # 🔴 502 而不是 400：这不是用户填错了，是规划这一步没成（超时 / 模型乱回）。
            raise HTTPException(status_code=502, detail=f"规划没成：{err}")

        try:
            plan = build_plan(data, allowed_ids=set(metrics_by_id), names=names,
                              period=period, dims_by_id=dims_by_id)
        except FreePlanError as e:
            raise HTTPException(status_code=502, detail=f"规划没成：{e}") from None
        if cut_note:
            plan["notes"].append(cut_note)

    if req.reference_name.strip():
        plan["reference_name"] = req.reference_name.strip()[:80]

    if req.preview:
        out = {"ok": True, "plan": plan}
        # 🆕 2026-11-04：参考件里提到、本空间没有的指标会落进 `unresolved`（`metric`
        # 是那个名字而不是 id）。界面要**允许改绑** ⇒ 只在这种情况下把可选指标带上，
        # 且只带 id + 名称（⛔ 定义、⛔ 执行细节）。
        if plan.get("unresolved"):
            out["metric_options"] = [
                {"id": str(getattr(m, "id", "")), "name": str(getattr(m, "name", "") or m.id)}
                for m in picked
            ]
        return out

    spec, tr_info = build_spec(plan, metrics_by_id=metrics_by_id, period=period)
    from ..report.runner import generate_report

    out = await generate_report(
        spec, tenant_id=tenant_id, username=username, period=period,
        # 🔴 与 `schedule` / `manual` / `chat` / `board` 分开：事后要能答
        #    "这份报告是定时出的、人点模板出的、还是自由生成的"。
        trigger="free",
        custom=True,
        # 与 `/generate` 同一个理由：这里也在等一个 HTTP 请求，反代 60s 就断。
        narrative_timeout=20.0,
    )
    if isinstance(out, dict):
        out["plan"] = plan
        out["time_range"] = tr_info
    return out


@router.post("/free/reference", dependencies=_GATE)
async def report_free_reference(request: Request,
                                file: UploadFile = File(...)):
    """🆕 2026-11-04 自由生成 · 参考报告：上传一份既有报告 ⇒ **只回提纲**。

    | 做 | 不做 |
    |---|---|
    | 解析 PDF/DOCX/XLSX/PPTX 的文字（复用 `utils/doc_parser`） | ⛔ 不落库、⛔ 不进知识库/向量库 |
    | 抽「章节标题 + 每节开头一句」（≤6k 字） | ⛔ 不把全文回给前端 |
    | 如实回报识别到几章、有没有截断 | ⛔ 不解析失败就静默给空提纲 |

    🔴 上传件的**原文与数字只在这一次请求的内存里**：数字一律不采信（要按本空间
    数据重算），所以没有任何理由把它存下来 —— 存了反而要回答"谁能删、谁能看"。
    """
    from ..report.free_plan import extract_outline
    from ..utils.doc_parser import _parse_content

    raw = await file.read()
    filename = (file.filename or "reference").strip() or "reference"
    if not raw:
        raise HTTPException(status_code=400, detail="这个文件是空的")
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="参考报告不能超过 20MB")
    try:
        text = _parse_content(filename, raw)
    except Exception as e:      # noqa: BLE001 —— 解析失败要给人话，不是 500
        logger.warning("[report] 参考报告解析失败: %s (%s)", filename, e)
        raise HTTPException(
            status_code=400,
            detail=f"这份文件解析不了：{str(e)[:200]}") from None
    outline, info = extract_outline(text)
    if not outline:
        raise HTTPException(
            status_code=400,
            detail="文件里没有可读的文字（扫描版 PDF 可能没有文字层）——"
                   "请换一份，或用 Word/WPS 另存为 .docx 后重试")
    logger.info("[report] 参考报告已解析: %s（%s 字 → 提纲 %s 字 / %s 章）",
                filename, info["chars_in"], info["chars_out"], info["headings"])
    return {"ok": True, "filename": filename, "outline": outline, "info": info}


@router.post("/from-board", dependencies=_GATE)
async def report_from_board(req: ReportFromBoardRequest, request: Request):
    """🆕 BR-3：看板上的卡 ⇒ 一份正式报告（`trigger="board"`）。

    与 `/generate` 的分工（⛔ 两条别混）：

    | 入参 | 谁算的数 |
    |---|---|
    | `/generate` 的 `results` | **调用方自己算好**的（前端已经取过数） |
    | `/from-board` | **服务端按当前用户权限重算**（`curated_exec.run_card`） |

    🔴 **绝不读 `board_card_result` 缓存**：那是别人算的、按别人的权限裁的行列，
    拿它填槽位就是"界面上被裁掉的行，换台机器生成报告时全在"，而且不报错。

    槽位映射：请求显式给的 `bindings` 优先；没给的只按**同名**自动配
    （槽位 label ≡ 卡片问题，去首尾空白后逐字相等）。⛔ 不按相似度猜 ——
    猜错的图比没图更误导，且读者看不出来（既有纪律：`auto_bind_by_label` 只认同名）。
    配不上就照旧 `⚠️ 缺数据`，缺口原因在 `gaps` 里逐条给。
    """
    username = _current_user(request)
    role = request.scope.get("role", "")
    tenant_id = get_tenant(request)
    audit_ip = request.client.host if request.client else ""

    spec = _require_spec(tenant_id, req.report_id)
    _require_modules(tenant_id, spec)

    # （"模板没有结果槽位"这条拒绝在 `report/from_board.py` 里 —— 定时日报
    #  那条路同样要判，两处各判一份就迟早漂。）

    from ..utils.board_store import board_can_see, get_board_store

    board = get_board_store(tenant_id).get_board(str(req.board_id or "").strip())
    if board is None:
        raise HTTPException(status_code=404, detail="看板不存在")
    if not board_can_see(board, username, role):
        # 与 `/execute-curated` 同一句：看不见的看板，连"它有几张卡"都不该知道。
        raise HTTPException(status_code=403, detail="无权查看该看板")

    # 🆕 BR-6：映射与逐卡重算搬进了 `report/from_board.py` —— 定时日报那条路
    # 现在也用**同一份**（两条各抄一份时，漂掉的那条会悄悄不按本人权限重算）。
    from ..report.from_board import FromBoardError, generate_from_board

    try:
        return await generate_from_board(
            spec, tenant_id=tenant_id, username=username, role=role,
            board=board, card_ids=req.card_ids, bindings=req.bindings,
            period=str(req.period or "").strip(), audit_ip=audit_ip,
            source_note_prefix="来源：",
        )
    except FromBoardError as e:
        raise HTTPException(status_code=e.status, detail=e.detail)


# ═══════════════════════════════════════════════════════════
#  发信可用性（报告屏「去配置邮件」的判据）
# ═══════════════════════════════════════════════════════════

@router.get("/mail-status", dependencies=_GATE)
async def report_mail_status(request: Request):
    """本空间现在发不发得出邮件。给报告屏的「去配置邮件」做一个**先于点击**的判据。

    🔴 判据必须是 `smtp_status()` —— 它按「设置页那份 json → `.env`」**逐字段回落**。
    ⛔ 别让前端去读 `GET /email-schedule` 的 `smtp_host` 再自己判空：
    那一份只反映设置页的 json，`.env` 里配好的空间会被误报成「未配置」，
    于是把人送去改一个**不需要改**的地方（假缺口和假满分一样坏）。
    ⚠️ 读不出来 ⇒ `ready=true`：这只是**提示**，不是发送闸门（真正的闸门在
    `_smtp_error` 与 `deliver` 的逐人结果里）。判不了就说"没有缺口"，
    ⛔ 不能凭空给一个"去配置"的指路。
    """
    _current_user(request)
    from ..utils.email_scheduler import get_email_scheduler

    try:
        reason = get_email_scheduler(get_tenant(request)).smtp_status()
    except Exception as e:  # noqa: BLE001 —— 判不出来按"无缺口"（见 docstring）
        logger.warning(f"[report] 读取 SMTP 状态失败（按无缺口回报）: {e}")
        return {"ready": True, "reason": ""}
    return {"ready": not reason, "reason": reason or ""}


# ═══════════════════════════════════════════════════════════
#  叙述层（2026-10-31 起只剩两层：口味 + 平台红线）
# ═══════════════════════════════════════════════════════════
#
# 🔴 原来的「文风提示词」（`/reports/prompts`，`kind=report_narrative`）整层下线：
# 用户原话「这个口味就是文风」⇒ 口味（计划上的三档 / 向导那一句话）是**唯一**
# 那层用户措辞。库里已有的行保留不动（不删数据、不迁移），只是不再有任何入口生效。
# ⛔ 这里⛔ 不碰问数的提示词库（`/prompts`，`kind=nl2sql`）：那是另一个列表。

def _is_admin(request: Request) -> bool:
    """**判断**是不是管理员（不是门）。模板的「空间可见」等分支要用它。

    🔴 刻意**包住 `_require_admin`** 而不是另写一遍 `role in (...)`：
    角色集合只留一份实现，否则哪天抬门槛，这里会静默少抬一处。
    """
    try:
        _require_admin(request)
        return True
    except HTTPException:
        return False


@router.get("/narrative", dependencies=_GATE)
async def report_narrative_info():
    """④「平台红线」那个只读折叠块的内容。

    🔴 必须由服务端给，⛔ 别让前端写死一份：红线在 `report/narrative.py::REDLINE`，
    写死一份之后改了代码、屏上还是旧的（而屏上正是**用户学习它**的地方）。
    """
    from ..report.narrative import MAX_TONE_CHARS, REDLINE

    return {"redline": REDLINE, "max_tone_chars": MAX_TONE_CHARS}


# ═══════════════════════════════════════════════════════════
#  向导（批 4）：问卷 → 候选指标（每条当场跑）
# ═══════════════════════════════════════════════════════════
#
# 🔴 「用户从哪点进去」：报告屏「模板库」tab 的「用向导建报告」按钮 → 这 3 个端点。
# 问卷的**可选项**必须来自这里（而不是前端写死）：业务对象要按列级权限裁过，
# 粒度集合要与执行器同一份（`metric_dimensions.DIM_GRANULARITIES`）。

class WizardRequest(BaseModel):
    """问卷的 5 个答案。全部可空 —— 少答只会少给候选，⛔ 不会报错。"""

    object: str = ""        # 看哪个业务对象（表名）
    focus: str = ""         # 关心什么数（自由文本，用来在指标库里找）
    time_column: str = ""   # 时间列（空 = 不看时间）
    grain: str = ""         # @day/@week/@month/@hour4（空 = 不按时间分组）
    group_column: str = ""  # 按什么分组（空 = 不分）
    audience: str = ""      # 给谁看（只影响口吻，⛔ 不影响口径）


@router.get("/wizard/options", dependencies=_GATE)
async def wizard_options(request: Request):
    """问卷的可选项。🔴 业务对象按**列级权限**裁过 —— 看不到的表不出现在选项里。"""
    from ..report.wizard import options

    return options(get_tenant(request), request.scope.get("role", "viewer"))


@router.get("/wizard/columns", dependencies=_GATE)
async def wizard_columns(request: Request, object: str = ""):
    """某张表的列（第 3/4 题的可选项），并标出哪些是数值列。"""
    from ..report.wizard import columns

    data = columns(get_tenant(request), request.scope.get("role", "viewer"),
                   (object or "").strip())
    if data is None:
        raise HTTPException(status_code=404, detail="这张表不存在，或当前角色看不到它")
    return data


class WizardConfirmItem(BaseModel):
    """用户确认的一条候选。`metric_id` 非空 = 直接用库里那条（⛔ 不新建）。"""

    name: str = ""
    expr: str = ""
    default_table: str = ""
    time_column: str = ""
    dimensions: list[str] = []
    chart: dict = {}
    definition: str = ""
    metric_id: str = ""


class WizardConfirmRequest(BaseModel):
    """确认页的提交体：用哪份模板 + 确认了哪几条。"""

    template_id: str = "data_overview"
    items: list[WizardConfirmItem] = []


@router.post("/wizard/confirm", dependencies=_GATE)
async def wizard_confirm(req: WizardConfirmRequest, request: Request):
    """把确认的候选落成指标，并按模板**一次写好**结构（`spec_override`）与绑定。

    🔴 这一步会**写语义库**（草案变成口径）。所以：
      · 表达式先过执行器那套校验、表与列先过列级权限；
      · 同名指标**不覆盖**，直接用库里那份并在 `notes` 里说明；
      · 结构与绑定只**返回**给前端，计划仍走既有那一条写路径（`POST/PUT /reports/plans`）——
        ⛔ 这里不替用户建计划，人能先看一眼再存。
    """
    from ..report.wizard import confirm

    username = _current_user(request)
    try:
        out = confirm(get_tenant(request), username,
                      request.scope.get("role", "viewer"),
                      (req.template_id or "").strip() or "data_overview", req.items)
    except ValueError as e:                     # 含 SpecOverrideError（子类）
        raise HTTPException(status_code=400, detail=str(e))
    from ..utils.audit_log import audit

    made = [m["name"] for m in out["metrics"] if m["created"]]
    audit(username, "报告向导·确认口径",
          f"模板={out['template_id']} 确认={len(out['metrics'])} 新建={len(made)}"
          + (f"（{('、'.join(made))[:80]}）" if made else ""))
    return out


@router.post("/wizard/candidates", dependencies=_GATE)
async def wizard_candidates(req: WizardRequest, request: Request):
    """问卷答案 → 候选指标，**每条都真跑一次**（限行）。

    🔴 每条候选带 `preview`：`ok=false` 时 `reason` 是给人看的原因；
    前端⛔ 不许把"没跑通"画成空表/零值（那会让用户以为这个口径是 0）。
    """
    from ..report.wizard import propose

    username = _current_user(request)
    out = await propose(get_tenant(request), username,
                        request.scope.get("role", "viewer"), req)
    # ③ 层：受众只是"这一次的口吻"，随 `POST /reports/generate` 的 `tone` 一起发回，
    # ⛔ 不落库、⛔ 不进指标口径。
    out["suggested_tone"] = (req.audience or "").strip()
    from ..utils.audit_log import audit

    audit(username, "报告向导·生成候选",
          f"对象={req.object or '-'} 命中={out['ok_count']}/{out['total']}")
    return out


# ═══════════════════════════════════════════════════════════
#  定期计划
# ═══════════════════════════════════════════════════════════

@router.get("/plans", dependencies=_GATE)
async def list_report_plans(request: Request):
    """本空间的定期报告计划。"""
    _current_user(request)
    from ..report.plan_store import get_plan_store

    tenant_id = get_tenant(request)
    username = _current_user(request)
    return {"plans": [
        _plan_dict(p, tenant_id=tenant_id, username=username)
        for p in get_plan_store(tenant_id).list()
    ]}


@router.post("/plans", dependencies=_GATE)
async def create_report_plan(req: ReportPlanRequest, request: Request):
    """新建计划（`admin`+）。

    🔴 `created_by` 恒为**当前用户**（执行身份），⛔ 不接受请求体指定：
    否则管理员能造一条"以别人身份长期读数据"的计划。
    """
    username = _require_admin(request)
    tenant_id = get_tenant(request)
    spec = _with_override(_require_spec(tenant_id, req.report_id), req.spec_override)
    _require_modules(tenant_id, spec)

    cron = str(req.cron or spec.periodic_default or "").strip()
    if err := _cron_error(cron):
        raise HTTPException(status_code=400, detail=err)
    recipients = [str(r).strip() for r in (req.recipients or []) if str(r).strip()]
    if err := _recipients_error(tenant_id, recipients):
        raise HTTPException(status_code=400, detail=err)
    if not recipients:
        # 默认发给自己：没人被通知的定期报告 = 每周期白跑一次。
        recipients = [username]
    if err := _smtp_error(tenant_id, recipients):
        raise HTTPException(status_code=400, detail=err)
    # 🆕 批 3d：统计区间（两列同进同出；非法形状当场拦，⛔ 别等到跑出空报告）。
    if err := _range_error(req.range_start, req.range_end):
        raise HTTPException(status_code=400, detail=err)
    range_start, range_end = _range_pair(req.range_start, req.range_end)
    from ..report.plan_store import get_plan_store

    # 🆕 批 7：绑定**落 id**（名字会被改、也能被同名顶替），并留一份口径快照。
    # ⚠️ 解析不到的原样保留（计划可以先于指标存在），但**必须**回给调用方 + 写审计 ——
    #    静默保住一个错名字，正是"报告换了数、文档上看不出来"的入口。
    from ..report.bindings import resolve_bindings

    raw_bindings = {str(k): str(v) for k, v in (req.bindings or {}).items()
                    if str(v or "").strip()}
    bound, unresolved, snapshot = resolve_bindings(tenant_id, raw_bindings)
    # 🆕 批 3d：配了区间时，哪些指标没声明时间列（区间对它们不生效）—— 如实回给用户。
    range_unapplied: list[str] = []
    if range_start and range_end:
        from ..report.bindings import metric_time_columns

        range_unapplied = _range_unapplied(bound, metric_time_columns(tenant_id))
    # 🆕 批 A（PRD §10.2 的后端那一半）：**开定时**时不许带未确认的指标。
    # ⚠️ 只在 `enabled` 为真时拦：先存一条草稿计划、后补指标是完全正常的工作流，
    # 把它也拦掉等于逼人一次填完。
    if req.enabled and unresolved:
        raise HTTPException(status_code=400, detail=_unconfirmed_msg(unresolved))

    # 🆕 轴 C：格式与模板声明的版式/装帧在保存时就验（⛔ 等定时跑到导出才炸）。
    plan_format = _check_plan_format(req.format)
    if err := _format_conflict(
            spec, plan_format,
            spec.cover if req.cover is None else bool(req.cover)):
        raise HTTPException(status_code=400, detail=err)

    plan = get_plan_store(tenant_id).create(
        report_id=spec.id, cron=cron, created_by=username,
        name=str(req.name or "").strip() or spec.name,
        bindings=bound,
        recipients=recipients, enabled=bool(req.enabled),
        spec_override=req.spec_override or None,
        metric_snapshot=snapshot,
        visual=_check_visual(req.visual),
        # 🆕 装帧三态：`None` 原样落 NULL（= 跟随模板），⛔ 别折成 False。
        cover=req.cover,
        # 🆕 轴 C：文件格式（`""` = 跟随模板）。
        format=plan_format,
        # 🆕 批 3d：统计区间（都空 = 按周期推）。
        range_start=range_start, range_end=range_end,
        # 🆕 批 C③：叙述口味（键）。
        tone=_check_tone(req.tone),
        # 🆕 批 C②：失败时通知创建者。
        notify_on_failure=bool(req.notify_on_failure),
    )
    if plan is None:
        raise HTTPException(status_code=500, detail="计划保存失败（数据库不可写）")

    from ..utils.audit_log import audit
    audit(username, "新建定期报告计划",
          f"report={spec.id} cron={cron} recipients={','.join(recipients)}"
          + (f" 未解析的绑定={','.join(unresolved)}" if unresolved else ""))
    return {**_plan_dict(plan, tenant_id=tenant_id, username=username),
            "unresolved_bindings": unresolved,
            "range_unapplied": range_unapplied}


@router.put("/plans/{plan_id}", dependencies=_GATE)
async def update_report_plan(plan_id: str, req: ReportPlanPatch, request: Request):
    """改计划（`admin`+）。⛔ 改不了 `created_by`（换执行身份应当删了重建）。"""
    username = _require_admin(request)
    tenant_id = get_tenant(request)

    from ..report.plan_store import get_plan_store

    store = get_plan_store(tenant_id)
    plan = store.get(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="没有这条报告计划")

    data: dict = {}
    if req.report_id is not None:
        data["report_id"] = _require_spec(tenant_id, req.report_id).id
    if req.name is not None:
        data["name"] = str(req.name).strip()
    if req.cron is not None:
        cron = str(req.cron).strip()
        if err := _cron_error(cron):
            raise HTTPException(status_code=400, detail=err)
        data["cron"] = cron
    unresolved: list[str] = []
    if req.bindings is not None:
        from ..report.bindings import resolve_bindings

        # 🆕 批 7：同新建 —— 落 id + 口径快照。🔴 两个键必须**同进同出**：
        # 只改绑定不更新快照 ⇒ 下次运行拿旧快照比新绑定，比对的全是不相干的槽位。
        bound, unresolved, snapshot = resolve_bindings(
            tenant_id, {str(k): str(v) for k, v in req.bindings.items()
                        if str(v or "").strip()})
        data["bindings"] = bound
        data["metric_snapshot"] = snapshot
    if req.recipients is not None:
        recipients = [str(r).strip() for r in req.recipients if str(r).strip()]
        if err := _recipients_error(tenant_id, recipients):
            raise HTTPException(status_code=400, detail=err)
        recipients = recipients or [username]
        if err := _smtp_error(tenant_id, recipients):
            raise HTTPException(status_code=400, detail=err)
        data["recipients"] = recipients
    if req.enabled is not None:
        data["enabled"] = bool(req.enabled)
    # 🔴 判据必须是 `model_fields_set`：`spec_override: null` 是**恢复出厂结构**，
    #    与"这条 PATCH 没提结构"必须分开（`is not None` 会把恢复出厂静默吃掉）。
    if "spec_override" in req.model_fields_set:
        data["spec_override"] = req.spec_override or None
    # 🆕 视觉档：判据同样是 `model_fields_set` —— `""` 是"恢复跟随模板"，
    # "没提这个字段"必须保持原值。
    if "visual" in req.model_fields_set:
        data["visual"] = _check_visual(req.visual or "")
    if "cover" in req.model_fields_set:
        # 🔴 `model_fields_set`：显式发 `null` = 恢复"跟随模板"（`is not None` 会把
        # 用户点了"跟随模板"当成没改 ⇒ 保存后重开还是旧值）。
        data["cover"] = None if req.cover is None else bool(req.cover)
    # 🆕 轴 C：`""` = 跟随模板，是**标准**（与 `visual` 同一条判据：`model_fields_set`，
    # ⛔ 不能看 `is not None` —— 那会把"改回跟随模板"静默吃掉）。
    if "format" in req.model_fields_set:
        data["format"] = _check_plan_format(req.format or "")
    # 🆕 批 C③：`""` = 标准。判据 `model_fields_set` —— `null` 与"没提这个字段"
    # 必须分开（`null` 按标准处理，指的是"明确改回标准"）。
    if "tone" in req.model_fields_set:
        data["tone"] = _check_tone(req.tone)
    # 🆕 批 3d：统计区间。🔴 两列**同进同出**：只带一头 = 400（半截区间取不出数）。
    if "range_start" in req.model_fields_set or "range_end" in req.model_fields_set:
        if ("range_start" not in req.model_fields_set
                or "range_end" not in req.model_fields_set):
            raise HTTPException(status_code=400,
                                detail="统计区间要成对提交（只带了一头）。")
        if err := _range_error(req.range_start, req.range_end):
            raise HTTPException(status_code=400, detail=err)
        _a, _b = _range_pair(req.range_start, req.range_end)
        data["range_start"], data["range_end"] = _a, _b
    # 🆕 批 C②：`false` 是有效值 ⇒ 判据 `is not None`（⛔ truthy：那样关不掉）。
    if req.notify_on_failure is not None:
        data["notify_on_failure"] = bool(req.notify_on_failure)

    # 🆕 批 A：同上，但只在**这一次真的会开定时**时才查（见 `_unconfirmed_msg`）。
    # 🔴 判据刻意不写"只要计划是启用的就查"：那样老计划改个名字都会被 400 挡住，
    # 而用户完全没碰定时开关。
    will_enable = bool(data.get("enabled", plan.enabled))
    if will_enable and ("bindings" in data or "enabled" in data):
        if "bindings" in data:
            effective = data["bindings"]
        else:
            from ..report.bindings import resolve_bindings
            _bound, unresolved, _snap = resolve_bindings(
                tenant_id, plan.bindings or {})
        if unresolved:
            raise HTTPException(status_code=400, detail=_unconfirmed_msg(unresolved))

    # 🔴 校验**改完之后的组合**：只改 `report_id` 会把旧结构挂到新模板上，
    #    只改结构会挂在旧模板上 —— 分头验两半都不等于验组合。
    spec = _with_override(
        _require_spec(tenant_id, data.get("report_id") or plan.report_id),
        (data["spec_override"] if "spec_override" in data
         else (plan.spec_override or None)))
    _require_modules(tenant_id, spec)

    # 🆕 轴 C：校验**改完之后**的组合（只改格式 / 只改封面都会改变组合）。
    _eff_fmt = str(data.get("format", getattr(plan, "format", "")) or "")
    _eff_cover = data["cover"] if "cover" in data else getattr(plan, "cover", None)
    _eff_cover = spec.cover if _eff_cover is None else bool(_eff_cover)
    if err := _format_conflict(spec, _eff_fmt, _eff_cover):
        raise HTTPException(status_code=400, detail=err)

    # 🆕 批 3d：**改完之后**的区间 + 绑定 ⇒ 哪些指标没声明时间列（区间不生效）。
    range_unapplied: list[str] = []
    _eff_start = str(data.get("range_start", getattr(plan, "range_start", "")) or "")
    _eff_end = str(data.get("range_end", getattr(plan, "range_end", "")) or "")
    if _eff_start and _eff_end:
        from ..report.bindings import metric_time_columns

        _bound_eff = (data["bindings"] if "bindings" in data
                      else (plan.bindings or {}))
        range_unapplied = _range_unapplied(_bound_eff, metric_time_columns(tenant_id))

    if not store.update(plan_id, data):
        raise HTTPException(status_code=500, detail="计划保存失败（数据库不可写）")
    from ..utils.audit_log import audit
    audit(username, "修改定期报告计划",
          f"plan={plan_id} fields={','.join(sorted(data))}"
          + (f" 未解析的绑定={','.join(unresolved)}" if unresolved else ""))
    return {**_plan_dict(store.get(plan_id), tenant_id=tenant_id, username=username),
            "unresolved_bindings": unresolved,
            "range_unapplied": range_unapplied}


@router.post("/plans/{plan_id}/run", dependencies=_GATE)
async def run_report_plan_now(plan_id: str, request: Request):
    """按这条计划**立刻跑一次**（`admin`+，与计划管理同一道门）。

    与定时那条的区别都在 `report/scheduler.py::run_plan_once` 的 docstring 里
    （不发信 / 不写计划行 / 身份仍是创建者）。这里只负责三件事：

    1. **授权**：`admin`+。⛔ 不让普通成员触发 —— 报告是拿**创建者**身份读数的，
       点一下就能让"我看不到的表"变成一份文档，那是绕过列级权限的后门。
    2. **并发**：`distributed_lock` 拿不到 ⇒ 409（⛔ 不排队：两次同时跑会产出两份
       同分钟的运行记录，谁也不知道哪份是准的；定时那条也是同样的取舍）。
    3. **回执**：把 `run_id` / `ok` / `error` / `gaps` 原样回给屏。
       🔴 `ok=false` 也可能是 200（同 `/generate`）—— 前端⛔ 别只看状态码。
    """
    username = _require_admin(request)
    tenant_id = get_tenant(request)

    from ..report.plan_store import get_plan_store

    plan = get_plan_store(tenant_id).get(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="没有这条报告计划")

    from ..crawl.locks import distributed_lock
    from ..report.scheduler import run_plan_once

    async with distributed_lock(f"report:plan-run:{tenant_id}:{plan.id}",
                                timeout=0) as acquired:
        if not acquired:
            raise HTTPException(
                status_code=409,
                detail="这条计划正在跑（上一次还没结束）⇒ 这次没有重新开始，稍后再试")

        from ..utils.audit_log import audit

        audit(username, "手工执行定期报告计划",
              f"plan={plan.id} 执行身份={plan.created_by}")
        out = await run_plan_once(tenant_id, plan, narrative_timeout=20.0)

    return {
        "ok": bool(out.get("ok")), "status": out.get("status") or "failed",
        "run_id": out.get("run_id") or "",
        "title": out.get("title") or (plan.name or plan.report_id),
        "error": out.get("error") or "",
        # 槽位缺口是**正常结果**（同上：⛔ 别当失败）
        "gaps": out.get("gaps") or [],
        # 🔴 产物归档在**创建者**那里（附件按创建者作用域列）⇒ 点按钮的管理员
        #    若就是创建者，前端可以直接给「下载」；否则只能说清去哪找。
        "owner": plan.created_by,
    }


@router.delete("/plans/{plan_id}", dependencies=_GATE)
async def delete_report_plan(plan_id: str, request: Request):
    """删计划（`admin`+）。已跑出来的报告**不删**（它们在「文件」屏里，属于产物）。"""
    username = _require_admin(request)
    tenant_id = get_tenant(request)

    from ..report.plan_store import get_plan_store

    store = get_plan_store(tenant_id)
    if store.get(plan_id) is None:
        raise HTTPException(status_code=404, detail="没有这条报告计划")
    if not store.delete(plan_id):
        raise HTTPException(status_code=500, detail="计划删除失败（数据库不可写）")
    from ..utils.audit_log import audit
    audit(username, "删除定期报告计划", f"plan={plan_id}")
    return {"deleted": plan_id}
