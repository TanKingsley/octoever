"""🔴 政策码表（`agent/policy.py`）—— 批 11 的 **V2**。

## 它断的是什么

**「认得出来这是一次政策拦截」不靠比对文本。** 在这之前，全仓拦截的产物是一个
字符串，下游只能靠前缀/全文去猜它是什么（`evaluation.py::DENY_MARK` 那条反模式，
它已经需要一条前缀漂移断言来护着）。本文件钉住新形状：

1. **每次拒绝都带一个已声明的 `code`** —— 逐个规则**真的驱动一遍**（⛔ 不是断言「代码里
   写了 `PolicyDeny`」）。这是本文件唯一有判别力的形状：只断言「返回值里有个 `code`
   属性」是**空用例**（今天写死一个常量它也绿）。
2. **产码点用的每个码都登记在严重度表里** —— 扫**源码**（`guard.py` + `loop.py`）里
   出现的 `policy.CODE_*` 引用，逐个回到表里核。这条拦的是「加了码、忘登记」：
   那种漏法**行为完全正常**（照样拒绝、文案照样对），只是 `PolicyDeny` 静默兜底成
   `deny` ⇒ 分级/统计/升级全都漏掉它。
3. **`_pre_check` 里不许有裸字符串的 `return`** —— AST 扫。同上，拦的是「加了规则、
   忘了带码」。
4. **`str` 契约保住** —— `isinstance` 真、与纯文本相等为真。
   ⚠️ 这一条不是形式主义：`ToolSpec.pre_check` 的契约是「返回 `str` = 拒绝」，
   全仓 11 处位置调用与一整批用例按字符串断言它（`tests/test_mcp_ext_ssrf.py`）。

## 🔴 一处自己踩到的假绿（写进抬头，免得被"优化"回去）

初版这里写的是 `assert set(DECLARED_CODES) == set(POLICY_SEVERITY)`，而当时
`DECLARED_CODES = tuple(POLICY_SEVERITY)` —— **两个操作数同源**，这个断言
**永远为真**，`P1` 变异（删掉表里一行）据此**根本打不红**。
⇒ 断言必须与它要验的东西**异源**：下面那条用 **AST 扫源码**（真值在 `guard.py`
与 `loop.py` 的调用点上）去核声明表，两边才是独立的。

5. 🆕 **处置分叉的方向** —— 三档各自的**动作**，以及 `escalate` 在
   **拿不到「人」**时降级成 `deny`（⛔ 不是 `abort`、更不是放行）。理由写在
   `loop._apply_policy_deny` 的 docstring 里，**这里只钉方向**。
   ⚠️ `POLICY_SEVERITY` **出厂值仍是全 `deny`** ⇒ 上面这三条靠 `monkeypatch` 改表后
   才可达；「出厂全 `deny`」本身由 `test_deny_severity_changes_nothing` 钉住。
6. 🆕 **重复命中的升级**（§10 ③④ · V7）—— 实际严重度 = **静态档 ⊕ 重复次数**：
   三个分量各有各的骗法（阈值表出厂为空 / `hits == 0` 不是"0 次" / 一次性命中就升级 /
   记账只在有声明时才做），所以那组用例**一条只钉一个分量**，且三个变异一一对应。
   🔴 **出厂表为空 ⇒ 6 这一组今天全是"等于静态档"**，⛔ 别读成"升级已经生效了"。

## ⚠️ 与 `test_agent_terminal_dispatch.py` 的分工

那边钉**终止信号的落库分派**（kind → 落什么状态、进哪个桶）；这边钉
**认得出来**（码表）+ **一次拒绝的处置方向**。两边都不跑整套任务链路。
"""
from __future__ import annotations

import ast
import asyncio
import re
from pathlib import Path

import pytest

from octoever.agent import control, loop, policy
from octoever.mcp_ext import guard

_ROOT = Path(__file__).resolve().parent.parent
GUARD_SRC = _ROOT / "src" / "octoever" / "mcp_ext" / "guard.py"
LOOP_SRC = Path(loop.__file__).resolve()
RUNNER_SRC = LOOP_SRC.with_name("runner.py")

#: 逐条规则的**驱动方式**：`(期望的码, make_pre_check 的位置/关键字实参, 入参)`。
#: 🔴 每一个都要**真的命中**那条规则 —— 见本文件抬头第 1 条。
RULES: tuple[tuple[str, tuple, dict, dict], ...] = (
    (policy.CODE_ARG_BAD_SCHEME,
     ("srv", ["url"], ()), {},
     {"url": "ftp://example.com/x"}),
    (policy.CODE_SSRF_INTERNAL,
     ("srv", ["url"], ()), {},
     {"url": "http://10.0.0.5/admin"}),
    (policy.CODE_HOST_NOT_ALLOWED,
     ("srv", [], ()), {"skill": {"rules": {"url": {"hosts": ["ok.example"]}}}},
     {"url": "http://evil.example/x"}),
    (policy.CODE_ARG_FORBIDDEN,
     ("srv", [], ()), {"skill": {"deny_args": ["secret"]}},
     {"secret": "x"}),
    (policy.CODE_ARG_UNDECLARED,
     ("srv", [], ()), {"skill": {"allow_args": ["a"]}},
     {"b": "x"}),
    (policy.CODE_ARG_TOO_LONG,
     ("srv", [], ()), {"skill": {"rules": {"q": {"max_len": 3}}}},
     {"q": "abcdef"}),
    (policy.CODE_ARG_NOT_IN_ENUM,
     ("srv", [], ()), {"skill": {"rules": {"mode": {"one_of": ["a", "b"]}}}},
     {"mode": "c"}),
)


@pytest.mark.parametrize("code,pos,kw,args", RULES,
                         ids=[c for c, _p, _k, _a in RULES])
def test_every_rule_produces_its_declared_code(code, pos, kw, args):
    """🔴 每条规则**真的跑一遍**，断言产出的是它**自己那个**码。

    ⚠️ 参数化到**规则粒度**（而不是"跑一条看看有没有 `code`"）：那种写法在
    「所有规则都返回同一个码」时照样全绿，而那是本判据最该拦住的退化 ——
    码全一样 ⇒ 查表查出来的严重度全一样 ⇒ 分级等于没有。
    """
    v = guard.make_pre_check(*pos, **kw)(args)
    assert v is not None, f"{code}: 这条规则没有命中（用例的入参构造错了）"
    assert getattr(v, "code", None) == code, (
        f"期望码 {code!r}，实得 {getattr(v, 'code', None)!r}\n"
        f"原文：{str(v)[:80]!r}"
    )


