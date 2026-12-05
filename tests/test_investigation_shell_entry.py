"""研判静态壳的**入口**：门户左栏「智能研判」+ 干净 URL `/investigation`。

背景（2026-11-28，用户拍板）：「不是说要平级嘛，我在对话页面，运行大屏、智能调度下方
不就好了吗」⇒ 壳不再是"要记住的 `/static/investigation-dist/`"，而是门户左栏里与
「全局大屏」「智能调度」同排、紧挨在调度下方的一颗图标。

这条链上有**三处静默失效**，三处都不报错、都表现为"页面不对"：

1. 页面壳没进 `_PUBLIC_EXACT` ⇒ 匿名/过期会话打开是 **401 JSON**，不是跳登录也不是白屏；
2. `_PAGES` 里没登记 `/investigation` ⇒ 干净 URL 404；
3. 🔴 壳里的资源写成**相对路径**（`framework/framework.css`）：在 `/static/investigation-dist/`
   下能解析对，在 `/investigation` 下会去找 `/framework/framework.css` ⇒ 404、整页无样式
   且控制台之外没有任何提示。**入口换 URL 时最容易漏的就是这条。**

⚠️ 不用变异装置的话这三条都是假绿 —— 文件末尾 `MUTATIONS` 逐条对应。

第 ⑤ 条是另一类风险：**包内容里残留编造的演示数据**。「重点人员与布控」页 2026-11-28
改成整页空态（仓里没有人员对象库），`data.js` 的 `persons` / `controlMeasures` 两键随之删除 ——
留着就是下一次"顺手接回来"的入口，而假姓名/假车牌是这个壳里最容易被当真的一种数据。
"""

from __future__ import annotations

import re
from pathlib import Path

SHELL_INDEX = Path("src/octoever/static/investigation-dist/index.html")
PORTAL_APP = Path("src/octoever/static/js/app.js")
FRAMEWORK_CSS = Path("src/octoever/static/investigation-dist/framework/framework.css")


# ── ① 匿名可达 ──────────────────────────────────────────────────

def test_investigation_page_is_public():
    """页面壳必须匿名可达（与 `/agent`、`/bigscreen` 同）。

    变异：从 `_PUBLIC_EXACT` 删掉 `"/investigation"` ⇒ 匿名 GET 变 401 ⇒ 变红。
    """
    from octoever.middleware.tenant import _PUBLIC_EXACT

    assert "/investigation" in _PUBLIC_EXACT


# ── ② 干净 URL 真的渲染得出来 ───────────────────────────────────

def test_investigation_url_renders_the_shell():
    """`GET /investigation` ⇒ 200 且是**这份壳**（不是 404、不是 500）。

    断言 200 而不是「非 401」：`_PAGES` 的处理函数直接读文件，文件名写错/文件没入库时
    这里抛 **500**，「非 401」会把这种最可能的故障形态放过去（同 `/agent` 那条用例的理由）。
    """
    from fastapi.testclient import TestClient

    from octoever.main import app

    r = TestClient(app).get("/investigation")
    assert r.status_code == 200, f"/investigation 返回 {r.status_code}"
    assert "data-live-pages" in r.text
    assert "智能研判" in r.text


# ── ③ 🔴 资源必须绝对路径（换 URL 时唯一的静默坑） ─────────────

def test_shell_assets_are_absolute_paths():
    """壳里每个 `<script src>` / `<link href>` 都必须以 `/` 开头。

    同一份文件挂在两个地址下（`/investigation` 与 `/static/investigation-dist/`），
    只有绝对路径两边都对。相对路径在干净 URL 下解析到站点根 ⇒ 全 404、无样式、无脚本，
    **零报错**。
    """
    html = SHELL_INDEX.read_text(encoding="utf-8")
    # 注释里会**提到** `href="#"`（那是写给人看的，不是真引用）：先摘掉注释块再扫，
    # 否则注释既能满足、也能违反这条判据（同 `docs/` 里那些"注释里带反引号"的坑）。
    html_wo_comments = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    refs = re.findall(r'(?:src|href)="([^"]+)"', html_wo_comments)
    assert refs, "壳里一个脚本/样式引用都没扫到 —— 判据的扫描器坏了"
    bad = [u for u in refs if not (u.startswith("/") or u.startswith("http") or u.startswith("#"))]
    assert not bad, f"研判壳里有相对资源路径（干净 URL 下会 404）：{bad}"


