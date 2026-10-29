r"""看板报告「不许裸算」（BR-2）—— 判据只钉**会骗人的那几处**。

### 这个文件守的不是"好看"，是"别把算错的数当真话发出去"

看板报告 = 草稿件：选 N 张卡 → 提示词模板 → 裸 LLM 拼成一段文字（`board.html` 的
`generateMultiReport`）。它跟「智能调度 › 报告」那条正式件的区别不是排版，是**数据完整性**：

· 正式件有骨架、证据链、逐槽位缺口、归档；草稿件**只喂每卡前 30 行**，而服务端
  `db/executor.py` 自己也已经截断过（`row_count=len(rows)`、`truncated` 只表示"还有更多"，
  **确切总数谁都不知道**）。
· 于是模型很容易把"前 30 行"当全量，自己算合计/占比/同比 —— 报告看起来像模像样，**数全错**，
  而且页面上没有任何东西会红。

所以四条判据打在四个"沉默失败"上：
① 提示词里有没有硬闸（⛔ 不许计算）；② 每卡的数据完整性有没有如实说；③ 调用失败会不会
被写成「生成完成」（旧版就是这样）；④ 元信息（生成时间/来源/未经核对）是否进**正文**
（进页脚等于导出的文件里没有它）。

### 为什么断言要**抽函数体**再判，而不是 `in` 整份页面

`false-green-test-traps` 第 32 条：判「不发 X / 没有 X」却全文件 grep ⇒ 注释里提一句就永远绿。
本文件先把目标函数**按大括号配对抽出来**，再在函数体内判；断言前还会剥掉 JS 注释
（`_NO_CALC` 那段的注释里就写着 `_NO_CALC` 这个名字，不剥会让"有没有拼进 prompt"恒绿）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_PAGE = _REPO / "src" / "octoever" / "static" / "board.html"


def _text() -> str:
    return _PAGE.read_text(encoding="utf-8")


def _strip_js_comments(src: str) -> str:
    """剥 `//…` 与 `/*…*/`（够用即可：目标函数里没有 `http://` 这类串）。"""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)//[^\n]*$", "", src)


def _fn(name: str) -> str:
    """按大括号配对抽出 `name(...) { … }` 的函数体（含函数头）。"""
    src = _text()
    m = re.search(r"(?m)^\s*(?:async\s+)?" + re.escape(name) + r"\s*\([^)]*\)\s*\{", src)
    assert m, f"board.html 里找不到函数 {name}()"
    i, depth = m.end() - 1, 0
    while i < len(src):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return _strip_js_comments(src[m.start():i + 1])
        i += 1
    raise AssertionError(f"函数 {name}() 的大括号没配对")


def _state_block() -> str:
    """`_NO_CALC` 那段硬闸原文（多行字符串拼接，取它后面的定长窗口即可）。"""
    src = _text()
    assert "_NO_CALC:" in src, "找不到 _NO_CALC 声明"
    return src[src.index("_NO_CALC:"):src.index("_NO_CALC:") + 1400]


# ═══════════════════════════════════════════════════════════
# ① 硬闸：⛔ 不许计算 —— 必须**追加**在模板替换之后，而不是指望模板里写了
# ═══════════════════════════════════════════════════════════
def test_the_report_prompt_carries_a_hard_no_calculation_gate():
    body = _fn("generateMultiReport")
    assert "prompt += state._NO_CALC;" in body, "报告提示词没有拼上硬闸"

    # 顺序也要钉：模板是用户可编辑的，`{sections}` 里可能有任何东西 ⇒ 硬闸必须排在
    # 模板替换**之后**，否则用户模板里一句"按你的习惯来"就能把它盖过去。
    gate = body.index("prompt += state._NO_CALC;")
    subst = body.index(".replace(/\\{sections\\}/g, sections)")
    assert gate > subst, "硬闸插在模板替换之前 ⇒ 会被用户模板覆盖"

    guard = _state_block()
    for must in ("不许做任何计算", "不许估、不许按比例外推", "「全量」「所有」「总计」"):
        assert must in guard, f"硬闸少了这一条：{must}"


# ═══════════════════════════════════════════════════════════
# ② 数据完整性：每卡都要说"你看到的只是几行"，且不许编总数
# ═══════════════════════════════════════════════════════════
def test_each_card_discloses_how_much_data_the_model_actually_saw():
    body = _fn("generateMultiReport")
    assert "state._cardDataNote(c)" in body, "每卡的数据完整性说明没有进提示词"
    assert "state._ROW_CAP" in body, "报告没按 _ROW_CAP 切片（写死的数字会与说明对不上）"
    assert "slice(0,30)" not in body, "又写死成了 30（改 _ROW_CAP 时说明就与切片脱钩）"

    note = _fn("_cardDataNote")
    # 🔴 `row_count` 是**已返回**的行数：服务端截断时总数未知 ⇒ 只许说"未知"，⛔ 不许编
    assert "确切总数未知" in note, "服务端截断时没有如实说「总数未知」"
    assert "服务端行数未知" in note, "缓存路径（没有 row_count）没有如实说「未知」"
    assert "未截断" in note, "未截断时应该明确说未截断"


# ═══════════════════════════════════════════════════════════
# ③ 失败不许写成成功 —— 旧版 500 会显示「生成完成」+ 空报告
# ═══════════════════════════════════════════════════════════
def test_a_failed_call_never_claims_the_report_was_generated():
    body = _fn("generateMultiReport")
    assert re.search(r"if \(!r\.ok\)\s*state\.reportText = '生成失败", body), \
        "没有按 r.ok 分流 ⇒ 500 时正文会是空的却写着成功"
    assert "'生成完成'" not in body, "又出现「生成完成」兜底 —— 那是对失败的美化"


# ═══════════════════════════════════════════════════════════
# ④ 元信息进**正文**（进页脚 ⇒ 导出的 PDF/Word 里没有这句话）
# ═══════════════════════════════════════════════════════════
def test_the_body_starts_with_metadata_so_exports_carry_it():
    body = _fn("generateMultiReport")
    assert "state._reportMeta(fmt, cards, truncated)" in body
    meta = _fn("_reportMeta")
    for must in ("生成时间", "来源 看板《", "数字未经核对", "不能作为对外口径"):
        assert must in meta, f"元信息缺一项：{must}"


# ═══════════════════════════════════════════════════════════
# ⑤ 弹窗顶部常驻提示（⛔ toast）+ 深浅两套配色
# ═══════════════════════════════════════════════════════════
def test_the_draft_notice_is_persistent_and_dark_mode_matched():
    src = _text()
    assert 'class="rpt-draft-note"' in src, "报告弹窗里没有常驻提示条"
    # 它在 report modal 内部（滚动/关闭都带着它），不是 toast 容器
    modal = src.index('v-if="state.showReport"')
    assert src.index('class="rpt-draft-note"') > modal
    assert "未经核对" in src[src.index('class="rpt-draft-note"'):src.index('class="rpt-draft-note"') + 400]

    # 🔴 配色必须两套都给：只写浅色那份，深色下会变成一块刺眼的白 —— 而"看不见字"不会报错
    assert re.search(r"\.rpt-draft-note\s*\{[^}]*background:#fef3c7", src), "浅色底没写"
    assert re.search(r'\[data-theme="dark"\]\s*\.rpt-draft-note\s*\{[^}]*background:rgba\(217,119,6', src), \
        "深色底没写"


# ═══════════════════════════════════════════════════════════
# ⑥ 默认模板里看得见这句（用户才知道别删）；顺带守住那段 JSON 的转义
# ═══════════════════════════════════════════════════════════
def test_the_default_templates_carry_the_gate_and_the_json_still_parses():
    src = _text()
    m = re.search(r"nl2sql_report_templates'\)\|\|'(\[.*?\}\])'", src, re.S)
    assert m, "抽不出默认报告模板"
    # 这段是**嵌在 JS 字符串里的 JSON**：少写一个反斜杠 ⇒ JSON.parse 抛错 ⇒ 整页 data 初始化崩，
    # 而浏览器只会抛一个看不懂的异常。所以这里真解析一遍。
    templates = json.loads(m.group(1).replace("\\\\n", "\\n"))
    assert len(templates) == 4, f"默认报告模板数量变了：{len(templates)}"
    missing = [t["name"] for t in templates if "不许做任何计算" not in t["prompt"]]
    assert not missing, f"这些默认模板里看不到硬闸，用户会以为可以删：{missing}"


# ═══════════════════════════════════════════════════════════
# ⑦ 单卡分析不是后门：同样喂几行、同样会自己算
# ═══════════════════════════════════════════════════════════
def test_single_card_analysis_is_not_a_loophole():
    body = _fn("analyzeCard")
    assert "state._cardDataNote(card, 100)" in body, "单卡分析仍静默切 100 行"
    assert "prompt += state._NO_CALC;" in body, "单卡分析没有硬闸"


# ═══════════════════════════════════════════════════════════
# ⑦b 单卡分析的失败也不许写成「分析完成」—— 同一条规矩，报告那条修了这条漏了
# ═══════════════════════════════════════════════════════════
def test_a_failed_single_card_analysis_never_claims_completion():
    """`/api/v1/analyze` 回 500 时 `d.analysis` 是 undefined。

    旧版 `card._analysis = d.analysis || '分析完成，暂无内容'` 不看 `r.ok` ⇒ 卡片上写着
    「分析完成」、内容空着，而且**这句还会被写进 localStorage**（下次打开看着像真分析过）。
    """
    body = _fn("analyzeCard")
    assert re.search(r"if \(!r\.ok\)\s*card\._analysis = '分析失败", body), \
        "没有按 r.ok 分流 ⇒ 500 时卡片写着「分析完成」而内容是空的"
    # 兜底那句只许挂在 `else` 上：挂在 `if` 上等于又把失败美化回去
    assert re.search(r"else\s+card\._analysis = d\.analysis \|\| '分析完成，暂无内容'", body), \
        "「分析完成，暂无内容」必须只出现在成功分支"


# ═══════════════════════════════════════════════════════════
# ⑧ 模板里读的键必须真的暴露过 —— 漏 getter ⇒ 那一排变量胶囊**静默消失**
# ═══════════════════════════════════════════════════════════
def test_the_report_template_vars_are_actually_exposed_to_the_template():
    """`v-for="v in reportVars"` 读的是组件暴露的键。

    漏了 `get reportVars()` ⇒ 模板拿到 `undefined` ⇒ 报告模板页的 `{count}` /
    `{sections}` / `{truncated}` 胶囊**一个都不画**，不报错、不打 warn、compile 照样绿
    （同族事故见 `test_portal_templates_compile.py::test_模板读的_store_键都声明过`）。
    """
    src = _text()
    assert "v in (tmplTab==='report'?reportVars:promptVars)" in src, "报告模板页没用上 reportVars"
    assert "get reportVars(){return state.reportVars;}" in src, "reportVars 没暴露给模板"


# ═══════════════════════════════════════════════════════════
# 🆕 BR-3：看板 → 正式报告（`/reports/from-board`）
# ═══════════════════════════════════════════════════════════
def test_the_formal_report_lets_the_server_recompute_instead_of_reusing_board_rows():
    """🔴 前端⛔ 不许先按卡片取一遍数再传给服务端。

    看板上那张卡的"已有结果"是**别人**算的、按**别人**的权限裁过的行列。
    拿它填槽位 = 界面上被裁掉的行在报告里全在，而且不报错。
    所以这条路必须只传**卡片 id**，让服务端按当前用户重算（`curated_exec.run_card`）。
    """
    body = _fn("runFormalReport")
    assert "'/api/v1/reports/from-board'" in body, "没有走服务端重算那条端点"
    for forbidden in ("/execute-curated", "/results?", "board_card_result"):
        assert forbidden not in body, (
            f"前端在这条路上自己去取卡片数了（{forbidden}）—— 那等于拿别人裁过的行顶替重算")
    assert "card_ids" in body and ".map(function (c) { return c.id; })" in body, (
        "只能传卡片 id")


def test_the_formal_result_is_judged_by_ok_not_by_http_status():
    """`/generate` 与 `/from-board` 同一条既有口径：**200 也可能是失败**。"""
    body = _fn("runFormalReport")
    assert "if (!r.ok)" in body, "HTTP 失败没有分流"
    assert "state.formalOut = d || { ok: false" in body, (
        "🔴 直接把响应当成成功 ⇒ 服务端写「这份没生成」时界面照样是一片绿")


def test_only_templates_with_result_slots_are_offered():
    """卡片只能填**结果槽位**（指标槽位要的是指标定义）。

    把没有结果槽位的模板也列出来 ⇒ 用户选完、点了生成，得到一个 400 ——
    前端能做的不该是让他先撞一次墙。
    """
    body = _fn("openFormalReport")
    assert "state._formalSlots(t).length > 0" in body, (
        "没有按「有没有结果槽位」过滤模板 ⇒ 列出来的模板里有一半点了必失败")
    assert "state.formalErr = '模板读取失败" in body, "模板读不到时静默给个空下拉"


def test_the_slot_mapping_is_only_what_the_user_picked():
    """留空 = **服务端**按同名自动配；⛔ 前端别自己再实现一遍那条规则（两份规则会漂）。"""
    body = _fn("runFormalReport")
    assert "bindings: state.formalMap || {}" in body, "用户选的槽位没有送到服务端"
    assert "question" not in body, (
        "前端在用卡片问题自己算同名匹配 —— 那条规则只在服务端有一份实现")

    src = _text()
    assert "（留空：按同名自动配）" in src, "下拉里没有「留空」这一档，用户只能被迫逐条选"
    assert "state.formalOut.run_id" in src and "'/api/v1/reports/runs/'+encodeURIComponent" in src, (
        "生成完没有下载入口 ⇒ 用户只能自己去「文件」屏翻")


def test_word_and_pdf_go_through_the_server_and_send_what_it_needs():
    """BR-6：Word/PDF 必须是**服务端出的真文件**。

    旧实现两条都是假的：PDF 只是 `window.open(html).print()`（弹打印对话框，
    没有任何文件落盘），Word 是把 HTML 存成 `.doc`。两颗按钮都写着「下载」，
    所以点完只会去下载目录找 —— 找不到，而页面全绿。
    """
    body = _fn("downloadReport")
    assert "'/report/export'" in body, "Word/PDF 没有走服务端导出端点"
    assert "application/msword" not in body, "又回到「HTML 存成 .doc」那条假路了"
    assert ".print()" not in body, "又回到打印对话框（那不是下载）"
    # 服务端要的东西：正文（可能被用户改过）+ 图表 + 格式
    for need in ("markdown: text", "images: images", "format: fmt==='pdf'?'pdf':'docx'"):
        assert need in body, f"没把 {need} 送到服务端 —— 那条路上少一样，导出的就不是屏上这份"
    assert "images[c.id] =" in body, (
        "图表**没被收进** images 字典 —— 只调 getDataURL 而不收结果，服务端收到的是一份空图，"
        "导出的文档里每个位置都只剩占位符")


def test_a_failed_export_is_said_on_the_page():
    """失败要**就地**说（页内一行），⛔ console、⛔ toast。

    这条与 `_NO_CALC` 同族：真正的危险不是失败，是失败了而用户以为"已经下载好了"。
    """
    body = _fn("downloadReport")
    assert "state.exportErr" in body, "导出失败没有落到页面上"
    assert "console.error" not in body, "失败只写 console ⇒ 用户看不到"
    src = _text()
    assert 'v-if="state.exportErr"' in src, "页面上没有渲染 exportErr 的位置"
    assert "rpt-export-err" in src, "那条提示没有样式（浅/深两套都没有 ⇒ 深色下会变白块）"


MUTATIONS = [
    ("M1 报告提示词不再拼硬闸 ⇒ 模型回到「自己算合计」，报告全绿但数全错",
     "src/octoever/static/board.html",
     "        prompt += state._NO_CALC;\n"
     "        try {\n"
     "          var r = await fetch('/api/v1/analyze',{method:",
     "        try {\n"
     "          var r = await fetch('/api/v1/analyze',{method:",
     "tests/test_board_report_honesty.py::test_the_report_prompt_carries_a_hard_no_calculation_gate"),

    ("M2 每卡不再说数据被截断 ⇒ 模型把前 30 行当全量",
     "src/octoever/static/board.html",
     "            + '\\n数据（'+state._cardDataNote(c)+'）:\\n'+rows;",
     "            + '\\n数据:\\n'+rows;",
     "tests/test_board_report_honesty.py::test_each_card_discloses_how_much_data_the_model_actually_saw"),

    ("M3 服务端截断时编一个总数 ⇒ 提示词里出现一个不存在的数",
     "src/octoever/static/board.html",
     "        if (card._truncated) parts.push('服务端那里还有更多行（已截断，确切总数未知）');",
     "        if (card._truncated) parts.push('服务端共返回 '+got+' 行');",
     "tests/test_board_report_honesty.py::test_each_card_discloses_how_much_data_the_model_actually_saw"),

    ("M4 不看 r.ok ⇒ 500 时正文空着却写着「生成完成」（旧版行为）",
     "src/octoever/static/board.html",
     "          if (!r.ok) state.reportText = '生成失败：' + (d && d.detail ? d.detail : ('HTTP '+r.status));",
     "          if (false) state.reportText = '生成失败：' + (d && d.detail ? d.detail : ('HTTP '+r.status));",
     "tests/test_board_report_honesty.py::test_a_failed_call_never_claims_the_report_was_generated"),

    ("M5 正文不再带元信息 ⇒ 导出的文件里查不到「什么时候、按哪份数据、未核对」",
     "src/octoever/static/board.html",
     "          else state.reportText = state._reportMeta(fmt, cards, truncated) + (d.analysis || '（模型没有返回内容）');",
     "          else state.reportText = (d.analysis || '（模型没有返回内容）');",
     "tests/test_board_report_honesty.py::test_the_body_starts_with_metadata_so_exports_carry_it"),

    ("M6 删掉深色那份配色 ⇒ 深色主题下提示条是一块刺眼白（不报错、只是看不见字）",
     "src/octoever/static/board.html",
     '[data-theme="dark"] .rpt-draft-note { background:rgba(217,119,6,.16);color:#fbbf24;border-bottom-color:rgba(251,191,36,.18) }\n',
     "",
     "tests/test_board_report_honesty.py::test_the_draft_notice_is_persistent_and_dark_mode_matched"),

    ("M7 默认模板里的硬闸被删 ⇒ 用户打开模板看不到它，以为可以随便删",
     "src/octoever/static/board.html",
     "必须用Markdown格式，加粗关键数字。⛔ 不许做任何计算",
     "必须用Markdown格式，加粗关键数字。⛔ 谨慎计算",
     "tests/test_board_report_honesty.py::test_the_default_templates_carry_the_gate_and_the_json_still_parses"),

    ("M8 单卡分析又静默切 100 行",
     "src/octoever/static/board.html",
     "          .replace(/\\{data\\}/g, '（'+state._cardDataNote(card, 100)+'）\\n'+data);",
     "          .replace(/\\{data\\}/g, data);",
     "tests/test_board_report_honesty.py::test_single_card_analysis_is_not_a_loophole"),

    ("M9 漏掉 reportVars 的 getter ⇒ 报告模板页的变量胶囊静默消失（不报错、compile 绿）",
     "src/octoever/static/board.html",
     " get reportVars(){return state.reportVars;},",
     "",
     "tests/test_board_report_honesty.py::test_the_report_template_vars_are_actually_exposed_to_the_template"),

    ("M10 单卡分析不看 r.ok ⇒ 500 时卡片写「分析完成」+ 空内容（旧版行为）",
     "src/octoever/static/board.html",
     "          if (!r.ok) card._analysis = '分析失败：' + (d && d.detail ? d.detail : ('HTTP '+r.status));",
     "          if (false) card._analysis = '分析失败：' + (d && d.detail ? d.detail : ('HTTP '+r.status));",
     "tests/test_board_report_honesty.py::test_a_failed_single_card_analysis_never_claims_completion"),

    ("M11 BR-3：不看 `ok` ⇒ 服务端说「这份没生成」，界面照样一片绿",
     "src/octoever/static/board.html",
     "          state.formalOut = d || { ok: false, error: '服务端没有返回内容' };",
     "          state.formalOut = Object.assign({}, d, { ok: true });",
     "tests/test_board_report_honesty.py::test_the_formal_result_is_judged_by_ok_not_by_http_status"),

    ("M12 BR-3：把没有结果槽位的模板也列出来 ⇒ 选完必 400",
     "src/octoever/static/board.html",
     "            return state._formalSlots(t).length > 0;",
     "            return true;",
     "tests/test_board_report_honesty.py::test_only_templates_with_result_slots_are_offered"),

    ("M13 BR-3：用户选的槽位被丢掉 ⇒ 全按自动配，配不上的一份报告全是缺数据",
     "src/octoever/static/board.html",
     "            bindings: state.formalMap || {},",
     "            bindings: {},",
     "tests/test_board_report_honesty.py::test_the_slot_mapping_is_only_what_the_user_picked"),

    ("M14 BR-6：Word 又变回「HTML 存成 .doc」⇒ 后缀是 Word、内容是网页",
     "src/octoever/static/board.html",
     "          body: JSON.stringify({ format: fmt==='pdf'?'pdf':'docx', title: title, markdown: text, images: images })",
     "          body: JSON.stringify({ format: 'docx', title: title })",
     "tests/test_board_report_honesty.py::test_word_and_pdf_go_through_the_server_and_send_what_it_needs"),

    ("M15 BR-6：导出失败只写 console ⇒ 用户点了「下载」什么都没有，页面全绿",
     "src/octoever/static/board.html",
     "          state.exportErr = (e && e.message) || '导出失败';",
     "          console.error(e);",
     "tests/test_board_report_honesty.py::test_a_failed_export_is_said_on_the_page"),

    ("M16 BR-6：图表不回传 ⇒ 导出的 docx 里每一处都只剩占位符",
     "src/octoever/static/board.html",
     "          try { images[c.id] = c._chart.getDataURL({type:'png',pixelRatio:2}); } catch(e) { /* 画不出来就不带这张 */ }",
     "          try { void c._chart.getDataURL({type:'png',pixelRatio:2}); } catch(e) { }",
     "tests/test_board_report_honesty.py::test_word_and_pdf_go_through_the_server_and_send_what_it_needs"),
]