def test_code_is_not_derived_from_the_message():
    """🔴 码**不是**从文案推出来的 —— 换个说法，码不变。

    这条是「结构化 ≠ 文本比对」的**判别性**断言：如果实现退化回
    「按前缀/全文匹配认码」，那么同一段文案换个措辞就认不出来了。
    反过来更关键：**文案一样、码不同时仍然分得开** —— 这是文本比对
    **结构上做不到**的一件事，所以它一旦绿，就证明判据真的走了 `code`。
    """
    a = policy.PolicyDeny("第一种说法", policy.CODE_SSRF_INTERNAL)
    b = policy.PolicyDeny("完全不同的另一种说法", policy.CODE_SSRF_INTERNAL)
    assert a.code == b.code == policy.CODE_SSRF_INTERNAL
    assert a != b, "两条不同文案不该相等（sanity：它们确实是不同的字面量）"

    c = policy.PolicyDeny("同一句话", policy.CODE_SSRF_INTERNAL)
    d = policy.PolicyDeny("同一句话", policy.CODE_ARG_TOO_LONG)
    assert c == d, "sanity：文案相同时它们作为 str 必定相等 —— 正是要靠 code 分开的场景"
    assert c.code != d.code, "码没起作用 —— 认码退化成了认文案"


def test_policy_deny_is_still_a_str():
    """🔴 `str` 契约：既有消费者一字不改也能工作。"""
    v = guard.make_pre_check("srv", ["url"])({"url": "http://10.0.0.5/"})
    assert isinstance(v, str)
    assert type(v).__mro__[1] is str, "不再是 str 的直接子类 ⇒ 某些 C 层比较可能变"
    assert v == str(v), "与自己的纯文本形式不等 ⇒ 比较逻辑坏了"
    assert "内网" in v, "文案必须还在（它进模型、也进用户可见历史）"


# ── 真值来源：源码里**用了哪些码**（与声明表异源）──────────────────

_CODE_REF = re.compile(r"policy\.(CODE_[A-Z0-9_]+)")


def _produced_codes() -> dict[str, set[str]]:
    """扫产码点的**源码**，给出「码 → 出现在哪个文件」。

    🔴 **真值必须来自这里，不能来自 `policy` 自己的表** —— 拿表去核表是空用例
    （见抬头那处假绿）。这里读的是 `guard.py` 与 `loop.py` 里**真的写了**
    `policy.CODE_*` 的那些行。
    """
    out: dict[str, set[str]] = {}
    for path in (GUARD_SRC, LOOP_SRC):
        for m in _CODE_REF.finditer(path.read_text(encoding="utf-8")):
            name = m.group(1)
            code = getattr(policy, name, f"<未定义: {name}>")
            out.setdefault(code, set()).add(path.name)
    return out


def test_every_produced_code_is_declared():
    """🔴 **产码点用的每一个码，都必须在严重度表里登记。**

    ⚠️ 它拦的不是"没带码"（那是下面那条 AST 用例），而是**带了码但没登记**：
    `PolicyDeny` 会**静默兜底**成 `deny` —— 拒绝照常发生、文案一字不差、
    所有行为用例全绿，只有分级/统计/升级悄悄漏掉它。这正是本批要防的静默。

    变异（`MUTATIONS` 里的 P1）：删掉表里任意一行 ⇒ **实测打红 2 条**（本条 +
    `test_declared_codes_are_exactly_what_the_source_uses`，后者抓的是"声明侧与表侧分叉"），
    `test_mcp_ext_ssrf.py` **33 条全绿**、行为逐字不变 ⇒ 又一次"只有读源码的判据看得见"。
    ⚠️ 这个数**是实测的**（`--collect-only` 数出来的）—— 我第一版在这里写的是"44 条"，
    **那个数是我编的**，当场量了才发现。⚠️ 它现在已经是 36 条（批 11 给连接前闸门补了
    三条），所以**别拿下面任何一个数当永久事实**，用之前重数一遍。
    """
    produced = _produced_codes()
    missing = {c: sorted(f) for c, f in produced.items() if c not in policy.POLICY_SEVERITY}
    assert not missing, (
        f"这些码被产码点用了、却没在 `POLICY_SEVERITY` 里登记：{missing}\n"
        "⇒ `PolicyDeny.severity` 静默兜底成 `deny`（行为不变、文案不变、"
        "只是分级漏掉它）。\n⇒ 在 `policy.py` 的表里补一行。"
    )
    assert len(produced) >= 8, (
        f"只扫到 {len(produced)} 个码 —— 扫法坏了，或者产码点被换成了别的写法"
        f"（{sorted(produced)}）"
    )


def test_declared_codes_are_exactly_what_the_source_uses():
    """`DECLARED_CODES` == 源码里真的用到的码集 == 严重度表的键集。**三方核**。

    🔴 `DECLARED_CODES` 是**手写的**元组（不是 `tuple(POLICY_SEVERITY)` 派生）——
    派生的话本条就退化成恒真。手写带来两个真判据：
    · 声明了却没人在用 ⇒ 有人退休了一个码、忘了删这一行（或打错字）；
    · 有人在用却忘了声明 ⇒ 本批的码表不再是"本批产出的全集"。
    """
    produced = set(_produced_codes())
    declared = set(policy.DECLARED_CODES)
    tabled = set(policy.POLICY_SEVERITY)

    assert declared == tabled, (
        f"`DECLARED_CODES` 与严重度表分叉：只在声明侧 {sorted(declared - tabled)}，"
        f"只在表侧 {sorted(tabled - declared)}"
    )
    assert declared == produced, (
        f"码表与源码对不上：声明了但没人产 {sorted(declared - produced)}，"
        f"产了但没声明 {sorted(produced - declared)}"
    )
    assert len(policy.DECLARED_CODES) == len(declared), "`DECLARED_CODES` 里有重复"


# ── 结构：不许有裸字符串的 `return` ───────────────────────────────

