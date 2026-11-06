"""`report_runs` 的读写入口 —— **证据链的唯一落点**（设计稿 §5）。

## 🔴 写失败是**降级**，不是失败

报告的主产物是那个文件；证据链是给审核方看的旁证。写证据链失败时
（表没建好 / 数据库抖动 / 字段超长）⛔ 不许把用户已经拿到的报告变成一次报错 ——
本模块返回 `None` 并记一条 warning，调用方据 `None` 如实说「这次没有留下运行记录」。

⚠️ 但**不许**把 `None` 当成"写成功了"：调用方的提示语里那句
「运行记录 #xxx」只在拿到 id 时才出现（`tools.py::_report_generate`）。
"""

from __future__ import annotations

import json
import logging
import uuid

logger = logging.getLogger(__name__)

#: 单份证据 JSON 的字符上限。超过就**截断并标明**（⛔ 静默截断会让证据链说谎）。
#: 正常模板（≤12 槽位）远达不到；这是防某条 SQL 被写成一万字的护栏。
MAX_SECTIONS_CHARS = 200_000

#: 🆕 批 A：审计三列（缺口 / LLM 调用 / spec 快照）各自的字符上限。
#: 🔴 超限**不切片**（切出来是非法 JSON，回读方拿到的是"记录坏了"，
#: 那与"没有记录"是两回事），而是落一个 `{"truncated": true, "note": ...}` 形状。
MAX_AUDIT_CHARS = 200_000


def record_run(*, tenant_id: str, report_id: str, report_version: str,
               trigger: str, status: str, title: str, username: str,
               sections: list, error: str = "", period=None,
               gaps=None, warnings=None, llm_calls=None,
               spec_snapshot=None, plan_id: str = "",
               binding_sig: str = "") -> str | None:
    """落一行运行记录，返回 `run_id`；写不进去返回 `None`（**降级，不抛**）。

    `period`（🆕 S1）：`report/period.Period` 或字符串。推不出来时三列落空串 ——
    ⚠️ 空串**不表示**"这一期没有时段"，它表示"平台没识别出来"，
    所以界面那句判词必须写「未识别时间区间」，⛔ 不能写「全部」。
    """
    try:
        from ..models.base import get_meta_session
        from ..models.report import ReportRun
    except Exception as e:  # noqa: BLE001 —— 建表腿没跑到也不该让报告失败
        logger.warning(f"[report] 运行记录模型不可用，本次不留证据链: {e}")
        return None

    run_id = uuid.uuid4().hex
    payload = json.dumps(sections, ensure_ascii=False, default=str)
    if len(payload) > MAX_SECTIONS_CHARS:
        # 🔴 ⛔ 别切片 JSON 文本 —— 切出来是**非法 JSON**，回读方拿到的是
        # "这条记录坏了"，而那与"没有记录"是完全不同的两件事。
        # 超限时保留形状与条数，标明证据已丢弃（并留一条日志，便于查是哪份模板）。
        logger.warning("[report] 证据 JSON %d 字符超过上限 %d，本次不落明细",
                       len(payload), MAX_SECTIONS_CHARS)
        payload = json.dumps(
            {"truncated": True,
             "note": f"证据超过 {MAX_SECTIONS_CHARS} 字符，明细已丢弃",
             "section_count": len(sections),
             "sections": []},
            ensure_ascii=False, default=str)

    from .period import as_period

    period_cols = as_period(period).to_columns()
    # 🆕 批 A：审计三块。`None` = 这条路径**不采**，`[]`/`{}` = 采了、空。
    # ⚠️ 这个区别是给它自己的：界面上「本次未记录」与「本次 0 条」是两句话。
    # 🔴 缺口与告警**存成一块**：它们进的是同一个 Tab，分两列会让"哪条是哪条"要靠时间猜。
    alerts = None
    if gaps is not None or warnings is not None:
        alerts = {"gaps": list(gaps or []), "warnings": list(warnings or [])}
    gaps_json = _capped_json(alerts, "告警与缺口记录")
    llm_calls_json = _capped_json(llm_calls, "LLM 调用记录")
    spec_snapshot_json = _capped_json(spec_snapshot, "spec 快照")
    session = None
    try:
        session = get_meta_session()
        session.add(ReportRun(
            # 🆕 S1：期次三列（空串 = 没识别出来，见 docstring）。
            **period_cols,
            id=run_id,
            tenant_id=tenant_id or "",
            report_id=report_id or "",
            report_version=report_version or "",
            trigger=trigger or "chat",
            status=status or "",
            title=(title or "")[:255],
            username=(username or "")[:128],
            sections_json=payload,
            error=(error or "")[:4000],
            gaps_json=gaps_json,
            llm_calls_json=llm_calls_json,
            spec_snapshot_json=spec_snapshot_json,
            # 🆕 BR-5：计划 id（下载授权要认"计划收件人"）。
            # 🔴 产物位置**不在这里**：证据链写在导出**之前**（正文脚注要引用 run_id），
            # 那时文件还不存在 ⇒ 由 `update_run_file()` 在归档成功后补。
            plan_id=(plan_id or "")[:32],
            # 🆕 BR-6：绑定签名（上期对比只在签名相同的一对之间做）。
            binding_sig=(binding_sig or "")[:40],
        ))
        session.commit()
        return run_id
    except Exception as e:  # noqa: BLE001 —— 见模块 docstring：降级，不抛
        try:
            if session is not None:
                session.rollback()
        except Exception:  # noqa: BLE001 —— 回滚失败也不能覆盖上面那条 warning
            pass
        logger.warning(f"[report] 运行记录写入失败（报告本身不受影响）: {e}")
        return None
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass


