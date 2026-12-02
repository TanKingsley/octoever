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

PALETTES = ["archive", "command", "gov", "plain"]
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
    # 2026-11-29 起可见入口只剩账号行 ⇒ `aria-haspopup` 是给 `#sideUser` 用 JS 挂的
    assert '"aria-haspopup", "dialog"' in fw and 'role="dialog"' in fw, "设置面板缺无障碍标记"
    # 左下角账号行也能点开同一张菜单：只能做委托（它的 innerHTML 会被 loadIdentity 重写）
    assert "#sideUser, .user" in fw, "账号行没有接上切换器"


def test_sidebar_identity_is_left_right():
    """账号行 = **头像在左、名字/角色在右，整体左对齐**（2026-11-30 用户：
    「个人信息与头像左对齐吧」）。⛔ 退回竖排 / 整体居中。"""
    css = _strip_comments(CSS.read_text(encoding="utf-8"))
    i = css.index(".user{display:flex")
    block = css[i:css.index("}", i)]
    assert "flex-direction:row" in block, "账号行又变回竖排（头像在上、字居中）"
    assert "justify-content:flex-start" in block, (
        "账号组没有左对齐（头像/个人信息被居中）")
    assert "align-items:center" in block, "头像与右侧文字没有垂直对齐"
    j = css.index(".user > div:last-child{")
    body = css[j:css.index("}", j)]
    assert "align-items:flex-start" in body, "名字/角色还是居中对齐（左起排才像一条账号信息）"
    assert ".user strong{" in css and "text-overflow:ellipsis" in css[css.index(".user strong{"):][:200], (
        "长名字没有省略号（216px 侧栏里会撑破行）")


def test_sidebar_identity_name_top_role_department_below():
    """账号行：头像左、姓名右上、`角色 · 部门` 右下（2026-11-30 用户要求）。"""
    packs = SHELL / "packs"
    for path in (packs / "police/live.js", packs / "finance/live.js",
                 packs / "port/live.js"):
        src = path.read_text(encoding="utf-8")
        assert '<div class="user-meta"><strong>' in src, (
            f"{path}：账号行没有「姓名右上」的 user-meta 结构")
        assert 'const sub = roleText + (dept ? " · " + dept : "");' in src, (
            f"{path}：个人信息没有只拼「角色 · 部门」")
        assert "tenant_name" not in src.split("function loadIdentity", 1)[1].split(
            "}).catch", 1)[0], (
            f"{path}：个人信息里还拼了空间名")
        assert "esc(sub)" in src, f"{path}：角色/部门没有转义"
        assert "<img src=\"' + esc(avatar) + '\" alt=\"\">" in src, (
            f"{path}：有自定义头像也没有渲染 <img>（永远只画首字）")
        assert '"avatar": (user.avatar or "")' in Path(
            "src/octoever/utils/permissions.py").read_text(encoding="utf-8"), (
            "/auth/me 没有下发 avatar ⇒ 研判壳拿不到用户中心上传的头像")
        assert 'class="avatar"' in src and src.index('class="avatar"') < src.index('class="user-meta"'), (
            f"{path}：头像不在信息块左边")
    css = _strip_comments(CSS.read_text(encoding="utf-8"))
    block = css[css.index(".user .user-meta{"):]
    block = block[:block.index("}", 0)]
    assert "flex-direction:column" in block and "align-items:flex-start" in block, (
        "user-meta 不是纵向左对齐（姓名与角色会并排/居中）")


