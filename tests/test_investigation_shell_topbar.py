"""研判壳顶栏：「研判总览」才有搜索 + 铃铛；「返回工作台」在左下角。

用户（2026-11-29）：「我觉得除了研判总览顶部有一个搜索框，以及铃铛外，
其他 tab 页面不需要吧」→ 澄清「应该只有研判总览里面有，其他页面不需要顶部这些信息。
然后返回工作台，我建议替换掉目前左下角那个所谓的档案台，毕竟现在点击个人信息
就是更换档案台风格啊」

⇒ 顶栏整条只在 `overview` 出现；「返回工作台」从顶栏搬到左下角，
占用原「档案台」配色按钮那一格（配色菜单改由账号行打开，见
`tests/test_investigation_shell_palette.py`）。

四条静默失效（都不报错）：

1. **用 `hidden` 属性藏顶栏**：`.topbar{display:flex}` 会盖掉隐藏属性
   ⇒ 属性写上了、顶栏照样显示。
2. **藏了顶栏没管 Ctrl+K**：快捷键把焦点吸到一个看不见的输入框，
   用户敲字整页没有任何反馈。
3. **返回工作台留在顶栏**：顶栏在非总览页不显示 ⇒ 其它页再也回不去工作台。
4. **只删顶栏链接却没在侧栏挂回**：`mountPaletteSwitch` 是先建节点再 append，
   漏掉链接不报错，页面一切正常，只是「返回工作台」凭空消失。

前提：三包的首页 id 必须都是 `overview`，否则判据会变成「哪一页都没有」或
「哪一页都有」。
"""

from __future__ import annotations

import re
from pathlib import Path

SHELL = Path("src/octoever/static/investigation-dist")
FW = SHELL / "framework/framework.js"
INDEXES = [
    SHELL / "index.html",
    SHELL / "index-finance.html",
    SHELL / "index-port.html",
]


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _switch_body() -> str:
    return _src(FW).split("switch(name) {", 1)[1].split("\n  }", 1)[0]


def _ctrl_k_body() -> str:
    return _src(FW).split('e.key.toLowerCase() === "k"', 1)[1].split("});", 1)[0]


def _palette_mount_body() -> str:
    return _src(FW).split("mountPaletteSwitch() {", 1)[1].split(
        "/* ---- 页面装载 ---- */", 1)[0]


def test_topbar_is_shown_only_on_overview():
    """顶栏按当前页整体显隐；⛔ 用 `hidden` 属性（被 display:flex 盖掉）。"""
    body = _switch_body()
    assert 'const topbar = document.querySelector(".topbar");' in body
    assert 'topbar.style.display = name === "overview" ? "" : "none";' in body
    assert "topbar.hidden" not in body, (
        "`.topbar{display:flex}` 会盖掉 hidden 属性 ⇒ 必须用内联 display"
    )


def test_ctrl_k_does_nothing_when_topbar_is_hidden():
    """快捷键先判顶栏在不在，⛔ 把焦点吸到看不见的输入框。"""
    body = _ctrl_k_body()
    assert 'bar.style.display === "none"' in body
    assert body.index("return") < body.index("focus()"), (
        "守卫必须在 focus() 之前"
    )


def test_bell_stays_on_every_entry_page():
    """铃铛仍在顶栏里（总览页才看得到，但三个入口的顶栏都得有），且紧贴搜索框。"""
    for idx in INDEXES:
        topbar = _src(idx).split('class="topbar"', 1)[1].split("</header>", 1)[0]
        assert "search-box" in topbar, idx.name
        assert 'class="topbar-center"' in topbar, f"{idx.name}: 铃铛没有落点容器"
        assert 'class="bell"' in topbar, idx.name
    css = _src(SHELL / "framework/framework.css")
    assert ".topbar-center{grid-column:2;justify-self:start;" in css, (
        "铃铛没有紧贴搜索框右侧")
    assert ".topbar{height:56px" in css and "gap:10px" in css.split(".topbar{", 1)[1].split("}", 1)[0], (
        "搜索框与铃铛之间不是约 10px")


