"""效果评估（批 12）的**口径层** —— 分桶 / 三态 / 逐条配对 / 样本量闸门。

📐 权威稿：`docs/archive/agent-effect-evaluation-design.md` §5（口径）与 §3.4 / §5.5（下限）。

🔴 **本模块只产出对照，⛔ 不产出结论**（设计稿 §5.4 的诚实条款）：
模型有随机性、两组之间还有**时间差**（A 先跑 B 后跑）、"哪边好"**由人判**。
⇒ 任何在这里算"胜出方 / 改善幅度 / 显著性"的改动都是**超范围**的，
它会把一份**配对观察**包装成一次**随机实验**。

## 三条口径（各自都会静默出错，所以各有一段）

1. **主判据是文案不是轮数**（§5.1）。`iters` 高**从来不等于**"该加轮次"：
   `loop.py` 的触顶与"最后一轮模型调用失败"都满足 `iters == max_iters`，
   而两者的处置方向**正好相反**。⇒ 分桶走 `agent/stats.py::classify_unfinished`
   （**同一份**文本前缀表，⛔ 不在这里重写一份），数值只做并列的 `cross_check`。
2. **判不了 ≠ 判成坏**（§5.2）。回放这条链自己抛了异常 ⇒ 单独一档 `unknown`，
   **排除出分母**，⛔ 绝不并进"未完成"（那会把平台故障算成模型不行）。
3. **逐条配对，⛔ 不是两组均值**（§5.3）。问题难度不同 ⇒ 均值差可能**全部**来自
   难度分布。配对把难度消掉（同一条问题对同一条问题）。
"""

from __future__ import annotations

from . import stats

#: 低于这个样本量**只显示"样本不足"，不给任何比率**（§5.5）。
#:
#: 理由：5 条以下的百分比是**假精度**。本仓实测 133 条里只有 7 条归因样本，
#: 分母是 7 时算出「57.1%」这种数字只会误导人 —— 而它看起来比"样本不足"权威得多。
MIN_CASES = 5

#: 「判不了」那一档的桶名（§5.2）。**不是**失败，也**不是**成功 —— 是"没测出来"。
UNKNOWN_BUCKET = "unknown"

#: 跑完且没出问题的桶名。⚠️ 与 `stats.OTHER_BUCKET` **不是一回事**：
#: 那个是"分了但归不进已知桶"（说明 `loop.py` 多了失败文案），这个是"正常结束"。
COMPLETED_BUCKET = "completed"

#: 人工评分的三档（§5.4「哪边好由人看」）。`""` = 还没评，⛔ 不是第四档。
#: 🔴 三档**等距**、**不换算成分数**：一旦加权求和，"人评"就变成了一个
#: 平台算出来的结论 —— 而那正是本模块抬头禁止的事。
RATINGS = ("good", "fair", "bad")


def verdict_of(item: dict) -> str:
    """一条回放结果的**成效分桶**。

    判序（⛔ 不能换）：
    1. `error` 非空 ⇒ `unknown`。**先于任何文案判断** —— 回放这条链自己抛了，
       那一行 `unfinished` 根本不可信（它可能压根没被赋值）。
    2. `unfinished` 文案 ⇒ 交给 `stats.classify_unfinished`（**同一份前缀表**）。
    3. 都没有 ⇒ `completed`。

    ⚠️ 三态在这里的落点：`unfinished` **空串** 表示"正常结束"，
    而不是"没采到" —— 因为 `loop.run_agent` 每一条返回路径都会写它
    （写不出答案时会兜一句「模型没有返回任何内容」）。⇒ 空串是**已知的**。
    """
    if str((item or {}).get("error") or "").strip():
        return UNKNOWN_BUCKET
    bucket = stats.classify_unfinished((item or {}).get("unfinished") or "")
    return bucket or COMPLETED_BUCKET


