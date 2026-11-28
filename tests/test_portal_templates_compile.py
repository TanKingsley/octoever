"""门户 SPA（无构建）的每个组件模板都必须能被 `@vue/compiler-dom` **真编**通过。

### 为什么需要这条闸门

门户 SPA（`src/octoever/static/js/app.js`）没有构建步骤：模板是运行时编译的 JS 模板串。
模板**结构**错（少一个 `</div>`、注释里塞一个反引号把模板串提前闭合）不会被 `node --check`
拦下 —— JS 语法照样合法 —— 而是直接白屏或局部不渲染。已有的
`test_admin_backup_ui_gate.py` 只真编了 settings-modal 一个模板；这里把**全部 45 个**都编一遍
（`app.js` 44 个 + `docs-page.js` 1 个）。

### 为什么**不**编 `static/*.html` 的 in-DOM 模板

那不是 Vue 真正编译的东西。Vue 编的是挂载元素（`#app` / `#user-app` …）的 **innerHTML**，
即「浏览器解析 + 重新序列化」之后的结果；直接拿文件原文喂 compiler-dom 会大量误报 —— 实测：
`user.html` 报的 6 条里有 2 条（第 4、10 行）落在 `<head>` 里，根本不在挂载元素内；
`board.html` 报的 17 条里 4 条来自 `style="…url('data:image/svg+xml;utf8,<svg…')"` 这段
**浏览器容错、Vue 看不到**的内联属性（浏览器序列化 innerHTML 时会把属性值里的 `<` 转义掉）。
⇒ 这类闸门只对「JS 模板串」有意义。
🆕 **S5′c2 起手写页也编**，但**按"屏"切片**编（`test_手写页的每一屏都编得过`）：
上面两类误报源（`<head>`、属性值内部的 `<`）**都不在片里** ⇒ 全编会红、切开来是绿的。

⚠️ 但**「裸下划线标识符」那一条例外地覆盖手写页**（`test_no_bare_underscore_identifier_in_expressions`）：
它不依赖编译产物，只需「模板表达式的文本」⇒ 剥掉 `<script>`/`<style>` 后按文本抠 `{{…}}` 与
`:x=`/`@x=`/`v-x=` 属性就够（见 `_html_exprs`）。这条规则是**运行期**的（`with(_ctx)` 的作用域），
in-DOM 模板走的是同一条运行时编译路径 ⇒ 同一个坑对手写页同样致命。

### 已修：`semantic-modal` 的存量结构错（2026-09-27，「语料库并进语义层弹窗」那一批）

模板第 56 行与第 152 行的 `</div>` / `</template>` **两个标签名写反了位**（HEAD 上一直如此，
不是本批引入）。56 行本该是第 34 行那个 `<template v-if="selectedFolder">` 的结束标签，
却写了 `</div>` ⇒ 解析器在 56 行把 `<template>` 隐式关掉（`Element is missing end tag.@34`），
**并顺手把右栏容器 `div`（第 30 行）也一起关掉**；152 行那个 `</template>` 于是成了孤儿
（`Invalid end tag.@152`）。

⚠️ 登记时的结论「不是删一个 `</div>` 那么简单」是对的（全模板 `div` 开=闭，只删那一行 ⇒ 根 `div`
反而少闭），但**修法比当时设想的简单**：把两个标签名**互换**即可，不是「挪位置」。证据（本轮实测）：

* 解析错误 **2 条 → 0 条**（compiler-dom 3.5.43 真编）；
* 两棵 parse 树**逐节点对拍**：**213 个节点**的 `(tag, 条件串)` 序列**完全一致**，只有
  「批量工具栏 / AI 建议 / 条目表单」这三块（共 99 个节点）的**父节点**变了 ——
  从 `div(13)`（`display:flex;gap:0;height:100%` 的**横排**容器）变成 `div(30)`（右栏那个
  `flex:1;overflow-y:auto;display:flex;flex-direction:column` 的**滚动区**），
  即把三块本来就该在右栏里竖排的内容「从挤在右栏旁边的第三个 flex 列挪回右栏内」。
  **没有任何 `v-if` / `v-for` / 属性发生变化** —— 「挪进 `<template>` 会改 `v-if` 作用范围」
  那个担心并不成立：三块在新旧两棵树里**都在 `<template>` 之外**。

⚠️ 同一轮顺手发现、**本批不修**（与本批无关，登记在此防丢）：`tab='graph'`（图谱）那一屏
**没有面板**。组件里 `renderGraph()` 找 `document.getElementById('semantic-graph')`，
而全仓**没有这个元素**（`if (!el) return` ⇒ 静默什么都不画）⇒ 点「图谱」得到的是空白内容区。

对照：同类病 `history-panel`（`div` 开 53 / 闭 52）在 2026-09-26 那一批**已修** ——
补的那个 `</div>` 正是浏览器/Vue 本来就会隐式闭合的那一个，实测 parse 树 **168 个节点逐节点相同**、
只有根节点的 `loc.end.line` +1 ⇒ 可证**不改变渲染结构**。

本仓铁律：**没红的用例是空用例** —— 每条用例的变异写在 docstring 里。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from itertools import pairwise
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[1]
_JS_DIR = _REPO / "src" / "octoever" / "static" / "js"
_FILES = ("app.js", "docs-page.js")
# 手写门户页：**只**用于「裸下划线标识符」那一条（它们的模板是 in-DOM 的，不能拿去 compile，
# 理由见模块 docstring）—— 这些是加载 vue.global.prod.js 的页（`login.html` 不加载，排除）。
# 🆕 `bigscreen.html`：全局大屏（2026-10-25）。它的结构闸门在下面单独一条**切片**用例里。
_HTML_FILES = ("index.html", "board.html", "user.html", "dashboard.html",
               "share.html", "docs.html", "nl2sql-eval.html", "bigscreen.html")
_COMPILER = _REPO / "frontend-agent" / "node_modules" / "@vue" / "compiler-dom"

# 每个文件的模板字面量个数（含单引号写法，也含写在**一行里**的 `app.component('msg-error', {…})`）。
# 钉死个数是防「抽取逻辑悄悄退化成 0 个 ⇒ 永远绿」的哨兵：改了这里说明真加了/删了模板。
_EXPECT_COUNT = {"app.js": 44, "docs-page.js": 1}   # 44 = 43 + `to-metric-modal`（2026-10-30 ⇪ 存为业务指标）

# 已登记的存量结构错（见模块 docstring）。键 = 组件名（拿不到组件名时用 `文件:行号`）。
# 2026-09-27 起**空了**：`semantic-modal` 那条（`</div>` / `</template>` 写反位）已修。
# ⛔ 空着不是「允许往里塞」—— 往这里加一条就是承认一个模板编不过（页面会白屏/局部不渲染）。
_KNOWN_BAD: dict[str, str] = {}


def _read(name: str) -> str:
    return (_JS_DIR / name).read_text(encoding="utf-8")


def _component_name(src: str, idx: int) -> str:
    """模板串前面最近的那个 `app.component('X'` 的 X；拿不到就用 `文件:行号`。"""
    j = src.rfind("app.component(", 0, idx)
    if j != -1:
        m = re.match(r"app\.component\(\s*['\"]([^'\"]+)['\"]", src[j:j + 200])
        if m:
            return m.group(1)
    return ""


def _extract(name: str) -> dict[str, str]:
    """`{组件名或 文件:行号: 模板原文}`。

    ⚠️ 抽取**不能**只认行首的 `template:`：`app.js` 里有 3 个单引号写法 + 2 个写在
    `app.component('msg-error', {…})` **同一行**里的模板（`msg-error` / `msg-chat`），
    只认 `^\\s*template:` 会静默漏掉它们。扫到引号后要按 JS 的转义规则走（`\\`` 不算结束）。
    """
    src = _read(name)
    out: dict[str, str] = {}
    re_tpl = re.compile(r"template:\s*([`'])")
    pos = 0
    while True:
        m = re_tpl.search(src, pos)
        if not m:
            break
        quote = m.group(1)
        start = m.end()
        j = start
        while j < len(src):
            c = src[j]
            if c == "\\":
                j += 2
                continue
            if c == quote:
                break
            j += 1
        assert j < len(src), f"{name} 第 {src[:m.start()].count(chr(10)) + 1} 行的模板串没闭合"
        tpl = src[start:j]
        line = src[: m.start()].count("\n") + 1
        key = _component_name(src, m.start()) or f"{name}:{line}"
        assert key not in out, f"{name} 有重名条目 {key}（抽取逻辑出问题了）"
        out[key] = tpl
        pos = j + 1
    return out


def _all_templates() -> dict[str, str]:
    merged: dict[str, str] = {}
    for f in _FILES:
        for key, tpl in _extract(f).items():
            merged[key] = tpl
    return merged


TEMPLATES = _all_templates()


def _html_exprs() -> dict[str, str]:
    """手写页 → 模板表达式文本。剥掉 `<script>` / `<style>` 再按文本抠 `{{…}}` 与 `:`/`@`/`v-` 属性。

    ⚠️ 剥 script 是必需的：`board.html` 有 7 个 `<script>`，里面的 **JS 模板串**同样含 `${…}`，
       不剥就会把普通 JS 当成模板表达式扫（`const _tmp = 1` 之类会误报）。
    ⚠️ 这里抠出来的「表达式」是**文本**，不做 parse —— 所以只喂给「裸下划线标识符」那条正则
       （它对文本就够了），⛔ **绝不能**拿去 compile（in-DOM 模板的误报理由见模块 docstring）。
    """
    out: dict[str, str] = {}
    for name in _HTML_FILES:
        raw = (_REPO / "src" / "octoever" / "static" / name).read_text(encoding="utf-8")
        raw = re.sub(r"<script\b[\s\S]*?</script>", " ", raw, flags=re.IGNORECASE)
        raw = re.sub(r"<style\b[\s\S]*?</style>", " ", raw, flags=re.IGNORECASE)
        ex: list[str] = re.findall(r"\{\{([\s\S]*?)\}\}", raw)
        ex += re.findall(r"""\s(?::|v-bind:|@|v-on:|v-if|v-else-if|v-for|v-show|v-model|v-html|v-text)"""
                         r"""[\w:.-]*\s*=\s*"([^"]*)\"""", raw)
        out[name] = "\n".join(ex)
    return out


HTML_EXPRS = _html_exprs()


def _node() -> str:
    node = shutil.which("node")
    if not node or not _COMPILER.exists():
        pytest.skip("本机没有 node 或 @vue/compiler-dom，跳过模板闸门")
    return node


_COMPILE_SCRIPT = """
const { compile, parse } = require(process.argv[1]);
const fs = require('fs');
const payload = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const files = payload.tpl, htmlFiles = payload.html;

// ① 真编一遍：结构错（少闭合标签 / 注释里塞反引号）在这里就红。
const bad = [];
for (const [key, tpl] of Object.entries(files)) {
  try { compile(tpl, { onError: e => { throw e; }, onWarn: () => {} }); }
  catch (e) { bad.push([key, e.message]); }
}

// ② 扫表达式里的**裸下划线/美元标识符**。判据直接取自仓库里那份 vue.global.prod.js（v3.5.38）
//    的运行时编译代理 handler：`has: (e,t) => "_" !== t[0] && !Z(t)`，Z = 全局白名单
//    （Infinity/undefined/Math/Date/JSON/… 那一串，里面没有任何 `$` 名字）。门户模板是
//    **运行时编译**的，生成 `with (_ctx) { … }`，于是：
//      · `_foo` ⇒ has 返回 false ⇒ 既不在 with 对象里、全局也没有 ⇒ **渲染时 ReferenceError**。
//        ⛔ 与「有没有这个 data 属性」无关：data 里真有 `_delArm` 也照样抛（这就是 2026-09-27
//        用户报「prompt/洞察的 ✎ 点了打不开」的根因：实测首屏不报，弹窗一挂载才抛）。
//      · `$foo` ⇒ has 返回 true，走 get：只有 `$emit`/`$refs`/… 这些**实例上真有**的才解析得出，
//        其余**静默 undefined**（不抛，更难查）⇒ 只放行 Vue 公开实例属性 + `$event`。
//    ⛔ 成员访问（`Q._delArm` / `this._x`）两条规则都不管：下划线只挡「裸标识符」，`.` 后面的
//    属性名不经过 with 的 has。这正是当年 `Q._delArm` 那批没坏、`_delArm` 这批坏了的原因。
function walk(node, fn) {
  if (!node || typeof node !== 'object') return;
  fn(node);
  for (const k of Object.keys(node)) {
    const v = node[k];
    if (Array.isArray(v)) v.forEach(x => walk(x, fn));
    else if (v && typeof v === 'object') walk(v, fn);
  }
}
// Vue 公开实例属性（publicPropertiesMap）+ `$event`（编译期提供的形参）。其余 `$x` = 静默 undefined。
const PUBLIC_DOLLAR = new Set(['$event', '$emit', '$el', '$data', '$props', '$attrs', '$refs', '$slots',
  '$options', '$parent', '$root', '$appContext', '$forceUpdate', '$nextTick', '$watch']);
// 前置字符排除 `.`（成员访问）与三种引号（字符串字面量内部）：`:title="'删_x'"` 之类不算违规。
const BARE = /(^|[^.\\w$'"`])([$_][A-Za-z_$][\\w$]*)/g;
const bare = [];
let nInterp = 0, nDir = 0;
for (const [key, tpl] of Object.entries(files)) {
  const exprs = [];
  // type 是**数字**：5=INTERPOLATION、7=DIRECTIVE（元素=1、文本=2、简单表达式=4、属性=6）
  walk(parse(tpl, { onError: () => {} }), n => {
    if (n.type === 5 && n.content && typeof n.content.content === 'string') { nInterp++; exprs.push(n.content.content); }
    else if (n.type === 7 && n.exp && typeof n.exp.content === 'string') { nDir++; exprs.push(n.exp.content); }
  });
  for (const e of exprs) {
    BARE.lastIndex = 0;
    let m;
    while ((m = BARE.exec(e)) !== null) {
      const id = m[2];
      const ok = id[0] === '$' ? PUBLIC_DOLLAR.has(id) : false;
      if (!ok) bare.push([key, id, e.slice(0, 100)]);
    }
  }
}
// ②b 手写页：同一套裸标识符规则，但作用在**文本**上（它们的模板是 in-DOM 的，见模块 docstring）。
let nHtmlFiles = 0, nHtmlChars = 0;
for (const [key, text] of Object.entries(htmlFiles)) {
  if (!text.trim()) continue;
  nHtmlFiles++; nHtmlChars += text.length;
  BARE.lastIndex = 0;
  let m;
  while ((m = BARE.exec(text)) !== null) {
    const id = m[2];
    const ok = id[0] === '$' ? PUBLIC_DOLLAR.has(id) : false;
    if (!ok) bare.push([key, id, text.slice(Math.max(0, m.index - 40), m.index + 50)]);
  }
}
console.log(JSON.stringify({ bad, bare, interp: nInterp, dir: nDir, htmlFiles: nHtmlFiles, htmlChars: nHtmlChars }));
"""


