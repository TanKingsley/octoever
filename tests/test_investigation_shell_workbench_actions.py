"""研判壳「工作台」上的两个写动作（2026-11-28，把调度内的能力搬进壳）。

## 为什么在本文件里钉

这两块以前只在调度（Vue「研判图谱」）里有：证据包导出 / 取证摘要下载 / 候选簇处置。
壳的工作台只能跑图、看结论 —— 用户看完图要处置或导出，还得回调度。
现在它们在**同一个工作台**里，判据必须钉住四条**静默错**：

1. **导出条跑之前就露出来** —— 还没拿到 `done` 就点导出，包里少最后几步，
   而 zip 照样能下载、manifest 照样有值（没有任何一处会报错）。
2. **新一次开跑不清上一轮** —— 旧按钮导出旧包、旧处置记在新图上。
3. **导出体只带图不带步骤** —— `validate_payload` 只验「steps 是数组」，
   `steps: []` 与「真的一步没跑」形状相同 ⇒ 包缺步骤但 200。
4. **处置读取失败画成「待确认」** —— 把未知说成未判（与 Vue 侧同一条纪律）。
"""

from __future__ import annotations

from pathlib import Path

LIVE = Path("src/octoever/static/investigation-dist/packs/police/live.js")


def _src() -> str:
    return LIVE.read_text(encoding="utf-8")


def test_export_uses_the_done_payload_verbatim():
    src = _src()
    assert '"/api/v1/entity-graph/export"' in src, "壳没有调证据包导出端点"
    assert "body: JSON.stringify(evidencePayload(wbDone))" in src, (
        "导出体不是由 done 载荷生成 —— 屏上文字没有 steps / brief，导出会缺内容")
    # 步骤表要带 intent（负证据可对回「当时想查什么」）与 gate/code。
    assert 'intent: s.intent || "", sql: s.sql || "",' in src
    assert 'gate: (s.verdict && s.verdict.gate) || s.gate || "",' in src
    # 摘要原样进包（没有摘要时由服务端如实写「未携带」，⛔ 前端补一份）。
    assert 'brief: done.brief || "",' in src


def test_export_bar_stays_hidden_until_a_run_finishes():
    src = _src()
    assert "'<div class=\"wb-out\" id=\"wbOut\" hidden>'" in src, (
        "导出条默认可见 —— 跑之前点导出会得到少步骤的包")
    block = src.split("if (doneEvent) {", 1)[1].split("} else {", 1)[0]
    assert "showWbOut(doneEvent);" in block, (
        "导出条只在 done 分支里出现（流结束了但没收到结束帧 ⇒ 不给导出）")
    # 新一次开跑必须清掉上一轮（按钮与 done 一起）。
    assert "    wbDone = null;\n    wbDecisions = {};" in src, (
        "重跑没有清 wbDone —— 旧按钮会导出旧包")


def test_brief_download_requires_a_real_brief():
    src = _src()
    assert ("if (!wbDone || typeof wbDone.brief !== \"string\" || !wbDone.brief.trim()) return;"
            in src), "摘要为空时仍允许下载（得到一个只有文件名的空 md）"
    assert "wbDone.request_id" in src, (
        "摘要文件名没带 request_id —— 与审计对账时对不上")
    assert '"研判摘要-" + stamp + ".md"' in src


def test_cluster_decisions_are_writable_from_the_shell():
    src = _src()
    assert '"/api/v1/investigation/clusters/decision"' in src, "壳不能写簇处置"
    assert '"/api/v1/investigation/clusters/decisions/"' in src, (
        "壳没有「转待核」路径（DELETE）")
    assert 'body: JSON.stringify({ cluster_id: cid, decision: decision, note: "" })' in src
    assert 'const WB_DECISION_TEXT = { confirmed: "已确认并案", excluded: "已排除" };' in src
    # 处置区随 done 的候选簇生成，且读的是这批簇各自的判断。
    assert '"/api/v1/investigation/clusters/decisions?cluster_ids=" +' in src
    assert "renderClusterActs(doneEvent);" in src


def test_read_failure_is_not_painted_as_pending():
    src = _src()
    assert "wbDecOk = false;" in src, "处置读取失败没有三态标记"
    assert '"处置读取失败"' in src
    assert '(wbDecOk ? esc(WB_DECISION_TEXT[dec] || "待确认") : "处置读取失败")' in src, (
        "读失败时仍画「待确认」—— 把未知说成未判")


def test_decision_handler_is_rebound_not_stacked():
    """`addEventListener` 每画一次加一个 ⇒ 点一次判三次。用 `onclick` 覆盖。"""
    src = _src()
    assert "box.onclick = function (e) {" in src
    assert 'box.addEventListener("click"' not in src


MUTATIONS = [
    ("W1 重跑不清上一轮 done（旧按钮导出旧包）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    wbDone = null;\n    wbDecisions = {};",
     "    wbDecisions = {};",
     "tests/test_investigation_shell_workbench_actions.py::"
     "test_export_bar_stays_hidden_until_a_run_finishes"),

    ("W2 处置读取失败画成「待确认」（未知说成未判）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "      wbDecisions = {};\n      wbDecOk = false;",
     "      wbDecisions = {};\n      wbDecOk = true;",
     "tests/test_investigation_shell_workbench_actions.py::"
     "test_read_failure_is_not_painted_as_pending"),

    ("W3 导出体丢掉取证摘要",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      brief: done.brief || "",',
     '      brief: "",',
     "tests/test_investigation_shell_workbench_actions.py::"
     "test_export_uses_the_done_payload_verbatim"),

    ("W4 导出条默认露出（跑之前就能导出）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '\'<div class="wb-out" id="wbOut" hidden>\' +',
     '\'<div class="wb-out" id="wbOut">\' +',
     "tests/test_investigation_shell_workbench_actions.py::"
     "test_export_bar_stays_hidden_until_a_run_finishes"),
]
