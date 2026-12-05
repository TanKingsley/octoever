"""研判壳「研判图谱」页（2026-11-28，从智能调度搬进来的第 3 页，也是最大的一页）。

## 为什么钉这几条

1. **三处接线**（nav / views / LOADERS）少一处都静默 —— 同驾驶舱/自动研判。
   外加画布**必须在换页时释放**：ECharts 会抱着已经脱离文档的 DOM 继续画。
2. **种子要剥一次类型前缀**。图上节点 id 是归一化过的（`suspect:1`），原样回填
   种子，服务端再归一一次 ⇒ `suspect:suspect:1`，起点静默不存在（跑出空图也不报错）。
3. **`evaluated===false` 是「没判」**，⛔ 说成「0 个疑似同一实体」（把「没查」读成「干净」）。
4. **流断了但没收到 `done`** ⇒ 结果不完整，⛔ 当成功。
5. **换图必清**：路径/时间范围/聚焦都是上一张图的东西，留着会静默高亮或变暗错的点。
6. **路径无向、只在本图内**：「图上找不到」≠「数据库里没有」。
7. **时间范围是提问条件**（进提示词约束 SQL），画完只按它把窗外边变暗；
   计数只统计已画出的边（大图默认只画 120 点），⛔ 让计数读成全量。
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
    """上一张图的路径/时间范围/聚焦留到新图上 ⇒ 静默高亮或变暗错的点。"""
    src = _gp()
    reset = src.split("function resetRunState() {", 1)[1].split("\n    }", 1)[0]
    for key in ("gs.pathPicks = [];", "gs.timeFrom = \"\";", "gs.timeTo = \"\";",
                "gs.focus = null;", "gs.selected = 0;", "gs.activeLabels = [];"):
        assert key in reset, "resetRunState 漏了 %s（上一张图的残留会跟着新图）" % key


def test_path_is_undirected_and_scoped_to_this_graph():
    src = _gp()
    assert "adj.get(t).push(s);" in src, "路径只沿着边的方向找 —— 关系方向不决定能不能连起来"
    assert "路径**无向**" in src
    assert "找不到 ≠ 数据库里没有" in src
    assert "端点不在图里" in src


def test_time_range_is_chosen_when_asking_not_after_the_run():
    """时间范围是**提问条件**：进提示词约束 SQL；画完只按它把窗外边变暗。

    用户 2026-11-29：「不应该是询问的时候选上时间段嘛，而不是生成了之后去筛选，
    这也不会有结果啊」⇒ 图工具条里不再有「时间窗」开关；起止日期放进高级选项，
    请求带 `time_from/time_to`；图上变暗范围只认 `query_started` 回显。
    """
    src = _gp()
    i_work = src.index('id="gpWork"')
    assert src.index('id="gpTimeFrom"') < i_work, (
        "起始日期跑到图的工作区里了 —— 又变成画完再筛")
    assert src.index('id="gpTimeTo"') < i_work, (
        "截止日期跑到图的工作区里了 —— 又变成画完再筛")
    # 提交时真的发出去（空 ⇒ null，服务端空串 = 不限）
    assert "time_from: timeFrom || null," in src
    assert "time_to: timeTo || null," in src
    # 图上高亮只认回显，⛔ 不回读输入框：框里改了没重跑，旧图不该按新框变暗
    win = src.split("function timeWindow()", 1)[1].split("\n    }", 1)[0]
    assert "gs.timeFrom" in win and "gs.timeTo" in win
    assert 'q("#gpTimeFrom")' not in win and 'q("#gpTimeTo")' not in win
    assert 'id="gpTime"' not in src, "「画完再筛」的时间窗开关又回来了"
    # 变暗范围来自服务端回显（真正生效的那份），不是输入框
    assert 'gs.timeFrom = String(d.time_from || "");' in src
    # 起止颠倒早失败（不发模型请求）
    assert "起始日期晚于截止日期" in src
    # 变暗计数只覆盖已画出的边（大图默认只画 120 点）
    assert "只统计已画出的边" in src
    assert "start" not in win, (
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
    ⚠️ 2026-11-29 起只剩图谱页一条画图路径（工作台并入后删除），但修法本身不能丢。
    """
    src = _src(LIVE)
    assert "function unmanageEdgeLabels(inst) {" in src
    assert "t.disableLabelLayout = true;" in src
    assert "unmanageEdgeLabels(gpChart)" in src, (
        "图谱页那条画图路径没有摘边标签 ⇒ 拖拽时关系文字不跟线")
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

def test_workbench_is_merged_into_graph_not_a_second_entry():
    """2026-11-29 用户判定「研判图谱和研判工作台没啥区别」⇒ 合并成一屏。

    两者原本调同一个 `/entity-graph/query`、产出同一份步骤/图/结论；合并后：
    默认「一句话 + 开始研判」，参数折进「高级选项」，导航里不再有工作台。
    判据：导航 / 页面 / LOADERS 三处都不能再出现 workbench —— 少删一处就会
    多出一个重复入口，而页面照样能打开（不报错）。
    """
    assert "workbench" not in _nav_ids(), "导航里还有「研判工作台」"
    assert "workbench" not in _page_ids(), "views.js 里还有 workbench 页"
    assert "workbench" not in _loader_ids(), "LOADERS 里还有 workbench"
    assert "#workbench" not in _src(VIEWS), "还有指向工作台的交叉链接"