def test_settings_dialog_is_a_centered_modal():
    """设置窗口是**页面居中的模态**（2026-11-29 用户：「我需要的是一个编辑窗口，这个窗口
    页面居中展示即可」）。⛔ 退回到贴侧栏底边的弹出菜单 —— 表单会被 `.app` 裁。

    🔴 `display:flex` 会盖掉 `hidden` 属性：漏了 `[hidden]{display:none}` 时面板"关上了"
    却仍是一层透明全屏遮罩，整个页面**点什么都点不到**，而且零报错。
    """
    css = _strip_comments(CSS.read_text(encoding="utf-8"))
    i = css.index(".palette-backdrop{")
    block = css[i:css.index("}", i)]
    assert "position:fixed" in block, "遮罩不是视口级 fixed（会跟着侧栏滚 / 被 .app 裁）"
    assert "inset:0" in block, "遮罩没有铺满视口"
    assert "align-items:center" in block and "justify-content:center" in block, \
        "卡片没有居中"
    j = css.index(".palette-backdrop[hidden]{")
    assert "display:none" in css[j:css.index("}", j)], (
        "遮罩是 display:flex 且没写 [hidden]{display:none} ⇒ 关掉后仍盖住整页")
    card = css[css.index(".palette-menu{"):]
    card = card[:card.index("}", 0)]
    assert "position:static" in card, "卡片自己还按绝对定位摆（不再居中）"
    assert "width:min(" in card, "卡片没有宽度上限（宽屏上会拉成一整排）"


def test_account_popover_is_a_settings_dialog_with_two_sections():
    """2026-11-29：账号弹窗从「配色菜单」升级为「显示 + 定时研判」。

    🔴 容器必须是 `role="dialog"`（`aria-haspopup="dialog"`）：`listbox` 里只容得下
    「选一个」，塞进 cron / 数字 / 复选框会被读成一串列表项，输入框读不出来。
    ⇒ 配色选项也从 `role="option"` / `aria-selected` 改成可切换按钮的 `aria-pressed`。
    """
    fw = FWJS.read_text(encoding="utf-8")
    assert 'role="dialog"' in fw, "面板容器不是 dialog"
    assert 'aria-label="显示与研判设置"' in fw, "dialog 没有可读的名字"
    markup = fw[fw.index("wrap.innerHTML ="):fw.index("host.appendChild(wrap)")]
    assert 'id="paletteBackdrop"' in markup, "没有全屏遮罩（模态点外面关不掉）"
    assert 'aria-modal="true"' in markup, "模态缺 aria-modal"
    assert 'role="listbox"' not in markup, "容器还挂着 listbox —— 里面的表单会被读成一串列表项"
    assert 'role="option"' not in markup, "配色选项还是 option（这张面板现在不止是单选菜单）"
    # 🆕 分区 tab 用 aria-selected；**配色选项**仍必须是 aria-pressed。
    assert 't.setAttribute("aria-selected", String(on));' in fw
    assert "const opt = e.target.closest" in fw
    assert 'aria-pressed="false"' in fw, "配色选项没有 aria-pressed 初始态"
    assert "显示（配色）" in markup and "定时研判" in markup, "面板缺两个分组标题"


def test_settings_dialog_scrolls_instead_of_clipping():
    """窗口内容（配色 + 计划列表 + 就地编辑）会超过视口高 ⇒ 卡片自己限高并滚动。
    ⛔ 靠外层的 `overflow:hidden` 裁：裁掉的部分**点不到**，而且不报错。"""
    css = _strip_comments(CSS.read_text(encoding="utf-8"))
    i = css.index(".palette-menu{")
    block = css[i:css.index("}", i)]
    assert "overflow:auto" in block, "加高后的窗口没有自己的滚动条（超出视口的部分点不到）"
    assert "max-height" in block, "窗口没有限高（计划多时会把整块顶穿视口）"


