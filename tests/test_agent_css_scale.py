"""智能调度的样式**基准**：字号 / 行高 / 间距 / 圆角 / 深色可达性。

### 为什么要有这个文件

2026-09-27 之前 `agent.css` 有 15 档字号，其中 10/10.5、11/11.5、12/12.5、13/13.5
四对只差 0.5px —— 1x 屏上根本分不出来，等于每个新组件都重新决定一次"这里该小一号
还是小半号"。行高 6 档、圆角 7 种写法、间距全是散值，同一个病。**根因不是"不好看"，
是"没有基准"**（`:root` 里有颜色/字号/阴影/字体四组 token，唯独没有 spacing）。

所以这里把基准**写死成断言**：以后新增样式要么从既有档位里挑，要么来改这个文件并说明
理由 —— 而不是又悄悄多出半档。

### 判据为什么是"取值集合 ⊆ 白名单"而不是逐行精确比对

逐行比对会把每一次无害的重排都变成红。真正要防的是**集合变大**（多出一个档位）。
⚠️ 代价：这个形状**挡不住"把一处 11px 改成别的已有档位"**（集合没变）—— 那属于设计
决定，不是漂移，不归闸门管。

### 深色那两条：把"接上"与"接得对"分开测

`[data-theme="dark"]` 有 10 条规则一度**永远不生效**（`agent-dist/index.html` 硬编码
`data-theme="light"`、且不读 `nl2sql-theme`，而门户 9 个 html 都读）。这不报错、不白屏，
只是用户在门户切了深色、进这个模块变白 ⇒ 只有断言能拦。接上之后还有第二层：
深色下不能留"浅底深字"的硬编码（`#a02020` 那类），否则底变深、字还是深红 = 读不见。

本仓铁律：**没红的用例是空用例** —— 每条用例的变异写在 docstring 里，改完按变异跑一遍。
"""

from __future__ import annotations

import re
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_CSS = _REPO / "src" / "octoever" / "static" / "css" / "agent.css"
_CSS_EXTRACTION = _REPO / "src" / "octoever" / "static" / "css" / "extraction.css"
_INDEX_SRC = _REPO / "frontend-agent" / "index.html"
_INDEX_DIST = _REPO / "src" / "octoever" / "static" / "agent-dist" / "index.html"
_PORTAL_INDEX = _REPO / "src" / "octoever" / "static" / "index.html"
_APP_VUE = _REPO / "frontend-agent" / "src" / "App.vue"

# 被收掉的那条 2px 五色渐变 —— 五个 Tailwind-400，其中四个是 success/warning/danger 的近亲。
# ⚠️ 它们**只准出现在注释里**，而 `_css()` 会先把注释抹掉 ⇒ 判据不会被注释误伤。
_装饰语义近亲 = ("#4ade80", "#facc15", "#fb923c", "#f87171", "#a78bfa")

# 允许的档位。加档位 = 改这里 + 一条理由，别在 CSS 里就地发明。
_FONT_SIZES = {"9px", "11px", "12px", "13px", "15px", "17px", "20px", "22px", "0"}
#                     ↑ 9px 是 `.tp-round>summary::before` 的 ▸ 三角，刻意比同级文字小一档
# ⚠️ 2026-10-30 曾试加 25px（报告屏页标题对齐原型）—— **撤回**：七屏标题必须同档
#    （`agentstats_struct_check.js` 钉着），单点抬会让报告屏与其余六屏撕裂。
#    真要 25px，是一场"七屏一起抬"的改动，不是往这个集合里加一个数。
_LINE_HEIGHTS = {"1", "1.2", "1.4", "1.6", "1.75", "1.9"}
_GAP = {"var(--space-1)", "var(--space-2)", "var(--space-3)",
        "var(--space-4)", "var(--space-5)", "0", "1px"}
#  `0 2px 2px 0` 是侧栏那枚激活竖条的半圆端；`50%` 是头像/圆点
#  🆕 2026-10-05 `var(--radius-sm) var(--radius-sm) 0 0`：左栏配置分组做成了**轻卡片**，
#  展开时标题行（`summary`）上两个角要跟卡片走、下面两个角必须是**直角**（下缘接内容区）。
#  ⚠️ 只写 `var(--radius-sm)` 的话，hover 时标题行那圈浅蓝底会在下面两个角露出**白色缺口**
#  （卡片自己的底）—— 不 hover 时两色相同、看不出来，所以是"只有悬停才露头"的那种。
#  ⇒ 四角写法是必需的，而它仍然是 **token 派生的**（⛔ 不是就地发明的 8px）。
_RADII = {"var(--radius)", "var(--radius-sm)", "var(--radius-xs)",
          "var(--radius-pill)", "var(--radius-code)", "50%", "0 2px 2px 0",
          "var(--radius-sm) var(--radius-sm) 0 0"}

# 「浅底深字」三兄弟：值只能出现在 token 定义行里
_TEXT_TOKENS = ("--c-warning-text", "--c-success-text", "--c-danger-text")


def _strip_comments(css: str) -> str:
    """抹掉注释，**保留行数**（换行照数补回去）。

    🔴 这一步不是洁癖：`--c-warning-light` 就出现在深色块的一句注释里
    （"原文这里写的是深色下 `--c-warning-light` 没被覆盖…"），于是"块里有没有这个
    token"这种**字符串包含**判据在**声明被删掉之后依然绿** —— 我自己写这条时踩了，
    变异测试当场打红。判据必须是"声明在不在"，而最快的办法是先把注释拿掉。
    """
    return re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), css, flags=re.DOTALL)


def _css() -> str:
    return _strip_comments(_CSS.read_text(encoding="utf-8"))


def _values(css: str, prop: str) -> set[str]:
    """某个属性的**全部取值**（去重）。用 `(?<![-\\w])` 挡掉 `row-gap`/`border-top-radius`。"""
    return set(re.findall(rf"(?<![-\w]){prop}:([^;{{}}]+)", css))


def _dark_block() -> str:
    m = re.search(r'\[data-theme="dark"\]\s*\{(.*?)\}', _css(), re.DOTALL)
    assert m, "深色块没了 —— 要么被删了，要么花括号被打断（那会让这条静默跳过）"
    return m.group(1)


def test_font_size_scale_是闭集():
    """字号只有白名单里那几档。

    变异：把任意一处 `font-size:11px` 改成 `font-size:10.5px`（回到收敛前那半档）⇒ 红。
    """
    bad = _values(_css(), "font-size") - _FONT_SIZES
    assert not bad, f"字号越界（新增档位要改 _FONT_SIZES 并写理由）：{sorted(bad)}"


def test_line_height_是闭集():
    """变异：把任意一处 `line-height:1.75` 改成 `1.72` ⇒ 红。"""
    bad = _values(_css(), "line-height") - _LINE_HEIGHTS
    assert not bad, f"行高越界：{sorted(bad)}"


def test_gap_必须走_spacing_token():
    """间距只有 5 档 token（外加 0/1px）。变异：把任意 `gap:var(--space-3)` 改回 `gap:7px` ⇒ 红。"""
    bad = _values(_css(), "gap") - _GAP
    assert not bad, f"gap 越界（0/1px 之外的间距都要用 --space-N）：{sorted(bad)}"


def test_border_radius_必须走_token():
    """圆角只有 token + 两个形状值。变异：把任意 `border-radius:var(--radius-pill)` 改成 `10px` ⇒ 红。"""
    bad = _values(_css(), "border-radius") - _RADII
    assert not bad, f"圆角越界：{sorted(bad)}"


