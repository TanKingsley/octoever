"""智能调度执行统计（`agent/stats.py` + `GET /api/v1/admin/agent/stats`）。

这个文件守四件事，每件都对应一个"数字会骗人"的方向：

1. **四个失败分支都要分得开**。旧口径只认"触顶/超时"两个 —— 而
   `loop.py:488`（模型调用失败）和 `:541`（空答案）会**静默漏掉**，
   于是"模型坏了"会被读成"任务做不完、需要加轮次/上规划器"，把结论引向错误的方向。
2. 🔴 **主判据必须是文案，不是数值**。`iters >= max_iters` 在"最后一轮模型失败"时
   也成立 ⇒ 数值判据会把模型故障记成触顶。本文件用一条**专门构造两判据矛盾**的
   用例把这个决定钉住（`test_llm_error_on_last_round_is_not_iters_exhausted`）。
3. **兜底桶 + 原文明细必须都活着**：`loop.py` 将来加了第五个分支、或有人改了措辞，
   后果只能是"计数掉进 `other` 且原文看得见"，**不能是静默消失**。
4. **覆盖范围要自报**：`iter` 是后加的 ⇒ 跨轮口径只覆盖一部分轮次，
   响应里必须带着这个数字，否则读的人会把它当全量。

🔴 每条标了「变异」的用例都做过变异验证 —— 本仓铁律：**没红的用例是空用例**。
"""

from __future__ import annotations

import ast
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from octoever.agent import control, stats
from octoever.config import settings

LOOP_SRC = Path(__file__).resolve().parent.parent / "src" / "octoever" / "agent" / "loop.py"
CONTROL_SRC = LOOP_SRC.with_name("control.py")

TENANT = "default"

#: `loop.py` **五处** `unfinished` 的**真实文案**（与源码逐字一致的形态）。
TEXT_LLM_ERROR = "模型调用失败：ConnectionError('boom')"
TEXT_ITERS = ("已达到最大工具调用轮次（4 轮）仍未得出结论。"
              "以下是已取得的证据，请提问更聚焦一些。")
TEXT_TIMEOUT = "处理超时（超过 240 秒）。以下是已完成部分的回答，可以追问以继续。"
TEXT_EMPTY = "模型没有返回任何内容，请重试或换一种问法。"
#: 🆕 第五条（2026-09-28）：被一个**没结果**的等待唤醒 ⇒ 这一轮的答案天生残缺。
#: ⚠️ 这一档与上面四条**来源不同**：那四条是"本轮自己出了故障"，这条是
#: "本轮诚实地回答了它不知道" —— 而它在库里长得和正常答完一模一样，正是用户报障的成因。
TEXT_AWAIT = "等待的采集没有结果（你选择了不等）。以下是基于未知情况给出的回答。"
#: 🆕 第六条（2026-10-05 用户报障「跑完了之后就跑完了，没有任何反馈」）：**等到了**结果、
#: 但这一轮的内容**一个字都没到模型手上**（源只留快照 + 服务端预读没读到 + 模型自己也没读）。
#: 🔴 它与第五条**必须分成两桶**：第五条是"没等到"（要查采集为什么没结束），
#: 这一条是"等到了却没读出来"（要查内容为什么没到模型手上）—— 处置方向相反。
TEXT_AWAIT_UNREAD = "等待的采集有结果，但这一轮的数据没有被读出来。以下是未包含采集内容的回答。"


def _seed(*, unfinished: str = "", iters: int = 1, elapsed_ms: int = 1000,
          trace: list | None = None, tenant_id: str = TENANT,
          age_days: float = 0.0, created_at: datetime | None = None,
          max_iters: int = 0, total_timeout_ms: int = 0) -> str:
    """直接落一行 `agent_turns`。

    走模型而不是 `AgentConversationStore.append_turn` —— 后者把 `created_at`
    钉成"此刻"且要求先有线程，而本文件要控的是**窗口**、`iters`、`elapsed_ms`
    与 `trace` 的任意组合（`age_days` 就是为此）。

    ⚠️ `max_iters` / `total_timeout_ms` **默认 0 = 未知**，这是**存量行**的真实形态
    （加列之前的行都没有它们，迁移刻意不回填）⇒ 数值判据会跳过。要测「触顶」或
    「超时」那两条路，必须**显式**传一个正数 —— 🔴 而这同时也是本文件最容易写出的
    空用例：两个参数都吃默认值时，两条数值判据**都跳过**，用例照样绿。
    """
    import uuid

    from octoever.models.agent import AgentTurn
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        row = AgentTurn(
            id=uuid.uuid4().hex[:12],
            tenant_id=tenant_id,
            conversation_id=uuid.uuid4().hex[:12],
            seq=1,
            question="q", answer="a",
            trace=list(trace or []),
            unfinished=unfinished,
            iters=iters,
            elapsed_ms=elapsed_ms,
            max_iters=max_iters,
            total_timeout_ms=total_timeout_ms,
            created_at=created_at or (datetime.now() - timedelta(days=age_days)),
        )
        session.add(row)
        session.commit()
        return row.id
    finally:
        session.close()


def _entry(tool: str, ok: bool, *, it: int | None = 0) -> dict:
    """一笔 trace —— 与 `loop.py` 的 `trace.append` 同形。"""
    e = {"tool": tool, "args": "x=1", "ok": ok, "elapsed_ms": 10, "summary": "s"}
    if it is not None:
        e["iter"] = it
    return e


# ═══════════════════════════════════════════════════════════
# 0. 硬耦合钉死：文案改了必须两处一起改
# ═══════════════════════════════════════════════════════════