def update_run_file(*, tenant_id: str, run_id: str, attachment_id: str,
                    conversation_id: str) -> bool:
    """把归档好的文件位置补写到那条运行记录上；写不进去返回 `False`（**降级，不抛**）。

    ## 🔴 为什么是"补写"而不是一开始就写进 `record_run`

    证据链**必须在导出之前**落库 —— 正文脚注里那句 `report_runs#<run_id>` 得是真的
    （见 `runner.generate_report`）。而在那一刻，文件还没导出、更没归档。
    ⇒ 顺序只能是「先记 run → 导出 → 归档 → 回填位置」。

    ## 🔴 带 `tenant_id` 条件

    `run_id` 不保密（会进脚注与通知）。只按 id 写 = 任何人都能把**别人空间**那条记录
    的下载位置改掉（此后它下载到的是别人的文件）。所以 WHERE 恒为 `(tenant_id, id)`。

    ## ⚠️ 失败只是"没有下载按钮"，不是报告失败

    回填失败时报告本身是成功的、文件也在附件里（「文件」屏看得到），
    只是这条记录不知道它在哪。⛔ 不许因此把报告判成失败。
    """
    from ..models.base import get_meta_session
    from ..models.report import ReportRun

    rid = str(run_id or "").strip()
    if not rid:
        return False
    session = None
    try:
        session = get_meta_session()
        n = (session.query(ReportRun)
             .filter(ReportRun.tenant_id == (tenant_id or ""),
                     ReportRun.id == rid)
             .update({ReportRun.attachment_id: (attachment_id or "")[:32],
                      ReportRun.conversation_id: (conversation_id or "")[:64]},
                     synchronize_session=False))
        session.commit()
        return bool(n)
    except Exception as e:  # noqa: BLE001 —— 见 docstring：只是少了下载入口
        try:
            if session is not None:
                session.rollback()
        except Exception:  # noqa: BLE001
            pass
        logger.warning(f"[report] 运行记录 {run_id} 回填文件位置失败: {e}")
        return False
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass


def _gap_count_of(raw) -> tuple:
    """列表页那一列「缺口」的**三态**读数 —— ⛔ 别把"不知道"画成 0。

    * `None` ⇒ 这一版代码之前跑的（当初没有这一列）
    * `""`   ⇒ 跑了但**没采**（预览 / 失败路径）
    * JSON   ⇒ 真数；解析坏 / 超上限被截断 ⇒ `None`（"知道有记录、但读不出来"）

    返回 `(数 or None, 一句话原因)`；原因只在读不出来时非空 —— 界面据此写灰字，
    ⛔ 不写 `0`（`0` 是"这次一个缺口都没有"，与"没有记录"是两句话）。
    """
    if raw is None:
        return None, "这一版之前跑的"
    if not str(raw).strip():
        return None, "这次没采到"
    try:
        data = json.loads(raw)
    except Exception:  # noqa: BLE001 —— 坏 JSON 如实报"读不出来"，⛔ 不吞成 0
        return None, "记录无法解析"
    if not isinstance(data, dict):
        return None, "记录无法解析"
    if data.get("truncated"):
        return None, "明细超上限未保存"
    gaps = data.get("gaps")
    return (len(gaps) if isinstance(gaps, list) else 0), ""


def list_runs(tenant_id: str, *, report_id: str = "", limit: int = 50) -> list[dict]:
    """最近的运行记录（**按空间隔离**，租户条件写在查询里而不是调用方）。"""
    try:
        from ..models.base import get_meta_session
        from ..models.report import ReportRun
    except Exception:  # noqa: BLE001
        return []
    session = None
    try:
        session = get_meta_session()
        q = session.query(ReportRun).filter(ReportRun.tenant_id == (tenant_id or ""))
        if report_id:
            q = q.filter(ReportRun.report_id == report_id)
        rows = q.order_by(ReportRun.created_at.desc()).limit(max(1, int(limit))).all()
        out = []
        for r in rows:
            # 🆕 批 C：这一条有几个缺口。数从 `gaps_json` 现算（⛔ 不为它在列表里
            # 再查一次库），三态见 `_gap_count_of`。⚠️ 前端**没存耗时**：这张表
            # 没有"开始/结束"时间，⛔ 别用 `created_at` 反推一段不存在的时长。
            gap_count, gap_note = _gap_count_of(getattr(r, "gaps_json", None))
            out.append({
            "id": r.id,
            "report_id": r.report_id,
            "report_version": r.report_version,
            "trigger": r.trigger,
            "status": r.status,
            "title": r.title,
            "username": r.username,
            # 🆕 S1：期次。`period_text` 由 `Period.text()` 统一措辞 ——
            # ⛔ 别在这里另写一句「未识别」，两处文案漂了会让屏上与正文对不上。
            "period_label": r.period_label or "",
            "period_start": r.period_start or "",
            "period_end": r.period_end or "",
            "period_text": _period_text(r),
            "error": r.error or "",
            "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            # 🆕 BR-5：这一条有没有可下载的产物（列表页据此决定出不出「下载」）。
            # 🔴 与 `get_run` 同一条口径：只给**布尔**，⛔ 不下发 `attachment_id`。
            "has_file": bool(getattr(r, "attachment_id", "")),
            # 🆕 批 C：「缺口」列。`None` = **不知道**（旧记录 / 没采 / 读不出来），
            # `0` = 这次一个缺口都没有。两者界面上是两句话，⛔ 不许合成一个 0。
            "gap_count": gap_count,
            "gap_note": gap_note,
            })
        return out
    except Exception as e:  # noqa: BLE001 —— 读面失败 = "没有记录"，不抛
        logger.warning(f"[report] 运行记录读取失败: {e}")
        return []
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass


def _capped_json(value, what: str) -> str | None:
    """审计块 → JSON 文本；超限 → **形状保留、明细丢弃**并留一条日志。

    `None` 原样返回：调用方传 `None` 的语义是"这条路径不采"，⛔ 别把它变成 `"null"`。
    """
    if value is None:
        return None
    payload = json.dumps(value, ensure_ascii=False, default=str)
    if len(payload) > MAX_AUDIT_CHARS:
        count = len(value) if isinstance(value, (list, tuple, dict)) else 0
        logger.warning("[report] %s %d 字符超过上限 %d，本次不落明细",
                       what, len(payload), MAX_AUDIT_CHARS)
        return json.dumps({"truncated": True,
                           "note": f"{what}超过 {MAX_AUDIT_CHARS} 字符，明细已丢弃",
                           "count": count}, ensure_ascii=False)
    return payload