def test_advanced_params_are_collapsed_and_reopen_on_seed_fill():
    """默认形态 = 一句话 + 开始研判；起始实体/跳数/步数收进输入框右侧的「高级选项」。

    2026-11-29 用户：「高级选项还是放在输入框右侧吧，这个选项的表单也要好好优化美化下」
    ⇒ 输入行 = 左输入框 + 右操作列（高级选项 / 开始研判）；面板默认 `hidden`；
    表单按「起始实体 / 跳数 / 步数」分组重排。
    2026-11-29 用户又提：「点击高级选项，表单是在输入框下方展示的，我想说能不能在右侧展示，
    就输入框右侧」⇒ 面板挂进 `.gp-askrow`（输入框 | 操作列 | 面板），展开时在**右侧**，
    ⛔ 不再顶到下方把图挤走；窄屏（≤1180）整块换行。
    从图上「当起点」回填后必须展开，否则用户看不见刚填的值、以为没生效。
    """
    src = _gp()
    assert "'<div class=\"gp-askline\">' +" in src, "输入框与高级选项没有排成同一行"
    assert 'class="btn sm gp-advbtn" id="gpAdvBtn"' in src, "输入框右侧没有「高级选项」按钮"
    assert '<div class="gp-advpanel" id="gpAdv" hidden>' in src, (
        "高级选项面板没有默认收起 —— 又变成长表单")
    assert "function setAdvOpen(open)" in src, "面板没有统一的开关函数"
    assert "setAdvOpen(true);" in src, "当起点回填后没有展开面板"
    assert '<details class="gp-adv"' not in src, "高级选项又退回 `<details>` 独立块"
    i_q = src.index('id="gpQ"')
    i_btn = src.index('id="gpAdvBtn"')
    assert i_q < i_btn, "「高级选项」按钮没有排在输入框右侧"
    # 2026-11-29 用户：「表单在输入框下方展示…能不能在右侧展示」。面板必须挂进
    # `.gp-askrow`（一行三块：输入框 | 操作列 | 面板）—— 单独排在行下就是旧形态。
    assert "'<div class=\"gp-askrow\">' +" in src, "输入行没有包一层横向容器"
    css = _src(LIVE)   # 样式表在 `ensureGpStyle()`，在 `loadGraphPage` 外面
    assert ".gp-askrow{display:flex;gap:12px;align-items:stretch}" in css, (
        "`.gp-askrow` 不是横向排布 —— 面板会落回输入框下方")
    # 2026-11-29 用户：「增加起始实体…整体高度会变高，但是输入框高度不变我觉得视觉体验不好」
    # ⇒ 行内三块必须一起拉高（stretch），⛔ 右侧面板一列高、左边输入框一块矮。
    assert ".gp-askline{display:flex;gap:10px;align-items:stretch}" in css, (
        "输入行内部不是 stretch —— 输入框不会跟着面板长高")
    assert ".gp-advpanel{flex:0 0 400px" in css, (
        "面板没有固定右栏宽度 —— 展开时会把输入框压没")
    i_row = src.index('<div class="gp-askrow">')
    i_adv = src.index('<div class="gp-advpanel" id="gpAdv" hidden>')
    i_rowend = src.index('<div class="gp-note" id="gpNote">')
    assert i_row < i_adv < i_rowend, (
        "面板不在 `.gp-askrow` 内 —— 又回到输入框下方展开")
    assert i_adv < src.index("/* ← .gp-askrow */") < i_rowend, (
        "`.gp-askrow` 的闭合在面板之前 —— DOM 套错了")
    for frag in (
        'class="gp-advhead"',
        'class="gp-advsec gp-advgrid"',
        'class="gp-field"',
        'class="btn sm gp-addseed" id="gpAddSeed"',
        'class="btn sm gp-seedrm"',
    ):
        assert frag in src, "高级选项表单没有分组重排（缺 " + frag + "）"
    # 2026-11-29：「跳数 / 步数」名字看不懂；且默认值不显示，用户不知道实际用多少。
    assert "<span>关系层数</span>" in src, "「跳数」没有改成可读的名字"
    assert "<span>最多查询次数</span>" in src, "「步数」没有改成可读的名字"
    live = _src(LIVE)   # 预算默认值在 `loadPackIdentity` 里回填，不在图谱 loader 内
    assert "const b = out && out.budgets;" in live, (
        "表单没有读服务端下发的预算默认值（/pack 的 budgets）")
    assert 'el.placeholder = "默认 " + v;' in live, "默认值没有回填到输入框"
    assert 'el.title = "不填就用平台默认 " + v + "（上限 " + max + "）";' in live, (
        "上限没有写进悬浮提示")
    # 2026-11-29 用户：「随意输入超过默认值的…能不能超过自动改为默认值呢」⇒ 改成上限。
    # 服务端会夹到上限，但框里还留着 99 ⇒ 显示值与执行值分叉。
    assert "function clampBudgetField(el, silent)" in src, "两个预算没有超限自动改写"
    assert "if (max && v > max) v = max;" in src, "超上限没有改成上限"
    assert '["gpDepth", "gpSteps"].forEach' in src, "只接了一个预算框"
    assert 'el.addEventListener(ev, () => clampBudgetField(el));' in src, (
        "预算框失焦/变更时没有夹值")
    assert 'clampBudgetField(q("#gpDepth"), true);' in src and (
        'clampBudgetField(q("#gpSteps"), true);' in src), (
        "提交前没有夹值 —— 点「开始研判」后框里仍是 99")
    i_clamp = src.index('clampBudgetField(q("#gpDepth"), true);')
    i_read = src.index("const depthV = String(")
    assert i_clamp < i_read, "夹值排在读值之后 —— 发出去的仍是超限值"
    # 2026-11-29 用户：「起始实体这个类型能不能也变成可选的呢」⇒ 类型从自由输入改下拉。
    # 可选项来自本空间生效的领域包；开屏异步读 `/entity-graph/legend`
    # （⛔ 只靠 `query_started` ⇒ 第一次跑之前下拉是空的）。
    assert '<select class="gp-input gp-type" data-seed="type"' in src, (
        "起始实体类型又退回自由输入 —— 用户不知道有哪些类型可填")
    assert "function seedTypeOptionsHTML(cur)" in src, "类型下拉没有统一的选项构造"
    assert "（词表外）" in src, (
        "词表外的旧种子被静默丢弃/显示为空 —— 用户以为没填")
    assert 'getJSON("/api/v1/entity-graph/legend")' in src, (
        "开屏没有读领域包词表 —— 第一次研判前下拉没有可选项")
    assert src.count("loadSeedLegend();") >= 2, (
        "词表只在开屏读一次：开屏读失败后展开面板也不重试")
    assert 'list="gpSeedTypes"' not in src and 'id="gpSeedTypes"' not in src, (
        "仍残留 datalist —— 两套类型控件同时存在")


