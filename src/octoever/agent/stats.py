"""智能调度的执行统计 —— 平台侧的**开闸依据**，不是业务功能。

设计见 `docs/archive/agent-cockpit-plan.md`（阶段 1 §1.3）。一句话：**"任务做不完"到底是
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
from . import control

logger = logging.getLogger(__name__)

#: `unfinished` 的文本前缀 → 桶名。**必须与 `agent/loop.py` 的文案逐字一致**
#: （`tests/test_agent_stats.py::test_reason_prefixes_still_exist_in_loop` 扫源码钉住）。
#: 顺序即优先级：前缀之间目前互不为子串，但保持"长/具体在前"的习惯，避免将来踩坑。
_REASON_BUCKETS: tuple[tuple[str, str], ...] = (
    ("模型调用失败", "llm_error"),
    ("已达到最大工具调用轮次", "iters_exhausted"),
    ("处理超时（超过", "timeout"),
    ("模型没有返回任何内容", "empty_answer"),
    # 🆕 2026-09-28：第五条失败分支 —— 「挂起等采集」**没有等到结果**（超期 / 用户点
    # 「跳过等待，继续」）。它此前**一条都不落**（`_note_awaited` 只把这件事注入了模型上下文），
    # 于是本轮在库里长得跟「正常答完」一模一样 ⇒ 对话屏与通知标题把「模型说它不知道」
    # 渲染成「✅ 任务已完成」。这一桶非零**不是故障**，是「有几轮是在不知道的情况下答的」。
    # ⚠️ 它**天生被低估**：报障之前那些历史行同样没有这一列（与 `cross_check` 里
    # 「存量行多 ⇒ 桶偏小」是同一件必须说出来的事）。
    ("等待的采集没有结果", "await_unknown"),
    # 🆕 2026-10-05：**等到了**结果、但这一轮的内容**一个字都没读出来**
    # （`loop._AWAIT_UNREAD`：源只留快照 + 预读没读到 + 模型自己也没去读）。
    # 🔴 它必须与 `await_unknown` **分成两桶**：那一桶说的是"没等到"，这一桶说的是
    # "等到了却没读" —— 前者要查采集为什么没结束，后者要查内容为什么没到模型手上，
    # 处置方向相反。合并起来这个数就只能回答"有几轮没给出正常结论"，回答不了
    # 「2026-10-05 那次报障到底还有没有在发生」—— 而那正是加这一桶的唯一理由。
    ("等待的采集有结果，但这一轮的数据没有被读出来", "await_unread"),
    # 🆕 批 11：📌 **非失败**结局 —— 平台政策判定这次调用不该继续，任务被终止。
    # 🔴 它**必须有自己的桶**，⛔ 不能落 `other`：`other` 的语义是「我们没给它分类」，
    # 而这条是**有意的、可解释的**终止 —— 混进去就等于让「政策拦了几次」永远查不到
    # （而这正是本批**唯一**要回答的运营问题）。
    # ⚠️ 文案是 `control.POLICY_ABORT_NOTE`（一个常量两个消费者）⇒ 这里的前缀必须
    # **逐字**是它。`tests/test_agent_stats.py::test_policy_abort_note_is_bucketed`
    # 按**值**钉这一条（扫字面量那条判据看不见引用形式，理由见 `loop.py` 那处注释）。
    (control.POLICY_ABORT_NOTE, "policy_abort"),
)

#: 兜底桶名 —— **非空必看**。它非零有**两个来源**，靠 `unfinished_reasons` 的原文分得开：
#:   ① `loop.py` 多了一个/改了文案的**失败**分支，而 `_REASON_BUCKETS` 没跟上 —— 这是故障；
#:   ② **非失败结局**：用户主动终止/暂停、HITL 待批、等采集、上下文超限降级交出部分答案 ——
#:      这些本来就该落这里，**不是**故障（它们不是"失败"，只是"没给出正常结论"）。
#: 🔴 第 ② 类由 `tests/test_agent_stats.py::NON_FAILURE_UNFINISHED` **逐条显式声明**，
#: 并由 `test_every_unfinished_literal_is_bucketed_or_declared` 守**完整性**：
#: 新加一条 `unfinished` 文案而两处都不登记 ⇒ 当场红。
#: ⚠️ 本条此前写的是「它非零**只**说明一件事」—— **那是错的**（2026-10-04 核出：
#: 上面第 ② 类同样落这里）⇒ 别再把 `other` 读成纯故障信号。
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

    🔴 只 SELECT 聚合需要的六列，**绝不取 `answer`** —— 那是 `Text` 且可能很长，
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
            # 🆕 该行**落库的**本轮轮次上限（`models/agent.py::AgentTurn.max_iters`）。
            # 🔴 「触顶」的数值判据必须用它，**不许**用当前的 `settings.agent_max_iters`
            # —— `loop.py:1251-1255` 写下了理由：读时现取的话配置一改，
            # 历史行的分桶就全错，而「是轮次不够」与「是模型故障」的处置方向**相反**。
            TurnModel.max_iters,
            # 🆕 孪生列：该行**落库的**总预算（毫秒）。理由逐字同上
            # （`loop.py` 里那两处 `total_timeout_ms` 的注释），⛔ 别再回落
            # `settings.agent_total_timeout`。
            TurnModel.total_timeout_ms,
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

    buckets: dict[str, int] = {name: 0 for _, name in _REASON_BUCKETS}
    buckets[OTHER_BUCKET] = 0
    reasons: dict[str, int] = {}
    totals = {"turns": len(rows), "unfinished": 0, "iters_sum": 0, "elapsed_sum": 0}
    cross = {"iters_exhausted": 0, "timeout": 0,
             # 🔴 「这次判定到底覆盖了多少行」—— 与 `turns_with_iter` 同一个理由：
             # `0` 不等于"没问题"。上限未知的行**判不了**，数量必须并列上报，
             # 否则「存量行多 ⇒ `iters_exhausted` 变小」会被读成「最近变好了」。
             "iters_judged": 0, "iters_unknown": 0,
             # 🆕 同上，这一对是**预算**那一侧的覆盖率。两条数值判据现在**完全同构**
             # （都按每行落库的值判、都把判不了的行数报出来）。
             "timeout_judged": 0, "timeout_unknown": 0}
    cov = {"turns_with_trace": 0, "turns_with_iter": 0}
    tools = {"calls": 0, "failed": 0, "next_ok": 0, "next_fail": 0,
             "ended": 0, "ended_unfinished": 0}
    per_tenant: dict[str, dict] = {}

    for tid, iters, elapsed_ms, unfinished, trace, row_max_iters, row_timeout_ms in rows:
        iters = int(iters or 0)
        elapsed_ms = int(elapsed_ms or 0)
        # `<= 0` = **未知**（加 `max_iters` 列之前的存量行；迁移刻意不回填 ——
        # 按当前配置替它们编一个上限，正是这列要消灭的「看起来精确的错数」）。
        row_max = int(row_max_iters or 0)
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
            # 🔴 用**该行落库的**上限。`row_max <= 0` = 未知 ⇒ **不参与**，
            # **也不回落 `settings`**（`loop.py:1255`：「存量轮次的这一列是 `0` = 未知，
            # 读侧不许当 0 参与分桶」）。判不了的行数照实记 —— 见 `cross` 的注释。
            if row_max > 0:
                cross["iters_judged"] += 1
                if iters >= row_max:
                    cross["iters_exhausted"] += 1
            else:
                cross["iters_unknown"] += 1
            # 🆕 预算那一侧，判据**逐字同款**：拿**该行落库的**预算比 `elapsed_ms`。
            # 🔴 `row_budget <= 0` = 未知（加列之前的存量行）⇒ 不参与、**也不回落
            # `settings`** —— 回落就等于把这一列要消灭的缺陷（配置一改、历史判据就变）
            # 原样请回来，而且这次是**静默**的（`0` 与"没超时"长得一样）。
            row_budget = int(row_timeout_ms or 0)
            if row_budget > 0:
                cross["timeout_judged"] += 1
                if elapsed_ms >= row_budget:
                    cross["timeout"] += 1
            else:
                cross["timeout_unknown"] += 1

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
            # 🆕 2026-10-21：每条原文带 **`bucket`** —— 界面把它挂到对应的桶行上
            # （「为什么做不完」那八行可展开看自己的原文）。
            # 🔴 它**必须由服务端给出**：前端自己按前缀分类就是**第二份分类表**，
            # 而 `_REASON_BUCKETS` 改一个字之后，那张表不会跟着改、也不会报错 ——
            # 原文明细存在的理由正是"发现多了一个没归类的说法"，它自己不能先猜一遍。
            # ⚠️ 用的是**同一个** `classify_unfinished()`（对非空文本幂等），
            # ⛔ 不在这里另写一份前缀表。
            {"text": k, "count": v, "bucket": classify_unfinished(k)}
            for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])
        ],
        "cross_check": {
            # ⚠️ **仅作参照**：这是**此刻配置的**总预算，**不是**判定用的那个数 ——
            # 判定一律用**每行落库的** `AgentTurn.total_timeout_ms`（同 `iters_exhausted`）。
            # 键名里那个 `_configured` 就是用来让读的人**一眼**看出它不解释 `timeout`。
            "total_timeout_ms_configured": int(float(settings.agent_total_timeout) * 1000),
            **cross,
            "note": "数值推导只作交叉校验（主判据是文案）：触顶与最后一轮模型失败"
                    "都可能让 iters 等于上限。`iters_exhausted` 按**每行落库的**上限判定"
                    "⇒ 改 `agent_max_iters` **不会**再改变历史行的分桶；"
                    "`iters_unknown` 是上限未知（加 `max_iters` 列之前的存量行）"
                    "**判不了**的行数 —— 它非零时 `iters_exhausted` 偏小，别读成「没有触顶」。"
                    "🆕 `timeout` 与 `iters_exhausted` 现在**完全同构**：同样按**每行落库的**"
                    "预算判定，同样把判不了的行数报在 `timeout_unknown` 里"
                    "⇒ 改 `agent_total_timeout` **不会**再改变历史行，"
                    "而 `timeout_unknown` 非零时 `timeout` 偏小，别读成「没有超时」。",
        },
        "tools": out_tools,
        "per_tenant": sorted(per_tenant.values(),
                             key=lambda d: -d["turns"]),
        "note": "工具集大小不在这里 —— 它是装配期属性，唯一真值是 "
                "GET /api/v1/agent/tools（按空间现算，且要连第三方做发现）。",
    }