_CACHE: dict | None = None


def _scan_all() -> dict:
    """跑一次 node：`{"bad": {模板: 编译错误}, "bare": [(模板, 标识符, 表达式)…], "interp"/"dir": 两支各扫到几条}`。

    ⚠️ 只跑一次：45 个模板 × 每个用例一次子进程 = 46 次 node 启动，太慢（每个用例判的是同一份
    结果 —— 模板串在这次测试运行里不会变）。
    """
    global _CACHE
    if _CACHE is None:
        node = _node()
        tmp = Path(tempfile.mkdtemp(prefix="portal-tpl-"))
        payload = tmp / "templates.json"
        payload.write_text(json.dumps({"tpl": TEMPLATES, "html": HTML_EXPRS}), encoding="utf-8")
        out = subprocess.run([node, "-e", _COMPILE_SCRIPT, str(_COMPILER), str(payload)],
                             capture_output=True, text=True, check=False)
        assert out.returncode == 0, f"编译脚本崩了：\n{out.stderr[-800:]}"
        data = json.loads(out.stdout)
        _CACHE = {"bad": {k: v for k, v in data["bad"]},
                  "bare": [tuple(x) for x in data["bare"]],
                  "interp": data["interp"], "dir": data["dir"],
                  "html_files": data["htmlFiles"], "html_chars": data["htmlChars"]}
    return _CACHE


def _compile_all() -> dict[str, str]:
    return _scan_all()["bad"]


# ══ in-DOM 手写页的**整屏**（2026-10-02 · S5′c2）══════════════════════════════════
#
# 上面那条「裸标识符」规则只扫**表达式文本**，一句判据都不看结构 ⇒ 手写页里少一个
# `</div>`、或往注释里塞一个反引号，它**一个字都不会说**，而页面是白屏 / 局部不渲染。
# 本仓已经吃过一次同族的教训（`agentconfig_render_smoke_check` 那条抬头写的
# 「917 条没有一条在执行渲染」）。
#
# 🔴 **为什么编的是"切片"而不是整个文件**：模块 docstring 那段拒绝的理由（`<head>` 里的
# 误报、`style="…url('data:image/svg+xml,<svg…')"` 这种浏览器容错而 Vue 看不到的属性）
# 全都来自**挂载元素之外或属性值内部**。按"每一屏"切片之后这两类都不在片里 ⇒ 剩下的
# 就是 Vue 真会编的那一段。⚠️ 它**不是等价物**：浏览器序列化 innerHTML 时会把属性值里的
# `<` 转义掉，而这里喂的是原文 —— 差别只在属性值内部，⛔ 别拿它当"渲染测试"。
_PANEL_START = re.compile(r"<div v-if=\"tab==='([\w-]+)'\">")
#: 挂载元素里最后一个面板的收尾（`user.html` 的 `#user-app` 内层容器闭合）。
_PANEL_TAIL = "\n      </template>\n    </div>"
# ⚠️ 必须写成"**一条**注释、且注释体里不能出现 `-->`"。
# 曾写成 `(?:<!--[\s\S]*?-->\s*)+$`：惰性 + `+` + `$` 会让引擎**从更早的那条注释起**匹配，
# 一路吃到下一块的 `-->` 以满足 `$` ⇒ 把 20000 多字的真实内容整段删掉，`endswith` 才假红。
# 现在的形状保证：匹配只能终结于**起点之后第一条** `-->`，退无可退 ⇒ 只可能删对尾部那一条。
_TRAILING_COMMENT = re.compile(r"<!--(?:(?!-->)[\s\S])*-->\s*$")
_USER_HTML = _REPO / "src" / "octoever" / "static" / "user.html"

#: 少一个就说明抽取退化了（⛔ 别改成 `>= 0` 让它在"一片都没切出来"时静默变绿）。
#: 🔄 2026-10-02：`agent-skills` **已从这个集合里拿掉** —— 那一屏搬去了智能调度页
#: （`frontend-agent/src/views/SkillUploadView.vue`，见 `user.html` 侧栏那条注释），
#: 门户这边**不再有**这个面板，留着它这条断言会永远红（而且是"缺面板"这种看不懂的红）。
_MUST_HAVE_PANELS = {"overview", "cost", "members", "audit", "spaces", "api-keys"}


def _user_html_panels() -> dict[str, str]:
    """`{tab 名: 那一屏的 HTML 原文}` —— 按**相邻两屏的起点**切，⛔ 不做标签配对。

    ⚠️ 带别的属性的面板（`user.html` 的 channels 是 `<div v-if="tab==='channels'" style=…>`）
    不在起点表里，于是它**落在上一屏的切片内**。这不是漏 —— 下面自证的那条断言钉住
    「它确实在片里」，于是它照样被编到。
    """
    raw = _USER_HTML.read_text(encoding="utf-8")
    marks = [(m.start(), m.group(1)) for m in _PANEL_START.finditer(raw)]
    assert len(marks) >= len(_MUST_HAVE_PANELS), f"只切出 {len(marks)} 个面板起点 —— 抽取退化了"
    marks.append((raw.index(_PANEL_TAIL, marks[-1][0]), "_tail"))
    out = {name: raw[a:b].rstrip() for (a, name), (b, _) in pairwise(marks)}
    assert _MUST_HAVE_PANELS <= set(out), f"缺面板：{sorted(_MUST_HAVE_PANELS - set(out))}"
    # 自证：每一片都**整个元素**收尾（切短了会停在中间某个 `</div>` 上，看着照样像收尾）。
    # ⚠️ 先剥掉**尾部的 HTML 注释**：下一屏抬头那段说明文字按"起点"切时落在**上一片**里
    # （`channels` 那一屏前面就有一段），而它照样是合法的片尾。
    for name, frag in out.items():
        assert _TRAILING_COMMENT.sub("", frag).rstrip().endswith("</div>"), \
            f"{name} 那片没切全：…{frag[-60:]!r}"
    assert "tab==='channels'" in out["overview"], "channels 屏不在 overview 的片里 —— 切片规则变了"
    return out


# ⚠️ 必须是 **raw** 串：下面 `split('\n')` 里的反斜杠是给 JS 的，普通三元串会被 Python
# **先吃掉一层**（`'\n'` 变真换行）⇒ node 在 `-e` 解析阶段就 `SyntaxError`，看起来像"面板编不过"。
_PANEL_COMPILE_SCRIPT = r"""
const { compile } = require(process.argv[1]);
const fs = require('fs');
const panels = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const bad = [];
for (const [k, tpl] of Object.entries(panels)) {
  try { compile(tpl, { onError: e => { throw e; }, onWarn: () => {} }); }
  catch (e) { bad.push([k, String((e && e.message) || e).split('\n')[0]]); }
}
console.log(JSON.stringify(bad));
"""


def test_手写页的每一屏都编得过():
    r"""🔴 `user.html` 每一屏都真编一遍（结构错在这里就红，⛔ 不是等白屏）。

    真身：S5′c2 加「上传技能」那一屏时写了一份**手写**的 88 行模板，而本文件此前对
    `static/*.html` **只扫表达式、不编结构** ⇒ 少一个 `</div>` 没有任何闸门会说一句话
    （`node --check` 只看 `<script>` 里的 JS，模板对它是不可见的文本）。
    ⚠️ 那一屏本身 2026-10-02 已搬去智能调度页（`SkillUploadView.vue`，那边有它自己的
    结构判据 `frontend-agent/checks/skillsupload_struct_check.js`）；**本测试照旧留着** ——
    它守的是**门户这一整页**，与某一屏在不在无关。

    🔴 **它管的是"编得过"，不是"编对了"** —— 逐条实测过的变异（2026-10-02，`_MUST_HAVE_PANELS`
    与 `_PANEL_TAIL` 那两条是改这两个常量本身）：
      ⛔ **红**：① 片内删掉任一个 `</div>`；② 把 `<span>` 改成 `<div>` 造成不配对；
              ③ 属性引号吃掉闭合尖括号（`<div class="card"`）；④ `_PANEL_TAIL` 改成不存在的串
              ⇒ `raw.index` 抛 `ValueError`（自证那条）。
      ✅ **绿**（实测如此，⛔ 别照着"看着像错"的直觉往上加断言）：
              ⑤ 从 `_MUST_HAVE_PANELS` 里拿掉 `api-keys` —— 它是**哨兵**，判据是"编得过"；
              ⑥ HTML 注释里加反引号 —— in-DOM 模板走的是浏览器 HTML 解析，**反引号无害**
                （`@vue/compiler-sfc` 那条坑只对 `.vue` 的 `<script>` 成立）；
              ⑦ `v-if` 打成 `v-iff`（未知指令只是普通属性）；⑧ 插值写成 `{{ akList` 不闭合。
    """
    node = _node()
    panels = _user_html_panels()
    tmp = Path(tempfile.mkdtemp(prefix="portal-panel-"))
    payload = tmp / "panels.json"
    payload.write_text(json.dumps(panels, ensure_ascii=False), encoding="utf-8")
    out = subprocess.run([node, "-e", _PANEL_COMPILE_SCRIPT, str(_COMPILER), str(payload)],
                         capture_output=True, text=True, check=False)
    assert out.returncode == 0, f"面板编译脚本崩了：\n{out.stderr[-800:]}"
    bad = json.loads(out.stdout)
    assert not bad, (
        "这些屏的模板**编不过** —— 浏览器/Vue 是运行时编它们的，编不过就是**那一屏空白**，"
        "而 `node --check` 与上面那条裸标识符规则**都看不见**：\n"
        + "\n".join(f"  {k}: {m}" for k, m in bad))


# ══ 全局大屏（`bigscreen.html`）的挂载片 ══════════════════════════════════════════
#
# 与上面 `user.html` 同一条理由：in-DOM 模板不能整文件编（`<head>` / `<style>` 会误报），
# 要按**挂载元素**切。大屏只有一个挂载点 `#bigscreen-app`，切片比 user.html 简单得多 ——
# 用一对显式锚（开标签 + 收尾注释），⛔ 不靠"标签配对"，那样切片一变就静默切错。
#
# 🔴 为什么必须有这条：大屏没有构建步骤，`node --check` 只看 `<script>` 里的 JS，
# 而**裸标识符那条闸门只扫表达式文本、不看结构** ⇒ 少一个 `</div>` 两边都不说话，
# 用户看到的是一整块空白（或局部不渲染）。这正是 2026-10-25 之前手写页的结构盲区。
_BIGSCREEN_HTML = _REPO / "src" / "octoever" / "static" / "bigscreen.html"
_BIGSCREEN_OPEN = '<div id="bigscreen-app">'
_BIGSCREEN_TAIL = "<!-- bigscreen-mount-end -->"


def _bigscreen_mount() -> str:
    """`#bigscreen-app` 的 **innerHTML**（Vue 真正编的那一段），去掉挂载元素自己的闭合标签。"""
    raw = _BIGSCREEN_HTML.read_text(encoding="utf-8")
    assert _BIGSCREEN_OPEN in raw, "大屏挂载点的开标签不见了 —— 切片规则变了"
    assert _BIGSCREEN_TAIL in raw, "大屏切片的收尾锚不见了 —— 切片规则变了"
    a = raw.index(_BIGSCREEN_OPEN) + len(_BIGSCREEN_OPEN)
    b = raw.index(_BIGSCREEN_TAIL)
    frag = raw[a:b].rstrip()
    # 自证：切短了会停在某个内层 `</div>` 上，看着照样像收尾。
    assert frag.endswith("</div>"), f"大屏挂载片没切全：…{frag[-60:]!r}"
    inner = frag[: -len("</div>")].rstrip()
    assert inner, "大屏挂载片切成了空的 —— 切片规则退化了"
    return inner