def _pre_check(src: str) -> ast.FunctionDef:
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == "_pre_check":
            return node
    raise AssertionError(
        "在 guard.py 里找不到 `_pre_check` —— 抠法坏了，"
        "⛔ 不是「这条规则没了」，是函数的组织方式变了"
    )


def test_no_bare_string_return_in_pre_check():
    """🔴 `_pre_check` 里每一个 `return <非 None>` 都必须是 `PolicyDeny(...)` 调用。

    ⚠️ 它**不会**被上面那组"逐条驱动"的用例替代：新加的规则在 `RULES` 里
    没有条目 ⇒ 那组用例根本不会跑它 ⇒ 漏得安安静静。

    ## P2 变异的**实测**红色面（⛔ 别照抄"只有它一条红"那种直觉写法）

    把一条 `return PolicyDeny(...)` 改回裸字符串，**实测打红 4 条**：
    那条规则的参数化用例、两条扫源码的用例、以及本条 —— 因为后三条都是
    **读源码/查表**的判据，而源码里那个 `policy.CODE_*` 引用消失了。

    🔴 **要紧的是哪些没红**：`tests/test_mcp_ext_ssrf.py` **33 条全绿** ——
    文案逐字没变、该拒的照拒、远端一次都没被调用。⇒ 这类漏法是**静默**的，
    **行为面永远看不见它**，只有本文件这几条"读源码"的判据看得见。
    （我第一版在这里写的是"其余用例全绿"，**是错的**，实测当场订正。）
    """
    src = GUARD_SRC.read_text(encoding="utf-8")
    returns = [n for n in ast.walk(_pre_check(src)) if isinstance(n, ast.Return)]

    def _allows(r: ast.Return) -> bool:
        """放行 = `return None`（`Constant(None)`）**或**裸 `return`（`value is None`）。

        ⚠️ 两种写法都要认：`return None` 解析出来是 `Return(value=Constant(value=None))`，
        而不是 `value is None`（那只在裸 `return` 时成立）。只写后一种的话，
        `guard.py` 末尾那句 `return None` 会被当成"不带码的拒绝出口"而**误报**。
        """
        return r.value is None or (isinstance(r.value, ast.Constant)
                                   and r.value.value is None)

    denied = [r for r in returns if not _allows(r)]

    bare = [r.lineno for r in denied
            if not (isinstance(r.value, ast.Call)
                    and isinstance(r.value.func, ast.Name)
                    and r.value.func.id == "PolicyDeny")]
    assert not bare, (
        f"`guard._pre_check` 第 {bare} 行有一个**不带码**的 `return` ——\n"
        "⇒ 那次拒绝下游认不出是哪条政策 ⇒ 静默落默认档（`deny`），"
        "分级/统计/升级都会漏掉它。\n"
        "⇒ 改成 `return PolicyDeny(<文案>, policy.CODE_*)`。"
    )

    # 反向：规则数两边都要跟着走。`len(RULES)` 是"跑了用例的规则数"，
    # `denied` 是"源码里真的会拒绝的出口数"—— 分叉就是有一边漏改了。
    assert len(denied) == len(RULES), (
        f"`_pre_check` 有 {len(denied)} 个拒绝出口，而 `RULES` 里登记了 {len(RULES)} 条。\n"
        "⇒ 要么新规则没进 `RULES`（那它就没有「真的跑一遍」的用例），"
        "要么 `RULES` 里有一条已经从源码里删了。两处必须一起改。"
    )


# ── 严重度的语义约束 ────────────────────────────────────────────

def test_every_declared_severity_is_a_real_severity():
    """严重度必须是那三档之一 —— 错别字只有这里能发现。"""
    for code, sev in policy.POLICY_SEVERITY.items():
        assert sev in policy.SEVERITIES, f"{code} 的严重度 {sev!r} 不是三档之一"


def test_replay_denied_is_always_deny():
    """🔴 回放拒绝**必须**是 `deny` —— 回放无人值守。

    升级人审会让回放**卡死**（等着一个永远不会来的批准）；
    终止会让一次回放把任务打成 `failed`。设计稿 §6 那条红线就落在这条上，
    ⛔ 别为了"统一从严"把它改成 `escalate`/`abort`。
    """
    assert policy.POLICY_SEVERITY[policy.CODE_REPLAY_DENIED] == policy.SEVERITY_DENY


def test_unknown_code_and_plain_str_fall_back_to_deny():
    """🔴 兜底方向必须是 `deny` —— 这是本模块唯一一处 fail-safe 抉择。

    ⛔ 别"统一"成 `abort`：`abort` 会**终止任务**，而"取不到码"绝不是
    终止一个任务的充分理由。⚠️ 也⛔ 别改成 `escalate`：那会把每次取不到码
    变成一次无意义的人工确认。
    """
    assert policy.PolicyDeny("x", "没登记过的码").severity == policy.SEVERITY_DENY
    assert policy.severity_of("一段老路径的裸字符串") == policy.SEVERITY_DENY
    assert policy.severity_of(None) == policy.SEVERITY_DENY
    assert policy.severity_of(123) == policy.SEVERITY_DENY
    # 有码且登记过 ⇒ 按表来（证明上面那几条不是"恒返 deny"的空断言）
    for code, sev in policy.POLICY_SEVERITY.items():
        assert policy.severity_of(policy.PolicyDeny("x", code)) == sev


# ── 处置分叉（`loop._apply_policy_deny`）──────────────────────────

def _bind():
    """装一个信号对象，返回 `(signal, token)`。⚠️ 必须 `unbind`（`try/finally`）。"""
    s = control.new_signal()
    return s, control.bind(s)


def _tc() -> dict:
    return {"name": "mcp__srv__fetch"}


def _deny(code: str) -> policy.PolicyDeny:
    """⚠️ 必须在 `monkeypatch.setitem` **之后**构造 —— 严重度是构造时查表定下的。"""
    return policy.PolicyDeny("测试用拒绝文本", code)


def test_deny_severity_changes_nothing(monkeypatch):
    """🔴 默认档 = **逐字节等于今天**：不翻信号、不抛、调用方照常拿到拒绝文本。

    本批 8 个码全是这一档 ⇒ 这条同时也是"整个面 A 前半没有改变行为"的机器化陈述。
    """
    s, tok = _bind()
    try:
        asyncio.run(loop._apply_policy_deny(
            _deny(policy.CODE_SSRF_INTERNAL), store=None, row=None,
            task_id="t", tc=_tc()))
    finally:
        control.unbind(tok)
    assert (s.hit, s.kind) == (False, ""), "默认档翻动了中断信号 —— 行为已经变了"