def summarize(items: list[dict], *, max_iters: int | None = None) -> dict:
    """把一组回放条目收成**对照用的一份**（分桶计数 + 数值并列 + 覆盖率）。

    `max_iters`：**这次回放用的**轮数预算（来自 `config_snapshot`，⛔ **不是**读
    "此刻的设置"）。只有它才使得出 `cross_check` —— 用当前设置去解释历史回放的
    `iters == max_iters`，等于给过去**编造**归因（与 `agent_turns.max_iters`
    那一列的存在理由逐字同源）。

    ⚠️ **它是 run 级的、不是条级的**：一次回放内 `max_iters` 理论上可以被人改配置
    改掉，那时后几条的 `cross_check` 就是错的。如实登记：回放是串行短跑（20 条 ≈ 5 分钟），
    真要较真得给 `agent_eval_items` 补一列 —— ⛔ 现在没补，**别假装它是对的**。
    """
    items = list(items or [])
    buckets: dict[str, int] = {}
    for it in items:
        b = verdict_of(it)
        buckets[b] = buckets.get(b, 0) + 1

    # 🔴 **判不了的那一档排除出分母**（§5.2）：它既不是成功也不是失败。
    unknown = buckets.pop(UNKNOWN_BUCKET, 0)
    judged = len(items) - unknown

    # 数值并列：`cross_check` 只在**两个数都有**的时候才有意义。
    cross: dict[str, int] = {}
    if max_iters:
        for it in items:
            if verdict_of(it) == UNKNOWN_BUCKET:
                continue
            if int(it.get("iters") or 0) == int(max_iters):
                b = verdict_of(it)
                cross[b] = cross.get(b, 0) + 1

    iters = [int(it.get("iters") or 0) for it in items]
    elapsed = [int(it.get("elapsed_ms") or 0) for it in items]
    # 🆕 人工评分的**描述性计数**（可选评分 ⇒ 必须同时给覆盖度）。
    # 🔴 `unrated` 要显式给出：只报"好 2 / 一般 1"会让 3 条已评看起来像评了全部。
    human = {k: sum(1 for it in items
                    if str(it.get("rating") or "") == k) for k in RATINGS}
    human["rated"] = sum(human.values())
    human["unrated"] = len(items) - human["rated"]
    return {
        "total": len(items),
        # 🔴 `judged` 才是分母。⛔ 别用 `total` 去算比率。
        "judged": judged,
        "unknown": unknown,
        "buckets": buckets,
        # 🔴 **低于下限时读侧只许显示"样本不足"**，⛔ 一律不给比率 ——
        # 判据是 `judged`（分母），⛔ 不是 `total`。
        "enough": judged >= MIN_CASES,
        # 触顶（`iters == max_iters`）的条目**按成效分桶**并列 —— 这正是
        # "文案为主、数值并列"的落点：两边不一致时（数值触顶但文案不是触顶）
        # 说明那条是**模型故障**被数值口径误记成了"轮次不够"。
        "cross_check": cross,
        "iters": {"min": min(iters) if iters else 0, "max": max(iters) if iters else 0,
                  "avg": round(sum(iters) / len(iters), 2) if iters else 0},
        "elapsed_ms": {"max": max(elapsed) if elapsed else 0,
                       "avg": round(sum(elapsed) / len(elapsed), 1) if elapsed else 0},
        # 三态上报（§5.2）：`None` = 这一组里有行**没采到** `denied_tools`。
        # ⛔ 别在下面把它算成 0 —— "不知道有没有被拒"与"一次都没被拒"是两件事。
        "denied_unknown": sum(1 for it in items if it.get("denied_tools") is None),
        "denied_tools": sorted({t for it in items
                                for t in (it.get("denied_tools") or [])}),
        # 🔴 只计数，⛔ 不算分、不算胜负（见 `RATINGS` 那段）。覆盖度 `rated/unrated`
        # 与三档计数**必须同时出现**：缺了覆盖度，两个"1 好"分不清是评了 2 条还是 20 条。
        "human": human,
    }