def test_全局大屏的挂载片编得过():
    r"""🔴 `bigscreen.html` 的挂载片必须能被 `@vue/compiler-dom` **真编**通过。

    大屏是**没有构建步骤**的手写页（运行时编译），结构错的表现是**整块空白**，
    而 `node --check`（只看 JS）与 `test_no_bare_underscore_identifier_in_expressions`
    （只扫表达式文本）对它**结构上失明** —— 与 `user.html` 那条同一个盲区。

    变异（逐条实测/字面判据）：
      ⛔ **红**：① 删掉成本那一格空态的 `</div>`（`MUTATIONS` 里的 M18）⇒ 缺闭合标签；
              ② 把 `_BIGSCREEN_TAIL` 改成不存在的串 ⇒ `raw.index` 抛 `ValueError`（自证那条）。
      ✅ **绿**（⛔ 别照直觉加断言）：③ 在 `<style>` 里加任意文字 —— 片外，不影响；
              ④ 把某个 `v-if` 打成 `v-iff` —— 未知指令只是普通属性（与 user.html 同一条实测）。
    """
    node = _node()
    tmp = Path(tempfile.mkdtemp(prefix="bigscreen-mount-"))
    payload = tmp / "mount.json"
    payload.write_text(json.dumps({"bigscreen": _bigscreen_mount()}, ensure_ascii=False),
                       encoding="utf-8")
    out = subprocess.run([node, "-e", _PANEL_COMPILE_SCRIPT, str(_COMPILER), str(payload)],
                         capture_output=True, text=True, check=False)
    assert out.returncode == 0, f"大屏挂载片编译脚本崩了：\n{out.stderr[-800:]}"
    bad = json.loads(out.stdout)
    assert not bad, (
        "大屏挂载片**编不过** —— 浏览器/Vue 运行时编不出就是**整块空白**，"
        "而 `node --check` 与裸标识符规则都看不见：\n"
        + "\n".join(f"  {k}: {m}" for k, m in bad))

    # ── 一屏（2026-11-07 用户两轮要求：去掉低频块 + 地图并入主屏，不分多块）──
    # ⚠️ 以下只是**接线自证**：编译闸门对「模板引用了 setup 没 return 的名字」失明
    #    （Vue 编得出，运行时才空白）。⛔ 别把它们当成「屏上好看」的验收。
    mount = _bigscreen_mount()
    raw = _BIGSCREEN_HTML.read_text(encoding="utf-8")
    # 页头图标是 monitor（投屏=一块屏幕）；chart 是「监控大盘」的图标，用户明确要求区分开。
    assert 'v-html="icons.monitor"' in mount, "大屏页头又用回 chart（与监控大盘撞图标）"

    # 地图是主屏的**主角**：地图与合计行在**同一张卡**里，⛔ 不再拆成右栏 KPI + 榜单。
    # 2026-11-07 起这屏是**可配置网格**（组件顺序 / 尺寸 / 有无都由布局决定），
    # 但地图仍是默认布局的第一块 —— 这条断的是「地图没被拆出运行视图」。
    assert '<section class="wall" v-show="view === \'ops\' && !focusView">' in mount, \
        "地图没并入运行主屏（又被拆成独立视图/多块了）"
    assert 'id="c-geo"' in mount, "主屏没有地图容器"

    # 状态条（Tier 0）：异常优先，一屏最该先回答「有没有事」。
    assert '{{ health.text }}' in mount, "页头没有状态条"
    assert "      asOf, nums, health, foot, alertRows, alertTotal,\n" in raw, \
        "状态条 / 4 个数字 / 页脚的名字没 return（编译得过，运行时空白）"

    # 右栏 4 个数字 + 页脚三项。数量本身就是判据：**一屏最多 4 个数字 + 1 张主图**。
    assert 'v-for="n in nums"' in mount, "右栏 4 个运行数字没进模板"
    assert '{{ foot.cost }}' in mount, "页脚缺成本"
    assert '{{ foot.semantic }}' in mount, "页脚缺语义库"
    assert '{{ foot.assets }}' in mount, "页脚缺资产台账"

    # 🔴 轮播与「地域独立视图」是**有意移除**的（用户明确要求一屏）。这里断的是「没有」：
    # 谁把它们加回来这条就红 —— 那不是样式问题，是把一屏又拆回去。
    assert 'rotateSeconds' not in mount and 'ROTATE_OPTIONS' not in raw, \
        "轮播又被加回来了（一屏放得下）"
    assert "view === 'geo'" not in mount, "受害人分布又被拆成独立视图了"
    # 但 `?view=geo` 这个**历史投屏链接**必须仍然可用（映射到主屏，⛔ 不是空白页）。
    assert "if (v === 'geo') return 'ops';" in raw, "老投屏链接 `?view=geo` 会变成空白页"

    # ── 可配置网格（2026-11-07 用户要求：组件可选、位置可拖、点数字卡能放大）────
    # ⚠️ 以下仍是**接线自证**：编译闸门对「模板引用了 setup 没 return 的名字」失明。
    assert 'v-for="(w, i) in layoutWidgets"' in mount, "组件不是按布局渲染的（又写死成一张屏了）"
    assert ':draggable="editing ? \'true\' : \'false\'"' in mount, \
        "组件没有拖拽开关（编辑态下才能拖）"
    assert '@dragenter.prevent="onDragEnter(i, $event)"' in mount, "拖动时没有就地重排"
    assert 'v-for="c in addableWidgets"' in mount, "没有「添加组件」入口"
    assert 'widgetTitle(w.key)' in mount, "组件标题没走服务端目录"
    # 点运行数字卡 → 临时放大成主图；⛔ 不改保存的布局（返回布局那条按钮必须在）。
    assert '@click="openFocus(n.key)"' in mount, "数字卡点了没反应（用户明确要求的展开）"
    assert 'id="c-focus"' in mount, "放大态没有图容器"
    assert '← 返回布局' in mount, "放大后回不去原布局"
    # 布局是**空间级**、写面仅管理员 ⇒ 编辑入口按 `canEdit` 显示。
    assert 'v-if="view === \'ops\' && canEdit"' in mount, "自定义入口没有按权限显示"
    assert "      layoutWidgets, catalog, sizes, canEdit, editing, saveNote, saveError, saveSaved,\n" in raw, \
        "布局 / 编辑态的名字没 return（编译得过，运行时整块空白）"
    assert "      focusView, addableWidgets, widgetTitle, widgetOk, widgetWhy, widgetNote,\n" in raw, \
        "组件标题 / 空态的名字没 return（编译得过，运行时整块空白）"
    assert "      onDragStart, onDragEnter, onDrop, onDragEnd, openFocus, closeFocus,\n" in raw, \
        "拖拽 / 放大的处理函数没 return（拖不动、点不开）"
    # 布局取数 / 保存：读面谁都行、写面 PUT 且只发 component 表。
    assert "getJson('/stats/bigscreen/layout', '')" in raw, "没有取布局（屏上永远是默认布局）"
    assert "method: 'PUT'" in raw, "布局保存没走 PUT"
    # 尺寸档必须有对应网格类，否则「改尺寸」在屏上没有任何变化。
    for cls in ('w-sm', 'w-md', 'w-lg', 'w-xl', 'w-wide'):
        assert '.' + cls + ' { grid-column: span' in raw, f"尺寸档 {cls} 没有网格规则"

    # 🔴 初始页是**左右分布**（地图左列通高、其余在右列），⛔ 不是上下分布：
    #    「主图」必须半宽**三行高**；写成 `span 12` 就退回用户否掉的那种上下堆叠。
    assert '.w-xl { grid-column: span 6; grid-row: span 3; }' in raw, \
        "主图档不是半宽通高 ⇒ 地图又被压成一行、回到上下分布"

    # 🔴🔴 地图的区县名必须由 **map 系列**画出来。绑 `geoIndex` 之后 ECharts 会把渲染
    #    交给 geo 组件并**忽略系列上的 label** ⇒ 整张图一个区县名都没有（SSR 实测：
    #    有 geoIndex 时文字节点 0 个）。⛔ 别"顺手"把 geo 组件加回来。
    assert 'geoIndex: 0' not in raw, \
        "地图绑回了 geo 组件 + geoIndex ⇒ 区县名会被整层忽略"

    # 前端兜底布局必须与服务端默认**逐项相等**（顺序 + 尺寸）：兜底只在接口挂掉时用，
    # 漂了就会「接口正常时左右分、挂掉时上下分」，而且没有任何报错。
    from octoever.utils.bigscreen_layout_store import default_layout as _default_layout
    for w in _default_layout():
        assert "{ key: '" + w["key"] + "', size: '" + w["size"] + "' }" in raw, \
            f"前端兜底布局的 {w['key']} 与服务端默认不一致（应为 {w['size']}）"

    # 🔴 组件目录是**服务端唯一真值**（`utils/bigscreen_layout_store.py::WIDGETS`）：
    #    JS 里那份只是离线兜底，但两份的 **key 集合必须相等** —— 少一个 ⇒ 布局接口
    #    挂掉时那个组件永远画不出（而且没有任何报错）。
    from octoever.utils.bigscreen_layout_store import WIDGETS
    fb = raw[raw.index("const WIDGET_FALLBACK = ["):]
    fb = fb[:fb.index("];")]
    for w in WIDGETS:
        assert "key: '" + w["key"] + "'" in fb, \
            f"前端兜底目录缺 {w['key']}（布局接口挂掉时那个组件画不出）"

    # ── 两个数据面并行取（缓存键与权限裁剪都不同：geo 带 days、按人裁行）────────
    assert "getJson('/stats/bigscreen', qs)" in raw, "主屏没接自己的数据面"
    assert "getJson('/stats/bigscreen/geo'," in raw, "地图没接自己的数据面"
    # 🔴 时间窗必须**进请求**：后端按 `days` 进缓存键，前端不传就永远「全部时间」
    # —— 这曾是本屏的真缺陷（选择器加了但不生效）。
    assert " + 'days=' + geoDays.value" in raw, "时间窗没有进取数请求（永远「全部时间」）"
    assert "      geoOk, geoWhy, geoCityName, geoDistricts, geoCovered, geoTotal, geoUnmatched, geoPercap,\n" in raw, \
        "geo 的名字没 return（编译得过，运行时整块空白）"
    # ⚠️ `fmt` 是**全局函数**，模板里直接用 ⇒ 漏 return 时编译照样绿、数字位置空白。
    assert "      geoMetricLabel, fmtRank, moneyShort, fmt,\n" in raw, \
        "geo 模板用到的 fmt / moneyShort 没 return（编译得过，运行时渲染成空）"
    # 🔴 着色口径与时间窗都必须是**模板里真绑了**的：漏一个，屏上就没有那组药丸，
    # 而编译闸门对「模板引用了 setup 没 return 的名字」失明（按钮组渲染成空也行）。
    assert 'v-for="m in GEO_METRICS"' in mount, "着色口径那组按钮没进模板"
    assert 'v-for="d in GEO_DAYS"' in mount, "时间窗那组按钮没进模板"
    assert "      geoMetric, geoDays, GEO_METRICS, GEO_DAYS, setGeoMetric, setGeoDays,\n" in raw, \
        "屏上可选的名字没 return（药丸组渲染成空、点了没反应）"
    # 🔴 取不到数时三格必须是「—」：`geoTotal` 的兜底是 0，直接渲染就是「把不知道说成零」。
    assert "{{ geoOk ? fmt(geoTotal.victims) : '—' }}" in mount, "合计行在无数据时会画成 0"
    # 🔴 这条是**口径**不是样式：地图只画地址能匹配到区县的人，匹配不上的必须单列，
    # 否则 13 个区都有色块 ⇒ 看起来"覆盖了全市"，是假的。
    assert 'v-if="geoOk && geoUnmatched.victims > 0"' in mount, \
        "模板里没摆「未归入区县」那条 —— 地图会显得覆盖全市"

    # ── 资产治理视图（2026-10-25）：同一个页面壳，靠 `?view=assets` 切数据面 ──
    # ⚠️ 同样只是**接线自证**：`view` 忘了 return 时模板照样编得过，运行时那一整块是空的。
    assert "const view = ref(readView());" in raw, "视图状态没接 URL（投屏链接进不去资产屏）"
    assert "/stats/assetscreen" in raw, "资产视图没接自己的数据面"


def test_every_template_literal_is_sliced_out():
    """抽取哨兵：张数对得上，且几个「必须有」的模板真的在里面（防抽取退化成 0/漏行内写法）。

    变异：把 `_extract` 的正则改成只认 `^\\s*template:` ⇒ `msg-error`/`msg-chat` 与 3 个
    单引号模板一起消失 ⇒ 这条红。
    """
    for f, want in _EXPECT_COUNT.items():
        got = len(_extract(f))
        assert got == want, f"{f} 切出 {got} 个模板，期望 {want} 个"
    assert len(TEMPLATES) == sum(_EXPECT_COUNT.values())
    # 行内写法（`app.component('msg-error', { … template: \`…\` })`）必须在
    assert "msg-error" in TEMPLATES and "msg-chat" in TEMPLATES
    # 单引号写法（tpl-modal / insight-tpl-modal / pin-board-modal）
    assert "tpl-modal" in TEMPLATES and "insight-tpl-modal" in TEMPLATES and "pin-board-modal" in TEMPLATES
    # 最近几批改过的那几个模板也必须在（`corpus-panel` 是 2026-09-27 的语料库屏，
    # 同日从独立弹窗搬进 semantic-modal 的语料 tab，组件名 `corpus-modal` → `corpus-panel`）
    for c in ("history-panel", "settings-modal", "semantic-modal", "user-manage-modal", "corpus-panel"):
        assert c in TEMPLATES, f"{c} 没被切出来"
    assert 'id="rightbar"' in TEMPLATES["history-panel"]


def test_rls_modal_states_both_failure_modes_and_splits_sections():
    """行级权限弹层（`rls-modal`）的设计红线 —— 设计稿 §10.2。

    ⚠️ 那两句空态文案**不是装饰**：不写，运维必然把「没配规则」当成「配了没生效」，
    或者把「用户缺属性 ⇒ 查询被拒」当成「查询报错」。

    变异：删掉「未配置规则 = 不过滤」这半句，或把 ①②③ 任一分区标题抹掉 ⇒ 这条红。
    """
    tpl = TEMPLATES["rls-modal"]
    # ① 空态必须说人话（两种失败模式的完整边界）
    assert "未配置规则 = 不过滤" in tpl
    assert "拒绝查询" in tpl
    # ② 用户属性 / 规则 / 预览 三块必须分区（删规则不许连坐属性）
    for sec in ("① 用户属性", "② 规则", "③ 预览"):
        assert sec in tpl, f"缺少分区：{sec}"
    # ③ 删规则=两击武装（删规则会立刻放大可见范围）
    src = (_JS_DIR / "app.js").read_text(encoding="utf-8")
    assert "Q.armDelete('rls:rule:'" in src
    # ④ 预览区必须显式写「不执行」—— 否则管理员会以为这里能跑 SQL
    assert "不执行" in tpl


