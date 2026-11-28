"""研判静态壳的**多套配色**（palette）：与「明/暗」正交的第二维。

三处必须逐字一致，任何一处漂移都是**静默失效**：

1. `index.html` 引导脚本里的白名单 `P`（开屏取值：URL > localStorage > archive）；
2. `framework.js` 的 `FW.palettes`（切换器的选项与名字）；
3. `framework.css` 的 `[data-palette="…"]` 选择器块（真正生效的那一份）。

选了一个 CSS 里没有的 id ⇒ 整页退回 `:root` 的档案台配色，**不报错**，人会以为"配色没做"。

另一类静默失效是**不完整**：配色块只覆盖了色相、漏了面/线 token ⇒ 那一处保持档案台的
暖褐/亮色，在另一套配色里是一块不搭的斑，同样不报错。⇒ 逐块比对 key 集合。
"""

from __future__ import annotations

import re
from pathlib import Path

SHELL = Path("src/octoever/static/investigation-dist")
CSS = SHELL / "framework/framework.css"
HTML = SHELL / "index.html"
FWJS = SHELL / "framework/framework.js"

PALETTES = ["archive", "command", "gov"]
#: 结构量（不随配色/明暗变），只在 `:root` 里出现
STRUCT = {"--radius", "--font"}


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


def _block(src: str, sel: str) -> dict[str, str]:
    i = src.index(sel)
    j = src.index("}", i)
    return {m.group(1): m.group(2).strip()
            for m in re.finditer(r"(--[\w-]+)\s*:\s*([^;]+);", src[i:j])}


def _lum(hex_color: str) -> float:
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _combos() -> list[tuple[str, str]]:
    tags = [f'[data-palette="{p}"]' for p in PALETTES[1:]]
    return tags + [t + '[data-theme="dark"]' for t in tags]


def test_every_palette_combo_defines_every_token():
    """每套 × 每个明暗都写**完整一份** token（⛔ 不靠继承 `:root`）。

    变异 PL1：把 gov 的选择器改名 ⇒ 找不到块 ⇒ 红；
    变异 PL2：从 command 暗色块里删掉 `--chart-dot` ⇒ 红。
    """
    src = _strip_comments(CSS.read_text(encoding="utf-8"))
    base = set(_block(src, ":root {")) - STRUCT
    for sel in _combos():
        got = set(_block(src, sel + " {"))
        missing = sorted(base - got)
        extra = sorted(got - base)
        assert not missing and not extra, (
            f"{sel} 的 token 与 `:root` 不一致：缺 {missing}、多 {extra} —— "
            "缺的那几处会保持档案台的暖色/亮色，在另一套配色里是一块不搭的斑（不报错）"
        )


def test_three_sources_agree_on_palette_ids():
    """CSS / `FW.palettes` / 引导脚本白名单 三处 id 集合与顺序必须相同。

    变异 PL5：把 `FW.palettes` 里的 `"gov"` 改成 `"government"` ⇒ 红。
    """
    css = set(re.findall(r'\[data-palette="([\w-]+)"\]', CSS.read_text(encoding="utf-8")))
    css |= {"archive"}  # 档案台就是 `:root`，没有单独的块

    fw = FWJS.read_text(encoding="utf-8")
    start = fw.index("palettes: [")
    region = fw[start:fw.index("],", start)]
    js = re.findall(r'id:\s*"([\w-]+)"', region)

    html = HTML.read_text(encoding="utf-8")
    m = re.search(r"var P=\[([^\]]+)\]", html)
    assert m, "index.html 的配色引导脚本里没有白名单 `P`"
    boot = re.findall(r"'([\w-]+)'", m.group(1))

    assert js == boot == PALETTES, (
        f"三处配色 id 不一致：CSS={sorted(css)} bootstrap={boot} FW.palettes={js} —— "
        "选了 CSS 里没有的 id 会静默退回档案台"
    )
    assert css == set(PALETTES)


def test_palette_dark_is_dark_and_distinct():
    """每套配色的暗色必须是**另一套取值**：底更暗、字更亮、高亮色不同。

    变异 PL6：把 gov 暗色的 `--bg` 改成它亮色的值 ⇒ 红。
    """
    src = _strip_comments(CSS.read_text(encoding="utf-8"))
    for p in PALETTES[1:]:
        light = _block(src, f'[data-palette="{p}"] {{')
        dark = _block(src, f'[data-palette="{p}"][data-theme="dark"] {{')
        assert _lum(light["--bg"]) > 0.6, f"{p} 的亮色底不是浅色"
        assert _lum(dark["--bg"]) < 0.12, f"{p} 的暗色底 {dark['--bg']!r} 不够暗"
        assert _lum(dark["--ink"]) > _lum(light["--ink"]), f"{p} 的暗色字没有调亮"
        assert dark["--accent"] != light["--accent"], f"{p} 的高亮色明暗同值（暗色下对比度会不够）"
        for tag, t in (("亮", light), ("暗", dark)):
            assert t["--panel"] != t["--bg"], f"{p}{tag}色：面板与页底同值 ⇒ 卡片边界消失"