def test_reason_prefixes_still_exist_in_loop():
    """🔴 分桶前缀与 `loop.py` 的文案是**硬耦合** —— 扫源码钉住。

    为什么用文本扫而不是 AST：这些是 **f-string 的片段**（`f"模型调用失败：{e}"`），
    AST 取到的常量会把插值一起带进来，脆弱且难读；而"这两段字符串还在一处"正是
    我们唯一要保证的事。

    变异：把 `stats._REASON_BUCKETS` 里任一前缀改掉（或 `loop.py` 里改文案）⇒ 变红。
    """
    # 🔴 **两个文件都要扫**：批 11 起，`unfinished` 的文案可以住在
    # `agent/control.py`（`POLICY_ABORT_NOTE` —— 一个常量两个消费者，见那边的注释）。
    # ⚠️ 只扫 `loop.py` 的话，那条前缀会因为"文案搬了家"而红，而**文案并没有改** ——
    # 那会逼着人把常量拆回字面量，正好是反方向。
    src = "\n".join(p.read_text(encoding="utf-8") for p in (LOOP_SRC, CONTROL_SRC))
    for prefix, bucket in stats._REASON_BUCKETS:
        assert prefix in src, (
            f"分桶前缀「{prefix}」（桶 {bucket}）在 agent/loop.py 与 agent/control.py 里"
            "都找不到了 —— 要么是文案改了（两处必须一起改），要么是这个失败分支被删了"
            "（那就要把桶也删掉，别留一个永远为 0 的桶）"
        )
    # 兜底桶不得与任何已知前缀同名，否则 `classify_unfinished` 的分支会互相遮蔽
    assert stats.OTHER_BUCKET not in {name for _, name in stats._REASON_BUCKETS}


def test_policy_abort_note_is_bucketed():
    """🔴 批 11：政策终止的文案（`control.POLICY_ABORT_NOTE`）**必须有自己的桶**。

    为什么单开一条**按值**判的用例，而不是指望上面那条扫字面量的完整性判据：
    那个常量在 `loop.py` 里是**引用**（`unfinished = control.POLICY_ABORT_NOTE`），
    `_take` 虽然会去解它，但**解的是"这条文案进没进 `out`"**，进 `out` 之后仍需
    在桶表或豁免清单里 —— 而它现在**两个都可能在**（豁免清单也会放行）。
    ⇒ 这一条把"它可以落进豁免清单从而没有桶"这条退路**堵死**：
    政策终止是本批唯一要回答的运营问题，落 `other` 等于答不出来。

    变异：把它从 `_REASON_BUCKETS` 删掉 ⇒ 变红（此时它落 `OTHER_BUCKET`）。
    """
    assert stats.classify_unfinished(control.POLICY_ABORT_NOTE) == "policy_abort"
    assert not any(control.POLICY_ABORT_NOTE.startswith(p)
                   for p, _reason in NON_FAILURE_UNFINISHED), (
        "政策终止的文案被列进了**豁免清单** —— 那它就允许没有桶了，与本条冲突。\n"
        "⇒ 政策拦截了几次是本批唯一要回答的运营问题，它**必须**有桶、不许豁免。"
    )


def test_classify_unfinished_basics():
    """六桶各归各位；空串 ⇒ `None`（正常结束，不是失败）。

    🆕 第五桶（`await_unknown`）的**两档都在同一个桶里**：`user_skip` 与 `deadline`
    前缀相同、只在括号里分岔 —— 分不分得开取决于统计要不要那个粒度，
    现在不要（要的是「有几轮是在不知道的情况下答的」）。
    🆕 第六桶（`await_unread`，2026-10-05）：**等到了**结果却没读出来，与第五桶方向相反。
    变异：把 `_REASON_BUCKETS` 里那一条删掉 ⇒ 落到 `other` ⇒ 变红
    （同时 `test_reason_prefixes_still_exist_in_loop` 不再扫它）。
    """
    assert stats.classify_unfinished("") is None
    assert stats.classify_unfinished("   ") is None
    assert stats.classify_unfinished(TEXT_LLM_ERROR) == "llm_error"
    assert stats.classify_unfinished(TEXT_ITERS) == "iters_exhausted"
    assert stats.classify_unfinished(TEXT_TIMEOUT) == "timeout"
    assert stats.classify_unfinished(TEXT_EMPTY) == "empty_answer"
    assert stats.classify_unfinished(TEXT_AWAIT) == "await_unknown"
    assert stats.classify_unfinished(TEXT_AWAIT_UNREAD) == "await_unread", (
        "「等到了却没读出来」掉出了自己的桶 —— 那两个数要查的方向相反（一个查采集为什么"
        "没结束、一个查内容为什么没到模型手上），合并起来就只剩一个既不能回答报障有没有"
        "复发、也不能回答采集健康度的数字")
    assert stats.classify_unfinished(
        "等待的采集没有结果（已超过等待时限）。以下是基于未知情况给出的回答。"
    ) == "await_unknown", "超期那一档掉出了本桶（两档只差括号里的半句，前缀是同一个）"
    assert stats.classify_unfinished("以后新加的某种失败") == stats.OTHER_BUCKET


#: 🔴 **V6 非失败结局豁免清单** —— 这些 `unfinished` 文案**故意没有桶**，它们落
#: `other` 是对的：用户自己按的终止/暂停，或平台在等外部信号，都不是故障。
#:
#: ⚠️ **往这里加一条 = 明确宣布「这不是平台或模型的故障」** —— 右边那列必须写清
#: 为什么，因为它是这张表存在的唯一意义：把"我没有分类"和"我判定它不是故障"
#: 这两件事**分开**。⛔ 别为了消红把真故障塞进来。
NON_FAILURE_UNFINISHED: tuple[tuple[str, str], ...] = (
    ("这次调用的上下文超出了模型的容量",
     "provider 真的拒了，但平台**降级交出部分答案**并如实说明 ⇒ 是已披露的残缺，不是静默失败"),
    ("任务已被终止", "用户（或管理员）主动终止 —— 长任务本来就要能停下来"),
    ("任务在等待人工确认", "HITL 挂起：等用户点「批准」，从断点继续"),
    ("任务正在等待采集完成", "等采集回来，是正常的异步等待，不是等待超时那一档"),
    ("任务已暂停", "用户主动暂停，界面上有「恢复」按钮"),
)


#: 赋值右值里**不含文案**、且是**合法**的形状 —— 只登记类型名，不登记内容。
#: `_await_unfinished(...)`（`Call`）就是那一处。⛔ 往这里加一项等于宣布
#: 「这种写法里不可能藏文案」；加之前先确认它真的取不到字符串。
_NON_LITERAL_RHS: frozenset[str] = frozenset({"Call"})

#: `unfinished = <模块>.<常量>` 里允许被解引用的模块。🔴 **刻意短** ——
#: 每加一个都等于允许文案再搬一个地方；而文案搬得越远，"改文案忘了改桶"越难发现。
#: ⚠️ 值必须是**真的模块对象**（`_take` 拿 `getattr` 去解），不是名字字符串。
_RESOLVABLE_MODULES: dict[str, object] = {"control": control}