# 🔴 登记用 `xfail(strict=True)` 而**不是**测试体里调 `pytest.xfail()`：后者不是 strict ——
#    修好之后照样报 xfail，登记就永远烂在仓里。strict 的做法是「意外通过（XPASS）⇒ 红」。
_PARAMS = [
    pytest.param(k, marks=pytest.mark.xfail(strict=True, reason=_KNOWN_BAD[k]))
    if k in _KNOWN_BAD else k
    for k in sorted(TEMPLATES)
]


@pytest.mark.parametrize("key", _PARAMS, ids=sorted(TEMPLATES))
def test_portal_template_compiles(key):
    """每个模板都真编一遍（`onError` 直接抛 ⇒ 有任何结构错就红）。

    变异：① 在 `history-panel` 的模板注释里塞一个反引号 ⇒ 模板串提前闭合 ⇒ 红
    （写那一批时我真踩过一次）；② 删掉任一模板里的一个 `</div>` ⇒ 红；
    ③ 把 `semantic-modal` 第 56 / 152 行那两个标签名**换回**原样（`</template>` / `</div>`
    写反位）⇒ 红（这条认的是本轮修好的那个存量错；修之前它是 XPASS ⇒ 红的登记牙齿）。
    """
    bad = _compile_all()
    assert key not in bad, f"{key} 模板编译失败（页面会白屏/局部不渲染）：{bad.get(key)}"


def test_no_bare_underscore_identifier_in_expressions():
    r"""模板表达式里**不许**出现裸的 `_` / `$` 开头标识符（成员访问如 `Q._x` 不受限）。

    🔴 这条是 2026-09-27 用户报「工具栏里 prompt/洞察的 ✎ 点了打不开」的根因闸门。
    门户模板是**运行时编译**的：生成代码是 `with (_ctx) { … }`，而 Vue 给这条路径用的
    `RuntimeCompiledPublicInstanceProxyHandlers.has` 明确**排除 `_`/`$` 开头的键**
    （防止 `with` 遮蔽编译器注入的 `_createElementVNode` 等）⇒ data 里叫 `_delArm`、
    模板里写裸 `_delArm`，`with` 对象说「我没有这个键」、全局也没有 ⇒ 渲染时
    `ReferenceError: _delArm is not defined`。**首屏不报**（v-if 关着，那段渲染函数没走到），
    弹窗一挂载就抛 ⇒ 界面表现是「点了没反应」。

    ⚠️ 为什么必须单独一条：`compile()` 只做**编译期**检查，这个 ReferenceError 是
    **运行期**的 ⇒ 上面那条真编闸门对它**结构上失明**（修好前它全绿）。

    变异：① 把任一模板里的 `delArm` 改回 `_delArm`（裸用）⇒ 红；② 把 `Q.delArm` 改成
    `Q._delArm` ⇒ **绿**（成员访问本来就没事，这一对才证明规则范围划对了）；③ 把某个
    `$emit` 改成 `$emit2` ⇒ 红（`$` 那条规则真的在判）；④ 把 `_extract` 之外那段 AST 遍历
    改成收不到表达式（如 `n.type === 5` → `n.type === 59`）⇒ 哨兵红（否则抽取一退化，
    这条就变成永远绿的空断言）；⑤ 在 `board.html` 的模板里插一句 `{{ _x }}` ⇒ 红
    （手写页那半边真的在扫）；⑥ 把剥 `<script>` 的正则改成 `<script[\s\S]*`（贪婪，吃光整页）
    ⇒ html 哨兵红。
    """
    scan = _scan_all()
    # 哨兵：**两支各钉一条下限**（2026-09-27 实测 interp=367 / dir=1719 —— 逐次编辑会变，
    # 所以钉下限不钉精确值，留一倍余量）。⚠️ 必须分开钉：只钉总数的话，砍掉其中一支（比如
    # 插值那支）另一支还能撑住总数 ⇒ 哨兵不响（我第一版就是这么写的，M4 变异当场给它照出来了）。
    # 要抓的是「AST 遍历退化 / compiler-dom 升级后节点 type 编号变了 ⇒ 永远绿」那一类。
    assert scan["interp"] > 200, f"只扫到 {scan['interp']} 条插值表达式，插值那一支退化了"
    assert scan["dir"] > 800, f"只扫到 {scan['dir']} 条指令表达式，指令那一支退化了"
    # 哨兵：手写页那一半（实测 7 个文件 / 36548 字符的表达式文本）。防剥 `<script>` 的正则
    # 一不小心把整页吃掉 ⇒ 手写页那半静默变空 ⇒ 永远绿。
    assert scan["html_files"] >= 6 and scan["html_chars"] > 20000, (
        f"手写页只抠到 {scan['html_files']} 个文件 / {scan['html_chars']} 字符，抽取退化了")
    bare = scan["bare"]
    assert not bare, (
        "模板表达式里有裸的下划线/美元标识符（运行时编译的 `with(_ctx)` 看不见它们 ⇒ "
        "渲染时 ReferenceError，界面表现为「点了没反应」）：\n"
        + "\n".join(f"  {key}: {ident}  在 {expr!r}" for key, ident, expr in bare)
        + "\n  ⇒ data 属性换个非下划线名，或改用成员访问（`Q._x` / `this._x`）。")


def test_the_known_bad_registry_matches_reality():
    """登记表与现实**必须一致**：登记了却编得过 ⇒ 红（逼着删登记）；编不过却没登记 ⇒ 红。

    变异：① 把 `_KNOWN_BAD` 写回 `{"semantic-modal": …}`（该模板本轮已修好）⇒ 红；
    ② 在任一模板里删掉一个 `</div>`（编不过）而登记表仍空 ⇒ 红。
    """
    bad = _compile_all()
    assert set(bad) == set(_KNOWN_BAD), (
        f"编译失败的模板与登记表对不上：\n  实失败={sorted(bad)}\n  登记={sorted(_KNOWN_BAD)}\n"
        f"  （新坏的：{sorted(set(bad) - set(_KNOWN_BAD))}；已修好、该删登记的："
        f"{sorted(set(_KNOWN_BAD) - set(bad))}）")
    for key, why in _KNOWN_BAD.items():
        assert "missing end tag" in bad[key], f"{key} 的错变了，登记的理由要跟着改：{bad[key]!r}"
        assert why


_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# 「tab 不等于 X」式的判据。⛔ 刻意写成**允许空格**的形态，别只匹配 `tab!==`。
_NEGATED_TAB = re.compile(r"\btab\s*!==?")


def test_no_negated_tab_predicate_in_semantic_modal():
    r"""语义层弹窗的模板里**不许**出现「否定式 tab 判据」（tab 不等于某值）。

    🔴 这条闸门防的是**成因**，不是某一个实例：这一屏有三处按 tab 决定显示哪块面板，原先
    全部写成否定式（排除 relations、排除 graph…）。那种写法的失效模式是**静默**的 ——
    新增一个 tab 时只要漏排除一处，多出来的那块面板就会在该 tab 下一起渲染（或反过来少一块），
    而**构建、模板编译、真编闸门全绿**，只有肉眼看界面才发现。语料 tab 就是这么漏的：
    同屏三处里两处记得排除、第三处没排。

    现在一律**正向枚举**（`['terms','metrics'].includes(tab)`）：要显示就点名，漏点名 = 不显示，
    是**可见**的失败。⚠️ 这条规则挡不住「把判据藏进 computed」（`v-if="!noTermsPane"`），
    它只保证**照现有写法再加一个 tab 不会再漏** —— 别把它当成完整保证。

    变异：① 把任一处 `['terms','metrics'].includes(tab)` 改回否定式 ⇒ 红（**这个变异同时就是
    那个 bug 的复发**，判别力自带）；② 把三处枚举全改成恒真的 `v-if="true"` ⇒ 哨兵红
    （`n >= 3` 那行，证明哨兵真的在防「判据被删光 ⇒ 这条永远绿」）。
    """
    tpl = TEMPLATES["semantic-modal"]
    # 注释先剥掉：注释里的文字永远不会被求值，写进判据里只会让「不许描述这个写法」变成一条
    # 说不通的规矩。
    live = _HTML_COMMENT.sub("", tpl)
    hit = _NEGATED_TAB.search(live)
    assert hit is None, (
        "语义层弹窗里出现了否定式的 tab 判据（新增 tab 时会静默漏排除 ⇒ 多/少一块面板）："
        f"\n  {live[max(0, hit.start() - 60):hit.end() + 60]!r}"
        "\n  ⇒ 改成正向枚举，如 v-if=\"['terms','metrics'].includes(tab)\"。")
    # 哨兵：正向枚举必须真的还在（实测本模板 3 处 `.includes(tab)`）。钉下限不钉精确值 ——
    # 逐次编辑会变。⛔ 没有它，把三处判据全删掉这条会**照样绿**。
    n = live.count(".includes(tab)")
    assert n >= 3, f"只找到 {n} 处正向 tab 枚举（应 ≥3）⇒ 抽取退化或判据被删，这条闸门形同虚设"


_SEM_TAB_BTN = re.compile(r"@click=\"tab='(\w+)'\"")
_SEM_PRED = re.compile(r'v-(?:if|show|else-if)\s*=\s*"([^"]*)"')
# 内容区的锚：loading 闸。
_SEM_CONTENT_ANCHOR = '<div v-if="loading"'


def test_every_semantic_tab_button_has_a_content_block():
    r"""语义层弹窗里**每一枚 tab 按钮都必须有对应的内容判据** —— 否则那一屏是真·全白。

    🔴 这条闸门是 2026-09-27 删掉那枚死「图谱」tab 时补的，防的就是它那一类：图谱 tab 的按钮
    在、`:click` 切得动、**但没有任何 `v-if` 提到 'graph'** ⇒ 点开是一整块空白；`renderGraph()`
    找的 `#semantic-graph` 全仓不存在、函数第一行就是 `if (!el) return`。
    而上面三条闸门对它**全部失明**：模板编得过、没有裸下划线、组件也都注册了。
    漏法也极其顺手 —— 复制一枚按钮改个名，忘了补内容块，构建/编译/渲染都一声不吭。

    🔴 判据只在 **loading 闸之后的内容区**里找。第一版是全模板扫，结果**对 relations 是空的**：
    搜索框那处 `['terms','metrics','relations'].includes(tab)`（它在 loading 闸**之前**，是工具条
    不是内容块）也让 relations "看起来有内容" ⇒ 把 relations 的内容块整块删掉，闸门照样绿
    （写这条时 N3 变异当场照出来的）。⚠️ 工具条/搜索框**本来就不该**顶替内容块：只被它们覆盖的
    tab，切过去同样是一片空白。

    ⚠️ 判据是「**某处** v-if/v-show/v-else-if 的字面量里出现了这个名字」，只保证下界：
    把内容判据藏进 computed（`v-if="showTermsPane"`）会让这条**误报**（红得没道理），
    那时把该 tab 加进下面的白名单并写明理由，⛔ 别把判据倒过来放宽成「找不到就跳过」。

    ⚠️ 那条 `len(tabs) >= 4` 的哨兵在**合法地删掉一枚 tab** 时也会红 —— 这是**有意的**
    （与本文件 `_EXPECT_COUNT` 同一个套路）：改下限要顺手改，比静默少抽一枚按钮好。

    变异：① 删掉 `<div v-if="tab==='relations'">` 那行 ⇒ 红（**这正是图谱那个错的原样复发**）；
    ② 删掉 relations 那枚 tab 按钮 ⇒ 哨兵红（剩下的按钮 < 4）；③ 把 `_SEM_PRED` 换成只认
    `v-if` 又恰好没有 `v-if` 命中 ⇒ 红（证明这个正则真的在读属性值，不是恒真）。
    """
    live = _HTML_COMMENT.sub("", TEMPLATES["semantic-modal"])
    tabs = sorted(set(_SEM_TAB_BTN.findall(live)))
    # 哨兵：按钮抽取退化 ⇒ 下面的循环变成空转、永远绿。
    assert len(tabs) >= 4, f"只找到 {len(tabs)} 枚 tab 按钮（{tabs}）⇒ 抽取退化，这条闸门形同虚设"
    parts = live.split(_SEM_CONTENT_ANCHOR, 1)
    assert len(parts) == 2, "找不到 loading 闸 ⇒ 定位不到内容区，抽取退化"
    content = parts[1]
    # 哨兵：内容区必须真是那一大块（实测 >2 万字符）；锚一变空 ⇒ 下面的判据全部落空 ⇒ 永远绿。
    assert len(content) > 5000, f"内容区只抠到 {len(content)} 字符 ⇒ 锚错了，这条闸门形同虚设"
    preds = _SEM_PRED.findall(content)
    assert preds, "内容区里一个 v-if/v-show 都没抠到 ⇒ 抽取退化"
    orphans = [t for t in tabs if not any(f"'{t}'" in p for p in preds)]
    assert not orphans, (
        f"这些 tab 按钮点了以后**内容区里没有任何内容块**（切过去是一整块空白）：{orphans}\n"
        "  ⇒ 要么补内容块（并让它的 v-if 字面量里出现 tab 名），要么删掉这枚按钮。\n"
        "  ⚠️ 判据是字面量包含 tab 名；若内容由 computed 控制，请把它加进白名单并写明理由。")


# 两击武装的**状态住在两个不同的对象上**：组件侧 `app.mixin` 的 `data.delArm`（配组件的
# `armDelete()` 方法），与 `QueryStore` 自己那份 `Q.delArm`（配 `Q.armDelete()`；它不是组件、
# 拿不到 mixin ⇒ 只能有第二份）。⚠️ 两个名字都叫 `delArm` 且都**在作用域里** ⇒ 模板读错那份时
# **编译通过、渲染也不报错**，只是那颗按钮永远不会点亮 —— 上面两条闸门都抓不到这一类。
_BTN = re.compile(r"<button[^>]*>")
_CLICK = re.compile(r'@click(?:\.\w+)*\s*=\s*"([^"]*)"')
_ARM = re.compile(r"arm-on'\s*:\s*([\w$.]+)\s*===")