def _load_audit_col(raw, what: str) -> tuple:
    """`(值, 是否被截断, 错误原因)` —— 🔴 三态必须分清：

    * `raw is None` ⇒ **这一版之前跑的**，当初就没有这一块 ⇒ 原因写「当初没有记录」；
    * 坏 JSON ⇒ 「无法解析」；
    * `truncated` ⇒ 值可能是空壳，`truncated=True` 让界面写"明细未保存"。
    ⛔ 三种都不许渲染成"0 条"。
    """
    if raw is None or raw == "":
        return None, False, f"本次运行没有保存{what}（早于审计落库的那一版）"
    try:
        data = json.loads(raw)
    except Exception as e:  # noqa: BLE001 —— 坏 JSON 如实上报，⛔ 不吞成空
        logger.warning(f"[report] 运行记录的{what}无法解析: {e}")
        return None, False, f"{what}无法解析（可能已损坏）"
    if isinstance(data, dict) and data.get("truncated"):
        return None, True, str(data.get("note") or f"{what}超过上限，明细未保存")
    return data, False, ""


def _period_of(row: dict):
    from .period import Period

    return Period(label=row.get("period_label") or "",
                  start=row.get("period_start") or "",
                  end=row.get("period_end") or "")


def _period_text(row) -> str:
    """运行记录上的期次那句话 —— 🔴 与正文**同一个** `Period.text()`。

    各写一遍的失效形状是屏上写「未识别时间区间」、正文写「（空白）」，
    而两处都"没错"。老行（S1 之前）三列都是空串 ⇒ 这里也如实说未识别。
    """
    from .period import Period

    return Period(label=row.period_label or "", start=row.period_start or "",
                  end=row.period_end or "").text()


