"""批 12 · 效果评估：**口径层**（`agent/eval_report.py`）。

🔴 本文件盯的是四件**静默出错**的事（设计稿 §5）：

1. **判不了 ≠ 判成坏** —— 回放自己抛异常的那几条必须单独一档、**排除出分母**。
   并进"未完成"会把平台故障算成模型不行，而两者的处置方向正好相反。
2. **分母是 `judged` 不是 `total`** —— 用 `total` 算比率等于把"没测出来"当"测出来是坏的"。
3. **`cross_check` 的数值侧也要排除判不了的那些** —— 一条 `iters == max_iters` 的
   `unknown` 行会被误读成"触顶了"，而它压根没跑完。
4. **逐条配对，⛔ 不是两组均值** —— 一侧缺行时**照样出一行**（`None`），
   跳过会让"某一组少跑了几条"从表上整片消失。
"""

from __future__ import annotations

from octoever.agent import eval_report as R
from octoever.agent import stats


def _item(case_id="c1", *, unfinished="", iters=2, elapsed_ms=1000, error="",
          denied_tools=None, answer="答案", trace=None, repeat_idx=0):
    return {"case_id": case_id, "repeat_idx": repeat_idx, "unfinished": unfinished,
            "iters": iters, "elapsed_ms": elapsed_ms, "error": error,
            "denied_tools": denied_tools, "answer": answer,
            "trace": trace or [], "usage": {}, "rounds": []}


# ═══════════════════════════════════════════════════════════
# 1. 分桶：判序 + 复用 stats 的那份前缀表
# ═══════════════════════════════════════════════════════════

def test_空文案就是正常跑完():
    assert R.verdict_of(_item()) == R.COMPLETED_BUCKET


def test_复用_stats的那份前缀表而不是自己再写一份():
    """🔴 `loop.py` 改了文案时，这里必须**跟着**改（同一份表 ⇒ 一起红）。

    自己写一份前缀表的漂移形态是：`stats.py` 报了 `iters_exhausted`，
    评估报告却说"还有其他原因"，两边对同一条记录给出不同解释。
    """
    text = "已达到最大工具调用轮次（8 轮）仍未得出结论。"
    assert R.verdict_of(_item(unfinished=text)) == stats.classify_unfinished(text)
    assert R.verdict_of(_item(unfinished=text)) == "iters_exhausted"


def test_判序_error_先于文案():
    """🔴 这条是**判序**用例，不是文案用例。

    回放这条链自己抛了异常时，那一行的 `unfinished` 可能**压根没被赋值**，
    也可能残留着上一次的部分状态 ⇒ 先看 `error` 才不会把平台故障记成模型原因。
    把两个 `if` 换个顺序，这条立刻红。
    """
    it = _item(unfinished="已达到最大工具调用轮次（8 轮）仍未得出结论。",
               error="RuntimeError: boom")
    assert R.verdict_of(it) == R.UNKNOWN_BUCKET


def test_只有空格的error不算异常():
    assert R.verdict_of(_item(error="   ")) == R.COMPLETED_BUCKET


def test_归不进已知桶的文案落other而不是completed():
    """⚠️ `other` 与 `completed` **不是一回事**：前者说明 `loop.py` 多了失败文案。

    把 `other` 吞成 `completed` 会让"多了一个没人认识的失败分支"长得像"跑得挺好"。
    """
    v = R.verdict_of(_item(unfinished="某个还没人加进前缀表的失败理由"))
    assert v == stats.OTHER_BUCKET
    assert v != R.COMPLETED_BUCKET


# ═══════════════════════════════════════════════════════════
# 2. 汇总：分母 / 三态 / 样本量闸门
# ═══════════════════════════════════════════════════════════

def test_判不了的排除出分母且不进任何桶():
    items = [_item("c1"), _item("c2"), _item("c3", error="Timeout: x")]
    s = R.summarize(items)
    assert s["total"] == 3
    assert s["judged"] == 2
    assert s["unknown"] == 1
    assert R.UNKNOWN_BUCKET not in s["buckets"], "判不了不许出现在分桶里"
    assert sum(s["buckets"].values()) == 2


