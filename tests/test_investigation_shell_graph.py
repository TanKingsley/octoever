"""研判壳「研判图谱」页（2026-11-28，从智能调度搬进来的第 3 页，也是最大的一页）。

## 为什么钉这几条

1. **三处接线**（nav / views / LOADERS）少一处都静默 —— 同驾驶舱/自动研判。
   外加画布**必须在换页时释放**：ECharts 会抱着已经脱离文档的 DOM 继续画。
2. **种子要剥一次类型前缀**。图上节点 id 是归一化过的（`suspect:1`），原样回填
   种子，服务端再归一一次 ⇒ `suspect:suspect:1`，起点静默不存在（跑出空图也不报错）。
3. **`evaluated===false` 是「没判」**，⛔ 说成「0 个疑似同一实体」（把「没查」读成「干净」）。
4. **流断了但没收到 `done`** ⇒ 结果不完整，⛔ 当成功。
5. **换图必清**：路径/时间窗/聚焦都是上一张图的东西，留着会静默高亮或变暗错的点。
6. **路径无向、只在本图内**：「图上找不到」≠「数据库里没有」。
7. **时间窗只统计已画出的边**（大图默认只画 120 点），⛔ 让计数读成全量。
8. **查找只做高亮、⛔ 过滤**：图里少一块没有解释。
9. **存图不要透明底**：贴进白文档就是一片黑。
"""

from __future__ import annotations

import re
from pathlib import Path

SHELL = Path("src/octoever/static/investigation-dist")
LIVE = SHELL / "packs/police/live.js"
VIEWS = SHELL / "packs/police/views.js"
MANIFEST = SHELL / "packs/police/manifest.js"
INDEX = SHELL / "index.html"


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _nav_ids() -> list[str]:
    block = _src(MANIFEST).split("nav: [", 1)[1].split("]", 1)[0]
    return re.findall(r'id:\s*"([a-z_]+)"', block)


def _page_ids() -> list[str]:
    block = _src(VIEWS).split("window.PACK.pages = {", 1)[1].split(
        "window.PACK.afterRender", 1)[0]
    return re.findall(r"^  ([a-z_]+)\(", block, re.M)


def _loader_ids() -> list[str]:
    block = _src(LIVE).split("const LOADERS = {", 1)[1].split("};", 1)[0]
    return re.findall(r"([a-z_]+):\s*load", block)


def _gp() -> str:
    """只取图谱页那一段（同文件里还有工作台，字符串会撞）。"""
    return _src(LIVE).split("async function loadGraphPage(container)", 1)[1].split(
        "// ── 页切换：只接管已接真数据的页", 1)[0]


def test_graph_page_is_wired_in_all_three_places():
    assert "graph" in _nav_ids(), "导航里没有研判图谱"
    assert "graph" in _page_ids(), (
        "`views.js` 没有 graph 页 —— `FW.switch` 会静默回首页")
    assert "graph" in _loader_ids(), (
        "`LOADERS` 没有 graph —— 点进去只会停在「正在载入…」")
    assert "graph" in _src(INDEX).split("data-live-pages=", 1)[1][:140]


def test_switch_disposes_the_graph_canvas():
    """换页不释放 ⇒ ECharts 抱着脱离文档的 DOM 继续画，同时旧请求还在跑。"""
    src = _src(LIVE)
    wrapper = src.split("FW.switch = function (name) {", 1)[1].split("};", 1)[0]
    assert "disposeGp();" in wrapper, "换页没有释放图谱页的画布与在途请求"


def test_page_skeleton_has_no_demo_nodes():
    page = _src(VIEWS).split("graph() {", 1)[1].split("},", 1)[0]
    assert "正在载入" in page
    assert not re.search(r"\d", page), "骨架页里出现了数字（会被当成真实节点读）"
    assert "suspect" not in page and "phone" not in page, "骨架页里出现了实体名"


def test_seed_from_node_strips_one_type_prefix():
    """`suspect:1` 原样回填 ⇒ 服务端再归一 ⇒ `suspect:suspect:1`（起点静默不存在）。"""
    src = _gp()
    assert 'const prefix = (f.type || "") + ":";' in src
    assert "f.id.startsWith(prefix) ? f.id.slice(prefix.length) : f.id" in src, (
        "回填种子没有剥一次类型前缀")
    assert "不能当起点（种子要「类型 + 值」两条）" in src


def test_merges_not_evaluated_is_not_zero_candidates():
    src = _gp()
    assert "gs.mergeEvaluated = mg.evaluated !== false;" in src
    assert "这是「没判」，不是「没有疑似同一实体」" in src