def test_abort_severity_raises_policy_abort(monkeypatch):
    """🔴 `abort` ⇒ 翻 `KIND_POLICY_ABORT` + 抛 `_Paused`（由 `run_agent` 收口）。

    ⚠️ **两件都要断言**：只断言"抛了 `_Paused`"是不够的 —— 少了翻标记那一步，
    终局判定（读 `signal.hit`）会把它当成「正常跑完」⇒ 任务落 `completed`，
    而平台刚刚判定它**不该继续**。这正是 `raise_if_requested` 那条注释讲的坑。
    """
    monkeypatch.setitem(policy.POLICY_SEVERITY, policy.CODE_SSRF_INTERNAL,
                        policy.SEVERITY_ABORT)
    s, tok = _bind()
    try:
        with pytest.raises(control._Paused) as ei:
            asyncio.run(loop._apply_policy_deny(
                _deny(policy.CODE_SSRF_INTERNAL), store=None, row=None,
                task_id="t", tc=_tc()))
    finally:
        control.unbind(tok)
    assert ei.value.kind == control.KIND_POLICY_ABORT
    assert (s.hit, s.kind) == (True, control.KIND_POLICY_ABORT), "没翻信号"


def test_escalate_with_context_stops_for_approval(monkeypatch):
    """`escalate` 且有上下文 ⇒ **复用** `_stop_for_approval`（落待决行 + 停）。"""
    monkeypatch.setitem(policy.POLICY_SEVERITY, policy.CODE_SSRF_INTERNAL,
                        policy.SEVERITY_ESCALATE)
    calls: list[tuple] = []

    async def _fake(store, task_id, tc, row, *, reason_code="", reason=""):
        calls.append((store, task_id, tc, row, reason_code, reason))

    monkeypatch.setattr(loop, "_stop_for_approval", _fake)
    row = {"state": "pending"}
    # ⚠️ `store` 用**真的**替身（不是随便一个对象）：`_apply_policy_deny` 一进门就
    # 会朝它要一次计数（见那段 🆕 记账）。塞个字符串进去，这里测的就不是它了。
    store = _FakeStore(hits=1)
    asyncio.run(loop._apply_policy_deny(
        _deny(policy.CODE_SSRF_INTERNAL), store=store, row=row,
        task_id="t1", tc=_tc()))
    assert calls == [(store, "t1", _tc(), row,
                      policy.CODE_SSRF_INTERNAL, "测试用拒绝文本")], (
        "`escalate` 没有走 `_stop_for_approval` —— 那它既不会落待决行、也不会停下来，"
        "而这两件事是「等人点头」的全部内容"
    )
    # 🆕 V3：**理由跟着一起传**。`reason` 逐字等于 `str(deny)`（闸门里那句人写的原文），
    # ⛔ 不是按 `code` 现拼的一句话 —— 否则界面会显示一句闸门从没说过的话。
    # ⚠️ `hits=1` 且没有 `REPEAT_ESCALATION` 声明 ⇒ **⛔ 不得**带「第 N 次命中」附注
    #    （把它钉在上面那条等值断言里就够了：附注一出现，元组就不等了）。
    assert "第" not in calls[0][5], "这一次没有发生重复升级，理由里不该有次数附注"


def test_escalate_without_context_degrades_to_deny(monkeypatch):
    """🔴 无人值守时 `escalate` 降级成 **`deny`**（设计稿 §6「回放」行 + V8）。

    判据是**两件事同时成立**：① **不抛**（不打死任务、不挂起等一个不会来的人）；
    ② **不翻信号**（`hit` 仍是 `False`）—— 少了②，这次拒绝会被终局判定当成
    「平台主动中断」，任务落 `paused`/`waiting_human`，而它其实只是拒绝了一次调用。

    ⚠️ **⛔ 别把它改成 `abort`**（我第一版就是那么写的，理由写错了）：
    `deny` 的含义是**这次调用被拒绝**（拒绝文本回喂给模型、也进 trace），
    **危险的那次调用没有发生**；"照跑"对应的是返回 `None`。⇒ 相对这次调用，
    `deny` 本来就是 fail-closed 的，而 `abort` 会打死一个**用户刚批准过**的恢复任务
    （`_prepare_resume` **没有 `store`**，必然落这一支）。

    变异（`MUTATIONS` 里的 P3）：把这一支的 `return` 换成
    `control.raise_for_policy_abort()` ⇒ 本用例红。
    """
    monkeypatch.setitem(policy.POLICY_SEVERITY, policy.CODE_SSRF_INTERNAL,
                        policy.SEVERITY_ESCALATE)
    s, tok = _bind()
    try:
        # 不抛 = 降级成 deny（调用方照常把拒绝文本回喂）
        asyncio.run(loop._apply_policy_deny(
            _deny(policy.CODE_SSRF_INTERNAL), store=None, row=None,
            task_id="t", tc=_tc()))
    finally:
        control.unbind(tok)
    assert (s.hit, s.kind) == (False, ""), (
        "无人值守时翻动了中断信号 ⇒ 这次**拒绝**会被终局判定当成平台主动中断"
    )


# ── 🆕 重复命中的升级（§10 ③④ · V7）────────────────────────────
#
# 判据的形状：**静态档 + 重复次数 ⇒ 实际档**。三个分量各有各的骗法，
# 所以下面每条都只钉一个分量，且都拿"量出来的数"当输入（⛔ 不读代码猜）。