def _unfinished_literals(src: str) -> tuple[dict[str, int], set[str]]:
    """抠出 `loop.py` 里**每一条**写进 `unfinished`（或 `*UNFINISHED*` 常量）的文案。

    返回 `(文案 → 行号, 没认出来的右值形状)`。第二个返回值是**完整性自检**：
    走查只认下面那几种形状，碰到别的就登记下来，由调用方断言它落在
    `_NON_LITERAL_RHS` 里 —— 否则"换一种写法写文案"会**静默**逃出本判据，
    而那正是本判据唯一要拦的事。

    🔴 **这一条必须用 AST，上面那条用文本扫** —— 两条问的不是同一件事：
    上面问「这个前缀**还在**吗」（存在性，文本扫够用且不脆）；
    这一条问「**还有没有别的**」（完整性，必须枚举**全集**，而"扫源码找像文案的串"
    枚举不了全集）。

    覆盖三种落点（名字判据一律小写比较，`_AWAIT_UNFINISHED` 也吃得到）：
    ① 局部赋值 `unfinished = ...`；② 模块级常量（`_AWAIT_UNFINISHED` 的 **dict 值**、
    `_AWAIT_UNFINISHED_UNKNOWN`）；③ `_paused_unfinished()` 里的 `return "…"`
    （P1-3 把那五档文案原地抽走了 —— 只认赋值的话它们会**整批静默逃出**本判据）。
    ⚠️ 相邻字符串字面量在解析期就拼好了（`"甲" "乙"` ⇒ 一个 `Constant`），不用特判。
    ⚠️ **容器只走值不走进键**（`{"user_skip": "…"}` 的 `user_skip` 是键，不是文案）；
    **`JoinedStr` 只取顶层常量片段、不递归**（递归会把 `{e}` 的格式规格 `.0f`
    和被拆开的相邻片段各自算成"一条文案"—— 实测三种误报就是这么来的）。
    """
    tree = ast.parse(src)
    out: dict[str, int] = {}
    unknown: set[str] = set()

    def _take(node: ast.AST) -> None:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str) and node.value.strip():
                out.setdefault(node.value, node.lineno)
        elif isinstance(node, ast.JoinedStr):
            # f-string：**只取顶层的常量片段**（插值是运行期才知道的）。
            # ⛔ 别改成 `ast.walk(node)`：那会钻进 `FormattedValue.format_spec`，
            #    把 `f"{x:.0f}"` 的 `.0f` 也当成一条文案收进来。
            text = "".join(v.value for v in node.values
                           if isinstance(v, ast.Constant) and isinstance(v.value, str))
            if text.strip():
                out.setdefault(text, node.lineno)
        elif isinstance(node, ast.Dict):
            for v in node.values:      # ⚠️ 只走 values —— 键是 `user_skip` 这种标识
                if v is not None:
                    _take(v)
        elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            for e in node.elts:
                _take(e)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            # 🆕 批 11：`unfinished = control.POLICY_ABORT_NOTE` —— 文案**搬到了常量里**。
            #
            # 🔴 这里必须**把它解出来**，⛔ 不能只是"登记成非字面量放行"：
            # 后者会让「把文案挪进任意模块常量」变成一条**静默逃出本判据**的路子 ——
            # 而本判据唯一要拦的就是"文案溜了"。解出来，它照旧进 `out` 被检查。
            # ⚠️ 只认 `模块.属性` 且模块在**白名单**里（下面是 import 进来的真模块）：
            # 别的形状一律落 `unknown` ⇒ 当场红，逼人来看一眼。
            mod = _RESOLVABLE_MODULES.get(node.value.id)
            val = getattr(mod, node.attr, None) if mod is not None else None
            if isinstance(val, str) and val.strip():
                out.setdefault(val, node.lineno)
            else:
                unknown.add("Attribute")
        else:
            unknown.add(type(node).__name__)

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if any("unfinished" in n.lower() for n in names):
                _take(node.value)
        elif (isinstance(node, ast.AnnAssign) and node.value is not None
                and isinstance(node.target, ast.Name)
                and "unfinished" in node.target.id.lower()):
            _take(node.value)
        # 🆕 P1-3：五档文案从 `unfinished = ...` 原地抽成了
        # `_paused_unfinished()` 的 `return ...`。🔴 **必须专门认这一处** ——
        # 只认赋值的话它们会**整批**静默逃出本判据（`found` 仍有别的赋值，
        # 「一条都没抠到」那条自检照样绿）。
        # ⚠️ 只认**这一个函数**里的 `return`，⛔ 别放宽成"全仓 return 字面量"：
        # 那会把无关字符串拉进来，判据变成误报机器。
        elif (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == "_paused_unfinished"):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Return) and sub.value is not None:
                    _take(sub.value)
    return out, unknown