def _receiver(expr: str) -> str:
    """武装表达式的归属：`Q.delArm` → `Q`；`delArm` / `this.delArm` → 组件。"""
    return "Q" if expr.startswith("Q.") else "组件"


def _armed_buttons() -> list[tuple[str, str, str, str]]:
    """`[(组件名, click 处理函数, 武装表达式, 归属)]` —— 全部门都有 `arm-on` 绑定的 `<button>`。"""
    out: list[tuple[str, str, str, str]] = []
    for key, tpl in TEMPLATES.items():
        for tag in _BTN.findall(tpl):
            m = _ARM.search(tag)
            if not m:
                continue
            c = _CLICK.search(tag)
            out.append((key, c.group(1) if c else "", m.group(1), _receiver(m.group(1))))
    return out


def test_armed_button_reads_the_delarm_it_actually_arms():
    r"""🔴 **谁武装的，模板里就得读谁的 `delArm`** —— 混了就是「点了没反应、也不会二次武装」。

    `corpus-panel` 那三颗按钮（删除 / 补收 / 重建）点的是 `Q.xxx()` ⇒ 武装的是 **`Q.delArm`**，
    而模板一开始读的是裸 `delArm`（组件侧那份）⇒ 永远是 `null`，按钮永远不点亮；用户视角是
    「点了没删、也没有二次武装的提示，只弹了个右上角的 toast」（2026-09-27 用户报的）。
    ⛔ **这条不是风格问题**：同屏还有 `fav:` / `group:` / `conv:` / `history` 四种键共用一个
    `delArm`，读错对象等于那颗按钮**从不进入武装态**。

    变异：① 把 `corpus-panel` 删除钮的 `Q.delArm` 改回裸 `delArm` ⇒ 红；
          ② 把 `Q.deleteFavorite`（L1641 那颗）的 `Q.delArm` 改成 `delArm` ⇒ 红；
          ③ 把 `_ARM` 换成 `arm-on'\s*:`（不再抓 `===`）⇒ 表达式抓成半个 ⇒ 哨兵红 —— 防的是
             「正则悄悄退化成一条都抓不到 ⇒ 永远绿」。
    """
    armed = _armed_buttons()
    # 哨兵：实测 11 颗（2026-09-27）。钉下限不钉精确值，留一倍余量。
    assert len(armed) >= 8, f"只扫到 {len(armed)} 颗武装按钮，正则退化了"
    bad = []
    for key, handler, arm_expr, arm_recv in armed:
        if not handler:
            continue
        # 处理函数的归属：`Q.foo(...)` → Q；其余（`foo(...)` / `this.foo(...)`）→ 组件。
        fn_recv = "Q" if handler.startswith("Q.") else "组件"
        if fn_recv != arm_recv:
            bad.append(f"  {key}: @click={handler!r}（武装在 {fn_recv}）却读 {arm_expr!r}（{arm_recv}）")
    assert not bad, (
        "武装键读错了对象 —— 按钮永远不会点亮（点了没反应，也没有二次确认）：\n"
        + "\n".join(bad)
        + "\n  ⇒ 处理函数是 `Q.xxx()` 就写 `Q.delArm`；是组件自己的方法就写裸 `delArm`。")


_VFOR = re.compile(r"v-for\s*=\s*\"[^\"]*?\bin\s+([A-Za-z_$][\w$]*)")


def _store_copies_into_local_state() -> list[str]:
    """`[(组件, 集合名, 证据)]` —— 把 **store 状态整份拷进组件本地 data** 的 v-for 集合。

    判据只有一条、刻意收得很紧：组件体里出现 `this.<名> = Q.<…>`（**从 store 赋值**），
    且模板里 `v-for="… in <名>"`。
    ⚠️ 我第一版写宽了 —— 判「组件里出现过任意 `Q.load*()`」+「`this.<名> = …`」，结果 6 条存量
    组件（left-nav-bar / status-bar / chart-view ×2 / param-templates ×2）全被误报：它们各自的
    `Q.load*()` 与那个本地列表**无关**（列表来自自己的 fetch）。⇒ 收成「赋值的右边就是 `Q.`」，
    这才是这个 bug 的真身：**拷贝的是 store 的对象，store 之后的更新回不到拷贝上**。
    """
    out: list[str] = []
    src = _read("app.js")
    starts = [(m.start(), m.group(1)) for m in re.finditer(r"app\.component\(\s*['\"]([^'\"]+)['\"]", src)]
    assert len(starts) >= 30, f"只扫到 {len(starts)} 个组件，抽取退化了"
    for i, (pos, _name) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(src)
        body = src[pos:end]
        copied = {m.group(1): m.group(2) for m in re.finditer(r"this\.(\w+)\s*=\s*(Q\.\w+)", body)}
        for name in set(_VFOR.findall(body)) & set(copied):
            out.append(f"  {_component_name(src, pos)}: this.{name} = {copied[name]}，"
                       f"而模板 v-for=\"… in {name}\"")
    return out


def test_store_state_is_not_copied_into_component_local_data():
    """🔴 **从 store 拷进本地 data 的集合，store 之后的更新回不到拷贝上**。

    `corpus-panel` 原来（还叫 `corpus-modal` 时）是 `data(){list:[]}` + `load(){this.list = Q.corpus || []}`：删一条走的是
    `Q.deleteCorpusExample` → `Q.loadCorpus()`，更新的是 **`Q.corpus`**，那份拷贝看不见 ⇒
    界面上「删成功了但那一行还在」，得关掉弹窗重开才消失（2026-09-27 用户报的「没有实时删除」）。
    ⇒ 修法是 `list` 变成读 `Q.corpus` 的 computed，组件里不再有任何 `this.list = …`。

    变异：把 `list() { return Q.corpus || []; }` 挪回 `data()`、`load()` 里补回
    `this.list = Q.corpus || [];` ⇒ 红（模板计数不变 ⇒ 红的确是本条）。

    ⚠️ 与 `test_armed_button_reads_the_delarm_it_actually_arms` 是同一次用户报障的两条独立根因：
    那条管「点不亮」，这条管「删了不消失」；两条各自有独立变异。
    """
    bad = _store_copies_into_local_state()
    assert not bad, (
        "有把 store 状态拷进组件本地 data 的 v-for 集合 —— store 侧的更新不会回写到拷贝，"
        "界面表现为「数据变了但列表不动」：\n" + "\n".join(bad)
        + "\n  ⇒ 改成读 store 的 computed（`list() { return Q.xxx || []; }`），组件里别赋值。")


_TEXTAREA = re.compile(r"<textarea\b[^>]*>")


def test_corpus_editor_does_not_autosave_on_blur_or_enter():
    r"""🔴 **多行 SQL 的编辑框不许自动保存**：每个 `<textarea>` 都必须挂
    `@keydown="onKey(…)"`（方法内部分档：Ctrl/Cmd+Enter 保存、Esc 取消），
    ⛔ 不许 `@blur`、也不许裸 `@keydown.enter`。

    这条闸门防的是**成因**，不是某一个实例 —— 本文件收藏改名那处（`app.js:1625`）同挂
    `@keydown.enter` + `@blur`，单行输入框受得住；语料编辑框里装的是**多行 SQL**，两条都踩：
    ① 裸 `enter` ⇒ 敲个换行就把半截 SQL 提交了；
    ② `@blur` + 「保存」按钮 ⇒ **两次 PUT**（先 blur 后 click），第二次还带着同样的内容。

    ⚠️ 范围**只到 `corpus-panel`**，不是全仓：会话里那个「编辑消息」的 `<textarea>` 是**有意**
    用 `@keydown.enter.prevent` 确认的（一两行的短文本，回车就提交是它的语义）。
    放宽到全仓就得给那个框开例外，反而把这条的真实判据稀释成一条白名单。
    ⚠️ 它挡不住 `onKey` 内部被改坏（比如把 `metaKey||ctrlKey` 判成裸回车）—— 那一层由
    `frontend-crawl/src/main-ui-smoke.test.js` 的 store 用例与真机兜，别把这条当完整保证。

    变异：① 把 SQL 框的 `@keydown="onKey(ex,$event)"` 换成 `@blur="save(ex)"` ⇒ 红；
          ② 换成 `@keydown.enter="save(ex)"` ⇒ 红；
          ③ 只删掉问题框那处的 `@keydown="onKey(` ⇒ 红（判据是**每个** textarea，不是"至少一个"）。
    """
    tpl = TEMPLATES.get("corpus-panel")
    assert tpl, "没抽到 corpus-panel 的模板串（抽取退化了）"
    areas = _TEXTAREA.findall(tpl)
    # 哨兵：实测 2 个（问题 / SQL）。少一个说明抽取漏了，别再往下判。
    assert len(areas) >= 2, f"corpus-panel 里只扫到 {len(areas)} 个 <textarea>，抽取退化了"
    bad = [t for t in areas
           if "@blur" in t or re.search(r"@keydown\.enter\b", t) or '@keydown="onKey(' not in t]
    assert not bad, (
        "语料编辑框的键盘绑定不对 —— 多行 SQL 上自动保存会吃掉回车、或与保存按钮叠加成两次 PUT：\n"
        + "\n".join(f"  {t[:120]}…" for t in bad)
        + '\n  ⇒ 每个 <textarea> 都挂 @keydown="onKey(ex,$event)"，由 onKey 分档。')


# 带连字符的**自定义标签**（`<corpus-panel>`）—— 原生标签（div/span/input…）都是单词，所以
# 「含连字符」本身就是「这是个组件」的判据。⛔ 不要收成 `<([a-z]+)`：那会把 `<div>` 当组件名。
_HYPHEN_TAG = re.compile(r"<([a-z]+-[a-z][a-z-]*)[\s>/]")


def _registered_components() -> set[str]:
    return set(re.findall(r"app\.component\(\s*['\"]([^'\"]+)['\"]", _read("app.js")))


# 注册了但**全仓没有任何引用**的组件：这不是「漏挂」，是有据可查的存量（见下），所以放行。
# ⛔ 往这里加名字 = 承认一个组件永远不渲染 —— 那是白注册（只有它的模板还占着 `_EXPECT_COUNT`）。
_UNREFERENCED_OK = {
    "user-manage-modal": "存量：v0.11.5 「移除旧 `user-manage-modal` 弹窗挂载」时只删了挂载、"
                         "没删注册（见 docs/versions/archive/ARCHIVE-v0.10-v0.12.md）⇒ 组件表里一直挂着",
}


def _referenced_components() -> dict[str, list[str]]:
    """`{标签名: [出处…]}` —— `app.js` 的模板串里 + `index.html` 里出现的自定义标签。

    ⚠️ 两处都要**先剥 HTML 注释**：注释里提到 `<foo-bar>`（比如解释「这一块从 `<x>` 搬来」）
       并不是真的引用它；Vue 编译时注释本来就整段丢掉。
    """
    out: dict[str, list[str]] = {}
    for key, tpl in TEMPLATES.items():
        tpl = re.sub(r"<!--[\s\S]*?-->", " ", tpl)
        for t in set(_HYPHEN_TAG.findall(tpl)):
            out.setdefault(t, []).append(f"{key} 模板")
    raw = (_REPO / "src" / "octoever" / "static" / "index.html").read_text(encoding="utf-8")
    raw = re.sub(r"<script\b[\s\S]*?</script>", " ", raw, flags=re.IGNORECASE)
    raw = re.sub(r"<!--[\s\S]*?-->", " ", raw)
    for t in set(_HYPHEN_TAG.findall(raw)):
        out.setdefault(t, []).append("index.html")
    return out


def test_every_referenced_component_is_registered():
    r"""🔴 模板串 / `index.html` 里用到的**自定义标签**必须真的被 `app.component()` 注册过。

    门户没有构建步骤：名字拼错、或改名只改了半边（注册改了而挂载没改，或反过来）时，
    Vue 只在**运行期**打一句 `Failed to resolve component: foo-bar`，而 `vue.global.prod.js`
    把这个 warn 剥掉了 ⇒ 用户看到的是**那一块整个不渲染**，控制台也不说话。
    ⛔ 编译闸门对这一类**结构上失明**：`<foo-bar>` 是个未知标签，compile 照样绿。
    这条闸门是 2026-09-27 搬语料屏时立的 —— 那一次同时有「注册改名」和「删 index.html 挂载」
    两个动作，任一漏做都落进这个静默坑。

    **两个方向都查**（反方向＝注册了却没人用 ⇒ 那一屏**静默不可达**，正是这次搬语料屏的风险：
    只要忘了在 semantic-modal 里挂上 `<corpus-panel>`，注册还在、测试全绿，而语料屏永远打不开）。

    变异：① 把 `app.component('corpus-panel'` 改回 `'corpus-modal'`（模板里仍是 `<corpus-panel>`）
    ⇒ 红；② 在 `index.html` 把删掉的那行 `<corpus-modal …>` 加回来 ⇒ 红；
    ③ 删掉 semantic-modal 里那行 `<corpus-panel v-if="tab==='corpus'">` ⇒ 红（反方向）；
    ④ 把 `_HYPHEN_TAG` 放宽成 `re.compile(r"<([a-z]+)")` ⇒ 哨兵红（`div`/`span` 全被当成组件）。
    """
    reg = _registered_components()
    assert len(reg) >= 30, f"只扫到 {len(reg)} 个注册组件，抽取退化了"
    ref = _referenced_components()
    assert len(ref) >= 20, f"只扫到 {len(ref)} 个被引用的自定义标签，抽取退化了"
    missing = {t: v for t, v in ref.items() if t not in reg}
    assert not missing, (
        "这些自定义标签被用到、却没有任何 `app.component()` 注册 —— 运行期 Vue 只报一句 warn"
        "（prod 构建里连 warn 都没有），界面表现为那一块**静默不渲染**：\n"
        + "\n".join(f"  <{t}> ← {', '.join(v)}" for t, v in sorted(missing.items()))
        + "\n  ⇒ 要么补注册，要么把引用一起改掉（改名时两处必须同批改）。")
    dead = reg - set(ref) - set(_UNREFERENCED_OK)
    assert not dead, (
        "这些组件注册了却**全仓没有任何引用** —— 它们永远不会渲染（那一屏静默不可达）：\n"
        + "\n".join(f"  {t}" for t in sorted(dead))
        + "\n  ⇒ 要么补上挂载/引用，要么删掉注册（同时改 `_EXPECT_COUNT`）；"
          f"确有原因就登记进 `_UNREFERENCED_OK`（现有：{sorted(_UNREFERENCED_OK)}）。")


