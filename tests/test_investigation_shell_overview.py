"""研判壳「研判总览」= 研判工作台首页（2026-11-29 第三稿：业务态势）。

## 三稿怎么走到这里

1. 旧版：警情大屏的缩水版（案件总数/破案/结案/趋势/类型/辖区）⇒ 用户：
   「我们这个可是研判啊，你去呈现案件数有何意义呢」。
2. 第二稿：纯研判口径（运行趋势 + 失败特征 + 处理队列 + 计划 + 报告）。
   ⇒ 用户：「几块区域显示的内容全是和研判密切相关但是并不重要的信息……
   我提供的什么实时预警流、警情类型构成、辖区警情与重复占比、公安数据源接入比这个要好」。
3. 第三稿（本文件钉的）：**业务态势为主**——近 14 天警情趋势、警情类型构成、
   辖区警情分布（案发地）、公安数据源接入、最近研判运行，外加四个 KPI。
   「案件总数」仍然不作为主角（用户第一稿的否决不撤销）；要的是**分布/构成/态势**。

## 本文件钉的六类静默失效

1. **窗口锚在「今天」**：演示库案件止于 2026-06 前后，按今天往回 14 天整屏 0
   ⇒ 读者会以为「一条警情都没有」。窗口必须锚在 `max(happen_time)` 并写明截止日。
2. **指标取不到画成 0**：404（未配置/不可见）与 `executed=false`（没跑起来）
   都是「未知」，⛔ 画成「0 起」。
3. **类型码猜名字**：码表只有业务库 `case_type_dict` 一种合法出处；未登记的码
   如实显示「字典未登记」，⛔ 编一个中文名。
4. **数据源两处各算一遍**：总览与侧栏必须共用 `loadSourceHealth` 的同一个 Promise；
   `health=null` = 未探测，⛔ 不是离线。
5. **一屏变回整页滚动**：根节点不是定高 grid、卡片没有 `min-height:0`
   / 内部 `overflow:auto` ⇒ 卡片按内容撑高，页面又开始上下滑。
6. **`window.FW` 恒 undefined**：框架是经典脚本里的 `const FW`，挂 window 那份
   永远画不出图，且只显示「没加载」。
"""

from __future__ import annotations

import re
from pathlib import Path

SHELL = Path("src/octoever/static/investigation-dist")
LIVE = SHELL / "packs/police/live.js"
VIEWS = SHELL / "packs/police/views.js"
DATA = SHELL / "packs/police/data.js"
MANIFEST = SHELL / "packs/police/manifest.js"
INDEX = SHELL / "index.html"
SEED = Path("scripts/seed_demo_case_db.py")


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _ov() -> str:
    """只看总览这一段（同文件里驾驶舱也画趋势、也提运行）。"""
    return _src(LIVE).split("async function loadOverview(container)", 1)[1].split(
        "function injectOverviewStyle()", 1)[0]


def _css() -> str:
    return _src(LIVE).split("function injectOverviewStyle() {", 1)[1].split(
        "// ── 领域包身份核对", 1)[0]


def _nav_label(page_id: str) -> str:
    block = _src(MANIFEST).split("nav: [", 1)[1].split("]", 1)[0]
    m = re.search(r'id:\s*"%s".*?label:\s*"([^"]+)"' % page_id, block)
    return m.group(1) if m else ""


def _page_ids() -> list[str]:
    block = _src(VIEWS).split("window.PACK.pages = {", 1)[1].split(
        "window.PACK.afterRender", 1)[0]
    return re.findall(r"^  ([a-z_]+)\(", block, re.M)


def _loader_ids() -> list[str]:
    block = _src(LIVE).split("const LOADERS = {", 1)[1].split("};", 1)[0]
    return re.findall(r"([a-z_]+):\s*load", block)


def test_page_is_wired_in_all_three_places():
    """nav / views / LOADERS 少一处都静默：`FW.switch` 对没有 page 的 id 回首页。"""
    assert "overview" in _page_ids(), "`views.js` 没有 overview 页"
    assert "overview" in _loader_ids(), "`LOADERS` 没有 overview（停在「正在载入…」）"
    assert "overview" in _src(INDEX).split("data-live-pages=", 1)[1][:120]