def test_back_to_workbench_is_topbar_right_on_overview():
    """返回工作台在**总览顶栏右上角**（2026-11-30 用户要求）；侧栏不再挂它。"""
    mount = _palette_mount_body()
    assert '<a class="side-back" href="/"' not in mount, "侧栏还挂着返回工作台"
    for idx in INDEXES:
        topbar = _src(idx).split('class="topbar"', 1)[1].split("</header>", 1)[0]
        assert '<a class="topbar-back" href="/"' in topbar, idx.name
        assert "返回工作台" in topbar, idx.name
        assert "industry-switch" not in topbar and "side-back" not in topbar, idx.name


def test_sidebar_foot_layout_avatar_left_status_spread():
    """左下角：账号头像左/文字右；数据源行**左状态、右上次检测时间**。

    2026-11-30 用户要求：「数据源 n/n 在线」在左，右边显示上次检测 HH:mm。
    """
    for pack in ("police", "finance", "port"):
        man = (SHELL / "packs" / pack / "manifest.js").read_text(encoding="utf-8")
        assert man.index('id="srcHealth"') < man.index('id="sideUser"'), (
            f"{pack}：数据源仍在账号下面（要求数据源在上、账号在下）")
    css = _src(SHELL / "framework/framework.css")
    # ⛔ 不能按子串 split：`.sidebar.collapsed .sidebar-foot{...}` 会先命中，
    #    取到的是收起态那条 padding。按**行首**匹配真正的 `.sidebar-foot{`。
    m = re.search(r"(?m)^\.sidebar-foot\{([^}]*)\}", css)
    assert m is not None, "找不到 .sidebar-foot 规则"
    foot = m.group(1)
    assert "text-align:center" in foot, "页脚没有居中"
    assert "padding:16px 14px 10px" in foot, "页脚底部留白没有收窄"
    assert ".palette-side{padding:0;}" in css, (
        "返回链接搬走后 palette-side 还留着 12px 底 padding（账号下多一段空白）")
    assert ".avatar{width:36px;height:36px" in css, "账号行没有稍微加高（头像仍 32px）"
    # 同上：`.sidebar.collapsed .user{...}` 会先命中；按行首取真正的 `.user{`。
    m = re.search(r"(?m)^\.user\{([^}]*)\}", css)
    assert m is not None, "找不到 .user 规则"
    user = m.group(1)
    assert "flex-direction:row" in user, "账号不是头像左/文字右"
    assert "justify-content:flex-start" in user, "账号没有左对齐（被居中）"
    assert "align-items:center" in user, "头像与文字没有垂直对齐"
    assert "padding:8px 0" in user, "账号有左右 padding ⇒ 头像与数据源圆点不在一条竖线"
    src = css.split(".src-status{margin:0 0 9px;", 1)[1].split("}", 1)[0]
    assert "justify-content:space-between" in src, "数据源状态与时间没有左右分开"
    assert "padding:0" in src, "数据源行有左右 padding ⇒ 左侧圆点与头像错位"
    assert ".src-status .src-time{" in css and "tabular-nums" in css.split(
        ".src-status .src-time{", 1)[1].split("}", 1)[0], (
        "上次检测时间没有固定宽度数字（时间会左右跳）")
    assert "border-top" not in src, (
        "数据源行又加了一条分隔线 ⇒ 与「返回工作台」的上线并排，页脚太碎"
    )


def test_source_status_shows_online_and_last_check_hhmm():
    """侧栏数据源行：左「数据源 n/n 在线」，右上次检测 HH:mm（2026-11-30）。"""
    for pack in ("police", "finance", "port"):
        src = (SHELL / "packs" / pack / "live.js").read_text(encoding="utf-8")
        assert 'short = "数据源 " + s.online + "/" + s.probed + " 在线";' in src, (
            f"{pack}：数据源短标签没有「n/n 在线」")
        assert "checked_at" in src and "lastAt" in src, (
            f"{pack}：没有取上次检测时间")
        assert 'const at = srcHHMM(s.lastAt);' in src, (
            f"{pack}：没有把 checked_at 转成 HH:mm")
        assert '<span class="src-time">' in src, f"{pack}：右侧没有时间位"
        assert "getHours()" in src and "getMinutes()" in src, (
            f"{pack}：没有按本地时间取 HH:mm")