def test_step_list_shows_purpose_and_detail_shows_rows_and_params():
    """用户 2026-11-29：「运行之后，能看到每一步的具体信息，可看到详情…目前信息冗余而且杂乱」。

    列表每一行要能回答「这一步在干什么」：第二行是 `purpose`（原来只有步号/状态/耗时，
    看下来不知道在查什么），并且带「已查无 / 被拦 / 失败 / 截断」标记。
    详情面板要能看到 **SQL + 参数 + 结果行**，以及「为什么没有结果行」（三态分开说）。
    """
    src = _gp()
    assert "(purpose ? '<div class=\"gp-step-p\"" in src, (
        "步骤行没有把目的放进第二行 —— 列表只剩步号/状态/耗时")
    assert '<span class="gp-flag warn" title="带意图但查回 0 行">已查无</span>' in src, (
        "步骤行没有「已查无」标记（负证据只剩下面那块卡片）")
    assert "r.params = d.params || {};" in src, (
        "`step_sql` 的 params 没存下来 —— 详情里看不到绑定值")
    assert "function resultTable(r)" in src and '<table class="gp-table">' in src, (
        "详情面板没有结果行表格（`step_result`/`done.steps` 都带前 20 行）")
    assert "只显示前 ' + rows.length + \" 行" in src, (
        "结果行超过下发上限时没有写明「只显示了前几行」")
    assert 'if (r.state === "denied") return "被拒绝，没有执行，所以没有结果行。"' in src
    assert "查询成功但返回 0 行" in src, (
        "「0 行」与「失败/被拦」共用一句话 —— 把没数据读成出错")


def test_step_click_opens_a_detail_card_on_the_right_without_page_scroll():
    """2026-11-29 用户：「点击具体步骤应该在右侧出来一张卡片，展示详情」+
    「整体图谱这个页面不要下划按钮」。

    ⇒ 三栏布局：图 | 步骤（自己滚）| 详情卡（点步骤才出现，默认 `hidden`）。
    整页按视口定高（`.gp-page{height:calc(100vh - 44px)`，**只减 `.content` 的上下
    padding** —— 顶栏只在「研判总览」出现，这一页没有 56px 顶栏）⇒ 页面本身不出下滑条。
    详情卡是**新增一列**，不是原来那个挤在步骤列表下面的块。
    """
    src = _gp()
    assert 'id="gpDetailCard" hidden>' in src, (
        "详情卡没有默认隐藏 —— 页面会多占一列/一段")
    assert 'id="gpDetailClose"' in src, "详情卡没有关闭按钮"
    assert 'q("#gpDetailClose").addEventListener("click", closeDetail);' in src, (
        "关闭按钮没接线")
    assert "openDetail(Number(st.getAttribute(\"data-step\")));" in src, (
        "点步骤没有打开右侧详情卡")
    assert "if (work) work.classList.add(\"has-detail\");" in src, (
        "详情卡出现时没有把工作区切成三栏（卡片会挤在第二列）")
    assert "if (work) work.classList.remove(\"has-detail\");" in src, (
        "关掉详情卡没有收回第三列（图不会变宽）")
    live = _src(LIVE)
    assert ".gp-page{height:calc(100vh - 44px)" in live, (
        "图谱页没有按视口定高（或仍减着 56px 顶栏 ⇒ 图下方多一条空带）")
    assert ".gp-stepscol{" in live and "overflow-y:auto" in live, (
        "中栏不能自己滚 ⇒ 长列表会把整页顶长")
    assert ".gp-canvas{flex:1;height:auto" in live, (
        "画布仍是固定 520px ⇒ 视口矮时整页被顶长")