def test_浅底深字只准出现在_token_定义行():
    """`#a02020` / `#0a7a55` / `#92610a` 这类"浅色底上的深字"，深色下会变成深底上的深字。

    它们必须收在 `--c-*-text` 里（深色块负责给亮值），不能散在规则里 —— 散着写就得
    给每条规则再补一条 `[data-theme="dark"]` 覆盖，而 2026-09-27 之前正是这么干的：
    8 处里补了 3 处、漏了 5 处。

    变异：把任意一处 `color:var(--c-danger-text)` 改回 `color:#a02020` ⇒ 红。
    """
    css = _css()
    offenders = []
    for tok in _TEXT_TOKENS:
        # 浅色块与深色块各有一处定义，两个值都要收着（漏一个就有一半主题没字色）
        hexes = re.findall(rf"{tok}:\s*(#[0-9a-fA-F]{{6}})", css)
        assert hexes, f"{tok} 没了 —— 深色下就没有对应的亮色可切"
        for hexv in hexes:
            for ln in css.splitlines():
                low = ln.lower()
                if hexv.lower() not in low:
                    continue
                # ⚠️ 判据必须是「这一行里 {token}: {值} 紧邻」，**不能**用行首锚 ——
                #    浅色块是 `--c-warning: …; --c-warning-light: …; --c-warning-text: #92610a;`
                #    一整行挤了三个 token，行首锚会把定义行自己判成违规。
                if f"{tok}: {hexv}".lower() in low:
                    continue
                offenders.append(f"{hexv} → {ln.strip()[:64]}")
    assert not offenders, "深色下会变成『深底深字』：" + "；".join(offenders)


def test_深色块覆盖四个浅底_token():
    """`*-light` 在深色下必须都换掉，否则"琥珀底 + 深琥珀字"会变成深色界面里一块近白底。

    变异：删掉深色块里的 `--c-warning-light` 那行 ⇒ 红。
    """
    dark = _dark_block()
    missing = [t for t in ("--c-success-light", "--c-warning-light",
                           "--c-danger-light", "--c-info-light") if t not in dark]
    assert not missing, f"深色下仍是近白底：{missing}"


def test_装饰只留品牌渐变():
    """全文件只准有一份装饰渐变，且不许借语义色的色相。

    2026-09-27 之前 `.nav-item.active::before` 用一条 2px **五色渐变**当"当前位置"标记，
    里面塞的 `#4ade80/#facc15/#fb923c/#f87171` 正是 success/warning/danger 的近亲 ——
    **颜色一旦既当信号又当装饰，就不再是信号**；而"当前位置"本就是位置语义，主色最贴。
    `body` 的两层径向洗色同批删掉（门户 `app.css` 是纯色、零装饰，方向是向它靠）。
    留下的唯一一处 = 品牌标记（logo 与助手头像**同一件事**，共用一个 token）。

    变异：把 `.nav-item.active::before` 的 `background` 改回那条 `linear-gradient(180deg,…)`
    ⇒ 红（命中 `_装饰语义近亲`）；把 body 的 `radial-gradient` 加回去 ⇒ 红；
    把那条统计屏底纹挪到别的选择器上（或把它从 `_底纹准许` 里删掉）⇒ 红。
    """
    css = _css()
    bad = [h for h in _装饰语义近亲 if h.lower() in css.lower()]
    assert not bad, f"装饰又在借语义色的色相：{bad}"
    # 🔴 2026-10-05 **放宽**（用户看完"光影层次"那一版之后要真毛玻璃）：从"全文件禁"收成
    #    "只准出现在白名单的规则里"。**不是把纪律撤掉** —— `radial-gradient` 之所以被禁，
    #    是因为它曾被用来做 `body` 的两层径向洗色（装饰借了语义色相）；而玻璃的**底纹是
    #    前提不是装饰**：没有它，`backdrop-filter` 模糊的还是一片纯色，玻璃感为零。
    #    ⚠️ 白名单比原来的禁令**判别力更强**：它同时说明了"哪里可以有"。
    #    ⛔ 加新条目前先问"为什么非它不可"，别让这张表变成"谁都能加"。
    #    🔄 同日再放宽一格：
    #    白名单从 `.stats-view` 扩到 `.main`（用户要**所有 tab** 都有底纹）——`.main` 是
    #    7 屏共享的画布，所以这一格**仍然是"一处"**，不是"到处都能加"。
    _底纹准许 = {".main"}
    bad_radial = [sel.strip() for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
                  if "radial-gradient" in body and sel.strip() not in _底纹准许]
    assert not bad_radial, (
        f"径向洗色只准出现在 {sorted(_底纹准许)} 里，这些地方也有：{bad_radial}")
    assert re.search(r"--grad-brand:\s*linear-gradient\(", css), "--grad-brand 的定义没了"
    for sel in (".sidebar-brand .logo", ".msg.assistant .msg-avatar"):
        m = re.search(rf"{re.escape(sel)}\{{([^}}]*)\}}", css)
        assert m, f"{sel} 这条规则没了"
        assert "var(--grad-brand)" in m.group(1), f"{sel} 没走 --grad-brand（又散出第二份渐变）"


def test_强调只给在飞与审批的三档():
    """任务卡的"显眼程度"是一条**设计决定**，不是随手加的色 —— 所以它要有断言。

    2026-09-28（用户：「等待审批或者运行过程中的提示卡片…目前只有左边栏有个色块，
    能不能显目一些，但是又不突兀」）把强调从"只有左色条"扩到三处：**色条加粗 +
    整圈描边 + 状态胶囊实心**。这条钉的就是"扩到了哪几档、扩在哪几处"。

    ⛔ **判据不是"有没有颜色"**（色条一直都在，那种断言永远绿），而是三个**边界**：
      · `done` / `failed` / `paused` 必须保持**中性描边** —— 一屏多张卡里它们不需要人
        动手，给它们也上色就是把这批改动刻意避开的"红黄绿混战"请回来；
      · `hitl`（审批）跟着走，但**只走描边**：琥珀色**没有**一对已验证的反白字
        （全 css 目录里 `--c-on-warning/-success/-danger/-info` 一个都不存在），
        所以它的胶囊不许实心化；
      · `running` / `waiting` 的胶囊走 `--c-on-accent` on `--c-accent` —— 这一对是
        `test_对比度_文字_token_达_AA` 九对里的第三行，实心化不许换成别的色对。

    🔴 还有一条**静默**的：实心胶囊里的 `.tk-spin` 若不同步换色，转圈就**看不见**了
    （它的 `border-top-color` 就是 `--c-accent`，压在实心主色上只剩一个静止的空圆环，
    看起来像卡住）—— 这类"改了一处、另一处悄悄失效"正是本仓要拦的形状。

    变异：① 删掉"在飞"那条里的 `border-color:`（只剩色条）⇒ 红；
          ② 把两处 `border-left-color` 挪到 `border-color` **之前**（简写会把它刷掉）⇒ 红；
          ③ `.tk-chip.running,.tk-chip.waiting` 改回 `--c-accent-light` ⇒ 红；
          ④ 删掉 `.tk-chip.running .tk-spin…` 那条 ⇒ 红；
          ⑤ 把 `.tk-card.st-done` 也加进整圈描边那条 ⇒ 红（中性档被染色）；
          ⑥ 把 `.tk-chip.hitl` 并进实心化那条 ⇒ 红。
    """
    css = _css()

    def body(sel: str) -> str:
        m = re.search(rf"{re.escape(sel)}\{{([^}}]*)\}}", css)
        assert m, f"{sel} 这条规则没了（花括号被打断会让这条静默跳过）"
        return m.group(1)

    for sel, hue in ((".tk-card.st-running,.tk-card.st-waiting", "--c-accent"),
                     (".tk-card.st-hitl", "--c-warning")):
        b = body(sel)
        assert "border-left-width:4px" in b, f"{sel} 的色条没加粗：{b}"
        assert f"color-mix(in srgb,var({hue}) " in b, f"{sel} 没有整圈描边：{b}"
        assert f"border-left-color:var({hue})" in b, f"{sel} 的色条不再走 {hue}：{b}"
        # 🔴 顺序是硬的：`border-color` 是**四边简写**，写在后面会把左边那条刷掉。
        assert b.index("border-color:") < b.index("border-left-color:"), (
            f"{sel} 里 `border-color` 简写在 `border-left-color` 之后 ⇒ 色条被刷成混色（静默变淡）")

    # 中性档：一个都不许有整圈描边
    for sel in (".tk-card.st-done", ".tk-card.st-failed",
                ".tk-card.st-paused", ".tk-card.st-pausing,.tk-card.st-stopping"):
        b = body(sel)
        assert "border-color" not in b.replace("border-left-color", ""), \
            f"{sel} 是被刻意留成中性的档，别给它上描边：{b}"

    chip = body(".tk-chip.running,.tk-chip.waiting")
    assert "background:var(--c-accent)" in chip and "color:var(--c-on-accent)" in chip, \
        f"「在飞」两档的胶囊不是实心主色：{chip}"
    assert "--c-accent-light" not in chip, "实心胶囊又退回浅底了（强调等于没做）"
    # ⚠️ `--c-warning-light`/`--c-warning-text` 是审批档的，不许它跟着实心化
    hitl_chip = body(".tk-chip.hitl")
    assert "background:var(--c-accent)" not in hitl_chip, \
        f"审批档被并进实心化 ⇒ 琥珀底配反白字（对比度会掉到 2.65:1）：{hitl_chip}"
    spin = body(".tk-chip.running .tk-spin,.tk-chip.waiting .tk-spin")
    assert "border-top-color:var(--c-on-accent)" in spin, \
        f"实心胶囊里的转圈没换色 ⇒ 它压在实心主色上**看不见**了：{spin}"

    # ⛔ CSS 写对了**不等于挂得上**：`.st-*` 与胶囊的类名都是 `state.key` 拼出来的
    #    （`TaskCard.vue` 的 `:class`）。把某个 `key:` 改名 ⇒ 上面全部照绿，而卡上一滴
    #    颜色都没有 —— 「选择器静默不匹配而构建全绿」正是本仓写进 `checks/` 的形状。
    src = (_REPO / "frontend-agent" / "src" / "components" / "TaskCard.vue").read_text(encoding="utf-8")
    assert 'class="tk-card" :class="[`st-${state.key}`' in src, \
        "任务卡的类名不再是 `st-${state.key}` ⇒ 上面那些 `.st-*` 规则全部挂不上"
    for k in ("running", "waiting", "hitl"):
        assert f"key: '{k}'" in src, \
            f"`TaskCard.vue` 的状态表里没有 `key: '{k}'` ⇒ `.st-{k}` / `.tk-chip.{k}` 挂不上"