def test_every_unfinished_literal_is_bucketed_or_declared():
    """🔴 V6：`loop.py` 里**每一条** `unfinished` 文案，要么进桶表，要么在豁免清单里。

    这条钉的是**完整性**，不是存在性。它拦的是本仓**真发生过**的那件事：
    「文案加进来了、桶没加进来、测试全绿」—— 表现只是统计页上 `other` 悄悄涨，
    没有任何红灯，而 `other` 涨了没人看得出是"新加了一种失败"。

    🔴 **为什么要有豁免清单**（而不是"全都要有桶"）：`unfinished` 这个字段装的是
    「这一轮没给出正常结论」，**不等于失败** —— 用户主动终止、暂停、等人工批、
    等采集，这四条本来就该落 `other`。稿子最初写的是"每条都能匹配到桶表"，
    照字面实现会**当天就红**（实测 5 条没有桶）⇒ 判据改成"进桶 **或** 显式声明豁免"：
    两者都要**有人做过决定**，区别只是决定的内容。

    变异：往 `loop.py` 的 `unfinished` 赋值处**加一句**既没桶、也不在清单里的文案 ⇒ 变红。
    ⚠️ 变异必须是"加一句"的形状：改一句会被下面那道**反向校验**同时抓到，
   红的原因就分不清是完整性坏了还是豁免失效了。
    """
    src = LOOP_SRC.read_text(encoding="utf-8")
    found, unknown = _unfinished_literals(src)
    assert found, (
        "一条 unfinished 字面量都没抠到 —— 是**抠法**坏了，不是 loop.py 变干净了"
        "（源码里那十处赋值还在，去核 AST 走查的名字判据）"
    )
    # 完整性自检：走查不认识的右值形状必须**当场暴露**，⛔ 不能静默跳过 ——
    # "换一种写法写文案"正是本判据唯一要拦的事，静默跳过就是这条闸门失效。
    assert unknown <= _NON_LITERAL_RHS, (
        f"这些右值形状走查认不出来：{sorted(unknown - _NON_LITERAL_RHS)}\n"
        "⇒ 要么它是 `unfinished` 的新写法（那就得让 `_take` 认识它，否则文案溜了），"
        "要么确认它取不到字符串、加进 `_NON_LITERAL_RHS` 登记。"
    )

    prefixes = tuple(p for p, _ in stats._REASON_BUCKETS)
    declared = tuple(p for p, _ in NON_FAILURE_UNFINISHED)

    orphans = [
        (lineno, text)
        for text, lineno in sorted(found.items(), key=lambda kv: kv[1])
        if not text.startswith(prefixes) and not text.startswith(declared)
    ]
    assert not orphans, (
        "loop.py 里有 unfinished 文案**既不进桶表、也不在 NON_FAILURE_UNFINISHED**：\n"
        + "\n".join(f"  :{n}  {t!r}" for n, t in orphans)
        + "\n⇒ 二选一，**都要在这个文件里留下痕迹**："
          "\n   ① 它是失败分支 ⇒ 进 `stats._REASON_BUCKETS`（配一条用例 + 一条变异）；"
          "\n   ② 它是非失败结局 ⇒ 进本文件顶部的 `NON_FAILURE_UNFINISHED`（写清理由）。"
          "\n⛔ 别删这条断言 —— 它拦的正是「文案加了、桶没加、测试全绿」那件真发生过的事。"
    )

    # 反向校验：清单里的前缀必须**还在源码里** —— 否则它是一条**永远不生效**的豁免，
    # 而"豁免永不生效"和"这条结局还在"在测试上是**同一个绿**。
    for prefix, _why in NON_FAILURE_UNFINISHED:
        assert prefix in src, (
            f"NON_FAILURE_UNFINISHED 里的「{prefix}」在 loop.py 里已经找不到了 —— "
            "要么文案改了（两处一起改），要么这个结局没了（那就把这条豁免删掉，"
            "⛔ 别留一条对着空气的声明）"
        )


# ═══════════════════════════════════════════════════════════
# 1. 🔴 数值判据会误判 —— 这是"文本为主"的唯一理由
# ═══════════════════════════════════════════════════════════

def test_llm_error_on_last_round_is_not_counted_as_iters_exhausted():
    """🔴 **模型在最后一轮失败**：`iters` 顶到上限，但原因**不是**轮次不够。

    `loop.py` 的 `for … else`（触顶）与 `break`（模型调用失败）都可能让
    `iters == max_iters` ⇒ 数值判据（`iters >= max_iters` 即触顶）在这里会**把
    模型故障记成"轮次不够"**，进而把结论引向"加轮次/上规划器"。

    所以：主判据是文案；数值判据**并列上报**，两者不一致正是要让人看见的东西。

    变异：把 `overview` 改成按数值分桶（忽略文案）⇒ 本用例红。
    """
    max_iters = int(settings.agent_max_iters)
    # 🔴 `max_iters=` 必须**显式**给：数值判据现在读的是**该行落库的**上限
    # （`<= 0` = 未知 ⇒ 不参与判定），不给就等于在测「判不了」那条路。
    _seed(unfinished=TEXT_LLM_ERROR, iters=max_iters, elapsed_ms=1000,
          max_iters=max_iters)

    out = stats.overview(days=30)

    assert out["buckets"]["llm_error"] == 1
    assert out["buckets"]["iters_exhausted"] == 0, (
        "模型在最后一轮失败被记成了「触顶」—— 这会把结论引向「轮次不够，加轮次/上规划器」"
    )
    # 而数值判据**确实**说它触顶了 —— 两者并列，正是这条用例要展示的矛盾
    assert out["cross_check"]["iters_exhausted"] == 1
    assert out["cross_check"]["iters_judged"] == 1
    assert out["cross_check"]["iters_unknown"] == 0


def test_recorded_max_iters_wins_over_current_settings(monkeypatch):
    """🔴 数值判据读**该行落库的**上限，不是当前的 `settings.agent_max_iters`。

    这是那一列存在的**唯一目的**（`models/agent.py:136-148`）：配置一改，历史行的
    「触顶 / 轮次不够」分桶**不许**跟着变 —— 两者处置方向**相反**
    （前者加轮次、后者查模型），跟着变等于让复盘拿到一个"看起来精确的错数"。

    构造两行：上限 **2** 跑了 2 轮（= 触顶）、上限 **8** 跑了 2 轮（≠ 触顶），
    然后把 `agent_max_iters` 改成好几种值 —— 两行的判定都不许动。

    变异：把 `row_max` 换回 `max(1, int(settings.agent_max_iters))` ⇒ 下面每条都红。
    """
    _seed(unfinished=TEXT_ITERS, iters=2, max_iters=2)
    _seed(unfinished=TEXT_ITERS, iters=2, max_iters=8)

    for current in (2, 3, 4, 8, 99):
        monkeypatch.setattr(settings, "agent_max_iters", current)
        # 🔴 先证明变异**真的生效** —— 否则 monkeypatch 静默没打上，这条用例就成了
        # 「实现怎么写都绿」的空用例（本仓的假绿陷阱之一，见 `false-green-test-traps`）。
        assert int(settings.agent_max_iters) == current

        cc = stats.overview(days=30)["cross_check"]
        assert cc["iters_exhausted"] == 1, (
            f"把 agent_max_iters 改成 {current} 之后历史分桶跟着变了 —— "
            "读侧又回去碰 settings 了"
        )
        assert cc["iters_judged"] == 2 and cc["iters_unknown"] == 0