# ── ④ 门户左栏那颗图标：存在，且排在「智能调度」之后就位 ────────

def test_portal_nav_has_investigation_below_agent():
    """左栏里的 `/investigation` 必须**紧跟在** `/agent` 之后（用户拍的顺序）。

    顺序不是美观问题：它决定「平级」这件事在界面上成不成立 ——
    排到爬虫/提取下面就成了"另一个部门的入口"。
    """
    src = PORTAL_APP.read_text(encoding="utf-8")
    i = src.find("app.component('left-nav-bar'")
    assert i >= 0, "门户左栏组件不见了（改名了？判据要跟着改）"
    nav = src[i:src.find("</nav>`", i) + 5]
    a_agent = nav.find('href="/agent"')
    a_inv = nav.find('href="/investigation"')
    assert a_agent >= 0 and a_inv >= 0, "左栏缺 /agent 或 /investigation 入口"
    assert a_inv > a_agent, "「智能研判」没有排在「智能调度」之后"
    # 中间不许隔着别的模块（爬虫/提取/文档/知识库）：取「调度那个 </a> 之后」到
    # 「研判那个 <a 之前」的内容，摘掉注释后只许是空白。
    start = nav.find("</a>", a_agent) + len("</a>")
    end = nav.rfind("<a", 0, a_inv)
    assert start > 4 and end > start, "没定位到两个入口之间那段（标签写法变了？判据要跟着改）"
    between = re.sub(r"<!--.*?-->", "", nav[start:end], flags=re.S).strip()
    assert between == "", f"「调度」与「研判」之间夹了别的东西：{between!r}"


# ── ⑤ 包内容里不许残留「对象库缺失」那类编造数据 ────────────────

PACK_DIR = Path("src/octoever/static/investigation-dist/packs/police")


def _data_keys() -> list[str]:
    """`window.PACK.data = { … }` 的**顶层键**（缩进恰好两格的那一层）。"""
    src = (PACK_DIR / "data.js").read_text(encoding="utf-8")
    i = src.index("window.PACK.data")
    body = src[i:src.index("\n};", i)]
    return re.findall(r"^  ([A-Za-z_][\w]*):", body, flags=re.M)


def test_pack_has_no_fabricated_person_data():
    """`persons` / `controlMeasures` 两键必须**不存在**，视图里也不许再引用。

    为什么删而不是留着：这两键是唯一"名字和车牌都像真的"的演示数据，
    重点人员页已改成整页空态（无对象库）。只要键还在，下一次"页面上少点东西"
    就会有人把它接回来 —— 而界面上看不出这是编的。
    变异：往 `data.js` 里加回 `persons: []` ⇒ 变红（H1）。
    """
    keys = _data_keys()
    assert keys, "没扫到 data.js 的顶层键 —— 判据的扫描器坏了"
    assert "persons" not in keys and "controlMeasures" not in keys, (
        f"data.js 里又出现了没有对象库来源的编造键：{keys}"
    )
    views = (PACK_DIR / "views.js").read_text(encoding="utf-8")
    for ref in ("d.persons", "d.controlMeasures"):
        assert ref not in views, f"views.js 还在引用已删除的数据键 {ref}"


