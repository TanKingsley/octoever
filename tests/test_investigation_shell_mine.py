"""角色信息设置窗里的「全库串并挖掘」（2026-11-29）。

判据集中在**会静默错**的五处：

1. 窗口展开时不读设置 ⇒ 面板永远停在「打开窗口时读取」（三态都画不出来）；
2. `latest = null` 被画成「0 组」⇒ 把「从没挖过」说成「挖过、确实没有」；
3. 保存请求体漏 `recent_days` ⇒ 每次保存把数据范围悄悄改回默认；
4. 「立即挖掘」拿到 `started=false` 还说「已开始」⇒ 用户以为在跑，其实上一次卡着；
5. `.plan-edit` 的 `display:flex` 盖掉 `hidden` ⇒ 收起后表单还摊在面板里。

⚠️ 只跑本文件：`pytest tests/test_investigation_shell_mine.py --no-cov`
"""

from __future__ import annotations

from pathlib import Path

SHELL = Path("src/octoever/static/investigation-dist")
FW = SHELL / "framework/framework.js"
CSS = SHELL / "framework/framework.css"
LIVE = SHELL / "packs/police/live.js"
VIEWS = SHELL / "packs/police/views.js"


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _status_fn() -> str:
    fw = _src(FW)
    return fw.split("_mineStatusText(cfg, latest) {", 1)[1].split("\n  },", 1)[0]


def _save_fn() -> str:
    fw = _src(FW)
    return fw.split("async _mineSave() {", 1)[1].split("\n  },", 1)[0]


def _run_fn() -> str:
    fw = _src(FW)
    return fw.split("async _mineRunNow() {", 1)[1].split("\n  },", 1)[0]


def test_dialog_has_a_mining_section_with_its_own_actions():
    fw = _src(FW)
    block = fw.split('<div class="palette-sec-hd">全库串并挖掘</div>', 1)[1]
    for node_id in ("mineSec", "mineCard", "mineStatus", "mineEdit",
                    "mineEnabled", "mineCron", "mineRecent"):
        assert 'id="' + node_id + '"' in block, f"挖掘区缺 #{node_id}"
    for act in ("mine-edit", "mine-preset", "mine-check", "mine-run",
                "mine-save"):
        assert 'data-mact="' + act + '"' in block, f"挖掘区缺动作 {act}"
    # 🔴 用独立前缀：与计划区的 `data-pact` 分开，委托不会接错分支。
    assert 'const mAct = e.target.closest("[data-mact]");' in fw
    assert "FW._mineAction(mAct.dataset.mact, mAct);" in fw


def test_opening_the_window_reads_the_mining_config():
    fw = _src(FW)
    assert "FW.loadPlanSection(true); FW.loadMineSection(true);" in fw, (
        "窗口展开只读了计划 —— 挖掘区会永远停在「打开窗口时读取」")
    assert 'fetch("/api/v1/investigation/similarity/mine"' in fw
    assert 'fetch("/api/v1/investigation/similarity/mine/run"' in fw


def test_never_mined_is_not_zero_clusters():
    """🔴 `latest=null` = 从没挖过，⛔ 画成「0 组」。"""
    fn = _status_fn()
    assert '"结果：从没挖过（还没有任何结果，不等于 0 组）"' in fn
    assert '"最近一次未跑成："' in fn, "降级态必须露原因码"
    assert '"最近结果："' in fn, "算成功时要显示读入起数与组数"


def test_status_three_states_are_distinct():
    fn = _status_fn()
    # 定时状态：空串 = 等待首次触发（⛔ 成功）
    assert 'if (!st) parts.push("定时：等待首次触发");' in fn
    assert 'else if (st === "ok") parts.push("定时：上次成功");' in fn
    # 结果三态各走各的分支
    assert "latest.evaluated === true" in fn
    assert "latest.evaluated === false" in fn


def test_zero_recent_days_is_legal_everywhere():
    fw = _src(FW)
    assert "String(Number(c.recent_days) || 0)" in fw, (
        "回填把 0（不限/全库）当成空值")
    save = _save_fn()
    assert "recent < 0" in save and "recent > 3650" in save, "校验范围写错"
    assert "recent_days: recent" in save, "保存请求体漏了数据范围"


def test_save_sends_cron_enabled_and_range():
    save = _save_fn()
    for key in ("enabled: enabled", "cron: cron", "recent_days: recent"):
        assert key in save, f"保存请求体漏了 {key}"
    assert "保存失败：" in save
    assert "detail = j.detail || j.error" in save, "400 的服务端原因被吞掉"


def test_run_now_reports_already_running_honestly():
    fn = _run_fn()
    assert "j && j.started" in fn
    assert "上一次挖掘还在跑 —— 本次没有重复启动。" in fn
    assert "已开始挖掘" in fn


def test_preset_cron_is_escaped():
    fw = _src(FW)
    assert "'data-cron=\"' + escHtml(cron) + '\">'" in fw, (
        "预设 cron 直接拼进属性（⛔ 不转义）")


def test_mining_status_is_a_block_not_ellipsized():
    """状态是「跑没跑成、什么时候跑的」唯一去处 —— 塞进标题行会被 ellipsis 截掉。"""
    fw = _src(FW)
    assert '<div class="plan-status" id="mineStatus"></div>' in fw, (
        "状态还塞在 `.plan-item-hd` 里（会被 ellipsis 截成半句）")
    css = _src(CSS)
    block = css[css.index(".plan-status{"):]
    block = block[:block.index("}", 0)]
    assert "white-space:normal" in block, "状态行不换行（长原因码会被截掉）"
    assert "text-overflow" not in block, "状态行还挂着 ellipsis"