def test_switching_palette_repaints_current_page():
    """换配色必须重画当前页：SVG 的颜色是**画的时候**取的，CSS 变它不会跟着变。

    变异 PL4：删掉 `setPalette` 里的重画 ⇒ 红（配色变了、图还是旧色）。
    """
    fw = FWJS.read_text(encoding="utf-8")
    start = fw.index("setPalette(id, opts) {")
    region = fw[start:fw.index("paintPaletteSwitch() {", start)]
    assert "FW.switch(FW.current)" in region, "换配色后没有重画当前页（图的颜色会停在旧配色）"
    assert "localStorage.setItem(FW.paletteKey" in region, "换配色没有写进 localStorage（刷新即丢）"


def test_boot_prefers_url_over_saved():
    """开屏取值顺序：URL `?palette=` > localStorage > archive，且都在样式表之前。

    变异 PL3：把 URL 那一支短路 ⇒ 红（演示链接再也开不出指定配色）。
    """
    html = HTML.read_text(encoding="utf-8")
    # ⚠️ 别用「第一个 investigation-palette」定位：上面那段注释里也写着这个词
    j = html.index("var P=[")
    i = html.index("investigation-palette", j)
    k = html.index("</script>", i)
    boot = html[j:k]
    assert "URLSearchParams(location.search).get('palette')" in boot, "没读 URL 上的 ?palette="
    assert "localStorage.getItem('investigation-palette')" in boot
    assert boot.index("URLSearchParams") < boot.index("localStorage.getItem"), "URL 不是最高优先级"
    assert "P.indexOf(q)>=0" in boot and "P.indexOf(saved)>=0" in boot, "未知值没有白名单回落"
    assert "'archive'" in boot, "兜底不是 archive"
    assert html.index("data-palette") < html.index('rel="stylesheet"'), (
        "配色引导排在样式表之后 ⇒ 先按档案台画一帧再换（闪一下）"
    )


def test_switcher_is_mounted_into_the_sidebar_bottom():
    """切换器挂在**侧栏底部**（2026-11-28 拍板：配色属于「我的显示」，不是导航），
    且**必须排在 `PACK.foot` 注入之后**。

    `list added ≠ wired`：菜单渲染出来但没 append 时整页看起来完全正常，只是没人点得到。
    而挂早一步更坏 —— `sidebarFoot.innerHTML = PACK.foot` 会把节点**静默抹掉**。
    """
    html = HTML.read_text(encoding="utf-8")
    fw = FWJS.read_text(encoding="utf-8")
    assert 'class="topbar-right"' in html, "顶栏没有落点容器（返回工作台 / 预警还在那里）"
    assert 'document.querySelector(".sidebar")' in fw, "切换器没有挂进侧栏"
    assert 'document.querySelector(".topbar-right")' not in fw, (
        "配色切换器又挂回顶栏了 —— 它和「返回工作台 / 预警」不是一类东西")
    assert "FW.mountPaletteSwitch();" in fw, "`mountPaletteSwitch` 定义了但 `init` 里没调用"
    assert fw.index('sidebarFoot").innerHTML') < fw.index("FW.mountPaletteSwitch();"), (
        "挂载排在 `sidebarFoot.innerHTML = PACK.foot` 之前 ⇒ 被那行 innerHTML 静默抹掉")
    assert 'aria-haspopup="listbox"' in fw and 'role="listbox"' in fw, "菜单缺无障碍标记"
    # 左下角账号行也能点开同一张菜单：只能做委托（它的 innerHTML 会被 loadIdentity 重写）
    assert "#sideUser, .user" in fw, "账号行没有接上切换器"


def test_palette_menu_opens_upward():
    """菜单必须**向上**开：这一块贴在视口最底边，向下开会直接被 `.app{overflow:hidden}` 裁掉，
    而裁剪**不报错** —— 用户点了按钮会觉得「没反应」。
    """
    css = _strip_comments(CSS.read_text(encoding="utf-8"))
    i = css.index(".palette-menu{")
    block = css[i:css.index("}", i)]
    assert "bottom:calc(100% + 6px)" in block, "配色菜单没有向上开（贴在底边会被裁掉）"
    assert "top:calc(100%" not in block, "配色菜单仍按向下开定位"
    assert "left:0;right:0" in block, "菜单没有铺满侧栏宽度（三套配色的名字会被挤断）"