def test_persons_page_is_data_driven_skeleton():
    """重点人员页（批 1）：数据从 `/personnel` 读，骨架里⛔ 写死人名/车牌/风险分。

    变异：往 persons() 里塞一条假人员（王某/浙A）⇒ 变红（H2）。
    """
    views = (PACK_DIR / "views.js").read_text(encoding="utf-8")
    i = views.index("  persons(")
    body = views[i:views.index("\n  },", i)]
    for node_id in ("psnList", "psnDetail", "psnProfileBox",
                    "psnState", "psnCandList"):
        assert 'id="' + node_id + '"' in body, f"人员页骨架缺 #{node_id}"
    assert 'class="psn-tabs"' not in body, "人员页又把四个工作模式页签摆回来了"
    for banned in ("<table", 'type="checkbox"', "布控</button>",
                   "王某", "浙A", "风险分 87", "timeline"):
        assert banned not in body, f"人员页骨架混进了假数据/假交互 {banned!r}"
    live = (PACK_DIR / "live.js").read_text(encoding="utf-8")
    for needed in ("/api/v1/investigation/personnel",
                   "loadPersons", "data-pid", "重建人员索引",
                   "data-psn-watch", "risk_signals", "watch_status", "/watch",
                   "/api/v1/investigation/control/rules",
                   "/api/v1/investigation/control/hits",
                   "/api/v1/investigation/control/evaluate",
                   "data-psn-tab", "data-psn-hit-act",
                   "data-psn-hit-person", "psn-hit-cases",
                   "data-psn-hit-bulk", "data-psn-hit-select",
                   "data-psn-rule-signal", "data-psn-rule-save",
                   "data-psn-rule-min", "data-psn-rule-priority",
                   "psnRulePriority", "loadPlainIdentifiers",
                   "/identifiers/reveal", "psnPlainIdCard",
                   "psnPlainPhones", "data-psn-merge-source",
                   "data-psn-split-person", "psnCandList",
                   "psnOverrideList", "data-psn-override-del",
                   "data-psn-hit-note", "data-psn-rule-preview",
                   "/control/preview", "data-psn-rule-exclusive",
                   "data-psn-hit-assignee", "psnRefreshIndex",
                   "/personnel/refresh", "psnSync",
                   "loadPersonSyncState", "psnExportMasked",
                   "psnExportRaw", "personnelExport",
                   "data-psn-dismiss-source", "candidates/dismiss",
                   "data-rule-history", "psn-rule-history",
                   "data-psn-rule-rollback", "data-psn-rule-revision",
                   "/rules/", "/rollback", "control_hits", "psn-hit-row",
                   "watch_history",
                   "openClusterForCase", "data-psn-case-open",
                   "psnCaseHint", "pendingCid", "psnHitRule",
                   "psnHitQuery", "psnHitExport", "hits/export",
                   "controlHitsExport", "openGraphForPerson",
                   "pendingGraphQuery", "data-psn-graph",
                   "data-psn-hit-graph", "psnHitStats", "loadControlStats",
                   "paintControlStats", "psn-stat-tile", "control/stats",
                   "psnTimeline", "psn-timeline", "psn-avatar",
                   "psnVictimBlock", "data-psn-victim", "victim-watch",
                   "psnVictimHistory", "victim_watch_history",
                   "victim_follow_up_due", "victim-due",
                   "psnWatchTerm", "watch_valid_until", "watch_expired",
                   "watch-expired", "续控", "撤控",
                   "loadVictimAnalysis", "victim-analysis", "va-page",
                   "va-window", "va-brief", "va-repeat-rank",
                   "va-cell-suppressed", "suppression",
                   "can_detail", "va-repeat-readonly",
                   "method_profiles", "va-profile", "age_missing",
                   "vaRenderCharts", "vaMethodChart", "vaAgeChart",
                   "vaMatrixChart", "vaDistrictChart", "vaOccChart",
                   "vaTrendChart",
                   "vaScope", "data-va-scope", "&scope=",
                   "vaExport", "victim-analysis/export",
                   "data-va-person", "psnOpenPerson",
                   "psnRecent", "psnQ1", "psnQ2", "recent_days",
                   "psnRecentMatch",
                   "psnHit", "hit_open_count", "hit_statuses",
                   "data-psn-rejudge", "rejudgePerson", "/rejudge",
                   "psnRejudgeBatch", "rejudgeBatch", "rejudge-batch",
                   "psnSnapshotCenters", "snapshotCenters", "snapshot-centers",
                   "psn-detail-duo", "psn-row-avatar", "psn-row-main",
                   "psn-row-sub", "人员动态", "psnListingBlock",
                   "Q1 串并价值", "Q3 可管控性", "暂不具备条件",
                   "psn-radar", "四问列管判定坐标系"):
        assert needed in live, f"人员页没有接真数据：缺 {needed!r}"


