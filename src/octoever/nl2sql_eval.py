"""NL2SQL 效果评估 —— 评估集 / 回放 / 结果集比对 / 报告。

## 判据（2026-10-22 拍板）

**「这条 SQL 是对的」= 结果集一致 + 人工抽验**：

1. **结果集一致**：两侧都执行，按**行多重集**比较（顺序无关、重复行计数）。
   值先归一化（数字 → 数值、日期 → ISO、bytes → bytes、字符串 strip）。
   列名一致**单独报**（`cols_match`）：换了别名对业务等价、对下游拼表不等价，
   两个结论不能合成一个数。
2. **人工抽验**：`nl2sql_eval_items.rating`（`''` = 未评），只存人的判断，⛔ 不据此算胜负。

⚠️ **标准 SQL 自己跑不通的条目不算错**：`expected_ok=False` 的条目**不进正确率分母**
（分母是"标准答案可判定"的条目），否则测的是标准答案而不是模型。

## 口径纪律

- 正确率 = `result_match=True / (expected_ok=True 且两侧都未截断)`。
- `cols_match` 单独一个比率，⛔ 别和正确率加权成一个"综合分"。
- 截断（`truncated`）的条目判 `None`（无法判定），⛔ 别当 False —— 那会让长结果集的
  用例永远"答错"，而实际只是比较窗口不够。

## 与线上流量的关系

回放**不写**查询历史 / 对话 / 审计（`record=False`），**不读不写**语义缓存、
**不做** few-shot 自动入库（`eval_mode=True`）。后三条是评测可比性的前提：
否则第二遍会被第一遍"教"过，指标变化来源说不清。设计见 `api/pipeline.py`
的 `eval_mode` 参数说明。

## 评估集从哪里来：流量是**候选**，不是答案

流量里**没有问题对应的标准 SQL**，只有"当时生成的那条"。拿它当标准答案等于
"用被测物定义正确答案"，永远 100%。所以历史对话**只能进标注队列**：
人看过、确认/改写之后才写成 `cases`（见下面的「标注队列」一节）。
冷启动同理，只从**人工策展的 few-shot 示例**（`curated` 标签）导入。
"""

from __future__ import annotations

import logging
import re
import uuid
from collections import Counter
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from .config import settings

logger = logging.getLogger(__name__)

STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"

RATING_VALUES = {"", "good", "fair", "bad"}


# ============================================================
#  结果集比对
# ============================================================

def _norm_value(v: Any) -> Any:
    """把驱动返回的值归一成可哈希、可比较的形状。

    只做"同一个业务值在不同驱动/类型下必须相等"的归一，**不做宽松匹配**
    （⛔ 不把 "1" 和 1 当相等 —— 类型错位本身就是一种错）。
    """
    if v is None:
        return None
    if isinstance(v, bool):
        return ("bool", v)
    if isinstance(v, (int, float, Decimal)):
        f = float(v)
        # 1 / 1.0 / Decimal('1.00') 必须相等；小数按 6 位收敛浮点噪声。
        return ("num", int(f) if f.is_integer() else round(f, 6))
    if isinstance(v, datetime):
        # 午夜 datetime 与 date 视为同一业务值（MySQL DATE 列可能回 datetime）。
        if v.time() == time(0, 0):
            return ("date", v.date().isoformat())
        return ("dt", v.isoformat())
    if isinstance(v, date):
        return ("date", v.isoformat())
    if isinstance(v, (bytes, bytearray)):
        return ("bytes", bytes(v))
    if isinstance(v, str):
        return ("str", v.strip())
    return ("other", str(v))


def _norm_row(row: Any) -> tuple:
    return tuple(_norm_value(v) for v in row)


def _col_keys(cols: list[str]) -> list[str]:
    return [str(c or "").strip().lower() for c in cols]


def compare_results(got_cols: list[str], got_rows: list[Any],
                    exp_cols: list[str], exp_rows: list[Any]) -> dict[str, Any]:
    """比较两侧结果。返回 `{result_match, cols_match, detail}`。

    - `result_match`：行多重集完全一致（列按名字重排后比较）。
    - `cols_match`：列名集合与顺序都一致。**列名顺序不同不直接判错**：
      按名字映射后仍比结果集。
    - 列数不同 ⇒ 结果集必然不同（`result_match=False`），无需比较行。
    """
    got_names, exp_names = _col_keys(got_cols), _col_keys(exp_cols)
    cols_match = got_names == exp_names

    if len(got_cols) != len(exp_cols):
        return {
            "result_match": False,
            "cols_match": False,
            "detail": f"列数 {len(got_cols)}/{len(exp_cols)} · 行 {len(got_rows)}/{len(exp_rows)}",
        }

    # 列名集合相同但顺序不同 ⇒ 按名字把生成侧重排到标准侧顺序。
    remap = list(range(len(got_cols)))
    if not cols_match and sorted(got_names) == sorted(exp_names):
        try:
            remap = [got_names.index(name) for name in exp_names]
        except ValueError:  # 重复列名且对不上 ⇒ 退回按位置比
            remap = list(range(len(got_cols)))
    elif not cols_match:
        # 列名不同、集合也不同（例如换了别名）⇒ 按位置比，cols_match 已记 False。
        remap = list(range(len(got_cols)))

    got_counter = Counter(_norm_row(tuple(r[i] for i in remap)) for r in got_rows)
    exp_counter = Counter(_norm_row(r) for r in exp_rows)
    result_match = got_counter == exp_counter

    detail = f"行 {len(got_rows)}/{len(exp_rows)} · 列 {len(got_cols)}/{len(exp_cols)}"
    if not result_match:
        missing = sum((exp_counter - got_counter).values())
        extra = sum((got_counter - exp_counter).values())
        parts = []
        if missing:
            parts.append(f"缺 {missing} 行")
        if extra:
            parts.append(f"多 {extra} 行")
        # 行数相同但值不同（改写）时 missing/extra 都 >0，文案仍然成立。
        detail += " · " + ("、".join(parts) if parts else "行内容不一致")
    return {"result_match": result_match, "cols_match": cols_match, "detail": detail}


def compare_relaxed(got_cols: list[str], got_rows: list[Any],
                    exp_cols: list[str], exp_rows: list[Any]) -> bool:
    """**宽松**判据：值答对了，只是多给了展示列 —— 算对。

    ⚠️ 它与严格判据 **并列上报**，⛔ 不替换 `compare_results`：严格口径是历史批次
    的可比基线，换掉就再也接不上。两档一起看才能分清「答错」与「答对了但形状不同」。

    判对的充要条件：标准结果集的**每一列**都能配到一个**不同**的生成列，两者取值
    多重集相等，且按这组映射投影后，**行多重集逐行对齐**地与标准结果相等。
    生成侧多出来的列（枚举解码名、编码/ID 列）不计。

    🔴 **必须逐行对齐**：只比「每一列各自的多重集」会把行错位判成对
    （`[1|5, 2|3]` 与 `[1|3, 2|5]` 每一列都对得上，但两张表不是一回事）。
    🔴 少列一律判错（不是"多出展示列"），列数方向是**单向**的。
    """
    if len(exp_cols) == 0 or not exp_rows:
        return got_rows == exp_rows
    # 标准列数给回溯定上界：正常评测用例是 1~4 列，多到离谱说明不是这个判据该管的事。
    if len(exp_cols) > 8 or not got_rows or len(got_cols) < len(exp_cols):
        return False

    need = Counter(_norm_row(r) for r in exp_rows)
    want_cols = [Counter(_norm_value(r[j]) for r in exp_rows) for j in range(len(exp_cols))]
    # 每个标准列的同值候选生成列（列内多重集完全相等才算候选）
    have_cols = [Counter(_norm_value(r[j]) for r in got_rows) for j in range(len(got_cols))]
    cands = [[k for k, hc in enumerate(have_cols) if hc == wc] for wc in want_cols]
    if any(not c for c in cands):
        return False

    def _dfs(j: int, used: frozenset[int], chosen: list[int]) -> bool:
        if j == len(want_cols):
            proj = Counter(tuple(_norm_value(r[k]) for k in chosen) for r in got_rows)
            return proj == need
        for k in cands[j]:
            if k in used:
                continue
            if _dfs(j + 1, used | {k}, chosen + [k]):
                return True
        return False

    return _dfs(0, frozenset(), [])


# ============================================================
#  存储
# ============================================================