def test_settings_dialog_is_tabbed_and_only_one_pane_visible():
    """2026-11-30：账号弹窗从「五段竖排」改成 tab 分区。

    🔴 `[hidden]` 必须配 `.set-pane[hidden]{display:none}` —— 只写 `display:block`
       会把 hidden 盖掉，五个分区同时摊开（用户反馈的「很不清晰」就是这个形态）。
    """
    fw = FWJS.read_text(encoding="utf-8")
    markup = fw[fw.index("wrap.innerHTML ="):fw.index("host.appendChild(wrap)")]
    for tab in ("appearance", "plans", "mine", "type", "implicit", "gate"):
        assert 'data-settab="' + tab + '"' in markup, f"缺 tab {tab}"
        assert 'data-setpane="' + tab + '"' in markup, f"缺 pane {tab}"
    assert markup.count('role="tab"') == 6
    assert markup.count('role="tabpanel"') == 6
    assert markup.count("data-setpane=") == 6
    # 🆕 顺序 = 影响链路：类型治理 → 隐性特征 → 硬门 → 自动任务 → 外观。
    tabs_region = markup[markup.index('role="tablist"'):markup.index('id="setPanes"')]
    assert re.findall(r'data-settab="([\w-]+)"', tabs_region) == [
        "type", "implicit", "gate", "plans", "mine", "appearance"]
    # 默认只有第一个（类型治理）可见；其余五页初始 hidden。
    assert 'id="setPaneType"' in markup and "hidden" not in markup.split(
        'id="setPaneType"', 1)[1].split(">", 1)[0]
    for pane in ("Implicit", "Appearance", "Plans", "Mine", "Gate"):
        assert 'id="setPane' + pane + '"' in markup
        assert "hidden" in markup.split('id="setPane' + pane + '"', 1)[1].split(">", 1)[0]
    assert "FW._setSettingsTab(" in fw
    assert "p.hidden = p.dataset.setpane !== valid;" in fw
    assert "localStorage.setItem(\"investigation-settings-tab\"" in fw
    assert "FW._restoreSettingsTab();" in fw
    css = _strip_comments(CSS.read_text(encoding="utf-8"))
    assert ".set-pane[hidden]{display:none;}" in css, (
        "pane 的 display 会盖掉 hidden ⇒ 五个分区同时摊开")


def test_plan_section_reads_on_open_not_at_boot():
    """计划列表**展开时才读**：开屏替每个进研判的人多打一次接口没有意义。"""
    fw = FWJS.read_text(encoding="utf-8")
    assert ("if (open) { FW.loadPlanSection(true); FW.loadMineSection(true); }"
            in fw), "展开面板时没有读计划 / 挖掘设置"
    assert "FW.loadPlanSection(true);" in fw.split("async _planSave", 1)[1], (
        "保存后没有重读（面板上还是旧值）")


def test_plan_section_clears_the_reading_note_on_success():
    """读成功后必须清掉「正在读取…」—— 不清就永远停在那句，像一直没读完。"""
    fw = FWJS.read_text(encoding="utf-8")
    block = fw[fw.index("async loadPlanSection()"):fw.index("_planNote(text)")]
    assert 'note.textContent = "";' in block, "读成功后提示条没清空（永远停在「正在读取…」)"


def test_plan_section_read_failure_is_not_no_plans():
    """读失败 ≠ 没有计划：403/404 是模块没开 / 角色看不到，⛔ 画成空列表。"""
    fw = FWJS.read_text(encoding="utf-8")
    block = fw[fw.index("async loadPlanSection()"):fw.index("_planNote(text)")]
    assert "r.status === 403 || r.status === 404" in block, "没有区分 403/404"
    assert "这不等于「没有计划」" in block, "读失败没有明说「不等于没有计划」"
    assert "本空间还没有自动研判计划" not in block, "读失败落进了「还没有计划」那一支"


def test_plan_save_sends_the_whole_plan():
    """服务端 `upsert_plan` 是整条替换：漏 `recent_days` ⇒ 数据范围静默变回「不限」。"""
    fw = FWJS.read_text(encoding="utf-8")
    block = fw[fw.index("async _planSave(plan, item)"):fw.index("  init(PACK) {")]
    for key in ("name:", "question:", "cron:", "seeds:", "max_runs_per_day:",
                "recent_days:", "enabled:"):
        assert key in block, "_planSave 的请求体漏了 %s（整条替换会把它清空）" % key