def test_采集进度条的两个档位不共用一个形状():
    """「等待采集完成」那条进度条（2026-09-28）—— 钉的是**两个档位长得不一样**。

    用户原话：「目前爬虫的进度能同步到调度这边吗？…**不要数字，显示百分比**是不是更好呢」。
    文案与判据归 `TaskCard.vue`（`frontend-agent/checks/taskcard_await_progress_check.js`
    守三档语义），这条只管**画出来的形状**：

      · 有分母 ⇒ 条按比例填（宽度由内联绑定给，见下）；
      · **没有分母** ⇒ `.indet` 来回流动。

    🔴 三条**静默**的坏法，各自都会被一条断言拦住：
      1. **填充条自己在 CSS 里定宽**（`width:`）⇒ 内联绑定的百分比被盖掉，条**永远不动**，
         而"有宽度、有颜色"看起来完全正常；
      2. **不定档忘了 animation** ⇒ 它就是一个静止的短块，比转圈更像"卡住了"
         （正是加这条进度条要解决的问题）；
      3. **百分比数字画到填充条上** ⇒ 那是 11px 的 `--c-text-muted` 压在 `--c-accent` 上，
         而全仓**没有**一对已验证的「accent 底 + 小字」token —— 这正是同一天卡片描边那批
         否掉"整块染底"的同一条理由（闸门 `test_对比度_文字_token_达_AA` 只看 token 对，
         **看不见**这类"把字摆到某个 token 底上"的算式）。

    ⚠️ 与 `test_强调只给在飞与审批的三档` 一样，最后要回 `TaskCard.vue` 核类名 ——
    CSS 写对了不等于挂得上（`indet` 是个**绑定出来的**类名，改个字母就静默不匹配）。

    变异：**逐条在文件末尾的 `MUTATIONS` 里**（B1~B8，都由 `scripts/mutate.py` 跑）——
          填充条自带宽度 / 删不定档 / 删 keyframes / 填充条加字色 / 不定档改 margin /
          轨道不裁切 / 百分比改 secondary / `TaskCard.vue` 里把 `indet` 改名，八条全红。
    """
    css = _css()

    def body(sel: str) -> str:
        m = re.search(rf"{re.escape(sel)}\{{([^}}]*)\}}", css)
        assert m, f"{sel} 这条规则没了（花括号被打断会让这条静默跳过）"
        return m.group(1)

    bar = body(".tk-prog-bar")
    assert "background:var(--c-border)" in bar, f"轨道不是走的 token：{bar}"
    assert "overflow:hidden" in bar, f"轨道没裁切 ⇒ 流动的条会跑到条外面：{bar}"

    fill = body(".tk-prog-fill")
    # 🔴 宽度只能来自行内绑定（`progress.pct + '%'`）。CSS 里再写一条就把它盖住了。
    assert "width:" not in fill, (
        f"填充条在 CSS 里自带了宽度 ⇒ 行内绑定的百分比被盖掉，条永远不动：{fill}")
    assert "background:var(--c-accent)" in fill, f"填充条不走主色 token：{fill}"
    assert "color:" not in fill, (
        f"填充条上摆了文字色 ⇒ 迟早有人把百分比数字画上去，而 accent 底 + 小字无验证色对：{fill}")

    indet = body(".tk-prog-fill.indet")
    assert "animation:tk-indet" in indet, (
        f"不定档没有动画 ⇒ 它是个静止的短块，读起来就是「卡住了」：{indet}")
    # 用 transform 平移，⛔ 不是 margin-left（那是每帧一次布局）
    assert "margin-left" not in indet, f"流动用 margin 做 ⇒ 每帧一次布局：{indet}"
    assert re.search(r"@keyframes\s+tk-indet\s*\{", css), "`@keyframes tk-indet` 没了 ⇒ 动画不成立"

    # 数字（百分比）只活在 `.tk-prog-t` 里，且必须走 token
    t = body(".tk-prog-t")
    assert "color:var(--c-text-muted)" in t, f"百分比文案没走 token：{t}"

    # ⛔ 类名是**绑定出来**的（`:class="{ indet: … }"` 与 `class="tk-prog-fill"`），
    #    改名 ⇒ 上面全绿而屏幕上什么都没有。
    src = (_REPO / "frontend-agent" / "src" / "components" / "TaskCard.vue").read_text(encoding="utf-8")
    assert 'class="tk-prog"' in src and 'class="tk-prog-bar"' in src, \
        "`.tk-prog` / `.tk-prog-bar` 两个类名与 CSS 对不上 ⇒ 规则挂不上"
    assert 'class="tk-prog-fill"' in src and "indet: progress.pct === null" in src, \
        "`.tk-prog-fill` 的 `indet` 类不再由 `progress.pct === null` 绑出 ⇒ 不定档永远不生效"