def test_stream_without_done_frame_is_not_success():
    src = _gp()
    assert 'if (!doneEvent && gs.mode === "running") {' in src
    assert "没有收到结束帧" in src and "别当成功" in src
    assert "你点了停止 —— 图与结论都不完整" in src


def test_new_run_clears_path_time_and_focus():
    """上一张图的路径/时间窗/聚焦留到新图上 ⇒ 静默高亮或变暗错的点。"""
    src = _gp()
    reset = src.split("function resetRunState() {", 1)[1].split("\n    }", 1)[0]
    for key in ("gs.pathPicks = [];", "gs.timeMode = false;", "gs.focus = null;",
                "gs.selected = 0;", "gs.activeLabels = [];"):
        assert key in reset, "resetRunState 漏了 %s（上一张图的残留会跟着新图）" % key


def test_path_is_undirected_and_scoped_to_this_graph():
    src = _gp()
    assert "adj.get(t).push(s);" in src, "路径只沿着边的方向找 —— 关系方向不决定能不能连起来"
    assert "路径**无向**" in src
    assert "找不到 ≠ 数据库里没有" in src
    assert "端点不在图里" in src


def test_time_window_counts_only_drawn_edges():
    src = _gp()
    assert "只统计已画出的边" in src, "时间窗计数没写明只覆盖已画出的边"
    assert "start" not in src.split("function timeWindow()", 1)[1].split("\n    }", 1)[0], (
        "时间窗在页面里自己重算了边区间 —— 那是 buildGraphOption 的口径")


def test_find_highlights_but_never_filters():
    src = _gp()
    assert "图里一个点都没少" in src
    find = src.split("function doFind() {", 1)[1].split("\n    }", 1)[0]
    assert "downplay" in find and "highlight" in find


def test_png_is_not_transparent():
    src = _gp()
    assert "backgroundColor: pageBg()," in src, "存图用了透明底（深色主题贴进白文档就是一片黑）"
    assert "getDataURL" in src


def test_edge_labels_follow_the_line_when_dragged():
    """拖拽/缩放时「边上的关系文字不动、线在动」= 边标签还归 LabelManager 管。

    只要 series 有 `labelLayout`（节点 hideOverlap 要它），管理器就把所有带字的元素
    按**全局坐标**摆；节点标签每帧按 position 重算，边标签没有 position ⇒ 字留在原地。
    修法 = 逐个 `disableLabelLayout`，再 merge 渲染一帧（⛔ notMerge：力导向会重排）。
    🔴 两条画图路径（工作台 / 图谱页）都要做 —— 只改一条 ⇒ 另一条页面上照样偏。
    """
    src = _src(LIVE)
    assert "function unmanageEdgeLabels(inst) {" in src
    assert "t.disableLabelLayout = true;" in src
    for chart in ("wbChart", "gpChart"):
        assert "unmanageEdgeLabels(" + chart + ")" in src, (
            "%s 那条画图路径没有摘边标签 ⇒ 拖拽时关系文字不跟线" % chart)
    # 摘完必须再渲染一帧，且是 merge
    assert "series: [{ zoom: z }]" in src


def test_every_queried_id_exists_in_the_page_html():
    """`q("#x")` 拿不到元素 ⇒ 后面 `.addEventListener` 直接抛（或绑不上），
    而页面照样渲染出来。⇒ 查询的 id 必须在页面自己的 HTML 里声明过。"""
    src = _gp()
    # 双引号串里写成 \"id=\"x\"\" ⇒ 允许一个反斜杠
    declared = set(re.findall(r'id=\\?"([A-Za-z_][\w-]*)\\?"', src))
    queried = set(re.findall(r'q\("#([\w-]+)"\)', src))
    missing = sorted(queried - declared)
    assert not missing, "页面查询了没声明的 id（拿到 null ⇒ 绑定静默失败）：%s" % missing


def test_handles_every_event_the_runner_emits():
    """事件名以 `entity_graph/runner.py` 为准：改名不报错，只是**屏上什么都不动**。"""
    src = _gp()
    for name in ("query_started", "step_started", "step_sql", "step_verdict",
                 "step_result", "graph_delta", "done"):
        assert '"%s"' % name in src, "图谱页没有处理 %s 事件" % name



def test_finance_panel_only_three_kinds_and_never_fills_zero():
    """资金链只认「转账 / 消费 / 退款」三类边，且**缺金额不许补 0**。

    0 元与「不知道金额」在证据链上相反：补 0 会让人读出「这笔没转钱」，
    而真相可能是「这条边没带金额」。⇒ 无金额的边单列计数、不参与求和。
    """
    src = _gp()
    assert 'const FLOW_KINDS = { transfers: "转账", pays: "消费", refund: "退款" };' in src
    assert 'if (!st || st.unit !== "元") return null;' in src, (
        "金额只认单位是「元」的 strength；其它单位（次/天）不是钱")
    assert '⛔ 不补 0：0 元与「不知道金额」' in src, "页面没有写明无金额不补 0"
    assert "无金额 \" + (flow.length - money.length) + \" 条（不参与求和）" in src