def test_page_is_named_for_analysis_not_situation_awareness():
    """导航叫「研判总览」，⛔ 还叫「警情态势总览」（那是大屏的名字）。"""
    assert _nav_label("overview") == "研判总览", "导航标题还是警情态势那一套"
    assert "警情态势总览" not in _src(MANIFEST)
    assert "警情态势总览" not in _src(VIEWS)


def test_skeleton_has_no_demo_numbers():
    """loader 跑之前 `FW.switch` 会先渲染 views 的骨架 —— 写数字就会先闪一帧假的。"""
    page = _src(VIEWS).split("overview() {", 1)[1].split("},", 1)[0]
    assert "正在载入" in page
    assert not re.search(r"\d", page), "骨架页里出现了数字（会先闪一帧假数字）"
    data = _src(DATA)
    for key in ("kpi:", "trend:", "typeDist:", "district:", "alerts:", "sources:"):
        assert key not in data, "data.js 又长出演示键 %s" % key


def test_business_blocks_from_the_design_source():
    """第三稿的块必须是**业务态势**那几块；运维面（待处理/计划/报告/失败特征）撤掉。"""
    ov = _ov()
    # 类型 / 辖区两卡的标题后跟着口径图标 ⇒ 只钉标题前缀，不钉闭合标签。
    for keep in ("<h3>警情趋势</h3>", "<h3>警情类型构成",
                 "<h3>辖区警情分布", "<h3>公安数据源接入</h3>",
                 "<h3>实时预警流</h3>"):
        assert keep in ov, "总览缺了 %s（用户点名要的块）" % keep
    for gone in ("需要你处理", "失败特征", "<h3>自动研判</h3>", "<h3>最近报告</h3>",
                 "<h3>最近处置</h3>", "ovPlans", "ovReports", "ovDecisions", "ovTodo"):
        assert gone not in ov, "运维面的 %s 又回到总览了（用户说它不重要）" % gone


def test_one_screen_root_and_scroll_containers():
    """页面不滚、卡片体各自滚：根定高 grid + 卡片 `min-height:0` + 体 `overflow:auto`。"""
    css = _css()
    assert ".ov-root{height:100%;min-height:520px;display:grid;" in css, (
        "根节点不是定高 grid ⇒ 页面会按内容撑高，又变回整页上下滑")
    assert "grid-template-rows:auto minmax(0,1fr);gap:12px}" in css, (
        "根 grid 仍是「KPI + 主区」两行（用户 2026-11-29：删掉统计卡上方的标题）")
    ov_src = _ov()
    assert 'class="ov-hd"' not in ov_src and "ov-hd-t" not in ov_src, (
        "统计卡上方又出现了「研判总览」标题行")
    assert ".ov-main{display:grid;grid-template-columns:repeat(3,minmax(0,1fr))" in css
    # 🔴 等宽（用户 2026-11-29 第二轮）：⛔ 再写回 `1.5fr 1fr 1fr` 之类的不等比例
    assert "1.5fr" not in css and "1.4fr" not in css
    assert ".ov-chart{grid-column:1 / 3;grid-row:1}" in css, "趋势图没有跨两列"
    assert ".ov-side{grid-column:1;grid-row:2}" in css, (
        "类型构成不在下排第一格（2026-11-29：下方要三张并排）")
    assert ".ov-district{grid-column:2;grid-row:2}" in css, "辖区分布不在下排第二格"
    assert ".ov-sources{grid-column:3;grid-row:2}" in css, "数据源接入不在下排第三格"
    assert ".ov-alerts{grid-column:3;grid-row:1}" in css, (
        "实时预警流不在上排右列（与趋势同高）")
    assert ".ov-alerts-foot{flex:none;" in css, "预警卡 footer（最近运行一行）没有样式"
    assert ".ov-card{display:flex;flex-direction:column;min-height:0;overflow:hidden}" in css, (
        "卡片没有 min-height:0 ⇒ grid 行按内容撑破，整页滚动")
    assert ".ov-card .ov-scroll{flex:1;min-height:0;overflow:auto;" in css, (
        "卡片体不自己滚 ⇒ 内容被裁掉或把整页撑高")
    assert ".ov-card .ov-chart-bd{flex:1;min-height:0;display:flex;flex-direction:column;" in css, (
        "图表体没有撑满卡片 ⇒ svg 的 height:100% 没有确定高度")
    assert "@media (max-width:1180px){.ov-root{height:auto;min-height:0}" in css, (
        "窄屏没有退回整页滚动（列太窄会把字挤成竖排）")