def test_unknown_max_iters_rows_are_not_judged_and_are_reported():
    """🔴 上限**未知**的行（`max_iters <= 0` = 加这一列之前的存量行）⇒ 数值判据**跳过**，
    且被跳过的行数**必须自报**。

    两条都要，方向相反：
    - **不许回落 `settings`**：按当前配置替存量行编一个上限，正是这列要消灭的
      「看起来精确的错数」（`loop.py:1255` 明写「读侧不许当 0 参与分桶」）。
    - **不许静默跳过**：`iters_unknown` 不报的话，「存量行多 ⇒ `iters_exhausted` 变小」
      会被读成「最近没有触顶」，正好反了（与 `turns_with_iter` 同一条理由）。

    ⚠️ 本用例里**文案桶说触顶、数值判据说判不了** —— 这个不一致是**设计**
    （主判据是文案、数值只做交叉校验），不是 bug。

    变异：把 `else: cross["iters_unknown"] += 1` 换成回落 `settings` ⇒ 两条断言都红。
    """
    _seed(unfinished=TEXT_ITERS, iters=4)  # 不传 max_iters ⇒ 0 = 未知

    out = stats.overview(days=30)

    assert out["buckets"]["iters_exhausted"] == 1, "文案主判据不受影响"
    cc = out["cross_check"]
    assert cc["iters_exhausted"] == 0, "上限未知的行被当成触顶了（回落了 settings）"
    assert cc["iters_judged"] == 0
    assert cc["iters_unknown"] == 1, (
        "判不了的行数没自报 —— 读的人会把 iters_exhausted=0 读成「没有触顶」"
    )


def test_timeout_text_is_not_double_counted():
    """超时那一行的 `iters` 通常远小于上限 ⇒ 两个判据一致，不重复计数。

    🔴 `total_timeout_ms=` 与 `max_iters=` **同理必须显式给**：预算那一侧的数值判据
    现在读的也是**该行落库的**值（`<= 0` = 未知 ⇒ 不参与判定）。不给的话本用例的
    `cross_check.timeout == 1` 会变成「判不了」—— 那是另一条路（下面 `timeout_unknown`
    那条用例）。⚠️ 这正是本仓记过的空用例形态：断言写得像是"超时被判出来了"，
    实际因为预算未知、那一项恒 0。
    """
    _seed(unfinished=TEXT_TIMEOUT, iters=2, elapsed_ms=250_000,
          total_timeout_ms=240_000)
    out = stats.overview(days=30)
    assert out["buckets"]["timeout"] == 1
    assert out["buckets"]["iters_exhausted"] == 0
    assert out["buckets"]["unfinished_total"] == 1
    assert out["cross_check"]["timeout"] == 1
    assert out["cross_check"]["timeout_judged"] == 1
    assert out["cross_check"]["timeout_unknown"] == 0


def test_recorded_total_timeout_wins_over_current_settings(monkeypatch):
    """🔴 预算那一侧的数值判据读**该行落库的**值，不是当前的 `settings.agent_total_timeout`。

    与 `test_recorded_max_iters_wins_over_current_settings` **逐字同构** —— 这是
    `AgentTurn.total_timeout_ms` 那一列存在的**唯一目的**：配置一改，历史行的
    「超时 / 没超时」判定**不许**跟着变（前者该查"为什么这么慢 / 预算是不是给少了"，
    后者是"正常完成"，处置方向**相反**；跟着变等于让复盘拿到一个看起来精确的错数）。

    构造两行（同一 `elapsed_ms`，预算 200s / 400s ⇒ 一行超时、一行没超时），
    然后把 `agent_total_timeout` 改成好几种值 —— 两行的判定都不许动。

    变异：把 `row_budget` 换回 `float(settings.agent_total_timeout) * 1000`
    ⇒ 下面每条都红。
    """
    _seed(unfinished=TEXT_TIMEOUT, elapsed_ms=250_000, total_timeout_ms=200_000)
    _seed(unfinished=TEXT_TIMEOUT, elapsed_ms=250_000, total_timeout_ms=400_000)

    # 🆕 300 是**当前默认值**，特意放进来：与两行的落库预算（200/400）都不同，
    # 正好覆盖「配置值等于默认」这种最容易退化成空用例的形状。
    for current in (60, 200, 240, 300, 400, 999):
        monkeypatch.setattr(settings, "agent_total_timeout", current)
        # 🔴 先证明变异**真的生效** —— 否则 monkeypatch 静默没打上，这条用例就成了
        # 「实现怎么写都绿」的空用例（本仓的假绿陷阱之一，见 `false-green-test-traps`）。
        assert float(settings.agent_total_timeout) == float(current)

        cc = stats.overview(days=30)["cross_check"]
        assert cc["timeout"] == 1, (
            f"把 agent_total_timeout 改成 {current} 之后历史判定跟着变了 —— "
            "读侧又回去碰 settings 了"
        )
        assert cc["timeout_judged"] == 2 and cc["timeout_unknown"] == 0


def test_unknown_total_timeout_rows_are_not_judged_and_are_reported():
    """🔴 预算**未知**的行（`total_timeout_ms <= 0` = 加这一列之前的存量行）
    ⇒ 数值判据**跳过**，且被跳过的行数**必须自报**。

    与 `test_unknown_max_iters_rows_are_not_judged_and_are_reported` 同构，两条方向相反：
    - **不许回落 `settings`**：按当前配置替存量行编一个预算，正是这列要消灭的
      「看起来精确的错数」；
    - **不许静默跳过**：`timeout_unknown` 不报的话，「存量行多 ⇒ `timeout` 变小」
      会被读成「最近没有超时」，正好反了。

    ⚠️ 本用例里**文案桶说超时、数值判据说判不了** —— 这个不一致是**设计**
    （主判据是文案、数值只做交叉校验），不是 bug。
    """
    _seed(unfinished=TEXT_TIMEOUT, elapsed_ms=250_000)  # 不传预算 ⇒ 0 = 未知

    out = stats.overview(days=30)

    assert out["buckets"]["timeout"] == 1, "文案主判据不受影响"
    cc = out["cross_check"]
    assert cc["timeout"] == 0, "预算未知的行被当成超时了（回落了 settings）"
    assert cc["timeout_judged"] == 0
    assert cc["timeout_unknown"] == 1, (
        "判不了的行数没自报 —— 读的人会把 timeout=0 读成「没有超时」"
    )