def test_mining_progress_is_visible_and_polled():
    """挖掘是分钟级后台任务：必须有运行态、进度条与轮询，⛔ 只显示「上次结果」。"""
    fw = _src(FW)
    for node_id in ("mineProgress", "mineBar", "minePct"):
        assert 'id="' + node_id + '"' in fw, f"进度区缺 #{node_id}"
    assert 'fetch("/api/v1/investigation/similarity/mine/status"' in fw
    assert "pollMineStatus" in fw and "setInterval" in fw
    assert '"挖掘中："' in fw
    assert "FW._paintMineProgress();" in fw
    css = _src(CSS)
    assert ".mine-progress{" in css and ".mine-bar{" in css
    assert "transition:width" in css


def test_run_requires_text_source_preview_and_explicit_confirm():
    """跑批前必须先检测文本来源；有风险时第二次点击才确认继续。"""
    fw = _src(FW)
    run = _run_fn()
    assert 'fetch("/api/v1/investigation/similarity/text-preview"' in fw
    assert 'id="minePreview"' in fw
    assert "FW._minePreview(true)" in run, "跑批前没先预检"
    assert "再点一次「立即挖掘」确认继续" in run, "有风险没有二次确认"
    assert "warnings" in run
    assert "confirmed_warnings: confirmed" in run, "确认动作没有进审计请求"
    assert "预计模型调用" in fw and "逃生标识挂载" in fw
    assert "mine-preflight-grid" in fw and "mine-preflight-warn" in _src(CSS)


def test_mining_is_split_into_three_cards_in_order():
    """①检测 → ②立即挖掘 → ③定时设置：三件事分开，⛔ 挤在一个表单里。"""
    fw = _src(FW)
    for node_id in ("mineStepCheck", "mineStepRun", "mineStepSchedule"):
        assert 'id="' + node_id + '"' in fw, f"缺卡片 #{node_id}"
    assert fw.index('id="mineStepCheck"') < fw.index('id="mineStepRun"') \
        < fw.index('id="mineStepSchedule"')
    assert "① 文本来源检测" in fw
    assert "② 立即挖掘" in fw
    assert "③ 定时设置" in fw


def test_cluster_summary_cell_is_two_lines_with_full_tooltip():
    """概要数据保留完整（200 字），表格只做视觉截断；悬浮能看全文。"""
    live = _src(LIVE)
    assert "-webkit-line-clamp:2" in live
    assert 'esc(m.summary || m.method || "")' in live


def test_save_is_the_primary_action():
    """保存是主操作：要有主按钮外观；⛔ 白字压实心 accent（深色主题只有 2:1）。"""
    fw = _src(FW)
    assert 'class="plan-act primary" data-mact="mine-save"' in fw, "挖掘保存没有主按钮样式"
    assert 'class="plan-act primary" data-pact="save"' in fw, "计划保存没有主按钮样式"
    css = _src(CSS)
    block = css[css.index(".plan-act.primary{"):]
    block = block[:block.index("}", 0)]
    assert "var(--accent-soft)" in block and "var(--accent)" in block, (
        "主按钮不是「浅底 + 强调色字」")
    assert "color:#fff" not in block and "color:white" not in block, (
        "白字压在 accent 上（深色主题对比度不足）")


def test_save_reports_whether_first_scan_started():
    """关 → 开时服务端会立刻踢一轮；保存后必须说出来，否则用户以为没生效。"""
    save = _save_fn()
    assert "j && j.started" in save, "保存后没读 started（第一次扫描开始了也不说）"
    assert "已保存，并已开始第一次扫描" in save


def test_plan_edit_hidden_is_actually_hidden():
    """🔴 `display:flex` 盖掉 `hidden` ⇒ 「设置」收起后表单仍摊着。"""
    css = _src(CSS)
    assert ".plan-edit[hidden]{display:none;}" in css
    acts = css[css.index(".plan-edit-acts{"):]
    acts = acts[:acts.index("}", 0)]
    assert "display:flex" in acts and "justify-content:flex-end" in acts


def test_cluster_screen_points_at_automatic_mining():
    """主入口必须是自动挖掘；研判图谱降为「也可以」。"""
    live = _src(LIVE)
    assert "「显示与研判设置」" in live
    # 无结果横幅：⛔ 再把「去研判图谱」画成主按钮
    banner = live.split("function cluSimBanner()", 1)[1].split(
        "function paintCluList", 1)[0]
    assert "全库串并挖掘" in banner
    assert "立即挖掘一次" in banner
    assert 'class="btn sm primary clu-go"' not in banner, (
        "横幅仍把「去研判图谱」画成主按钮（自动挖掘开了还赶人去跑研判）")
    # 「一条候选也没有」的空态：先说自动挖掘，再说研判图谱
    empty = live.split("本空间还没有候选簇", 1)[1].split("</div>", 1)[0]
    assert "全库串并挖掘" in empty, "空态没提自动挖掘"
    assert empty.index("全库串并挖掘") < empty.index("研判图谱"), (
        "空态先说研判图谱、再说自动挖掘（顺序反了）")
    # 「没跑过研判」≠「没有候选」：挖掘有结果时右卡必须改口
    run = live.split("function renderCluRun", 1)[1].split(
        "function selectedClu", 1)[0]
    assert "候选簇不必来自研判" in run, (
        "没跑过研判但有挖掘结果时，右卡还说没有候选簇")
    assert "也就没有候选簇" not in run, "旧结论把「没跑研判」当成「没候选」"
    assert "结果图不落库；只有候选簇" not in run, "旧口径没写挖掘快照这一路"


