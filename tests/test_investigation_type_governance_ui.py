"""B0-2 类型治理界面（账号弹窗 · 2026-11-30）。

判据集中在**会静默错**的五处：

1. 弹窗展开不读治理清单 ⇒ 永远停在「打开窗口时读取」；
2. 模型提议被写成「已生效」⇒ 用户以为没人审就进了类型组；
3. 403 被画成「没有数据」⇒ 非管理员以为库是空的；
4. 原始码/模型文本直接插 HTML ⇒ 一个带引号的码拆掉清单；
5. 卡片底色与弹窗同 token ⇒ 浅色下卡静默消失。

⚠️ 只跑本文件：`pytest tests/test_investigation_type_governance_ui.py --no-cov`
"""

from __future__ import annotations

from pathlib import Path

FW = Path("src/octoever/static/investigation-dist/framework/framework.js")
CSS = Path("src/octoever/static/investigation-dist/framework/framework.css")


def _fw() -> str:
    return FW.read_text(encoding="utf-8")


def test_dialog_has_type_governance_section_and_actions():
    fw = _fw()
    block = fw.split('<div class="palette-sec-hd">案件类型治理</div>', 1)[1]
    block = block.split("</section>", 1)[0]
    for node_id in ("tgSec", "tgDs", "tgMsg", "tgCov", "tgList",
                    "tgSource", "tgScanResult", "tgTreeWrap", "tgTree"):
        assert 'id="' + node_id + '"' in block, f"治理区缺 #{node_id}"
    for act in ("detect", "scan", "automap", "bulk", "export",
                "import", "refresh", "rebuild", "approve", "ignore"):
        assert 'data-tgact="' + act + '"' in fw, f"治理区缺动作 {act}"
    # 🔴 行内只留批准/驳回；unknown 是内部状态，⛔ 让用户当第三个按钮选。
    assert 'data-tgact="unknown"' not in fw
    assert ">驳回<" in fw
    # 🔴 映射是固定代码路径，⛔ 再给用户「规则 / 模型」二选一的按钮。
    assert 'data-tgact="rule"' not in fw and 'data-tgact="propose"' not in fw
    assert "自动做规则映射、模型补未命中" in fw
    # 🔴 独立前缀：不要和计划/挖掘的委托串线。
    assert 'const tAct = e.target.closest("[data-tgact]");' in fw
    assert "FW._tgAction(tAct.dataset.tgact, tAct);" in fw


def test_type_steps_are_separate_panes():
    """一步一屏：扫描 / 审批 / 高级；类型映射是内部逻辑，⛔ 单独成步。"""
    fw = _fw()
    for step in ("scan", "approve", "advanced"):
        assert 'data-tgstep="' + step + '"' in fw, f"缺步骤 {step}"
        assert 'data-tgstep-pane="' + step + '"' in fw, f"缺步骤面板 {step}"
    assert 'data-tgstep="map"' not in fw and 'data-tgstep-pane="map"' not in fw
    assert "p.hidden = p.getAttribute(\"data-tgstep-pane\") !== name" in fw
    assert 'FW._tgSetStep(tStep.dataset.tgstep, true);' in fw
    css = CSS.read_text(encoding="utf-8")
    assert ".tg-step[hidden]{display:none;}" in css, (
        "分步面板的 hidden 会被 display 盖掉，所有步骤又一起露出")
    assert ".tg-step-btn.on" in css and ".tg-steps{" in css


def test_scan_requires_source_detection_and_explicit_confirmation():
    """第 1 步必须先看「哪张表/哪个字段」，再点确认扫描；⛔ 自动猜列。"""
    fw = _fw()
    assert "/type-governance/sources?datasource_id=" in fw
    assert 'data-tgact="detect"' in fw
    assert 'data-tgact="scan" disabled>' in fw, (
        "确认扫描按钮没有默认禁用 ⇒ 检测前就能扫")
    assert 'input[name="tgSourceField"]:checked' in fw, (
        "扫描没有读用户选中的来源字段")
    assert "source_field: sourceField" in fw
    assert "先在 ① 原始类型里检测，并选择一个要扫描的字段。" in fw
    assert "请选择本次扫描用哪一列" in fw
    assert "name_source" in fw and "text_sources" in fw
    assert "只补显示名，不参与枚举" in fw
    assert "只读，不参与类型枚举" in fw
    # 404 = 新接口没注册（服务没重启），⛔ 说成「没有类型字段」。
    assert "检测接口未注册" in fw
    # 扫描完成后自动映射，不需要用户再点规则/模型。
    assert "/type-governance/auto-map" in fw
    assert "FW._tgAutoMapCall(ds)" in fw