def test_full_height_pages_do_not_reserve_the_hidden_topbar():
    """整屏页的高度算式只减 `.content` 上下 padding（44px），⛔ 再减 56px 顶栏。

    顶栏只在「研判总览」出现 ⇒ 图谱/工作台这些页没有它；算式里还减 56px
    就会在底部留一条空带（用户：「图谱里面实体关系图下方突然距离底部空距太大了」）。
    """
    css = _src(SHELL / "framework/framework.css")
    wb = css.split(".workbench{", 1)[1].split("}", 1)[0]
    assert "100vh - 44px" in wb and "56px" not in wb, (
        "整屏工作台还在减 56px 顶栏 ⇒ 底部空带"
    )
    for pack in ("finance", "port"):
        live = _src(SHELL / "packs" / pack / "live.js")
        assert '".workbench{height:calc(100vh - 44px - 30px - 48px)}"' in live, (
            pack + " 的工作台高度还在减 56px 顶栏"
        )
    for pack in ("police", "finance", "port"):
        live = _src(SHELL / "packs" / pack / "live.js")
        assert "max-height:calc(100vh - 176px)" in live, (
            pack + " 报告库列表的高度还按有顶栏算（减 232px）"
        )
        assert "max-height:calc(100vh - 232px)" not in live


def test_topbar_back_is_right_aligned():
    """返回工作台是右上角按钮；铃铛在搜索框右侧，不再居中。"""
    css = _src(SHELL / "framework/framework.css")
    right = css.split(".topbar-right{", 1)[1].split("}", 1)[0]
    assert "grid-column:3" in right and "justify-self:end" in right, (
        "返回工作台没有贴顶栏右边线")
    back = css.split(".topbar-back{", 1)[1].split("}", 1)[0]
    assert "border:1px solid" in back and "text-decoration:none" in back
    assert "border-radius:999px" in back and "padding:5px 12px" in back, (
        "返回按钮与布局按钮不是同一副药丸（圆角/内边距不一致）")
    hover = css.split(".topbar-back:hover{", 1)[1].split("}", 1)[0]
    assert "background:var(--accent-soft)" in hover, "返回按钮 hover 没有淡 accent 底"
    center = css.split(".topbar-center{", 1)[1].split("}", 1)[0]
    assert "grid-column:2" in center and "justify-self:start" in center, (
        "铃铛没有紧贴搜索框右侧")
    live = _src(SHELL / "packs" / "police" / "live.js")
    lay = live.split(".ov-top-lay{", 1)[1].split(".ov-top-lay:hover", 1)[0]
    assert "font:12.5px/1 var(--font)" in lay
    assert "border-radius:999px;padding:5px 12px" in lay, (
        "布局按钮与返回按钮不是同一副药丸")
    lay_hover = live.split(".ov-top-lay:hover{", 1)[1].split(".ov-kpis", 1)[0]
    assert "background:var(--accent-soft)" in lay_hover, (
        "布局按钮 hover 没有淡 accent 底（与返回按钮不一致）")


def test_overview_is_the_home_of_all_three_packs():
    """前提：总览页 id 三包一致 —— 判据里的 `overview` 才有意义。"""
    for pack in ("police", "finance", "port"):
        src = _src(SHELL / "packs" / pack / "manifest.js")
        assert re.search(r'home:\s*"overview"', src), pack
        nav = src.split("nav: [", 1)[1].split("]", 1)[0]
        assert re.search(r'id:\s*"overview"', nav), pack


