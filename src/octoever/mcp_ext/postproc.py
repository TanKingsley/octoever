"""能力包（Skill）的**声明式**结果收尾。

设计稿 `docs/archive/mcp-skill-design.md` §4.3（D7 / D8）。

## 🔴 为什么是"声明式"而不是脚本

"让管理员写一段脚本来清洗结果" 是**代码执行面**（RCE），而这个配置是**管理面**可写的
⇒ 一个能改配置的人就拿到了在平台进程里跑任意代码的能力。所以这里**只有三种动作**，
而且每一种的参数都来自**代码里的常量表**：`mask` 存的是**模式名**（`id_card` 等），
不是正则 —— 存正则的话，管理员写一个灾难性回溯的表达式就能把每次调用拖死。

## 🔴 这是一个**尽力而为**的过滤器，不是"已脱敏"的保证

界面上那句话必须是「**降低**敏感信息进入模型上下文的概率」。原因：
① 模式表是有限的（身份证/手机/邮箱/银行卡），别的东西一概不管；
② 结果里可能本来就没有可识别的形态（比如远端返回的是哈希后的值）。
把它当合规保证去卖 = 上线后一定出事故。

## 🔴 它对**不止远端结果**也会跑，但**不**含闸门拒绝文案（实测过的契约）

`agent/loop.py::_run_one_tool` 里 `_run_post_process` 在 `:377`，位于
`if deny is not None: ... else: <真调用> ...` 的 **`else` 分支内部**（缩进在那层 else 里）
⇒ 以下三类都会经过这里：

| 进来的文本 | 过不过收尾 | 为什么 |
|---|---|---|
| 远端返回的内容 | ✅ | 本来要防的就是它 |
| **超时文案** / **异常文案** | ✅ | 里面嵌了远端的异常消息（第三方可影响） |
| **pre_check 拒绝文案** | ❌ **有意不过** | 见下 |

`pre_check` 的拒绝文案是我们**自己**的模板（唯一的第三方成分是模型自己填的那个越界值），
而且它的**全部价值是那句指引**（"请改用允许范围内的地址"）——
让它过一遍 `max_chars` 会**把指引截掉**，模型于是只看到"被拒了"而不知道下一步该干什么。
⇒ 拒绝文案必须**保持完整**，这是那条分支不进收尾的实质理由，不是遗漏。

所以每一步仍然必须：① 独立 `try`（一步塌了不影响后面）② 不假设输入是 JSON/HTML ③ 绝不抛
—— 因为**超时/异常文案**照样是任意字符串。
"""

from __future__ import annotations

import logging
import re
from typing import Callable

from ..config import settings

logger = logging.getLogger(__name__)

#: 可直接在界面上勾选的脱敏模式。🔴 增删这里 = 改用户可见的选项集合，
#: 且 `config_store.validate` 拿它校验（**唯一真值源**，别在别处再列一份）。
MASK_MODES = ("id_card", "phone", "email", "bank_card")

#: 模式名 → 正则 + 替换词。**常量表**（配置只存模式名，不存表达式）。
#: ⚠️ 顺序即优先级：`id_card` 必须排在 `bank_card` 之前 —— 18 位身份证号**也**匹配
#: 16-19 位数字，反过来跑会把身份证先打成银行卡的标记（内容脱敏了，但说明是错的）。
_PATTERNS: dict[str, tuple[re.Pattern, str]] = {
    "id_card": (
        re.compile(r"\b[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])"
                   r"(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]\b"),
        "[身份证已脱敏]",
    ),
    "phone": (re.compile(r"\b1[3-9]\d{9}\b"), "[手机号已脱敏]"),
    "email": (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[邮箱已脱敏]"),
    "bank_card": (re.compile(r"\b\d{16,19}\b"), "[银行卡已脱敏]"),
}

_TAG_RE = re.compile(r"<[^>]{0,4000}>")
_TRUNC_NOTE = "\n…（已按本工具的规则截断）"


def _mask(text: str, modes) -> str:
    for mode in modes:
        pat, repl = _PATTERNS[mode]        # 模式名已在 validate 里过表
        text = pat.sub(repl, text)
    return text


def make_post_process(skill: dict) -> Callable[[str], str] | None:
    """按能力包的 `post` 配置造一个闭包。**没有可做的就返回 `None`**。

    返回 `None` 而不是一个恒等函数：`ToolSpec.post_process` 的 `None` 是"不装"，
    `_run_post_process` 据此直接跳过 —— 装一个空函数会让每个工具多一次调用开销，
    也让"这个包到底有没有收尾"在排障时看不出来。

    编译在**装配时**发生（不在每次调用时现算）：与 `guard.make_pre_check` 同一条理由，
    配置里的畸形值要在装配那一步就暴露，而不是变成"每次调用都静默少做一步"。
    """
    if not isinstance(skill, dict):
        return None
    post = skill.get("post")
    if not isinstance(post, dict):
        return None

    modes = tuple(m for m in MASK_MODES if post.get(m) is True)
    strip_html = post.get("strip_html") is True

    limit = 0
    raw_limit = post.get("max_chars")
    if isinstance(raw_limit, int) and not isinstance(raw_limit, bool) and raw_limit > 0:
        # 🔴 clamp 到全局上限 —— 这个旋钮**只能收紧**（D7）。
        # 不 clamp 的话，能力包成了把 12k 上限放大到 1M 的入口，
        # 而那是"一个包改全局成本与上下文预算"。
        limit = min(raw_limit, max(1000, int(settings.agent_tool_output_max)))

    if not modes and not strip_html and not limit:
        return None

    def _run(text: str) -> str:
        if not isinstance(text, str):
            return text
        # 🔴 顺序：先去标签、再脱敏、最后截断。
        # 「先去标签」不只是卫生问题 —— `<b>138</b>12345678` 这种被标签**切碎**的号码
        # 先脱敏是匹配不到的；去掉标签把片段接起来才认得出来。
        if strip_html:
            try:
                text = _TAG_RE.sub("", text)
            except Exception as e:  # noqa: BLE001 —— 一步塌了不拖累后面
                logger.warning(f"[mcp_ext] strip_html 失败（跳过这一步）: {e}")
        if modes:
            try:
                text = _mask(text, modes)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"[mcp_ext] mask 失败（跳过这一步）: {e}")
        if limit and len(text) > limit:
            text = text[:limit] + _TRUNC_NOTE
        return text

    return _run
