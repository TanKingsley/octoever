"""研判图谱页的证据包导出（2026-11-29「研判工作台」并入「研判图谱」后）。

## 为什么在本文件里钉

工作台与图谱页原本调同一个 `/api/v1/entity-graph/query`、产出同一份
步骤 / 图 / 结论 —— 用户判定「没啥区别啊」。合并后导航只剩「研判图谱」，
原先只有工作台才有的 **证据包 zip 导出** 搬进「研判结论」卡（原「这次运行」）。
判据必须钉住四条**静默错**：

1. **跑之前就能导出** —— 没拿到 `done` 就导出，包里少最后几步，
   而 zip 照样能下载、manifest 照样有值（没有任何一处会报错）。
2. **新一次开跑不清上一轮 `gs.done`** —— 旧按钮导出旧包。
3. **导出体只带图不带步骤** —— `validate_payload` 只验「steps 是数组」，
   `steps: []` 与「真的一步没跑」形状相同 ⇒ 包缺步骤但 200。
4. **导出失败不吭声** —— 用户以为包下了；按钮还必须从「打包中…」恢复，
   否则下次点不动。
"""

from __future__ import annotations

from pathlib import Path

LIVE = Path("src/octoever/static/investigation-dist/packs/police/live.js")


def _src() -> str:
    return LIVE.read_text(encoding="utf-8")


def _export() -> str:
    return _src().split("async function exportEvidencePack(done, btn, noteEl) {", 1)[1].split(
        "/* 总览（2026-11-29 两次改版）", 1)[0]


def _graph_page() -> str:
    return _src().split("async function loadGraphPage(container)", 1)[1].split(
        "// ── 页切换：只接管已接真数据的页", 1)[0]


def test_export_uses_the_done_payload_verbatim():
    src = _src()
    assert '"/api/v1/entity-graph/export"' in src, "壳没有调证据包导出端点"
    assert "body: JSON.stringify(evidencePayload(done))" in src, (
        "导出体不是由 done 载荷生成 —— 屏上文字没有 steps / brief，导出会缺内容")
    # 步骤表要带 intent（负证据可对回「当时想查什么」）与 gate/code。
    assert 'intent: s.intent || "", sql: s.sql || "",' in src
    assert 'gate: (s.verdict && s.verdict.gate) || s.gate || "",' in src
    # 摘要原样进包（没有摘要时由服务端如实写「未携带」，⛔ 前端补一份）。
    assert 'brief: done.brief || "",' in src


def test_export_button_only_exists_after_done():
    """按钮渲染在 `paintConcl` 里，而那一栏只有 `done` 才有内容。

    静态骨架里出现它 ⇒ 跑之前就能导出半份包（下载成功、内容缺步骤）。
    """
    src = _src()
    assert "if (!done) return;" in _export(), (
        "导出函数没挡住空 done —— 会拿上一轮/空包去 POST")
    concl = src.split("function paintConcl() {", 1)[1].split("\n    }", 1)[0]
    assert 'data-gp="zip"' in concl, "「研判结论」卡里没有证据包导出按钮"
    assert 'id="gpOutNote"' in concl, "导出失败没有可显示的落点"
    assert 'exportEvidencePack(gs.done, g, q("#gpOutNote"));' in src, (
        "导出按钮没接到导出函数（点了没反应）")
    page = _graph_page().split("container.innerHTML =", 1)[1].split("const q =", 1)[0]
    assert 'data-gp="zip"' not in page, (
        "导出按钮写进了静态骨架 ⇒ 跑之前就能导出缺步骤的包")


def test_new_run_clears_previous_done():
    src = _src()
    reset = src.split("function resetRunState() {", 1)[1].split("\n    }", 1)[0]
    assert "gs.done = null;" in reset, (
        "重跑没有清 gs.done —— 旧结论卡里的导出按钮会导出上一轮")


def test_brief_download_requires_a_real_brief():
    src = _src()
    assert 'if (d.brief && String(d.brief).trim()) {' in src, (
        "摘要为空时仍渲染下载按钮（得到一个只有文件名的空 md）")
    assert '"研判摘要-"' in src


def test_export_failure_is_visible_and_button_recovers():
    exp = _export()
    assert 'noteEl.textContent = "导出失败："' in exp, "导出失败没有写到屏上"
    assert 'btn.textContent = "打包中…";' in exp
    assert 'btn.textContent = "导出证据包（zip）";' in exp, (
        "导出结束没把按钮字恢复（下次会一直显示「打包中…」）")


def test_no_workbench_leftovers():
    """工作台代码已删干净；半留（函数在、入口没了）会让下一个人把它接回来。"""
    src = _src()
    for name in ("wbChart", "wbDone", "wbDecisions", "startRun(", "loadWorkbench",
                 "exportWbPack", "injectWorkbenchStyle"):
        assert name not in src, "工作台残留：%s" % name


MUTATIONS = [
    ("W1 导出函数不挡空 done（拿上一轮/空包去 POST）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "    if (!done) return;\n",
     "",
     "tests/test_investigation_shell_workbench_actions.py::"
     "test_export_button_only_exists_after_done"),

    ("W2 重跑不清上一轮 done（旧按钮导出旧包）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "      gs.done = null;\n",
     "",
     "tests/test_investigation_shell_workbench_actions.py::"
     "test_new_run_clears_previous_done"),

    ("W3 导出体丢掉取证摘要",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '      brief: done.brief || "",',
     '      brief: "",',
     "tests/test_investigation_shell_workbench_actions.py::"
     "test_export_uses_the_done_payload_verbatim"),

    ("W4 导出按钮写进静态骨架（跑之前就能导出）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '\'<div class="gp-note" id="gpNote"></div>\' +',
     '\'<button type="button" class="btn sm" data-gp="zip">导出证据包（zip）</button>\' +\n'
     '          \'<div class="gp-note" id="gpNote"></div>\' +',
     "tests/test_investigation_shell_workbench_actions.py::"
     "test_export_button_only_exists_after_done"),
]