def test_person_filters_sit_in_the_list_header_without_search_box():
    """人员页不再放独立搜索框；角色/状态药丸和「更多」在左卡内。"""
    views = (PACK_DIR / "views.js").read_text(encoding="utf-8")
    body = views.split("  persons(", 1)[1].split("\n  },", 1)[0]
    people = body.split('data-psn-pane="people"', 1)[1].split(
        'data-psn-pane="merge"', 1)[0]
    assert 'id="psnSearch"' in people, "参考稿要求人员清单有检索框"
    assert 'id="psnDs"' not in body, "人员页又出现了数据源选择"
    assert 'id="psnRefreshIndex"' in people, "维护动作没有收进「更多」"
    assert 'class="psn-left-fixed"' in people, "筛选没有进左卡固定区"
    for node_id in ("psnRole", "psnState", "psnRisk", "psnMoreRisk"):
        assert 'id="' + node_id + '"' in people, f"筛选控件 #{node_id} 不在左卡内"
    assert 'class="psn-pills"' in people, "筛选项没有改用药丸"
    assert 'class="psn-pill on"' in people
    assert 'class="psn-filter-rows"' in people, "角色/状态没有分成两行"
    assert ">状态<" in people and ">已列管<" in people
    assert ">待确认<" in people
    assert 'id="psnRefresh"' not in body, "药丸筛选是即时生效，不需要再加筛选按钮"
    assert 'data-value="suspended"' in people, "状态缺「挂起」筛选"
    assert 'data-value="conditional"' in people, (
        "conditional 挂起名单没有独立筛选入口")
    live = (PACK_DIR / "live.js").read_text(encoding="utf-8")
    assert 'data-psn-watch="suspended"' in live, "详情缺「挂起观察」动作"
    assert 'suspended: "挂起"' in live
    assert 'data-psn-profile-close="1"' in live, "数据体检没有关闭按钮"
    assert 'profileBox.innerHTML = ""' in live, "关闭按钮没有清掉体检面板"
    css = FRAMEWORK_CSS.read_text(encoding="utf-8")
    assert ".psn-prof-close{flex:none;width:18px;height:18px" in css, (
        "关闭按钮不是右上角小尺寸")
    assert 'getElementById("psnSearch")' in live, "live.js 没有接检索框"
    assert 'psnFilterValue("psnRole")' in live
    assert 'psnFilterValue("psnState")' in live
    assert "psnMatchState" in live, "状态筛选没有前端兜底"
    assert 'psnFilterValue("psnRisk")' in live
    assert 'box.querySelectorAll("[data-value]")' in live, "药丸点击没有更新选中态"
    assert 'details.psn-maint[open]' in live, "「更多」没有外部点击收起"
    assert 'removeAttribute("open")' in live
    assert 'e.key !== "Escape"' in live, "Esc 没有收起「更多」"
    css = FRAMEWORK_CSS.read_text(encoding="utf-8")
    assert ".psn-list-filters .psn-maint-body{position:absolute" in css
    assert ".psn-list-filters .psn-maint[open]>summary" in css