def test_source_candidate_table_name_is_high_contrast():
    """候选表名/字段名必须显式高对比，⛔ 继承弱色糊在 accent-soft 底上。"""
    css = CSS.read_text(encoding="utf-8")
    block = css.split(".tg-src-main b{", 1)[1].split("}", 1)[0]
    assert "color:var(--ink)" in block, "候选表名没有显式正文色"
    assert "font-size:12px" in block, "候选表名太小，扫不出来"
    assert "background:var(--panel)" in block, "候选表名没有自己的底色"
    assert "font-family:ui-monospace" in block


def test_opening_dialog_reads_governance_list():
    fw = _fw()
    assert "FW.loadTypeGovernanceSection(true);" in fw
    assert 'fetch("/api/v1/investigation/type-governance" + q' in fw
    assert "/type-governance/coverage?datasource_id=" in fw
    assert 'fetch("/api/v1/investigation/datasources"' in fw


def test_implicit_schema_has_its_own_tab_and_clear_steps():
    """隐性 Schema 不挤在类型治理里：独立 tab + ①类型 ②统计 ③编辑 ④建议。"""
    fw = _fw()
    block = fw.split('<div class="palette-sec-hd">◈ 隐性特征 Schema</div>', 1)[1]
    block = block.split("</section>", 1)[0]
    for node_id in ("impSec", "tgImpType", "tgImpMsg", "tgImpStats",
                    "tgImpEditor", "tgImpNewKey", "tgImpKey",
                    "tgImpSuggestions"):
        assert 'id="' + node_id + '"' in block, f"隐性区缺 #{node_id}"
    for act in ("imp-load", "imp-save", "imp-suggest", "imp-add-key",
                "imp-import", "imp-export"):
        assert 'data-tgact="' + act + '"' in block
    # 备注/重置按钮已去掉；保留导入导出。
    assert "按 taxonomy 重置" not in fw
    assert "自动取该 L2" not in fw
    # 结构化编辑器：值走标签，⛔ 让业务人员手写 JSON。
    assert "data-imp-label" in fw and "data-imp-add" in fw
    # 🔴 手动添加 / 采纳建议都必须往 `.imp-values` 里插 chip；输入框在兄弟节点
    #    `.imp-add-row`，⛔ 在 `.imp-values` 里查 `[data-imp-add]`（永远为 null）。
    assert 'values.insertAdjacentHTML("beforeend"' in fw, (
        "手动添加/采纳建议没有插入枚举 chip")
    assert 'values.querySelector("[data-imp-add]")' not in fw, (
        "又在 `.imp-values` 里找输入框（会静默不插入）")
    # 类型治理：两个可编辑文本框（规则预填），⛔ 四级级联下拉。
    assert 'data-tgf="label"' in fw and 'data-tgf="hint"' in fw
    assert "_tgCascadeSelects" not in fw and "tg-cascade-sel" not in fw, (
        "类型选择又回到级联下拉")
    assert 'document.getElementById("tgImpSuggestions") || el' in fw, (
        "建议候选值仍写到统计容器里（会把 ② 的统计顶掉）")
    assert "data-imp-del-val" in fw and "data-imp-del-key" in fw
    assert 'id="tgImpKeys"' not in block, "还在用 JSON 文本框"
    # 🔴 新增 key 后没有值不能在保存时被静默丢掉；要明确报哪个 key 缺值。
    assert "这些 key 还没有枚举值：" in fw
    assert "已新增 key" in fw and "先加至少一个枚举值再保存" in fw
    assert "已添加枚举值" in fw
    assert "创建并发布" in fw
    # 统计里的值可直接采纳到当前 L2 对应 key；⛔ 只能再走模型建议。
    assert "data-imp-stat-add" in fw and "data-imp-stat-key" in fw
    assert "点统计里的值可直接加入当前 L2 的对应 key" in fw
    assert "当前编辑区没有 key" in fw
    # 第④步「生成建议」必须就地反馈，⛔ 只写顶部 note 让人以为没反应。
    assert 'id="tgImpSuggestMsg"' in block
    assert "正在读「其他」样例并生成建议" in fw
    assert "已生成 " in fw and "个候选" in fw
    for step in ("① 选择类型", "② 最近一次运行统计", "③ 编辑枚举",
                 "④ 「其他」建议新值"):
        assert step in block
    assert 'data-settab="implicit"' in fw
    assert 'data-setpane="implicit"' in fw
    # 类型下拉来自 L2 规范名清单 + common_l2 的 L3 候选。
    assert "common_l2" in fw and "l2:" in fw
    assert "case_l3" in fw
    assert "这是什么：" in block and "为什么要维护：" in block
    # 说明默认收起：是 details，且不写 open。
    assert '<details class="imp-intro">' in block
    assert 'class="imp-intro" open' not in block


