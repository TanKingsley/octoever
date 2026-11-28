"""研判静态壳的**暗色**：跟随产品主题，且规则体里不许出现裸色值。

为什么要这一组判据（all silent failures）：

1. 壳不读 `nl2sql-theme` ⇒ 门户已经翻黑，研判页仍是亮色，**没有任何报错**；
2. 底色写死 + 字色走 token（"混白"）⇒ 切暗色后一块块白底，**没有任何报错**；
3. `[data-theme="dark"]` 里漏了一个 token ⇒ 只有那一处仍是亮色值，
   在一个已经翻黑的页面上是一块孤立的白，**没有任何报错**；
4. SVG 的 `stroke="#eee7db"` 不认 `var()` ⇒ 图表网格线在暗色下仍是一条浅色线，
   而且**在浏览器里也看不出是"写死了"**，只能靠静态判据钉住。
"""

from __future__ import annotations

import re
from pathlib import Path

SHELL = Path("src/octoever/static/investigation-dist")
CSS = SHELL / "framework/framework.css"
HTML = SHELL / "index.html"
FWJS = SHELL / "framework/framework.js"
PACK_JS = ["packs/police/live.js", "packs/police/views.js", "packs/police/manifest.js"]

#: 亮暗两套**同色**的 token（侧栏本来就是深色、状态点、结构量），允许不出现在暗色块里。
DARK_EXEMPT_PREFIX = ("--side-", "--dot-")
DARK_EXEMPT = {"--radius", "--font"}


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


def _block(src: str, sel: str) -> str:
    """取一条选择器的声明块（这两个块都**没有嵌套**，取到第一个右括号即可）。"""
    i = src.index(sel)
    j = src.index("}", i)
    return src[i:j]


def _cut_token_blocks(src: str) -> str:
    """删掉所有 token 声明块（`:root` / `[data-theme=…]` / `[data-palette=…]`）。

    ⚠️ 别只删 `:root` 与暗色块：配色（palette）块是**同一类**「只放变量」的块，
    漏删会把它们的色值当成"规则体里的裸色值"。
    """
    out, pos = [], 0
    for m in re.finditer(r"(?m)^(?::root|\[data-(?:theme|palette)[^\n{]*)\s*\{", src):
        if m.start() < pos:
            continue
        end = src.index("}", m.end())
        out.append(src[pos:m.start()])
        pos = end + 1
    out.append(src[pos:])
    return "".join(out)


def _dark_block(src: str) -> dict[str, str]:
    """档案台的暗色块 —— 必须锚在**行首**。

    ⚠️ 不能 `src.index('[data-theme="dark"] {')`：配色块的选择器是
    `[data-palette="command"][data-theme="dark"] {`，里面**也含**这串子串。
    用子串找会先命中档案台（顺序上在前），但档案台一改名就会静默改判到配色块上，
    判据照样绿 —— 变异 D2 就是这么暴露的。
    """
    m = re.search(r'(?m)^\[data-theme="dark"\]\s*\{', src)
    assert m, "找不到档案台的暗色块（`[data-theme=\"dark\"] {` 在行首）"
    j = src.index("}", m.start())
    return _vars(src[m.start():j])


def _vars(block: str) -> dict[str, str]:
    return {m.group(1): m.group(2).strip()
            for m in re.finditer(r"(--[\w-]+)\s*:\s*([^;]+);", block)}


def _lum(hex_color: str) -> float:
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _css() -> str:
    return CSS.read_text(encoding="utf-8")


def test_theme_boot_runs_before_stylesheet():
    """开屏引导必须在样式表**之前**：放到后面会先按亮色画一帧再翻黑（闪白）。

    变异 D1：删掉这一行 ⇒ 红（连"钥匙"都没了）。
    """
    src = HTML.read_text(encoding="utf-8")
    boot = src.find("nl2sql-theme")
    assert boot != -1, "index.html 没有读 `nl2sql-theme` —— 研判页永远停在亮色（不报错）"
    assert "document.documentElement.setAttribute('data-theme'" in src[:boot + 400], (
        "读了 localStorage 却没写到 <html data-theme> 上"
    )
    link = src.find('rel="stylesheet"')
    assert link != -1 and boot < link, (
        "主题引导排在样式表之后 ⇒ 先按亮色渲染一帧再翻黑（闪白）"
    )