def test_secondary_cards_are_folded_not_piled_up():
    """右栏原来 7 张常开卡片 ⇒ 用户说「信息冗余而且杂乱」。

    只留「推理步骤（含详情）/ 研判结论」常开；串并/资金链/实体归一
    默认折叠（计数仍填在标题旁，内容不失踪）。历史运行卡已删（2026-11-29 用户：「都打不开，
    我觉得就没有必要了」）—— 运行台账在总览/驾驶舱另有独立入口。「查过但没有」也不再有
    独立卡：用户说「如果真没有，在『这次运行』不也可以展示吗」⇒ 明细已并进结论面。

    ⛔ 2026-12-01：S5「本次案件相似组」已随图谱/全库串并解耦删除 ——
    图谱只回答本次查询；全库串并在独立挖掘线/串并屏。折叠块数量 4 → 3。
    """
    src = _gp()
    assert src.count('<details class="card gp-fold">') == 3, (
        "次要卡片没有全部折叠（或折叠块数量变了）")
    for title in ("本次串并候选", "资金链", "实体归一候选"):
        assert ('<details class="card gp-fold"><summary class="card-hd"><h3>' + title) in src
    for title in ("推理步骤", "研判结论"):
        assert ('<section class="card"><div class="card-hd"><h3>' + title) in src, (
            f"{title} 不该被折叠 —— 它是本页的主要结论面")
    assert "历史运行" not in src and "gpRuns" not in src and "loadRuns" not in src, (
        "历史运行卡又回来了 —— 它只摊开元数据、打不开任何一次运行")
    assert 'id="gpNeg"' not in src and "<h3>查过但没有</h3>" not in src, (
        "「查过但没有」又拆回一张独立卡（用户说没必要，明细归「研判结论」）")


def test_graph_page_has_no_full_library_similarity_card():
    """2026-12-01：图谱只回答本次查询；全库串并由独立挖掘线负责。

    ⇒ 图谱页不许再有「本次案件相似组」卡，也不许读 `done.similarity`。
    """
    src = _gp()
    assert "本次案件相似组" not in src
    assert "gs.similarity" not in src
    assert "d.similarity" not in src
    assert "function paintSimilarity" not in src


def test_advanced_toggle_resizes_graph_canvas():
    """高级选项开/关会改变 `.gp-work` 高度；ECharts 必须显式 resize。

    失效形态：关闭面板后容器变高，但 canvas 仍是打开时的矮高度 ⇒
    图看起来一直窄着，刷新页面才恢复。
    """
    src = _gp()
    block = src[src.index("function setAdvOpen(open)"):]
    block = block[:block.index("q(\"#gpAdvBtn\").addEventListener")]
    assert "gpChart.resize()" in block


def test_graph_canvas_has_fullscreen_button_inside_it():
    """全屏按钮必须在画布容器里；ECharts 只初始化内层，按钮不能被 init 清掉。"""
    src = _gp()
    live = _src(LIVE)   # 样式与 `bindGpFullscreen` 在 `loadGraphPage` 外面
    assert 'id="gpCanvas"' in src
    assert 'id="gpGraph" class="gp-canvas-inner"' in src
    assert 'id="gpFull" hidden' in src
    assert "fullBtn.hidden = false" in src
    assert "fullBtn.hidden = true" in src
    assert ".gp-full[hidden]" in live
    assert "function bindGpFullscreen(container)" in live
    assert "bindGpFullscreen(container)" in src
    assert "requestFullscreen" in live
    assert "fullscreenchange" in live
    assert ".gp-canvas:fullscreen" in live
    assert "background:#f7f0dc" in live
    assert ".gp-canvas:fullscreen::backdrop" in live
    assert "var(--surface)" not in live


def test_conclusion_leads_with_summary_and_negatives_are_clickable():
    """2026-11-29 用户：「这次运行：除了附件外能不能先总结一下呢」
    + 「已查无（负证据）：不清楚是啥意义」。

    ⇒ 「研判结论」（原「这次运行」）先给人话总结（步数/实体/关系/耗时 + 非零的
    查过没有/被拦/失败/截断）；负证据不再单独一张卡，明细直接列在总结里并写明
    含义、可点开详情。附件按钮**不在这里** —— 见下面那条卡头用例。
    """
    src = _gp()
    assert 'parts.push("<p><b>共 " + used + " 步</b>，图上得到 <b>"' in src, (
        "研判结论没有先给总结（仍在直接堆 stats）")
    assert 'aside.push(negs + " 步查过但没有数据")' in src
    assert 'aside.push(counts.denied + " 步被策略拦截")' in src
    assert 'aside.push(counts.failed + " 步失败")' in src, (
        "总结只报好看的数字 —— 被拦/失败不进总结")
    assert '<p><b>共 " + used + " 步' in src, "研判结论没有先给总结"
    assert "查过但没有数据的步骤（这些步骤" in src, "负证据明细没有进「研判结论」"
    assert "「查过没有」不等于「没查」" in src, "负证据明细没有解释它是什么意思"
    assert "if (negs) {" in src, "负证据明细没有挂在总结的 `negs` 分支上"
    assert 'data-negstep="' in src, "负证据条目点不开（无法看那一步详情）"
    assert 'openDetail(Number(neg.getAttribute("data-negstep")));' in src, (
        "负证据条目的点击没有接到详情卡")


