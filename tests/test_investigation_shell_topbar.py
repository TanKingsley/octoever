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
    """铃铛仍在顶栏里（总览页才看得到，但三个入口的顶栏都得有）。"""
    for idx in INDEXES:
        topbar = _src(idx).split('class="topbar"', 1)[1].split("</header>", 1)[0]
        assert "search-box" in topbar, idx.name
        assert 'class="bell"' in topbar, idx.name


def test_back_to_workbench_moved_out_of_topbar_into_sidebar():
    """返回工作台在左下角（原「档案台」那一格），⛔ 不再留在顶栏。"""
    mount = _palette_mount_body()
    assert '<a class="side-back" href="/"' in mount
    assert "返回工作台" in mount
    # 顶栏那一块不能再有它（含注释之外的真链接）
    for idx in INDEXES:
        topbar = _src(idx).split('class="topbar"', 1)[1].split("</header>", 1)[0]
        assert "industry-switch" not in topbar, idx.name
        assert "side-back" not in topbar, idx.name


def test_sidebar_foot_is_centered():
    """左下角整块（账号 + 数据源短标签）居中，且只有一条分隔线。

    用户先把三行都要求居中，又说「有点难看」⇒ 账号改成**竖排卡片**
    （头像在上、名字/角色在下），数据源行不再自己画一条线
    （否则与「返回工作台」的上线并排，216px 的页脚被切碎）。
    """
    css = _src(SHELL / "framework/framework.css")
    foot = css.split(".sidebar-foot{", 1)[1].split("}", 1)[0]
    assert "text-align:center" in foot, "页脚没有居中"
    user = css.split(".user{", 1)[1].split("}", 1)[0]
    assert "flex-direction:column" in user, "账号没有改成竖排（头像在上、文字在下）"
    assert "align-items:center" in user, "账号竖排后没有水平居中"
    src = css.split(".user + .src-status{", 1)[1].split("}", 1)[0]
    assert "justify-content:center" in src, "数据源短标签没有居中"
    assert "border-top" not in src, (
        "数据源行又加了一条分隔线 ⇒ 与「返回工作台」的上线并排，页脚太碎"
    )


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


def test_side_back_looks_like_a_sidebar_row():
    """返回工作台是**侧栏整行**（导航同款）：一条上分隔线 + hover 铺满底色。

    ⛔ 带边框的小方块：贴在账号块下面像一颗临时按钮（用户：「现在不太搭」）。
    """
    css = _src(SHELL / "framework/framework.css")
    block = css.split(".side-back{", 1)[1].split("}", 1)[0]
    assert "border-top:1px solid var(--side-rule)" in block
    assert "justify-content:center" in block, (
        "用户要求居中（左对齐 + 图标在 216px 侧栏里偏得像导航残项）"
    )
    assert "border:1px solid" not in block, "返回工作台又做成了带边框的小方块"
    hover = css.split(".side-back:hover{", 1)[1].split("}", 1)[0]
    assert "background:var(--side-hover)" in hover, (
        "hover 没有铺满侧栏底色 ⇒ 点起来不像导航行"
    )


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

    ("TB4 返回工作台没挂回侧栏（顶栏也删了 ⇒ 入口消失）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     "      '<a class=\"side-back\" href=\"/\" title=\"返回工作台；行业在「空间管理」里改\">' +\n",
     "",
     "tests/test_investigation_shell_topbar.py::"
     "test_back_to_workbench_moved_out_of_topbar_into_sidebar"),

    ("TB5 返回工作台又排回顶栏",
     "src/octoever/static/investigation-dist/index.html",
     '        <span class="bell"',
     '        <a class="industry-switch" href="/" title="返回工作台">返回工作台</a>\n'
     '        <span class="bell"',
     "tests/test_investigation_shell_topbar.py::"
     "test_back_to_workbench_moved_out_of_topbar_into_sidebar"),

    ("TB6 hover 不再铺满侧栏底色（退回成一颗按钮）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".side-back:hover{background:var(--side-hover);",
     ".side-back:hover{background:none;",
     "tests/test_investigation_shell_topbar.py::"
     "test_side_back_looks_like_a_sidebar_row"),

    ("TB7 返回工作台退回左对齐（216px 侧栏里像导航残项）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".side-back{display:flex;align-items:center;justify-content:center;",
     ".side-back{display:flex;align-items:center;",
     "tests/test_investigation_shell_topbar.py::"
     "test_side_back_looks_like_a_sidebar_row"),

    ("TB8 账号退回横排左对齐（头像在左、名字在右）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".user{display:flex;flex-direction:column;gap:7px;align-items:center;",
     ".user{display:flex;flex-direction:row;gap:7px;",
     "tests/test_investigation_shell_topbar.py::test_sidebar_foot_is_centered"),

    ("TB9 页脚退回左对齐",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".sidebar-foot{padding:16px 14px;border-top:1px solid var(--side-rule);text-align:center;}",
     ".sidebar-foot{padding:16px 14px;border-top:1px solid var(--side-rule);}",
     "tests/test_investigation_shell_topbar.py::test_sidebar_foot_is_centered"),

    ("TB10 数据源行又画一条分隔线（页脚被切碎）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".user + .src-status{margin:9px 0 0;padding:0;",
     ".user + .src-status{margin:9px 0 0;padding:0;border-top:1px solid var(--side-rule);",
     "tests/test_investigation_shell_topbar.py::test_sidebar_foot_is_centered"),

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