def test_coverage_text_shows_taxonomy_rollup():
    fw = _fw()
    assert "类型 roll-up" in fw
    assert "ru.unmapped_cases" in fw
    assert "按案件数加权" in fw
    assert "ru.mapped_cases" in fw
    # 祖先与叶子案件数相同时取更深层，⛔ 最大类显示根节点「刑事类警情」。
    assert "Number(b.level || 0) - Number(a.level || 0)" in fw


def test_proposal_is_never_described_as_effective():
    fw = _fw()
    assert "仍然只是待审，⛔ 没有自动批准" in fw
    assert "只有 approved 参与语义类型组/覆盖率" in fw
    assert "已批准，进入语义类型组候选。" in fw


def test_bulk_and_csv_actions_are_wired():
    fw = _fw()
    assert 'fetch("/api/v1/investigation/type-governance/bulk-approve"' in fw
    assert 'fetch("/api/v1/investigation/type-governance/import"' in fw
    assert '"/api/v1/investigation/type-governance/export?datasource_id="' in fw
    assert "csv_text: text" in fw
    # 🔴 批量批准 0 个时必须解释阈值/最高置信度，⛔ 只提示「0 个」。
    assert 'id="tgBulkMin"' in fw
    assert "min_confidence: minConf" in fw
    assert "max_confidence" in fw and "labeled_pending" in fw
    assert "没有 ≥" in fw
    # 全部恢复为待审，才能重新走批量批准（含驳回/未识别）。
    assert 'data-tgact="reset"' in fw
    assert "/type-governance/reset" in fw
    assert "已恢复 " in fw and "现在可以重新批量批准" in fw


def test_taxonomy_tree_is_readonly_reference():
    fw = _fw()
    assert "_tgTreeHTML(nodes)" in fw
    assert 'data-tgpath="' in fw
    # 🔴 不串并节点要有可见标记；⛔ 只在 tooltip 里说。
    assert "tg-tree-off" in fw
    # 批量套用入口已删，⛔ 再出现勾选框/路径输入。
    assert "tgBulkTax" not in fw and "data-tgsel" not in fw
    css = CSS.read_text(encoding="utf-8")
    # 🔴 树的底色/字色必须用已定义 token（`--surface`/`--ink-soft` 不存在）。
    assert "background:var(--surface-2)" in css
    assert "--ink-soft" not in css
    assert "min_confidence: 0.85" in fw


def test_coverage_gate_is_visible():
    fw = _fw()
    assert "g.gate_ok === false" in fw
    assert "案件覆盖率 " in fw and "% —— 当前仍按原始码精确匹配" in fw


def test_403_is_not_empty_data():
    fw = _fw()
    assert "这不等于「没有数据源」" in fw
    assert "只有管理员能审批：" in fw
    assert "只有管理员能执行：" in fw