MUTATIONS = [
    ("TB1 顶栏改用 hidden 属性（被 display:flex 盖掉 ⇒ 静默失效）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     'topbar.style.display = name === "overview" ? "" : "none";',
     'topbar.hidden = name !== "overview";',
     "tests/test_investigation_shell_topbar.py::"
     "test_topbar_is_shown_only_on_overview"),

    ("TB2 判据恒真（顶栏哪页都显示）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     'topbar.style.display = name === "overview" ? "" : "none";',
     'topbar.style.display = "";',
     "tests/test_investigation_shell_topbar.py::"
     "test_topbar_is_shown_only_on_overview"),

    ("TB3 Ctrl+K 去掉藏栏守卫（焦点吸进看不见的框）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     '    if (bar && bar.style.display === "none") return;\n',
     "",
     "tests/test_investigation_shell_topbar.py::"
     "test_ctrl_k_does_nothing_when_topbar_is_hidden"),

    ("TB4 总览顶栏漏了返回工作台（入口消失）",
     "src/octoever/static/investigation-dist/index.html",
     '        <a class="topbar-back" href="/" title="返回工作台；行业在「空间管理」里改">← 返回工作台</a>\n',
     "",
     "tests/test_investigation_shell_topbar.py::"
     "test_back_to_workbench_is_topbar_right_on_overview"),

    ("TB5 侧栏又挂回返回工作台（其它页也出现入口）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     '      \'<div class="palette-backdrop" id="paletteBackdrop" hidden>\' +',
     "      '<a class=\"side-back\" href=\"/\">返回工作台</a>' +\n"
     '      \'<div class="palette-backdrop" id="paletteBackdrop" hidden>\' +',
     "tests/test_investigation_shell_topbar.py::"
     "test_back_to_workbench_is_topbar_right_on_overview"),

    ("TB6 返回按钮 hover 没有反馈",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".topbar-back:hover{background:var(--accent-soft);",
     ".topbar-back:hover{background:none;",
     "tests/test_investigation_shell_topbar.py::"
     "test_topbar_back_is_right_aligned"),

    ("TB7 返回按钮没有贴右（跑到中间/左边）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".topbar-right{grid-column:3;justify-self:end;",
     ".topbar-right{grid-column:3;justify-self:start;",
     "tests/test_investigation_shell_topbar.py::"
     "test_topbar_back_is_right_aligned"),

    ("TB8 账号退回竖排（头像在上、文字在下）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".user{display:flex;flex-direction:row;justify-content:flex-start;",
     ".user{display:flex;flex-direction:column;align-items:center;",
     "tests/test_investigation_shell_topbar.py::test_sidebar_foot_layout_avatar_left_status_spread"),

    ("TB9 页脚退回左对齐",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".sidebar-foot{padding:16px 14px 10px;border-top:1px solid var(--side-rule);text-align:center;}",
     ".sidebar-foot{padding:16px 14px 10px;border-top:1px solid var(--side-rule);}",
     "tests/test_investigation_shell_topbar.py::test_sidebar_foot_layout_avatar_left_status_spread"),

    ("TB10 数据源行又画一条分隔线（页脚被切碎）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".src-status{margin:0 0 9px;padding:0;",
     ".src-status{margin:0 0 9px;padding:0;border-top:1px solid var(--side-rule);",
     "tests/test_investigation_shell_topbar.py::test_sidebar_foot_layout_avatar_left_status_spread"),

    ("TB11 整屏工作台又减 56px 顶栏（底部空带）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".workbench{display:grid;grid-template-columns:240px 1fr 300px;gap:16px;height:calc(100vh - 44px);",
     ".workbench{display:grid;grid-template-columns:240px 1fr 300px;gap:16px;height:calc(100vh - 56px - 44px);",
     "tests/test_investigation_shell_topbar.py::"
     "test_full_height_pages_do_not_reserve_the_hidden_topbar"),

    ("TB12 报告库列表高度按有顶栏算（仍减 232px）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "max-height:calc(100vh - 176px)",
     "max-height:calc(100vh - 232px)",
     "tests/test_investigation_shell_topbar.py::"
     "test_full_height_pages_do_not_reserve_the_hidden_topbar"),
]