def test_export_buttons_live_in_the_graph_card_header_after_a_run():
    """2026-11-29 用户：「实体关系图右侧有个—…运行完了之后，是不是应该把
    下载取证摘要.md、导出证据包.zip 放在这边呢。然后研判结论里面就不要出现了」。

    ⇒ 两个按钮挂 `#gpHdActs`（图卡头右侧），只在 `done` 之后出现
    （跑之前没有「导出半份包」的入口）；`#gpOutNote` 跟着搬，zip 的成败提示还在。
    """
    src = _gp()
    assert '<span class="gp-hdacts" id="gpHdActs"></span>' in src, (
        "图卡头没有导出按钮的容器")
    i_acts = src.index("function paintHdActs()")
    i_concl = src.index("function paintConcl()")
    i_chips = src.index("function paintChips()")
    acts_body = src[i_acts:i_concl]
    concl_body = src[i_concl:i_chips]
    assert "paintHdActs();" in concl_body, "paintConcl 没画卡头按钮（跑完也看不见）"
    assert 'data-gp="brief"' in acts_body and 'data-gp="zip"' in acts_body, (
        "两个导出按钮没有画进图卡头")
    assert 'id="gpOutNote"' in acts_body, "zip 的成败提示丢了（导出失败没人说）"
    assert "if (!d) {" in acts_body, "没有 done 也画按钮 ⇒ 跑之前就能导半份包"
    assert "box.removeAttribute(\"data-sig\")" in acts_body, (
        "换一次运行后不清签名 ⇒ 上一轮的按钮状态被沿用")
    assert 'if (box.getAttribute("data-sig") === sig && box.innerHTML) return;' in acts_body, (
        "概括后到会重画卡头 ⇒ 导出中的禁用态与「导出中」提示被静默抹掉")
    assert 'data-gp="brief"' not in concl_body, "下载摘要按钮还在「研判结论」里"
    assert 'data-gp="zip"' not in concl_body, "导出证据包按钮还在「研判结论」里"


def test_legend_text_block_is_gone_and_caveat_moved_to_tooltip():
    """2026-11-29 用户：「为啥下方又这么一大段乱七八糟的：实体：… 关系：… 是不是可以删掉」。

    那块列的是领域包**全量**实体/关系（多数并不在本次图里），既占高度又不回答
    「这张图里有什么」。删长文，只把「边宽只在同种关系内可比」留成 `#gpMore` 的悬浮提示。
    """
    src = _gp()
    assert "gpLegend" not in src, "图例长文块又回来了（全量实体/关系枚举）"
    assert '"实体：" + nodes.join' not in src, "长文块还在拼「实体：… / 关系：…」"
    assert 'if (strong) titles.push("边宽只在同种关系内可比（跨关系不可比）");' in src, (
        "删掉长文后，唯一的图宽口径没有落到悬浮提示上")
    assert "more.title = titles.join" in src, "多条悬浮提示没有合到同一个 title"
    assert ".gp-legend" not in _src(LIVE), "图例长文的样式还在（说明块没删干净）"


def test_conclusion_gets_model_narrative_from_the_run_ledger():
    """2026-11-29 用户：「研判结论会不会过于简单，只是描述了一下而已，我觉得需要调用模型，
    简要概括下吧」+「大概 100～150 个字，不能太多」。

    ⇒ `done` 之后用**台账行 id**请求后端概括（`POST /runs/{id}/summary`）；
    前端⛔ 不传统计/文本（事实只来自服务端台账，避免任意文本进计费模型）；
    图与步骤先画出来，概括是后到的一段文字；三态（生成中/失败/不可用）分开说。
    """
    src = _gp()
    assert 'gs.runId = String(d.run_id || "");' in src, (
        "done 没有存台账行 id —— 概括端点无从查起")
    assert "function loadNarrative(runId)" in src, "没有概括请求"
    assert '"/api/v1/entity-graph/runs/" + encodeURIComponent(runId) + "/summary"' in src, (
        "概括请求没有打到台账概括端点")
    assert 'if (gs.runId) loadNarrative(gs.runId);' in src, (
        "done 之后没有触发概括（只在 applyDone 里触发一次，⛔ paint 里发）")
    assert "正在生成简要概括…" in src and "简要概括没有生成" in src
    assert "简要概括不可用" in src, "台账没写成时没有如实说明"
    # 换了一次运行后，旧响应回来不许覆盖新状态（两处守卫）。
    assert src.count("gs.runId !== runId") >= 2, "概括响应没有 stale 守卫"
    # 🔴 前端⛔ 往这个端点传事实：请求里没有 body/JSON.stringify。
    i = src.index("async function loadNarrative(runId)")
    j = src.index("paintConcl();", i)
    block = src[i:j]
    assert "body:" not in block and "JSON.stringify" not in block, (
        "概括端点收到了前端拼的事实 —— 任意文本会进计费模型")