def test_轮次色档_相邻不同色且取模数等于档数():
    """Trace 面板「第 N 轮」那条彩色左边条：**取模数 == CSS 档数**，且**档数 ≥ 2**。

    ### 为什么是这两条（2026-10-02 改口径；旧口径 = 「档数 ≥ 轮次上限」）

    `TracePanel.vue` 写的是 `:class="'rc' + (g.idx % N)"` —— 按**出现顺序**取模。
    旧口径把它与 `agent_max_iters` 绑在一起：`idx` 每段 +1 ⇒ 相邻两段必不同色，
    只有相隔 N 段才撞色；而一条任务的段数上限就是轮次上限 ⇒ **N ≥ cap** 才保证
    一条任务内没有两段同色。

    🔄 **10-02 用户拍板作废旧口径**：轮次上限抬到 **30**，色档**保持 8**。理由不是
    "成本"而是"扩了也没用"—— 色相环 30 等分后相邻两色人眼分不出，扩档只是让判据
    变绿，不会让界面更好读。⇒ **有意接受第 9 轮起颜色重复**（碰撞间隔 = 8 轮）。
    ⛔ 别把这条判据改回 `n >= settings.agent_max_iters`：那会把一个已被产品作废的
    约束复活，而满足它的唯一办法就是加 22 个没人分得出的色。

    剩下两条仍然必须成立：
      1. **取模数 == CSS 档数** —— 不等 ⇒ 超出的类名没有对应规则，色条**褪成默认色**
         且**不报错**（这条 js 侧 `trace_struct_check.js` 也钉，双保险是故意的：
         那是构建期、这是测试期）；
      2. **档数 ≥ 2** —— 「相邻两段必不同色」这条性质 ⇔ N ≥ 2。N == 1 时全部同色，
         左边条退化成分隔线，而它存在的全部理由就是"连着往下滚时靠颜色分辨段号"。

    🔴 这条耦合**真的断过一次**（旧口径的那次）：注释里原本写着「`max_iters` 默认 4
    ⇒ 正常情况根本轮不到重复」（写于 `3e9ad3c`，当时默认值确实是 4），而 v0.137.0
    （`6b5b3af`）把 `agent_max_iters` 由 5 抬到 8 —— 抬档的人**不会**想到要去看前端
    一个 CSS 类的个数。⇒ 判据第 2 条正是从那次留下的、**与上限无关**的那一半。

    变异（文件末尾 `MUTATIONS`，**成对**，各打一条断言）：
      · **B17** 前后端**一起**退到 1 档（`% 8` → `% 1` 且只留 rc0）⇒ 一致那条仍过，
        红的只能是「档数 ≥ 2」；
      · **B18** 只删 CSS 那三档、模板仍取模 8 ⇒ 红的是一致那条。
    """
    src = (_REPO / "frontend-agent" / "src" / "components" / "TracePanel.vue").read_text(
        encoding="utf-8")
    # 与 js 侧那条检查同一条判据（`['"]rc['"] + … % N`）：⛔ 别按 `idx % ` 找 ——
    # 那样会把注释里举的例子一起匹配上，于是"源码改了"反而可能被注释里的 8 蒙混过关。
    m = re.search(r"""['"]rc['"]\s*\+[^%]*%\s*(\d+)""", src)
    assert m, "TracePanel.vue 里找不到颜色档的取模表达式 `'rc' + (… % N)`"
    n = int(m.group(1))

    defined = len(re.findall(r"\.trace-panel \.tp-round\.rc\d+\{", _css()))
    assert n == defined, (
        f"取模数 {n} != CSS 里的档数 {defined} ⇒ 要么有档永远取不到，要么有色值取不到"
        "（两边必须一起改；js 侧 `trace_struct_check.js` 也钉这一条）")

    assert n >= 2, (
        f"颜色档只有 {n} 档 ⇒ 每一段都是同一个颜色（或没有颜色），"
        "左边条退化成分隔线。它存在的理由是「连着往下滚时靠颜色分辨段号」"
        "（见 `agent.css` 那条注释）。⚠️ 与 `agent_max_iters` **无关** —— 那条耦合"
        "已于 2026-10-02 作废（上限 30 / 档数 8，有意接受重复）")


def test_文字色只准走_token_或白():
    """`color:` 的字面量**只准是 `#fff`**（白字配主色底，两个主题下都对）。

    🔴 这条闸门的形状是被一次**漏网**逼出来的：`.tp-status.ok` 写的是 `#0b7a5b`，
    而 `--c-success-text` 是 `#0a7a55` —— **差两个字符**。于是按"点名禁止某些 hex"写的
    `test_浅底深字只准出现在_token_定义行` 永远抓不到它（深色下 = 深绿底 + 深绿字，读不见）。
    ⇒ 判据反过来写：**只允许白**，那么任何硬编码字色都会红，不必预先知道它的值。

    变异：把任一 `color:var(--c-success-text)` 改回 `#0a7a55`（或任意 hex）⇒ 红。
    """
    bad = {m.group(1).strip()
           for m in re.finditer(r"(?<![-\w])color:\s*([^;}]+)", _css())
           if not m.group(1).strip().startswith(("var(", "color-mix("))
           and m.group(1).strip().lower() not in ("#fff", "#fff!important")}
    assert not bad, f"硬编码字色（深色下不会跟着变）：{sorted(bad)}"


def test_三栏预算自洽():
    """中栏下限 / 左栏下限 / 右栏默认宽 / Trace 默认展开的门 —— **四个数是一笔账**。

    门的含义 = 「各栏最小宽度之和」：`门 == 左栏下限 + reserve`
    （reserve = 侧栏 + 右栏 + 把手 + 中栏下限）⇒ `1032 == 300 + (50 + 380 + 2 + 300)`。
    ⚠️ 判据是**从代码里现算**的，⛔ 不是拿 1032 当契约：无论哪一项被改，这个等式都必须
    重新成立 —— 改了左栏下限却不改门，门就守不住中栏（2026-09-27 之前那个 900 正是如此：
    它取自 `@media (max-width:900px)`，与本布局无关，于是 900~1032 那一档右栏默认开着、
    中栏掉到 300 以下）。
    🔴 同时钉住 `.chat-col` 的下限 == reserve 的**末项**：本仓出过"同一个数有两份实现"
    的事（右栏 380 就有一份内联 + 一份样式表），而这两处的读者完全看不到对方。

    变异：`TRACE_DEFAULT_MIN_W` 改回 900 ⇒ 红；`.chat-col{min-width:300px}` 改回 `0` ⇒ 红。
    """
    vue = _APP_VUE.read_text(encoding="utf-8")
    m = re.search(r"TRACE_DEFAULT_MIN_W\s*=\s*(\d+)", vue)
    assert m, "TRACE_DEFAULT_MIN_W 没了"
    gate = int(m.group(1))

    calls = [c for c in re.findall(r"useColumnResize\(\s*\d+\s*,\s*\{([^}]*)\}", vue)
             if "reserve" in c]
    assert len(calls) == 1, f"带 reserve 的 useColumnResize 有 {len(calls)} 处（应为 1）"
    body = calls[0]
    mm = re.search(r"\bmin:\s*(\d+)", body)
    assert mm, f"左栏下限解析不出来：{body!r}"
    cfg_min = int(mm.group(1))
    expr = re.search(r"\breserve:\s*([^,}]+)", body).group(1)
    terms = [int(t) for t in re.findall(r"\d+", expr)]
    assert len(terms) >= 2, f"reserve 解析不出项：{expr!r}"

    col = re.search(r"\.chat-col\{([^}]*)\}", _css())
    assert col, "`.chat-col{…}` 这条规则没了"
    mc = re.search(r"min-width:\s*(\d+)px", col.group(1))
    assert mc, f"`.chat-col` 没有像素下限了：{col.group(1)!r}"
    center_min = int(mc.group(1))

    assert center_min == terms[-1], (
        f"中栏下限对不上：`.chat-col{{min-width:{center_min}px}}` "
        f"vs reserve 末项（中栏最小）{terms[-1]} —— 改一处必须改另一处")
    assert gate == cfg_min + sum(terms), (
        f"Trace 默认展开的门 {gate} ≠ 左栏下限 {cfg_min} + reserve 各项之和 {sum(terms)} "
        f"= {cfg_min + sum(terms)} ⇒ 门开着也守不住中栏")


_HEX = re.compile(r"#[0-9a-fA-F]{3,6}")


def _expand(hexv: str) -> str:
    """`#fff` → `#ffffff`、统一小写 —— 不然 `#FFF` 与 `#fff` 会被判成两个值。"""
    h = hexv.lstrip("#").lower()
    return "#" + ("".join(c * 2 for c in h) if len(h) == 3 else h)