def test_finance_total_is_per_pair_not_per_row():
    src = _gp()
    assert "金额 = 同一对「来源 → 去向」的累计（⛔ 不是单笔）" in src


def test_cluster_decision_read_failure_is_not_pending():
    """处置记录读不到 ⇒ 每行显示「处置读取失败」，⛔ 不能显示「待确认」。"""
    src = _gp()
    assert "gs.clusterDecOk = false;" in src
    assert "不把未知画成「待确认」" in src
    assert "!gs.clusterDecOk" in src, "渲染时没有看读取成功与否 ⇒ 读失败也画成待确认"


def test_cluster_clear_removes_the_row():
    """「转待核」= **删行**（后端不写 pending 行），本地也要删掉，别留假状态。"""
    src = _gp()
    assert "/api/v1/investigation/clusters/decisions/" in src and '"DELETE"' in src
    assert "delete gs.clusterDecisions[cid];" in src

MUTATIONS = [
    ("G1 导航加了研判图谱、页面没加（点进去静默回首页）",
     "src/octoever/static/investigation-dist/packs/police/views.js",
     "  graph() {\n    return '<div class=\"empty\">研判图谱：正在载入…</div>';\n  },\n",
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_graph_page_is_wired_in_all_three_places"),

    ("G2 换页不释放画布（ECharts 抱着脱离文档的 DOM 继续画）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    disposeChart();\n    disposeGp();   // 图谱页的画布与在途请求也是「这次页面」的\n",
     "    disposeChart();\n",
     "tests/test_investigation_shell_graph.py::"
     "test_switch_disposes_the_graph_canvas"),

    ("G3 回填种子不剥类型前缀（起点静默不存在）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "const raw = f.id.startsWith(prefix) ? f.id.slice(prefix.length) : f.id;",
     "const raw = f.id;",
     "tests/test_investigation_shell_graph.py::"
     "test_seed_from_node_strips_one_type_prefix"),

    ("G4 「没判」画成「0 个候选」",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "gs.mergeEvaluated = mg.evaluated !== false;",
     "gs.mergeEvaluated = true;",
     "tests/test_investigation_shell_graph.py::"
     "test_merges_not_evaluated_is_not_zero_candidates"),

    ("G5 流断了没收到 done 也当成功",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     'if (!doneEvent && gs.mode === "running") {',
     "if (false) {",
     "tests/test_investigation_shell_graph.py::"
     "test_stream_without_done_frame_is_not_success"),

    ("G6 换图不清路径（旧路径画在新图上）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "      gs.pathPicks = [];\n      gs.timeMode = false;",
     "      gs.timeMode = false;",
     "tests/test_investigation_shell_graph.py::"
     "test_new_run_clears_path_time_and_focus"),

    ("G7 路径只沿边的方向找（无向关系被当成有向）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        adj.get(t).push(s);            // 路径**无向**：关系方向不决定能不能连起来\n",
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_path_is_undirected_and_scoped_to_this_graph"),

    ("G9 边标签仍归 LabelManager 管（拖拽时关系文字不跟线）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        t.disableLabelLayout = true;",
     "        t.disableLabelLayout = false;",
     "tests/test_investigation_shell_graph.py::"
     "test_edge_labels_follow_the_line_when_dragged"),

    ("G10 缺金额的边按 0 元算（0 元与「不知道金额」相反）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     'if (!st || st.unit !== "元") return null;',
     'if (!st || st.unit !== "元") return 0;',
     "tests/test_investigation_shell_graph.py::"
     "test_finance_panel_only_three_kinds_and_never_fills_zero"),

    ("G11 处置读取失败也画成「待确认」（把未知说成未判）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        gs.clusterDecOk = false;",
     "        gs.clusterDecOk = true;",
     "tests/test_investigation_shell_graph.py::"
     "test_cluster_decision_read_failure_is_not_pending"),

    ("G12 转待核只改状态不删行（界面上留着已处置）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        delete gs.clusterDecisions[cid];",
     "",
     "tests/test_investigation_shell_graph.py::test_cluster_clear_removes_the_row"),

    ("G8 存图用透明底（深色主题贴进白文档就是一片黑）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "backgroundColor: pageBg(),",
     'backgroundColor: "transparent",',
     "tests/test_investigation_shell_graph.py::test_png_is_not_transparent"),
]