def test_window_anchors_on_data_end_not_today():
    """🔴 演示库止于 2026-06：按今天往回 14 天会整屏 0（看起来像「没有警情」）。"""
    ov = _ov()
    assert "const PROBE_DAYS = 365;" in ov, "没有先取一年按日计数来锚窗口"
    assert 'dimensions: ["happen_time@day"]' in ov, "按日计数没走 happen_time@day"
    assert "const dataEnd = dayKeys.length ? dayKeys[dayKeys.length - 1] : \"\";" in ov, (
        "窗口末端不是数据最后一天")
    assert "锚在数据最后一天，⛔ 不是今天" in ov, "脚注没交代窗口为什么不是今天"
    assert "那天 0 起就是真的 0 起" in ov, "没区分「那天 0 起」与「没取到」"


def test_metrics_failure_is_never_painted_as_zero():
    """404（未配置/不可见）与 `executed=false`（没跑起来）都是未知，⛔ 画成 0 起。"""
    ov = _ov()
    # `ovMetric` 是总览的辅助函数，定义在 `loadOverview` 之前 ⇒ 判整份文件
    src = _src(LIVE)
    assert "指标未配置，或对本角色不可见" in src, "404 没被当成「指标未配置」"
    assert "d.executed === false" in src, "没判 `executed`：没跑起来会被当 0 行"
    assert "⛔ 取不到不等于没有警情" in ov or "取不到不等于没有警情" in ov, (
        "趋势空态没写「取不到 ≠ 没有」")
    assert "⛔ 不画成 0" in ov, "KPI 没有写「未知不画 0」"
    assert "⛔ 不写 0" in ov, "破案数失败态没有写「未知不写 0」"


def test_trend_chart_uses_bare_FW():
    """`FW.lineChart` 必须用裸 `FW`：`window.FW` 恒 undefined ⇒ 图永远画不出来。"""
    ov = _ov()
    assert "FW.lineChart(chartEl, {" in ov, "趋势图没有走 FW.lineChart"
    assert "window.FW" not in ov, (
        "`window.FW` 恒为 undefined（框架是经典脚本的 const）⇒ 图会被判成「没加载」")
    assert 'colors: ["--accent"],' in ov, "线色不是 token ⇒ 暗色/三套配色下不跟着走"


def test_case_type_labels_only_from_the_business_dict():
    """码表只有业务库 `case_type_dict` 一种出处；未登记的码⛔ 猜名字。"""
    ov = _ov()
    assert "⛔ 不猜名字" in ov, "未登记码的处置没写"
    assert "字典未登记" in ov, "未登记码没有如实显示（会被画成裸数字）"
    assert "case_type_dict" in ov, "脚注没交代码表出处"

    live_map = dict(re.findall(
        r'(\d+): "([^"]+)"',
        _src(LIVE).split("const OV_CASE_TYPE = {", 1)[1].split("};", 1)[0]))
    seed_block = _src(SEED).split("CASE_TYPE_NAMES: dict[int, tuple[str, str, str]] = {", 1)[1]
    seed_map = dict(re.findall(r'(\d+): \("([^"]+)"', seed_block.split("}", 1)[0]))
    assert live_map == seed_map, (
        "前端码表与业务库字典漂了：%r vs %r" % (live_map, seed_map))


def test_sources_go_through_the_shared_promise():
    """数据源总览与侧栏共用 `loadSourceHealth` 的同一个 Promise，⛔ 各算一遍。"""
    ov = _ov()
    assert "loadSourceHealth()" in ov, "总览没有共用侧栏那份数据源心跳"
    # 惰性表清单的 URL 带 `/{id}/tables`，⛔ 误判成"又拉了一次心跳"
    assert 'fetchSafe("/api/v1/investigation/datasources")' not in ov, (
        "总览自己又拉了一次数据源 ⇒ 两处数字可能各说各的")
    assert "未探测" in ov and "⛔ 不是离线" in ov, "`health=null` 会被画成离线"
    assert "⛔ 不是 0 台在线" in ov, "心跳关闭会被画成「0 台在线」"