def test_raw_code_and_model_text_are_escaped():
    fw = _fw()
    assert '\'<div class="tg-item" data-raw="\' + escHtml(raw) +' in fw
    assert 'data-tgf="label" maxlength="64" value="' in fw and "escHtml(label)" in fw
    assert "escHtml(row.raw_name || \"—\")" in fw


def test_type_list_is_a_row_list_not_cards():
    """生产上类型码会很多 ⇒ 清单用紧凑行，⛔ 两列卡片。"""
    css = CSS.read_text(encoding="utf-8")
    block = css.split(".tg-list{", 1)[1].split("}", 1)[0]
    assert "max-height:min(54vh,600px)" in block, "类型清单还是固定小高度"
    assert "flex-direction:column" in block, "类型清单不是纵向列表"
    assert "repeat(2,minmax(0,1fr))" not in css, "类型清单又回到两列卡片"


def test_type_list_has_sticky_column_header():
    """长清单必须能对上列：表头 sticky 贴顶，且列宽与行完全一致。"""
    fw = _fw()
    assert 'class="tg-head"' in fw, "类型清单没有固定表头"
    for label in ("原始码 / 原始名称 / 状态 / 案数",
                  "规范类型名 / 大类组名", "置信度 / 映射", "操作"):
        assert label in fw, f"表头缺列名：{label}"
    assert "tg-item-conf" in fw and "tg-conf-map" in fw, (
        "列表没有置信度/映射列")
    assert "已映射" in fw and "未映射" in fw
    assert "row.confidence == null" in fw
    css = CSS.read_text(encoding="utf-8")
    head = css.split(".tg-head{", 1)[1].split("}", 1)[0]
    item = css.split(".tg-item{", 1)[1].split("}", 1)[0]
    assert "position:sticky" in head and "top:0" in head, (
        "表头没有贴顶固定")
    assert "z-index:2" in head
    head_cols = head.split("grid-template-columns:", 1)[1].split(";", 1)[0]
    item_cols = item.split("grid-template-columns:", 1)[1].split(";", 1)[0]
    assert head_cols == item_cols, "表头列宽与行不一致 ⇒ 列名会漂"
    assert "@media (max-width:820px){.tg-head{display:none;}}" in css, (
        "窄屏表头未隐藏 ⇒ 单列换行后错位")


def test_card_base_differs_from_dialog_surface():
    css = CSS.read_text(encoding="utf-8")
    block = css[css.index(".tg-item{"):]
    block = block[:block.index("}", 0)]
    assert "background:var(--surface-3)" in block, (
        "治理卡的底和弹窗同为 panel/surface-2 ⇒ 浅色下卡会静默消失")


def test_gate_section_has_zero_unlimited_and_three_space_modes():
    fw = _fw()
    block = fw.split('<div class="palette-sec-hd">串并硬门</div>', 1)[1]
    block = block.split("</div></div>", 1)[0]
    for node_id in ("gateSec", "gateMsg", "gateDays", "gateMode", "gateKm",
                    "gateTaxMode", "gateTransitions"):
        assert 'id="' + node_id + '"' in block, f"硬门区缺 #{node_id}"
    for mode in ("radius", "district", "off"):
        assert '<option value="' + mode + '">' in block
    for mode in ("same_raw", "same_leaf", "same_subcategory",
                 "same_category", "same_domain", "any", "transition"):
        assert '<option value="' + mode + '">' in block
    assert "（天，0 = 不限）" in fw
    assert "0 = 不限" in block
    assert "FW.loadGateSection(true);" in fw
    assert 'fetch("/api/v1/investigation/gate"' in fw
    assert 'method: "PUT", credentials: "same-origin"' in fw
    assert "max_days: days, space_mode: mode, space_km: km," in fw
    assert "type_gate_mode: typeGate" in fw
    assert "transitions: transitions" in fw
    assert 'String(g.type_gate_mode || "")' in fw
    # 🔴 转换行格式错必须提示，⛔ 静默丢行。
    assert "转换行格式应为 from=to1,to2" in fw
    assert 's.slice(at + 1).split(",")' in fw
    # 🔴 `Number(g.max_days) || 180` 会把 0 吞回默认。
    assert "String(Number(g.max_days) || 0)" in fw
