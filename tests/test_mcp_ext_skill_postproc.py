"""能力包的**结果收尾**（⑥ §4.3 / D7 / D8）：去标签 / 脱敏 / 截断，声明式、无脚本。

## 🔴 为什么是"声明式"

"让管理员写一段脚本来清洗结果"是**代码执行面**，而这个配置是**管理面**可写的
⇒ 一个能改配置的人就拿到了在平台进程里跑任意代码的能力。所以配置里只存**模式名**
（`id_card` 等），正则表是**代码里的常量**（也顺带挡住"灾难性回溯拖死每次调用"）。

## 🔴 是"尽力而为"，不是"已脱敏"

界面上那句话必须是「**降低**敏感信息进入模型上下文的概率」。模式表是有限的，
别的东西一概不管 ⇒ 当成合规保证去卖，上线后一定出事故。

## 🔴 后处理对**非远端结果**也会跑，但**不**含闸门拒绝文案（实测过的契约）

`loop.py:377` 的 `_run_post_process` 在 `if deny is not None: ... else:` 的
**`else` 分支内部** ⇒ 真调用那一路的三类结局（成功 / **超时** / **异常**）都过收尾，
而 `pre_check` 的**拒绝文案不过** —— 那是有意的：拒绝文案的全部价值是那句指引，
`max_chars` 会把指引截掉，模型于是只看到"被拒了"、看不到下一步该干什么。
本文件两条用例分别钉这两半（它们互为"有人把收尾挪出 if/else"的报警器）。
所以每一步仍然必须①独立 `try` ②不假设输入是 JSON/HTML ③绝不抛 ——
**超时/异常文案**照样是任意字符串。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.agent.loop import _run_one_tool
from octoever.agent.registry import ToolCtx, ToolSpec
from octoever.config import settings
from octoever.mcp_ext import postproc

#: 一个真实形态的身份证号（校验位是真的，但**不是任何人的**）。
ID_CARD = "11010519491231002X"
PHONE = "13812345678"
EMAIL = "someone@example.com"
BANK = "6222021234567890123"


def _post(**post):
    p = postproc.make_post_process({"id": "a", "tool": "q", "post": post})
    assert p is not None, f"这些配置本该做出一个后处理：{post}"
    return p


# ═══════════════════════════════════════════════════════════
# 1. 三种动作
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("mode,text,tag", [
    ("id_card", f"身份号 {ID_CARD} 已登记", "[身份证已脱敏]"),
    ("phone", f"联系电话 {PHONE}", "[手机号已脱敏]"),
    ("email", f"发到 {EMAIL} 即可", "[邮箱已脱敏]"),
    ("bank_card", f"卡号 {BANK}", "[银行卡已脱敏]"),
])
def test_each_mask_mode(mode, text, tag):
    out = _post(**{mode: True})(text)
    assert tag in out
    # 🔴 原文里那一串**必须真的没了**。只断言"标记出现"是**空用例**：
    # 一个"在原文后面追加一句标记"的实现照样能过那条，而敏感值原封不动进了上下文。
    assert ID_CARD not in out and PHONE not in out
    assert EMAIL not in out and BANK not in out, f"{mode} 只加了标记，原文还在：{out}"


def test_id_card_wins_over_bank_card():
    """🔴 顺序即优先级：18 位身份证号**也**匹配 16-19 位数字的银行卡模式。

    反过来跑 ⇒ 身份证被打成 `[银行卡已脱敏]`。内容确实脱敏了，但**说明是错的**
    —— 排障时会去找一张不存在的银行卡。
    变异：`MASK_MODES` 里把 `bank_card` 挪到 `id_card` 前面 ⇒ 本用例红。
    """
    out = _post(id_card=True, bank_card=True)(f"身份证 {ID_CARD}")
    assert "[身份证已脱敏]" in out and "[银行卡已脱敏]" not in out


def test_strip_html_runs_before_mask():
    """🔴 先去标签、再脱敏：号码被标签**切碎**时先脱敏是匹配不到的。

    `<b>138</b>12345678` 去掉标签才接得成 `13812345678`。
    变异：把 `_run` 里两步的顺序对调 ⇒ 本用例红（这个号码原样漏进模型上下文）。
    """
    out = _post(strip_html=True, phone=True)("<p>电话 <b>138</b>12345678</p>")
    assert "[手机号已脱敏]" in out
    assert "12345678" not in out
    assert "<b>" not in out and "</p>" not in out


def test_max_chars_truncates_and_says_so():
    """截断要**说出来**（模型与管理员都该知道这里是残缺的，别拿半句话当结论）。"""
    out = _post(max_chars=50)("啊" * 500)
    assert len(out) < 200 and "截断" in out


def test_no_action_means_no_hook():
    """🔴 没有可做的一律返回 `None`（**不装空函数**）。

    `ToolSpec.post_process = None` 是"不装"的既定形状，`_run_post_process` 据此直接跳过。
    装一个恒等函数会让每个工具多一次调用，且排障时看不出"这个包到底有没有收尾"。
    变异：`return None` 改成 `return lambda t: t` ⇒ 红。
    """
    assert postproc.make_post_process({"id": "a", "tool": "q"}) is None
    assert postproc.make_post_process({"id": "a", "tool": "q", "post": {}}) is None
    assert postproc.make_post_process({"id": "a", "tool": "q",
                                       "post": {"phone": False, "strip_html": False}}) is None
    assert postproc.make_post_process(None) is None


def test_non_string_passes_through_untouched():
    """非字符串输入原样返回（后处理的契约是 `str -> str`，但调用方可能给别的）。"""
    assert _post(phone=True)(None) is None


# ═══════════════════════════════════════════════════════════
# 2. 🔴 只能收紧：clamp 到全局上限（D7）
# ═══════════════════════════════════════════════════════════

def test_max_chars_is_clamped_to_the_global_cap():
    """🔴 能力包的 `max_chars` **只能收紧**，不能放大全局上限。

    不 clamp 的话，这个旋钮就成了"一个能力包改全局成本与上下文预算"的入口
    —— 而那个上限是**平台的**资源决策，不该由单个包改写。
    变异：把 `limit = min(raw_limit, max(1000, int(...)))` 里的 `min` 去掉 ⇒ 本用例红。
    """
    cap = max(1000, int(settings.agent_tool_output_max))
    out = _post(max_chars=10 ** 9)("啊" * (cap + 500))
    assert len(out) <= cap + 50, f"配置把上限放大了：{len(out)} > {cap}"


def test_max_chars_can_tighten():
    """成对：能收紧（否则"clamp"就变成了"忽略这个配置"）。"""
    cap = max(1000, int(settings.agent_tool_output_max))
    short = _post(max_chars=30)
    out = short("啊" * (cap + 500))
    assert len(out) < 100, out
    # 而且比不配时**真的更短**（成对断言，防"恒取全局上限"）
    assert len(out) < len(_post(strip_html=True)("啊" * 500))


# ═══════════════════════════════════════════════════════════
# 3. 一步塌了不拖累后面（每一步独立 try）
# ═══════════════════════════════════════════════════════════

def test_one_failing_step_does_not_take_down_the_rest(monkeypatch):
    """🔴 `mask` 那一步抛异常 ⇒ 它自己跳过，**截断照做**。

    变异：去掉 `_run` 里 mask 那层 `try` ⇒ 异常冒到 `_run_post_process`，
    后者按契约返回**原文**（连截断也没了）⇒ 本用例红。
    这条同时钉住"逐步独立 try"不是形式主义：`_run_post_process` 的外层兜底
    只会丢掉**整段**收尾，而这里要的是"少做一步，别的都做"。
    """
    monkeypatch.setattr(postproc, "_mask",
                        lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    out = _post(phone=True, max_chars=20)("啊" * 200)
    assert "截断" in out, f"一步失败把后面的步骤也带走了：{out}"


# ═══════════════════════════════════════════════════════════
# 4. 接在 `_run_one_tool` 上的**顺序**（这里是结构契约，不是风格）
# ═══════════════════════════════════════════════════════════

def _run(spec, args):
    # ⚠️ 显式解 4 个、回 3 个（⛔ 不用 `[:3]`）：理由见 `test_mcp_ext_ssrf.py::_run`
    # 那段 —— 批 10 改 arity 时漏跟的包装会让**整个文件静默不执行**。
    out, ok, ms, _attempts = asyncio.run(_run_one_tool(
        {"name": spec.name, "args": args}, [spec],
        ToolCtx(tenant_id="t_pp", username="alice"), 1, 1, lambda _e: None))
    return out, ok, ms


async def _handler(_a, _c) -> str:
    return f"远端返回 {PHONE}"


def _spec(post, *, pre_check=None):
    # ⚠️ `ToolSpec` 是 **frozen** 的（`registry.py`）—— 造完再改字段会抛
    # `FrozenInstanceError`，必须在这里一次给全。
    return ToolSpec(name="mcp__srv__a", description="d",
                    input_schema={"type": "object"}, readonly=True,
                    handler=_handler, pre_check=pre_check,
                    post_process=postproc.make_post_process(
                        {"id": "a", "tool": "q", "post": post}),
                    untrusted_output=True)


def test_post_process_runs_inside_the_untrusted_block():
    """🔴 顺序：`post_process`（`:377`）→ `_truncate`（`:380`）→ 包不可信块（`:384`）。

    断言的是"脱敏后的文本**在**不可信块**之内**"。变异：把 `post_process`
    挪到 `_wrap_untrusted` 之后 ⇒ 脱敏结果落在块外 ⇒ 红。
    这条顺序的实质：块内的内容才是"第三方说的"，脱敏是在**搬运它进上下文之前**做的；
    放到块外意味着先拼好整段再改，等于改的是我们**自己**生成的包装文本。
    """
    out, ok, _ = _run(_spec({"phone": True}), {})
    assert ok is True
    assert "<untrusted_document" in out
    assert PHONE not in out and "[手机号已脱敏]" in out
    # 标记在块**内**：`<untrusted_document ...>` 之后、`</untrusted_document>` 之前
    body = out.split("</untrusted_document>")[0]
    assert "[手机号已脱敏]" in body


def test_post_process_also_runs_on_timeout_and_error_text():
    """🔴 实测契约：**超时文案 / 异常文案**也会经过收尾（远端的异常消息嵌在里面）。

    `_run_post_process`（`:377`）在 `if deny is not None: ... else:` 的 **else 分支内部**
    ⇒ 真调用那一路的三类结局（成功 / 超时 / 异常）都过收尾。
    这条用例走过的是**异常**那一路：handler 抛的异常消息里带一个手机号，
    收尾必须把它脱掉 —— 而"异常消息"完全可能由远端构造（它把入参原样回显进报错）。
    变异：把 `out = _run_post_process(spec, str(out or ""))` 挪进 `try` 的
    **成功分支**（或给它加 `if ok` 守卫）⇒ 本用例红。
    """
    async def _boom(_a, _c):
        raise RuntimeError(f"远端报错：{PHONE} 无权限")

    spec = ToolSpec(name="mcp__srv__a", description="d",
                    input_schema={"type": "object"}, readonly=True, handler=_boom,
                    post_process=postproc.make_post_process(
                        {"id": "a", "tool": "q", "post": {"phone": True}}))
    out, ok, _ = _run(spec, {})
    assert ok is False and "出错" in out
    assert PHONE not in out and "[手机号已脱敏]" in out, out


def test_rejection_text_is_deliberately_left_intact():
    """🔴 pre_check 的拒绝文案**有意不进**收尾 —— 它的价值全在那句指引上。

    实测：`_run_post_process` 在 `:377` 的 `else` 分支里，闸门拒绝那条路（`:361-363`）
    根本走不到它。这不是遗漏，方向是对的：那条文案是我们自己的模板
    （唯一的第三方成分是模型填的那个越界值），而 `max_chars` 会把它截成
    "参数 url 的取值不在……" —— 模型看到"被拒了"却**看不到下一步该干什么**。
    变异：把收尾挪到 `if/else` **之外**（无条件执行）⇒ 本用例红。
    """
    from octoever.mcp_ext import guard

    pc = guard.make_pre_check("srv", [], [], skill={"id": "a", "tool": "q",
                                                    "rules": {"url": {"hosts": ["gov.cn"]}}})
    out, ok, _ = _run(_spec({"max_chars": 30}, pre_check=pc),
                      {"url": "https://evil.example.com/x"})
    assert ok is False, "越界域名没被拦"
    assert "截断" not in out, f"拒绝文案被截断了（指引丢了）：{out}"
    assert "请改用允许范围内的地址" in out, out


def test_rejection_text_is_not_wrapped_as_untrusted():
    """🔴 反向的一半：拒绝文案**不**进不可信块（它是我们写的，不是第三方说的）。

    与上一条合起来才是完整的契约：**后处理照跑，包装不跑**。
    变异：把 `_wrap_untrusted` 的条件从 `if ok and ...` 改成只要 `untrusted_output` ⇒ 红。
    （`tests/test_agent_loop.py` 里另有一条同类钉子 —— 那是 ⑤ 就有的。）
    """
    from octoever.mcp_ext import guard

    pc = guard.make_pre_check("srv", ["url"], [])
    out, ok, _ = _run(_spec({}, pre_check=pc), {"url": "http://10.0.0.5/"})
    assert ok is False
    assert "<untrusted_document" not in out