def test_alerts_card_carries_the_tristate_and_polls():
    """预警流不是台账：`unknown_reason` 非空时必须画横幅，⛔ 把「没判」画成 0 条。

    轮询是 30s 拉一次（⛔ 推送），且页面切走要停表（容器内容被换掉）。
    """
    src = _src(LIVE)
    ov = _ov()
    assert "/api/v1/investigation/alerts?limit=20" in ov, (
        "总览没有拉预警流（卡片会永远停「读取中」）")
    assert 'const unknown = String(d.unknown_reason || "");' in src, (
        "没读 `unknown_reason` ⇒ 「没判标签」会被画成「无预警」")
    assert "ov-alert-warn" in src, "未判定横幅没有落点"
    assert "⛔ 不是「暂无预警」" in src, "从没跑过时说了「暂无预警」（该说还没有来源）"
    assert "}, 30000);" in src, "不是 30s 轮询（或轮询被删）"
    assert "!container.querySelector(\"#ovAlerts\")" in src, (
        "页面切走后轮询没停表（会对着旧容器一直请求）")
    assert "/ack" in src, "预警没有确认动作"


def test_layout_widgets_drive_the_cards_and_default_is_unchanged():
    """布局 v1：块集合/顺序/窗口天数由 `/overview/layout` 决定。

    四条会静默错的：
    1. 窗口天数写死 14 ⇒ 用户把窗口改成 7 天后，KPI 与图还是 14 天（两处口径漂）；
    2. 前端自算块名单 ⇒ 后端加块/改名后前后端漂，且零报错；
    3. 保存成功只改本地状态 ⇒ 刷新回到旧布局，用户以为没存上；
    4. 隐藏预警流后 `#ovRunsFoot` 一并消失 ⇒「最近运行」静默不见了。
    """
    src = _src(LIVE)
    ov = _ov()
    assert "loadOvLayout()" in ov, "总览没有先取布局"
    assert '"/api/v1/investigation/overview/layout"' in src, "没有布局端点"
    assert "const WIN_DAYS = Number(layout.window_days)" in ov, (
        "窗口天数还是写死的（KPI 与图会各说各的）")
    assert 'has("alerts")' in ov and 'has("types")' in ov, (
        "块还是无条件渲染（隐藏配置不生效）")
    # 布局入口在**顶栏**（用户 2026-11-29：「布局这个放在顶部吧，替换掉数据口径」）
    assert "mountTopLayoutBtn(" in ov, "管理员看不到布局入口（顶栏没挂）"
    assert 'b.id = "ovTopLayBtn"' in src, "顶栏布局按钮没有 id（判据/样式都挂不上）"
    assert 'host.insertBefore(b, host.firstChild)' in src, (
        "顶栏按钮没插到「返回工作台」前面（数据口径原来的位置）")
    assert 'document.body.classList.add("ov-layout-on")' in src, (
        "总览页没有把「ⓘ 数据口径」换成布局入口（用户说数据口径不需要）")
    assert "body.ov-layout-on #dataNoteBtn{display:none}" in src, (
        "body 类没有对应的 CSS —— 类加了也没用（两个按钮并排）")
    assert "clearTopLayoutBtn();   // 顶栏「布局」只属于总览页，换页必须摘" in src, (
        "换页没摘顶栏布局按钮 ⇒ 在别的页点它是对着已脱离文档的容器")
    assert "openOvLayoutDrawer" in src and 'putSafe("/api/v1/investigation/overview/layout"' in src, (
        "布局抽屉没有保存路径")
    assert "loadOverview(container);   // 保存后按新布局重画" in src, (
        "保存后没有重画（只改本地状态 ⇒ 刷新回到旧布局）")
    assert 'id="ovRunsFoot"' in ov and "ov-runbar" in src, (
        "预警流隐藏后「最近运行」没有独立落点（会静默消失）")
    assert 's.alerts = "grid-column:3;grid-row:1"' in src, (
        "预警流不在上排右列（用户要「下方三张、趋势占两列」的版式）")
    assert 'const cells = [["1", "2"], ["2", "2"], ["3", "2"]]' in src, (
        "下排不是三张并排（类型/辖区/数据源）")