class _FakeStore:
    """最小 `AgentTaskStore` 替身 —— 只实现 `_apply_policy_deny` 会碰的那一个方法。

    ⚠️ 它**接受** `(task_id, code)` 并**记账**（`calls`）：这一点是刻意的，因为
    「有没有去数」本身就是要钉的事（见 `test_counting_runs_even_without_a_declaration`）。
    """

    def __init__(self, *, hits: int = 1, exc: Exception | None = None):
        self._hits, self._exc = hits, exc
        self.calls: list[tuple[str, str]] = []
        #: 🆕 批 11 · V3：每次 `add_decision` 收到的 `(tool, reason_code, reason)`。
        self.decisions: list[tuple[str, str, str]] = []

    def bump_policy_hit(self, task_id: str, code: str) -> int:
        self.calls.append((task_id, code))
        if self._exc is not None:
            raise self._exc
        return self._hits

    def add_decision(self, task_id: str, *, tool: str, args: dict,
                     reason_code: str = "", reason: str = "") -> dict | None:
        """形状照真身（只回 `id` / `grant_id` / `tool` / `args`）。

        ⚠️ 这里**必须真的收下** `reason_code` / `reason` —— V3 的用例就是靠它
        断言「理由到得了待决行」（真身多两个形参、替身不收 ⇒ `TypeError`，
        那是我加列时踩到的第一处红）。
        """
        self.decisions.append((tool, reason_code, reason))
        return {"id": "dec000000001", "grant_id": "g", "tool": tool, "args": dict(args or {})}


def test_factory_repeat_table_is_empty_and_therefore_changes_nothing():
    """🔴 阈值表**出厂为空** ⇒ 今天的行为逐字节不变（本批红线 2）。

    ## 这条用例红了**是设计**，⛔ 不是"改个数就行"

    要真的开一个阈值（例如「同一任务里第 3 次撞内网 ⇒ 停下来问人」），
    就把它写进 `policy.REPEAT_ESCALATION` —— **同时**这条会红。
    那时请顺手把下面那句 `== {}` 换成"改了、为什么"：这个阈值对**哪个租户**、
    依据**哪次观测**成立。阈值是运维口径，⛔ 不是我该拍的数字（所以出厂留空）。
    ⚠️ 别把这条删掉改成恒真（那就等于没有任何东西在守"出厂=今天"）。
    """
    assert policy.REPEAT_ESCALATION == {}, (
        "阈值表出厂不该有内容 —— 空表是「行为等于今天」的机器化陈述，\n"
        "而且阈值是运维口径（见 `policy.REPEAT_ESCALATION` 那段注释）。"
    )
    # 空表 ⇒ 无论第几次，`repeat_severity` 都恒等于静态档（逐码、逐次数都验一遍）。
    for code in policy.DECLARED_CODES:
        base = policy.POLICY_SEVERITY[code]
        for hits in (1, 2, 3, 99):
            assert policy.repeat_severity(code, hits, base) == base, (
                f"出厂配置下 {code} 第 {hits} 次命中被判成了别的档 —— "
                "没有声明就不该动(空 `REPEAT_ESCALATION` 是唯一的出厂形态)"
            )


def test_repeat_severity_upgrades_only_at_the_threshold_and_never_downgrades(monkeypatch):
    """纯函数：`(阈值, 目标档)` 的三条边界 —— 差一次不升 / 到点才升 / 只升不降。

    ⚠️ 最后那条（不降）不是洁癖：`REPEAT_ESCALATION` 的**值**是人工写进去的字面量，
    写错（把 `escalate` 填给了本该 `abort` 的码）在别处**看不出来** ——
    它会安静地把一个终止政策降成"停下来问人"。
    """
    monkeypatch.setitem(policy.REPEAT_ESCALATION, policy.CODE_SSRF_INTERNAL,
                        (3, policy.SEVERITY_ESCALATE))
    code, D, E, A = policy.CODE_SSRF_INTERNAL, policy.SEVERITY_DENY, \
        policy.SEVERITY_ESCALATE, policy.SEVERITY_ABORT

    assert policy.repeat_severity(code, 1, D) == D, "第 1 次就升了 —— 单次越界多半是笔误"
    assert policy.repeat_severity(code, 2, D) == D, "差一次就升了 —— 阈值没被当阈值"
    assert policy.repeat_severity(code, 3, D) == E, "到点了没升 —— 阈值形同虚设"
    assert policy.repeat_severity(code, 99, D) == E

    # 只升不降：静态档已经更强 ⇒ 一个字都不动。
    assert policy.repeat_severity(code, 99, A) == A, (
        "重复分量把一个 `abort` **降**成了 `escalate` —— 声明写错时静默放宽了政策"
    )
    # 没声明的码 ⇒ 恒等于静态档（⛔ 别写成"没声明就按最强处理"）。
    assert policy.repeat_severity(policy.CODE_ARG_TOO_LONG, 99, D) == D
    # 目标档不是三档之一（打错字）⇒ 不动。按最弱方向兜底，同 `severity_of`。
    monkeypatch.setitem(policy.REPEAT_ESCALATION, policy.CODE_ARG_TOO_LONG, (1, "升天"))
    assert policy.repeat_severity(policy.CODE_ARG_TOO_LONG, 99, D) == D


def test_repeat_severity_never_promotes_when_the_count_is_unavailable(monkeypatch):
    """🔴 `hits == 0` 是**"数不出来"**，⛔ 不是"第 0 次"（V7 的失败面）。

    ⚠️ 阈值被声明成 `0` / 负数时，**只写 `hits >= threshold` 是不够的**：
    `0 >= 0` 成立 ⇒ 一次记账失败（表缺 / 撞唯一索引）会换来一次**不必要的人审中断**
    —— 用户看到的是"任务莫名其妙停下来了"，而原因在计数表里。
    ⇒ `repeat_severity` 里那道 `hits < 1` 闸就是为这个声明形态存在的。

    ⚠️ 方向别搞反：这里**不是**要求"数不出来就从严"。从严本身也是错的
    （凭空终止/挂起一个任务），要求的是**退回静态档**（= 今天的行为）。
    """
    D = policy.SEVERITY_DENY
    for threshold in (0, -1, 1, 3):
        monkeypatch.setitem(policy.REPEAT_ESCALATION, policy.CODE_SSRF_INTERNAL,
                            (threshold, policy.SEVERITY_ESCALATE))
        assert policy.repeat_severity(policy.CODE_SSRF_INTERNAL, 0, D) == D, (
            f"阈值 {threshold}：'数不出来'（0）被判成了已达阈值 ⇒ "
            "一次记账失败换来一次不必要的人审中断"
        )


