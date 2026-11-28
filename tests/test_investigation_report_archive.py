"""研判壳「报告库」= 运行档案（2026-11-28，主从两栏改版）。

## 判定的是什么

三个行业包（公安 / 金融 / 港口）的 `live.js` 把 `views.js` 里那份**写死的演示报告**
整块换成**本空间的运行台账**：

- 左列 `GET /api/v1/reports/runs`（列表：状态 / 触发 / 期次 / 缺口三态 / 产物）；
- 右列 `GET /api/v1/reports/runs/{id}`（明细：逐章节、逐槽位证据 + 缺口清单）；
- 右列**只放台账**：报告正文与下载在「报告」屏，这里没有正文可取。

## 五条不许回退

1. **缺口三态**：`null` = 不知道（旧记录）· `0` = 无缺口 · `>0` = 几项。
   ⛔ 别写成 `gap_count || 0` —— 旧记录会被画成「无缺口」。
2. **状态不合并**：`ok/partial/failed` 三个词、三条色档；未知状态原样显示。
3. **读不出来就说读不出来**：`sections_error` / `sections_truncated` /
   `alerts_error` 各自如实转述，⛔ 吞成空数组（那会读成「每个槽位都成功了」）。
4. **空列表不断言「还没有记录」**：`list_runs` 读失败也返回空列表，两种可能都要写。
5. **不编正文**：右列没有报告结论；「结论可溯源」这类演示标签必须消失。

变异 R1~R6 见文件尾。
"""

from __future__ import annotations

import re
from pathlib import Path

SHELL = Path("src/octoever/static/investigation-dist/packs")
PACKS = {"port": SHELL / "port/live.js",
         "finance": SHELL / "finance/live.js",
         "police": SHELL / "police/live.js"}


def _code(path: Path) -> str:
    """去掉注释 —— 注释里会解释「结论可溯源」为什么必须撤掉。"""
    src = path.read_text(encoding="utf-8")
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", src)


def _slice(src: str, start: str, end: str, name: str) -> str:
    a = src.index(start)
    b = src.index(end, a)
    assert a < b, f"{name} 的切片边界不对"
    return src[a:b]


# ── 两端接口 ─────────────────────────────────────────────────────────

def test_all_packs_read_run_detail_not_only_list():
    for name, path in PACKS.items():
        code = _code(path)
        assert '"/api/v1/reports/runs?limit=30"' in code, (
            f"{name} 没读运行记录列表")
        assert '"/api/v1/reports/runs/" + encodeURIComponent(r.id)' in code, (
            f"{name} 没读单条运行明细 —— 右栏就只能显示列表里那几个字段，"
            "逐槽位证据（取到几行 / 缺口原因）拿不到")


def test_report_page_replaces_the_demo_wholesale():
    """views.js 里有一份写死的演示报告（标题 + 结论 + 「结论可溯源」）。

    按 `#previewBody` 是否存在决定「要不要重画」，会留下左边那份假列表。
    """
    for name, path in PACKS.items():
        code = _code(path)
        assert "container.innerHTML =\n      '<div class=\"grid rp-grid\">" in code, (
            f"{name} 的报告页没有整块重画 —— 演示报告会留在屏上")
        assert "结论可溯源" not in code, f"{name} 还留着「结论可溯源」演示标签"


# ── 三态 / 状态 / 错误 ───────────────────────────────────────────────

def test_gap_count_is_tri_state():
    for name, path in PACKS.items():
        code = _code(path)
        assert "if (r.gap_count === null || r.gap_count === undefined) {" in code, (
            f"{name} 的缺口没有三态判断 —— `null` 会被画成 0（旧记录看起来完美）")
        assert "缺口未知" in code, f"{name} 没有「缺口未知」这一档文案"
        assert "r.gap_count || 0" not in code, (
            f"{name} 用了 `gap_count || 0`：`null` 被当 0")
        assert "Number(r.gap_count) > 0" in code, (
            f"{name} 没有把「有缺口」与「无缺口」分开")


def test_status_has_three_distinct_tones():
    for name, path in PACKS.items():
        code = _code(path)
        assert ('{ ok: "green", partial: "amber", failed: "red" }') in code, (
            f"{name} 的状态色档被合并了 —— 三种结果看起来一样")
        assert 'const STATUS_TEXT = { ok: "全部取到", partial: "有缺口", failed: "一个都没取到" }' in code, (
            f"{name} 的状态文案不是三档")
        assert code.count('|| "状态未知"') == 2, (
            f"{name} 对未知状态给了默认色/默认成功文案（⛔ 猜）——"
            "列表与右栏标题各要一处「状态未知」")


def test_detail_errors_are_surfaced():
    for name, path in PACKS.items():
        code = _code(path)
        assert "if (d.sections_error) {" in code, (
            f"{name} 吞掉了 `sections_error` —— 坏证据会读成「没有证据」")
        assert "d.sections_truncated" in code, (
            f"{name} 没说证据被截断（明细可能不全）")
        assert "if (d.alerts_error) {" in code, (
            f"{name} 吞掉了 `alerts_error` —— 缺口清单读失败会读成「没有缺口」")
        assert "不会用演示证据补上" in code, (
            f"{name} 明细读取失败时没有写明「不补演示数据」")