def test_right_column_is_summary_actions_and_cluster_cases():
    """右栏 = 上卡（研判摘要 + 处置按钮 ｜ 相似度构成）+ 下卡（簇内警情明细）。

    用户原话：「上部分为具体的详情，需要有对应的研判摘要……然后就是操作按钮……
    然后右边是相似度构成……下方是簇内警情明细」。
    """
    views = _src(VIEWS)
    assert "<h3>簇详情与处置</h3>" in views
    assert "<h3>簇内警情明细</h3>" in views
    assert 'class="topic-grid clu-grid"' in views, "左栏没有加宽用的类"
    for dead in ("串并是怎么算出来的", "处置口径", "最近一次扫描",
                 "<h3>重复警情明细</h3>"):
        assert dead not in views, f"旧卡「{dead}」又回来了"

    live = _src(LIVE)
    # 左栏更宽：340 → 510（「再宽一半」），右栏单列、上卡内部左右两栏
    assert "grid-template-columns:459px minmax(0,1fr)" in live
    assert "grid-template-columns:minmax(0,1.3fr) minmax(0,0.7fr)" in live, (
        "上卡左右两栏不是 65/35")
    # 上下各一半；整页不滚，只有卡内 `.card-bd` 滚
    # 🔴 本页顶栏被 `framework.js::switch` 隐藏 ⇒ 只能减 content 自己的 22+8，
    #    ⛔ 别再减顶栏 56：减了就是底部一条 56px 的空缝（用户实测「底部空隙太大」）。
    assert "height:calc(100vh - 30px)" in live, (
        "高度算式多减了顶栏 56px（本页顶栏是隐藏的）")
    assert "100vh - 86px" not in live, "又按「减顶栏」算回去了"
    assert '"grid-template-rows:1fr 1fr;height:100%;min-height:0;align-items:stretch}' in live
    assert ".clu-grid .card>.card-bd{flex:1;min-height:0;overflow-y:auto}" in live, (
        "左栏台账卡片不能内部滚动")
    assert ".content:has(.clu-grid){overflow:hidden;padding-bottom:8px}" in live, (
        "整页还是会滚 / 底部留白没收紧")
    assert ".clu-grid>.clu-left>.card{flex:1}" in live, (
        "左卡没有撑满高度 ⇒ 内部滚动失效，整页又跟着长")

    # 左栏「上半截固定、只有列表滚」：统计条/页签在 .clu-fixed，列表在 .clu-scroll
    assert ".clu-grid>.clu-left>.card>.card-bd{display:flex;flex-direction:column;" in live, (
        "左卡 .card-bd 还是整块滚 ⇒ 统计条与页签会跟着列表滚走")
    assert ".clu-fixed{flex:none;" in live, "上半截没钉住（会被列表挤着走/被压缩）"
    assert ".clu-scroll{flex:1;min-height:0;overflow-y:auto;" in live, (
        "列表区没有独立滚动")
    assert "'<div class=\"clu-fixed\">'" in live, "页签/统计条没有进固定区"
    assert "'<div class=\"clu-scroll\">' + body" in live, "候选项列表没有进滚动区"
    # 🔴 点卡片只换右栏：重画前记下 scrollTop、画完恢复（用户实测「点一张卡列表跳回最上面」）。
    #   换页签才回顶部（列表内容变了）。
    assert "const keepTop = prevScroll ? prevScroll.scrollTop : 0;" in live, (
        "重画列表没记住滚动位置 ⇒ 点一张卡就跳回最上面")
    assert "if (sc) sc.scrollTop = keepTop;" in live, "记下的滚动位置没恢复"
    assert "paintCluList(cluState.bd, true)" in live, (
        "换页签没有回到顶部（沿用上一页签的滚动位置）")
    assert "'<div class=\"clu-tabs\">'" in live.split(
        "'<div class=\"clu-fixed\">'", 1)[1].split(
        "'<div class=\"clu-scroll\">'", 1)[0], "页签被挪出了固定区（会随列表滚）"
    # 卡片按相似度降序；历史处置行没有当前结果 ⇒ 未知沉底。
    assert "const simOf = function (it)" in live and "return sb - sa;" in live, (
        "台账卡片没有按相似度降序排")
    assert "Number(it && it.c && it.c.confidence)" in live, (
        "排序读的不是卡片上的相似度")

    summary = live.split("function renderCluSummary", 1)[1].split(
        "function renderCluCases", 1)[0]
    # 摘要 = **叙述文字**（用户：「我觉得需要文本描述啊，大概200字左右」「最好分段展示」），
    # ⛔ 结构化清单。三段：什么案/什么时候 → 为什么串并 → 多像·怎么处置。
    assert 'class="clu-narr"' in summary, "摘要又退回结构化清单"
    assert "本组 <b>" in summary, "第一段没说什么案、几起"
    assert "为什么判为同一串案线索" in summary, "用户最关心的一问（为什么判为串案）没有答"
    assert "是本簇的主要依据：" in summary, "串案理由没有点出主导维度"
    assert 'e.label + "方面，"' in summary, "串案理由没有按次要维度展开"
    assert "DIM_NAME" in summary, "串案理由没有把维度名映射成人话"
    # 新快照有模型 narrative 时优先用它；旧快照回退规则文案。
    assert "c.narrative" in summary and "modelNarr" in summary, (
        "没有优先使用簇级模型说明")
    assert "cluNarrHTML(p2)" in summary and "text-indent:2em" in live, (
        "模型说明没有分段或首行缩进")
    assert "esc(modelNarr)" not in summary, (
        "模型说明应交给 cluNarrHTML 统一转义，⛔ 先转义再拼段落")
    assert "if (p2.length < 150)" in summary and "if (p2.length > 300)" in summary, (
        "串案理由没有按 150~300 字兜底")
    # 第二段讲**案子本身**（手法词 / 陈述 / 地址 / 时段 / 跨度），
    # ⛔ 又退回「四维贡献 0.91 × 权重 35%」这种指标解读（用户明确不要）。
    for junk in ("四维中贡献最大", '" × 权重 "', "其次 作案手段"):
        assert junk not in summary, f"摘要又出现指标解读：「{junk}」"
    assert "系列案件" in summary, "没有把时间跨度讲成持续作案的意义"
    assert "整体相似度 <b>" in summary, "第三段没给整体相似度"
    assert "member_briefs" in summary, "摘要没读成员明细（时间/地点/手法算不出来）"
    # 四个操作按钮：确认串案 / 转待核 / 排除重复 / 生成串并报告
    for label in ("确认串案", "转待核", "排除重复", "生成串并报告"):
        assert label in summary, f"缺操作按钮「{label}」"
    assert 'canClear ? busy : " disabled"' in summary, (
        "没有处置记录时「转待核」仍可点（DELETE 一个不存在的簇只会 404）")
    assert "只剩处置记录（无明细与依据）" in summary
    assert "c && c.confidence" not in summary, (
        "历史处置行没有校验数 ⇒ 置信/内聚是未知，⛔ 画成 0%")
    assert ('if (c) {\n      const conf = Number(c.confidence || 0);'
            in summary), "历史处置行也画强度（未知置信被画成 0%）"
    assert 'title="报告出件走「报告」屏' in summary, (
        "「生成串并报告」没有说明未接出件端点 —— 点了没反应就是假按钮")
    # 处置按钮要比全局 `.btn.sm` 大一号（用户：「里面的几个按钮弄大点吧」）
    assert ".clu-acts .btn{font-size:13.5px" in live, (
        "处置按钮又缩回 `.btn.sm` 尺寸")

    cases = live.split("function renderCluCases", 1)[1].split(
        "function paintCluRight", 1)[0]
    for key in ("m.time", "m.place", "m.method", "member_briefs"):
        assert key in cases, f"簇内警情明细没画 {key}"

    basis = live.split("function renderCluBasis", 1)[1].split(
        "function paintCluRight", 1)[0]
    assert "e.weight" in basis and "e.score" in basis, (
        "依据条不是服务端的权重/得分")
    assert "width:' + (s * 100)" in basis, "条长不是得分（把权重当得分就会画错）"
    # 条色六档：<50 / 50~70 / 70~75 / 75~80 / 80~85 / ≥85，由浅入深
    # （用户：「10～50算低分，颜色最浅，然后50～70、70～75、75～80、80～85、85以上…由浅入深」）
    for line in ("    if (s >= 0.85) return 6;",
                 "    if (s >= 0.80) return 5;",
                 "    if (s >= 0.75) return 4;",
                 "    if (s >= 0.70) return 3;",
                 "    if (s >= 0.50) return 2;"):
        assert line in live, f"分档边界缺 {line.strip()}"
    assert 'const cls = " lv" + cluBarTier(s);' in basis, (
        "进度条不再按得分分深浅")
    assert ".clu-bar .track i{" in live and "opacity:.30}" in live, (
        "缺最低档条色样式")
    for lv, op in (("lv2", ".43"), ("lv3", ".56"), ("lv4", ".69"),
                   ("lv5", ".83"), ("lv6", "1")):
        assert ".clu-bar." + lv + " .track i{opacity:" + op in live, (
            f"缺条色第 {lv} 档样式")
    # 每维：名称 + 大数字 + 「权重 / 贡献」注释行
    assert 'class="lb"><span class="nm">' in basis and 'class="v">' in basis
    assert "权重 ' + Math.round(weight * 100) + \"% · 贡献 \"" in basis, (
        "每维少了权重/贡献注释")
    # 🔴 用户口径：右栏只展示四类主依据；时空 = time + space 聚合。
    for label in ("手法", "时空", "目标", "人员"):
        assert 'label: "' + label + '"' in basis, f"四类依据少了「{label}」"
    assert 'keys: ["time", "space"]' in basis, (
        "时空没有聚合时间与地点（只画了其中一维）")
    assert "陈述、金额仍计分" in basis, (
        "没说明陈述/金额仍计分但不在条上")
    # 子类型场景有独立 eps；依据条必须读 `params.scenario_params`，⛔ 用全局 eps。
    assert "function cluEpsFor" in live and "scenario_params" in live, (
        "依据条 eps 没按场景取，会显示 0.80 但成员分 0.75")
    # 🆕 v7 五槽位：evidence key 变成 spacetime/property；前端必须能认出来，
    # 否则时空误画「缺数据」、财物整条消失。
    assert 'e.key === "spacetime" || e.key === "property"' in basis, (
        "没有识别 v7 五槽位的 evidence key")
    assert 'keys: ["spacetime", "time", "space"]' in basis, (
        "v7 时空槽没有聚合 spacetime/time/space")
    assert 'keys: ["property", "amount"]' in basis, (
        "v7 财物槽没有聚合 property/amount")
    # 「加权模型」块 = 一条公式 + 保留 ⓘ；悬停解释公式怎么读。
    assert 'class="clu-model"' in basis and "加权模型" in basis, "缺加权模型块"
    assert 'class="wts"' in basis and "W_ROWS" in basis, "没有常驻的权重公式"
    assert "综合分 = " in basis and 'join(" + ")' in basis, (
        "权重没有按公式展示")
    assert 'class="clu-info"' in basis and "data-tip=" in basis, (
        "悬停说明的 ⓘ 被删了")
    for text in ("各槽位权重 × 槽位得分", "不参与分母", "权重是平台口径",
                 "陈述只作为特征来源"):
        assert text in basis, f"悬停说明缺「{text}」"
    assert "综合分主要看" not in basis and "作次要参考" not in basis, (
        "权重又变成长句说明")
    assert ".clu-model .wts{font-variant-numeric:tabular-nums;" in live and \
        "white-space:nowrap;overflow:hidden;text-overflow:ellipsis" in live, (
        "权重公式没有强制一行")
    for label in ("手法", "时空", "对象", "人员", "财物"):
        assert '{label: "' + label + '"' in basis, (
            f"v7 权重公式漏了「{label}」")
    for label in ("陈述", "金额"):
        assert '{label: "' + label + '"' in basis, (
            f"v6 权重公式漏了仍计分的「{label}」")

    # 点卡片换选中：右栏跟着换，⛔ 重读整屏
    assert 'data-clu-pick' in live
    assert "paintCluRight()" in live
    assert "items.length ? items[0].cid" in live, "默认没选中 ⇒ 右栏空着"