def _session():
    from .models.base import get_meta_session
    return get_meta_session()


def _rid() -> str:
    return uuid.uuid4().hex


def new_run_id() -> str:
    """预生成批次 id。

    🔴 界面上点「跑一批」时整批要跑分钟级，接口必须**立即**返回一个 id 供前端去
    轮询/认领；让前端"轮询列表看新冒出来的那个"在并发时会认错批次。
    """
    return _rid()


def _now() -> datetime:
    return datetime.now()


def _set_dict(row) -> dict[str, Any]:
    return {
        "id": row.id, "tenant_id": row.tenant_id, "name": row.name, "note": row.note,
        "datasource_id": row.datasource_id, "db_name": row.db_name,
        "db_names": row.db_names or [], "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else "",
    }


def _case_dict(row) -> dict[str, Any]:
    return {
        "id": row.id, "set_id": row.set_id, "seq": row.seq,
        "question": row.question, "expected_sql": row.expected_sql, "note": row.note,
        "created_at": row.created_at.isoformat() if row.created_at else "",
    }


def _run_dict(row, *, with_summary: bool = True) -> dict[str, Any]:
    d = {
        "id": row.id, "tenant_id": row.tenant_id, "set_id": row.set_id,
        "username": row.username, "label": row.label, "status": row.status,
        "total_items": row.total_items, "done_items": row.done_items,
        "error": row.error,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "finished_at": row.finished_at.isoformat() if row.finished_at else "",
    }
    if with_summary:
        d["summary"] = row.summary or {}
        d["config_snapshot"] = row.config_snapshot or {}
    return d


def _item_dict(row) -> dict[str, Any]:
    return {
        "id": row.id, "run_id": row.run_id, "case_id": row.case_id, "seq": row.seq,
        "question": row.question, "expected_sql": row.expected_sql, "sql": row.sql,
        "validation_errors": row.validation_errors or [],
        "exec_ok": row.exec_ok, "row_count": row.row_count,
        "truncated": bool(row.truncated), "from_cache": bool(row.from_cache),
        "expected_ok": row.expected_ok, "expected_row_count": row.expected_row_count,
        "result_match": row.result_match, "cols_match": row.cols_match,
        # 宽松判据（多出展示列算对）：与 `result_match` 并列，界面两档一起显示。
        "relaxed_match": row.relaxed_match,
        "metric_hit": row.metric_hit, "metric_first": row.metric_first,
        # 归因（O-13）：NULL = 旧批次 / 没归因；界面按「有值才显示徽标」处理。
        "cause": row.cause or "", "cause_detail": row.cause_detail or "",
        "semantic_terms": row.semantic_terms,
        "match_detail": row.match_detail, "confidence": row.confidence,
        "usage": row.usage or {}, "elapsed_ms": row.elapsed_ms, "error": row.error,
        "rating": row.rating, "rated_by": row.rated_by,
        "rated_at": row.rated_at.isoformat() if row.rated_at else "",
        "outcome": "match" if row.result_match is True else
                   "mismatch" if row.result_match is False else "unknown",
    }