def test_datasource_summary_is_declared_in_function_scope():
    """🔴 `ds` 曾在 `if (kpiBox)` 块里声明 ⇒ 下方数据源卡 `ds.items` 抛
    `ReferenceError`，整张卡停在骨架（看着像「没数据」，只有控制台报错）。
    判据：声明在函数级（4 空格缩进）+ 出现在 `const kpiBox` **之前**。
    """
    ov = _ov()
    decl = "    const ds = dsRes.ok ? srcSummary(dsRes.data) : null;"
    assert ov.count(decl) == 1, (
        "数据源摘要不是唯一的函数级声明（写进 if 块里 ⇒ 卡片 ReferenceError）")
    kpi = '    const kpiBox = $("ovKpis");'
    assert ov.index(decl) < ov.index(kpi), (
        "`ds` 声明排到 KPI 块之后/里面 ⇒ 数据源卡读不到它")


def test_kpi_count_stays_four_and_bars_use_tokens():
    css = _css()
    assert ".ov-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}" in css
    assert ".ov-bar-track i{display:block;height:100%;background:var(--accent);border-radius:999px}" in css, (
        "横条颜色不是 token ⇒ 暗色/三套配色下不跟着走")
    assert ".ov-bar.is-warn .ov-bar-track i{background:var(--amber,var(--red))}" in css, (
        "「地址未匹配」没有独立色档（会和正常区混在一起）")


def test_type_and_district_rows_are_readable_and_dense():
    """🔴 两张横条卡（2026-11-29 用户两轮口径）：
    1. 第一轮「行密度过小，看着很吃力」⇒ 标签列装下 10 字类型名（125px ⇒ 130px），
       演示库 10 类全列（⛔ 旧 TOP=6 把 4 类塞进「其余」）；
    2. 第三轮「行密度过密了……行高宽点，至少视觉上要好看点」⇒ 行高收到 **26px**
       （⛔ 回到 18px 又挤成一团），字号 12.5px、轨道 8px、斑马 + 悬停。
    """
    css = _css()
    src = _src(LIVE)
    assert ".ov-bar-k{width:130px" in css, (
        "标签列又窄回去了（长类型名会截断，只能悬停读全名）")
    assert "min-height:26px" in css, (
        "行高又挤回 18px（用户点名「行密度过密、看着吃力」）")
    assert "const TOP = 12;" in src, (
        "类型构成又只列前 6 类（其余塞进「其余」，右列写着 6/10）")


def test_bar_footnotes_moved_behind_info_icon():
    """2026-11-29 用户：「这种提示要么删掉，要么就表名后面加个 svg，悬停时才显示」
    ⇒ 两张横条卡的常驻脚注删除，口径收进卡头 ⓘ（悬停 / 聚焦才出现）。
    判据：① `ov-bar-foot` 在 JS 和 CSS 里**都不存在**；② 两张卡头都有图标落点；
    ③ 气泡由 `data-tip` 提供且默认隐藏、悬停才显；④ 运行时数字（分母 / 合计）回填。
    """
    css = _css()
    src = _src(LIVE)
    assert "ov-bar-foot" not in css and "ov-bar-foot" not in src, (
        "常驻脚注又长回来了（用户要的是悬停才显示）")
    assert 'ovInfo("ovTypeInfo"' in src and 'ovInfo("ovDistInfo"' in src, (
        "卡头没有口径图标（提示删了、说明也无处可看）")
    assert ".ov-info::after{content:attr(data-tip)" in css, (
        "图标没有气泡（`content:attr(data-tip)` 缺失）")
    assert ".ov-info:hover::after,.ov-info:focus-visible::after{opacity:1;visibility:visible" in css, (
        "气泡没有悬停 / 聚焦显现规则（要么一直显示，要么永不显示）")
    assert 'setOvTip("ovTypeInfo", "分母 = 窗口内 ' in src, (
        "类型卡口径没回填分母（提示里没有窗口内起数）")
    assert 'setOvTip("ovDistInfo", tip + "。")' in src, (
        "辖区卡口径没回填合计 / 截至时间")


