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
_LINE_HEIGHTS = {"1", "1.2", "1.4", "1.6", "1.75", "1.9"}
_GAP = {"var(--space-1)", "var(--space-2)", "var(--space-3)",
        "var(--space-4)", "var(--space-5)", "0", "1px"}
#  `0 2px 2px 0` 是侧栏那枚激活竖条的半圆端；`50%` 是头像/圆点
_RADII = {"var(--radius)", "var(--radius-sm)", "var(--radius-xs)",
          "var(--radius-pill)", "var(--radius-code)", "50%", "0 2px 2px 0"}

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
    ⇒ 红（命中 `_装饰语义近亲`）；把 body 的 `radial-gradient` 加回去 ⇒ 红。
    """
    css = _css()
    bad = [h for h in _装饰语义近亲 if h.lower() in css.lower()]
    assert not bad, f"装饰又在借语义色的色相：{bad}"
    assert "radial-gradient" not in css, "body 的径向洗色回来了（与 extraction.css 共用的那处装饰）"
    assert re.search(r"--grad-brand:\s*linear-gradient\(", css), "--grad-brand 的定义没了"
    for sel in (".sidebar-brand .logo", ".msg.assistant .msg-avatar"):
        m = re.search(rf"{re.escape(sel)}\{{([^}}]*)\}}", css)
        assert m, f"{sel} 这条规则没了"
        assert "var(--grad-brand)" in m.group(1), f"{sel} 没走 --grad-brand（又散出第二份渐变）"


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
