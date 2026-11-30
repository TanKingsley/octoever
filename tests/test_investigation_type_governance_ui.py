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
    block = block.split("</div></div>", 1)[0]
    for node_id in ("tgSec", "tgDs", "tgMsg", "tgCov", "tgList"):
        assert 'id="' + node_id + '"' in block, f"治理区缺 #{node_id}"
    for act in ("scan", "propose", "bulk", "export", "import", "refresh",
                "rebuild", "approve", "ignore", "unknown"):
        assert 'data-tgact="' + act + '"' in fw, f"治理区缺动作 {act}"
    # 🔴 独立前缀：不要和计划/挖掘的委托串线。
    assert 'const tAct = e.target.closest("[data-tgact]");' in fw
    assert "FW._tgAction(tAct.dataset.tgact, tAct);" in fw


def test_opening_dialog_reads_governance_list():
    fw = _fw()
    assert "FW.loadTypeGovernanceSection(true);" in fw
    assert 'fetch("/api/v1/investigation/type-governance" + q' in fw
    assert "/type-governance/coverage?datasource_id=" in fw
    assert 'fetch("/api/v1/investigation/datasources"' in fw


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
    assert '\'<div class="tg-item" data-raw="\' + escHtml(raw) + \'"\' in fw'
    assert 'escHtml(label) + \'"></label>\'' in fw
    assert 'escHtml(reason)' in fw
    assert "escHtml(row.raw_name || \"—\")" in fw


def test_type_list_uses_wide_screen_space():
    """类型治理不是小弹层：宽屏两列、列表高度跟随视口。"""
    css = CSS.read_text(encoding="utf-8")
    block = css.split(".tg-list{", 1)[1].split("}", 1)[0]
    assert "max-height:min(54vh,600px)" in block, "类型清单还是固定小高度"
    assert "@media (min-width:980px){" in css
    wide = css.split("@media (min-width:980px){", 1)[1]
    assert "repeat(2,minmax(0,1fr))" in wide, "宽屏没有用两列展示类型"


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
    for node_id in ("gateSec", "gateMsg", "gateDays", "gateMode", "gateKm"):
        assert 'id="' + node_id + '"' in block, f"硬门区缺 #{node_id}"
    for mode in ("radius", "district", "off"):
        assert '<option value="' + mode + '">' in block
    assert "（天，0 = 不限）" in fw
    assert "0 = 不限" in block
    assert "FW.loadGateSection(true);" in fw
    assert 'fetch("/api/v1/investigation/gate"' in fw
    assert 'method: "PUT", credentials: "same-origin"' in fw
    assert "max_days: days, space_mode: mode, space_km: km" in fw
    # 🔴 `Number(g.max_days) || 180` 会把 0 吞回默认。
    assert "String(Number(g.max_days) || 0)" in fw