def test_counting_runs_even_without_a_declaration():
    """🔴 记账**每次政策拒绝都做**，⛔ 不看阈值表有没有声明。

    理由有两半，缺一不可：
    · **台账是判据本身** —— 不记就永远认不出"它在试探"（`models.AgentPolicyHit`）；
    · **写路径必须一直是活的** —— 只在有声明时记账，意味着"开阈值的那一天"
      正是这条写路径第一次跑的日子，而"第一次跑"与"跑得对"是两件事。

    变异（`MUTATIONS` 里的 P5）：给记账加一个 `code in REPEAT_ESCALATION` 前置条件
    ⇒ 本用例红（出厂表是空的，于是那次调用**根本没发生**）。
    """
    store = _FakeStore(hits=1)
    assert policy.REPEAT_ESCALATION == {}     # sanity：这条测的正是"没声明也记"
    asyncio.run(loop._apply_policy_deny(
        _deny(policy.CODE_SSRF_INTERNAL), store=store, row={"state": "pending"},
        task_id="t1", tc=_tc()))
    assert store.calls == [("t1", policy.CODE_SSRF_INTERNAL)], (
        "没有声明阈值时就不记账了 ⇒ 台账永远长不起来，而且打开阈值的那天"
        "是这条写路径第一次运行"
    )

    # ⚠️ 非政策拒绝（裸 `str`）没码 ⇒ **不该**去记一行 `code=""` 的垃圾。
    store2 = _FakeStore(hits=1)
    asyncio.run(loop._apply_policy_deny(
        "一段老路径的裸字符串", store=store2, row={"state": "pending"},
        task_id="t1", tc=_tc()))
    assert store2.calls == [], "老路径的裸字符串也被拿去记账了（会落一行空码）"

    # ⚠️ 没有 store（回放/恢复）⇒ 无从记起，如实不记（⛔ 别为此抛）。
    asyncio.run(loop._apply_policy_deny(
        _deny(policy.CODE_SSRF_INTERNAL), store=None, row=None,
        task_id="t1", tc=_tc()))


def test_repeated_hit_escalates_a_deny_into_a_pause(monkeypatch):
    """🔴 **V7 的主判据**：同一码重复到阈值 ⇒ 从「拒绝」变成「停下来问人」。

    两件都要断言，缺一不可：
    · 第 1 次（未到阈值）⇒ `_stop_for_approval` **一次都没被调用**（工具照原样被拒、
      循环继续 —— 这才是今天的行为）；
    · 第 3 次 ⇒ 它被调用**且带上了这次调用本身**（`escalate` 的全部内容就是
      "落待决行 + 停"）。
    ⚠️ 只断言后半句是假绿：**恒调 `_stop_for_approval`**（= 一次性命中就升级）
    在那种写法下照样全绿，而那正是本批要拦的形态。
    🆕 V3：第 3 次那条**逐字**断言带上「同一任务内第 3 次命中此政策」附注 ——
    这句话是**写这条行时**才成立的（恢复后重试会让计数继续涨）⇒ 它必须落进行里，
    ⛔ 不能留给界面回头去查计数表。

    变异（`MUTATIONS` 里的 P4）：去掉 `hits < 1 or` 之外的那半（即只判 `hits < 1`）
    ⇒ 第 1 次也升级 ⇒ 本用例红。
    """
    monkeypatch.setitem(policy.REPEAT_ESCALATION, policy.CODE_SSRF_INTERNAL,
                        (3, policy.SEVERITY_ESCALATE))
    seen: list[tuple] = []

    async def _fake_stop(store, task_id, tc, row, *, reason_code="", reason=""):
        seen.append((store, task_id, tc, row, reason_code, reason))

    monkeypatch.setattr(loop, "_stop_for_approval", _fake_stop)
    row = {"state": "pending"}

    store1 = _FakeStore(hits=1)
    asyncio.run(loop._apply_policy_deny(
        _deny(policy.CODE_SSRF_INTERNAL), store=store1, row=row, task_id="t1", tc=_tc()))
    assert seen == [], (
        "第 1 次命中就升级了人审 —— 单次越界多半是模型笔误（换个公网地址就完了），\n"
        "把每次笔误都变成人工确认 = 把一个本来能跑完的任务挂起来等人"
    )

    store3 = _FakeStore(hits=3)
    asyncio.run(loop._apply_policy_deny(
        _deny(policy.CODE_SSRF_INTERNAL), store=store3, row=row, task_id="t1", tc=_tc()))
    assert seen == [(store3, "t1", _tc(), row,
                     policy.CODE_SSRF_INTERNAL,
                     "测试用拒绝文本（同一任务内第 3 次命中此政策）")], (
        "重复到阈值了却没停下来问人 —— 阈值表声明了等于没声明"
    )


def test_policy_reason_reaches_the_decision_row(monkeypatch):
    """🔴 **V3 的主判据**：理由要真的**落进待决行**，而不只是传了个形参。

    ⛔ 别只测 `_stop_for_approval` 收到什么（上一条已经测了）—— 那证明不了它会往下传。
    这条**不 monkeypatch** `_stop_for_approval`，走真身：`_apply_policy_deny`
    → 真 `_stop_for_approval` → `store.add_decision(reason_code=…, reason=…)`
    → 落 `row["state"]=awaiting` + 抛 `_Paused`（`KIND_APPROVAL`）。

    三个分量**各自都可能单独坏**，所以三条都断言：
    ① 码（机器判：`reason_code` 是**已声明码**，界面按它决定挂不挂红色标记）；
    ② 文（人看：`reason` 逐字是闸门里那句话，附注只在重复升级时出现）；
    ③ 状态 + 信号（**停下来了**—— 传了理由却没停，用户根本看不到这条行）。

    反面（"工具自带闸门那条路不写政策原因"）在 `test_agent_approval.py`
    的 `_FakeStore.reasons` 上钉着 —— 两条路共用一台机器，所以**两边都要有断言**。
    """
    monkeypatch.setitem(policy.POLICY_SEVERITY, policy.CODE_SSRF_INTERNAL,
                        policy.SEVERITY_DENY)
    monkeypatch.setitem(policy.REPEAT_ESCALATION, policy.CODE_SSRF_INTERNAL,
                        (3, policy.SEVERITY_ESCALATE))
    s, tok = _bind()
    store, row = _FakeStore(hits=3), {"state": loop.STEP_PENDING}
    try:
        with pytest.raises(control._Paused) as ei:
            asyncio.run(loop._apply_policy_deny(
                _deny(policy.CODE_SSRF_INTERNAL), store=store, row=row,
                task_id="t1", tc=_tc()))
    finally:
        control.unbind(tok)

    assert store.decisions == [(
        "mcp__srv__fetch", policy.CODE_SSRF_INTERNAL,
        "测试用拒绝文本（同一任务内第 3 次命中此政策）")], (
        "待决行没拿到政策理由（或拿错了）—— 界面于是只能显示「有个工具要你批」，"
        "而用户要不要点头，取决于他知道不知道**为什么轮到它**"
    )
    assert row["state"] == loop.STEP_AWAITING and row.get("decision_id"), (
        "理由写进去了、却没把这一行标成 `awaiting` / 没记 `decision_id` ⇒ "
        "暂停是真的，但快照里查不到停在哪条决定上（恢复时 fail-closed 置 failed）"
    )
    assert ei.value.kind == control.KIND_APPROVAL and s.hit, "没翻信号：会被当成正常跑完"