def test_cases_table_does_not_guess_when_member_briefs_are_missing():
    """旧结果的载荷只有编号 ⇒ 如实说「没有明细」，⛔ 画空表、⛔ 编时间地点。"""
    live = _src(LIVE)
    cases = live.split("function renderCluCases", 1)[1].split(
        "function paintCluRight", 1)[0]
    assert "只存了成员编号" in cases
    summary = live.split("function renderCluSummary", 1)[1].split(
        "function renderCluCases", 1)[0]
    assert "历史处置" in summary, "没有当前结果的处置行没说清来源"


def test_ledger_title_shows_the_last_updated_time():
    """「串并处置台账」标题右侧要写**上次更新时间**（用户：「把上次更新时间显示出来吧」）。

    时刻只认服务端给的原始字段（候选快照 `mined_at`、研判运行 `run.created_at`、
    最近一条处置的 `updated_at`）取较新者；⛔ 用「现在」冒充（刷新页面 ≠ 数据更新）。
    """
    live = _src(LIVE)
    assert "function cluUpdatedAt(" in live
    assert "function cluUpdatedLabel(" in live
    assert live.count("+ cluUpdatedLabel()") >= 2, (
        "只有一处带了更新时间（空态或正常态漏了）")
    seg = live.split("function cluUpdatedAt(", 1)[1].split(
        "function paintCluList", 1)[0]
    for key in ("mined_at", "created_at", "updated_at"):
        assert key in seg, f"更新时间没读 {key}"
    assert "new Date()" not in seg, "用当前时间冒充数据更新时间"
    assert 'if (!t) return "";' in seg, "没有时间时必须留空（⛔ 编一个时刻）"
    assert '" · 更新于 "' in live, "标题右侧没有「更新于」字样"