def get_run(tenant_id: str, run_id: str) -> dict | None:
    """一条运行记录的**明细**（含逐槽位证据 `sections`）。读不到返回 `None`。

    ## 🔴 `tenant_id` 条件不是"顺手加的"

    `run_id` 不是秘密（它会出现在文档脚注、收件人的通知里）。按 id 直读却不带空间条件
    ⇒ 一条只读端点就成了**跨空间的旁路**（别人拿自己的 token 就能读到你的报告证据，
    里面有指标名、口径 SQL、行数）。所以这里的 WHERE 恒为 `(tenant_id, id)`，
    查不到就说"没有这条记录"，⛔ 不区分"不存在"与"不是你的"。

    ## 证据解析：坏 JSON ≠ 没有证据

    `sections_json` 可能是超限时写下的 `{"truncated": true, ...}`，也可能是历史脏数据。
    两种都如实回给界面（`sections_truncated` / `sections_error`），
    ⛔ 不许把"读不出来"返回成空数组 —— 那会让抽屉说"这次每个槽位都成功了"。
    """
    row = _get_run_row(tenant_id, run_id)
    if row is None:
        return None
    out = {
        "id": row["id"],
        "report_id": row["report_id"],
        "report_version": row["report_version"],
        "trigger": row["trigger"],
        "status": row["status"],
        "title": row["title"],
        "username": row["username"],
        "error": row["error"],
        "created_at": row["created_at"],
        "sections": [],
        "sections_truncated": False,
        "sections_error": "",
        # 🆕 S1：概览卡片直接显示这两句（⛔ 别再让前端拼「未识别」—— 措辞只有一个源）。
        "period_label": row.get("period_label") or "",
        "period_start": row.get("period_start") or "",
        "period_end": row.get("period_end") or "",
        "period_text": _period_of(row).text(),
        # 🆕 批 6：这条是哪个计划跑出来的（空 = 人点的/来自看板）。
        # ⚠️ 只给 id：计划名可能改过，界面上必须显示**当时的**那个 id 而不是现在的名字。
        "plan_id": row.get("plan_id") or "",
        # 🆕 BR-5：这一条有没有可下载的产物。
        # 🔴 只给**布尔**，不下发 `attachment_id` —— 客户端不需要它（下载走 run_id），
        # 给了反倒多一条"把别人的附件 id 塞进 /deliver"的路子要防。
        "has_file": bool(row.get("attachment_id")),
    }
    # 🆕 批 A：审计三块。逐块解析、逐块如实报 —— 一块坏了⛔ 不许连累另外两块。
    alerts, out["alerts_truncated"], out["alerts_error"] = _load_audit_col(
        row.get("gaps_json"), "告警与缺口记录")
    # ⛔ 读不出来时 `gaps` 给空列表是**界面的事**（它另有 `alerts_error` 要说），
    # 这里只保证形状是列表 —— 让前端 `for` 一个 `None` 直接白屏更糟。
    out["gaps"] = list(alerts.get("gaps") or []) if isinstance(alerts, dict) else []
    out["warnings"] = list(alerts.get("warnings") or []) if isinstance(alerts, dict) else []
    for key, label in (("llm_calls", "LLM 调用记录"), ("spec_snapshot", "spec 快照")):
        value, truncated, err = _load_audit_col(row.get(key + "_json"), label)
        out[key] = value if value is not None else ({} if key == "spec_snapshot" else [])
        out[key + "_truncated"] = truncated
        out[key + "_error"] = err

    raw = row["sections_json"] or ""
    if not raw:
        return out
    try:
        data = json.loads(raw)
    except Exception as e:  # noqa: BLE001 —— 坏 JSON 如实上报，⛔ 不吞成空
        logger.warning(f"[report] 运行记录 {run_id} 的证据 JSON 无法解析: {e}")
        out["sections_error"] = "证据内容无法解析（可能已损坏）"
        return out
    if isinstance(data, dict) and data.get("truncated"):
        out["sections_truncated"] = True
        out["sections_error"] = str(data.get("note") or "证据超过上限，明细未保存")
        out["sections"] = list(data.get("sections") or [])
    elif isinstance(data, list):
        out["sections"] = data
    else:
        out["sections_error"] = "证据内容形状不认识"
    return out


def run_file(tenant_id: str, run_id: str) -> dict | None:
    """下载端点要的那一小撮：**谁跑的** / 文件在哪 / 哪个计划 —— 查不到返回 `None`。

    🔴 单独一个函数，⛔ 不把这三个字段塞进 `get_run()`：那个形状是**给界面**的，
    而 `attachment_id` / `conversation_id` 是**服务端的定位信息**，界面用不上；
    下发了就多一条"把别人的附件 id 塞进 `/deliver`"的路子要防。
    """
    row = _get_run_row(tenant_id, run_id)
    if row is None:
        return None
    return {
        "id": row["id"],
        "title": row["title"],
        "username": row["username"],
        "attachment_id": row.get("attachment_id") or "",
        "conversation_id": row.get("conversation_id") or "",
        "plan_id": row.get("plan_id") or "",
    }


def _get_run_row(tenant_id: str, run_id: str) -> dict | None:
    try:
        from ..models.base import get_meta_session
        from ..models.report import ReportRun
    except Exception:  # noqa: BLE001
        return None
    session = None
    try:
        session = get_meta_session()
        r = (session.query(ReportRun)
             .filter(ReportRun.tenant_id == (tenant_id or ""),
                     ReportRun.id == str(run_id or ""))
             .first())
        if r is None:
            return None
        return {
            "id": r.id,
            "report_id": r.report_id,
            "report_version": r.report_version,
            "trigger": r.trigger,
            "status": r.status,
            "title": r.title,
            "username": r.username,
            "error": r.error or "",
            "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            "sections_json": r.sections_json or "",
            # 🆕 S1：期次（概览卡片要显示"这一期覆盖哪段"）。
            "period_label": getattr(r, "period_label", "") or "",
            "period_start": getattr(r, "period_start", "") or "",
            "period_end": getattr(r, "period_end", "") or "",
            # 🆕 批 A：审计三列。`None`（列在、值是 NULL）与 `""`（跑了没采到）
            # 必须能分辨 ⇒ ⛔ 不用 `or ""` 把它们抹平。
            "gaps_json": getattr(r, "gaps_json", None),
            "llm_calls_json": getattr(r, "llm_calls_json", None),
            "spec_snapshot_json": getattr(r, "spec_snapshot_json", None),
            # 🆕 BR-5：产物位置与计划归属（下载端点要读；`get_run` 只往外露 `has_file`）。
            "attachment_id": getattr(r, "attachment_id", "") or "",
            "conversation_id": getattr(r, "conversation_id", "") or "",
            "plan_id": getattr(r, "plan_id", "") or "",
        }
    except Exception as e:  # noqa: BLE001 —— 读面失败 = 查不到，不抛
        logger.warning(f"[report] 运行记录明细读取失败: {e}")
        return None
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass


def previous_run_for_sig(tenant_id: str, report_id: str,
                         binding_sig: str) -> dict | None:
    """同一绑定签名的**上一次**运行（BR-6「上期对比」的数据源）。

    返回 `{"run_id", "created_at", "period_label", "values": {槽位键: {...}}}`；
    找不到返回 `None`（**降级，不抛**）。

    ## 三条判定

    - 🔴 **空签名直接 `None`**：这一列之前的历史行都是 `''`，拿空签名去查会把
      "任意一份旧报告"当成上期 —— 两份不同模板的数被并排摆出来，而屏上看着正常。
    - 只认 `ok` / `partial`：`failed` 那份可能一个数都没有，拿它当基线只会得到
      "上期全是缺口"的噪音。
    - ⛔ 不比"本期自己"：调用发生在本次 `record_run` **之前**（生成路径），
      所以天然不会撞上自己；预览路径根本不落库。
    """
    from ..models.base import get_meta_session
    from ..models.report import ReportRun
    from .spec import slot_key

    sig = str(binding_sig or "").strip()
    if not sig:
        return None
    session = None
    try:
        session = get_meta_session()
        row = (session.query(ReportRun)
               .filter(ReportRun.tenant_id == (tenant_id or ""),
                       ReportRun.report_id == (report_id or ""),
                       ReportRun.binding_sig == sig,
                       ReportRun.status.in_(("ok", "partial")))
               .order_by(ReportRun.created_at.desc())
               .first())
        if row is None:
            return None
        raw = getattr(row, "sections_json", None) or ""
        data = json.loads(raw) if raw else None
        # 🔴 两种形状都收：`record_run` 落的是**裸数组**（`sections=list(...)`），
        # 而 `BuildResult.evidence()` 是 `{"sections": [...]}`；截断态是
        # `{"truncated": true, ...}`。只认一种 ⇒ 要么永远配不上（静默"没有上期"），
        # 要么把截断证据当成完整证据去比。
        if isinstance(data, list):
            secs = data
        elif isinstance(data, dict) and not data.get("truncated"):
            secs = data.get("sections") or []
        else:
            return None
        values: dict[str, dict] = {}
        for sec in secs:
            heading = str((sec or {}).get("heading") or "")
            for sl in (sec or {}).get("slots") or []:
                sl = sl or {}
                label = str(sl.get("label") or "")
                vals = sl.get("values")
                if not label or not isinstance(vals, dict) or not vals:
                    continue
                values[slot_key(heading, label)] = {
                    "values": vals,
                    "run_id": getattr(row, "id", "") or "",
                    "period": getattr(row, "period_label", "") or "",
                }
        if not values:
            return None
        return {"run_id": getattr(row, "id", "") or "",
                "created_at": str(getattr(row, "created_at", "") or ""),
                "period_label": getattr(row, "period_label", "") or "",
                "values": values}
    except Exception as e:  # noqa: BLE001 —— 上期对比是"额外提示"，⛔ 不拖垮本次报告
        logger.warning(f"[report] 上期对比查询失败（本次照常出报告）: {e}")
        return None
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