def test_no_bare_colours_in_rule_bodies():
    """`:root` / `[data-theme="dark"]` 之外不许出现裸色值 —— 这就是"混白"的闸门。

    变异 D3：把 `.tbl th` 的 `background:var(--surface-3)` 改回 `#f8f5ef` ⇒ 红。
    """
    src = _cut_token_blocks(_strip_comments(_css()))
    bad = re.findall(r"#[0-9a-fA-F]{3,8}\b", src)
    assert not bad, (
        f"规则体里还有裸色值 {bad[:6]} —— 底色写死 + 字色走 token，切暗色后是白底白字，"
        "且不报错。改用 token（面/线/字三类各有一个）"
    )


def test_every_token_has_a_dark_value():
    """`:root` 里声明的每个 token 都要在暗色块里给值（"两套同色"的白名单除外）。

    变异 D2：把 `[data-theme="dark"]` 选择器改名 ⇒ 全部 token 只剩亮色值 ⇒ 红；
    变异 D4：往 `:root` 只加一个 `--surface-4` ⇒ 红（这就是将来那个人会犯的错）。
    """
    src = _strip_comments(_css())
    light = _vars(_block(src, ":root {"))
    dark = _dark_block(src)
    missing = sorted(k for k in light
                     if k not in dark
                     and not k.startswith(DARK_EXEMPT_PREFIX)
                     and k not in DARK_EXEMPT)
    assert not missing, (
        f"这些 token 在暗色块里没有取值 {missing} —— 它们会保持亮色值，"
        "在已经翻黑的页面上是一块孤立的白（不报错）"
    )
    assert set(dark) - set(light) == set(), "暗色块里有 :root 没声明的 token（拼错了？）"


def test_dark_theme_is_actually_dark():
    """暗色块必须是**另一套取值**，而不是把 `:root` 抄一遍。

    亮度是能算的，别靠"看起来像"：底更暗、字更亮，两个都反过来才算真的暗色主题。
    """
    src = _strip_comments(_css())
    light = _vars(_block(src, ":root {"))
    dark = _dark_block(src)
    assert _lum(light["--bg"]) > 0.6, "亮色底不是浅色"
    assert _lum(dark["--bg"]) < 0.1, f"暗色底 {dark['--bg']!r} 不够暗"
    assert _lum(dark["--ink"]) > _lum(light["--ink"]), "暗色下字没有调亮"
    # 面板与页底必须**不同**（同 token ⇒ 卡片边界静默消失，正是「底不能等于卡的底」那条）
    for name, tokens in (("亮", light), ("暗", dark)):
        assert tokens["--panel"] != tokens["--bg"], f"{name}色里面板与页底同值，卡片的边界会消失"


