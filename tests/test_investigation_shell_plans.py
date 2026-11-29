"""研判壳「自动研判」（2026-11-28，从智能调度搬进来的第 2 页）。

## 为什么钉这几条

这是壳里**第二个可写页**（第一个是工作台的簇处置）。可写页的红线不是"能点通"，
而是**别把状态说错**：

1. **接不接线有三处**（nav / views / LOADERS）—— 少一处都**静默**。
2. **`last_status = ""` 是「还没触发过」**，⛔ 画成「上次成功」。空字符串在 JS 里是
   falsy，任何 `if (p.last_status === "ok")` 之外的兜底写法都会落到"成功"那一支。
3. **切换启用态必须发整条计划**：服务端 `upsert_plan` 是**整条替换**，
   只发 `{enabled:false}` 会把问题/起始实体/触发时间一起清空 —— 而且**回 200**。
4. **删除是两段式**（第一下进「确认删除？」，第二下才真删）。
5. **试跑 `started=false` 是「上一次还在跑」**，⛔ 说成"已开始"。
6. **保存失败不收面板**：用户填的东西必须还在。
"""

from __future__ import annotations

import re
from pathlib import Path

SHELL = Path("src/octoever/static/investigation-dist")
LIVE = SHELL / "packs/police/live.js"
VIEWS = SHELL / "packs/police/views.js"
MANIFEST = SHELL / "packs/police/manifest.js"
INDEX = SHELL / "index.html"
OPS = SHELL / "framework/inv-ops.js"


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


def test_plans_page_is_wired_in_all_three_places():
    assert "plans" in _nav_ids(), "导航里没有自动研判"
    assert "plans" in _page_ids(), (
        "`views.js` 没有 plans 页 —— `FW.switch` 会静默回首页")
    assert "plans" in _loader_ids(), (
        "`LOADERS` 没有 plans —— 点进去只会停在「正在载入…」")
    assert "plans" in _src(INDEX).split("data-live-pages=", 1)[1][:140], (
        "index.html 的 data-live-pages 没列 plans")


def test_page_skeleton_has_no_demo_plans():
    page = _src(VIEWS).split("plans() {", 1)[1].split("},", 1)[0]
    assert "正在载入" in page
    assert not re.search(r"\d", page), "骨架页里出现了数字（会被当成真实计划读）"
    assert "cron" not in page, "骨架页里出现了触发时间（像一条真计划）"


def test_plans_read_the_plans_endpoints():
    src = _src(OPS)
    assert 'requestJSON("/api/v1/investigation/plans")' in src
    assert '"/api/v1/investigation/plans/" + encodeURIComponent(p.id) + "/run"' in src
    assert '"/api/v1/investigation/plans/" + encodeURIComponent(p.id)' in src, (
        "删除没打到 /plans/{id}")


def test_never_triggered_is_not_last_success():
    """`last_status = ""` ⇒ 等待首次触发（⛔ 落进"成功"那一支）。"""
    src = _src(OPS)
    assert 'if (plan.last_status === "ok") return { text: "上次成功"' in src
    assert 'if (plan.last_status === "failed") return { text: "上次失败"' in src
    assert 'return { text: "等待首次触发", cls: "" };' in src
    block = src.split("function planStatus(plan)", 1)[1].split("\n}", 1)[0]
    assert "else" not in block, "用了 else 兜底 —— 空状态会落进某个分支"


def test_toggle_sends_the_whole_plan():
    """服务端是 upsert（整条替换）：只发 enabled ⇒ 起始实体/问题被静默清空。"""
    src = _src(OPS)
    assert "planPayload(p, { enabled: !(p.enabled !== false) })" in src, (
        "切换启用态没走 planPayload —— 会把其它字段一起清掉")
    payload = src.split("function planPayload(plan, extra)", 1)[1].split("\n}", 1)[0]
    for key in ("name", "question", "cron", "seeds", "max_runs_per_day"):
        assert key + ":" in payload, "planPayload 漏了 %s" % key


def test_run_reports_started_false_honestly():
    src = _src(OPS)
    assert "j && j.started" in src
    assert "上一次还在跑" in src, "started=false 没有如实说「上一次还在跑」"
    assert "已开始试跑" in src


def test_delete_is_two_step():
    src = _src(OPS)
    assert "if (st.armed !== p.id) {" in src, "删除不是两段式（一下就没）"
    assert "确认删除？" in src


def test_save_failure_keeps_the_form():
    src = _src(OPS)
    save = src.split("async function save()", 1)[1].split("\n  function openForm", 1)[0]
    catch = save.split("} catch (e) {", 1)[1]
    assert "st.form = null" not in catch, "保存失败时把表单收掉了 —— 用户填的内容全没了"
    assert "st.form = null" in save.split("} catch (e) {", 1)[0], (
        "保存成功时没有收起表单")


def test_error_path_syncs_typed_input_before_repaint():
    """`paintForm()` 是整块重画 —— 不先从 DOM 同步，一次报错就把人填的清了。"""
    src = _src(OPS)
    save = src.split("async function save()", 1)[1]
    before_validate = save.split("if (!name)", 1)[0]
    assert "syncForm();" in before_validate, (
        "save() 没先 syncForm() —— 校验/保存失败重画后用户填的内容会消失")
    sync = src.split("function syncForm()", 1)[1].split("\n  }", 1)[0]
    for sel in ('formValue("#plName")', 'formValue("#plQuestion")', 'formValue("#plCron")'):
        assert sel in sync, "syncForm 漏了 %s" % sel