def test_person_page_is_a_two_column_workbench():
    """人员屏去掉页头横幅与全宽 KPI：左数据卡+列表，右一人一档。"""
    views = (PACK_DIR / "views.js").read_text(encoding="utf-8")
    body = views.split("  persons(", 1)[1].split("\n  },", 1)[0]
    people = body.split('data-psn-pane="people"', 1)[1].split(
        'data-psn-pane="merge"', 1)[0]
    right = body.split('class="psn-right"', 1)[1]
    for node_id in ("psnKpiTotal", "psnKpiWatch", "psnKpiCand", "psnKpiCond",
                    "psnList", "psnProfileBox"):
        assert 'id="' + node_id + '"' in people, f"左栏缺 #{node_id}"
    assert 'class="card psn-left-card"' in people, "左栏不是一个完整白卡"
    assert "<h3>人员清单</h3>" in people, "左卡没有标题"
    assert 'class="psn-left-fixed"' in people and 'class="psn-left-scroll"' in people, (
        "统计/筛选与列表没有分成固定区 + 滚动区")
    assert 'id="psnDetail"' in right, "右侧不是一人一档"
    assert 'class="psn-hero"' not in body, "页头大横幅又回来了"
    assert 'id="psnMeta"' in body, "人员卡缺少口径提示行"
    assert 'class="psn-list-note"' in body
    assert 'id="psnSync"' not in body, "人员页又出现索引状态文字"
    for mode in ("merge", "rules", "hits"):
        assert 'data-psn-pane="' + mode + '"' in body, f"人员页缺子视图 {mode}"

    live = (PACK_DIR / "live.js").read_text(encoding="utf-8")
    assert "if (!psnState.selected && psnState.items.length)" in live, (
        "右栏没有默认打开第一个人")
    assert "loadPersonDetail(psnState.items[0].id)" in live, (
        "详情默认打开第一人")

    css = FRAMEWORK_CSS.read_text(encoding="utf-8")
    page = css.split(".psn-page{", 1)[1].split("}", 1)[0]
    assert "grid-template-columns:459px minmax(0,1fr)" in page, (
        "左栏宽度没有对齐串并处置台账")
    assert "height:calc(100vh - 30px)" in page, "两栏没有吃满一屏高"
    assert "grid-template-rows:minmax(0,1fr)" in page, "页签删掉后仍留着空行"
    assert ".psn-right{grid-column:2;grid-row:1;display:flex;" in css
    assert ".psn-kpis-left{display:grid;grid-template-columns:repeat(4" in css, (
        "四张数据卡没有强制一行分布")
    kpi = css.split(".psn-kpis-left .psn-kpi{", 1)[1].split("}", 1)[0]
    assert "padding:9px 11px" in kpi, "数据卡尺寸没有和重复警情对齐"
    kpi_b = css.split(".psn-kpis-left .psn-kpi b{", 1)[1].split("}", 1)[0]
    assert "font-size:21px" in kpi_b
    right_css = css.split(".psn-right>.card>.card-bd{", 1)[1].split("}", 1)[0]
    assert "overflow:auto" in right_css, "右侧档案没有内部滚动（整页会下滑）"


def test_personnel_modes_are_moved_into_settings():
    """四个工作模式不再挂在人员页顶栏：设置窗「人员布控」是唯一入口。"""
    fw_path = Path("src/octoever/static/investigation-dist/framework/framework.js")
    fw = fw_path.read_text(encoding="utf-8")
    assert 'id="setTabPersonnel"' in fw
    assert 'data-settab="personnel"' in fw
    assert 'id="setPanePersonnel"' in fw
    for mode in ("merge", "rules", "hits"):
        assert 'data-personnel-mode="' + mode + '"' in fw, f"设置缺入口 {mode}"
    assert "FW.openPersonnelMode(pMode.dataset.personnelMode)" in fw

    live = (PACK_DIR / "live.js").read_text(encoding="utf-8")
    assert "FW.openPersonnelMode = function" in live
    assert "psnState.pendingMode" in live
    views = (PACK_DIR / "views.js").read_text(encoding="utf-8")
    body = views.split("  persons(", 1)[1].split("\n  },", 1)[0]
    assert body.count('data-psn-back="1"') == 3, "三个子视图都要能返回人员列表"