def create_set(name: str, tenant_id: str = "default", *, note: str = "",
               datasource_id: str | None = None, db_name: str | None = None,
               db_names: list[str] | None = None, created_by: str = "",
               cases: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """建评估集（可同批导入用例）。`cases` = `[{"question": ..., "expected_sql": ...}]`。"""
    from .models.nl2sql_eval import NL2SQLEvalCase, NL2SQLEvalSet

    session = _session()
    try:
        row = NL2SQLEvalSet(
            id=_rid(), tenant_id=tenant_id, name=name, note=note,
            datasource_id=datasource_id, db_name=db_name,
            db_names=db_names or None, created_by=created_by, created_at=_now(),
        )
        session.add(row)
        for i, c in enumerate(cases or []):
            session.add(NL2SQLEvalCase(
                id=_rid(), tenant_id=tenant_id, set_id=row.id, seq=i,
                question=(c.get("question") or "").strip(),
                expected_sql=(c.get("expected_sql") or "").strip(),
                note=c.get("note", ""), created_at=_now(),
            ))
        session.commit()
        return _set_dict(row)
    finally:
        session.close()


def list_sets(tenant_id: str = "default") -> list[dict[str, Any]]:
    from .models.nl2sql_eval import NL2SQLEvalSet

    session = _session()
    try:
        rows = (session.query(NL2SQLEvalSet)
                .filter(NL2SQLEvalSet.tenant_id == tenant_id)
                .order_by(NL2SQLEvalSet.created_at.desc()).all())
        return [_set_dict(r) for r in rows]
    finally:
        session.close()


def get_set(set_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
    from .models.nl2sql_eval import NL2SQLEvalCase, NL2SQLEvalSet

    session = _session()
    try:
        row = session.get(NL2SQLEvalSet, set_id)
        if row is None:
            return None
        if tenant_id is not None and row.tenant_id != tenant_id:
            return None
        d = _set_dict(row)
        d["case_count"] = (session.query(NL2SQLEvalCase)
                           .filter(NL2SQLEvalCase.set_id == set_id).count())
        return d
    finally:
        session.close()


def list_cases(set_id: str, tenant_id: str | None = None) -> list[dict[str, Any]]:
    from .models.nl2sql_eval import NL2SQLEvalCase, NL2SQLEvalSet

    session = _session()
    try:
        if tenant_id is not None:
            s = session.get(NL2SQLEvalSet, set_id)
            if s is None or s.tenant_id != tenant_id:
                return []
        rows = (session.query(NL2SQLEvalCase)
                .filter(NL2SQLEvalCase.set_id == set_id)
                .order_by(NL2SQLEvalCase.seq, NL2SQLEvalCase.id).all())
        return [_case_dict(r) for r in rows]
    finally:
        session.close()


def update_case(set_id: str, case_id: str, tenant_id: str, *,
                question: str | None = None, expected_sql: str | None = None,
                note: str | None = None) -> dict[str, Any]:
    """改一条用例的标准答案。

    ⚠️ **改了就改了**：历史批次（`runs`/`items`）里存的是**当时的**标准 SQL，
    不跟着变 —— 那是事实记录。对比表读的是批次里的副本，不是这条用例。

    🔴 与 `adopt_candidate` 的幂等语义配套：采纳过一次之后再点采纳会返回
    `already=True` 且**不更新**，所以「改错的标准答案」只有这一条路能修正。
    """
    from .models.nl2sql_eval import NL2SQLEvalCase, NL2SQLEvalSet

    session = _session()
    try:
        st = session.get(NL2SQLEvalSet, set_id)
        if st is None or st.tenant_id != tenant_id:
            raise ValueError("评估集不存在")
        row = session.get(NL2SQLEvalCase, case_id)
        if row is None or row.set_id != set_id or row.tenant_id != tenant_id:
            raise ValueError("用例不存在")
        if expected_sql is not None:
            sql = expected_sql.strip()
            if not sql:
                raise ValueError("标准 SQL 不能为空")
            if not _is_select(sql):
                raise ValueError("标准答案必须是一条 SELECT 查询")
            row.expected_sql = sql
            _sync_review_expected_sql(session, tenant_id, case_id, sql)
        if question is not None:
            q = question.strip()
            if not q:
                raise ValueError("问题不能为空")
            row.question = q
        if note is not None:
            row.note = note
        session.commit()
        return _case_dict(row)
    finally:
        session.close()


def delete_case(set_id: str, case_id: str, tenant_id: str) -> bool:
    """删一条用例，并**把它的标注决定一起撤掉**（那条候选打回待标注队列）。

    🔴 只删用例不删决定的话，源对话轮次会永远"已决定"却不再有任何标准答案 ——
    人既看不到它、也没法重新采纳。
    """
    from .models.nl2sql_eval import NL2SQLEvalCase, NL2SQLEvalReview, NL2SQLEvalSet

    session = _session()
    try:
        st = session.get(NL2SQLEvalSet, set_id)
        if st is None or st.tenant_id != tenant_id:
            return False
        row = session.get(NL2SQLEvalCase, case_id)
        if row is None or row.set_id != set_id or row.tenant_id != tenant_id:
            return False
        session.delete(row)
        session.query(NL2SQLEvalReview).filter(
            NL2SQLEvalReview.tenant_id == tenant_id,
            NL2SQLEvalReview.case_id == case_id,
        ).delete(synchronize_session=False)
        session.commit()
        return True
    finally:
        session.close()


def _sync_review_expected_sql(session, tenant_id: str, case_id: str, sql: str) -> None:
    """用例改了标准答案，顺手把**指向它的那条决定**上的副本也改掉。

    决定行的 `expected_sql` 只是回执，不是事实源；不同步会让"这条为什么进了评估集"
    和"评估集里是什么"两处对不上。
    """
    from .models.nl2sql_eval import NL2SQLEvalReview

    session.query(NL2SQLEvalReview).filter(
        NL2SQLEvalReview.tenant_id == tenant_id,
        NL2SQLEvalReview.case_id == case_id,
    ).update({NL2SQLEvalReview.expected_sql: sql}, synchronize_session=False)


def delete_set(set_id: str, tenant_id: str) -> bool:
    """显式 DELETE 三张从表 + 主表（本仓没有 FK/CASCADE，见模型抬头）。"""
    from .models.nl2sql_eval import (
        NL2SQLEvalCase,
        NL2SQLEvalItem,
        NL2SQLEvalReview,
        NL2SQLEvalRun,
        NL2SQLEvalSet,
    )

    session = _session()
    try:
        row = session.get(NL2SQLEvalSet, set_id)
        if row is None or row.tenant_id != tenant_id:
            return False
        # 指向本集用例的决定一起撤掉，否则那些候选永远"已标注"却已经没有答案了。
        session.query(NL2SQLEvalReview).filter_by(tenant_id=tenant_id).filter(
            NL2SQLEvalReview.case_id.in_(
                session.query(NL2SQLEvalCase.id).filter_by(set_id=set_id))
        ).delete(synchronize_session=False)
        session.query(NL2SQLEvalItem).filter_by(tenant_id=tenant_id).filter(
            NL2SQLEvalItem.run_id.in_(
                session.query(NL2SQLEvalRun.id).filter_by(set_id=set_id))
        ).delete(synchronize_session=False)
        session.query(NL2SQLEvalRun).filter_by(set_id=set_id, tenant_id=tenant_id).delete()
        session.query(NL2SQLEvalCase).filter_by(set_id=set_id, tenant_id=tenant_id).delete()
        session.delete(row)
        session.commit()
        return True
    finally:
        session.close()


def list_runs(set_id: str = "", tenant_id: str = "default",
              limit: int = 50) -> list[dict[str, Any]]:
    from .models.nl2sql_eval import NL2SQLEvalRun

    session = _session()
    try:
        q = session.query(NL2SQLEvalRun).filter(NL2SQLEvalRun.tenant_id == tenant_id)
        if set_id:
            q = q.filter(NL2SQLEvalRun.set_id == set_id)
        rows = q.order_by(NL2SQLEvalRun.created_at.desc()).limit(max(1, limit)).all()
        return [_run_dict(r) for r in rows]
    finally:
        session.close()


# 同集并发闸门。页面进程内已有 409，但 CLI 是**另一个进程** —— 只有落库查
# `running` 才管得住两个入口。60 分钟判活：一批通常是几分钟，超过这个数还停在
# `running` 的只可能是进程重启留下的（那批的 asyncio 任务早不存在了）。
# ⚠️ 判断是**读-再写**，跨进程仍有一个毫秒级竞态窗口：这里的目的是别白花两份
# 钱、别让界面上出现两条"运行中"，不是分布式锁。
STALE_RUN_MINUTES = 60


def _age_minutes(dt) -> float:
    if dt is None:
        return float("inf")
    try:
        return (_now() - dt).total_seconds() / 60.0
    except TypeError:      # 一边带 tz 一边不带（历史行/时区库差异）——当未知
        return float("inf")


def active_run(set_id: str, tenant_id: str = "default") -> dict[str, Any] | None:
    """同集里**还活着**的批次（`running` 且开始于 `STALE_RUN_MINUTES` 内）。

    超龄的不算 —— 它们已经不可能有进程在推了，见 `expire_stale_runs`。
    """
    from .models.nl2sql_eval import NL2SQLEvalRun

    session = _session()
    try:
        rows = (session.query(NL2SQLEvalRun)
                .filter_by(set_id=set_id, tenant_id=tenant_id, status=STATUS_RUNNING)
                .order_by(NL2SQLEvalRun.created_at.desc()).all())
        for row in rows:
            if _age_minutes(row.created_at) < STALE_RUN_MINUTES:
                return _run_dict(row, with_summary=False)
        return None
    finally:
        session.close()


def expire_stale_runs(set_id: str, tenant_id: str = "default") -> list[str]:
    """把超过 `STALE_RUN_MINUTES` 还停在 `running` 的批次收成 `failed`。

    返回被收的 id。🔴 走 `mark_run_failed`，**不写 summary** —— 全 0 会被
    读成「全部答错」，而真实含义是「不知道」。
    """
    from .models.nl2sql_eval import NL2SQLEvalRun

    session = _session()
    try:
        rows = (session.query(NL2SQLEvalRun)
                .filter_by(set_id=set_id, tenant_id=tenant_id, status=STATUS_RUNNING).all())
        expired = [r.id for r in rows if _age_minutes(r.created_at) >= STALE_RUN_MINUTES]
    finally:
        session.close()
    for rid in expired:
        mark_run_failed(rid, f"超过 {STALE_RUN_MINUTES} 分钟没有收尾，视为随进程重启中断")
    return expired


def get_run(run_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
    from .models.nl2sql_eval import NL2SQLEvalRun

    session = _session()
    try:
        row = session.get(NL2SQLEvalRun, run_id)
        if row is None or (tenant_id is not None and row.tenant_id != tenant_id):
            return None
        return _run_dict(row)
    finally:
        session.close()


def list_items(run_id: str, tenant_id: str | None = None) -> list[dict[str, Any]]:
    from .models.nl2sql_eval import NL2SQLEvalItem, NL2SQLEvalRun

    session = _session()
    try:
        if tenant_id is not None:
            r = session.get(NL2SQLEvalRun, run_id)
            if r is None or r.tenant_id != tenant_id:
                return []
        rows = (session.query(NL2SQLEvalItem)
                .filter(NL2SQLEvalItem.run_id == run_id)
                .order_by(NL2SQLEvalItem.seq, NL2SQLEvalItem.id).all())
        return [_item_dict(r) for r in rows]
    finally:
        session.close()


def set_item_rating(item_id: str, rating: str, rated_by: str,
                    tenant_id: str | None = None,
                    run_id: str | None = None) -> bool:
    """人工抽验：`good` / `fair` / `bad` / 空串（清除）。三列同进同退。

    `run_id` 非空时**同时校验条目属于该批次** —— HTTP 面用「批次 id + 条目 id」
    定位，只验租户会让「拿自己批次的 id 去改另一批条目」通过。
    """
    from .models.nl2sql_eval import NL2SQLEvalItem

    if rating not in RATING_VALUES:
        raise ValueError(f"评价值必须是 {sorted(RATING_VALUES)} 之一")
    session = _session()
    try:
        row = session.get(NL2SQLEvalItem, item_id)
        if row is None or (tenant_id is not None and row.tenant_id != tenant_id):
            return False
        if run_id is not None and row.run_id != run_id:
            return False
        row.rating = rating
        row.rated_by = rated_by if rating else ""
        row.rated_at = _now() if rating else None
        session.commit()
        return True
    finally:
        session.close()


# ============================================================
#  汇总
# ============================================================

def summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
    """按条目汇总。分母口径见模块抬头。"""
    judged = [i for i in items if i.get("expected_ok") is True and not i.get("truncated")]
    matched = [i for i in judged if i.get("result_match") is True]
    mismatch = [i for i in judged if i.get("result_match") is False]
    unknown = [i for i in judged if i.get("result_match") is None]
    # 宽松判据（值对、多给展示列也算对）。分母**自成一套**：旧批次没有这一列 ⇒
    # `relaxed_known=0`、`relaxed_accuracy=None`（⛔ 不给 0，也不拿严格的分母硬套）。
    relaxed_known = [i for i in judged if i.get("relaxed_match") is not None]
    relaxed_ok = [i for i in relaxed_known if i["relaxed_match"] is True]
    # 「形状错」= 严格判错但放宽判对：值答对了，只是多给了解码/展示列。
    # 这个数就是两个正确率之差，单独报出来是为了让人一眼看出差在哪。
    shape_only = [i for i in relaxed_ok if i.get("result_match") is False]
    ran = [i for i in judged if i.get("exec_ok") is True]
    cols_ok = [i for i in ran if i.get("cols_match") is True]
    confs = [i["confidence"] for i in items if isinstance(i.get("confidence"), int)]
    loaded = [i for i in items if i.get("from_cache")]
    truncated = [i for i in items if i.get("truncated")]
    expected_bad = [i for i in items if i.get("expected_ok") is not True]
    rated = [i for i in items if i.get("rating")]
    ratings = Counter(i["rating"] for i in rated)
    # 指标口径（A2）—— 两个**分开**的率：
    #   metric_hit_rate   命中率：分母 = **记录过这一列**的条目（NULL ≠ 没命中）；
    #   metric_first_rate 采用率：分母 = **命中的**条目（「命中后到底用上了吗」）。
    # ⛔ 合成一个数就分不清「闸门太严」与「口径本身有问题」。
    metric_known = [i for i in items if i.get("metric_hit") is not None]
    metric_hit = [i for i in metric_known if i.get("metric_hit") is True]
    metric_first = [i for i in metric_hit if i.get("metric_first") is True]

    return {
        "total": len(items),
        "judged": len(judged),
        "matched": len(matched),
        # 正确率分母 = 可判定条目（标准 SQL 跑通、未截断）；分母为 0 时给 None，
        # ⛔ 不给 0 —— "没测"与"全错"是两件事。
        "accuracy": round(len(matched) / len(judged), 4) if judged else None,
        "exec_rate": round(len(ran) / len(judged), 4) if judged else None,
        "cols_rate": round(len(cols_ok) / len(ran), 4) if ran else None,
        "mismatch": len(mismatch),
        "unknown": len(unknown),
        # 宽松口径（并列上报，⛔ 不替代 `accuracy`）：多出纯展示列不算错。
        "relaxed_known": len(relaxed_known),
        "relaxed_matched": len(relaxed_ok),
        "relaxed_accuracy": (round(len(relaxed_ok) / len(relaxed_known), 4)
                             if relaxed_known else None),
        "shape_only": len(shape_only),
        "truncated": len(truncated),
        "expected_bad": len(expected_bad),
        "from_cache": len(loaded),
        "avg_confidence": round(sum(confs) / len(confs), 1) if confs else None,
        "avg_elapsed_ms": round(sum(i.get("elapsed_ms") or 0 for i in items) / len(items)) if items else 0,
        # 指标口径（A2）：命中率分母为 0 ⇒ None（旧批次没有这两列，⛔ 不给 0）
        "metric_known": len(metric_known),
        "metric_hit": len(metric_hit),
        "metric_hit_rate": (round(len(metric_hit) / len(metric_known), 4)
                            if metric_known else None),
        "metric_first": len(metric_first),
        "metric_first_rate": (round(len(metric_first) / len(metric_hit), 4)
                              if metric_hit else None),
        "human_rated": len(rated),
        "human_good": ratings.get("good", 0),
        "human_fair": ratings.get("fair", 0),
        "human_bad": ratings.get("bad", 0),
    }


def report(run_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
    run = get_run(run_id, tenant_id)
    if run is None:
        return None
    items = list_items(run_id, tenant_id)
    run["items"] = items
    run["summary"] = summarize(items)
    return run


def quality_summary(tenant_id: str = "default", trend_limit: int = 12) -> dict[str, Any]:
    """给 `/dashboard` 的「NL2SQL 质量」块用：最新一批 + 最近若干批趋势。

    ⚠️ **任何查询失败都返回 `available: False`**，⛔ 不抛 —— 大盘的其他块
    不该因为评估表缺失/未迁移而整页 500。
    """
    try:
        from .models.nl2sql_eval import NL2SQLEvalCase, NL2SQLEvalRun, NL2SQLEvalSet

        session = _session()
        try:
            set_ids = [r[0] for r in session.query(NL2SQLEvalSet.id)
                       .filter(NL2SQLEvalSet.tenant_id == tenant_id).all()]
            case_count = (session.query(NL2SQLEvalCase)
                          .filter(NL2SQLEvalCase.tenant_id == tenant_id).count()
                          if set_ids else 0)
            runs = (session.query(NL2SQLEvalRun)
                    .filter(NL2SQLEvalRun.tenant_id == tenant_id,
                            NL2SQLEvalRun.status == STATUS_DONE)
                    .order_by(NL2SQLEvalRun.created_at.desc())
                    .limit(max(1, trend_limit)).all())
            trend = []
            for r in reversed(runs):
                s = r.summary or {}
                trend.append({
                    "id": r.id, "label": r.label or r.id[:8],
                    "created_at": r.created_at.isoformat() if r.created_at else "",
                    "accuracy": s.get("accuracy"),
                    "exec_rate": s.get("exec_rate"),
                    "total": r.total_items,
                    "judged": s.get("judged"),
                    "matched": s.get("matched"),
                })
            latest = _run_dict(runs[0]) if runs else None
            if latest:
                latest["summary"] = runs[0].summary or {}
            return {
                "available": True,
                "set_count": len(set_ids),
                "case_count": case_count,
                "run_count": len(runs),
                "latest": latest,
                "trend": trend,
            }
        finally:
            session.close()
    except Exception as e:  # noqa: BLE001 —— 大盘不许因评估表缺失而挂
        logger.warning(f"NL2SQL 质量汇总不可用: {e}")
        return {"available": False, "reason": str(e)[:200]}


# ============================================================
#  回放
# ============================================================

# ============================================================
#  失败归因（O-13 · 与 O-10#4 的页内标签同一批）
# ============================================================

# 档位：**一类一条**，说不清就给 `unknown`。
# ⛔ 别把"说不清"硬塞进最像的那类 —— 归错因会把人引去改错地方（去加同义词），
# 真问题（schema 没读到 / 语义层没配）反而没人碰。
CAUSE_RECALL_MISS = "recall_miss"         # 问句要的表没进提示词 ⇒ 模型编了个名字
CAUSE_HALLUCINATION = "hallucination"     # 表都在、列不存在 ⇒ 模型编了列名
CAUSE_EXEC_ERROR = "exec_error"           # 校验过了，数据库执行报错
CAUSE_RESULT_MISMATCH = "result_mismatch"  # 跑通了，结果与标准答案不符
CAUSE_UNKNOWN = "unknown"                 # 有失败，但现有信号归不了因

# 校验器的错误文案就是归因的输入 ⇒ 措辞与判据**耦合**是有意的：
# 改 `validator/sql_validator.py` 的文案必须让 `tests/test_nl2sql_eval_cause.py`
# 里那条「喂真校验器输出」的用例变红，而不是让归因静默退化成 unknown。
_TABLE_MISSING_MARK = "不存在于 schema 中"


def _is_table_missing_error(msg: str) -> bool:
    return msg.startswith("表 ") and _TABLE_MISSING_MARK in msg


def _is_column_missing_error(msg: str) -> bool:
    return msg.startswith("字段 ") and "不存在于" in msg


def classify_cause(*, validation_errors: list[str] | None = None,
                   exec_ok: bool | None = None, error: str = "",
                   result_match: bool | None = None,
                   expected_ok: bool | None = None,
                   schema_degraded: dict[str, Any] | None = None,
                   match_detail: str = "") -> tuple[str, str]:
    """把一条评估条目映射成**单个**归因，返回 `(cause, detail)`。

    `cause == ""` = 不需要归因（这条对了，或标准侧不可用 ⇒ 无从判定）。

    🔴 判据的顺序**就是**判据本身：
    ① 降级态 ⇒ **必须** `unknown`。schema 内省失败会让真表被判「不存在」，
       此时任何「召回漏表」都可能是假的（O-6 之前这条标签是带毒的）；
    ② 表名不在 schema 且**不是**降级态 ⇒ `recall_miss`；
    ③ 校验失败但表都在（错在列）⇒ `hallucination`；
    ④ 其余归不了因 ⇒ `unknown`（⛔ 不许多类硬塞，例如语法错误）。
    """
    errs = [str(e).strip() for e in (validation_errors or []) if str(e).strip()]
    if result_match is True:
        return "", ""
    model_failed = bool(errs) or exec_ok is False or bool(error) or result_match is False
    if not model_failed:
        # 只有标准侧不可用（不是查询语句 / 执行器缺失）⇒ 这条压根没测到模型
        return "", ""

    if schema_degraded:
        reason = str((schema_degraded or {}).get("reason") or "degraded")
        n = len((schema_degraded or {}).get("tables") or [])
        return CAUSE_UNKNOWN, f"schema 降级（{reason}，{n} 张表结构未读到）⇒ 归因不可信"

    if any(_is_table_missing_error(e) for e in errs):
        return CAUSE_RECALL_MISS, "SQL 引用的表不在 schema 里（非降级态）⇒ 先查召回"
    if errs and any(_is_column_missing_error(e) for e in errs):
        return CAUSE_HALLUCINATION, "表都在、列不存在 ⇒ 模型编了列名（看字段标注）"
    if errs:
        return CAUSE_UNKNOWN, "校验失败但既非表名也非列名问题 ⇒ 归不了因"
    if exec_ok is False:
        return CAUSE_EXEC_ERROR, (error or "执行未成功")[:200]
    if error:
        # 没走到执行就带 error ⇒ pipeline 自身异常（不是数据库报错，⛔ 别混为一类）
        return CAUSE_UNKNOWN, error[:200]
    if result_match is False:
        return CAUSE_RESULT_MISMATCH, (match_detail or "结果与标准答案不一致")[:200]
    return CAUSE_UNKNOWN, ""


def _snapshot(*, use_ontology: bool = False,
              candidates: int | None = None) -> dict[str, Any]:
    """本批的**可比性指纹**。⛔ 别只记全局 settings：A/B 的臂（本体现在开没开）
    不是 settings 里的东西，不记进快照就只能靠 label 自由文本认，两批一混就分不清。

    🔴 候选数同一条纪律：请求级收窄（评测固定 1 路）会覆盖全局配置，快照必须记
    **实际生效**的那个数 —— 记全局值等于给库里的批次盖了个假指纹。
    """
    return {
        "sql_gen_model": settings.sql_gen_model,
        "sql_gen_mode": settings.sql_gen_mode,
        "sql_gen_candidates": (candidates if candidates is not None
                               else settings.sql_gen_candidates),
        "max_result_rows": settings.max_result_rows,
        "use_ontology": bool(use_ontology),
    }


def _is_select(sql: str) -> bool:
    head = (sql or "").lstrip().lower()
    return head.startswith(("select", "with"))


async def run_eval(set_id: str, tenant_id: str = "default", *,
                   username: str = "", label: str = "",
                   limit: int | None = None,
                   run_id: str | None = None,
                   use_ontology: bool = False,
                   candidates: int | None = None) -> dict[str, Any]:
    """把评估集跑一遍，落 `runs` + `items`，返回批次 dict（含 summary）。

    ⚠️ 单条用例失败**不中断整批**：记在 item 的 `error`/`expected_ok` 上，继续下一条。
    整批级失败（评估集不存在、没有用例）才抛 `ValueError`。

    🔴 `run_id` 可外部预生成：界面上的「跑一批」必须先拿到 id 才能返回（整批是分钟级），
    否则前端只能靠"轮询列表看新出现的那个"去认领，并发时就认错批次。

    🔴 `use_ontology` 是**本批的实验臂**（默认关 = 与历史批次逐字节一致）：
    必须同时进 `NLQueryRequest` 与 `config_snapshot`，否则「on 臂」在库里无从辨认，
    A/B 只能靠 label 自由文本，复跑时无法确认跑的是哪一组。
    """
    from .api.deps import get_executor
    from .api.pipeline import run_pipeline
    from .api.schemas import NLQueryRequest
    from .models.nl2sql_eval import NL2SQLEvalRun

    s = get_set(set_id, tenant_id)
    if s is None:
        raise ValueError(f"评估集不存在: {set_id}")
    cases = list_cases(set_id, tenant_id)
    if limit:
        cases = cases[:max(1, limit)]
    if not cases:
        raise ValueError(f"评估集没有用例: {set_id}")

    ds = s.get("datasource_id")
    db = s.get("db_name")
    dbns = s.get("db_names") or None
    max_rows = min(int(settings.max_result_rows or 1000), 5000)

    # 同集只允许一批在跑（CLI 与页面共用这道闸门，页面进程内的 409 只是快路径）。
    expire_stale_runs(set_id, tenant_id)
    busy = active_run(set_id, tenant_id)
    if busy is not None:
        raise ValueError(
            f"该评估集已有一批在跑（{busy['id'][:8]}，{busy['created_at'][:19]} 开始），"
            f"等它结束，或超过 {STALE_RUN_MINUTES} 分钟后再开"
        )

    run_id = run_id or _rid()
    session = _session()
    try:
        session.add(NL2SQLEvalRun(
            id=run_id, tenant_id=tenant_id, set_id=set_id, username=username,
            label=label, config_snapshot=_snapshot(use_ontology=use_ontology,
                                                   candidates=candidates),
            status=STATUS_RUNNING,
            total_items=len(cases), done_items=0, created_at=_now(),
        ))
        session.commit()
    finally:
        session.close()

    executor = None
    items: list[dict[str, Any]] = []
    try:
        executor = get_executor(tenant_id, ds, db, dbns)
    except Exception as e:  # noqa: BLE001 —— 连不上就每一条都记同一个错误，批次仍可读
        logger.warning(f"评测取执行器失败: {e}")

    for idx, case in enumerate(cases):
        question = case["question"]
        expected_sql = case["expected_sql"]
        item: dict[str, Any] = {
            "id": _rid(), "run_id": run_id, "tenant_id": tenant_id,
            "case_id": case["id"], "seq": idx, "question": question,
            "expected_sql": expected_sql, "sql": "",
            "validation_errors": [], "exec_ok": None, "row_count": 0,
            "truncated": False, "from_cache": False, "expected_ok": None,
            "expected_row_count": 0, "result_match": None, "cols_match": None,
            # 宽松判据（多出展示列算对）—— 与 `result_match` 并列上报，⛔ 不替代它。
            # 三态同上：None = 没判定（标准 SQL 跑不通 / 截断 / 旧批次没这一列）。
            "relaxed_match": None,
            "match_detail": "", "confidence": None, "usage": None,
            "elapsed_ms": 0, "error": "",
            # 三态：None = 这条没跑到 pipeline（异常/旧版本），⛔ 别默认 False。
            "metric_hit": None, "metric_first": None,
            # 归因（O-13）在整条用例收尾时统一算（`classify_cause`），
            # 因为它要同时看校验错误、执行结果、比对结论与降级态。
            "cause": "", "cause_detail": "", "semantic_terms": None,
        }
        schema_degraded_out: dict[str, Any] | None = None
        try:
            req = NLQueryRequest(
                question=question, execute=True, include_explanation=False,
                include_insight=False, max_rows=max_rows,
                datasource_id=ds, db_name=db, db_names=dbns,
                use_ontology=use_ontology,
                # ⛔ 别只记快照不传请求：那样快照说"1 路"，实际还是 3 路。
                sql_candidates=candidates,
            )
            out = await run_pipeline(
                req, request_id=f"eval-{run_id[:8]}-{idx}",
                username=username or "eval", tenant_id=tenant_id, role="admin",
                datasource_id=ds, db_name=db, db_names=dbns,
                record=False, eval_mode=True, cost_label="nl2sql_eval",
            )
            item["sql"] = out.get("sql") or ""
            item["validation_errors"] = out.get("validation_errors") or []
            item["exec_ok"] = bool(out.get("executed"))
            item["row_count"] = int(out.get("row_count") or 0)
            item["truncated"] = bool(out.get("truncated"))
            item["from_cache"] = bool(out.get("from_cache"))
            item["elapsed_ms"] = int(out.get("total_elapsed_ms") or 0)
            item["error"] = out.get("execution_error") or ""
            conf = out.get("confidence") or {}
            item["confidence"] = conf.get("score") if isinstance(conf, dict) else None
            item["usage"] = {"sql": item["sql"][:2000]}
            # 指标口径（A2）：`metric_hit` 非空列表 = 命中；`metric_first` = SQL 由口径生成。
            # ⚠️ 老版本 pipeline 没有这两个键 ⇒ 保持 None（未知），⛔ 别当 False。
            if "metric_hit" in out:
                item["metric_hit"] = bool(out.get("metric_hit") or [])
                item["metric_first"] = bool(out.get("metric_first"))
            # 归因的两个输入：降级态（O-6 带出来的）与术语命中数（O-10#4 的「无匹配术语」）。
            # 两个都**缺键即是未知**，⛔ 别用 `or {}` / `or 0` 把它们抹成"正常/没命中"。
            schema_degraded_out = out.get("schema_degraded") or None
            if "semantic_terms" in out:
                item["semantic_terms"] = out.get("semantic_terms")

            # 标准 SQL：只允许查询语句；跑不通 ⇒ 该条目不可判定，不进正确率分母。
            if not _is_select(expected_sql):
                item["expected_ok"] = False
                item["match_detail"] = "标准 SQL 不是查询语句"
            elif executor is None:
                item["expected_ok"] = False
                item["match_detail"] = "评估环境没有可用执行器"
            else:
                exp = await executor.execute_async(expected_sql, max_rows=max_rows)
                item["expected_ok"] = bool(exp.success)
                item["expected_row_count"] = int(exp.row_count or 0)
                if not exp.success:
                    item["match_detail"] = f"标准 SQL 执行失败: {(exp.error or '')[:180]}"
                elif item["truncated"] or exp.truncated:
                    # 截断后行集合不完整且顺序不稳定 ⇒ 无法判定，⛔ 别当 False。
                    # ⚠️ **标准侧截断也要置位**：`summarize` 用 `truncated` 排除分母，
                    # 只标生成侧会让"标准答案被截断"的条目落进 unknown **却仍进分母**。
                    item["truncated"] = True
                    item["match_detail"] = "结果被截断，未比较"
                elif item["exec_ok"]:
                    cmp = compare_results(
                        out.get("columns") or [], out.get("rows") or [],
                        exp.columns or [], exp.rows or [],
                    )
                    # 🔴 只取模型有的三列，⛔ 别写 `item.update(cmp)`：`cmp` 里的
                    # `detail` 是给界面看的文案，`NL2SQLEvalItem` 没有这一列 ⇒
                    # `**item` 构造 TypeError，整批在**第一条能比的用例**上就死掉
                    # （界面只看到「批次失败」，一条 item 都没落）。
                    item["result_match"] = cmp["result_match"]
                    item["cols_match"] = cmp["cols_match"]
                    # 宽松判据只在这一步算：标准侧跑通且两侧都未截断，才谈得上"值是答对的"。
                    item["relaxed_match"] = compare_relaxed(
                        out.get("columns") or [], out.get("rows") or [],
                        exp.columns or [], exp.rows or [],
                    )
                    item["match_detail"] = (cmp["detail"] +
                                            ("" if exp.row_count == len(exp.rows)
                                             else f" · 标准侧截断 {exp.row_count}"))
                else:
                    item["result_match"] = False
                    item["cols_match"] = False
                    item["relaxed_match"] = False
                    item["match_detail"] = "生成的 SQL 未执行成功"
        except Exception as e:  # noqa: BLE001 —— 单条失败不中断整批
            logger.warning(f"评测条目失败 (case={case['id']}): {e}")
            item["error"] = str(e)[:500]

        # 归因放在 try/except **之后**：异常路径也要归类（它同样是一条失败）
        item["cause"], item["cause_detail"] = classify_cause(
            validation_errors=item["validation_errors"], exec_ok=item["exec_ok"],
            error=item["error"], result_match=item["result_match"],
            expected_ok=item["expected_ok"], schema_degraded=schema_degraded_out,
            match_detail=item["match_detail"],
        )
        item["cause_detail"] = (item["cause_detail"] or "")[:255]
        _insert_item(item)
        items.append(item)
        _bump_run(run_id, idx + 1)

    summary = summarize(items)
    _finish_run(run_id, summary, status=STATUS_DONE)
    result = get_run(run_id, tenant_id) or {"id": run_id}
    result["summary"] = summary
    return result


def _insert_item(item: dict[str, Any]) -> None:
    from .models.nl2sql_eval import NL2SQLEvalItem

    session = _session()
    try:
        session.add(NL2SQLEvalItem(created_at=_now(), **item))
        session.commit()
    finally:
        session.close()


def _bump_run(run_id: str, done: int) -> None:
    from .models.nl2sql_eval import NL2SQLEvalRun

    session = _session()
    try:
        row = session.get(NL2SQLEvalRun, run_id)
        if row is not None:
            row.done_items = done
            session.commit()
    finally:
        session.close()


def mark_run_failed(run_id: str, error: str) -> None:
    """后台任务异常兜底：把批次从 `running` 收尾成 `failed`。

    ⚠️ **不写 summary**（保持 `None`）：一批失败没有可读的分母，塞个全 0 进去
    会被当成「全部答错」。界面要显式区分「没测成」与「一条都没对」。
    """
    _finish_run(run_id, None, status=STATUS_FAILED, error=str(error)[:500])


def _finish_run(run_id: str, summary: dict[str, Any] | None, *, status: str,
                error: str = "") -> None:
    from .models.nl2sql_eval import NL2SQLEvalRun

    session = _session()
    try:
        row = session.get(NL2SQLEvalRun, run_id)
        if row is not None:
            row.status = status
            row.summary = summary
            row.error = error
            row.finished_at = _now()
            session.commit()
    finally:
        session.close()


# ============================================================
#  冷启动：从人工策展的 few-shot 导入
# ============================================================

def seed_from_fewshot(tenant_id: str = "default", *, set_name: str = "冷启动评估集",
                      created_by: str = "") -> dict[str, Any]:
    """把人工策展（`curated` 标签，或非 `auto` 的人工示例）导入成一个评估集。

    ⚠️ 只收**非自动**示例：`auto`/`auto_agent` 是模型自己攒的，拿它当标准答案
    等于"用被测物定义正确答案"。没有人工示例时建空集并返回 `case_count=0`，
    ⛔ 不报错 —— 冷启动的第一天本来就可能一条都没有。
    """
    from .api.deps import get_fewshot_store

    store = get_fewshot_store(tenant_id)
    # 🔴 `list_all()` 只读内存，不触发加载 ⇒ 新进程里它恒为 `[]`（静默导入 0 条）。
    store.load()
    examples = store.list_all()
    human = [e for e in examples if "auto" not in (e.tags or []) and "auto_agent" not in (e.tags or [])]
    curated = [e for e in human if "curated" in (e.tags or [])]
    picked = curated or human
    cases = [{"question": e.question, "expected_sql": e.sql, "note": ",".join(e.tags or [])}
             for e in picked if (e.question or "").strip() and (e.sql or "").strip()]
    return create_set(set_name, tenant_id, note="从人工策展的 few-shot 示例导入",
                      created_by=created_by, cases=cases)


# ============================================================
#  标注队列：历史对话 → 候选 → 人确认 → 标准答案
# ============================================================

SOURCE_TURN = "turn"
DECISION_ADOPTED = "adopted"
DECISION_REJECTED = "rejected"
ANNOTATION_SET_NAME = "人工标注集"
_ANNOTATION_SET_NOTE = "标注队列采纳的用例（自动建集）"

# 候选的三种状态。🔴 `executed=False` **不等于**执行失败：
# 真正的失败会在 `execution_error` 留下原文；两者都空的是**从没记下结果**的轮次
# （历史数据 / 冒烟 / 压测留下的空壳）。把它们画成 ❌ 执行失败是在说假话。
STATUS_OK = "ok"
STATUS_FAILED = "failed"
STATUS_UNRECORDED = "unrecorded"

BUCKET_EXECUTED = "executed"
BUCKET_FAILED = "failed"
BUCKET_UNRECORDED = "unrecorded"
BUCKET_ALL = "all"

# ⚠️ 桶名**不等于**状态名（`executed` vs `ok`）。少了这张映射，
# `status != bucket` 会把每个桶都筛成空 —— 界面显示"队列是空的"，而数据全在。
_BUCKET_STATUS = {
    BUCKET_EXECUTED: STATUS_OK,
    BUCKET_FAILED: STATUS_FAILED,
    BUCKET_UNRECORDED: STATUS_UNRECORDED,
}

# 扫描上限：候选池受 `conversation_turns` 的 30 天 TTL 约束，真实队列远小于这个数。
# 超过上限时把 `truncated=True` 如实回给界面，⛔ 不静默截断。
_SCAN_CAP = 5000

# 「这不是一个业务问题」的形状判据（默认不展示，可勾选查看）：
#   ① `q97` 这类压测序号；② 问题本身就是一句 SQL；③ `[表:xxx] …` 是表结构面板自动生成的。
_JUNK_QUESTION = re.compile(r"^\s*q\s*\d+\s*$", re.IGNORECASE)
_SQL_AS_QUESTION = re.compile(
    r"^\s*(select|with|insert|update|delete|drop|alter|create|truncate)\b", re.IGNORECASE)


def _is_junk_question(question: str) -> bool:
    q = (question or "").strip()
    if not q:
        return True
    return (bool(_JUNK_QUESTION.match(q))
            or bool(_SQL_AS_QUESTION.match(q))
            or q.startswith("[表:"))


def _is_junk_candidate(row) -> bool:
    """这条候选**根本进不了评估集**，所以不该占人第一眼。

    除了问题形状，**SQL 不是单条 SELECT/WITH 的也算**：`adopt_candidate` 本来就会
    用 `_is_select` 拒掉它们，留在默认队列里只让人白点一次。实测这类有 7 条，
    包括一句 `DROP TABLE IF EXISTS …`、几条把整个任务 JSON 塞进 `sql` 列的、
    以及「你好 / 卧槽」这种配一句纯注释 SQL 的闲聊轮次。
    """
    return _is_junk_question(row.question) or not _is_select(row.sql)


def _question_key(question: str) -> str:
    """去重用的归一化（只收空白，⛔ 不改内容 —— 同问题不同标点算两个问题）。"""
    return " ".join((question or "").split())


def candidate_status(row) -> str:
    """🔴 错误原文**优先于** `executed` 标志：实测有 25 条 `executed=True` 却带着
    「数据库查询出错：…」的轮次。先看 `executed` 会把它们标成"执行成功"—— 那是假话。"""
    if (row.execution_error or "").strip():
        return STATUS_FAILED
    if row.executed:
        return STATUS_OK
    return STATUS_UNRECORDED


def _candidate_dict(row, siblings: int = 1) -> dict[str, Any]:
    preview = row.rows if isinstance(row.rows, list) else []
    return {
        "source": SOURCE_TURN, "source_id": row.id,
        "conversation_id": row.conversation_id,
        "question": row.question or "", "sql": row.sql or "",
        "status": candidate_status(row),
        "executed": bool(row.executed),
        "execution_error": row.execution_error or "",
        "row_count": row.row_count or 0,
        "columns": row.columns or [],
        "rows_preview": preview[:3],
        "siblings": siblings,
        "created_at": row.created_at.isoformat() if row.created_at else "",
    }


def _pending_candidates_query(session, tenant_id: str):
    """待标注 = 有 SQL 的对话轮次 − 已决定的 − 问题已进 `cases` 的。

    🔴 用 `NOT EXISTS` 而不是 `NOT IN (子查询)`：子查询里只要出现一个 NULL，
    `NOT IN` 就整体变成 unknown ⇒ **一条候选都不显示**（静默空列表）。
    """
    from sqlalchemy import and_, exists

    from .models.nl2sql import ConversationTurn
    from .models.nl2sql_eval import NL2SQLEvalCase, NL2SQLEvalReview

    reviewed = exists().where(and_(
        NL2SQLEvalReview.tenant_id == tenant_id,
        NL2SQLEvalReview.source == SOURCE_TURN,
        NL2SQLEvalReview.source_id == ConversationTurn.id,
    ))
    known = exists().where(and_(
        NL2SQLEvalCase.tenant_id == tenant_id,
        NL2SQLEvalCase.question == ConversationTurn.question,
    ))
    return (session.query(ConversationTurn)
            .filter(ConversationTurn.tenant_id == tenant_id,
                    ConversationTurn.sql.isnot(None),
                    ConversationTurn.sql != "",
                    ConversationTurn.question.isnot(None),
                    ConversationTurn.question != "",
                    ~reviewed, ~known))


def _scan_candidates(session, tenant_id: str) -> tuple[list, bool]:
    """取回候选池（**新→旧**），返回 `(rows, truncated)`。

    排序按时间倒序是**口径选择**：评估的是**现在的模型**，不是七月的模型。
    """
    from .models.nl2sql import ConversationTurn

    rows = (_pending_candidates_query(session, tenant_id)
            .order_by(ConversationTurn.created_at.desc(), ConversationTurn.id.desc())
            .limit(_SCAN_CAP + 1).all())
    truncated = len(rows) > _SCAN_CAP
    return rows[:_SCAN_CAP], truncated


def _group_candidates(rows, *, bucket: str = BUCKET_ALL,
                      include_junk: bool = False) -> list[tuple[Any, int]]:
    """按桶过滤 + 按问题去重，返回 `[(代表行, 同问题条数)]`，保持「新→旧」。

    🔴 去重是**队列可用性的前提**：实测 1203 条候选里 632 条是同一个
    「查询所有用户」，不去重的话第一页永远只有这一件事。同问题的代表取**最新的**
    那一条（其余只计数，点开哪条都行 —— 采纳后按问题判重，同问题会自动一起消失）。
    """
    picked: list[tuple[Any, int]] = []
    index: dict[str, int] = {}
    want = _BUCKET_STATUS.get(bucket)
    for row in rows:
        status = candidate_status(row)
        if want is not None and status != want:
            continue
        if not include_junk and _is_junk_candidate(row):
            continue
        key = _question_key(row.question)
        if key in index:
            at = index[key]
            picked[at] = (picked[at][0], picked[at][1] + 1)
            continue
        index[key] = len(picked)
        picked.append((row, 1))
    return picked


def list_candidates(tenant_id: str = "default", *, limit: int = 50, offset: int = 0,
                    source: str = SOURCE_TURN, bucket: str = BUCKET_EXECUTED,
                    include_junk: bool = False) -> dict[str, Any]:
    """历史对话里的待标注候选。

    默认口径（`bucket=executed`）= **跑出过结果的真实问题，按问题去重**。
    这不是"挑好看的"：没跑出结果的轮次没有答案可纠正，脏问题没有业务含义，
    两条都不该占据人第一眼的注意力 —— 但都可以通过 `bucket` / `include_junk` 调出来。
    """
    if source != SOURCE_TURN:
        return {"items": [], "total": 0, "source": source, "bucket": bucket,
                "truncated": False}

    session = _session()
    try:
        rows, truncated = _scan_candidates(session, tenant_id)
        picked = _group_candidates(rows, bucket=bucket, include_junk=include_junk)
        page = picked[max(0, offset): max(0, offset) + max(1, min(limit, 200))]
        return {"items": [_candidate_dict(r, n) for r, n in page],
                "total": len(picked), "source": source,
                "bucket": bucket, "truncated": truncated}
    finally:
        session.close()


def _find_annotation_set_id(session, tenant_id: str) -> str:
    from .models.nl2sql_eval import NL2SQLEvalSet

    row = (session.query(NL2SQLEvalSet)
           .filter(NL2SQLEvalSet.tenant_id == tenant_id,
                   NL2SQLEvalSet.name == ANNOTATION_SET_NAME)
           .order_by(NL2SQLEvalSet.created_at.asc()).first())
    return row.id if row is not None else ""


def _ensure_annotation_set(session, tenant_id: str, created_by: str, *,
                           datasource_id: str | None = None,
                           db_name: str | None = None,
                           db_names: list[str] | None = None) -> str:
    """拿到（必要时建）「人工标注集」，并把**数据源口径**钉上去。

    🔴 为什么必须钉：`ConversationTurn` **不记录**这条对话当时问的是哪个数据源，
    所以「这条用例该打哪个库」唯一的信号就是**标注的人当时选的**。评估集上的
    `datasource_id/db_name/db_names` 会被 `run_eval` 原样传给执行器与管线；
    留空就回落到默认库 —— 多数据源空间里那意味着**整批复现到错的库**，
    对错全不可信。已经绑过的集不会被悄悄改口径（换源要显式拒绝）。
    """
    from .models.nl2sql_eval import NL2SQLEvalSet

    found = _find_annotation_set_id(session, tenant_id)
    if found:
        row = session.get(NL2SQLEvalSet, found)
        if row is not None:
            if row.datasource_id and datasource_id and row.datasource_id != datasource_id:
                raise ValueError(
                    f"该评估集已绑定数据源 {row.datasource_id}，不能把另一个数据源的用例混进来")
            if not row.datasource_id and datasource_id:
                row.datasource_id = datasource_id
                row.db_name = db_name or None
                row.db_names = db_names or None
        return found
    row = NL2SQLEvalSet(id=_rid(), tenant_id=tenant_id, name=ANNOTATION_SET_NAME,
                        note=_ANNOTATION_SET_NOTE, created_by=created_by,
                        datasource_id=datasource_id or None, db_name=db_name or None,
                        db_names=db_names or None, created_at=_now())
    session.add(row)
    session.flush()
    return row.id


def _prior_review(session, tenant_id: str, source: str, source_id: str):
    from .models.nl2sql_eval import NL2SQLEvalReview

    return (session.query(NL2SQLEvalReview)
            .filter(NL2SQLEvalReview.tenant_id == tenant_id,
                    NL2SQLEvalReview.source == source,
                    NL2SQLEvalReview.source_id == source_id).first())


def adopt_candidate(tenant_id: str = "default", *, source_id: str,
                    expected_sql: str = "", question: str = "",
                    username: str = "", set_id: str | None = None,
                    source: str = SOURCE_TURN, overwrite: bool = False,
                    datasource_id: str | None = None, db_name: str | None = None,
                    db_names: list[str] | None = None) -> dict[str, Any]:
    """把一条候选认证为标准答案：建一条用例 + 一条 `adopted` 决定。

    ⚠️ 幂等：同一条候选重复采纳（默认 `overwrite=False`）返回 `already=True` 与
    已有 case_id，不再建重复用例。
    🔴 `overwrite=True` 是**唯一的纠错通道**：已采纳过 ⇒ **原地更新那条用例**；
    已放弃过 ⇒ 翻成采纳并建用例。
    ⚠️ 标准答案必须是一条 SELECT —— 把报错/DDL 写进评估集，会让它在分母里永远判错。
    """
    from sqlalchemy import func

    from .models.nl2sql import ConversationTurn
    from .models.nl2sql_eval import NL2SQLEvalCase, NL2SQLEvalSet

    if source != SOURCE_TURN:
        raise ValueError(f"不支持的候选来源: {source}")
    if not source_id:
        raise ValueError("缺少候选 id")

    session = _session()
    try:
        turn = session.get(ConversationTurn, source_id)
        if turn is None or turn.tenant_id != tenant_id:
            raise ValueError("候选不存在")

        q = (question or turn.question or "").strip()
        sql = (expected_sql or turn.sql or "").strip()
        if not q or not sql:
            raise ValueError("问题或 SQL 为空")
        if not _is_select(sql):
            raise ValueError("标准答案必须是一条 SELECT 查询")

        prior = _prior_review(session, tenant_id, source, source_id)
        if prior is not None and not overwrite:
            return {"already": True, "decision": prior.decision,
                    "case_id": prior.case_id}

        if set_id:
            st = session.get(NL2SQLEvalSet, set_id)
            if st is None or st.tenant_id != tenant_id:
                raise ValueError("评估集不存在")
        elif prior is not None and prior.case_id:
            # 覆盖时沿用**原来那条用例所在的集**，别把它挪到别处去。
            old = session.get(NL2SQLEvalCase, prior.case_id)
            set_id = old.set_id if old is not None and old.tenant_id == tenant_id else ""
        if not set_id:
            set_id = _ensure_annotation_set(
                session, tenant_id, username, datasource_id=datasource_id,
                db_name=db_name, db_names=db_names)

        if prior is not None and prior.case_id:
            old = session.get(NL2SQLEvalCase, prior.case_id)
            if old is not None and old.tenant_id == tenant_id:
                old.question = q
                old.expected_sql = sql
                prior.expected_sql = sql
                session.commit()
                return {"already": False, "overwritten": True,
                        "decision": DECISION_ADOPTED, "case_id": old.id,
                        "set_id": old.set_id, "seq": old.seq}

        seq = (session.query(func.max(NL2SQLEvalCase.seq))
               .filter(NL2SQLEvalCase.set_id == set_id).scalar())
        seq = (seq if seq is not None else -1) + 1
        case = NL2SQLEvalCase(
            id=_rid(), tenant_id=tenant_id, set_id=set_id, seq=seq,
            question=q, expected_sql=sql, note="标注队列采纳", created_at=_now(),
        )
        session.add(case)
        if prior is not None:                      # 曾被放弃 ⇒ 翻成采纳
            prior.decision = DECISION_ADOPTED
            prior.case_id = case.id
            prior.expected_sql = sql
            prior.reviewed_by = username or prior.reviewed_by
            prior.reviewed_at = _now()
        else:
            session.add(_review_row(tenant_id, source, source_id, DECISION_ADOPTED,
                                    case_id=case.id, expected_sql=sql,
                                    username=username))
        session.commit()
        return {"already": False, "overwritten": prior is not None,
                "decision": DECISION_ADOPTED,
                "case_id": case.id, "set_id": set_id, "seq": seq}
    finally:
        session.close()


def reject_candidate(tenant_id: str = "default", *, source_id: str,
                     username: str = "", note: str = "",
                     source: str = SOURCE_TURN) -> dict[str, Any]:
    """不采纳这条候选。只留决定，不建用例；同样幂等。"""
    from .models.nl2sql import ConversationTurn

    if source != SOURCE_TURN:
        raise ValueError(f"不支持的候选来源: {source}")
    if not source_id:
        raise ValueError("缺少候选 id")

    session = _session()
    try:
        prior = _prior_review(session, tenant_id, source, source_id)
        if prior is not None:
            return {"already": True, "decision": prior.decision,
                    "case_id": prior.case_id}
        turn = session.get(ConversationTurn, source_id)
        if turn is None or turn.tenant_id != tenant_id:
            raise ValueError("候选不存在")
        session.add(_review_row(tenant_id, source, source_id, DECISION_REJECTED,
                                note=note, username=username))
        session.commit()
        return {"already": False, "decision": DECISION_REJECTED, "case_id": ""}
    finally:
        session.close()


def _review_row(tenant_id: str, source: str, source_id: str, decision: str, *,
                case_id: str = "", expected_sql: str = "", note: str = "",
                username: str = ""):
    from .models.nl2sql_eval import NL2SQLEvalReview

    now = _now()
    return NL2SQLEvalReview(
        id=_rid(), tenant_id=tenant_id, source=source, source_id=source_id,
        decision=decision, case_id=case_id, expected_sql=expected_sql, note=note,
        reviewed_by=username, reviewed_at=now, created_at=now,
    )


def annotation_stats(tenant_id: str = "default") -> dict[str, Any]:
    """队列徽标：还有多少条待标注、已采纳/已放弃多少、采纳落在哪个评估集。

    ⚠️ `pending` 与 `list_candidates` 的默认口径**同一套算法**（同桶 + 同去重 +
    同脏问题过滤）—— 否则徽标写 1203、列表只有 74，人第一眼就会怀疑数据坏了。
    `pending_turns` 是未去重的原始条数，只在界面上作"共 N 条对话"的注脚。
    """
    from sqlalchemy import func

    from .models.nl2sql_eval import NL2SQLEvalReview

    session = _session()
    try:
        counts = dict(
            session.query(NL2SQLEvalReview.decision, func.count(NL2SQLEvalReview.id))
            .filter(NL2SQLEvalReview.tenant_id == tenant_id,
                    NL2SQLEvalReview.source == SOURCE_TURN)
            .group_by(NL2SQLEvalReview.decision).all()
        )
        rows, truncated = _scan_candidates(session, tenant_id)
        buckets = {b: len(_group_candidates(rows, bucket=b)) for b in (
            BUCKET_EXECUTED, BUCKET_FAILED, BUCKET_UNRECORDED, BUCKET_ALL)}
        buckets_with_junk = {b: len(_group_candidates(rows, bucket=b, include_junk=True))
                             for b in (BUCKET_EXECUTED, BUCKET_FAILED,
                                       BUCKET_UNRECORDED, BUCKET_ALL)}
        default_view = _group_candidates(rows, bucket=BUCKET_EXECUTED)
        return {
            "pending": len(default_view),
            "pending_turns": sum(n for _r, n in default_view),
            "buckets": buckets,
            "buckets_with_junk": buckets_with_junk,
            "truncated": truncated,
            "adopted": counts.get(DECISION_ADOPTED, 0),
            "rejected": counts.get(DECISION_REJECTED, 0),
            "annotation_set_id": _find_annotation_set_id(session, tenant_id),
        }
    finally:
        session.close()