def test_space_default_is_fetched_without_overriding_user_choice():
    """空间默认（B 批）：开屏读 `/api/v1/investigation/ui`，**只对没自己选过的人**生效。

    变异 PS1：去掉 `!FW.paletteOrigin` 守卫 ⇒ 红（用户自己选的配色被空间默认盖掉）；
    变异 PS2：应用空间默认时 `persist: false` 改成 `true` ⇒ 红（空间默认变成"我的选择"，
    以后改空间默认 / 换空间都不跟了）。
    """
    fw = FWJS.read_text(encoding="utf-8")
    assert '"/api/v1/investigation/ui"' in fw, "没有读空间默认端点"
    assert "FW.loadSpacePalette();" in fw, "`loadSpacePalette` 定义了但 `init` 里没调用"
    start = fw.index("loadSpacePalette() {")
    region = fw[start:fw.index("setPalette(id, opts) {", start)]
    assert "if (!FW.paletteOrigin" in region, (
        "应用空间默认时没有判「用户/URL 是否已经指定」⇒ 会盖掉用户自己的选择")
    assert 'persist: false' in region, (
        "空间默认被写进了 localStorage ⇒ 它变成了「我的选择」，改空间默认再也不跟")
    assert "setInterval" not in fw, (
        "⛔ 不轮询：管理员改空间默认不该让全空间的屏当场集体重画（新值下一次开屏生效）")


def test_switcher_shows_origin_and_only_follow_action():
    """切换器必须显示来源，并且**只留一颗「跟随空间默认」**。

    🔴 空间默认的**写面**归「空间管理」（空间列表的「默认配色」列，B-2 已落）。
    壳里再放一颗「设为空间默认」：非管理员看着莫名其妙，管理员也会问
    「我点这个会不会影响别人」。⇒ 壳对空间默认**只读**。
    ⚠️ 但「跟随」不能一起删：用户自己选过之后 localStorage 就写死了，
    没有这颗按钮他**永远回不到**空间默认（而且不会报错）。

    变异 PS3：标签去掉「空间默认：」⇒ 红（用户看不出这套是谁给的）。
    """
    fw = FWJS.read_text(encoding="utf-8")
    assert '"空间默认："' in fw, "切换器没有标出「空间默认：X」"
    assert "跟随空间默认" in fw, "没有「跟随空间默认」（清掉自己的选择）"
    assert "把当前配色设为空间默认" not in fw, "壳里又出现了管理员写面（应归「空间管理」）"
    assert "paletteSetSpace" not in fw and "saveSpacePalette" not in fw, (
        "管理员写面的代码还留着 —— 没有入口的写路径是下一次「顺手接回来」的入口")
    assert 'method: "PUT"' not in fw, "壳里仍在写空间默认"
    assert "可在「空间管理」里改" in fw, "管理员看不出「去哪儿改空间默认」"


def test_palette_ids_match_backend_whitelist():
    """第四处名单：后端 `investigation_config.PALETTES` 必须与壳的三处逐字一致。

    🔴 后端收下一个壳里没有的 id ⇒ 空间默认**永远不生效**（前端 `FW.palettes` 里找不到，
    静默保持 `archive`），而保存接口返回 200 —— 这正是最坏的一类失败。

    变异 PS4：后端白名单多一个 `neon` ⇒ 红。
    """
    from octoever.utils.investigation_config import DEFAULT_PALETTE, PALETTES

    fw = FWJS.read_text(encoding="utf-8")
    start = fw.index("palettes: [")
    js = re.findall(r'id:\s*"([\w-]+)"', fw[start:fw.index("],", start)])
    assert list(PALETTES) == js, (
        f"后端白名单 {list(PALETTES)} 与壳的 {js} 不一致 —— 空间默认会静默不生效")
    assert DEFAULT_PALETTE == "archive"