def test_edge_names_are_written_on_the_line_by_default():
    """2026-11-29 用户：「为啥现在图上边关系没有显示出来呢」⇒「有连线，但没写关系名称」。

    共享模块原本只在**小图（≤12 条边）**或选中某步时写关系名 —— 研判图上
    几十条边就是一片没名字的线，用户读不出「谁和谁是什么关系」。修法是：
    - 共享模块加 `showEdgeNames` 参数，🔴 **默认 false** ⇒ 对话内嵌卡口径不变；
    - 研判壳工具条加「关系名」开关且**默认打开**，显式传 `true`。
    """
    src = _gp()
    assert 'class="btn sm gp-chip on" id="gpEdgeNames"' in src, (
        "研判壳没有默认打开的关系名开关")
    assert 'showEdgeNames: q("#gpEdgeNames")' in src, (
        "开关没有传给图谱规格 —— 打开也是一条没名字的线")
    assert 'q("#gpEdgeNames").addEventListener("click"' in src, (
        "关系名开关点了没反应（没有重画）")

    opt = SHELL / "framework/entity-graph-option.js"
    mod = _src(opt)
    assert "timeWindow = null, showEdgeNames = false," in mod, (
        "共享模块的 showEdgeNames 默认值必须 false（对话内嵌卡口径不变）")
    assert "showEdgeNames || showEdgeLabels" in mod, (
        "showEdgeNames 没有参与边标签的 show 判断")
    # 🔴 静态壳那份是上游的逐字节拷贝（抬头警告的静默漂移）。
    upstream = Path("frontend-agent/src/lib/entity-graph-option.js")
    assert mod.split("*/\n\n", 1)[1] == _src(upstream), (
        "壳里的图谱规格与上游不一致 —— 改口径要先改上游再拷")


def test_toolbar_keeps_only_daily_controls_and_menu_holds_the_rest():
    """2026-11-29 用户：「信息量有点大，哪些是必须要的呢」。

    第一排只留每次看图都要用的：复位 / 存图 / 图内查找 / 更多。
    缩放（滚轮也能缩放）、画全量、关系名、连孤立点、路径模式 都是低频开关，
    收进「更多 ▾」。⛔ 不是删功能 —— 所有芯片的 id 与事件原样保留，只是换了位置。
    ⚠️ 时间窗不在这里：它是提问条件（高级选项里的起止日期），图工具条里没有。
    """
    src = _gp()
    i_menu = src.index('id="gpMenu"')
    # 常驻四样都在菜单之前
    for frag in ('data-gp="reset"', 'data-gp="png"', 'id="gpFind"', 'id="gpMenuBtn"'):
        assert frag in src, "工具条少了常驻项 " + frag
        assert src.index(frag) < i_menu, (
            frag + " 被收进了「更多」—— 它是每次看图都要用的")
    # 低频项必须在菜单里（在 gpMenu 之后）
    for frag in ('id="gpAll"', 'id="gpIsolated"', 'id="gpEdgeNames"',
                 'id="gpPath"', 'data-gp="zoomIn"', 'data-gp="zoomOut"'):
        assert src.index(frag) > i_menu, frag + " 还铺在第一排 —— 工具条又会挤满"
    assert '<div class="gp-menu" id="gpMenu" hidden>' in src, (
        "「更多」面板默认就展开 —— 信息量一点没减")
    css = _src(LIVE)
    assert ".gp-menuwrap{position:relative;margin-left:auto}" in css, (
        "菜单没有定位锚点 或 没靠右")
    assert ".gp-menu{position:absolute;right:0;" in css, "菜单不是贴按钮右缘的浮层"
    assert ".gp-menu[hidden]{display:none}" in css, "hidden 时菜单还占位"
    # 开关闭环：按钮开了菜单、点外面收起、点菜单项收起
    assert "function setMenu(open)" in src, "菜单没有统一的开关函数"
    assert "gpMenu.hidden = !open;" in src, "菜单开关没有真的切 hidden"
    assert "if (!inside) setMenu(false);" in src, "点菜单外面收不起来"
    assert 'gpMenu.addEventListener("click", () => setMenu(false));' in src, (
        "点菜单项后不收菜单")