def test_ledger_card_is_title_score_and_suggestion_only():
    """台账卡只做展示：标题=**共同手法词**、右上角=**大字相似度**、下面一颗**建议药丸**。

    用户原话：「标题需要有实质信息啊，你比如手法相似，那么究竟是什么手法呢」
    「内部的案件编号……不需要展示吧」「右上角应该是对应的相似度，需要字体大点」
    「操作按钮不需要，只需要建议，用提示药丸，显示建议与几起警情」。
    """
    live = _src(LIVE)
    card = live.split("function candidateCard", 1)[1].split(
        "function decisionCard", 1)[0]
    assert "cluTitle(c)" in card, "卡片标题没走 cluTitle"
    assert 'String((c && c.title) || "").trim()' in live, (
        "标题没优先用服务端截的原文短语（用户嫌「刷单 · 垫付」太短）")
    assert 'if (title) return title;' in live
    assert "c.methods" in live, "标题没有共同手法词这层兜底"
    assert 'return (c && c.label) || "手法相似簇";' in live, (
        "没有手法词时的兜底丢了")
    assert "cluScore(c.confidence, clusterEpsOf(c))" in card, "右上角没有相似度"
    assert ".clu-score{font-size:26px" in live, "相似度字号不够大（卡片主体）"
    # 数字下面必须有一行小字说明口径（用户：「相似度下方加中文相似度，字体小点」）
    assert '<span class="clu-score-cap">相似度</span>' in live, (
        "相似度数字下面没有小字说明")
    # 标题用楷体（卷宗感）；等宽中文会把 15 个字摊成一排方格 ⇒ 不取
    assert "Kaiti SC" in live and "KaiTi" in live, "卡片标题没用楷体"
    assert "font-size:18px;font-weight:700;line-height:1.4" in live, (
        "卡片标题字号不够大（用户：「标题名称字体再大点」）")
    assert ".clu-grid .cluster-item .top .name{" in live, (
        "标题样式没限定在本屏的卡上（`.cluster-item` 被金融/口岸包共用）")
    assert "cluPill(c, n)" in card, "没有建议药丸"
    for text in ("极高相似", "高度相似", "较高相似", "中等相似",
                 "较低相似", "证据不足"):
        assert text in live, f"相似度分档名缺「{text}」"
    for text in ("优先处置", "建议串案", "建议复核", "人工研判", "证据不足"):
        assert text in live, f"建议标签缺「{text}」档"
    assert "adv.text +" in live and "起警情</span>" in live, (
        "卡片底部没有「建议标签 · N 起警情」")
    # 重点标签：共同短语 / 手法 / 类型组 + 时段 / 地点；⛔ 只剩时间地点。
    assert "cluTags(c)" in card, "卡片没有重点标签"
    assert "shared_phrases" in live and "至少两起共有的短语级手法" in live, (
        "重点标签没展示共同短语手法")
    assert "簇内统一案件类型组" in live, "重点标签没展示类型组"
    assert "review_required" in live and "内聚不足" in live, (
        "低凝聚/长链簇没有「需复核」标识")
    tags_src = live.split("function cluTags", 1)[1].split("function decPill", 1)[0]
    assert "tags.length >= 3" in tags_src, "重点标签没有限制在 2~3 个"
    assert '"/" + n' not in tags_src, "标签又出现 n/n 计数"
    assert '"共同手法 " +' not in tags_src and '"手法 " +' not in tags_src, (
        "标签又加「手法」前缀")
    # 卡片只报规模；相似度看右上角，⛔ 再写「高度相似 · 建议串案」。
    assert "优先处置" in live and "起警情" in live, "卡片没有规模/紧急标识"
    assert "DIM_SHORT[top.key]" not in live
    assert "clu-tag dim" not in live
    assert "c.time_buckets" in live and "c.streets" in live
    assert '"跨 " + Number(c.time_bucket_count' not in tags_src, (
        "时段不集中时又用「跨 N 个时段」凑标签")
    assert '"分布 " + Number(c.street_count' not in tags_src, (
        "地点不集中时又用「分布 N 个地点」凑标签")
    assert "/ n >= 0.6" in tags_src and "/ n >= 0.5" in tags_src, (
        "集中度阈值被改了（硬说「都在某处」）")
    # 三态：没有置信度 ⇒ 「—」，⛔ 画 0%
    score = live.split("function cluScore", 1)[1].split("function cluPill", 1)[0]
    assert "if (!(v > 0))" in score and ">—</span>" in score
    # 数字颜色与右栏条同一套六档（用户：「左侧卡片的相似度的数字的颜色，也和刚才进度条一样」）
    assert "cluBarTier(v)" in score, "相似度数字没按得分分档着色"
    for lv, op in (("lv1", ".42"), ("lv2", ".55"), ("lv3", ".68"),
                   ("lv4", ".79"), ("lv5", ".90"), ("lv6", "1")):
        assert ".clu-score." + lv + "{opacity:" + op in live, (
            f"缺相似度数字第 {lv} 档样式")
    # 成员编号 / 四维分值 / 卡内按钮都不进卡
    for dead in ("cluChips(", "cluEvidence(", "data-clu-act=", "meta.push(\"内聚 "):
        assert dead not in card, f"卡片里又出现了「{dead}」"