# ── 模板读的 store 键，store 里必须声明过 ─────────────────────────────────────
_STORES_DIR = _JS_DIR / "stores"

# store 文件 → 它声明的是哪个命名空间。`index.html` 的脚本次序就是这么装配的：
# `app-store.js` 是 `reactive({…})` 字面量；三个 `query-*.js` 依次 extend 同一个 QueryStore。
# ⛔ 新增/删除 store 文件必须在这里登记 —— `_declared_keys` 的哨兵会拿它跟目录实际内容对账。
_STORE_NS = {
    "app-store.js": "App",
    "query-store.js": "Q",
    "query-schema.js": "Q",
    "query-history.js": "Q",
}


def _strip_block_comments(text: str) -> str:
    r"""去掉 `/* … */` 块注释。

    ⚠️ **只剥块注释、不剥 `//`**：store 里有 `fetch('/api/v1/history/hot?limit=8')` 这类
    含 `//` 的**字符串字面量**，按行剥会把它截断 ⇒（声明侧）把好键判成未声明 = 假红，
    （引用侧）漏掉真引用 = 假绿。块注释则是纯说明文字，实测两处会伪装成引用
    （`Q._editCorpus*` / `Q._editCorpusId`）⇒ 必须剥。
    """
    return re.sub(r"/\*[\s\S]*?\*/", " ", text)


_DECL_LITERAL = re.compile(r"^\s*(?:async\s+)?(?:get\s+|set\s+)?([A-Za-z_$][\w$]*)\s*[:(]", re.MULTILINE)
_DECL_ASSIGN_NS = re.compile(r"\b(?:App|Q)\.([A-Za-z_$][\w$]*)\s*=(?!=)")
_DECL_ASSIGN_THIS = re.compile(r"\bthis\.([A-Za-z_$][\w$]*)\s*=(?!=)")
_REF_NS = re.compile(r"\b(App|Q)\.([A-Za-z_$][\w$]*)")


def _declared_keys() -> dict[str, set[str]]:
    """`App` / `Q` 各自声明过的键 —— **三种写法都算**：对象字面量键、`App.x=`/`Q.x=`、`this.x=`。

    ⚠️ 门户的 store 不是单一写法：`app-store.js` 是 `reactive({…})` 字面量，而 `query-*.js` 是
    `(function(Q){ Q.loadHistory = async function(){…} })` 的**赋值**风格（内部状态写 `this.x=`）。
    只认字面量键会把整个 QueryStore 判成空集 ⇒ 满屏假红。
    """
    files = {p.name for p in _STORES_DIR.glob("*.js")}
    assert files == set(_STORE_NS), (
        f"`js/stores/` 的实际文件与 `_STORE_NS` 对不上：{sorted(files ^ set(_STORE_NS))} 没登记 —— "
        "未登记的 store 会被静默跳过（这条闸门对它失明）")
    out: dict[str, set[str]] = {"App": set(), "Q": set()}
    for fname, ns in _STORE_NS.items():
        src = _strip_block_comments((_STORES_DIR / fname).read_text(encoding="utf-8"))
        out[ns] |= set(_DECL_LITERAL.findall(src))
        out[ns] |= set(_DECL_ASSIGN_NS.findall(src))
        out[ns] |= set(_DECL_ASSIGN_THIS.findall(src))
    return out


def _referenced_store_keys() -> dict[str, dict[str, set[str]]]:
    """`{命名空间: {键: {出处}}}` —— 模板串 + 手写页模板表达式里的 `App.x` / `Q.x`。

    ⚠️ 两处都要先剥注释：JS 模板串里的 `/* … */` 说明文字会写到 `Q._editCorpus*` 这种**前缀**
    （不是真引用），HTML 注释同理（Vue 编译时整段丢掉）。
    """
    out: dict[str, dict[str, set[str]]] = {"App": {}, "Q": {}}
    sources = dict(TEMPLATES)
    sources.update({f"HTML:{k}": v for k, v in HTML_EXPRS.items()})
    for where, text in sources.items():
        text = _strip_block_comments(re.sub(r"<!--[\s\S]*?-->", " ", text))
        for ns, name in _REF_NS.findall(text):
            out[ns].setdefault(name, set()).add(where)
    return out


def test_模板读的_store_键都声明过():
    r"""🔴 **模板里读的 `App.x` / `Q.x`，store 里必须真的声明过那个键**。

    真身是一次**自己引入的回归**（`29036a9` / v0.130.0）：删「标注」tab 时把
    `rightTab: 'history', // 'history' | …` 这行**整行删成了纯注释** —— 键没了、
    而描述它的注释留在原地（注释里还写着「'history' | 'favorites' | 'approvals'」，看着很像键还在）。
    于是 `App.rightTab` 初值 `undefined` ⇒ `history-panel` 面板体三个
    `v-if="App.rightTab==='…'"` 一个都不成立 ⇒ **右栏一展开就是空白**。

    🔴 **它为什么几乎不可能被别的手段发现**：
      * `undefined === 'history'` 是 false，**不报错、不打 warn**，模板 compile 照样绿；
      * 点一下 tab 就恢复正常（Vue 3 响应式允许新增键）⇒ **只有首帧这一屏是坏的**，
        随手点两下就再也复现不出来，用户报的是一句「初始右边栏显示为空」；
      * 全仓**没有别的地方**声明过 `rightTab` ⇒ 它就是 `undefined`，没有任何兜底。

    ⚠️ 判据**只到「键在不在」**：值对不对、类型对不对不在射程内，也做不到 ——
    它挡不住把 `rightTab` 赋成 `'history2'` 这种值错，那一层只有真机。

    变异：① 把 `app-store.js` 的 `rightTab: 'history',` 再删成注释 ⇒ 红；
          ② 顺手在 `app.js` 的注释里写一个不存在的键（`Q.不存在的键`）⇒ **绿**
             （反向自证剥注释那条：假引用不会触发假红）；
          ③ 把 `_STORE_NS` 里的 `query-history.js` 删掉 ⇒ 哨兵红（未登记文件）。
    """
    declared = _declared_keys()
    assert len(declared["App"]) >= 40 and len(declared["Q"]) >= 150, (
        f"声明集太小（App {len(declared['App'])} / Q {len(declared['Q'])}）—— 抽取退化了，"
        "别在退化状态下判红绿")
    refs = _referenced_store_keys()
    assert len(refs["App"]) >= 15 and len(refs["Q"]) >= 15, (
        f"引用集太小（App {len(refs['App'])} / Q {len(refs['Q'])}）—— 抽取退化了")
    bad = [
        f"  {ns}.{k} ← {', '.join(sorted(where))}"
        for ns in ("App", "Q")
        for k, where in sorted(refs[ns].items())
        if k not in declared[ns]
    ]
    assert not bad, (
        "这些 store 键被模板读了、却从没被声明过 —— 初值是 `undefined`，"
        '任何 `v-if="App.x===…"` 分支都不成立，界面表现为**那一块静默空白**'
        "（点一下就恢复，所以极难复现）：\n" + "\n".join(bad)
        + "\n  ⇒ 在对应的 store 里把这个键声明出来：数据键写进 `reactive({…})` 字面量、"
          "方法写成 `Q.x = function(){}`。")


def test_数据地图与分级标签的界面红线():
    """P1b 数据地图 / P2a 分级标签的界面红线（docs/archive/data-governance-product-design.md §7.4 / §8.2）。

    变异（每条都验过红）：① 把 `levelOpts` 的第一项改成 `['public','公开']` ⇒ 红
    （「未分级」被默认成公开，是本能力唯一致命的失败方式）；② 删掉「仅看敏感但无保护」按钮 ⇒ 红；
    ③ 在目录弹层里加一枚 `显示全部` 开关 ⇒ 红（表范围白名单之外不许出现在地图里）；
    ④ 删掉分级展示闸门那一行（`setPolicy` 的入口）⇒ 红（批 1-3 的策略没有编辑入口就永远是空策略）。
    """
    src = _read("app.js")
    # 未分级是独立状态：空串在前，公开在后
    assert "levelOpts:[['','未分级'],['public','公开']" in src
    assert "未分级" in src and "levelOpts" in src

    cat = TEMPLATES["ds-catalog-modal"]
    assert "levelLabel(c.level)" in cat        # 分级列
    assert "refRows" in cat                    # 引用计数（null → 「—」）
    assert "显示全部" not in cat and "showAll" not in cat, "数据地图⛔ 不能开白名单旁路"

    mask = TEMPLATES["mask-config-modal"]
    assert "仅看未分级" in mask and "仅看敏感但无保护" in mask
    assert "敏感无保护" in mask                 # 统计行里的 K
    assert "无保护</span>" in mask              # 行内警示
    # 批 1-3：分级 → 展示脱敏的**唯一入口**（没有它策略文件永远是空的）
    assert "setPolicy(o[0]" in mask and "policyOpts" in mask
    assert "只在查询结果里脱敏" in mask          # 说明这一行只管展示，不改 SQL / 行级权限


def test_字段标注在数据地图里可编辑():
    """P0-4 C 段：数据地图每列可编辑描述 / 枚举值 / 值域 —— **写端点唯一的界面入口**。

    A 段落了存储 + API 却没有任何界面入口，这一条守的就是「入口真的接上了」。
    变异（逐条实测过红）：① 删掉模板里的 `openAnn(c)` ⇒ 红；② 把 `annSummary` 里
    `c.annotation === null` 那一支并进「没标注」⇒ 红（读取失败被静默说成没标注）；
    ③ `saveAnn` 失败时不写 `annError`（静默关编辑器）⇒ 红（会被读成保存成功）；
    ④ 保存成功后不就地回填 `col.annotation` ⇒ 红（摘要停在旧值，看着像没保存）。
    ⑤ 把「可见角色」那段并回标注（或删掉列明细里的可见角色列）⇒ 红（批 1-6 批 B 的入口）。
    ⑥ 去掉挂载时的 `loadAcl()` ⇒ 红（弹层是 `v-if` 挂载、`open` 首次不变 ⇒ 永远「读取中」）。
    """
    src = _read("app.js")
    cat = TEMPLATES["ds-catalog-modal"]

    # ① 入口挂**每一列**上（不是整张表一个按钮：标注是列级的）
    assert "openAnn(c)" in cat
    assert "annSummary(c)" in cat
    # ⚠️ `annEnumCount` 是 **computed**：模板里只能写 `{{ annEnumCount }}`。
    # 原断言写的是 `annEnumCount()`（把 bug 焊成了绿）⇒ 现在反过来钉**不带括号**，
    # 另有 test_computed_绝不能当函数调用 兜整类。
    assert "{{ annEnumCount }}" in cat
    assert "annEnumCount()" not in cat

    # ② 三态：`null` = 读取失败 ≠ `{}` = 没标注（照分级列同一口径）
    assert "c.annotation === null" in src
    assert "—（读取失败）" in src

    # ③ 走标注端点，且枚举以**数组**发送（后端非数组直接 400）
    assert "'/api/v1/column-annotations'" in src
    assert "body.enum_values = enums" in src

    # ④ 失败提示归调用点（fetch 自己一字不弹）；422 的 detail 是数组 ⇒ 必须先压成一句话
    assert "this.annError = this.annDetailText(d) || ('HTTP ' + r.status)" in src
    assert "annDetailText(d) {" in src and "Array.isArray(det)" in src

    # ⑤ 保存成功后就地回填那一列
    assert "col.annotation = d.annotation" in src

    # ⑥ 三项全空 = 删除（显式的「清除标注」按钮）
    assert "saveAnn(true)" in cat

    # ⑦ 换表收起编辑器（`editing` 只存列名，跟着换表会指到另一张表的同名列）
    assert "pickTable(t.name)" in cat

    # ⑧ 导入 / 导出 / 体检三个入口都得在界面上（⛔ 端点加了没入口）
    assert "exportAnnotations()" in cat and "pickImportFile()" in cat and "runAnnLint()" in cat
    assert "'/api/v1/column-annotations/export'" in src
    assert "'/api/v1/column-annotations/import'" in src
    assert "'/api/v1/column-annotations/lint'" in src
    # 导入成功必须回读（否则界面停在旧标注上，看着像没导入）
    assert "await this.load(false)" in src

    # ⑨ 🔴 编辑器**贴在那一列的正下方**（用户实测反馈：原来挂在整张表末尾，点第 2 行要到表尾去改）
    #    两条一起判：① 在这张表内部（⛔ 不是 `</table>` 之后）；② 只跟着**被点的那一列**展开。
    #    ⚠️ 只判 ① 不够：`v-if="editing"` 会让它在**每一行**下面都展开（也是错的）。
    assert "列详情 ·" in cat
    assert cat.index("列详情 ·") < cat.index("</table>"), "编辑器跑到了表格外面（整张表末尾）"
    assert 'v-if="editing === c.name"' in cat, "编辑器不是跟着被点的那一列走"

    # ⑩ 列级权限（批 1-6 批 B）：同一个编辑器里**两段式**（字段标注 / 列级权限），各自保存。
    #    判据刻意钉住「两段都在、顺序是标注在前」，因为把可见角色并进标注字段会让人
    #    以为「不填描述 = 列被裁掉」；列明细另加一列「可见角色」，否则权限只有点开才知道。
    assert "字段标注" in cat and "列级权限 · 可见角色" in cat
    assert cat.index("字段标注") < cat.index("列级权限 · 可见角色"), "两段的顺序变了（标注必须在前面）"
    assert "{{ aclEntryLabel }}" in cat, "工具栏入口没显示规则数（点过一次就忘了它存在）"
    assert "aclColSummary(c.name)" in cat and "aclColStyle(c.name)" in cat, "列明细没有「可见角色」这一列"
    assert 'colspan="9"' in cat, "列明细是 9 列（新增可见角色），colspan 没跟上 ⇒ 编辑器错位"
    assert "saveAclColumn()" in cat and "restoreAclColumn()" in cat, "编辑器的保存/恢复入口缺失"
    # 删除是**两击确认**（删规则会让列对更多角色可见）；⛔ 旧的一次点击即删必须已消失
    assert "armAclDelete(r)" in cat and "deleteAclRule" not in cat
    assert "if (this.aclDeleteArm === key) {" in src
    # ⑪ 🔴 弹层是 `v-if` 按需挂载、父级写死 `:open="true"` ⇒ `watch.open` **首次不触发**。
    #    加载只挂在 watch 里 ⇒ `aclLoaded` 恒 false，界面永远停在「读取中」（用户实测报过）。
    assert 'v-if="catalogDs"' in src and ':open="true"' in src
    assert "if (this.open) this.loadAcl();" in src, "按需挂载时列权限永远不会被读取"
    # ⑫ 「管理员角色也受列权限约束」开关：勾选框用 @change（⛔ 不是 @click），且默认名单来自后端
    assert '@change="toggleAclBypass()"' in cat, "管理员旁路开关没接上"
    assert "default_bypass_roles" in src and "toggleAclBypass() {" in src
    # ⑬ 旁路开关**就地化**：用户是在列编辑器里读到「不受这里限制」的，开关必须就在同一行。
    #    只在总览有 ⇒ 他保存后看管理员毫无变化，会判断成「保存没用」（用户实测报过）。
    assert cat.count("toggleAclBypass()") >= 2, "旁路开关只在总览里，列编辑器里没有入口"
    assert "让它们也受限制" in cat and "恢复旁路" in cat
    # 保存成功文案必须**点名**被排除的旁路角色 —— 否则「已保存」与「没生效」看起来一样
    assert "是旁路角色，仍能看到这一列" in src, "保存成功文案没点名旁路角色"
    # ⑭ 旁路开关必须**看得出来是按钮**：`.btn` 是 `border:none` + 无背景 ⇒ 单写 border-color 不生效，
    #    渲染出来就是一行灰字（用户实测「看不出这是个按钮」）。⇒ 必须带 `btn-ghost` + 主题变量配色。
    assert "btn btn-sm btn-ghost" in cat
    assert "background:rgba(245,158,11,.12)" in cat, "「让它们也受限制」退化成纯文字"
    assert ("border-color:var(--primary);color:var(--primary);"
            "background:var(--primary-light)") in cat, "「恢复旁路」退化成纯文字"