def test_the_configured_budget_is_reported_but_not_used_for_judging():
    """🔴 响应里那个 `_configured` 标量**只是参照**，不许拿它解释 `timeout`。

    这条钉的是**字段语义**（键名带 `_configured` 就是为了这个）：把配置值改成
    与任何一行都无关的数，只有那个标量动、`timeout` 不动。
    """
    _seed(unfinished=TEXT_TIMEOUT, elapsed_ms=250_000, total_timeout_ms=200_000)

    cc = stats.overview(days=30)["cross_check"]

    assert cc["timeout"] == 1
    assert cc["total_timeout_ms_configured"] == int(
        float(settings.agent_total_timeout) * 1000)
    # ⚠️ 反向断言：这个标量**不是** 200_000（那行的落库预算）—— 两者恰好不同，
    # 所以「实现里悄悄把它换成落库值」也会被这条逮到。
    assert cc["total_timeout_ms_configured"] != 200_000


#: 🔴 「预算读的是当前配置」那一族**已经变成假话**的说法。按**语义**列举而不是
#: 抄一整句：换一种措辞重新写出来的同一个错误，也必须被拦住。
_STALE_BUDGET_CLAIMS = ("仍取当前值", "没有落库列", "改配置仍会", "仍会让历史行跟着变")


def test_the_note_does_not_still_claim_the_budget_is_read_at_read_time():
    """🔴 那句给人看的话**不许留着过期版本**。

    加这一列**之前**这段 note 写着「`total_timeout` 没有落库列，那一项**仍取当前值**，
    改配置仍会让历史行跟着变」—— 那是一句**老实话**，而修完之后它就是**假的**。
    假描述比没描述更险：读的人会照着它去解释一个已经不存在的行为
    （本仓记过的「自己写的因果句不会被审」）。

    这条同时钉两个方向：新语义**在**、旧说法**不在**。

    ⚠️ 两边都是**按语义列举**，不是抄一整句 —— 理由见 `_STALE_BUDGET_CLAIMS` 的注释，
    以及下面那条「换个说法也要拦住」的用例。
    """
    _seed(unfinished=TEXT_TIMEOUT, elapsed_ms=250_000, total_timeout_ms=200_000)

    note = stats.overview(days=30)["cross_check"]["note"]

    assert "timeout_unknown" in note, (
        "note 没交代「判不了的行数」这一项 —— 读的人会把 timeout=0 读成「没有超时」")
    stale = [s for s in _STALE_BUDGET_CLAIMS if s in note]
    assert not stale, (
        f"note 里还留着「预算读的是当前配置」那一族的旧说法：{stale} —— "
        "它现在已经是假的（判定改读每行落库的值了）")


# ⚠️ 这里**刻意没有**一条「自证上面那份短语表能拦住重写」的用例：那种用例只对着
# 本文件里的常量自说自话（拿我写的串去比我自己列的短语），**不碰任何生产代码**，
# 恒绿且零判别力。判据的牙齿由变异 harness 证明（把旧说法换个措辞写回 note 的位置
# ⇒ 上面那条必须红），那是**跑一次**的证据，不是一条常驻的假用例。


# ═══════════════════════════════════════════════════════════
# 2. 兜底桶 + 原文明细：未知原因不许静默消失
# ═══════════════════════════════════════════════════════════

def test_unknown_reason_lands_in_other_and_stays_visible():
    """🔴 `loop.py` 将来加了第五个分支 / 改了措辞 ⇒ 必须**看得见**。

    兜底桶非零 = "有个失败原因我没归类"；原文明细 = "是哪一个"。
    只报桶不报原文 → 你知道有漏但不知道漏了什么；只报明细不报桶 → 数不出总量。

    变异：删掉 `OTHER_BUCKET` 兜底（返回 None 或并进 timeout）⇒ 本用例红。
    """
    _seed(unfinished="将来才有的第五种失败原因")
    _seed(unfinished=TEXT_ITERS, iters=4)

    out = stats.overview(days=30)

    assert out["buckets"][stats.OTHER_BUCKET] == 1
    assert out["buckets"]["iters_exhausted"] == 1
    assert out["buckets"]["unfinished_total"] == 2, "两行 unfinished，总量对不上"
    texts = {r["text"]: r["count"] for r in out["unfinished_reasons"]}
    assert texts["将来才有的第五种失败原因"] == 1
    assert len(out["unfinished_reasons"]) == 2


def test_reasons_detail_is_sorted_by_count_desc():
    """明细按次数降序 —— 看的人第一眼要看到最常见的那一种。"""
    for _ in range(3):
        _seed(unfinished=TEXT_EMPTY)
    _seed(unfinished=TEXT_TIMEOUT)

    out = stats.overview(days=30)
    assert [r["text"] for r in out["unfinished_reasons"]] == [TEXT_EMPTY, TEXT_TIMEOUT]


def test_reasons_detail_carries_its_bucket():
    """🆕 2026-10-21：每条原文带 `bucket` —— 界面把它挂到对应那一桶的行上。

    🔴 为什么必须由**服务端**给：前端自己按前缀分类就是**第二份分类表**，
    而 `_REASON_BUCKETS` 改一个字之后，那张表不会跟着改、也不会报错 ——
    原文明细存在的理由正是"发现多了一个没归类的说法"，它自己不能先猜一遍。

    变异：把 `bucket` 键从这一项里删掉 ⇒ 本用例红（界面按桶分组时那条会消失）。
    """
    _seed(unfinished="将来才有的第五种失败原因")
    _seed(unfinished=TEXT_ITERS)

    out = stats.overview(days=30)
    by_text = {r["text"]: r for r in out["unfinished_reasons"]}
    assert by_text["将来才有的第五种失败原因"]["bucket"] == stats.OTHER_BUCKET
    assert by_text[TEXT_ITERS]["bucket"] == "iters_exhausted"
    # 🔴 **每一条**都要带，⛔ 不是"能给的那几条才带"：
    # 界面按 `bucket` 分组，缺键的那一条会在每一行下都匹配不到 ⇒ 静默消失。
    assert all("bucket" in r for r in out["unfinished_reasons"])


# ═══════════════════════════════════════════════════════════
# 3. 窗口 / 上限 / 覆盖范围
# ═══════════════════════════════════════════════════════════

def test_window_excludes_older_turns():
    """窗口外的轮次不算 —— 否则"最近变差了"永远看不出来。

    变异：去掉 `created_at >= cutoff` 条件 ⇒ 20 天前那行被算进来，本用例红。
    """
    _seed(unfinished=TEXT_ITERS, iters=4, age_days=180)
    _seed()

    assert stats.overview(days=30)["totals"]["turns"] == 1
    assert stats.overview(days=365)["totals"]["turns"] == 2