def test_set_ov_tip_resolves_globally():
    """🔴 2026-11-29 真实事故：`setOvTip` 是**模块级**函数却用了 `$`，而 `$` 只在
    `loadOverview` 里 `const` 声明 ⇒ 第一次回填就 `ReferenceError`，把
    `loadOverview` 后半段（辖区 / 数据源 / 预警流）整段带走，看着像「所有卡都刷不出来」。
    判据：函数体走 `document.getElementById`、不出现 `$(`；`$` 只在容器函数里声明一次。
    """
    src = _src(LIVE)
    start = src.index("  function setOvTip(id, tip) {")
    body = src[start:src.index("\n  }", start)]
    assert "document.getElementById(id)" in body, (
        "setOvTip 没用 document.getElementById（模块级拿不到 loadOverview 里的 `$`）")
    assert "$(" not in body, (
        "setOvTip 又用了 `$`（函数内局部量 ⇒ ReferenceError，后半屏全停）")
    assert src.count("const $ = function (id)") == 1, (
        "`$` 必须在 loadOverview 里只声明一次（模块级没有它）")


def test_long_footer_stays_removed():
    """2026-11-29 用户：「这个底部的提示可以删掉吧」⇒ 脚注整行撤掉。"""
    assert "ov-foot" not in _css(), "脚注样式又长回来了"
    assert "ovFootPack" not in _src(LIVE), "脚注落点 ovFootPack 又长回来了"


def test_sources_card_probe_is_tristate_and_tables_are_lazy():
    """数据源卡四条（每条都会**静默**出错）：

    1. 没有探测史 ⇒ 可用率 `—`，⛔ 100%（画成「一直很稳」）；
    2. 表清单**点开才请求** —— 开屏拉会让每个库都连一次；
    3. `status != "ok"`（模块关 / 连不上）必须写原因，⛔ 画成「0 张表」；
    4. foot 的间隔取后端 `interval_s`，⛔ 前端写死「每 15 分钟」。
    """
    ov = _ov()
    assert 'const avail = (!p || p.total_24h == null)' in ov and '? "—"' in ov, (
        "没有探测史会被画成 100%（可用率应是未知）")
    assert 'btn.addEventListener("click"' in ov, "表清单没有点击展开"
    assert ov.index('btn.addEventListener("click"') < ov.index(
        'encodeURIComponent(sid) + "/tables"'), (
        "表清单在开屏就拉了（每个库都要连一次）")
    assert 'if (d.status !== "ok")' in ov, "非 ok 状态没有分支"
    assert "⛔ 不是「0 张表」" in ov, "读取失败会被画成「0 张表」"
    assert ov.count('Math.round(ds.intervalS / 60) + " 分钟一轮";') == 2, (
        "有分支的心跳间隔写死在屏上（后端会改这个值）")


def test_cause_labels_have_one_frontend_copy():
    """前端主因标签只有 `framework/inv-ops.js` 一份；live.js 抄一份就会漂。"""
    ops = _src(SHELL / "framework/inv-ops.js")
    assert "export const CAUSE_LABEL = {" in ops, "主因标签表没有导出"
    assert "schema_mapping:" not in _src(LIVE), (
        "live.js 又抄了一份主因标签 —— 漂了不报错")