def test_cluster_case_table_is_a_real_table_with_sortable_headers():
    """明细必须是**真表格**：thead 有列名、点列名能排序（用户：「里面使用表格类型，
    需要有列明，并且列名可以支持排序的」）。

    ⚠️ 这是**结构判据**（本仓没有 DOM 执行环境，见 `docs/verification-harness-design.md`）：
       能拦住「退回 div 拼列」「表头不可点」「缺值沉底被改坏」这三类回归，
       拦不住排序算法本身算错 —— 那一条只能靠浏览器验收（#557）。
    """
    live = _src(LIVE)
    assert '<table class="clu-tbl"><thead><tr>' in live, "明细不是真表格"
    assert "</tr></thead><tbody>" in live, "没有 thead/tbody 分体"
    for col in ("案件编号", "时间", "地点", "概要", "簇内相似度"):
        assert '"' + col + '"' in live, f"列名「{col}」丢了"
    assert '"与簇心"' not in live, "「与簇心」看不懂，已改叫「簇内相似度」"
    # 概要 = 原文截句（旧快照没有 summary ⇒ 退回 method，⛔ 整列变「—」）
    assert "m.summary || m.method" in live, "概要列没读原文摘要"
    # 明细卡右上角要有规模（用户：「右边加下数字，比如 N 起」）
    assert 'n + " 起" : "选中簇"' in live, "明细卡右上角没有「N 起」"
    # 排序三态：第三次点击恢复默认（⛔ 只能升/降两档）
    assert 'st.key = "";      // 第三次' in live, "排序没有恢复默认的第三档"
    assert "data-clu-sort=" in live and "+ col.key +" in live, (
        "表头没有排序键（点了没反应）")
    assert "aria-sort=" in live, "表头没写 aria-sort（读屏不知道按哪列排）"
    assert 'addEventListener("click", onCluCasesClick)' in live, "表头点击没接线"
    assert 'esc(m.time || "—")' in live and 'esc(m.place || "—")' in live, (
        "明细丢了一行里的时间/地点")
    assert ".clu-tbl tbody td{padding:14px 8px;" in live, (
        "明细行高退回旧值（用户要求加高到现在的一半）")
    # 概要两行截断放在内层 span，td 保持 table-cell 才能 vertical-align:middle。
    assert "vertical-align:middle" in live, "明细单元格没有垂直居中"
    assert 'class="clu-sum"' in live and ".clu-tbl tbody td:nth-child(4) .clu-sum" in live, (
        "概要截断没放进内层 span（会顶掉 td 的垂直居中）")
    assert "与簇内最相似成员的最高相似度" in live, (
        "「簇内相似度」没有说明口径")
    sort = live.split("function cluSortBriefs", 1)[1].split(
        "function renderCluCases", 1)[0]
    assert "if (!st.key) return list.slice();" in sort, (
        "没点列名时也排序了（服务端顺序被悄悄改掉）")
    assert "return ea ? 1 : -1;" in sort, (
        "缺值没有沉底（升序会把「—」顶到第一行）")
    assert "localeCompare" in sort, "文本列没按中文排序"