def test_a_broken_counter_never_breaks_the_deny():
    """🔴 记账抛异常 ⇒ 这次**拒绝照样照常处置**（`_run_one_tool` 的契约是永不抛）。

    这是本批唯一一条"防御性"用例，理由是它可以**真的发生**：计数表缺（没跑迁移、
    兜底腿也没跑到）、库抖了、`store` 的形状变了。这三种都不是"政策拒绝"该付的代价。
    ⚠️ 反面同样要断言：**信号一次都不许翻** —— 否则一次记账故障会变成
    「任务被平台主动中断」，而用户完全看不出它跟计数有关。
    """
    s, tok = _bind()
    try:
        asyncio.run(loop._apply_policy_deny(
            _deny(policy.CODE_SSRF_INTERNAL),
            store=_FakeStore(exc=RuntimeError("表没了")),
            row={"state": "pending"}, task_id="t1", tc=_tc()))
        # `bump_policy_hit` 自己那条失败出口（返回 0）走的是同一个方向，一并钉住。
        asyncio.run(loop._apply_policy_deny(
            _deny(policy.CODE_SSRF_INTERNAL), store=_FakeStore(hits=0),
            row={"state": "pending"}, task_id="t1", tc=_tc()))
    finally:
        control.unbind(tok)
    assert (s.hit, s.kind) == (False, ""), (
        "记账坏了却翻动了中断信号 ⇒ 一次统计故障变成了「平台中断了任务」"
    )


def test_repeat_declarations_are_sane():
    """阈值表的**形状**约束 —— 出厂是空的，所以这条今天在空集合上通过。

    ⚠️ 它存在的理由是：这张表一出厂就是空的 ⇒ 上面那些行为用例**全都不会碰它**。
    真往里填的那天，填错（写成 1、写成更弱的档、写成不存在的码）**不会报错**，
    只会安静地不生效或不生效得更多。⇒ 把形状约束留在这里，填的人立刻看到。
    """
    for code, entry in policy.REPEAT_ESCALATION.items():
        assert code in policy.POLICY_SEVERITY, f"{code!r} 不是已声明的码"
        threshold, target = entry
        assert isinstance(threshold, int) and threshold >= 2, (
            f"{code}: 阈值 {threshold!r} —— 「重复」至少要 2 次才有意义。\n"
            "⚠️ 想第 1 次就升级 ⇒ 那是**静态档**的事（改 `POLICY_SEVERITY`），"
            "⛔ 不是往这张表里写 1：写成 0/负数还会让「数不出来」（`hits == 0`）"
            "这条路变得可达（见 `repeat_severity` 的第二道闸）。"
        )
        assert target in policy.SEVERITIES, f"{code}: 目标档 {target!r} 不是三档之一"
        base = policy.POLICY_SEVERITY[code]
        assert policy.SEVERITIES.index(target) > policy.SEVERITIES.index(base), (
            f"{code}: 目标档 {target!r} 不比静态档 {base!r} 强 ⇒ 这条声明是死的"
            "（`repeat_severity` 只升不降），可它看起来像「设了阈值」。"
        )


