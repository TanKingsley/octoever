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


def test_persons_page_is_a_whole_page_empty_state():
    """「重点人员与布控」整页空态：**不许**有可点击的假表单（表格 / 复选框 / 布控按钮）。

    变异：把 persons() 里任一 `<table …>` 加回去 ⇒ 变红（H2）。
    """
    views = (PACK_DIR / "views.js").read_text(encoding="utf-8")
    i = views.index("  persons(")
    body = views[i:views.index("\n  },", i)]
    assert "没有数据来源" in body, "空态正文不见了（换成别的说法可以，但要写清没有来源）"
    for banned in ("<table", 'type="checkbox"', "布控</button>", "timeline"):
        assert banned not in body, f"整页空态里混进了假交互 {banned!r}"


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
     '<div class="empty" style="padding:28px 20px">',
     '<table class="tbl"><tbody><tr><td>王某</td></tr></tbody></table><div class="empty" style="padding:28px 20px">',
     "tests/test_investigation_shell_entry.py::test_persons_page_is_a_whole_page_empty_state"),
]