def test_window_is_clamped():
    """`days` 被夹到 `[1, MAX_WINDOW_DAYS]` —— 无非是防止 `days=0` 静默变成空样本。"""
    _seed()
    assert stats.overview(days=0)["window"]["days"] == 1
    assert stats.overview(days=99999)["window"]["days"] == stats.MAX_WINDOW_DAYS


def test_truncated_is_reported_not_silent(monkeypatch):
    """🔴 采样被行数上限截断时**必须自报** —— 静默截断 = "样本看起来挺小"的假象。

    变异：去掉 `len(rows) > MAX_ROWS` 判断（恒 False）⇒ 本用例红。
    """
    monkeypatch.setattr(stats, "MAX_ROWS", 2)
    for _ in range(3):
        _seed()

    out = stats.overview(days=30)
    assert out["coverage"]["truncated"] is True
    assert out["coverage"]["row_cap"] == 2
    assert out["coverage"]["turns"] == 2


def test_coverage_counts_turns_with_iter():
    """🔴 `iter` 是后加的 ⇒ 跨轮口径只覆盖一部分轮次，这个数字必须在响应里。

    一行带 `iter`、一行不带 ⇒ `turns_with_iter` 只能是 1。
    变异：把 `turns_with_iter` 恒写成 `turns` ⇒ 本用例红。
    """
    _seed(trace=[_entry("t", True, it=0)])
    _seed(trace=[_entry("t", True, it=None)])

    out = stats.overview(days=30)
    assert out["coverage"]["turns"] == 2
    assert out["coverage"]["turns_with_trace"] == 2
    assert out["coverage"]["turns_with_iter"] == 1, (
        "把「有几行带 iter」写成了「有几行」—— 读的人会以为跨轮统计是全量的"
    )


# ═══════════════════════════════════════════════════════════
# 4. 工具层：失败率 + "失败了之后换招了吗"
# ═══════════════════════════════════════════════════════════

def test_after_failure_classification():
    """失败之后**下一笔**的三种去向要分得开。

    - `["ok", "fail", "ok"]` ⇒ 一对 (fail → ok)
    - 末尾失败 ⇒ 不算"下一笔"（`turn_ended`），因为它**没得换招**，
      单列出来而不是混进失败率 —— 否则"失败了就没下文"会被读成"换招也失败"。
    """
    _seed(trace=[_entry("a", True), _entry("b", False), _entry("c", True)])
    _seed(trace=[_entry("a", True), _entry("b", False)], unfinished=TEXT_ITERS, iters=4)

    out = stats.overview(days=30)
    tools = out["tools"]

    assert tools["calls"] == 5
    assert tools["failed"] == 2
    assert tools["fail_ratio"] == pytest.approx(0.4)
    af = tools["after_failure"]
    assert af["pairs"] == 1 and af["next_ok"] == 1 and af["next_ok_ratio"] == 1.0
    assert af["turn_ended"] == 1
    assert af["turn_ended_unfinished"] == 1, "末尾失败且整轮没结论 —— 这是最坏的一种"


def test_after_failure_ignores_non_dict_entries():
    """`trace` 是 JSON 列 ⇒ 历史/脏数据里可能有非 dict 元素：**跳过，不许炸**。"""
    _seed(trace=[_entry("a", True), "垃圾", None, _entry("b", False)])
    out = stats.overview(days=30)
    assert out["tools"]["calls"] == 2
    assert out["tools"]["failed"] == 1


# ═══════════════════════════════════════════════════════════
# 5. 作用域：全平台 vs 下钻
# ═══════════════════════════════════════════════════════════

def test_per_tenant_breakdown_and_filter():
    """🔴 超管的默认视角是**全平台**（取自己的租户会把"全平台多严重"变成"我多严重"）；
    `tenant_id` 只用于下钻。

    变异：把 `tenant_id` 默认取调用者的租户（或永远过滤）⇒ 本用例红。
    """
    _seed(unfinished=TEXT_ITERS, iters=4, tenant_id="t1")
    _seed(tenant_id="t1")
    _seed(unfinished=TEXT_TIMEOUT, elapsed_ms=250_000, tenant_id="t2")

    all_out = stats.overview(days=30)
    assert all_out["totals"]["turns"] == 3
    assert [t["tenant_id"] for t in all_out["per_tenant"]] == ["t1", "t2"], "按轮次降序"
    assert all_out["per_tenant"][0]["unfinished"] == 1
    assert all_out["per_tenant"][0]["buckets"] == {"iters_exhausted": 1}

    one = stats.overview(tenant_id="t2", days=30)
    assert one["totals"]["turns"] == 1
    assert one["buckets"]["timeout"] == 1
    assert one["buckets"]["iters_exhausted"] == 0


def test_empty_db_is_all_zero_not_an_error():
    """空库（新部署）⇒ 全 0，**不是**异常：`ratio` 不能变成除零。"""
    out = stats.overview(days=30)
    assert out["totals"] == {"turns": 0, "unfinished": 0, "unfinished_ratio": 0.0,
                             "avg_iters": 0.0, "avg_elapsed_ms": 0}
    assert out["unfinished_reasons"] == []
    assert out["tools"]["fail_ratio"] == 0.0
    assert out["tools"]["after_failure"]["next_ok_ratio"] == 0.0


# ═══════════════════════════════════════════════════════════
# 6. HTTP 面：闸门 + 形状
# ═══════════════════════════════════════════════════════════

JWT_SECRET = "test-secret-for-agent-stats-0123456789"
STATS_URL = "/api/v1/admin/agent/stats"


def _token(username: str, role: str, tenant_id: str = "default") -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


def _client(role: str):
    from fastapi.testclient import TestClient

    from octoever.main import app
    return TestClient(app, headers={
        "Authorization": f"Bearer {_token(f'u_{role}', role)}"})


def test_stats_requires_super_admin():
    """🔴 这是"看业务数据汇总"的面 ⇒ 低于 super_admin 一律 403。

    变异：把 `_require_super_admin` 换成 `_require_admin` ⇒ 本用例红。
    """
    _seed(unfinished=TEXT_ITERS, iters=4)
    for role in ("viewer", "analyst", "admin"):
        r = _client(role).get(STATS_URL)
        assert r.status_code == 403, f"{role} 拿到了执行统计：{r.status_code}"


