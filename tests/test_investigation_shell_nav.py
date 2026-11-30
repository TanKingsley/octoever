"""研判壳左侧导航：每项一枚浅色识别色 + 侧栏折叠/展开（2026-11-30）。

判据集中在**会静默错**的四处：

1. 导航项颜色全走同一个 `--side-nav` ⇒ 七个标题挤在一起没有层级；
2. 折叠只改宽度、没隐藏文字 ⇒ 216px 的标题被挤成竖排/溢出；
3. 折叠状态不落 localStorage ⇒ 每次刷新都弹回展开；
4. 折叠后账号入口被一起隐藏 ⇒ 点不开设置，且没有任何报错。

⚠️ 只跑本文件：`pytest tests/test_investigation_shell_nav.py --no-cov`
"""

from __future__ import annotations

from pathlib import Path

FW = Path("src/octoever/static/investigation-dist/framework/framework.js")
CSS = Path("src/octoever/static/investigation-dist/framework/framework.css")


def _fw() -> str:
    return FW.read_text(encoding="utf-8")


def _css() -> str:
    return CSS.read_text(encoding="utf-8")


def test_nav_icons_are_back_to_plain_glyphs():
    """用户 2026-11-30：「icon 改回来」——⛔ 彩色胶囊/每项独立 accent。"""
    css = _css()
    assert "--nav-accent" not in css, "导航还挂着每项独立的识别色"
    assert "color-mix(in srgb,var(--nav-accent)" not in css, "图标还有彩色淡底"
    block = css[css.index(".nav-item .nav-ico{"):]
    block = block[:block.index("}", 0)]
    assert "width:24px" in block and "font-size:18px" in block, (
        "图标没有放大（用户 2026-11-30：「icon 能不能再大点」）")
    assert "background:" not in block and "border:" not in block, (
        "图标又做成了彩色胶囊（用户要的是原来的字形）")


def test_sidebar_background_is_lighter_than_before():
    """用户 2026-11-30：「底色太深」——侧栏不再是近黑；每套配色都提亮。"""
    css = _css()
    for old in ("#2b2620", "#0f1c28", "#0b1219", "#13263a",
                "#0d1620", "#0c1929", "#08111c"):
        assert "--side-bg: " + old not in css, f"侧栏底色还留着旧近黑色 {old}"
    for new in ("#4c4237", "#223545", "#1a2b3a", "#294862",
                "#1e354d", "#243c56", "#1a2f45"):
        assert "--side-bg: " + new in css, f"侧栏底色没有提亮到 {new}"


def test_nav_label_has_a_class_and_a_tooltip():
    fw = _fw()
    assert '<span class="nav-label">' in fw, "导航标题没有独立 class，折叠时无法隐藏"
    assert 'title="${escHtml(n.label)}"' in fw, "收起后只剩图标，没有 tooltip"
    css = _css()
    item = css.split(".nav-item {", 1)[1].split("}", 1)[0]
    assert "font-size:14.5px" in item, "导航标题字体没放大"
    assert "align-items:center" in item and "min-height:42px" in item
    ico = css.split(".nav-item .nav-ico{", 1)[1].split("}", 1)[0]
    assert "height:24px" in ico and "display:inline-flex" in ico
    assert "align-items:center" in ico and "justify-content:center" in ico
    label = css.split(".nav-item .nav-label{", 1)[1].split("}", 1)[0]
    assert "height:24px" in label and "line-height:24px" in label, (
        "标题行盒与图标不一致 ⇒ 视觉上不垂直居中")


def test_sidebar_can_collapse_and_remembers_it():
    fw = _fw()
    assert "mountSidebarToggle" in fw
    assert 'id = "sideToggle"' in fw or 'id="sideToggle"' in fw
    assert 'localStorage.setItem("investigation-sidebar-collapsed"' in fw
    assert 'localStorage.getItem("investigation-sidebar-collapsed")' in fw
    assert 'host.classList.toggle("collapsed"' in fw
    assert 'btn.setAttribute("aria-expanded", String(!FW.sidebarCollapsed))' in fw
    assert "FW.mountSidebarToggle();" in fw


def test_collapsed_sidebar_hides_text_but_keeps_account_clickable():
    css = _css()
    block = css[css.index(".sidebar.collapsed{"):]
    assert "width:46px" in block.split("}", 1)[0], (
        "收起后的宽度还是太大（用户要求再窄一点）")
    for needle in (
        ".sidebar.collapsed .nav-label{display:none;}",
        ".sidebar.collapsed .brand-text{display:none;}",
        ".sidebar.collapsed .user > div:not(.avatar){display:none;}",
        ".sidebar.collapsed .side-back{font-size:0;",
    ):
        assert needle in block, f"折叠后没有处理：{needle}"
    assert ".sidebar.collapsed .brand-mark{display:none;}" not in block, (
        "收起后品牌头像被藏了（用户反馈「头像没有带过来」）")
    assert ".sidebar.collapsed .user{justify-content:center;" in block, (
        "折叠后账号行没有居中，头像会歪在左边")
    assert ".sidebar.collapsed .avatar{width:26px;height:26px;" in block, (
        "折叠后头像没有缩小（46px 里塞 32px 头像会贴边）")
    toggle = css.split(".side-toggle{", 1)[1].split("}", 1)[0]
    assert "position:absolute" in toggle
    assert "top:50%" in toggle and "right:-11px" in toggle, (
        "折叠按钮没有骑在右侧边线、垂直居中")
    assert "transform:translateY(-50%)" in toggle