MUTATIONS = [
    ("G1 导航加了研判图谱、页面没加（点进去静默回首页）",
     "src/octoever/static/investigation-dist/packs/police/views.js",
     "  graph() {\n    return '<div class=\"empty\">研判图谱：正在载入…</div>';\n  },\n",
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_graph_page_is_wired_in_all_three_places"),

    ("G2 换页不释放画布（ECharts 抱着脱离文档的 DOM 继续画）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    disposeGp();   // 图谱页的画布与在途请求也是「这次页面」的\n",
     "",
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
     "      gs.pathPicks = [];\n      // 上一张图的时间范围",
     "      // 上一张图的时间范围",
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

    ("M1 工作台又回到导航（重复入口）",
     "src/octoever/static/investigation-dist/packs/police/manifest.js",
     '    { id: "graph", icon: "◈", label: "研判图谱", group: "研判作业" },\n',
     '    { id: "graph", icon: "◈", label: "研判图谱", group: "研判作业" },\n'
     '    { id: "workbench", icon: "◈", label: "研判工作台" },\n',
     "tests/test_investigation_shell_graph.py::"
     "test_workbench_is_merged_into_graph_not_a_second_entry"),

    ("M2 参数不折叠（高级选项面板常开，又变成长表单）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "'<div class=\"gp-advpanel\" id=\"gpAdv\" hidden>' +",
     "'<div class=\"gp-advpanel\" id=\"gpAdv\">' +",
     "tests/test_investigation_shell_graph.py::"
     "test_advanced_params_are_collapsed_and_reopen_on_seed_fill"),

    ("M14 预算默认值不回填（用户仍不知道平台用几层/几次）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "      const b = out && out.budgets;\n",
     "      const b = null;\n",
     "tests/test_investigation_shell_graph.py::"
     "test_advanced_params_are_collapsed_and_reopen_on_seed_fill"),

    ("M3 图上当起点后不展开（用户看不见刚填的起点）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '          setAdvOpen(true);\n',
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_advanced_params_are_collapsed_and_reopen_on_seed_fill"),

    ("M4 步骤行不再显示目的（列表只剩步号/状态/耗时）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "          (purpose ? '<div class=\"gp-step-p\" title=\"' + esc(purpose) + '\">' +\n",
     "          (false ? '<div class=\"gp-step-p\" title=\"' + esc(purpose) + '\">' +\n",
     "tests/test_investigation_shell_graph.py::"
     "test_step_list_shows_purpose_and_detail_shows_rows_and_params"),

    ("M5 折叠卡摊回常开（右栏又堆成一片）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "          '<details class=\"card gp-fold\"><summary class=\"card-hd\"><h3>资金链</h3>' +\n",
     "          '<section class=\"card\"><div class=\"card-hd\"><h3>资金链</h3>' +\n",
     "tests/test_investigation_shell_graph.py::"
     "test_secondary_cards_are_folded_not_piled_up"),

    ("M5b 历史运行卡又回来了（只摊元数据、打不开运行）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "              '<p class=\"src-note\">运行后列出疑似同一实体。</p></div></details>' +\n"
     '        "</div>" +\n',
     "              '<p class=\"src-note\">运行后列出疑似同一实体。</p></div></details>' +\n"
     '          \'<details class="card gp-fold"><summary class="card-hd"><h3>历史运行</h3></summary>\' +\n'
     '            \'<div class="card-bd" id="gpRuns"></div></details>\' +\n'
     '        "</div>" +\n',
     "tests/test_investigation_shell_graph.py::"
     "test_secondary_cards_are_folded_not_piled_up"),

    ("M6 详情面板丢掉 `step_sql` 的参数（看不到绑定值）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        r.params = d.params || {};\n",
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_step_list_shows_purpose_and_detail_shows_rows_and_params"),

    ("M7 点步骤不切三栏（详情卡挤在步骤列里）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      if (work) work.classList.add("has-detail");\n',
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_step_click_opens_a_detail_card_on_the_right_without_page_scroll"),

    ("M8 详情卡默认就占一列（图谱页又多一块常开面板）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '\'<section class="card gp-detailcard" id="gpDetailCard" hidden>\' +\n',
     '\'<section class="card gp-detailcard" id="gpDetailCard">\' +\n',
     "tests/test_investigation_shell_graph.py::"
     "test_step_click_opens_a_detail_card_on_the_right_without_page_scroll"),

    ("M9 图例长文块又挂回画布下方",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '            \'<div class="gp-chips" id="gpChips"></div>\' +\n',
     '            \'<div class="gp-chips" id="gpChips"></div>\' +\n'
     '            \'<div class="gp-legend" id="gpLegend"></div>\' +\n',
     "tests/test_investigation_shell_graph.py::"
     "test_legend_text_block_is_gone_and_caveat_moved_to_tooltip"),

    ("M10 研判结论又只堆 stats、不给总结",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      parts.push("<p><b>共 " + used + " 步</b>，图上得到 <b>" + Number(stats.nodes || 0) +\n',
     '      parts.push("<p>" + Number(stats.nodes || 0) +\n',
     "tests/test_investigation_shell_graph.py::"
     "test_conclusion_leads_with_summary_and_negatives_are_clickable"),

    ("M11 总结只报好看的数字（失败步不进总结）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      if (counts.failed) aside.push(counts.failed + " 步失败");\n',
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_conclusion_leads_with_summary_and_negatives_are_clickable"),

    ("M12 负证据条目点不开（只剩一行字）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '            ? \'<div class="gp-neg-item" data-negstep="\' + sid +\n',
     '            ? \'<div class="gp-neg-item" data-neg="\' + sid +\n',
     "tests/test_investigation_shell_graph.py::"
     "test_conclusion_leads_with_summary_and_negatives_are_clickable"),

    ("M13 负证据明细从「研判结论」消失（只剩一个计数）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "      if (negs) {\n",
     "      if (false) {\n",
     "tests/test_investigation_shell_graph.py::"
     "test_conclusion_leads_with_summary_and_negatives_are_clickable"),

    ("M15 起始实体类型退回自由输入（用户不知道有哪些类型）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        '<select class=\"gp-input gp-type\" data-seed=\"type\" aria-label=\"起始实体类型\">' +",
     "        '<input class=\"gp-input gp-type\" data-seed=\"type\" aria-label=\"起始实体类型\">' +",
     "tests/test_investigation_shell_graph.py::"
     "test_advanced_params_are_collapsed_and_reopen_on_seed_fill"),

    ("M16 done 之后不请求简要概括（结论又只剩统计描述）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "      if (gs.runId) loadNarrative(gs.runId);\n",
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_conclusion_gets_model_narrative_from_the_run_ledger"),

    ("M17 概括响应不判 stale（重跑后旧概括盖住新运行）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        if (mine !== gpNarrSeq || gs.runId !== runId) return;\n        if (!r.ok) throw new Error(body.detail || (\"HTTP \" + r.status));",
     "        if (mine !== gpNarrSeq) return;\n        if (!r.ok) throw new Error(body.detail || (\"HTTP \" + r.status));",
     "tests/test_investigation_shell_graph.py::"
     "test_conclusion_gets_model_narrative_from_the_run_ledger"),

    ("M18 共享模块不认 showEdgeNames（研判图又变成一堆没名字的线）",
     "src/octoever/static/investigation-dist/framework/entity-graph-option.js",
     "        show: involved || e.kind === 'custom' || showEdgeNames || showEdgeLabels,",
     "        show: involved || e.kind === 'custom' || showEdgeLabels,",
     "tests/test_investigation_shell_graph.py::"
     "test_edge_names_are_written_on_the_line_by_default"),

    ("M19 壳里开关没接到图谱规格（按钮亮着、线上仍没名字）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        showEdgeNames: q(\"#gpEdgeNames\") ? q(\"#gpEdgeNames\").classList.contains(\"on\") : true,\n",
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_edge_names_are_written_on_the_line_by_default"),

    ("M20 高级选项面板又落回输入框下方（用户要的是右侧）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "\".gp-askrow{display:flex;gap:12px;align-items:stretch}\",",
     "\".gp-askrow{display:block}\",",
     "tests/test_investigation_shell_graph.py::"
     "test_advanced_params_are_collapsed_and_reopen_on_seed_fill"),

    ("M22 加种子后面板长高、输入框不跟（右高左矮，用户明确说难看）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "\".gp-askrow{display:flex;gap:12px;align-items:stretch}\",",
     "\".gp-askrow{display:flex;gap:12px;align-items:flex-start}\",",
     "tests/test_investigation_shell_graph.py::"
     "test_advanced_params_are_collapsed_and_reopen_on_seed_fill"),

    ("M21 预算超限不再自动改成上限（框里 99、实际跑 5）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "      if (max && v > max) v = max;\n",
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_advanced_params_are_collapsed_and_reopen_on_seed_fill"),

    ("M23 「更多」菜单默认展开（低频开关又铺满第一排）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "                '<div class=\"gp-menu\" id=\"gpMenu\" hidden>' +\n",
     "                '<div class=\"gp-menu\" id=\"gpMenu\">' +\n",
     "tests/test_investigation_shell_graph.py::"
     "test_toolbar_keeps_only_daily_controls_and_menu_holds_the_rest"),

    ("M24 点菜单外面不收起（浮层赖在图上）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        if (!inside) setMenu(false);\n",
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_toolbar_keeps_only_daily_controls_and_menu_holds_the_rest"),

    ("M25 图谱页继续减 56px 顶栏（图下方多一条空带）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '".gp-page{height:calc(100vh - 44px);',
     '".gp-page{height:calc(100vh - 100px);',
     "tests/test_investigation_shell_graph.py::"
     "test_step_click_opens_a_detail_card_on_the_right_without_page_scroll"),

    ("M26 时间范围没随请求发出去（框里选了、模型没收到）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        time_from: timeFrom || null,\n",
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_time_range_is_chosen_when_asking_not_after_the_run"),

    ("M27 时间范围回显不存（图上的变暗范围永远是空）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '        gs.timeFrom = String(d.time_from || "");\n',
     '        gs.timeFrom = "";\n',
     "tests/test_investigation_shell_graph.py::"
     "test_time_range_is_chosen_when_asking_not_after_the_run"),

    ("M28 变暗范围改读输入框（框里改了没重跑，旧图按新框变暗）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      const lo = String(gs.timeFrom || "").trim();',
     '      const lo = String((q("#gpTimeFrom") || {}).value || "").trim();',
     "tests/test_investigation_shell_graph.py::"
     "test_time_range_is_chosen_when_asking_not_after_the_run"),

    ("M29 跑完不画卡头导出按钮（结论栏也删了 ⇒ 摘要/证据包无处可导）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    function paintConcl() {\n      paintHdActs();\n",
     "    function paintConcl() {\n",
     "tests/test_investigation_shell_graph.py::"
     "test_export_buttons_live_in_the_graph_card_header_after_a_run"),

    ("M30 没有 done 也画导出按钮（跑之前就能导半份包）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "      if (!d) {\n        box.innerHTML = \"\";\n"
     "        box.removeAttribute(\"data-sig\");\n        return;\n      }\n",
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_export_buttons_live_in_the_graph_card_header_after_a_run"),

    ("M31 概括后到就重画卡头（导出中按钮又变回可点、提示被抹掉）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      if (box.getAttribute("data-sig") === sig && box.innerHTML) return;\n',
     "",
     "tests/test_investigation_shell_graph.py::"
     "test_export_buttons_live_in_the_graph_card_header_after_a_run"),
]