def compare(items_a: list[dict], items_b: list[dict],
            cases: list[dict]) -> dict:
    """把两次回放**逐条配对**（设计稿 §5.3）。

    `cases` 是评估集的用例（按 `seq`），**顺序即输出顺序** —— 配对表要能让人
    一行一行对着看，⛔ 不按 case_id 重排（那会让两次回放的读序看起来无关）。

    **分组键**：`(case_id, repeat_idx)`。同一条 case 在两侧各取**各自 run** 的结果。

    🔴 配对表**只并排放事实**，⛔ 不算 `delta`、"改善"、"胜出"：
    §5.4 那条诚实条款说得很清楚 —— 这是**配对观察**，"哪边好"由人判。

    ⚠️ **重复次数 R > 1 时同一条 case 会有多行**：那时这里会**并排放全部行**
    （不聚合、不取平均）—— v1 恒 R=1，所以今天就一对一。⛔ 别为了"整齐"取平均：
    平均值会**抹掉**"同一配置两次结果不同"这个本身就是结论的事实。
    """
    idx_a: dict[tuple, list[dict]] = {}
    idx_b: dict[tuple, list[dict]] = {}
    for it in items_a or []:
        idx_a.setdefault((it["case_id"], int(it.get("repeat_idx") or 0)), []).append(it)
    for it in items_b or []:
        idx_b.setdefault((it["case_id"], int(it.get("repeat_idx") or 0)), []).append(it)

    pairs = []
    keys = set(idx_a) | set(idx_b)
    for case in cases or []:
        # 这一条 case 上出现过的全部重复序号（两边取并集）。
        reps = sorted({k[1] for k in keys if k[0] == case["id"]}) or [0]
        for rep in reps:
            rows_a = idx_a.get((case["id"], rep), [])
            rows_b = idx_b.get((case["id"], rep), [])
            # ⚠️ 一侧缺行时**照样出一行**（`None`），⛔ 不跳过：
            # 跳过会让"某一组少跑了这几条"从表上**整片消失**，
            # 而样本量恰恰是这份对照最需要说清楚的事。
            for k in range(max(1, len(rows_a), len(rows_b))):
                a = rows_a[k] if k < len(rows_a) else None
                b = rows_b[k] if k < len(rows_b) else None
                pairs.append({
                    "case_id": case["id"], "seq": int(case.get("seq") or 0),
                    "question": case.get("question") or "", "repeat_idx": rep,
                    "a": None if a is None else _pair_row(a),
                    "b": None if b is None else _pair_row(b),
                })
    return {"pairs": pairs, "min_cases": MIN_CASES}


def _pair_row(it: dict) -> dict:
    """配对表里一侧的一格。**只放事实**，⛔ 不算 delta（见 `compare` docstring）。"""
    return {
        # 🔴 评分接口的**写入键**：界面逐格打分要拿它。⛔ 别用 `(case_id, side)`
        # 自己拼一个 —— 那在 R > 1 时会指到错的那一行。
        "item_id": it.get("id") or "",
        "verdict": verdict_of(it),
        "unfinished": it.get("unfinished") or "",
        "iters": int(it.get("iters") or 0),
        "elapsed_ms": int(it.get("elapsed_ms") or 0),
        "answer": it.get("answer") or "",
        # 工具序列：按 `trace` 的 `iter` 排（⚠️ 同一轮里可能有多次调用，
        # 排序键是 `(iter, 出现顺序)` —— `trace` 本来就是按这个顺序追加的）。
        "tools": [str(r.get("tool") or "") for r in (it.get("trace") or [])
                  if isinstance(r, dict)],
        "usage": it.get("usage") or {},
        # 🔴 三态原样透出（`None` = 不知道），⛔ 不在这里 `or []`。
        "denied_tools": it.get("denied_tools"),
        "error": it.get("error") or "",
        # 人工评分：`""` = 还没评；谁评的只作为归属事实并排显示，⛔ 不产生结论。
        "rating": str(it.get("rating") or ""),
        "rated_by": it.get("rated_by") or "",
        "rated_at": it.get("rated_at"),
    }