def test_read_error_with_no_plans_is_not_no_plans():
    """读失败且一条都没有 ⇒ 明说「没读到」，⛔ 落进「还没有计划」。"""
    src = _src(OPS)
    block = src.split("if (!st.items.length) {", 1)[1].split("if (!st.items.length) {", 1)[0]
    assert "if (st.err) {" in block
    assert "这不等于「没有计划」" in block


def test_plan_data_range_is_carried_everywhere():
    """🆕 数据范围（最近 N 天，0 = 不限）：表单 / 卡片 / **两处**请求体都要带上。

    🔴 少一处就是**静默丢值**：`planPayload` 与保存体都是整条 upsert（服务端
    `clean_plan` 缺键 ⇒ 0）—— 漏了 `recent_days`，范围静默变回「不限」，回 200。
    🔴 `0` 是合法值（不限），⛔ 判成"没填"。
    """
    src = _src(OPS)
    assert 'id="plRecent"' in src, "计划表单里没有「数据范围」输入框"
    assert 'formValue("#plRecent")' in src, "syncForm 没同步数据范围（一次报错就清空）"
    assert "recent: 0," in src, "blankForm 没有数据范围的默认值"
    assert "recent: Number(p.recent_days) || 0," in src, (
        "formFromPlan 没有回填数据范围（编辑一次就把它清成 0）")
    payload = src.split("function planPayload(plan, extra)", 1)[1].split("\n}", 1)[0]
    assert "recent_days:" in payload, (
        "planPayload 漏了 recent_days —— 切换启用态会把数据范围清成「不限」")
    assert "recent_days: recent," in src, "保存请求体漏了 recent_days"
    assert "范围：" in src, "计划卡片上没有显示数据范围（设置写了看不见）"


def test_daily_cap_counts_trial_runs():
    src = _src(OPS)
    assert "按台账计，试跑也算" in src, "每天上限的口径没写清（试跑也算）"
    assert "执行身份是计划的创建者" in src
    assert "只跑不推送" in src, "v1 不推送这件事没写在页面上"


MUTATIONS = [
    ("P1 导航加了自动研判、页面没加（点进去静默回首页）",
     "src/octoever/static/investigation-dist/packs/police/views.js",
     "  plans() {\n    return '<div class=\"empty\">自动研判：正在载入…</div>';\n  },\n",
     "",
     "tests/test_investigation_shell_plans.py::"
     "test_plans_page_is_wired_in_all_three_places"),

    ("P2 从没触发过的计划画成「上次成功」",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     '  return { text: "等待首次触发", cls: "" };',
     '  return { text: "上次成功", cls: "green" };',
     "tests/test_investigation_shell_plans.py::"
     "test_never_triggered_is_not_last_success"),

    ("P3 切换启用态只发 enabled（其余字段被静默清空）",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     "planPayload(p, { enabled: !(p.enabled !== false) })",
     "JSON.stringify({ id: p.id, enabled: !(p.enabled !== false) })",
     "tests/test_investigation_shell_plans.py::test_toggle_sends_the_whole_plan"),

    ("P4 删除一下就没（没有确认态）",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     "    if (st.armed !== p.id) {",
     "    if (false) {",
     "tests/test_investigation_shell_plans.py::test_delete_is_two_step"),

    ("P5 试跑还在跑时说成「已开始」",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     "      st.ok = j && j.started",
     "      st.ok = true",
     "tests/test_investigation_shell_plans.py::"
     "test_run_reports_started_false_honestly"),

    ("P7 报错重画前不同步 DOM（用户填的内容被清掉）",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     "    if (!st.form) return;\n    syncForm();",
     "    if (!st.form) return;",
     "tests/test_investigation_shell_plans.py::"
     "test_error_path_syncs_typed_input_before_repaint"),

    ("P8 读失败且没计划 ⇒ 说成「还没有计划」",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     "      if (st.err) {",
     "      if (false) {",
     "tests/test_investigation_shell_plans.py::"
     "test_read_error_with_no_plans_is_not_no_plans"),

    ("P6 加载器注册丢了（骨架永远不重画）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    plans: loadPlans,",
     "",
     "tests/test_investigation_shell_plans.py::"
     "test_plans_page_is_wired_in_all_three_places"),

    # ── 数据范围（最近 N 天，2026-11-29）──────────────────────
    ("P9 切换启用态丢了数据范围（整条替换 ⇒ 静默变回「不限」）",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     "    recent_days: Number(plan.recent_days) || 0,\n",
     "",
     ("tests/test_investigation_shell_plans.py::"
      "test_plan_data_range_is_carried_everywhere")),

    ("P10 保存请求体丢了数据范围（编辑保存后范围归零）",
     "src/octoever/static/investigation-dist/framework/inv-ops.js",
     "      recent_days: recent,\n",
     "",
     ("tests/test_investigation_shell_plans.py::"
      "test_plan_data_range_is_carried_everywhere")),
]