MUTATIONS = [
    ("OV1 根节点不定高（研判总览又变回整页上下滑）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     ".ov-root{height:100%;min-height:520px;display:grid;",
     ".ov-root{height:auto;min-height:520px;display:grid;",
     "tests/test_investigation_shell_overview.py::"
     "test_one_screen_root_and_scroll_containers"),

    ("OV2 卡片体不自己滚（内容撑高整页）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     ".ov-card .ov-scroll{flex:1;min-height:0;overflow:auto;padding:2px 14px 8px}",
     ".ov-card .ov-scroll{flex:1;min-height:0;padding:2px 14px 8px}",
     "tests/test_investigation_shell_overview.py::"
     "test_one_screen_root_and_scroll_containers"),

    ("OV3 窗口锚回「今天」（演示库整屏 0，看起来像没有警情）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "const dataEnd = dayKeys.length ? dayKeys[dayKeys.length - 1] : \"\";",
     "const dataEnd = todayISO;",
     "tests/test_investigation_shell_overview.py::"
     "test_window_anchors_on_data_end_not_today"),

    ("OV4 指标 404 被当成「0 起」（未配置画成没有警情）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '? "指标未配置，或对本角色不可见"',
     '? "0"',
     "tests/test_investigation_shell_overview.py::"
     "test_metrics_failure_is_never_painted_as_zero"),

    ("OV5 `executed=false` 当成功（没跑起来被读成 0 行）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "if (d.executed === false) {",
     "if (false) {",
     "tests/test_investigation_shell_overview.py::"
     "test_metrics_failure_is_never_painted_as_zero"),

    ("OV6 图表守卫写成 `window.FW`（恒 undefined ⇒ 图永远画不出来）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        FW.lineChart(chartEl, {",
     "        window.FW.lineChart(chartEl, {",
     "tests/test_investigation_shell_overview.py::test_trend_chart_uses_bare_FW"),

    ("OV7 运维面的块又回到总览（用户说它不重要）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "<h3>实时预警流</h3>",
     "<h3>实时预警流</h3><h3>需要你处理</h3>",
     "tests/test_investigation_shell_overview.py::"
     "test_business_blocks_from_the_design_source"),

    ("OV8 总览自己再拉一次数据源（两处数字可能各说各的）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "loadSourceHealth(),",
     'loadSourceHealth(),\n      fetchSafe("/api/v1/investigation/datasources"),',
     "tests/test_investigation_shell_overview.py::"
     "test_sources_go_through_the_shared_promise"),

    ("OV9 前端码表猜名字（未登记的码被画成一个编的类型）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     'const label = OV_CASE_TYPE[x.code] || ("类型 " + x.code + "（字典未登记）");',
     'const label = OV_CASE_TYPE[x.code] || ("其他类型");',
     "tests/test_investigation_shell_overview.py::"
     "test_case_type_labels_only_from_the_business_dict"),

    ("OV10 预警流把「没判标签」画成平安（unknown_reason 被丢掉）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     'const unknown = String(d.unknown_reason || "");',
     'const unknown = "";',
     "tests/test_investigation_shell_overview.py::"
     "test_alerts_card_carries_the_tristate_and_polls"),

    ("OV11 主因标签不再从前端唯一那份导出",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     "export const CAUSE_LABEL = {",
     "const CAUSE_LABEL = {",
     "tests/test_investigation_shell_overview.py::"
     "test_cause_labels_have_one_frontend_copy"),

    ("OV12 总览骨架被删（点进去静默回首页）",
     "src/octoever/static/investigation-dist/packs/police/views.js",
     "  overview() {\n    return '<div class=\"empty\">研判总览：正在载入…</div>';\n  },\n",
     "",
     "tests/test_investigation_shell_overview.py::"
     "test_page_is_wired_in_all_three_places"),

    ("OV13 没有探测史把可用率画成 100%（「刚接上」读成「一直很稳」）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     'const avail = (!p || p.total_24h == null)\n            ? "—"',
     'const avail = (!p || p.total_24h == null)\n            ? "100%"',
     "tests/test_investigation_shell_overview.py::"
     "test_sources_card_probe_is_tristate_and_tables_are_lazy"),

    ("OV14 心跳间隔又写死在屏上（后端改间隔，界面不跟）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     'srcFoot.textContent = (ds.enabled ? "心跳每 " : "心跳已关闭 · 原间隔 ") +\n'
     '            Math.round(ds.intervalS / 60) + " 分钟一轮";',
     'srcFoot.textContent = (ds.enabled ? "心跳每 " : "心跳已关闭 · 原间隔 ") +\n'
     '            15 + " 分钟一轮";',
     "tests/test_investigation_shell_overview.py::"
     "test_sources_card_probe_is_tristate_and_tables_are_lazy"),

    ("OV15 布局窗口天数被写死（KPI 与图各说各的）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "const WIN_DAYS = Number(layout.window_days) || OV_DEFAULT_LAYOUT.window_days;",
     "const WIN_DAYS = 14;",
     "tests/test_investigation_shell_overview.py::"
     "test_layout_widgets_drive_the_cards_and_default_is_unchanged"),

    ("OV16 保存布局后只改本地状态（刷新回到旧布局）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        close();\n        loadOverview(container);   // 保存后按新布局重画（⛔ 只改本地状态）",
     "        close();",
     "tests/test_investigation_shell_overview.py::"
     "test_layout_widgets_drive_the_cards_and_default_is_unchanged"),

    ("OV17 三列又改回不等宽（用户要的等宽 3 列退回 1.5fr）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '".ov-main{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));"',
     '".ov-main{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(0,1fr) '
     'minmax(0,1fr);"',
     "tests/test_investigation_shell_overview.py::"
     "test_one_screen_root_and_scroll_containers"),

    ("OV18 换页不摘顶栏「布局」按钮（在别的页点它对着一棵死 DOM）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    clearTopLayoutBtn();   // 顶栏「布局」只属于总览页，换页必须摘\n",
     "",
     "tests/test_investigation_shell_overview.py::"
     "test_layout_widgets_drive_the_cards_and_default_is_unchanged"),

    ("OV19 总览页不藏「ⓘ 数据口径」（两个按钮挤同一个位置）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '    document.body.classList.add("ov-layout-on");',
     "",
     "tests/test_investigation_shell_overview.py::"
     "test_layout_widgets_drive_the_cards_and_default_is_unchanged"),

    ("OV20 body 类没有配套 CSS（类加了，数据口径照样并排）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      "body.ov-layout-on #dataNoteBtn{display:none}" +',
     '      "" +',
     "tests/test_investigation_shell_overview.py::"
     "test_layout_widgets_drive_the_cards_and_default_is_unchanged"),

    ("OV21 统计卡上方又加回「研判总览」标题行",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '\'<div class="ov-root">\' +\n        \'<div class="ov-kpis" id="ovKpis">\' +',
     '\'<div class="ov-root">\' +\n'
     '        \'<div class="ov-hd"><span class="ov-hd-t">研判总览</span></div>\' +\n'
     '        \'<div class="ov-kpis" id="ovKpis">\' +',
     "tests/test_investigation_shell_overview.py::"
     "test_one_screen_root_and_scroll_containers"),

    ("OV23 标签列缩回 96px（10 字类型名被截成省略号）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '".ov-bar-k{width:130px',
     '".ov-bar-k{width:96px',
     "tests/test_investigation_shell_overview.py::"
     "test_type_and_district_rows_are_readable_and_dense"),

    ("OV28 行高又挤回 18px（用户点名「行密度过密、看着吃力」）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "min-height:26px",
     "min-height:18px",
     "tests/test_investigation_shell_overview.py::"
     "test_type_and_district_rows_are_readable_and_dense"),

    ("OV24 类型构成又只列前 6 类（4 类塞进「其余」）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "          const TOP = 12;",
     "          const TOP = 6;",
     "tests/test_investigation_shell_overview.py::"
     "test_type_and_district_rows_are_readable_and_dense"),

    ("OV25 口径气泡改成悬停也不显示（图标成了摆设）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '".ov-info:hover::after,.ov-info:focus-visible::after{opacity:1;visibility:visible;',
     '".ov-info:hover::after,.ov-info:focus-visible::after{opacity:0;visibility:hidden;',
     "tests/test_investigation_shell_overview.py::"
     "test_bar_footnotes_moved_behind_info_icon"),

    ("OV26 类型卡图标 id 改名（口径回填找不到元素、静默失效）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     'ovInfo("ovTypeInfo"',
     'ovInfo("ovTypeInfoOld"',
     "tests/test_investigation_shell_overview.py::"
     "test_bar_footnotes_moved_behind_info_icon"),

    ("OV27 模块级 setOvTip 用回 `$`（ReferenceError，后半屏全停）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    const el = document.getElementById(id);",
     "    const el = $(id);",
     "tests/test_investigation_shell_overview.py::"
     "test_set_ov_tip_resolves_globally"),

    ("OV22 `ds` 缩回 KPI 块里（数据源卡 ReferenceError、停在骨架）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    const ds = dsRes.ok ? srcSummary(dsRes.data) : null;\n\n"
     "    // ── KPI 1/2：警情与破案（同一窗口；取不到 ⇒ 「—」并说原因）──────────\n"
     "    const kpiBox = $(\"ovKpis\");\n"
     "    if (kpiBox) {\n",
     "    // ── KPI 1/2：警情与破案（同一窗口；取不到 ⇒ 「—」并说原因）──────────\n"
     "    const kpiBox = $(\"ovKpis\");\n"
     "    if (kpiBox) {\n"
     "      const ds = dsRes.ok ? srcSummary(dsRes.data) : null;\n",
     "tests/test_investigation_shell_overview.py::"
     "test_datasource_summary_is_declared_in_function_scope"),
]