def test_policy_abort_note_is_written_by_both_consumers():
    """🔴 `POLICY_ABORT_NOTE` 的**两个消费者**都还在用它（一个常量两处引用）。

    ⚠️ 这条不测行为（那要跑整套任务链路），只钉**接线还在**：
    文案搬家到常量之后，最容易发生的退化是某一处**又写回了字面量**（或干脆忘了写）
    —— 那时统计桶按常量前缀认、界面按另一句话显示，两边都"正常工作"。
    """
    loop_src = LOOP_SRC.read_text(encoding="utf-8")
    runner_src = RUNNER_SRC.read_text(encoding="utf-8")
    for path, src in (("loop.py", loop_src), ("runner.py", runner_src)):
        assert "POLICY_ABORT_NOTE" in src, (
            f"{path} 没有用 `control.POLICY_ABORT_NOTE` —— 那一档的文案在这里是"
            "自己写的字面量（或压根没写）⇒ 与统计桶的前缀漂移，且是静默的"
        )
        assert control.POLICY_ABORT_NOTE not in src, (
            f"{path} 把这段文案**又抄了一遍**字面量 —— 必须引用常量（一个字符串两个消费者）"
        )


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
MUTATIONS = [
    # 🔴 P1 打**登记表**：删掉一个码 ⇒ "产码点都登记了"那条红。
    # ⚠️ 它**不会**让任何行为变差（`PolicyDeny` 兜底成 `deny`）——
    #    这正是这类漏法的可怕之处：一切正常工作，只是再也认不出来。
    ("P1 从严重度表里删掉一个码（产码点还在产它）",
     "src/octoever/agent/policy.py",
     "    CODE_ARG_TOO_LONG: SEVERITY_DENY,\n", "",
     "tests/test_agent_policy_codes.py::test_every_produced_code_is_declared"),
    # 🔴 P2 打**产码点**：把一条规则改回裸字符串（行为与文案**逐字不变**）。
    #    红色面实测 4 条（见 `test_no_bare_string_return_in_pre_check` 的 docstring），
    #    ⛔ 不要在这里写"只有一条会红"。真正要紧的是 `test_mcp_ext_ssrf.py`
    #    **33 条全绿**（实测；见上面那条用例的 docstring）—— 行为面看不见这类漏法。
    ("P2 把一条规则的 return 改回裸字符串（行为不变、认不出来）",
     "src/octoever/mcp_ext/guard.py",
     ('                return PolicyDeny(\n'
      '                    f"参数 {arg} 过长（{len(value)} 字，本工具上限 {limit} 字），"\n'
      '                    f"本次**未调用**外部服务。请缩短后重试。",\n'
      '                    policy.CODE_ARG_TOO_LONG)'),
     ('                return (f"参数 {arg} 过长（{len(value)} 字，本工具上限 {limit} 字），"\n'
      '                        f"本次**未调用**外部服务。请缩短后重试。")'),
     "tests/test_agent_policy_codes.py::test_no_bare_string_return_in_pre_check"),
    # 🔴 P3 打**处置分叉的方向**：`escalate` 拿不到「人」时改成 **`abort`**（打死任务）。
    #    ⚠️ 它看起来"更严"（毕竟拒绝了嘛），成本却落在**用户刚批准过的那次恢复**上
    #    —— `_prepare_resume` 没有 `store` ⇒ 必然落这一支 ⇒ 批准 = 任务被打死。
    #    ⚠️ 这个变异**不会**打红任何行为用例（拒绝照常、文案照常、信号也照常），
    #    只有 `test_escalate_without_context_degrades_to_deny` 看得见它。
    #    （🔴 我第一版把这条写反了：拿它当"往温和方向改"的变异。方向记在这里，
    #      免得下一个人按"越红越好"再翻回去。）
    ("P3 escalate 拿不到上下文时改成 abort（把刚被批准的恢复任务打死）",
     "src/octoever/agent/loop.py",
     "        return                      # 降级成 `deny`：拒绝文本照常回喂（见 docstring）",
     "        control.raise_for_policy_abort()  # 变异：升级成终止",
     "tests/test_agent_policy_codes.py::test_escalate_without_context_degrades_to_deny"),
    # 🔴 P4 打**阈值这道闸**：只保留"计数成功"那半，去掉"到点了吗"那半。
    #    ⚠️ 后果是**一次性命中就升级**（每次都停下来问人）—— 模型笔误一次
    #    （换个公网地址就能过的那种）也把任务挂起来等人。⛔ 别写成
    #    "把阈值改小"：那样打不出"单次越界"这条边界。
    ("P4 重复升级只判「数出来了」不判「到阈值了」（一次性命中就升级）",
     "src/octoever/agent/policy.py",
     "    if hits < 1 or hits < threshold:\n",
     "    if hits < 1:\n",
     "tests/test_agent_policy_codes.py::test_repeated_hit_escalates_a_deny_into_a_pause"),
    # 🔴 P5 打**记账的无条件性**：只在声明了阈值时才记账。
    #    ⚠️ 后果是静默的 —— 出厂表是空的 ⇒ 一次也不记 ⇒ 台账永远是空的，
    #    而"打开阈值的那天"就是这条写路径第一次运行的那天。
    #    行为面看不见（拒绝照常、文案照常）⇒ 只有本文件看得见。
    ("P5 只在声明了阈值时才记账（台账永远长不起来）",
     "src/octoever/agent/loop.py",
     "    if code and store is not None:\n",
     "    if code and store is not None and code in policy.REPEAT_ESCALATION:\n",
     "tests/test_agent_policy_codes.py::test_counting_runs_even_without_a_declaration"),
    # 🔴 P6 打**"数不出来"那条边界**：去掉 `hits < 1` 那道闸。
    #    ⚠️ 它单独看**什么都不改**（阈值出厂为空，没人声明 0）—— 红的条件是
    #    **阈值被声明成 0 或负数**：那时「数不出来」（`hits == 0`）会被判成已达阈值
    #    ⇒ 一次记账失败换来一次不必要的人审中断。⇒ 与用例里那个 `threshold=0` 配套。
    ("P6 去掉「数不出来」那道闸（阈值声明成 0 时 0 次被判成已达阈值）",
     "src/octoever/agent/policy.py",
     "    if hits < 1 or hits < threshold:\n",
     "    if hits < threshold:\n",
     "tests/test_agent_policy_codes.py::test_repeat_severity_never_promotes_when_the_count_is_unavailable"),

    # 🔴 V1 的装置（2026-10-04 收尾时补的）。**这条是本批最该有、却一直没有的一条**：
    #    V1 要证的是「默认档 = 逐字节等于今天」（红线 2），而在此之前它的判据
    #    `test_deny_severity_changes_nothing` **没有任何 red node 点名**
    #    （实测：抠遍全仓 `MUTATIONS`，零命中）⇒ 「默认档没变」这句话**红没红过没人验**。
    #    ⚠️ 打的是**出厂表里那一个码**，不是 `_apply_policy_deny` 的分叉：
    #       后者被 P3/`test_abort_…` 那一族守着，这里要守的是**配置的默认值**本身。
    ("V1 把一个码的出厂档从 deny 改成 abort（默认行为不再逐字节等于今天）",
     "src/octoever/agent/policy.py",
     "    CODE_SSRF_INTERNAL: SEVERITY_DENY,\n",
     "    CODE_SSRF_INTERNAL: SEVERITY_ABORT,\n",
     "tests/test_agent_policy_codes.py::test_deny_severity_changes_nothing"),

    # 🔴 V4 的**政策侧**那半（那个码被判 abort 之后，「翻信号 + 抛」这一步是谁做的）。
    #    ⚠️ 它与 `test_agent_terminal_dispatch.py::test_policy_abort_cannot_be_resumed`
    #       **各自独立**：那条管"落 `failed` 之后恢复必须被拒"，这条管"这一档真的翻了
    #       `KIND_POLICY_ABORT` 而不是滑回 `deny`"。把它改成 `return`（滑回默认档）
    #       ⇒ 任务被"照常放行"，而平台刚刚判定它不该继续。
    ("V4 政策侧 abort 档滑回 deny（判定'不该继续'却照常放行）",
     "src/octoever/agent/loop.py",
     "    control.raise_for_policy_abort()\n",
     "    return\n",
     "tests/test_agent_policy_codes.py::test_abort_severity_raises_policy_abort"),
]
