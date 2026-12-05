"""研判壳左侧导航：每项一枚浅色识别色 + 侧栏折叠/展开（2026-11-30）。

判据集中在**会静默错**的四处：

1. 导航项颜色全走同一个 `--side-nav` ⇒ 七个标题挤在一起没有层级；
2. 折叠只改宽度、没隐藏文字 ⇒ 216px 的标题被挤成竖排/溢出；
3. 折叠状态不落 localStorage ⇒ 每次刷新都弹回展开；
4. 折叠后账号入口被一起隐藏 ⇒ 点不开设置，且没有任何报错。

⚠️ 只跑本文件：`pytest tests/test_investigation_shell_nav.py --no-cov`
"""

from __future__ import annotations

import re
from pathlib import Path

FW = Path("src/octoever/static/investigation-dist/framework/framework.js")
CSS = Path("src/octoever/static/investigation-dist/framework/framework.css")
MANIFEST = Path("src/octoever/static/investigation-dist/packs/police/manifest.js")
LIVE = Path("src/octoever/static/investigation-dist/packs/police/live.js")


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


def test_sidebar_has_group_headings_and_they_are_contiguous():
    """侧栏分组标题：页面 id 仍是扁平 nav，组名只由 `group` 驱动。

    🔴 分组必须连续：同一组被别的组隔开 ⇒ 侧栏出现两个同名标题，
    用户会以为导航重复了。⛔ 不要把 nav 改成嵌套数组 —— 现有测试按
    扁平 `id/label` 扫描，嵌套会让 `graph` 等页静默扫不到。
    """
    src = MANIFEST.read_text(encoding="utf-8")
    block = src.split("nav: [", 1)[1].split("]", 1)[0]
    pairs = re.findall(r'id:\s*"([a-z_]+)".*?group:\s*"([^"]+)"', block)
    groups = dict(pairs)
    assert groups == {
        "overview": "警情态势",
        "cockpit": "研判作业", "graph": "研判作业",
        "clusters": "研判作业", "plans": "研判作业",
        "persons": "重点关注",
        "victim_analysis": "重点关注",
        "reports": "研判产出",
    }
    seq = list(groups.values())
    assert [g for i, g in enumerate(seq) if i == 0 or seq[i - 1] != g] == \
        list(dict.fromkeys(seq)), "同一分组被别的组隔开了"

    fw = _fw()
    assert 'class="nav-group"' in fw, "导航渲染没有插入分组标题"
    assert "prev.group !== n.group" in fw, "分组标题没有按相邻项变化插入"
    css = _css()
    assert ".nav-group{" in css and "pointer-events:none" in css, (
        "分组标题不是不可点击的展示层")
    assert ".sidebar.collapsed .nav-group" in css, "收起侧栏没有处理分组标题"


def test_cluster_nav_badge_shows_pending_count():
    """「重复警情与串并」标题后的角标：只数当前候选里还没处置的簇。

    🔴 角标不能靠「最近 50 条处置」倒推总数；开屏走
    `/clusters/pending`，进屏后与 `loadClusters` 的 items 同源刷新。
    """
    fw = _fw()
    assert 'data-nav-badge="${n.id}"' in fw, "导航项没有角标挂点"
    assert "setNavBadge(id, count)" in fw
    assert '[data-nav-badge="' in fw
    css = _css()
    assert ".nav-item .nav-badge{" in css
    badge = css.split(".nav-item .nav-badge{", 1)[1].split("}", 1)[0]
    assert "background:color-mix(in srgb,var(--side-nav)" in badge, (
        "角标不是米黄系底色（浅米黄 + 白字会看不清，必须压深一档）")
    assert "color:var(--side-nav-ink)" in badge, "角标不是白字"
    assert ".nav-item .nav-badge:empty{display:none;}" in css
    assert ".sidebar.collapsed .nav-badge{display:none;}" in css

    live = LIVE.read_text(encoding="utf-8")
    assert '"/api/v1/investigation/clusters/pending"' in live
    assert 'FW.setNavBadge("clusters"' in live
    assert "refreshClusterPendingBadge();" in live, "开屏没有拉待处置角标"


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