def test_stats_endpoint_shape_and_buckets():
    """超管拿到的是分好桶的统计，且**默认全平台**（不带 tenant_id 也能用）。"""
    _seed(unfinished=TEXT_LLM_ERROR, iters=4)
    _seed(unfinished=TEXT_EMPTY)

    r = _client("super_admin").get(STATS_URL)
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["buckets"]["llm_error"] == 1
    assert body["buckets"]["empty_answer"] == 1
    assert body["buckets"]["other"] == 0, "有未归类的原因 —— 说明分桶该更新了"
    assert body["coverage"]["turns"] == 2
    # 工具集大小**有意不在这个端点**（唯一真值是 GET /api/v1/agent/tools）
    assert "toolsets" not in body
    assert "工具集大小不在这里" in body["note"]


def test_stats_tenant_drilldown_via_query():
    """`?tenant_id=` 下钻；给了不存在的租户 ⇒ 全 0 而不是 404（只读统计不玩 404）。"""
    _seed(unfinished=TEXT_ITERS, iters=4, tenant_id="t1")
    _seed(tenant_id="t1")

    c = _client("super_admin")
    one = c.get(STATS_URL, params={"tenant_id": "t1"}).json()
    assert one["totals"]["turns"] == 2

    none = c.get(STATS_URL, params={"tenant_id": "nope"}).json()
    assert none["totals"]["turns"] == 0


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 🆕 2026-09-28（用户报障「已完成」那句）补的第五桶。
# 🔴 S2 的动作是**改文案**而不是删桶：本文件那条硬耦合闸门（扫 `loop.py` 源码）
#    正是为「有人改了措辞、桶表没跟上」准备的 ⇒ 它的变异也必须长那个形状。
MUTATIONS = [
    ("S1 删掉 await_unknown 那一桶（落回 other）", "src/octoever/agent/stats.py",
     '    ("等待的采集没有结果", "await_unknown"),\n', '',
     "tests/test_agent_stats.py::test_classify_unfinished_basics"),
    # 🆕 2026-10-05 第六桶。⚠️ 它与 S1 **形状相同、对象不同**，⛔ 别拿一条顶两条：
    #    两条桶删掉任一条，剩下的那条断言照样绿 —— 那正是"一条变异覆盖两个判据"的假绿形态。
    ("S4 删掉 await_unread 那一桶（落回 other）", "src/octoever/agent/stats.py",
     '    ("等待的采集有结果，但这一轮的数据没有被读出来", "await_unread"),\n', '',
     "tests/test_agent_stats.py::test_classify_unfinished_basics"),
    # 🔴 S2 **拆错了两次才对**，两次都值得记：① 第一版只改了那**两档 dict 条目**，
    #    结果**没红** —— 因为第三档（`_AWAIT_UNFINISHED_UNKNOWN`）里也写着同一个前缀，
    #    扫描照样命中。② 这说明「改文案」必须改的是**前缀本身**（整族一起改名），
    #    而不是某一档的措辞 —— 前者正是这条闸门要拦的漂移，后者本来就该由桶表容忍。
    #    ⛔ 别把它简化回只改两档：那会连着两次得到「没红」，而看起来像闸门坏了。
    ("S2 `loop.py` 里那族文案整体改名（桶表没跟上）", "src/octoever/agent/loop.py", [
        ('_AWAIT_UNFINISHED_UNKNOWN = "等待的采集没有结果（原因未知）。以下是基于未知情况给出的回答。"',
         '_AWAIT_UNFINISHED_UNKNOWN = "等的那件事没有回音（原因未知）。以下是基于未知情况给出的回答。"'),
        ('    "user_skip": "等待的采集没有结果（你选择了不等）。以下是基于未知情况给出的回答。",',
         '    "user_skip": "等的那件事没有回音（你选择了不等）。以下是基于未知情况给出的回答。",'),
        ('    "deadline": "等待的采集没有结果（已超过等待时限）。以下是基于未知情况给出的回答。",',
         '    "deadline": "等的那件事没有回音（已超过等待时限）。以下是基于未知情况给出的回答。",'),
     ], "tests/test_agent_stats.py::test_reason_prefixes_still_exist_in_loop"),
    # 🔴 S3 打的是 V6（完整性）。**动作必须是「加一句」** —— 加一条既没有桶、
    #    也不在 `NON_FAILURE_UNFINISHED` 里的文案，正是本仓真发生过的那件事
    #    （文案进来了、桶没进来、测试全绿）。
    # ⛔ 别把它改成「改一句」：改一句会被 V6 的**反向校验**（豁免前缀必须还在源码里）
    #    同时抓到，红是红了，但分不清坏的是完整性还是那张豁免表 —— 变异要能指认凶手。
    # ⚠️ 加的这句在运行期是**死代码**（前面那行刚赋过值），这不影响判据：
    #    V6 断的是**源码里有没有人做过分类决定**，不是这条分支跑不跑得到。
    ("S3 加一句既没桶、也不在非失败清单里的 unfinished 文案",
     "src/octoever/agent/loop.py",
     # 🆕 P1-3：五档文案搬进了 `_paused_unfinished()`，形状也从赋值变成 `return`
     # ⇒ 锚跟着走。⛔ 别改回 `unfinished = ...`：那里已经没有这五行了，
     # 改回去只会让变异"一次都没出现"（空操作），而判据照样绿。
     ('    if p.kind == control.CONTROL_STOP:\n'
      '        return "任务已被终止。"\n'),
     ('    if p.kind == control.CONTROL_STOP:\n'
      '        return "任务已被终止。"\n'
      '    if p.kind == "probe_s3":\n'
      '        return "安全策略拒绝了这次调用。"\n'),
     "tests/test_agent_stats.py::test_every_unfinished_literal_is_bucketed_or_declared"),
    # 🆕 2026-10-21：原文明细按桶分组靠服务端给的 `bucket` 键。
    # 🔴 动作是**删掉这个键**，⛔ 不是"给错值" —— 界面的分组是
    #    `reasons.filter(r => r.bucket === k)`，缺键的那一条在**每一行**下都匹配不到
    #    ⇒ 静默消失。给错值会跑到别的桶（错，但看得见），缺键是彻底看不见。
    ("S5 原文明细不带 `bucket`（界面按桶分组时这一条会消失）",
     "src/octoever/agent/stats.py",
     '{"text": k, "count": v, "bucket": classify_unfinished(k)}',
     '{"text": k, "count": v}',
     "tests/test_agent_stats.py::test_reasons_detail_carries_its_bucket"),
]