def test_person_rows_keep_one_height_and_two_sided_layout():
    """列表行必须等高，且左右信息位置固定：左侧身份，右侧标签 + 日期。

    🔴 标签数量一多就换行 ⇒ 每行高度不同，列表读起来像参差不齐的碎片。
    """
    css = FRAMEWORK_CSS.read_text(encoding="utf-8")
    row = css.split(".psn-row{", 1)[1].split("}", 1)[0]
    assert "height:64px" in row, "人员行没有固定高度"
    assert "grid-template-columns:22px 32px minmax(0,1fr)" in row, (
        "序号 / 头像 / 身份 的列宽没有固定")
    assert "overflow:hidden" in row
    sub = css.split(".psn-row-sub{", 1)[1].split("}", 1)[0]
    assert "flex-wrap:nowrap" in sub, "第二行换行会把行撑高"
    tags = css.split(".psn-row-tags{", 1)[1].split("}", 1)[0]
    assert "flex-wrap:nowrap" in tags, "标签换行会把行撑高"

    live = (PACK_DIR / "live.js").read_text(encoding="utf-8")
    assert "tags.slice(0, 2)" in live, "列表行没有限制标签数量"
    assert "PSN_TAG_TONES" in live, "标签没有做多色区分"
    assert "psnTag(\"+\" + (tags.length - shownTags.length), \"tone-n\")" in live


def test_person_row_selected_state_is_visible():
    """人员列表选中行必须明显高于未选中行：左侧强调条 + 渐变底 + 头像反色。"""
    css = FRAMEWORK_CSS.read_text(encoding="utf-8")
    block = css.split(".psn-row.on{", 1)[1].split("}", 1)[0]
    assert "inset 4px 0 0 var(--accent)" in block, "选中行没有左侧强调条"
    assert "linear-gradient(90deg,var(--accent-soft),var(--panel)" in block, (
        "选中行背景与普通行几乎一样（用户看不出当前选的是谁）")
    avatar = css.split(".psn-row.on .psn-row-avatar{", 1)[1].split("}", 1)[0]
    assert "background:var(--accent)" in avatar
    assert "color:var(--on-accent)" in avatar


MUTATIONS = [
    ("S1 研判页面壳没登记公开路径（匿名打开是 401 JSON）",
     "src/octoever/middleware/tenant.py",
     '    "/investigation",\n',
     "",
     "tests/test_investigation_shell_entry.py::test_investigation_page_is_public"),

    ("S2 干净 URL 没登记（/investigation 404）",
     "src/octoever/main.py",
     '        ("/investigation", "investigation-dist/index.html"),\n',
     "",
     "tests/test_investigation_shell_entry.py::test_investigation_url_renders_the_shell"),

    ("S3 资源退回相对路径（干净 URL 下整页无样式、零报错）",
     "src/octoever/static/investigation-dist/index.html",
     'href="/static/investigation-dist/framework/framework.css"',
     'href="framework/framework.css"',
     "tests/test_investigation_shell_entry.py::test_shell_assets_are_absolute_paths"),

    ("S4 左栏入口指回旧地址（拿不到干净 URL，又回到「要记住的路径」）",
     "src/octoever/static/js/app.js",
     'href="/investigation"',
     'href="/static/investigation-dist/"',
     "tests/test_investigation_shell_entry.py::test_portal_nav_has_investigation_below_agent"),

    ("H1 编造的人员数据键接回 data.js（页面下次就会把它当真数据）",
     "src/octoever/static/investigation-dist/packs/police/data.js",
     "\n  reports: [",
     "\n  persons: [],\n\n  reports: [",
     "tests/test_investigation_shell_entry.py::test_pack_has_no_fabricated_person_data"),

    ("H2 重点人员页退回一张假人员表（名字/车牌全像真的）",
     "src/octoever/static/investigation-dist/packs/police/views.js",
     '<div class="psn-page">',
     '<div class="psn-page"><div>王某 · 浙A·8K22</div>',
     "tests/test_investigation_shell_entry.py::test_persons_page_is_data_driven_skeleton"),
]