MUTATIONS = [
    ("PL1 配色的 CSS 选择器与 id 不一致（整页静默退回档案台）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     '[data-palette="gov"] {',
     '[data-palette="gov2"] {',
     "tests/test_investigation_shell_palette.py::test_every_palette_combo_defines_every_token"),

    ("PL2 配色块少一个 token（那一处保持档案台的颜色）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     "  --chart-dot: #17222e;\n",
     "",
     "tests/test_investigation_shell_palette.py::test_every_palette_combo_defines_every_token"),

    ("PL3 演示链接开不出指定配色（URL 那一支被短路）",
     "src/octoever/static/investigation-dist/index.html",
     "if(P.indexOf(q)>=0){pick=q}else",
     "if(false){pick=q}else",
     "tests/test_investigation_shell_palette.py::test_boot_prefers_url_over_saved"),

    ("PL4 换配色不重画（配色变了、图还是旧色）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     "    // 图是**画的时候**取 token ⇒ 换配色必须重画当前页（CSS 自己会变，SVG 不会）\n"
     "    try {\n"
     "      if (FW.current && window.PACK && window.PACK.pages[FW.current]) FW.switch(FW.current);\n"
     "    } catch (e) { /* 重画失败不影响配色本身 */ }",
     "    // 图不重画\n"
     "    try { /* 删掉重画 */ } catch (e) { /* */ }",
     "tests/test_investigation_shell_palette.py::test_switching_palette_repaints_current_page"),

    ("PL5 切换器里的 id 与 CSS 漂移",
     "src/octoever/static/investigation-dist/framework/framework.js",
     '{ id: "gov", name: "政务蓝白"',
     '{ id: "government", name: "政务蓝白"',
     "tests/test_investigation_shell_palette.py::test_three_sources_agree_on_palette_ids"),

    ("PL6 政务配色的暗色底用了亮色值（等于没做暗色）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     "  --bg: #121a24;\n",
     "  --bg: #f2f5f9;\n",
     "tests/test_investigation_shell_palette.py::test_palette_dark_is_dark_and_distinct"),

    ("PS1 空间默认盖掉用户自己的选择（开屏守卫被去掉）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     'if (!FW.paletteOrigin && d.source !== "invalid") {',
     "if (true) {",
     "tests/test_investigation_shell_palette.py::test_space_default_is_fetched_without_overriding_user_choice"),

    ("PS2 空间默认被写进 localStorage（变成「我的选择」）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     'FW.setPalette(d.palette, { origin: "space", persist: false });',
     'FW.setPalette(d.palette, { origin: "space", persist: true });',
     "tests/test_investigation_shell_palette.py::test_space_default_is_fetched_without_overriding_user_choice"),

    ("PS3 切换器不再标出「空间默认：」来源",
     "src/octoever/static/investigation-dist/framework/framework.js",
     'FW.paletteOrigin === "space" ? "空间默认：" + p.name :',
     'FW.paletteOrigin === "space" ? p.name :',
     "tests/test_investigation_shell_palette.py::test_switcher_shows_origin_and_space_actions"),

    ("PS5 切换器又挂回顶栏右上角（配色被读成导航项）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     'const host = document.querySelector(".sidebar");',
     'const host = document.querySelector(".topbar-right");',
     "tests/test_investigation_shell_palette.py::"
     "test_switcher_is_mounted_into_the_sidebar_bottom"),

    ("PS6 配色菜单向下开（贴底边被裁掉，点了像没反应）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".palette-menu{position:absolute;left:0;right:0;bottom:calc(100% + 6px);",
     ".palette-menu{position:absolute;left:0;right:0;top:calc(100% + 6px);",
     "tests/test_investigation_shell_palette.py::test_palette_menu_opens_upward"),

    ("PS7 「设为空间默认」又回壳里（管理员写面双重入口）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     '<button type="button" class="palette-act" id="paletteFollow">跟随空间默认</button>',
     '<button type="button" class="palette-act" id="paletteFollow">跟随空间默认</button>'
     " + '<button type=\"button\" class=\"palette-act\" id=\"paletteSetSpace\">"
     "把当前配色设为空间默认</button>",
     "tests/test_investigation_shell_palette.py::"
     "test_switcher_shows_origin_and_only_follow_action"),

    ("PS8 切换器挂载早于 PACK.foot 注入（被 innerHTML 静默抹掉）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     '    document.getElementById("sidebarFoot").innerHTML = PACK.foot || "";\n'
     "    // 侧栏底部的配色切换器（⚠️ 必须在这行**之后**：先挂会被上面的 innerHTML 抹掉）\n"
     "    FW.paletteOrigin = FW._bootOrigin();\n"
     "    FW.mountPaletteSwitch();",
     '    FW.paletteOrigin = FW._bootOrigin();\n'
     "    FW.mountPaletteSwitch();\n"
     '    document.getElementById("sidebarFoot").innerHTML = PACK.foot || "";',
     "tests/test_investigation_shell_palette.py::"
     "test_switcher_is_mounted_into_the_sidebar_bottom"),

    ("PS4 后端白名单与壳漂移（空间默认永不生效、保存却 200）",
     "src/octoever/utils/investigation_config.py",
     'PALETTES: tuple[str, ...] = ("archive", "command", "gov")',
     'PALETTES: tuple[str, ...] = ("archive", "command", "gov", "neon")',
     "tests/test_investigation_shell_palette.py::test_palette_ids_match_backend_whitelist"),
]