def test_plan_name_and_cron_are_escaped():
    """计划名 / cron 是**用户输入**，直接插 innerHTML ⇒ 一条计划名就能拆掉面板。"""
    fw = FWJS.read_text(encoding="utf-8")
    assert "function escHtml(" in fw, "框架层没有转义助手"
    block = fw[fw.index("_planItemHTML(p) {"):fw.index("paintPlans() {")]
    for sel in ("escHtml(p.name)", "escHtml(p.cron)", "escHtml(p.id)"):
        assert sel in block, "拼 HTML 时没有转义 %s" % sel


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
    assert "setInterval" not in region, (
        "⛔ 空间默认不轮询：管理员改它不该让全空间的屏当场集体重画"
        "（新值下一次开屏生效；挖掘进度轮询不在这个区域）")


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
    # ⚠️ 判据要带三元式那一段：`"空间默认："` 在菜单底部说明里也出现一次，
    #    只判裸字符串时去掉来源前缀（PS3）仍然是绿的。
    assert 'FW.paletteOrigin === "space" ? "空间默认：" + p.name :' in fw, (
        "切换器没有标出「空间默认：X」")
    assert "跟随空间默认" in fw, "没有「跟随空间默认」（清掉自己的选择）"
    assert "把当前配色设为空间默认" not in fw, "壳里又出现了管理员写面（应归「空间管理」）"
    assert "paletteSetSpace" not in fw and "saveSpacePalette" not in fw, (
        "管理员写面的代码还留着 —— 没有入口的写路径是下一次「顺手接回来」的入口")
    # 2026-12-01：壳里有且只有四处合法写面 —— 全库挖掘 / 类型审批 / 串并硬门 /
    # 隐性特征 Schema。空间默认的写面若被接回来，计数会变 5；这里立刻红。
    assert fw.count('method: "PUT"') == 4, "壳里出现了第五处写接口（空间默认写面？）"
    for endpoint in ("/similarity/mine", "/type-governance/approve", "/gate"):
        assert f'fetch("/api/v1/investigation{endpoint}", {{' in fw, (
            f"缺少合法写面 {endpoint} 或路径变了")
    assert 'fetch("/api/v1/investigation/ui", { method: "PUT" })' not in fw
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
     ("tests/test_investigation_shell_palette.py::"
      "test_switcher_shows_origin_and_only_follow_action")),

    ("PS5 切换器又挂回顶栏右上角（配色被读成导航项）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     'const host = document.querySelector(".sidebar");',
     'const host = document.querySelector(".topbar-right");',
     "tests/test_investigation_shell_palette.py::"
     "test_switcher_is_mounted_into_the_sidebar_bottom"),

    ("PS6 设置窗口退回贴边弹出（不居中、表单被 .app 裁）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".palette-backdrop{position:fixed;inset:0;",
     ".palette-backdrop{position:absolute;inset:0;",
     ("tests/test_investigation_shell_palette.py::"
      "test_settings_dialog_is_a_centered_modal")),

    ("PS7 「设为空间默认」又回壳里（管理员写面双重入口）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     '<button type="button" class="palette-act" id="paletteFollow">跟随空间默认</button>',
     '<button type="button" class="palette-act" id="paletteFollow">跟随空间默认</button>'
     " + '<button type=\"button\" class=\"palette-act\" id=\"paletteSetSpace\">"
     "把当前配色设为空间默认</button>",
     ("tests/test_investigation_shell_palette.py::"
      "test_switcher_shows_origin_and_only_follow_action")),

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
     'PALETTES: tuple[str, ...] = ("archive", "command", "gov", "plain")',
     'PALETTES: tuple[str, ...] = ("archive", "command", "gov", "plain", "neon")',
     "tests/test_investigation_shell_palette.py::test_palette_ids_match_backend_whitelist"),

    # ── 账号设置面板（显示 + 定时研判，2026-11-29）──────────────
    ("PD1 面板退回 listbox 语义（里面的表单被读成一串列表项）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     '<div class="palette-menu" id="paletteMenu" role="dialog" aria-modal="true" ',
     '<div class="palette-menu" id="paletteMenu" role="listbox" aria-modal="true" ',
     ("tests/test_investigation_shell_palette.py::"
      "test_account_popover_is_a_settings_dialog_with_two_sections")),

    ("PD2 读计划失败画成「没有计划」（403/404 被吞掉）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     ("      if (!r.ok) {\n"
      "        note.textContent = (r.status === 403 || r.status === 404)\n"
      '          ? "本空间没有开通研判模块（或当前角色看不到计划）—— 这不等于「没有计划」。'
      '"\n'
      '          : "读取计划失败：HTTP " + r.status;\n'
      '        list.innerHTML = "";\n'
      "        return false;\n"
      "      }"),
     ("      if (!r.ok) {\n"
      '        list.innerHTML = "";\n'
      "        return false;\n"
      "      }"),
     ("tests/test_investigation_shell_palette.py::"
      "test_plan_section_read_failure_is_not_no_plans")),

    ("PD3 面板保存漏发 recent_days（整条替换 ⇒ 数据范围静默变回「不限」）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     "      recent_days: recent,\n",
     "",
     "tests/test_investigation_shell_palette.py::test_plan_save_sends_the_whole_plan"),

    ("PD4 计划名直接插 HTML（一条带尖括号的计划名拆掉面板）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     "'<div class=\"plan-item-hd\"><b>' + escHtml(p.name) + \"</b>\" +",
     "'<div class=\"plan-item-hd\"><b>' + p.name + \"</b>\" +",
     "tests/test_investigation_shell_palette.py::test_plan_name_and_cron_are_escaped"),

    ("PD5 加高后的面板不滚动（超出侧栏上沿的部分点不到）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     "width:min(1180px,100%);max-height:min(92vh,960px);overflow:auto;",
     "width:min(1180px,100%);max-height:min(92vh,960px);overflow:hidden;",
     ("tests/test_investigation_shell_palette.py::"
      "test_settings_dialog_scrolls_instead_of_clipping")),

    ("PD6 面板展开不读计划（列表永远是「正在读取…」）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     "      if (open) { FW.loadPlanSection(true); FW.loadMineSection(true); }",
     "      if (false) { FW.loadPlanSection(true); FW.loadMineSection(true); }",
     ("tests/test_investigation_shell_palette.py::"
      "test_plan_section_reads_on_open_not_at_boot")),

    ("PD8 壳里多出第二处 PUT（空间默认写面又接回来了）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     '        if (act.id === "paletteFollow" && FW.spacePalette) {\n'
     '          FW.setPalette(FW.spacePalette.id, { origin: "space", clearUserPref: true });',
     '        if (act.id === "paletteFollow" && FW.spacePalette) {\n'
     '          fetch("/api/v1/investigation/ui", { method: "PUT" });\n'
     '          FW.setPalette(FW.spacePalette.id, { origin: "space", clearUserPref: true });',
     ("tests/test_investigation_shell_palette.py::"
      "test_switcher_shows_origin_and_only_follow_action")),

    ("PS11 账号组又居中（头像/个人信息被推到中间）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     "flex-direction:row;justify-content:flex-start;gap:9px;",
     "flex-direction:row;justify-content:center;gap:9px;",
     ("tests/test_investigation_shell_palette.py::"
      "test_sidebar_identity_is_left_right")),

    ("PS10 账号行退回竖排（头像在上、名字在下）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     "flex-direction:row;justify-content:flex-start;gap:9px;align-items:center;",
     "flex-direction:column;gap:7px;align-items:center;",
     ("tests/test_investigation_shell_palette.py::"
      "test_sidebar_identity_is_left_right")),

    ("PS9 遮罩漏了 [hidden]{display:none}（关上后仍盖住整页，点什么都点不到）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".palette-backdrop[hidden]{display:none;}\n",
     "",
     ("tests/test_investigation_shell_palette.py::"
      "test_settings_dialog_is_a_centered_modal")),

    ("PD7 读成功后不清提示条（永远停在「正在读取…」）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     '      note.textContent = "";  // ⚠️ 不在这里清掉，面板永远停在「正在读取…」\n',
     "",
     ("tests/test_investigation_shell_palette.py::"
      "test_plan_section_clears_the_reading_note_on_success")),
]