def test_样本量闸门看的是judged不是total():
    """🔴 4 条跑完 + 3 条判不了 ⇒ **仍然样本不足**。

    用 `total` 当分母的话这里会判成 `enough=True`，然后拿 4 当分母算出一个比率
    —— 而那 4 条根本代表不了那 3 条没测出来的。
    """
    items = [_item(f"c{i}") for i in range(4)] + [_item(f"x{i}", error="e") for i in range(3)]
    s = R.summarize(items)
    assert s["total"] == 7 and s["judged"] == 4
    assert s["enough"] is False


def test_刚好到下限就够():
    s = R.summarize([_item(f"c{i}") for i in range(R.MIN_CASES)])
    assert s["judged"] == R.MIN_CASES
    assert s["enough"] is True


def test_空样本不炸且不够():
    s = R.summarize([])
    assert (s["total"], s["judged"], s["enough"]) == (0, 0, False)
    assert s["iters"] == {"min": 0, "max": 0, "avg": 0}


def test_cross_check只统计跑完了的那些触顶行():
    """🔴 数值侧同样排除 `unknown`。

    一条 `iters == max_iters` 的 `unknown` 行（回放中途炸了）**看起来**就是"触顶"，
    把它算进 `cross_check` 等于给一条没跑完的记录编了一个归因。
    把 `continue` 删掉，这条立刻红。
    """
    items = [
        _item("c1", iters=8),                                          # 触顶 + 正常跑完
        _item("c2", iters=8, unfinished="已达到最大工具调用轮次（8 轮）仍未得出结论。"),
        _item("c3", iters=8, error="boom"),                            # 触顶但**判不了**
        _item("c4", iters=3),
    ]
    s = R.summarize(items, max_iters=8)
    assert s["cross_check"] == {R.COMPLETED_BUCKET: 1, "iters_exhausted": 1}
    assert sum(s["cross_check"].values()) == 2, "判不了的那条不许进 cross_check"


def test_没有max_iters时不给cross_check():
    """⚠️ 没预算就**没有**交叉校验 —— ⛔ 别回落到"读此刻的配置"（那会给过去编归因）。"""
    assert R.summarize([_item(iters=8)], max_iters=None)["cross_check"] == {}
    assert R.summarize([_item(iters=8)])["cross_check"] == {}


def test_denied_tools的三态():
    """🔴 `None`（不知道）与 `[]`（知道、没被拒）是两件事。

    把 `denied_unknown` 写成"`not it['denied_tools']`"会把两者混成一个数，
    而"有没有工具需要人工确认"正是本模块存在的理由所依赖的那个事实。
    """
    items = [_item("c1", denied_tools=None),
             _item("c2", denied_tools=[]),
             _item("c3", denied_tools=["crawl_run"])]
    s = R.summarize(items)
    assert s["denied_unknown"] == 1
    assert s["denied_tools"] == ["crawl_run"]


def test_完全没写denied_tools键也当不知道():
    it = _item("c1")
    it.pop("denied_tools")
    assert R.summarize([it])["denied_unknown"] == 1


def test_耗时与轮次的极值():
    items = [_item("c1", iters=1, elapsed_ms=10), _item("c2", iters=9, elapsed_ms=30)]
    s = R.summarize(items)
    assert s["iters"]["min"] == 1 and s["iters"]["max"] == 9
    assert s["elapsed_ms"]["max"] == 30


# ═══════════════════════════════════════════════════════════
# 3. 逐条配对
# ═══════════════════════════════════════════════════════════

def _cases(*qs):
    """用例按 `c1..cN` 编号（与 `_item` 的默认 id 同一套，⛔ 别从 0 开始 —— 起点
    对不上时，配对表会变成一列 `None`，而那条断言会以"行数不对"的形式报出来，
    长得像是配对逻辑坏了）。"""
    return [{"id": f"c{i + 1}", "seq": i + 1, "question": q} for i, q in enumerate(qs)]