MUTATIONS = [
    ("N1 窗口展开不读挖掘设置（面板永远停在读取中）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     "FW.loadPlanSection(true); FW.loadMineSection(true);",
     "FW.loadPlanSection(true);",
     ("tests/test_investigation_shell_mine.py::"
     "test_opening_the_window_reads_the_mining_config")),

    ("N2 「从没挖过」画成「0 组」（把未知说成确定结论）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     'parts.push("结果：从没挖过（还没有任何结果，不等于 0 组）");',
     'parts.push("最近结果：读入 0 起，聚出 0 组");',
     ("tests/test_investigation_shell_mine.py::"
     "test_never_mined_is_not_zero_clusters")),

    ("N3 保存请求体丢了数据范围（每次保存悄悄改回默认）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     "        body: JSON.stringify({ enabled: enabled, cron: cron, recent_days: recent }),",
     "        body: JSON.stringify({ enabled: enabled, cron: cron }),",
     ("tests/test_investigation_shell_mine.py::"
     "test_save_sends_cron_enabled_and_range")),

    ("N4 上一次还在跑却说「已开始」",
     "src/octoever/static/investigation-dist/framework/framework.js",
     '        FW._mineNote("上一次挖掘还在跑 —— 本次没有重复启动。");',
     '        FW._mineNote("已开始挖掘：扫完到「串并」屏看候选簇。");',
     ("tests/test_investigation_shell_mine.py::"
     "test_run_now_reports_already_running_honestly")),

    ("N5 预设 cron 不转义就拼进属性",
     "src/octoever/static/investigation-dist/framework/framework.js",
     "'data-cron=\"' + escHtml(cron) + '\">'",
     "'data-cron=\"' + cron + '\">'",
     "tests/test_investigation_shell_mine.py::test_preset_cron_is_escaped"),

    ("N6 收起后的表单仍然可见（display:flex 盖掉 hidden）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".plan-edit[hidden]{display:none;}\n",
     "",
     ("tests/test_investigation_shell_mine.py::"
     "test_plan_edit_hidden_is_actually_hidden")),

    ("N7 串并屏空态不指向自动挖掘（用户不知道去哪开）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '"候选簇由「全库串并挖掘」定期扫全库算出：左下角账号 →「显示与研判设置」→ 打开它，" +',
     '"。" +',
     ("tests/test_investigation_shell_mine.py::"
     "test_cluster_screen_points_at_automatic_mining")),

    ("N8 状态行又变成单行截断（长原因码看不全）",
     "src/octoever/static/investigation-dist/framework/framework.css",
     ".plan-status{font-size:11px;color:var(--ink-3);line-height:1.6;margin-top:6px;white-space:normal;overflow-wrap:anywhere;}",
     ".plan-status{font-size:11px;color:var(--ink-3);line-height:1.6;margin-top:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}",
     ("tests/test_investigation_shell_mine.py::"
      "test_mining_status_is_a_block_not_ellipsized")),

    ("N9 保存按钮退回普通样式（主次动作分不出来）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     'class="plan-act primary" data-mact="mine-save"',
     'class="plan-act" data-mact="mine-save"',
     ("tests/test_investigation_shell_mine.py::"
      "test_save_is_the_primary_action")),

    ("N10 有挖掘结果但没跑过研判 ⇒ 右卡仍说「没有候选簇」",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '          "<p>本空间还没跑过研判 —— 但候选簇不必来自研判：全库自动挖掘已经算过，" +',
     '          "<p>本空间还没跑过研判 ⇒ 也就没有候选簇。" +',
     ("tests/test_investigation_shell_mine.py::"
      "test_cluster_screen_points_at_automatic_mining")),

    ("N11 保存后不读 started（第一次扫描其实开始了，界面却说「到点自动扫」）",
     "src/octoever/static/investigation-dist/framework/framework.js",
     "        kicked = !!(j && j.started);",
     "        kicked = false;",
     ("tests/test_investigation_shell_mine.py::"
      "test_save_reports_whether_first_scan_started")),

    ("N12 不默认选中（右栏空着，要用户先猜该点哪条）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      cluState.sel = items.length ? items[0].cid : "";',
     '      cluState.sel = "";',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N13 明细表不画时间地点（重复警情的基本情况没了，只剩编号）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '        \'<td title="\' + esc(m.time || "") + \'">\' + esc(m.time || "—") + "</td>" +',
     '        "" +',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N16 卡片不再内部滚动（整页跟着上下滚）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      ".clu-grid .card>.card-bd{flex:1;min-height:0;overflow-y:auto}",',
     '      ".clu-grid .card>.card-bd{flex:1;min-height:0}",',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N15 历史处置行也画强度（未知置信被画成 0%）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     ('    if (c) {\n'
      '      const conf = Number(c.confidence || 0);'),
     ('    if (true) {\n'
      '      const conf = Number(c.confidence || 0);'),
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N14 依据条长用权重（不是得分），四维看起来一样长",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        '<div class=\"track\"><i style=\"width:' + (s * 100).toFixed(1) + '%\"></i></div>' +",
     "        '<div class=\"track\"><i style=\"width:' + (w * 100).toFixed(1) + '%\"></i></div>' +",
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N17 高度也减掉隐藏的顶栏 56px（底部多一条空缝）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '        "height:calc(100vh - 30px)}",',
     '        "height:calc(100vh - 86px)}",',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N18 列表回到整卡滚（统计条与页签跟着滚走）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      \'<div class="clu-scroll">\' + body + "</div>";',
     '      body + "</div>";',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N19 没有置信度也画 0%（未知被画成零）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    if (!(v > 0)) {",
     "    if (false) {",
     ("tests/test_investigation_shell_mine.py::"
      "test_ledger_card_is_title_score_and_suggestion_only")),

    ("N20 卡片去掉建议药丸（只剩标题与相似度）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '\'<div class="clu-pill-row">\' + cluPill(c, n) + "</div>" +',
     '"" +',
     ("tests/test_investigation_shell_mine.py::"
      "test_ledger_card_is_title_score_and_suggestion_only")),

    ("N21 标题忽略服务端原文短语（退回两三个词的拼接）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    if (title) return title;",
     "    if (false) return title;",
     ("tests/test_investigation_shell_mine.py::"
      "test_ledger_card_is_title_score_and_suggestion_only")),

    ("N22 卡片不画重点标签（只剩标题与相似度）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        cluTags(c) +\n",
     "        \"\" +\n",
     ("tests/test_investigation_shell_mine.py::"
      "test_ledger_card_is_title_score_and_suggestion_only")),

    ("N23 时段集中度阈值失效（永远说「跨 N 个时段」）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        (share >= 0.6\n",
     "        (share >= 1.6\n",
     ("tests/test_investigation_shell_mine.py::"
      "test_ledger_card_is_title_score_and_suggestion_only")),

    ("N26 明细表头不可点（没有 data-clu-sort，列名成了纯文字）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     ('        \' data-clu-sort="\' + col.key + \'" aria-sort="\' + aria + \'"\' +\n'),
     '        \' aria-sort="\' + aria + \'"\' +\n',
     ("tests/test_investigation_shell_mine.py::"
      "test_cluster_case_table_is_a_real_table_with_sortable_headers")),

    ("N27 没点列名也排序（服务端「成员顺序」被悄悄改掉）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    if (!st.key) return list.slice();   // 没点过列名 ⇒ 服务端顺序，一字不动",
     "    if (false) return list.slice();",
     ("tests/test_investigation_shell_mine.py::"
      "test_cluster_case_table_is_a_real_table_with_sortable_headers")),

    ("N24 相似度下面不写口径（裸百分比，看不出是什么量）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     ("    return '<span class=\"clu-scorebox\">' + num +\n"
      "      '<span class=\"clu-score-cap\">相似度</span></span>';"),
     ("    return '<span class=\"clu-scorebox\">' + num +\n"
      "      \"</span>\";"),
     ("tests/test_investigation_shell_mine.py::"
      "test_ledger_card_is_title_score_and_suggestion_only")),

    ("N25 标题字体退回默认黑体（丢掉卷宗感）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     ('        \'font-family:"Kaiti SC",KaiTi,STKaiti,"Kaiti TC",serif;\' +\n'),
     "        \"\" +\n",
     ("tests/test_investigation_shell_mine.py::"
      "test_ledger_card_is_title_score_and_suggestion_only")),

    ("N28 依据条不再分深浅（高低分一个颜色，看不出哪维强）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      const cls = " lv" + cluBarTier(s);',
     '      const cls = "";',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N29 加权模型把颜色图例塞回来（用户明确不要）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '        \'<div class="wts">\' + wts + "</div>" +',
     '        \'<span class="lg">图例</span><div class="wts">\' + wts + "</div>" +',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N30 台账标题不写上次更新时间（永远空着）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    const t = cluUpdatedAt();\n    if (!t) return \"\";",
     "    const t = cluUpdatedAt();\n    if (true) return \"\";",
     ("tests/test_investigation_shell_mine.py::"
      "test_ledger_title_shows_the_last_updated_time")),

    ("N31 处置按钮缩回小号（点起来费劲）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      ".clu-acts .btn{font-size:13.5px;padding:8px 18px;border-radius:8px;" +',
     '      ".clu-acts .btn{font-size:12px;padding:3px 9px;border-radius:8px;" +',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N32 为什么串并退回指标解读（用户要的是案子层面的解释）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '    let p2 = "为什么判为同一串案线索：" +',
     '    let p2 = "四维中贡献最大的是「陈述」，" +',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N33 把未接入的增强维说成已接入（模型战力和事实不符）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '"痕迹 / 关系 / 财物尚未接入（不参与打分）。"',
     '"痕迹 / 关系 / 财物已接入（不参与打分）。"',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N34 时空聚合丢掉地点（只剩时间，地点差异被吞）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      {label: "时空", keys: ["time", "space"]},',
     '      {label: "时空", keys: ["time"]},',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N35 最高档与 80~85 档同深（85 分以上没再变深）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      ".clu-bar.lv6 .track i{opacity:1}",',
     '      ".clu-bar.lv6 .track i{opacity:.83}",',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N36 点卡片重画列表不恢复滚动位置（左栏跳回最上面）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "      if (sc) sc.scrollTop = keepTop;",
     "      if (false) sc.scrollTop = keepTop;",
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N37 左卡相似度数字不再分档（一律最深，看不出簇的强弱）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      num = \'<span class="clu-score lv\' + cluBarTier(v) +',
     '      num = \'<span class="clu-score lv6" +',
     ("tests/test_investigation_shell_mine.py::"
      "test_ledger_card_is_title_score_and_suggestion_only")),

    ("N38 相似度数字最高档与 80~85 档同深（85 分以上没再变深）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      ".clu-score.lv6{opacity:1}",',
     '      ".clu-score.lv6{opacity:.90}",',
     ("tests/test_investigation_shell_mine.py::"
      "test_ledger_card_is_title_score_and_suggestion_only")),

    ("N39 加权模型只剩标题，权重行被删（用户要看的就是权重）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '        \'<div class="wts" title="\' + esc(wts) + \'">\' + esc(wts) + "</div>" +',
     '        "" +',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),

    ("N40 口径说明又变成常驻长文（用户要的是悬停显示）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '        \'<div class="wts" title="\' + esc(wts) + \'">\' + esc(wts) + "</div>" +',
     '        "<p>综合分按各维权重相加，达到阈值 <b>eps " + eps + "</b> 才连边成簇。</p>" +',
     ("tests/test_investigation_shell_mine.py::"
      "test_right_column_is_summary_actions_and_cluster_cases")),
]