def test_empty_list_keeps_both_possibilities():
    """`list_runs` 读失败也返回空列表 ⇒ 空态 ⛔ 断言「还没有记录」。"""
    for name, path in PACKS.items():
        code = _code(path)
        assert "可能还没生成过，也可能服务端读取失败" in code, (
            f"{name} 的空态把「读失败」说成了「还没有记录」")


# ── 外观 / 一致性 ────────────────────────────────────────────────────

def test_report_style_uses_tokens_only():
    for name, path in PACKS.items():
        code = _code(path)
        css = _slice(code, "function injectReportStyle()", "function reportRowHTML",
                     name)
        hit = re.search(r"#[0-9a-fA-F]{3,8}\b", css)
        assert not hit, f"{name} 的报告库样式里有裸色值：{hit.group(0)}（暗色翻不过去）"
        assert "--surface-2" in css, (
            f"{name} 的槽位卡没有用 `--surface-2`（与卡底同 token ⇒ 静默消失）")


def test_three_packs_render_the_same_archive():
    """三个包的报告档案必须是同一份实现 —— 各写一套必然会漂移。"""
    bodies = {}
    for name, path in PACKS.items():
        code = _code(path)
        bodies[name] = _slice(code, "function runBodyHTML(d) {",
                              "async function loadReports(container) {", name)
    first = bodies["port"]
    for name in ("finance", "police"):
        assert bodies[name] == first, (
            f"{name} 的报告档案渲染与 port 不一致 —— 三包共用一份形状")


def test_report_loader_only_calls_helpers_every_pack_has():
    """🔴 公安包**没有** `injectStyle()`（只有 ov/wb 两个专用注入器）。

    三个包的报告块是同一份实现 ⇒ 里面只能调三包都有的函数。调包内专用助手
    在 port/finance 正常、在 police 直接 `ReferenceError`，而 `node --check` 看不出来。
    """
    for name, path in PACKS.items():
        code = _code(path)
        tail = code.split("async function loadReports(container) {", 1)[1]
        assert "injectStyle();" not in tail, (
            f"{name} 的报告 loader 调了 `injectStyle()` —— 公安包没有这个函数，"
            "报告页会直接 ReferenceError")
        css = _slice(code, "function injectReportStyle()", "function reportRowHTML", name)
        assert ".rp-grid .sk{" in css and "@keyframes rp-shine" in css, (
            f"{name} 的报告库没有自带骨架样式 —— 直接以报告页开屏时列表是空白")


def test_police_wires_reports_loader():
    code = _code(PACKS["police"])
    assert "reports: loadReports," in code, "公安包没把报告页接上 loadReports"
    assert "reports: load," not in code, "公安包还挂着旧的报告 loader"


MUTATIONS = [
    ("R1 缺口退回两态（`null` 画成 0）",
     "src/octoever/static/investigation-dist/packs/port/live.js",
     "    if (r.gap_count === null || r.gap_count === undefined) {",
     "    if (false) {",
     "tests/test_investigation_report_archive.py::test_gap_count_is_tri_state"),

    ("R2 右栏退回只读列表（取不到逐槽位证据）",
     "src/octoever/static/investigation-dist/packs/port/live.js",
     '    getJSON("/api/v1/reports/runs/" + encodeURIComponent(r.id)).then(function (d) {',
     '    getJSON("/api/v1/reports/runs").then(function (d) {',
     "tests/test_investigation_report_archive.py::test_all_packs_read_run_detail_not_only_list"),

    ("R3 证据读坏被吞成「没有证据」",
     "src/octoever/static/investigation-dist/packs/port/live.js",
     "    if (d.sections_error) {",
     "    if (false) {",
     "tests/test_investigation_report_archive.py::test_detail_errors_are_surfaced"),

    ("R4 三种状态合并成同一色档",
     "src/octoever/static/investigation-dist/packs/port/live.js",
     '    return ({ ok: "green", partial: "amber", failed: "red" })[st] || "";',
     '    return ({ ok: "green", partial: "green", failed: "green" })[st] || "";',
     "tests/test_investigation_report_archive.py::test_status_has_three_distinct_tones"),

    ("R5 空态断言「还没有记录」（读失败被说成没数据）",
     "src/octoever/static/investigation-dist/packs/port/live.js",
     '          "可能还没生成过，也可能服务端读取失败（该接口两种情况返回值一样）。<br>" +',
     '          "还没有生成过报告。<br>" +',
     "tests/test_investigation_report_archive.py::test_empty_list_keeps_both_possibilities"),

    ("R7 报告 loader 调公安包没有的 injectStyle（报告页 ReferenceError）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    injectReportStyle();\n    // 🔴 无条件整块重画",
     "    injectStyle();\n    injectReportStyle();\n    // 🔴 无条件整块重画",
     "tests/test_investigation_report_archive.py::test_report_loader_only_calls_helpers_every_pack_has"),

    ("R6 报告库样式写裸色值（暗色翻不过去）",
     "src/octoever/static/investigation-dist/packs/port/live.js",
     '      ".rp-alert{background:var(--tag-red-bg);border-left:3px solid var(--red);color:var(--red);" +',
     '      ".rp-alert{background:var(--tag-red-bg);border-left:3px solid var(--red);color:#b03a2e;" +',
     "tests/test_investigation_report_archive.py::test_report_style_uses_tokens_only"),
]