def test_chart_colours_are_resolved_from_tokens():
    """SVG 属性不认 `var()` ⇒ 图表颜色必须在**画的时候**从 token 解析。

    变异 D5：把 `stroke="${GRID}"` 改回 `stroke="#eee7db"` ⇒ 红。
    """
    src = FWJS.read_text(encoding="utf-8")
    start = src.index("lineChart(el, cfg) {")
    region = src[start:src.index("/* ---- 关系图谱", start)]
    assert 'cvar("--chart-grid"' in region and 'cvar("--chart-axis"' in region, (
        "折线图的网格/坐标轴颜色没有从 token 取 ⇒ 暗色下仍是一条浅色线"
    )
    assert 'cvar("--chart-dot"' in region, "折线点填充写死 ⇒ 暗色下是白点"
    literals = re.findall(r'(?:stroke|fill)="#', region)
    assert not literals, "折线图里还有写死的属性色值（SVG 属性不认 var()）"
    # 领域包里**所有** FW.lineChart 的线色都必须是 token 名（2026-11-29 起公安包的
    # 趋势图已撤，改扫全部包 —— 别把判据挂某一个包上，换包就落空）。
    seen = 0
    for pack_live in sorted((SHELL / "packs").glob("*/live.js")):
        for m in re.finditer(r"colors:\s*\[([^\]]*)\]", pack_live.read_text(encoding="utf-8")):
            seen += 1
            vals = [v.strip() for v in m.group(1).split(",") if v.strip()]
            for v in vals:
                assert v.startswith('"--'), (
                    "%s 的线色写了字面值 %s ⇒ 暗色下不跟着走"
                    % (pack_live.parent.name, v))
    assert seen, "一个 `colors:` 都没扫到（判据落空了）"


def test_shell_injected_styles_use_tokens():
    """`live.js` 注入的样式 / 内联底色也必须走 token（它们绕开了 `framework.css`）。

    变异 D6：红条的 `background:var(--tag-red-bg)` 改回 `#f8e6e3` ⇒ 红。
    """
    offenders = {}
    for rel in PACK_JS:
        src = _strip_comments((SHELL / rel).read_text(encoding="utf-8"))
        bad = re.findall(r"#[0-9a-fA-F]{3,8}\b", src)
        if bad:
            offenders[rel] = sorted(set(bad))
    assert not offenders, (
        f"行业包里有裸色值 {offenders} —— 这些会绕开 framework.css 的双主题变量，"
        "在暗色下是一块亮斑（不报错）"
    )


MUTATIONS = [
    ("D1 开屏不读产品的主题钥匙（研判页永远停在亮色）",
     "src/octoever/static/investigation-dist/index.html",
     "<script>document.documentElement.setAttribute('data-theme', localStorage.getItem('nl2sql-theme')||'light')</script>",
     "<!-- 主题引导被删 -->",
     "tests/test_investigation_shell_theme.py::test_theme_boot_runs_before_stylesheet"),

    ("D2 暗色块失效（所有 token 只剩亮色值）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     '的字色。 */\n[data-theme="dark"] {',
     '的字色。 */\n[data-theme="dark-disabled"] {',
     "tests/test_investigation_shell_theme.py::test_every_token_has_a_dark_value"),

    ("D3 表头底色写死（混白：暗色下一块白）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     "color:var(--ink-2);background:var(--surface-3);padding:8px 12px;",
     "color:var(--ink-2);background:#f8f5ef;padding:8px 12px;",
     "tests/test_investigation_shell_theme.py::test_no_bare_colours_in_rule_bodies"),

    ("D4 新 token 只加了亮色值（将来那个人会犯的错）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     "  --dot-idle: #b9b1a4;\n}",
     "  --dot-idle: #b9b1a4;\n  --surface-4: #ffffff;\n}",
     "tests/test_investigation_shell_theme.py::test_every_token_has_a_dark_value"),

    ("D5 折线图网格色写死（SVG 属性不认 var()）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     'stroke="${GRID}" stroke-dasharray="3 4"',
     'stroke="#eee7db" stroke-dasharray="3 4"',
     "tests/test_investigation_shell_theme.py::test_chart_colours_are_resolved_from_tokens"),

    ("D6 领域包红条底色写死（绕开 framework.css 的变量）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "background:var(--tag-red-bg);",
     "background:#f8e6e3;",
     "tests/test_investigation_shell_theme.py::test_shell_injected_styles_use_tokens"),

    ("D7 领域包真数据线色写成字面值（暗色下不跟着走）",
     "src/octoever/static/investigation-dist/packs/finance/live.js",
     'colors: ["--accent", "--red"],',
     'colors: ["#b3541e", "--red"],',
     "tests/test_investigation_shell_theme.py::test_chart_colours_are_resolved_from_tokens"),
]