def test_配对按case_id对齐而不是按顺序():
    """🔴 两侧的读取顺序**不一样**（各自的 `items_of` 各有各的排法）也必须配得上。

    按数组下标配对的话，任何一侧顺序变一下就得到一份**假的对应关系** ——
    而它在界面上长得跟真的一模一样。
    """
    a = [_item("c1", answer="a1"), _item("c2", answer="a2")]
    b = [_item("c2", answer="b2"), _item("c1", answer="b1")]
    out = R.compare(a, b, _cases("q1", "q2"))
    assert [(p["case_id"], p["a"]["answer"], p["b"]["answer"]) for p in out["pairs"]] == [
        ("c1", "a1", "b1"), ("c2", "a2", "b2")]


def test_输出顺序跟着case的seq走():
    """配对表要能一行一行对着看 ⇒ 顺序由**评估集**定，⛔ 不由 case_id 排序定。"""
    cases = [{"id": "zz", "seq": 1, "question": "第一"}, {"id": "aa", "seq": 2, "question": "第二"}]
    out = R.compare([_item("aa"), _item("zz")], [], cases)
    assert [p["case_id"] for p in out["pairs"]] == ["zz", "aa"]


def test_一侧缺行时照样出一行():
    """🔴 **⛔ 不许跳过**：跳过会让"B 组少跑了这几条"从表上整片消失，
    而样本量恰恰是这份对照最需要说清楚的事。
    """
    out = R.compare([_item("c1"), _item("c2")], [_item("c1")], _cases("q1", "q2"))
    assert len(out["pairs"]) == 2
    assert out["pairs"][0]["b"] is not None
    assert out["pairs"][1]["b"] is None
    assert out["pairs"][1]["a"] is not None


def test_一侧整组为空也不会把pairs清空():
    out = R.compare([], [], _cases("q1"))
    assert len(out["pairs"]) == 1
    assert out["pairs"][0]["a"] is None and out["pairs"][0]["b"] is None


def test_配对表里不算胜负():
    """🔴 §5.4 诚实条款：这是**配对观察**，不是随机实验。

    出现任何一个"谁更好"的字段，就等于把一份观察包装成了一次结论 ——
    而模型有随机性、两组之间还有时间差，这些前提支撑不起那个结论。
    """
    out = R.compare([_item("c1")], [_item("c1")], _cases("q1"))
    blob = str(out)
    for forbidden in ("winner", "delta", "better", "改善", "胜出", "improved"):
        assert forbidden not in blob, f"配对结果里出现了结论性字段：{forbidden}"


def test_配对那一格把三态原样透出():
    out = R.compare([_item("c1", denied_tools=None)], [_item("c1", denied_tools=["crawl_run"])],
                    _cases("q1"))
    assert out["pairs"][0]["a"]["denied_tools"] is None
    assert out["pairs"][0]["b"]["denied_tools"] == ["crawl_run"]


def test_配对那一格的工具序列来自trace():
    tr = [{"tool": "kb_search"}, {"tool": "crawl_run"}]
    out = R.compare([_item("c1", trace=tr)], [], _cases("q1"))
    assert out["pairs"][0]["a"]["tools"] == ["kb_search", "crawl_run"]


def test_重复次数大于一的时候不取平均():
    """⚠️ v1 恒 R=1，但**未来 R>1 时**这条纪律必须已经在了。

    取平均会抹掉"同一配置两次结果不同"—— 而那本身就是结论（§5.4 第 1 条）。
    这里让同一条 case 在 A 侧出现两次（`repeat_idx` 相同但落了两行），
    必须**并排两行**，⛔ 不是一行平均值。
    """
    a = [_item("c1", answer="第一次"), _item("c1", answer="第二次")]
    out = R.compare(a, [], _cases("q1"))
    assert len(out["pairs"]) == 2
    assert [p["a"]["answer"] for p in out["pairs"]] == ["第一次", "第二次"]


def test_没跑过的case也要出现在配对表里():
    out = R.compare([], [_item("c1")], _cases("q1", "q2"))
    assert [p["case_id"] for p in out["pairs"]] == ["c1", "c2"]
    assert out["pairs"][1]["a"] is None and out["pairs"][1]["b"] is None


def test_compare带上垫片不炸():
    assert R.compare([], [], [])["pairs"] == []
    assert R.compare(None, None, None)["pairs"] == []


def test_下限跟着口径层走():
    assert R.MIN_CASES == 5
    assert R.compare([], [], [])["min_cases"] == R.MIN_CASES