def test_口径治理字段的界面红线():
    """P1a `owner` / `version` 的界面红线（docs/archive/data-governance-product-design.md §6.4）。

    变异（每条都验过红）：① 把 `form.owner` 的输入框删掉 ⇒ 红；② 把看板字典的
    `m.owner || '—'` 改成 `v-if="m.owner"`（无值时整条消失）⇒ 红。
    """
    src = _read("app.js")
    assert 'v-model="form.owner"' in src and 'v-model="form.version"' in src
    assert "口径治理" in src                                   # 表单分组标题
    assert "item.owner || '—'" in src                          # 列表卡片：无负责人显示「—」

    board = (_REPO / "src" / "octoever" / "static" / "board.html").read_text(encoding="utf-8")
    # 详情区**常显**两行，无值「—」；⛔ 不能写成 v-if（那样缺值就整条消失）
    assert "{{ m.owner || '—' }}" in board
    assert "{{ m.version || '—' }}" in board
    assert '<span v-if="m.owner"' not in board


def test_指标体检必须有界面入口():
    """`GET /semantic/lint` **必须有可点到的入口**（P1a，用户实测反馈）。

    只有后端端点、没有入口 = 能力对用户不存在。变异：删掉「体检」按钮 ⇒ 红。
    """
    src = _read("app.js")

    # ① 按钮与调用点（在搜索行，⛔ 不是只在选中分组后才出现）
    assert '@click="runLint()"' in src
    assert "{{ lintLoading?'检查中…':'体检' }}" in src
    # ② 方法真的打那个端点，且失败要说话（fetch 自身一字不弹）
    assert "async runLint()" in src
    assert "fetch('/api/v1/semantic/lint')" in src
    assert "体检失败" in src
    # ③ 结果面板：计数 / 逐条 name+message / 空态 / 明确「不影响发布」
    assert "v-if=\"tab==='metrics' && lintOpen\"" in src
    assert "{{ lint.errors }} 错误 · {{ lint.warnings }} 提示" in src
    assert "{{ i.name }}" in src and "{{ i.message }}" in src
    assert "没有发现口径问题" in src
    assert "只报告，不影响发布" in src


def test_术语指标表单紧贴对应卡片():
    """用户实测：点任意条目，编辑表单总跑到列表末尾 ⇒ 看不出在编辑哪一条。

    红线：① 表单抽成**独立组件**（同一份要出现在「编辑=卡片下方」与「新增=列表顶部」两处，
    在父模板里复制两份迟早漂移）；② 列表用 `<template v-for>` 同时容纳「卡片 + 表单」，
    展开条件必须是 `editing.id===item.id`（紧贴那一条）；③ 有 ▾/▸ 指示且再点一次收起。
    变异：把表单挪回列表末尾（删内联那条）⇒ 红；去掉 chevron ⇒ 红。
    """
    src = _read("app.js")
    assert "app.component('semantic-item-form'" in src
    assert '<template v-for="item in folderItems" :key="item.id">' in src
    assert 'v-if="showForm && editing && editing.id===item.id"' in src      # 编辑：贴卡片
    assert 'v-if="showForm && !editing"' in src                              # 新增：贴分组标题
    assert "Icons.chevronDown:Icons.chevronRight" in src                     # 展开/收起可辨认
    assert "toggleEdit(item)" in src and "closeForm()" in src
    assert '<!-- 表单 -->' not in src                                        # 列表末尾那份已删


def test_语义层删除要两击且责任人有候选():
    """用户实测两条：① 卡片右侧垃圾桶**一击直删**（别处都是两击武装）；② 责任人只能手打。

    红线：
    ① 卡片删除走 `delClick(item)` 且武装键带 id（⛔ 别退回 `openEdit(item);del()` 的直删）；
       表单里的「删除」也要两击（键 `semform`），两处都不能再是 `@click="$emit('remove')"`。
    ② 责任人输入框挂 `<datalist>`（原生下拉，⛔ 不受弹层滚动容器裁剪），候选来自
       `GET /semantic/owners`；**手填必须仍然有效** ⇒ `v-model="form.owner"` 一个字不能少。
    变异：`delClick(item)` 改回 `openEdit(item);del()` ⇒ 红；去掉 `list="sem-owner-opts"` ⇒ 红；
         去掉 `v-model="form.owner"`（只剩下拉）⇒ 红。
    """
    src = _read("app.js")
    assert '@click.stop="delClick(item)"' in src
    assert ":class=\"{'arm-on':delArm==='sem:'+tab+':'+item.id}\"" in src
    assert "async delClick(item)" in src and "armDelete('sem:' + this.tab + ':' + item.id)" in src
    assert "openEdit(item);del()" not in src
    # 表单删除：两击
    assert '@click="askRemove()"' in src
    assert "armDelete('semform')" in src
    assert '@click="$emit(\'remove\')"' not in src
    # 责任人：手填 + 候选并存
    assert 'v-model="form.owner" list="sem-owner-opts"' in src
    assert '<datalist id="sem-owner-opts"><option v-for="o in owners"' in src
    assert "fetch('/api/v1/semantic/owners')" in src
    assert "ownerOptions()" in src
    # 候选 ⛔ 不能变成白名单：接口只读、不参与保存校验
    assert "owners: { type: Array, default: () => [] }" in src


def test_语义层左栏可拖动且新建分组不被挤掉():
    """用户实测：左栏写死 175px ⇒「新建分组」行里的「创建」按钮显示不全；分组目录与右侧表单之间应当能拖。

    红线：
    ① 左栏宽度绑 `folderWidth`（⛔ 写死 px），中间有拖动分隔条（`startFolderDrag`）+ 双击复位 + 记住上次宽度；
    ② 新建分组那行：输入框 `min-width:0`、两个按钮 `flex-shrink:0`。
       🔴 少任何一个都会在窄栏下把「创建」挤没 —— `flex:1` 的 input 默认 `min-width:auto`，
       不让它在内容宽度以下收缩，按钮就被推出可视区（不是换行、不是省略号，是**看不见**）。
    变异：左栏改回 `style="width:175px` ⇒ 红；去掉 `min-width:0` ⇒ 红；去掉分隔条的 mousedown ⇒ 红。
    """
    src = _read("app.js")
    assert ":style=\"{width:folderWidth+'px'}\"" in src
    assert '@mousedown.prevent="startFolderDrag"' in src
    assert "startFolderDrag(e)" in src and "resetFolderWidth()" in src
    assert "parseInt(localStorage.getItem('semantic.folderWidth')" in src
    assert 'style="width:175px;border-right:1px solid var(--border)' not in src
    # 「创建」按钮不被挤掉：输入框可收缩、按钮不收缩
    row = src.split('placeholder="分组名称"', 1)[1][:600]
    assert "min-width:0" in row.split('>', 1)[0]        # input 自己允许收缩
    assert row.count("flex-shrink:0") >= 2               # 创建 / ✕ 两个按钮都不收缩


def test_导入导出图标方向与动作一致():
    """导出=download（箭头向下，落回本地）· 导入=upload（箭头向上，进入系统）。

    用户实测：右上这两个按钮的图标**整个对调了**，且第二个只写「Excel」，读起来像两个导出。
    判据必须**按动作配对**（`exportSemantic()` 之后紧跟着的是哪个图标），⛔ 别只 grep 图标名 ——
    两个图标本来都在文件里，对调了照样"存在"。
    变异：把两个 `v-html="Icons.*"` 对调 ⇒ 红。
    """
    src = _read("app.js")
    export_btn = src.split('@click="exportSemantic()"', 1)[1][:400]
    import_btn = src.split('@click="importSemanticFile()"', 1)[1][:400]
    assert "Icons.download" in export_btn and "Icons.upload" not in export_btn
    assert "Icons.upload" in import_btn and "Icons.download" not in import_btn
    assert "</span> 导入</button>" in import_btn   # 标签只要「导入」两个字（Excel 上下文留在 :title）


def test_分级有个找得到的入口():
    """分级标签只挂在「脱敏」弹层里 ⇒ 按钮必须自报家门（用户实测：找不到）。

    弹层标题写的是「脱敏与分级」，入口却只写「脱敏」⇒ 分级对用户不存在。
    变异：按钮文案改回「脱敏」⇒ 红。
    """
    src = _read("app.js")
    assert "脱敏与分级</button>" in src                     # 设置面板底部入口
    assert "> 脱敏与分级 <button class=\"modal-close\"" in src  # 弹层标题（同一名称）
    # 逐列可编辑：下拉挂在每一行，未分级是独立选项（⛔ 不回落 public）
    assert "levelOpts:[['','未分级'],['public','公开'],['internal','内部'],['sensitive','敏感'],['core','核心']]" in src
    assert "setLevel(t.name,c.name,$event.target.value)" in src


def _computed_used_as_call() -> list[tuple[str, str]]:
    """扫 `app.js` 每个组件：**computed 的键在模板里被当成函数调用**的 `(组件, 键)`。

    切法：从 `app.component('X', {` 到下一个顶层 `\\n});` 是一个组件块；
    块内 `computed: { … }` 的键名，去块内的模板串里找 `键(`。
    """
    src = _read("app.js")
    out: list[tuple[str, str]] = []
    for m in re.finditer(r"app\.component\(\s*['\"]([\w-]+)['\"]\s*,\s*\{", src):
        name = m.group(1)
        end = src.find("\n});", m.end())
        body = src[m.end():end if end != -1 else len(src)]
        cm = re.search(r"\n  computed:\s*\{", body)
        if not cm:
            continue
        seg_end = body.find("\n  },", cm.end())
        seg = body[cm.end():seg_end if seg_end != -1 else len(body)]
        keys = set(re.findall(r"\n    ([A-Za-z_$][\w$]*)\s*\(", seg))
        tm = body.find("template: `")
        if tm == -1 or not keys:
            continue
        tpl = body[tm:]
        for k in sorted(keys):
            # 成员访问（`this.x(` / `Q.x(`）不算；只抓裸调用
            if re.search(r"(?<![\w$.])" + re.escape(k) + r"\s*\(", tpl):
                out.append((name, k))
    return out