def _blocks(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    """（浅色, 深色）两份 token 表。

    ⚠️ 只收**纯 hex** 值 —— `color-mix()` / `var()` 那些进不来（要算对比度就得先解析它们，
    那是另一件事）。调用方据此判断该不该要求某个 token 在场。
    """
    css = _strip_comments(path.read_text(encoding="utf-8"))
    out = []
    for pat in (r":root\s*\{(.*?)\}", r'\[data-theme="dark"\]\s*\{(.*?)\}'):
        m = re.search(pat, css, re.DOTALL)
        assert m, f"{path.name} 少了 {pat} 块（花括号被打断会让这条静默跳过）"
        out.append({mm.group(1): _expand(mm.group(2)) for mm in
                    re.finditer(r"(--[\w-]+):\s*(#[0-9a-fA-F]{3,6})\s*;", m.group(1))})
    return out[0], out[1]


def _luminance(hexv: str) -> float:
    """WCAG 相对亮度。⚠️ 判据必须是**现算**的 —— 把比率写死在断言里，改 token 也照样绿。"""
    ch = [int(hexv[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    f = lambda v: v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (f(v) for v in ch)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    la, lb = _luminance(a), _luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


# 每一对都是"这行字坐在那个底上"。⚠️ 底取**最差的那个**：--c-bg(#f6f8fb) 比 --c-surface(#fff)
# 暗，同一个字色压在上面比率更低 —— 2026-09-27 之前正是拿白底算的，把一个 2.68:1 说成了 2.85:1。
_AA_对 = (
    ("--c-text", "--c-bg"), ("--c-text", "--c-surface"),
    ("--c-text-secondary", "--c-bg"), ("--c-text-secondary", "--c-surface"),
    ("--c-text-muted", "--c-bg"), ("--c-text-muted", "--c-surface"),
    ("--c-accent", "--c-bg"), ("--c-accent", "--c-surface"),
    ("--c-on-accent", "--c-accent"),
)


def _hex3(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _resolve(token: str, *blocks: str) -> str | None:
    """按 `blocks` 的**顺序**找这个 token 的**实际颜色**，解成 `#rrggbb`；解不出返回 None。

    🔴 为什么非解不可：深色块的 `--c-danger-light` / `--c-warning-light` 是
    `color-mix(in srgb, … 16%, --c-surface)`，而 `_blocks()` **只收纯 hex** ⇒
    "拿不到值就跳过"会让断言在最该管的那一半主题上**静默失效**。
    `color-mix(in srgb, A p%, B)` 按 CSS 定义 = 在 sRGB（即编码后的）分量上线性插值。

    🔴 **`blocks` 是个列表、不是一个块**，这正是本函数存在的第二个理由：深色块只覆盖
    一部分 token（`--c-danger` 本身就没被覆盖）⇒ 被混进去的那个 token 要**回落到 `:root`**。
    传单块的话 `--c-danger-light` 会解不出来，而那种失败长得像"这个 token 不存在"。

    ⚠️ **两种写法必须"逐块"试完，⛔ 不能"按写法分两轮"**：先全表找 hex、再全表找
    `color-mix` 的话，深色的 `--c-warning-light` 会在**深色块被跳过**的情况下命中 `:root`
    里那个浅色的 `#fffbeb` —— 于是"深色主题"那一轮其实拿浅色值在算，
    两种写法都"有值"、断言看着是绿的，**而深色那一半从来没被测过**。
    （2026-09-28 正是变异 B12「只动深色块」把这条打出来的。）
    """
    for raw in blocks:
        m = re.search(rf"{token}:\s*(#[0-9a-fA-F]{{6}})\s*;", raw)
        if m:
            return m.group(1).lower()
        # ⚠️ 被混的 token 在深色块里是**包着 `var()` 的**（`color-mix(in srgb, var(--c-danger)
        #    16%, var(--c-surface))`）⇒ 正则必须容下那层壳，⛔ 别只写裸 token 名。
        m = re.search(
            rf"{token}:\s*color-mix\(in srgb,\s*(?:var\()?(--[\w-]+)\)?\s+"
            r"(\d+)%,\s*(?:var\()?(--[\w-]+)\)?\s*\)", raw)
        if not m:
            continue
        a, b = _resolve(m.group(1), *blocks), _resolve(m.group(3), *blocks)
        if not a or not b:
            return None
        p, ca, cb = int(m.group(2)), _hex3(a), _hex3(b)
        r, g, bl = (round(ca[i] * p / 100 + cb[i] * (1 - p / 100)) for i in range(3))
        return f"#{r:02x}{g:02x}{bl:02x}"
    return None


# 等待采集那三颗键的 hover 填充（2026-09-28 用户：「三个按钮 hover 时能不能加点不一样的
# 颜色填充呢」）。三档色相按**语义**分：往前走（蓝）/ 停掉采集（红）/ 离开对话（琥珀）。
_三档hover = (
    (".tk-btn.go:hover:not(:disabled)", "go", "--c-accent", "--c-accent-light", "往前走"),
    (".tk-btn.danger:hover:not(:disabled)", "danger", "--c-danger-text", "--c-danger-light", "停掉采集"),
    (".tk-btn.leave:hover:not(:disabled)", "leave", "--c-warning-text", "--c-warning-light", "离开对话"),
)


def test_三颗键的_hover_填充各自达_AA():
    """三档 hover 填充：**规则在、色对是那一对、三档互不相同、且在两个主题下都 ≥4.5:1**。

    🔴 为什么这条非有不可（本仓 2026-09-28 记下的第 22 条陷阱）：`test_对比度_文字_token_达_AA`
    只看那**九对固定 token**，**看不到"某个底色 + 某个字色被摆到一起"这件事** ——
    于是给按钮加填充是个闸门看不见的动作，配错色（例如沿用 `--c-danger` 当字色）会静默破 AA。
    这里补的正是那一刀：**底色 × 字色是现配现算的**。

    ⚠️ 深色那两个浅底 token 是 `color-mix` ⇒ 由 `_resolve` 现解（`_blocks()` 看不见它们）。
    ⛔ 三档"互不相同"那条不是洁癖：只改底色不改字色的那种撞法**对比度依然达标**
    （实测 `#fbbf24` 压 `--c-danger-light` 有 8.56:1），只有这条抓得到。

    变异：① `.tk-btn.leave:hover` 的底改成 `--c-danger-light`（琥珀档没了）⇒ 红；
          ② `.tk-btn.danger:hover` 的字色改回 `--c-danger`（浅色 3.44:1）⇒ 红；
          ③ 删掉 `.tk-btn.go:hover` 那条（三颗键里少一档色）⇒ 红；
          ④ 深色块 `--c-warning-light` 的 16% 改成 60%（深色下琥珀底变亮，2.79:1）⇒ 红。
    """
    css = _css()
    raw_blocks = [re.search(r":root\s*\{(.*?)\}", css, re.DOTALL).group(1),
                  re.search(r'\[data-theme="dark"\]\s*\{(.*?)\}', css, re.DOTALL).group(1)]

    seen_bg: dict[str, str] = {}
    for sel, tier, fg_tok, bg_tok, what in _三档hover:
        m = re.search(rf"{re.escape(sel)}\{{([^}}]*)\}}", css)
        assert m, f"{sel} 这条规则没了（{tier} 档 = {what}）—— 花括号被打断也会让这条静默跳过"
        body = m.group(1)
        assert f"background:var({bg_tok})" in body, f"{tier} 档的底色必须是 {bg_tok}：{body}"
        assert f"color:var({fg_tok})" in body, (
            f"{tier} 档的字色必须是 {fg_tok}（⛔ 加底之后 `--c-danger`/`--c-warning` "
            f"这类**纯色**当字压浅底只有 3.44:1）—— 实得：{body}")

        #  ⚠️ 深色那一轮是 **(深色块, :root)** —— 顺序不能反：反了就会先在 `:root` 命中浅色值，
        #     于是"深色"这一轮其实拿浅色在算（**看着绿、深色从没被测**）。
        #     `:root` 必须在后面兜底，因为深色块只覆盖一部分 token（见 `_resolve`）。
        for theme, blocks in zip(("浅色", "深色"),
                                 ((raw_blocks[0],), (raw_blocks[1], raw_blocks[0]))):
            fg, bg = _resolve(fg_tok, *blocks), _resolve(bg_tok, *blocks)
            assert fg and bg, (
                f"{theme}块解不出 {fg_tok} / {bg_tok}（{fg!r} / {bg!r}）—— "
                "⛔ 别让它静默跳过：解不出来就把 _resolve 教明白")
            ratio = _contrast(fg, bg)
            assert ratio >= 4.5, (
                f"{theme}：{tier} 档的 {fg_tok}({fg}) 压在 {bg_tok}({bg}) 上只有 {ratio:.2f}:1")
            if theme == "浅色":
                assert bg not in seen_bg, (
                    f"{tier} 档的底色 {bg} 与「{seen_bg[bg]}」档**撞成同一个** —— "
                    "用户要的是「不一样的颜色填充」")
                seen_bg[bg] = what


def _over(fg: str, bg: str, pct: int) -> str:
    """把 `fg` 以 `pct%` 压在 `bg` 上（= `color-mix(in srgb, fg pct%, transparent)` 的渲染结果）。

    ⚠️ `transparent` 在 sRGB 混合里是 `rgb(0 0 0 / 0)`，按 CSS 的预乘规则，
    "与 transparent 混"就是**只调 alpha** ⇒ 实际看到的颜色 = 它与底下那个底色的合成。
    这不是近似，是定义。
    """
    a, b = _hex3(fg), _hex3(bg)
    r, g, bl = (round(a[i] * pct / 100 + b[i] * (1 - pct / 100)) for i in range(3))
    return f"#{r:02x}{g:02x}{bl:02x}"


def test_虚线框在两个主题下都看得见():
    """等待期说明块的虚线框（2026-09-28 用户：「这三行能不能用个比较浅的虚线框框住」）。

    🔴 这条要拦的是**"画上去但看不见"**：`--c-border` 是这张卡自己那条边的颜色，
    它对卡片底只有 **1.12:1（浅）/ 1.03:1（深）** —— 拿它去描虚线框，浅色下勉强、
    **深色下等于没画**（`#232834` 压 `#22262f`）。所以框线必须是**现算过的**混色。

    🔴 第二件要拦的事是**给框加底色**：说明块里是 11px 的 `--c-text-muted`，
    底色从 `--c-surface-alt` 换成一个新色就是"静默破 AA"的形状（本仓第 22 条陷阱：
    对比度闸门只看九对固定 token，看不见"某个底 + 某个字被摆到一起"）。

    ⚠️ 键名那半同样现算：中文没有真斜体（`<em>` 只是被强行倾斜，用户认不出来 ⇒
    "目前是斜体吗"），所以键名换成 `<b>` + `--c-accent` —— 这里钉住那个色对达标。

    🆕 第三十八批：本闸门从「**一个**框」扩成「**一张表**」——「外部工具」屏新加的
    **服务清单区域外框**（`.ext-srv-box`，用户：「所有的服务都放在一个大卡片里面……
    突出服务这块属于页面的核心内容」）用的是**同一套虚线框成语**（框线色逐字相同），
    只是它坐在 `--c-bg` 上（说明块坐在 `--c-surface-alt` 上）。
    🔴 底一律取**最差的那个**：`--c-bg` 比 `--c-surface` / `--c-surface-alt` 都暗，
    同一个框线压上去比率**更低** —— 拿亮底算就是把自己问题说轻了（2026-09-27 那次教训）。

    变异：① 框线色改回 `var(--c-border)`（深色下看不见）⇒ 红；
          ② 给 `.tk-legend` 加 `background:var(--c-surface)`（把字挪到新底色上）⇒ 红；
          ③ 删掉 `.tk-legend b` 那条（键名退回继承的灰字）⇒ 红；
          ④ `--c-text-muted` 的 45% 调成 10%（框线细到看不见）⇒ 红；
          ⑤（🆕 B19）给 `.ext-srv-box` 加底色 ⇒ 红。
    ⚠️ ① ④ 的锚点 2026-10-01 起**带上了 `.tk-legend{` 前缀**：新那条规则把同一个色串
       逐字抄了过去 ⇒ 光写色串就是**两处**，而 `scripts/mutate.py` 机械要求锚点唯一。
       加前缀**只是为了唯一**，判据与替换语义一字未变。
    """
    css = _css()
    root = re.search(r":root\s*\{(.*?)\}", css, re.DOTALL).group(1)
    dark = re.search(r'\[data-theme="dark"\]\s*\{(.*?)\}', css, re.DOTALL).group(1)

    # (选择器, 它坐的那个底, 人话)
    BOXES = (
        (".tk-legend", "--c-surface-alt", "说明块"),
        (".ext-srv-box", "--c-bg", "服务清单的区域外框"),
    )
    for sel, bg_tok, what in BOXES:
        m = re.search(re.escape(sel) + r"\{([^}]*)\}", css)
        assert m, f"{sel} 没了（{what}没有框了）—— 花括号被打断也会让这条静默跳过"
        body = m.group(1)
        assert "dashed" in body, f"{sel} 框必须是**虚线**：{body}"
        assert "border:" in body, f"{sel} 框线要写在 border 简写里：{body}"
        # 🔴 「不许加底」是刻意的：见 docstring 第 2 段。
        assert "background" not in body, (
            f"⛔ {sel} 的框里不许加底色 —— 加底会把框里的字挪到一个没验过的底色上：{body}")
        mix = re.search(r"color-mix\(in srgb,\s*var\((--[\w-]+)\)\s+(\d+)%,\s*transparent\)", body)
        assert mix, f"{sel} 框线色必须写成「某个字色 token 的半透明混色」：{body}"

        for theme, blocks in (("浅色", (root,)), ("深色", (dark, root))):
            card = _resolve(bg_tok, *blocks)
            line = _over(_resolve(mix.group(1), *blocks), card, int(mix.group(2)))
            # 非文字元素按 WCAG 1.4.11 要 3:1，但这是一圈**装饰性**分组框（真正的边界是卡片自己的
            # 描边），用户要的也是"比较浅" ⇒ 取 1.5 当作"看得见"的下限，⛔ 别拿 `--c-border`
            # （1.12/1.03）来满足它。
            assert _contrast(line, card) >= 1.5, (
                f"{theme}：{sel} 的虚线框({line}) 压在 {bg_tok}({card}) 上只有 "
                f"{_contrast(line, card):.2f}:1 —— 画了看不见")

    # 键名那半只属于说明块（外框里没有键名这一说）。
    b_rule = re.search(r"\.tk-legend b\{([^}]*)\}", css)
    assert b_rule, ".tk-legend b 没了 —— 键名会退回继承来的灰字"
    b_body = b_rule.group(1)
    assert "font-weight:600" in b_body, f"键名要加粗（这正是换掉斜体的原因）：{b_body}"
    assert "color:var(--c-accent)" in b_body, f"键名要走主题色：{b_body}"

    for theme, blocks in (("浅色", (root,)), ("深色", (dark, root))):
        card = _resolve("--c-surface-alt", *blocks)
        key = _resolve("--c-accent", *blocks)
        assert _contrast(key, card) >= 4.5, (
            f"{theme}：键名 {key} 压在卡片底 {card} 上只有 {_contrast(key, card):.2f}:1")


def test_对比度_文字_token_达_AA():
    """两个 SPA × 两个主题 × 九对字/底，全部 ≥ 4.5:1。

    2026-09-27 之前有 **4 处不达标**，没有一处是"看起来还行"能发现的：
      · 浅 `--c-text-muted:#9499a6` ⇒ 对 --c-bg **2.68:1**（11px 小字满屏都在用它）；
      · 浅 `--c-accent:#4f6ef7` ⇒ 当文字 4.02:1（链接）、白字压其上 4.28:1（主按钮）——
        **一个 token 两个角色都不达标**，它同时是"链接色"和"按钮底"；
      · 深 `--c-text-muted`（extraction 那份还是 #6b7080 ⇒ 3.41:1）；
      · 深 `--c-accent` ⇒ 当文字 3.93:1。
    ⇒ 修法不是逐处补色，是**把 accent 一个 token 调到达标**：浅压深到 #4560dd、
    深提亮到 #93a5fb，两个角色就同时过（新值见 agent.css 的注释与 `--c-on-accent`）。

    🔴 **判据是现算比率，不是比对字面值** —— 写死 `#4560dd` 的断言在有人把它改成另一个
    同样达标的色时会误报，而在有人把它改回 `#4f6ef7` 时才该红。

    变异：把任意一处 token 改回旧值（浅 muted → #9499a6、浅 accent → #4f6ef7、
    深 accent → #4f6ef7）⇒ 红。
    """
    for path in (_CSS, _CSS_EXTRACTION):
        for theme, toks in zip(("浅色", "深色"), _blocks(path)):
            for fg, bg in _AA_对:
                missing = fg if fg not in toks else (bg if bg not in toks else None)
                assert not missing, f"{path.name} {theme} 块缺 {missing}（判据会静默跳过）"
                ratio = _contrast(toks[fg], toks[bg])
                assert ratio >= 4.5, (
                    f"{path.name} {theme}：{fg}({toks[fg]}) 压在 {bg}({toks[bg]}) 上 "
                    f"只有 {ratio:.2f}:1 —— AA 要 4.5")


def test_两个_SPA的_token_值逐字一致():
    """`agent.css` 与 `extraction.css` 的**同名 token 值必须逐字相同**。

    🔴 这条不变式管的是 token 的**值**（"两个 SPA 并排无色差"），⛔ **不是**"规则必须
    逐字相同" —— 后者早就被打破了（agent.css 单独收掉了装饰、多了 10 个本模块独有的
    token），别拿这条去要求规则对齐。

    它为什么值得一条闸门：改对比度时**必须两个文件一起改**，只改一个 ⇒ 两个 SPA 的
    主色/次要字色正式分叉。2026-09-27 前这条从来没有被自动检查过，全靠人记得。

    变异：把 extraction.css 的 `--c-accent` 改回 #4f6ef7 ⇒ 红（只改一个文件就触发）。
    """
    for i, theme in enumerate(("浅色", "深色")):
        a = _blocks(_CSS)[i]
        e = _blocks(_CSS_EXTRACTION)[i]
        shared = set(a) & set(e)
        assert len(shared) >= 8, f"{theme} 共有 token 只有 {len(shared)} 个 —— 解析退化了？"
        diff = {k: f"agent={a[k]} extraction={e[k]}" for k in sorted(shared) if a[k] != e[k]}
        assert not diff, f"{theme} 两个 SPA 的同名 token 值分叉了：{diff}"


def test_深色主色不许与品牌渐变的第二段同值():
    """深色 `--c-accent` 若等于 logo 渐变的第二个色标，那条渐变在深色下**塌成一块纯色**。

    这不是假想：把深色 accent 取成 `#818cf8`（一个很自然的选择，它本来就是渐变的另一端）
    就会走到这一步 —— 而 `--grad-brand` 与 extraction 那条**内联**渐变都把 `#818cf8`
    写死成第二段，所以两个 SPA 会同时塌。深色主色取 `#93a5fb` 就是为了避开它。
    ⚠️ 渐变本身有没有生效**没有任何其它闸门看得见**（`test_装饰只留品牌渐变` 只查
    "定义在不在、消费者走没走 var()"），所以这条只能单独钉。

    变异：把深色 `--c-accent` 改成 #818cf8 ⇒ 红。
    """
    for path in (_CSS, _CSS_EXTRACTION):
        accent = _blocks(path)[1].get("--c-accent")
        assert accent, f"{path.name} 深色块没有 --c-accent"

        css = _strip_comments(path.read_text(encoding="utf-8"))
        logo = re.search(r"\.sidebar-brand \.logo\{([^}]*)\}", css)
        assert logo, f"{path.name} 没有 `.sidebar-brand .logo` 这条规则"
        rule = logo.group(1)
        # agent 走 token、extraction 仍是内联渐变（那是已登记的分叉，见 docs）
        if "var(--grad-brand)" in rule:
            # ⚠️ 不能用 `\(([^)]*)\)` —— 第一个 `)` 是 `var(--c-accent)` 里的那个，
            #    会把它截成 "135deg, var(--c-accent"，一个色标都取不到。取到 `;` 为止。
            g = re.search(r"--grad-brand:\s*(linear-gradient\([^;]*?\))\s*;", css)
            assert g, f"{path.name} 用了 --grad-brand 但没有它的定义"
            grad = g.group(1)
        else:
            assert "linear-gradient(" in rule, f"{path.name} logo 不是渐变了"
            grad = rule
        stops = _HEX.findall(grad)
        assert stops, f"{path.name} logo 渐变里没有字面量色标可判"
        second = _expand(stops[-1])
        assert accent != second, (
            f"{path.name}：深色 --c-accent 与 logo 渐变第二段同为 {second} "
            f"⇒ 深色下品牌渐变塌成纯色")


def test_主题脚本在源与产物里都存在且与门户逐字相同():
    """`agent.css` 只被 `agent-dist/index.html` 一个文档加载。

    那个文档必须**在 JS 起来之前**按门户同一个 localStorage 键设好 `data-theme` ——
    否则深色块是死的（用户在门户切深色、进这里变白），而且晚一步就是"先白后黑"闪一下。

    ⚠️ 同时测**源**与**产物**：产物入库、必须与源码同批重建，只改源不重建 =
    线上还是旧行为（本仓 frontend-*/dist 的既有坑）。

    变异：删掉 dist/index.html 里那行 `setAttribute` ⇒ 红。
    """
    assert _INDEX_DIST.exists(), "产物不存在 —— 忘了 npm run build？"
    lines = []
    for f in (_INDEX_SRC, _INDEX_DIST, _PORTAL_INDEX):
        hits = [ln.strip() for ln in f.read_text(encoding="utf-8").splitlines()
                if "documentElement.setAttribute" in ln and "nl2sql-theme" in ln]
        assert len(hits) == 1, f"{f.name} 里主题脚本有 {len(hits)} 处（应为 1）"
        lines.append(hits[0])
    assert lines[0] == lines[2], "智能调度那份与门户那份不再逐字相同（两处同源，要一起改）"
    assert lines[0] == lines[1], "源与产物不一致 —— 改了 index.html 但没重建 agent-dist"



# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 🔴 本文件长年**没有** MUTATIONS（当时的变异跑在 `/tmp` 的一次性脚本里）—— 收进仓库的
#    理由与 `checks/` 那批一样：`/tmp` 换会话就没了，而「这条断言红过没有」是**凭据**，
#    不是一次性的动作（本仓已经因为 `/tmp` 真的丢过东西，见 `scripts/mutate.py` 的 docstring）。
# ⚠️ 全部写 **5 元组**（`名字, 目标, 原文, 改成, red`）：4 元组在这种形状里会被按
#    「`(名字, 目标, 原文, 改成)`」解析 ⇒ 那个 red 串会被当成**替换文本**写进 CSS，
#    于是变异「成功」而 red 悄悄丢了（本器只判"红没红"，不判"红得对不对"时看不出来）。
# 🔴 每条都点名 `red`：本文件十几个用例，只判"红没红"会把「别处红了」读成本条有效。
MUTATION_TARGET = "src/octoever/static/css/agent.css"

MUTATIONS = [
    ("B1 填充条在 CSS 里自带宽度（行内百分比被盖掉）",
     "src/octoever/static/css/agent.css",
     ".tk-prog-fill{height:100%;border-radius:var(--radius-pill);background:var(--c-accent);",
     ".tk-prog-fill{height:100%;width:60%;border-radius:var(--radius-pill);background:var(--c-accent);",
     "tests/test_agent_css_scale.py::test_采集进度条的两个档位不共用一个形状"),

    ("B2 删掉不定档那条规则（没有分母时什么也不画）",
     "src/octoever/static/css/agent.css",
     ".tk-prog-fill.indet{width:35%;animation:tk-indet 1.4s ease-in-out infinite}\n",
     "",
     "tests/test_agent_css_scale.py::test_采集进度条的两个档位不共用一个形状"),

    ("B3 删掉 keyframes（不定档退回一个静止的短块）",
     "src/octoever/static/css/agent.css",
     ("@keyframes tk-indet{\n  0%{transform:translateX(-100%)}\n"
      "  100%{transform:translateX(286%)}\n}\n"),
     "",
     "tests/test_agent_css_scale.py::test_采集进度条的两个档位不共用一个形状"),

    ("B4 填充条上摆文字色（迟早把百分比数字画上去）",
     "src/octoever/static/css/agent.css",
     ".tk-prog-fill{height:100%;border-radius:var(--radius-pill);background:var(--c-accent);",
     (".tk-prog-fill{height:100%;border-radius:var(--radius-pill);background:var(--c-accent);"
      "color:var(--c-text-muted);"),
     "tests/test_agent_css_scale.py::test_采集进度条的两个档位不共用一个形状"),

    ("B5 不定档改用 margin 平移（每帧一次布局）",
     "src/octoever/static/css/agent.css",
     ".tk-prog-fill.indet{width:35%;animation:tk-indet 1.4s ease-in-out infinite}",
     ".tk-prog-fill.indet{margin-left:35%;animation:tk-indet 1.4s ease-in-out infinite}",
     "tests/test_agent_css_scale.py::test_采集进度条的两个档位不共用一个形状"),

    ("B6 轨道不裁切（流动的条跑到轨道外面）",
     "src/octoever/static/css/agent.css",
     (".tk-prog-bar{flex:1;min-width:80px;height:4px;border-radius:var(--radius-pill);\n"
      "  overflow:hidden;background:var(--c-border)}"),
     (".tk-prog-bar{flex:1;min-width:80px;height:4px;border-radius:var(--radius-pill);\n"
      "  background:var(--c-border)}"),
     "tests/test_agent_css_scale.py::test_采集进度条的两个档位不共用一个形状"),

    ("B7 百分比数字改走 secondary（脱离与 .tk-dim 同一对已验色）",
     "src/octoever/static/css/agent.css",
     (".tk-prog-t{flex-shrink:0;font-size:11px;font-variant-numeric:tabular-nums;\n"
      "  color:var(--c-text-muted)}"),
     (".tk-prog-t{flex-shrink:0;font-size:11px;font-variant-numeric:tabular-nums;\n"
      "  color:var(--c-text-secondary)}"),
     "tests/test_agent_css_scale.py::test_采集进度条的两个档位不共用一个形状"),

    ("B8 TaskCard 里把 indet 改名（CSS 挂在空气上）",
     "frontend-agent/src/components/TaskCard.vue",
     "indet: progress.pct === null",
     "indetX: progress.pct === null",
     "tests/test_agent_css_scale.py::test_采集进度条的两个档位不共用一个形状"),

    # ── 🆕 三颗键的 hover 填充（2026-09-28 用户：「三个按钮 hover 时能不能加点不一样的
    #    颜色填充呢」）。四条各打一个不同的洞，⛔ 别合成一条 —— 那样只能证明"有一处坏了"。
    ("B9 `leave` 档的底改成 danger（琥珀档没了，与「终止采集」同色）",
     "src/octoever/static/css/agent.css",
     (".tk-btn.leave:hover:not(:disabled){background:var(--c-warning-light);"
      "border-color:var(--c-warning);color:var(--c-warning-text)}"),
     (".tk-btn.leave:hover:not(:disabled){background:var(--c-danger-light);"
      "border-color:var(--c-warning);color:var(--c-warning-text)}"),
     "tests/test_agent_css_scale.py::test_三颗键的_hover_填充各自达_AA"),

    ("B10 danger 档的字色退回纯色（加底之后只剩 3.44:1）",
     "src/octoever/static/css/agent.css",
     (".tk-btn.danger:hover:not(:disabled){background:var(--c-danger-light);"
      "border-color:var(--c-danger);color:var(--c-danger-text)}"),
     (".tk-btn.danger:hover:not(:disabled){background:var(--c-danger-light);"
      "border-color:var(--c-danger);color:var(--c-danger)}"),
     "tests/test_agent_css_scale.py::test_三颗键的_hover_填充各自达_AA"),

    ("B11 删掉 `go` 档那条（三颗键里少一档色）",
     "src/octoever/static/css/agent.css",
     (".tk-btn.go:hover:not(:disabled){background:var(--c-accent-light);"
      "border-color:var(--c-accent);color:var(--c-accent)}\n"),
     "",
     "tests/test_agent_css_scale.py::test_三颗键的_hover_填充各自达_AA"),

    # ⚠️ 这一条**只动深色块**：证明判据真的在解 `color-mix`，而不是悄悄落回浅色值
    #    （那种失败长得像"这条通过了"）。
    ("B12 深色块琥珀浅底从 14% 调浓到 60%（深色下亮字压上去只剩 2.79:1）",
     "src/octoever/static/css/agent.css",
     "--c-warning-light: color-mix(in srgb, var(--c-warning) 14%, var(--c-surface));",
     "--c-warning-light: color-mix(in srgb, var(--c-warning) 60%, var(--c-surface));",
     "tests/test_agent_css_scale.py::test_三颗键的_hover_填充各自达_AA"),

    # ── 🆕 说明块的虚线框 + 加粗键名（2026-09-28 用户：「这三行能不能用个比较浅的虚线框
    #    框住」「键名换成加粗+主题蓝」）。
    # ⚠️ B13/B16 的锚点 2026-10-01（第三十八批）**加上了 `.tk-legend{` 前缀**：
    #    `.ext-srv-box` 把同一个色串逐字抄了过去 ⇒ 光写色串在文件里是**两处**，
    #    而 `scripts/mutate.py` 机械要求 `count(old) == 1`，会整条拒绝。
    #    加前缀**只为唯一**，判据与替换语义一字未变（B14 本来就带前缀，不受影响）。
    ("B13 框线改回 `--c-border`（深色下 1.03:1 —— 画上去看不见）",
     "src/octoever/static/css/agent.css",
     ".tk-legend{border:1px dashed color-mix(in srgb,var(--c-text-muted) 45%,transparent);",
     ".tk-legend{border:1px dashed var(--c-border);",
     "tests/test_agent_css_scale.py::test_虚线框在两个主题下都看得见"),

    ("B14 给框加底色（把 11px 的 muted 字挪到一个没验过的底上）",
     "src/octoever/static/css/agent.css",
     ".tk-legend{border:1px dashed color-mix(in srgb,var(--c-text-muted) 45%,transparent);",
     ".tk-legend{background:var(--c-surface);border:1px dashed color-mix(in srgb,var(--c-text-muted) 45%,transparent);",
     "tests/test_agent_css_scale.py::test_虚线框在两个主题下都看得见"),

    ("B15 删掉键名那条规则（退回继承的灰字 = 又认不出哪是键名）",
     "src/octoever/static/css/agent.css",
     ".tk-legend b{color:var(--c-accent);font-weight:600}\n",
     "",
     "tests/test_agent_css_scale.py::test_虚线框在两个主题下都看得见"),

    ("B16 框线淡到 10%（浅色下 1.13:1，等于没画）",
     "src/octoever/static/css/agent.css",
     ".tk-legend{border:1px dashed color-mix(in srgb,var(--c-text-muted) 45%,transparent);",
     ".tk-legend{border:1px dashed color-mix(in srgb,var(--c-text-muted) 10%,transparent);",
     "tests/test_agent_css_scale.py::test_虚线框在两个主题下都看得见"),

    # 🆕 2026-10-01（第三十八批）：新那条外框也要有自己的"不许加底"凭据 ——
    #    它坐在 `--c-bg` 上（B14 那条打的是 `--c-surface-alt` 上的说明块）。两条**分开**
    #    才证明得了本闸门真的按**每一行各自的底**在算，而不是拿一个底套所有框。
    ("B19 给服务清单外框加底色（外框坐上了一个没验过的底）",
     "src/octoever/static/css/agent.css",
     ".ext-srv-box{padding:var(--space-4);",
     ".ext-srv-box{background:var(--c-bg);padding:var(--space-4);",
     "tests/test_agent_css_scale.py::test_虚线框在两个主题下都看得见"),

    # 🔴 B17/B18 是**成对**的：B17 把前后端**一起**退到 1 档 ⇒ `n == defined` 仍成立，
    # 于是唯一能红的就是「档数 ≥ 2」那条（**孤立**证明它）。
    # 否则"改了 CSS 忘了改模板"会先把一致那条打红，第 2 条断言就永远没被证明过 = 空断言。
    # ⚠️ 旧 B17 是"一起退回 5 档、打红『档数 ≥ 轮次上限』"—— 那条断言 2026-10-02 已作废
    # （上限抬到 30、档数保持 8，有意接受重复），所以这个变异必须跟着换成 `% 1`。
    # 换的时候**别只改变异不改断言**：只改一边 ⇒ 变异报"没红"，而那是假绿不是没漏。
    ("B17 前后端一起退到 1 档（两边仍一致，只有「档数 ≥ 2」那条能抓到）",
     [
         ("frontend-agent/src/components/TracePanel.vue",
          [("(g.idx % 8)", "(g.idx % 1)")]),
         ("src/octoever/static/css/agent.css",
          [((".trace-panel .tp-round.rc1{--rc:#8b5cf6}\n"
             ".trace-panel .tp-round.rc2{--rc:#06b6d4}\n"
             ".trace-panel .tp-round.rc3{--rc:#ec4899}\n"
             ".trace-panel .tp-round.rc4{--rc:#64748b}\n"
             ".trace-panel .tp-round.rc5{--rc:#d97706}\n"
             ".trace-panel .tp-round.rc6{--rc:#65a30d}\n"
             ".trace-panel .tp-round.rc7{--rc:#059669}\n"),
            "")]),
     ],
     "tests/test_agent_css_scale.py::test_轮次色档_相邻不同色且取模数等于档数"),

    ("B18 只删 CSS 那三档、模板仍取模 8（前后端不一致）",
     "src/octoever/static/css/agent.css",
     (".trace-panel .tp-round.rc5{--rc:#d97706}\n"
      ".trace-panel .tp-round.rc6{--rc:#65a30d}\n"
      ".trace-panel .tp-round.rc7{--rc:#059669}\n"),
     "",
     "tests/test_agent_css_scale.py::test_轮次色档_相邻不同色且取模数等于档数"),
]
