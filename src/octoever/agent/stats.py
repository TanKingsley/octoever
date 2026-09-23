"""智能调度的执行统计 —— 平台侧的**开闸依据**，不是业务功能。

设计见 `docs/agent-cockpit-plan.md`（阶段 1 §1.3）。一句话：**"任务做不完"到底是
不是真的、有多严重**，要由数字回答，而不是由"要不要上规划器"的架构讨论回答。

## 🔴 为什么单开一个模块，而不给 `AgentConversationStore` 加方法

那个类的**作用域是安全边界**：构造时就收 `(tenant_id, username)`，每个查询自带这两个
条件 —— 它的 docstring 明写「作用域内置在这个类里，不在调用方」，而且这正是
`test_another_user_cannot_read_turns` 抓出来的**真漏洞**的修法。

本模块要的是**跨用户**的租户级聚合 ⇒ 塞进那个类只有两条路：放宽它的作用域，或者给它开
一个「传了 tenant_id 就跳过 username」的后门。两条都不行。
⇒ **新模块，作用域在这里显式写进查询**；那个类**一个字不改**（阶段 1 红线 1）。

## 🔴 为什么按**文本**分桶，而不是按数值推导

`agent/loop.py` 有**四个**分支会写 `unfinished`（"触顶/超时两个"是旧口径，漏的正是
最容易被误当成"做不完"的那两个）：

| 分支 | 文案 |
|---|---|
| `loop.py:488` | `模型调用失败：{异常}` |
| `loop.py:526` | `已达到最大工具调用轮次（N 轮）仍未得出结论。…` |
| `loop.py:534` | `处理超时（超过 N 秒）。…` |
| `loop.py:541` | `模型没有返回任何内容，请重试或换一种问法。` |

**数值推导会误判**：`for i in range(max_iters)` 的 `else`（触顶）与最后一轮的 `break`
（模型调用失败）**都可能让 `iters == max_iters`** ⇒ 「`iters >= max_iters` 就是触顶」
在"最后一线失败"时是错的，会把模型故障记成"轮次不够"。而文案是**哪个分支真的触发了**
的直接证据。

⇒ **文本为主判据**；数值**并列报**做交叉校验（两者不一致 = 有人改了措辞或加了分支，
一眼可见）；另加 `other` 兜底 + `unfinished_reasons` 原文明细 —— 改措辞的后果是
**"计数掉进 `other` 且原文看得见"**，而不是静默消失。

⚠️ 因此 `_REASON_BUCKETS` 的前缀与 `loop.py` 的文案是**硬耦合**，由
`tests/test_agent_stats.py` 直接扫 `loop.py` 源码钉住：**改文案必须两处一起改**。

## 🔴 为什么**不算**工具集大小

工具集是**装配期属性**（按空间的模块开关 + 外部能力包现算），`GET /api/v1/agent/tools`
已经是它的唯一真值，而且那个端点要连第三方做发现。在这里再算一遍 = **第二份真值**
（本仓最忌讳的东西）+ 在一个纯读端点里触发网络发现
⇒ 不重复算，要看工具集就调那个端点。响应里的 `note` 会把这件事说出来。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from ..config import settings

logger = logging.getLogger(__name__)

#: `unfinished` 的文本前缀 → 桶名。**必须与 `agent/loop.py` 的文案逐字一致**
#: （`tests/test_agent_stats.py::test_reason_prefixes_still_exist_in_loop` 扫源码钉住）。
#: 顺序即优先级：前缀之间目前互不为子串，但保持"长/具体在前"的习惯，避免将来踩坑。
_REASON_BUCKETS: tuple[tuple[str, str], ...] = (
    ("模型调用失败", "llm_error"),
    ("已达到最大工具调用轮次", "iters_exhausted"),
    ("处理超时（超过", "timeout"),
    ("模型没有返回任何内容", "empty_answer"),
)

#: 兜底桶名 —— **非空必报**：它非零只说明一件事：`loop.py` 多了一个/改了文案的
#: 失败分支，而本表没跟上。看 `unfinished_reasons` 的原文就知道是哪一个。
OTHER_BUCKET = "other"

#: 一次统计最多读多少行。纯防御：`trace`/`unfinished` 是 JSON/文本列，跨 SQLite/MySQL
#: 都没法在 SQL 里聚合 ⇒ 聚合只能在 Python 侧做，必须有个上界，
#: 且**超过时如实上报**（`coverage.truncated`），绝不静默截断成"看起来挺小"的样本。
MAX_ROWS = 20000

#: 默认窗口（天）。⚠️ 有默认窗口不是可选项：本端点要**扫全表**（见上），
#: 无窗口的话数据一多就是一次全表 + 全 JSON 反序列化。
DEFAULT_WINDOW_DAYS = 30
MAX_WINDOW_DAYS = 365


def classify_unfinished(text: str) -> str | None:
    """`unfinished` 文案 → 桶名；空串 ⇒ `None`（这一轮正常结束）。

    兜底落在 `OTHER_BUCKET` —— **不要**把它并进任何一个已知桶。
    """
    text = (text or "").strip()
    if not text:
        return None
    for prefix, name in _REASON_BUCKETS:
        if text.startswith(prefix):
            return name
    return OTHER_BUCKET


def _scan_trace(trace: list) -> tuple[int, int, int, int, int, int]:
    """扫一条 `trace`，回 `(calls, failed, with_iter, next_ok, next_fail, ended)`。

    **按扁平时序**扫（`trace` 就是按执行顺序 append 的），不按轮次分组：
    "失败之后**下一笔**怎么样了"在时序上是确定的，而"下一次**轮**"需要轮边界、
    且历史数据没有 `iter` ⇒ 用扁平时序 = 同一套口径能同时覆盖新旧数据。

    - `with_iter`：有多少笔带 `iter`（阶段 1 之后的才有）—— 覆盖范围要用。
    - `ended`：失败之后**这条 turn 就没了**（没有下一笔）⇒ 没得"换招"，
      所以它从 `next_*` 的分母里排除，由调用方按"这轮是否 unfinished"再细分。
    """
    calls = failed = with_iter = 0
    next_ok = next_fail = ended = 0
    prev_failed = False
    for entry in trace or []:
        if not isinstance(entry, dict):
            continue
        calls += 1
        if "iter" in entry:
            with_iter += 1
        ok = bool(entry.get("ok"))
        if not ok:
            failed += 1
        if prev_failed:
            if ok:
                next_ok += 1
            else:
                next_fail += 1
        prev_failed = not ok
    if prev_failed:
        ended = 1
    return calls, failed, with_iter, next_ok, next_fail, ended


def overview(*, tenant_id: str | None = None, days: int = DEFAULT_WINDOW_DAYS) -> dict:
    """窗口内的执行统计。

    `tenant_id=None` ⇒ **全平台**（给超管看总量）；传了就只统计那一个空间（下钻）。

    🔴 只 SELECT 聚合需要的五列，**绝不取 `answer`** —— 那是 `Text` 且可能很长，
    取回来只为统计等于把全表的答案正文读进内存（真正会拖垮这个端点的一步）。
    """
    from ..models.agent import AgentTurn as TurnModel
    from ..models.base import get_meta_session

    # ⚠️ `days or DEFAULT` 会**吞掉 0**（0 是合法入参，语义是"夹到 1 天"）——
    # 用 `is None` 判缺失，别用 truthiness（全仓老坑，见 `crawler-p0-hardening`）。
    days = max(1, min(int(DEFAULT_WINDOW_DAYS if days is None else days), MAX_WINDOW_DAYS))
    cutoff = datetime.now() - timedelta(days=days)

    session = get_meta_session()
    try:
        q = session.query(
            TurnModel.tenant_id,
            TurnModel.iters,
            TurnModel.elapsed_ms,
            TurnModel.unfinished,
            TurnModel.trace,
        ).filter(TurnModel.created_at.isnot(None),
                 TurnModel.created_at >= cutoff)
        if tenant_id:
            # 🔴 下钻条件必须在 `order_by`/`limit` **之前** —— SQLAlchemy 2.x 的
            # `Query.filter()` 遇到已应用的 LIMIT 会直接抛 `InvalidRequestError`
            # （本仓的 SQLAlchemy 开了断言）。这里挪到 limit 前面是**契约**，别调回去。
            q = q.filter(TurnModel.tenant_id == tenant_id)
        rows = q.order_by(TurnModel.created_at.desc()).limit(MAX_ROWS + 1).all()
    finally:
        session.close()

    truncated = len(rows) > MAX_ROWS
    rows = rows[:MAX_ROWS]

    # 交叉校验用的**当前**设置 —— ⚠️ 是"此刻"的值，不是历史那一刻的值：
    # 管理员改过 `agent_max_iters` 之后，历史行的数值判据会跟着变。
    # 所以它只当**交叉校验**（两条独立判据互相印证），不当主判据（主判据是文案）。
    max_iters = max(1, int(settings.agent_max_iters))
    total_timeout_ms = float(settings.agent_total_timeout) * 1000.0

    buckets: dict[str, int] = {name: 0 for _, name in _REASON_BUCKETS}
    buckets[OTHER_BUCKET] = 0
    reasons: dict[str, int] = {}
    totals = {"turns": len(rows), "unfinished": 0, "iters_sum": 0, "elapsed_sum": 0}
    cross = {"iters_exhausted": 0, "timeout": 0}
    cov = {"turns_with_trace": 0, "turns_with_iter": 0}
    tools = {"calls": 0, "failed": 0, "next_ok": 0, "next_fail": 0,
             "ended": 0, "ended_unfinished": 0}
    per_tenant: dict[str, dict] = {}

    for tid, iters, elapsed_ms, unfinished, trace in rows:
        iters = int(iters or 0)
        elapsed_ms = int(elapsed_ms or 0)
        text = (unfinished or "").strip()
        bucket = classify_unfinished(text)
        totals["iters_sum"] += iters
        totals["elapsed_sum"] += elapsed_ms

        t = per_tenant.setdefault(tid or "", {"tenant_id": tid or "", "turns": 0,
                                              "unfinished": 0, "buckets": {}})
        t["turns"] += 1

        if text:
            totals["unfinished"] += 1
            buckets[bucket] += 1
            reasons[text] = reasons.get(text, 0) + 1
            t["unfinished"] += 1
            t["buckets"][bucket] = t["buckets"].get(bucket, 0) + 1
            # 数值判据（并列上报，只做交叉校验）
            if iters >= max_iters:
                cross["iters_exhausted"] += 1
            if elapsed_ms >= total_timeout_ms:
                cross["timeout"] += 1

        entries = trace if isinstance(trace, list) else []
        if entries:
            cov["turns_with_trace"] += 1
        calls, failed, with_iter, n_ok, n_fail, ended = _scan_trace(entries)
        if with_iter:
            cov["turns_with_iter"] += 1
        tools["calls"] += calls
        tools["failed"] += failed
        tools["next_ok"] += n_ok
        tools["next_fail"] += n_fail
        tools["ended"] += ended
        if ended and text:
            tools["ended_unfinished"] += 1

    turns = totals["turns"]
    out_totals = {
        "turns": turns,
        "unfinished": totals["unfinished"],
        "unfinished_ratio": round(totals["unfinished"] / turns, 4) if turns else 0.0,
        "avg_iters": round(totals["iters_sum"] / turns, 2) if turns else 0.0,
        "avg_elapsed_ms": int(totals["elapsed_sum"] / turns) if turns else 0,
    }
    pairs = tools["next_ok"] + tools["next_fail"]
    out_tools = {
        "calls": tools["calls"],
        "failed": tools["failed"],
        "fail_ratio": round(tools["failed"] / tools["calls"], 4) if tools["calls"] else 0.0,
        # "失败了之后换招了吗"：分母是"有下一笔"的失败次数（`ended` 那种没得换）
        "after_failure": {
            "pairs": pairs,
            "next_ok": tools["next_ok"],
            "next_fail": tools["next_fail"],
            "next_ok_ratio": round(tools["next_ok"] / pairs, 4) if pairs else 0.0,
            "turn_ended": tools["ended"],
            "turn_ended_unfinished": tools["ended_unfinished"],
        },
    }
    return {
        "window": {"days": days, "since": cutoff.strftime("%Y-%m-%d %H:%M:%S")},
        "coverage": {
            "turns": turns,
            "turns_with_trace": cov["turns_with_trace"],
            # 🔴 `iter` 是阶段 1 才加进 trace 的 ⇒ **跨轮/分组口径只覆盖这部分轮次**。
            # 把它摆在响应里而不是只写文档：看到"3 条 / 4000 条"就知道历史统计不全。
            "turns_with_iter": cov["turns_with_iter"],
            "row_cap": MAX_ROWS,
            "truncated": truncated,
        },
        "totals": out_totals,
        "buckets": {**buckets, "unfinished_total": totals["unfinished"]},
        "unfinished_reasons": [
            {"text": k, "count": v}
            for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])
        ],
        "cross_check": {
            "max_iters": max_iters,
            "total_timeout_ms": int(total_timeout_ms),
            **cross,
            "note": "数值推导只作交叉校验（主判据是文案）：触顶与最后一轮模型失败"
                    "都可能让 iters 等于上限；且这两个设置取的是**当前值**，"
                    "改过之后历史行会跟着变。",
        },
        "tools": out_tools,
        "per_tenant": sorted(per_tenant.values(),
                             key=lambda d: -d["turns"]),
        "note": "工具集大小不在这里 —— 它是装配期属性，唯一真值是 "
                "GET /api/v1/agent/tools（按空间现算，且要连第三方做发现）。",
    }