def test_computed_绝不能当函数调用():
    r"""computed 是**值**不是函数：模板里写 `foo()` ⇒ 渲染期 `TypeError`。

    🔴 2026-10-23 用户实测：数据地图里点某列「编辑」⇒ **整个弹层消失**，再点「目录」打不开。
    根因就是 `annEnumCount` 写在 `computed:` 里、模板写成 `{{ annEnumCount() }}`：
    Vue 渲染抛错 ⇒ 子树被卸掉；父组件 `catalogDs` 仍是「已设置」⇒ 再点「目录」赋同一个对象
    ⇒ 不重渲染 ⇒ 看起来是「进不去了」。

    ⚠️ 为什么上面那条真编闸门对它失明：`compile()` 只判**语法**，`annEnumCount()` 完全合法；
    这个 `TypeError` 是**运行期**的。而且它**首屏不报**（那段 `v-if` 关着）⇒ 只有点开才炸。

    变异：M8 把 `{{ annEnumCount }}` 改回 `{{ annEnumCount() }}` ⇒ 红。
    """
    bad = _computed_used_as_call()
    assert not bad, f"computed 被当函数调用（渲染期 TypeError）：{bad}"
    # 哨兵：抽取退化成空集时这条会永远是绿的 ⇒ 钉一条下限（实测 ≥20 个组件同时有 computed 与模板）
    src = _read("app.js")
    assert src.count("\n  computed:") > 15, "computed 块数异常，抽取逻辑可能失效"


MUTATIONS = [
    ("M18 全局大屏挂载片少一个 </div>（整块空白，node --check 与表达式闸门都看不见）",
     "src/octoever/static/bigscreen.html",
     "          <span class=\"note\" v-if=\"geoOk\">地图按「{{ geoMetricLabel }}」着色</span>\n        </div>\n        <div class=\"geo-warn\" v-if=\"geoOk && geoUnmatched.victims > 0\">\n",
     "          <span class=\"note\" v-if=\"geoOk\">地图按「{{ geoMetricLabel }}」着色</span>\n        <div class=\"geo-warn\" v-if=\"geoOk && geoUnmatched.victims > 0\">\n",
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M19 状态条 health 没 return（编译得过，运行时状态位空白）",
     "src/octoever/static/bigscreen.html",
     "      asOf, nums, health, foot, alertRows, alertTotal,\n",
     "      asOf, nums, foot, alertRows, alertTotal,\n",
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M20 右栏数字绑到不存在的名字（编译照样绿 ⇒ 四个数字全空白）",
     "src/octoever/static/bigscreen.html",
     'v-for="n in nums"',
     'v-for="n in numsX"',
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M21 geo 视图的名字没 return（编译得过，运行时整块空白）",
     "src/octoever/static/bigscreen.html",
     "      geoOk, geoWhy, geoCityName, geoDistricts, geoCovered, geoTotal, geoUnmatched, geoPercap,\n",
     "      geoCityName,\n",
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M22 地域地图不摆未匹配人数（地图看起来覆盖全市，是假的）",
     "src/octoever/static/bigscreen.html",
     'v-if="geoOk && geoUnmatched.victims > 0"',
     'v-if="false"',
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M23 geo 模板用到的 fmt 没 return（编译得过，数字位置空白）",
     "src/octoever/static/bigscreen.html",
     "      geoMetricLabel, fmtRank, moneyShort, fmt,\n",
     "      geoMetricLabel, fmtRank, moneyShort,\n",
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M24 时间窗没进取数请求（选择器在，屏上永远「全部时间」）",
     "src/octoever/static/bigscreen.html",
     "qs + (qs ? '&' : '?') + 'days=' + geoDays.value",
     "qs",
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M25 合计行在无数据时画成 0（把「不知道」说成「零」）",
     "src/octoever/static/bigscreen.html",
     "{{ geoOk ? fmt(geoTotal.victims) : '—' }}",
     "{{ fmt(geoTotal.victims) }}",
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M26 地图绑到已不存在的 geo 视图（主屏整块空白）",
     "src/octoever/static/bigscreen.html",
     '  <section class="wall" v-show="view === \'ops\' && !focusView">',
     '  <section class="wall" v-show="view === \'geo\' && !focusView">',
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M27 运行数字卡点了没反应（用户明确要求：点开要看对应的图）",
     "src/octoever/static/bigscreen.html",
     '@click="openFocus(n.key)"',
     '@click="void 0"',
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M28 拖动时不再就地重排（拖完顺序没变，且会直接落库旧顺序）",
     "src/octoever/static/bigscreen.html",
     '@dragenter.prevent="onDragEnter(i, $event)"',
     '@dragenter.prevent="void 0"',
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M29 放大态的名字没 return（点数字卡后整屏空白，编译照样绿）",
     "src/octoever/static/bigscreen.html",
     "      focusView, addableWidgets, widgetTitle, widgetOk, widgetWhy, widgetNote,\n",
     "      addableWidgets, widgetTitle, widgetOk, widgetWhy, widgetNote,\n",
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M30 布局保存没走 PUT（点保存打 405，屏上布局永远存不下）",
     "src/octoever/static/bigscreen.html",
     "          method: 'PUT',",
     "          method: 'POST',",
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M31 前端兜底目录少一个组件（服务端配了它 ⇒ 屏上画不出、没有任何报错）",
     "src/octoever/static/bigscreen.html",
     "      { key: 'audit_category', label: '今日操作', desc: '今日操作按板块归类' },\n",
     "",
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M32 地图绑回 geo 组件 + geoIndex（区县名被整层忽略，屏上一个名字都没有）",
     "src/octoever/static/bigscreen.html",
     "            type: 'map', map: GEO_MAP_NAME, selectedMode: false,",
     "            type: 'map', map: GEO_MAP_NAME, geoIndex: 0, selectedMode: false,",
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M33 主图档退回通栏（地图又变成压在其它图表上面 = 用户否掉的上下分布）",
     "src/octoever/static/bigscreen.html",
     "  .w-xl { grid-column: span 6; grid-row: span 3; }",
     "  .w-xl { grid-column: span 12; grid-row: span 3; }",
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M34 服务端默认布局把右列改窄（前端兜底跟不上 ⇒ 两种口径，且不报错）",
     "src/octoever/utils/bigscreen_layout_store.py",
     '"desc": "问答 / 采集 / 提取 / 智能体（点开看趋势）", "default_size": "lg"}',
     '"desc": "问答 / 采集 / 提取 / 智能体（点开看趋势）", "default_size": "md"}',
     "tests/test_portal_templates_compile.py::test_全局大屏的挂载片编得过"),

    ("M8 computed 当函数调用（渲染期 TypeError ⇒ 弹层整块消失）",
     "src/octoever/static/js/app.js",
     "当前 {{ annEnumCount }} 个",
     "当前 {{ annEnumCount() }} 个",
     "tests/test_portal_templates_compile.py::test_computed_绝不能当函数调用"),
    ("M9 标注编辑器不再跟着被点的那一列（`editing === c.name` ⇒ `editing`：每行下面都展开）",
     "src/octoever/static/js/app.js",
     'v-if="editing === c.name"',
     'v-if="editing"',
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M1 每列的「编辑」入口没了（标注在界面上不可达）",
     "src/octoever/static/js/app.js",
     '@click="openAnn(c)"',
     '@click="void 0"',
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M2 读取失败并进「没标注」（⛔ 两种空被说成一种）",
     "src/octoever/static/js/app.js",
     "      if (c.annotation === null || c.annotation === undefined) return '—（读取失败）';",
     "      if (false) return '—（读取失败）';",
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M3 保存失败静默（不写 annError ⇒ 看起来保存成功）",
     "src/octoever/static/js/app.js",
     "          this.annError = this.annDetailText(d) || ('HTTP ' + r.status);",
     "          this.annError = '';",
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M4 保存成功不回填那一列（摘要停在旧值）",
     "src/octoever/static/js/app.js",
     "        if (col) col.annotation = d.annotation || {};",
     "        if (col) void 0;",
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M5 导出入口的调用点被去掉（⚠️ 只删按钮文字的话 @click 还在 ⇒ 照绿）",
     "src/octoever/static/js/app.js",
     '@click="exportAnnotations()"',
     '@click="void 0"',
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M6 导入后不回读目录（界面停在旧标注上）",
     "src/octoever/static/js/app.js",
     "await this.load(false)",
     "void 0",
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M7 体检入口没了（端点成了孤儿）",
     "src/octoever/static/js/app.js",
     '@click="runAnnLint()"',
     '@click="void 0"',
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M10 列权限入口文案写死（看不出有没有规则 / 是否损坏）",
     "src/octoever/static/js/app.js",
     ">{{ aclEntryLabel }}</button>",
     ">列权限</button>",
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M11 列明细拿掉「可见角色」那一格（权限只有点开编辑器才知道）",
     "src/octoever/static/js/app.js",
     "{{ aclColSummary(c.name) }}",
     "{{ '' }}",
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M12 删除规则变单击即删（安全相关：删了列会对更多角色可见）",
     "src/octoever/static/js/app.js",
     "      if (this.aclDeleteArm === key) {",
     "      if (true) {",
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M13 按需挂载时不读列权限（watch.open 首次不触发 ⇒ 永远「读取中」）",
     "src/octoever/static/js/app.js",
     "    if (this.open) this.loadAcl();",
     "    void 0;",
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    ("M14 「管理员也受约束」开关没接上（勾了也不会改旁路名单）",
     "src/octoever/static/js/app.js",
     '@change="toggleAclBypass()"',
     '@change="void 0"',
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    # 只在总览留开关、列编辑器里留回纯说明：用户就停在那儿，会以为「保存了却没用」
    ("M15 列编辑器里的旁路开关又变成纯说明（用户停在这一屏找不到开关）",
     "src/octoever/static/js/app.js",
     "让它们也受限制",
     "不受这里限制",
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    # 成功文案退回笼统的「（管理员旁路不受限）」：说了等于没说，用户仍以为已生效
    ("M16 保存成功文案不点名旁路角色（已保存 与 没生效 看起来一样）",
     "src/octoever/static/js/app.js",
     "' 是旁路角色，仍能看到这一列 —— 需先关闭管理员旁路'",
     "'（管理员旁路不受限）'",
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),

    # 「恢复旁路」退回 `btn btn-sm`（border:none / 无背景）⇒ 看起来只是灰字，不是按钮
    ("M17 「恢复旁路」退回裸 btn（用户看不出这是个按钮）",
     "src/octoever/static/js/app.js",
     "border-color:var(--primary);color:var(--primary);background:var(--primary-light)",
     "border-color:var(--primary)",
     "tests/test_portal_templates_compile.py::test_字段标注在数据地图里可编辑"),
]


# ═══════════════════════════════════════════════════════════
# 表结构面板的「注释」列（2026-11-23）
# ═══════════════════════════════════════════════════════════

def test_表结构面板的注释列可编辑():
    """左栏表结构的每列多了「注释」，点一下就地改（⛔ 不用绕到数据源管理→目录）。

    两个口径必须分开：**自定义标注**（`column_annotations` 的 description）优先，
    没有才回落**库里原生**的 COLUMN_COMMENT —— 混成一个字符串，用户分不出这句子是谁写的。

    变异（未进装置，需补）：① 模板删 `Q.openColNote(row.t,c)` ⇒ 没有编辑入口；
    ② `colNoteOf` 改成只读 `own`（丢掉原生注释回落）⇒ 库里写了注释反而看不到；
    ③ `saveColNote` 不传 `enum_values/range/role` ⇒ 改注释顺手清掉枚举（本行最贵的一条）；
    ④ `loadAnnotations` 403 时抛错 ⇒ 只读用户整列报红；⑤ 保存失败静默 `close` ⇒ 看不出没存上。
    """
    src = _read("app.js")
    schema_store = (_JS_DIR / "stores" / "query-schema.js").read_text(encoding="utf-8")

    # ① 那一列在**表结构行**里（⛔ 不是数据地图弹层 —— 那是另一条路）
    sidebar_idx = src.index('id="sidebar"')
    row = src[sidebar_idx:sidebar_idx + 20000]
    assert 'class="col-note"' in row
    assert "Q.openColNote(row.t,c)" in row
    assert "Q.colNoteOf(row.t,c).text" in row
    # 没权限的角色只能看，点了不弹编辑器
    assert "App.can('masking_config') && Q.openColNote" in row

    # ② 自定义优先、回落原生；两者分开给（`own` 供分色）
    assert "Q.colNoteOf = function" in schema_store
    assert "return { own, db, text: own || db }" in schema_store
    assert "c.comment" in schema_store

    # ③ 🔴 只改描述，其余三项**原样回传**（接口是整条覆盖语义）
    assert "enum_values: cur.enum_values || null" in schema_store
    assert "range: cur.range || null" in schema_store
    assert "role: cur.role || null" in schema_store
    assert "'/api/v1/column-annotations'" in schema_store

    # ④ 403 不报错：没标注就空表，面板照常显示原生注释
    assert "if (!r.ok) { this.annotations = {}; return; }" in schema_store

    # ⑤ 失败留在弹层里（`error`）+ 成功就地回填（⛔ 不整份重拉）
    assert "e.error = (j && j.detail) ? String(j.detail) : ('HTTP ' + r.status);" in schema_store
    assert "this.annotations[e.table][e.column] = j.annotation;" in schema_store

    # ⑥ 挂载时要先取标注，否则注释列永远是原生注释
    assert "Q.loadAnnotations();" in src

    # ⑦ 同一个注释也能在**表数据预览弹层的「列定义」**里改（用户就停在那张表前）。
    #    表名取 `previewName`（预览数据里没有 `t` 对象），所以这里传的是 `{name:previewName}`。
    pv = src[src.index('class="modal-box" style="max-width:680px;max-height:85vh'):]
    pv = pv[:pv.index("样例数据")]
    assert ">注释</th>" in pv, "「列定义」表头少了注释列"
    assert "Q.colNoteOf({name:previewName},c).text" in pv
    assert "Q.colNoteTitle({name:previewName},c)" in pv
    assert "App.can('masking_config') && Q.openColNote({name:previewName},c)" in pv

    # ⑧ 🔴 编辑器是从预览弹层里开的：两个 `.modal-overlay` 都是 z-index:100，
    #    编辑器在 DOM 里排在前面 ⇒ 不抬 z-index 就被预览层整个盖住（点了像没反应）。
    css = (_JS_DIR.parent / "css" / "app.css").read_text(encoding="utf-8")
    assert 'class="modal-overlay colnote-ov' in src
    assert ".modal-overlay.colnote-ov" in css
    assert ".colnote-cell" in css
